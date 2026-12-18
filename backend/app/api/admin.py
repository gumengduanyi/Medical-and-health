"""管理员审核说明书的 API 接口"""
from typing import List, Literal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.schemas.models import UserProfile
from app.services.auth.auth_service import get_current_user
from app.core.config import settings
from app.db.models import DrugLeafletORM
from app.db.session import SessionLocal
from sqlalchemy import select, update

router = APIRouter(prefix="/admin/leaflets", tags=["admin"])


class LeafletReviewRequest(BaseModel):
    """说明书审核请求"""
    action: Literal["approve", "reject", "request_changes"] = Field(description="审核动作")
    review_note: str = Field(default="", max_length=500, description="审核备注")


class LeafletListItem(BaseModel):
    """待审核说明书列表项"""
    id: str
    medicine_name: str
    manufacturer: str
    approval_number: str
    status: str
    confirmed_by: str
    confirmed_at: str | None
    reviewed_by: str | None
    reviewed_at: str | None


def require_admin(user: UserProfile = Depends(get_current_user)):
    """验证管理员权限"""
    if user.id not in settings.leaflet_admin_user_id_list:
        raise HTTPException(403, "仅管理员可访问")
    return user


@router.get("/pending", response_model=List[LeafletListItem])
def list_pending_leaflets(user: UserProfile = Depends(require_admin)):
    """获取待审核说明书列表"""
    with SessionLocal() as session:
        rows = session.scalars(
            select(DrugLeafletORM)
            .where(DrugLeafletORM.status == "pending_review")
            .order_by(DrugLeafletORM.confirmed_at.desc())
            .limit(100)
        )
        return [
            LeafletListItem(
                id=row.id,
                medicine_name=row.medicine_name,
                manufacturer=row.manufacturer,
                approval_number=row.approval_number,
                status=row.status,
                confirmed_by=row.confirmed_by,
                confirmed_at=row.confirmed_at.isoformat() if row.confirmed_at else None,
                reviewed_by=row.reviewed_by,
                reviewed_at=row.reviewed_at.isoformat() if row.reviewed_at else None,
            )
            for row in rows
        ]


@router.post("/{leaflet_id}/review")
def review_leaflet(
    leaflet_id: str, 
    payload: LeafletReviewRequest,
    user: UserProfile = Depends(require_admin)
):
    """审核说明书"""
    from datetime import datetime, timezone
    from app.services.ai import vector_service
    
    with SessionLocal.begin() as session:
        leaflet = session.get(DrugLeafletORM, leaflet_id)
        if not leaflet:
            raise HTTPException(404, "说明书不存在")
        
        if leaflet.status != "pending_review":
            raise HTTPException(400, f"当前状态 {leaflet.status} 不可审核")
        
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        
        if payload.action == "approve":
            # 批准：更新状态并索引到向量库
            leaflet.status = "approved"
            leaflet.reviewed_by = user.id
            leaflet.reviewed_at = now
            leaflet.review_note = payload.review_note
            
            # 触发向量索引
            if leaflet.index_status != "indexed":
                try:
                    sections = session.scalars(
                        select(DrugLeafletORM.__table__.c.sections)
                        .where(DrugLeafletORM.id == leaflet_id)
                    ).first()
                    
                    # 异步索引（实际项目中应该用队列）
                    vector_service.index_leaflet(leaflet, sections or [])
                    leaflet.index_status = "indexed"
                except Exception as e:
                    leaflet.index_status = "failed"
                    raise HTTPException(500, f"索引失败: {str(e)}")
        
        elif payload.action == "reject":
            # 拒绝：标记为已拒绝
            leaflet.status = "rejected"
            leaflet.reviewed_by = user.id
            leaflet.reviewed_at = now
            leaflet.review_note = payload.review_note
        
        elif payload.action == "request_changes":
            # 要求修改：回退到草稿状态
            leaflet.status = "draft"
            leaflet.reviewed_by = user.id
            leaflet.reviewed_at = now
            leaflet.review_note = f"需要修改：{payload.review_note}"
        
        return {
            "message": "审核完成",
            "leaflet_id": leaflet_id,
            "new_status": leaflet.status
        }


@router.get("/{leaflet_id}")
def get_leaflet_detail(leaflet_id: str, user: UserProfile = Depends(require_admin)):
    """获取说明书详情（包含完整内容）"""
    from app.services.leaflets.leaflet_service import get_leaflet
    
    leaflet = get_leaflet(leaflet_id)
    if not leaflet:
        raise HTTPException(404, "说明书不存在")
    
    return leaflet
