from fastapi import APIRouter

from app.api.ai import router as ai_router
from app.api.auth import router as auth_router
from app.api.health import router as health_router
from app.api.members import router as members_router
from app.api.leaflets import router as leaflets_router
from app.api.medicines import router as medicines_router
from app.api.notifications import router as notifications_router
from app.api.ocr import router as ocr_router
from app.api.ping import router as ping_router
from app.api.reports import router as reports_router
from app.api.upload import router as upload_router
from app.api.visits import router as visits_router
from app.api.metrics import router as metrics_router
from app.api.admin import router as admin_router  # 管理员路由

from app.api.workflows import router as workflows_router

api_router = APIRouter()
api_router.include_router(workflows_router)
api_router.include_router(ping_router)
api_router.include_router(auth_router)
api_router.include_router(health_router)
api_router.include_router(members_router)
api_router.include_router(leaflets_router)
api_router.include_router(medicines_router)
api_router.include_router(notifications_router)
api_router.include_router(ocr_router)
api_router.include_router(reports_router)
api_router.include_router(visits_router)
api_router.include_router(ai_router)
api_router.include_router(upload_router)
api_router.include_router(metrics_router)
api_router.include_router(admin_router)  # 注册管理员路由

versioned_router = APIRouter(prefix="/v1")
versioned_router.include_router(api_router)
api_router.include_router(versioned_router)
