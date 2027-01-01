# Golden Hour · Deployment, submission and live demo

**Deadline** — Friday, 1 January 2027, 4 PM in Rajshahi, Bangladesh. Check-in is at 8 AM. Build time runs 8:30 AM–1 PM and 2:30–4 PM. Judging follows. After the deadline you may restart the deployed version only. No fixes, new features or version changes.

## Deploy early

- [ ] Select hosting for the web app and a continuously available event processor. Use storage that survives restarts. Keep the backend, frontend and any diagrams together in one GitHub repository.
- [ ] Create the Render service in the **Singapore** region, next to the database. Set its `DATABASE_URL` to Neon's `main` branch, never to a laptop's value. Its startup log must show `ep-raspy-waterfall`.
- [ ] Provision your own model access. Verify Bangla, Banglish, scanned PDFs, quota and request limits. Gemini's limits count per project, not per key, and its daily quota resets at 2 PM in Rajshahi. Look up your own limit in AI Studio. Ensure the deployed app can read the prepared official document library.
- [ ] Rehearse the local integration in [BYTE_CITY_API.md](BYTE_CITY_API.md). Run at judging speed and preserve test evidence. Render can't reach the Runner on a laptop, so do the full run with the same Docker image on a laptop ([TASKS.md](TASKS.md), S8).
- [ ] Check the full event route from the public internet. The brief allows HTTP or HTTPS. Prefer HTTPS. Send the documented method and check that there is no redirect, login page or trailing-slash rewrite. Avoid sending fabricated actions to the Evaluator.
- [ ] Configure the emailed Evaluator `CITY_URL` and `CITY_KEY` securely on the deployed backend. Use the Evaluator key, not the local registration key. Verify an authenticated `GET /v1/documents` succeeds. Only organizers start evaluation.
- [ ] Check that the Evaluator has the same documents. In a terminal window used only for this, in `backend/`, set `CITY_URL` and `CITY_KEY` to the Evaluator's values and run `uv run python ../scripts/prepare_documents.py`. If `git status` shows no change in `data/prepared_documents.json`, nothing is to do. Otherwise commit and push that file before 4 PM. Close the window afterwards, so that no laptop keeps the Evaluator's key.
- [ ] Sign in using one admin and two approved officer accounts for BCB and NEON. Verify server-side bank isolation and activity from persistent records. Use event-only passwords.
- [ ] Check the deployed revision against GitHub. Confirm judges can open the repository and links. Finalize any diagrams and record the exact deployed revision before 4 PM.
- [ ] Before 4 PM, stop the backend on every laptop, including copies started by Docker or an AI agent. Keep them off until the presentations end.

**Which settings go where:**

| Where it runs | `CITY_URL` | `CITY_KEY` | `DATABASE_URL` | `SOURCE_LABEL` |
|---|---|---|---|---|
| Laptop | `http://localhost:12027` | Runner key | Neon `dev` | Its own: `laptop1`, `laptop2`… |
| Docker image on a laptop | `http://host.docker.internal:12027` | Runner key | Neon `dev` | Same as that laptop |
| Render, before the Evaluator email | The local value. Render can't reach it, so only check `/health`, `/events` and the portals | Runner key | Neon `main` | `live` |
| Render, for judging | Evaluator URL from the email | Evaluator key from the email | Neon `main` | `live` |

## Stop and restart rehearsal

The hosting provider and commands are team choices. Fill these rows from the actual deployment before submission. Do not submit placeholders or embed credentials.

