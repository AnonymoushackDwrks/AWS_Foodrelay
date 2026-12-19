# FoodRelay — Final Pre-Submission QA Checklist

Run through every item below before submitting on **WeMakeDevs** (deadline: **Dec 20, 2026**).

---

## 1. Team Eligibility & Admin
- [ ] **SheerID verification completed** for ALL 4 teammates:
  - [ ] Member 1 (`master` / Lead)
  - [ ] Member 2 (`core`)
  - [ ] Member 3 (`ui`)
  - [ ] Member 4 (`aws`)
- [ ] All 4 teammates added to the hackathon team submission on WeMakeDevs.
- [ ] **GitHub repository is Public**: `https://github.com/AnonymoushackDwrks/AWS_Foodrelay` (verify in an incognito browser window).
- [ ] Default branch `main` has all Phase 1–3 PRs merged with zero unresolved conflicts.

---

## 2. Live AWS & Local Verification
- [ ] **Live API Gateway URL responds** (`GET /api/view/monitor` returns HTTP `200` and `"ok": true`).
- [ ] **Live Frontend URL loads** (S3 / Amplify / hosted static `web/`) with **zero console errors**.
- [ ] **CORS configured** so browser UI can call the live API Gateway URL cleanly.
- [ ] **Live DynamoDB Race Proof passed**: 2 simultaneous `POST /api/orders/accept` requests produce **1 winner (`200`)** and **1 conflict (`409` or `400`)**.
- [ ] **AWS Billing / Cost Safety**: Budget alert set ($0–$2), teardown command documented in `aws/README_AWS.md`.

---

## 3. Code Quality, Security & Tests
- [ ] **Zero secrets committed**: no `AKIA...` / `ASIA...` keys, `.env`, tokens, or private keys in git history.
- [ ] Run full test suite on clean `main`:
  ```bash
  python3 -m unittest discover -s tests -v
  ```
- [ ] Run merge hygiene check on `main`:
  ```bash
  python3 tools/merge_check.py --role master --base main
  ```
- [ ] Run benchmarks and confirm numbers match `README.md`:
  ```bash
  python3 benchmark.py
  python3 benchmark_optimal.py
  ```
- [ ] Run SHA-256 tamper demo:
  ```bash
  python3 tools/audit_verify.py --tamper-demo
  ```

---

## 4. End-to-End Flow Smoke Check
- [ ] **Auto-Dispatch:** `OPEN → OFFERED` (2-min deadline) → decline/timeout re-dispatches → `ACCEPTED`.
- [ ] **3R–1S Batching:** Same destination batches up to 3 orders under `B1`; mismatched destination blocked.
- [ ] **In-App Order Chat:** Blocked before accept; works between `R` and `S` while active; blocked after delivery.
- [ ] **Two-Stage Mutual Cancel:** Unilateral cancel/withdraw blocked after `BILLED`; request → `CANCEL_REQUESTED`; approve → `CANCELLED_MUTUAL`; reject → `MANUAL_REVIEW`.
- [ ] **Blind OTP:** Hidden from `S`, visible only to `R`; wrong OTP rejected; correct OTP completes delivery & unlocks mutual rating.
- [ ] **Privacy:** No raw order counts exposed in `public_profile()`; no phone numbers revealed before accept; no default hostel pre-filled.
- [ ] **Audit Chain:** `GET /api/audit/verify` returns `"valid": true` with `head_hash`.

---

## 5. Submission Assets
- [ ] **Demo video** recorded (2–3 min, following [DEMO_SCRIPT.md](DEMO_SCRIPT.md)), uploaded & set to **Public / Unlisted**.
- [ ] Video link opens cleanly in an incognito window with clear audio and readable text.
- [ ] `README.md` includes: project pitch, Mermaid AWS architecture diagram, setup/deploy steps, benchmark table, screenshots, and live URL.
- [ ] Final submission form submitted on WeMakeDevs and confirmation screenshot saved.
