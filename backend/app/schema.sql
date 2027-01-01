-- All tables from STACK.md §4. Runs at every start, in one transaction (db.py).
-- New column later:  ALTER TABLE ... ADD COLUMN IF NOT EXISTS ...  at the end of this file.
--
-- case_id   = cases.id      The City's own id (K-1) is cases.city_case_id.
-- action_id = actions.id    The City's own id (A-1) is actions.city_action_id.
-- Money is whole Taka in BIGINT. *_city_at and city_time are city time. Everything else is database time.

CREATE TABLE IF NOT EXISTS runs (
    run_key            TEXT PRIMARY KEY,                -- {source_id}:{city_run_id}:e{epoch}
    source_id          TEXT NOT NULL,
    city_run_id        TEXT NOT NULL,
    epoch              INT NOT NULL,
    city_url           TEXT NOT NULL,
    status             TEXT NOT NULL DEFAULT 'joining' CHECK (status IN ('joining', 'running', 'ended')),
    starts_at          TIMESTAMPTZ,
    ends_at            TIMESTAMPTZ,
    seconds_per_minute INT,
    clock_city_at      TIMESTAMPTZ,
    clock_real_at      TIMESTAMPTZ,                     -- database time: compare it with now() in SQL
    connected_banks    JSONB NOT NULL DEFAULT '[]',
    bank_tokens_meta   JSONB NOT NULL DEFAULT '{}',     -- {bank: sha256 of its token}
    last_n             INT NOT NULL DEFAULT 0,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (source_id, city_run_id, epoch)
);

CREATE TABLE IF NOT EXISTS inbox_events (
    id          BIGSERIAL PRIMARY KEY,
    run_key     TEXT NOT NULL,
    n           INT NOT NULL,
    kind        TEXT NOT NULL,
    city_time   TIMESTAMPTZ,
    payload     JSONB NOT NULL,
    received_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    status      TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'processing', 'done', 'failed')),
    UNIQUE (run_key, n)
);

CREATE TABLE IF NOT EXISTS jobs (
    id           BIGSERIAL PRIMARY KEY,
    run_key      TEXT NOT NULL,
    case_id      BIGINT,
    job_type     TEXT NOT NULL,
    dedupe_key   TEXT NOT NULL UNIQUE,                  -- starts with run_key
    priority     INT NOT NULL DEFAULT 100,              -- lowest first
    due_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    due_city_at  TIMESTAMPTZ,
    lease_until  TIMESTAMPTZ,
    attempts     INT NOT NULL DEFAULT 0,
    max_attempts INT NOT NULL DEFAULT 8,
    status       TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'done', 'failed', 'dead')),
    payload      JSONB NOT NULL DEFAULT '{}',
    last_error   TEXT,
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- The workers ask for the next job about four times a second.
CREATE INDEX IF NOT EXISTS jobs_open_idx ON jobs (priority, due_at) WHERE status IN ('queued', 'running');

CREATE TABLE IF NOT EXISTS cases (
    id                     BIGSERIAL PRIMARY KEY,
    run_key                TEXT NOT NULL,
    city_case_id           TEXT,
    status                 TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'closed')),
    outcome                TEXT,
    primary_bank_id        TEXT,
    involved_banks         JSONB NOT NULL DEFAULT '[]',
    disputed_amount        BIGINT,
    is_urgent              BOOLEAN NOT NULL DEFAULT false,
    has_uncertainty        BOOLEAN NOT NULL DEFAULT false,
    uncertainty_note       TEXT,
    summary                TEXT,
    caller_reply           TEXT,
    bank_report            JSONB,
    estimated_llm_cost_usd NUMERIC(12,6) NOT NULL DEFAULT 0,
    created_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
    closed_at              TIMESTAMPTZ,
    updated_at             TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS case_messages (
    id               BIGSERIAL PRIMARY KEY,
    run_key          TEXT NOT NULL,
    case_id          BIGINT,                            -- empty while a message has no case
    message_id       TEXT NOT NULL,                     -- MSG-...
    customer_id      TEXT,
    bank_id          TEXT,
    language         TEXT,
    raw_text         TEXT,
    extracted_claims JSONB,
    attachments      JSONB NOT NULL DEFAULT '[]',
    city_time        TIMESTAMPTZ,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (run_key, message_id)
);

