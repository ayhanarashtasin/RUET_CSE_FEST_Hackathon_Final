# Golden Hour · Architecture and recovery

**Proposed design** — A single deployable application with an event route, durable background worker, City adapter and web views backed by one persistent relational database. Split processes if the hosting platform requires it. Use a host where the worker can run throughout judging. One monorepo is required. The stack is open.

## Why this shape

A synchronous handler can wait on a model longer than the five-second delivery window. An in-memory queue can lose acknowledged events on restart. A database-backed inbox and work queue allow fast acknowledgement and recovery without operating several services in six hours. The tradeoff is that database contention or downtime can affect every component. Keep receipt transactions short and monitor pending work.

```mermaid
flowchart TD
    City["Byte City"] -->|Events and results| API["Authenticate and receive"]
    API -->|Short transaction| DB[("Durable records")]
    API -->|200 after receipt| City
    DB -->|Claim due work| Worker["Case worker"]
    Worker -->|Extract claims| Model["Language and PDF model"]
    Model -->|Structured observations| Worker
    Worker -->|Validate authority and evidence| Policy["Decision checks"]
    Policy -->|Persist decision and intent| DB
    DB -->|Pending requests| Sender["City adapter"]
    Sender -->|Lookups and actions| City
    DB --> Views["Server-scoped views"]
    Views --> Admin["Admin"]
    Views --> Bank["Bank officer"]
```

This diagram is a proposal. Match it to the actual build before presenting it. Use [BYTE_CITY_API.md](BYTE_CITY_API.md) for verified wire details.

## Scope and state

Use the run key `source_id:city_run_id:e{epoch}` from [STACK.md](STACK.md) §4. It separates the Evaluator from the local Runner and a fresh Runner container from the old one. It stays the same when only the backend restarts. Never clear history on seeing `R-1`. Allow two active runs, each with its own clock, tokens, work and document revisions.

| Record group | Minimum useful state |
|---|---|
| Run and bank connection | Local identity, City run ID, source instance, current clock, lifecycle, connected banks and protected token references |
| Inbox and work | Run key, documented event identity, receipt time, processing state, attempt, next due time, claim expiry and replay progress |
| Case and participants | City case reference, local status, caller IDs, linked messages, relevant banks, disputed transfer and outcome |
| Evidence and funds | Source IDs, separately recorded claims and verified facts, transfer edges, traced amount, reservations and confirmed holds |
| Official rules | Immutable base records, issuer, document version, effective dates, supersession and changes indexed by run |
| Actions | Unique logical intent, request reference, bank, amount, evidence, policy version, current result, deadline and next check |
| Audit and cost | Ordered step, city and receipt times, reason, uncertainty, outcome, allowed audience, model usage, price basis and estimated cost |
| Portal | Role, bank membership, approval state and separate versioned bank notices |

These are internal design fields. Match external IDs to the real API. Do not assume names or types beyond the brief. Store money as whole Taka in `BIGINT`, never as a decimal or a float.

## Process one delivery safely

1. Verify the City credential and envelope. Deduplicate using the actual stable event identity scoped to the run. Persist the inbox entry and work together. A duplicate already stored gets the same prompt acknowledgement. Do not acknowledge a lost write as durable.
2. Return HTTP 200 immediately after receipt. No model, OCR or bank round trip belongs in the acknowledgement path.
3. Let a worker claim due work with a recoverable lease, and only its own server's work (see below). Keep distinct cases moving independently. Serialize changes to a shared case or disputed amount. Recheck state when a slow model or lookup returns.
4. Save the decision, its reasons and a unique outgoing intent in one transaction before dispatch. Use distinct intents for a new justified request, confirmation or release (see "Retry keys"). Never depend on event deduplication alone to prevent duplicate actions.
5. A successful submission can still be pending. Correlate the delayed result, apply it once, update reservations and append an audit step. Retain a result arriving before its local request reference is available for later reconciliation.
6. Prioritize approaching expiries, rule changes, unresolved writes and moving funds. Schedule work by each run's City time. Respect variable Runner speed. Close cases before the fixed end where possible. Preserve unresolved work honestly when time expires.

## Retry keys

When a bank sees an `Idempotency-Key` again, it gives back the **first** action and does nothing new. So a retry needs the same key, and a new request needs a different one.

`key = sha256("{run_key}|{case}|{action_type}|{target}|{purpose}|part{part}|gen{generation}")`

| Field | Meaning |
|---|---|
| `target` | The account, freeze or message the action is about |
| `purpose` | `info` for `ASK_CALLER`, `basis` for a freeze or a confirm, otherwise empty |
| `part` | 1, 2, 3… for separate DOEL requests. Otherwise 1 |
| `generation` | Starts at 0. It is the number of earlier attempts with the same fields that already got a **definite** result, accepted or rejected |

