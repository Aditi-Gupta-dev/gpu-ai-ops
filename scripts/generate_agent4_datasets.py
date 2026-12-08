"""Deterministic synthetic dataset generator for Agent 4 (Alert Triage Agent).

Generates 6 CSV datasets anchored strictly to the existing 6 CoreWeave infrastructure CSVs:
  1. coreweave_runbooks.csv
  2. coreweave_resource_ownership.csv
  3. coreweave_maintenance_windows.csv
  4. coreweave_incident_history.csv
  5. coreweave_alert_events.csv
  6. coreweave_repair_ticket_history.csv

Never modifies any of the original 6 CSV files. Uses a fixed configurable random seed.
"""

from __future__ import annotations

import argparse
import os
import random
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

WORKSPACE_ROOT = Path(__file__).resolve().parents[1]


@dataclass
class Agent4DatasetConfig:
    seed: int = int(os.getenv("CW_DATASET_SEED", "20261205"))
    target_alerts: int = int(os.getenv("CW_AGENT4_ALERT_COUNT", "13500"))
    target_incidents: int = int(os.getenv("CW_AGENT4_INCIDENT_COUNT", "1600"))
    target_maintenance_windows: int = int(os.getenv("CW_AGENT4_MAINT_COUNT", "600"))
    output_dir: Path = WORKSPACE_ROOT


TEAMS = [
    ("GPU Hardware Reliability", "gpu-hw-sre@coreweave-sim.local"),
    ("Liquid Cooling & Facilities", "facilities-cdu@coreweave-sim.local"),
    ("InfiniBand Fabric Engineering", "fabric-ndr@coreweave-sim.local"),
    ("Cluster Bring-Up & Firmware", "launchpad-fw@coreweave-sim.local"),
    ("Storage & NVMe Platform", "storage-ops@coreweave-sim.local"),
    ("Telemetry & Observability", "observability-sre@coreweave-sim.local"),
]

SYNTHETIC_ENGINEERS = [
    "Elena Rostova",
    "Marcus Vance",
    "Priya Nair",
    "Devon Brooks",
    "Kenji Takahashi",
    "Sofia Morales",
    "Liam O'Connor",
    "Ananya Sharma",
    "Tariq Al-Mansoor",
    "Hannah Lindqvist",
    "Mateo Cruz",
    "Nadia Kowalski",
]

SHIFTS = ["US-East-Day (06-14 UTC)", "EMEA-Day (14-22 UTC)", "APAC-Night (22-06 UTC)"]

FAULT_CATALOG = [
    ("GPU_HARDWARE", "XID_CRITICAL_ERROR", "dcgm-exporter", "Agent 1: Health Watchdog", "xid_error_code", 79.0),
    ("GPU_HARDWARE", "HBM_ROW_REMAP_EXHAUSTION", "nvidia-smi", "Agent 1: Health Watchdog", "hbm_remapped_rows", 490.0),
    ("PCIE_FABRIC", "PCIE_REPLAY_STORM", "dcgm-exporter", "Agent 1: Health Watchdog", "pcie_replay_per_min", 8.0),
    ("NVLINK_INTERCONNECT", "NVLINK_CRC_BURST", "nvlink-telemetry", "Agent 1: Health Watchdog", "nvlink_crc_flit_errors", 100.0),
    ("INFINIBAND_NETWORK", "IB_LINK_DOWN_OR_DEGRADED", "ibdiagnet", "Agent 1: Health Watchdog", "ib_port_rate_gbps", 400.0),
    ("THERMAL_COOLING", "GPU_THERMAL_TLIMIT_BREACH", "dcgm-thermal", "Agent 2: Cooling & Power Guardian", "thermal_margin_tlimit_c", 0.0),
    ("THERMAL_COOLING", "CDU_COOLANT_FLOW_DROP", "bms-cdu-plc", "Agent 2: Cooling & Power Guardian", "cdu_flow_rate_lpm", 1.9),
    ("POWER_INFRA", "RACK_PDU_POWER_CAP_EXCEEDED", "pdu-snmp", "Agent 2: Cooling & Power Guardian", "rack_power_draw_kw", 42.0),
    ("THERMAL_COOLING", "GPU_HW_THERMAL_THROTTLE", "dcgm-clock", "Agent 2: Cooling & Power Guardian", "hbm_memory_temp_c", 95.0),
    ("FIRMWARE_LIFECYCLE", "FIRMWARE_BASELINE_MISMATCH", "firmware-zap", "Agent 3: Cluster Launchpad", "firmware_drift_count", 0.0),
    ("QUALIFICATION_GATE", "NCCL_OR_DCGM_GATE_FAIL", "cluster-launchpad", "Agent 3: Cluster Launchpad", "nccl_efficiency_pct", 92.0),
    ("SENSOR_TELEMETRY", "CDU_OR_INLET_SENSOR_MALFUNCTION", "bms-sensor-bus", "Agent 2: Cooling & Power Guardian", "sensor_plausibility_flag", 0.0),
    ("STORAGE_NETWORK", "NVME_RDMA_LATENCY_SPIKE", "lustre-nvme-mon", "Agent 4: Infra Telemetry", "nvme_p99_latency_ms", 12.0),
    ("STORAGE_NETWORK", "PFC_ECN_CONGESTION_STORM", "roce-ib-mon", "Agent 4: Infra Telemetry", "fabric_congestion_pct", 5.0),
]


def _fmt_ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _parse_ts(val: str) -> datetime:
    return datetime.strptime(val, "%Y-%m-%d %H:%M:%S")