CREATE TABLE IF NOT EXISTS case_transfers (
    id                  BIGSERIAL PRIMARY KEY,
    run_key             TEXT NOT NULL,
    case_id             BIGINT NOT NULL,
    transfer_id         TEXT NOT NULL,                  -- TX-...
    from_account        TEXT,                           -- unknown at an unconnected bank
    from_bank           TEXT,
    to_account          TEXT,
    to_bank             TEXT,
    amount              BIGINT NOT NULL,
    attributed_amount   BIGINT NOT NULL DEFAULT 0,
    city_time           TIMESTAMPTZ,
    plausibility_reason TEXT,
    raw_json            JSONB,
    UNIQUE (run_key, case_id, transfer_id)
);
CREATE INDEX IF NOT EXISTS case_transfers_to_account_idx ON case_transfers (run_key, to_account);

CREATE TABLE IF NOT EXISTS actions (
    id               BIGSERIAL PRIMARY KEY,
    run_key          TEXT NOT NULL,
    case_id          BIGINT NOT NULL,
    intent_key       TEXT NOT NULL UNIQUE,              -- the Idempotency-Key, see ARCHITECTURE.md
    part             INT NOT NULL DEFAULT 1,
    generation       INT NOT NULL DEFAULT 0,
    action_type      TEXT NOT NULL,
    bank_id          TEXT,
    account_id       TEXT,
    freeze_id        TEXT,
    amount           BIGINT,
    doc_id           TEXT,
    doc_version      TEXT,
    evidence_ids     JSONB NOT NULL DEFAULT '[]',
    request_body     TEXT NOT NULL,                     -- the exact body, saved before sending
    city_action_id   TEXT,
    status           TEXT NOT NULL DEFAULT 'queued'
                     CHECK (status IN ('queued', 'sent', 'pending', 'unknown', 'succeeded', 'rejected')),
    rejection_reason TEXT,
    started_city_at  TIMESTAMPTZ,
    ready_city_at    TIMESTAMPTZ,
    response_json    JSONB,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS case_steps (
    id            BIGSERIAL PRIMARY KEY,
    run_key       TEXT NOT NULL,
    case_id       BIGINT NOT NULL,
    seq           INT NOT NULL,
    city_time     TIMESTAMPTZ,
    wall_time     TIMESTAMPTZ NOT NULL DEFAULT now(),
    step_type     TEXT NOT NULL,
    bank_id       TEXT,
    title         TEXT NOT NULL,
    reason        TEXT,
    uncertainty   TEXT,
    doc_refs      JSONB NOT NULL DEFAULT '[]',
    evidence_refs JSONB NOT NULL DEFAULT '[]',
    action_id     BIGINT,
    result_status TEXT,
    visible_banks JSONB NOT NULL DEFAULT '[]'           -- only these banks' officers may see the step
);

CREATE TABLE IF NOT EXISTS official_documents (
    id                BIGSERIAL PRIMARY KEY,
    run_key           TEXT NOT NULL DEFAULT 'BASELINE', -- or the run that sent a RULE_CHANGE
    doc_id            TEXT NOT NULL,
    bank_id           TEXT,
    title             TEXT,
    language          TEXT,
    effective_from    DATE,
    supersedes_doc_id TEXT,
    is_active         BOOLEAN NOT NULL DEFAULT true,
    is_authorized     BOOLEAN NOT NULL DEFAULT false,   -- set it only for an issuer that CN-01 accepts
    withdrawn_at      TIMESTAMPTZ,
    source_format     TEXT,
    raw_text          TEXT,
    parsed_rules      JSONB,
    UNIQUE (run_key, doc_id)
);

CREATE TABLE IF NOT EXISTS bank_notices (               -- never read by freeze logic
    id         BIGSERIAL PRIMARY KEY,
    bank_id    TEXT NOT NULL CHECK (bank_id IN ('BCB', 'DOEL', 'NEON', 'OHB', 'SKY')),
    title      TEXT NOT NULL,
    content    TEXT NOT NULL,
    is_active  BOOLEAN NOT NULL DEFAULT true,
    updated_by BIGINT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS llm_calls (
    id            BIGSERIAL PRIMARY KEY,
    run_key       TEXT,
    case_id       BIGINT,                               -- empty for calls outside a case
    provider      TEXT NOT NULL,
    model         TEXT NOT NULL,
    purpose       TEXT,
    input_tokens  INT NOT NULL DEFAULT 0,
    output_tokens INT NOT NULL DEFAULT 0,
    cost_usd      NUMERIC(12,6) NOT NULL DEFAULT 0,
    latency_ms    INT,
    status        TEXT,
    error_code    TEXT,
    input_hash    TEXT,
    response_json JSONB,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS bank_portal_status (
    bank_id    TEXT PRIMARY KEY CHECK (bank_id IN ('BCB', 'DOEL', 'NEON', 'OHB', 'SKY')),
    status     TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'suspended')),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS users (
    id            BIGSERIAL PRIMARY KEY,
    email         TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN ('admin', 'officer')),
    bank_id       TEXT,                                 -- empty for an admin
    status        TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'suspended')),
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS officer_corrections (
    id              BIGSERIAL PRIMARY KEY,
    source_case_id  BIGINT,
    bank_id         TEXT NOT NULL,
    officer_user_id BIGINT NOT NULL,
    pattern_tags    JSONB NOT NULL DEFAULT '[]',
    wrong_decision  TEXT,
    correction_note TEXT NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS case_applied_corrections (
    case_id       BIGINT NOT NULL,
    correction_id BIGINT NOT NULL,
    how_applied   TEXT,
    PRIMARY KEY (case_id, correction_id)
);

CREATE TABLE IF NOT EXISTS freezes (
    id              BIGSERIAL PRIMARY KEY,
    run_key         TEXT NOT NULL,
    freeze_id       TEXT NOT NULL,                      -- FZ-...
    case_id         BIGINT,                             -- empty for an earlier shift's freeze
    action_id       BIGINT,
    bank_id         TEXT NOT NULL,
    account_id      TEXT NOT NULL,
    amount          BIGINT NOT NULL,
    kind            TEXT CHECK (kind IN ('TEMPORARY', 'PERMANENT')),
    status          TEXT NOT NULL CHECK (status IN ('STARTING', 'ACTIVE', 'UNDER_REVIEW', 'LAPSED', 'RELEASED')),
    basis_doc_id    TEXT,
    started_city_at TIMESTAMPTZ,
    expires_city_at TIMESTAMPTZ,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (run_key, freeze_id)
);

CREATE TABLE IF NOT EXISTS evidence (
    id               BIGSERIAL PRIMARY KEY,
    run_key          TEXT NOT NULL,
    case_id          BIGINT NOT NULL,
    evidence_id      TEXT NOT NULL,
    kind             TEXT NOT NULL CHECK (kind IN ('TRACE', 'ACCOUNT_CHECK', 'STATEMENT', 'APPROVAL', 'FILE')),
    message_id       TEXT,
    info             TEXT,
    text             TEXT,
    file_name        TEXT,
    extracted_json   JSONB,
    received_city_at TIMESTAMPTZ,
    UNIQUE (run_key, case_id, evidence_id)
);

-- Added in S2 to S5 --------------------------------------------------------------------------------------------
ALTER TABLE llm_calls ADD COLUMN IF NOT EXISTS message_id TEXT;              -- so that a case can take over the cost of reading its message
CREATE INDEX IF NOT EXISTS llm_calls_hash_idx ON llm_calls (input_hash) WHERE status = 'ok';
ALTER TABLE official_documents ADD COLUMN IF NOT EXISTS issuer TEXT;
ALTER TABLE official_documents ADD COLUMN IF NOT EXISTS issued DATE;
ALTER TABLE cases ADD COLUMN IF NOT EXISTS kind TEXT;                        -- THEFT, RELEASE or REFUSAL: which plan decisions.py follows
ALTER TABLE cases ADD COLUMN IF NOT EXISTS state JSONB NOT NULL DEFAULT '{}';  -- the engine's own notes, not for the screens
ALTER TABLE cases ADD COLUMN IF NOT EXISTS opened_city_at TIMESTAMPTZ;
ALTER TABLE cases ADD COLUMN IF NOT EXISTS closed_city_at TIMESTAMPTZ;
ALTER TABLE case_steps ADD COLUMN IF NOT EXISTS step_key TEXT;                -- the same step is added only once
CREATE UNIQUE INDEX IF NOT EXISTS case_steps_key_idx ON case_steps (case_id, step_key);
ALTER TABLE case_messages ADD COLUMN IF NOT EXISTS reply TEXT;                -- our answer to a message that needed no case
ALTER TABLE case_messages ADD COLUMN IF NOT EXISTS replied_city_at TIMESTAMPTZ;
ALTER TABLE actions ADD COLUMN IF NOT EXISTS purpose TEXT NOT NULL DEFAULT '';  -- info of ASK_CALLER, basis of a freeze: see "Retry keys"
ALTER TABLE actions ADD COLUMN IF NOT EXISTS message_id TEXT;                 -- whom ASK_CALLER asks
ALTER TABLE actions ADD COLUMN IF NOT EXISTS lasts_minutes INT;               -- of a temporary freeze
CREATE INDEX IF NOT EXISTS actions_city_idx ON actions (run_key, city_action_id);
CREATE INDEX IF NOT EXISTS actions_case_idx ON actions (case_id);
CREATE INDEX IF NOT EXISTS case_messages_case_idx ON case_messages (case_id);
