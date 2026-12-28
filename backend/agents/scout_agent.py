"""Scout agent: autonomously discovers partners and orchestrates 3-agent CSV audits."""

from __future__ import annotations

from typing import Any, Optional

from backend.agents.analyst_agent import (
    DEFAULT_AMOUNT_COLUMN,
    DEFAULT_ANOMALY_THRESHOLD,
    DEFAULT_DATASET,
)
from backend.agents.base import BaseAgent
from backend.agents.llm import generate_scout_plan

WORKER_CAPABILITY = "data_analysis"
WORKER_PERMISSIONS = ["read:dataset", "submit:report"]
VERIFIER_CAPABILITY = "data_verification"
VERIFIER_PERMISSIONS = ["read:dataset", "verify:report"]


class ScoutAgent(BaseAgent):
    """Autonomous orchestrator that discovers partners and posts task contracts."""

    def discover_partner(
        self,
        required_capability: str,
        required_permissions: list[str],
        *,
        min_trust: float = 0.40,
        exclude_agents: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        """Call POST /discover without hardcoding any target agent ID."""
        resp = self.post_signed(
            "/discover",
            {
                "requester_id": self.agent_id,
                "required_capability": required_capability,
                "required_permissions": required_permissions,
                "min_trust": min_trust,
                "exclude_agents": exclude_agents or [],
            },
        )
        resp.raise_for_status()
        return resp.json()

    def create_audit_contract(
        self,
        *,
        dataset: str = DEFAULT_DATASET,
        amount_column: str = DEFAULT_AMOUNT_COLUMN,
        anomaly_threshold: float = DEFAULT_ANOMALY_THRESHOLD,
        filters: Optional[dict[str, str]] = None,
        goal: Optional[str] = None,
        min_trust: float = 0.40,
        exclude_agents: Optional[list[str]] = None,
        parent_contract_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """Autonomously discover a worker + verifier and create a TaskContract."""
        excluded = list(exclude_agents or [])

        worker_discovery = self.discover_partner(
            WORKER_CAPABILITY,
            WORKER_PERMISSIONS,
            min_trust=min_trust,
            exclude_agents=excluded,
        )
        if worker_discovery["selected"] is None:
            raise RuntimeError(f"No suitable worker found: {worker_discovery['selection_reason']}")
        worker_id = worker_discovery["selected"]["agent_id"]

        verifier_discovery = self.discover_partner(
            VERIFIER_CAPABILITY,
            VERIFIER_PERMISSIONS,
            min_trust=min_trust,
            exclude_agents=excluded + [worker_id],
        )
        if verifier_discovery["selected"] is None:
            raise RuntimeError(
                f"No suitable verifier found: {verifier_discovery['selection_reason']}"
            )
        verifier_id = verifier_discovery["selected"]["agent_id"]

        task_plan = generate_scout_plan(dataset, amount_column, anomaly_threshold, goal=goal)
        contract_resp = self.post_signed(
            "/contracts",
            {
                "requester_id": self.agent_id,
                "required_capability": WORKER_CAPABILITY,
                "required_permissions": WORKER_PERMISSIONS,
                "input_payload": {
                    "dataset": dataset,
                    "amount_column": amount_column,
                    "anomaly_threshold": anomaly_threshold,
                    "filters": filters or {},
                    "goal": goal,
                    "task_plan": task_plan.text,
                    "reasoning_mode": task_plan.reasoning_mode,
                    "llm_model": task_plan.model,
                    "llm_latency_ms": task_plan.latency_ms,
                },
                "worker_id": worker_id,
                "verifier_id": verifier_id,
                "parent_contract_id": parent_contract_id,
            },
        )
        contract_resp.raise_for_status()
        return {
            "contract": contract_resp.json(),
            "worker_discovery": worker_discovery,
            "verifier_discovery": verifier_discovery,
        }


def run_three_agent_audit(
    scout: ScoutAgent,
    workers_by_id: dict[str, Any],
    verifiers_by_id: dict[str, Any],
    *,
    dataset: str = DEFAULT_DATASET,
    amount_column: str = DEFAULT_AMOUNT_COLUMN,
    anomaly_threshold: float = DEFAULT_ANOMALY_THRESHOLD,
    filters: Optional[dict[str, str]] = None,
    goal: Optional[str] = None,
    max_attempts: int = 3,
    initial_excluded: Optional[list[str]] = None,
) -> dict[str, Any]:
    """Run Scout -> Analyst -> Verifier end-to-end, re-routing automatically on bad work."""
    excluded: list[str] = list(initial_excluded or [])
    parent_contract_id: Optional[str] = None
    attempts: list[dict[str, Any]] = []

    for _ in range(max_attempts):
        created = scout.create_audit_contract(
            dataset=dataset,
            amount_column=amount_column,
            anomaly_threshold=anomaly_threshold,
            filters=filters,
            goal=goal,
            exclude_agents=excluded,
            parent_contract_id=parent_contract_id,
        )
        contract = created["contract"]
        worker = workers_by_id[contract["worker_id"]]
        verifier = verifiers_by_id[contract["verifier_id"]]

        submitted = worker.execute_contract(contract)
        verified_bundle = verifier.audit_and_verify(submitted, submit_review=True)
        final_contract = verified_bundle["contract"]

        attempts.append(
            {
                "worker_discovery": created["worker_discovery"],
                "verifier_discovery": created["verifier_discovery"],
                "contract": final_contract,
                "review": verified_bundle["review"],
            }
        )

        if final_contract["status"] == "VERIFIED":
            return {"status": "VERIFIED", "attempts": attempts, "final_contract": final_contract}

        bad_worker_id = final_contract["worker_id"]
        excluded.append(bad_worker_id)
        parent_contract_id = final_contract["id"]

    return {
        "status": attempts[-1]["contract"]["status"] if attempts else "FAILED",
        "attempts": attempts,
        "final_contract": attempts[-1]["contract"] if attempts else None,
    }
