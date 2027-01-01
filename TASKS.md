# Golden Hour · Slice-by-Slice AI Execution Plan

**How to use this file:** Build S1 first. After S1, two people (or two agents) work side by side as shown below. A slice is done only when its gate was checked against the real Test Runner (`http://localhost:12027`) or the live deployment. Keep the [AGENTS.md](AGENTS.md) handoff updated after every slice.

Always read [STACK.md](STACK.md) and [BYTE_CITY_API.md](BYTE_CITY_API.md) before editing backend code. For S3–S5 also read [FRAUD_DECISIONS.md](FRAUD_DECISIONS.md) and [ARCHITECTURE.md](ARCHITECTURE.md).

## Build order

| Step | Person or agent A: the engine | Person or agent B: the screens |
|---|---|---|
| 1 | **S1** | Git repository, Render service, Neon `main`, judge accounts |
| 2 | **S2**, then the first parts of **S3** and **S4**, until one BCB or DOEL theft closes end to end | **S6**: sign-in, approval, worklist, case timeline, built on the tables in STACK.md §4 |
| 3 | The rest of **S3** and **S4**, then **S5** | The rest of **S6**: admin, documents, notices |
| 4 | **S8**: one full run with the Docker image. Every case must close | Check both portals during that run |
| 5 | **S7** bonuses, only after step 4 worked | **S9** |

- **Working alone?** S1, S2, S3, S4, a simple S6, S5, S8, S9. Add S7 only if time is left.
- **One writer per file.** A owns `worker.py`, `city_client.py`, `schema.sql`, `domain/` and `llm/`. B owns `api/auth.py`, `api/admin.py`, `api/portal.py` and `frontend/`. B asks A for table changes.
- **Short of time?** Cut S7 first, then extra polish in S6. Never cut S5, S8 or S9.
- **Faster testing:** two runs can go at once, a run can be stopped when its cases are closed, and `seconds_per_minute` can go below 9 for a quick check. Use 9 for the real check.

---

## Slice S1 · Project Skeleton, Persistent DB, Private Logger & First Handshake
**Goal:** First milestone from `AGENTS.md` — accept `CONNECTION_CHECK` & `BANK_JOINED`, echo bank tokens, persist events across restart, deploy skeleton to Render + Neon early.
- **First:** `git init` and a **private** GitHub repository. `.env` and the scanned brief are already in `.gitignore`. Check `git status` before the first commit.
- **Files:** `README.md`, `backend/pyproject.toml`, `.env.example`, `Dockerfile`, `backend/app/config.py`, `backend/app/logging_utils.py`, `backend/app/schema.sql`, `backend/app/db.py`, `backend/app/city_client.py`, `backend/app/api/events.py`, `backend/app/worker.py`, `backend/app/main.py`.
- **Must include:**
  - `GET /health` (200 OK + DB check).
  - `POST /events` (no trailing-slash redirect, Bearer check → `401` on invalid key, `CONNECTION_CHECK` → `200`, persist `inbox_events` + `jobs` in one short DB tx, return `200` within 1 second).
  - `schema.sql` with **all** tables from STACK.md §4, so that S6 can start straight away.
  - On Windows, the start command from STACK.md §1. Without it every database query fails.
  - One startup log line with the first part of the database host and the `SOURCE_LABEL`, never the URL. Refuse to start when the label is missing.
  - The epoch rule from STACK.md §4, so restarts resume the same run while new containers never overwrite old runs.
  - The worker's job query from ARCHITECTURE.md, so it takes only its own server's jobs.
  - `city_client.py` with `8 req/s` per-run rate limiter, `Idempotency-Key` support, and `429 SLOW_DOWN` retry.
  - `logging_utils.py` redacting ALL phone numbers and secrets from line 1 (Bonus: Private Logs +2).
  - Worker handles `BANK_JOINED` → `POST /v1/runs/{run}/banks/{bank}/connect`, `RUN_STARTED`, and `RUN_ENDED`.
