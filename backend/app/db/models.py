from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer, LargeBinary, Numeric, String, Text, UniqueConstraint, false
from sqlalchemy.dialects.mysql import MEDIUMBLOB, MEDIUMTEXT
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.db.session import Base


class UserORM(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    openid: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    nickname: Mapped[str] = mapped_column(String(128), nullable=False, default="微信用户")
    avatar_url: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class AuthSessionORM(Base):
    __tablename__ = "auth_sessions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    refresh_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    revoked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class RateLimitBucketORM(Base):
    __tablename__ = "rate_limit_buckets"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    events_json: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)


class FamilyMemberORM(Base):
    __tablename__ = 'family_members'
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey('users.id', ondelete='RESTRICT'), nullable=False)
    display_name: Mapped[str] = mapped_column(String(64), nullable=False)
    relationship: Mapped[str] = mapped_column(String(32), nullable=False, default='other')
    self_key: Mapped[str] = mapped_column(String(64), nullable=True, unique=True)
    birth_date: Mapped[date] = mapped_column(Date, nullable=True)
    archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    __table_args__ = (UniqueConstraint('owner_id', 'id', name='uq_member_owner_id'),
                     Index('ix_members_owner_archived', 'owner_id', 'archived'))


class AiSessionORM(Base):
    __tablename__ = 'ai_sessions'
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_scope: Mapped[str] = mapped_column(String(160), nullable=False)
    state_json: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)


class OcrQueueLockORM(Base):
    __tablename__ = "ocr_queue_lock"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)


class OcrJobORM(Base):
    __tablename__ = "ocr_jobs"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False)
    member_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_type: Mapped[str] = mapped_column(String(16), nullable=False)
    image_filename: Mapped[str] = mapped_column(ForeignKey("upload_assets.id"), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    lease_until: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    lease_token: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    result_json: Mapped[str] = mapped_column(Text().with_variant(MEDIUMTEXT(), "mysql"), nullable=False, default="")
    error: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    __table_args__ = (Index("ix_ocr_jobs_status_created", "status", "created_at", "id"),
                      Index("ix_ocr_jobs_completed_at", "completed_at"))


class MemberData:
    member_id: Mapped[str] = mapped_column(String(64), nullable=True, index=True)


class HealthProfileORM(MemberData, Base):
    __tablename__ = "health_profiles"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, default="", server_default="", index=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    sex: Mapped[str] = mapped_column(String(16), nullable=False)
    age: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    weight: Mapped[int] = mapped_column(Integer, nullable=False)
    allergy: Mapped[str] = mapped_column(String(255), nullable=False, default='')
    disease: Mapped[str] = mapped_column(String(255), nullable=False, default='')
    family_history: Mapped[str] = mapped_column(String(255), nullable=False, default='')
    allergy_status: Mapped[str] = mapped_column(String(16), nullable=False, default='unknown', server_default='unknown')
    disease_status: Mapped[str] = mapped_column(String(16), nullable=False, default='unknown', server_default='unknown')
    family_history_status: Mapped[str] = mapped_column(String(16), nullable=False, default='unknown', server_default='unknown')
    age_years: Mapped[int] = mapped_column(Integer, nullable=True)
    height_cm: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=True)
    weight_kg: Mapped[Decimal] = mapped_column(Numeric(6, 2), nullable=True)


class MedicineORM(MemberData, Base):
    __tablename__ = "medicines"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, default="", server_default="", index=True)
    group_id: Mapped[str] = mapped_column(String(80), nullable=False, default="", server_default="", index=True)
    batch_number: Mapped[str] = mapped_column(String(128), nullable=False, default="", server_default="")
    low_stock_threshold: Mapped[int] = mapped_column(Integer, nullable=False, default=5, server_default="5")
    expiry_days: Mapped[int] = mapped_column(Integer, nullable=False, default=30, server_default="30")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    deleted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    dose: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    specification: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    manufacturer: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    approval_number: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    stock: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    stock_unit: Mapped[str] = mapped_column(String(64), nullable=False, default="", server_default="")
    stock_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    expire: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    expiry_date: Mapped[date] = mapped_column(Date, nullable=True)
    expiry_date_status: Mapped[str] = mapped_column(String(16), nullable=False, default='unknown', server_default='unknown')
    risk: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    image_path: Mapped[str] = mapped_column(String(1024), nullable=False, default="")
    ocr_output_dir: Mapped[str] = mapped_column(String(1024), nullable=False, default="")


