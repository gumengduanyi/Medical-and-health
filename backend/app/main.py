from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool

from app.core.config import settings
from app.core.observability import RequestTelemetry, configure_logging
from app.api.router import api_router
from app.services.leaflets.leaflet_browser import _BAIKE_BROWSER
from app.services.ocr.ocr_process import start_ocr_workers
from app.services.ocr.ocr_service import shutdown_scan_job_worker, start_scan_job_worker


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.validate_runtime()
    configure_logging()
    try:
        if settings.ocr_worker_enabled:
            await run_in_threadpool(start_ocr_workers)
            await run_in_threadpool(start_scan_job_worker)
        yield
    finally:
        try:
            if settings.ocr_worker_enabled:
                await run_in_threadpool(shutdown_scan_job_worker)
        finally:
            await run_in_threadpool(_BAIKE_BROWSER.close)


app = FastAPI(title=settings.app_name, lifespan=lifespan)
app.add_middleware(RequestTelemetry)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=bool(settings.cors_origin_list) and "*" not in settings.cors_origin_list,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Health-Member"],
    expose_headers=["X-Request-ID", "Retry-After"],
)
app.include_router(api_router, prefix=settings.api_prefix)


@app.get("/")
def root():
    return {"message": settings.app_name, "docs": "/docs", "api": settings.api_prefix,
            "versioned_api": settings.api_prefix + "/v1"}
