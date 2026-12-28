"""Human control plane: explainable audit trail and instant kill switches."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import or_
from sqlmodel import Session, select

from backend.models import (
    AdminActionResponse,
    Agent,
    AgentStatus,
    AuditEvent,
    AuditVerifyResponse,
    ContractStatus,
    TaskContract,
    utcnow,
)
from backend.social import event_bus

HUMAN_ADMIN = "HUMAN_ADMIN"
GENESIS_HASH = "0" * 64
IN_FLIGHT_STATUSES = (
    ContractStatus.OPEN,
    ContractStatus.ASSIGNED,
    ContractStatus.SUBMITTED,
)


def _canonical_ts(ts: datetime) -> str:
    """Normalize datetime to naive UTC ISO string so SQLite round-trips hash identically."""
    if ts.tzinfo is not None:
        return ts.astimezone(timezone.utc).replace(tzinfo=None).isoformat()
    return ts.isoformat()


def compute_audit_hash(
    *,
    prev_hash: str,
    timestamp: datetime,
    actor_id: str,
    action: str,
    target_id: Optional[str],
    contract_id: Optional[str],
    reason: str,
    metadata_json: dict[str, Any],
) -> str:
    """Compute SHA-256 digest binding an AuditEvent to the previous entry's hash."""
    payload = {
        "prev_hash": prev_hash,
        "timestamp": _canonical_ts(timestamp),
        "actor_id": actor_id,
        "action": action,
        "target_id": target_id,
        "contract_id": contract_id,
        "reason": reason,
        "metadata": metadata_json or {},
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def record_audit(
    session: Session,
    actor_id: str,
    action: str,
    reason: str,
    target_id: Optional[str] = None,
    contract_id: Optional[str] = None,
    metadata: Optional[dict[str, Any]] = None,
) -> AuditEvent:
    """Append a plain-English, SHA-256 hash-chained audit event and commit it."""
    latest = session.exec(select(AuditEvent).order_by(AuditEvent.id.desc()).limit(1)).first()
    prev_hash = latest.entry_hash if (latest and latest.entry_hash) else GENESIS_HASH
    ts = utcnow()
    meta = metadata or {}
    entry_hash = compute_audit_hash(
        prev_hash=prev_hash,
        timestamp=ts,
        actor_id=actor_id,
        action=action,
        target_id=target_id,
        contract_id=contract_id,
        reason=reason,
        metadata_json=meta,
    )
    event = AuditEvent(
        timestamp=ts,
        actor_id=actor_id,
        action=action,
        target_id=target_id,
        contract_id=contract_id,
        reason=reason,
        metadata_json=meta,
        prev_hash=prev_hash,
        entry_hash=entry_hash,
    )
    session.add(event)
    session.commit()
    session.refresh(event)
    return event


def verify_audit_chain(session: Session) -> AuditVerifyResponse:
    """Recompute the full AuditEvent SHA-256 chain from genesis to detect tampering."""
    events = list(session.exec(select(AuditEvent).order_by(AuditEvent.id.asc())).all())
    if not events:
        return AuditVerifyResponse(
            valid=True,
            checked_events=0,
            head_hash=GENESIS_HASH,
            reason="Audit log is empty (genesis state valid).",
        )

    expected_prev = GENESIS_HASH
    for ev in events:
        if ev.prev_hash != expected_prev:
            return AuditVerifyResponse(
                valid=False,
                checked_events=len(events),
                head_hash=events[-1].entry_hash or GENESIS_HASH,
                broken_at_id=ev.id,
                reason=(
                    f"Chain link broken at event #{ev.id}: stored prev_hash "
                    f"'{ev.prev_hash[:12]}...' does not match expected '{expected_prev[:12]}...'."
                ),
            )
        expected_hash = compute_audit_hash(
            prev_hash=ev.prev_hash,
            timestamp=ev.timestamp,
            actor_id=ev.actor_id,
            action=ev.action,
            target_id=ev.target_id,
            contract_id=ev.contract_id,
            reason=ev.reason,
            metadata_json=ev.metadata_json or {},
        )
        if ev.entry_hash != expected_hash:
            return AuditVerifyResponse(
                valid=False,
                checked_events=len(events),
                head_hash=events[-1].entry_hash or GENESIS_HASH,
                broken_at_id=ev.id,
                reason=(
                    f"Content tampering detected at event #{ev.id} ({ev.action}): "
                    f"recomputed SHA-256 '{expected_hash[:12]}...' != stored '{ev.entry_hash[:12]}...'."
                ),
            )
        expected_prev = ev.entry_hash

    return AuditVerifyResponse(
        valid=True,
        checked_events=len(events),
        head_hash=expected_prev,
        reason=f"Verified all {len(events)} audit event(s) from genesis; zero tampering detected.",
    )


def simulate_audit_tamper_check(session: Session) -> dict[str, Any]:
    """Verify live chain, then tamper with an in-memory copy to prove detection works."""
    live = verify_audit_chain(session)
    latest = session.exec(select(AuditEvent).order_by(AuditEvent.id.desc()).limit(1)).first()
    if latest is None:
        return {
            "live_chain": live.model_dump(mode="json"),
            "simulated_tamper_detected": False,
            "detail": "No audit events exist yet to run a tamper simulation.",
        }

    tampered_reason = f"{latest.reason} [TAMPERED]"
    recomputed = compute_audit_hash(
        prev_hash=latest.prev_hash,
        timestamp=latest.timestamp,
        actor_id=latest.actor_id,
        action=latest.action,
        target_id=latest.target_id,
        contract_id=latest.contract_id,
        reason=tampered_reason,
        metadata_json=latest.metadata_json or {},
    )
    detected = recomputed != latest.entry_hash
    return {
        "live_chain": live.model_dump(mode="json"),
        "target_event_id": latest.id,
        "stored_hash": latest.entry_hash,
        "tampered_hash": recomputed,
        "simulated_tamper_detected": detected,
        "detail": (
            f"Altering event #{latest.id} in memory changed SHA-256 from "
            f"{latest.entry_hash[:12]}... to {recomputed[:12]}... — caught instantly without touching live DB."
        ),
    }


def list_audit_events(
    session: Session,
    agent_id: Optional[str] = None,
    contract_id: Optional[str] = None,
    action: Optional[str] = None,
    limit: int = 200,
) -> list[AuditEvent]:
    """Query explainable audit events with optional filters."""
    stmt = select(AuditEvent)
    if agent_id:
        stmt = stmt.where(
            or_(AuditEvent.actor_id == agent_id, AuditEvent.target_id == agent_id)
        )
    if contract_id:
        stmt = stmt.where(AuditEvent.contract_id == contract_id)
    if action:
        stmt = stmt.where(AuditEvent.action == action)
    stmt = stmt.order_by(AuditEvent.id.desc()).limit(limit)
    return list(session.exec(stmt).all())


def _halt_in_flight_contracts(session: Session, agent_ids: set[str], reason: str) -> int:
    """Mark any OPEN/ASSIGNED/SUBMITTED contracts involving halted agents as HALTED_BY_HUMAN."""
    if not agent_ids:
        return 0
    stmt = select(TaskContract).where(TaskContract.status.in_(IN_FLIGHT_STATUSES))
    contracts = list(session.exec(stmt).all())
    halted_count = 0
    now = utcnow()
    for contract in contracts:
        participants = {contract.requester_id, contract.worker_id, contract.verifier_id}
        if participants & agent_ids:
            contract.status = ContractStatus.HALTED_BY_HUMAN
            contract.completed_at = now
            contract.verification_report = {
                "passed": False,
                "reason": f"Halted by human control plane: {reason}",
            }
            session.add(contract)
            halted_count += 1
    if halted_count:
        session.commit()
    return halted_count


def halt_agent(session: Session, agent_id: str, reason: str) -> AdminActionResponse:
    """Immediately halt a single agent and stop its in-flight contracts."""
    agent = session.get(Agent, agent_id)
    if agent is None:
        raise LookupError(f"Agent '{agent_id}' not found.")

    previous_status = agent.status.value
    agent.status = AgentStatus.HALTED
    session.add(agent)
    session.commit()

    halted_contracts = _halt_in_flight_contracts(session, {agent_id}, reason)
    record_audit(
        session=session,
        actor_id=HUMAN_ADMIN,
        action="KILL_SWITCH_TRIGGERED",
        target_id=agent_id,
        reason=f"Human admin halted {agent_id} (was {previous_status}). Reason: {reason}",
        metadata={
            "previous_status": previous_status,
            "halted_contracts": halted_contracts,
        },
    )
    event_bus.publish(
        session=session,
        channel="#security-alerts",
        sender_id=HUMAN_ADMIN,
        content=(
            f"KILL SWITCH: `{agent_id}` halted ({halted_contracts} in-flight contract(s) stopped). "
            f"Reason: {reason}"
        ),
    )
    return AdminActionResponse(
        status=AgentStatus.HALTED.value,
        agent_id=agent_id,
        halted_contracts=halted_contracts,
        affected_agents=[agent_id],
        reason=reason,
    )


def halt_all_agents(session: Session, reason: str) -> AdminActionResponse:
    """Global emergency stop across every agent in the network."""
    agents = list(session.exec(select(Agent)).all())
    affected: list[str] = []
    for agent in agents:
        if agent.status != AgentStatus.HALTED:
            agent.status = AgentStatus.HALTED
            session.add(agent)
        affected.append(agent.id)
    session.commit()

    halted_contracts = _halt_in_flight_contracts(session, set(affected), reason)
    record_audit(
        session=session,
        actor_id=HUMAN_ADMIN,
        action="GLOBAL_KILL_SWITCH_TRIGGERED",
        target_id="*",
        reason=f"Global emergency stop halted {len(affected)} agent(s). Reason: {reason}",
        metadata={
            "affected_agents": affected,
            "halted_contracts": halted_contracts,
        },
    )
    event_bus.publish(
        session=session,
        channel="#security-alerts",
        sender_id=HUMAN_ADMIN,
        content=(
            f"GLOBAL KILL SWITCH: halted {len(affected)} agent(s) and "
            f"{halted_contracts} in-flight contract(s). Reason: {reason}"
        ),
    )
    return AdminActionResponse(
        status=AgentStatus.HALTED.value,
        agent_id="*",
        halted_contracts=halted_contracts,
        affected_agents=affected,
        reason=reason,
    )


def resume_agent(session: Session, agent_id: str, reason: str) -> AdminActionResponse:
    """Restore a halted or quarantined agent back to ACTIVE with a human reason."""
    agent = session.get(Agent, agent_id)
    if agent is None:
        raise LookupError(f"Agent '{agent_id}' not found.")

    previous_status = agent.status.value
    agent.status = AgentStatus.ACTIVE
    session.add(agent)
    session.commit()

    record_audit(
        session=session,
        actor_id=HUMAN_ADMIN,
        action="AGENT_RESUMED",
        target_id=agent_id,
        reason=f"Human admin resumed {agent_id} (was {previous_status}). Reason: {reason}",
        metadata={"previous_status": previous_status},
    )
    event_bus.publish(
        session=session,
        channel="#task-board",
        sender_id=HUMAN_ADMIN,
        content=f"Agent `{agent_id}` resumed to ACTIVE. Reason: {reason}",
    )
    return AdminActionResponse(
        status=AgentStatus.ACTIVE.value,
        agent_id=agent_id,
        halted_contracts=0,
        affected_agents=[agent_id],
        reason=reason,
    )


def set_agent_trust(
    session: Session, agent_id: str, new_trust: float, reason: str
) -> dict[str, Any]:
    """Allow a human operator to calibrate an agent's trust score with full audit trail."""
    agent = session.get(Agent, agent_id)
    if agent is None:
        raise LookupError(f"Agent '{agent_id}' not found.")

    before = round(agent.trust_score, 4)
    after = round(max(0.0, min(1.0, float(new_trust))), 4)
    delta = round(after - before, 4)

    agent.trust_score = after
    session.add(agent)
    session.commit()
    session.refresh(agent)

    record_audit(
        session=session,
        actor_id=HUMAN_ADMIN,
        action="TRUST_ADJUSTED_BY_HUMAN",
        target_id=agent_id,
        reason=(
            f"Human operator set '{agent_id}' trust score from {before:.4f} to {after:.4f} "
            f"(delta {delta:+.4f}). Reason: {reason}"
        ),
        metadata={"trust_before": before, "trust_after": after, "delta": delta},
    )
    channel = "#security-alerts" if after < 0.40 else "#task-board"
    event_bus.publish(
        session=session,
        channel=channel,
        sender_id=HUMAN_ADMIN,
        content=(
            f"Trust calibrated for `{agent_id}`: {before:.2f} -> {after:.2f} ({delta:+.2f}). "
            f"Reason: {reason}"
        ),
    )
    return {
        "agent_id": agent_id,
        "trust_before": before,
        "trust_after": after,
        "delta": delta,
        "below_discovery_floor": after < 0.40,
        "reason": reason,
    }
