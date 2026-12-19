# FoodRelay — Overall Doubts & Architecture Decisions

> **How to reply:** Type your answer right after each `Answer:` line (or just write `A` / `B` / your note), save this file, and tell me when done.
> I only included the **highest-impact** questions so we don't waste time on trivia during the **2-day hackathon sprint (submission: Dec 20, 2026)**.

---

## Q1. AWS Architecture Scope (Biggest Time/Score Trade-Off)
Which AWS stack should we commit to for the final submission?
- **Option A — Lean Serverless MVP (Recommended for 2-day sprint):** `AWS Lambda + API Gateway (HTTP) + DynamoDB (conditional writes + TTL) + AWS SAM + S3/Amplify hosting`
- **Option B — Serverless + Real-Time:** Option A + `API Gateway WebSockets` (live push updates) + `EventBridge Scheduler` (automatic timer expiry)
- **Option C — Serverless + AI Wow Factor:** Option A + `Amazon Bedrock` (parse natural-language inputs like *"Leaving Main at 8 PM for H3, 3 orders"* into structured trip/order forms)
- **Option D — Full Combo:** Options A + B + C *(high risk for 2 days if solo)*

**Answer:** Confirmed — **Option A (Lean Serverless MVP)**: build & test locally first (`InMemoryStore`), then migrate cleanly to AWS (`Lambda + API Gateway HTTP + DynamoDB + SAM + S3/Amplify`).

---

## Q2. Live AWS Account & CLI Readiness
Where do you stand with AWS right now?
- Do you already have an **AWS account** (active, billing alert set, free tier)?
- Which region should we deploy to? *(Default suggestion: `ap-south-1` Mumbai)*
- Can you install **AWS CLI + AWS SAM CLI** on this PC while we build Stage 1?
- Should we keep a **local fallback mode** (same code runs on `InMemoryStore` if AWS deploy hits last-minute issues)?

**Answer:** Confirmed — **build locally first** and keep the `InMemoryStore` local fallback mode while setting up AWS in parallel.

---

## Q3. Final App Views & Authentication Mode
[FoodRelay-Product-Plan.md](FoodRelay-Product-Plan.md) defines 4 views (**Customer `R`, Carrier `S`, Canteen, Coordinator**), while [Untitled-1.txt](../Untitled-1.txt) focuses on **`R` and `S`**.
1. Which views must be in the **final hackathon submission**? (`R + S only` / `R + S + Canteen` / `All 4: R + S + Canteen + Coordinator`)
2. For authentication in the final demo:
   - **Option A:** Demo role/student switcher (`ST01`–`ST06` + Canteen + Coordinator) — fastest to test & demo in a 2-min video
   - **Option B:** Real **Amazon Cognito** login with pre-seeded demo accounts + quick-switch credentials shown in UI
   - **Option C:** Real **Amazon Cognito** login only

**Answer:** Start with **`R` and `S`** following [basic_s1.txt.txt](../basic_s1.txt.txt) (same core spec as [Untitled-1.txt](../Untitled-1.txt)). Expand views/auth only after Stage 1 is verified.

---

## Q4. Payments & Rewards Scope
To avoid unsafe/unnecessary scope in 2 days:
- Should we treat all money/bills as **mock bill references + non-cash points** (e.g., 10 pts per completed handoff + 5 pt bonus for a 3-order batch = 35 pts, recorded in an append-only idempotent ledger)?
- Confirm **NO** real payment gateway (UPI / Razorpay / Stripe).

**Answer:** **Deferred ("later")** — Stage 1 uses only mock bill references; rewards/tips come in a later milestone.

---

## Q5. Single-Hostel Batching vs. Multi-Hostel Detour Routing
- [Untitled-1.txt](../Untitled-1.txt) & [FoodRelay-Manual-Simulator.md](FoodRelay-Manual-Simulator.md) limit each trip to **1 canteen + 1 shared destination hostel** (up to 3 orders).
- [FoodRelay-Product-Plan.md](FoodRelay-Product-Plan.md) introduces **multi-hostel stop sequences** (e.g., `Main → H4 → H3` with extra-minute detour cap).
- For the **final hackathon build**, should we:
  - **Option A:** Keep **1 canteen + 1 shared hostel** across all stages (simpler, rock-solid)
  - **Option B:** Keep Stage 1 single-hostel, then add **multi-hostel stop-sequence routing (up to 2 drop stops)** in Stage 2

**Answer:** **Option A** — single canteen + single shared destination per trip. **Important UI/data rule:** do **not** pre-fill a default hostel name on a student; allow entering a free-text `real_destination` (hostel or any other campus location).

---

## Q6. Winter Hacks Theme & Hackathon Differentiation
Should we include a lightweight winter/late-evening campus touch (e.g., dark evening UI, warm-food freshness countdown, winter/rain walking-time buffer toggle on trips, Amrita Ettimadai night-canteen story)?
- Also confirm: should the final deployed web app include a **built-in "Simulator / Demo Mode"** panel so judges can step the virtual clock and test race conditions/timeouts solo?

**Answer:** Pending (decide after Stage 1 is working).

---

## Q7. Team, Git & Submission Logistics
1. Are you building **solo** or with teammates? (If teammates, list who owns what so I don't overwrite their files.)
2. Will the GitHub repo be **public** for submission?
3. Is your **AWS Builder Center profile + SheerID student verification** already completed or in progress?

**Answer:** **Solo initially.** (Repo visibility & SheerID status still to be confirmed.)