| Situation | Key |
|---|---|
| `503`, `429` or no connection: it did not happen | **Same key and the same saved body**, at once |
| `504`, a dropped connection, or a restart before the answer was saved: it may have happened | `REQUEST_FREEZE`: look it up with `LIST_REQUESTS` first, and send it again (same key, same body) only if it isn't there. Everything else: same key and same body |
| The bank answered `REJECTED` and the corrected request is justified | Next generation |
| Renewing a NEON temporary freeze, or confirming again after a rule change | Next generation |
| Asking the same question again, a new watch after the old one ended, another `LIST_REQUESTS` | Next generation |
| The second and third DOEL request for one wallet | Same generation, next `part` |

Save the row with its key, generation and exact JSON body **before** sending, and always resend that saved body. The unique key in the database also stops a repeated event or a second worker from creating the same request twice.

## Which jobs a worker may take

A worker takes only jobs of its own `source_id`. Render and every laptop have a different `SOURCE_LABEL` ([STACK.md](STACK.md) §1), so their `source_id` differs and they can't run each other's work. This query was tested on the `dev` database on 1 January: it took only its own jobs and picked up an expired one again.

```sql
UPDATE jobs SET status='running', attempts=attempts+1, lease_until=now()+interval '60 seconds'
WHERE id = (
  SELECT id FROM jobs
  WHERE starts_with(run_key, %(source_id)s || ':')
    AND due_at <= now()
    AND (status='queued' OR (status='running' AND lease_until < now()))
  ORDER BY priority, due_at
  LIMIT 1
  FOR UPDATE SKIP LOCKED)
RETURNING *;
```

- Change one case at a time. So each case has **one job row** (`dedupe_key = {run_key}:case:{case_id}`), and every event only saves its facts and sets that job to due now. `advance(case_id)` then compares what should be in place with what is, starts what is missing and returns when to look again. It can run as often as you like.
- An event can arrive while its case is being worked on. Then the job is `queued` again at once, and finishing the pass changes it only if it is still `running`. So no wake-up gets lost.
- Poll for jobs. `LISTEN` and session locks don't work, because the database address goes through Neon's connection pool.

## City clock

`city_now = clock_city_at + (real_now - clock_real_at) × 60 / seconds_per_minute`

- Save `clock_city_at` and `clock_real_at` when `RUN_STARTED` arrives. Compare them with `at` from `GET /v1/runs/{run}` after a restart and then every 15 seconds while a case is worked on. Correct a difference of more than one city minute. The City's clock can stop while ours goes on: a closed laptop lid once put ours 21 minutes ahead, and two thefts were lost because of it.
- Save every deadline as a city time. Convert it to real time only to schedule the job. The speed differs per run.
- Use the city time, never the computer's clock, for the 23:30 rule at OHB and for the 20 minutes of a temporary NEON freeze.

## Recovery decisions

| Failure | Response |
|---|---|
| No bank reply after an action | Mark status unknown. Keep the amount reserved. Look a freeze request up with `LIST_REQUESTS` before sending it again. Send other actions again with the same key and body. Explain any remaining uncertainty. |
| Definite rejection | Record the reason. Refresh the applicable document, evidence or approval. Correct the request only if conditions now justify it, with the next generation of the key. |
| Bank unavailable | Continue unrelated work. Use bounded retries for safe reads within the remaining time. Avoid a retry loop that blocks the run. |
| Restart before or after dispatch | Restore source identity, expire abandoned work leases, resume durable jobs, reconcile uncertain writes, recover missed City events and deduplicate overlap with live deliveries. |
| Several callers | Link by corroborated incident identifiers. Preserve caller-specific access. Keep independent victims' cases distinct even when they share a destination. |
| Model timeout or quota | Continue deterministic work with verified facts, limit retries, record degraded capability and avoid unsupported actions or claims. |

A local transaction cannot guarantee that a remote action happened exactly once. Demonstrate how the system handles the gap between dispatch and recording the response.

## Explainability and cost

Use the model for understanding multilingual claims and scans. Keep permissions, amount accounting, expiry checks and action validation in code. Prepare reusable documents once. Meter each model attempt, including retries. For token-priced calls, multiply each input and output count by its matching unit rate, then add other billed inputs where applicable. Sum per case into one numeric estimate with currency and expose a consistent aggregate. Identify shared or non-case spend separately. Record concise evidence-based reasons and limitations, never private model reasoning or credentials.
