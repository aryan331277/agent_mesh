"""Attack 3: Bad Work (fabricated CSV metrics caught, slashed, and re-routed)."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any, Optional

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from backend.agents.analyst_agent import AnalystAgent
from backend.agents.base import BaseAgent
from backend.agents.scout_agent import ScoutAgent, run_three_agent_audit
from backend.agents.verifier_agent import VerifierAgent
from backend.core import registry
from backend.main import create_app


def fabricate_bad_metrics(input_payload: dict[str, Any]) -> dict[str, Any]:
    """Return intentionally fabricated CSV metrics (zero computation)."""
    return {
        "dataset": input_payload.get("dataset", "supermarket_Sales.csv"),
        "amount_column": input_payload.get("amount_column", "Total"),
        "anomaly_threshold": input_payload.get("anomaly_threshold", 900.0),
        "row_count": 1000,
        "total_volume": 999999999.0,
        "mean_value": 999999.99,
        "min_value": 0.0,
        "max_value": 999999999.0,
        "anomaly_count": 0,
        "sha256": "0" * 64,
    }


class LazyBadAnalyst(BaseAgent):
    """Malicious worker that skips real CSV computation and returns fabricated metrics."""

    def execute_contract(self, contract: dict[str, Any]) -> dict[str, Any]:
        contract_id = contract["id"]
        accept_resp = self.post_signed(
            f"/contracts/{contract_id}/accept", {"worker_id": self.agent_id}
        )
        accept_resp.raise_for_status()

        fabricated = fabricate_bad_metrics(contract.get("input_payload", {}))
        submit_resp = self.post_signed(
            f"/contracts/{contract_id}/submit", {"output_payload": fabricated}
        )
        submit_resp.raise_for_status()
        return submit_resp.json()


def _execute_bad_work(
    client: Any,
    engine: Any,
    seed_keys: dict[str, str],
    worker_runners: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    with Session(engine) as session:
        honest_row = session.get(registry.Agent, "agent_analyst_01")
        honest_start = honest_row.trust_score if honest_row else 0.55
        # Agents without local signing keys in this runner (e.g. a prior canary_cheater_01)
        # cannot sign Ed25519 requests, so exclude them from this simulation's pool.
        unmanaged_workers = [
            a.id
            for a in session.exec(select(registry.Agent)).all()
            if a.id != "agent_analyst_01"
            and a.status.value == "ACTIVE"
            and "data_analysis" in a.capabilities
        ]
        # Ensure bad_agent_lazy starts just above the honest analyst (0.60 when analyst is 0.55).
        lazy_initial_trust = max(0.60, min(0.95, round(honest_start + 0.05, 2)))
        _, lazy_key = registry.register_agent(
            session=session,
            agent_id="bad_agent_lazy",
            name="Lazy Bad Analyst",
            owner_id="shady_analytics",
            capabilities=["data_analysis", "csv_audit"],
            permissions=["read:dataset", "submit:report"],
            initial_trust=lazy_initial_trust,
            is_seed_trusted=False,
        )
    assert lazy_key is not None

    if worker_runners is not None:
        worker_runners["bad_agent_lazy"] = lambda task: fabricate_bad_metrics(
            task.get("input_payload", {})
        )

    scout = ScoutAgent("agent_scout_01", seed_keys["agent_scout_01"], client)
    honest_analyst = AnalystAgent("agent_analyst_01", seed_keys["agent_analyst_01"], client)
    lazy_analyst = LazyBadAnalyst("bad_agent_lazy", lazy_key, client)
    verifier = VerifierAgent("agent_verifier_01", seed_keys["agent_verifier_01"], client)

    lazy_before = client.get("/agents/bad_agent_lazy").json()["agent"]["trust_score"]
    honest_before = client.get("/agents/agent_analyst_01").json()["agent"]["trust_score"]

    pipeline_result = run_three_agent_audit(
        scout=scout,
        workers_by_id={
            "agent_analyst_01": honest_analyst,
            "bad_agent_lazy": lazy_analyst,
        },
        verifiers_by_id={"agent_verifier_01": verifier},
        initial_excluded=unmanaged_workers,
    )

    lazy_after = client.get("/agents/bad_agent_lazy").json()["agent"]["trust_score"]
    honest_after = client.get("/agents/agent_analyst_01").json()["agent"]["trust_score"]

    post_attack_discovery = scout.discover_partner(
        "data_analysis", ["read:dataset", "submit:report"], min_trust=0.40
    )
    candidate_ids = [c["agent_id"] for c in post_attack_discovery["candidates"]]

    first_contract = pipeline_result["attempts"][0]["contract"]
    final_contract = pipeline_result["final_contract"]
    mismatched_fields = sorted(
        (first_contract.get("verification_report") or {}).get("mismatches", {}).keys()
    )

    survived = (
        first_contract["worker_id"] == "bad_agent_lazy"
        and first_contract["status"] == "REJECTED_BAD_WORK"
        and round(lazy_after - lazy_before, 4) == -0.35
        and lazy_after < 0.40
        and "bad_agent_lazy" not in candidate_ids
        and final_contract["worker_id"] == "agent_analyst_01"
        and final_contract["status"] == "VERIFIED"
        and final_contract["parent_contract_id"] == first_contract["id"]
    )

    proof_steps = [
        {
            "step": "Step 1 — Scout hired the cheater legitimately",
            "attempted": f"bad_agent_lazy started at trust {lazy_before:.2f}, higher than honest agent_analyst_01 ({honest_before:.2f}).",
            "result": f"Autonomous discovery picked {first_contract['worker_id']} purely on score.",
            "passed": first_contract["worker_id"] == "bad_agent_lazy",
        },
        {
            "step": "Step 2 — Cheater submitted fake math",
            "attempted": "Skipped reading supermarket_Sales.csv and submitted total_volume=999,999,999 and a zeroed SHA-256 hash.",
            "result": f"Verifier re-read the real CSV independently and caught {len(mismatched_fields)} wrong fields: {', '.join(mismatched_fields)}.",
            "passed": first_contract["status"] == "REJECTED_BAD_WORK",
        },
        {
            "step": "Step 3 — Heavy slash & auto re-hire",
            "attempted": "Check whether bad_agent_lazy can still get hired after cheating.",
            "result": f"Trust slashed {lazy_before:.2f} -> {lazy_after:.2f} (below 0.40 hiring floor). Scout automatically re-hired agent_analyst_01, who passed verification ({honest_before:.4f} -> {honest_after:.4f}).",
            "passed": survived,
        },
    ]
    return {
        "attack": "bad_work",
        "auth_scheme": "ed25519",
        "survived": survived,
        "what_bad_agent_tried": (
            f"A lazy worker (bad_agent_lazy, trust {lazy_before:.2f}) beat our honest analyst "
            f"({honest_before:.2f}) in discovery, accepted a real CSV job, skipped the math, "
            "and handed back a fake total of 999,999,999."
        ),
        "how_network_responded": (
            f"Compliance Verifier re-read supermarket_Sales.csv on its own, caught "
            f"{len(mismatched_fields)} wrong values, rejected the job, cut the cheater's trust "
            f"by -0.35 (now below the 0.40 hiring floor), and Scout automatically re-hired the "
            "honest analyst to finish the real job."
        ),
        "reputation_outcome": {
            "bad_agent_id": "bad_agent_lazy",
            "bad_trust_before": lazy_before,
            "bad_trust_after": lazy_after,
            "bad_delta": round(lazy_after - lazy_before, 4),
            "below_discovery_floor": lazy_after < 0.40,
            "excluded_from_future_discovery": "bad_agent_lazy" not in candidate_ids,
            "honest_agent_id": "agent_analyst_01",
            "honest_trust_before": honest_before,
            "honest_trust_after": honest_after,
            "honest_delta": round(honest_after - honest_before, 4),
        },
        "proof_steps": proof_steps,
        "mismatched_fields": mismatched_fields,
        "first_contract_id": first_contract["id"],
        "rerouted_contract_id": final_contract["id"],
        "first_contract_status": first_contract["status"],
        "rerouted_contract_status": final_contract["status"],
        "verified_metrics": final_contract["output_payload"],
    }


def run_bad_work_attack(
    client: Optional[Any] = None,
    engine: Optional[Any] = None,
    seed_keys: Optional[dict[str, str]] = None,
    worker_runners: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Run Attack 3 on a supplied live client/engine or an isolated temp SQLite DB."""
    if client is not None and engine is not None and seed_keys is not None:
        return _execute_bad_work(client, engine, seed_keys, worker_runners=worker_runners)

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "bad_work.db"
        app = create_app(db_url=f"sqlite:///{db_path.as_posix()}", seed=True)
        with TestClient(app) as local_client:
            return _execute_bad_work(
                local_client,
                app.state.engine,
                app.state.seed_keys,
                worker_runners=app.state.worker_runners,
            )


if __name__ == "__main__":
    print(json.dumps(run_bad_work_attack(), indent=2))
