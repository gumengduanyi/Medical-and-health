from uuid import uuid4

from app.db.models import VisitRecordORM
from app.db.session import SessionLocal
from app.repositories.visit_repository import VisitRepository
from app.schemas.models import VisitRecord, VisitRecordWrite


def _to_schema(row: VisitRecordORM) -> VisitRecord:
    return VisitRecord(
        id=row.id,
        visitDate=row.visit_date,
        hospital=row.hospital,
        department=row.department,
        diagnosis=row.diagnosis,
        symptoms=row.symptoms,
        advice=row.advice,
        medications=row.medications,
        notes=row.notes,
        createdAt=row.created_at.isoformat() if row.created_at else "",
    )


def list_visits(owner_id: str) -> list[VisitRecord]:
    with SessionLocal() as session:
        rows = VisitRepository(session).list_owned(owner_id)
        return [_to_schema(row) for row in rows]


def get_visit(visit_id: str, owner_id: str) -> VisitRecord | None:
    with SessionLocal() as session:
        row = VisitRepository(session).get_owned(owner_id, visit_id)
        return _to_schema(row) if row else None


def create_visit(payload: VisitRecordWrite, owner_id: str) -> VisitRecord:
    row = VisitRecordORM(id=f"visit_{uuid4().hex}", owner_id=owner_id, **payload.model_dump())
    with SessionLocal() as session:
        session.add(row)
        session.commit()
        session.refresh(row)
        return _to_schema(row)


def update_visit(visit_id: str, payload: VisitRecordWrite, owner_id: str) -> VisitRecord | None:
    with SessionLocal() as session:
        row = VisitRepository(session).get_owned(owner_id, visit_id, lock=True)
        if row is None:
            return None
        for key, value in payload.model_dump().items():
            setattr(row, key, value)
        session.commit()
        session.refresh(row)
        return _to_schema(row)


def delete_visit(visit_id: str, owner_id: str) -> bool:
    with SessionLocal() as session:
        row = VisitRepository(session).get_owned(owner_id, visit_id, lock=True)
        if row is None:
            return False
        session.delete(row)
        session.commit()
        return True
