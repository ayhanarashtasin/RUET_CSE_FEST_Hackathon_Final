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
| Verified milestone | **S1 is complete: all 5 gates passed** (1 January). **Laptop**, 11:38–11:46 AM, real Runner, Neon `dev`: **Check connection** → `200` and `Us to you: connected`. `test-1` at 9 seconds: all 4 joining banks connected, `RUN_STARTED` arrived, and all 8 events are in Neon, the same as in the City's inbox. Every job ran once. **Send again** on events 1 and 2 → still one row and one job each, and the backend connected no bank again. (The extra NEON connect and the `403` at 11:44 in the Runner's log came from a separate test script.) Stopped in the dashboard → `RUN_ENDED` saved, run `ended`. **Render**, 12:07 PM: `/health` → `200`. `/events` → `401` without the key, `200` with the key and a `CONNECTION_CHECK`. `/events/` → `404`, no redirect. Its log shows `db=ep-raspy-waterfall source=live`, and it made the 17 tables in `main` |
| Live service | `https://golden-hour-stcc.onrender.com` (Render, free plan, Docker, Singapore), from the GitHub repository `RUET_CSE_FEST_Hackathon_Final`. Event API URL for the form: `https://golden-hour-stcc.onrender.com/events`. Always `https`: the `http` address redirects, and the City counts that as no answer. **Every push to `main` on GitHub goes live by itself.** Stop pushing before 4 PM |
| Last passing check and evidence | `uv run python tests/test_s1.py` in `backend/` passes in 18 s. Startup log: `db=ep-spring-waterfall source=laptop1`. Backend killed for a minute during the run: the City sent the missed message again, it was saved once, and the run went on in the same epoch. 195 real log lines held no key, token, phone number or customer text. The Docker image with 0.1 CPU and 512 MB was healthy after 13 s and used 50 MB. Earlier session: Gemini `gemini-2.5-flash` read the scanned `BC-C08.pdf` and Bangla; Groq `qwen/qwen3.8-27b` gave Banglish JSON in 61 ms; `gh` CLI signed in |
| Not checked yet | A Runner container that was really replaced: only simulated events tested the epoch rule. Saving an event on Render: none was sent, because it would stay in the database the judges see. It should be fast, since a database round trip takes about 2 ms there instead of 60 ms, and an event needs 3. On the laptop `/events` took 0.2–0.4 s, but 0.65 s and 1.27 s once each, most likely slow Wi-Fi. Our goal is 1 s, the City's limit 5 s |
| Unresolved dependency | **Judge accounts:** the `SEED_*` values are on Render, but nothing creates the users until S6. **Keep-alive:** the 5-minute `/health` ping is not set up, so the free service sleeps after 15 minutes without a request. **Evaluator:** Render still has the Runner's `CITY_URL` and key. Replace both when the email comes. **Repository:** private. Open it to the judges when you submit. **Teammates:** point `DATABASE_URL` in your own `.env` to `dev` and set your own `SOURCE_LABEL` |
| Next task | In parallel: **A → S2**. **B → S6**. All tables of STACK.md §4 already exist in `dev` and `main` |
| Owner and files being edited | Nobody is editing. Owners are in TASKS.md. For A: `MESSAGE` and later events are saved but not handled yet, so add them to `HANDLERS` in `worker.py`. `Dockerfile`: S2 adds `COPY data`, S6 adds the Node stage |