class MedicalRecordORM(MemberData, Base):
    __tablename__ = "medical_records"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, default="", server_default="", index=True)
    title: Mapped[str] = mapped_column(String(128), nullable=False)
    date: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    record_date: Mapped[date] = mapped_column(Date, nullable=True)
    record_date_status: Mapped[str] = mapped_column(String(16), nullable=False, default='unknown', server_default='unknown')
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="待确认")
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")


class MedicalRecordItemORM(Base):
    __tablename__ = "medical_record_items"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    record_id: Mapped[str] = mapped_column(
        ForeignKey("medical_records.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    label: Mapped[str] = mapped_column(String(128), nullable=False)
    value: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    numeric_value: Mapped[Decimal] = mapped_column(Numeric(30, 10), nullable=True)
    value_comparator: Mapped[str] = mapped_column(String(2), nullable=False, default='', server_default='')
    value_kind: Mapped[str] = mapped_column(String(32), nullable=False, default='unknown', server_default='unknown')
    unit: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    reference: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="normal")


class UploadAssetORM(MemberData, Base):
    __tablename__ = "upload_assets"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, default="", server_default="", index=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    url: Mapped[str] = mapped_column(String(512), nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False)
    content_type: Mapped[str] = mapped_column(String(128), nullable=False)
    content: Mapped[bytes | None] = mapped_column(LargeBinary().with_variant(MEDIUMBLOB(), "mysql"), deferred=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ReportORM(MemberData, Base):
    __tablename__ = "reports"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, default="", server_default="", index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False, default="体检报告")
    entry_time: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    report_time: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    report_date: Mapped[date] = mapped_column(Date, nullable=True)
    report_date_status: Mapped[str] = mapped_column(String(16), nullable=False, default='unknown', server_default='unknown')
    remark: Mapped[str] = mapped_column(Text, nullable=False, default="")
    images: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    files: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    stored_file: Mapped[str] = mapped_column(String(1024), nullable=False, default="")
    output_dir: Mapped[str] = mapped_column(String(1024), nullable=False, default="")
    record_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class VisitRecordORM(MemberData, Base):
    __tablename__ = "visit_records"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    visit_date: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    occurred_on: Mapped[date] = mapped_column(Date, nullable=True)
    occurred_on_status: Mapped[str] = mapped_column(String(16), nullable=False, default='unknown', server_default='unknown')
    hospital: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    department: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    diagnosis: Mapped[str] = mapped_column(String(512), nullable=False)
    symptoms: Mapped[str] = mapped_column(Text, nullable=False, default="")
    advice: Mapped[str] = mapped_column(Text, nullable=False, default="")
    medications: Mapped[str] = mapped_column(Text, nullable=False, default="")
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class DrugLeafletORM(Base):
    __tablename__ = "drug_leaflets"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    generic_name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    brand_name: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    dosage_form: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    specification: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    manufacturer: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    approval_number: Mapped[str] = mapped_column(String(128), nullable=False, default="", index=True)
    source_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False, default="url")
    raw_file_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    content_type: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    published_at: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending_review", index=True)
    reviewed_by: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    reviewed_at = mapped_column(DateTime(timezone=True), nullable=True)
    review_note: Mapped[str] = mapped_column(String(1024), nullable=False, default="")
    confirmed_by: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    confirmed_at = mapped_column(DateTime(timezone=True), nullable=True)
    index_status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    parser_version: Mapped[str] = mapped_column(String(32), nullable=False, default="leaflet-v1")


