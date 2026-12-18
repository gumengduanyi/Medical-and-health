from app.schemas.models import ChatResponse
from app.services.ai.rag_service import generate_health_reply as rag_generate_health_reply
from app.services.ai.ai_orchestrator import reply


def generate_health_reply(
    message: str,
    context: dict | None = None,
    owner_id: str | None = None,
    history: list[dict[str, str]] | None = None,
) -> ChatResponse:
    return reply(message, context=context, owner_id=owner_id, history=history, document_reply=rag_generate_health_reply)


def get_daily_advice(owner_id: str) -> list[str]:
    from app.services.platform import data_store

    profile = data_store.get_profile(owner_id)
    records = data_store.list_records(owner_id)
    reminders = []
    if not profile.name or not profile.allergy:
        reminders.append("健康档案尚未完整，可补充姓名和过敏史。")
    if not records:
        reminders.append("当前账号还没有已归档的健康记录；如有需要，可录入报告。")
    return reminders
