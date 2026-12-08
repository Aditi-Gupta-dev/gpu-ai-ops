# Agent 4 & Agent 5 — Functional, Technical, API & UI Specifications

> **Synthetic Data Disclaimer:** All customer, contract, invoice, financial, personnel, and incident datasets generated for Agents 4 and 5 are synthetic datasets created strictly for architectural and financial-logic verification. They do not represent actual proprietary CoreWeave company records.

---

## 1. Agent 4 — Alert Triage Agent (`backend/agents/alert_triage.py`)

### 1.1 Functional Specification
- **Business Objective:** Automatically consume infrastructure alerts across GPU Watchdog (Agent 1), Cooling & Power Guardian (Agent 2), Cluster Launchpad (Agent 3), and storage/network monitors; suppress duplicate chatter; correlate causally linked cascades into single actionable incidents; score severity deterministically (`P1`–`P4`); attach runbooks and responsible owners; open internal repair tickets; and track acknowledgement, SLA escalation, and recurring faults.
- **Customer & Operator Value:** Eliminates shift alert fatigue while ensuring simultaneous independent faults remain cleanly separated.
- **Safety & Human-in-the-Loop Rules:**
  - Creates internal incidents and internal repair tickets (`INTERNAL_ONLY_SERVICENOW_READY`, `external_ticket_confirmed = False`). Never fabricates external ServiceNow confirmation.
  - Never executes risky physical hardware/cooling operations automatically.
  - Critical (`P1` / `P2`) incident closure requires explicit `human_approved = True` (`POST /api/alert-triage/incidents/{incident_id}/resolve`).

### 1.2 Technical Specification
- **Ingestion & Normalization (`normalize_alert_event`):** Maps heterogeneous severity labels (`CRITICAL`→`P1`, `WARNING`→`P2`, `SENSOR_FAULT`→`P3`, `OK`→`P4`) and computes SHA-1 resource-metric `fingerprint`. Enforces `event_id` unique constraint idempotency.
- **Deduplication (`deduplicate_alerts`):** Configurable window (`300s`). Suppresses identical fingerprint chatter as `SUPPRESSED_DUPLICATE` **while strictly preserving escalating severity upgrades or >20% worsening metric transitions**.
- **Topology-Aware Correlation (`correlate_alerts_into_groups`):** Configurable correlation window (`360s`).
  - Rule 1 (Cooling/Power Cascade): Same `cluster_id` and shared `(cdu_id or rack_id)` with `THERMAL_COOLING`/`POWER_INFRA` root merges related GPU thermal/throttle/XID cascade alerts into 1 incident.
  - Rule 2 (Same-Node Hardware Link): Same `node_id` merges causally coupled `PCIE_FABRIC`/`NVLINK_INTERCONNECT`/`GPU_HARDWARE` faults.
  - Simultaneous Independent Fault Isolation: Alerts in separate domains (e.g., `STORAGE_NETWORK` on node A vs `GPU_HARDWARE` on node B, or sensor faults vs thermal emergencies) stay in separate incidents.
- **Deterministic Severity & Root Cause (`determine_root_cause_and_severity`):** Evaluates affected GPUs, affected nodes, active customer jobs, job throttling, Agent 1 72h risk, Agent 2 thermal vs sensor fault status, maintenance window overlap, and prior recurrence (`recurrence_flag`). Returns `UNKNOWN` (`confidence < 0.6`) if diagnostic evidence is missing.
- **Escalation Loop:** Monitors unacknowledged open `P1`/`P2` tickets against SLA targets (`P1: 15m`, `P2: 30m`, `P3: 120m`, `P4: 360m`) and flags `sla_breach_flag = True` + `escalation_flag = True`.

---

## 2. Agent 5 — Usage Billing Validation Agent (`backend/agents/usage_billing.py`)

### 2.1 Functional Specification
- **Business Objective:** Reconcile actual GPU usage metering against customer contracts, effective-dated rate cards, immutable prepayment ledgers, Agent 4 incident-linked SLA credits, and draft invoices to detect overbilling, revenue leakage, and data-quality errors for explicit Finance approval.
- **Financial Governance Guardrails:**
  - All monetary and hour calculations use Python `decimal.Decimal` (`ROUND_HALF_UP`, `0.01`) and SQLAlchemy `Numeric(14, 2)` / `Numeric(12, 4)`.
  - LLMs may explain discrepancies in plain English, **never compute or approve financial figures**.
  - Agent 5 never modifies original draft invoices, never alters historical prepayment ledger rows, never issues invoices/payments, and cannot approve its own exceptions.

