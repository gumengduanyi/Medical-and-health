from __future__ import annotations

import json
import logging
import re
import time
from collections import Counter
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from threading import Lock
from urllib import parse, request

from app.core.config import settings
from app.schemas.models import RagSource


_LOCAL_HTTP_OPENER = request.build_opener(request.ProxyHandler({}))
logger = logging.getLogger(__name__)
_STATE_LOCK = Lock()
_COUNTS: Counter = Counter()
_ENGINE_COUNTS: Counter = Counter()
_FAILURES = 0
_RETRY_AT = 0.0
_KNOWN_ENGINES = frozenset({"360search", "sogou", "quark", "google cse", "google", "bing", "baidu",
                            "brave", "duckduckgo", "wikidata", "yahoo", "mwmbl", "qwant"})


class SearchResults(list[RagSource]):
    def __init__(self, sources=(), *, status: str = "empty", engine_errors=()):
        super().__init__(sources)
        self.status = status
        self.engine_errors = tuple(engine_errors)


def metrics() -> list[str]:
    with _STATE_LOCK:
        lines = ['# TYPE health_search_requests_total counter', '# TYPE health_search_engine_events_total counter']
        lines.extend(f'health_search_requests_total{{status="{status}"}} {count}'
                     for status, count in sorted(_COUNTS.items()))
        lines.extend(f'health_search_engine_events_total{{engine="{engine}",outcome="{outcome}"}} {count}'
                     for (engine, outcome), count in sorted(_ENGINE_COUNTS.items()))
    return lines


def _completed(result: SearchResults, *, update_circuit: bool = True) -> SearchResults:
    global _FAILURES, _RETRY_AT
    with _STATE_LOCK:
        _COUNTS[result.status] += 1
        if update_circuit and result.status == "unavailable" and not result.engine_errors:
            _FAILURES += 1
            if _FAILURES >= 3:
                _RETRY_AT = time.monotonic() + 15
        elif update_circuit and (result.status in ("ready", "partial", "empty") or result.engine_errors):
            _FAILURES = 0
            _RETRY_AT = 0.0
        for engine, _ in result.engine_errors:
            _ENGINE_COUNTS[(engine if engine in _KNOWN_ENGINES else "other", "error")] += 1
        responding = {engine for source in result for engine in source.metadata.get("engine", "").split(",") if engine}
        for engine in responding:
            _ENGINE_COUNTS[(engine if engine in _KNOWN_ENGINES else "other", "results")] += 1
    return result


def _source_date(value: object) -> str | None:
    if not isinstance(value, str) or not value.strip() or value.strip().casefold() in {"none", "null", "unknown"}:
        return None
    value = value.strip()
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            parsed = parsedate_to_datetime(value)
        except (TypeError, ValueError, OverflowError):
            return None
    return parsed.isoformat()


def _trusted_domains() -> set[str]:
    return {
        item.strip().lower()
        for item in settings.web_search_domains.split(",")
        if item.strip()
    }


def _is_trusted_url(url: str) -> bool:
    hostname = parse.urlparse(url).hostname or ""
    hostname = hostname.lower().removeprefix("www.")
    return any(hostname == domain or hostname.endswith(f".{domain}") for domain in _trusted_domains())


def _search_query(message: str) -> str:
    # Do not send profile identifiers or conversational filler to an external service.
    query = message.strip()
    for marker in ("我的", "我现在", "我最近", "我个人", "帮我"):
        query = query.replace(marker, "")
    return " ".join(query.split())[:240]


def _search_mwmbl(query: str) -> SearchResults:
    from app.services.ai.ai_planner import check_budget
    url = "https://api.mwmbl.org/api/v1/search/?" + parse.urlencode({"s": query})
    req = request.Request(url, headers={"Accept": "application/json", "User-Agent": "HealthAssistant/1.0"})
    try:
        with _LOCAL_HTTP_OPENER.open(req, timeout=check_budget(timeout=settings.web_search_timeout_seconds)) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (OSError, ValueError) as exc:
        logger.warning("Mwmbl search unavailable (%s)", type(exc).__name__)
        return _completed(SearchResults(status="unavailable", engine_errors=(("mwmbl", type(exc).__name__),)),
                          update_circuit=False)
    if not isinstance(payload, list):
        logger.warning("Mwmbl search returned an invalid result envelope")
        return _completed(SearchResults(status="unavailable", engine_errors=(("mwmbl", "invalid_response"),)),
                          update_circuit=False)
    results = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        title, extract = item.get("title"), item.get("extract")
        if not isinstance(title, list) or not isinstance(extract, list):
            continue
        results.append({
            "url": item.get("url"), "engines": ["mwmbl"],
            "title": "".join(part["value"] for part in title
                             if isinstance(part, dict) and isinstance(part.get("value"), str)),
            "content": "".join(part["value"] for part in extract
                               if isinstance(part, dict) and isinstance(part.get("value"), str)),
        })
    return _completed(_format_results(results, []), update_circuit=False)


