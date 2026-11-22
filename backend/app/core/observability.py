"""Request logging and bounded, process-local Prometheus HTTP measurements."""
from collections import defaultdict
from contextvars import ContextVar
from datetime import datetime, timezone
import json
import logging
from threading import Lock
import time
from uuid import uuid4

TRACE_ID = ContextVar("trace_id", default="")
LOCK = Lock()
HTTP_COUNTS = defaultdict(int)
HTTP_SECONDS = defaultdict(float)
HTTP_BUCKETS = defaultdict(int)
BUCKETS = (0.1, 0.5, 1, 5, 15, 60, 180, 600)
logger = logging.getLogger(__name__)


class JsonFormatter(logging.Formatter):
    def format(self, record):
        payload = {"timestamp": datetime.now(timezone.utc).isoformat(), "level": record.levelname,
                   "logger": record.name, "trace_id": TRACE_ID.get(), "message": record.getMessage()}
        if record.exc_info:
            # Exception strings can contain SQL parameters, URLs, tokens or health records.
            payload["error_type"] = record.exc_info[0].__name__
        return json.dumps(payload, ensure_ascii=False)


def configure_logging():
    from app.core.config import settings
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter() if settings.log_json else logging.Formatter("%(levelname)s %(name)s %(message)s"))
    root = logging.getLogger()
    root.setLevel(settings.log_level.upper())
    for existing in list(root.handlers):
        if getattr(existing, "health_assistant_handler", False):
            root.removeHandler(existing)
    handler.health_assistant_handler = True
    root.addHandler(handler)


class RequestTelemetry:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        trace_id = uuid4().hex
        token = TRACE_ID.set(trace_id)
        started = time.monotonic()
        status = 500

        async def send_response(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message.setdefault("headers", []).append((b"x-request-id", trace_id.encode()))
            await send(message)

        try:
            await self.app(scope, receive, send_response)
        finally:
            elapsed = time.monotonic() - started
            matched_route = scope.get("route")
            route = getattr(matched_route, "path", "unmatched")
            if getattr(matched_route, "name", "") != "metrics":
                method = scope["method"] if scope["method"] in {"GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"} else "OTHER"
                labels = (method, route, status)
                with LOCK:
                    HTTP_COUNTS[labels] += 1
                    HTTP_SECONDS[labels] += elapsed
                    for bound in BUCKETS:
                        if elapsed <= bound:
                            HTTP_BUCKETS[(*labels, bound)] += 1
                logger.info("http_request method=%s route=%s status=%d elapsed_ms=%.1f", method, route, status, elapsed * 1000)
            TRACE_ID.reset(token)


def http_metrics():
    lines = ["# TYPE health_http_requests_total counter", "# TYPE health_http_request_duration_seconds histogram"]
    with LOCK:
        for (method, route, status), count in sorted(HTTP_COUNTS.items()):
            labels = f'method={json.dumps(method)},route={json.dumps(route)},status="{status}"'
            lines.append(f"health_http_requests_total{{{labels}}} {count}")
            lines.append(f"health_http_request_duration_seconds_count{{{labels}}} {count}")
            lines.append(f"health_http_request_duration_seconds_sum{{{labels}}} {HTTP_SECONDS[(method, route, status)]:.6f}")
            for bound in BUCKETS:
                lines.append(f'health_http_request_duration_seconds_bucket{{{labels},le="{bound}"}} {HTTP_BUCKETS[(method, route, status, bound)]}')
            lines.append(f'health_http_request_duration_seconds_bucket{{{labels},le="+Inf"}} {count}')
    return lines