### 2.2 Technical Specification
- **Usage Reconciliation:** Differentiates `allocated_gpu_hours`, `actual_gpu_hours`, and `billable_gpu_hours`. Excludes `DUPLICATE_METERING`, `FAILED_JOB_NON_BILLABLE`, `NON_BILLABLE_INTERNAL`, and `OUTSIDE_CONTRACT_DATES` while tracking `IDLE_RESERVED`, `BILLABLE_RESERVED`, `OVER_COMMITTED_CAPACITY`, and `MISSING_METERING`.
- **Rate Card & Contract Validation:** Resolves effective-dated `ContractRateCardModel` for billing period start date across `Reserved_Capacity`, `On_Demand`, `Committed_Usage`, and `Hybrid_Usage` models; detects expired contracts and currency mismatches.
- **Prepayment Chain Invariant (`reconcile_prepayment_ledger`):** Verifies sequential `opening_balance + deposits + adjustments - drawdowns - refunds == closing_balance` and flags duplicate invoice drawdowns or negative balances.
- **SLA Credit Eligibility (`SLACreditRecordModel` × `IncidentModel`):** Verifies linked Agent 4 incident impact; alerts without qualifying downtime (`REJECTED_ALERT_ONLY`) always yield `0.00` approved credit.
- **Exception Taxonomy & Statuses:** Outputs `VALIDATED`, `EXCEPTION`, or `REVIEW_REQUIRED` across all 15 exception codes (`DUPLICATE_CHARGE`, `INCORRECT_GPU_RATE`, `MISSING_USAGE`, `RESERVED_CAPACITY_ERROR`, `OVERAGE_ERROR`, `SLA_CREDIT_MISSING`, `SLA_CREDIT_INCORRECT`, `PREPAYMENT_MISMATCH`, `EXPIRED_CONTRACT`, `BILLING_PERIOD_MISMATCH`, `CURRENCY_MISMATCH`, `TAX_MISMATCH`, `USAGE_MISMATCH`, etc.).
- **Finance RBAC (`POST /api/usage-billing/exceptions/{id}/approve|reject`):** Restricted strictly to `finance` and `admin` roles (`403 Forbidden` for `viewer`/`operator`). Logs immutable `BillingApprovalAuditModel` entries (`user_id`, `user_email`, `user_role`, `decision`, `original_exception_json`, `comments`, `decided_at`).

---

## 3. Complete Agent 4 & Agent 5 REST API Reference

