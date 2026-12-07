"""OpenAI-compatible client: chat completions and embeddings.

Works the same against the Kaggle vLLM tunnel, local Ollama, or a hosted endpoint.
"""

import base64
import re
from dataclasses import dataclass

import httpx

from app.core.config import Settings
from app.llm.health import auth_headers

_THINK = re.compile(r"<think>.*?</think>\s*", re.S)


class LlmNotConfiguredError(RuntimeError):
    pass


@dataclass
class ChatResult:
    text: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0


def strip_thinking(text: str) -> str:
    """Reasoning models (Qwen3) may emit <think>…</think>; documents never want it."""
    text = _THINK.sub("", text)
    if "<think>" in text:  # unterminated: everything after it is reasoning
        text = text.split("<think>", 1)[0]
    return text.strip()


def chat_completion(
    settings: Settings,
    messages: list[dict[str, str]],
    *,
    max_tokens: int | None = None,
    temperature: float | None = None,
) -> ChatResult:
    if not settings.llm_base_url:
        raise LlmNotConfiguredError("LLM_BASE_URL is not set")
    body = {
        "model": settings.llm_model,
        "messages": messages,
        "max_tokens": max_tokens or settings.llm_max_tokens,
        "temperature": settings.llm_temperature if temperature is None else temperature,
        # Turn off "thinking" for reasoning models (Qwen3): it costs minutes and the text is
        # thrown away. vLLM reads chat_template_kwargs; Ollama reads reasoning_effort.
        "chat_template_kwargs": {"enable_thinking": False},
        "reasoning_effort": "none",
    }
    url = settings.llm_base_url.rstrip("/") + "/chat/completions"
    headers = auth_headers(settings.llm_api_key)
    resp = httpx.post(url, headers=headers, json=body, timeout=settings.llm_timeout_seconds)
    if resp.status_code == 400:  # a server that rejects the optional fields: send without
        body.pop("reasoning_effort")
        body.pop("chat_template_kwargs")
        resp = httpx.post(url, headers=headers, json=body, timeout=settings.llm_timeout_seconds)
    resp.raise_for_status()
    data = resp.json()
    usage = data.get("usage") or {}
    return ChatResult(
        text=strip_thinking(data["choices"][0]["message"]["content"] or ""),
        model=data.get("model") or settings.llm_model,
        prompt_tokens=usage.get("prompt_tokens", 0),
        completion_tokens=usage.get("completion_tokens", 0),
    )


def vision_completion(settings: Settings, prompt: str, png: bytes) -> ChatResult:
    """One image + one instruction to the vision model (OpenAI image_url content part)."""
    if not settings.vlm_base_url:
        raise LlmNotConfiguredError("VLM_BASE_URL is not set")
    image_url = "data:image/png;base64," + base64.b64encode(png).decode()
    body = {
        "model": settings.vlm_model,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": image_url}},
                    {"type": "text", "text": prompt},
                ],
            }
        ],
        "max_tokens": settings.vlm_max_tokens,
        "temperature": 0.0,
    }
    resp = httpx.post(
        settings.vlm_base_url.rstrip("/") + "/chat/completions",
        headers=auth_headers(settings.vlm_api_key or settings.llm_api_key),
        json=body,
        timeout=settings.vlm_timeout_seconds,
    )
    resp.raise_for_status()
    data = resp.json()
    usage = data.get("usage") or {}
    return ChatResult(
        text=strip_thinking(data["choices"][0]["message"]["content"] or ""),
        model=data.get("model") or settings.vlm_model,
        prompt_tokens=usage.get("prompt_tokens", 0),
        completion_tokens=usage.get("completion_tokens", 0),
    )


def chat(settings: Settings, messages: list[dict[str, str]], *, max_tokens: int = 256) -> str:
    return chat_completion(settings, messages, max_tokens=max_tokens).text


def embed(settings: Settings, texts: list[str]) -> list[list[float]]:
    if not settings.embed_base_url:
        raise LlmNotConfiguredError("EMBED_BASE_URL is not set")
    resp = httpx.post(
        settings.embed_base_url.rstrip("/") + "/embeddings",
        headers=auth_headers(settings.embed_api_key),
        json={"model": settings.embed_model, "input": texts},
        timeout=settings.llm_timeout_seconds,
    )
    resp.raise_for_status()
    rows = sorted(resp.json()["data"], key=lambda r: r["index"])
    return [r["embedding"] for r in rows]