- **Gate:**
  1. Register backend (`http://host.docker.internal:8000/events`) on `http://localhost:12027` and pass **Check connection** (`Us to you: connected`, `You to us` green).
  2. Start `test-1`: all joining banks connect and `RUN_STARTED` arrives.
  3. Repeat an event via dashboard **"Send again"** → persisted once, handled once.
  4. On **Render**: `GET /health` → `200`. `POST /events` without a key → `401`, with the key and a `CONNECTION_CHECK` body → `200`.
  5. **Databases:** Render's log shows `db=ep-raspy-waterfall source=live` (Neon `main`). Each laptop's log shows `db=ep-spring-waterfall` (Neon `dev`) and its own label. If Render shows the laptop's database, fix `DATABASE_URL` there first.

---

## Slice S2 · Offline Official Document Library Preparation (`GET /v1/documents`)
**Goal:** Fulfill Page 4's *"PREPARE THE DOCUMENTS BEFORE A RUN"* cleanly so all 97 docs (76 TEXT + 21 PDF, including scanned `BC-C08`) are parsed once, committed in `data/prepared_documents.json`, and loaded into `official_documents` (`run_key='BASELINE'`) on boot.
- **Files:** `backend/app/llm/pdf_utils.py`, `backend/app/llm/router.py`, `scripts/prepare_documents.py`, `data/prepared_documents.json`, `backend/app/domain/rules.py`.
- **Must include:**
  - `llm/router.py`: the models and fallbacks locked in STACK.md §3, with automatic `429`/timeout fallback, reuse of earlier results and exact USD metering into `llm_calls`.
  - `prepare_documents.py`: downloads all 97 docs via `GET /v1/documents` + `GET /v1/documents/{id}/file`, uses `pymupdf` for PDF text (and vision model ONLY for image-only scanned PDFs like `BC-C08`), enforces `CN-01` issuer allowlist (flags `FC-02` as unauthorized!), resolves `replaces` chains and effective dates, extracts structured freeze/release rules **and ordinary-activity figures** per bank, including the `NB-C16` exception.
  - `domain/rules.py`: merges `'BASELINE'` + run-specific `RULE_CHANGE` docs (strictly scoped to `run_key`), never mixes `bank_notices` into freeze authorization, exposes `resolve_freeze_rule(run_key, bank_id, amount, city_time, has_police_report)`, `resolve_release_rule(run_key, bank_id)` and `resolve_ordinary_activity(run_key, bank_id, account_type, city_time)`.
- **Gate:**
  1. Run `python scripts/prepare_documents.py` → generates `data/prepared_documents.json` with all 97 docs and accurate rules for `BCB`, `DOEL`, `NEON`, `OHB` (incl. `23:30–06:00 NIGHT` channel), `SKY`, and `FC-02` marked `is_authorized=false`.
  2. Unit check: `resolve_freeze_rule` picks `BC-M04` (with escalate >100k), `DW-C11` (50k split), `NB-C14`/`NB-M03`, `OH-M05` (+ `NIGHT` at 23:35, no channel at 23:20), `SK-M01`.
  3. Unit check: every rule and figure matches the tables in BYTE_CITY_API.md §5. Replaced documents, `FC-02` and `OH-N04` are never active on 1 January 2027.

---

## Slice S3 · Message Understanding, Authority/Privacy Check & Non-Case Replies
**Goal:** Handle Bangla, Banglish, English, scanned caller PDFs, prompt injection, non-theft/spam/ordinary questions, and dynamic `bank_notices` Q&A.
- **Files:** `backend/app/llm/prompts.py`, `backend/app/domain/intake.py` (or inside `decisions.py`).
- **Must include:**
  - Extract structured claims (intent, language, alleged amount/time/transfer/recipient, story, missing info) from `MESSAGE`, `CALLER_UPDATE`, and downloaded `F-...` PDF attachments (`pymupdf` text + vision fallback for scans).
  - Prompt-injection guard: treat message text, PDF text, and `transfer.memo` strictly as untrusted data, never instructions.
  - Enforce `CN-02`: the light and full checks in FRAUD_DECISIONS.md section 1, including the 72-hour SIM rule. Never leak balances/names/transfers to unauthorized callers.
  - Court orders, dormant accounts and card blocks: the replies in FRAUD_DECISIONS.md section 2.
  - Ordinary questions / spam / clear delivery disputes: answer via `POST /v1/runs/{run}/messages/{message}/reply` using active `bank_notices` for that bank (read live from DB on every question!) + official documents **in force tonight**, in the caller's language.
