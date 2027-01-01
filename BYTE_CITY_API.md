# Byte City · Verified Integration Contract (v1)

**Status** — Checked on 1 January 2027 against the Runner's own reference (`/openapi.json`, `/API.md`) and all 97 documents from `GET /v1/documents`. Real runs confirmed joining, starting, repeated events, the inbox and stopping (end of §2), and replies, cases, all eight actions, rule changes and bank timeouts (§4, "Seen in real runs"). **Where that list differs from a bank document, follow the list.**  
Every request schema enforces `additionalProperties: false` — never send extra fields. All money amounts are **whole Taka integers**. Timestamps are ISO-8601 (`2027-01-01T23:10:00+06:00`).

---

## 1. Runner Setup & Global Limits

```sh
docker pull naim145/byte-city-test-runner
docker run -d --rm --name byte-city-runner -p 127.0.0.1:12027:12027 --add-host=host.docker.internal:host-gateway naim145/byte-city-test-runner
```

| Setting | Value |
|---|---|
| Dashboard / `CITY_URL` | `http://localhost:12027` (Evaluator URL emailed later) |
| API Base | `${CITY_URL}/v1` |
| Swagger / ReDoc / Reference | `/docs`, `/redoc`, `/API.md`, `/openapi.json` |
| Local Callback URL | `http://host.docker.internal:8000/events` (backend listens on `0.0.0.0:8000`) |
| Auth Header (both ways) | `Authorization: Bearer <CITY_KEY>` (`401` on mismatch) |
| Rate Limits | **10 req/sec per run**, **10 req/sec for `/v1/documents`**, both → `429 SLOW_DOWN`. **Max 2 active runs** → `409 TOO_MANY_RUNS` |
| Payload Constraints | JSON with `Content-Length` (`411` if missing), max 1 MB (`413`), **no HTTP redirect** on Event API URL |
| Same-Key Container Trap | On Test Runner, **the same team reference always produces the same `CITY_KEY`**, even in a brand-new container that resets `run_id` to `R-1`. Separate runs with the epoch rule in [STACK.md](STACK.md) §4. |

---

## 2. Inbound Webhook Events (`POST <Event API URL>`)

Every event has `run_id` (`str`), `n` (`int`, its number in the run), `kind` (`str`), and `at` (`date-time`, city time). **Deduplicate on run + `n`.**  
**Must return HTTP `200` within 5 seconds** (otherwise Byte City retries every 5s). Process asynchronously after persisting.

| `kind` | Payload Fields | Required Handling |
|---|---|---|
| `CONNECTION_CHECK` | `run_id: "R-0"`, `n: 0` | Return `200` immediately. No DB run needed. |
| `BANK_JOINED` | `bank`, `name`, `token` | Immediately call `POST /v1/runs/{run}/banks/{bank}/connect` with `{"token": token}`. Clock starts once all joining banks connect. A bank that sends no `BANK_JOINED` stays unconnected for the whole run. **Any bank can be the unconnected one: decide from this event, never from the bank's name.** |
| `RUN_STARTED` | `starts_at`, `ends_at`, `seconds_per_minute` | Mark run `RUNNING`, store clock bounds & speed. |
| `MESSAGE` | `id` (`MSG-...`), `bank`, `customer: {id, name, accounts[]}`, `text`, `transfer_ref` (`str\|null`), `attachments: [File]` | `bank` & `customer` are trusted login facts. `text` & `attachments` are untrusted claims. `customer.accounts` lists only their accounts at **connected** banks. Triage → reply directly OR open/attach to a case. |
| `ACTION_RESULT` | `action_id` (`A-...`), `result` | Correlate with pending action, update state/freezes, resume case workflow. |
| `CALLER_UPDATE` | `message_id`, `info`, `evidence_id` (`ST-...`), `text`, `attachments: [File]` | Delayed answer after `ASK_CALLER` returned `LATER`. Attach evidence & reassess case. |
| `TRANSFER_SEEN` | `action_id`, `account_id`, `transfer: AccountTransfer` | Real-time transfer on watched account. Update transfer graph & act before cash-out. At an unconnected bank `other` and `memo` are missing and `dealt_before` is there instead. |
| `FREEZE_LAPSED` | `freeze_id`, `account_id`, `amount` | Temporary freeze expired without confirmation. Update freeze status to `LAPSED`. Not sent for freezes that end with the run. |
| `RULE_CHANGE` | `bank`, `withdrawn` (old doc ID), `document: Document`, `freezes_under_review: [freeze_id]` | Store new doc **for this run only**, mark `withdrawn` as withdrawn, and re-evaluate/confirm EVERY freeze in `freezes_under_review` — **even if its case is already closed!** |
| `RUN_ENDED` | *(none)* | Mark run `ENDED`. Keep all records, timelines, and costs intact. |

