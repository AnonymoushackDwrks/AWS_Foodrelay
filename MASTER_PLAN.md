# FoodRelay — Refined Hackathon Master Plan

> **Hackathon:** Winter Hacks (Bharat Builds Tour #3 · WeMakeDevs × AWS Builder Center)
> **Deadline:** December 20, 2026
> **Refined Pitch:** *"FoodRelay is a zero-fleet, concurrency-safe peer relay protocol on AWS that turns students' existing campus walks into reliable micro-deliveries—with auto-dispatch, a two-phase anti-prank lock, two-stage mutual cancellation after billing, privacy-safe Honor Scores, blind OTP handoffs, in-app chat, and an idempotent tamper-evident audit trail."*

---

## 1. Why This Is NOT "Just Another Simple Food Delivery App"

| Standard Delivery App | FoodRelay Protocol |
|---|---|
| Pays idle riders to make new trips | **Zero-fleet piggyback routing:** reuses trips students are *already* walking (`3R–1S` benchmark: **9/9 fulfilled vs. 3/9**, **60 min walk saved**) |
| Simple "accept → deliver" CRUD | **Two-phase commit + Two-stage mutual cancel:** soft hold + `expected_bill_time` + buffer → billing commit lock → mutual consent required to cancel after billing |
| Public history / fake ratings | **Privacy-safe trust layer:** exposes **Honor Score %** only (never raw order count) + hidden contacts until accept + blind **4-digit OTP** unlocking mutual ratings |
| Happy-path prototype | **Concurrency-safe serverless state machine:** DynamoDB conditional writes guarantee only **1** winner during simultaneous accepts + idempotent append-only rewards ledger |
| WhatsApp dependency | **Built-in per-order chat** unlocked only after accept + **distinct GPay-style audio cues** |
| Single food use case | Generalizes to **library books, printouts, pharmacy meds, parcels** on winter/rain nights |

---

## 2. Current Position (`M0`, `M1`, `M2` — DONE · 15/15 Tests Passing)

- **M0:** Architecture, doubts resolved, lean serverless strategy locked (`Local First → AWS SAM`).
- **M1:** Fresh `relay.py` (`1R–1S`), free-text `real_destination` (no default hostel), Layer-1 Time → Layer-2 Location sorting, `expected_bill_time` + `expected_delivery_time`, 5-min anti-spam buffer, privacy-safe Honor Score %, hidden contacts until accept, blind 4-digit OTP, mutual ratings, 3-page live-synced simulator (`/source`, `/receiver`, `/monitor`).
- **M2:** `3R–1S` batching (`B*`, capacity 1–3, independent cancel/timeout, destination guard), pluggable `store.py` (`InMemoryStore` with optimistic version lock), idempotent non-cash Rewards Ledger (`+10` / `+5` batch-of-3 bonus = `35 pts`), kitchen delay isolation, Coordinator `MANUAL_REVIEW` queue, 4 one-click demo scenarios, `benchmark.py`.

---

## 3. Complete Remaining Plan (`M2.5 → M5`)

### **M2.5 · Protocol Innovations (Local — ~2–3 hrs)**
All testable live across `/source`, `/receiver`, and `/monitor`:

1. **Rapido-Style Automatic Source Dispatch (User Idea #1)**
   - Optional auto-dispatch mode (`OPEN → OFFERED → ACCEPTED`) with a **2-minute accept/decline countdown**.
   - Automatically maps the **best ranked active `S`** using Layer-1 Time → Layer-2 Location → Batch Combine.
   - If `S` declines or times out → automatically re-dispatches to the **next best `S`** (excluding the declined `source_id`). Manual browse + accept remains available.
2. **Two-Stage Mutual Cancel / Compromise After Billing (User Idea #2)**
   - Once an order is `BILLED` / `DELIVERING` and food has **not** arrived (no OTP entered), **neither `R` nor `S` can cancel unilaterally**.
   - **Stage 1:** Either side requests cancel/compromise (with reason) → `CANCEL_REQUESTED`.
   - **Stage 2:** The **other side must respond**:
     - **Approve** → `CANCELLED_MUTUAL` (both agreed; full audit entry recorded).
     - **Reject / Dispute** → escalates to `MANUAL_REVIEW` for Coordinator resolution.
3. **In-App Order Chat (User Idea #3)**
   - Lightweight per-order chat (`messages[]`) inside `/source` and `/receiver`, unlocked **only after accept**.
   - Zero WhatsApp needed to test or coordinate handoff.
4. **Demand Pulse + Thermal Freshness Guard (Winter Hacks Tie-In)**
   - **Demand Pulse:** When 2+ `OPEN` orders share a drop spot with `0` active sources → anonymous bounty banner on `/source` (*"3 orders waiting at Main Canteen → H3 Gate · Earn 35 pts!"*).
   - **Thermal Freshness Guard:** Hot food carries a cold-weather carry budget (e.g., 15 min post-bill). Warns both sides before billing if `expected_delivery_time` exceeds warmth limit.
5. **Honor-Gated Dynamic Privileges**
   - `Trusted (85%–100%)`: up to `3` orders, full `5-min` buffer.
   - `Caution (60%–84%)`: max `2` orders, `3-min` buffer.
   - `Restricted (<60%)`: max `1` order until OTP-verified deliveries rebuild trust (raw order counts still never exposed).
6. **SHA-256 Hash-Chained Audit Log + Idempotency Keys**
   - Every event chains `prev_hash` → `event_hash` + **Verify Chain Integrity** button on `/monitor`.
   - `Idempotency-Key` header prevents duplicate accepts, billing, or OTP completions on flaky Wi-Fi.

---

### **M3 · AWS Serverless Core & Live Deployment (~3–4 hrs)**
- Implement `aws_store.py` (`DynamoDBStore` using `ConditionExpression` optimistic locking + TTL).
- Add `lambda_handler.py` wrapping the exact same `relay.py` engine.
- Add `template.yaml` (**AWS SAM**: DynamoDB table + Lambda + HTTP API Gateway + CORS).
- Optional AWS bonuses (if enabled on account):
  - **Amazon SNS** for Demand Pulse alerts.
  - **Amazon Bedrock** for 1-sentence natural-language trip/order parsing (*"Leaving Main Canteen in 15m towards H3, can take 2 orders"*).
- Add a **`Local / Live AWS` toggle** to the simulator UI + run live concurrent double-accept race proof against real DynamoDB.

---

### **M4 · Minimal Map + Simulator Playback + Proximity Chimes + Hosted App (~2–3 hrs)**
- Add a minimal **Leaflet + OpenStreetMap + OSRM (`foot`)** campus node map:
  - Zero continuous GPS tracking in real mode (privacy-preserving: public pickup/drop nodes + walking ETA arc only).
  - Click any public spot to populate `real_destination` + auto-calculate `walk_minutes`.
  - Optional swap of route calculation to **Amazon Location Service (`Pedestrian`)** (3-month free trial: 10k routes/mo via API Key).
- **Desktop Walk / Map Simulator (User Idea #4 — Dev & Demo Mode):**
  - Simulate `S` walking along the planned public-node route right on a computer (no physical phones or outdoor walk needed while building/demoing maps).
  - Controls: **Play / Pause / Reset**, step/scrub slider, and speed multiplier (`1×`, `5×`, `10×`) synced live across `/source`, `/receiver`, and `/monitor`.
  - Visually showcases pickup → walking progress → near-arrival → handoff moments directly inside the simulator; clearly tagged as **Demo/Simulator-Only** so production privacy stays intact.
- **Near-Arrival Proximity Notifier + Distinct GPay-Style Audio Chimes (User Idea #5):**
  - Triggers a crisp **"S is very near your drop point!"** banner + optional browser Notification API alert when distance hits the near-arrival threshold (e.g., `≤ 50m` or `~1 min` ETA — auto-fired by the Map Simulator in demo mode, or via a 1-tap *"I'm Near You"* checkpoint button in real zero-GPS mode).
  - Uses zero-dependency **Web Audio API** synthesized tones (no MP3 assets, works offline, mute/unmute toggle + *Test Sound* buttons) with **unique, unmistakable chimes per moment**:
    - **Auto-Dispatch Offer (`S`):** crisp double-pulse alert
    - **Order Accepted / Billed (`R`):** warm confirming chord
    - **Near-Arrival (`≤ 50m` / Arriving Now):** bright ascending **GPay-style chime**
    - **OTP Verified / Handoff Complete:** celebratory two-note completion chime
    - **Mutual Cancel / Dispute Alert:** distinct low warning tone
- Winter Night campus polish + deploy frontend to **S3/CloudFront or AWS Amplify**.
- Built-in Demo/Simulator mode on the live URL so judges can test solo.

---

### **M5 · Benchmark, Docs, Demo Video & Submission (~2 hrs)**
- Extend `benchmark.py` with **Greedy vs. Optimal Matcher** comparison (shows the classic H3/H4 greedy trap rescued by global matching).
- Final `README.md` with Mermaid AWS architecture diagram, protocol rules, benchmark table, and deploy instructions.
- Record **2–3 min demo video** showing: Auto-Dispatch → `3R–1S` Batch → In-App Chat → Two-Stage Mutual Cancel → Blind OTP & Hash-Chain Verify → Live AWS DynamoDB Race Test → Minimal Map Simulator Playback & GPay-style Near-Arrival Chime.
- Confirm **WeMakeDevs + AWS Builder Center SheerID verification** and submit before deadline.

---

## 4. Deferred to Future Roadmap (Protects Dec 20 Deadline)
- **2-Hop Baton-Pass Relay** (`Canteen → Hub → Far Hostel` with independent Leg-1 & Leg-2 OTPs + split rewards).
- Real payment gateway (UPI/Razorpay), real SMS OTP delivery, multi-stop TSP routing, and full Cognito SSO.
