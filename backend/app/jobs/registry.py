"""Job type registry. Handlers register with @register("type")."""

import importlib
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.jobs.context import JobContext

Handler = Callable[["JobContext"], dict[str, Any]]


@dataclass(frozen=True)
class JobSpec:
    type: str
    handler: Handler
    requires_llm: bool
    llm_backend: str | None  # "text" | "vision" | None
    max_attempts: int
    description: str


class UnknownJobTypeError(KeyError):
    pass


_REGISTRY: dict[str, JobSpec] = {}
_HANDLER_MODULES = ("app.jobs.handlers",)


def register(
    job_type: str,
    *,
    requires_llm: bool = False,
    requires_vlm: bool = False,
    max_attempts: int = 3,
    description: str = "",
) -> Callable[[Handler], Handler]:
    """requires_llm: waits for the text model; requires_vlm: waits for the vision model."""
    backend = "vision" if requires_vlm else "text" if requires_llm else None

    def decorator(fn: Handler) -> Handler:
        _REGISTRY[job_type] = JobSpec(
            type=job_type,
            handler=fn,
            requires_llm=backend is not None,
            llm_backend=backend,
            max_attempts=max_attempts,
            description=description or (fn.__doc__ or "").strip().split("\n")[0],
        )
        return fn

    return decorator


def _ensure_loaded() -> None:
    for mod in _HANDLER_MODULES:
        importlib.import_module(mod)


def get_spec(job_type: str) -> JobSpec:
    _ensure_loaded()
    try:
        return _REGISTRY[job_type]
    except KeyError:
        raise UnknownJobTypeError(job_type) from None


def all_specs() -> list[JobSpec]:
    _ensure_loaded()
    return sorted(_REGISTRY.values(), key=lambda s: s.type)
