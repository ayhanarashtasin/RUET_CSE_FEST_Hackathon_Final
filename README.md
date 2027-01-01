# Golden Hour

One service for the five fictional banks of Byte City. People report stolen money, and the service has to find it and ask the banks to freeze the right amount before it is cashed out. Built for RUET CSE Fest 2K27, Mission 02. All data is fictional.

## What works now

- Byte City sends events to `POST /events`. Each one is saved once in Postgres and then answered, normally in less than half a second. A background worker does the rest.
- The service connects every bank that joins a run, and follows the run's start, city clock and end.
- After a crash or a restart it carries on with the same run. Byte City sends the missed events again, and they are saved then.
- A new Test Runner container starts again at `R-1`. Its run gets its own records, and the old ones stay. So far only the self-check has tested this, with simulated events.
- Logs contain no keys, tokens, phone numbers or customer text.

- The admin can approve and suspend access, review activity and failures, and reconcile model costs. Officers can inspect authorized cases, review documents and manage their own notices.

Officers can follow transfers on a bank-by-bank map, open other authorized cases sharing a traced destination, and flag a decision on a closed case. The [bonus walkthrough](RUNBOOK.md#bonus-verification-after-merge) distinguishes local checks from live proof and identifies the engine hooks needed for feedback to affect later decisions.

See the [architecture diagrams](docs/ARCHITECTURE_DIAGRAMS.md) and [release checklist](RUNBOOK.md). Validate investigation behavior on the combined engine build before submitting.

## Inspect the portal locally

Use Node 24. In `frontend/`, run `npm ci` and `npm run build` before starting FastAPI. Configure `JWT_SECRET` and all three `SEED_*` email and password pairs privately. The initial seed creates an admin and approved BCB and NEON officers. Existing suspensions survive restart.

For a separate Windows portal session run the following from `backend/` on Neon dev.

~~~powershell
$env:SOURCE_LABEL = "portal-local-unique"
uv run uvicorn app.main:app --host 0.0.0.0 --port 8001 --reload --loop asyncio:SelectorEventLoop
~~~

Choose a distinct label for each laptop. Open <http://127.0.0.1:8001/> or use `npm run dev` in `frontend/` for the Vite proxy. In a second backend terminal run `uv run python tests/test_s6.py` during an idle development window. It briefly suspends NEON portal access, restores it, and removes its fixtures. It never starts the Runner. For the full-run audit see [the runbook](RUNBOOK.md#full-run-database-checks).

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
| Self-check | `uv run python tests/test_s1.py` in `backend/` | `S1 self-check passed`. It uses the `dev` database, a stand-in City, and deletes its own rows |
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
| `schema.sql`, `db.py` | The tables and the connection pool |
| `logging_utils.py` | The only way to log. Removes private data |
| `config.py`, `main.py` | Settings, start and stop, `/health` |

The plan and the rules start in [AGENTS.md](AGENTS.md).
