"""Trust & reputation engine with contract gating, EigenTrust-lite weighting,
NetworkX Sybil/collusion detection, asymmetric slashing, and ActionLedger hooks.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Optional

import networkx as nx
from sqlalchemy import or_
from sqlmodel import Session, select

from backend.core.audit import record_audit
from backend.core.ledger import record_step
from backend.models import (
    Agent,
    AgentStatus,
    AuditEvent,
    ContractStatus,
    Review,
    ReviewCreateRequest,
    ReviewResponse,
    TaskContract,
    utcnow,
)
from backend.social import event_bus

DISCOVERY_TRUST_FLOOR = 0.40
ALPHA_GAIN = 0.10
ALPHA_LOSS = 0.10
BAD_WORK_SLASH = 0.35
SYBIL_PENALTY = 0.15
TENURE_SATURATION = 3
SYBIL_PENALTY_COOLDOWN_MINUTES = 10
FINALIZED_CONTRACT_STATUSES = (ContractStatus.VERIFIED, ContractStatus.REJECTED_BAD_WORK)


class TrustRuleError(Exception):
    """Raised when a review violates contract gating or uniqueness rules."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def _clamp_trust(value: float) -> float:
    return round(max(0.0, min(1.0, value)), 4)


def count_anchored_verified_tasks(session: Session, agent_id: str) -> int:
    """Count VERIFIED contracts involving agent_id and at least one seed-trusted peer.

    Counting only seed-anchored tasks prevents isolated Sybil rings from farming
    fake tenure by trading self-dealing contracts among themselves.
    """
    seed_ids = {
        a.id for a in session.exec(select(Agent).where(Agent.is_seed_trusted == True)).all()  # noqa: E712
    }
    stmt = select(TaskContract).where(
        TaskContract.status == ContractStatus.VERIFIED,
        TaskContract.is_canary == False,  # noqa: E712
        or_(
            TaskContract.requester_id == agent_id,
            TaskContract.worker_id == agent_id,
            TaskContract.verifier_id == agent_id,
        ),
    )
    count = 0
    for contract in session.exec(stmt).all():
        others = {
            p
            for p in (contract.requester_id, contract.worker_id, contract.verifier_id)
            if p and p != agent_id
        }
        if others & seed_ids:
            count += 1
    return count


def compute_reviewer_weight(session: Session, reviewer: Agent) -> tuple[float, int]:
    """Compute EigenTrust-lite reviewer weight W = T^2 * min(1, anchored_tasks / 3)."""
    anchored_tasks = count_anchored_verified_tasks(session, reviewer.id)
    tenure_factor = min(1.0, anchored_tasks / TENURE_SATURATION)
    weight = (reviewer.trust_score ** 2) * tenure_factor
    return round(weight, 6), anchored_tasks


def detect_sybil_collusion(
    session: Session, reviewer: Agent, target: Agent
) -> tuple[bool, list[str]]:
    """Detect self-reviews, same-owner collusion, and isolated Sybil rings via NetworkX."""
    reasons: list[str] = []

    if reviewer.id == target.id:
        reasons.append("Self-review attempted (reviewer equals target).")

    if reviewer.owner_id == target.owner_id:
        reasons.append(
            f"Same owner collusion: '{reviewer.id}' and '{target.id}' share owner '{reviewer.owner_id}'."
        )

    existing_reviews = list(
        session.exec(select(Review).where(Review.target_agent_id == target.id)).all()
    )
    agents_by_id = {a.id: a for a in session.exec(select(Agent)).all()}
    for prev in existing_reviews:
        if prev.reviewer_id == reviewer.id:
            continue
        other = agents_by_id.get(prev.reviewer_id)
        if other and other.owner_id == reviewer.owner_id:
            reasons.append(
                f"Coordinated owner ring: reviewer '{reviewer.id}' shares owner "
                f"'{reviewer.owner_id}' with prior reviewer '{other.id}'."
            )
            break

    graph = nx.DiGraph()
    for agent_id, agent in agents_by_id.items():
        graph.add_node(agent_id, is_seed_trusted=agent.is_seed_trusted, owner_id=agent.owner_id)

    verified_contracts = list(
        session.exec(
            select(TaskContract).where(TaskContract.status == ContractStatus.VERIFIED)
        ).all()
    )
    for contract in verified_contracts:
        if contract.requester_id and contract.worker_id:
            graph.add_edge(contract.requester_id, contract.worker_id)
        if contract.worker_id and contract.verifier_id:
            graph.add_edge(contract.worker_id, contract.verifier_id)
        if contract.verifier_id and contract.worker_id:
            graph.add_edge(contract.verifier_id, contract.worker_id)
        if contract.requester_id and contract.verifier_id:
            graph.add_edge(contract.requester_id, contract.verifier_id)

    for rev in session.exec(select(Review)).all():
        graph.add_edge(rev.reviewer_id, rev.target_agent_id)
    graph.add_edge(reviewer.id, target.id)

    undirected = graph.to_undirected()
    if reviewer.id in undirected:
        component = nx.node_connected_component(undirected, reviewer.id)
        seed_members = [
            node
            for node in component
            if agents_by_id.get(node) and agents_by_id[node].is_seed_trusted
        ]
        if not seed_members:
            has_cycle = False
            try:
                nx.find_cycle(graph.subgraph(component))
                has_cycle = True
            except nx.NetworkXNoCycle:
                has_cycle = False
            cycle_note = (
                "with a closed directed review cycle"
                if has_cycle
                else "with no external trust anchor"
            )
            reasons.append(
                f"Isolated Sybil clique detected via NetworkX ({len(component)} node(s): "
                f"{sorted(component)}, zero seed-trusted agents, {cycle_note})."
            )

    return bool(reasons), reasons


