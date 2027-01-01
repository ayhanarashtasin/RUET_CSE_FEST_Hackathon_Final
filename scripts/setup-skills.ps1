param([switch]$AuditOnly)
$ErrorActionPreference = 'Stop'
$packages = [ordered]@{
    'fastapi' = 'fastapi/fastapi'
    'async-python-patterns' = 'wshobson/agents'
    'postgresql-optimization' = 'github/awesome-copilot'
    'pydantic' = 'pydantic/skills'
    'pdf' = 'anthropics/skills'
    'neon-postgres' = 'neondatabase/agent-skills'
    'neon-postgres-branches' = 'neondatabase/agent-skills'
    'render-docker' = 'render-oss/skills'
    'api-error-handling' = 'aj-geddes/useful-ai-prompts'
    'api-security-hardening' = 'aj-geddes/useful-ai-prompts'
    'ui-ux-pro-max' = 'nextlevelbuilder/ui-ux-pro-max-skill'
    'ponytail' = 'dietrichgebert/ponytail'
}
$roots = [ordered]@{
    Claude = "$HOME/.claude/skills"
    Codex = "$HOME/.agents/skills"
    Antigravity = "$HOME/.gemini/config/skills"
}
function Get-SkillInventory {
    $json = npx.cmd --yes skills ls -g --json
    if ($LASTEXITCODE) {
        $cached = Get-Item "$env:LOCALAPPDATA/npm-cache/_npx/*/node_modules/skills/bin/cli.mjs" -ErrorAction SilentlyContinue |
            Sort-Object LastWriteTime -Descending | Select-Object -First 1
        if (!$cached) { throw 'Cannot run skills ls' }
        Write-Warning 'Using the cached skills CLI for inventory'
        $json = node $cached.FullName ls -g --json
        if ($LASTEXITCODE) { throw 'Cached inventory failed' }
    }
    ($json -join "`n") | ConvertFrom-Json
}
function Test-SkillFile($root, $name) {
    Test-Path -LiteralPath "$root/$name/SKILL.md" -PathType Leaf
}
$inventory = Get-SkillInventory
$actions = @{}
$lock = "$HOME/.agents/.skill-lock.json"
if (Test-Path $lock) { $sources = (Get-Content -Raw $lock | ConvertFrom-Json).skills }
foreach ($name in $packages.Keys) {
    $actions[$name] = 'Unchanged'
    $source = $sources.$name.source
    if ($source -and $source -ne $packages[$name]) {
        $actions[$name] = 'Source mismatch'
        continue
    }
    if (Test-SkillFile $roots.Codex $name) {
        if (!$source) { $actions[$name] = 'Source unverified' }
        if ($AuditOnly) { continue }
        foreach ($agent in 'Claude','Antigravity') {
            $dir = $roots[$agent]
            if (Test-SkillFile $dir $name) { continue }
            try {
                [void][IO.Directory]::CreateDirectory($dir)
                New-Item -ItemType Junction -Path "$dir/$name" -Target "$($roots.Codex)/$name" | Out-Null
                $actions[$name] = ($actions[$name] -replace '^Unchanged','') + " Linked $agent"
            } catch { Write-Warning $_.Exception.Message }
        }
    } elseif (!$AuditOnly) {
        if ((Test-Path "$HOME/.codex/skills/$name") -or
            ($roots.Values | Where-Object { Test-Path "$_/$name" })) {
            $actions[$name] = 'Existing path preserved'
            continue
        }
        $package = "$($packages[$name])@$name"
        npx.cmd --yes skills add $package -g -a claude-code -a codex -a antigravity -y
        $actions[$name] = if ($LASTEXITCODE) { 'Install failed' } else { 'Installed' }
    }
}
if (!$AuditOnly) { $inventory = Get-SkillInventory }
$incomplete = $false
$table = foreach ($name in $packages.Keys) {
    $agents = ($inventory | Where-Object name -eq $name).agents
    $row = [ordered]@{ Skill = $name }
    foreach ($agent in $roots.Keys) {
        $label = if ($agent -eq 'Claude') { 'Claude Code' } else { $agent }
        $row[$agent] = if ((Test-SkillFile $roots[$agent] $name) -and ($agents -contains $label)) {
            'Yes'
        } else { $incomplete = $true; 'No' }
    }
    $row['Action Taken'] = $actions[$name].Trim()
    [pscustomobject]$row
}
$table | Format-Table -AutoSize -Wrap
if (!$AuditOnly -and ($incomplete -or $actions.Values -contains 'Source mismatch')) {
    throw 'Global setup incomplete. Check the table above.'
}