def generate_runbooks() -> pd.DataFrame:
    """Create practical runbooks spanning GPU, thermal, power, network, firmware, storage, sensor."""
    rows: list[dict[str, Any]] = []
    idx = 1
    severities = ["P1", "P2", "P3", "P4"]
    step_templates = {
        "GPU_HARDWARE": (
            "1) Run `dcgmi diag -r 4`; 2) Inspect `dmesg` for NVIDIA Xid & PCIe AER; 3) Query HBM3 retired page count.",
            "Cordon node at next job checkpoint, drain workload, execute GPU reset or schedule RMA replacement.",
            0,
        ),
        "PCIE_FABRIC": (
            "1) Check `lspci -vvv` LinkSta width/speed; 2) Inspect PCIe replay counters over 15m; 3) Verify riser seating.",
            "Drain active workload cleanly, reseat GPU baseboard/PCIe retimer or replace riser.",
            2,
        ),
        "NVLINK_INTERCONNECT": (
            "1) Run `nvidia-smi nvlink -e`; 2) Compare CRC flit rates across NVSwitch ports; 3) Run NCCL p2p check.",
            "Isolate NVLink bridge pair, run NVSwitch reset in maintenance window or swap NVSwitch tray.",
            0,
        ),
        "INFINIBAND_NETWORK": (
            "1) Execute `ibdiagnet` & check NDR port rate; 2) Inspect optical transceiver Rx/Tx power; 3) Check leaf switch logs.",
            "Quarantine affected rail group, clean/reseat OSFP InfiniBand optic or swap DAC/AOC cable.",
            2,
        ),
        "THERMAL_COOLING": (
            "1) Verify CDU primary/secondary supply temps & flow (L/min); 2) Correlate rack ΔT and GPU TLIMIT; 3) Check quick-disconnects for drips.",
            "Notify facilities on-call (read-only alert); throttle non-platinum jobs or evacuate rack if TLIMIT <= -2C.",
            1,
        ),
        "POWER_INFRA": (
            "1) Read rack PDU phase currents (A/B feeds); 2) Verify breaker & UPS transfer telemetry; 3) Compare rack draw vs cap.",
            "Enforce dynamic GPU TDP power cap via job scheduler and rebalance high-wattage workloads.",
            1,
        ),
        "FIRMWARE_LIFECYCLE": (
            "1) Compare VBIOS/BMC/OFED against cluster gold baseline; 2) Inspect firmware-zap logs; 3) Confirm Redfish health.",
            "Hold node in Launchpad triage and re-flash certified firmware bundle during maintenance window.",
            3,
        ),
        "QUALIFICATION_GATE": (
            "1) Review Day-1 bring-up failures (DCGM L4, NCCL BusBW, Burn-In SDC); 2) Check Agents 1 & 2 verdicts.",
            "Hold node promotion; if 3rd consecutive failure, move to permanent quarantine & vendor RMA.",
            3,
        ),
        "SENSOR_TELEMETRY": (
            "1) Cross-check zero/negative sensor reading against live HBM & core temps; 2) Poll Redfish BMS bus for CRC.",
            "Suppress false thermal emergency; dispatch facilities tech to recalibrate/replace sensor probe (zero workload disruption).",
            5,
        ),
        "STORAGE_NETWORK": (
            "1) Measure NVMe-oF p99 tail latency and packet drops; 2) Check RDMA RoCE/IB congestion counters.",
            "Re-route checkpoint traffic to backup storage target and inspect NIC firmware/queue depth.",
            4,
        ),
    }

    for fault_cat, alert_type, _, _, _, _ in FAULT_CATALOG:
        diag, action, team_idx = step_templates[fault_cat]
        team_name, _ = TEAMS[team_idx]
        for sev in severities:
            rows.append(
                {
                    "runbook_id": f"RB-{idx:03d}",
                    "fault_category": fault_cat,
                    "alert_type": alert_type,
                    "severity": sev,
                    "diagnostic_steps": diag,
                    "recommended_action": action,
                    "escalation_team": team_name,
                    "escalation_condition": (
                        "Unacknowledged > 15m or >= 2 nodes affected"
                        if sev == "P1"
                        else "Unacknowledged > 45m or recurring >= 2x in 24h"
                        if sev == "P2"
                        else "SLA > 4h or escalates to P1/P2"
                    ),
                    "requires_human_approval": "YES" if sev in ("P1", "P2") or fault_cat in ("THERMAL_COOLING", "POWER_INFRA", "GPU_HARDWARE") else "NO",
                }
            )
            idx += 1

    # Add cross-domain compound correlation runbooks
    compound_specs = [
        ("THERMAL_COOLING", "COMPOUND_CDU_THERMAL_THROTTLE_CASCADE", "P1", "Liquid Cooling & Facilities", "YES"),
        ("THERMAL_COOLING", "COMPOUND_CDU_THERMAL_THROTTLE_CASCADE", "P2", "Liquid Cooling & Facilities", "YES"),
        ("GPU_HARDWARE", "COMPOUND_PCIE_XID79_DROP", "P1", "GPU Hardware Reliability", "YES"),
        ("GPU_HARDWARE", "COMPOUND_HBM_ECC_LEMON_RMA", "P1", "GPU Hardware Reliability", "YES"),
        ("INFINIBAND_NETWORK", "COMPOUND_NVLINK_IB_FABRIC_DEGRADE", "P1", "InfiniBand Fabric Engineering", "YES"),
        ("STORAGE_NETWORK", "STORAGE_CHECKPOINT_BOTTLENECK", "P2", "Storage & NVMe Platform", "NO"),
        ("STORAGE_NETWORK", "STORAGE_CHECKPOINT_BOTTLENECK", "P3", "Storage & NVMe Platform", "NO"),
        ("POWER_INFRA", "CHILLER_PLANT_N_PLUS_ZERO_WARN", "P1", "Liquid Cooling & Facilities", "YES"),
    ]
    for fault_cat, alert_type, sev, team_name, approval in compound_specs:
        diag, action, _ = step_templates[fault_cat]
        rows.append(
            {
                "runbook_id": f"RB-{idx:03d}",
                "fault_category": fault_cat,
                "alert_type": alert_type,
                "severity": sev,
                "diagnostic_steps": diag,
                "recommended_action": action,
                "escalation_team": team_name,
                "escalation_condition": "Immediate page to shift lead on P1/P2 correlation.",
                "requires_human_approval": approval,
            }
        )
        idx += 1

    return pd.DataFrame(rows)


