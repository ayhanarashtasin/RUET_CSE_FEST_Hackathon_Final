# Golden Hour · Locked Technical Stack & Schema

**Purpose** — Single source of truth for stack, hosting, LLM routing, database schema, repo layout, and logging rules. All AI agents (Codex, Claude, Antigravity) must follow this file exactly so parallel/sequential sessions never drift.

> **Important:** External Byte City request/response schemas and bank rules come ONLY from [BYTE_CITY_API.md](BYTE_CITY_API.md) and `data/prepared_documents.json` after inspecting the live Test Runner. Never guess external field names.

---

## 1. Locked Runtime & Framework Choices

Verified local toolchain: **Python 3.11.17 (`uv`)**, **Node v24.14.0 (`npm 11.9.0`)**, **Docker 29.6.1**.

| Layer | Locked Choice | Rationale |
|---|---|---|
| **Backend + Worker** | **Python 3.11 (`uv`) · FastAPI · `uvicorn` · `httpx` (async)** | Single process: `POST /events` persists and returns `200 OK` within 1 second (the City's limit is 5); `asyncio` background worker runs inside FastAPI `lifespan`. One service to deploy, stop, and restart. |
| **PDF & Scanned Images** | **`pymupdf` (`fitz`)** | Extracts selectable text and renders scanned PDF pages to PNG in ~5 lines with zero external OS binaries on Windows or Linux Docker. |
| **Database & Queue** | **Neon Postgres (Free) · `psycopg[binary]` + `psycopg_pool`** | Survives every Render stop/restart. Handles durable event inbox, crash-safe job leases (`FOR UPDATE SKIP LOCKED`), audit timeline, and portal state with zero Redis dependency. Never use local SQLite in production. |
| **Frontend** | **React + Vite + TypeScript + Tailwind CSS** | Built into `frontend/dist/` and served directly by FastAPI (single URL, zero CORS issues). Vite dev server proxies `/api` and `/events` to `localhost:8000`. |
| **Hosting** | **Render Free Web Service + Neon Postgres Free + a request to its own public `/health` every 5 minutes (`stay_awake()` in `worker.py`)**. Choose Render's **Singapore** region, next to the database | 512 MB RAM ceiling — do NOT add PyTorch, Tesseract, or heavy local ML packages. These requests prevent Render's 15-minute spin-down during the evaluation after 4:00 PM and the Top-10 presentation. A free monitor at UptimeRobot or `cron-job.org` is a useful second safety net, because a stopped service can't wake itself. |

### Two databases, so laptops and the live server never mix
Neon project `golden-hour-bytecity` has two branches, each with its own tables and jobs:

| Branch | Used by | Database host starts with |
|---|---|---|
| `main` | **Render only** | `ep-raspy-waterfall` |
| `dev` | Every laptop, also when it runs the Docker image | `ep-spring-waterfall` |

- **Never copy a laptop's `DATABASE_URL` to Render.** At startup, log one line with the first part of the database host and the label, never the URL. Render must show `db=ep-raspy-waterfall source=live`, a laptop `db=ep-spring-waterfall source=laptop1`.
- **Every computer needs its own `SOURCE_LABEL`** in `.env`: `live` on Render, then `laptop1`, `laptop2` and so on. All laptops share `dev` and the same `CITY_KEY`, so without different labels two laptops would take each other's jobs. The app must refuse to start when the label is missing. Never change it on Render during judging.
- `schema.sql` runs at every start, so Render updates `main` by itself. `CREATE TABLE IF NOT EXISTS` does not add a new column to an existing table. Use `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` for that.

### Starting the backend on Windows
Without the `--loop` option every database query fails on Windows with a `PoolTimeout`, because psycopg can't use uvicorn's default loop there. Run this from `backend/`:

```powershell
uv run uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload --loop asyncio:SelectorEventLoop
```

Tested on a team laptop with uvicorn 0.58.0 and psycopg 3.3.11, with and without `--reload`. In the Docker image, listen on `${PORT:-8000}`, because Render sets `PORT`.

---

## 2. Locked Monorepo Layout

```text
/
├── AGENTS.md, PRD.md, BYTE_CITY_API.md, ARCHITECTURE.md, FRAUD_DECISIONS.md, PORTALS.md, TEST_PLAN.md, RUNBOOK.md
├── STACK.md                           # This locked blueprint
├── TASKS.md                           # Slice-by-slice build plan
├── README.md                          # What it is, how to run it, how to check it (judges read this first)
├── Dockerfile                         # Multi-stage: Node builds frontend/dist -> Python 3.11 slim runs FastAPI
├── .env.example                       # Required env vars (NEVER commit .env or real keys)
├── docs/
│   └── ARCHITECTURE_DIAGRAMS.md       # Final diagrams committed before 4:00 PM
├── data/
│   └── prepared_documents.json        # Offline pre-parsed baseline official bank docs (from GET /v1/documents)
├── scripts/
│   └── prepare_documents.py           # One-shot script to fetch GET /v1/documents & build data/prepared_documents.json
├── backend/
│   ├── pyproject.toml
│   ├── app/
│   │   ├── main.py                    # FastAPI app, lifespan worker, /health, static SPA mount
│   │   ├── config.py                  # Settings + automatic source_id
│   │   ├── db.py                      # psycopg_pool + schema.sql bootstrap + seed judge accounts
│   │   ├── schema.sql                 # Idempotent Postgres DDL
│   │   ├── logging_utils.py           # Allowlisted structured logger with phone & secret redaction (Bonus: Private logs)
│   │   ├── city_client.py             # Typed Byte City /v1 client + Bearer auth + bounded timeouts
│   │   ├── worker.py                  # Lease-based async worker loop, priority scheduler, restart recovery
│   │   ├── llm/
│   │   │   ├── router.py              # Multi-provider Gemini + Groq router, 429 fallback, exact USD metering
│   │   │   ├── pdf_utils.py           # PyMuPDF text extract + PNG rasterizer
│   │   │   └── prompts.py             # Prompt-injection-hardened extraction, Bangla/Banglish, notice Q&A
│   │   ├── domain/
│   │   │   ├── rules.py               # Baseline docs + per-run rule overrides; portal notices strictly separated
│   │   │   ├── tracer.py              # Deterministic transfer graph + non-double-counted disputed bounds
│   │   │   ├── decisions.py           # Authority check, evidence validation, action planning, freeze/confirm/release
│   │   │   └── corrections.py         # Bonus: Officer corrections retrieval & application
│   │   └── api/
│   │       ├── events.py              # POST /events (exact route, no redirect, Bearer check, persist, then 200)
│   │       ├── auth.py                # Password hashing (scrypt/bcrypt) + signed session/JWT + live DB status check
│   │       ├── admin.py               # Admin panel APIs (banks approve/suspend, activity, failures, costs)
│   │       └── portal.py              # Bank-scoped Officer APIs (cases, timeline, redaction, docs, notices, money map, corrections)
│   └── tests/                         # Small runnable self-checks per slice
└── frontend/
    ├── package.json
    ├── vite.config.ts
    └── src/
        ├── lib/api.ts
        └── pages/                     # Login, Register, AdminPanel, OfficerWorklist, CaseDetail (+ MoneyMap), OfficialDocs, BankNotices
```

---

## 3. Free Multi-Provider LLM Router & Cost Metering

### Routing Policy (Deterministic First)
1. **0 LLM calls** for: bank token handshakes, event deduplication, transfer graph tracing, balance/disputed-amount bounds, bank rule threshold/evidence checks, expiry scheduling, and retries.
2. **Offline baseline doc prep**: `scripts/prepare_documents.py` parses the static `GET /v1/documents` library once into `data/prepared_documents.json`. Runtime uses the same single-doc parser ONLY when a mid-run rule-change event arrives.
3. **One list of models for every question, tried in order** (`MODELS` in `backend/app/llm/router.py`, measured with the team's keys on 1 January, 12:20 PM). On a `429`, an error, a timeout or an answer that doesn't fit the schema, the next one is asked:
   `gemini-3.1-flash-lite` → `gemini-3.5-flash-lite` → Groq `qwen/qwen3.8-27b` → Groq `openai/gpt-oss-120b` → `gemini-2.5-flash`.
   - Scanned PDFs go only to the Gemini models (native `application/pdf`). All three read the scanned SMS of a practice problem correctly.
   - **Groq allows only 100 requests a day for each model** and 8,000 tokens a minute, so it can only help out. Gemini's free limit counts for the whole project: laptops and Render share it, and it starts again at 2 PM local time.
   - `gemini-2.5-flash-lite` no longer works for new keys (`404`).
   - The model only reads: it turns a message, an answer, a scan or a changed rule into JSON, checked with Pydantic. Tracing, signs, amounts, evidence and deadlines are plain code. **If no model answers, simple rules in code read the text**, and the case goes on.
4. **Reuse results:** before a call, look in `llm_calls` for a successful row with the same `input_hash` (model + prompt version + input). Repeated test runs then use no quota. Log the reuse as its own row with cost 0.

### Standardized USD Cost Table (Recorded in `llm_calls`, Summed per Case)
Even when running on free-tier API keys, meter every call using published standard USD per 1M tokens so each case has one honest numeric cost estimate:

| Provider | Model | Input USD / 1M tokens | Output USD / 1M tokens |
|---|---|---:|---:|
| `google` | `gemini-2.5-flash` | 0.30 | 2.50 |
| `google` | `gemini-3.1-flash-lite` | 0.25 | 1.50 |
| `google` | `gemini-3.5-flash-lite` | 0.30 | 2.50 |
| `groq` | `qwen/qwen3.8-27b` | 0.29 | 0.59 |
| `groq` | `openai/gpt-oss-120b` | 0.15 | 0.75 |

- Log every attempt (including retries/fallbacks) into `llm_calls`.
- Case total = `SUM(cost_usd)` for that `case_id` (stored/refreshed on `cases.estimated_llm_cost_usd`).
- Non-case calls (standalone spam/FAQ replies, mid-run rule-change parsing) store `case_id = NULL` and appear separately in Admin totals so total spend reconciles cleanly.

---

## 4. Core Postgres Schema (`backend/app/schema.sql`)

### Automatic `R-1` Collision & Restart Safety
> **Verified Runner Trap (`/API.md`):** On Test Runner, reusing the same team reference gives the **same `CITY_KEY`**, even inside a brand-new Docker container that resets `run_id` to `R-1`!

Therefore compute `source_id = sha256(f"{CITY_URL.rstrip('/')}|{CITY_KEY}|{SOURCE_LABEL}").hexdigest()[:12]`, and key each run as:
`run_key = f"{source_id}:{city_run_id}:e{epoch}"`
- **`BANK_JOINED`**: compare it with the newest epoch of this `city_run_id`, **before** the duplicate check.
  - Same bank, same token → that epoch. It is a repeated event.
  - Same bank, different token → a new container. Start a new epoch.
  - Bank not seen in that epoch yet → that epoch while it is still `joining` and has no event with this `n` yet, otherwise a new one. A used `n` means that the container was replaced before that run started.
- **Every other event** belongs to the newest epoch.
- Only then deduplicate on `(run_key, n)`. The other way round, a new container's first events look like duplicates of the old run, their tokens are lost and the clock never starts.
- Several banks join at the same moment, so do this in one transaction with `pg_advisory_xact_lock` on `source_id:city_run_id`.
- A backend restart changes nothing, because the tokens stay the same. Old records are never touched.
- `source_id` contains `CITY_URL` and `SOURCE_LABEL`. Changing either one, for example the URL from `localhost` to `host.docker.internal`, makes a new source. Let a run finish first.

### Exact Byte City Wire Guardrails (From Verified `BYTE_CITY_API.md`)
- All amounts are **whole Taka integers** (`BIGINT` / `int`), never floats.
- Always pass `Idempotency-Key: <intent_key>` on every `POST /v1/runs/{run}/cases/{case}/actions` call. Its format is in [ARCHITECTURE.md](ARCHITECTURE.md), "Retry keys".
- Client-side rate limiter in `city_client.py`: cap at **8 req/sec per run** (and 8 req/sec for `/v1/documents`) + automatic backoff retry on `429 SLOW_DOWN`.
- Always send the full JSON body (`json=...` in `httpx`) so `Content-Length` is set (avoids `411 LENGTH_REQUIRED`). For actions, send the saved `request_body` itself (`content=...` with `Content-Type: application/json`), so that a retry is identical.
- Never ignore `RULE_CHANGE` for already-closed cases: Byte City re-opens action acceptance on closed cases while any freeze is `UNDER_REVIEW`, and temporary/under-review freezes at `RUN_ENDED` do not count!

### Tables (Aligned with Core + All 4 Optional Bonus Tasks)
1. **`runs`**: `run_key TEXT PK`, `source_id`, `city_run_id`, `epoch INT`, `city_url`, `status` (`joining|running|ended`), `starts_at`, `ends_at`, `seconds_per_minute INT`, `clock_city_at TIMESTAMPTZ`, `clock_real_at TIMESTAMPTZ`, `connected_banks JSONB`, `bank_tokens_meta JSONB` (a hash of each bank's token), `last_n INT`, `created_at`, `updated_at`, `UNIQUE(source_id, city_run_id, epoch)`.
2. **`inbox_events`**: `id BIGSERIAL PK`, `run_key`, `n INT` (the event's number), `kind`, `city_time`, `payload JSONB`, `received_at`, `status` (`queued|processing|done|failed`), `UNIQUE(run_key, n)`.
3. **`jobs`**: `id BIGSERIAL PK`, `run_key`, `case_id`, `job_type`, `dedupe_key UNIQUE` (starts with `run_key`, so runs never block each other), `priority INT`, `due_at TIMESTAMPTZ`, `due_city_at TIMESTAMPTZ`, `lease_until TIMESTAMPTZ`, `attempts INT`, `max_attempts INT`, `status` (`queued|running|done|failed|dead`), `payload JSONB`, `last_error TEXT`, `updated_at`.
4. **`cases`**: `id BIGSERIAL PK`, `run_key`, `city_case_id`, `status` (`open|closed`), `outcome`, `primary_bank_id`, `involved_banks JSONB`, `disputed_amount BIGINT`, `is_urgent BOOLEAN`, `has_uncertainty BOOLEAN`, `uncertainty_note TEXT`, `summary TEXT`, `caller_reply TEXT`, `bank_report JSONB`, `estimated_llm_cost_usd NUMERIC(12,6) DEFAULT 0`, `created_at`, `closed_at`, `updated_at`.
5. **`case_messages`**: `id BIGSERIAL PK`, `run_key`, `case_id`, `message_id` (`MSG-...`), `customer_id`, `bank_id`, `language`, `raw_text`, `extracted_claims JSONB`, `attachments JSONB`, `city_time`, `created_at`, `UNIQUE(run_key, message_id)`.
6. **`case_transfers`**: `id BIGSERIAL PK`, `run_key`, `case_id`, `transfer_id`, `from_account`, `from_bank`, `to_account`, `to_bank`, `amount BIGINT`, `attributed_amount BIGINT`, `city_time`, `plausibility_reason`, `raw_json JSONB`, `UNIQUE(run_key, case_id, transfer_id)`. *(Index on `(run_key, to_account)` directly powers **Linked Cases (+2)** and edges power **Money Map (+2)**!)*
7. **`actions`**: `id BIGSERIAL PK`, `run_key`, `case_id`, `intent_key TEXT UNIQUE`, `part INT`, `generation INT`, `action_type`, `bank_id`, `account_id`, `freeze_id`, `amount BIGINT`, `doc_id`, `doc_version`, `evidence_ids JSONB`, `request_body TEXT` (the exact body, saved before sending), `city_action_id`, `status` (`queued|sent|pending|unknown|succeeded|rejected`), `rejection_reason`, `started_city_at`, `ready_city_at`, `response_json JSONB`, `created_at`, `updated_at`.
8. **`case_steps`**: `id BIGSERIAL PK`, `run_key`, `case_id`, `seq INT`, `city_time`, `wall_time`, `step_type`, `bank_id`, `title`, `reason`, `uncertainty`, `doc_refs JSONB`, `evidence_refs JSONB`, `action_id`, `result_status`, `visible_banks JSONB`. *(Chronological officer timeline with server-enforced bank scoping.)*
9. **`official_documents`**: `id BIGSERIAL PK`, `run_key` (`'BASELINE'` or specific `run_key`), `doc_id`, `bank_id`, `title`, `language`, `effective_from`, `supersedes_doc_id`, `is_active BOOLEAN`, `is_authorized BOOLEAN`, `withdrawn_at`, `source_format`, `raw_text TEXT`, `parsed_rules JSONB`, `UNIQUE(run_key, doc_id)`.
10. **`bank_notices`**: `id BIGSERIAL PK`, `bank_id` (`BCB|DOEL|NEON|OHB|SKY`), `title`, `content TEXT`, `is_active BOOLEAN`, `updated_by BIGINT`, `created_at`, `updated_at`. *(Strictly separate from `official_documents`; NEVER read by freeze logic.)*
11. **`llm_calls`**: `id BIGSERIAL PK`, `run_key`, `case_id`, `provider`, `model`, `purpose`, `input_tokens INT`, `output_tokens INT`, `cost_usd NUMERIC(12,6)`, `latency_ms INT`, `status`, `error_code`, `input_hash`, `response_json JSONB`, `created_at`.
12. **`bank_portal_status`**: `bank_id TEXT PK` (`BCB|DOEL|NEON|OHB|SKY`), `status TEXT` (`pending|approved|suspended`), `updated_at`.
13. **`users`**: `id BIGSERIAL PK`, `email TEXT UNIQUE`, `password_hash TEXT`, `role TEXT` (`admin|officer`), `bank_id TEXT`, `status TEXT` (`pending|approved|suspended`), `created_at`. *(The admin approves each person. Otherwise anyone who signs up under an already approved bank gets straight in.)*
14. **`officer_corrections`** *(Bonus +2)*: `id BIGSERIAL PK`, `source_case_id`, `bank_id`, `officer_user_id`, `pattern_tags JSONB`, `wrong_decision TEXT`, `correction_note TEXT`, `created_at` + **`case_applied_corrections`** (`case_id`, `correction_id`, `how_applied TEXT`).
15. **`freezes`**: `id BIGSERIAL PK`, `run_key`, `freeze_id` (`FZ-...`), `case_id` (empty for an earlier shift's freeze), `action_id`, `bank_id`, `account_id`, `amount BIGINT`, `kind` (`TEMPORARY|PERMANENT`), `status` (`STARTING|ACTIVE|UNDER_REVIEW|LAPSED|RELEASED`), `basis_doc_id`, `started_city_at`, `expires_city_at`, `updated_at`, `UNIQUE(run_key, freeze_id)`. *(Needed for `RULE_CHANGE.freezes_under_review`, the 30-minute deadline and the officer's worklist.)*
16. **`evidence`**: `id BIGSERIAL PK`, `run_key`, `case_id`, `evidence_id`, `kind` (`TRACE|ACCOUNT_CHECK|STATEMENT|APPROVAL|FILE`), `message_id`, `info`, `text`, `file_name`, `extracted_json JSONB`, `received_city_at`, `UNIQUE(run_key, case_id, evidence_id)`. *(Statements and files count only in that caller's case.)*

---

## 5. Non-Negotiable Engineering Guardrails

1. **Private Logs from Line 1 (Bonus +2):** All backend modules MUST log exclusively via `logging_utils.py`. Never log raw payloads, customer messages, account details, bearer tokens, or API keys. Every log line passes through a regex scrubber redacting phone numbers (`_PHONE` in `logging_utils.py`, which also catches `01712-345678`, the City's `01XXX-220871` and Bangla digits), plus any key matching `phone|mobile|msisdn|contact|token|key|secret|password|auth`.
2. **Exact `/events` Route Without Redirects:** Register `POST /events` directly (never redirect `/events` → `/events/`). Validate `Authorization: Bearer <CITY_KEY>`, return `401` on mismatch, persist to `inbox_events` + `jobs` in one short transaction, and return `200` immediately.
3. **Strict Bank Portal Scoping (Server-Side):** On every request, every officer API checks in Postgres that **both** the person's `users.status` and their bank's `bank_portal_status.status` are `approved` (revoking suspended sessions immediately). Bank signup restricts selection to `BCB`, `DOEL`, `NEON`, `OHB`, `SKY`. Official documents endpoint returns both `'BASELINE'` and active per-run updated docs read-only.
4. **Judge Seed Accounts:** On boot, idempotently ensure 1 Admin + approved `BCB` & `NEON` officer accounts exist from env vars (`SEED_ADMIN_EMAIL/PASSWORD`, `SEED_BCB_EMAIL/PASSWORD`, `SEED_NEON_EMAIL/PASSWORD`) with event-only passwords — never hardcoded in git.
5. **Required Environment Variables (`.env.example`):**
   - `DATABASE_URL` (Neon: branch `dev` on laptops, branch `main` on Render)
   - `CITY_URL`, `CITY_KEY`
   - `SOURCE_LABEL` (required, different on every computer: `live` on Render)
   - `GROQ_API_KEY`, `GEMINI_API_KEY` (also accept `GOOGLE_API_KEY` alias in `config.py`)
   - `JWT_SECRET`
   - `SEED_ADMIN_EMAIL`, `SEED_ADMIN_PASSWORD`, `SEED_BCB_EMAIL`, `SEED_BCB_PASSWORD`, `SEED_NEON_EMAIL`, `SEED_NEON_PASSWORD`
