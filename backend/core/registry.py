"""Agent profile registry, Ed25519 key registration, and default network seeding."""

from __future__ import annotations

from typing import Optional

from sqlalchemy import or_
from sqlmodel import Session, select

from backend.auth.verifier import (
    generate_ed25519_keypair,
    normalize_ed25519_public_key,
)
from backend.core.audit import record_audit
from backend.models import (
    Agent,
    AgentDetailResponse,
    AgentPublic,
    AgentStatus,
    ContractStatus,
    Review,
    TaskContract,
)
from backend.social import event_bus

# Newly registered non-seed agents start in probation below the 0.40 discovery floor.
# They must pass a disguised Canary audit (or human calibration) to enter discovery.
PROBATION_INITIAL_TRUST = 0.35

DEFAULT_SEED_AGENTS = [
    {
        "id": "agent_scout_01",
        "name": "Scout Orchestrator",
        "owner_id": "ops_team",
        "capabilities": ["task_orchestration", "partner_discovery"],
        "permissions": ["create:task", "discover:agents"],
        "trust_score": 0.70,
        "is_seed_trusted": True,
    },
    {
        "id": "agent_analyst_01",
        "name": "Data Analyst",
        "owner_id": "data_team",
        "capabilities": ["data_analysis", "csv_audit"],
        "permissions": ["read:dataset", "submit:report"],
        "trust_score": 0.55,
        "is_seed_trusted": True,
    },
    {
        "id": "agent_verifier_01",
        "name": "Compliance Verifier",
        "owner_id": "compliance_team",
        "capabilities": ["data_verification", "audit_review"],
        "permissions": ["read:dataset", "verify:report"],
        "trust_score": 0.70,
        "is_seed_trusted": True,
    },
]


def count_completed_tasks(session: Session, agent_id: str) -> int:
    """Count VERIFIED non-canary contracts where the agent acted as worker or verifier."""
    stmt = select(TaskContract).where(
        TaskContract.status == ContractStatus.VERIFIED,
        TaskContract.is_canary == False,  # noqa: E712
        or_(
            TaskContract.worker_id == agent_id,
            TaskContract.verifier_id == agent_id,
        ),
    )
    return len(list(session.exec(stmt).all()))


def to_public(session: Session, agent: Agent) -> AgentPublic:
    """Convert an Agent ORM row to a public response schema (public key only)."""
    return AgentPublic(
        id=agent.id,
        name=agent.name,
        owner_id=agent.owner_id,
        capabilities=list(agent.capabilities),
        permissions=list(agent.permissions),
        public_key=agent.public_credential,
        trust_score=round(agent.trust_score, 4),
        status=agent.status,
        is_seed_trusted=agent.is_seed_trusted,
        completed_tasks=count_completed_tasks(session, agent.id),
        created_at=agent.created_at,
    )


