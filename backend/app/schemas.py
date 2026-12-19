"""Pydantic request/response schemas for the REST API."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Severity = Literal["Critical", "High", "Medium", "Low"]
Status = Literal["Open", "Investigating", "Awaiting Approval", "Resolved", "Closed", "Reopened"]


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------- incidents
class IncidentCreate(BaseModel):
    title: str = Field(min_length=5, max_length=300)
    description: str = Field(min_length=10, max_length=5000)
    application: str = Field(default="Unknown", min_length=1, max_length=120)
    environment: str = Field(default="Production", max_length=40)
    severity: Severity = "Medium"
    category: str = Field(default="Other", max_length=40)
    assigned_team: str | None = Field(default=None, max_length=120)
    error_codes: list[str] = Field(default_factory=list, max_length=20)
    symptoms: list[str] = Field(default_factory=list, max_length=30)
    start_investigation: bool = False

    @field_validator("title", "description", "application")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("must not be blank")
        return v


class IncidentUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=5, max_length=300)
    description: str | None = Field(default=None, max_length=5000)
    application: str | None = Field(default=None, max_length=120)
    environment: str | None = Field(default=None, max_length=40)
    severity: Severity | None = None
    status: Status | None = None
    category: str | None = Field(default=None, max_length=40)
    assigned_team: str | None = Field(default=None, max_length=120)
    root_cause: str | None = Field(default=None, max_length=5000)
    root_cause_category: str | None = Field(default=None, max_length=60)
    resolution: str | None = Field(default=None, max_length=5000)
    actor: str | None = Field(default=None, max_length=120)


class IncidentEventOut(ORMModel):
    id: int
    event_type: str
    message: str
    actor: str
    data: dict[str, Any] = {}
    created_at: datetime


class IncidentOut(ORMModel):
    id: str
    title: str
    description: str
    application: str
    environment: str
    severity: str
    status: str
    category: str
    assigned_team: str | None
    root_cause: str | None
    root_cause_category: str | None
    resolution: str | None
    error_codes: list[str] = []
    symptoms: list[str] = []
    source: str
    is_synthetic: bool
    reopened_count: int
    created_at: datetime
    updated_at: datetime
    resolved_at: datetime | None


class IncidentDetail(IncidentOut):
    events: list[IncidentEventOut] = []
    investigations: list["InvestigationSummary"] = []
    approvals: list["ApprovalOut"] = []


class IncidentList(BaseModel):
    items: list[IncidentOut]
    total: int


# ------------------------------------------------------------ investigations
class InvestigationCreate(BaseModel):
    incident_id: str = Field(pattern=r"^INC-\d{4,}$")


class InvestigationSummary(ORMModel):
    id: str
    incident_id: str
    conversation_id: str | None
    status: str
    confidence: float | None
    llm_mode: str | None
    retrieval_mode: str | None
    created_at: datetime
    completed_at: datetime | None


class InvestigationOut(InvestigationSummary):
    stages: list[dict[str, Any]] = []
    classification: dict[str, Any] = {}
    entities: dict[str, Any] = {}
    retrieved_docs: list[dict[str, Any]] = []
    historical_incidents: list[dict[str, Any]] = []
    root_cause: dict[str, Any] = {}
    confidence_breakdown: dict[str, Any] = {}
    recommendations: list[dict[str, Any]] = []
    safety_review: dict[str, Any] = {}
    verification: dict[str, Any] = {}
    error: str | None
    updated_at: datetime
    incident: IncidentOut | None = None
    approvals: list["ApprovalOut"] = []


# ----------------------------------------------------------------- approvals
class ApprovalOut(ORMModel):
    id: str
    investigation_id: str
    incident_id: str
    action_title: str
    action_description: str
    procedure_id: str | None
    risk_level: str
    reason: str
    evidence: list[dict[str, Any]] = []
    status: str
    approver: str | None
    decision_comment: str | None
    decided_at: datetime | None
    execution_status: str
    execution_result: dict[str, Any] = {}
    executed_at: datetime | None
    created_at: datetime


class ApprovalDecision(BaseModel):
    approver: str = Field(min_length=2, max_length=120)
    comment: str | None = Field(default=None, max_length=2000)


class ApprovalDecisionResult(BaseModel):
    approval: ApprovalOut
    incident: IncidentOut
    assistant_message: "MessageOut | None" = None


# ---------------------------------------------------------------------- chat
class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    conversation_id: str | None = Field(default=None, max_length=40)

    @field_validator("message")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("message must not be blank")
        return v.strip()


class MessageOut(ORMModel):
    id: int
    conversation_id: str
    role: str
    content: str
    meta: dict[str, Any] = {}
    created_at: datetime


class ConversationSummary(ORMModel):
    id: str
    title: str
    incident_id: str | None
    created_at: datetime
    updated_at: datetime
    message_count: int = 0


class ConversationOut(ConversationSummary):
    messages: list[MessageOut] = []


class ChatResponse(BaseModel):
    conversation_id: str
    user_message: MessageOut
    assistant_message: MessageOut
    incident_id: str | None = None
    investigation_id: str | None = None


# ----------------------------------------------------------------- knowledge
class KnowledgeDocumentOut(ORMModel):
    id: str
    title: str
    filename: str
    source_type: str
    category: str
    application: str
    incident_id: str | None
    related_incidents: list[str] = []
    error_codes: list[str] = []
    size_bytes: int
    chunk_count: int
    status: str
    origin: str
    is_synthetic: bool
    error: str | None
    uploaded_at: datetime
    indexed_at: datetime | None


class KnowledgeDocumentDetail(KnowledgeDocumentOut):
    content: str
    chunks: list[dict[str, Any]] = []
    related_incident_records: list[IncidentOut] = []


class KnowledgeSearchRequest(BaseModel):
    query: str = Field(min_length=2, max_length=2000)
    top_k: int | None = Field(default=None, ge=1, le=20)
    source_types: list[str] | None = None
    include_below_threshold: bool = False


class SearchHit(BaseModel):
    chunk_id: str
    doc_id: str
    title: str
    source_type: str
    section: str | None = None
    text: str
    score: float
    dense_score: float | None = None
    lexical_score: float | None = None
    above_threshold: bool = True
    metadata: dict[str, Any] = {}


class KnowledgeSearchResponse(BaseModel):
    query: str
    mode: str
    threshold: float
    hits: list[SearchHit]
    filtered_out: int = 0


class ReindexResponse(BaseModel):
    documents: int
    chunks: int
    vector_index: str
    embedding_model: str | None
    duration_seconds: float
    errors: list[str] = []


# ------------------------------------------------------------------ settings
class SettingsUpdate(BaseModel):
    llm_model: str | None = Field(default=None, max_length=100)
    embedding_model: str | None = Field(default=None, max_length=100)
    llm_temperature: float | None = Field(default=None, ge=0, le=1.5)
    retrieval_top_k: int | None = Field(default=None, ge=1, le=20)
    relevance_threshold: float | None = Field(default=None, ge=0, le=1)
    lexical_relevance_threshold: float | None = Field(default=None, ge=0, le=1)
    hybrid_alpha: float | None = Field(default=None, ge=0, le=1)
    chunk_size: int | None = Field(default=None, ge=200, le=4000)
    chunk_overlap: int | None = Field(default=None, ge=0, le=1000)
    min_confidence_for_remediation: float | None = Field(default=None, ge=0, le=1)
    allow_extractive_fallback: bool | None = None


IncidentDetail.model_rebuild()
InvestigationOut.model_rebuild()
ApprovalDecisionResult.model_rebuild()
