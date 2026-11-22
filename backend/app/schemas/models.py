from datetime import date
import re
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator
from app.schemas.ai import AnswerCard, FollowUpQuestion, Intent


class AuthLoginRequest(BaseModel):
    code: str = ""
    nickname: str = "微信用户"
    avatar_url: str = Field(default="", alias="avatarUrl")

    model_config = {"populate_by_name": True}


class UserProfile(BaseModel):
    id: str
    openid: str = ""
    nickname: str = "微信用户"
    avatar_url: str = Field(default="", alias="avatarUrl")

    model_config = {"populate_by_name": True}


class AuthLoginResponse(BaseModel):
    token: str
    access_token: str = Field(alias="accessToken")
    user: UserProfile
    expires_in: int = Field(alias="expiresIn")
    refresh_token: str = Field(default="", alias="refreshToken")

    model_config = {"populate_by_name": True}


class AuthRefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=32, max_length=256, alias="refreshToken")

    model_config = {"populate_by_name": True}


class HealthProfile(BaseModel):
    id: str = ""
    name: str = ""
    sex: str = ""
    age: int = Field(default=0, ge=0, le=130)
    height: int = Field(default=0, ge=0, le=260)
    weight: int = Field(default=0, ge=0, le=500)
    allergy: str = ""
    disease: str = ""
    family_history: str = Field(default="", alias="familyHistory")
    member_id: str | None = None
    allergy_status: Literal['unknown', 'none', 'known'] = 'unknown'
    disease_status: Literal['unknown', 'none', 'known'] = 'unknown'
    family_history_status: Literal['unknown', 'none', 'known'] = 'unknown'
    age_years: int | None = Field(default=None, ge=0, le=130, strict=True)
    height_cm: float | None = Field(default=None, gt=0, le=260, allow_inf_nan=False)
    weight_kg: float | None = Field(default=None, gt=0, le=500, allow_inf_nan=False)

    @field_validator('age', 'height', 'weight', mode='before')
    @classmethod
    def unknown_legacy_number(cls, value):
        return 0 if value is None or value == '' else value

    model_config = {"populate_by_name": True}


class Medicine(BaseModel):
    id: str = ""
    owner_id: str = ""
    group_id: str = ""
    batch_number: str = ""
    low_stock_threshold: int = Field(default=5, strict=True, ge=0)
    expiry_days: int = Field(default=30, strict=True, ge=0)
    version: int = 0
    name: str
    dose: str = ""
    specification: str = ""
    manufacturer: str = ""
    approval_number: str = ""
    stock: int = Field(default=0, strict=True, ge=0)
    stock_unit: str = ""
    stock_verified: bool = False
    expire: str = ""
    risk: str = ""
    image_path: str = Field(default="", alias="imagePath")
    ocr_output_dir: str = Field(default="", alias="ocrOutputDir")

    model_config = {"populate_by_name": True}


class MedicineWrite(Medicine):
    @field_validator("name", "stock_unit")
    @classmethod
    def trim_fields(cls, value: str) -> str:
        return value.strip()

    @field_validator("name")
    @classmethod
    def require_name(cls, value: str) -> str:
        if not value:
            raise ValueError("药品名称不能为空")
        return value

    @field_validator("expire")
    @classmethod
    def validate_expire(cls, value: str) -> str:
        if value:
            if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
                raise ValueError("有效期必须使用 YYYY-MM-DD")
            date.fromisoformat(value)
        return value


class MedicineRestockRequest(BaseModel):
    quantity: int = Field(strict=True, gt=0)
    request_id: str = Field(min_length=1, max_length=128)


class MedicineSearchResult(BaseModel):
    id: str
    name: str
    content: str
    source_url: str
    status: Literal["approved"] = "approved"
    section_name: str


class MedicineSearchResponse(BaseModel):
    status: Literal["ready", "empty", "unavailable"]
    results: list[MedicineSearchResult] = Field(default_factory=list)
    message: str