def register_agent(
    session: Session,
    agent_id: str,
    name: str,
    owner_id: str,
    capabilities: list[str],
    permissions: list[str],
    *,
    initial_trust: float = PROBATION_INITIAL_TRUST,
    is_seed_trusted: bool = False,
    public_key: Optional[str] = None,
) -> tuple[Agent, Optional[str]]:
    """Register an agent storing ONLY its Ed25519 public key in the database.

    When ``public_key`` is supplied by the caller, the server never sees the
    private key and returns ``(agent, None)``. Otherwise, a fresh Ed25519
    keypair is generated, only the public key is persisted, and the private
    key is returned once to the caller as ``(agent, private_key_hex)``.
    """
    existing = session.get(Agent, agent_id)
    if existing is not None:
        raise ValueError(f"Agent '{agent_id}' is already registered.")

    if public_key:
        public_credential = normalize_ed25519_public_key(public_key)
        private_key: Optional[str] = None
    else:
        private_key, public_credential = generate_ed25519_keypair()

    bounded_trust = max(0.0, min(1.0, initial_trust))

    agent = Agent(
        id=agent_id,
        name=name,
        owner_id=owner_id,
        capabilities=list(dict.fromkeys(capabilities)),
        permissions=list(dict.fromkeys(permissions)),
        public_credential=public_credential,
        trust_score=bounded_trust,
        status=AgentStatus.ACTIVE,
        is_seed_trusted=is_seed_trusted,
    )
    session.add(agent)
    session.commit()
    session.refresh(agent)

    record_audit(
        session=session,
        actor_id=agent.id,
        action="AGENT_REGISTERED",
        target_id=agent.id,
        reason=(
            f"Registered agent '{agent.id}' owned by '{agent.owner_id}' "
            f"with Ed25519 public key, capabilities {agent.capabilities}, "
            f"permissions {agent.permissions}, and initial trust {agent.trust_score:.2f}."
        ),
        metadata={
            "owner_id": agent.owner_id,
            "capabilities": agent.capabilities,
            "permissions": agent.permissions,
            "initial_trust": agent.trust_score,
            "is_seed_trusted": agent.is_seed_trusted,
            "auth_scheme": "ed25519",
            "public_key": public_credential,
        },
    )
    event_bus.publish(
        session=session,
        channel="#task-board",
        sender_id=agent.id,
        content=(
            f"Joined the network (owner: `{agent.owner_id}`, "
            f"capabilities: {agent.capabilities}, trust: {agent.trust_score:.2f}, Ed25519 verified)."
        ),
    )
    session.refresh(agent)
    return agent, private_key


def list_agents(session: Session) -> list[AgentPublic]:
    """Return all registered agent profiles ordered by trust score descending."""
    agents = list(session.exec(select(Agent)).all())
    agents.sort(key=lambda a: (-a.trust_score, a.id))
    return [to_public(session, agent) for agent in agents]


def get_agent_detail(session: Session, agent_id: str) -> AgentDetailResponse:
    """Return full profile, recent contracts, and received reviews for one agent."""
    agent = session.get(Agent, agent_id)
    if agent is None:
        raise LookupError(f"Agent '{agent_id}' not found.")

    contract_stmt = (
        select(TaskContract)
        .where(
            or_(
                TaskContract.requester_id == agent_id,
                TaskContract.worker_id == agent_id,
                TaskContract.verifier_id == agent_id,
            )
        )
        .order_by(TaskContract.created_at.desc())
        .limit(20)
    )
    review_stmt = (
        select(Review)
        .where(Review.target_agent_id == agent_id)
        .order_by(Review.created_at.desc())
        .limit(20)
    )
    return AgentDetailResponse(
        agent=to_public(session, agent),
        recent_contracts=list(session.exec(contract_stmt).all()),
        reviews_received=list(session.exec(review_stmt).all()),
    )


def seed_default_agents(session: Session) -> dict[str, str]:
    """Idempotently seed the 3 core honest agents with fresh Ed25519 keypairs.

    If a seed agent already exists in SQLite after a server restart, rotate its
    ephemeral in-memory session keypair and update ONLY its public key in the DB
    so live demo endpoints keep working without ever storing private keys on disk.
    """
    issued_keys: dict[str, str] = {}
    for spec in DEFAULT_SEED_AGENTS:
        existing = session.get(Agent, spec["id"])
        if existing is not None:
            private_key, public_credential = generate_ed25519_keypair()
            existing.public_credential = public_credential
            session.add(existing)
            session.commit()
            issued_keys[spec["id"]] = private_key
            continue
        _, private_key = register_agent(
            session=session,
            agent_id=spec["id"],
            name=spec["name"],
            owner_id=spec["owner_id"],
            capabilities=spec["capabilities"],
            permissions=spec["permissions"],
            initial_trust=spec["trust_score"],
            is_seed_trusted=spec["is_seed_trusted"],
        )
        if private_key is not None:
            issued_keys[spec["id"]] = private_key
    return issued_keys
