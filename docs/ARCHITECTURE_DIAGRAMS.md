# Golden Hour architecture

One Docker service receives events, works on cases and serves the portal. A Node stage compiles the pages. At runtime there is one Python process and a Postgres database. The diagrams show what is deployed. Why a case is decided the way it is stands in [FRAUD_DECISIONS.md](../FRAUD_DECISIONS.md).

## Service and data

```mermaid
flowchart LR
    city[Byte City]
    models[Language models<br/>Gemini, then Groq]
    users[Admin and officers]
    subgraph web[One FastAPI process]
        intake[POST /events]
        worker[Six async workers]
        engine[Decision engine<br/>plain code]
        site[React static files]
        auth[Signed session and live access check]
        admin[Admin API]
        bank[Officer API]
    end
    subgraph db[Neon Postgres]
        queue[(Runs, inbox and jobs)]
        ledger[(Cases, steps, evidence, actions, freezes, costs)]
        rules[(Official documents)]
        notices[(Bank notices)]
        people[(Users and bank access)]
    end
    city -->|Events| intake --> queue
    queue <--> worker --> engine
    engine -->|Records, replies, bank actions| city
    engine -->|Text and scans to read| models
    engine <--> ledger
    rules --> engine
    notices -->|Ordinary questions only| engine
    users --> site --> auth
    auth --> people
    auth --> admin
    auth --> bank
    admin -->|Portal access| people
    queue --> admin
    ledger --> admin
    ledger --> bank
    rules -->|Read only| bank
    bank <--> notices
```

- No step of a case waits for a signed-in person. Suspending a bank in the portal changes portal access only.
- A model turns text and scans into fields, and words the answers to ordinary questions. It never decides about permission, amounts, evidence or deadlines. If no model answers, simple rules in code read the text, and the case says so.
- A bank's notices are never part of a decision about a freeze.

## How a case is decided

```mermaid
flowchart TD
    msg[Message with its files] --> read[Read into fields:<br/>what happened, amount, time, IDs]
    read --> want{What does the person want?}
    want -->|Ordinary question| answer[Answer from the official documents<br/>and this bank's notices]
    want -->|Details of somebody else's account| check[Full identity check.<br/>Nothing is shared in the chat]
    want -->|Lift a freeze| owner[Who owns the account,<br/>and where did the money come from?]
    want -->|Lost money| find{Is there such a payment<br/>in the bank's records?}
    find -->|No, also after asking| refuse[Close without a freeze]
    find -->|Yes| claim{Do the records<br/>support a theft?}
    claim -->|Unclear| ask[Ask the caller up to<br/>three short questions] --> claim
    claim -->|No| refuse
    claim -->|Yes| follow[Follow the money from account to account.<br/>The newest money counts as leaving first]
    follow --> judge{Does an honest explanation<br/>fit the receiver?}
    judge -->|Yes| spare[Leave the account alone,<br/>watch it and record why]
    judge -->|No| rule[Rule in force at this minute:<br/>document, evidence, approval, limit, channel]
    rule -->|Something is missing| collect[Get the statement,<br/>approval or police report] --> rule
    rule --> freeze[Ask the bank to freeze only the<br/>stolen money that is still there]
    freeze --> keep[Watch the account.<br/>Confirm or renew what is temporary]
    keep --> done{Nothing left to save,<br/>or last minutes of the run?}
    spare --> done
    done -->|No: look again after an event<br/>or two city minutes| follow
    done -->|Yes| second{Officer correction from<br/>a similar earlier case?}
    second -->|Yes, one second look| follow
    second -->|No| close[Close at the City: answer to the caller,<br/>report to the bank]
    owner --> fits{Does the explanation<br/>fit the records?}
    fits -->|Yes| lift[Lift the freeze] --> close
    fits -->|No| close
    check --> close
    refuse --> close
```

- `advance()` in `domain/decisions.py` is the only way a case moves on. It looks at the records and at what is saved, and starts what is missing. So it can run again at any time: after an event, after a while or after a restart.
- A rule change during a run adds its document for that run only. Freezes under review are confirmed again with the evidence that the new rule asks for, also in closed cases.
- Every case closes about two and a half city minutes before the end of the run, with what is certain by then.

## Delivery, actions and restart

```mermaid
sequenceDiagram
    participant C as City
    participant H as Event route
    participant P as Postgres
    participant W as Worker
    C->>H: Event with bearer key
    alt Wrong key
        H-->>C: 401
    else Connection check
        H-->>C: 200
    else Event of a run
        H->>P: Lock the run, find its epoch
        H->>P: Save event and job in one transaction, once
        H-->>C: 200
    end
    W->>P: Take a due job with a 60-second lease
    W->>P: Save the action with its key and body
    W->>C: Send the action with that key
    alt Answer
        C-->>W: Accepted, with the minute of the result
        W->>P: Save the answer, sleep until then
    else No answer
        W->>C: Look in the bank's list, or send the same key again
    end
    Note over W,P: After a crash the lease runs out and the job is taken again
    W->>C: At the start: fetch the run's time and all events
    W->>P: Save what was missed, wake every open case
```

The source label keeps the jobs of different computers apart. A new token for a bank that had joined already means that the City started again, so a new epoch begins. [ARCHITECTURE.md](../ARCHITECTURE.md) explains the retry keys. OHB ignores them, so an unanswered request to OHB is looked up in its list first.

## Who may see a case

```mermaid
flowchart TD
    R[Request] --> S{Valid signed session?}
    S -->|No| U[401]
    S -->|Yes| DB[Read the person and the bank in Postgres]
    DB --> A{Approved for this route?}
    A -->|No| X[403]
    A -->|Admin| D[Activity, failures and spend]
    A -->|Approved officer and bank| B{Is the bank part of the case?}
    B -->|No| Z[404]
    B -->|Yes| V[Steps for this bank]
    B -->|Yes| M[Messages and files of its own customers]
    B -->|Yes| F[Own accounts, and the path of the money<br/>without other banks' accounts]
```

A step that concerns several banks is saved as two lines. Only the acting bank's line holds documents, evidence and the result.

## Optional views and officer corrections

```mermaid
flowchart LR
    transfers[(Traced transfers)] --> view[What this bank may see]
    holds[(Freezes)] --> view
    view --> map[Map of the money]
    view --> link[Linked cases: same receiving<br/>account in this run]
    officer[Officer] --> closed{Own step in a closed case?}
    closed -->|Yes| notes[(Correction:<br/>pattern and what to check)]
    notes --> match{Later case with the same<br/>pattern at this bank?}
    match -->|Yes| again[Second look with fresh records]
    again --> applied[(What was checked,<br/>and whether the result changed)]
    applied --> timeline[Timeline of the later case]
```

A correction is neither a fact nor a permission: the same official rules decide again. The officer's own words are never sent to a model. [RUNBOOK.md](../RUNBOOK.md) says how to try each optional part.