class LeafletImportRequest(BaseModel):
    generic_name: str
    brand_name: str = ""
    dosage_form: str = ""
    specification: str = ""
    manufacturer: str = ""
    approval_number: str = ""
    published_at: str = ""
    candidate_id: str = ""
    content_hash: str = ""
    confirmed: bool = False
    sections: dict[str, str] = Field(default_factory=dict)


class LeafletDraftRequest(BaseModel):
    generic_name: str
    brand_name: str = ""
    dosage_form: str = ""
    specification: str = ""
    manufacturer: str = ""
    approval_number: str = ""
    sections: dict[str, str] = Field(default_factory=dict)


class LeafletDiscoverRequest(BaseModel):
    generic_name: str
    manufacturer: str = ""
    approval_number: str = ""
    specification: str = ""


class LeafletCandidate(BaseModel):
    source_type: str
    source_url: str
    title: str = ""
    confidence: float
    candidate_id: str = ""
    content_hash: str = ""
    authority: str = "encyclopedia"
    missing_identity_fields: list[str] = Field(default_factory=list)
    conflicting_fields: list[str] = Field(default_factory=list)
    sections_found: list[str] = Field(default_factory=list)
    sections: dict[str, str] = Field(default_factory=dict)
    missing_sections: list[str] = Field(default_factory=list)
    matched_fields: list[str] = Field(default_factory=list, alias="matchedFields")
    mismatched_fields: list[str] = Field(default_factory=list, alias="mismatchedFields")
    http_status: int = Field(default=0, alias="httpStatus")
    attempts: int = 1
    elapsed_ms: int = Field(default=0, alias="elapsedMs")
    status: str = "candidate"
    reason: str = ""

    model_config = {"populate_by_name": True}


class LeafletSourceLink(BaseModel):
    title: str
    url: str


class LeafletSourcePreviewRequest(BaseModel):
    generic_name: str = Field(alias="genericName", min_length=1, max_length=128)
    source_url: str = Field(alias="sourceUrl", min_length=1, max_length=2048)
    brand_name: str = Field(default="", alias="brandName", max_length=128)
    dosage_form: str = Field(default="", alias="dosageForm", max_length=64)
    specification: str = Field(default="", max_length=128)
    manufacturer: str = Field(default="", max_length=255)
    approval_number: str = Field(default="", alias="approvalNumber", max_length=128)

    model_config = {"populate_by_name": True}


class LeafletSourcePreviewResponse(BaseModel):
    preview_id: str = Field(alias="previewId")
    content_hash: str = Field(alias="contentHash")
    generic_name: str = Field(alias="genericName")
    source_url: str = Field(alias="sourceUrl")
    source_title: str = Field(default="", alias="sourceTitle")
    content_type: str = Field(default="", alias="contentType")
    identity_status: Literal["verified", "partial", "conflict", "unverified"] = Field(alias="identityStatus")
    matched_fields: list[str] = Field(default_factory=list, alias="matchedFields")
    missing_fields: list[str] = Field(default_factory=list, alias="missingFields")
    conflicting_fields: list[str] = Field(default_factory=list, alias="conflictingFields")
    sections: dict[str, str] = Field(default_factory=dict)
    message: str

    model_config = {"populate_by_name": True}


class LeafletSourceConfirmRequest(BaseModel):
    preview_id: str = Field(alias="previewId", min_length=1, max_length=64)
    content_hash: str = Field(alias="contentHash", min_length=1, max_length=64)
    confirmed: bool = False
    generic_name: str = Field(alias="genericName", min_length=1, max_length=128)
    brand_name: str = Field(default="", alias="brandName", max_length=128)
    dosage_form: str = Field(default="", alias="dosageForm", max_length=64)
    specification: str = Field(default="", max_length=128)
    manufacturer: str = Field(default="", max_length=255)
    approval_number: str = Field(default="", alias="approvalNumber", max_length=128)
    sections: dict[str, str] = Field(default_factory=dict)

    model_config = {"populate_by_name": True}