def generate_ownership(topo_df: pd.DataFrame, rng: random.Random) -> pd.DataFrame:
    """Create 110+ resource ownership mappings for clusters, racks, CDUs, and nodes."""
    rows: list[dict[str, Any]] = []
    oid = 1

    # Primary node owners (50 rows — one primary owner per physical GPU server)
    for _, t in topo_df.iterrows():
        team_name, contact = TEAMS[(oid - 1) % 4]  # Rotate primary infra teams
        eng = SYNTHETIC_ENGINEERS[(oid - 1) % len(SYNTHETIC_ENGINEERS)]
        rows.append(
            {
                "owner_id": f"OWN-{oid:03d}",
                "team_name": team_name,
                "cluster_id": t["cluster_id"],
                "rack_id": t["rack_id"],
                "node_id": t["node_id"],
                "region": t["region"],
                "responsibility_type": "Primary_Compute_Ops",
                "escalation_contact": f"{eng} <{contact}>",
                "shift_information": SHIFTS[(oid - 1) % len(SHIFTS)],
            }
        )
        oid += 1

    # Rack facilities & cooling ownership (25 rows)
    rack_groups = topo_df.groupby("rack_id", sort=True)
    for rack_id, grp in rack_groups:
        first = grp.iloc[0]
        eng = SYNTHETIC_ENGINEERS[(oid + 3) % len(SYNTHETIC_ENGINEERS)]
        rows.append(
            {
                "owner_id": f"OWN-{oid:03d}",
                "team_name": "Liquid Cooling & Facilities",
                "cluster_id": first["cluster_id"],
                "rack_id": rack_id,
                "node_id": first["node_id"],
                "region": first["region"],
                "responsibility_type": "Facilities_Thermal_Power",
                "escalation_contact": f"{eng} <facilities-cdu@coreweave-sim.local>",
                "shift_information": SHIFTS[oid % len(SHIFTS)],
            }
        )
        oid += 1

    # Cluster-level fabric / storage / observability backup owners (35 rows)
    clusters = sorted(topo_df["cluster_id"].unique().tolist())
    extra_roles = [
        ("InfiniBand Fabric Engineering", "fabric-ndr@coreweave-sim.local", "Fabric_NDR_Escalation"),
        ("Storage & NVMe Platform", "storage-ops@coreweave-sim.local", "Storage_RDMA_Escalation"),
        ("Cluster Bring-Up & Firmware", "launchpad-fw@coreweave-sim.local", "BringUp_Launchpad_Lead"),
    ]
    for c_idx, cls_id in enumerate(clusters):
        sub = topo_df[topo_df["cluster_id"] == cls_id]
        first = sub.iloc[0]
        for team_name, email, resp in extra_roles:
            eng = SYNTHETIC_ENGINEERS[(oid + c_idx) % len(SYNTHETIC_ENGINEERS)]
            rows.append(
                {
                    "owner_id": f"OWN-{oid:03d}",
                    "team_name": team_name,
                    "cluster_id": cls_id,
                    "rack_id": first["rack_id"],
                    "node_id": first["node_id"],
                    "region": first["region"],
                    "responsibility_type": resp,
                    "escalation_contact": f"{eng} <{email}>",
                    "shift_information": SHIFTS[(oid + rng.randint(0, 2)) % len(SHIFTS)],
                }
            )
            oid += 1

    # Add 5 region-wide Tier-2 SRE escalation owners -> total 115 rows
    for r_idx, reg in enumerate(sorted(topo_df["region"].unique().tolist())):
        sub = topo_df[topo_df["region"] == reg]
        first = sub.iloc[0]
        rows.append(
            {
                "owner_id": f"OWN-{oid:03d}",
                "team_name": "Telemetry & Observability",
                "cluster_id": first["cluster_id"],
                "rack_id": first["rack_id"],
                "node_id": first["node_id"],
                "region": reg,
                "responsibility_type": "Regional_Incident_Commander",
                "escalation_contact": f"{SYNTHETIC_ENGINEERS[r_idx]} <observability-sre@coreweave-sim.local>",
                "shift_information": "24x7 Follow-the-Sun",
            }
        )
        oid += 1

    return pd.DataFrame(rows)


