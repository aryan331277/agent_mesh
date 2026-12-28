"""Tests for human control plane: audit filtering, kill switches, resume, Slack no-op."""

from __future__ import annotations

from backend.agents.analyst_agent import AnalystAgent
from backend.agents.scout_agent import ScoutAgent
from backend.social import discord_bridge, slack_bridge


def test_single_agent_kill_switch_stops_inflight_work_and_resume(env: dict) -> None:
    keys = env["keys"]
    client = env["client"]

    scout = ScoutAgent("agent_scout_01", keys["agent_scout_01"], client)
    analyst = AnalystAgent("agent_analyst_01", keys["agent_analyst_01"], client)
    contract = scout.create_audit_contract()["contract"]

    halt = client.post(
        "/admin/agents/agent_analyst_01/halt",
        json={"reason": "Suspicious CSV query spike"},
    )
    assert halt.status_code == 200
    assert halt.json()["status"] == "HALTED"
    assert halt.json()["halted_contracts"] == 1

    updated_contract = client.get(f"/contracts/{contract['id']}").json()
    assert updated_contract["status"] == "HALTED_BY_HUMAN"

    blocked = analyst.post_signed(
        f"/contracts/{contract['id']}/accept", {"worker_id": "agent_analyst_01"}
    )
    assert blocked.status_code == 403
    assert blocked.json()["detail"]["code"] == "AGENT_HALTED"

    resume = client.post(
        "/admin/agents/agent_analyst_01/resume",
        json={"reason": "Investigation cleared"},
    )
    assert resume.status_code == 200
    assert resume.json()["status"] == "ACTIVE"

    discover_after = analyst.post_signed(
        "/discover",
        {
            "requester_id": "agent_analyst_01",
            "required_capability": "data_verification",
            "required_permissions": ["read:dataset", "verify:report"],
        },
    )
    assert discover_after.status_code == 200

    kill_events = client.get(
        "/audit", params={"agent_id": "agent_analyst_01", "action": "KILL_SWITCH_TRIGGERED"}
    ).json()
    assert len(kill_events) == 1
    assert "Suspicious CSV query spike" in kill_events[0]["reason"]


def test_global_kill_switch_halts_all_agents(env: dict) -> None:
    client = env["client"]
    keys = env["keys"]
    scout = ScoutAgent("agent_scout_01", keys["agent_scout_01"], client)
    scout.create_audit_contract()

    halt_all = client.post("/admin/halt-all", json={"reason": "Emergency drill"})
    assert halt_all.status_code == 200
    assert halt_all.json()["halted_contracts"] == 1
    assert len(halt_all.json()["affected_agents"]) == 3

    for agent in client.get("/agents").json():
        assert agent["status"] == "HALTED"

    blocked = scout.post_signed(
        "/discover",
        {
            "requester_id": "agent_scout_01",
            "required_capability": "data_analysis",
            "required_permissions": ["read:dataset", "submit:report"],
        },
    )
    assert blocked.status_code == 403
    assert blocked.json()["detail"]["code"] == "AGENT_HALTED"


def test_slack_bridge_noops_without_webhook(monkeypatch) -> None:
    monkeypatch.delenv("SLACK_WEBHOOK_URL", raising=False)
    delivered = slack_bridge.mirror_message("#task-board", "t1", "agent_scout_01", "Hello")
    assert delivered is False


def test_discord_bridge_noops_and_routes_per_channel(monkeypatch) -> None:
    for var in (
        "DISCORD_WEBHOOK_TASK_BOARD",
        "DISCORD_WEBHOOK_WORK_THREADS",
        "DISCORD_WEBHOOK_SECURITY_ALERTS",
        "DISCORD_WEBHOOK_URL",
    ):
        monkeypatch.delenv(var, raising=False)

    assert discord_bridge.is_discord_configured() is False
    assert discord_bridge.mirror_message("#task-board", "t1", "agent_scout_01", "Hi") is False

    monkeypatch.setenv("DISCORD_WEBHOOK_SECURITY_ALERTS", "https://example.invalid/alerts")
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://example.invalid/fallback")
    assert discord_bridge.is_discord_configured() is True
    assert (
        discord_bridge.resolve_webhook_url("#security-alerts")
        == "https://example.invalid/alerts"
    )
    assert (
        discord_bridge.resolve_webhook_url("#task-board")
        == "https://example.invalid/fallback"
    )


