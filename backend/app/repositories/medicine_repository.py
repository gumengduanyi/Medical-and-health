from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import MedicineORM, MedicinePlanORM


class MedicineRepository:
    def __init__(self, session: Session):
        self.session = session

    def get_owned(self, owner_id: str, medicine_id: str) -> MedicineORM | None:
        return self.session.scalar(select(MedicineORM).where(
            MedicineORM.id == medicine_id, MedicineORM.owner_id == owner_id,
            MedicineORM.deleted.is_(False)).with_for_update())

    def list_owned(self, owner_id: str) -> list[MedicineORM]:
        return list(self.session.scalars(select(MedicineORM).where(
            MedicineORM.owner_id == owner_id, MedicineORM.deleted.is_(False)).order_by(MedicineORM.id)))

    def lock_batches(self, owner_id: str, group_id: str) -> list[MedicineORM]:
        return list(self.session.scalars(select(MedicineORM).where(
            MedicineORM.owner_id == owner_id, MedicineORM.group_id == group_id,
            MedicineORM.deleted.is_(False)).order_by(MedicineORM.expire, MedicineORM.id).with_for_update()))

    def plans_with_medicines(self, owner_id: str) -> list[tuple[MedicinePlanORM, MedicineORM]]:
        return [(plan, medicine) for plan, medicine in self.session.execute(select(MedicinePlanORM, MedicineORM).join(
            MedicineORM, MedicineORM.id == MedicinePlanORM.medicine_id).where(
            MedicinePlanORM.owner_id == owner_id, MedicineORM.owner_id == owner_id))]
