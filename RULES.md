# FoodRelay — Team & AI Agent Rules (`RULES.md`)

> **Read this FIRST before editing any file.**
> We are a **4-person team** (1 Master Integrator + 3 Members) on a strict **Dec 20, 2026** hackathon deadline.
> Every teammate — and **any AI coding agent** working on their branch — **must** obey these rules so branches merge cleanly with zero conflicts and zero wasted rework.

---

## 1. Team Roles & Strict File Ownership

**Rule #1: Only edit files inside YOUR owned paths.** If you need a change in someone else's file, describe it in your PR / Issue comment and tag **Master** — do NOT edit it directly.

| Role Key | Who | Mission | **Owned Paths (MAY Edit)** | **DO NOT Edit** |
|---|---|---|---|---|
| `master` | Lead / Repo Owner | Final integration, merges, phase gates, `relay.py` contracts, benchmark, submission | `*` (all files, especially `relay.py` contract merges, `IMPLEMENTATION_PLAN.md`, `MASTER_PLAN.md`, `README.md`, `RULES.md`, `TEAM_PHASE_PLAN.md`, `tools/*`, `benchmark.py`) | — |
| `core` | Member A | Protocol logic & domain tests (**Amazon-less!**) | `relay.py`, `protocol_extras.py`, `benchmark.py`, `tests/test_relay.py`, `tests/test_m2_batching.py`, `tests/test_phase*.py`, `tests/test_benchmark.py` | `web/*`, `aws/*`, `template.yaml`, `aws_store.py`, `lambda_handler.py` |
| `ui` | Member B | 3-page simulator UI, Order Chat UI, Auto-Dispatch banner, Mutual-Cancel UI, Minimal Leaflet/OSM Map | `web/*`, `tests/test_ui_smoke.py` | `relay.py`, `store.py`, `aws/*`, `template.yaml`, `server.py` (request endpoints via Master) |
| `aws` | Member C | **Amazon-First!** DynamoDB, Lambda, API Gateway HTTP, SAM IaC, optional SNS/Bedrock, deploy scripts | `aws_store.py`, `lambda_handler.py`, `template.yaml`, `samconfig.toml`, `aws/*`, `tests/test_aws*.py` | `relay.py`, `web/*`, `server.py` |

*(Small exception: `server.py` route wiring is owned by `master` during integration, so members never collide on `server.py`!)*

---

## 2. Amazon-Less First vs. Amazon-First (Avoid Throwaway Code!)

### Build Local / Amazon-Less FIRST (Moves cleanly into Lambda later)
- Matching algorithm (`Layer-1 Time → Layer-2 Location → Batch Combine`)
- Rapido-style Auto-Dispatch (`OPEN → OFFERED → ACCEPTED` + 2-min decline/timeout re-dispatch)
- Two-stage mutual cancel after billing (`CANCEL_REQUESTED → CANCELLED_MUTUAL / MANUAL_REVIEW`)
- Per-order In-App Chat data model & UI (`messages[]`, unlocked after accept)
- Honor Score % + Honor-Gated Privileges (`Trusted 85%+ / Caution 60–84% / Restricted <60%`)
- Demand Pulse + Thermal Freshness Guard
- SHA-256 hash-chained audit log (`prev_hash → event_hash`)
- Minimal **Leaflet + OpenStreetMap + OSRM (`foot`)** campus node map
- Unit tests, API contract tests, benchmark

### Design Amazon-FIRST (Do NOT build fake local versions!)
- **Persistence & Locking:** DynamoDB single-table schema + `ConditionExpression` optimistic locking (local `InMemoryStore` already exists — don't invent SQLite/Postgres!)
- **API Routing & Serverless Runtime:** API Gateway HTTP + AWS Lambda (`lambda_handler.py`) + CORS + SAM `template.yaml`
- **Timer / TTL Auto-Expiry (Cloud):** DynamoDB TTL / EventBridge Scheduler (for cloud deployment)
- **Async Alerts & AI (Optional):** Amazon SNS (Demand Pulse) & Amazon Bedrock (1-sentence NL trip/order parser)
- **Static Frontend Hosting:** S3 / Amplify hosting config (don't build nginx/Docker!)

---

## 3. Branch, Commit & PR Rules

1. **Never push directly to `main`.** Always branch off the latest `main`:
   ```bash
   git checkout main && git pull origin main
   git checkout -b feat/p<phase>-<role>-<short-name>
   ```
   Examples: `feat/p1-core-auto-dispatch`, `feat/p1-ui-chat-map`, `feat/p1-aws-dynamodb-sam`.
2. **One Issue = One Branch = One PR.** Reference the Issue ID in commits (e.g., `[P1-CORE-1] Add OFFERED auto-dispatch state`).
3. **Never commit secrets.** Zero AWS keys (`AKIA...`), `.env`, `samconfig.toml` credentials, or tokens in git.
4. **Preserve privacy & invariants:**
   - Never expose raw order counts in `public_profile()` — only `honor_score` and `avg_rating`.
   - Never reveal `contact_number` before order acceptance.
   - Never reveal `otp` to `S` (Receiver only!).
   - Never allow unilateral cancel/withdraw after `BILLED` (must use two-stage mutual cancel!).
   - Always keep `destination` / `location` free-text (no default hostel pre-filled on students).
5. **Backward compatibility:** Existing `M1` & `M2` tests (`15/15`) **must stay green** after every merge.

---

## 4. Mandatory Merge Gate (Run BEFORE Asking Master to Merge!)

Every member runs this CLI checker before opening/merging a PR:
```bash
# Check current working tree / branch against main
python tools/merge_check.py --role core --base main
# (Master checks a teammate's branch before merging)
python tools/merge_check.py --branch origin/feat/p1-ui-chat-map --role ui --base main
```
- **Score ≥ 85 & zero hard blockers** → `PASS` (safe for Master to merge).
- **Hard blockers (auto-fail, DO NOT merge):** merge conflicts, Python syntax error, secret leak (`AKIA...`), or failing unit tests.
- **Role boundary warning:** editing files outside your owned paths drops score and requires explicit Master review.

---

## 5. Instructions for Other AI Agents

When starting a task on a teammate's branch:
1. Read `RULES.md` + `TEAM_PHASE_PLAN.md` + the assigned Issue description.
2. Check existing contracts in `relay.py` and `store.py` — do **not** rename existing fields or break JSON response shapes.
3. Implement **only** the assigned Issue inside the role's owned paths.
4. Add unit tests for every new behavior.
5. Run `python tools/merge_check.py --role <your-role>` and paste the output into your PR summary.
