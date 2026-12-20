<div align="center">

<a href="#quick-start">
  <img src="assets/santarelay-banner.png" alt="SantaRelay — Stay warm. Make a wish. Someone heading your way can help." width="100%" />
</a>

<br />

<p>
  <a href="https://github.com/AnonymoushackDwrks/AWS_Foodrelay/actions/workflows/ci.yml">
    <img src="https://img.shields.io/github/actions/workflow/status/AnonymoushackDwrks/AWS_Foodrelay/ci.yml?branch=main&style=for-the-badge&label=CI&color=1F8A70&labelColor=0B1526" alt="CI Status" />
  </a>
  <img src="https://img.shields.io/badge/Winter_Hacks-AWS_Builder_Center-F5C451?style=for-the-badge&labelColor=0B1526" alt="Winter Hacks" />
  <img src="https://img.shields.io/badge/Python-3.12+-3776AB?style=for-the-badge&logo=python&logoColor=white&labelColor=0B1526" alt="Python 3.12+" />
  <img src="https://img.shields.io/badge/AWS-Lambda_%C2%B7_DynamoDB_%C2%B7_S3-D9414E?style=for-the-badge&logo=amazonaws&logoColor=white&labelColor=0B1526" alt="AWS Serverless" />
  <img src="https://img.shields.io/badge/PWA-Mobile_First-67E8F9?style=for-the-badge&labelColor=0B1526" alt="Installable PWA" />
</p>

