from fastapi import Depends, Header
from starlette.concurrency import run_in_threadpool

from app.db.member_scope import CURRENT_MEMBER
from app.schemas.models import UserProfile
from app.services.auth.auth_service import get_current_user
from app.services.health.family_service import resolve_member


async def member_context(user: UserProfile = Depends(get_current_user),
                         x_health_member: str | None = Header(default=None)):
    member = await run_in_threadpool(resolve_member, user.id, x_health_member)
    token = CURRENT_MEMBER.set(member)
    try:
        yield CURRENT_MEMBER.get()
    finally:
        CURRENT_MEMBER.reset(token)