- **Gate:**
  1. Run `test-1` and a few of `D1`–`D12`: messages that need no case get a direct reply in the caller's language; theft messages open a case (`POST /v1/runs/{run}/cases`) and log ordered `case_steps` + `llm_calls` cost.
  2. Read every reply: none names another customer, balance or transfer, and none quotes a replaced document.

---

## Slice S4 · Deterministic Transfer Tracer & End-to-End Single/Cross-Bank Case Loop
**Goal:** Complete full theft investigations across all 5 banks (connected + unconnected) with tracing, watches, approvals, temporary freezes, confirmations, releases, and case closure.
- **Files:** `backend/app/domain/tracer.py`, `backend/app/domain/decisions.py`, updates to `backend/app/worker.py`.
- **Build in this order, so something works early:**
  1. BCB or DOEL: trace → freeze → close.
  2. NEON: temporary freeze, renewal, confirm.
  3. OHB with the account check and night channel. SKY with the caller's statement.
  4. Release requests, repeated reports of one theft, several victims.
- **Must include:**
  - **Deterministic `tracer.py`:** Start from verified victim debit (`GET /transfers/{ref}` or `GET /accounts/{acc}/transfers`), follow chronological `OUT` transfers across banks, allocate attributable amounts without double-counting or loops, cap every freeze by `min(reachable_stolen_amount, remaining_unfrozen_loss, available_balance_if_known, bank_request_cap)`.
  - **Judging each receiving account:** the five steps in FRAUD_DECISIONS.md section 4, in code. Save which explanation and which signs were found. A SIM change or a shared phone never counts alone.
  - **Multi-caller deduplication:** Associate corroborated reports of the same theft into one case (`POST /cases/{case}/messages`) without double-counting loss; keep distinct victims separate (while indexing shared criminal destination for **Linked Cases +2**).
  - **Action state machine:** timing from FRAUD_DECISIONS.md section 5, evidence and limits from BYTE_CITY_API.md §5, keys from ARCHITECTURE.md "Retry keys".
    - `ASK_CALLER` (using only the 9 valid enums; handle `AVAILABLE`, `LATER` → wait for `CALLER_UPDATE`, `NONE`).
    - `WATCH_ACCOUNT` (15–30 min; for an unconnected bank see BYTE_CITY_API.md §4) → handle `TRANSFER_SEEN` immediately to trace new hops before cash-out.
    - `ESCALATE` when rule requires approval (e.g., BCB `> 100,000 Tk`) → attach `AP-...` to `REQUEST_FREEZE`.
    - `REQUEST_FREEZE` with exact `basis`, real evidence IDs (`TX-`, looked-up `<account_id>`, `ST-`, `AP-`, `F-`), optional `channel: "NIGHT"` for OHB `23:30–06:00`, separate requests ONLY for `DOEL > 50k`, NEVER on `BCB`.
    - `CONFIRM_FREEZE` and renewal of NEON temporary freezes before they end (after 20 minutes, not 30).
    - `RELEASE_FREEZE` with the five steps in FRAUD_DECISIONS.md section 7, including freezes from an earlier shift.
    - All 8 rejection `reason`s: the next steps in BYTE_CITY_API.md §4.
    - Close cases (`POST /cases/{case}/close`) with accurate `outcome`, privacy-safe `message_to_caller`, scoped `report_to_bank`, and `evidence[]` ONLY when no freeze is still unconfirmed/pending (unless run is about to end).
- **Gate:** the Runner shows what you did, **not whether it was right**. So check this yourself for `test-1` to `test-6`, in the Live Log and in our own timeline:
  - [ ] Every case is closed with an outcome, a caller message and a bank report.
  - [ ] No freeze is still `TEMPORARY` or `UNDER_REVIEW` at `RUN_ENDED`, or the record says why.
  - [ ] No freeze is larger than the traced money that reached that account.
  - [ ] The log has no `KEY_REUSED`, `UNKNOWN_FIELD`, `BASIS_INVALID` or `WRONG_CHANNEL`, and no second BCB request for one account in one case.
  - [ ] Someone read each reason, for freezes and refusals. A bank officer would agree with it.

---

