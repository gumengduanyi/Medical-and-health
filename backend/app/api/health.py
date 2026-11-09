from fastapi import APIRouter, Depends, HTTPException

from app.schemas.models import HealthProfile, UserProfile
from app.services import data_store, health_score
from app.services.auth_service import get_current_user

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/profile", response_model=HealthProfile)
def get_profile(user: UserProfile = Depends(get_current_user)):
    return data_store.get_profile(user.id)


@router.post("/profile", response_model=HealthProfile)
def save_profile(payload: HealthProfile, user: UserProfile = Depends(get_current_user)):
    if payload.id and payload.id != data_store.get_profile(user.id).id:
        raise HTTPException(status_code=403, detail="不能修改其他档案")
    return data_store.save_profile(payload, user.id)


@router.get("/records")
def get_records(user: UserProfile = Depends(get_current_user)):
    return data_store.list_records(owner_id=user.id)


@router.get("/metrics")
def get_metrics(user: UserProfile = Depends(get_current_user)):
    records = data_store.list_records(owner_id=user.id)
    points = []
    for record in records:
        for item in record.get("items", []):
            if any(term in str(item.get("label", "")).casefold() for term in ("收缩压", "高压", "舒张压", "低压")):
                points.append({"date": record.get("date", ""), "label": item.get("label", ""),
                               "value": item.get("value", ""), "unit": item.get("unit", ""),
                               "status": item.get("status", "normal"), "record_id": record.get("id", "")})
    return {"points": points[:100], "records_count": len(records)}


@router.get("/score")
def get_health_score(user: UserProfile = Depends(get_current_user)):
    return health_score.get_reference_range_score(user.id)
