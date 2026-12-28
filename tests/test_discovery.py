"""Tests for autonomous capability, least-privilege, and trust-ranked discovery."""

from __future__ import annotations

from sqlmodel import Session

from backend.agents.scout_agent import ScoutAgent
from backend.core import registry
from backend.models import ContractStatus, TaskContract


def test_discovery_filters_by_permissions_trust_and_status(env: dict) -> None:
    with Session(env["engine"]) as session:
        registry.register_agent(
            session,
            "analyst_readonly",
            "Readonly Analyst",
            "team_b",
            ["data_analysis"],
            ["read:dataset"],
            initial_trust=0.95,
        )
        registry.register_agent(
            session,
            "analyst_lowtrust",
            "Low Trust Analyst",
            "team_c",
            ["data_analysis"],
            ["read:dataset", "submit:report"],
            initial_trust=0.30,
        )
        registry.register_agent(
            session,
            "analyst_high",
            "High Trust Analyst",
            "team_d",
            ["data_analysis"],
            ["read:dataset", "submit:report"],
            initial_trust=0.80,
        )
        registry.register_agent(
            session,
            "analyst_halted",
            "Halted Analyst",
            "team_e",
            ["data_analysis"],
            ["read:dataset", "submit:report"],
            initial_trust=0.99,
        )
    env["client"].post("/admin/agents/analyst_halted/halt", json={"reason": "Test halt"})

    scout = ScoutAgent("agent_scout_01", env["keys"]["agent_scout_01"], env["client"])
    result = scout.discover_partner(
        "data_analysis", ["read:dataset", "submit:report"], min_trust=0.40
    )

    assert result["selected"]["agent_id"] == "analyst_high"
    ids = [c["agent_id"] for c in result["candidates"]]
    assert ids == ["analyst_high", "agent_analyst_01"]
    assert "analyst_high" in result["selection_reason"]

    audit_events = env["client"].get("/audit", params={"action": "DISCOVER_PARTNER"}).json()
    assert len(audit_events) >= 1
    assert audit_events[0]["target_id"] == "analyst_high"

    msgs = env["client"].get("/channels", params={"channel": "#task-board"}).json()
    assert any("analyst_high" in m["content"] for m in msgs)


def test_discovery_tie_breaks_by_completed_tasks(env: dict) -> None:
    with Session(env["engine"]) as session:
        registry.register_agent(
            session,
            "peer_a",
            "Peer A",
            "team_a",
            ["data_analysis"],
            ["read:dataset", "submit:report"],
            initial_trust=0.75,
        )
        registry.register_agent(
            session,
            "peer_b",
            "Peer B",
            "team_b",
            ["data_analysis"],
            ["read:dataset", "submit:report"],
            initial_trust=0.75,
        )
        session.add(
            TaskContract(
                requester_id="agent_scout_01",
                worker_id="peer_b",
                verifier_id="agent_verifier_01",
                required_capability="data_analysis",
                required_permissions=["read:dataset", "submit:report"],
                status=ContractStatus.VERIFIED,
            )
        )
        session.commit()

    scout = ScoutAgent("agent_scout_01", env["keys"]["agent_scout_01"], env["client"])
    result = scout.discover_partner("data_analysis", ["read:dataset", "submit:report"])
    assert result["selected"]["agent_id"] == "peer_b"
    assert result["selected"]["completed_tasks"] == 1
