"""Health checks for OpenAI-compatible endpoints (Kaggle vLLM tunnel, Ollama, prod vLLM)."""

import logging
import threading
import time

import httpx

log = logging.getLogger(__name__)

_cache: dict[str, tuple[float, bool]] = {}
_cache_lock = threading.Lock()


def auth_headers(api_key: str | None) -> dict[str, str]:
    return {"Authorization": f"Bearer {api_key}"} if api_key else {}


def check_endpoint(base_url: str | None, api_key: str | None, timeout: float = 5.0) -> bool:
    """True if `GET {base_url}/models` answers 200. False if unset or unreachable."""
    if not base_url:
        return False
    url = base_url.rstrip("/") + "/models"
    try:
        resp = httpx.get(url, headers=auth_headers(api_key), timeout=timeout)
    except httpx.HTTPError as exc:
        log.debug("LLM endpoint %s unreachable: %s", base_url, exc)
        return False
    return resp.status_code == 200


def check_endpoint_cached(base_url: str | None, api_key: str | None, ttl: float) -> bool:
    """Like check_endpoint, but reuses a result for `ttl` seconds (UI polls often)."""
    if not base_url:
        return False
    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get(base_url)
        if hit and now - hit[0] < ttl:
            return hit[1]
    ok = check_endpoint(base_url, api_key)
    with _cache_lock:
        _cache[base_url] = (now, ok)
    return ok
