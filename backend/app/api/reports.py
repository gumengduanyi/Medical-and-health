from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.schemas.models import ReportCreateRequest, ReportCreateResponse, ReportListItem, UserProfile
from app.services.auth.auth_service import get_current_user
from app.services.reports.report_service import create_report, delete_report, export_report, get_report, list_reports, update_report

from app.api.member_context import member_context
router = APIRouter(prefix="/reports", tags=["reports"], dependencies=[Depends(member_context)])


@router.get("", response_model=list[ReportListItem])
def get_reports(user: UserProfile = Depends(get_current_user)):
    return list_reports(user.id)


@router.get("/{report_id}", response_model=ReportListItem)
def get_report_detail(report_id: str, user: UserProfile = Depends(get_current_user)):
    report = get_report(report_id, user.id)
    if report is None:
        raise HTTPException(status_code=404, detail="报告不存在")
    return report


@router.get("/{report_id}/export")
def download_report(report_id: str, user: UserProfile = Depends(get_current_user)):
    exported = export_report(report_id, user.id)
    if exported is None:
        raise HTTPException(status_code=404, detail="报告不存在")
    name, content = exported
    filename = quote(f"{name}.xlsx")
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )


@router.put("/{report_id}", response_model=ReportListItem)
def edit_report(report_id: str, payload: ReportCreateRequest, user: UserProfile = Depends(get_current_user)):
    if not payload.name.strip():
        raise HTTPException(status_code=400, detail="报告名称不能为空")
    try:
        report = update_report(report_id, payload, user.id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if report is None:
        raise HTTPException(status_code=404, detail="报告不存在")
    return report


@router.delete("/{report_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_report(report_id: str, user: UserProfile = Depends(get_current_user)):
    if not delete_report(report_id, user.id):
        raise HTTPException(status_code=404, detail="报告不存在")


@router.post("", response_model=ReportCreateResponse, status_code=status.HTTP_201_CREATED)
def submit_report(payload: ReportCreateRequest, user: UserProfile = Depends(get_current_user)):
    if not payload.name.strip():
        raise HTTPException(status_code=400, detail="报告名称不能为空")
    try:
        return create_report(payload, owner_id=user.id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
