from datetime import date

from fastapi import APIRouter, Depends
from sqlalchemy import select

from app.core.config import settings
from app.db.models import MedicineORM
from app.db.session import SessionLocal
from app.schemas.models import (Medicine, MedicineWrite, MedicineRestockRequest, MedicineSearchResponse,
    MedicineMovementRequest, MedicineUndoRequest, MedicinePlanWrite, MedicineCheckinRequest, UserProfile)
from app.services import rag_service, medicine_management as management
from app.services.auth_service import get_current_user

router = APIRouter(prefix="/medicines", tags=["medicines"])


def require_admin(user):
    if user.id not in settings.leaflet_admin_user_id_list:
        management.fail("仅管理员可认领历史无主数据", 403)


@router.get("", response_model=list[Medicine])
def list_medicines(user: UserProfile = Depends(get_current_user)):
    return management.list_medicines(user.id)


@router.post("", response_model=Medicine, status_code=201)
def create_medicine(payload: MedicineWrite, user: UserProfile = Depends(get_current_user)):
    return management.create_medicine(user.id, payload)


@router.get("/search", response_model=MedicineSearchResponse)
def search_medicines(q: str = "", user: UserProfile = Depends(get_current_user)):
    return rag_service.search_approved_leaflets(q)


@router.get("/manage/overview")
@router.get("/dashboard")
def overview(date: date | None = None, user: UserProfile = Depends(get_current_user)):
    return management.overview(user.id, date)


@router.get("/today")
@router.get("/history")
def daily(date: date | None = None, user: UserProfile = Depends(get_current_user)):
    return management.daily(user.id, date)


@router.get("/plans")
def plans(user: UserProfile = Depends(get_current_user)):
    return management.list_plans(user.id)


@router.put("/plans/{plan_id}")
def update_plan(plan_id: str, payload: MedicinePlanWrite, user: UserProfile = Depends(get_current_user)):
    return management.save_plan(user.id, payload, pid=plan_id)


@router.delete("/plans/{plan_id}", status_code=204)
def delete_plan(plan_id: str, user: UserProfile = Depends(get_current_user)):
    management.delete_plan(user.id, plan_id)


@router.post("/plans/{plan_id}/check-in")
def check_in(plan_id: str, payload: MedicineCheckinRequest, user: UserProfile = Depends(get_current_user)):
    return management.check_in(user.id, plan_id, payload)


@router.get("/ledger")
def ledger(user: UserProfile = Depends(get_current_user)):
    return management.ledger(user.id)


@router.post("/movements/{movement_id}/undo")
@router.post("/ledger/{movement_id}/undo")
def undo(movement_id: str, payload: MedicineUndoRequest, user: UserProfile = Depends(get_current_user)):
    return management.undo(user.id, movement_id, payload.request_id)


@router.get("/legacy", response_model=list[Medicine])
def legacy(user: UserProfile = Depends(get_current_user)):
    require_admin(user)
    with SessionLocal() as session:
        return [management.serialize(row) for row in session.scalars(select(MedicineORM).where(MedicineORM.owner_id == "", MedicineORM.deleted.is_(False)))]


@router.post("/{medicine_id}/claim", response_model=Medicine)
def claim(medicine_id: str, user: UserProfile = Depends(get_current_user)):
    require_admin(user)
    with management.transaction() as session:
        row = session.scalar(select(MedicineORM).where(MedicineORM.id == medicine_id, MedicineORM.owner_id == "", MedicineORM.deleted.is_(False)).with_for_update())
        if row is None:
            management.fail("无可认领的历史记录", 404)
        row.owner_id = user.id
        row.group_id = management.identity(row, row.id)
        row.version += 1
        return management.serialize(row)


@router.get("/{medicine_id}/batches", response_model=list[Medicine])
def batches(medicine_id: str, user: UserProfile = Depends(get_current_user)):
    return management.batches(user.id, medicine_id)


@router.post("/{medicine_id}/batches", response_model=Medicine, status_code=201)
def create_batch(medicine_id: str, payload: MedicineWrite, user: UserProfile = Depends(get_current_user)):
    return management.create_medicine(user.id, payload, medicine_id)


@router.get("/{medicine_id}/movements")
def movements(medicine_id: str, user: UserProfile = Depends(get_current_user)):
    return management.ledger(user.id, medicine_id)


@router.post("/{medicine_id}/movements")
@router.post("/{medicine_id}/stock-movements")
def move(medicine_id: str, payload: MedicineMovementRequest, user: UserProfile = Depends(get_current_user)):
    return management.move(user.id, medicine_id, payload)


@router.post("/{medicine_id}/plans", status_code=201)
def create_plan(medicine_id: str, payload: MedicinePlanWrite, user: UserProfile = Depends(get_current_user)):
    return management.save_plan(user.id, payload, mid=medicine_id)


@router.get("/{medicine_id}/leaflets")
def leaflets(medicine_id: str, user: UserProfile = Depends(get_current_user)):
    return rag_service.match_medicine_leaflets(management.get_medicine(user.id, medicine_id))


@router.get("/{medicine_id}", response_model=Medicine)
def get_medicine(medicine_id: str, user: UserProfile = Depends(get_current_user)):
    return management.get_medicine(user.id, medicine_id)


@router.post("/{medicine_id}/restock", response_model=Medicine)
def restock_medicine(medicine_id: str, payload: MedicineRestockRequest, user: UserProfile = Depends(get_current_user)):
    management.move(user.id, medicine_id, MedicineMovementRequest(kind="restock", quantity=payload.quantity, request_id=payload.request_id))
    return management.get_medicine(user.id, medicine_id)


@router.put("/{medicine_id}", response_model=Medicine)
def update_medicine(medicine_id: str, payload: MedicineWrite, user: UserProfile = Depends(get_current_user)):
    return management.update_medicine(user.id, medicine_id, payload)


@router.delete("/{medicine_id}", status_code=204)
def remove_medicine(medicine_id: str, user: UserProfile = Depends(get_current_user)):
    management.remove_medicine(user.id, medicine_id)