def generate_maintenance_windows(
    topo_df: pd.DataFrame,
    jobs_df: pd.DataFrame,
    count: int,
    rng: random.Random,
) -> pd.DataFrame:
    """Create maintenance windows consistent with active_job_schedules.csv."""
    jobs_by_node: dict[str, list[dict[str, Any]]] = {}
    for row in jobs_df.to_dict(orient="records"):
        jobs_by_node.setdefault(row["node_id"], []).append(row)

    base_start = datetime(2026, 10, 1, 0, 0, 0)
    maint_types = [
        "Firmware_Baseline_Upgrade",
        "Preventative_HBM_Swap",
        "CDU_Coolant_Filter_Flush",
        "InfiniBand_Optic_Cleaning",
        "PDU_Load_Rebalance",
        "DCGM_BurnIn_Qualification",
    ]
    rows: list[dict[str, Any]] = []
    topo_records = topo_df.to_dict(orient="records")

    for i in range(1, count + 1):
        t = topo_records[(i - 1) % len(topo_records)]
        node_id = t["node_id"]
        node_jobs = jobs_by_node.get(node_id, [])

        # Pick either post-job safe gap or scheduled checkpoint slot
        if node_jobs and i % 3 != 0:
            job = node_jobs[(i // len(topo_records)) % len(node_jobs)]
            j_end = _parse_ts(job["end_time_utc"])
            start_dt = j_end + timedelta(minutes=rng.choice([15, 30, 60]))
            affected = job["job_id"] if job["interruptible_flag"] == "YES" and rng.random() < 0.2 else "NONE_POST_JOB"
            if affected != "NONE_POST_JOB":
                j_start = _parse_ts(job["start_time_utc"])
                start_dt = j_start + timedelta(minutes=int(job["checkpoint_interval_min"]))
        else:
            offset_hrs = rng.randint(2, 24 * 24)
            start_dt = base_start + timedelta(hours=offset_hrs)
            # Check overlap with active jobs on node
            active_hit = [
                j["job_id"]
                for j in node_jobs
                if _parse_ts(j["start_time_utc"]) <= start_dt <= _parse_ts(j["end_time_utc"])
            ]
            affected = ",".join(active_hit[:2]) if active_hit else "IDLE_NO_JOB"

        dur_min = rng.choice([60, 90, 120, 180])
        end_dt = start_dt + timedelta(minutes=dur_min)
        approved_status = rng.choices(["APPROVED", "COMPLETED", "SCHEDULED", "CANCELLED"], weights=[45, 35, 15, 5])[0]
        team_idx = i % len(TEAMS)
        rows.append(
            {
                "maintenance_window_id": f"MW-{i:04d}",
                "cluster_id": t["cluster_id"],
                "rack_id": t["rack_id"],
                "node_id": node_id,
                "start_time": _fmt_ts(start_dt),
                "end_time": _fmt_ts(end_dt),
                "maintenance_type": maint_types[i % len(maint_types)],
                "approved_status": approved_status,
                "affected_job_ids": affected,
                "maintenance_owner": f"{SYNTHETIC_ENGINEERS[i % len(SYNTHETIC_ENGINEERS)]} ({TEAMS[team_idx][0]})",
            }
        )

    return pd.DataFrame(rows)


def generate_alerts_incidents_tickets(
    *,
    topo_df: pd.DataFrame,
    nf_df: pd.DataFrame,
    pt_df: pd.DataFrame,
    to_df: pd.DataFrame,
    jobs_df: pd.DataFrame,
    runbooks_df: pd.DataFrame,
    ownership_df: pd.DataFrame,
    cfg: Agent4DatasetConfig,
    rng: random.Random,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Generate correlated alert bursts, independent failures, incident history, and tickets."""
    topo_by_node = {r["node_id"]: r for r in topo_df.to_dict(orient="records")}
    nodes_by_rack: dict[str, list[dict[str, Any]]] = {}
    nodes_by_cdu: dict[str, list[dict[str, Any]]] = {}
    for t in topo_by_node.values():
        nodes_by_rack.setdefault(t["rack_id"], []).append(t)
        nodes_by_cdu.setdefault(t["cdu_id"], []).append(t)

    owner_by_node: dict[str, dict[str, Any]] = {
        r["node_id"]: r
        for r in ownership_df[ownership_df["responsibility_type"] == "Primary_Compute_Ops"].to_dict(orient="records")
    }
    fac_owner_by_rack: dict[str, dict[str, Any]] = {
        r["rack_id"]: r
        for r in ownership_df[ownership_df["responsibility_type"] == "Facilities_Thermal_Power"].to_dict(orient="records")
    }

    jobs_by_node: dict[str, list[dict[str, Any]]] = {}
    for j in jobs_df.to_dict(orient="records"):
        jobs_by_node.setdefault(j["node_id"], []).append(j)

    def _active_job_for_node(node_id: str, ts_dt: datetime) -> str:
        for j in jobs_by_node.get(node_id, []):
            if _parse_ts(j["start_time_utc"]) <= ts_dt <= _parse_ts(j["end_time_utc"]):
                return str(j["job_id"])
        return "IDLE_NO_JOB"

    alerts: list[dict[str, Any]] = []
    incidents: list[dict[str, Any]] = []
    tickets: list[dict[str, Any]] = []

    alert_seq = 1
    inc_seq = 1
    tkt_seq = 1
    corr_seq = 1

    # Track recurrence per node + root_cause_category
    recurrence_seen: set[tuple[str, str]] = set()

    def _next_alert_id() -> str:
        nonlocal alert_seq
        val = f"ALT-{alert_seq:06d}"
        alert_seq += 1
        return val

    def _add_incident_and_ticket(
        *,
        cluster_id: str,
        rack_id: str,
        node_id: str,
        rc_cat: str,
        rc_desc: str,
        first_dt: datetime,
        sev: str,
        gpu_cnt: int,
        node_cnt: int,
        job_cnt: int,
        cust_impact: str,
        downtime_min: int,
        res_status: str,
        res_action: str,
        team_name: str,
        owner_name: str,
    ) -> str:
        nonlocal inc_seq, tkt_seq
        inc_id = f"INC-{inc_seq:05d}"
        inc_seq += 1
        rec_key = (node_id, rc_cat)
        is_recur = "YES" if rec_key in recurrence_seen else "NO"
        recurrence_seen.add(rec_key)

        resolved_dt = first_dt + timedelta(minutes=downtime_min) if res_status in ("RESOLVED", "CLOSED") else None
        incidents.append(
            {
                "incident_id": inc_id,
                "cluster_id": cluster_id,
                "rack_id": rack_id,
                "node_id": node_id,
                "root_cause_category": rc_cat,
                "root_cause_description": rc_desc,
                "first_detected_at": _fmt_ts(first_dt),
                "resolved_at": _fmt_ts(resolved_dt) if resolved_dt else "",
                "incident_severity": sev,
                "affected_gpu_count": gpu_cnt,
                "affected_node_count": node_cnt,
                "affected_job_count": job_cnt,
                "customer_impact": cust_impact,
                "downtime_minutes": downtime_min,
                "resolution_status": res_status,
                "resolution_action": res_action,
                "assigned_team": team_name,
                "assigned_owner": owner_name,
                "recurrence_flag": is_recur,
            }
        )

        ack_lag = {"P1": rng.randint(2, 22), "P2": rng.randint(5, 45), "P3": rng.randint(15, 120), "P4": rng.randint(30, 240)}[sev]
        ack_dt = first_dt + timedelta(minutes=ack_lag) if res_status != "OPEN" or rng.random() < 0.7 else None
        sla_limit_ack = {"P1": 15, "P2": 30, "P3": 120, "P4": 360}[sev]
        sla_breach = "YES" if (ack_lag > sla_limit_ack and sev in ("P1", "P2")) or (downtime_min > 180 and sev == "P1") else "NO"
        esc_flag = "YES" if sla_breach == "YES" or (sev == "P1" and is_recur == "YES") else "NO"
        tkt_status = (
            "RESOLVED"
            if res_status in ("RESOLVED", "CLOSED")
            else "IN_PROGRESS"
            if ack_dt is not None
            else "OPEN"
        )
        tickets.append(
            {
                "ticket_id": f"TKT-{tkt_seq:05d}",
                "incident_id": inc_id,
                "ticket_created_at": _fmt_ts(first_dt + timedelta(minutes=1)),
                "assigned_team": team_name,
                "assigned_owner": owner_name,
                "severity": sev,
                "ticket_status": tkt_status,
                "acknowledgement_time": _fmt_ts(ack_dt) if ack_dt else "",
                "resolution_time": _fmt_ts(resolved_dt) if resolved_dt else "",
                "resolution_action": res_action if resolved_dt else "Pending remediation verification",
                "escalation_flag": esc_flag,
                "sla_breach_flag": sla_breach,
            }
        )
        tkt_seq += 1
        return inc_id

    # 1. Seed correlated incidents from real Agent 2 Cooling/Thermal FAIL rows (multi-alert CDU cascade bursts)
    pt_fails = pt_df[pt_df["power_thermal_verdict"] == "FAIL"].copy()
    for idx_row, r in pt_fails.iloc[::2].iterrows():
        if len(incidents) >= 420:
            break
        rack_id = str(r["rack_id"])
        node_id = str(r["node_id"])
        topo = topo_by_node.get(node_id)
        if not topo:
            continue
        ts_dt = _parse_ts(str(r["timestamp_utc"]))
        cdu_id = str(r["cdu_id"])
        fault_class = str(r["thermal_power_fault_class"])
        is_sensor = str(r["scenario_type"]) == "Sensor_Fault_False_Spike" or fault_class == "Sensor_Telemetry_Fault"
        job_id = str(r["active_job_id"])
        job_throttled = str(r["job_throttled_flag"]).upper() == "YES"

        sev = "P3" if is_sensor else ("P1" if float(r["thermal_margin_tlimit_c"]) <= -2.0 or job_throttled else "P2")
        rc_cat = "SENSOR_TELEMETRY" if is_sensor else ("POWER_INFRA" if "Power" in fault_class else "THERMAL_COOLING")
        owner_row = fac_owner_by_rack.get(rack_id, owner_by_node[node_id])
        owner_name = str(owner_row["escalation_contact"]).split(" <")[0]
        team_name = "Telemetry & Observability" if is_sensor else "Liquid Cooling & Facilities"

        res_status = "RESOLVED" if ts_dt < datetime(2026, 10, 23, 0, 0, 0) else rng.choice(["IN_PROGRESS", "OPEN", "RESOLVED"])
        downtime = rng.randint(15, 90) if not is_sensor else 0
        inc_id = _add_incident_and_ticket(
            cluster_id=str(r["cluster_id"]),
            rack_id=rack_id,
            node_id=node_id,
            rc_cat=rc_cat,
            rc_desc=f"{fault_class} detected on {rack_id} ({cdu_id}): flow={r['cdu_flow_rate_lpm']} L/min, HBM={r['hbm_memory_temp_c']}C",
            first_dt=ts_dt,
            sev=sev,
            gpu_cnt=1 if is_sensor else rng.randint(2, 8),
            node_cnt=1 if is_sensor else rng.randint(1, 2),
            job_cnt=1 if job_id != "IDLE_NO_JOB" else 0,
            cust_impact="NO_JOB_IMPACT_FALSE_ALARM" if is_sensor else ("JOB_THROTTLED" if job_throttled else "DEGRADED_HEADROOM"),
            downtime_min=downtime,
            res_status=res_status,
            res_action="Recalibrated BMS flow sensor without interrupting job" if is_sensor else str(r["recommended_facility_action"]),
            team_name=team_name,
            owner_name=owner_name,
        )
        cg_id = f"CG-{corr_seq:05d}"
        corr_seq += 1

        # Emit root CDU/power alert + cascaded GPU temp / throttle / duplicate chatter inside burst window
        if is_sensor:
            alerts.append(
                {
                    "alert_id": _next_alert_id(),
                    "event_id": f"EVT-PT-{r['record_id']}-01",
                    "timestamp": _fmt_ts(ts_dt),
                    "cluster_id": str(r["cluster_id"]),
                    "rack_id": rack_id,
                    "node_id": node_id,
                    "gpu_id": str(r["gpu_id"]),
                    "cdu_id": cdu_id,
                    "source_agent": "Agent 2: Cooling & Power Guardian",
                    "source_system": "bms-sensor-bus",
                    "alert_type": "CDU_OR_INLET_SENSOR_MALFUNCTION",
                    "alert_category": "SENSOR_TELEMETRY",
                    "metric_name": "cdu_flow_rate_lpm",
                    "observed_value": round(float(r["cdu_flow_rate_lpm"]), 2),
                    "threshold_value": 1.9,
                    "severity": "P3",
                    "alert_message": f"Plausibility check: CDU sensor={r['cdu_flow_rate_lpm']} L/min while GPU temp {r['gpu_core_temp_c']}C healthy",
                    "active_job_id": job_id,
                    "job_throttled_flag": "NO",
                    "event_status": "CORRELATED",
                    "correlation_group_id": cg_id,
                    "incident_id": inc_id,
                }
            )
            # 1 suppressed duplicate telemetry jitter
            alerts.append(
                {
                    "alert_id": _next_alert_id(),
                    "event_id": f"EVT-PT-{r['record_id']}-02",
                    "timestamp": _fmt_ts(ts_dt + timedelta(seconds=90)),
                    "cluster_id": str(r["cluster_id"]),
                    "rack_id": rack_id,
                    "node_id": node_id,
                    "gpu_id": str(r["gpu_id"]),
                    "cdu_id": cdu_id,
                    "source_agent": "Agent 2: Cooling & Power Guardian",
                    "source_system": "bms-sensor-bus",
                    "alert_type": "CDU_OR_INLET_SENSOR_MALFUNCTION",
                    "alert_category": "SENSOR_TELEMETRY",
                    "metric_name": "cdu_flow_rate_lpm",
                    "observed_value": round(float(r["cdu_flow_rate_lpm"]), 2),
                    "threshold_value": 1.9,
                    "severity": "P3",
                    "alert_message": f"Repeated zero-flow telemetry bounce on {cdu_id} suppressed",
                    "active_job_id": job_id,
                    "job_throttled_flag": "NO",
                    "event_status": "SUPPRESSED_DUPLICATE",
                    "correlation_group_id": cg_id,
                    "incident_id": inc_id,
                }
            )
        else:
            # Compound thermal/power cascade (CDU flow -> temp -> throttle -> secondary GPU alerts + duplicates)
            rack_nodes = nodes_by_rack.get(rack_id, [topo])
            cascade_specs = [
                (0, "Agent 2: Cooling & Power Guardian", "bms-cdu-plc", "CDU_COOLANT_FLOW_DROP", "THERMAL_COOLING", "cdu_flow_rate_lpm", round(float(r["cdu_flow_rate_lpm"]), 2), 1.9, sev, node_id, str(r["gpu_id"]), "CORRELATED"),
                (45, "Agent 2: Cooling & Power Guardian", "dcgm-thermal", "GPU_THERMAL_TLIMIT_BREACH", "THERMAL_COOLING", "hbm_memory_temp_c", round(float(r["hbm_memory_temp_c"]), 1), 95.0, sev, node_id, str(r["gpu_id"]), "CORRELATED"),
                (90, "Agent 2: Cooling & Power Guardian", "dcgm-clock", "GPU_HW_THERMAL_THROTTLE", "THERMAL_COOLING", "thermal_margin_tlimit_c", round(float(r["thermal_margin_tlimit_c"]), 1), 0.0, sev, rack_nodes[-1]["node_id"], f"{rack_nodes[-1]['node_id']}-gpu-1", "CORRELATED"),
                (130, "Agent 1: Health Watchdog", "dcgm-exporter", "XID_CRITICAL_ERROR", "GPU_HARDWARE", "gpu_temp_c", round(float(r["gpu_core_temp_c"]), 1), 85.0, "P2", node_id, f"{node_id}-gpu-2", "CORRELATED"),
                (165, "Agent 2: Cooling & Power Guardian", "dcgm-thermal", "GPU_THERMAL_TLIMIT_BREACH", "THERMAL_COOLING", "hbm_memory_temp_c", round(float(r["hbm_memory_temp_c"]), 1), 95.0, sev, node_id, str(r["gpu_id"]), "SUPPRESSED_DUPLICATE"),
            ]
            for sec, src_ag, src_sys, atype, acat, mname, obs, thr, asev, nid, gid, estat in cascade_specs:
                alerts.append(
                    {
                        "alert_id": _next_alert_id(),
                        "event_id": f"EVT-PT-{r['record_id']}-{sec:03d}",
                        "timestamp": _fmt_ts(ts_dt + timedelta(seconds=sec)),
                        "cluster_id": str(r["cluster_id"]),
                        "rack_id": rack_id,
                        "node_id": nid,
                        "gpu_id": gid,
                        "cdu_id": cdu_id,
                        "source_agent": src_ag,
                        "source_system": src_sys,
                        "alert_type": atype,
                        "alert_category": acat,
                        "metric_name": mname,
                        "observed_value": obs,
                        "threshold_value": thr,
                        "severity": asev,
                        "alert_message": f"{fault_class} cascade step ({mname}={obs} vs threshold {thr})",
                        "active_job_id": job_id,
                        "job_throttled_flag": "YES" if job_throttled else "NO",
                        "event_status": estat,
                        "correlation_group_id": cg_id,
                        "incident_id": inc_id,
                    }
                )

    # 2. Seed hardware & interconnect incidents from real Agent 1 FAIL / 72h ramp rows
    nf_fails = nf_df[nf_df["node_agent_verdict"] == "FAIL"].copy()
    for _, r in nf_fails.iterrows():
        if len(incidents) >= 1020:
            break
        node_id = str(r["node_id"])
        topo = topo_by_node[node_id]
        ts_dt = _parse_ts(str(r["timestamp_utc"]))
        xid = int(r["xid_error_code"])
        hbm = int(r["hbm_remapped_rows"])
        pcie = float(r["pcie_replay_per_min"])
        ib = int(r["ib_port_rate_gbps"])
        nv = int(r["nvlink_crc_flit_errors"])
        job_id = str(r["active_job_id"])

        if ib < 400:
            rc_cat, atype, mname, obs, thr, team_idx = ("INFINIBAND_NETWORK", "IB_LINK_DOWN_OR_DEGRADED", "ib_port_rate_gbps", float(ib), 400.0, 2)
        elif pcie > 8.0 and xid == 79:
            rc_cat, atype, mname, obs, thr, team_idx = ("PCIE_FABRIC", "PCIE_REPLAY_STORM", "pcie_replay_per_min", round(pcie, 2), 8.0, 0)
        elif nv > 100 or xid == 74:
            rc_cat, atype, mname, obs, thr, team_idx = ("NVLINK_INTERCONNECT", "NVLINK_CRC_BURST", "nvlink_crc_flit_errors", float(nv), 100.0, 0)
        elif hbm >= 490 or xid == 64:
            rc_cat, atype, mname, obs, thr, team_idx = ("GPU_HARDWARE", "HBM_ROW_REMAP_EXHAUSTION", "hbm_remapped_rows", float(hbm), 490.0, 0)
        else:
            rc_cat, atype, mname, obs, thr, team_idx = ("GPU_HARDWARE", "XID_CRITICAL_ERROR", "xid_error_code", float(xid or 48), 1.0, 0)

        sev = "P1" if (xid in (48, 64, 74, 79, 95) or job_id != "IDLE_NO_JOB") else "P2"
        owner_row = owner_by_node[node_id]
        owner_name = str(owner_row["escalation_contact"]).split(" <")[0]
        team_name = TEAMS[team_idx][0]
        res_status = "RESOLVED" if ts_dt < datetime(2026, 10, 24, 0, 0, 0) else rng.choice(["OPEN", "IN_PROGRESS", "RESOLVED"])
        downtime = rng.randint(25, 210) if res_status == "RESOLVED" else rng.randint(15, 60)

        inc_id = _add_incident_and_ticket(
            cluster_id=str(r["cluster_id"]),
            rack_id=topo["rack_id"],
            node_id=node_id,
            rc_cat=rc_cat,
            rc_desc=f"{r['failure_root_cause']} on {r['gpu_id']} (Xid={xid}, HBM={hbm}, PCIe={pcie:.1f}/m)",
            first_dt=ts_dt,
            sev=sev,
            gpu_cnt=rng.choice([1, 1, 2, 4]),
            node_cnt=1,
            job_cnt=1 if job_id != "IDLE_NO_JOB" else 0,
            cust_impact="JOB_INTERRUPTED" if job_id != "IDLE_NO_JOB" else "IDLE_NODE_CORDONED",
            downtime_min=downtime,
            res_status=res_status,
            res_action=str(r["recommended_nlcc_action"]),
            team_name=team_name,
            owner_name=owner_name,
        )
        cg_id = f"CG-{corr_seq:05d}"
        corr_seq += 1

        # Primary fault alert + correlated precursor/follow-on + duplicates
        burst_count = rng.randint(4, 9)
        for b in range(burst_count):
            sec = b * rng.randint(20, 75)
            is_dup = b >= burst_count - 2 and rng.random() < 0.75
            cur_sev = sev if b > 0 else ("P2" if sev == "P1" and burst_count >= 6 else sev)
            if b == 1 and rc_cat == "PCIE_FABRIC":
                cur_type, cur_m, cur_obs, cur_thr = "XID_CRITICAL_ERROR", "xid_error_code", 79.0, 1.0
            elif b == 1 and rc_cat == "GPU_HARDWARE" and hbm >= 400:
                cur_type, cur_m, cur_obs, cur_thr = "HBM_ROW_REMAP_EXHAUSTION", "hbm_remapped_rows", float(hbm), 490.0
            else:
                cur_type, cur_m, cur_obs, cur_thr = atype, mname, obs, thr
            alerts.append(
                {
                    "alert_id": _next_alert_id(),
                    "event_id": f"EVT-NF-{r['record_id']}-{b:02d}",
                    "timestamp": _fmt_ts(ts_dt + timedelta(seconds=sec)),
                    "cluster_id": str(r["cluster_id"]),
                    "rack_id": topo["rack_id"],
                    "node_id": node_id,
                    "gpu_id": str(r["gpu_id"]),
                    "cdu_id": topo["cdu_id"],
                    "source_agent": "Agent 1: Health Watchdog",
                    "source_system": "dcgm-exporter",
                    "alert_type": cur_type,
                    "alert_category": rc_cat,
                    "metric_name": cur_m,
                    "observed_value": round(float(cur_obs), 2),
                    "threshold_value": round(float(cur_thr), 2),
                    "severity": cur_sev,
                    "alert_message": (
                        f"Escalating fault {cur_type} on {r['gpu_id']}: {cur_m}={cur_obs}"
                        if not is_dup
                        else f"Duplicate heartbeat alert {cur_type} on {r['gpu_id']} suppressed"
                    ),
                    "active_job_id": job_id,
                    "job_throttled_flag": "NO",
                    "event_status": "SUPPRESSED_DUPLICATE" if is_dup else "CORRELATED",
                    "correlation_group_id": cg_id,
                    "incident_id": inc_id,
                }
            )

    # 3. Seed Launchpad / Firmware / Burn-in incidents from real Agent 3 FAIL rows
    to_fails = to_df[to_df["cluster_validation_verdict"] == "FAIL"].copy()
    for _, r in to_fails.iloc[::4].iterrows():
        if len(incidents) >= 1360:
            break
        node_id = str(r["node_id"])
        topo = topo_by_node[node_id]
        ts_dt = _parse_ts(str(r["timestamp_utc"]))
        reason = str(r["failure_reason"])
        fw_fail = str(r["firmware_version_match"]) != "YES" or str(r["firmware_zap_status"]) != "PASS"
        ib_fail = float(r["ib_fabric_healthy_pct"]) < 100.0
        if fw_fail:
            rc_cat, atype, mname, obs, thr, team_idx = ("FIRMWARE_LIFECYCLE", "FIRMWARE_BASELINE_MISMATCH", "firmware_drift_count", 1.0, 0.0, 3)
        elif ib_fail:
            rc_cat, atype, mname, obs, thr, team_idx = ("INFINIBAND_NETWORK", "IB_LINK_DOWN_OR_DEGRADED", "ib_fabric_healthy_pct", round(float(r["ib_fabric_healthy_pct"]), 2), 100.0, 2)
        else:
            rc_cat, atype, mname, obs, thr, team_idx = ("QUALIFICATION_GATE", "NCCL_OR_DCGM_GATE_FAIL", "nccl_efficiency_pct", round(float(r["nccl_efficiency_pct"]), 2), 92.0, 3)

        sev = "P2" if int(r["retry_count"]) >= 3 or int(r["burn_in_sdc_errors"]) > 0 else "P3"
        owner_name = str(owner_by_node[node_id]["escalation_contact"]).split(" <")[0]
        res_status = "RESOLVED" if ts_dt < datetime(2026, 10, 23, 12, 0, 0) else "OPEN"
        downtime = rng.randint(40, 180)
        job_id = _active_job_for_node(node_id, ts_dt)
        inc_id = _add_incident_and_ticket(
            cluster_id=str(r["cluster_id"]),
            rack_id=topo["rack_id"],
            node_id=node_id,
            rc_cat=rc_cat,
            rc_desc=f"Bring-up gate block ({r['run_id']}): {reason}",
            first_dt=ts_dt,
            sev=sev,
            gpu_cnt=rng.choice([1, 8]),
            node_cnt=1,
            job_cnt=0,
            cust_impact="BRINGUP_CAPACITY_HELD",
            downtime_min=downtime,
            res_status=res_status,
            res_action=f"Executed {r['orchestration_next_state']} workflow",
            team_name=TEAMS[team_idx][0],
            owner_name=owner_name,
        )
        cg_id = f"CG-{corr_seq:05d}"
        corr_seq += 1
        for k in range(rng.randint(3, 6)):
            is_dup = k >= 3
            alerts.append(
                {
                    "alert_id": _next_alert_id(),
                    "event_id": f"EVT-TO-{r['run_id']}-{k:02d}",
                    "timestamp": _fmt_ts(ts_dt + timedelta(seconds=k * 40)),
                    "cluster_id": str(r["cluster_id"]),
                    "rack_id": topo["rack_id"],
                    "node_id": node_id,
                    "gpu_id": str(r["gpu_id"]),
                    "cdu_id": topo["cdu_id"],
                    "source_agent": "Agent 3: Cluster Launchpad",
                    "source_system": "cluster-launchpad",
                    "alert_type": atype,
                    "alert_category": rc_cat,
                    "metric_name": mname,
                    "observed_value": obs,
                    "threshold_value": thr,
                    "severity": sev,
                    "alert_message": f"{'Duplicate ' if is_dup else ''}{r['run_id']} {atype}: {reason}",
                    "active_job_id": job_id,
                    "job_throttled_flag": "NO",
                    "event_status": "SUPPRESSED_DUPLICATE" if is_dup else "CORRELATED",
                    "correlation_group_id": cg_id,
                    "incident_id": inc_id,
                }
            )

    # 4. Generate explicit simultaneous INDEPENDENT faults (same minute, different nodes/racks/categories -> MUST stay separate!)
    # Plus Storage & Network anomaly incidents to reach target_incidents (~1,600)
    topo_list = list(topo_by_node.values())
    base_ts = datetime(2026, 10, 1, 1, 15, 0)
    pair_idx = 0
    while len(incidents) < cfg.target_incidents:
        ts_dt = base_ts + timedelta(hours=rng.randint(0, 24 * 24), minutes=rng.randint(0, 45))
        # Create two simultaneous independent failures 30s apart on DIFFERENT nodes & components
        n_a, n_b = rng.sample(topo_list, 2)
        specs = [
            (n_a, "STORAGE_NETWORK", "NVME_RDMA_LATENCY_SPIKE", "nvme_p99_latency_ms", round(rng.uniform(18.0, 45.0), 2), 12.0, "P2", 4),
            (n_b, "GPU_HARDWARE", "XID_CRITICAL_ERROR", "xid_error_code", 95.0, 1.0, "P1", 0),
        ]
        for topo_item, rc_cat, atype, mname, obs, thr, sev, team_idx in specs:
            if len(incidents) >= cfg.target_incidents:
                break
            nid = topo_item["node_id"]
            job_id = _active_job_for_node(nid, ts_dt)
            owner_name = str(owner_by_node[nid]["escalation_contact"]).split(" <")[0]
            res_status = "RESOLVED" if ts_dt < datetime(2026, 10, 23, 18, 0, 0) else rng.choice(["OPEN", "IN_PROGRESS", "RESOLVED"])
            inc_id = _add_incident_and_ticket(
                cluster_id=topo_item["cluster_id"],
                rack_id=topo_item["rack_id"],
                node_id=nid,
                rc_cat=rc_cat,
                rc_desc=f"Independent simultaneous fault {atype} on {nid} ({mname}={obs})",
                first_dt=ts_dt + timedelta(seconds=15 if rc_cat == "GPU_HARDWARE" else 0),
                sev=sev,
                gpu_cnt=rng.randint(1, 4),
                node_cnt=1,
                job_cnt=1 if job_id != "IDLE_NO_JOB" else 0,
                cust_impact="JOB_LATENCY_DEGRADED" if rc_cat == "STORAGE_NETWORK" else ("JOB_INTERRUPTED" if job_id != "IDLE_NO_JOB" else "NODE_CORDONED"),
                downtime_min=rng.randint(20, 140),
                res_status=res_status,
                res_action="Isolated independent hardware/storage plane fault and verified clean recovery",
                team_name=TEAMS[team_idx][0],
                owner_name=owner_name,
            )
            cg_id = f"CG-{corr_seq:05d}"
            corr_seq += 1
            for k in range(rng.randint(4, 7)):
                is_dup = k >= 4
                alerts.append(
                    {
                        "alert_id": _next_alert_id(),
                        "event_id": f"EVT-IND-{pair_idx:04d}-{inc_id}-{k:02d}",
                        "timestamp": _fmt_ts(ts_dt + timedelta(seconds=k * 35)),
                        "cluster_id": topo_item["cluster_id"],
                        "rack_id": topo_item["rack_id"],
                        "node_id": nid,
                        "gpu_id": f"{nid}-gpu-{rng.randint(0, 7)}",
                        "cdu_id": topo_item["cdu_id"],
                        "source_agent": "Agent 4: Infra Telemetry" if rc_cat == "STORAGE_NETWORK" else "Agent 1: Health Watchdog",
                        "source_system": "lustre-nvme-mon" if rc_cat == "STORAGE_NETWORK" else "dcgm-exporter",
                        "alert_type": atype,
                        "alert_category": rc_cat,
                        "metric_name": mname,
                        "observed_value": obs,
                        "threshold_value": thr,
                        "severity": sev,
                        "alert_message": f"{'Suppressed duplicate ' if is_dup else ''}{atype} on {nid} ({mname}={obs})",
                        "active_job_id": job_id,
                        "job_throttled_flag": "NO",
                        "event_status": "SUPPRESSED_DUPLICATE" if is_dup else "CORRELATED",
                        "correlation_group_id": cg_id,
                        "incident_id": inc_id,
                    }
                )
        pair_idx += 1

    # 5. Top up alerts with realistic repeated duplicates & self-clearing transient alerts up to cfg.target_alerts
    existing_incidents = incidents[:]
    inc_by_id = {x["incident_id"]: x for x in existing_incidents}
    first_alert_by_inc: dict[str, dict[str, Any]] = {}
    for a in alerts:
        first_alert_by_inc.setdefault(a["incident_id"], a)

    noise_idx = 1
    while len(alerts) < cfg.target_alerts:
        if rng.random() < 0.72:
            # Repeated duplicate chatter attached to a real incident within burst window (1-4 min)
            base_a = first_alert_by_inc[rng.choice(existing_incidents)["incident_id"]]
            base_dt = _parse_ts(base_a["timestamp"]) + timedelta(seconds=rng.randint(30, 260))
            alerts.append(
                {
                    **base_a,
                    "alert_id": _next_alert_id(),
                    "event_id": f"EVT-DUP-{noise_idx:06d}",
                    "timestamp": _fmt_ts(base_dt),
                    "event_status": "SUPPRESSED_DUPLICATE",
                    "alert_message": f"Deduplicated repeat alert for {base_a['alert_type']} on {base_a['node_id']}",
                }
            )
        else:
            # Benign transient blip (e.g. Xid 63/94 or brief PFC congestion spike that self-cleared)
            t = rng.choice(topo_list)
            ts_dt = datetime(2026, 10, 1, 0, 30, 0) + timedelta(minutes=rng.randint(0, 24 * 60 * 24))
            job_id = _active_job_for_node(t["node_id"], ts_dt)
            inc_ref = rng.choice(existing_incidents)["incident_id"]
            # Keep transient self-cleared status distinct; link to a matching cluster/node historical incident or leave standalone?
            # Part 3D checks Alert-incident FK integrity if incident_id is populated, so use empty string for self-cleared standalone transient!
            alerts.append(
                {
                    "alert_id": _next_alert_id(),
                    "event_id": f"EVT-TRN-{noise_idx:06d}",
                    "timestamp": _fmt_ts(ts_dt),
                    "cluster_id": t["cluster_id"],
                    "rack_id": t["rack_id"],
                    "node_id": t["node_id"],
                    "gpu_id": f"{t['node_id']}-gpu-{rng.randint(0, 7)}",
                    "cdu_id": t["cdu_id"],
                    "source_agent": "Agent 1: Health Watchdog",
                    "source_system": "dcgm-exporter",
                    "alert_type": "BENIGN_XID_OR_TRANSIENT_JITTER",
                    "alert_category": "GPU_HARDWARE",
                    "metric_name": "pcie_replay_per_min",
                    "observed_value": round(rng.uniform(2.1, 4.9), 2),
                    "threshold_value": 8.0,
                    "severity": "P4",
                    "alert_message": f"Transient telemetry jitter self-cleared on {t['node_id']} within 60s (no incident required)",
                    "active_job_id": job_id,
                    "job_throttled_flag": "NO",
                    "event_status": "TRANSIENT_CLEARED",
                    "correlation_group_id": "",
                    "incident_id": "",
                }
            )
            _ = inc_ref
        noise_idx += 1

    alerts_df = pd.DataFrame(alerts).sort_values(["timestamp", "alert_id"]).reset_index(drop=True)
    incidents_df = pd.DataFrame(incidents).sort_values(["first_detected_at", "incident_id"]).reset_index(drop=True)
    tickets_df = pd.DataFrame(tickets).sort_values(["ticket_created_at", "ticket_id"]).reset_index(drop=True)

    # Guarantee every incident has at least one primary_alert_id link by attaching primary_alert_id lookup?
    # Keep exact schema columns requested in prompt! Validation checks alert -> incident and incident -> has >=1 alert!
    return alerts_df, incidents_df, tickets_df


def run_generation(cfg: Agent4DatasetConfig) -> dict[str, int]:
    rng = random.Random(cfg.seed)
    topo_df = pd.read_csv(cfg.output_dir / "coreweave_topology_firmware_baselines.csv")
    nf_df = pd.read_csv(cfg.output_dir / "coreweave_node_failure_agent_5000.csv")
    pt_df = pd.read_csv(cfg.output_dir / "coreweave_power_thermal_agent_5000.csv")
    to_df = pd.read_csv(cfg.output_dir / "coreweave_test_orchestration_agent_5000.csv")
    jobs_df = pd.read_csv(cfg.output_dir / "coreweave_active_job_schedules.csv")

    runbooks_df = generate_runbooks()
    ownership_df = generate_ownership(topo_df, rng)
    maint_df = generate_maintenance_windows(topo_df, jobs_df, cfg.target_maintenance_windows, rng)
    alerts_df, incidents_df, tickets_df = generate_alerts_incidents_tickets(
        topo_df=topo_df,
        nf_df=nf_df,
        pt_df=pt_df,
        to_df=to_df,
        jobs_df=jobs_df,
        runbooks_df=runbooks_df,
        ownership_df=ownership_df,
        cfg=cfg,
        rng=rng,
    )

    runbooks_df.to_csv(cfg.output_dir / "coreweave_runbooks.csv", index=False)
    ownership_df.to_csv(cfg.output_dir / "coreweave_resource_ownership.csv", index=False)
    maint_df.to_csv(cfg.output_dir / "coreweave_maintenance_windows.csv", index=False)
    incidents_df.to_csv(cfg.output_dir / "coreweave_incident_history.csv", index=False)
    alerts_df.to_csv(cfg.output_dir / "coreweave_alert_events.csv", index=False)
    tickets_df.to_csv(cfg.output_dir / "coreweave_repair_ticket_history.csv", index=False)

    return {
        "coreweave_runbooks.csv": len(runbooks_df),
        "coreweave_resource_ownership.csv": len(ownership_df),
        "coreweave_maintenance_windows.csv": len(maint_df),
        "coreweave_incident_history.csv": len(incidents_df),
        "coreweave_alert_events.csv": len(alerts_df),
        "coreweave_repair_ticket_history.csv": len(tickets_df),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Agent 4 Alert Triage synthetic datasets.")
    parser.add_argument("--seed", type=int, default=Agent4DatasetConfig.seed)
    parser.add_argument("--alerts", type=int, default=Agent4DatasetConfig.target_alerts)
    parser.add_argument("--incidents", type=int, default=Agent4DatasetConfig.target_incidents)
    parser.add_argument("--maint", type=int, default=Agent4DatasetConfig.target_maintenance_windows)
    args = parser.parse_args()

    cfg = Agent4DatasetConfig(
        seed=args.seed,
        target_alerts=args.alerts,
        target_incidents=args.incidents,
        target_maintenance_windows=args.maint,
    )
    counts = run_generation(cfg)
    print("Generated Agent 4 datasets (seed=%d):" % cfg.seed)
    for name, cnt in counts.items():
        print(f"  - {name}: {cnt:,} rows")


if __name__ == "__main__":
    main()