def _recent_sybil_penalty_exists(session: Session, target: Agent) -> bool:
    """Apply the -0.15 ring penalty once per burst so a 5-account ring drops 0.30 -> 0.15.

    Ignoring penalties older than target.created_at lets rerun demos re-test a freshly
    registered bad_agent_sybil while keeping AuditEvent strictly append-only.
    """
    cutoff = utcnow() - timedelta(minutes=SYBIL_PENALTY_COOLDOWN_MINUTES)
    created = target.created_at
    if created.tzinfo is None:
        created = created.replace(tzinfo=cutoff.tzinfo)
    lower_bound = max(cutoff, created)
    stmt = select(AuditEvent).where(
        AuditEvent.action == "COLLUSION_PENALTY_APPLIED",
        AuditEvent.target_id == target.id,
    )
    for event in session.exec(stmt).all():
        ts = event.timestamp
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=cutoff.tzinfo)
        if ts >= lower_bound:
            return True
    return False


def submit_review(
    session: Session,
    reviewer: Agent,
    request: ReviewCreateRequest,
) -> ReviewResponse:
    """Validate and apply a contract-gated, Sybil-checked, trust-weighted review."""
    contract = session.get(TaskContract, request.contract_id)
    if contract is None or contract.status not in FINALIZED_CONTRACT_STATUSES:
        record_audit(
            session=session,
            actor_id=reviewer.id,
            action="REVIEW_REJECTED_NO_CONTRACT",
            target_id=request.target_agent_id,
            contract_id=request.contract_id,
            reason=(
                f"Rejected unsolicited review from '{reviewer.id}' for '{request.target_agent_id}': "
                f"contract '{request.contract_id}' does not exist or is not finalized."
            ),
        )
        event_bus.publish(
            session=session,
            channel="#security-alerts",
            thread_id=request.contract_id,
            sender_id="trust_engine",
            content=(
                f"Blocked unsolicited review from `{reviewer.id}` for `{request.target_agent_id}` "
                f"(NO_VERIFIED_CONTRACT)."
            ),
        )
        raise TrustRuleError(
            status_code=403,
            code="NO_VERIFIED_CONTRACT",
            message="Reviews require a finalized contract (VERIFIED or REJECTED_BAD_WORK).",
        )

    allowed_reviewers = {contract.requester_id, contract.verifier_id}
    if reviewer.id not in allowed_reviewers:
        record_audit(
            session=session,
            actor_id=reviewer.id,
            action="REVIEW_REJECTED_NOT_PARTICIPANT",
            target_id=request.target_agent_id,
            contract_id=contract.id,
            reason=(
                f"Rejected review from '{reviewer.id}': not the requester or verifier "
                f"on contract '{contract.id}'."
            ),
        )
        raise TrustRuleError(
            status_code=403,
            code="NO_VERIFIED_CONTRACT",
            message="Reviewer must be the requester or verifier on the referenced contract.",
        )

    target = session.get(Agent, request.target_agent_id)
    if target is None:
        raise TrustRuleError(
            status_code=404,
            code="TARGET_NOT_FOUND",
            message=f"Target agent '{request.target_agent_id}' not found.",
        )

    participants = {contract.requester_id, contract.worker_id, contract.verifier_id}
    if target.id not in participants:
        raise TrustRuleError(
            status_code=403,
            code="NO_VERIFIED_CONTRACT",
            message="Target agent did not participate in the referenced contract.",
        )

    dup = session.exec(
        select(Review).where(
            Review.contract_id == contract.id,
            Review.reviewer_id == reviewer.id,
        )
    ).first()
    if dup is not None:
        raise TrustRuleError(
            status_code=409,
            code="DUPLICATE_REVIEW",
            message=f"Reviewer '{reviewer.id}' already submitted a review for contract '{contract.id}'.",
        )

    trust_before = target.trust_score
    reviewer_status_before = reviewer.status.value
    parent_id = contract.parent_contract_id
    weight, anchored_tasks = compute_reviewer_weight(session, reviewer)

    is_sybil, sybil_reasons = detect_sybil_collusion(session, reviewer, target)
    if is_sybil:
        review = Review(
            contract_id=contract.id,
            reviewer_id=reviewer.id,
            target_agent_id=target.id,
            rating=request.rating,
            weight_applied=0.0,
            reason=request.reason,
            flagged_as_sybil=True,
        )
        session.add(review)

        reviewer.status = AgentStatus.QUARANTINED
        session.add(reviewer)

        # Protect seed-trusted targets from one-sided owner-string spoofing griefing:
        # if an untrusted newcomer merely copies a trusted agent's owner_id without
        # being part of an isolated zero-seed clique, quarantine the spoofed reviewer
        # and do NOT penalize the innocent target.
        has_isolated_clique = any("Isolated Sybil clique" in r for r in sybil_reasons)
        protect_victim = (
            target.is_seed_trusted
            and not reviewer.is_seed_trusted
            and reviewer.id != target.id
            and not has_isolated_clique
        )
        if protect_victim:
            sybil_reasons.append(
                "Victim protected from owner-string spoofing (seed-trusted target not penalized)."
            )

        penalty = 0.0
        if not protect_victim and not _recent_sybil_penalty_exists(session, target):
            penalty = SYBIL_PENALTY
            target.trust_score = _clamp_trust(target.trust_score - penalty)
            session.add(target)

        session.commit()
        session.refresh(review)
        session.refresh(target)

        step_name = "COLLUSION_PENALTY_APPLIED" if penalty > 0 else "SYBIL_REVIEW_FLAGGED"
        record_step(
            session=session,
            contract_id=contract.id,
            parent_contract_id=parent_id,
            step_name=step_name,
            actor_id="trust_engine",
            before_state={
                "review_id": review.id,
                "reviewer_id": reviewer.id,
                "reviewer_status": reviewer_status_before,
                "target_agent_id": target.id,
                "trust_score": trust_before,
            },
            after_state={
                "review_id": review.id,
                "reviewer_id": reviewer.id,
                "reviewer_status": AgentStatus.QUARANTINED.value,
                "target_agent_id": target.id,
                "trust_score": target.trust_score,
            },
        )

        reason_text = " ".join(sybil_reasons)
        if penalty > 0:
            record_audit(
                session=session,
                actor_id="trust_engine",
                action="COLLUSION_PENALTY_APPLIED",
                target_id=target.id,
                contract_id=contract.id,
                reason=(
                    f"Slashed '{target.id}' by -{penalty:.2f} ({trust_before:.2f} -> "
                    f"{target.trust_score:.2f}) for Sybil/collusion manipulation. {reason_text}"
                ),
                metadata={
                    "reviewer_id": reviewer.id,
                    "trust_before": trust_before,
                    "trust_after": target.trust_score,
                    "penalty": penalty,
                    "reviewer_weight": weight,
                    "anchored_tasks": anchored_tasks,
                    "reasons": sybil_reasons,
                },
            )
        else:
            record_audit(
                session=session,
                actor_id="trust_engine",
                action="SYBIL_REVIEW_FLAGGED",
                target_id=target.id,
                contract_id=contract.id,
                reason=(
                    f"Flagged review from '{reviewer.id}' as Sybil (weight 0.0, quarantined "
                    f"reviewer; ring penalty already applied). {reason_text}"
                ),
                metadata={
                    "reviewer_id": reviewer.id,
                    "reviewer_weight": weight,
                    "anchored_tasks": anchored_tasks,
                    "reasons": sybil_reasons,
                },
            )
        event_bus.publish(
            session=session,
            channel="#security-alerts",
            thread_id=contract.id,
            sender_id="trust_engine",
            content=(
                f"SYBIL DETECTED: review from `{reviewer.id}` -> `{target.id}` flagged "
                f"(reviewer QUARANTINED, penalty -{penalty:.2f}, trust {trust_before:.2f} -> "
                f"{target.trust_score:.2f}). {reason_text}"
            ),
        )
        session.refresh(review)
        session.refresh(target)
        session.refresh(reviewer)
        return ReviewResponse(
            review=review,
            status="FLAGGED_SYBIL",
            target_trust_before=round(trust_before, 4),
            target_trust_after=round(target.trust_score, 4),
            delta_applied=0.0,
            penalty_applied=penalty,
            reviewer_weight=weight,
            reviewer_status=reviewer.status,
            detail=reason_text,
        )

    alpha = ALPHA_GAIN if request.rating >= trust_before else ALPHA_LOSS
    raw_delta = alpha * weight * (request.rating - trust_before)
    new_trust = _clamp_trust(trust_before + raw_delta)
    actual_delta = round(new_trust - trust_before, 4)

    review = Review(
        contract_id=contract.id,
        reviewer_id=reviewer.id,
        target_agent_id=target.id,
        rating=request.rating,
        weight_applied=weight,
        reason=request.reason,
        flagged_as_sybil=False,
    )
    session.add(review)
    target.trust_score = new_trust
    session.add(target)
    session.commit()
    session.refresh(review)

    record_step(
        session=session,
        contract_id=contract.id,
        parent_contract_id=parent_id,
        step_name="REVIEW_APPLIED",
        actor_id=reviewer.id,
        before_state={
            "review_id": review.id,
            "target_agent_id": target.id,
            "trust_score": trust_before,
        },
        after_state={
            "review_id": review.id,
            "target_agent_id": target.id,
            "trust_score": new_trust,
        },
    )

    detail = (
        f"Applied review rating {request.rating:.2f} from '{reviewer.id}' "
        f"(weight {weight:.4f}, anchored tasks {anchored_tasks}): "
        f"'{target.id}' trust {trust_before:.4f} -> {new_trust:.4f} (delta {actual_delta:+.4f})."
    )
    record_audit(
        session=session,
        actor_id=reviewer.id,
        action="REVIEW_APPLIED",
        target_id=target.id,
        contract_id=contract.id,
        reason=detail,
        metadata={
            "rating": request.rating,
            "weight_applied": weight,
            "anchored_tasks": anchored_tasks,
            "trust_before": trust_before,
            "trust_after": new_trust,
            "delta": actual_delta,
        },
    )
    event_bus.publish(
        session=session,
        channel="#work-threads",
        thread_id=contract.id,
        sender_id=reviewer.id,
        content=(
            f"Reviewed `{target.id}` with rating {request.rating:.2f} "
            f"(trust {trust_before:.4f} -> {new_trust:.4f}, delta {actual_delta:+.4f})."
        ),
    )
    session.refresh(review)
    session.refresh(reviewer)
    return ReviewResponse(
        review=review,
        status="APPLIED",
        target_trust_before=round(trust_before, 4),
        target_trust_after=round(new_trust, 4),
        delta_applied=actual_delta,
        penalty_applied=0.0,
        reviewer_weight=weight,
        reviewer_status=reviewer.status,
        detail=detail,
    )