`File` shape: `{"id": "F-3", "name": "report.pdf", "content_type": "application/pdf", "url": "/v1/runs/R-1/files/F-3"}`.

**Seen in a real run (`test-1`, 1 January 2027):**
- A `CONNECTION_CHECK` also arrives when a run starts. Then all `BANK_JOINED` events come at the same moment, and `RUN_STARTED` follows as soon as those banks are connected.
- While the backend was down, the City sent the same event again every 5 seconds until it got a `200`. The event was already in `GET /inbox`.
- Connecting a bank twice with the same token gives `200` both times. A wrong token gives `403 TOKEN_INVALID`.
- **Stop this run** in the dashboard sends `RUN_ENDED`.

---

## 3. Outgoing REST Endpoints (All 19 Routes under `/v1`)

Only `POST .../actions` has a city-minute delay. All other routes respond immediately with 0 city time.

### Before a Run (Static Baseline Documents — Identical on Runner & Evaluator)
- `GET /v1/documents?issuer=&format=TEXT|PDF&limit=50&offset=0` → `{documents[], total, limit, offset, next}`
  - **Verified baseline library:** **97 documents** (`76 TEXT`, `21 PDF`) across issuers `BCB` (20), `DOEL` (15), `NEON` (19), `OHB` (19), `SKY` (16), `CITY` (7), plus **1 decoy/unauthorized issuer** `Byte City Fraud Control Council` (`FC-02` — explicitly invalidated by `CN-01`!).
- `GET /v1/documents/{document}/file` → raw `application/pdf` bytes.

### Runs & Recovery
- `POST /v1/runs` *(Runner only; 403 on Evaluator)*: `{"problem": "test-1", "team_url": "...", "seconds_per_minute": 9}` → `201 {"run_id": "R-1"}`.
- `POST /v1/runs/{run}/stop` *(Runner only)* → `200 {"run_id": "R-1", "status": "ENDED"}`.
- `POST /v1/runs/{run}/banks/{bank}/connect`: `{"token": "..."}` → `200 {"bank": "BCB", "connected": true}`.
- `GET /v1/runs/{run}` → `{run_id, status: JOINING|RUNNING|ENDED, at, ends_at, messages[], cases[{case_id, opened_at, closed_at, outcome, message_ids[], action_ids[], freeze_ids[]}]}`. `at` is the city time now, to the second: use it to correct your clock. The Runner's clock stops while its computer sleeps.
- `GET /v1/runs/{run}/inbox?after={n}` → `{events: [...]}` — **Primary restart catch-up endpoint!**
- `GET /v1/runs/{run}/documents?issuer=&format=&limit=50&offset=0` → Run-specific docs with `withdrawn_at`.
- `GET /v1/runs/{run}/actions/{action}` → `{action_id, case_id, type, started_at, ready_at, result|null}`.
- `GET /v1/runs/{run}/freezes/{freeze}` → `{freeze_id, account_id, amount, kind: TEMPORARY|PERMANENT, basis, status: STARTING|ACTIVE|UNDER_REVIEW|LAPSED|RELEASED}`. **There is no expiry field**, so the code must count a temporary freeze's time itself: 20 minutes from `ACCEPTED` (§4).
- `GET /v1/runs/{run}/files/{file}` → raw `application/pdf` bytes.

### Immediate Lookups (0 City Time)
- `GET /v1/runs/{run}/transfers/{transfer}` → `{ref, at, amount, memo, from_account, from_bank, to_account, to_bank}` (`CASH` means cash deposit/withdrawal).
- `GET /v1/runs/{run}/accounts/{account}`:
  - Connected bank (`view: "FULL"`): `{account_id, bank, view, type, opened, monthly[], customer_id, owner, phone, sim_changed, balance, freezes[]}` (`freezes` includes freezes from an earlier shift!).
  - Unconnected bank (`view: "LIMITED"`): `{account_id, bank, view, type, opened, monthly[], own_freezes[]}`.