| Required information | Team entry |
|---|---|
| Platform, service name and deployed revision | Render free web service `golden-hour` (Docker, Singapore), `https://golden-hour-stcc.onrender.com`. Deployed revision: fill in after the last push before 4 PM |
| Stop both backend and workers | In the Render Dashboard service list, select only the Golden Hour web service matching the URL above. Choose **Suspend** in the action menu and confirm. Record the live revision first. |
| Resume or restart | For a suspended service, select the same service and **Resume**. For an in-place restart of a running service, open **Manual Deploy → Restart service**. Verify the revision is unchanged. |
| Verify storage and source | Check the startup log for the main database label in [STACK.md](STACK.md) and `source=live`. Keep the City URL, credential and source label unchanged. Check `/health` and reopen a known case. |
| Verify recovery | Compare Admin → Activity before and after restart. Check later events and completed jobs, inspect Failures, and compare the case timeline and action count with the City dashboard. |
| Inspect retained records | Officer → Worklist → case. Admin → Model cost → case. Confirm the same run and epoch, outcome, holds and cost. |

These steps follow Render's [suspend and resume controls](https://render.com/changelog/suspend-and-resume-services-in-bulk-from-the-render-dashboard) and [restart documentation](https://render.com/docs/deploys). A live rehearsal is still required. Never redeploy the latest commit during a judged restart.

Rehearse on the local Runner while its clock is active. Note a case and pending request. Stop only your backend, allow events to accumulate, restart, and verify recovery without duplicate effects. Ensure the same procedure preserves deployed records. Do not stop or restart the organizers' infrastructure.

## Full run database checks

After the engine owner completes each S8 run at nine seconds per city minute, compare the dashboard with the application database. From `backend/` on Neon dev, run `uv run python tests/test_s8.py`. Each line identifies an inbox row, City run, epoch, creation time, status and speed. Select by timestamp as well as City ID because different sources can reuse IDs.

Run `uv run python tests/test_s8.py --event EVENT_NUMBER --cases CASE_COUNT` with the first number from that line and the actual case count from the dashboard. This read-only check reports unfinished jobs, closure gaps, unresolved writes and holds, cross-run rows and cost mismatches. An intentional timeout or a scheduled job beyond run end needs manual explanation. A clean database check cannot verify externally accepted amounts, action timing, correctness of a refusal or the next customer reply.

Record the deployed revision, run speed, case counts, unresolved findings and restart observations in the private team evidence log. Repeat on both full problems and under the CPU cap. Keep problem contents out of the repository.

## Google Form checklist

Use the link distributed during the event. Submit through the authorized form. Keep private fields out of the repository.

- [ ] Team name and team reference.
- [ ] Full public event API URL including the exact route, directly reachable without a redirect.
- [ ] Frontend URL, one admin login, one approved BCB login and one approved NEON login with event-only passwords.
- [ ] GitHub monorepo URL matching the deployment, including backend, frontend and any diagrams.
- [ ] Exact instructions to stop and restart the backend.
- [ ] Only completed optional tasks, with reproducible instructions for judges to verify each.

Keep the application online after submission. Preserve the evaluation run and its records for the judges' visit. Do not replace evaluation data with demonstration fixtures.

## Four-minute presentation if selected

The top ten teams present from deployed links. A fresh problem starts roughly five minutes before the presentation. Allow another four minutes for questions. Slides and video are unnecessary and discouraged. Any diagrams should already be in the submitted repository.

| Time | Show live | Explain |
|---|---|---|
| 0:00–0:35 | Running dashboard and a current case | How funds can move before cash-out and why a wrong freeze matters. |
| 0:35–1:45 | Case timeline and corroborated facts | How the system verified authority, traced an amount, selected the bank's rule and handled uncertainty. |
| 1:45–2:45 | Pending and completed actions, or recorded recovery evidence | How slow results, repeats, outages and restarts are handled. Identify any evidence from an earlier test honestly. |
| 2:45–3:25 | Bank-scoped view and admin view | What an officer can see, where visibility ends, and the estimated model cost. |
| 3:25–4:00 | Newest live event and outcome | Defend one tradeoff, identify a limitation and name the first improvement. |

If the live case has no freeze, show why the evidence supports the actual outcome. Do not force a specific story. Prepare direct answers grounded in the code and records.

## Engineering decision log

Update this with actual choices and measurements before presenting. Use observed results to support each claim.

