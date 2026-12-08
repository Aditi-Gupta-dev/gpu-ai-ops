"""Unified LLM service: Groq default with UI-configurable Corporate OpenAI & SSL bypass."""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional

import httpx
from sqlalchemy.orm import Session

from backend.core.config import get_settings
from backend.core.database import LLMConfigModel, SessionLocal
from backend.core.schemas import (
    LLMConfigResponse,
    LLMConfigUpdateRequest,
    LLMProviderType,
    LLMTestRequest,
    LLMTestResponse,
)

logger = logging.getLogger(__name__)

GROQ_DEFAULT_BASE_URL = "https://api.groq.com/openai/v1"
GROQ_DEFAULT_MODEL = "llama-3.3-70b-versatile"
OPENAI_DEFAULT_BASE_URL = "https://api.openai.com/v1"
OPENAI_DEFAULT_MODEL = "gpt-4o-mini"


@dataclass
class EffectiveLLMConfig:
    provider: LLMProviderType
    api_key: str
    base_url: str
    model: str
    bypass_ssl: bool
    source: str  # "ui_override" | "env" | "unconfigured"


def _mask_key(key: str) -> str:
    k = key.strip()
    if not k:
        return ""
    if len(k) <= 10:
        return f"{k[:2]}***{k[-2:]}"
    return f"{k[:4]}...{k[-4:]}"


def _env_key_for_provider(provider: LLMProviderType) -> str:
    settings = get_settings()
    if provider == "openai_corporate":
        return (settings.openai_api_key or settings.llm_api_key or "").strip()
    return (settings.groq_api_key or settings.llm_api_key or "").strip()


def get_effective_llm_config(db: Session | None = None) -> EffectiveLLMConfig:
    """Resolve active LLM config: UI SQLite override -> .env / Groq default."""
    settings = get_settings()
    env_provider: LLMProviderType = (
        "openai_corporate"
        if settings.llm_provider == "openai_corporate"
        else "groq"
    )
    env_key = _env_key_for_provider(env_provider)
    env_base_url = (
        (settings.openai_base_url if env_provider == "openai_corporate" else settings.llm_base_url).strip()
        or GROQ_DEFAULT_BASE_URL
    )
    env_model = (
        (settings.openai_model if env_provider == "openai_corporate" else settings.llm_model).strip()
        or GROQ_DEFAULT_MODEL
    )
    env_bypass = bool(settings.llm_bypass_ssl)

    own_db = False
    session = db
    if session is None:
        session = SessionLocal()
        own_db = True

    try:
        row = session.get(LLMConfigModel, 1)
        if row is not None:
            provider: LLMProviderType = (
                "openai_corporate" if row.provider == "openai_corporate" else "groq"
            )
            provider_env_key = _env_key_for_provider(provider)
            ui_key = (row.api_key or "").strip()
            key = ui_key or provider_env_key
            source = "ui_override" if ui_key else ("env" if provider_env_key else "unconfigured")
            # If user explicitly picked openai_corporate in UI without an env key, still surface ui_override if base_url/model changed
            if source == "unconfigured" and (
                row.provider != "groq" or row.base_url != GROQ_DEFAULT_BASE_URL or row.bypass_ssl
            ):
                source = "ui_override"
            default_url = (
                (settings.openai_base_url or OPENAI_DEFAULT_BASE_URL)
                if provider == "openai_corporate"
                else (settings.llm_base_url or GROQ_DEFAULT_BASE_URL)
            )
            default_model = (
                (settings.openai_model or OPENAI_DEFAULT_MODEL)
                if provider == "openai_corporate"
                else (settings.llm_model or GROQ_DEFAULT_MODEL)
            )
            return EffectiveLLMConfig(
                provider=provider,
                api_key=key,
                base_url=row.base_url.strip() or default_url,
                model=row.model.strip() or default_model,
                bypass_ssl=bool(row.bypass_ssl),
                source=source,
            )
    except Exception:
        pass
    finally:
        if own_db:
            session.close()

    return EffectiveLLMConfig(
        provider=env_provider,
        api_key=env_key,
        base_url=env_base_url,
        model=env_model,
        bypass_ssl=env_bypass,
        source="env" if env_key else "unconfigured",
    )


def to_config_response(cfg: EffectiveLLMConfig) -> LLMConfigResponse:
    has_key = bool(cfg.api_key)
    return LLMConfigResponse(
        provider=cfg.provider,
        base_url=cfg.base_url,
        model=cfg.model,
        bypass_ssl=cfg.bypass_ssl,
        has_api_key=has_key,
        api_key_preview=_mask_key(cfg.api_key) if has_key else "",
        source=cfg.source,  # type: ignore[arg-type]
        effective_mode="LIVE_LLM" if has_key else "DETERMINISTIC_FALLBACK",
    )


def save_llm_config(db: Session, payload: LLMConfigUpdateRequest) -> LLMConfigResponse:
    """Persist UI-configured Groq or Corporate OpenAI + SSL bypass settings."""
    row = db.get(LLMConfigModel, 1)
    if row is None:
        row = LLMConfigModel(id=1)
        db.add(row)

    row.provider = payload.provider
    row.base_url = payload.base_url.strip().rstrip("/")
    row.model = payload.model.strip()
    row.bypass_ssl = bool(payload.bypass_ssl)
    if payload.api_key is not None:
        row.api_key = payload.api_key.strip()
    row.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(row)
    return to_config_response(get_effective_llm_config(db))


