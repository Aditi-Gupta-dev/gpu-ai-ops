# Agent 4 & Agent 5 Data Dictionary and Entity-Relationship Diagram

> **Note:** All customer, contract, invoice, personnel, and incident datasets generated for Agents 4 & 5 are synthetic test data designed for software architecture and financial governance validation. None represent actual proprietary CoreWeave commercial records.

## Entity-Relationship Diagram (All 15 Datasets Connected to Existing 6 Infrastructure Datasets)

```mermaid
erDiagram
    TOPOLOGY_FIRMWARE_BASELINES ||--o{ ACTIVE_JOB_SCHEDULES : hosts
    TOPOLOGY_FIRMWARE_BASELINES ||--o{ ALERT_EVENTS : emits
    TOPOLOGY_FIRMWARE_BASELINES ||--o{ RESOURCE_OWNERSHIP : owned_by
    TOPOLOGY_FIRMWARE_BASELINES ||--o{ MAINTENANCE_WINDOWS : scheduled_on
    TOPOLOGY_FIRMWARE_BASELINES ||--o{ GPU_USAGE_METERING : metered_on

    ACTIVE_JOB_SCHEDULES ||--o{ ALERT_EVENTS : impacted_by
    ACTIVE_JOB_SCHEDULES ||--o{ GPU_USAGE_METERING : consumes
    ACTIVE_JOB_SCHEDULES ||--o{ SLA_CREDIT_RECORDS : affected_job

    INCIDENT_HISTORY ||--|{ ALERT_EVENTS : correlates
    INCIDENT_HISTORY ||--|{ REPAIR_TICKET_HISTORY : tracks
    INCIDENT_HISTORY ||--o{ SLA_CREDIT_RECORDS : qualifies_for
    RUNBOOKS ||--o{ REPAIR_TICKET_HISTORY : guides

    CUSTOMER_MASTER ||--|{ CUSTOMER_CONTRACTS : signs
    CUSTOMER_CONTRACTS ||--|{ CONTRACT_RATE_CARDS : prices
    CUSTOMER_CONTRACTS ||--o{ GPU_USAGE_METERING : governs
    CUSTOMER_CONTRACTS ||--o{ PREPAYMENT_LEDGER : funds
    CUSTOMER_CONTRACTS ||--|{ DRAFT_INVOICES : bills

    DRAFT_INVOICES ||--|{ INVOICE_LINE_ITEMS : itemizes
    DRAFT_INVOICES ||--o{ SLA_CREDIT_RECORDS : credits
    DRAFT_INVOICES ||--o{ PREPAYMENT_LEDGER : settles
    DRAFT_INVOICES ||--|| BILLING_VALIDATION_GROUND_TRUTH : evaluated_against
```

## Dataset Inventory (See `coreweave_agent4_agent5_data_dictionary.csv`)

### Agent 4 — Alert Triage Datasets
1. `coreweave_alert_events.csv` (13,500 rows) — Multi-agent & infra alerts anchored to Watchdog, Guardian, Launchpad, and storage/network events.
2. `coreweave_incident_history.csv` (1,600 rows) — Correlated incidents and independent simultaneous hardware faults.
3. `coreweave_runbooks.csv` (64 rows) — Practical diagnostic & remediation playbooks with human-approval gates.
4. `coreweave_resource_ownership.csv` (109 rows) — Synthetic team, escalation contact, and shift ownership mapped to clusters, racks, and nodes.
5. `coreweave_maintenance_windows.csv` (600 rows) — Planned windows aligned with active job schedules.
6. `coreweave_repair_ticket_history.csv` (1,600 rows) — Ticket lifecycle, acknowledgement, resolution, escalation, and SLA breach history.

### Agent 5 — Usage Billing Validation Datasets
1. `coreweave_customer_master.csv` (120 rows) — Fictional tenants across Enterprise, AI Research, Startup, and HPC.
2. `coreweave_customer_contracts.csv` (150 rows) — Contracts spanning Reserved, On-Demand, Committed, and Hybrid pricing models.
3. `coreweave_contract_rate_cards.csv` (200 rows) — Effective-dated hourly, reserved, and overage rates in Decimal precision.
4. `coreweave_gpu_usage_metering.csv` (18,000 rows) — Usage records separating allocated, actual, and billable GPU hours across 13 scenarios.
5. `coreweave_sla_credit_records.csv` (600 rows) — Qualifying downtime SLA credits and explicitly rejected alert-only events.
6. `coreweave_prepayment_ledger.csv` (1,163 rows) — Mathematically chained deposit, drawdown, and adjustment ledger entries.
7. `coreweave_draft_invoices.csv` (1,200 rows) — Clean and intentionally flawed draft invoices.
8. `coreweave_invoice_line_items.csv` (7,200 rows) — Line-level charges reconciling identically to each draft invoice total.
9. `coreweave_billing_validation_ground_truth.csv` (1,200 rows) — Reference validation benchmark for Agent 5 evaluation.
