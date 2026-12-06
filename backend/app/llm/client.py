"""Minimal OpenAI-compatible chat client. Phase 4 grows this into the full provider layer."""

import httpx

from app.core.config import Settings
from app.llm.health import auth_headers


class LlmNotConfiguredError(RuntimeError):
    pass


def chat(settings: Settings, messages: list[dict[str, str]], *, max_tokens: int = 256) -> str:
    if not settings.llm_base_url:
        raise LlmNotConfiguredError("LLM_BASE_URL is not set")
    resp = httpx.post(
        settings.llm_base_url.rstrip("/") + "/chat/completions",
        headers=auth_headers(settings.llm_api_key),
        json={"model": settings.llm_model, "messages": messages, "max_tokens": max_tokens},
        timeout=120,
    )
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"]
