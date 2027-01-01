# Golden Hour · Admin and bank portal

**Source** — Brief pp. 5–6, 8–9. Build two authenticated views using the application's own stored activity. The front end lets people inspect work and manage access. The autonomous engine runs even if nobody has a portal account.

## Required views

| View | What the user must be able to do |
|---|---|
| Admin sign-in and bank list | Sign in, inspect pending, approved and suspended banks, see who is waiting, approve a person, and suspend a person or a bank. |
| Admin activity | Review activity and failures across banks. Inspect one case and see a single numeric estimate of its LLM cost as well as an aggregate total. |
| Bank registration and access | Sign up, see pending status, then sign in after approval. Block access to bank content before approval and during suspension. **Approval is per person:** someone who signs up under an already approved bank still waits. |
| Officer worklist | See only cases and freezes involving the officer's bank. Make urgent deadlines, pending results and uncertainty visible. |
| Officer case detail | Follow ordered events, decisions, evidence, official documents, outcomes and estimated cost within authorized scope. Distinguish requested, confirmed, expired and released funds. |
| Officer documents | Read the relevant supplied official documents without editing them. |
| Officer notices | Add, replace and remove that bank's own question-answering notices. |

**Useful first screen.** Show the bank, run, case reference, current outcome, last event, supported amount, active holds and next urgent deadline. Open a case into a chronological timeline. Give the officer a short reason beside each action and a route to supporting records. Use actual persisted records. Empty states should describe what has yet to arrive.

## Server-enforced visibility

This is a proposed cross-bank policy. The brief requires the team to choose and explain one.

- Resolve the user, role, membership and current approval state on the server for each request. Access needs both: an approved person and an approved bank. Apply the filter to lists, details, attachments, search, exports, live updates and any optional map. Revoke access for active sessions when suspended.
- Allow an approved officer to see steps and amounts affecting their bank and the cross-bank context necessary to understand them. Redact unrelated customer identities, private messages, account details and files. Keep enough context to explain an outgoing or incoming action.
- For a transfer from BCB to NEON, BCB can inspect its customer's verified debit and the status of a linked protective request. NEON can inspect the incoming transfer and the local rule, evidence references and hold. Neither receives the other bank's complete customer record. Unrelated banks get no case access. Apply this policy generically.
- A step that concerns several banks is saved as two lines. The acting bank's line holds its documents, evidence and result. The other banks read the same sentence without them. So no bank sees another bank's account numbers, and a sentence names a transfer only to the two banks that took part in it. The closing step has no evidence. One exception is wanted: the report to the bank where the case began lists every freeze of the case with its bank, number and rule, just as the City gets it.
- The text of a statement or file is shown only to the bank whose customer sent it. A one-time code is never shown.
- Company admins manage status and see system-wide activity, failures and spend. Minimize exposure of personal contents even in admin views.
- Portal membership, simulated bank connection and bank approval of a large freeze are separate. Suspending portal access must never stop investigation or alter the City's bank connection.

## Notices and authority

| Source | Allowed management | Use |
|---|---|---|
| Organizer-supplied official documents | Read only in the bank portal. Apply official updates through City events. | Authoritative bank rules and evidence requirements |
| Bank-authored portal notices | Only the approved owning bank can add, replace or remove. | Current answers to ordinary questions only |

Read the current bank's notices on each relevant question or invalidate cached results immediately on every change. Never pass a portal notice into freeze authorization. A notice claiming permission to freeze funds has no authority.

**Acceptance walkthrough.** Add a Thursday closing time for one bank. Ask a relevant customer question. Replace the closing time and ask again. Remove it and repeat. The next answer must reflect each change without deploying again, without inventing hours and without leaking to another bank. Confirm that the official rules remain unchanged.

## Scope and judge access

No customer login, customer pages, payments, mobile app or email/SMS verification is needed. Do not add a manual freeze approval screen. The optional officer correction is after-the-fact feedback, never a gate. Prepare one admin account and approved BCB and NEON accounts with event-only passwords. Test each deployed login. Keep credentials out of the repository and the pack.
