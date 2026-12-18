from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from app.core.config import settings
from app.core.rate_limit import limit_upload
from app.db.models import UploadAssetORM
from app.db.session import SessionLocal
from app.schemas.models import UserProfile
from app.services.auth.auth_service import get_current_user
from app.services.platform.upload_service import save_document, save_image
from app.services.platform.medicine_images import asset_image_path

from app.api.member_context import member_context
router = APIRouter(prefix="/upload", tags=["upload"], dependencies=[Depends(member_context)])

@router.get("/assets/{filename}")
def download_asset(filename: str, user: UserProfile = Depends(get_current_user)):
    safe_name = Path(filename).name
    if safe_name != filename:
        raise HTTPException(status_code=404, detail="文件不存在")
    with SessionLocal() as session:
        asset = session.scalar(select(UploadAssetORM).where(
            UploadAssetORM.filename == safe_name,
            UploadAssetORM.owner_id == user.id,
        ))
        if asset is not None and asset.content is not None:
            return Response(content=asset.content, media_type=asset.content_type,
                            headers={"Cache-Control": "private, no-store"})
    if asset is None:
        raise HTTPException(status_code=404, detail="文件不存在")
    root = Path(settings.upload_dir).resolve()
    path = (root / safe_name).resolve()
    if asset.content_type.startswith("image/") and not path.is_file():
        path = asset_image_path(safe_name)
    if path is None or not path.is_file() or (path.parent != root and path.parent != Path(settings.ocr_output_dir).resolve()):
        raise HTTPException(status_code=404, detail="文件不存在")
    inline = asset.content_type.startswith("image/")
    return FileResponse(path, media_type=asset.content_type,
                        filename=asset.filename, content_disposition_type="inline" if inline else "attachment")


@router.post("/photo", dependencies=[Depends(limit_upload)])
async def upload_photo(file: UploadFile = File(...), user: UserProfile = Depends(get_current_user)):
    info = await save_image(file)
    await run_in_threadpool(_register_asset, info, user.id)
    return info


def _register_asset(info: dict, owner_id: str) -> None:
    with SessionLocal() as session:
        session.add(
            UploadAssetORM(
                id=info["filename"],
                owner_id=owner_id,
                filename=info["filename"],
                url=info["url"],
                size=info["size"],
                content_type=info["contentType"],
            )
        )
        session.commit()


@router.post("/file", dependencies=[Depends(limit_upload)])
async def upload_report_file(file: UploadFile = File(...), user: UserProfile = Depends(get_current_user)):
    info = await save_document(file)
    await run_in_threadpool(_register_asset, info, user.id)
    return info
