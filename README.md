# CoreWeave Autonomous GPU Data Center AI Operations Platform

Production-grade multi-agent AI operations platform modeled on CoreWeave GPU clusters (`H100_SXM5_80GB`, `H200_SXM_141GB`, `GB200_NVL72`), powered by **FastAPI, SQLAlchemy, Pydantic v2, LightGBM + XGBoost, LangGraph, WebSockets/SSE, React + TypeScript + Tailwind CSS + Recharts**.

## Key Capabilities
1. **Truly Autonomous 5-Agent Background Loop**:
   - Boots automatically with FastAPI lifespan and advances continuously through replayed telemetry ticks without waiting for manual clicks.
   - Coordinated via a single compiled **LangGraph** supervisor (`backend/orchestrator/graph.py`) with event-driven scheduling for Agent 4 & Agent 5, persisting every decision, incident, ticket, quarantine, and billing validation record to SQLite (`coreweave_ops.db`) and pushing live updates over WebSockets/SSE.
   - Includes **Pause / Resume / Step / Speed (`0.5x`–`4x`)** playback controls in the UI.
2. **Explainable to a 15-Year-Old (First-Class UX)**:
   - **Global View Mode Toggle**: `Simple Mode (Plain English)` (ON by default) vs. `Architect Mode (Raw Telemetry)`.
   - Every autonomous decision emits both a technical payload and a plain-English narrative (`plain_title`, `what_happened`, `everyday_analogy`, `why_it_matters`, `what_agent_did_automatically`).
   - Contextual `?` tooltips on every metric/chart, an interactive Data Center Guide (`/glossary`), a 3-step welcome tour on first sign-in, and Light/Dark mode.
3. **Five Specialized AI Operational & Financial Agents**:
   - **Agent 1 — Health Watchdog (`backend/agents/node_failure.py`)**: Strict time-based split LightGBM+XGBoost ensemble predicting both real-time faults (`node_agent_verdict`) and 72-hour future failure risk (`failure_within_72h`), deterministic hard guardrails (`Xid {48,64,74,79,95}`, `hbm_remapped_rows >= 490`, `pcie_replay_per_min > 8.0`, `ib_port_rate_gbps < 400`), lemon-batch detection, and zero-disruption repair slot scheduling from `coreweave_active_job_schedules.csv`.
   - **Agent 2 — Cooling & Power Guardian (`backend/agents/power_thermal.py`)**: Hierarchical per-rack baselines (`rack_id_specific` → `gpu_model_and_cooling_arch` → `fleet_fallback`), explicit separation of **sensor faults** from **real thermal emergencies**, job-throttling correlation, energy KPI (`energy_kwh_per_gpu_hr`), and strictly read-only webhook/email outbox alerting.
   - **Agent 3 — Cluster Launchpad (`backend/agents/test_orchestrator.py`)**: GPU-generation-specific bring-up gates (`450 Gbps` H100/H200, `800 Gbps` GB200), Firmware/Zap, Seatrial, DCGM L2–L4, NCCL `>= 92%`, strict **`ib_fabric_healthy_pct == 100%`** gate, `burn_in_sdc_errors == 0`, cross-agent gating, up to 2 automatic transient retries, and persistent SQLite repeat-offender quarantines + cluster-held triage queue.
   - **Agent 4 — Alert Triage Agent (`backend/agents/alert_triage.py`)**: Consumes Agents 1–3 + infra telemetry, normalizes alerts, deduplicates chatter while preserving escalating conditions, correlates CDU/rack/node cascades while keeping simultaneous independent faults separate, scores `P1`–`P4` severity, matches runbooks & owners, opens internal ITSM-ready repair tickets, and monitors SLA escalations (`/agents/alert-triage`).
   - **Agent 5 — Usage Billing Validation Agent (`backend/agents/usage_billing.py`)**: Strictly deterministic `Decimal` financial governance reconciling metered GPU hours, contracts, effective rate cards, immutable prepayment ledgers, and Agent 4 incident-linked SLA credits against draft invoices with Finance/Admin RBAC approval workflows (`/agents/usage-billing`).

---

## Project Structure
```text
├── backend/
│   ├── agents/          # Agent 1 (node_failure), Agent 2 (power_thermal), Agent 3 (test_orchestrator)
│   ├── api/             # FastAPI main, auth routes, ops/WS/SSE routes, report exports
│   ├── core/            # Config, Pydantic v2 schemas, SQLAlchemy DB, JWT/bcrypt auth, datasets, narratives
│   ├── ml/              # Causal temporal feature engineering, LightGBM+XGBoost training & artifacts
│   ├── orchestrator/    # LangGraph supervisor graph & autonomous asyncio background engine
│   ├── tests/           # Pytest suite (auth, RBAC, ML backtest, guardrails, baselines, quarantines)
│   ├── Dockerfile
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── components/  # Layout, InfoTooltip, NarrativeCard, ProtectedRoute, WelcomeTourModal
│   │   ├── context/     # AuthContext, AppSettingsContext (Simple/Architect, Dark/Light), LiveOpsContext
│   │   ├── pages/       # SignIn, SignUp, Dashboard, Watchdog, Cooling & Power, Launchpad, Reports, Glossary
│   │   ├── types/       # TypeScript API contracts
│   │   └── utils/       # API client + 15-year-old-friendly plain-English translators
│   ├── tests/           # Playwright E2E tests
│   └── Dockerfile
├── scripts/
│   └── train_models.py  # CLI ML training & backtest reporter
├── .env.example
├── docker-compose.yml
├── start.ps1            # Windows one-command startup
└── start.sh             # Linux/macOS/Git-Bash one-command startup
```

---

## Running Locally

### Option 1: One-Command Startup
- **Windows PowerShell**:
  ```powershell
  .\start.ps1
  ```
- **Linux / macOS / Git Bash**:
  ```bash
  chmod +x start.sh && ./start.sh
  ```
- **Docker Compose**:
  ```bash
  docker compose up --build
  ```

Then open **http://127.0.0.1:5173** and click **"Try Demo Account (1-Click)"** (or sign up a new user).

### Demo Credentials
- **Operator**: `demo@coreweave-ai.ops` / `DemoOperator!2026`
- **Finance Controller**: `finance@coreweave-ai.ops` / `FinanceApprove!2026`
- **Admin**: `admin@coreweave-ai.ops` / `AdminCluster!2026`

## Extended Architecture & Dataset Docs
- [docs/AGENT4_AND_AGENT5_SPECIFICATIONS.md](docs/AGENT4_AND_AGENT5_SPECIFICATIONS.md)
- [docs/FIVE_AGENT_ARCHITECTURE_AND_DIAGRAMS.md](docs/FIVE_AGENT_ARCHITECTURE_AND_DIAGRAMS.md)
- [docs/DATA_DICTIONARY_AND_ER.md](docs/DATA_DICTIONARY_AND_ER.md)
- [docs/DATASET_AND_VERIFICATION_REPORT.md](docs/DATASET_AND_VERIFICATION_REPORT.md)

---

## Running Automated Tests
- **Backend (`pytest`)**:
  ```bash
  .venv/Scripts/python.exe -m pytest backend/tests -v
  ```
- **Frontend E2E (`Playwright`)**:
  ```bash
  cd frontend && npx playwright test
  ```
