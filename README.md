# Golden Hour

**Autonomous fraud investigation for five fictional banks**

RUET CSE Fest 2K27 · Byte City · Mission 02

[Open the portal](https://golden-hour-stcc.onrender.com/) · [Check service health](https://golden-hour-stcc.onrender.com/health) · [Architecture diagrams](docs/ARCHITECTURE_DIAGRAMS.md) · [Test evidence](TEST_PLAN.md#evidence-register) · [Operations](RUNBOOK.md)

Golden Hour investigates a reported theft before the money leaves the banking system. It checks who is asking, follows transfers across **BCB, DOEL, NEON, OHB and SKY**, and asks banks to protect only the supported amount still within reach. A case proceeds automatically, even when every officer is offline.

| Interface | What to expect |
| --- | --- |
| [Officer and administrator sign-in](https://golden-hour-stcc.onrender.com/) | Use the event credentials supplied privately to judges. |
| `POST https://golden-hour-stcc.onrender.com/events` | Authenticated City delivery. Use the exact path without a trailing slash. Opening it in a browser sends GET and returns 405. |
| [GET /health](https://golden-hour-stcc.onrender.com/health) | Checks the service and its database connection. |

## Architecture

A single Docker image serves the React application and runs FastAPI with six asynchronous workers. Neon Postgres holds the event inbox, work queue and case history, so a process restart can resume an investigation.

```mermaid
flowchart TD
    City["Byte City · five banks"] -->|Authenticated events| Door["FastAPI · POST /events"]
    Door -->|Commit before acknowledgement| Inbox[("Postgres · inbox and jobs")]
    Inbox -->|Claim with a lease| Workers["Six async workers"]
    Workers --> Engine["Case engine"]
    Engine <-->|Extract claims and read scans| Models["Gemini and Groq"]
    Rules["Official documents and run updates"] --> Engine
    Engine -->|Verify, trace and decide| Actions["City API client"]
    Actions -->|Lookups, holds, releases and replies| City
    Engine <-->|Save decisions and reconcile results| Ledger[("Postgres · case history and costs")]
    Ledger --> Access["FastAPI · role and bank checks"]
    Access --> Bank["Officer portal"]
    Access --> Admin["Admin portal"]
    Bank -->|Bank notices| FAQ["Customer questions only"]
    FAQ --> Actions
```

[Detailed flows](docs/ARCHITECTURE_DIAGRAMS.md) cover case decisions, restart recovery, data visibility and officer corrections.

### How a case moves

1. **Receive and deduplicate.** Save the event and its job together. The source, City run ID and epoch distinguish separate runs even when the City reuses an ID.
2. **Establish authority.** Read Bangla, Banglish and English messages, PDFs and scans. Check claims against bank records before disclosing information or acting.
3. **Trace the loss.** Follow splits and onward payments. Account for legitimate activity, prior reservations and funds that already moved. A shared destination is a lead, never proof of wrongdoing.
4. **Apply the current rule.** Check the relevant official document, evidence, approval requirements and city-time deadline. Program logic controls amounts and permissions. A bank can require approval through its API without waiting for a portal user.
5. **Reconcile and explain.** Look up uncertain requests before resending. Reassess temporary holds and policy changes, release mistaken holds and record the outcome, evidence, reply and estimated model cost.

See [fraud decisions](FRAUD_DECISIONS.md), [delivery and recovery](ARCHITECTURE.md) and the [City API contract](BYTE_CITY_API.md).

## Inspect a case

| Role | Walkthrough |
| --- | --- |
| Officer | Open **Worklist**, filter by **Urgent** or **Unsure**, then select a case. Follow the timeline and money map. Compare each request with the recorded freeze status. |
| Officer | Open **Documents** for read-only City and bank rules. **Notices** affect ordinary customer answers only. A correction on a closed case can trigger another check in a later similar case. |
| Administrator | Use **People** and **Banks** to manage access. Review **Activity** and **Failures**, then open **Model cost** to reconcile case estimates and shared spend. |

The server checks both officer and bank approval on every protected request. Case membership and step visibility are separate checks. Messages and file evidence remain scoped to the receiving bank. Suspending portal access leaves autonomous processing running. See [portal policy](PORTALS.md).

## Run locally

Use [uv](https://docs.astral.sh/uv/), Python 3.11, Node.js 24 and a development Postgres database. Run the following from the repository root in PowerShell.

```powershell
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

Set the City connection, development database URL, unique `SOURCE_LABEL`, model credentials, `JWT_SECRET` and three judge account pairs in the private file. Use Neon **dev** locally. Only Render uses **main**. Keep all credentials out of source control.

```powershell
Set-Location frontend
npm ci
npm run build
Set-Location ../backend
uv sync --locked
uv run uvicorn app.main:app --host 0.0.0.0 --port 8001 --reload --loop asyncio:SelectorEventLoop
```

Open [the local portal](http://127.0.0.1:8001/). Keep the selector loop on Windows for the async database driver. The first start creates the tables and missing judge accounts. For frontend development, run `npm run dev` in a separate terminal under `frontend/`. The Vite proxy targets port 8001.

### Docker

Stop the local server first. From the repository root, build and run the image with the same resource limits used in the competition rehearsal.

```powershell
docker build -t golden-hour .
docker run --rm --name golden-hour --memory=512m --cpus=0.1 -p 8001:8001 --env-file .env -e PORT=8001 -e CITY_URL=http://host.docker.internal:12027 golden-hour
```

This example assumes the practice City is running on the host. Configure its callback as `http://host.docker.internal:8001/events`. See [Runner setup](BYTE_CITY_API.md) and [deployment and restart instructions](RUNBOOK.md) for the separate environments.

## Verification

Run checks from `backend/`. The database-backed suites require development credentials. Run the portal suites during an idle development window because the isolation test briefly suspends NEON portal access.

| Scope | Command |
| --- | --- |
| Delivery, retries and private logging | `uv run python tests/test_s1.py` |
| Official rules and document updates | `uv run python tests/test_rules.py` |
| Message and file handling | `uv run python tests/test_intake.py` |
| Transfer attribution and recipient checks | `uv run python tests/test_tracer.py` |
| Theft, restart, clock drift, policy changes and corrections | `uv run python tests/test_cases.py` |
| Portal access and redaction on port 8001 | `uv run python tests/test_s6.py` |
| Linked cases, feedback and log checks on port 8001 | `uv run python tests/test_s7.py` |
| Read-only audit of completed runs | `uv run python tests/test_s8.py` to list runs, then supply `--event` and `--cases` |

**Recorded rehearsal results.** Both full practice problems closed all 14 cases at nine real seconds per city minute. The faster repeat closed all 14 with matching outcomes and active amounts. These are local Runner results. See the [evidence register](TEST_PLAN.md#evidence-register) for the tested conditions, failure scenarios and coverage limits.

## Repository guide

| Path | Responsibility |
| --- | --- |
| [backend/app/api](backend/app/api) | Event intake, signed sessions, administration and officer access |
| [backend/app/domain](backend/app/domain) | Case lifecycle, bank rules, transfer tracing, decisions and corrections |
| [backend/app/worker.py](backend/app/worker.py) · [schema.sql](backend/app/schema.sql) | Durable scheduling, job leases and persistence |
| [backend/app/llm](backend/app/llm) | Structured extraction, fallback providers and cost estimates |
| [frontend/src](frontend/src) | React, TypeScript and Tailwind portal views |
| [data](data) · [document preparation](scripts/prepare_documents.py) | Baseline library of 97 official documents |
| [backend/tests](backend/tests) | Standalone checks and run audits |

[Requirements](PRD.md) · [Technical stack](STACK.md) · [Implementation plan](TASKS.md) · [Team handoff](AGENTS.md)