| Method | Endpoint | Auth / Role | Purpose |
|---|---|---|---|
| `POST` | `/api/auth/demo-finance` | Public | 1-click sign-in as seeded Finance Controller |
| `GET` | `/api/alert-triage/overview` | Authenticated | Agent 4 KPIs, alerts, incidents, tickets, correlations, runbooks, owners |
| `GET` | `/api/alert-triage/alerts` | Authenticated | Filterable normalized alerts (`cluster_id`, `rack_id`, `node_id`, `gpu_id`, `severity`, `source_agent`, time range) |
| `GET` | `/api/alert-triage/incidents` | Authenticated | Filterable correlated incidents |
| `GET` | `/api/alert-triage/incidents/{incident_id}` | Authenticated | Incident detail + supporting alerts + runbook + owner + evidence |
| `GET` | `/api/alert-triage/tickets` | Authenticated | Filterable internal repair tickets |
| `GET` | `/api/alert-triage/tickets/{ticket_id}` | Authenticated | Ticket detail + immutable history |
| `POST` | `/api/alert-triage/tickets/{ticket_id}/acknowledge` | `operator` / `admin` | Acknowledge open repair ticket & advance status |
| `POST` | `/api/alert-triage/incidents/{incident_id}/resolve` | `operator` / `admin` | Human-approved incident resolution & ticket closure |
| `GET` | `/api/alert-triage/metrics` | Authenticated | Noise reduction, MTTA, MTTR, category/severity distributions |
| `GET` | `/api/alert-triage/audit` | Authenticated | Agent 4 autonomous decisions + ticket audit log |
| `GET` | `/api/usage-billing/overview` | Authenticated | Agent 5 KPIs, draft invoices, exceptions, runs, approval audits |
| `GET` | `/api/usage-billing/customers` | Authenticated | Customer master list |
| `GET` | `/api/usage-billing/contracts` | Authenticated | Filterable customer contracts |
| `GET` | `/api/usage-billing/usage` | Authenticated | Filterable GPU usage metering records |
| `GET` | `/api/usage-billing/invoices` | Authenticated | Draft invoices queue |
| `GET` | `/api/usage-billing/invoices/{invoice_id}` | Authenticated | Side-by-side draft vs expected line-item comparison + provenance |
| `POST` | `/api/usage-billing/invoices/{invoice_id}/validate` | `operator` / `admin` / `finance` | Trigger deterministic Decimal re-validation & persist exceptions |
| `GET` | `/api/usage-billing/exceptions` | Authenticated | Filterable billing exceptions |
| `GET` | `/api/usage-billing/exceptions/{exception_id}` | Authenticated | Exception detail + Finance approval history |
| `GET` | `/api/usage-billing/prepayments` | Authenticated | Prepayment ledger + mathematical balance chain reconciliation |
| `GET` | `/api/usage-billing/sla-credits` | Authenticated | Incident-linked SLA credits + rejected alert-only rows |
| `GET` | `/api/usage-billing/reconciliation-history` | Authenticated | Scheduled/event-triggered reconciliation runs |
| `GET` | `/api/usage-billing/reports` | Authenticated | Leakage/overbilling totals by category + approval audit |
| `POST` | `/api/usage-billing/exceptions/{exception_id}/approve` | `finance` / `admin` | Explicit Finance approval of recommended adjustment |
| `POST` | `/api/usage-billing/exceptions/{exception_id}/reject` | `finance` / `admin` | Explicit Finance rejection with reason |

---

## 4. End-to-End Walkthroughs & UI Guide

### Scenario A — Agent 4 Cooling Cascade Triage (`/agents/alert-triage`)
1. Cooling telemetry detects `CDU_COOLANT_FLOW_DROP` (`1.3 L/min < 1.9`) on `cdu-01` / `rack-01`, followed within 90s by `GPU_THERMAL_TLIMIT_BREACH`, `GPU_HW_THERMAL_THROTTLE`, a secondary GPU `XID_CRITICAL_ERROR`, and repeated telemetry chatter.
2. Agent 4 deduplicates the repeat bounce, correlates the cooling/GPU burst via shared `cdu_id` + `rack_id` into **one** `P1` incident, assigns `Liquid Cooling & Facilities` via `coreweave_resource_ownership.csv`, attaches the matching thermal cascade runbook, and opens one internal repair ticket.
3. In **Simple Mode**, `/agents/alert-triage` explains the cooling cascade in plain English and shows `"4 raw alerts → 1 incident"`. In **Architect Mode**, raw `event_id`s, thresholds, and confidence scores are exposed. An Operator clicks **Acknowledge**, investigates, and clicks **Approve & Resolve Incident**.

### Scenario B — Agent 5 Invoice Validation & Finance Governance (`/agents/usage-billing`)
1. A customer receives draft invoice `INV-00002` containing duplicated compute charges (`+$22.20 USD`).
2. Agent 5 loads the customer contract, active period rate card, deduplicated `GPUUsageRecordModel` rows, `SLACreditRecordModel` credits, and `PrepaymentTransactionModel` drawdowns, recalculating expected charges in `Decimal` (`8%` tax).
3. On `/agents/usage-billing`, clicking `INV-00002` displays side-by-side **Draft vs Expected** line items highlighting the exact `GPU_USAGE` variance.
4. Attempting approval as `operator` is blocked (`403` / `Finance Role Required`). Signing in via **Try Demo Finance Controller** allows clicking **Approve** on the **Financial Exceptions & Finance Approval** tab, creating a permanent `BillingApprovalAuditModel` record while leaving the original draft invoice immutable.
