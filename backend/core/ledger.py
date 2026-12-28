"""Append-only ActionLedger and cascading Saga Undo rollback."""

from __future__ import annotations

from collections import deque
from typing import Any, Optional

from sqlmodel import Session, select

from backend.core.audit import HUMAN_ADMIN, record_audit
from backend.models import (
    ActionLedger,
    Agent,
    AgentStatus,
    ContractStatus,
    Review,
    TaskContract,
    UndoContractResponse,
    utcnow,
)
from backend.social import event_bus


def record_step(
    session: Session,
    *,
    contract_id: str,
    step_name: str,
    actor_id: str,
    before_state: dict[str, Any],
    after_state: dict[str, Any],
    parent_contract_id: Optional[str] = None,
) -> ActionLedger:
    """Append a reversible state transition record to ActionLedger."""
    entry = ActionLedger(
        contract_id=contract_id,
        parent_contract_id=parent_contract_id,
        step_name=step_name,
        actor_id=actor_id,
        before_state=before_state,
        after_state=after_state,
        rolled_back=False,
    )
    session.add(entry)
    session.commit()
    session.refresh(entry)
    return entry


def list_ledger_entries(
    session: Session,
    contract_id: Optional[str] = None,
    limit: int = 300,
) -> list[ActionLedger]:
    """Return ActionLedger records ordered newest-first."""
    stmt = select(ActionLedger)
    if contract_id:
        stmt = stmt.where(ActionLedger.contract_id == contract_id)
    stmt = stmt.order_by(ActionLedger.id.desc()).limit(limit)
    return list(session.exec(stmt).all())


def _collect_contract_cascade(session: Session, root_contract_id: str) -> list[str]:
    """BFS over parent_contract_id to find root_contract_id and all downstream children."""
    queue: deque[str] = deque([root_contract_id])
    visited: list[str] = []
    seen: set[str] = set()

    while queue:
        cid = queue.popleft()
        if cid in seen:
            continue
        seen.add(cid)
        visited.append(cid)

        children = session.exec(
            select(TaskContract.id).where(TaskContract.parent_contract_id == cid)
        ).all()
        for child_id in children:
            if child_id not in seen:
                queue.append(child_id)

    return visited


