from datetime import datetime
from hashlib import sha256
from uuid import uuid4

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.db.models import HealthProfileORM, MedicalRecordItemORM, MedicalRecordORM, MedicineORM
from app.schemas.models import HealthProfile, MedicalRecord, MedicalRecordItem, Medicine


def _profile_to_schema(row: HealthProfileORM) -> HealthProfile:
    return HealthProfile(
        id=row.id,
        name=row.name,
        sex=row.sex,
        age=row.age,
        height=row.height,
        weight=row.weight,
        allergy=row.allergy,
        disease=row.disease,
        familyHistory=row.family_history,
        member_id=row.member_id,
        allergy_status=row.allergy_status, disease_status=row.disease_status,
        family_history_status=row.family_history_status, age_years=row.age_years,
        height_cm=row.height_cm, weight_kg=row.weight_kg,
    )


def _medicine_to_schema(row: MedicineORM) -> Medicine:
    return Medicine(
        id=row.id,
        owner_id=row.owner_id,
        group_id=row.group_id,
        batch_number=row.batch_number,
        low_stock_threshold=row.low_stock_threshold,
        expiry_days=row.expiry_days,
        version=row.version,
        name=row.name,
        dose=row.dose,
        specification=row.specification,
        manufacturer=row.manufacturer,
        approval_number=row.approval_number,
        stock=row.stock,
        stock_unit=row.stock_unit,
        stock_verified=row.stock_verified,
        expire=row.expire,
        risk=row.risk,
        imagePath=row.image_path,
        ocrOutputDir=row.ocr_output_dir,
    )


def _record_item_to_schema(row: MedicalRecordItemORM) -> MedicalRecordItem:
    return MedicalRecordItem(
        id=row.id,
        position=row.position,
        label=row.label,
        value=row.value,
        unit=row.unit,
        reference=row.reference,
        status=row.status,
    )


def _record_to_schema(row: MedicalRecordORM, items: list[MedicalRecordItemORM] | None = None) -> MedicalRecord:
    return MedicalRecord(
        id=row.id,
        owner_id=row.owner_id,
        title=row.title,
        date=row.date,
        status=row.status,
        content=row.content,
        items=[_record_item_to_schema(item) for item in items or []],
    )


def seed_defaults(session: Session) -> None:
    """Keep the legacy initializer hook without inserting fictitious health data."""
    return None


