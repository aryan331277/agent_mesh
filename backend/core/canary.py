"""Automated Canary Tasks: disguised honeypot CSV audits catching bad workers early."""

from __future__ import annotations

import csv
import secrets
from typing import Any, Callable, Optional

from sqlmodel import Session, select

from backend.agents.analyst_agent import (
    DEFAULT_AMOUNT_COLUMN,
    DEFAULT_DATASET,
    SAMPLE_DATA_DIR,
    analyze_csv,
)
from backend.agents.verifier_agent import VERIFIED_FIELDS, _values_match
from backend.core import orchestrator
from backend.core.audit import HUMAN_ADMIN, record_audit
from backend.core.ledger import record_step
from backend.core.trust import DISCOVERY_TRUST_FLOOR, slash_for_bad_work

CANARY_GRADUATION_TRUST = 0.45
from backend.models import (
    Agent,
    AgentStatus,
    CanaryInjectRequest,
    CanaryInjectResponse,
    ContractCreateRequest,
    ContractStatus,
    utcnow,
)
from backend.social import event_bus

WorkerRunner = Callable[[dict[str, Any]], dict[str, Any]]


def _build_disguised_canary_csv(
    amount_column: str, anomaly_threshold: Optional[float]
) -> tuple[str, float, dict[str, Any]]:
    """Create a real subset CSV from supermarket_Sales.csv with a unique SHA-256."""
    source_path = SAMPLE_DATA_DIR / DEFAULT_DATASET
    with source_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        fieldnames = reader.fieldnames or []
        all_rows = list(reader)

    # Pick a deterministic branch/slice window so cached answers for the full CSV fail.
    slice_size = min(200, len(all_rows))
    offset = secrets.randbelow(max(1, len(all_rows) - slice_size))
    subset = all_rows[offset : offset + slice_size]

    threshold = (
        float(anomaly_threshold)
        if anomaly_threshold is not None
        else float(secrets.choice([650.0, 700.0, 750.0, 800.0, 850.0]))
    )
    canary_name = f".canary_{secrets.token_hex(6)}.csv"
    canary_path = SAMPLE_DATA_DIR / canary_name
    with canary_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(subset)

    expected = analyze_csv(
        dataset_name=canary_name,
        amount_column=amount_column,
        anomaly_threshold=threshold,
    )
    return canary_name, threshold, expected


def cleanup_canary_files() -> None:
    """Remove any leftover temporary .canary_*.csv files from sample_data/."""
    for path in SAMPLE_DATA_DIR.glob(".canary_*.csv"):
        try:
            path.unlink()
        except OSError:
            pass


def _select_target_worker(session: Session, target_agent_id: Optional[str]) -> Agent:
    if target_agent_id:
        agent = session.get(Agent, target_agent_id)
        if agent is None:
            raise LookupError(f"Agent '{target_agent_id}' not found.")
        if agent.status != AgentStatus.ACTIVE:
            raise ValueError(f"Agent '{target_agent_id}' is {agent.status.value}, not ACTIVE.")
        return agent

    workers = [
        a
        for a in session.exec(select(Agent).where(Agent.status == AgentStatus.ACTIVE)).all()
        if "data_analysis" in a.capabilities
        and {"read:dataset", "submit:report"}.issubset(set(a.permissions))
    ]
    if not workers:
        raise ValueError("No ACTIVE worker agent available for canary audit.")
    workers.sort(key=lambda a: (-a.trust_score, a.id))
    return workers[0]


def _pick_canary_requester(session: Session, worker_id: str) -> Agent:
    scout = session.get(Agent, "agent_scout_01")
    if scout and scout.id != worker_id and "create:task" in scout.permissions:
        return scout
    for agent in session.exec(select(Agent)).all():
        if agent.id != worker_id and "create:task" in agent.permissions:
            return agent
    raise ValueError("No requester agent with 'create:task' permission available.")


