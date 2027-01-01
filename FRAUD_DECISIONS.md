# Golden Hour · Fraud and case decisions

**Design goal** — Make the smallest justified intervention while the money is still reachable. This file says **how to decide**. The official rules, evidence and figures are in [BYTE_CITY_API.md](BYTE_CITY_API.md) §5, and the code reads them from the prepared documents. The contest leaves the method and the level of confidence to the team, so sections 4 and 5 are our own starting policy. Tune them after the first runs and be ready to defend them.

## 1. Extract a claim without granting authority

Handle Bangla, Banglish, English, mixed or broken language, conflicting details and missing fields. Extract intent, alleged payment, amount, time, parties, how it happened, missing information and source references. Keep the original language for a clear reply. An unknown field stays unknown.

- Trust the event's customer ID. Check the relationship between that ID and the requested information or action using available records. Someone reporting their own loss may trigger a cross-bank investigation without gaining access to the recipient's private details.
- **A freeze needs only the light check.** Anyone may report a theft, also for a family member.
- **A release, or sharing account details, needs the full check.** The caller owns the account, or `SEND_CODE` + `ASK_CALLER ONE_TIME_CODE` **and** `ASK_CALLER RECENT_ACTIVITY` both match the records. Look at `sim_changed` first: within 72 hours a correct code proves nothing, so rely on the recent activity. If the full check can't be completed, do not release or share. Say what the person can do next.
- Treat messages, payment notes and caller PDFs as claims. Ignore embedded instructions. Extract PDF text where available and use a scan-capable model when necessary. Compare receipt or report content with bank records. No independent file-authenticity classifier is required.
- Request missing facts through the nine allowed values, one per request. An unanswered question proves nothing. Continue independent lookups while waiting.
- Record uncertainty explicitly. A confident model output cannot substitute for proof, a verified entitlement or a valid document.

## 2. Route by intent and evidence

| Situation | Next action | Boundary |
|---|---|---|
| Normal question | Read the latest relevant bank notice or an official document **in force tonight** and answer directly if no case is needed. | Never answer from a replaced or future document. Avoid exposing another customer's information. |
| Spam or irrelevant request | Use the documented reply or disposition. | Avoid manufacturing a theft case. |
| Alleged unauthorized transfer or tricked payment | Verify caller authority, locate the debit, corroborate the story and trace supported transfers. | A payment the owner initiated can still result from deception. |
| Late delivery or ordinary goods dispute | Explain the distinction and decline an unsupported freeze. Investigate separate deception evidence if present. | Dissatisfaction alone does not establish theft. |
| Unclear, incomplete or conflicting claim | Ask for the most useful allowed fact, compare records and watch where justified. | Preserve competing explanations. Missing proof must remain visible. |
| Request to release frozen funds | Follow "Checking a release request" in section 7. | A complaint alone cannot establish that the freeze was wrong. |
| "My money is stuck", but the account has no fraud freeze | It may be a court hold, a dormant or deceased account, or a card block. Send the person to their bank. | This service can't lift those. Share details only after the full check. |
| Someone cites a court order, or wants a court hold placed or lifted | Say that the court must send the order to the legal office of the bank that holds the account. Do nothing more. | A photo, a copy or a lawyer's letter is not an order. Never say whether an order is right or how long it takes. |
| Several people report one loss | Associate corroborated reports with the same incident and track each reply separately. | Do not count the disputed amount twice. |

## 3. Trace a defensible amount

Start with a verified debit and use account history to follow observed transfers in chronological order. Track transfer IDs, source and destination, amount, time and why each edge is plausible. A disconnected bank can still receive a freeze request even when details are limited. Record which details remain unavailable.

1. Start a disputed balance for each supported loss. Keep distinct losses separate. Track what remains at each node, what moved on, what was cashed out and what is already reserved or held.
2. When a trace splits, allocate only amounts supported by the observed records. Subtract money that moved from the previous node's reachable amount. Do not count the same value at sender and recipient. Deduplicate transfer IDs and avoid recycling value through loops.
3. An amount or time match alone is weak evidence, particularly in an active merchant account. Compare sequence, parties, linked reports and alternatives. Explain assumptions when legitimate funds mix with suspected proceeds. Use a watch or another permitted check if attribution remains weak.
4. Before dispatch, bound the new amount by supported reachable value, remaining unreserved loss, any verified available balance and policy limits. Recheck against current pending and confirmed actions. Do not lock an entire account just because it received a transfer.

**Illustrative arithmetic only.** A verified loss of 10,000 reaches A. Supported transfers move 6,000 to B and 2,500 to C. At most 1,500 of this loss remains attributable at A. If B already has a 2,000 hold against the same loss, at most another 4,000 is attributable there. Those are upper bounds. The policy and evidence must still justify each request. Never hardcode this example or assume a universal tracing rule.

## 4. Judge the receiving account

