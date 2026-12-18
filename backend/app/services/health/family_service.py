"""One account manages its own members; no invitation or cross-account sharing."""
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import session as database
from app.db.member_scope import MemberScope, self_member_id
from app.db.models import FamilyMemberORM


def ensure_self_member(owner_id):
    mid = self_member_id(owner_id)
    with Session(database.engine) as session:
        member = session.get(FamilyMemberORM, mid)
        if member is None:
            session.add(FamilyMemberORM(id=mid, owner_id=owner_id, display_name='本人',
                                       relationship='self', self_key=owner_id))
            try:
                session.commit()
            except IntegrityError:
                session.rollback()
                if session.get(FamilyMemberORM, mid) is None:
                    raise
    return mid


def resolve_member(owner_id, selected=None):
    mid = selected or ensure_self_member(owner_id)
    if len(mid) > 64:
        raise HTTPException(422, '成员标识无效')
    with Session(database.engine) as session:
        member = session.scalar(select(FamilyMemberORM).where(
            FamilyMemberORM.id == mid, FamilyMemberORM.owner_id == owner_id,
            FamilyMemberORM.archived.is_(False)))
        if member is None:
            raise HTTPException(404, '家庭档案不可用')
    return MemberScope(owner_id, mid)


def serialize(member):
    return {'id': member.id, 'display_name': member.display_name, 'relationship': member.relationship,
            'birth_date': member.birth_date, 'is_self': member.self_key is not None,
            'archived': member.archived}


def list_members(owner_id):
    ensure_self_member(owner_id)
    with Session(database.engine) as session:
        return [serialize(m) for m in session.scalars(select(FamilyMemberORM).where(
            FamilyMemberORM.owner_id == owner_id, FamilyMemberORM.archived.is_(False))
            .order_by(FamilyMemberORM.created_at, FamilyMemberORM.id))]


def create_member(owner_id, payload):
    with Session(database.engine, expire_on_commit=False) as session:
        member = FamilyMemberORM(id='member_' + uuid4().hex, owner_id=owner_id, **payload.model_dump())
        session.add(member)
        session.commit()
        return serialize(member)


def update_member(owner_id, mid, payload):
    with Session(database.engine, expire_on_commit=False) as session:
        member = session.scalar(select(FamilyMemberORM).where(
            FamilyMemberORM.id == mid, FamilyMemberORM.owner_id == owner_id, FamilyMemberORM.archived.is_(False)))
        if member is None:
            raise HTTPException(404, '家庭档案不可用')
        if member.self_key is not None and payload.relationship != 'self':
            raise HTTPException(422, '本人档案不能改为其他关系')
        if member.self_key is None and payload.relationship == 'self':
            raise HTTPException(422, '一个账号仅有一个本人档案')
        for field, value in payload.model_dump().items():
            setattr(member, field, value)
        session.commit()
        return serialize(member)


def archive_member(owner_id, mid):
    with Session(database.engine) as session:
        member = session.scalar(select(FamilyMemberORM).where(
            FamilyMemberORM.id == mid, FamilyMemberORM.owner_id == owner_id))
        if member is None:
            raise HTTPException(404, '家庭档案不可用')
        if member.self_key is not None:
            raise HTTPException(409, '本人档案不能归档')
        member.archived = True
        session.commit()
