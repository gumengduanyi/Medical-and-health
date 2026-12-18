from fastapi import APIRouter, Depends, Request
from app.core.rate_limit import consume, limit_login, limit_refresh
from app.core.config import settings
import hashlib

from app.schemas.models import AuthLoginRequest, AuthLoginResponse, AuthRefreshRequest, UserProfile
from app.services.auth.auth_service import get_current_user, login_with_wechat, refresh_auth_session, revoke_auth_session

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/wechat-login", response_model=AuthLoginResponse, dependencies=[Depends(limit_login)])
def wechat_login(payload: AuthLoginRequest):
    return login_with_wechat(payload)


@router.get("/me", response_model=UserProfile)
def me(user: UserProfile = Depends(get_current_user)):
    return user


@router.post("/logout")
def logout(request: Request, user: UserProfile = Depends(get_current_user)):
    revoke_auth_session(request.headers["authorization"].partition(" ")[2])
    return {"message": "已退出登录"}


@router.post("/refresh", response_model=AuthLoginResponse, dependencies=[Depends(limit_refresh)])
def refresh(payload: AuthRefreshRequest):
    fingerprint = hashlib.sha256(payload.refresh_token.encode()).hexdigest()
    consume("refresh-token:" + fingerprint, settings.refresh_rate_limit_requests, settings.entry_rate_limit_window_seconds)
    return refresh_auth_session(payload.refresh_token)
