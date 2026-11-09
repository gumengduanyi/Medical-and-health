from fastapi import APIRouter, Depends

from app.schemas.models import ChatRequest, ChatResponse, UserProfile
from app.services.ai_service import generate_health_reply, get_daily_advice
from app.services.auth_service import get_current_user

router = APIRouter(prefix="/ai", tags=["ai"])


@router.post("/chat", response_model=ChatResponse)
def chat(payload: ChatRequest, user: UserProfile = Depends(get_current_user)):
    history = [item.model_dump() for item in payload.history]
    return generate_health_reply(payload.message, context=payload.context, owner_id=user.id, history=history)


@router.get("/advice")
def advice(user: UserProfile = Depends(get_current_user)):
    return get_daily_advice(user.id)
