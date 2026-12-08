# Five-Agent GPU Data Center AI Operations Platform — Architecture & Diagrams

## 1. Five-Agent System Architecture (Single Compiled LangGraph Supervisor)

All 5 agents run inside one unified `LangGraph` `StateGraph` (`backend/orchestrator/graph.py`), backed by a single SQLite database (`backend/data/coreweave_ops.db`) and driven asynchronously by `AutonomousOpsEngine` (`backend/orchestrator/engine.py`).

```mermaid
flowchart TD
    Clock["Autonomous Engine Loop (Simulated 6h Ticks + Live WS/SSE Push)"] --> Ingest["ingest_tick_node (Telemetry + Jobs + Alert Slices)"]
    Ingest --> A1["Agent 1: Health Watchdog (LightGBM+XGBoost 72h + Hard Guardrails)"]
    A1 --> A2["Agent 2: Cooling & Power Guardian (Rack Baselines + Sensor Fault Isolation, Read-Only)"]
    A2 --> A3["Agent 3: Cluster Launchpad (NCCL/IB/SDC Gates + Persistent SQLite Quarantine)"]
    A3 --> Corr["Supervisor Correlator (Cross-Agent Double-Trouble + Fleet Health 0-100)"]
    Corr --> A4["Agent 4: Alert Triage Agent (Normalize -> Dedup -> Topology Correlate -> Incident -> Ticket)"]
    A4 --> A5["Agent 5: Usage Billing Validator (Event-Driven Decimal Reconciliation: Initial / Period / Incident SLA)"]
    A5 --> DB[("Single SQLite DB: coreweave_ops.db (25 Tables + Numeric Decimal)")]
    DB --> API["FastAPI REST + RBAC + WebSockets (:8000)"]
    API --> UI["React + TypeScript + Tailwind UI (:5173) Simple Mode / Architect Mode"]
    UI -.->|"Optional Plain-English Polish & Copilot (Never Financial Math)"| LLM["Groq (Default) / Corporate OpenAI + Deterministic Fallback"]
```

## 2. Five-Agent Interaction Sequence Diagram

```mermaid
sequenceDiagram
    participant Engine as AutonomousOpsEngine
    participant A13 as Agents 1-3 (Watchdog/Guardian/Launchpad)
    participant A4 as Agent 4 (Alert Triage)
    participant A5 as Agent 5 (Usage Billing)
    participant DB as SQLite DB
    participant Human as Operator / Finance UI

    Engine->>A13: Score 50 GPUs, 25 Racks, 50 Launch Tests
    A13-->>A4: Emit hardware, thermal, sensor-fault, quarantine alerts
    A4->>A4: Deduplicate (300s, preserve escalations) & Correlate (CDU/Rack/Node)
    A4->>DB: Persist Incidents, AlertCorrelations, Internal RepairTickets
    alt Cold Start OR Period Boundary OR New P1/P2 Incident
        A4-->>A5: Incident SLA impact signal
        A5->>DB: Read Contracts, RateCards, Usage, Prepayments, SLA Credits
        A5->>A5: Deterministic Decimal Calculation (Draft vs Expected)
        A5->>DB: Persist BillingExceptions (Read-Only on Original Invoices)
    end
    DB-->>Human: Live WebSocket push (Tick + Health + Incidents + Billing KPIs)
    Human->>A4: Operator/Admin Acknowledges Ticket & Human-Approves Incident Resolve
    Human->>A5: Finance/Admin Approves/Rejects Exception -> Immutable ApprovalAudit
```

## 3. Complete Platform Database Entity-Relationship Diagram (All 25 SQLite Tables)

```mermaid
erDiagram
    USERS ||--o{ BILLING_APPROVAL_AUDIT : signs_decision
    QUARANTINES {
        string node_id PK
        string status
        int failure_streak
    }
    INCIDENTS ||--|{ ALERT_EVENTS : groups
    INCIDENTS ||--|| ALERT_CORRELATIONS : summarized_by
    INCIDENTS ||--o{ INCIDENT_EVIDENCE : backed_by
    INCIDENTS ||--|{ REPAIR_TICKETS : opens
    REPAIR_TICKETS ||--o{ TICKET_HISTORY : audits
    RUNBOOKS ||--o{ INCIDENTS : guides
    RESOURCE_OWNERSHIP ||--o{ INCIDENTS : owns
    CUSTOMERS ||--|{ CUSTOMER_CONTRACTS : holds
    CUSTOMER_CONTRACTS ||--|{ CONTRACT_RATE_CARDS : defines
    CUSTOMER_CONTRACTS ||--o{ GPU_USAGE_RECORDS : meters
    CUSTOMER_CONTRACTS ||--o{ PREPAYMENT_TRANSACTIONS : tracks
    CUSTOMER_CONTRACTS ||--|{ DRAFT_INVOICES : generates
    DRAFT_INVOICES ||--|{ INVOICE_LINE_ITEMS : contains
    DRAFT_INVOICES ||--o{ BILLING_EXCEPTIONS : flags
    INCIDENTS ||--o{ SLA_CREDIT_RECORDS : qualifies
    DRAFT_INVOICES ||--o{ SLA_CREDIT_RECORDS : applies_to
    BILLING_EXCEPTIONS ||--o{ BILLING_APPROVAL_AUDIT : audited_by
```
