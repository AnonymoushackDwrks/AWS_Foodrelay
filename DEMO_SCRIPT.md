# FoodRelay — 2–3 Minute Demo Video Script

> **Target Length:** 2:30 – 2:55 (under 3:00 hard cap)  
> **Setup Before Recording:** Run `.\start_simulator.ps1` (or `python3 server.py`) so all 3 tabs are open side-by-side:  
> - Tab 1: **Source** (`/source?student=ST04`)  
> - Tab 2: **Receiver** (`/receiver?student=ST01`)  
> - Tab 3: **Monitor** (`/monitor`)  
> - Terminal ready for **Live AWS DynamoDB Race Proof** (`pytest` / `unittest` or `curl` script).

---

## Beat-by-Beat Script

### 0:00 – 0:20 | Hook & Problem (Monitor Tab)
- **Visual:** Show FoodRelay hub/Monitor briefly. Mention evening hostel dinner rush — students walking from Main Canteen back to H3/H4/Library anyway.
- **Voiceover:** *"FoodRelay turns everyday campus walks into peer-to-peer meal relays — no paid riders, no surge fees, and built on AWS Lambda, HTTP API Gateway, and DynamoDB."*

### 0:20 – 0:50 | Rapido-Style Auto-Dispatch (`OPEN → OFFERED → ACCEPTED`)
- **Visual:**
  1. On **Receiver (`ST01`)**, place order: `Pasta` → `H3 Gate` (free-text destination, no default hostel).
  2. On **Source (`ST04`)**, turn **Active ON** at Main Canteen (`H3 Gate`, cap `3`, leave `20:00`, walk `10m`).
  3. Trigger **Auto-Dispatch** (`POST /api/orders/dispatch`) — highlight the `OFFERED` banner with the **2-min response deadline**.
  4. Point out privacy: phone numbers and OTP remain hidden while `OFFERED`.
  5. Click **Accept Offer** on `ST04` (mention decline/timeout auto re-dispatches to next best active `S`).
- **Voiceover:** *"Orders auto-dispatch to the highest-ranked eligible carrier with a 2-minute deadline. If they decline or time out, it automatically skips them and offers the next best carrier."*

### 0:50 – 1:15 | 3R–1S Batching & In-App Order Chat
- **Visual:**
  1. On **Monitor**, show `O1` inside batch `B1` (`1/3` slots used) and add 2 more orders heading to `H3 Gate` (`O2`, `O3` → `3/3` slots locked to `H3 Gate`).
  2. Show **In-App Order Chat** unlocked after accept: send `"Extra sauce please"` from `ST01` → reply `"At the counter now"` from `ST04`.
  3. Briefly mention **Demand Pulse** (anonymous alert when 2+ `OPEN` orders share a drop spot with 0 active sources).
- **Voiceover:** *"Trusted carriers (85%+ honor score) can batch up to 3 orders to the same destination in one walk — earning 35 non-cash points instead of 10. Per-order chat unlocks only after acceptance."*

### 1:15 – 1:45 | Billing Lock & Two-Stage Mutual Cancel
- **Visual:**
  1. On **Source (`ST04`)**, mark `O1` **Billed** (`bill_ref` + expected delivery ETA). Note the **Thermal Freshness Guard** warning if carry ETA exceeds 20 min.
  2. Attempt unilateral cancel/withdraw — show it is **blocked** after billing.
  3. On **Receiver (`ST01`)**, click **Request Mutual Cancel** (`O1` → `CANCEL_REQUESTED`).
  4. On **Source (`ST04`)**, show **Approve** (`CANCELLED_MUTUAL`, zero honor penalty, sibling batch orders unaffected) vs **Reject** (`MANUAL_REVIEW`).
- **Voiceover:** *"Once food is billed at the counter, neither side can cancel unilaterally. One party requests mutual cancel, and only the other party can approve it as `CANCELLED_MUTUAL` or reject it to `MANUAL_REVIEW`."*

### 1:45 – 2:10 | Blind 4-Digit OTP & SHA-256 Audit Chain
- **Visual:**
  1. On **Receiver (`ST01`)**, show the private **4-digit OTP** (`ST04`'s screen shows it hidden).
  2. On **Source (`ST04`)**, mark **Delivering** → enter wrong OTP (rejected) → enter real OTP → `DELIVERED`!
  3. On **Monitor**, click **Verify Audit Chain** (`valid: true`, `head_hash`).
- **Voiceover:** *"The carrier never sees the OTP — only the receiver does. Every transition is SHA-256 hash-chained (`prev_hash → event_hash`), so altering a single record breaks verification."*

### 2:10 – 2:45 | Live AWS DynamoDB Race Proof & Close
- **Visual:** Switch to **Terminal** (and/or live API Gateway toggle on Monitor).
  - Fire **2 simultaneous `POST /api/orders/accept`** requests at the live AWS API Gateway endpoint.
  - Show output: **exactly 1 succeeds (`200 OK`)** and **1 is rejected (`409` / `400` conflict)** via DynamoDB `ConditionExpression` optimistic locking.
- **Voiceover:** *"In production on AWS, DynamoDB `ConditionExpression` guarantees zero double-assignments even under simultaneous accept clicks. FoodRelay — peer-to-peer campus delivery, safe by design."*

---

## Quick Recording Tips
- Record at **1080p** with browser zoom at **110–125%** so OTP, status badges, and terminal output are legible.
- Keep cursor movements deliberate; pause 1 second on key badges (`OFFERED`, `CANCEL_REQUESTED`, `CANCELLED_MUTUAL`, `valid: true`, `200 / 409`).
- Re-run `python3 server.py` (or click **Reset Session**) between takes for a clean state (`O1`, `B1`, `100%` honor).
