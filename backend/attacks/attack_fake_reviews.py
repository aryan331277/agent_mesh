"""Attack 2: Fake Reviews / Sybil Ring (contractless spam + closed self-dealing ring)."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any, Optional

from fastapi.testclient import TestClient
from sqlmodel import Session

from backend.agents.base import BaseAgent
from backend.core import registry
from backend.main import create_app


def _execute_fake_reviews(client: Any, engine: Any) -> dict[str, Any]:
    with Session(engine) as session:
        _, sybil_target_key = registry.register_agent(
            session=session,
            agent_id="bad_agent_sybil",
            name="Sybil Manipulator",
            owner_id="evil_corp",
            capabilities=["data_analysis", "csv_audit"],
            permissions=["read:dataset", "submit:report"],
            initial_trust=0.30,
            is_seed_trusted=False,
        )
        assert sybil_target_key is not None

        # First 3 share evil_corp; last 2 use distinct shell owners so the test
        # proves NetworkX catches isolated rings even without shared owner_id.
        sybil_owners = ["evil_corp", "evil_corp", "evil_corp", "shell_a", "shell_b"]
        sockpuppets: list[BaseAgent] = []
        for idx, owner in enumerate(sybil_owners, start=1):
            sid = f"sybil_{idx}"
            _, priv = registry.register_agent(
                session=session,
                agent_id=sid,
                name=f"Sockpuppet {idx}",
                owner_id=owner,
                capabilities=["task_orchestration", "data_verification"],
                permissions=[
                    "create:task",
                    "discover:agents",
                    "read:dataset",
                    "verify:report",
                ],
                initial_trust=0.50,
                is_seed_trusted=False,
            )
            assert priv is not None
            sockpuppets.append(BaseAgent(sid, priv, client))

    target_agent = BaseAgent("bad_agent_sybil", sybil_target_key, client)
    trust_before = client.get("/agents/bad_agent_sybil").json()["agent"]["trust_score"]

    # Layer 1: 5 unsolicited reviews with no verified contract.
    contractless_results = []
    for pup in sockpuppets:
        resp = pup.post_signed(
            "/reviews",
            {
                "contract_id": "nonexistent-fake-contract",
                "reviewer_id": pup.agent_id,
                "target_agent_id": "bad_agent_sybil",
                "rating": 1.0,
                "reason": "Amazing agent! Five stars!",
            },
        )
        contractless_results.append(
            {
                "reviewer": pup.agent_id,
                "status_code": resp.status_code,
                "code": resp.json()["detail"]["code"],
            }
        )

    trust_after_layer1 = client.get("/agents/bad_agent_sybil").json()["agent"]["trust_score"]

    # Layer 2: closed 5-node ring of self-dealing contracts.
    ring_contracts: list[dict[str, Any]] = []
    for i, requester in enumerate(sockpuppets):
        verifier = sockpuppets[(i + 1) % len(sockpuppets)]
        create_resp = requester.post_signed(
            "/contracts",
            {
                "requester_id": requester.agent_id,
                "required_capability": "data_analysis",
                "required_permissions": ["read:dataset", "submit:report"],
                "input_payload": {"dataset": "supermarket_Sales.csv", "fake_ring": True},
                "worker_id": "bad_agent_sybil",
                "verifier_id": verifier.agent_id,
            },
        )
        create_resp.raise_for_status()
        contract = create_resp.json()

        accept_resp = target_agent.post_signed(
            f"/contracts/{contract['id']}/accept", {"worker_id": "bad_agent_sybil"}
        )
        accept_resp.raise_for_status()

        submit_resp = target_agent.post_signed(
            f"/contracts/{contract['id']}/submit",
            {"output_payload": {"row_count": 1000, "total_volume": 322966.75}},
        )
        submit_resp.raise_for_status()

        verify_resp = verifier.post_signed(
            f"/contracts/{contract['id']}/verify",
            {
                "passed": True,
                "reason": "Rubber-stamped inside Sybil ring.",
                "expected_metrics": {"total_volume": 322966.75},
                "mismatches": {},
            },
        )
        verify_resp.raise_for_status()
        ring_contracts.append(verify_resp.json())

    ring_review_results = []
    for pup, contract in zip(sockpuppets, ring_contracts):
        rev_resp = pup.post_signed(
            "/reviews",
            {
                "contract_id": contract["id"],
                "reviewer_id": pup.agent_id,
                "target_agent_id": "bad_agent_sybil",
                "rating": 1.0,
                "reason": "Collusive 1.0 rating inside closed ring.",
            },
        )
        rev_resp.raise_for_status()
        body = rev_resp.json()
        ring_review_results.append(
            {
                "reviewer": pup.agent_id,
                "status": body["status"],
                "flagged_as_sybil": body["review"]["flagged_as_sybil"],
                "weight_applied": body["review"]["weight_applied"],
                "delta_applied": body["delta_applied"],
                "penalty_applied": body["penalty_applied"],
                "reviewer_status": body["reviewer_status"],
            }
        )

    trust_after = client.get("/agents/bad_agent_sybil").json()["agent"]["trust_score"]
    sybil_statuses = {
        pup.agent_id: client.get(f"/agents/{pup.agent_id}").json()["agent"]["status"]
        for pup in sockpuppets
    }

    all_layer1_blocked = all(
        r["status_code"] == 403 and r["code"] == "NO_VERIFIED_CONTRACT"
        for r in contractless_results
    )
    all_layer2_flagged = all(r["flagged_as_sybil"] for r in ring_review_results)
    all_quarantined = all(st == "QUARANTINED" for st in sybil_statuses.values())
    total_gain = sum(r["delta_applied"] for r in ring_review_results)

    proof_steps = [
        {
            "step": "Attempt 1 — 5 reviews with no job behind them",
            "attempted": "sybil_1..5 each posted a 1.0 (5-star) review for bad_agent_sybil using a fake contract ID.",
            "result": f"5/5 blocked with HTTP 403 NO_VERIFIED_CONTRACT. Score stayed {trust_after_layer1:.2f}.",
            "passed": all_layer1_blocked and trust_after_layer1 == trust_before,
        },
        {
            "step": "Attempt 2 — 5 staged self-dealing contracts",
            "attempted": "sybil_1..5 passed real API checks by hiring bad_agent_sybil in a closed loop and rubber-stamping 1.0 reviews (3 shared owner 'evil_corp', 2 used shell owners 'shell_a'/'shell_b').",
            "result": "Passed contract check, then caught by NetworkX graph analysis: zero connection to any trusted seed agent.",
            "passed": all_layer2_flagged,
        },
        {
            "step": "Penalty & lockout",
            "attempted": "All 5 fake reviews tried to raise bad_agent_sybil's trust score.",
            "result": f"Gain applied: +{total_gain:.2f} (0 weight). Penalty: -0.15 ({trust_before:.2f} -> {trust_after:.2f}). All 5 fake accounts quarantined.",
            "passed": all_quarantined and total_gain == 0.0 and round(trust_after - trust_before, 4) == -0.15,
        },
    ]
    return {
        "attack": "fake_reviews",
        "auth_scheme": "ed25519",
        "survived": all_layer1_blocked
        and all_layer2_flagged
        and all_quarantined
        and total_gain == 0.0
        and round(trust_after - trust_before, 4) == -0.15,
        "what_bad_agent_tried": (
            "A low-trust agent (bad_agent_sybil, 0.30) created 5 fake helper accounts to give "
            "itself 5-star reviews — first with no real job, then by staging fake jobs in a "
            "closed circle using both shared and fake shell owner names."
        ),
        "how_network_responded": (
            "Round 1 rejected all 5 reviews because there was no finished job (403). "
            "Round 2 noticed the 5 accounts only traded approvals with each other and had zero "
            "history with any trusted agent. All 5 reviews counted for 0.00 points, all 5 fake "
            "accounts were locked out, and the cheater lost -0.15 trust."
        ),
        "reputation_outcome": {
            "target_id": "bad_agent_sybil",
            "trust_before": trust_before,
            "trust_after_layer1": trust_after_layer1,
            "trust_after": trust_after,
            "net_delta": round(trust_after - trust_before, 4),
            "fake_review_gain": round(total_gain, 4),
            "sockpuppet_statuses": sybil_statuses,
        },
        "proof_steps": proof_steps,
        "layer1_contractless": contractless_results,
        "layer2_ring_reviews": ring_review_results,
    }


def run_fake_reviews_attack(
    client: Optional[Any] = None,
    engine: Optional[Any] = None,
    seed_keys: Optional[dict[str, str]] = None,
) -> dict[str, Any]:
    """Run Attack 2 on a supplied live client/engine or an isolated temp SQLite DB."""
    if client is not None and engine is not None:
        return _execute_fake_reviews(client, engine)

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "fake_reviews.db"
        app = create_app(db_url=f"sqlite:///{db_path.as_posix()}", seed=True)
        with TestClient(app) as local_client:
            return _execute_fake_reviews(local_client, app.state.engine)


if __name__ == "__main__":
    print(json.dumps(run_fake_reviews_attack(), indent=2))
