from fastapi import APIRouter, HTTPException, status

from app.api.deps import CurrentUser, SettingsDep
from app.core.security import check_credentials, create_access_token
from app.schemas.api import LoginRequest, MeResponse, TokenResponse

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=TokenResponse)
def login(body: LoginRequest, settings: SettingsDep) -> TokenResponse:
    if not check_credentials(settings, body.username, body.password):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid username or password")
    token, expires_at = create_access_token(settings, body.username)
    return TokenResponse(access_token=token, expires_at=expires_at)


@router.get("/me", response_model=MeResponse)
def me(user: CurrentUser) -> MeResponse:
    return MeResponse(username=user)
