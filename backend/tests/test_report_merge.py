import asyncio
from io import BytesIO

import pytest
from starlette.datastructures import UploadFile

from app.api import upload
from app.db.models import UploadAssetORM
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import ReportORM
from app.schemas.models import ReportCreateRequest
from app.services.reports import report_service
from app.services.health.health_workflows import analyze_trends


def test_report_requires_confirmation_and_valid_date():
    with pytest.raises(ValueError, match="确认"):
        report_service.create_report(ReportCreateRequest(name="报告"), owner_id="owner")
    with pytest.raises(ValueError, match="报告时间"):
        report_service.create_report(ReportCreateRequest(name="报告", confirmed=True, reportTime="bad"), owner_id="owner")


def test_confirmed_photo_report_preserves_fields_and_supports_trends(monkeypatch):
    engine = create_engine("sqlite://")
    from app.db.session import Base
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    with sessions() as session:
        session.add(UploadAssetORM(id='test.jpg', owner_id='owner', filename='test.jpg', url='/api/upload/assets/test.jpg', size=4, content_type='image/jpeg'))
        session.commit()
    monkeypatch.setattr(report_service, "SessionLocal", sessions)
    payload = ReportCreateRequest(
        name="报告", confirmed=True, reportTime="2026-10-29 12:00",
        images=[{"name": "报告图片", "url": "/api/upload/assets/test.jpg"}],
        ocr={"fields": [{"label": "指标", "value": "1.23", "unit": "mg/L"}]},
    )
    result = report_service.create_report(payload, owner_id="owner")
    from app.db.models import MedicalRecordORM, MedicalRecordItemORM
    from app.repositories.health_repository import _record_to_schema
    with sessions() as session:
        record = session.get(MedicalRecordORM, result['recordId'])
        records = [_record_to_schema(record, list(session.scalars(select(MedicalRecordItemORM)
            .where(MedicalRecordItemORM.record_id == record.id))))]
    assert records[0].date == "2026-10-29"
    assert records[0].status == "已确认"
    assert analyze_trends(records)["trends"][0]["points"][0]["value"] == "1.23"
    with sessions() as session:
        report = session.scalar(select(ReportORM))
        assert report.record_id == result['recordId']
        assert "/api/upload/assets/test.jpg" in report.images
    engine.dispose()


def test_report_attachment_upload_persists_asset(monkeypatch, tmp_path):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    from app.db.session import Base
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine)
    monkeypatch.setattr(upload, "SessionLocal", sessions)
    monkeypatch.setattr(upload.settings, "upload_dir", str(tmp_path))
    file = UploadFile(filename="report.txt", file=BytesIO(b"test report"))
    from app.schemas.models import UserProfile
    result = asyncio.run(upload.upload_report_file(file, user=UserProfile(id="upload-owner")))
    assert result["url"].startswith("/api/upload/assets/")
    assert (tmp_path / result["filename"]).read_bytes() == b"test report"
    with sessions() as session:
        asset = session.scalar(select(UploadAssetORM))
        assert asset.url == result["url"]
        assert asset.size == 11
    engine.dispose()
