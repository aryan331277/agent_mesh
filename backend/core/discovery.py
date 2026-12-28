"""Autonomous partner discovery using capability, least-privilege, and trust ranking."""

from __future__ import annotations

from sqlmodel import Session, select

from backend.core.audit import record_audit
from backend.core.registry import count_completed_tasks
from backend.models import (
    Agent,
    AgentStatus,
    CandidateSummary,
    DiscoverRequest,
    DiscoverResponse,
)
from backend.social import event_bus


def discover_partner(session: Session, request: DiscoverRequest) -> DiscoverResponse:
    """Select the highest-trusted ACTIVE agent matching capability and permissions."""
    excluded = set(request.exclude_agents)
    required_perms = set(request.required_permissions)

    all_agents = list(session.exec(select(Agent)).all())
    matched: list[CandidateSummary] = []
    filtered_out = 0

    for agent in all_agents:
        if agent.id == request.requester_id or agent.id in excluded:
            filtered_out += 1
            continue
        if agent.status != AgentStatus.ACTIVE:
            filtered_out += 1
            continue
        if request.required_capability not in agent.capabilities:
            filtered_out += 1
            continue
        if not required_perms.issubset(set(agent.permissions)):
            filtered_out += 1
            continue
        if agent.trust_score < request.min_trust:
            filtered_out += 1
            continue

        matched.append(
            CandidateSummary(
                agent_id=agent.id,
                name=agent.name,
                owner_id=agent.owner_id,
                trust_score=round(agent.trust_score, 4),
                completed_tasks=count_completed_tasks(session, agent.id),
                capabilities=list(agent.capabilities),
                permissions=list(agent.permissions),
            )
        )

    matched.sort(key=lambda c: (-c.trust_score, -c.completed_tasks, c.agent_id))
    selected = matched[0] if matched else None

    if selected is None:
        reason = (
            f"No ACTIVE partner found for capability '{request.required_capability}', "
            f"permissions {request.required_permissions}, and min_trust {request.min_trust:.2f} "
            f"({filtered_out} agent(s) filtered out)."
        )
    else:
        others = len(matched) - 1
        reason = (
            f"Selected {selected.agent_id} (trust {selected.trust_score:.2f}, "
            f"{selected.completed_tasks} verified tasks) over {others} other candidate(s); "
            f"matched capability '{request.required_capability}' and permissions "
            f"{request.required_permissions} (min_trust >= {request.min_trust:.2f})."
        )

    record_audit(
        session=session,
        actor_id=request.requester_id,
        action="DISCOVER_PARTNER",
        target_id=selected.agent_id if selected else None,
        reason=reason,
        metadata={
            "required_capability": request.required_capability,
            "required_permissions": request.required_permissions,
            "min_trust": request.min_trust,
            "exclude_agents": list(excluded),
            "candidate_ids": [c.agent_id for c in matched],
            "filtered_out_count": filtered_out,
        },
    )
    event_bus.publish(
        session=session,
        channel="#task-board",
        sender_id=request.requester_id,
        content=f"Discovery: {reason}",
    )
    return DiscoverResponse(
        selected=selected,
        candidates=matched,
        filtered_out_count=filtered_out,
        selection_reason=reason,
    )


def explain_discovery_funnel(session: Session, request: DiscoverRequest) -> dict:
    """Return full candidate funnel showing why every agent passed or was filtered out."""
    excluded = set(request.exclude_agents)
    required_perms = set(request.required_permissions)
    result = discover_partner(session, request)
    matched_ids = {c.agent_id for c in result.candidates}

    all_agents = list(session.exec(select(Agent)).all())
    all_agents.sort(key=lambda a: (-a.trust_score, a.id))

    filtered_out: list[dict] = []
    for agent in all_agents:
        if agent.id in matched_ids:
            continue
        reasons: list[str] = []
        if agent.id == request.requester_id:
            reasons.append("Is requester")
        if agent.id in excluded:
            reasons.append("Excluded from search")
        if agent.status != AgentStatus.ACTIVE:
            reasons.append(f"Status is {agent.status.value}")
        if request.required_capability not in agent.capabilities:
            reasons.append(f"Missing capability '{request.required_capability}'")
        missing_perms = sorted(required_perms - set(agent.permissions))
        if missing_perms:
            reasons.append(f"Missing permissions: {', '.join(missing_perms)}")
        if agent.trust_score < request.min_trust:
            reasons.append(
                f"Trust {agent.trust_score:.2f} below floor {request.min_trust:.2f}"
            )
        filtered_out.append(
            {
                "agent_id": agent.id,
                "name": agent.name,
                "owner_id": agent.owner_id,
                "trust_score": round(agent.trust_score, 4),
                "status": agent.status.value,
                "reasons": reasons,
            }
        )

    return {
        "selected": result.selected.model_dump(mode="json") if result.selected else None,
        "candidates": [c.model_dump(mode="json") for c in result.candidates],
        "filtered_out": filtered_out,
        "filtered_out_count": result.filtered_out_count,
        "selection_reason": result.selection_reason,
    }
