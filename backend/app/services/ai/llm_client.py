"""Structured local generation; embeddings keep their separate Ollama endpoint."""
from __future__ import annotations

import json
from urllib import request

from app.core.config import settings


OPENER = request.build_opener(request.ProxyHandler({}))


class LlmResponseError(ValueError):
    pass


def chat(
    messages: list[dict[str, str]], *, model: str, schema: dict,
    timeout: float, temperature: float = 0, top_p: float = 0.6,
    max_tokens: int = 700,
) -> str:
    from app.services.ai.ai_planner import check_budget

    if settings.local_llm_provider == "llama_cpp" and not settings.local_llm_chat_base_url.strip():
        raise LlmResponseError("llama.cpp requires LOCAL_LLM_CHAT_BASE_URL")
    base_url = (settings.local_llm_chat_base_url or settings.local_llm_base_url).rstrip("/")
    if settings.local_llm_provider == "llama_cpp":
        base_url = base_url.removesuffix("/v1")
        url = base_url + "/v1/chat/completions"
        payload = {
            "model": model, "messages": messages, "stream": False,
            "temperature": temperature, "top_p": top_p, "max_tokens": max_tokens,
            "response_format": {"type": "json_schema", "json_schema": {
                "name": "structured_reply", "strict": True, "schema": schema,
            }},
        }
    else:
        url = base_url + "/api/chat"
        payload = {
            "model": model, "messages": messages, "stream": False, "keep_alive": "10m",
            "format": schema,
            "options": {"temperature": temperature, "top_p": top_p, "num_predict": max_tokens},
        }
        if model.split(":", 1)[0].casefold() == "qwen3":
            payload["think"] = False
    headers = {"Content-Type": "application/json"}
    if settings.local_llm_provider == "llama_cpp" and settings.local_llm_api_key.get_secret_value():
        headers["Authorization"] = "Bearer " + settings.local_llm_api_key.get_secret_value()
    req = request.Request(url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                          headers=headers, method="POST")
    with OPENER.open(req, timeout=check_budget(timeout=timeout)) as response:
        result = json.loads(response.read().decode("utf-8"))
    if not isinstance(result, dict) or "error" in result:
        raise LlmResponseError("Local model returned an invalid response envelope")
    if settings.local_llm_provider == "llama_cpp":
        choices = result.get("choices")
        if (not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict)
                or choices[0].get("finish_reason") != "stop"):
            raise LlmResponseError("Local model output was truncated or did not finish normally")
        message = choices[0].get("message")
    else:
        if result.get("done") is False or result.get("done_reason") not in (None, "stop"):
            raise LlmResponseError("Local model output was truncated or did not finish normally")
        message = result.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str) or not content.strip():
        raise LlmResponseError("Local model did not return assistant content")
    try:
        structured = json.loads(content)
    except json.JSONDecodeError as exc:
        raise LlmResponseError("Local model returned invalid structured JSON") from exc
    if not isinstance(structured, dict):
        raise LlmResponseError("Local model did not return a structured object")
    return content