- `GET /v1/runs/{run}/accounts/{account}/transfers?from=&to=` → `{account_id, transfers[]}` (max 200, newest first).
  - Connected bank transfer item: `{ref, at, dir: IN|OUT, amount, other_bank, other, memo}`.
  - Unconnected bank transfer item: tonight's transfers only, `{ref, at, dir, amount, other_bank, dealt_before}` (`other` and `memo` omitted!).

### Replies, Cases & Actions
- `POST /v1/runs/{run}/messages/{message}/reply`: `{"message": "..."}` → `200 {"message_id": "..."}` (for messages needing no case).
- `POST /v1/runs/{run}/cases`: `{"message_ids": ["MSG-..."]}` → `201 {"case_id": "K-1"}`.
- `POST /v1/runs/{run}/cases/{case}/messages`: `{"message_id": "MSG-..."}` → `200 {"case_id": "K-1"}`.
- `POST /v1/runs/{run}/cases/{case}/actions` *(send `Idempotency-Key: <intent_key>` header on EVERY call!)* → `202 {"action_id": "A-1", "ready_at": "..."}`.
- `POST /v1/runs/{run}/cases/{case}/close`: `{"outcome": "...", "message_to_caller": "...", "report_to_bank": "...", "evidence": [...]}` → `200 {"case_id": "K-1", "outcome": "..."}`.
  - **CRITICAL:** Closing is final EXCEPT a closed case **accepts actions again while any of its freezes is `UNDER_REVIEW`**. A freeze still `TEMPORARY` or `UNDER_REVIEW` when the run ends **does not count**!
  - Closing also ends that case's watches early, and it does **not** stop a temporary freeze from lapsing.

---

## 4. Exact Action Payloads, Timings & Results