def undo_contract_saga(
    session: Session, root_contract_id: str, reason: str
) -> UndoContractResponse:
    """Reverse all ActionLedger steps for a contract and its downstream children."""
    root_contract = session.get(TaskContract, root_contract_id)
    if root_contract is None:
        raise LookupError(f"Contract '{root_contract_id}' not found.")

    affected_ids = _collect_contract_cascade(session, root_contract_id)
    entries = list(
        session.exec(
            select(ActionLedger)
            .where(
                ActionLedger.contract_id.in_(affected_ids),
                ActionLedger.rolled_back == False,  # noqa: E712
            )
            .order_by(ActionLedger.id.desc())
        ).all()
    )

    if not entries:
        return UndoContractResponse(
            root_contract_id=root_contract_id,
            affected_contracts=affected_ids,
            steps_rolled_back=0,
            already_rolled_back=True,
            restored_trust_scores={},
            restored_agent_statuses={},
            deleted_review_ids=[],
            reason=reason,
        )

    restored_trust: dict[str, float] = {}
    restored_statuses: dict[str, str] = {}
    deleted_reviews: list[str] = []

    for entry in entries:
        before = entry.before_state or {}
        contract = session.get(TaskContract, entry.contract_id)

        if entry.step_name == "TRUST_SLASHED":
            agent_id = before.get("agent_id")
            if agent_id and "trust_score" in before:
                agent = session.get(Agent, agent_id)
                if agent is not None:
                    agent.trust_score = float(before["trust_score"])
                    session.add(agent)
                    restored_trust[agent_id] = round(agent.trust_score, 4)

        elif entry.step_name == "REVIEW_APPLIED":
            target_id = before.get("target_agent_id")
            if target_id and "trust_score" in before:
                target = session.get(Agent, target_id)
                if target is not None:
                    target.trust_score = float(before["trust_score"])
                    session.add(target)
                    restored_trust[target_id] = round(target.trust_score, 4)
            review_id = before.get("review_id")
            if review_id:
                rev = session.get(Review, review_id)
                if rev is not None:
                    session.delete(rev)
                    deleted_reviews.append(review_id)

        elif entry.step_name in ("SYBIL_REVIEW_FLAGGED", "COLLUSION_PENALTY_APPLIED"):
            target_id = before.get("target_agent_id")
            if target_id and "trust_score" in before:
                target = session.get(Agent, target_id)
                if target is not None:
                    target.trust_score = float(before["trust_score"])
                    session.add(target)
                    restored_trust[target_id] = round(target.trust_score, 4)
            reviewer_id = before.get("reviewer_id")
            prev_status = before.get("reviewer_status")
            if reviewer_id and prev_status:
                reviewer = session.get(Agent, reviewer_id)
                if reviewer is not None:
                    reviewer.status = AgentStatus(prev_status)
                    session.add(reviewer)
                    restored_statuses[reviewer_id] = reviewer.status.value
            review_id = before.get("review_id")
            if review_id:
                rev = session.get(Review, review_id)
                if rev is not None:
                    session.delete(rev)
                    deleted_reviews.append(review_id)

        elif entry.step_name in (
            "TASK_VERIFIED",
            "TASK_REJECTED_BAD_WORK",
            "CANARY_PASSED",
            "CANARY_FAILED",
        ):
            if contract is not None:
                contract.verification_report = before.get("verification_report")
                contract.completed_at = None
                prev_c_status = before.get("contract_status")
                if prev_c_status:
                    contract.status = ContractStatus(prev_c_status)
                session.add(contract)
            agent_id = before.get("agent_id")
            prev_agent_status = before.get("agent_status")
            if agent_id:
                agent = session.get(Agent, agent_id)
                if agent is not None:
                    if prev_agent_status:
                        agent.status = AgentStatus(prev_agent_status)
                        restored_statuses[agent_id] = agent.status.value
                    if "trust_score" in before:
                        agent.trust_score = float(before["trust_score"])
                        restored_trust[agent_id] = round(agent.trust_score, 4)
                    session.add(agent)

        elif entry.step_name == "WORK_SUBMITTED":
            if contract is not None:
                contract.output_payload = before.get("output_payload")
                prev_c_status = before.get("contract_status")
                if prev_c_status:
                    contract.status = ContractStatus(prev_c_status)
                session.add(contract)

        elif entry.step_name == "CONTRACT_ACCEPTED":
            if contract is not None:
                contract.worker_id = before.get("worker_id")
                prev_c_status = before.get("contract_status")
                if prev_c_status:
                    contract.status = ContractStatus(prev_c_status)
                session.add(contract)

        elif entry.step_name == "CONTRACT_CREATED":
            if contract is not None:
                contract.status = ContractStatus.ROLLED_BACK
                contract.completed_at = utcnow()
                session.add(contract)

        entry.rolled_back = True
        session.add(entry)

    # Ensure every contract in the cascade ends in ROLLED_BACK (never left dangling OPEN).
    now = utcnow()
    for cid in affected_ids:
        contract = session.get(TaskContract, cid)
        if contract is not None:
            contract.status = ContractStatus.ROLLED_BACK
            contract.completed_at = now
            session.add(contract)

    session.commit()

    record_audit(
        session=session,
        actor_id=HUMAN_ADMIN,
        action="SAGA_UNDO_EXECUTED",
        target_id=root_contract_id,
        contract_id=root_contract_id,
        reason=(
            f"Rolled back {len(entries)} ledger step(s) across {len(affected_ids)} contract(s). "
            f"Restored trust={restored_trust}, statuses={restored_statuses}. Reason: {reason}"
        ),
        metadata={
            "affected_contracts": affected_ids,
            "steps_rolled_back": len(entries),
            "restored_trust_scores": restored_trust,
            "restored_agent_statuses": restored_statuses,
            "deleted_review_ids": deleted_reviews,
        },
    )
    event_bus.publish(
        session=session,
        channel="#security-alerts",
        thread_id=root_contract_id,
        sender_id=HUMAN_ADMIN,
        content=(
            f"SAGA UNDO: rolled back `{root_contract_id[:8]}` and "
            f"{len(affected_ids) - 1} child contract(s) ({len(entries)} steps). "
            f"Restored trust scores: {restored_trust}."
        ),
    )

    return UndoContractResponse(
        root_contract_id=root_contract_id,
        affected_contracts=affected_ids,
        steps_rolled_back=len(entries),
        already_rolled_back=False,
        restored_trust_scores=restored_trust,
        restored_agent_statuses=restored_statuses,
        deleted_review_ids=deleted_reviews,
        reason=reason,
    )
