import json
from datetime import datetime
from uuid import uuid4

from sqlalchemy import select

from app.db.models import MedicalRecordItemORM, MedicalRecordORM, ReportORM
from app.db.session import SessionLocal
from app.schemas.models import MedicalRecord, MedicalRecordItem, ReportCreateRequest, ReportListItem
from app.services import data_store


def _build_record_items(payload: ReportCreateRequest) -> list[MedicalRecordItem]:
    items: list[MedicalRecordItem] = []
    for position, field in enumerate(payload.ocr.fields):
        if not isinstance(field, dict):
            continue
        label = str(field.get("label") or field.get("name") or "").strip()
        if not label:
            continue
        items.append(
            MedicalRecordItem(
                position=position,
                label=label,
                value=str(field.get("value") or ""),
                unit=str(field.get("unit") or ""),
                reference=str(field.get("reference") or ""),
                status=str(field.get("status") or "normal"),
            )
        )
    return items


def _validate_owned_attachments(payload: ReportCreateRequest, owner_id: str) -> None:
    from pathlib import PurePosixPath
    from urllib.parse import urlsplit
    from app.core.config import settings

    urls = [item.url for item in [*payload.images, *payload.files] if item.url]
    if payload.ocr.stored_file:
        urls.append(payload.ocr.stored_file)
    filenames = []
    for url in urls:
        parsed = urlsplit(url)
        path = PurePosixPath(parsed.path if parsed.scheme else url.split("?", 1)[0])
        prefix = f"{settings.api_prefix}/upload/assets/"
        if not path.as_posix().startswith(prefix):
            raise ValueError("报告附件必须先上传到当前账号的文件区")
        filename = path.name
        if not filename or filename in {".", ".."} or parsed.query or parsed.fragment:
            raise ValueError("报告附件地址无效")
        filenames.append(filename)
    if not filenames:
        return
    from app.db.models import UploadAssetORM
    with SessionLocal() as session:
        owned = set(session.scalars(select(UploadAssetORM.filename).where(
            UploadAssetORM.owner_id == owner_id,
            UploadAssetORM.filename.in_(filenames),
        )).all())
    if len(owned) != len(set(filenames)):
        raise ValueError("报告附件不存在或不属于当前账号，请重新上传")


def create_report(payload: ReportCreateRequest, owner_id: str = "") -> dict[str, str]:
    if not owner_id:
        raise ValueError("保存报告需要已登录用户")
    _validate_owned_attachments(payload, owner_id)
    if not payload.confirmed:
        raise ValueError("请核对报告资料后再确认归档")
    try:
        report_date = datetime.fromisoformat(payload.report_time).date().isoformat()
    except ValueError as exc:
        raise ValueError("请按报告填写有效的报告时间") from exc
    report_id = f"report_{uuid4().hex}"
    record = data_store.create_record(
        MedicalRecord(
            owner_id=owner_id,
            title=payload.name,
            date=report_date,
            status="已确认",
            content=payload.remark,
            items=_build_record_items(payload),
        ),
        owner_id=owner_id,
    )

    with SessionLocal() as session:
        session.add(
            ReportORM(
                id=report_id,
                owner_id=owner_id,
                name=payload.name,
                category=payload.category,
                entry_time=payload.entry_time,
                report_time=payload.report_time,
                remark=payload.remark,
                images=json.dumps([item.model_dump() for item in payload.images], ensure_ascii=False),
                files=json.dumps([item.model_dump() for item in payload.files], ensure_ascii=False),
                stored_file=payload.ocr.stored_file,
                output_dir=payload.ocr.output_dir,
                record_id=record.id,
            )
        )
        session.commit()

    return {"id": report_id, "recordId": record.id, "message": "报告已保存"}


