from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, StrictBool

from app.schemas.models import UserProfile
from app.services.auth.auth_service import get_current_user
from app.services.notifications import notification_service as service

router = APIRouter(prefix="/notifications", tags=["notifications"])


class SubscriptionRequest(BaseModel):
    request_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")
    template_id: str = Field(min_length=1, max_length=128)
    accepted: StrictBool


@router.get("/status")
def status(user: UserProfile = Depends(get_current_user)):
    result = service.subscription_status(user.id, user.openid)
    result["message"] = "可申请一次性微信提醒" if result["enabled"] else "微信提醒未启用或需真实微信登录"
    return result


@router.post("/subscriptions")
def subscribe(payload: SubscriptionRequest, user: UserProfile = Depends(get_current_user)):
    return service.record_subscription(user.id, user.openid, payload.request_id, payload.template_id, payload.accepted)


@router.get("/history")
def history(user: UserProfile = Depends(get_current_user)):
    return service.history(user.id)
