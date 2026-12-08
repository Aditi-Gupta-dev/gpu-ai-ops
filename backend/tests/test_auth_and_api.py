"""API integration tests covering Auth, RBAC, Protected Routes, Autonomous Tick, and Reports."""

from __future__ import annotations


def test_health_and_unauthenticated_protection(app_client):
    res = app_client.get("/api/health")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"

    # Protected routes must reject unauthenticated calls
    for path in [
        "/api/auth/me",
        "/api/dashboard/overview",
        "/api/agents/node-failure",
        "/api/agents/power-thermal",
        "/api/agents/test-orchestration",
        "/api/reports/summary",
    ]:
        r = app_client.get(path)
        assert r.status_code == 401, f"Expected 401 on {path}, got {r.status_code}"


def test_signup_signin_refresh_and_rbac(app_client):
    # Sign up a viewer
    r_up = app_client.post(
        "/api/auth/signup",
        json={
            "email": "viewer1@coreweave-test.io",
            "full_name": "Test Viewer",
            "password": "StrongPassword!99",
            "role": "viewer",
        },
    )
    assert r_up.status_code == 201
    tokens = r_up.json()
    assert tokens["user"]["role"] == "viewer"
    viewer_headers = {"Authorization": f"Bearer {tokens['access_token']}"}

    # Duplicate email returns 409
    r_dup = app_client.post(
        "/api/auth/signup",
        json={
            "email": "viewer1@coreweave-test.io",
            "full_name": "Duplicate",
            "password": "StrongPassword!99",
            "role": "viewer",
        },
    )
    assert r_dup.status_code == 409

    # Viewer cannot mutate engine controls (403)
    r_forbidden = app_client.post(
        "/api/engine/control",
        json={"action": "pause"},
        headers=viewer_headers,
    )
    assert r_forbidden.status_code == 403

    # Demo operator sign in + refresh
    r_in = app_client.post(
        "/api/auth/signin",
        json={"email": "demo@coreweave-ai.ops", "password": "DemoOperator!2026"},
    )
    assert r_in.status_code == 200
    op_tokens = r_in.json()
    op_headers = {"Authorization": f"Bearer {op_tokens['access_token']}"}

    r_ref = app_client.post(
        "/api/auth/refresh",
        json={"refresh_token": op_tokens["refresh_token"]},
    )
    assert r_ref.status_code == 200
    assert r_ref.json()["user"]["email"] == "demo@coreweave-ai.ops"

    r_me = app_client.get("/api/auth/me", headers=op_headers)
    assert r_me.status_code == 200
    assert r_me.json()["role"] == "operator"


def test_operational_endpoints_and_reports_and_readonly_safety(app_client):
    r_in = app_client.post(
        "/api/auth/signin",
        json={"email": "demo@coreweave-ai.ops", "password": "DemoOperator!2026"},
    )
    headers = {"Authorization": f"Bearer {r_in.json()['access_token']}"}

    # Dashboard overview immediately populated on boot
    ov = app_client.get("/api/dashboard/overview", headers=headers)
    assert ov.status_code == 200
    data = ov.json()
    assert len(data["node_heatmap"]) == 50
    assert len(data["rack_heatmap"]) == 25
    assert len(data["recent_decisions"]) > 0
    assert "plain_title" in data["recent_decisions"][0]
    assert "everyday_analogy" in data["recent_decisions"][0]

    # Step autonomous engine manually by 1 tick & verify tick advances
    t0 = data["engine"]["current_tick"]
    step = app_client.post("/api/engine/control", json={"action": "step_once"}, headers=headers)
    assert step.status_code == 200
    assert step.json()["current_tick"] == (t0 + 1) % data["engine"]["max_ticks"]

    # Agent 1, 2, 3 views + histories
    nf = app_client.get("/api/agents/node-failure", headers=headers)
    assert nf.status_code == 200
    assert nf.json()["total_nodes"] == 50
    nf_hist = app_client.get("/api/agents/node-failure/history/cw-node-001", headers=headers)
    assert nf_hist.status_code == 200
    assert len(nf_hist.json()["points"]) >= 1

    pt = app_client.get("/api/agents/power-thermal", headers=headers)
    assert pt.status_code == 200
    assert pt.json()["read_only_guarantee"] == "READ_ONLY_OBSERVE_AND_ALERT_ONLY"
    assert pt.json()["total_racks"] == 25

    # Strictly read-only guarantee: no cooling/power mutation routes exist
    r_ro = app_client.post("/api/agents/power-thermal/set-cooling", json={}, headers=headers)
    assert r_ro.status_code in (404, 405)

    to = app_client.get("/api/agents/test-orchestration", headers=headers)
    assert to.status_code == 200
    assert to.json()["generation_specs"]["GB200_NVL72"]["nccl_target_busbw_gbps"] == 800.0

    # Glossary & Reports exports
    gloss = app_client.get("/api/glossary", headers=headers)
    assert gloss.status_code == 200
    assert len(gloss.json()["entries"]) >= 20

    for fmt in ("json", "csv", "markdown"):
        exp = app_client.get(f"/api/reports/export?format={fmt}", headers=headers)
        assert exp.status_code == 200
        assert len(exp.text) > 50