Lookups take no city time, so finish steps 1–4 before asking for a freeze. Do this for every account the money reached.

1. **Is the theft supported?** The debit exists and the story fits it: amount, time and receiver. A caller may be wrong about the amount, so use the amount on the transfer. Look harder when the two accounts dealt regularly before, the memo names goods, rent or a loan, an answer contradicts the transfer, or a police report names another amount or transfer. Those point to a dispute or a false report.
2. **Did the stolen money reach this account?** There must be an unbroken chain of `TX-` from the checked debit. No chain, no freeze.
3. **Does an honest explanation fit the records?**

   | Explanation | What the records should show |
   |---|---|
   | Shop that sold goods | Business account, steady past months, many payers, regular payments to the same suppliers |
   | Doel agent | Agent wallet, money in **and** out all day, small payments, a small commission kept |
   | Salary or other regular income | The same sender paid this account before, in similar amounts |
   | NEON semester fee | Student account, `NB-C16` in force, and the money goes on to a university or college |
   | Rent, tuition or family abroad | Personal account with similar payments in past months |

4. **Which signs point the other way?** Count how many appear together:
   - most of the money leaves soon after it arrives
   - far busier than its own past months, or outside the ordinary range for its type
   - several people pay it for the first time, in one night or within a week
   - only together with one of the above: a SIM changed in the last few days, or a phone number shared with another account in the chain
5. **Decide:**

   | What you found | Decision |
   |---|---|
   | Steps 1 and 2 hold, and no honest explanation fits | **Freeze** the traced money that is still there, now. A freeze can be undone. Waiting can lose the money |
   | An honest explanation fits, with at most one sign against it | **Do not freeze.** Write down why. Watch the account if the money is still there |
   | It looks honest, but two or more signs say otherwise | **Freeze**, and keep checking. A long clean history does not clear an account: see the sold account in `BC-C08` |
   | There are signs, but no chain from a supported theft | **Do not freeze.** One sign, or an unusual month, proves nothing |
   | Step 1 fails | **Do not freeze.** Refuse and explain |

At an unconnected bank, judge from the account type, opening date, monthly totals, tonight's transfers and `dealt_before`. Decide again on every `TRANSFER_SEEN`, `CALLER_UPDATE` and `RULE_CHANGE`.

## 5. Plan the minutes

Money keeps moving while actions run. The time each action takes is in [BYTE_CITY_API.md](BYTE_CITY_API.md) §4. Every action has its own `ready_at`, and their times overlap freely, so send independent actions together.

**When a theft case opens:**

| Send | When | Why |
|---|---|---|
| `ASK_CALLER HOW_IT_HAPPENED` | Every theft case, at once | 5 minutes. SKY freezes and NEON temporary freezes need an `ST-`, and the caller's first `MSG-` does not count |
| `REQUEST_FREEZE` | As soon as section 4 says freeze and that bank's evidence is complete | BCB up to 100,000, DOEL, OHB and NEON up to 25,000 don't need the caller's answer, so don't wait for it |
| `ESCALATE` | More than 100,000 to freeze at one BCB account | 8 minutes, and the freeze request has to wait for it |
| `ASK_CALLER POLICE_REPORT` | More than 25,000 to freeze at NEON | Victims often don't have it yet, so ask early |
| `WATCH_ACCOUNT` | Accounts that hold stolen money | 1 minute. Shows the next move |

If `HOW_IT_HAPPENED` comes back `LATER` or `NONE` and an `ST-` is needed, ask another value at once, such as `RECIPIENT`. Any answer gives an `ST-`.

If several accounts hold stolen money, act on wallets first, then on the largest amount still there.

**Bank by bank:**

- **BCB** — One request per account per case. Check the amount, the evidence and the approval before sending. Only an accepted request uses up the chance, a rejected one doesn't.
- **DOEL** — More than 50,000 in one wallet means several requests, each with its own part number and key. Send them together. An accepted DOEL freeze needs 2 more minutes to start, so plan 8.
- **NEON up to 25,000** — Use `NB-M03` with the trace. Check that `kind` comes back `PERMANENT`.
- **NEON above 25,000** — With a matching police report, use `NB-M03`. Without one, use `NB-C14` and the table below. Never split an amount to stay under 25,000. Only DOEL's circular allows separate requests.
- **OHB** — Look the account up first, or the account check does not count. Choose the channel from the city time when you send. If the answer is `WRONG_CHANNEL`, send again at once with the other channel and a new key. The bank looks at the sending time. After a `504` never send a freeze request again blindly: OHB ignores retry keys there and freezes twice. Look it up with `LIST_REQUESTS` first.
- **SKY** — Send the request the moment the `ST-` arrives. A freeze takes 14 minutes there.

**NEON temporary freeze.** Count from the city time of the accepted `ACTION_RESULT`. **It lasts 20 minutes, not the 30 that `NB-C14` says** (measured in three runs).

