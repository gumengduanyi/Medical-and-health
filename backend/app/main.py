from contextlib import asynccontextmanager

from app.services.leaflet_browser import _BAIKE_BROWSER


@asynccontextmanager
async def lifespan(app):
    yield
    _BAIKE_BROWSER.close()

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.api.router import api_router
from app.core.config import settings

app = FastAPI(title=settings.app_name, lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix=settings.api_prefix)


@app.get("/")
def root():
    return {
        "message": settings.app_name,
        "docs": "/docs",
        "api": settings.api_prefix,
    }