<p>
  <strong>A festive, zero-fleet, concurrency-safe campus peer-relay protocol on AWS</strong><br />
  <em>Powered by FoodRelay · Built for Winter Hacks (Bharat Builds Tour #3 · WeMakeDevs × AWS Builder Center)</em>
</p>

<p>
  <a href="#the-story">Story</a> ·
  <a href="#live-app">Live App</a> ·
  <a href="#features">Features</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#benchmarks">Benchmarks</a> ·
  <a href="#quick-start">Quick Start</a> ·
  <a href="#aws-deploy">AWS Deploy</a> ·
  <a href="#project-map">Docs &amp; Map</a>
</p>

</div>

<img src="assets/divider-snow.svg" alt="" width="100%" />

## <a id="the-story"></a>🎅 The Winter Story

> *It's 7:45 pm on a chilly campus evening. Meera is revising in her hostel and wishes for a hot coffee. Arjun is already at the canteen walking back toward Block A. **SantaRelay** turns students' existing walks into warm, trustworthy peer deliveries — without a single extra fleet vehicle.*

<div align="center">
  <img src="assets/santarelay-journey.png" alt="3-step SantaRelay journey: Make a Wish, Matched on an Existing Walk, Blind OTP Handoff" width="100%" />
</div>

<br />

<table>
  <tr>
    <td width="50%" valign="top">
      <h3>🎁 Wisher Mode (In the Hostel)</h3>
      <ul>
        <li>Pick a campus spot (Canteen, IT/MBA/Night Canteen, Library Kiosk, Store, Stationery, Pharmacy)</li>
        <li>Build a quick wish checklist with earliest &amp; latest pickup windows</li>
        <li>Track live status with contact numbers masked until billed</li>
        <li>Confirm handoff using a <strong>blind 4-digit OTP</strong> visible only to you</li>
      </ul>
    </td>
    <td width="50%" valign="top">
      <h3>🛷 Santa Mode (Already Walking Back)</h3>
      <ul>
        <li>Go active with departure time, pickup spot (or <strong>All Spots</strong>), and destination</li>
        <li>Accept wishes with a <strong>5-minute anti-prank buffer</strong> before purchase</li>
        <li>Confirm billing to activate the commit lock &amp; reveal contact details</li>
        <li>Earn non-cash points on verified OTP handoffs — auto-deactivates after delivery</li>
      </ul>
    </td>
  </tr>
</table>

<img src="assets/divider-snow.svg" alt="" width="100%" />

## <a id="live-app"></a>📱 Live App Preview

Real screenshots captured directly from [`server.py`](server.py) — installable as a standalone mobile PWA with the Midnight Navy, Lantern Gold, and Santa Crimson winter palette.

<div align="center">
  <img src="assets/santarelay-app-showcase.png" alt="SantaRelay live mobile screens: Welcome, Wisher Mode, and Santa Mode" width="100%" />
</div>

<br />

<details>
  <summary><strong>🖥️ Preview the Desktop Interaction Monitor &amp; Audit Console (<code>/monitor</code>)</strong></summary>
  <br />
  <div align="center">
    <img src="assets/santarelay-monitor.png" alt="SantaRelay Interaction Monitor showing Local/AWS toggle, Virtual Clock, Demo Scenarios, and Privacy-Safe Honor Score Board" width="100%" />
  </div>
  <p align="center"><sub>Switch live between Local &amp; AWS backends, step the virtual clock, run 1-click race/timeout demos, and inspect privacy-safe Honor Scores.</sub></p>
</details>

<img src="assets/divider-snow.svg" alt="" width="100%" />

## <a id="features"></a>✨ What Makes SantaRelay Special

| Area | Highlight |
| :--- | :--- |
| ❄️ **Festive Winter UX** | Midnight sky theme, glowing hostel window art, toggleable falling snow, and guided form animations. |
| 🎵 **Music Box &amp; Alerts** | Default looping holiday music-box melody with mute toggle, plus Android Service Worker pull-down alerts &amp; Windows desktop notifications with anti-spam dedupe. |
| 🔒 **Two-Phase Anti-Prank Lock** | Soft hold + 5-min buffer (auto-reopens silently if unbilled) → irreversible billing commit lock once purchased at the counter. |
| 🛡️ **Privacy-Safe Trust Layer** | Displays **Honor Score %** and average `★` rating only (**never raw order counts**). Phones stay masked until billed; 4-digit OTP is blind to the carrier. |
| 🤝 **Mutual Cancel &amp; Auto-Dispatch** | 2-minute Rapido-style offer timeout, post-billing two-stage mutual cancel (`request / respond / revert`), and in-order chat. |
| ⛓️ **Tamper-Evident Audit Chain** | SHA-256 hash-chained event ledger verified via [`GET /api/audit/verify`](tools/audit_verify.py) + idempotent `Idempotency-Key` replay cache. |
| ⚡ **Concurrency-Safe Storage** | Pluggable `StateStore` with optimistic version locking (`InMemoryStore` locally, DynamoDB `ConditionExpression` + TTL on AWS). |
| 🔁 **Local ↔ Live AWS Toggle** | Switch between `server.py` and the deployed API Gateway HTTPS stack right from the Monitor UI. |

### Honest Status: `main` vs. Branches &amp; Proposals

| Track | Location | Status |
| :--- | :--- | :--- |
| **SantaRelay PWA + Core `1R–1S` Engine + AWS SAM Stack** | `main` | ✅ Live in this branch (`MAX_CAPACITY = 1`) |
| **`3R–1S` Multi-Order Batching (Santa's Sack)** | `feat/batching-3r-1s` | 🌿 Feature branch |
| **GPS Radar Tracker** | `feat/gps-radar-tracker` | 🌿 Feature branch |
| **2-Leg Multi-Hop Relay POC** | [`relay_multihop.py`](relay_multihop.py) | 🧪 Standalone POC |
| **Become Santa &amp; 1-Credit Economy Design** | [`docs/SantaRelay_Festive_Transformation.md`](docs/SantaRelay_Festive_Transformation.md) · [`docs/SantaRelay_Rating_and_Credits.md`](docs/SantaRelay_Rating_and_Credits.md) | 📝 Design proposal |

<img src="assets/divider-snow.svg" alt="" width="100%" />

## <a id="architecture"></a>🏗️ Architecture &amp; Lifecycle

<div align="center">
  <img src="assets/santarelay-architecture.svg" alt="SantaRelay System Architecture across web PWA, dual local/AWS API layer, pure Python domain engine, and pluggable StateStore" width="100%" />
</div>

<br />

<div align="center">
  <img src="assets/santarelay-lock-flow.svg" alt="Two-Phase Anti-Prank Lock and Blind OTP Handoff Lifecycle" width="100%" />
</div>

<img src="assets/divider-snow.svg" alt="" width="100%" />

## <a id="benchmarks"></a>📊 Greedy vs. Optimal Global Matcher

Measured directly on `main` via `python benchmark_optimal.py` — showing how global matching rescues stranded wishes compared to naive first-come greedy pairing:

<div align="center">
  <img src="assets/benchmark-optimal.svg" alt="Benchmark chart comparing Greedy vs Optimal global matcher fulfilment" width="94%" />
</div>

<details>
  <summary><strong>Raw terminal output from <code>python benchmark_optimal.py</code></strong></summary>

```text
Scenario: H3/H4 Greedy Trap
Matcher    Matched    Fulfil%    Stranded         Assignments
Greedy     1/2       50.0       B                A->S1
Optimal    2/2       100.0      none             A->S2, B->S1
Gain: +1 order(s) rescued (+50.0% fulfilment)

Scenario: Campus Dinner Rush (6 orders)
Matcher    Matched    Fulfil%    Stranded         Assignments
Greedy     4/6       66.7       O2, O4           O1->S1, O3->S3, O5->S2, O6->S5
Optimal    6/6       100.0      none             O1->S2, O2->S1, O3->S4, O4->S3, O5->S6, O6->S5
Gain: +2 order(s) rescued (+33.3% fulfilment)
```

</details>

<img src="assets/divider-snow.svg" alt="" width="100%" />

## <a id="quick-start"></a>🚀 Quick Start (Zero External Dependencies)

### Option 1 — Run the Server Directly

```powershell
python server.py
```

Open any view (auto-synced every 1s on a shared session):

| Surface | URL | Purpose |
| :--- | :--- | :--- |
| **SantaRelay App (PWA)** | `http://127.0.0.1:8000/` | Sign in, create account, or continue as Guest (`Wish` / `Santa`) |
| **Source (`S`) Simulator** | `http://127.0.0.1:8000/source?student=ST04` | Classic carrier control panel |
| **Receiver (`R`) Simulator** | `http://127.0.0.1:8000/receiver?student=ST01` | Classic wisher control panel |
| **Interaction Monitor** | `http://127.0.0.1:8000/monitor` | Virtual clock, 1-click demos, Honor Score board, audit verification |

### Option 2 — One-Click 3-Tab Windows Launcher

```powershell
.\start_simulator.ps1
```

### Run Tests, Benchmarks &amp; Audit Verifier

```powershell
python -m unittest discover -s tests -v    # 15 automated test suites
python benchmark_optimal.py                # Greedy vs. Optimal global matcher
python tools/audit_verify.py               # Verify SHA-256 hash chain + tamper demo
python tools/merge_check.py --base main --skip-tests
```

<img src="assets/divider-snow.svg" alt="" width="100%" />

## <a id="aws-deploy"></a>☁️ AWS Serverless Deployment (SAM)

[`template.yaml`](template.yaml) deploys a complete HTTPS stack with zero local server dependency:

- **API Gateway HTTP v2** — CORS + `Idempotency-Key` support
- **AWS Lambda (Python 3.12)** — [`lambda_handler.py`](lambda_handler.py) serving both `/api/*` and static web assets
- **Amazon DynamoDB** — `PAY_PER_REQUEST` single-table store with optimistic locking (`ConditionExpression`) and TTL
- **Amazon S3 (Private)** — encrypted (`AES256`) static PWA asset hosting

```powershell
.\tools\deploy_aws.ps1 -StackName foodrelay-stack -Region ap-south-1
```

After deploying, paste the `WebUrl` output into **Monitor → Backend API → Live AWS → Save URL** to test directly against the live cloud stack, or verify with [`tools/verify_aws_live.py`](tools/verify_aws_live.py).

<details>
  <summary><strong>🔌 Full HTTP API Route Reference (<code>server.py</code>)</strong></summary>

| Group | Routes |
| :--- | :--- |
| **Views &amp; Health** | `GET /api/health` · `GET /api/view/source` · `GET /api/view/receiver` · `GET /api/view/monitor` · `GET /api/snapshot` · `GET /api/demand-pulse` · `GET /api/audit/verify` |
| **Auth &amp; Profile** | `POST /api/auth/login` · `POST /api/auth/guest` · `POST /api/profile/update` |
| **Wish &amp; Trip Lifecycle** | `POST /api/orders` · `POST /api/orders/cancel` · `POST /api/source/status` · `POST /api/orders/accept` · `POST /api/orders/expected-bill` · `POST /api/orders/bill` · `POST /api/orders/withdraw` · `POST /api/orders/delivering` · `POST /api/orders/verify-otp` |
| **Dispatch, Trust &amp; Chat** | `POST /api/orders/dispatch` · `POST /api/orders/offer-respond` · `POST /api/orders/cancel-request` · `POST /api/orders/cancel-respond` · `POST /api/orders/cancel-revert` · `POST /api/orders/cancel-rate` · `POST /api/orders/kitchen-delay` · `POST /api/orders/report-issue` · `POST /api/orders/resolve-review` · `POST /api/orders/rate` · `POST /api/orders/chat` |
| **Simulator Controls** | `POST /api/clock/advance` · `POST /api/clock/sync` · `POST /api/clock/jump` · `POST /api/demo/scenario` · `POST /api/reset` |

</details>

<img src="assets/divider-snow.svg" alt="" width="100%" />

## <a id="project-map"></a>🗂️ Repository Map &amp; Docs

```text
AWS_Foodrelay/
├── assets/                   # README visuals (banner, journey art, live screenshots, SVGs)
├── web/                      # Installable SantaRelay PWA (index, source, receiver, monitor, sw.js)
├── relay.py                  # Pure Python domain engine (matching, locks, OTP, honor, audit chain)
├── relay_multihop.py         # Standalone 2-leg multi-hop relay POC
├── server.py                 # Local HTTP server + Idempotency-Key replay cache
├── lambda_handler.py         # AWS Lambda entry point (API GW HTTP v2 + S3 asset serving)
├── store.py / aws_store.py   # Pluggable StateStore (InMemoryStore & DynamoDBStore)
├── demo_scenarios.py         # One-click repeatable demo scenarios + Demand Pulse fallback
├── benchmark_optimal.py      # Greedy vs. Optimal global matcher benchmark
├── template.yaml             # AWS SAM serverless template
├── tools/                    # deploy_aws.ps1, verify_aws_live.py, audit_verify.py, merge_check.py
├── tests/                    # 15 automated unit, API, mock-AWS, and UI smoke test suites
└── docs/                     # Festive transformation, rating/credits model, demo script & plans
```

<details>
  <summary><strong>📚 Documentation Index (<code>docs/</code>)</strong></summary>

- 🎅 **Festive Vision:** [`docs/SantaRelay_Festive_Transformation.md`](docs/SantaRelay_Festive_Transformation.md)
- 💳 **Ratings &amp; Credits Proposal:** [`docs/SantaRelay_Rating_and_Credits.md`](docs/SantaRelay_Rating_and_Credits.md)
- 🎬 **Demo Video Script:** [`docs/DEMO_SCRIPT.md`](docs/DEMO_SCRIPT.md)
- ✅ **QA Checklist:** [`docs/QA_CHECKLIST.md`](docs/QA_CHECKLIST.md)
- 🧭 **Team Rules &amp; Ownership:** [`docs/RULES.md`](docs/RULES.md)
- 🗺️ **Master Plan &amp; Tracker:** [`docs/MASTER_PLAN.md`](docs/MASTER_PLAN.md) · [`docs/IMPLEMENTATION_PLAN.md`](docs/IMPLEMENTATION_PLAN.md) · [`docs/TEAM_PHASE_PLAN.md`](docs/TEAM_PHASE_PLAN.md)
- 📖 **Product Plan &amp; Simulator Guide:** [`docs/FoodRelay-Product-Plan.md`](docs/FoodRelay-Product-Plan.md) · [`docs/FoodRelay-Manual-Simulator.md`](docs/FoodRelay-Manual-Simulator.md)

</details>

<br />

<div align="center">
  <img src="assets/santarelay-footer.svg" alt="Stay warm. Make a wish. Someone heading your way can help." width="100%" />
</div>
