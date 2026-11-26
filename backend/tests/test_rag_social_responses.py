from app.services.ai import rag_service


def test_greeting_is_generated_by_llm_without_personal_health_context(monkeypatch):
    seen = {}

    def fail_if_called(*args, **kwargs):
        raise AssertionError("A plain greeting must not query private health data")

    def generate(message, profile_chunk, evidence, history, context=None):
        seen.update(message=message, profile_chunk=profile_chunk, evidence=evidence, history=history)
        return "你好！你想从哪件事聊起？"

    monkeypatch.setattr(rag_service, "build_corpus", fail_if_called)
    monkeypatch.setattr(rag_service, "_call_local_chat", generate)
    monkeypatch.setattr(rag_service.settings, "local_llm_enabled", True)

    response = rag_service.generate_health_reply("你好", owner_id="test-user")

    assert response.content == "你好！你想从哪件事聊起？"
    assert response.sources == []
    assert seen["profile_chunk"].source_type == "context"
    assert seen["history"] == []
    assert seen["evidence"] == []


def test_pronoun_follow_up_explicitly_resolves_recent_medicine_and_ignores_stray_character():
    context = rag_service._conversation_context([
        {"role": "user", "content": "阿司匹林有什么禁忌？"},
        {"role": "assistant", "content": "阿司匹林使用前需要确认过敏史。"},
    ], "它的使用说明是什么s吗？")

    assert "阿司匹林" in context
    assert "明确点出药名" in context
    assert "不要把用户输入中的无关单字" in context
    assert "不得自行编造剂量" in context


def test_follow_up_history_is_sent_to_llm_without_reusing_old_citations(monkeypatch):
    seen = {}

    def generate(message, profile_chunk, evidence, history, context=None):
        seen.update(message=message, history=history)
        return "我可以继续帮你梳理。"

    profile = rag_service.RagChunk(
        id="profile", title="profile", source_type="profile", content="", metadata={"profile_id": "p"}
    )
    monkeypatch.setattr(rag_service, "build_corpus", lambda **_: [profile])
    monkeypatch.setattr(rag_service.vector_service, "upsert_documents", lambda _: None)
    monkeypatch.setattr(rag_service.vector_service, "search", lambda *args, **kwargs: [])
    monkeypatch.setattr(rag_service.reranker_service, "rerank", lambda _message, items, limit: items[:limit])
    monkeypatch.setattr(rag_service.web_search_service, "search", lambda _message: [])
    monkeypatch.setattr(rag_service, "_call_local_chat", generate)
    monkeypatch.setattr(rag_service.settings, "local_llm_enabled", True)

    response = rag_service.generate_health_reply("接下来呢？", history=[
        {"role": "user", "content": "之前的问题怎么处理？"},
        {"role": "assistant", "content": "我们可以继续聊 [E1]。"},
    ])

    assert response.content == "我可以继续帮你梳理。"
    assert seen["history"] == [
        {"role": "user", "content": "之前的问题怎么处理？"},
        {"role": "assistant", "content": "我们可以继续聊 。"},
    ]