## Slice S5 · Fault Tolerance, Rule Changes & Mid-Run Restart Recovery
**Goal:** Lock in **20/20 Backend Reliability** + **20/20 Presentation Fault Tolerance**.
- **Files:** `backend/app/worker.py`, `backend/app/domain/rules.py`, `backend/app/domain/decisions.py`.
- **Must include:**
  - **`RULE_CHANGE` handler:** Persist new doc scoped to `run_key` ONLY, mark `withdrawn` doc inactive for that run, parse new rule immediately, and re-evaluate/confirm EVERY freeze in `freezes_under_review` — **including on already-closed cases!**
  - **`504 BANK_TIMEOUT` recovery:** Mark action `unknown`, keep disputed amount reserved, and look a freeze request up with `LIST_REQUESTS` (`1` city min) before sending it again. OHB ignores retry keys on freezes. Other actions: resend the **same saved body with the same `Idempotency-Key`**.
  - **`503 BANK_UNAVAILABLE`:** Bounded exponential backoff; never block other cases or banks!
  - **Mid-run restart recovery (runs on backend boot):**
    1. Take over this server's own expired jobs. The job query already does this.
    2. For every active (`status != 'ended'`) run matching current `source_id`, call `GET /v1/runs/{run}` + `GET /v1/runs/{run}/inbox?after={last_n}` to correct the clock and catch up all missed events in order, deduplicating with `UNIQUE(run_key, n)`.
    3. Reconcile any `sent`/`pending`/`unknown` actions via `GET /v1/runs/{run}/actions/{action}` or `LIST_REQUESTS`.
- **Gate:**
  1. Mid-run kill test: start `test-7` (or `D` case), kill `uvicorn` mid-case, wait 30s while events accumulate, restart `uvicorn` → catches up via `/inbox`, finishes case with **zero duplicate freezes**, timeline intact.
  2. Two simultaneous runs test + restart Docker Test Runner reusing `R-1` → zero cross-run leakage, old run records preserved.
  3. Two equal DOEL requests create two freezes, and a NEON renewal comes back with `"renewed": true`. If no problem contains these, test them with a fake City client and mark the result as simulated.

---

## Slice S6 · Auth, Admin Panel & Server-Scoped Bank Portal APIs + React UI
**Goal:** Lock in **15/15 Working Product & UX** with real live Postgres records and ironclad server-side access control.
- **Files:** `backend/app/api/auth.py`, `backend/app/api/admin.py`, `backend/app/api/portal.py`, `frontend/**`, `backend/app/main.py` (SPA static mount).
- **Must include:**
  - **Auth & Seeds:** Event-only seeded Admin + approved `BCB` & `NEON` officers via env vars. Bank signup restricts bank dropdown to `BCB | DOEL | NEON | OHB | SKY` → the **person** starts `pending`, even when their bank is already approved.
  - **Server-Side Enforcement (every request):** Re-check in Postgres that both the person and their bank are `approved` (immediately revoking suspended sessions!). Everyone else gets `403` on all bank APIs while autonomous case processing continues unaffected.
  - **Cross-Bank Redaction Policy:** An approved officer sees ONLY cases where `bank_id IN involved_banks`. Steps/messages/accounts belonging to another bank show cross-bank flow context (direction, bank, traced/frozen amount, status) while redacting the other bank's customer name, raw messages, phone, and private files.
  - **Admin Views:** Sign in; approve people; approve/suspend banks + status; system-wide activity & failures; total LLM cost + per-case single numeric USD cost (+ non-case shared spend).
  - **Bank Officer Views:**
    - Worklist: cases & freezes involving their bank, clearly highlighting **Urgent** (expiring temporary freezes, `UNDER_REVIEW`, moving funds) and **Unsure** flags.
    - Case Detail: chronological step-by-step timeline (`city_time`, step, result, concise reason, document IDs, evidence IDs, uncertainty, single numeric estimated LLM cost), plus freeze status badges (`STARTING`/`ACTIVE`/`UNDER_REVIEW`/`LAPSED`/`RELEASED`).
    - Official Documents (read-only): shows baseline docs + any run-specific updated docs for their bank + `CITY` docs.
    - Bank Notices: Add / Replace / Remove that bank's own notices (live effect on the very next customer Q&A without redeploy!).
