"""Tests for filtered CSV auditing, natural-language task routing, and Discord profile embeds."""

from __future__ import annotations

from backend.agents.analyst_agent import analyze_csv
from backend.agents.llm import parse_task_request_from_text
from backend.agents.verifier_agent import independently_compute_metrics
from backend.social import discord_bridge


def test_filtered_csv_audit_matches_independent_verifier() -> None:
    filters = {"Product line": "Food and beverages", "City": "Yangon"}
    analyst_metrics = analyze_csv(
        amount_column="Total", anomaly_threshold=500.0, filters=filters
    )
    verifier_metrics = independently_compute_metrics(
        dataset_name="supermarket_Sales.csv",
        amount_column="Total",
        anomaly_threshold=500.0,
        filters=filters,
    )
    assert analyst_metrics == verifier_metrics
    assert 0 < analyst_metrics["row_count"] < 1000
    assert analyst_metrics["filters"] == filters


def test_task_parser_routes_audit_and_rejects_unsupported(monkeypatch) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    audit = parse_task_request_from_text(
        "audit Food and beverages sales in Yangon where Total is over 500"
    )
    assert audit["action"] == "audit"
    assert audit["supported"] is True
    assert audit["amount_column"] == "Total"
    assert audit["anomaly_threshold"] == 500.0
    assert audit["filters"] == {"City": "Yangon", "Product line": "Food and beverages"}

    refused = parse_task_request_from_text("send an email to my boss and delete the file")
    assert refused["action"] == "unsupported"
    assert refused["supported"] is False


def test_discord_distinct_agent_colors_and_profile_embed() -> None:
    scout_color = discord_bridge.get_agent_color("agent_scout_01", "Posted contract")
    analyst_color = discord_bridge.get_agent_color("agent_analyst_01", "Submitted report")
    verifier_color = discord_bridge.get_agent_color("agent_verifier_01", "VERIFIED report")
    assert len({scout_color, analyst_color, verifier_color}) == 3

    embed = discord_bridge.build_agent_profile_embed(
        {
            "id": "agent_analyst_01",
            "name": "Data Analyst",
            "owner_id": "data_team",
            "status": "ACTIVE",
            "trust_score": 0.55,
            "capabilities": ["data_analysis", "csv_audit"],
            "permissions": ["read:dataset", "submit:report"],
            "public_key": "ed25519:" + "a" * 64,
            "completed_tasks": 2,
            "is_seed_trusted": True,
        }
    )
    assert embed["color"] == analyst_color
    field_names = [f["name"] for f in embed["fields"]]
    assert "Trust Score (floor 0.40)" in field_names
    assert "Allowed Permissions" in field_names
    assert "Denied Permissions" in field_names
    assert "Ed25519 Public Key (no private key on server)" in field_names


def test_discord_avatar_resolution(monkeypatch) -> None:
    scout_img = discord_bridge.resolve_avatar_file("agent_scout_01")
    analyst_img = discord_bridge.resolve_avatar_file("agent_analyst_01")
    verifier_img = discord_bridge.resolve_avatar_file("agent_verifier_01")
    sec_img = discord_bridge.resolve_avatar_file("rogue_imposter")
    trust_img = discord_bridge.resolve_avatar_file("trust_engine")
    assert scout_img and scout_img.name == "scout.png"
    assert analyst_img and analyst_img.name == "analyst.png"
    assert verifier_img and verifier_img.name == "verifier.png"
    assert sec_img and sec_img.name == "security.png"
    assert trust_img and trust_img.name == "trust.png"

    monkeypatch.setenv("DISCORD_AVATAR_BASE_URL", "https://example.invalid/avatars/")
    assert discord_bridge.resolve_avatar_url("agent_scout_01") == "https://example.invalid/avatars/scout.png"
