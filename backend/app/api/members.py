from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.models import UserProfile
from app.services.auth.auth_service import get_current_user
from app.services.health import family_service

router = APIRouter(prefix='/members', tags=['members'])


class MemberWrite(BaseModel):
    model_config = ConfigDict(extra='forbid')
    display_name: str = Field(min_length=1, max_length=64)
    relationship: Literal['self', 'parent', 'child', 'spouse', 'other'] = 'other'
    birth_date: date | None = None

    @field_validator('display_name')
    @classmethod
    def clean_name(cls, value):
        if not value.strip():
            raise ValueError('成员名称不能为空')
        return value.strip()

    @field_validator('birth_date')
    @classmethod
    def valid_birth_date(cls, value):
        if value is not None and value > date.today():
            raise ValueError('出生日期不能在未来')
        return value


@router.get('')
def list_members(user: UserProfile = Depends(get_current_user)):
    return family_service.list_members(user.id)


@router.post('', status_code=201)
def create_member(payload: MemberWrite, user: UserProfile = Depends(get_current_user)):
    if payload.relationship == 'self':
        raise HTTPException(422, '本人档案由系统维护，请选择其他家庭关系')
    return family_service.create_member(user.id, payload)


@router.put('/{member_id}')
def update_member(member_id: str, payload: MemberWrite, user: UserProfile = Depends(get_current_user)):
    return family_service.update_member(user.id, member_id, payload)


@router.delete('/{member_id}', status_code=204)
def archive_member(member_id: str, user: UserProfile = Depends(get_current_user)):
    family_service.archive_member(user.id, member_id)
    return Response(status_code=204)