def search(message: str) -> SearchResults:
    if not settings.web_search_enabled:
        return _completed(SearchResults(status="disabled"))

    query = _search_query(message)
    if not query:
        return _completed(SearchResults())

    if not re.search(r"[\u4e00-\u9fff]", query):
        return _search_mwmbl(query)

    with _STATE_LOCK:
        if time.monotonic() < _RETRY_AT:
            _COUNTS["circuit_open"] += 1
            logger.warning("Public search temporarily paused after repeated upstream failures")
            return SearchResults(status="unavailable")

    parameters = {
        "q": query,
        "format": "json",
        "language": "zh-CN",
    }
    params = parse.urlencode(parameters)
    url = f"{settings.web_search_url.rstrip('?')}&{params}" if "?" in settings.web_search_url else f"{settings.web_search_url}?{params}"
    req = request.Request(url, headers={"Accept": "application/json", "User-Agent": "HealthAssistant/1.0"})

    from app.services.ai.ai_planner import check_budget
    timeout = check_budget(timeout=settings.web_search_timeout_seconds)
    try:
        with _LOCAL_HTTP_OPENER.open(req, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (OSError, ValueError) as exc:
        logger.warning('Public search unavailable (%s)', type(exc).__name__)
        return _completed(SearchResults(status="unavailable"))

    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        logger.warning("Public search returned an invalid result envelope")
        return _completed(SearchResults(status="unavailable"))
    results = payload["results"]
    errors = payload.get("unresponsive_engines", [])
    errors = [(item[0][:60], item[1][:100]) for item in errors
              if isinstance(item, (list, tuple)) and len(item) == 2
              and all(isinstance(part, str) for part in item)][:20] if isinstance(errors, list) else []
    if errors:
        logger.warning("Public search engines degraded: %s", errors)
    return _completed(_format_results(results, errors))


def _format_results(results: list, errors: list[tuple[str, str]]) -> SearchResults:
    retrieved_at = datetime.now(timezone.utc).isoformat()
    sources: list[RagSource] = []
    seen: set[str] = set()
    for index, item in enumerate(results):
        if not isinstance(item, dict):
            continue
        result_url, title, excerpt = (item.get(key) for key in ("url", "title", "content"))
        if not all(isinstance(value, str) for value in (result_url, title, excerpt)):
            continue
        result_url, title, excerpt = result_url.strip(), title.strip(), excerpt.strip()
        if not result_url or not title or not excerpt:
            continue
        try:
            parsed_url = parse.urlsplit(result_url)
            if parsed_url.scheme not in ("https", "http") or not parsed_url.hostname or parsed_url.username or parsed_url.password:
                continue
        except ValueError:
            continue
        canonical_url = parse.urlunsplit(parsed_url._replace(fragment=""))
        if canonical_url in seen:
            continue
        seen.add(canonical_url)
        if parsed_url.hostname in {"ai.so.com", "page.sm.cn"}:
            continue
        trusted = _is_trusted_url(result_url)
        sources.append(
            RagSource(
                id=f"web_{index}",
                title=title[:300],
                source_type="web",
                excerpt=excerpt[:500],
                score=1.0 if trusted else 0.5,
                metadata={
                    "url": canonical_url,
                    "domain": parse.urlparse(result_url).hostname or "",
                    "trusted_domain": trusted,
                    "published_at": _source_date(item.get("publishedDate")) or _source_date(item.get("pubdate")),
                    "updated_at": _source_date(item.get("modifiedDate")),
                    "retrieved_at": retrieved_at,
                    "content_kind": "search_snippet",
                    "currentness_verified": False,
                    "official_source_verified": False,
                    "engine": ",".join(engine for engine in item.get("engines", []) if isinstance(engine, str))
                    if isinstance(item.get("engines"), list) else "",
                },
            )
        )

    sources = sorted(sources, key=lambda source: source.score, reverse=True)[: settings.web_search_max_results]
    return SearchResults(sources, status=("partial" if sources else "unavailable") if errors
                         else ("ready" if sources else "empty"), engine_errors=errors)