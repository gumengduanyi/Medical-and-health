"""Persist owned medicine photos while preserving the private asset URL contract."""
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.models import UploadAssetORM
from app.services.platform.upload_service import MAX_IMAGE_SIZE, detect_image_type


def asset_image_path(filename: str) -> Path | None:
    if Path(filename).name != filename:
        return None
    for directory in (settings.upload_dir, settings.ocr_output_dir):
        root = Path(directory).resolve()
        path = (root / filename).resolve()
        if path.parent == root and path.is_file():
            return path
    return None


def read_image_content(path: Path) -> bytes:
    with path.open("rb") as stream:
        content = stream.read(MAX_IMAGE_SIZE + 1)
    if not content or len(content) > MAX_IMAGE_SIZE or detect_image_type(content) is None:
        raise HTTPException(400, "药品图片无效或超过 15MB，请重新上传")
    return content


def persist_medicine_image(session: Session, owner_id: str, image_url: str) -> str:
    if not image_url:
        return ""
    parsed = urlsplit(image_url)
    prefix = f"{settings.api_prefix}/upload/assets/"
    filename = parsed.path.removeprefix(prefix)
    if (not parsed.path.startswith(prefix) or not filename or Path(filename).name != filename
            or parsed.query or parsed.fragment):
        raise HTTPException(400, "请先上传药品图片，再保存药品")
    asset = session.scalar(select(UploadAssetORM).where(
        UploadAssetORM.owner_id == owner_id, UploadAssetORM.filename == filename))
    if asset is None or not asset.content_type.startswith("image/"):
        raise HTTPException(400, "药品图片不存在或不属于当前档案，请重新上传")
    if asset.content is None:
        path = asset_image_path(filename)
        if path is None:
            raise HTTPException(400, "药品图片文件不存在，请重新上传")
        asset.content = read_image_content(path)
    return prefix + filename
