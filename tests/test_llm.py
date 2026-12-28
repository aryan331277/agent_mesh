"""Tests for Groq LLM reasoning layer offline fallback and deterministic integrity."""

from __future__ import annotations

from backend.agents import llm
from backend.agents.analyst_agent import AnalystAgent
from backend.agents.scout_agent import ScoutAgent, run_three_agent_audit
from backend.agents.verifier_agent import VerifierAgent


def test_offline_fallback_tags_all_three_agents(env: dict) -> None:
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
    contract = result["final_contract"]
    assert contract["status"] == "VERIFIED"

    # Scout plan fallback metadata.
    assert contract["input_payload"]["reasoning_mode"] == "deterministic_fallback"
    assert contract["input_payload"]["task_plan"]

    # Analyst executive summary fallback metadata.
    assert contract["output_payload"]["reasoning_mode"] == "deterministic_fallback"
    assert "322966.75" in contract["output_payload"]["executive_summary"]

    # Verifier narrative fallback metadata.
    assert contract["verification_report"]["reasoning_mode"] == "deterministic_fallback"
    assert "APPROVED" in contract["verification_report"]["reason"]

    # Task board and work threads carry the agent narrative.
    thread = client.get("/channels", params={"thread_id": contract["id"]}).json()
    assert any("Plan (deterministic_fallback):" in m["content"] for m in thread)
    assert any("Summary (deterministic_fallback):" in m["content"] for m in thread)


def test_llm_helpers_return_fallback_when_api_key_missing(monkeypatch) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_MODEL", raising=False)

    assert llm.is_groq_configured() is False
    assert llm.get_groq_model() == "openai/gpt-oss-20b"

    plan = llm.generate_scout_plan("supermarket_Sales.csv", "Total", 900.0)
    assert plan.reasoning_mode == "deterministic_fallback"
    assert plan.model == "template"
    assert "supermarket_Sales.csv" in plan.text

    verdict = llm.generate_verifier_verdict(
        passed=False,
        dataset="supermarket_Sales.csv",
        mismatches={"total_volume": {"expected": 322966.75, "submitted": 999999999.0}},
        expected_metrics={"row_count": 1000, "total_volume": 322966.75},
    )
    assert verdict.reasoning_mode == "deterministic_fallback"
    assert "REJECTED" in verdict.text
    assert "total_volume" in verdict.text


def test_health_never_exposes_api_key(env: dict, monkeypatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "dummy-non-secret-check-value")
    resp = env["client"].get("/health")
    assert resp.status_code == 200
    assert resp.json()["llm_configured"] is True
    assert "dummy-non-secret-check-value" not in resp.text
