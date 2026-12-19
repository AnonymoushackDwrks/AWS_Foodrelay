# FoodRelay — 4-Person Team Phase Plan & AWS Split

> **Team Size:** 4 (`master` + `core` + `ui` + `aws`)
> **Repo:** `https://github.com/AnonymoushackDwrks/AWS_Foodrelay`
> **Rule:** Every member finishes their Issue on their own branch → passes `python tools/merge_check.py` → `master` merges ALL phase Issues → **Phase Integration Test** passes → team advances to the next phase.

---

## 1. Strategic Split: Amazon-Less First vs. Amazon-First

| Component | Track | Why? |
|---|---|---|
| Core matching (`Layer 1 Time → Layer 2 Location → Batch`) | **Amazon-Less First** | Pure Python; runs identically locally and inside AWS Lambda |
| Rapido-style Auto-Dispatch (`OPEN → OFFERED → ACCEPTED`) | **Amazon-Less First** | Pure state machine logic; easy to verify with unit tests |
| Two-Stage Mutual Cancel (`CANCEL_REQUESTED → CANCELLED_MUTUAL / MANUAL_REVIEW`) | **Amazon-Less First** | Critical invariant; best proved exhaustively locally first |
| In-App Order Chat (`messages[]`) | **Amazon-Less First** | Simple per-order list; works on both `InMemoryStore` and `DynamoDBStore` |
| Honor-Gated Privileges, Demand Pulse, Thermal Guard | **Amazon-Less First** | Pure domain rules inside `relay.py` |
| SHA-256 Hash-Chained Audit Log | **Amazon-Less First** | Pure Python `hashlib`, zero external service needed |
| 3-Page Simulator UI + Minimal **Leaflet/OSM** Map | **Amazon-Less First** | Static HTML/CSS/JS; deploys unchanged to S3/Amplify later |
| **DynamoDB Storage (`aws_store.py`)** | **Amazon-First** | DynamoDB `ConditionExpression` locking differs completely from SQL/files — build directly for DynamoDB (don't waste time on SQLite/Postgres!) |
| **API Gateway + Lambda + SAM (`template.yaml`)** | **Amazon-First** | Real routing, CORS, env vars, and cold-start handling belong in SAM directly |
| **S3 / Amplify Frontend Hosting + Deploy Script** | **Amazon-First** | Skip Docker/nginx completely; deploy static `web/` straight to AWS |
| **Optional SNS Demand Pulse / Bedrock NL Parser** | **Amazon-First** | Cloud-native integrations with simple local fallback flags |
| **Optional Amazon Location (`Pedestrian` route API)** | **Amazon-First** | Only if API key is set; otherwise UI uses free OSRM `foot` routing |

---

## 2. Phase-by-Phase Parallel Issues (12 Clean Issues)

### **PHASE 1 — Parallel Build (No Blockers! Everyone Starts Simultaneously)**
*Goal: Complete all M2.5 protocol innovations locally + AWS SAM/DynamoDB skeleton in parallel.*

| Issue ID | Owner Role | Branch | Owned Files | Deliverable & Acceptance Criteria |
|---|---|---|---|---|
| **P1-MASTER-0** | `master` | `main` | `RULES.md`, `TEAM_PHASE_PLAN.md`, `tools/merge_check.py`, `server.py` | Commit current M1+M2 baseline, rules, merge checker; publish Issues; review/merge PRs |
| **P1-CORE-1** | `core` | `feat/p1-core-dispatch-cancel` | `relay.py`, `tests/test_phase1_core.py` | **Auto-Dispatch** (`OFFERED` + 2-min timeout re-dispatch) + **Two-Stage Mutual Cancel** (`CANCEL_REQUESTED` → approve `CANCELLED_MUTUAL` / reject `MANUAL_REVIEW`) + unit tests |
| **P1-CORE-2** | `core` | `feat/p1-core-trust-chat` | `relay.py`, `tests/test_phase1_trust.py` | **In-App Order Chat** (`send_message` unlocked after accept) + **Demand Pulse** + **Thermal Freshness Guard** + **Honor-Gated Privileges** (`85+/60–84/<60`) + **SHA-256 hash-chained audit log** (`verify_audit_chain()`) |
| **P1-UI-1** | `ui` | `feat/p1-ui-v25` | `web/source.html`, `web/receiver.html`, `web/monitor.html`, `web/app.js`, `web/styles.css` | UI for Auto-Dispatch offer accept/decline banner, Two-Stage Mutual Cancel buttons, Order Chat drawer, Demand Pulse banner, Warmth warning, Verify Chain button (use API stubs/contracts below; gracefully handle missing endpoints until Master wires `server.py`) |
| **P1-UI-2** | `ui` | `feat/p1-ui-map` | `web/map.js`, `web/sounds.js`, `web/source.html`, `web/receiver.html`, `web/monitor.html` | Minimal **Leaflet + OpenStreetMap + OSRM `foot`** campus map (click public pin → fills `real_destination` & `walk_minutes`, shows route arc; zero continuous GPS in real mode!) + **Desktop Walk/Map Simulator** (Play/Pause/Scrub + `1×/5×/10×` synced playback for testing route moments on PC) + **Near-Arrival Notifier** (`≤ 50m` / `~1 min` ETA or manual "Near You" tap) + **`web/sounds.js` Web Audio API distinct GPay-style chimes** per event (offer, accept/bill, near-arrival, OTP complete, cancel/dispute; mute toggle + test buttons) |
| **P1-AWS-1** | `aws` | `feat/p1-aws-dynamodb-sam` | `aws_store.py`, `lambda_handler.py`, `template.yaml`, `tests/test_aws_store_mock.py` | `DynamoDBStore` implementing `StateStore` ABC (`ConditionExpression` optimistic lock + TTL), `lambda_handler.py` wrapping `RelayEngine`, SAM `template.yaml` (DynamoDB + Lambda + HTTP API + CORS), unit tests using mock DynamoDB client (zero credentials needed for CI!) |

> **Phase 1 Merge Gate (Master runs):**
> 1. Run `python tools/merge_check.py --branch <each> --role <role>` → all pass (`≥ 85`).
> 2. Master wires new routes in `server.py` (`dispatch`, `cancel-request`, `cancel-respond`, `chat`, `verify-chain`, `demand-pulse`).
> 3. Run full `unittest discover -s tests` (all M1 + M2 + Phase 1 tests green) + manual 3-tab browser walkthrough.

---

### **PHASE 2 — Live AWS Deployment & Cloud Integration**
*Goal: Connect the working Phase 1 product to live AWS and verify real cloud concurrency.*

| Issue ID | Owner Role | Branch | Owned Files | Deliverable & Acceptance Criteria |
|---|---|---|---|---|
| **P2-AWS-1** | `aws` | `feat/p2-aws-deploy` | `template.yaml`, `aws/deploy.ps1`, `aws/README_AWS.md` | Deploy live SAM stack (`ap-south-1` Mumbai), verify DynamoDB + HTTP API Gateway URL, document stack teardown & cost safety ($0–$2 alert) |
| **P2-AWS-2** | `aws` | `feat/p2-aws-race-proof` | `tests/test_aws_live_race.py` | Fire 2 simultaneous HTTP `POST /api/orders/accept` requests at **live API Gateway** → prove exactly **1 wins** and **1 gets conflict/409 or 400** in real DynamoDB |
| **P2-UI-1** | `ui` | `feat/p2-ui-aws-toggle` | `web/app.js`, `web/monitor.html`, `web/index.html` | Add **`Local / Live AWS API` URL toggle** + latency badge (`ms`) + deployed S3/Amplify readiness |
| **P2-CORE-1** | `core` | `feat/p2-core-benchmark-optimal` | `benchmark.py`, `tests/test_benchmark.py` | Add **Greedy vs. Optimal Matcher** comparison (proves the H3/H4 greedy trap rescued by global matching) + real metrics output |

> **Phase 2 Merge Gate:** Live API URL passes full end-to-end flow (Auto-Dispatch → 3R–1S Batch → Chat → Two-Stage Mutual Cancel → OTP → Hash-Chain Verify → Live DynamoDB Race Proof).

---

### **PHASE 3 — Bonus AWS Polish, Demo Video & Submission (Dec 20 Evening)**

| Issue ID | Owner Role | Branch | Owned Files | Deliverable & Acceptance Criteria |
|---|---|---|---|---|
| **P3-AWS-1** | `aws` | `feat/p3-aws-bedrock-sns` | `aws/bedrock_parser.py`, `template.yaml` *(optional)* | **Amazon Bedrock** 1-sentence NL trip/order parser (with deterministic local fallback) + optional **SNS** Demand Pulse alert |
| **P3-UI-1** | `ui` | `feat/p3-ui-polish` | `web/*` | Mobile viewport polish, Winter Night theme touches, zero console errors, screenshots for README |
| **P3-MASTER-1** | `master` | `main` | `README.md`, `IMPLEMENTATION_PLAN.md` | Mermaid AWS architecture diagram, benchmark results table, exact setup/deploy guide, **2–3 min demo video**, verify **SheerID** for ALL 4 teammates, submit on WeMakeDevs |

---

## 3. Shared API Contract Snapshot (Phase 1 Additions)

So `ui`, `core`, and `aws` never guess field names:
- `POST /api/orders/dispatch` `{ "order_id": "O1" }` → sets status `OFFERED` to best active `S` (2-min deadline)
- `POST /api/orders/offer-respond` `{ "student_id": "ST04", "order_id": "O1", "accept": true|false }`
- `POST /api/orders/cancel-request` `{ "actor_id": "ST01", "order_id": "O1", "reason": "..." }` → `CANCEL_REQUESTED`
- `POST /api/orders/cancel-respond` `{ "actor_id": "ST04", "order_id": "O1", "approve": true|false, "note": "..." }` → `CANCELLED_MUTUAL` or `MANUAL_REVIEW`
- `POST /api/orders/chat` `{ "sender_id": "ST01", "order_id": "O1", "text": "..." }` (only unlocked after accept!)
- `GET  /api/audit/verify` → `{ "ok": true, "valid": true, "entries": 42, "head_hash": "..." }`
- `GET  /api/demand-pulse` → `[{ "canteen": "Main Canteen", "location": "H3 Gate", "open_count": 3, "potential_points": 35 }]`
