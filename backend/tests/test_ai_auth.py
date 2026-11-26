from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import ai
from app.schemas.models import ChatResponse, UserProfile
from app.services.auth.auth_service import get_current_user


def test_ai_chat_requires_authentication():
    app = FastAPI()
    app.include_router(ai.router, prefix="/api")
    client = TestClient(app)
    assert client.post("/api/ai/chat", json={"message": "你好"}).status_code == 401
    assert client.get("/api/ai/advice").status_code == 401


def test_ai_chat_uses_authenticated_owner_not_client_profile(monkeypatch, member_api_db):
    seen = {}
    def reply(message, context=None, owner_id=None, history=None):
        seen.update(message=message, context=context, owner_id=owner_id, history=history)
        return ChatResponse(content="仅当前用户检索")
    monkeypatch.setattr(ai, "generate_health_reply", reply)
    app = FastAPI()
    app.include_router(ai.router, prefix="/api")
    app.dependency_overrides[get_current_user] = lambda: UserProfile(id="authenticated-owner")
    response = TestClient(app).post("/api/ai/chat", json={
        "message": "我的报告如何", "context": {"profile_id": "forged-owner"},
        "history": [{"role": "user", "content": "之前的检查呢？"}],
    }, headers={"Authorization": "Bearer valid-test-token"})
    assert response.status_code == 200
    assert seen["owner_id"] == "authenticated-owner"
    assert seen["context"]["profile_id"] == "forged-owner"
    assert seen["history"] == [{"role": "user", "content": "之前的检查呢？"}]


def test_ai_service_forwards_conversation_history(monkeypatch):
    from app.services.ai import ai_service

    seen = {}
    response = ChatResponse(content="对话回复")

    def reply(message, context=None, owner_id=None, history=None):
        seen.update(message=message, context=context, owner_id=owner_id, history=history)
        return response

    monkeypatch.setattr(ai_service, "rag_generate_health_reply", reply)
    history = [{"role": "user", "content": "上一轮问题"}]
    result = ai_service.generate_health_reply("继续", owner_id="owner-a", history=history)

    assert result.content == response.content
    assert result.session_id
    assert seen["history"] == history


def test_public_rag_corpus_never_reads_any_users_private_health_data(monkeypatch):
    from app.services.ai import rag_service

    def forbidden(*_args, **_kwargs):
        raise AssertionError("private health data was queried without an authenticated owner")

    monkeypatch.setattr(rag_service.ai_data_tools.data_store, "get_profile", forbidden)
    monkeypatch.setattr(rag_service.ai_data_tools.data_store, "list_records", forbidden)
    monkeypatch.setattr(rag_service.ai_data_tools.data_store, "list_medicines", forbidden)
    corpus = rag_service.build_corpus(owner_id=None)
    assert all(chunk.source_type not in {"profile", "record", "medicine"} for chunk in corpus)