def test_human_trust_adjustment_updates_discovery_and_audit(env: dict) -> None:
    client = env["client"]

    # Lower agent_analyst_01 below the 0.40 hiring floor.
    adj = client.post(
        "/admin/agents/agent_analyst_01/trust",
        json={"trust_score": 0.25, "reason": "Manual calibration test"},
    )
    assert adj.status_code == 200
    body = adj.json()
    assert body["trust_before"] == 0.55
    assert body["trust_after"] == 0.25
    assert body["below_discovery_floor"] is True

    # Discovery must now skip agent_analyst_01 automatically.
    disc = client.post(
        "/demo/discover",
        json={
            "required_capability": "data_analysis",
            "required_permissions": ["read:dataset", "submit:report"],
            "min_trust": 0.40,
        },
    ).json()
    assert disc["selected"] is None

    events = client.get(
        "/audit", params={"agent_id": "agent_analyst_01", "action": "TRUST_ADJUSTED_BY_HUMAN"}
    ).json()
    assert len(events) == 1
    assert "Manual calibration test" in events[0]["reason"]


def test_human_can_post_channel_message_and_customize_teamwork_threshold(env: dict) -> None:
    client = env["client"]

    msg = client.post(
        "/channels/message",
        json={"channel": "#task-board", "content": "Operator note: audit bills over 500."},
    )
    assert msg.status_code == 201
    assert msg.json()["sender_id"] == "HUMAN_ADMIN"

    tw = client.post(
        "/demo/run-teamwork",
        json={"anomaly_threshold": 500.0, "goal": "Spot mid-size anomalies above 500."},
    )
    assert tw.status_code == 200
    metrics = tw.json()["metrics"]
    assert metrics["anomaly_threshold"] == 500.0
    assert metrics["anomaly_count"] == 227


def test_parse_and_create_custom_agent_for_peer_verification(env: dict) -> None:
    client = env["client"]

    # Parse plain-English request (offline deterministic fallback inside pytest).
    parsed = client.post(
        "/demo/parse-agent-spec",
        json={
            "prompt": (
                "Create Data Analyst 2 owned by finance_team who can analyze CSVs "
                "and verify other analysts with delete access, trust 0.60"
            )
        },
    )
    assert parsed.status_code == 200
    body = parsed.json()
    assert body["reasoning_mode"] == "deterministic_fallback"
    assert len(body["agents"]) == 1
    spec = body["agents"][0]
    assert "verify:report" in spec["permissions"]
    assert "submit:report" in spec["permissions"]
    assert "delete:*" not in spec["permissions"]
    assert any("delete" in n.lower() for n in body["denied_notes"])

    # Create Data Analyst 2 with a real Ed25519 keypair.
    created = client.post("/demo/agents/create", json=spec)
    assert created.status_code == 201
    analyst_2_id = created.json()["agent"]["id"]

    # Delegate Data Analyst 2 to verify Data Analyst 1's real CSV work!
    tw = client.post(
        "/demo/run-teamwork",
        json={
            "worker_id": "agent_analyst_01",
            "verifier_id": analyst_2_id,
            "anomaly_threshold": 900.0,
        },
    )
    assert tw.status_code == 200
    result = tw.json()
    assert result["status"] == "VERIFIED"
    assert result["worker_id"] == "agent_analyst_01"
    assert result["verifier_id"] == analyst_2_id
    assert result["metrics"]["anomaly_count"] == 26
