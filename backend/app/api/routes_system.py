from fastapi import APIRouter
from sqlalchemy import text

from app.api.deps import CurrentUser, DbSession, SettingsDep
from app.llm.health import check_endpoint_cached
from app.schemas.api import LlmBackendStatus, LlmStatus

router = APIRouter(tags=["system"])


@router.get("/health")
def health(db: DbSession) -> dict[str, str]:
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


@router.get("/llm/status", response_model=LlmStatus)
def llm_status(settings: SettingsDep, _: CurrentUser) -> LlmStatus:
    ttl = settings.llm_health_check_seconds
    return LlmStatus(
        text=LlmBackendStatus(
            configured=bool(settings.llm_base_url),
            available=check_endpoint_cached(settings.llm_base_url, settings.llm_api_key, ttl),
            model=settings.llm_model,
        ),
        vision=LlmBackendStatus(
            configured=bool(settings.vlm_base_url),
            available=check_endpoint_cached(
                settings.vlm_base_url, settings.vlm_api_key or settings.llm_api_key, ttl
            ),
            model=settings.vlm_model,
        ),
    )