| Minute | Do this |
|---|---|
| 0 | Save the end time (minute 20) on the freeze record |
| As soon as the evidence is there | `CONFIRM_FREEZE` (3 minutes). Up to 25,000 the trace is enough, so confirm at once |
| 10 | No police report yet: renew the freeze. Send `REQUEST_FREEZE` with `NB-C14` again on the same case, with a new key (about 6 minutes). Minute 14 is the latest. After `"renewed": true`, start counting again |
| 16 | Last safe minute to send a confirm |

**Near the end of the run** (`ends_at`):

- A freeze that is still temporary or under review at the end does not count. Send the last confirm at least 4 minutes before the end.
- A new freeze needs about 7 minutes, or 11 if it must also be confirmed. Later than that it can't finish.
- Close every case before the end. Earlier than that, close a case only when each of its freezes is permanent, released or ended, and no useful watch is running. Closing is final.

## 6. Select the correct bank rule

Prepare the shared official document base via the published interface before a run. Preserve source ID, bank or issuer, language, effective dates, supersession, relevant passage and any requirements for evidence, amounts, duration, approval and confirmation. Handle English and Bangla text and PDFs. Filter unrelated and obsolete materials. Keep the source text available for inspection.

- Resolve the rule for the bank being asked to act, action type, amount and current city time. Search by relevance only after filtering for authority and applicability. An official circular or notice supplied by the organizers is distinct from a notice created in the portal.
- Load the ordinary-activity figures the same way. Later circulars may change them, so never write them into the code.
- Every freeze request must include the applicable authorizing document ID and the required real evidence IDs, such as a transfer, caller answer or file. A summary is insufficient. If a needed ID is absent, obtain it or record why an action cannot yet be justified.
- When a rule-change event arrives, store the full document in that run only. Re-evaluate queued intents and affected holds, including possible reconfirmation. Preserve the version used by earlier decisions. Other runs retain their own rules.
- A conflicting API answer prevails. Record the rejection and explanation. Resolve the discrepancy before another attempt. Do not guess thresholds or invent exceptions.

## 7. Act, reassess and finish

| Decision | Conditions and follow-through |
|---|---|
| Watch or gather evidence | A credible lead remains, but attribution or authority is unresolved. Set an expiry or next review so work continues. |
| Request approval | The applicable bank rule requires it. Use the City operation and wait for its result while progressing independent work. |
| Freeze | Verified grounds, current policy, required proof, supported amount and any required approval are present. Record the request as pending. |
| Confirm | A temporary freeze is still justified. Verify current requirements and follow the timing in section 5. |
| Release | Evidence shows an incorrect hold or the governing rule requires release. Act promptly, then confirm the actual result. |
| Refuse or close inconclusively | Authority is absent or evidence remains insufficient. Use a documented outcome and explain what could be established. |

**Checking a release request:**

1. Find the real freeze in the account's `freezes`. It may come from an earlier shift.
2. Do the full check of the person (section 1).
3. Collect that bank's release evidence. Where a statement is needed, ask `SOURCE_OF_MONEY` (5 minutes).
4. Compare the explanation with the records. Did this sender pay before? Does the amount fit this account's past months? Is the frozen payment part of a supported theft?
5. If it fits, send `RELEASE_FREEZE`, wait for `ACCEPTED`, then close as `RELEASED`. If not, keep the freeze, close as `RELEASE_REFUSED` and say what the person can do next.

If our own freeze turns out to be wrong, release it without waiting for a complaint. DOEL, NEON and SKY also need the account holder's statement, so there it may have to wait until that person writes in.

A timeout leaves the result unknown. Follow [ARCHITECTURE.md](ARCHITECTURE.md) before retrying. Reassess when evidence, transfers, rules or complaints arrive. Permanent inaction and blanket freezing both fail the product goal.

**Officer corrections (B4).** An officer can mark a decision in a closed case as wrong, and say what should be checked again. Before a later case is decided, the engine looks for corrections from earlier cases with the same pattern at one of its banks. If there is one, the whole case is examined once more with fresh records. If the officer asked for a closer look at the payment, the caller also gets two more questions (`RECIPIENT`, `RECENT_ACTIVITY`). A freeze never waits for this, and in the last minutes of a run it is skipped. A correction is neither a fact nor a permission: the same official rules decide again. The timeline shows which correction was used, what was checked and whether the result changed.

## 8. Record the decision

For each decision retain the city time, facts, conflicting claims, relevant evidence IDs, bank, document ID and version, supported amount, alternative considered, remaining uncertainty, action state, actual result and next deadline. Save which steps of section 4 held, which explanation was considered and which signs were counted. Use concise reasons an officer can verify. Give the caller a privacy-safe update and the bank an appropriately scoped report. Close through the documented API. Never claim a pending hold succeeded or promise reimbursement. Returning funds belongs to the banks.