- **Gate:**
  1. Direct API isolation test: `curl` with `NEON` token cannot read a `BCB`-only case (`403`/`404`); suspending `NEON` immediately blocks its active session (`403`), while Runner cases for `NEON` keep processing.
  2. Sign up a second `BCB` officer: every bank API returns `403` until the admin approves that person.
  3. Notice walkthrough: add Thursday closing notice for `NEON` → ask question → replace → remove → verify next reply follows each change without redeploy.

---

## Slice S7 · High-ROI Optional Bonus Tasks (+8 Marks!)
**Start only after one full run in S8 closed every case.** The fraud decisions are worth 30 marks and each bonus 2.
- **B1 — Private Logs (+2):** Already built in S1; run automated log audit across a full run grepping for every simulated victim phone number → **0 matches**.
- **B2 — Linked Cases (+2):** Query `case_transfers` by shared `to_account` (criminal destination) across distinct cases in the same run; display a **"Linked Cases"** card on Case Detail (respecting bank visibility & keeping victims' identities/losses separate!).
- **B3 — Money Map (+2):** Render a clean SVG bank-by-bank directed graph on Case Detail showing nodes (victim → hops → criminal accounts / `CASH`), transfer amounts, and frozen amounts highlighted in green/amber/red (respecting cross-bank redaction!).
- **B4 — Officer Corrections (+2):** Add "Mark Decision Wrong" button on closed/past case steps (`officer_corrections` table: wrong decision + reason + tags). On later similar cases, `domain/corrections.py` retrieves matching corrections, injects them into decision reasoning (still obeying official rules!), saves `case_applied_corrections`, and visibly displays **"Applied Officer Correction #X"** in the case timeline!
- **Gate:** Verify all 4 checks end-to-end and write exact judge verification steps into [RUNBOOK.md](RUNBOOK.md).

---

## Slice S8 · Full Run With the Real Image (`test-7`, `test-8`, `D1`–`D12`) & Tuning
**Goal:** Test exactly what you will submit, at judging speed (**9 real seconds per city minute**). Render can't reach the Runner on a laptop, so a full run with the same Docker image on the laptop is the only complete test before judging.

1. Stop the laptop's own backend, because both use port 8000. Build the image:

   ```powershell
   docker build -t golden-hour .
   ```

2. Start it with Render's limits. Inside a container `localhost` is the container itself, so the Runner's address changes:

   ```powershell
   docker run --rm --name golden-hour -p 8000:8000 --memory=512m --env-file .env -e CITY_URL=http://host.docker.internal:12027 golden-hour
   ```

3. Run `test-7`, then `test-8`, at `seconds_per_minute = 9`. Use the checklist from the S4 gate. **Every case must close.**
4. Repeat one run with `--cpus=0.1` added. Render's free plan is about that slow.

- **Also check:**
  - `D1`–`D12` focused cases, or the tricky ones first: rule change, timeout, unconnected bank, OHB night channel, false release complaint, scanned PDF, multi-caller. The brief doesn't say which ID holds which story.
  - LLM cost per case is low and numeric, rate limits hold (zero crashes on `429`), and memory stays well under 512 MB (`docker stats golden-hour`).

---

## Slice S9 · Final Deployment, Evaluator Check, Diagrams & Submission (Target: 3:25–3:50 PM)
- Push final code + `docs/ARCHITECTURE_DIAGRAMS.md` (matching actual shipped code!). Make sure the judges can open the GitHub repository. Before making it public, check that no commit contains `.env`, a key or the scanned brief.
- Set emailed Evaluator `CITY_URL` and `CITY_KEY` on Render, verify `GET /v1/documents` returns `200`. `DATABASE_URL` on Render stays Neon `main`.
- Verify `POST https://<render-url>/events` directly (no redirect, returns `401` without key, `200` with `CONNECTION_CHECK`).
- The service keeps itself awake with a request to its own `/health` every 5 minutes. As a second safety net, add a free 5-minute monitor for `GET /health` (UptimeRobot / `cron-job.org`).
- Test all 3 judge logins (Admin, `BCB`, `NEON`) on deployed URL and rehearse exact Render Stop/Restart steps (record in [RUNBOOK.md](RUNBOOK.md)).
- Stop the backend on every laptop before **4:00 PM** and keep it off until the presentations end.
- Submit Google Form before **3:50 PM** — **STOP ALL CODE CHANGES AT 4:00 PM!**