class HealthRepository:
    def __init__(self, session: Session):
        self.session = session

    @staticmethod
    def profile_id(owner_id: str) -> str:
        from app.db.member_scope import session_scope_key
        return f"profile_{sha256(session_scope_key(owner_id).encode('utf-8')).hexdigest()[:24]}"

    def get_profile(self, owner_id: str) -> HealthProfile:
        row = self.session.scalar(select(HealthProfileORM).where(HealthProfileORM.owner_id == owner_id))
        return _profile_to_schema(row) if row else HealthProfile(id=self.profile_id(owner_id))

    def save_profile(self, payload: HealthProfile, owner_id: str) -> HealthProfile:
        row = self.session.scalar(select(HealthProfileORM).where(HealthProfileORM.owner_id == owner_id))
        previous = {field: getattr(row, field) for field in (
            'age', 'height', 'weight', 'age_years', 'height_cm', 'weight_kg')} if row is not None else {}
        if row is None:
            row = HealthProfileORM(id=self.profile_id(owner_id), owner_id=owner_id)
            self.session.add(row)
        row.name = payload.name.strip()
        row.sex = payload.sex.strip()
        row.age = payload.age
        row.height = payload.height
        row.weight = payload.weight
        row.allergy = payload.allergy.strip()
        row.disease = payload.disease.strip()
        row.family_history = payload.family_history.strip()
        row._explicit_measurements = set()
        for source, field in (('age', 'age_years'), ('height', 'height_cm'), ('weight', 'weight_kg')):
            if field in payload.model_fields_set:
                value = getattr(payload, field)
                legacy_changed = source in payload.model_fields_set and previous and getattr(payload, source) != previous[source]
                echoed_projection = previous and value == previous[field]
                if not (legacy_changed and echoed_projection):
                    setattr(row, field, value)
                    row._explicit_measurements.add(field)
        from app.db.value_types import history_status
        for field in ('allergy', 'disease', 'family_history'):
            state_field = field + '_status'
            selected = getattr(payload, state_field) if state_field in payload.model_fields_set else history_status(getattr(payload, field))
            if selected == 'known' and history_status(getattr(payload, field)) != 'known':
                raise ValueError('已知病史必须填写具体内容')
            if selected == 'none' and history_status(getattr(payload, field)) == 'known':
                raise ValueError('明确否认状态与病史内容冲突')
            setattr(row, state_field, selected)
        row._explicit_history_states = True
        self.session.commit()
        return _profile_to_schema(row)

    def list_records(self, owner_id: str) -> list[dict]:
        rows = self.session.scalars(
            select(MedicalRecordORM).where(MedicalRecordORM.owner_id == owner_id)
            .order_by(MedicalRecordORM.record_date.desc(), MedicalRecordORM.id.desc())
        ).all()
        record_ids = [row.id for row in rows]
        item_rows = self.session.scalars(
            select(MedicalRecordItemORM).where(MedicalRecordItemORM.record_id.in_(record_ids)).order_by(
                MedicalRecordItemORM.record_id.asc(),
                MedicalRecordItemORM.position.asc(),
                MedicalRecordItemORM.id.asc(),
            )
        ).all() if record_ids else []
        items_by_record: dict[str, list[MedicalRecordItemORM]] = {}
        for item in item_rows:
            items_by_record.setdefault(item.record_id, []).append(item)
        return [
            {
                "id": row.id,
                "title": row.title,
                "date": row.date,
                "status": row.status,
                "content": row.content,
                "items": [
                    _record_item_to_schema(item).model_dump()
                    for item in items_by_record.get(row.id, [])
                ],
            }
            for row in rows
        ]

    def create_record(self, payload: MedicalRecord, owner_id: str, *, commit: bool = True) -> MedicalRecord:
        record = payload.model_copy(
            update={"id": payload.id or f"record_{datetime.now().strftime('%Y%m%d%H%M%S%f')}", "owner_id": owner_id}
        )
        row = MedicalRecordORM(
            id=record.id,
            owner_id=record.owner_id,
            title=record.title,
            date=record.date,
            status=record.status,
            content=record.content,
        )
        self.session.add(row)
        self.session.flush()
        for position, item in enumerate(record.items):
            self.session.add(
                MedicalRecordItemORM(
                    id=item.id or f"record_item_{uuid4().hex}",
                    record_id=record.id,
                    position=position,
                    label=item.label,
                    value=item.value,
                    unit=item.unit,
                    reference=item.reference,
                    status=item.status,
                )
            )
        if commit:
            self.session.commit()
        else:
            self.session.flush()
        return _record_to_schema(row, list(self.session.scalars(
            select(MedicalRecordItemORM).where(MedicalRecordItemORM.record_id == record.id)
        ).all()))

    def list_medicines(self) -> list[Medicine]:
        rows = self.session.scalars(select(MedicineORM).order_by(MedicineORM.id.desc())).all()
        return [_medicine_to_schema(row) for row in rows]

    def create_medicine(self, payload: Medicine) -> Medicine:
        medicine = payload.model_copy(
            update={"id": payload.id or f"med_{datetime.now().strftime('%Y%m%d%H%M%S%f')}"}
        )
        row = MedicineORM(
            id=medicine.id,
            name=medicine.name,
            dose=medicine.dose,
            specification=medicine.specification,
            manufacturer=medicine.manufacturer,
            approval_number=medicine.approval_number,
            stock=medicine.stock,
            stock_unit=medicine.stock_unit,
            stock_verified=medicine.stock_verified,
            expire=medicine.expire,
            risk=medicine.risk,
            image_path=medicine.image_path,
            ocr_output_dir=medicine.ocr_output_dir,
        )
        self.session.add(row)
        self.session.commit()
        return medicine

    def update_medicine(self, medicine_id: str, payload: Medicine) -> Medicine | None:
        row = self.session.get(MedicineORM, medicine_id)
        if row is None:
            return None
        row.name = payload.name
        row.dose = payload.dose
        row.specification = payload.specification
        row.manufacturer = payload.manufacturer
        row.approval_number = payload.approval_number
        row.stock = payload.stock
        row.stock_unit = payload.stock_unit
        row.stock_verified = payload.stock_verified
        row.expire = payload.expire
        row.risk = payload.risk
        row.image_path = payload.image_path
        row.ocr_output_dir = payload.ocr_output_dir
        self.session.commit()
        return _medicine_to_schema(row)

    def get_medicine(self, medicine_id: str) -> Medicine | None:
        row = self.session.get(MedicineORM, medicine_id)
        return _medicine_to_schema(row) if row else None

    def restock_medicine(self, medicine_id: str, quantity: int) -> Medicine | None:
        result = self.session.execute(
            update(MedicineORM)
            .where(
                MedicineORM.id == medicine_id,
                MedicineORM.stock_verified.is_(True),
                func.length(func.trim(MedicineORM.stock_unit)) > 0,
            )
            .values(stock=MedicineORM.stock + quantity)
            .execution_options(synchronize_session=False)
        )
        if result.rowcount == 0:
            row = self.session.get(MedicineORM, medicine_id)
            if row is None:
                return None
            raise ValueError("请先核实库存数量和单位")
        self.session.flush()
        self.session.expire_all()
        medicine = self.get_medicine(medicine_id)
        self.session.commit()
        return medicine

    def remove_medicine(self, medicine_id: str) -> bool:
        row = self.session.get(MedicineORM, medicine_id)
        if row is None:
            return False
        self.session.delete(row)
        self.session.commit()
        return True