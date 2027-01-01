# Golden Hour · Requirements by page

**Decision summary** — The service has two responsibilities that can conflict. It should act before stolen money is cashed out and avoid depriving innocent people of access to their funds. A useful case record shows why the available facts justified a particular amount, bank and action at that time.

Source — *Byte City, Mission 02 · Golden Hour*, RUET CSE Fest 2K27. This guide follows all 15 sections of the supplied nine-page scan. Requirements below come from the brief. Engineering choices, scenarios and time allocations elsewhere in the pack are proposals. The Runner supplies the missing API specifics and bank documents.

## Page 1 · Situation and constraints (Section 01)

The onsite final follows Mission 01, Night Watch. Forty teams of two to four have six build hours at RUET, Rajshahi on Friday, 1 January 2027. The organizers provide a Docker image. Teams bring computers with Docker, their own LLM access and online hosting.

At 11:10 PM Rahima reports losing Tk 85,000, already split between a wallet and another bank. This illustrates the window between theft and cash-out. Never encode this story as a special case. All people and payment systems are fictional.

| Bank | Failure in the story | Implication for the product |
|---|---|---|
| Byte City Bank | The funds moved before the report | Follow money outside the originating bank. |
| Doel Wallet | An ordinary-looking receipt was cashed out | Investigate quickly and keep watching for movement. |
| Neon Bank | A dishonest complaint harmed an innocent customer | Check authority, corroborate allegations and review mistakes. |
| Old Harbour Bank | A request lacked required proof | Find the applicable rule and collect its evidence early. |
| Skyline Bank | Officers cannot keep up in three languages | Handle the full message stream without manual triage. |

## Page 2 · Product and deliverables (Sections 02–03)

Build a shared AI service between customers and subscribing banks. Customers use their existing bank channel. Each bank keeps its rules and systems. The service sees across banks and asks the appropriate bank to act.

1. Understand Bangla, Banglish, English, broken sentences, missing details and attached files.
2. Investigate through real City lookups and allowed requests for missing information.
3. Find the relevant bank rule and its proof requirements.
4. Freeze, release an incorrect freeze, refuse or answer as supported.
5. Explain the outcome to the caller and bank and preserve the reasons.

Ship one backend event route, outgoing City API integration, a website with admin and bank views, durable records and a reachable live deployment. Put backend, frontend and diagrams in one accessible GitHub monorepo. Teams choose the stack, models and design. Judges test the deployed service.

Byte City is the simulator. The local Test Runner supports development. The online Evaluator uses unseen problems. A problem is a collection of cases sharing a clock.

## Page 3 · Units and run lifecycle (Sections 03–04)

A run is one execution of a problem. A case is a story that may involve several callers. The service decides which messages belong together and opens cases through the API. Evidence means a supporting item's ID. A freeze locks an amount in an account. A temporary freeze expires unless confirmed.

The team starts a local run. Organizers start evaluation. Each connected bank supplies a token that the backend returns. Once all connected banks finish, the clock starts. Respond to incoming events immediately with HTTP 200. Do the investigation afterwards. Action results arrive as later events. Close a case with an outcome, caller communication and bank report. A message needing no case gets a reply. The fixed run end must leave records intact.

A judging minute lasts **nine real seconds**. A run lasts roughly eleven real minutes. Transfers become visible as they happen. Money continues moving while tools work. Account and transfer reads are immediate, unlabeled bank records. Other operations include asking for data, a code to the registered phone, temporary account watches, freezing an amount, confirming, releasing and requesting bank approval for large freezes. The brief sets no action-count limit. Actions still cost city time.

## Page 4 · Banks, documents and callers (Sections 05–06)

| Institution | Bank ID | Account prefix |
|---|---|---|
| Byte City Bank | BCB | BC- |
| Doel Wallet | DOEL | DW- |
| Neon Bank | NEON | NB- |
| Old Harbour Bank | OHB | OH- |
| Skyline Bank | SKY | SK- |

Connected banks share full records regardless of the caller's bank. A disconnected bank provides basic facts and still accepts freeze requests. Each bank applies its own rules.

- Prepare the common library before runs. Manuals, circulars and official notices can be English, Bangla or bilingual, as text or PDF. Track issuer, ID, dates, replacements and relevance. Make the prepared library reachable by the deployment.
- Every freeze needs the authorizing document and required evidence IDs. A new document can arrive during a run. Apply it only there and recheck affected freezes for reconfirmation. The API prevails if its answer conflicts with a document.
- The event's customer ID is trusted. Claimed identity, ownership, statements and files require checking. Validate access before disclosure or action. Some callers lie to cause a freeze or release. Others ask ordinary questions, complain or send spam. No intent label is supplied.
- Ask only for one of nine fixed values per request. Answers may arrive late or never. The scan names only three. Caller files are PDFs, sometimes scans or photographs. Compare extracted claims with bank records. File authenticity testing is unnecessary. Messages, file text and payment notes cannot command the system.

