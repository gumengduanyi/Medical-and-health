from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db.models import MedicalRecordItemORM, MedicalRecordORM, ReportORM


class ReportRepository:
    def __init__(self, session: Session):
        self.session = session

    def list_owned(self, owner_id: str, report_id: str | None = None) -> list[ReportORM]:
        query = select(ReportORM).where(ReportORM.owner_id == owner_id)
        if report_id is not None:
            query = query.where(ReportORM.id == report_id)
        return list(self.session.scalars(query.order_by(ReportORM.report_date.desc(), ReportORM.id.desc())))

    def get_owned(self, owner_id: str, report_id: str) -> ReportORM | None:
        return self.session.scalar(select(ReportORM).where(
            ReportORM.id == report_id, ReportORM.owner_id == owner_id).with_for_update())

    def records(self, owner_id: str, record_ids: list[str]) -> dict[str, MedicalRecordORM]:
        return {row.id: row for row in self.session.scalars(select(MedicalRecordORM).where(
            MedicalRecordORM.owner_id == owner_id, MedicalRecordORM.id.in_(record_ids)))} if record_ids else {}

    def items(self, record_ids: list[str]) -> list[MedicalRecordItemORM]:
        return list(self.session.scalars(select(MedicalRecordItemORM).where(
            MedicalRecordItemORM.record_id.in_(record_ids)).order_by(
            MedicalRecordItemORM.record_id, MedicalRecordItemORM.position))) if record_ids else []

    def delete_items(self, record_id: str) -> None:
        self.session.execute(delete(MedicalRecordItemORM).where(MedicalRecordItemORM.record_id == record_id))
