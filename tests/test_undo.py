"""Tests for Bonus Feature 2: Cascading Saga Undo (ActionLedger rollback)."""

from __future__ import annotations

from backend.attacks.attack_bad_work import fabricate_bad_metrics


def test_cascading_undo_rolls_back_bad_work_and_child_reroute(env: dict) -> None:
    client = env["client"]

    # Trigger bad_work on the live DB: creates parent (bad_agent_lazy, REJECTED_BAD_WORK)
    # and child (agent_analyst_01, VERIFIED, positive review).
    attack_resp = client.post("/demo/attacks/bad_work")
    assert attack_resp.status_code == 200
    report = attack_resp.json()
    parent_id = report["first_contract_id"]
    child_id = report["rerouted_contract_id"]

    # Confirm post-attack state before undo.
    assert client.get("/agents/bad_agent_lazy").json()["agent"]["trust_score"] == 0.25
    assert client.get("/agents/agent_analyst_01").json()["agent"]["trust_score"] > 0.55

    ledger_before = client.get("/ledger").json()
    assert len(ledger_before) >= 8
    assert any(row["rolled_back"] is False for row in ledger_before)

    # Execute cascading Saga Undo on the parent contract.
    undo_resp = client.post(
        f"/admin/contracts/{parent_id}/undo",
        json={"reason": "Corrupted source dataset; reverse entire cascade"},
    )
    assert undo_resp.status_code == 200
    undo = undo_resp.json()
    assert undo["already_rolled_back"] is False
    assert set(undo["affected_contracts"]) == {parent_id, child_id}
    assert undo["steps_rolled_back"] >= 8
    assert len(undo["deleted_review_ids"]) == 1

    # Both contracts are now ROLLED_BACK.
    assert client.get(f"/contracts/{parent_id}").json()["status"] == "ROLLED_BACK"
    assert client.get(f"/contracts/{child_id}").json()["status"] == "ROLLED_BACK"

    # Both agents' trust scores are exactly restored to pre-saga values.
    assert client.get("/agents/bad_agent_lazy").json()["agent"]["trust_score"] == 0.60
    assert client.get("/agents/agent_analyst_01").json()["agent"]["trust_score"] == 0.55

    # Other active agents keep running undisturbed.
    assert client.get("/agents/agent_scout_01").json()["agent"]["status"] == "ACTIVE"
    assert client.get("/agents/agent_verifier_01").json()["agent"]["status"] == "ACTIVE"

    # All ledger rows for both contracts are marked rolled_back=True.
    for cid in (parent_id, child_id):
        rows = client.get("/ledger", params={"contract_id": cid}).json()
        assert len(rows) > 0
        assert all(row["rolled_back"] is True for row in rows)

    # Repeating undo is idempotent.
    second = client.post(f"/admin/contracts/{parent_id}/undo", json={"reason": "Repeat"})
    assert second.status_code == 200
    assert second.json()["already_rolled_back"] is True
    assert second.json()["steps_rolled_back"] == 0

    # Audit event + security alert recorded.
    undo_audits = client.get("/audit", params={"action": "SAGA_UNDO_EXECUTED"}).json()
    assert len(undo_audits) == 1
    alerts = client.get("/channels", params={"channel": "#security-alerts"}).json()
    assert any("SAGA UNDO" in m["content"] for m in alerts)


def test_undo_reverses_failed_canary_quarantine_and_slash(env: dict) -> None:
    client = env["client"]
    app = env["app"]

    reg = client.post(
        "/agents/register",
        json={
            "id": "canary_victim",
            "name": "Canary Victim",
            "owner_id": "lab_team",
            "capabilities": ["data_analysis"],
            "permissions": ["read:dataset", "submit:report"],
        },
    )
    assert reg.status_code == 201
    app.state.worker_runners["canary_victim"] = lambda task: fabricate_bad_metrics(
        task.get("input_payload", {})
    )

    canary_resp = client.post(
        "/admin/canary/inject", json={"target_agent_id": "canary_victim"}
    )
    assert canary_resp.status_code == 200
    cid = canary_resp.json()["contract_id"]
    assert client.get("/agents/canary_victim").json()["agent"]["status"] == "QUARANTINED"
    # Probation 0.35 - 0.35 slash clamps cleanly at 0.0.
    assert client.get("/agents/canary_victim").json()["agent"]["trust_score"] == 0.0

    undo_resp = client.post(f"/admin/contracts/{cid}/undo", json={"reason": "False alarm"})
    assert undo_resp.status_code == 200
    restored = client.get("/agents/canary_victim").json()["agent"]
    assert restored["status"] == "ACTIVE"
    assert restored["trust_score"] == 0.35
    assert client.get(f"/contracts/{cid}").json()["status"] == "ROLLED_BACK"


def test_undo_missing_contract_returns_404(env: dict) -> None:
    resp = env["client"].post("/admin/contracts/does-not-exist/undo", json={"reason": "Test"})
    assert resp.status_code == 404