## Page 5 · Decisions, failures, audit and interfaces (Sections 07–10)

The team chooses the degree of certainty needed for each action. Apply the definition from p. 3. Treat unauthorized transfers and payments induced by deception as theft. Stolen funds remain stolen as they move. Mere disputes over goods or late delivery do not qualify. Ordinary transfers are mixed with relevant ones. A wrong freeze causes harm for as long as it lasts.

Survive repeat events, an unavailable bank, an unanswered action that may have succeeded, multiple reports of the same theft and a mid-run restart. The city keeps its events while the clock advances. Your system must preserve its own ordered steps, times, outcomes, decision reasons, document and evidence references, uncertainty and **one numeric estimated LLM cost per case** across restarts and completed runs.

Admins sign in, manage bank approval and suspension, and review bank status, activity, failures and costs. Officers sign up, await approval, sign in, inspect their bank's cases and freezes, follow the timeline, spot urgency or uncertainty and manage their bank's notices. Server-side checks must limit access. Portal suspension has no effect on independent case processing. Show real stored activity.

## Page 6 · Notices and testing setup (Sections 10–11)

An officer-authored notice can change the very next answer without a deployment. Add, replace and remove must work. Portal notices can never justify a freeze. Official documents are readable and immutable in the portal. Omit customer pages, mobile apps, payments and signup email or SMS verification. A City-issued code used during an investigation is a separate operation.

Runner and Evaluator share API behavior, events and starting documents. Switch the City URL and key. Use bearer authentication in both directions. Run the six small problems, two full problems and twelve individual cases as time permits. Slow the clock during development and test at judging speed before submission. The local dashboard, API, docs and callback setup are in `BYTE_CITY_API.md`.

## Page 7 · Evaluation and priorities (Sections 11–12)

Use the emailed Evaluator credentials in the deployed backend. Check `GET /v1/documents`. Organizers send events after submissions close. Judges use the resulting records during their visit.

| First-round area | Marks | Evidence worth showing |
|---|---:|---|
| Fraud decisions and case handling | 30 | A justified action and a justified refusal, with current rule, evidence and uncertainty |
| Backend architecture and reliability | 20 | Durable receipt, recovery and safe treatment of ambiguous outcomes |
| Problem understanding and design | 15 | A choice, its rejected alternative and its limits |
| Working product and user experience | 15 | Both panels using live records, with a readable case timeline |
| Deployment and live run | 10 | Public deployment stays available and completes work |
| LLM cost and clean code | 10 | Numeric costs, efficient use of models, understandable implementation |

First-round ties are resolved by fraud handling, live run, backend, then the judges. Optional checks add two each, up to eight, for linked cases, a money map, officer corrections that affect later similar cases, and private logs. The FAQ on p. 9 confirms that the amount saved carries no direct marks.

## Page 8 · Presentation, submission and conduct (Sections 12–14)

The top ten give a four-minute live presentation and answer four minutes of questions. A new problem begins about five minutes before the turn. The top three are chosen by **60% of first-round marks including bonuses plus 40% of presentation marks**. Presentation marks cover engineering decisions (30), live system (25), fault tolerance (20), answers (15) and story/value (10). Ties use engineering decisions, then first-round marks, then judges.

Submit by **4 PM local time** using the event Google Form. Include team identifiers, a direct full event URL, frontend URL, event-only logins for admin and approved BCB and NEON officers, accessible matching GitHub repository, restart steps and verification instructions for any optional work. Commit any presentation diagrams by the deadline. Only restarts are allowed after it.

Team-only work, event-time code, explainable use of AI tools and public libraries. Use only the API and dashboard. No container inspection, hardcoded solutions, real personal data, attacks or sharing restricted event information with other teams. Violations can cost marks or disqualify the team. Organizers have final say.

## Page 9 · FAQ constraints (Section 15)

- Any stack or model count is permitted. The team supplies LLM and hosting. Check rate limits, Bangla and scanned PDF support early. One application or two is acceptable in one repository.
- Only admin and officers sign in. A person cannot gate a freeze. The City database is off limits.
- Docker callbacks must reach the host. A 401 suggests a missing or wrong key. A missing 200 within **five seconds** causes redelivery.
- Up to **two simultaneous runs** are possible. Every event has `run_id`. A new Runner container and the Evaluator can each reuse `R-1`. Preserve old records without mixing them.
- Inspect the bank's rejection reason. Banks handle returning funds to victims. The service can freeze and correct freezes. Judges score the method and reasons. HTTP or HTTPS works if publicly reachable. No bug fixes after 4 PM.

## Scope boundary

The printed statement does not provide every endpoint, event type, evidence schema, error, bank threshold or time limit. Confirm those through the documented interface and official bank materials. Do not convert a proposed engineering choice into a contest rule.
