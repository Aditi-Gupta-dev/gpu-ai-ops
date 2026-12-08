# Dataset Quality, Financial Reconciliation & Verification Report

> **Synthetic Data Notice:** All generated customer, contract, invoice, financial, ownership, and incident datasets are synthetic test artifacts created with fixed random seed `20261205` (`scripts/generate_agent4_datasets.py` and `scripts/generate_agent5_datasets.py`). Original 6 datasets were left completely untouched.

---

## 1. Phase 1 Source Code vs `CoreWeave_AI_Ops_15yo_Visual_Guide.pdf` Audit
Inspection of the existing codebase revealed minor documentation-vs-code differences treated with source code as implementation truth:
1. **Background LLM Polishing Cadence:** PDF Page 6 summarizes `Background Anomaly Story Polish` as `0 to 1 call / tick (cached!)`, whereas `backend/orchestrator/engine.py` also enforces a 300-second inter-call throttle and 120-second rate-limit cooldown (`_last_bg_llm_at`, `_bg_llm_cooldown_until`).
2. **Power & Thermal Dataset Coverage:** PDF Page 1 states *"25 Cooling Racks watched 24/7"* across 50 servers, whereas `coreweave_power_thermal_agent_5000.csv` spans 200 2-hour intervals (`2026-10-01 00:00` to `2026-10-17 14:00`) across 25 racks mapped to 5 clusters (`cw-cls-01,03,05,07,09`), while `coreweave_node_failure_agent_5000.csv` spans 100 6-hour intervals (`2026-10-01 00:00` to `2026-10-25 18:00`) across all 50 nodes and 10 clusters.
3. **Quarantine Release Route:** PDF Page 16 refers to `Clear Hold` on both `QUARANTINED` and `CLUSTER_HELD` states, both served by `POST /api/quarantines/{node_id}/release`.

---

## 2. Generated Dataset Volumes & Validation (`scripts/validate_agent_datasets.py`)

All **27 integrity validation checks PASSED** (`all_passed: true`, zero mismatches):

### Agent 4 Datasets
| File | Record Count | Primary Key Check | Integrity Highlights |
|---|---|---|---|
| `coreweave_alert_events.csv` | 13,500 | 13,500 unique `alert_id` & `event_id` | 0 bad infra/job FKs; includes cascades, duplicates, transients & independent faults |
| `coreweave_incident_history.csv` | 1,600 | 1,600 unique `incident_id` | Every incident linked to valid alert events & existing nodes/clusters |
| `coreweave_runbooks.csv` | 64 | 64 unique `runbook_id` | Covers GPU, thermal, power, IB, NVLink, PCIe, firmware, storage & sensors |
| `coreweave_resource_ownership.csv` | 109 | 109 unique `owner_id` | Combined runbooks + ownership = 173 rows; maps all clusters, racks & nodes |
| `coreweave_maintenance_windows.csv` | 600 | 600 unique `maintenance_window_id` | Aligned with `coreweave_active_job_schedules.csv`; 0 invalid timestamps |
| `coreweave_repair_ticket_history.csv` | 1,600 | 1,600 unique `ticket_id` | 0 orphaned `incident_id` FKs; full ack, resolution & SLA breach lifecycle |