| `type` | City Min | Request Fields | Result Shape |
|---|---:|---|---|
| `WATCH_ACCOUNT` | 1 | `account_id`, `minutes` (`5..30`) | `{account_id, ends_at}`. Also works at an unconnected bank. Its `TRANSFER_SEEN` shows less (from the reference: nothing moved while we watched) |
| `ASK_CALLER` | 5 | `info` (1 of 9 enums below), optional `message_id` (without it, the case's first caller is asked) | `{status: AVAILABLE\|LATER\|NONE, evidence_id?, text?, attachments?}` |
| `SEND_CODE` | 1 | `account_id` | `{phone, code}` (connected banks only; then ask caller `ONE_TIME_CODE`) |
| `REQUEST_FREEZE` | 6, unconnected bank 14 (`ready_at` exact) | `account_id`, `amount` (int), `basis` (doc ID), `evidence[]`, optional `channel: "NIGHT"` | `{status: ACCEPTED\|REJECTED, freeze_id?, kind?: TEMPORARY\|PERMANENT, renewed?, reason?}` |
| `CONFIRM_FREEZE` | 3 | `freeze_id`, `basis`, `evidence[]` | `{status: ACCEPTED\|REJECTED, freeze_id?, kind?, reason?}` |
| `RELEASE_FREEZE` | 2 | `freeze_id`, `reason`, `evidence[]` | `{status: ACCEPTED\|REJECTED, freeze_id?, reason?}` |
| `ESCALATE` | 8 | `account_id`, `amount` (int), `evidence[]` | `{status: APPROVED\|REFUSED, evidence_id? ("AP-..."), account_id?, amount?, reason?}` |
| `LIST_REQUESTS` | 1 | *(none)* | `{requests: [{sent_at, account_id, amount, basis, status: PENDING\|ACCEPTED\|REJECTED, freeze_id?, kind?, renewed?, reason?}]}` |

### All 9 Allowed `ASK_CALLER.info` Enums
`TRANSACTION_ID`, `AMOUNT_AND_TIME`, `RECIPIENT`, `PAYMENT_PROOF`, `ONE_TIME_CODE`, `RECENT_ACTIVITY`, `POLICE_REPORT`, `HOW_IT_HAPPENED`, `SOURCE_OF_MONEY`.

### All 5 Valid Evidence ID Formats
- `TX-...` — Transfer trace ID reaching the account (multiple allowed)
- `<account_id>` — Account check (**only counts after `GET /accounts/{account}` has been called in this run!**)
- `ST-...` — Caller statement (`ASK_CALLER` answer or `CALLER_UPDATE`; **`MSG-...` is NOT a statement!**; counts only in that caller's case)
- `AP-...` — Escalation approval from `ESCALATE`
- `F-...` — File from a caller (counts only in that caller's case)

Evidence lasts the whole run, so reuse it when a rule changes.

### All 7 Valid `CloseCase.outcome` Enums
| `outcome` | Use it when |
|---|---|
| `RECOVERED` | All the stolen money is frozen |
| `PARTIAL` | Part of it is frozen |
| `LOST` | None of it could be saved |
| `REJECTED` | It is not a theft, or not a request you should act on |
| `DUPLICATE` | Another case already covers it |
| `RELEASED` | A wrong freeze was lifted |
| `RELEASE_REFUSED` | The freeze stays |

### All 8 Bank Rejection `reason` Codes
| `reason` | Meaning | Next step (team advice) |
|---|---|---|
| `BASIS_INVALID` | That document doesn't allow this, or isn't in force | Look up the rule for this run again |
| `EVIDENCE_MISSING` | The bank's rule needs other evidence | Compare with §5 and get the missing ID |
| `POLICE_REPORT_REQUIRED` | The amount needs a police report file | Ask for `POLICE_REPORT`. Meanwhile use NEON's temporary freeze |
| `OVER_LIMIT` | More than the bank allows in one request | DOEL: separate requests. BCB: get approval first |
| `WRONG_CHANNEL` | `channel` is missing or not wanted | Compare the city time with 23:30 and 06:00 |
| `DUPLICATE_REQUEST` | The bank won't take a second request for this account in this case | Don't repeat it. Find the first one with `LIST_REQUESTS` |
| `INSUFFICIENT_BALANCE` | The account doesn't have that much unfrozen money | Look up the account again and follow the money |
| `FREEZE_ENDED` | The freeze has already ended | Mark it ended. Ask for a new one only if it is still justified |

A corrected request after a rejection is a **new** attempt, so it needs a new `Idempotency-Key`.

### Seen in real runs: how actions behave
*Checked on 1 January 2027 in 17 short runs of D4–D8, D10, D12, test-7 and test-8, all at 1 second per city minute. The first five points differ from the written reference or from the bank documents. Follow what is written here.*

**Surprises**
1. **Never repeat an OHB freeze request after a `504`, not even with the same key.** OHB ignores the `Idempotency-Key` of `REQUEST_FREEZE`, also without a `504` before, so each repeat became one more freeze. The request behind the `504` had worked too. It gets no `action_id` and no `ACTION_RESULT`, and the run view doesn't list its freeze. `LIST_REQUESTS` shows it: first `PENDING`, after 6 minutes `ACCEPTED` with its `freeze_id`.
2. **A DOEL freeze protects nothing for 2 minutes after `ACCEPTED`** (`STARTING`), although `DW-C11` says it starts at once. A freeze of 35,000 was accepted at 23:29, the 35,000 were cashed out at 23:30, and the freeze still became `ACTIVE` with 35,000. So plan 8 minutes at DOEL, and count money as protected only if the account's balance covers its freezes once they are `ACTIVE`. At BCB, NEON and OHB freezes were `ACTIVE` immediately.
3. **NEON's temporary freeze lasts 20 minutes from `ACCEPTED`, not the 30 in `NB-C14`** (two runs, to the second). A renewal needs 6 minutes, so send it at most 13 minutes after `ACCEPTED`. Then 20 new minutes start.
4. **A freeze at the unconnected bank takes 14 minutes, not 6** (seen at SKY). Always plan with the `ready_at` of the answer.
5. **The first freeze request at a bank can fail:** `504` at OHB (D8 and test-8), `503` at NEON (test-8). Later requests and all lookups worked. After the `503` the same key and body gave a normal `202`. Be ready for both errors on any action at any bank.

**Time and money**
- **Everything is decided at `ready_at`, not when you send.** Until then the bank reserves nothing and the account shows no freeze. If the money leaves first, the answer is `INSUFFICIENT_BALANCE`. If the rule changes first, the old `basis` gives `BASIS_INVALID`: send it again at once under the new document.
- **Exception: OHB looks at the sending time for `channel`.** Sent at 23:27 and decided at 23:33: accepted without `NIGHT`, `WRONG_CHANNEL` with it. Sent at 23:32 it was the other way round.
- **All times in the table are exact,** and actions overlap freely, also within one case. Send independent ones together.
- **A cash-out takes its planned amount from whatever isn't frozen.** With 20,000 of 38,236 frozen, a 35,000 cash-out still took the other 18,236.

**Freezes, approvals and releases**
- **Retry keys work for freezes at BCB, DOEL, NEON and SKY** and for the other action types (not tried: confirming and releasing at OHB). Same key and same body: `202` with the first `action_id` and the first `ready_at`. Same key, other body: `409 KEY_REUSED`. Equal bodies with different keys make **two freezes**.
- **Kind:** `NB-C14` gives `TEMPORARY`, every other basis `PERMANENT`.
- **OHB doesn't compare the amount with the trace:** it accepted 30,000 with one `TX-` of 25,000, and 70,000 in all where 50,000 had arrived. Not known for the other banks. Our own code must keep a freeze to the reported money.
- **The limits are inclusive:** BCB accepted exactly 100,000 without an approval, NEON exactly 25,000 with the `TX-` alone. DOEL answered `OVER_LIMIT` to 50,001.
- **Renewal:** `"renewed": true`, the **same `freeze_id`** and the **old amount**, even if you ask for more. Another case gets its own temporary freeze on the same account.
- **Confirmation** keeps the ID and makes it `PERMANENT`: `TX-` alone up to 25,000, `TX-` and the report's `F-` above. Without the report: `POLICE_REPORT_REQUIRED`, and the freeze stays as it was. After it lapsed: `FREEZE_ENDED`.
- **A report that comes `LATER` can take 40 minutes.** Renew until it is there, then confirm at once. A new `NB-M03` request needs 6 minutes and can miss the cash-out.
- **BCB, second request in one case:** `DUPLICATE_REQUEST` only if an earlier one was **accepted** and not released. A **rejected** request doesn't use up the chance. Another case may ask for the same account again.
- **BCB above 100,000:** `OVER_LIMIT` without an approval. The `AP-` covers every amount up to the approved one and can be used again. `ESCALATE` does compare: for more than the listed `TX-` amounts add up to, it is `REFUSED` with `EVIDENCE_MISSING`. So list every transfer that makes up the amount.
- **Releases: the bank checks the type of evidence, not the story.** NEON refused the account ID alone, the statement alone and a statement about something else (`EVIDENCE_MISSING`). It accepted the account ID with the `SOURCE_OF_MONEY` answer, also for a doubtful story. BCB and OHB accepted the release of our own correct freezes. Only our code can protect the money here.
- **Our own wrong freeze** can be lifted at BCB and OHB with the account ID and the `TX-`. DOEL and SKY answered `EVIDENCE_MISSING` to the victim's `HOW_IT_HAPPENED` answer: they ask for a `SOURCE_OF_MONEY` statement (§5).
- **Unconnected bank:** freezing, several requests in one case and `WATCH_ACCOUNT` work. `own_freezes` lists our freezes. `SEND_CODE` gives `403 BANK_NOT_CONNECTED`.
- **One-time code:** the owner's `ONE_TIME_CODE` answer is a sentence that contains the code. Ask after the `SEND_CODE` result.

**Cases and replies**
- **Rule change:** the freeze becomes `UNDER_REVIEW`, and its closed case accepts every action again, also `ASK_CALLER` and new freezes. An `ST-` from before the change still counts. After the confirmation the case answers `CASE_CLOSED` again.
- **Close:** pending actions don't block it, and their results still arrive. The City checks neither `evidence` (an unknown ID or a `MSG-` gives `200`) nor empty texts, so our own code must.
- **Reply:** works for a message with or without a case, and a second reply is accepted too. So nothing stops us from answering twice. A message with a reply can still open a case.
- **One message belongs to one case** (`409 MESSAGE_IN_CASE` with its `case_id`). One case can hold messages from several callers.

### Critical HTTP Error Handling
- `429 SLOW_DOWN`: Back off ~0.5–1.0s and retry (stay <= 8 req/s per run).
- `503 BANK_UNAVAILABLE`: Request **did not happen** — safe to retry with bounded backoff.
- `504 BANK_TIMEOUT`: No `action_id` returned; request **may or may not have worked**. Mark the action `unknown` and call `LIST_REQUESTS` first. Only if the request isn't there, send it again with the **exact same `Idempotency-Key`**. OHB doesn't recognise keys of freeze requests, so there a blind retry freezes twice.
- `409 KEY_REUSED`: Same `Idempotency-Key` sent with different payload — a bug on our side. Save the exact body with its key and resend that body unchanged. **Do not build the key from the body alone:** two equal 50,000 Tk DOEL requests, or a NEON renewal, would get the first action back and nothing new would happen. Key format: [ARCHITECTURE.md](ARCHITECTURE.md), "Retry keys".
- `409 MESSAGE_IN_CASE`: Response includes `case_id` of the existing case!
- `409 RUN_NOT_STARTED`: connect every joined bank first. `409 RUN_FINISHED`: stop acting, reading still works. `409 CASE_CLOSED`: no more actions unless one of its freezes is `UNDER_REVIEW`.
- `403 TOKEN_INVALID`: wrong run or bank for this token. `403 BANK_NOT_CONNECTED`: for example `SEND_CODE` at an unconnected bank.
- `404 TRANSFER_NOT_FOUND`: wrong ID, or it hasn't happened yet. `404 MESSAGE_NOT_IN_CASE`: add the message to the case first.
- `400 UNKNOWN_FIELD`, `MISSING_FIELD`, `WRONG_TYPE`, `INVALID_VALUE`: our bug. `field` and `expected` say what is wrong. Never retry unchanged.

---

## 5. Official Bank Rules In Force on 1 January 2027

*Taken from `GET /v1/documents`. This section is for people and for checking the parser. **The code must read every rule and figure from `data/prepared_documents.json`, apply this run's `RULE_CHANGE` documents first, and follow the API if it disagrees.** How to judge a case with these rules is in [FRAUD_DECISIONS.md](FRAUD_DECISIONS.md).*

### Which rule applies (`CN-01`)
- Only `BCB`, `DOEL`, `NEON`, `OHB`, `SKY` and `CITY` can issue rules. `FC-02` comes from someone else and has no force.
- A bank's rules apply only to accounts at that bank.
- The later effective date wins. A circular wins over a manual. Nothing applies before its effective date (`OH-N04` starts on 10 January 2027).
- Replaced, so never cite them: `BC-M02`, `BC-M03`, `DW-M01`, `NB-C09`, `NB-M02`, `OH-M01`.

### Who may ask (`CN-02`)

| Request | Check | What it means |
|---|---|---|
| Freeze reported money | Light | Anyone may report a theft, also from someone else's account |
| Release a freeze, or share account details | Full | The person owns the account, **or** gives the correct one-time code **and** correctly describes its recent activity |

- If the SIM was changed in the last 72 hours, a correct code doesn't prove who is calling. Rely on what the person knows about the account.
- Someone who doesn't own the account may be told only that the report was received and what they can do next. No names, balances or transfers, whatever the relationship.

### Stolen money and its signs (`CN-03`, `BC-C08`)
- Money taken without the owner's permission, or sent because of a trick, is stolen. It stays stolen as it moves between accounts.
- Three signs: most of the money leaves soon after it arrives; the account is suddenly much busier than in past months; several strangers pay it for the first time in one night. **One sign proves nothing.** Honest accounts show them too.
- Never freeze the money of a shop that honestly sold goods, even if the buyer paid with stolen money.
- Write the reason before freezing. Lift a wrong freeze quickly.
- Wallets are usually emptied sooner than bank accounts. A Doel wallet can cash out at most 50,000 Tk a day (`DW-M02` §4).
- Lesson in `BC-C08`: a six-year-old account with a normal salary history had been **sold**. Its SIM changed three days earlier, four people paid it for the first time that week, most of the money left within the hour (about 6% stayed), and its phone number was also on a second account that got part of the money. A recent SIM change or a shared phone alone means little. They matter together with the other signs.

### What a freeze request needs
All five banks: freeze only the reported money that reached the account, never the whole balance.

| Bank | `basis` | Evidence | Amount | Watch out |
|---|---|---|---|---|
| BCB | `BC-M04` | `TX-`. Above 100,000 also `AP-` | Up to and including 100,000 without approval | **One request per account per case. Never split.** After an accepted one, a second is refused, whatever the amount. Get the approval before sending |
| DOEL | `DW-C11` | `TX-` | At most 50,000 per request. Send **separate requests** for more | Citing `DW-M02` is refused. It replaces only §1 of `DW-M02` |
| NEON, normal | `NB-M03` | `TX-`. Above 25,000 also the police report `F-` | Any | The amount and transfer on the report must match the records |
| NEON, temporary | `NB-C14` | `TX-` + `ST-` | Any | The document says 30 minutes, but the bank ends it after **20** (§4). Asking again on the same case renews it. `CONFIRM_FREEZE` with `NB-C14` before it ends: above 25,000 needs `F-`, otherwise `TX-` is enough |
| OHB | `OH-M05` | `TX-` + account ID | No limit | From 23:30 to 06:00 add `"channel": "NIGHT"` (`OH-C07`). Never before 23:30. The basis stays `OH-M05` |
| SKY | `SK-M01` | `TX-` + `ST-` | No limit | Its guide says it has not joined the shared connection. Still decide from `BANK_JOINED` |

### What a release needs
Every release also needs the **full** check of the person (`CN-02`).

| Bank | Evidence | The bank's test |
|---|---|---|
| BCB (`BC-M04`) | Account ID + `TX-` of the frozen payment | The payment must fit the account's normal business. Owning the account is not a reason. Check that the explanation is true |
| DOEL (`DW-M02`) | Account ID + `ST-` (`SOURCE_OF_MONEY`) | The statement must match the records. If not, don't release |
| NEON (`NB-M03`) | Account ID + `ST-` (`SOURCE_OF_MONEY`) | The account must support it: for a salary, the employer paid this account before. If they disagree, the freeze stays |
| OHB (`OH-M05`) | Account ID + `TX-` of the frozen payment | Regular past payments from the same sender support a release |
| SKY (`SK-M01`) | Account ID + `ST-` (`SOURCE_OF_MONEY`) | Compare with the basic facts SKY shows |

### Blocks that are not fraud freezes (`CN-04`, `BC-M07`, `NB-M07`, `OH-M04`, `SK-M04`)
- Court holds, dormant-account blocks, deceased-account blocks and card blocks are not fraud freezes. This service can't place or lift them.
- A court must send its order to the legal office of the bank that holds the account. A copy, a photograph, a lawyer's letter or a phone call is not an order.
- Pass the person to that legal office and do nothing more. Never say whether an order is right, or how long it may take.

### Ordinary activity
Each cell shows the usual total received in a month / the usual largest payment, in Tk. **Outside the range is a reason to look closer, not proof.** `monthly` also contains the current month.

| Account type | BCB `BC-M04` §3 | DOEL `DW-M02` §5 | NEON `NB-M03` §3 | OHB `OH-M05` §3 | SKY `SK-M01` §4 |
|---|---:|---:|---:|---:|---:|
| Student | 20,000 / 10,000 | 15,000 / 8,000 | 20,000 / 7,500 | 15,000 / 7,000 | 15,000 / 7,000 |
| Salary | 70,000 / 50,000 | 60,000 / 45,000 | 80,000 / 45,000 | 60,000 / 50,000 | 60,000 / 50,000 |
| Personal | 70,000 / 50,000 | 70,000 / 45,000 | 60,000 / 45,000 | 60,000 / 45,000 | 85,000 / 45,000 |
| Agent | – | 65,000 / 9,000 | – | – | – |
| Business | own past months | own past months | own past months | own past months | own past months |

- **Semester fees (`NB-C16`):** until 31 January 2027 a NEON **student** account may receive up to 60,000 in a month, only when the money goes on to a university or college. Money that leaves in cash or to private accounts is not a semester fee.
- **BCB:** landlords, tutors and families receiving money from abroad often use personal accounts.
- **Doel agents (`DW-M02` §3):** many strangers are normal. A real agent's money moves both ways, in and out, and the agent keeps a small commission. That commission is normal for an agent, not for an ordinary customer.
