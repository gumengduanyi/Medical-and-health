from app.schemas.models import HealthProfile, MedicalRecord, Medicine
from app.db.session import SessionLocal, init_db
from app.repositories.health_repository import HealthRepository


def initialize() -> None:
    init_db()


initialize()


def get_profile(owner_id: str) -> HealthProfile:
    if not owner_id:
        raise ValueError("读取健康档案需要已登录用户")
    with SessionLocal() as session:
        return HealthRepository(session).get_profile(owner_id)


def save_profile(payload: HealthProfile, owner_id: str) -> HealthProfile:
    if not owner_id:
        raise ValueError("保存健康档案需要已登录用户")
    with SessionLocal() as session:
        return HealthRepository(session).save_profile(payload, owner_id)


def list_records(owner_id: str) -> list[dict]:
    if not owner_id:
        return []
    with SessionLocal() as session:
        return HealthRepository(session).list_records(owner_id=owner_id)


def create_record(payload: MedicalRecord, owner_id: str) -> MedicalRecord:
    if not owner_id:
        raise ValueError("创建健康记录需要已登录用户")
    with SessionLocal() as session:
        return HealthRepository(session).create_record(payload, owner_id)


def list_medicines(owner_id: str | None = None) -> list[Medicine]:
    # An unscoped RAG caller must never retrieve another user's cabinet.
    if not owner_id:
        return []
    from app.services.medicines import medicine_management
    return medicine_management.list_medicines(owner_id)


def create_medicine(payload: Medicine, owner_id: str = "") -> Medicine:
    from app.services.medicines import medicine_management
    return medicine_management.create_medicine(owner_id, payload)


def update_medicine(medicine_id: str, payload: Medicine, owner_id: str = "") -> Medicine:
    from app.services.medicines import medicine_management
    return medicine_management.update_medicine(owner_id, medicine_id, payload)


def get_medicine(medicine_id: str, owner_id: str = "") -> Medicine | None:
    if not owner_id:
        return None
    from app.services.medicines import medicine_management
    return medicine_management.get_medicine(owner_id, medicine_id)


def restock_medicine(medicine_id: str, quantity: int, owner_id: str, request_id: str) -> Medicine:
    from app.schemas.models import MedicineMovementRequest
    from app.services.medicines import medicine_management
    medicine_management.move(owner_id, medicine_id, MedicineMovementRequest(kind="restock", quantity=quantity, request_id=request_id))
    return medicine_management.get_medicine(owner_id, medicine_id)


def remove_medicine(medicine_id: str, owner_id: str = "") -> bool:
    from app.services.medicines import medicine_management
    medicine_management.remove_medicine(owner_id, medicine_id)
    return True