### Agent 5 Datasets
| File | Record Count | Primary Key Check | Integrity Highlights |
|---|---|---|---|
| `coreweave_customer_master.csv` | 120 | 120 unique `customer_id` | Mix of Enterprise, AI Research, Startup & HPC (USD, EUR, GBP) |
| `coreweave_customer_contracts.csv` | 150 | 150 unique `contract_id` | Covers Reserved, On-Demand, Committed & Hybrid models incl. early expirations |
| `coreweave_contract_rate_cards.csv` | 200 | 200 unique `rate_card_id` | Effective-dated historical & active rate revisions |
| `coreweave_gpu_usage_metering.csv` | 18,000 | 18,000 unique `usage_record_id` | Valid infra & `active_job_id` FKs; differentiates allocated vs actual vs billable hrs |
| `coreweave_sla_credit_records.csv` | 600 | 600 unique `sla_credit_id` | Linked to real Agent 4 incidents; `REJECTED_ALERT_ONLY` credits = `0.00` |
| `coreweave_prepayment_ledger.csv` | 1,163 | 1,163 unique `transaction_id` | Exact `Decimal` balance chain (`0` arithmetic anomalies) |
| `coreweave_draft_invoices.csv` | 1,200 | 1,200 unique `invoice_id` | Clean + 12 discrepancy types; every draft total matches line-item sum exactly |
| `coreweave_invoice_line_items.csv` | 7,200 | 7,200 unique `invoice_line_id` | `0` cent mismatches across 1,200 invoices |
| `coreweave_billing_validation_ground_truth.csv` | 1,200 | 1,200 unique `validation_case_id` | 785 `VALIDATED`, 350 `EXCEPTION`, 65 `REVIEW_REQUIRED` (`415` non-validated) |

---

## 3. Financial Reconciliation Benchmark (Agent 5 vs Ground Truth)
Observed directly from `run_billing_reconciliation_cycle()` against `coreweave_billing_validation_ground_truth.csv`:
- **Invoices Checked:** 1,200
- **Validated Clean:** 785
- **Flagged Exceptions:** 350 (`EXCEPTION`) + 65 (`REVIEW_REQUIRED`) = 415
- **Potential Revenue Leakage Detected:** `$2,453.25`
- **Potential Customer Overbilling Detected:** `$30,405.84`
- **Reconciliation Match Accuracy vs Ground Truth:** **`100.0%`**
- **Prepayment Ledger Math Anomalies:** `0` across 1,163 ledger transactions

---

## 4. Automated Test & Verification Summary
1. **Backend Pytest Suite (`pytest backend/tests -v`):** **`16 passed, 0 failed`** (`34.80s`):
   - `test_agent4_alert_triage.py` (4/4): dataset integrity, deduplication with worsening escalation preservation, CDU cascade correlation vs simultaneous independent fault separation, idempotency, `UNKNOWN` root-cause honesty, SLA escalation, RBAC, human-approved resolution.
   - `test_agent5_usage_billing.py` (2/2): 1,200-invoice Decimal ground-truth benchmark (`>=95%`, observed `100.0%`), all discrepancy categories, SLA alert-only rejection, prepayment math chain, Finance/Admin RBAC approval vs Operator `403`, immutable draft invoice preservation.
   - `test_auth_and_api.py` (3/3), `test_llm_integration.py` (2/2), `test_ml_and_agents.py` (5/5): full regression pass for Auth/RBAC, Copilot/LLM, Agents 1–3, ML backtest, WebSocket/Reports.
2. **Frontend Production Build (`npm run build`):** TypeScript (`tsc -b`) + Vite production bundle build verified.
3. **Playwright E2E (`npx playwright test`):** **`1 passed (26.8s)`** with **`0` browser console errors** and **`0` failed API calls**, covering Sign Up, Demo Operator Sign In, live autonomous WebSocket ticks, Simple/Architect toggle, all 5 Agent pages (`/agents/node-failure`, `/agents/power-thermal`, `/agents/test-orchestration`, `/agents/alert-triage`, `/agents/usage-billing`), ticket acknowledgement, invoice validation, Reports/JSON export, and Finance Controller Sign In + exception approval.

---

## 5. Known Limitations & Operational Notes
- External ITSM integration (`ITSMTicketAdapter`) operates via `InternalOnlyTicketAdapter` (`INTERNAL_ONLY_SERVICENOW_READY`, `external_ticket_confirmed = False`) pending real enterprise ServiceNow/Jira API credentials.
- Pre-trained ML artifacts (`LightGBM` / `XGBoost`) trigger standard minor version/serialization warnings from `scikit-learn` / `xgboost` on load without affecting inference accuracy.
- On Windows, local loopback tests using `TestClient` (`anyio.BlockingPortal`) or live browser servers require elevated local socket/loopback access outside restricted sandboxes.
