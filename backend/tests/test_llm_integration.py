"""Tests for Groq-default LLM configuration, Corporate OpenAI SSL bypass, Copilot & Briefs."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch


def _auth_headers(app_client, email="demo@coreweave-ai.ops", password="DemoOperator!2026"):
    r = app_client.post("/api/auth/signin", json={"email": email, "password": password})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_llm_default_groq_and_corporate_openai_ssl_bypass(app_client):
    headers = _auth_headers(app_client)

    # 1. Default provider must be Groq with SSL verification enabled (bypass_ssl=False)
    r_def = app_client.get("/api/llm/config", headers=headers)
    assert r_def.status_code == 200
    cfg = r_def.json()
    assert cfg["provider"] == "groq"
    assert cfg["base_url"] == "https://api.groq.com/openai/v1"
    assert cfg["bypass_ssl"] is False

    # 2. Switch via UI endpoint to OpenAI Corporate Network with API key, Base URL, and SSL bypass
    r_upd = app_client.put(
        "/api/llm/config",
        json={
            "provider": "openai_corporate",
            "api_key": "sk-corp-secret-1234567890",
            "base_url": "https://corp-gateway.internal.net/v1",
            "model": "gpt-4o-mini",
            "bypass_ssl": True,
        },
        headers=headers,
    )
    assert r_upd.status_code == 200
    updated = r_upd.json()
    assert updated["provider"] == "openai_corporate"
    assert updated["base_url"] == "https://corp-gateway.internal.net/v1"
    assert updated["bypass_ssl"] is True
    assert updated["has_api_key"] is True
    assert "sk-corp-secret" not in updated["api_key_preview"]
    assert updated["effective_mode"] == "LIVE_LLM"

    # 3. Verify httpx.AsyncClient is called with verify=False when bypass_ssl=True
    mock_resp = AsyncMock()
    mock_resp.status_code = 200
    mock_resp.raise_for_status = lambda: None
    mock_resp.json = lambda: {
        "choices": [{"message": {"content": "Corporate OpenAI grounded reply."}}]
    }

    with patch("backend.core.llm.httpx.AsyncClient") as mock_client_cls:
        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_resp)
        mock_client_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client_cls.return_value.__aexit__ = AsyncMock(return_value=False)

        r_ask = app_client.post(
            "/api/copilot/ask",
            json={"question": "Summarize fleet health right now."},
            headers=headers,
        )
        assert r_ask.status_code == 200
        body = r_ask.json()
        assert body["used_llm"] is True
        assert body["provider"] == "openai_corporate"
        assert body["ssl_bypassed"] is True
        assert "Corporate OpenAI grounded reply." in body["answer"]
        mock_client_cls.assert_called_with(verify=False, timeout=18.0)

    # 4. Reset back to Groq default
    r_rst = app_client.post("/api/llm/reset", headers=headers)
    assert r_rst.status_code == 200
    reset_cfg = r_rst.json()
    assert reset_cfg["provider"] == "groq"
    assert reset_cfg["base_url"] == "https://api.groq.com/openai/v1"
    assert reset_cfg["bypass_ssl"] is False


def test_copilot_and_executive_brief_deterministic_fallback(app_client):
    # Verify /api/auth/demo uses credentials configured in .env
    r_demo = app_client.post("/api/auth/demo")
    assert r_demo.status_code == 200
    headers = {"Authorization": f"Bearer {r_demo.json()['access_token']}"}
    app_client.post("/api/llm/reset", headers=headers)

    r_cop = app_client.post(
        "/api/copilot/ask",
        json={"question": "What is the current fleet health?"},
        headers=headers,
    )
    assert r_cop.status_code == 200
    cop = r_cop.json()
    assert cop["provider"] == "groq"
    assert "Fleet Health Score" in cop["answer"]

    r_brief = app_client.post("/api/reports/executive-brief", headers=headers)
    assert r_brief.status_code == 200
    brief = r_brief.json()
    assert brief["provider"] == "groq"
    assert "Fleet" in brief["brief_markdown"]
