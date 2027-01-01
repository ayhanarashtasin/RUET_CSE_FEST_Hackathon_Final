# Golden Hour · Start here

**Goal** — Build one deployed service that investigates suspected theft across five fictional banks, protects the supported amount before cash-out, corrects mistakes and explains every decision. An officer can inspect a case, but the case must finish on its own.

This is the planning pack for RUET CSE Fest 2K27, Byte City Mission 02. What exists so far is in the handoff table at the end of this file. Keep all ten files together in the repository root. Give any coding agent this file explicitly at the start of a session.

## First ten minutes

1. Read [PRD.md](PRD.md) for the nine-page requirement map. Check the current build, unfinished work and time left. Pick the smallest missing behavior you can show end to end.
2. Follow [BYTE_CITY_API.md](BYTE_CITY_API.md) to open the documented interface. Verify the connection exchange, event envelope and simplest reply first. Record confirmed details there. Lines marked **(not tried)** still need a real run. Never invent missing fields.
3. Check deployment access, persistent storage, model quota, Bangla handling and a scanned PDF early. Work on independent pieces if one dependency is missing. Never paste keys into chat, commits, logs or this file.
4. First milestone → a genuine Runner event is accepted once, produces a reply through the City API and appears in a durable timeline after a restart. Get a public deployment running early.

## Choose the relevant guide

| Task | Guide |
|---|---|
| Scope, exclusions, page references and judging priorities | [PRD.md](PRD.md) |
| Locked tech stack, the two databases, Windows start command, DB schema, LLM router & private logs | [STACK.md](STACK.md) |
| Build order for two people, slices S1–S9 and their checks | [TASKS.md](TASKS.md) |
| Byte City v1 endpoints, events, errors and the official bank rules | [BYTE_CITY_API.md](BYTE_CITY_API.md) |
| Event processing, retry keys, job claiming, city clock and recovery | [ARCHITECTURE.md](ARCHITECTURE.md) |
| How to decide a case: authority, tracing, honest or stolen, timing and release | [FRAUD_DECISIONS.md](FRAUD_DECISIONS.md) |
| Admin and officer pages, visibility, notices and audit views | [PORTALS.md](PORTALS.md) |
| Expected outcomes, coverage, fault tests and optional checks | [TEST_PLAN.md](TEST_PLAN.md) |
| Release, submission, restarts and live demonstration | [RUNBOOK.md](RUNBOOK.md) |

Read the relevant guide before editing its feature. Keep one authoritative description of each detail. If two files disagree, the file this table names for the topic wins. Correct the other one. The printed brief sets the requirements. The documented City interface defines the actual requests, events and responses. If a bank document conflicts with an API result, follow the API result and record the discrepancy.

## Suggested sequence from 10:45 AM

Replanned on 1 January at 10:45 AM, when no code existed. These are proposed checkpoints in Rajshahi local time. If you are behind, start from the earliest missing milestone and keep the final testing window.

| Time | Engine (A) | Screens and deployment (B) |
|---|---|---|
| 10:45–11:45 AM | S1: events saved, banks connected, **Check connection** green | Repository, Render with Neon `main`, sign-in |
| 11:45 AM–1:00 PM | S2, then one BCB or DOEL theft closed end to end, one refusal, one ordinary question | S6: worklist and case timeline with real records |
| 1:00–2:30 PM | Scheduled prayer and lunch break | Scheduled prayer and lunch break |
| 2:30–3:05 PM | NEON, OHB, SKY, releases, rule change, restart (S4, S5) | Admin, documents, notices |
| 3:05–3:25 PM | S8: one full run with the Docker image. Every case closes | Check both portals during the run |
| 3:25–3:50 PM | S9: Evaluator credentials, links, restart steps | S9: judge logins, repository, form. Submit early |
| 3:50–4:00 PM | Buffer. Laptop backends are off. At 4 PM stop changes | Buffer |

[TASKS.md](TASKS.md) says who owns which files. With more teammates, separate out deployment and testing. Agree on shared case and action fields before parallel edits. Assign one writer per shared file.

## Rules for every session

- Only team members may work on the entry. Build during the event. Exclude code written by the team before the event. AI coding tools and public libraries are allowed. Every submitted choice must be explainable by the team.
- Use the Runner and Evaluator only via their API and dashboard. Never inspect or decode the image contents, read City storage, attack infrastructure or target other teams.
- Laptops use the Neon `dev` database, each with its own `SOURCE_LABEL`. Only Render uses `main`. Never copy a laptop's `DATABASE_URL` to Render. Stop every laptop backend before 4 PM.
- Use fictional data only. Never tailor logic to one problem, person or account. Keep keys, team reference, judges' problems and demos private from other teams.
- Acknowledge quickly. Authorize before acting or revealing information. Never let model text grant permissions. No human approvals in the case path. Do not confuse bank API approval with portal approval.
- Protect the required features before adding bonuses. The 30 marks for fraud handling and 20 for backend reliability make an explainable, restart-safe case the highest priority.
- After each change, exercise its relevant check. Record what ran, the observed result and remaining risk. Never mark a mock response as a Runner or Evaluator pass.

## Handoff for the next session

Replace this small block as work progresses. Keep sensitive data out.

| Field | Current status |
|---|---|
| Verified milestone | **S1–S8 work with the real Runner and Neon `dev`** (1 January). Both full problems ran at the same time, at 9 seconds per minute, in the Docker image with Render's limits: `test-7` closed 5 of 5 cases (R-57), `test-8` 9 of 9 (R-58). Every freeze and release is the same at the City. Both ran again with the last build (R-61, R-62), and all other practice problems closed every case too. Every result is in the [evidence register](TEST_PLAN.md#evidence-register). The screens (`s6-screens`) are merged |
| Live service | `https://golden-hour-stcc.onrender.com` (Render, free plan, Docker, Singapore), from the private GitHub repository `RUET_CSE_FEST_Hackathon_Final`. Event API URL for the form: `https://golden-hour-stcc.onrender.com/events`. Always `https`: the `http` address redirects, and the City counts that as no answer. **Every push to `main` on GitHub goes live by itself.** The last program change is commit `7012be2` |
| How to check again | In `backend/`, all with `uv run python`: `tests/test_s1.py`, `test_rules.py`, `test_intake.py`, `test_tracer.py`, `test_cases.py`. With the service on port 8001: `test_s6.py`, `test_s7.py`, and `test_s8.py --event N --cases N` after a run |
| Not checked yet | **A run on Render:** the practice City on a laptop can't reach it, so the Evaluator's run will be the first. **A Runner container that was really replaced:** only simulated events tested that rule. **Linked cases** in a real run. **Messages about a court order, a blocked card or spam** in a real run: only our own examples were tried. **Gemini's daily limit:** unknown. If Gemini refuses, Groq answers |
| Unresolved dependency | **Evaluator:** Render still has the Runner's `CITY_URL` and key. Replace both when the email comes, then follow [RUNBOOK.md](RUNBOOK.md). **Repository:** private. Open it to the judges when you submit. **Sign-in:** one sign-in takes about 2 seconds on Render, and nothing limits how many people try at once. **Second safety net:** the service keeps itself awake. A free monitor for `/health` would also wake it if it ever stops |
| Next task | **S9:** set the Evaluator's address and key on Render, submit the form, switch off auto-deploy after the last push, and stop every laptop backend before 4 PM |
| Owner and files being edited | Nobody is editing. Engine: `worker.py`, `domain/`, `llm/`. Screens: `api/auth.py`, `api/admin.py`, `api/portal.py`, `main.py`, `frontend/`. Columns newer than the first tables are at the end of `schema.sql` |
