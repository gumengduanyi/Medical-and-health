from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

from app.core.config import settings


@dataclass(frozen=True)
class RagChunk:
    id: str
    title: str
    source_type: str
    content: str
    metadata: dict[str, Any]


_TERM_PATTERN = re.compile(r"[0-9a-zA-Z]+|[\u4e00-\u9fff]+")
_URGENT_KEYWORDS = ("胸痛", "呼吸困难", "晕厥", "意识模糊", "大出血", "呕血", "黑便", "急诊")
_GREETING_MESSAGES = ("你好", "您好", "嗨", "哈喽", "在吗", "早上好", "中午好", "下午好", "晚上好")
_THANKS_MESSAGES = ("谢谢", "感谢", "辛苦了", "多谢")
_IDENTITY_MESSAGES = ("你是谁", "你能做什么", "你能干什么", "你可以做什么", "介绍一下自己")
_PROFILE_QUERY_TERMS = ("健康档案", "个人资料", "我的资料", "我的档案", "个人信息")
_GENERIC_QUERY_TERMS = {
    "最近",
    "怎么",
    "怎么办",
    "为什么",
    "我的",
    "会不会",
    "是否",
    "影响",
    "情况",
    "问题",
    "介绍",
    "告诉",
}
_SOURCE_REQUEST_TERMS = ("来源", "出处", "参考文献")
_WEB_SEARCH_TERMS = _SOURCE_REQUEST_TERMS + (
    "最新",
    "近期",
    "指南",
    "官方",
    "政策",
    "联网",
    "网上",
    "搜索",
)
_PERSONAL_QUERY_TERMS = ("我的", "我最近", "我现在", "我这次", "我之前", "我服用", "我吃", "本人", "这份报告", "这份体检报告", "这份检查", "这张报告", "这张化验单", "这个报告", "报告里的", "这项指标", "这些指标", "我的结果", "最近一次报告", "最近的报告")
_FOLLOW_UP_TERMS = ("它", "他", "这个", "那个", "该药", "此药", "其", "上述", "刚才", "刚刚", "接着", "继续", "还有呢", "然后呢", "那呢")
_CITATION_PATTERN = re.compile(r"\[(E\d+)\]")


def _build_chinese_ngrams(fragment: str) -> list[str]:
    grams: list[str] = []
    length = len(fragment)
    max_size = min(4, length)
    for size in range(2, max_size + 1):
        for start in range(0, length - size + 1):
            grams.append(fragment[start : start + size])
    if length <= 4:
        grams.append(fragment)
    return grams


def _tokenize(text: str) -> list[str]:
    tokens: list[str] = []
    for match in _TERM_PATTERN.finditer(text.lower()):
        term = match.group(0)
        if re.fullmatch(r"[0-9a-zA-Z]+", term):
            if len(term) >= 2:
                tokens.append(term)
            continue
        tokens.extend(_build_chinese_ngrams(term))
    return tokens


def _score(query: str, content: str) -> float:
    query_tokens = Counter(_tokenize(query))
    if not query_tokens:
        return 0.0

    content_tokens = Counter(_tokenize(content))
    overlap = sum(min(count, content_tokens.get(token, 0)) for token, count in query_tokens.items())
    exact_bonus = sum(1.5 for token in query_tokens if len(token) >= 2 and token in content)
    return float(overlap + exact_bonus)


def _is_profile_query(message: str) -> bool:
    return any(term in message for term in _PROFILE_QUERY_TERMS)


def _is_personal_context_query(message: str, history: list[dict[str, str]]) -> bool:
    user_text = message
    if _is_follow_up(message, history):
        user_text = " ".join([str(item.get("content", "")) for item in history
                              if item.get("role") == "user"][-2:] + [message])
    terms = (*_PERSONAL_QUERY_TERMS, *_PROFILE_QUERY_TERMS, "我有", "我是不是", "我是否",
             "药箱", "藥箱", "库存", "过期", "剩多少", "就诊记录", "我的年龄",
             "最新报告", "最新的报告", "血糖是多少", "血压是多少")
    personal_text = re.sub(r'帮我|给我|为我|我想知道|我想了解', '', user_text)
    return any(term in user_text for term in terms) or any(
        pronoun in personal_text for pronoun in ('我', '本人', '家人')
    )