class DrugLeafletSectionORM(Base):
    __tablename__ = "drug_leaflet_sections"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    leaflet_id: Mapped[str] = mapped_column(
        ForeignKey("drug_leaflets.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    section_name: Mapped[str] = mapped_column(String(128), nullable=False)
    section_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)

class MedicineMovementORM(MemberData, Base):
    __tablename__ = "medicine_movements"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    request_id: Mapped[str] = mapped_column(String(128), nullable=False)
    fingerprint: Mapped[str] = mapped_column(Text, nullable=False)
    medicine_id: Mapped[str] = mapped_column(String(64), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    changes: Mapped[str] = mapped_column(Text, nullable=False)
    undo_of: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    undone_by: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.now)
    __table_args__ = (UniqueConstraint('owner_id', 'member_id', 'request_id', name='uq_movement_member_request'),)


class MedicinePlanORM(MemberData, Base):
    __tablename__ = "medicine_plans"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    medicine_id: Mapped[str] = mapped_column(String(64), nullable=False)
    times: Mapped[str] = mapped_column(Text, nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    start_date: Mapped[str] = mapped_column(String(10), nullable=False)
    end_date: Mapped[str] = mapped_column(String(10), nullable=False, default="")
    starts_on: Mapped[date] = mapped_column(Date, nullable=True)
    starts_on_status: Mapped[str] = mapped_column(String(16), nullable=False, default='unknown', server_default='unknown')
    ends_on: Mapped[date] = mapped_column(Date, nullable=True)
    ends_on_status: Mapped[str] = mapped_column(String(16), nullable=False, default='unknown', server_default='unknown')
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.now)


class MedicineCheckinORM(MemberData, Base):
    __tablename__ = "medicine_checkins"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False)
    plan_id: Mapped[str] = mapped_column(String(64), nullable=False)
    day: Mapped[str] = mapped_column(String(10), nullable=False)
    checked_on: Mapped[date] = mapped_column(Date, nullable=True)
    checked_on_status: Mapped[str] = mapped_column(String(16), nullable=False, default='unknown', server_default='unknown')
    time: Mapped[str] = mapped_column(String(5), nullable=False)
    ledger_id: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit: Mapped[str] = mapped_column(String(64), nullable=False)
    __table_args__ = (__import__('sqlalchemy').UniqueConstraint("plan_id", "day", "time"),)


MEMBER_MODELS = (HealthProfileORM, MedicineORM, MedicalRecordORM, UploadAssetORM, ReportORM,
                 VisitRecordORM, MedicineMovementORM, MedicinePlanORM, MedicineCheckinORM)
for model in MEMBER_MODELS:
    model.__table__.append_constraint(CheckConstraint(
        "owner_id = '' OR member_id IS NOT NULL", name='ck_' + model.__tablename__ + '_member_required'))
    model.__table__.append_constraint(ForeignKeyConstraint(
        ['owner_id', 'member_id'], ['family_members.owner_id', 'family_members.id'],
        name='fk_' + model.__tablename__ + '_member', ondelete='RESTRICT'))
    Index('uq_' + model.__tablename__ + '_scope_id', model.owner_id, model.member_id, model.id, unique=True)

Index('uq_health_profiles_member', HealthProfileORM.owner_id, HealthProfileORM.member_id, unique=True)
Index('ix_medicines_scope_group', MedicineORM.owner_id, MedicineORM.member_id, MedicineORM.deleted, MedicineORM.group_id)
Index('ix_records_scope_date', MedicalRecordORM.owner_id, MedicalRecordORM.member_id, MedicalRecordORM.record_date)
Index('ix_reports_scope_date', ReportORM.owner_id, ReportORM.member_id, ReportORM.report_date)
Index('ix_reports_record', ReportORM.record_id)
Index('ix_visits_scope_date', VisitRecordORM.owner_id, VisitRecordORM.member_id, VisitRecordORM.occurred_on)
Index('ix_checkins_scope_day', MedicineCheckinORM.owner_id, MedicineCheckinORM.member_id, MedicineCheckinORM.checked_on)
Index('ix_movements_scope_time', MedicineMovementORM.owner_id, MedicineMovementORM.member_id, MedicineMovementORM.created_at)
Index('ix_metric_record_position', MedicalRecordItemORM.record_id, MedicalRecordItemORM.position)

for child, local, parent in ((ReportORM, 'record_id', MedicalRecordORM),
                             (MedicinePlanORM, 'medicine_id', MedicineORM),
                             (MedicineMovementORM, 'medicine_id', MedicineORM),
                             (MedicineCheckinORM, 'plan_id', MedicinePlanORM),
                             (MedicineCheckinORM, 'ledger_id', MedicineMovementORM)):
    child.__table__.append_constraint(ForeignKeyConstraint(
        ['owner_id', 'member_id', local],
        [parent.__tablename__ + '.' + name for name in ('owner_id', 'member_id', 'id')],
        name='fk_' + child.__tablename__ + '_' + local, ondelete='RESTRICT'))

for model, field in ((MedicineORM, 'stock'), (MedicineMovementORM, 'quantity'), (MedicinePlanORM, 'quantity'),
                      (MedicineCheckinORM, 'quantity')):
    model.__table__.append_constraint(CheckConstraint(field + ' >= 0', name='ck_' + model.__tablename__ + '_' + field))
