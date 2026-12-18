from fastapi import APIRouter, Depends, HTTPException, Response
from app.core.rate_limit import limit_ai

from app.schemas.models import ChatRequest, ChatResponse, UserProfile
from app.services.ai.ai_service import generate_health_reply, get_daily_advice
from app.services.auth.auth_service import get_current_user
from app.services.ai import ai_sessions

from app.api.member_context import member_context
from app.db.member_scope import session_scope_key
router = APIRouter(prefix="/ai", tags=["ai"], dependencies=[Depends(member_context)])


@router.post("/chat", response_model=ChatResponse, dependencies=[Depends(limit_ai)])
def chat(payload: ChatRequest, user: UserProfile = Depends(get_current_user)):
    history = [item.model_dump() for item in payload.history]
    return generate_health_reply(payload.message, context=payload.context, owner_id=user.id, history=history)


@router.get("/advice")
def advice(user: UserProfile = Depends(get_current_user)):
    return get_daily_advice(user.id)


@router.delete('/sessions/{session_id}', status_code=204)
def clear_session(session_id: str, user: UserProfile = Depends(get_current_user)):
    try:
        ai_sessions.delete(session_scope_key(user.id), session_id)
    except PermissionError as exc:
        raise HTTPException(status_code=404, detail='会话不可用') from exc
    return Response(status_code=204)