class LeafletDiscoverResponse(BaseModel):
    generic_name: str
    candidates: list[LeafletCandidate] = Field(default_factory=list)
    source_links: list[LeafletSourceLink] = Field(default_factory=list)


class LeafletReviewRequest(BaseModel):
    note: str = ""


class LeafletSection(BaseModel):
    id: str
    section_name: str
    section_order: int
    content: str


class LeafletImportResponse(BaseModel):
    id: str
    generic_name: str
    brand_name: str
    dosage_form: str
    specification: str
    manufacturer: str
    approval_number: str
    source_url: str
    source_type: str
    raw_file_path: str
    content_type: str
    content_hash: str
    status: str
    confirmed_by: str = ""
    confirmed_at: str | None = None
    index_status: str = "pending"
    reviewed_by: str = Field(default="", alias="reviewedBy")
    reviewed_at: str | None = Field(default=None, alias="reviewedAt")
    review_note: str = Field(default="", alias="reviewNote")
    sections: list[LeafletSection] = Field(default_factory=list)

    model_config = {"populate_by_name": True}


class MedicalRecordItem(BaseModel):
    id: str = ""
    position: int = 0
    label: str
    value: str = ""
    unit: str = ""
    reference: str = ""
    status: str = "normal"


class MedicalRecord(BaseModel):
    id: str = ""
    owner_id: str = ""
    title: str
    date: str = ""
    status: str = "已确认"
    content: str = ""
    items: list[MedicalRecordItem] = Field(default_factory=list)


class OcrConfirmRequest(BaseModel):
    confirmed: bool = False
    record_date: str = Field(default="", alias="recordDate")
    source_type: str = Field(default="report", alias="sourceType")
    review_reason: str = Field(default="", alias="reviewReason")
    title: str = ""
    fields: list[dict[str, Any]] = Field(default_factory=list)
    texts: list[str] = Field(default_factory=list)
    stored_file: str = Field(default="", alias="storedFile")
    output_dir: str = Field(default="", alias="outputDir")
    profile_id: str = Field(default="profile_001", alias="profileId")
    leaflet_candidate: LeafletCandidate | None = Field(default=None, alias="leafletCandidate")

    model_config = {"populate_by_name": True}


class OcrConfirmResponse(BaseModel):
    source_type: str = Field(alias="sourceType")
    record: MedicalRecord | None = None
    medicine: Medicine | None = None
    leaflet_candidate: LeafletCandidate | None = Field(default=None, alias="leafletCandidate")
    leaflet: LeafletImportResponse | None = None
    message: str

    model_config = {"populate_by_name": True}


class ReportAttachment(BaseModel):
    name: str = ""
    url: str = ""
    size: int = 0


class ReportOcrPayload(BaseModel):
    fields: list[dict[str, Any]] = Field(default_factory=list)
    texts: list[str] = Field(default_factory=list)
    stored_file: str = Field(default="", alias="storedFile")
    output_dir: str = Field(default="", alias="outputDir")

    model_config = {"populate_by_name": True}


class ReportCreateRequest(BaseModel):
    confirmed: bool = False
    name: str
    category: str = "体检报告"
    entry_time: str = Field(default="", alias="entryTime")
    report_time: str = Field(default="", alias="reportTime")
    remark: str = ""
    images: list[ReportAttachment] = Field(default_factory=list)
    files: list[ReportAttachment] = Field(default_factory=list)
    ocr: ReportOcrPayload = Field(default_factory=ReportOcrPayload)

    model_config = {"populate_by_name": True}


class ReportCreateResponse(BaseModel):
    id: str
    record_id: str = Field(alias="recordId")
    message: str

    model_config = {"populate_by_name": True}


