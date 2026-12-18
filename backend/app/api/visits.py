from fastapi import APIRouter, Depends, HTTPException, status

from app.schemas.models import UserProfile, VisitRecord, VisitRecordWrite
from app.services.auth.auth_service import get_current_user
from app.services.health.visit_service import create_visit, delete_visit, get_visit, list_visits, update_visit

from app.api.member_context import member_context
router = APIRouter(prefix="/visits", tags=["visits"], dependencies=[Depends(member_context)])


@router.get("", response_model=list[VisitRecord])
def get_visits(user: UserProfile = Depends(get_current_user)):
    return list_visits(user.id)


@router.post("", response_model=VisitRecord, status_code=status.HTTP_201_CREATED)
def add_visit(payload: VisitRecordWrite, user: UserProfile = Depends(get_current_user)):
    return create_visit(payload, user.id)


@router.get("/{visit_id}", response_model=VisitRecord)
def visit_detail(visit_id: str, user: UserProfile = Depends(get_current_user)):
    visit = get_visit(visit_id, user.id)
    if visit is None:
        raise HTTPException(status_code=404, detail="诊疗记录不存在")
    return visit


@router.put("/{visit_id}", response_model=VisitRecord)
def edit_visit(visit_id: str, payload: VisitRecordWrite, user: UserProfile = Depends(get_current_user)):
    visit = update_visit(visit_id, payload, user.id)
    if visit is None:
        raise HTTPException(status_code=404, detail="诊疗记录不存在")
    return visit


@router.delete("/{visit_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_visit(visit_id: str, user: UserProfile = Depends(get_current_user)):
    if not delete_visit(visit_id, user.id):
        raise HTTPException(status_code=404, detail="诊疗记录不存在")
