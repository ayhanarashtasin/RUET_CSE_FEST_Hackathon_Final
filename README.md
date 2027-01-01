# Golden Hour

One service for the five fictional banks of Byte City. People report stolen money, and the service has to find it and ask the banks to freeze the right amount before it is cashed out. Built for RUET CSE Fest 2K27, Mission 02. All data is fictional.

## What works now

- **Messages:** people write in Bangla, Banglish or English, sometimes with a scanned SMS or police report. Thefts, requests to lift a freeze and questions about other people's accounts become cases. Everything else gets a direct answer in the person's language.
- **Cases:** each case runs to its end without a person. The service finds the payment in the banks' records, follows the money from account to account, decides for each receiver whether it looks honest, and asks that bank to freeze only the stolen amount that is still there.
- **Bank rules:** all 97 official documents are loaded. The rules in force at that minute decide which evidence, approval, limit or channel a request needs. A rule that changes during a run counts for that run only, also for freezes of closed cases.
- **Explanations:** every step is saved with its reason, documents and evidence, as it happens.
- **Failures:** events are saved before they are answered. After a crash the service fetches what it missed and carries on. A freeze request without an answer is looked up in the bank's list before it is sent again, so money isn't frozen twice.
- Logs contain no keys, tokens, phone numbers or customer text.
- **Portals:** the admin approves and suspends people, and sees activity, failures and what the models cost. An officer sees only the cases of their own bank: the timeline, freezes, a map of the money, linked cases and the official documents. Officers can write notices for customers and mark a decision in a closed case as wrong. Before a later, similar case closes, that point is then checked a second time.

A language model only reads: it turns messages and scans into data. Permissions, amounts, evidence and deadlines are plain code. If no model answers, simple rules in code read the text.

[docs/ARCHITECTURE_DIAGRAMS.md](docs/ARCHITECTURE_DIAGRAMS.md) shows how the parts fit together, [RUNBOOK.md](RUNBOOK.md) how to release, restart and check it, and [AGENTS.md](AGENTS.md) the latest state.

## Open the portals on a laptop

You need Node 24. In `frontend/`, run `npm ci` and `npm run build`, then start the backend as described below and open <http://127.0.0.1:8000/>. The first start creates one admin, one BCB officer and one NEON officer from `JWT_SECRET` and the three `SEED_*` email and password pairs in `.env`. Suspensions survive a restart.

While you work on the screens, `npm run dev` in `frontend/` shows changes at once. Its proxy expects the backend on port 8001. The portal checks `tests/test_s6.py` and `tests/test_s7.py` also use port 8001. Run them only while nobody else uses the `dev` database: for a moment they suspend NEON.

## Run it on a laptop

You need [uv](https://docs.astral.sh/uv/) and Docker.

1. Start the Test Runner:

   ```powershell
   docker run -d --rm --name byte-city-runner -p 127.0.0.1:12027:12027 --add-host=host.docker.internal:host-gateway naim145/byte-city-test-runner
   ```

2. Open <http://localhost:12027>, register the team with the event API URL `http://host.docker.internal:8000/events`, and copy the key.
3. Copy `.env.example` to `.env`. Fill in `CITY_KEY`, the `DATABASE_URL` of the Neon branch `dev`, and a `SOURCE_LABEL` that no other computer uses.
4. Start the backend from `backend/`:

   ```powershell
   uv run uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload --loop asyncio:SelectorEventLoop
   ```

   Keep `--loop` on Windows. Without it every database query fails.

The log must show the right database and your own label, for example `db=ep-spring-waterfall source=laptop1`. The tables are created at the first start.

## Check it

| What | How | Expected |
|---|---|---|
| Alive, with its database | <http://localhost:8000/health> | `{"status":"ok","database":"ok"}` |
| Self-checks | In `backend/`, each with `uv run python`: `tests/test_s1.py`, `tests/test_rules.py`, `tests/test_intake.py`, `tests/test_tracer.py`, `tests/test_cases.py` | Each ends with "passed". They use the `dev` database and a stand-in City, call no model, and delete their own rows |
| Connection | **Check connection** in the Runner's dashboard | `Us to you: connected` |
| A real run | Start `test-1` in the dashboard | Every joining bank connects, then the clock starts |
| Repeated event | Open a sent event, press **Send again** | The log shows `duplicate=True`, and nothing happens twice |

## Run the Docker image

```powershell
docker build -t golden-hour .
docker run --rm -p 8000:8000 --env-file .env -e CITY_URL=http://host.docker.internal:12027 golden-hour
```

Render uses the same image and sets `PORT` itself. It needs the variables from [.env.example](.env.example), with the Neon branch `main` and `SOURCE_LABEL=live`. [RUNBOOK.md](RUNBOOK.md) has the release steps.

## Where things are

| File in `backend/app/` | What it does |
|---|---|
| `api/events.py` | Checks the key, finds the right run, saves the event and its job |
| `worker.py` | Runs the jobs, tries again after a failure, picks up work after a crash |
| `city_client.py` | Calls Byte City, at most 8 requests a second per run |
| `domain/decisions.py` | What to do with a message, and what to do next in a case |
| `domain/cases.py` | One case: its timeline, its actions at the banks, and their results |
| `domain/tracer.py`, `domain/judge.py` | Follow the money, and decide whether a receiver looks honest |
| `domain/rules.py` | The official bank rules, and how a rule change is read |
| `domain/intake.py`, `domain/texts.py` | Read messages, answers and files, and write the replies |
| `llm/router.py` | Asks a language model, tries the next one if it fails, and records the cost |
| `schema.sql`, `db.py` | The tables and the connection pool |
| `logging_utils.py` | The only way to log. Removes private data |
| `config.py`, `main.py` | Settings, start and stop, `/health` |

`scripts/prepare_documents.py` reads the 97 documents from Byte City into `data/prepared_documents.json`. Run it again if Byte City's library changes.

The plan and the rules start in [AGENTS.md](AGENTS.md).
