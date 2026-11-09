from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select

from app.core.config import settings
from app.db.models import UploadAssetORM
from app.db.session import SessionLocal
from app.schemas.models import UserProfile
from app.services.auth_service import get_current_user
from app.services.upload_service import save_document, save_image

router = APIRouter(prefix="/upload", tags=["upload"])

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
    if asset is None:
        raise HTTPException(status_code=404, detail="文件不存在")
    root = Path(settings.upload_dir).resolve()
    path = (root / safe_name).resolve()
    if path.parent != root or not path.is_file():
        raise HTTPException(status_code=404, detail="文件不存在")
    inline = asset.content_type.startswith("image/")
    return FileResponse(path, media_type=asset.content_type,
                        filename=asset.filename, content_disposition_type="inline" if inline else "attachment")


@router.post("/photo")
async def upload_photo(file: UploadFile = File(...), user: UserProfile = Depends(get_current_user)):
    info = await save_image(file)
    with SessionLocal() as session:
        session.add(
            UploadAssetORM(
                id=info["filename"],
                owner_id=user.id,
                filename=info["filename"],
                url=info["url"],
                size=info["size"],
                content_type=info["contentType"],
            )
        )
        session.commit()
    return info


@router.post("/file")
async def upload_report_file(file: UploadFile = File(...), user: UserProfile = Depends(get_current_user)):
    info = await save_document(file)
    with SessionLocal() as session:
        session.add(
            UploadAssetORM(
                id=info["filename"],
                owner_id=user.id,
                filename=info["filename"],
                url=info["url"],
                size=info["size"],
                content_type=info["contentType"],
            )
        )
        session.commit()
    return info
