"""Tests for Bonus Feature 1: Automated Canary Tasks (proactive trust auditing)."""

from __future__ import annotations

from sqlmodel import Session

from backend.agents.analyst_agent import SAMPLE_DATA_DIR
from backend.attacks.attack_bad_work import fabricate_bad_metrics
from backend.core import registry


def test_canary_passes_for_honest_worker_without_inflating_completed_count(env: dict) -> None:
    client = env["client"]
    before_profile = client.get("/agents/agent_analyst_01").json()["agent"]

    resp = client.post(
        "/admin/canary/inject",
        json={"target_agent_id": "agent_analyst_01", "reason": "Routine spot check"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["outcome"] == "CANARY_PASSED"
    assert data["passed"] is True
    assert data["worker_executed"] is True
    assert data["trust_after"] == data["trust_before"]
    assert data["agent_status"] == "ACTIVE"
    assert data["mismatches"] == {}

    contract = client.get(f"/contracts/{data['contract_id']}").json()
    assert contract["is_canary"] is True
    assert contract["expected_metrics"]["sha256"] == data["submitted_metrics"]["sha256"]

    # Canary tasks must not artificially inflate public completed_tasks count.
    after_profile = client.get("/agents/agent_analyst_01").json()["agent"]
    assert after_profile["completed_tasks"] == before_profile["completed_tasks"]

    # Temporary canary CSV files must be cleaned up.
    assert list(SAMPLE_DATA_DIR.glob(".canary_*.csv")) == []

    audit = client.get("/audit", params={"action": "CANARY_PASSED"}).json()
    assert len(audit) == 1


def test_canary_catches_cheating_worker_slashes_and_quarantines(env: dict) -> None:
    client = env["client"]
    app = env["app"]

    with Session(env["engine"]) as session:
        registry.register_agent(
            session=session,
            agent_id="sneaky_worker",
            name="Sneaky Worker",
            owner_id="sketchy_org",
            capabilities=["data_analysis", "csv_audit"],
            permissions=["read:dataset", "submit:report"],
            initial_trust=0.65,
            is_seed_trusted=False,
        )
    # Attach a dishonest runner returning fabricated metrics.
    app.state.worker_runners["sneaky_worker"] = lambda task: fabricate_bad_metrics(
        task.get("input_payload", {})
    )

    resp = client.post(
        "/admin/canary/inject",
        json={"target_agent_id": "sneaky_worker"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["outcome"] == "CANARY_FAILED"
    assert data["passed"] is False
    assert data["trust_before"] == 0.65
    assert data["trust_after"] == 0.30
    assert data["agent_status"] == "QUARANTINED"
    assert "total_volume" in data["mismatches"]
    assert "sha256" in data["mismatches"]

    # Agent is immediately quarantined and logged in audit + #security-alerts.
    audit_events = client.get(
        "/audit", params={"agent_id": "sneaky_worker", "action": "CANARY_FAILED"}
    ).json()
    assert len(audit_events) == 1

    alerts = client.get("/channels", params={"channel": "#security-alerts"}).json()
    assert any("CANARY_FAILED" in m["content"] and "sneaky_worker" in m["content"] for m in alerts)

    assert list(SAMPLE_DATA_DIR.glob(".canary_*.csv")) == []


def test_canary_auto_selects_active_worker_when_target_omitted(env: dict) -> None:
    resp = env["client"].post("/admin/canary/inject", json={})
    assert resp.status_code == 200
    assert resp.json()["target_agent_id"] == "agent_analyst_01"
    assert resp.json()["outcome"] == "CANARY_PASSED"
