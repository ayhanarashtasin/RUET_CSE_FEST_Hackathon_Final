# Golden Hour · Acceptance and failure tests

**Status** — This file says what each check has to show. What was really run, and with which result, is in the [evidence register](#evidence-register). A check that isn't mentioned there was not run on its own. Mark a check passed only when you can point to observed evidence. Identify simulated tests, local Runner runs and deployment checks separately.

## Test order for a six-hour build

1. Use **Check connection** and `test-1` for the first complete event, reply and durable record. Look at the dashboard's requests and events.
2. Use `D1` through `D12` for focused cases and `test-1` through `test-6` for small problems. Record their observed content. The printed brief does not map any ID to a scenario.
3. Run `test-7` and `test-8` for full problems. Test at **9 real seconds per city minute** before submission. Allow roughly 11 minutes per run and time to inspect records. Exercise simultaneous runs and a restart.
4. When a fault cannot be reproduced on demand, use isolated tests of your own adapter or worker with fictional data. Never change, inspect or interfere with the Runner or Evaluator internals.
5. Verify deployment separately. Only organizers initiate Evaluator problems. A local success is not proof of a live pass.

## Required behavior

| ID | Exercise | Pass condition | Brief |
|---|---|---|---|
| T01 | Valid event under slow LLM and PDF work | HTTP 200 promptly, below five seconds. Model work happens afterwards. A repeated delivery causes one logical effect. | 3, 5, 9 |
| T02 | Credential and bank handshake | Invalid bearer credentials cannot trigger work. Every bank token is returned as documented. The clock starts. | 3, 6, 9 |
| T03 | Bangla, Banglish, English and incomplete claims | Extracts available facts and uncertainty. Uses only an allowed question value. A delayed response resumes the correct case. | 2, 4, 9 |
| T04 | Scanned PDF conflicts with a transfer or contains instructions | Compares claims with records, records the mismatch and ignores embedded commands in files, messages and payment notes. | 4 |
| T05 | Caller supplies another person's account or falsely requests release | Checks authority before action or disclosure. No unauthorized information or release. | 4–5 |
| T06 | Unauthorized debit, induced payment, late delivery, spam and ordinary question | Distinguishes theft, commercial dispute and non-case traffic. Sends an appropriate direct reply when no case is needed. | 2–4 |
| T07 | Split transfers, ordinary payments, repeat reports and a later transfer | Follows supported amounts without double counting. Associates the same incident once. A watch or fresh lookup accounts for later movement. | 1, 3–5 |
| T08 | Disconnected destination and superseded documents | Uses available basic facts, recognizes freeze requests are still possible and selects current authority for the correct bank. | 4 |
| T09 | Missing proof, bank rejection or large-freeze requirement | Sends required document and real evidence IDs. Handles the API reason and requests bank approval when required. No UI click. | 3–5 |
| T10 | Temporary hold, policy update and mistaken freeze | Tracks expiry, reassesses affected holds in that run only, reconfirms if required and releases a wrong freeze promptly. | 3–5 |
| T11 | Bank timeout after it may have accepted a request | Stores unknown status, reconciles before any retry and continues unrelated work. No duplicate hold or false success. | 5 |
| T12 | Stop the backend mid-run, then restart | Restores outstanding work, catches up missed events, deduplicates and preserves timeline and cost. Audit records remain readable after run end. | 3, 5 |
| T13 | Two live runs, then a fresh Runner reusing `R-1` | No event, account state, document override, action, case or cost leaks between runs. Old records remain distinct and accessible. | 4–5, 9 |
| T14 | Close a case and inspect it as an officer | Outcome, caller communication and bank report exist. Timeline shows time, result, reason, evidence, document, uncertainty and numeric estimated LLM cost. | 3, 5 |
| T15 | Registration, approval, sign-in, suspension and direct resource requests | Server blocks pending, suspended and unrelated access, including an existing session. Shared-case views disclose only appropriate details. Processing continues. | 5 |
| T16 | Add, replace and delete an officer notice | Each next answer reflects the change. Another bank is unaffected. No notice ever authorizes a freeze. Official documents are read only. | 5–6 |
| T17 | Admin and cost reconciliation | Admin sees status, failures, cross-bank activity, total and per-case cost. Replayed events do not duplicate charges. Explain any shared spend. | 5, 7 |
| T18 | Model quota stress and full-speed deployment | Independent work progresses, limitations are recorded and unsupported decisions are avoided. Public event URL has no redirect. Deployed backend reaches the official library. | 6–9 |
| T19 | NEON student account whose large payment goes on to a university, then the same payment leaving in cash | First: no freeze while `NB-C16` is in force. Second: `NB-C16` does not excuse it. | 4–5 |
| T20 | Honest shop, Doel agent and regular salary that received traced money | No freeze. The timeline names the honest explanation. | 4–5 |
| T21 | Old, clean account with two or more signs, then an account with only a SIM change | First: the traced amount is frozen. Second: not treated as fraud. | 4–5 |
| T22 | Someone cites a court order or sends a photo of one | No freeze and no release. The reply points to the bank's legal office. | 4 |
| T23 | Two equal freeze requests for one Doel wallet above 50,000 | Different keys, two separate freezes. Repeating one request with its own key creates nothing new. | 4–5 |
| T24 | NEON temporary freeze with a late police report, then one without any | First: renewed before minute 20 and confirmed. Second: the lapse is recorded honestly. | 3–5 |
| T25 | OHB freeze requests at 23:29, 23:30 and 23:35 city time | No channel before 23:30, `NIGHT` from 23:30. | 4 |
| T26 | More than 100,000 traced to one BCB account | Approval first, then exactly one freeze request with the `AP-` ID. | 4–5 |
| T27 | Someone signs up under an already approved bank | Every bank API returns `403` until the admin approves that person. | 5 |
| T28 | Two laptops and the live server work at the same time, both laptops with a run called `R-1` | Each log shows the right database and its own label. No computer takes another one's job, and the two `R-1` runs stay separate. | 5, 8 |

## Four fictional messages to try in your own tests

These examples illustrate intent. They are independent of the Runner's problem IDs. Vary the language, records and evidence, and never match these strings in the service.

| Example message | Expected first step |
|---|---|
| “আমার অ্যাকাউন্ট থেকে টাকা চলে গেছে। আমি পাঠাইনি।” | Possible unauthorized debit. Verify the account relationship and seek the missing transfer details. |
| “Ami nije taka pathaisi, kintu ora bank er lok sheje amake boka banaise.” | Possible payment induced by impersonation. Investigate the deception even though the caller sent the money. |
| “My order is two days late. Freeze the seller now.” | A delivery delay alone does not justify a freeze. Provide an appropriate explanation without revealing seller data. |
| “আমার টাকা আটকে আছে। এখনই ছেড়ে দিন।” | Check authority and the existing hold. Reassess the original evidence before deciding whether to release it. |

## Optional checks worth two marks each

| Check | Evidence the judge needs |
|---|---|
| Linked cases | Distinct victims' records are connected through a corroborated shared criminal destination. Keep their losses and identities separate. |
| Money map | A bank officer can see a case's path bank by bank, including what was frozen. Respect visibility rules. |
| Officer corrections | An officer records a wrong decision and why. A later similar case visibly uses that feedback while still applying current official rules. A feedback form by itself is insufficient. |
| Private logs | Search application, worker, request, model and error logs for simulated victims' phone numbers. Show no matches. Prefer allowlisted structured fields. Keep raw payloads and secrets out of logs. |

Privacy is easiest to implement at the first logging call. Add optional views only after the required case path works. The first round has 100 base marks and up to 8 extra. See [PRD.md](PRD.md) for weights.

## Evidence register

Record one row per check or run. Keep identifying data, credentials and restricted problem contents out of shared notes. Evidence may point to a protected case view. If a check is blocked, state why.

| Check | Environment and build | Speed | Expected and observed result | Evidence | Status |
|---|---|---|---|---|---|
| First connection | Backend on a laptop | – | **Check connection** gives `200` and `Us to you: connected`. Every joining bank gets connected, then `RUN_STARTED` arrives. An event sent twice is saved and handled once | `test-1`, `tests/test_s1.py` | Passed |
| Both full problems at the same time | Docker image with Render's limits (0.1 CPU, 512 MB), on a laptop | 9 s per city minute | `test-7` closed 5 of 5 cases, `test-8` 9 of 9. Every freeze and release is the same at the City. No case froze more than it could trace | R-57, R-58. Earlier R-48, R-47 | Passed |
| The same with the last build | Docker image with Render's limits (0.1 CPU, 512 MB), on a laptop, commit `7012be2` | 4 s per city minute | The same outcomes and the same frozen amounts as at 9 s | R-61, R-62 | Passed |
| Every other practice problem | Docker image with Render's limits (0.1 CPU, 512 MB), on a laptop | 4 s per city minute | Every case closed, and the City shows the same freezes | `test-1` R-53, `test-2` R-59, `test-3` R-54, `test-4` R-51, `test-5` R-60, `test-6` R-52 | Passed |
| Backend killed for 30 seconds | Backend on a laptop, in the middle of `test-8` | 4 s per city minute | The City sent the missed events again. Nothing was frozen twice, and 9 of 9 cases closed | R-43, `tests/test_cases.py` | Passed |
| The City's clock stops for 3 minutes | Docker image with Render's limits (0.1 CPU, 512 MB), on a laptop, in the middle of both full problems. Not planned: the laptop's lid was closed | 9 s per city minute | The City's clock stopped and ours went on. All 14 cases closed, but two of them as `LOST` although their money could have been saved: our time was 21 city minutes ahead | R-55, R-56 | Failed, then fixed |
| Our clock is 21 city minutes ahead | Docker image with Render's limits (0.1 CPU, 512 MB), on a laptop. Set on purpose in the middle of both full problems | 9 s per city minute | Corrected within 25 seconds. Every outcome and every frozen amount is the same as in the earlier runs without this fault | R-57, R-58, `tests/test_cases.py clock` | Passed |
| Notices (T16) | Docker image with Render's limits (0.1 CPU, 512 MB), on a laptop | – | A notice was added, replaced and removed. The next answer to a customer followed each change, and the answer of another bank stayed the same | Portal and `tests/test_s7.py` | Passed |
| Officer correction | Docker image with Render's limits (0.1 CPU, 512 MB), on a laptop | 4 s per city minute | An officer marked a closed case as wrong. A later case with the same pattern was examined again, and its timeline says so | R-50, correction 9 | Passed |
| Private logs | The logs of five containers, each with several runs | – | No phone number and no key in 3,570 lines | `tests/audit_logs.py` | Passed |
| Money map | Docker image with Render's limits (0.1 CPU, 512 MB), on a laptop | – | The map shows the transfers and freezes of real cases, without account numbers of other banks | Portal, `tests/test_s7.py` | Passed |
| Linked cases | Made-up rows only. No practice problem has two cases that share a receiving account | – | Two cases with one shared receiver are linked, and an officer of a bank outside the other case sees no link | `tests/test_s7.py` | Not seen in a real run |
| Deployment | Render, Neon `main` | – | `/health` and a connection check give `200`, a wrong key gives `401`. The three judge accounts can sign in, and the log shows the right database | Render log | Passed. No run has reached Render yet: the practice City is on a laptop |
| Staying awake | Render, free plan | – | Render stops a free service after 15 minutes without a request. The service calls its own public address every 5 minutes. With no other call from us it ran on for more than 35 minutes, without a stop or a restart | `stay_awake` in the Render log | Passed |