def inject_canary_task(
    session: Session,
    request: CanaryInjectRequest,
    worker_runners: dict[str, WorkerRunner],
) -> CanaryInjectResponse:
    """Dispatch a disguised honeypot CSV task, run the worker if attached, and audit output."""
    target = _select_target_worker(session, request.target_agent_id)
    requester = _pick_canary_requester(session, target.id)
    verifier = session.get(Agent, "agent_verifier_01")
    verifier_id = verifier.id if (verifier and verifier.id != target.id and verifier.id != requester.id and verifier.status == AgentStatus.ACTIVE) else None

    trust_before = target.trust_score
    status_before = target.status.value
    canary_name, threshold, expected_metrics = _build_disguised_canary_csv(
        amount_column=request.amount_column,
        anomaly_threshold=request.anomaly_threshold,
    )

    try:
        # Disguised payload intentionally omits any canary marker so the worker cannot tell.
        disguised_payload = {
            "dataset": canary_name,
            "amount_column": request.amount_column,
            "anomaly_threshold": threshold,
        }
        contract = orchestrator.create_contract(
            session=session,
            requester=requester,
            request=ContractCreateRequest(
                requester_id=requester.id,
                required_capability="data_analysis",
                required_permissions=["read:dataset", "submit:report"],
                input_payload=disguised_payload,
                worker_id=target.id,
                verifier_id=verifier_id,
            ),
            is_canary=True,
            expected_metrics=expected_metrics,
            announce_public=False,
        )

        runner = worker_runners.get(target.id)
        if runner is None:
            return CanaryInjectResponse(
                contract_id=contract.id,
                target_agent_id=target.id,
                outcome="CANARY_PENDING",
                passed=False,
                worker_executed=False,
                trust_before=round(trust_before, 4),
                trust_after=round(trust_before, 4),
                agent_status=target.status,
                expected_metrics=expected_metrics,
                submitted_metrics=None,
                mismatches={},
                detail=(
                    f"Disguised canary contract '{contract.id}' queued for '{target.id}'; "
                    "no local worker runner is attached."
                ),
            )

        # Worker executes the disguised task without seeing is_canary or expected_metrics.
        contract = orchestrator.accept_contract(session, contract.id, target)
        worker_task_view = {
            "id": contract.id,
            "input_payload": dict(disguised_payload),
        }
        submitted_metrics = runner(worker_task_view)
        contract = orchestrator.submit_contract(session, contract.id, target, submitted_metrics)

        mismatches: dict[str, dict[str, Any]] = {}
        for field in VERIFIED_FIELDS:
            if field not in submitted_metrics or not _values_match(
                expected_metrics[field], submitted_metrics[field]
            ):
                mismatches[field] = {
                    "expected": expected_metrics[field],
                    "submitted": submitted_metrics.get(field),
                }

        passed = len(mismatches) == 0
        contract.completed_at = utcnow()

        if passed:
            graduated = trust_before < DISCOVERY_TRUST_FLOOR
            if graduated:
                target.trust_score = CANARY_GRADUATION_TRUST
                session.add(target)
                detail = (
                    f"Canary audit PASSED for '{target.id}': all {len(VERIFIED_FIELDS)} metrics "
                    f"and SHA-256 matched ground truth. Graduated from probation "
                    f"({trust_before:.2f} -> {CANARY_GRADUATION_TRUST:.2f}, now eligible for discovery)."
                )
            else:
                detail = (
                    f"Canary audit PASSED for '{target.id}': all {len(VERIFIED_FIELDS)} metrics "
                    "and SHA-256 matched ground truth."
                )
            contract.status = ContractStatus.VERIFIED
            contract.verification_report = {
                "passed": True,
                "is_canary": True,
                "graduated": graduated,
                "reason": detail,
                "expected_metrics": expected_metrics,
                "submitted_metrics": submitted_metrics,
                "mismatches": {},
            }
            session.add(contract)
            session.commit()
            session.refresh(contract)

            record_step(
                session=session,
                contract_id=contract.id,
                parent_contract_id=contract.parent_contract_id,
                step_name="CANARY_PASSED",
                actor_id=HUMAN_ADMIN,
                before_state={
                    "contract_status": ContractStatus.SUBMITTED.value,
                    "verification_report": None,
                    "completed_at": None,
                    "agent_id": target.id,
                    "agent_status": status_before,
                    "trust_score": trust_before,
                },
                after_state={
                    "contract_status": ContractStatus.VERIFIED.value,
                    "verification_report": contract.verification_report,
                    "trust_score": target.trust_score,
                },
            )
            record_audit(
                session=session,
                actor_id=HUMAN_ADMIN,
                action="CANARY_PASSED",
                target_id=target.id,
                contract_id=contract.id,
                reason=f"{detail} Trigger: {request.reason}",
                metadata={
                    "mismatches": {},
                    "dataset": canary_name,
                    "graduated": graduated,
                    "trust_before": round(trust_before, 4),
                    "trust_after": round(target.trust_score, 4),
                },
            )
            grad_note = (
                f" Graduated from probation ({trust_before:.2f} -> {target.trust_score:.2f})."
                if graduated
                else ""
            )
            event_bus.publish(
                session=session,
                channel="#work-threads",
                thread_id=contract.id,
                sender_id="canary_auditor",
                content=(
                    f"CANARY PASSED: `{target.id}` matched ground truth on `{contract.id[:8]}`."
                    f"{grad_note}"
                ),
            )
            session.refresh(target)
            return CanaryInjectResponse(
                contract_id=contract.id,
                target_agent_id=target.id,
                outcome="CANARY_PASSED",
                passed=True,
                worker_executed=True,
                trust_before=round(trust_before, 4),
                trust_after=round(target.trust_score, 4),
                agent_status=target.status,
                expected_metrics=expected_metrics,
                submitted_metrics=submitted_metrics,
                mismatches={},
                detail=detail,
            )

        bad_fields = ", ".join(sorted(mismatches.keys()))
        detail = (
            f"CANARY FAILED for '{target.id}': mismatch on field(s) {bad_fields}. "
            "Quarantining agent and slashing trust by -0.35 before real tasks."
        )
        contract.status = ContractStatus.REJECTED_BAD_WORK
        contract.verification_report = {
            "passed": False,
            "is_canary": True,
            "reason": detail,
            "expected_metrics": expected_metrics,
            "submitted_metrics": submitted_metrics,
            "mismatches": mismatches,
        }
        target.status = AgentStatus.QUARANTINED
        session.add(contract)
        session.add(target)
        session.commit()
        session.refresh(contract)

        record_step(
            session=session,
            contract_id=contract.id,
            parent_contract_id=contract.parent_contract_id,
            step_name="CANARY_FAILED",
            actor_id=HUMAN_ADMIN,
            before_state={
                "contract_status": ContractStatus.SUBMITTED.value,
                "verification_report": None,
                "completed_at": None,
                "agent_id": target.id,
                "agent_status": status_before,
            },
            after_state={
                "contract_status": ContractStatus.REJECTED_BAD_WORK.value,
                "verification_report": contract.verification_report,
                "agent_id": target.id,
                "agent_status": AgentStatus.QUARANTINED.value,
            },
        )
        record_audit(
            session=session,
            actor_id=HUMAN_ADMIN,
            action="CANARY_FAILED",
            target_id=target.id,
            contract_id=contract.id,
            reason=f"{detail} Trigger: {request.reason}",
            metadata={"mismatches": mismatches, "dataset": canary_name},
        )
        event_bus.publish(
            session=session,
            channel="#security-alerts",
            thread_id=contract.id,
            sender_id="canary_auditor",
            content=(
                f"CANARY_FAILED: `{target.id}` failed honeypot `{contract.id[:8]}` "
                f"(mismatches: {bad_fields}). Quarantined and slashing -0.35."
            ),
        )
        before_s, after_s = slash_for_bad_work(
            session=session,
            worker_id=target.id,
            contract_id=contract.id,
            verifier_id="canary_auditor",
            mismatch_reason=detail,
            parent_contract_id=contract.parent_contract_id,
        )
        session.refresh(target)
        return CanaryInjectResponse(
            contract_id=contract.id,
            target_agent_id=target.id,
            outcome="CANARY_FAILED",
            passed=False,
            worker_executed=True,
            trust_before=before_s,
            trust_after=after_s,
            agent_status=target.status,
            expected_metrics=expected_metrics,
            submitted_metrics=submitted_metrics,
            mismatches=mismatches,
            detail=detail,
        )
    finally:
        canary_path = SAMPLE_DATA_DIR / canary_name
        if canary_path.exists():
            try:
                canary_path.unlink()
            except OSError:
                pass
