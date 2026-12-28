"""Tests covering all three required attacks plus review gating invariants."""

from __future__ import annotations

from backend.agents.analyst_agent import AnalystAgent
from backend.agents.scout_agent import ScoutAgent, run_three_agent_audit
from backend.agents.verifier_agent import VerifierAgent
from backend.attacks.attack_bad_work import run_bad_work_attack
from backend.attacks.attack_fake_reviews import run_fake_reviews_attack
from backend.attacks.attack_impersonation import run_impersonation_attack
from backend.attacks.run_all import run_all_attacks


def test_attack_impersonation() -> None:
    report = run_impersonation_attack()
    assert report["survived"] is True
    assert report["auth_scheme"] == "ed25519"
    assert report["reputation_outcome"]["victim_delta"] == 0.0
    assert report["reputation_outcome"]["attacker_status"] == "QUARANTINED"


def test_attack_fake_reviews() -> None:
    report = run_fake_reviews_attack()
    assert report["survived"] is True
    assert report["auth_scheme"] == "ed25519"
    assert report["reputation_outcome"]["trust_before"] == 0.30
    assert report["reputation_outcome"]["trust_after"] == 0.15
    assert report["reputation_outcome"]["fake_review_gain"] == 0.0
    assert all(
        s == "QUARANTINED" for s in report["reputation_outcome"]["sockpuppet_statuses"].values()
    )


def test_attack_bad_work() -> None:
    report = run_bad_work_attack()
    assert report["survived"] is True
    assert report["auth_scheme"] == "ed25519"
    assert report["reputation_outcome"]["bad_trust_before"] == 0.60
    assert report["reputation_outcome"]["bad_trust_after"] == 0.25
    assert report["reputation_outcome"]["below_discovery_floor"] is True
    assert report["reputation_outcome"]["excluded_from_future_discovery"] is True
    assert report["first_contract_status"] == "REJECTED_BAD_WORK"
    assert report["rerouted_contract_status"] == "VERIFIED"


def test_run_all_attacks_suite() -> None:
    summary = run_all_attacks()
    assert summary["all_survived"] is True
    assert len(summary["attacks"]) == 3


def test_duplicate_review_and_non_participant_rejected(env: dict) -> None:
    keys = env["keys"]
    client = env["client"]

    scout = ScoutAgent("agent_scout_01", keys["agent_scout_01"], client)
    analyst = AnalystAgent("agent_analyst_01", keys["agent_analyst_01"], client)
    verifier = VerifierAgent("agent_verifier_01", keys["agent_verifier_01"], client)

    result = run_three_agent_audit(
        scout=scout,
        workers_by_id={"agent_analyst_01": analyst},
        verifiers_by_id={"agent_verifier_01": verifier},
    )
    contract_id = result["final_contract"]["id"]

    dup = verifier.post_signed(
        "/reviews",
        {
            "contract_id": contract_id,
            "reviewer_id": "agent_verifier_01",
            "target_agent_id": "agent_analyst_01",
            "rating": 1.0,
            "reason": "Duplicate vote",
        },
    )
    assert dup.status_code == 409
    assert dup.json()["detail"]["code"] == "DUPLICATE_REVIEW"

    worker_rev = analyst.post_signed(
        "/reviews",
        {
            "contract_id": contract_id,
            "reviewer_id": "agent_analyst_01",
            "target_agent_id": "agent_verifier_01",
            "rating": 1.0,
            "reason": "Self-interested review",
        },
    )
    assert worker_rev.status_code == 403
    assert worker_rev.json()["detail"]["code"] == "NO_VERIFIED_CONTRACT"
