"""Shared immutable audit log writer for closed-loop triage, RBAC tickets, HITL, and self-learning ML."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from backend.core.models_triage_billing import TriageAuditLogModel


def write_triage_audit_log(
    db: Session,
    *,
    event_type: str,
    actor_type: str,
    actor_id: str,
    actor_role: str = "",
    cluster_id: str = "",
    rack_id: str = "",
    node_id: str = "",
    alert_id: str = "",
    incident_id: str = "",
    ticket_id: str = "",
    previous_state: str = "",
    new_state: str = "",
    resolution_mode: str = "",
    resolution_strategy: str = "",
    assigned_rbac_role: str = "",
    summary: str = "",
    details: dict[str, Any] | None = None,
    timestamp_utc: str | None = None,
) -> TriageAuditLogModel:
    """Append an immutable audit log record to triage_audit_logs."""
    ts = timestamp_utc or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    entry = TriageAuditLogModel(
        audit_id=f"AUD-{uuid.uuid4().hex[:10].upper()}",
        cluster_id=cluster_id or "",
        rack_id=rack_id or "",
        node_id=node_id or "",
        alert_id=alert_id or "",
        incident_id=incident_id or "",
        ticket_id=ticket_id or "",
        event_type=event_type,
        actor_type=actor_type,
        actor_id=actor_id,
        actor_role=actor_role,
        previous_state=previous_state,
        new_state=new_state,
        resolution_mode=resolution_mode,
        resolution_strategy=resolution_strategy,
        assigned_rbac_role=assigned_rbac_role,
        summary=summary,
        details_json=json.dumps(details or {}, default=str),
        timestamp_utc=ts,
    )
    db.add(entry)
    return entry