| Decision | Alternative considered | Reason and remaining limit | Proof to collect |
|---|---|---|---|
| Durable intake and worker | Process an event entirely inline | Protects acknowledgement time. Requires recovery and coordination. | Observed response time and restart trace |
| Model-assisted extraction with explicit action checks | Delegate every decision to the model | Makes evidence and permission checks inspectable. May miss nuanced language. | One verified claim and one counterexample |
| Shared baseline with per-run document changes | Rebuild the library per message | Reduces repeated work. Must avoid stale or cross-run policy. | Same bank, simultaneous runs, different valid versions |
| Bank-specific views | Expose the full incident to every participant | Limits disclosure. Some context is redacted. | Same case viewed from two authorized banks |

Presentation marks prioritize engineering decisions (30), live system (25), fault tolerance (20), answers (15) and story/value (10). Details and the final score formula are in [PRD.md](PRD.md).


## Bonus verification after merge

The portal tests use temporary fictional rows. Run `uv run python tests/test_s7.py` from `backend/` with the separate port 8001 service on Neon dev. This verifies projections, structured feedback and a simulated decision consumer. Remove any claim of a live bonus from the submission unless the corresponding walkthrough succeeds on the merged system.

1. **Private logs.** Capture the application container’s combined stdout and stderr from before the start through the end of one full run. From `backend/`, pipe that stream to `uv run python tests/audit_logs.py`. For the application container named in S8, the PowerShell command is `docker logs golden-hour 2>&1 | uv run python tests/audit_logs.py`. Use UTF-8 output. Inspect only the counts. Both start and end must be present and phone and credential counts must be zero. Check that all worker, HTTP and model output went through the same stream. The scanner checks local, masked, international and Bangla formats. It cannot prove that an omitted log stream is safe. Never publish the raw logs.
2. **Linked cases.** Sign in as an approved officer. Open a case with a positively attributed transfer into an account also reached by a different attributed transfer in a second case in the same run. Find **Linked cases** and follow the reference. Confirm distinct outcomes and amounts. An officer who lacks the second case should see no link. Cash withdrawals, unknown recipients and zero-attribution transfers do not establish a link. A shared destination alone does not establish guilt.
3. **Money map.** Open a case with transfer records. Follow the time labels and bank arrows from debit to destination. Compare the transfer and traced amounts with **Transfers**, then compare the hold badges with **Freezes**. Choose **Traced only** to hide zero-attribution transfers. Check that cash exits are marked separately and no foreign account identifiers are visible.
4. **Officer corrections.** Open a closed case with a visible step at your own bank. Choose **Mark decision wrong**, select the step, an observed pattern and the check to repeat, then explain the mistake. Record the correction ID. The original case must stay closed. Inspect a later case at that bank with the same observed pattern. Confirm the decision actually performed the check, stayed within current official rules and recorded **Applied officer correction** with that ID and a concrete explanation. Another bank must not see that note.

### Merge contract for the decision engine

The engine calls the two async functions in `backend/app/domain/corrections.py` from `second_look()` in `domain/decisions.py`, before a case closes and before a freeze is lifted. They use an existing dict-row database connection. The portal never writes an application record.

- After recording trace facts and before a decision, call `await matching_reviews(conn, case_id, bank)`. For each review, use `review.category` to rerun the indicated verification or include its fixed `review.instruction` in the reasoning step. Use only the engine’s own evidence, authority and rule checks to decide.
- After actually performing the check, call `await record_review(conn, case_id, bank, review, how_applied)` in the transaction saving the decision. Give a bank-safe explanation based on what happened. Skip this call for a mere match or an unavailable check. Repeated application of the same correction to a case is idempotent.
- Matching requires a later case from the same source and bank with a matching fact. Only the newest correction per check is returned. Officer prose stays outside engine prompts. The original officer can read it on the source case.
- Ordinary Q&A must fetch active `bank_notices` for the message bank on each request. Include current notice content in any answer cache key. The freeze policy must never consult notices.