def reset_llm_config(db: Session) -> LLMConfigResponse:
    """Reset runtime LLM override back to .env / default Groq configuration."""
    row = db.get(LLMConfigModel, 1)
    if row is not None:
        db.delete(row)
        db.commit()
    get_settings.cache_clear()
    return to_config_response(get_effective_llm_config(db))


async def llm_chat(
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.2,
    max_tokens: int = 1400,
    timeout: float = 15.0,
    db: Session | None = None,
    override_cfg: EffectiveLLMConfig | None = None,
) -> tuple[Optional[str], EffectiveLLMConfig]:
    """Call the active OpenAI-compatible LLM (Groq default or Corporate OpenAI with SSL bypass)."""
    cfg = override_cfg or get_effective_llm_config(db)
    if not cfg.api_key:
        return None, cfg

    url = f"{cfg.base_url.rstrip('/')}/chat/completions"
    headers = {
        "Authorization": f"Bearer {cfg.api_key}",
        "Content-Type": "application/json",
    }
    body = {
        "model": cfg.model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }

    try:
        async with httpx.AsyncClient(verify=not cfg.bypass_ssl, timeout=timeout) as client:
            resp = await client.post(url, headers=headers, json=body)
            resp.raise_for_status()
            data = resp.json()
            content = data["choices"][0]["message"]["content"]
            return str(content).strip(), cfg
    except Exception as exc:
        logger.warning(
            "LLM call failed (%s | %s | bypass_ssl=%s): %s",
            cfg.provider,
            cfg.model,
            cfg.bypass_ssl,
            exc,
        )
        return None, cfg


async def llm_chat_json(
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.15,
    max_tokens: int = 1400,
    timeout: float = 15.0,
    db: Session | None = None,
) -> tuple[Optional[dict[str, Any]], EffectiveLLMConfig]:
    """Call active LLM and extract a JSON object safely."""
    raw, cfg = await llm_chat(
        messages,
        temperature=temperature,
        max_tokens=max_tokens,
        timeout=timeout,
        db=db,
    )
    if not raw:
        return None, cfg

    cleaned = raw.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if len(lines) >= 2:
            cleaned = "\n".join(lines[1:-1] if lines[-1].strip().startswith("```") else lines[1:])
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None, cfg

    try:
        parsed = json.loads(cleaned[start : end + 1])
        return (parsed if isinstance(parsed, dict) else None), cfg
    except Exception:
        return None, cfg


async def test_llm_connection(
    db: Session,
    override: LLMTestRequest | None = None,
) -> LLMTestResponse:
    """Verify connectivity & credentials against Groq or Corporate OpenAI (with optional SSL bypass)."""
    base_cfg = get_effective_llm_config(db)
    provider: LLMProviderType = override.provider if (override and override.provider) else base_cfg.provider
    fallback_key = (
        base_cfg.api_key
        if provider == base_cfg.provider
        else _env_key_for_provider(provider)
    )
    api_key = (
        override.api_key.strip()
        if (override and override.api_key is not None and override.api_key.strip())
        else fallback_key
    )
    base_url = (
        override.base_url.strip().rstrip("/")
        if (override and override.base_url)
        else base_cfg.base_url
    )
    model = override.model.strip() if (override and override.model) else base_cfg.model
    bypass_ssl = (
        bool(override.bypass_ssl)
        if (override and override.bypass_ssl is not None)
        else base_cfg.bypass_ssl
    )

    if not api_key:
        return LLMTestResponse(
            ok=False,
            provider=provider,
            base_url=base_url,
            model=model,
            bypass_ssl=bypass_ssl,
            latency_ms=0.0,
            error="No API key provided. Enter your Groq or Corporate OpenAI API key to test.",
        )

    started = time.perf_counter()
    url = f"{base_url.rstrip('/')}/chat/completions"
    try:
        async with httpx.AsyncClient(verify=not bypass_ssl, timeout=12.0) as client:
            resp = await client.post(
                url,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "messages": [
                        {
                            "role": "user",
                            "content": "Reply with exactly: COREWEAVE_LLM_OK",
                        }
                    ],
                    "temperature": 0.0,
                    "max_tokens": 128,
                },
            )
            latency_ms = round((time.perf_counter() - started) * 1000.0, 1)
            if resp.status_code >= 400:
                return LLMTestResponse(
                    ok=False,
                    provider=provider,
                    base_url=base_url,
                    model=model,
                    bypass_ssl=bypass_ssl,
                    latency_ms=latency_ms,
                    error=f"HTTP {resp.status_code}: {resp.text[:220]}",
                )
            data = resp.json()
            reply = str(data["choices"][0]["message"]["content"]).strip()
            return LLMTestResponse(
                ok=True,
                provider=provider,
                base_url=base_url,
                model=model,
                bypass_ssl=bypass_ssl,
                latency_ms=latency_ms,
                reply_preview=reply[:120],
            )
    except Exception as exc:
        latency_ms = round((time.perf_counter() - started) * 1000.0, 1)
        return LLMTestResponse(
            ok=False,
            provider=provider,
            base_url=base_url,
            model=model,
            bypass_ssl=bypass_ssl,
            latency_ms=latency_ms,
            error=str(exc),
        )