def list_reports(owner_id: str) -> list[ReportListItem]:
    if not owner_id:
        return []
    with SessionLocal() as session:
        reports = session.query(ReportORM).filter_by(owner_id=owner_id).order_by(ReportORM.report_time.desc(), ReportORM.id.desc()).all()
        record_ids = [item.record_id for item in reports if item.record_id]
        item_rows = session.query(MedicalRecordItemORM).filter(
            MedicalRecordItemORM.record_id.in_(record_ids)
        ).order_by(MedicalRecordItemORM.record_id, MedicalRecordItemORM.position).all() if record_ids else []
        record_rows = {row.id: row for row in session.query(MedicalRecordORM).filter(
            MedicalRecordORM.owner_id == owner_id, MedicalRecordORM.id.in_(record_ids)
        ).all()} if record_ids else {}
        items_by_record: dict[str, list[MedicalRecordItemORM]] = {}
        for item in item_rows:
            items_by_record.setdefault(item.record_id, []).append(item)
        return [_report_to_schema(report, record_rows.get(report.record_id), items_by_record.get(report.record_id, []))
                for report in reports]


def _report_to_schema(report: ReportORM, record: MedicalRecordORM | None, items: list[MedicalRecordItemORM]) -> ReportListItem:
    return ReportListItem(
        id=report.id,
        recordId=report.record_id,
        name=report.name,
        category=report.category,
        entryTime=report.entry_time,
        reportTime=report.report_time,
        remark=report.remark,
        images=json.loads(report.images or "[]"),
        files=json.loads(report.files or "[]"),
        storedFile=report.stored_file,
        outputDir=report.output_dir,
        status=record.status if record else "已归档",
        items=[{
            "id": item.id,
            "position": item.position,
            "label": item.label,
            "value": item.value,
            "unit": item.unit,
            "reference": item.reference,
            "status": item.status,
        } for item in items],
    )


def get_report(report_id: str, owner_id: str) -> ReportListItem | None:
    return next((report for report in list_reports(owner_id) if report.id == report_id), None)


def update_report(report_id: str, payload: ReportCreateRequest, owner_id: str) -> ReportListItem | None:
    if not owner_id:
        raise ValueError("更新报告需要已登录用户")
    _validate_owned_attachments(payload, owner_id)
    if not payload.confirmed:
        raise ValueError("请核对报告资料后再确认归档")
    try:
        report_date = datetime.fromisoformat(payload.report_time).date().isoformat()
    except ValueError as exc:
        raise ValueError("请按报告填写有效的报告时间") from exc
    with SessionLocal() as session:
        report = session.query(ReportORM).filter_by(id=report_id, owner_id=owner_id).first()
        if report is None:
            return None
        record = session.query(MedicalRecordORM).filter_by(id=report.record_id, owner_id=owner_id).first()
        report.name = payload.name.strip()
        report.category = payload.category
        report.entry_time = payload.entry_time
        report.report_time = payload.report_time
        report.remark = payload.remark
        report.images = json.dumps([item.model_dump() for item in payload.images], ensure_ascii=False)
        report.files = json.dumps([item.model_dump() for item in payload.files], ensure_ascii=False)
        report.stored_file = payload.ocr.stored_file
        report.output_dir = payload.ocr.output_dir
        items: list[MedicalRecordItemORM] = []
        if record:
            record.title = payload.name.strip()
            record.date = report_date
            record.content = payload.remark
            session.query(MedicalRecordItemORM).filter_by(record_id=record.id).delete(synchronize_session=False)
            for position, item in enumerate(_build_record_items(payload)):
                row = MedicalRecordItemORM(id=item.id or f"record_item_{uuid4().hex}", record_id=record.id,
                    position=position, label=item.label, value=item.value, unit=item.unit,
                    reference=item.reference, status=item.status)
                session.add(row)
                items.append(row)
        session.commit()
        session.refresh(report)
        return _report_to_schema(report, record, items)


def export_report(report_id: str, owner_id: str) -> tuple[str, bytes] | None:
    from app.services.report_export import build_report_workbook

    report = get_report(report_id, owner_id)
    if report is None:
        return None
    return report.name, build_report_workbook(report)


def delete_report(report_id: str, owner_id: str) -> bool:
    with SessionLocal() as session:
        report = session.query(ReportORM).filter_by(id=report_id, owner_id=owner_id).first()
        if report is None:
            return False
        record_id = report.record_id
        session.delete(report)
        record = session.query(MedicalRecordORM).filter_by(id=record_id, owner_id=owner_id).first() if record_id else None
        if record:
            session.query(MedicalRecordItemORM).filter_by(record_id=record_id).delete(synchronize_session=False)
            session.delete(record)
        session.commit()
        return True
