# Golden Hour architecture

One Docker service serves the browser, receives events and runs workers. The Node stage compiles static files. The runtime uses Python and Postgres. These diagrams cover intake, recovery and the portal. The [investigation guide](../FRAUD_DECISIONS.md) describes decision policy separately.

## Service and data boundaries

~~~mermaid
flowchart LR
    city[Byte City]
    users[Admin and officers]
    subgraph web[FastAPI service]
        intake[POST /events]
        worker[Four async workers]
        site[React static files]
        auth[Signed session and live access check]
        admin[Admin API]
        bank[Officer API]
    end
    subgraph db[Neon Postgres]
        queue[(Runs, inbox and jobs)]
        ledger[(Cases, evidence, actions, holds and costs)]
        people[(Users and bank access)]
        rules[(Official documents)]
        notices[(Bank notices)]
    end
    city --> intake --> queue
    queue <--> worker
    worker -->|City API| city
    users --> site --> auth
    auth --> people
    auth --> admin
    auth --> bank
    admin -->|Manage portal access| people
    ledger --> admin
    queue --> admin
    ledger --> bank
    rules -->|Read only| bank
    bank <--> notices
~~~

The event handler and worker do not depend on a signed-in human. A bank suspension changes the portal access table only. Bank connection state remains in the run. Officers can update notices for customer questions. Official documents have no portal write route.

## Durable delivery and restart

~~~mermaid
sequenceDiagram
    participant C as City
    participant H as Event handler
    participant P as Postgres
    participant W as Worker
    C->>H: Event with bearer credential
    alt Invalid credential
        H-->>C: 401
    else Connection check
        H-->>C: 200
    else Run event
        H->>P: Lock source and City run, resolve epoch
        H->>P: Insert unique inbox event and job in one transaction
        P-->>H: Committed or duplicate
        H-->>C: 200
        W->>P: Claim due job with 60-second lease
        alt Worker completes
            W->>P: Save result if attempt still owns lease
        else Worker process stops
            W->>P: Reclaim expired lease after restart
        end
    end
~~~

The source label separates worker queues. A repeated event number within the same run is deduplicated. A new bank token for a previously joined bank can start a new epoch before deduplication. Durable intake alone does not guarantee exactly-once external actions. See [recovery and retry keys](../ARCHITECTURE.md).

## Who may inspect a case

~~~mermaid
flowchart TD
    R[Request] --> S{Valid signed session?}
    S -->|No| U[401]
    S -->|Yes| DB[Read current user and bank in Postgres]
    DB --> A{Approved for this route?}
    A -->|No| X[403]
    A -->|Admin| D[Operational records and spend]
    A -->|Approved officer and bank| B{Bank in involved_banks?}
    B -->|No| Z[404 on case detail]
    B -->|Yes| V[Only steps listing the bank in visible_banks]
    B -->|Yes| M[Only matching message bank for text and file evidence]
    B -->|Yes| F[Local accounts and redacted cross-bank flow]
~~~

All runs are available through these checks. The worklist sorts by case creation time. The database anchors the city clock for each run. The browser advances it using elapsed time and the run's speed until the next refresh. It never schedules bank actions.

## Optional case views and review checks

~~~mermaid
flowchart LR
    transfers[(Traced transfers)] --> visibility[Officer case projection]
    holds[(Freezes)] --> visibility
    visibility --> map[Bank lanes and traced amounts]
    visibility --> link[Visible cases sharing a destination in this run]
    officer[Officer] --> closed{Own visible step in a closed case?}
    closed -->|Yes| notes[(Correction and structured tags)]
    notes --> match[Match same bank and source on a later case]
    facts[(Current case facts)] --> match
    match -. Fixed verification prompt .-> decision[Engine decision]
    decision -. Record only after verification .-> applied[(Applied corrections)]
    applied --> timeline[Same bank timeline]
~~~

The dotted arrows are the merge points for the engine owner. The [runbook](../RUNBOOK.md#merge-contract-for-the-decision-engine) specifies the call order and explains how to distinguish a suggested check from one the engine performed. The portal never sends officer notes to a model.

## Review after merging

Check the actual worker handlers against the [implementation plan](../TASKS.md) and add any new engine paths to the service diagram before submitting. The [release checklist](../RUNBOOK.md) separates local fixtures, full-run observations and deployment evidence.
