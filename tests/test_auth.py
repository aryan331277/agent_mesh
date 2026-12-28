"""Tests for authentication, replay protection, and public registration rules."""

from __future__ import annotations

import secrets
import time

from backend.agents.base import BaseAgent
from backend.auth.verifier import generate_ed25519_keypair


def _sample_discover_body(agent_id: str) -> dict:
    return {
        "requester_id": agent_id,
        "required_capability": "data_analysis",
        "required_permissions": ["read:dataset", "submit:report"],
        "min_trust": 0.40,
        "exclude_agents": [],
    }


def test_missing_headers_rejected(env: dict) -> None:
    resp = env["client"].post("/discover", json=_sample_discover_body("agent_scout_01"))
    assert resp.status_code == 401
    assert resp.json()["detail"]["code"] == "MISSING_AUTH_HEADERS"


def test_unknown_agent_rejected(env: dict) -> None:
    priv, _ = generate_ed25519_keypair()
    ghost = BaseAgent("ghost_99", priv, env["client"])
    resp = ghost.post_signed("/discover", _sample_discover_body("ghost_99"))
    assert resp.status_code == 404
    assert resp.json()["detail"]["code"] == "AGENT_NOT_FOUND"


def test_forged_proof_rejected_without_burning_nonce(env: dict) -> None:
    scout_key = env["keys"]["agent_scout_01"]
    wrong_key, _ = generate_ed25519_keypair()
    attacker = BaseAgent("agent_scout_01", wrong_key, env["client"])
    shared_nonce = secrets.token_hex(12)
    ts = str(int(time.time()))

    forged = attacker.post_signed(
        "/discover", _sample_discover_body("agent_scout_01"), timestamp=ts, nonce=shared_nonce
    )
    assert forged.status_code == 401
    assert forged.json()["detail"]["code"] == "IMPERSONATION_DETECTED"

    # Legitimate agent using that same nonce still succeeds (forged call didn't burn it).
    legit = BaseAgent("agent_scout_01", scout_key, env["client"])
    ok = legit.post_signed(
        "/discover", _sample_discover_body("agent_scout_01"), timestamp=ts, nonce=shared_nonce
    )
    assert ok.status_code == 200


def test_nonce_replay_and_stale_timestamp_rejected(env: dict) -> None:
    scout = BaseAgent("agent_scout_01", env["keys"]["agent_scout_01"], env["client"])
    body = _sample_discover_body("agent_scout_01")
    ts = str(int(time.time()))
    nc = secrets.token_hex(16)

    first = scout.post_signed("/discover", body, timestamp=ts, nonce=nc)
    assert first.status_code == 200

    replay = scout.post_signed("/discover", body, timestamp=ts, nonce=nc)
    assert replay.status_code == 401
    assert replay.json()["detail"]["code"] == "REPLAY_DETECTED"

    stale = scout.post_signed("/discover", body, timestamp=str(int(time.time()) - 120))
    assert stale.status_code == 401
    assert stale.json()["detail"]["code"] == "REPLAY_DETECTED"


def test_body_identity_spoof_quarantines_sender(env: dict) -> None:
    reg = env["client"].post(
        "/agents/register",
        json={
            "id": "rogue_01",
            "name": "Rogue",
            "owner_id": "bad_org",
            "capabilities": ["data_analysis"],
            "permissions": ["read:dataset", "submit:report"],
        },
    )
    assert reg.status_code == 201
    rogue = BaseAgent("rogue_01", reg.json()["private_key"], env["client"])

    resp = rogue.post_signed("/discover", _sample_discover_body("agent_scout_01"))
    assert resp.status_code == 403
    assert resp.json()["detail"]["code"] == "IDENTITY_MISMATCH"

    profile = env["client"].get("/agents/rogue_01").json()["agent"]
    assert profile["status"] == "QUARANTINED"


def test_public_registration_defaults_and_exposes_only_public_key(env: dict) -> None:
    payload = {
        "id": "new_agent_01",
        "name": "New Analyst",
        "owner_id": "ext_team",
        "capabilities": ["data_analysis"],
        "permissions": ["read:dataset"],
        # Privileged fields must be ignored by Pydantic schema.
        "trust_score": 0.99,
        "is_seed_trusted": True,
    }
    resp = env["client"].post("/agents/register", json=payload)
    assert resp.status_code == 201
    data = resp.json()
    assert data["auth_scheme"] == "ed25519"
    # New external agents start in probation (0.35), below the 0.40 discovery floor.
    assert data["agent"]["trust_score"] == 0.35
    assert data["agent"]["is_seed_trusted"] is False
    assert data["public_key"].startswith("ed25519:")
    assert data["agent"]["public_key"] == data["public_key"]
    assert len(data["private_key"]) == 64

    dup = env["client"].post("/agents/register", json=payload)
    assert dup.status_code == 409

    for item in env["client"].get("/agents").json():
        assert item["public_key"].startswith("ed25519:")
        assert "private_key" not in item