class ReportListItem(BaseModel):
    id: str
    record_id: str = Field(alias="recordId")
    name: str
    category: str
    entry_time: str = Field(alias="entryTime")
    report_time: str = Field(alias="reportTime")
    remark: str = ""
    images: list[ReportAttachment] = Field(default_factory=list)
    files: list[ReportAttachment] = Field(default_factory=list)
    stored_file: str = Field(default="", alias="storedFile")
    output_dir: str = Field(default="", alias="outputDir")
    status: str = "已归档"
    items: list[MedicalRecordItem] = Field(default_factory=list)

    model_config = {"populate_by_name": True}


class VisitRecordWrite(BaseModel):
    visit_date: str = Field(alias="visitDate", min_length=10, max_length=10)
    hospital: str = Field(default="", max_length=255)
    department: str = Field(default="", max_length=128)
    diagnosis: str = Field(min_length=1, max_length=512)
    symptoms: str = Field(default="", max_length=5000)
    advice: str = Field(default="", max_length=5000)
    medications: str = Field(default="", max_length=3000)
    notes: str = Field(default="", max_length=5000)

    @field_validator("visit_date")
    @classmethod
    def validate_visit_date(cls, value):
        try:
            return date.fromisoformat(value).isoformat()
        except ValueError as exc:
            raise ValueError("就诊日期须为有效日期 YYYY-MM-DD") from exc

    @field_validator("hospital", "department", "diagnosis", "symptoms", "advice", "medications", "notes")
    @classmethod
    def trim_visit_fields(cls, value, info):
        value = value.strip()
        if info.field_name == "diagnosis" and not value:
            raise ValueError("诊断不能为空")
        return value

    model_config = {"populate_by_name": True}


class VisitRecord(VisitRecordWrite):
    id: str
    created_at: str = Field(alias="createdAt")

    model_config = {"populate_by_name": True}


class ChatHistoryMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=2000)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    history: list[ChatHistoryMessage] = Field(default_factory=list, max_length=20)
    context: dict[str, Any] | None = None


class RagSource(BaseModel):
    id: str
    title: str
    source_type: str
    excerpt: str
    score: float = 0.0
    metadata: dict[str, Any] = Field(default_factory=dict)


class ChatResponse(BaseModel):
    role: str = "assistant"
    content: str
    sources: list[RagSource] = Field(default_factory=list)
    safety_notice: str = "回答仅供健康资料整理与风险提示，不替代医生诊断。"
    requires_clinician: bool = False
    status: Literal['ready', 'empty', 'needs_clarification', 'unavailable', 'limited'] = 'ready'
    intent: Intent = 'conversation'
    cards: list[AnswerCard] = Field(default_factory=list)
    questions: list[FollowUpQuestion] = Field(default_factory=list)
    session_id: str = ''


class MedicineMovementRequest(BaseModel):
    kind: Literal["consume", "discard", "stocktake", "restock"]
    quantity: int = Field(strict=True, ge=0)
    request_id: str = Field(min_length=1, max_length=128)
    batch_id: str | None = None

    @field_validator("request_id")
    @classmethod
    def nonblank_request(cls, value):
        if not value.strip():
            raise ValueError("request_id cannot be blank")
        return value


class MedicineUndoRequest(BaseModel):
    request_id: str = Field(min_length=1, max_length=128)


class MedicinePlanWrite(BaseModel):
    times: list[str] = Field(min_length=1, max_length=24)
    quantity: int = Field(strict=True, gt=0)
    start_date: date
    end_date: date | None = None
    active: bool = True

    @field_validator("times")
    @classmethod
    def valid_times(cls, values):
        if len(set(values)) != len(values) or any(not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value) for value in values):
            raise ValueError("times must contain unique HH:MM values")
        return sorted(values)


class MedicineCheckinRequest(BaseModel):
    date: date
    time: str = Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    request_id: str = Field(min_length=1, max_length=128)
    batch_id: str | None = None
