"""SQLModel database tables and Pydantic v2 API schemas."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional
from uuid import uuid4

from pydantic import BaseModel, Field as PydanticField
from sqlalchemy import JSON, Column, UniqueConstraint
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    """Return current UTC timestamp."""
    return datetime.now(timezone.utc)


def new_uuid() -> str:
    """Return a random UUID4 string."""
    return str(uuid4())


class AgentStatus(str, Enum):
    ACTIVE = "ACTIVE"
    HALTED = "HALTED"
    QUARANTINED = "QUARANTINED"


class ContractStatus(str, Enum):
    OPEN = "OPEN"
    ASSIGNED = "ASSIGNED"
    SUBMITTED = "SUBMITTED"
    VERIFIED = "VERIFIED"
    REJECTED_BAD_WORK = "REJECTED_BAD_WORK"
    HALTED_BY_HUMAN = "HALTED_BY_HUMAN"
    ROLLED_BACK = "ROLLED_BACK"


class Agent(SQLModel, table=True):
    """Registered agent profile, least-privilege permissions, public key, and trust."""

    id: str = Field(primary_key=True)
    name: str
    owner_id: str = Field(index=True)
    capabilities: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    permissions: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    # Phase 2: "ed25519:<hex public key>" — zero private keys stored on server.
    public_credential: str
    trust_score: float = Field(default=0.50, ge=0.0, le=1.0)
    status: AgentStatus = Field(default=AgentStatus.ACTIVE)
    is_seed_trusted: bool = Field(default=False)
    created_at: datetime = Field(default_factory=utcnow)


class TaskContract(SQLModel, table=True):
    """Task ledger record for 3-agent teamwork and disguised canary audits."""

    id: str = Field(default_factory=new_uuid, primary_key=True)
    requester_id: str = Field(foreign_key="agent.id", index=True)
    worker_id: Optional[str] = Field(default=None, foreign_key="agent.id", index=True)
    verifier_id: Optional[str] = Field(default=None, foreign_key="agent.id", index=True)
    required_capability: str
    required_permissions: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    input_payload: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    output_payload: Optional[dict[str, Any]] = Field(default=None, sa_column=Column(JSON))
    verification_report: Optional[dict[str, Any]] = Field(default=None, sa_column=Column(JSON))
    status: ContractStatus = Field(default=ContractStatus.OPEN, index=True)
    parent_contract_id: Optional[str] = Field(default=None, index=True)
    is_canary: bool = Field(default=False, index=True)
    expected_metrics: Optional[dict[str, Any]] = Field(default=None, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=utcnow)
    completed_at: Optional[datetime] = Field(default=None)


class Review(SQLModel, table=True):
    """Contract-gated reputation review, weighted by reviewer trust and tenure."""

    __table_args__ = (
        UniqueConstraint("contract_id", "reviewer_id", name="uq_review_contract_reviewer"),
    )

    id: str = Field(default_factory=new_uuid, primary_key=True)
    contract_id: str = Field(foreign_key="taskcontract.id", index=True)
    reviewer_id: str = Field(foreign_key="agent.id", index=True)
    target_agent_id: str = Field(foreign_key="agent.id", index=True)
    rating: float = Field(ge=0.0, le=1.0)
    weight_applied: float = Field(default=0.0)
    reason: str
    flagged_as_sybil: bool = Field(default=False)
    created_at: datetime = Field(default_factory=utcnow)


class ActionLedger(SQLModel, table=True):
    """Append-only state transition journal enabling cascading saga rollbacks."""

    id: Optional[int] = Field(default=None, primary_key=True)
    contract_id: str = Field(foreign_key="taskcontract.id", index=True)
    parent_contract_id: Optional[str] = Field(default=None, index=True)
    step_name: str = Field(index=True)
    actor_id: str = Field(index=True)
    before_state: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    after_state: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    rolled_back: bool = Field(default=False, index=True)
    timestamp: datetime = Field(default_factory=utcnow, index=True)


class AuditEvent(SQLModel, table=True):
    """Plain-English, SHA-256 hash-chained tamper-evident audit record."""

    id: Optional[int] = Field(default=None, primary_key=True)
    timestamp: datetime = Field(default_factory=utcnow, index=True)
    actor_id: str = Field(index=True)
    action: str = Field(index=True)
    target_id: Optional[str] = Field(default=None, index=True)
    contract_id: Optional[str] = Field(default=None, index=True)
    reason: str
    metadata_json: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column("metadata", JSON)
    )
    prev_hash: str = Field(default="0" * 64)
    entry_hash: str = Field(default="", index=True)


class ChannelMessage(SQLModel, table=True):
    """Slack-style internal social feed message."""

    id: Optional[int] = Field(default=None, primary_key=True)
    channel: str = Field(index=True)
    thread_id: Optional[str] = Field(default=None, index=True)
    sender_id: str
    content: str
    timestamp: datetime = Field(default_factory=utcnow, index=True)


class UsedNonce(SQLModel, table=True):
    """Persisted nonce table preventing request replay attacks."""

    __table_args__ = (
        UniqueConstraint("agent_id", "nonce", name="uq_agent_nonce"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    agent_id: str = Field(index=True)
    nonce: str = Field(index=True)
    seen_at: datetime = Field(default_factory=utcnow)


# ---------------------------------------------------------------------------
# API Request / Response Schemas (Pydantic v2)
# ---------------------------------------------------------------------------


class AgentRegisterRequest(BaseModel):
    id: str = PydanticField(min_length=2, max_length=64)
    name: str = PydanticField(min_length=1, max_length=120)
    owner_id: str = PydanticField(min_length=1, max_length=64)
    capabilities: list[str] = PydanticField(default_factory=list)
    permissions: list[str] = PydanticField(default_factory=list)
    # Optional caller-supplied Ed25519 public key (hex or "ed25519:<hex>").
    # When supplied, the server never even generates or sees the private key.
    public_key: Optional[str] = None


class AgentPublic(BaseModel):
    id: str
    name: str
    owner_id: str
    capabilities: list[str]
    permissions: list[str]
    public_key: str
    trust_score: float
    status: AgentStatus
    is_seed_trusted: bool
    completed_tasks: int = 0
    created_at: datetime


class AgentRegisterResponse(BaseModel):
    agent: AgentPublic
    public_key: str
    private_key: Optional[str] = None
    auth_scheme: str = "ed25519"


class AgentDetailResponse(BaseModel):
    agent: AgentPublic
    recent_contracts: list[TaskContract]
    reviews_received: list[Review]


class DiscoverRequest(BaseModel):
    requester_id: str
    required_capability: str
    required_permissions: list[str] = PydanticField(default_factory=list)
    min_trust: float = PydanticField(default=0.40, ge=0.0, le=1.0)
    exclude_agents: list[str] = PydanticField(default_factory=list)


class CandidateSummary(BaseModel):
    agent_id: str
    name: str
    owner_id: str
    trust_score: float
    completed_tasks: int
    capabilities: list[str]
    permissions: list[str]


class DiscoverResponse(BaseModel):
    selected: Optional[CandidateSummary]
    candidates: list[CandidateSummary]
    filtered_out_count: int
    selection_reason: str


class ContractCreateRequest(BaseModel):
    requester_id: str
    required_capability: str
    required_permissions: list[str] = PydanticField(default_factory=list)
    input_payload: dict[str, Any] = PydanticField(default_factory=dict)
    worker_id: Optional[str] = None
    verifier_id: Optional[str] = None
    parent_contract_id: Optional[str] = None


class ContractAcceptRequest(BaseModel):
    worker_id: Optional[str] = None


class ContractSubmitRequest(BaseModel):
    output_payload: dict[str, Any]


class ContractVerifyRequest(BaseModel):
    passed: bool
    reason: str
    expected_metrics: dict[str, Any] = PydanticField(default_factory=dict)
    mismatches: dict[str, Any] = PydanticField(default_factory=dict)
    reasoning_mode: Optional[str] = None
    llm_model: Optional[str] = None
    llm_latency_ms: Optional[int] = None


class ReviewCreateRequest(BaseModel):
    contract_id: str
    reviewer_id: Optional[str] = None
    target_agent_id: str
    rating: float = PydanticField(ge=0.0, le=1.0)
    reason: str = PydanticField(min_length=1, max_length=500)


class ReviewResponse(BaseModel):
    review: Review
    status: str
    target_trust_before: float
    target_trust_after: float
    delta_applied: float
    penalty_applied: float
    reviewer_weight: float
    reviewer_status: AgentStatus
    detail: str


class AdminActionRequest(BaseModel):
    reason: str = PydanticField(default="Operator intervention via human control plane.")


class AdminActionResponse(BaseModel):
    status: str
    agent_id: Optional[str] = None
    halted_contracts: int = 0
    affected_agents: list[str] = PydanticField(default_factory=list)
    reason: str


class TrustAdjustRequest(BaseModel):
    trust_score: float = PydanticField(ge=0.0, le=1.0)
    reason: str = PydanticField(default="Manual trust calibration by human operator.")


class ChannelPostRequest(BaseModel):
    channel: str = PydanticField(pattern=r"^#(task-board|work-threads|security-alerts)$")
    content: str = PydanticField(min_length=1, max_length=1000)
    thread_id: Optional[str] = None


class DemoTeamworkRequest(BaseModel):
    amount_column: str = "Total"
    anomaly_threshold: float = PydanticField(default=900.0, ge=0.0)
    goal: Optional[str] = PydanticField(default=None, max_length=300)
    worker_id: Optional[str] = None
    verifier_id: Optional[str] = None


class AgentSpecParseRequest(BaseModel):
    prompt: str = PydanticField(min_length=3, max_length=800)


class CustomAgentCreateRequest(BaseModel):
    id: Optional[str] = PydanticField(default=None, max_length=64)
    name: str = PydanticField(min_length=2, max_length=120)
    owner_id: str = PydanticField(default="custom_team", min_length=1, max_length=64)
    capabilities: list[str] = PydanticField(default_factory=list)
    permissions: list[str] = PydanticField(default_factory=list)
    initial_trust: float = PydanticField(default=0.35, ge=0.0, le=1.0)
    behavior: str = PydanticField(default="honest", pattern=r"^(honest|cheater)$")


class AuditVerifyResponse(BaseModel):
    valid: bool
    checked_events: int
    head_hash: str
    broken_at_id: Optional[int] = None
    reason: str


class CanaryInjectRequest(BaseModel):
    target_agent_id: Optional[str] = None
    amount_column: str = "Total"
    anomaly_threshold: Optional[float] = None
    reason: str = PydanticField(default="Scheduled proactive canary trust audit.")


class CanaryInjectResponse(BaseModel):
    contract_id: str
    target_agent_id: str
    outcome: str
    passed: bool
    worker_executed: bool
    trust_before: float
    trust_after: float
    agent_status: AgentStatus
    expected_metrics: dict[str, Any]
    submitted_metrics: Optional[dict[str, Any]] = None
    mismatches: dict[str, Any] = PydanticField(default_factory=dict)
    detail: str


class UndoContractResponse(BaseModel):
    root_contract_id: str
    affected_contracts: list[str]
    steps_rolled_back: int
    already_rolled_back: bool
    restored_trust_scores: dict[str, float]
    restored_agent_statuses: dict[str, str]
    deleted_review_ids: list[str]
    reason: str