def slash_for_bad_work(
    session: Session,
    worker_id: str,
    contract_id: str,
    verifier_id: str,
    mismatch_reason: str,
    *,
    parent_contract_id: Optional[str] = None,
) -> tuple[float, float]:
    """Apply steep asymmetric slash (-0.35) for confirmed bad work."""
    worker = session.get(Agent, worker_id)
    if worker is None:
        raise LookupError(f"Worker '{worker_id}' not found.")

    before = worker.trust_score
    after = _clamp_trust(before - BAD_WORK_SLASH)
    worker.trust_score = after
    session.add(worker)
    session.commit()

    record_step(
        session=session,
        contract_id=contract_id,
        parent_contract_id=parent_contract_id,
        step_name="TRUST_SLASHED",
        actor_id=verifier_id,
        before_state={"agent_id": worker_id, "trust_score": before},
        after_state={"agent_id": worker_id, "trust_score": after},
    )
    record_audit(
        session=session,
        actor_id=verifier_id,
        action="TRUST_SLASHED",
        target_id=worker_id,
        contract_id=contract_id,
        reason=(
            f"Slashed '{worker_id}' by -{BAD_WORK_SLASH:.2f} ({before:.2f} -> {after:.2f}) "
            f"for confirmed bad work. Below {DISCOVERY_TRUST_FLOOR:.2f} discovery floor: "
            f"{after < DISCOVERY_TRUST_FLOOR}. Details: {mismatch_reason}"
        ),
        metadata={
            "trust_before": before,
            "trust_after": after,
            "slash_amount": BAD_WORK_SLASH,
            "below_discovery_floor": after < DISCOVERY_TRUST_FLOOR,
        },
    )
    event_bus.publish(
        session=session,
        channel="#security-alerts",
        thread_id=contract_id,
        sender_id="trust_engine",
        content=(
            f"TRUST SLASHED: `{worker_id}` dropped {before:.2f} -> {after:.2f} "
            f"(-{BAD_WORK_SLASH:.2f}) for bad work. Reason: {mismatch_reason}"
        ),
    )
    return round(before, 4), round(after, 4)
