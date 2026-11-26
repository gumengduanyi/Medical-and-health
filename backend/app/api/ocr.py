from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from app.schemas.models import UserProfile
from app.services.auth.auth_service import get_current_user
from app.core.rate_limit import limit_upload

from app.schemas.models import OcrConfirmRequest, OcrConfirmResponse
from app.services.ocr.ocr_service import OcrCapacityError, confirm_ocr_result, get_scan_job, submit_scan_job

from app.api.member_context import member_context
router = APIRouter(prefix="/ocr", tags=["ocr"], dependencies=[Depends(member_context)])


@router.post("/reports/scan", status_code=status.HTTP_202_ACCEPTED, dependencies=[Depends(limit_upload)])
def scan_report(
    source_type: str = Form(default="report"),
    file: UploadFile | None = File(default=None),
    user: UserProfile = Depends(get_current_user),
):
    try:
        return submit_scan_job(file, source_type=source_type, owner_id=user.id)
    except OcrCapacityError as exc:
        raise HTTPException(status_code=503, detail=str(exc), headers={"Retry-After": "15"}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/medicines/scan", status_code=status.HTTP_202_ACCEPTED, dependencies=[Depends(limit_upload)])
def scan_medicine(file: UploadFile | None = File(default=None), user: UserProfile = Depends(get_current_user)):
    try:
        return submit_scan_job(file, source_type="medicine", owner_id=user.id)
    except OcrCapacityError as exc:
        raise HTTPException(status_code=503, detail=str(exc), headers={"Retry-After": "15"}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/jobs/{job_id}")
def get_ocr_job(job_id: str, user: UserProfile = Depends(get_current_user)):
    try:
        return get_scan_job(job_id, owner_id=user.id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="OCR 任务不存在") from exc


@router.post("/confirm", response_model=OcrConfirmResponse)
def confirm_ocr(payload: OcrConfirmRequest, user: UserProfile = Depends(get_current_user)):
    try:
        return confirm_ocr_result(payload, owner_id=user.id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