def _sanitize_history(history: list[dict[str, str]] | None) -> list[dict[str, str]]:
    clean_history = []
    for item in (history or [])[-12:]:
        role = item.get("role")
        content = _CITATION_PATTERN.sub("", str(item.get("content", ""))).strip()[:1600]
        if role in {"user", "assistant"} and content:
            clean_history.append({"role": role, "content": content})
    return clean_history


def _is_follow_up(message: str, history: list[dict[str, str]]) -> bool:
    return bool(history) and any(term in message for term in _FOLLOW_UP_TERMS)


def _conversation_context(history: list[dict[str, str]], message: str) -> str:
    if not history:
        return "本轮没有此前对话。"
    turns = "\n".join(
        f"{'用户' if item['role'] == 'user' else '助手'}：{item['content']}"
        for item in history[-6:]
    )
    if _is_follow_up(message, history):
        return (
            f"此前对话（按时间顺序）：\n{turns}\n"
            f"当前问题含有指代词。请优先将它解析为最近明确讨论的对象；若最近对象是药品，"
            f"就围绕同一药品回答，并在第一句明确点出药名。不要把用户输入中的无关单字、英文字符或错别字误当成新主题，"
            f"也不要在已有明确指代对象时反问用户对象是什么。若用户问该药用法用量，而证据没有说明书剂量，"
            f"明确说当前资料未提供经核实的用法用量，不得自行编造剂量。"
        )
    return f"此前对话（按时间顺序，仅用于理解本轮语境）：\n{turns}"


def _has_meaningful_overlap(message: str, chunk: RagChunk) -> bool:
    if _is_profile_query(message):
        return chunk.source_type == "profile"

    query_terms = {
        token
        for token in _tokenize(message)
        if len(token) >= 2 and token not in _GENERIC_QUERY_TERMS
    }
    if not query_terms:
        return False

    content_terms = set(_tokenize(f"{chunk.title} {chunk.content}"))
    overlap = query_terms & content_terms
    if len(overlap) >= 2:
        return True

    # A single exact medicine or named topic is sufficient; generic terms such
    # as "血压" alone must not expose unrelated personal or knowledge records.
    named_terms = {
        token
        for token in overlap
        if token in chunk.title or token in chunk.metadata.get("tags", [])
    }
    return len(named_terms) >= 1 and any(len(token) >= 3 for token in named_terms)


def _chunk_score(message: str, chunk: RagChunk) -> float:
    return _score(message, f"{chunk.title}；{chunk.content}")


def _filter_relevant_chunks(message: str, chunks: list[RagChunk]) -> list[RagChunk]:
    return [
        chunk
        for chunk in chunks
        if _chunk_score(message, chunk) >= settings.rag_min_score
        and _has_meaningful_overlap(message, chunk)
    ]


def _is_urgent(message: str) -> bool:
    from app.services.health.symptom_service import safety_states
    return any(state == 'present' for state in safety_states(message).values())


def _should_web_search(message: str) -> bool:
    if _is_personal_context_query(message, []) or _is_urgent(message):
        return False
    return any(term in message for term in _WEB_SEARCH_TERMS) or bool(re.search(
        r"\b(?:search|guidelines?|sources?|references?|latest|official|online)\b", message, re.IGNORECASE))


def _matches_social_message(message: str, candidates: tuple[str, ...]) -> bool:
    clean_message = re.sub(r"[，。！？、,.!?\s]", "", message).lower()
    return clean_message in candidates


def _is_social_message(message: str) -> bool:
    return any(_matches_social_message(message, candidates) for candidates in (
        _GREETING_MESSAGES, _THANKS_MESSAGES, _IDENTITY_MESSAGES,
    ))
