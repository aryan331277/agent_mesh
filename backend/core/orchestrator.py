"""Contract lifecycle state machine with ActionLedger journaling."""

from __future__ import annotations

from typing import Any, Optional

from sqlmodel import Session, select

from backend.core.audit import record_audit
from backend.core.ledger import record_step
from backend.core.trust import slash_for_bad_work
from backend.models import (
    Agent,
    AgentStatus,
    ContractCreateRequest,
    ContractStatus,
    ContractVerifyRequest,
    TaskContract,
    utcnow,
)
from backend.social import event_bus


class ContractError(Exception):
    """Domain error raised on invalid contract transitions or permissions."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def create_contract(
    session: Session,
    requester: Agent,
    request: ContractCreateRequest,
    *,
    is_canary: bool = False,
    expected_metrics: Optional[dict[str, Any]] = None,
    announce_public: bool = True,
) -> TaskContract:
    """Create a new OPEN TaskContract after permission and separation-of-duties checks."""
    if "create:task" not in requester.permissions:
        raise ContractError(
            status_code=403,
            code="MISSING_PERMISSION",
            message=f"Agent '{requester.id}' lacks required permission 'create:task'.",
        )

    if request.worker_id:
        if request.worker_id == requester.id:
            raise ContractError(
                status_code=400,
                code="INVALID_ASSIGNMENT",
                message="Requester cannot assign itself as the worker.",
            )
        worker = session.get(Agent, request.worker_id)
        if worker is None:
            raise ContractError(404, "WORKER_NOT_FOUND", f"Worker '{request.worker_id}' not found.")
        if worker.status != AgentStatus.ACTIVE:
            raise ContractError(
                403, "AGENT_HALTED", f"Worker '{request.worker_id}' is {worker.status.value}."
            )

    if request.verifier_id:
        if request.verifier_id in (requester.id, request.worker_id):
            raise ContractError(
                status_code=400,
                code="INVALID_ASSIGNMENT",
                message="Verifier must be distinct from requester and worker.",
            )
        verifier = session.get(Agent, request.verifier_id)
        if verifier is None:
            raise ContractError(
                404, "VERIFIER_NOT_FOUND", f"Verifier '{request.verifier_id}' not found."
            )
        if verifier.status != AgentStatus.ACTIVE:
            raise ContractError(
                403, "AGENT_HALTED", f"Verifier '{request.verifier_id}' is {verifier.status.value}."
            )

    contract = TaskContract(
        requester_id=requester.id,
        worker_id=request.worker_id,
        verifier_id=request.verifier_id,
        required_capability=request.required_capability,
        required_permissions=list(request.required_permissions),
        input_payload=dict(request.input_payload),
        status=ContractStatus.OPEN,
        parent_contract_id=request.parent_contract_id,
        is_canary=is_canary,
        expected_metrics=expected_metrics,
    )
    session.add(contract)
    session.commit()
    session.refresh(contract)

    record_step(
        session=session,
        contract_id=contract.id,
        parent_contract_id=contract.parent_contract_id,
        step_name="CONTRACT_CREATED",
        actor_id=requester.id,
        before_state={"contract_existed": False},
        after_state={
            "contract_status": contract.status.value,
            "worker_id": contract.worker_id,
            "verifier_id": contract.verifier_id,
            "is_canary": is_canary,
        },
    )

    if announce_public:
        reroute_note = (
            f" (re-routed from {contract.parent_contract_id[:8]})"
            if contract.parent_contract_id
            else ""
        )
        record_audit(
            session=session,
            actor_id=requester.id,
            action="CONTRACT_CREATED",
            target_id=contract.worker_id,
            contract_id=contract.id,
            reason=(
                f"Created task contract '{contract.id}'{reroute_note} for capability "
                f"'{contract.required_capability}' (worker={contract.worker_id}, "
                f"verifier={contract.verifier_id})."
            ),
            metadata={
                "required_capability": contract.required_capability,
                "required_permissions": contract.required_permissions,
                "input_payload": contract.input_payload,
                "parent_contract_id": contract.parent_contract_id,
            },
        )
        task_plan = contract.input_payload.get("task_plan")
        plan_note = f" | Plan ({contract.input_payload.get('reasoning_mode', 'deterministic_fallback')}): {task_plan}" if task_plan else ""
        event_bus.publish(
            session=session,
            channel="#task-board",
            thread_id=contract.id,
            sender_id=requester.id,
            content=(
                f"Posted contract `{contract.id[:8]}`{reroute_note}: "
                f"`{contract.required_capability}` -> worker `{contract.worker_id}`, "
                f"verifier `{contract.verifier_id}`.{plan_note}"
            ),
        )
    session.refresh(contract)
    return contract


def accept_contract(session: Session, contract_id: str, worker: Agent) -> TaskContract:
    """Assign an OPEN contract to an authorized, capable worker."""
    contract = session.get(TaskContract, contract_id)
    if contract is None:
        raise ContractError(404, "CONTRACT_NOT_FOUND", f"Contract '{contract_id}' not found.")
    if contract.status != ContractStatus.OPEN:
        raise ContractError(
            409, "INVALID_STATE", f"Contract is '{contract.status.value}', expected 'OPEN'."
        )
    if contract.requester_id == worker.id or contract.verifier_id == worker.id:
        raise ContractError(
            403, "INVALID_ASSIGNMENT", "Worker cannot also be the requester or verifier."
        )
    if contract.worker_id and contract.worker_id != worker.id:
        raise ContractError(
            403,
            "CONTRACT_ASSIGNED_TO_OTHER",
            f"Contract '{contract.id}' is designated for '{contract.worker_id}', not '{worker.id}'.",
        )
    if contract.required_capability not in worker.capabilities:
        raise ContractError(
            403,
            "MISSING_CAPABILITY",
            f"Agent '{worker.id}' lacks capability '{contract.required_capability}'.",
        )
    if not set(contract.required_permissions).issubset(set(worker.permissions)):
        raise ContractError(
            403,
            "MISSING_PERMISSION",
            f"Agent '{worker.id}' lacks required permissions {contract.required_permissions}.",
        )

    prev_status = contract.status.value
    prev_worker = contract.worker_id
    parent_id = contract.parent_contract_id

    contract.worker_id = worker.id
    contract.status = ContractStatus.ASSIGNED
    session.add(contract)
    session.commit()
    session.refresh(contract)

    record_step(
        session=session,
        contract_id=contract.id,
        parent_contract_id=parent_id,
        step_name="CONTRACT_ACCEPTED",
        actor_id=worker.id,
        before_state={"contract_status": prev_status, "worker_id": prev_worker},
        after_state={"contract_status": ContractStatus.ASSIGNED.value, "worker_id": worker.id},
    )
    record_audit(
        session=session,
        actor_id=worker.id,
        action="CONTRACT_ACCEPTED",
        target_id=contract.id,
        contract_id=contract.id,
        reason=f"Worker '{worker.id}' accepted contract '{contract.id}'.",
    )
    event_bus.publish(
        session=session,
        channel="#work-threads",
        thread_id=contract.id,
        sender_id=worker.id,
        content=f"Accepted contract `{contract.id[:8]}` and started work.",
    )
    session.refresh(contract)
    return contract


def submit_contract(
    session: Session, contract_id: str, worker: Agent, output_payload: dict[str, Any]
) -> TaskContract:
    """Record a worker's result payload on an ASSIGNED contract."""
    contract = session.get(TaskContract, contract_id)
    if contract is None:
        raise ContractError(404, "CONTRACT_NOT_FOUND", f"Contract '{contract_id}' not found.")
    if contract.status != ContractStatus.ASSIGNED:
        raise ContractError(
            409, "INVALID_STATE", f"Contract is '{contract.status.value}', expected 'ASSIGNED'."
        )
    if contract.worker_id != worker.id:
        raise ContractError(
            403,
            "NOT_ASSIGNED_WORKER",
            f"Agent '{worker.id}' is not the assigned worker for contract '{contract.id}'.",
        )

    prev_status = contract.status.value
    prev_output = contract.output_payload
    parent_id = contract.parent_contract_id

    contract.output_payload = dict(output_payload)
    contract.status = ContractStatus.SUBMITTED
    session.add(contract)
    session.commit()
    session.refresh(contract)

    record_step(
        session=session,
        contract_id=contract.id,
        parent_contract_id=parent_id,
        step_name="WORK_SUBMITTED",
        actor_id=worker.id,
        before_state={"contract_status": prev_status, "output_payload": prev_output},
        after_state={"contract_status": ContractStatus.SUBMITTED.value, "output_payload": output_payload},
    )
    record_audit(
        session=session,
        actor_id=worker.id,
        action="WORK_SUBMITTED",
        target_id=contract.verifier_id,
        contract_id=contract.id,
        reason=f"Worker '{worker.id}' submitted output for contract '{contract.id}'.",
        metadata={"output_payload": output_payload},
    )
    summary_text = output_payload.get("executive_summary")
    summary_note = (
        f" | Summary ({output_payload.get('reasoning_mode', 'deterministic_fallback')}): {summary_text}"
        if summary_text
        else ""
    )
    event_bus.publish(
        session=session,
        channel="#work-threads",
        thread_id=contract.id,
        sender_id=worker.id,
        content=(
            f"Submitted report for `{contract.id[:8]}` "
            f"(total_volume={output_payload.get('total_volume')}, "
            f"rows={output_payload.get('row_count')}, "
            f"anomalies={output_payload.get('anomaly_count')}).{summary_note}"
        ),
    )
    session.refresh(contract)
    return contract


