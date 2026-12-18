from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import VisitRecordORM


class VisitRepository:
    def __init__(self, session: Session):
        self.session = session

    def list_owned(self, owner_id: str) -> list[VisitRecordORM]:
        return list(self.session.scalars(select(VisitRecordORM).where(
            VisitRecordORM.owner_id == owner_id).order_by(VisitRecordORM.occurred_on.desc(), VisitRecordORM.id.desc())))

    def get_owned(self, owner_id: str, visit_id: str, *, lock: bool = False) -> VisitRecordORM | None:
        query = select(VisitRecordORM).where(VisitRecordORM.id == visit_id, VisitRecordORM.owner_id == owner_id)
        return self.session.scalar(query.with_for_update() if lock else query)
