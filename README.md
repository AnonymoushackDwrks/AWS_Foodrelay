# FoodRelay

> **Zero-fleet, concurrency-safe peer relay protocol on AWS** that turns students' existing campus walks into reliable micro-deliveries — with `3R–1S` batching, a two-phase anti-prank commit lock, privacy-safe Honor Scores, blind OTP handoffs, idempotent rewards, and a live 3-page test simulator.
>
> Built for **Winter Hacks (Bharat Builds Tour #3 · WeMakeDevs × AWS Builder Center)**.

---

## Architecture

```mermaid
flowchart LR
    subgraph Client["3-Page Live UI (web/)"]
        S["/source (Carrier S)"]
        R["/receiver (Customer R)"]
        M["/monitor (Audit & Clock)"]
    end

    subgraph API["API Layer (Local / AWS)"]
        SRV["server.py (Stdlib HTTP + Idempotency-Key)"]
        APIGW["Phase 2: API Gateway HTTP + Lambda"]
    end

    subgraph Core["Pure Domain Engine"]
        ENG["relay.py (Matching, Locking, Batching, OTP, Rewards)"]
    end

    subgraph Storage["Pluggable StateStore (store.py)"]
        MEM["InMemoryStore (Optimistic Lock)"]
        DDB["Phase 2: DynamoDBStore (ConditionExpression + TTL)"]
    end

    S & R & M --> SRV
    S & R & M -.-> APIGW
    SRV --> ENG
    APIGW -.-> ENG
    ENG --> MEM
    ENG -.-> DDB
```

---

## Key Innovations (Why This Is Not a Generic Delivery App)
- **Zero-Fleet Piggyback Routing (`3R–1S`):** Reuses trips students are already walking — shares a parent batch `B*` while keeping every order independent.
- **Two-Phase Anti-Prank Lock:** Soft hold + `expected_bill_time` + **5-min buffer** → irreversible **billing commit lock** (plus **two-stage mutual cancel** after billing in Phase 1).
- **Privacy-Safe Trust Layer:** Exposes **Honor Score %** and average `★` rating only (**never raw order counts**); phone numbers hidden until accept; blind **4-digit OTP** visible only to `R`.
- **Idempotent Rewards Ledger:** Append-only non-cash points (`+10 pts` per OTP handoff, `+5 pts` batch-of-3 bonus = `35 pts` total; duplicate `event_id`s rejected).
- **Concurrency Safety:** `StateStore` enforces optimistic version locking (`ConcurrencyConflictError`), proven live with the built-in **Concurrent Double-Accept Race** scenario.
- **Idempotency-Key Support:** Mutating `POST` routes cache responses per `Idempotency-Key` header so retries on flaky campus Wi-Fi never double-execute.

---

## Synthetic Evening Benchmark (`benchmark.py`)

9 dinner orders across 3 campus destinations, 3 carriers:

| Mode | Completed | Fulfilment | Trips Used | Orders / Trip | Points | Walk Saved |
|---|---:|---:|---:|---:|---:|---:|
| `1R–1S` | 3 / 9 | 33.3% | 3 | 1.0 | 30 pts | 0 min |
| **`3R–1S`** | **9 / 9** | **100.0%** | **3** | **3.0** | **105 pts** | **60 min** |

---

## Quick Start (Local 3-Page Simulator)

```powershell
python server.py
```

Open all 3 pages side-by-side (auto-synced every 1s on one shared session):
- Hub: `http://127.0.0.1:8000/`
- Source (`S`): `http://127.0.0.1:8000/source?student=ST04`
- Receiver (`R`): `http://127.0.0.1:8000/receiver?student=ST01`
- Interaction Monitor: `http://127.0.0.1:8000/monitor`

Run automated tests & benchmark:
```powershell
python -m unittest discover -s tests -v
python benchmark.py
```

---

## Phase 1 Wired API Routes (`server.py`)

Core routes (`M1 + M2`): `GET /api/view/source`, `GET /api/view/receiver`, `GET /api/view/monitor`, `GET /api/snapshot`, `POST /api/orders`, `POST /api/orders/cancel`, `POST /api/source/status`, `POST /api/orders/accept`, `POST /api/orders/expected-bill`, `POST /api/orders/bill`, `POST /api/orders/withdraw`, `POST /api/orders/delivering`, `POST /api/orders/verify-otp`, `POST /api/orders/kitchen-delay`, `POST /api/orders/report-issue`, `POST /api/orders/resolve-review`, `POST /api/orders/rate`, `POST /api/clock/advance`, `POST /api/clock/jump`, `POST /api/demo/scenario`, `POST /api/reset`.

Phase 1 contract routes (ready for PRs `#1–#2`):
- `POST /api/orders/dispatch` → `engine.dispatch_order`
- `POST /api/orders/offer-respond` → `engine.respond_to_offer`
- `POST /api/orders/cancel-request` → `engine.request_mutual_cancel`
- `POST /api/orders/cancel-respond` → `engine.respond_mutual_cancel`
- `POST /api/orders/chat` → `engine.send_chat_message`
- `GET  /api/audit/verify` → `engine.verify_audit_chain`
- `GET  /api/demand-pulse` → `engine.get_demand_pulse` *(built-in anonymous fallback active)*

---

## Team Workflow & Merge Gate
- Rules & file ownership: [RULES.md](RULES.md)
- Parallel phases & Issues: [TEAM_PHASE_PLAN.md](TEAM_PHASE_PLAN.md)
- Master roadmap: [MASTER_PLAN.md](MASTER_PLAN.md)
- Live tracker: [IMPLEMENTATION_PLAN.md](IMPLEMENTATION_PLAN.md)

Before opening or merging any PR:
```powershell
python tools/merge_check.py --role core       # Teammates
python tools/merge_check.py --all-prs         # Master reviews all open GitHub PRs
```