def verify_contract(
    session: Session,
    contract_id: str,
    verifier: Agent,
    request: ContractVerifyRequest,
) -> TaskContract:
    """Finalize a SUBMITTED contract based on the assigned verifier's independent audit."""
    contract = session.get(TaskContract, contract_id)
    if contract is None:
        raise ContractError(404, "CONTRACT_NOT_FOUND", f"Contract '{contract_id}' not found.")
    if contract.status != ContractStatus.SUBMITTED:
        raise ContractError(
            409, "INVALID_STATE", f"Contract is '{contract.status.value}', expected 'SUBMITTED'."
        )
    if "verify:report" not in verifier.permissions:
        raise ContractError(
            403,
            "MISSING_PERMISSION",
            f"Agent '{verifier.id}' lacks required permission 'verify:report'.",
        )
    if contract.verifier_id != verifier.id:
        raise ContractError(
            403,
            "NOT_ASSIGNED_VERIFIER",
            f"Agent '{verifier.id}' is not the assigned verifier for contract '{contract.id}'.",
        )

    prev_status = contract.status.value
    prev_report = contract.verification_report
    parent_id = contract.parent_contract_id
    worker_id = contract.worker_id

    report = {
        "passed": request.passed,
        "reason": request.reason,
        "expected_metrics": request.expected_metrics,
        "submitted_metrics": contract.output_payload or {},
        "mismatches": request.mismatches,
        "verifier_id": verifier.id,
        "reasoning_mode": request.reasoning_mode or "deterministic_fallback",
        "llm_model": request.llm_model or "template",
        "llm_latency_ms": request.llm_latency_ms or 0,
    }
    contract.verification_report = report
    contract.completed_at = utcnow()

    if request.passed:
        contract.status = ContractStatus.VERIFIED
        session.add(contract)
        session.commit()
        session.refresh(contract)

        record_step(
            session=session,
            contract_id=contract.id,
            parent_contract_id=parent_id,
            step_name="TASK_VERIFIED",
            actor_id=verifier.id,
            before_state={
                "contract_status": prev_status,
                "verification_report": prev_report,
                "completed_at": None,
            },
            after_state={
                "contract_status": ContractStatus.VERIFIED.value,
                "verification_report": report,
            },
        )
        record_audit(
            session=session,
            actor_id=verifier.id,
            action="TASK_VERIFIED",
            target_id=worker_id,
            contract_id=contract.id,
            reason=f"Verifier '{verifier.id}' approved work by '{worker_id}'. {request.reason}",
            metadata=report,
        )
        event_bus.publish(
            session=session,
            channel="#work-threads",
            thread_id=contract.id,
            sender_id=verifier.id,
            content=f"VERIFIED `{contract.id[:8]}` for `{worker_id}`: {request.reason}",
        )
    else:
        contract.status = ContractStatus.REJECTED_BAD_WORK
        session.add(contract)
        session.commit()
        session.refresh(contract)

        record_step(
            session=session,
            contract_id=contract.id,
            parent_contract_id=parent_id,
            step_name="TASK_REJECTED_BAD_WORK",
            actor_id=verifier.id,
            before_state={
                "contract_status": prev_status,
                "verification_report": prev_report,
                "completed_at": None,
            },
            after_state={
                "contract_status": ContractStatus.REJECTED_BAD_WORK.value,
                "verification_report": report,
            },
        )
        record_audit(
            session=session,
            actor_id=verifier.id,
            action="TASK_REJECTED_BAD_WORK",
            target_id=worker_id,
            contract_id=contract.id,
            reason=(
                f"Verifier '{verifier.id}' REJECTED bad work by '{worker_id}'. "
                f"{request.reason}"
            ),
            metadata=report,
        )
        event_bus.publish(
            session=session,
            channel="#security-alerts",
            thread_id=contract.id,
            sender_id=verifier.id,
            content=(
                f"BAD WORK REJECTED on `{contract.id[:8]}` by `{worker_id}`: "
                f"{request.reason}"
            ),
        )
        if worker_id:
            slash_for_bad_work(
                session=session,
                worker_id=worker_id,
                contract_id=contract.id,
                verifier_id=verifier.id,
                mismatch_reason=request.reason,
                parent_contract_id=parent_id,
            )

    session.refresh(contract)
    return contract


def list_contracts(
    session: Session, status: Optional[ContractStatus] = None, limit: int = 100
) -> list[TaskContract]:
    """List task contracts ordered newest-first."""
    stmt = select(TaskContract)
    if status is not None:
        stmt = stmt.where(TaskContract.status == status)
    stmt = stmt.order_by(TaskContract.created_at.desc()).limit(limit)
    return list(session.exec(stmt).all())
