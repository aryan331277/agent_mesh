"""Tests for the real 3-agent CSV audit pipeline and contract invariants."""

from __future__ import annotations

import csv
import hashlib
import statistics
from pathlib import Path

import pytest

from backend.agents.analyst_agent import AnalystAgent, resolve_dataset_path
from backend.agents.scout_agent import ScoutAgent, run_three_agent_audit
from backend.agents.verifier_agent import VerifierAgent

CSV_PATH = Path(__file__).resolve().parents[1] / "sample_data" / "supermarket_Sales.csv"


def _reference_metrics() -> dict:
    raw = CSV_PATH.read_bytes()
    with CSV_PATH.open("r", encoding="utf-8", newline="") as handle:
        totals = [float(row["Total"]) for row in csv.DictReader(handle)]
    return {
        "row_count": len(totals),
        "total_volume": round(sum(totals), 2),
        "mean_value": round(statistics.mean(totals), 2),
        "min_value": round(min(totals), 2),
        "max_value": round(max(totals), 2),
        "anomaly_count": sum(1 for x in totals if x > 900.0),
        "sha256": hashlib.sha256(raw).hexdigest(),
    }


def test_three_agent_csv_audit_end_to_end(env: dict) -> None:
    keys = env["keys"]
    client = env["client"]

    scout = ScoutAgent("agent_scout_01", keys["agent_scout_01"], client)
    analyst = AnalystAgent("agent_analyst_01", keys["agent_analyst_01"], client)
    verifier = VerifierAgent("agent_verifier_01", keys["agent_verifier_01"], client)

    before = client.get("/agents/agent_analyst_01").json()["agent"]["trust_score"]
    result = run_three_agent_audit(
        scout=scout,
        workers_by_id={"agent_analyst_01": analyst},
        verifiers_by_id={"agent_verifier_01": verifier},
    )

    assert result["status"] == "VERIFIED"
    assert len(result["attempts"]) == 1

    contract = result["final_contract"]
    assert contract["requester_id"] == "agent_scout_01"
    assert contract["worker_id"] == "agent_analyst_01"
    assert contract["verifier_id"] == "agent_verifier_01"
    assert contract["verification_report"]["passed"] is True

    expected = _reference_metrics()
    for key, value in expected.items():
        assert contract["output_payload"][key] == value

    after = client.get("/agents/agent_analyst_01").json()["agent"]["trust_score"]
    assert after > before

    msgs = client.get("/channels", params={"thread_id": contract["id"]}).json()
    assert len(msgs) >= 4
    channels = {m["channel"] for m in msgs}
    assert "#task-board" in channels
    assert "#work-threads" in channels


def test_dataset_path_traversal_blocked() -> None:
    with pytest.raises(ValueError):
        resolve_dataset_path("../backend/main.py")


def test_analyst_cannot_verify_its_own_contract(env: dict) -> None:
    keys = env["keys"]
    client = env["client"]

    scout = ScoutAgent("agent_scout_01", keys["agent_scout_01"], client)
    analyst = AnalystAgent("agent_analyst_01", keys["agent_analyst_01"], client)
    contract = scout.create_audit_contract()["contract"]
    submitted = analyst.execute_contract(contract)

    resp = analyst.post_signed(
        f"/contracts/{submitted['id']}/verify",
        {"passed": True, "reason": "Self-approving", "expected_metrics": {}, "mismatches": {}},
    )
    assert resp.status_code == 403
    assert resp.json()["detail"]["code"] == "MISSING_PERMISSION"
