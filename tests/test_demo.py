"""Tests for UI-ready live demo endpoints (/demo/run-teamwork, /demo/attacks/*, /demo/reset)."""

from __future__ import annotations


def test_demo_teamwork_attacks_and_reset_lifecycle(env: dict) -> None:
    client = env["client"]

    # 1. Run 3-agent teamwork live.
    teamwork = client.post("/demo/run-teamwork")
    assert teamwork.status_code == 200
    tw = teamwork.json()
    assert tw["status"] == "VERIFIED"
    assert tw["worker_id"] == "agent_analyst_01"
    assert tw["verifier_id"] == "agent_verifier_01"
    assert tw["trust_after"]["agent_analyst_01"] > tw["trust_before"]["agent_analyst_01"]
    assert tw["metrics"]["row_count"] == 1000

    # 2. Run all 3 attacks live on the same database.
    imp = client.post("/demo/attacks/impersonation")
    assert imp.status_code == 200
    assert imp.json()["survived"] is True

    fake = client.post("/demo/attacks/fake_reviews")
    assert fake.status_code == 200
    assert fake.json()["survived"] is True

    bad = client.post("/demo/attacks/bad_work")
    assert bad.status_code == 200
    assert bad.json()["survived"] is True

    # Unknown attack returns 404; repeating an already-run attack returns 409.
    assert client.post("/demo/attacks/not_real").status_code == 404
    assert client.post("/demo/attacks/impersonation").status_code == 409

    # 3. Reset wipes everything and restores the 3 clean honest agents with fresh Ed25519 keys.
    reset = client.post("/demo/reset")
    assert reset.status_code == 200
    r = reset.json()
    assert r["status"] == "reset"
    assert r["auth_scheme"] == "ed25519"
    assert len(r["agents"]) == 3
    assert {a["id"] for a in r["agents"]} == {
        "agent_scout_01",
        "agent_analyst_01",
        "agent_verifier_01",
    }
    assert client.get("/contracts").json() == []
    assert client.get("/ledger").json() == []

    # After reset, teamwork works again cleanly.
    teamwork_again = client.post("/demo/run-teamwork")
    assert teamwork_again.status_code == 200
    assert teamwork_again.json()["status"] == "VERIFIED"

    # GET /reviews returns real persisted reviews.
    reviews = client.get("/reviews")
    assert reviews.status_code == 200
    assert len(reviews.json()) >= 1

    # POST /demo/discover returns full funnel with winner and filtered-out reasons.
    disc = client.post(
        "/demo/discover",
        json={
            "required_capability": "data_analysis",
            "required_permissions": ["read:dataset", "submit:report"],
            "min_trust": 0.40,
        },
    )
    assert disc.status_code == 200
    assert disc.json()["selected"]["agent_id"] == "agent_analyst_01"
    assert len(disc.json()["filtered_out"]) == 2

    # rerun=true allows re-running attacks cleanly without 409 dead ends.
    assert client.post("/demo/attacks/fake_reviews?rerun=true").json()["survived"] is True
    assert client.post("/demo/attacks/fake_reviews?rerun=true").json()["survived"] is True
    assert client.post("/demo/attacks/bad_work?rerun=true").json()["survived"] is True
    assert client.post("/demo/attacks/bad_work?rerun=true").json()["survived"] is True
