# FoodRelay — 2-Day Hackathon Implementation Plan & Live Tracker

> **Hackathon:** Winter Hacks (Bharat Builds Tour #3, WeMakeDevs × AWS Builder Center)
> **Timeline:** Now (`Dec 19, 2026 00:17 IST`) → Submission deadline (`Dec 20, 2026`)
> **Core Rule:** Every milestone ships with a **working simulator UI + repeatable tests**. We build locally first (fast iteration), then plug the **exact same engine** into AWS (Lambda + API Gateway + DynamoDB + SAM).
> **Tracking Rule:** Update this file (**Status + File Log**) after **every** file created or edited.

---

## Milestone Roadmap (All Milestones Include a Simulator UI)

| # | Milestone | Target Window | Core Deliverables | Simulator / Test UI Included | Exit Gate | Status |
|---|---|---|---|---|---|---|
| **M0** | **Alignment & Baseline** | Dec 19, 00:15–00:45 | Milestone plan, `DOUBTS_OVERALL.md`, `DOUBTS_STAGE_1.md`, user answers (+ parallel AWS account/CLI setup by user) | — | Both doubt files answered by user | `IN_PROGRESS` |
| **M1** | **Core Engine v1 (1R–1S Marketplace) + Manual Multi-Student Simulator (Local)** | Dec 19, Morning | Fresh `relay.py` (1R–1S: R creates `food`, free-text `location`, `delivery_window`, `contact_number`; S toggles active at canteen with optional `approx_leave_time`, optional `destination`, `contact_number`; **Layer-1 time + Layer-2 location** sorting; both R & S can view; **only S can accept**; expected bill time; expected delivery time after bill; 5-min anti-spam/buffer lock; R/S can cancel before bill, blocked for both after bill; privacy-safe Honor % + avg rating; 4-digit OTP completion + mutual rating; action history), `server.py` (Python stdlib HTTP, single shared session), `tests/test_relay.py` + `tests/test_server_api.py` | 3 live-synced browser pages: `/source`, `/receiver`, `/monitor` (+ `/` Hub) | 10/10 automated tests pass | `DONE` |
| **M2** | **Batching (3R–1S) + Rewards + Kitchen Delay + Manual Review + Store Adapter + Simulator v2 (Local)** | Dec 19, Afternoon | Upgraded `relay.py` (3R–1S batching `B*`, capacity 1–3, independent cancel/timeout, destination guard, idempotent non-cash Rewards Ledger +10/+5 bonus = 35 pts, kitchen delay isolation, `MANUAL_REVIEW` + Coordinator resolution, snapshot serialize/deserialize), `store.py` (`StateStore` ABC + `InMemoryStore` optimistic lock), `benchmark.py`, `tests/test_m2_batching.py` | Simulator v2: capacity 1–3 dropdown, `Batch B*` badges, non-cash points, kitchen delay alerts, Coordinator Manual Review queue, Rewards Ledger table, **4 one-click demo scenarios** (incl. live concurrent race test) | 15/15 tests pass + benchmark verified (`3R-1S`: 9/9, 3.0 ord/trip, 60 min saved) | `DONE` |
| **M2.5** | **Protocol Innovations (Local, High-Impact)** | Dec 19, Night (~2–3 hrs) | **1. Rapido-style Auto-Dispatch** (`OPEN → OFFERED → ACCEPTED` with countdown + decline/timeout re-dispatch to next best `S`), **2. Two-Stage Mutual Cancel after Billing** (`BILLED/DELIVERING` → one side proposes cancel/compromise → other side **must approve** → `CANCELLED_MUTUAL`, or reject → `MANUAL_REVIEW`; neither can cancel unilaterally!), **3. In-App Order Chat** (lightweight R↔S messaging unlocked after accept, zero WhatsApp needed), **4. Demand Pulse** (anonymous supply nudge when 2+ orders wait with 0 sources) + **Thermal Freshness Guard** (winter hot-food warmth timer), **5. Honor-Gated Privileges** (`Trusted 85%+` / `Caution 60–84%` / `Restricted <60%`), **6. SHA-256 Hash-Chained Audit Log + Idempotency Keys** | Simulator v2.5: Live offer accept/decline banner on `/source`, Two-Stage Cancel/Compromise controls + **Order Chat drawer** on both `/source` & `/receiver`, Demand Pulse + Warmth warning + **Verify Chain Integrity** button on `/monitor` | All new unit + HTTP API tests green (M1+M2 stay 15/15 passing) | `PLANNED` |
| **M3** | **AWS Serverless Core & Live Deployment** | Dec 20, Morning (~3–4 hrs) | `aws_store.py` (`DynamoDBStore` with `ConditionExpression` optimistic lock + TTL), `lambda_handler.py` wrapping exact same `relay.py`, `template.yaml` (**AWS SAM**: DynamoDB + Lambda + HTTP API Gateway + CORS + optional **SNS** Demand Pulse alert & **Bedrock** 1-sentence NL trip/order parser) | Simulator v3 (**Local / Live AWS Toggle**): talks to real API Gateway URL + live DynamoDB race-condition proof + latency trace | Live AWS API passes full lifecycle + concurrent double-accept test on real DynamoDB | `PENDING` |
| **M4** | **Minimal Map + Simulator Playback + Proximity Chimes + Hosted App** | Dec 20, Afternoon (~2–3 hrs) | Minimal **Leaflet + OpenStreetMap + OSRM `foot`** campus node map (zero continuous GPS in real mode — click public pin for `real_destination` + auto `walk_minutes`/ETA arc; optional Amazon Location Service `Pedestrian`), **Desktop Walk/Map Simulator** (Play/Pause/Scrub + `1×/5×/10×` synced across views to simulate route moments on PC), **Near-Arrival Proximity Notifier (`≤ 50m` / `~1 min` ETA or manual "Near You" tap)** + **distinct Web Audio API GPay-style chimes** (unique tone per event + mute toggle + test button), Winter Night campus styling, **S3/CloudFront or Amplify** hosting | Built-in Demo/Simulator mode on the live deployed URL so judges can test solo and hear/see near-arrival live | Live desktop + mobile URL verified with zero broken flows | `PENDING` |
| **M5** | **Benchmark, Docs, Demo Video & Submission** | Dec 20, Evening (~2 hrs) | Update `benchmark.py` (add **Greedy vs. Optimal Matcher** comparison), polished `README.md` (Mermaid AWS architecture diagram + protocol overview + real metrics), **2–3 min demo video**, SheerID check, submit on WeMakeDevs | — | Repo pushed, live URL + video uploaded before Dec 20 deadline | `PENDING` |

---

## Architecture Principles (So We Never Rewrite Core Logic)

1. **Pure Domain Engine (`relay.py`)** — All matching, locking, timeout, batching, state transition, and validation rules live in `relay.py` with zero HTTP/AWS dependencies.
2. **Pluggable Storage (`store.py` → `aws_store.py`)** — Stage 1–2 run on `InMemoryStore`; Stage 3 swaps in `DynamoDBStore` with atomic conditional writes behind the exact same interface.
3. **One Simulator, Evolving Safely** — Every milestone keeps the simulator working and adds tests for new rules before moving to the next milestone.
4. **No Blind Implementation** — Blocked on user answers in `DOUBTS_STAGE_1.md` before starting M1, and `DOUBTS_OVERALL.md` before locking M2–M4 scope.

---

## Open Blockers (Waiting on User)

- [x] User answers in [DOUBTS_OVERALL.md](DOUBTS_OVERALL.md) (recorded: Lean Serverless MVP Option A after local build, `R+S` first per `basic_s1.txt.txt`, rewards later, Option A single shared `real_destination` with NO default hostel pre-filled on students, solo initially)
- [x] Stage 1 core architecture clarified by user (build fresh, **1R–1S first**, active canteen sources with optional `approx_leave_time` & optional `destination`, Layer-1 time + Layer-2 location sort, both see both, only `S` accepts, `expected_bill_time`, 5-min buffer, cancel before bill / blocked after bill, `contact_number`) — 3 tiny defaults awaiting quick "go" before writing code
- [ ] User AWS parallel setup: WeMakeDevs + AWS Builder Center SheerID verification, AWS account + budget alert, AWS CLI + SAM CLI installed (`aws configure`)

---

## File Change Log (Updated After Every File!)

| Timestamp (IST) | Milestone | File | Action | Notes |
|---|---|---|---|---|
| 2026-12-19 00:18 | M0 | `AWS_Foodrelay/DOUBTS_OVERALL.md` | Created | 7 high-impact overall architecture/scope doubts for user answers |
| 2026-12-19 00:18 | M0 | `AWS_Foodrelay/DOUBTS_STAGE_1.md` | Created | 8 critical Stage 1 (`relay.py` + simulator) edge-rule doubts for user answers |
| 2026-12-19 00:18 | M0 | `AWS_Foodrelay/IMPLEMENTATION_PLAN.md` | Created | Full 2-day M0–M5 milestone plan, architecture rules, and live file tracker |
| 2026-12-19 00:29 | M0 | `AWS_Foodrelay/DOUBTS_OVERALL.md` | Updated | Recorded user answers (Option A local→AWS, `R+S` first, rewards later, free-text `real_destination` without default hostel, solo) |
| 2026-12-19 00:29 | M0 | `AWS_Foodrelay/IMPLEMENTATION_PLAN.md` | Updated | Checked off `DOUBTS_OVERALL.md` blocker and logged updates |
| 2026-12-19 00:48 | M0 | `AWS_Foodrelay/IMPLEMENTATION_PLAN.md` | Updated | Updated M1 to simplified 1R–1S pull/marketplace flow with optional source leave time/destination, Layer-1 time + Layer-2 location sort, bill-time & 5-min buffer, contact number |
| 2026-12-19 00:57 | M1 | `AWS_Foodrelay/relay.py` | Created | Pure Python 1R–1S engine: Layer-1/2 sort, privacy-safe Honor % & avg rating, contact reveal after accept, 5-min buffer, expected_bill_time + expected_delivery_time, cancel lock after billing, OTP completion, mutual rating, chronological expiries |
| 2026-12-19 00:58 | M1 | `AWS_Foodrelay/server.py` | Created | Python stdlib HTTP server serving `/`, `/source`, `/receiver`, `/monitor` + role-scoped JSON API on one shared locked session |
| 2026-12-19 01:00 | M1 | `AWS_Foodrelay/web/styles.css` | Created | Clean dark evening campus UI styled for 3 narrow side-by-side browser windows |
| 2026-12-19 01:00 | M1 | `AWS_Foodrelay/web/app.js` | Created | Shared helpers (HTML escaping, API calls, badges, Honor % chips, edit-safe polling) |
| 2026-12-19 01:00 | M1 | `AWS_Foodrelay/web/index.html` | Created | Hub page to open Source, Receiver, and Monitor side-by-side + 7-step test checklist |
| 2026-12-19 01:00 | M1 | `AWS_Foodrelay/web/source.html` | Created | Live Source (S) page: active canteen toggle, optional leave/dest, ranked requests, Option 1 expected bill time, Option 2 mark billed + delivery ETA, OTP input, withdraw, rate R |
| 2026-12-19 01:00 | M1 | `AWS_Foodrelay/web/receiver.html` | Created | Live Receiver (R) page: create order (free-text real destination), active sources, ranked matches, private 4-digit OTP box, cancel before bill / locked after, rate S |
| 2026-12-19 01:00 | M1 | `AWS_Foodrelay/web/monitor.html` | Created | Live Interaction Monitor: virtual clock controls, Honor % board, all sources/orders tables, event & blocked-action timeline, reset confirmation |
| 2026-12-19 01:02 | M1 | `AWS_Foodrelay/tests/test_relay.py` | Created | 8 unit tests covering full lifecycle, Layer-1/2 sorting, 5-min buffer timeout, cancel/withdraw rules, 1R–1S limit, privacy, OTP, mutual rating |
| 2026-12-19 01:02 | M1 | `AWS_Foodrelay/tests/test_server_api.py` | Created | 2 HTTP integration tests verifying all 4 pages, shared session, contact/OTP privacy masking, billing lock, monitor events, reset |
| 2026-12-19 01:03 | M1 | `AWS_Foodrelay/IMPLEMENTATION_PLAN.md` | Updated | Marked M1 `DONE` and updated test results (10/10 passing) |
| 2026-12-19 15:03 | M2 | `AWS_Foodrelay/store.py` | Created | Pluggable `StateStore` ABC + thread-safe `InMemoryStore` with optimistic version locking & JSON snapshot export/import (ready for M3 `DynamoDBStore`) |
| 2026-12-19 15:05 | M2 | `AWS_Foodrelay/relay.py` | Updated | Upgraded to 3R–1S batching (`B*`, capacity 1–3, independent cancel/timeout), idempotent non-cash Rewards Ledger (+10/+5 bonus), kitchen delay isolation, `MANUAL_REVIEW` + Coordinator resolution, snapshot serialize/deserialize |
| 2026-12-19 15:07 | M2 | `AWS_Foodrelay/server.py` | Updated | Wired `InMemoryStore` optimistic persistence, added capacity, kitchen-delay, manual-review/resolve, snapshot, and 1-click demo scenario endpoints (incl. live concurrent race test) |
| 2026-12-19 15:09 | M2 | `AWS_Foodrelay/web/*` | Updated | Upgraded `styles.css`, `app.js`, `index.html`, `source.html`, `receiver.html`, `monitor.html` with capacity 1–3, `Batch B*` badges, non-cash points, kitchen delay alerts, `MANUAL_REVIEW` Coordinator queue, Rewards Ledger table, and 1-click demo scenarios |
| 2026-12-19 15:11 | M2 | `AWS_Foodrelay/benchmark.py` | Created | Synthetic evening rush benchmark comparing 1R–1S vs 3R–1S (`9/9` vs `3/9`, `60 min` walk saved) |
| 2026-12-19 15:11 | M2 | `AWS_Foodrelay/tests/test_m2_batching.py` | Created | 5 M2 tests: 3R–1S batching + 35 pts idempotent rewards, independent cancel/dest guard, kitchen delay + manual review, snapshot + optimistic lock, live race scenario + benchmark |
| 2026-12-19 15:12 | M2 | `AWS_Foodrelay/relay.py` | Fixed | Restored `_generate_otp` and added `Batch.to_snapshot` caught by test suite |
| 2026-12-19 15:12 | M2 | `AWS_Foodrelay/IMPLEMENTATION_PLAN.md` | Updated | Marked M2 `DONE` and updated test tracker (`15/15` passing) |
| 2026-12-19 21:38 | M2.5–M5 | `AWS_Foodrelay/IMPLEMENTATION_PLAN.md` | Updated | Noted user's new ideas (Rapido-style auto-dispatch, two-stage mutual cancel after billing, in-app order chat) + combined innovation roadmap (Demand Pulse, Thermal Guard, Honor-Gated privileges, SHA-256 hash-chained audit log, idempotency keys, Leaflet/OSM minimal map, optional Bedrock NL parser) |
| 2026-12-19 21:39 | M2.5–M5 | `AWS_Foodrelay/MASTER_PLAN.md` | Created | Standalone refined hackathon master plan combining user ideas, protocol innovations, AWS M3, minimal map M4, submission M5, and deferred roadmap |
| 2026-12-19 21:48 | Team | `AWS_Foodrelay/RULES.md` | Created | 4-member & AI-agent rulebook: strict file ownership (`master`/`core`/`ui`/`aws`), Amazon-less vs Amazon-first split, branch/PR invariants, merge gate |
| 2026-12-19 21:48 | Team | `AWS_Foodrelay/TEAM_PHASE_PLAN.md` | Created | Parallel Phase 1–3 plan with 12 clean Issues, exact owned files, acceptance criteria, and Phase 1 API contracts |
| 2026-12-19 21:48 | Team | `AWS_Foodrelay/tools/merge_check.py` | Created | CLI dry-run merge conflict, role-scope boundary, AWS secret leak, Python syntax, and unittest score checker (0–100) |
| 2026-12-19 21:48 | Team | `AWS_Foodrelay/tests/test_merge_check.py` | Created | Unit tests for role-scope enforcement and secret detection regex in `merge_check.py` |
| 2026-12-19 21:49 | Team | `AWS_Foodrelay/.gitignore` | Created | Ignores `__pycache__/`, `*.pyc`, `.env*`, `.aws-sam/`, `samconfig.toml`, OS clutter |
| 2026-12-19 22:57 | P1-MASTER-1 | `AWS_Foodrelay/server.py` | Updated | Wired all 7 Phase 1 routes (`dispatch`, `offer-respond`, `cancel-request`, `cancel-respond`, `chat`, `audit/verify`, `demand-pulse` with anonymous fallback) + `Idempotency-Key` header replay cache; safe `501` JSON until `#1–#2` merge |
| 2026-12-19 22:57 | P1-MASTER-1 | `AWS_Foodrelay/tools/merge_check.py` | Updated | Added `--all-prs` (GitHub PR auto-fetch & role inference) and `--json` reporting mode |
| 2026-12-19 22:57 | P1-MASTER-1 | `AWS_Foodrelay/README.md` | Created | Hackathon-ready README with Mermaid architecture diagram, benchmark table, quick start, Phase 1 API contracts & team workflow |
| 2026-12-19 22:57 | P1-MASTER-1 | `AWS_Foodrelay/tests/test_master_integration.py` | Created | 4 integration tests covering Phase 1 `501` guards, demand-pulse fallback, stub-engine dispatch, `Idempotency-Key` replay, and role inference |
| 2026-12-19 22:57 | P1-MASTER-1 | `AWS_Foodrelay/IMPLEMENTATION_PLAN.md` | Updated | Logged P1-MASTER-1 progress (`21/21` tests passing; waiting on teammate PRs `#1–#4`) |
| 2026-12-19 21:50 | M4 | `AWS_Foodrelay/MASTER_PLAN.md`, `IMPLEMENTATION_PLAN.md`, `TEAM_PHASE_PLAN.md` | Updated | Added User Idea #4 (**Desktop Walk / Map Simulator** playback across views) and User Idea #5 (**Near-Arrival Proximity Notifier** + distinct **Web Audio API GPay-style chimes** per event) to M4 & `ui` phase issues |

---

## Test Tracker

| Suite | Milestone | Passing / Total | Last Run |
|---|---|---|---|
| `tests/test_relay.py` | M1 | **8 / 8** | 2026-12-19 15:12 IST |
| `tests/test_server_api.py` | M1 | **2 / 2** | 2026-12-19 15:12 IST |
| `tests/test_m2_batching.py` | M2 | **5 / 5** | 2026-12-19 15:12 IST |
| `tests/test_merge_check.py` | Team | **2 / 2** | 2026-12-19 21:49 IST |
| `tests/test_master_integration.py` | P1-MASTER-1 | **4 / 4** | 2026-12-19 22:57 IST |
| `tests/test_m2_rules.py` | M2 | Not created yet | — |
| `tests/test_aws_concurrency.py` | M3 | Not created yet | — |
