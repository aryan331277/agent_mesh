"""Tests for Phase 2 Ed25519 asymmetric identity verification."""

from __future__ import annotations

import json
import secrets
import time

from sqlmodel import Session

from backend.agents.base import BaseAgent
from backend.auth.verifier import (
    Ed25519Verifier,
    HMACTokenVerifier,
    encode_hmac_credential,
    generate_ed25519_keypair,
    sign_ed25519,
    sign_hmac,
)
from backend.models import Agent


def test_health_reports_ed25519_active(env: dict) -> None:
    resp = env["client"].get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["auth_scheme"] == "ed25519"
    assert body["llm_configured"] is False
    assert body["llm_model"] == "openai/gpt-oss-20b"


def test_client_supplied_public_key_never_sends_private_key(env: dict) -> None:
    private_key, public_credential = generate_ed25519_keypair()

    reg = env["client"].post(
        "/agents/register",
        json={
            "id": "self_key_agent",
            "name": "Zero Knowledge Key Owner",
            "owner_id": "crypto_team",
            "capabilities": ["data_analysis"],
            "permissions": ["read:dataset", "submit:report"],
            "public_key": public_credential,
        },
    )
    assert reg.status_code == 201
    body = reg.json()
    assert body["private_key"] is None
    assert body["public_key"] == public_credential

    # DB holds ONLY the public key (never the private key).
    with Session(env["engine"]) as session:
        row = session.get(Agent, "self_key_agent")
        assert row is not None
        assert row.public_credential == public_credential
        assert private_key not in row.public_credential

    # Agent authenticates successfully with its local private key.
    agent = BaseAgent("self_key_agent", private_key, env["client"])
    resp = agent.post_signed(
        "/discover",
        {
            "requester_id": "self_key_agent",
            "required_capability": "data_verification",
            "required_permissions": ["read:dataset", "verify:report"],
        },
    )
    assert resp.status_code == 200


def test_invalid_public_key_rejected(env: dict) -> None:
    resp = env["client"].post(
        "/agents/register",
        json={
            "id": "bad_key_agent",
            "name": "Bad Key",
            "owner_id": "oops",
            "capabilities": ["data_analysis"],
            "permissions": ["read:dataset"],
            "public_key": "not-a-valid-ed25519-key",
        },
    )
    assert resp.status_code == 400
    assert resp.json()["detail"]["code"] == "INVALID_PUBLIC_KEY"


def test_ed25519_signature_detects_body_tampering(env: dict) -> None:
    agent_id = "agent_scout_01"
    priv = env["keys"][agent_id]
    original_payload = {
        "requester_id": agent_id,
        "required_capability": "data_analysis",
        "required_permissions": ["read:dataset", "submit:report"],
        "min_trust": 0.40,
    }
    original_body = json.dumps(original_payload, separators=(",", ":"), sort_keys=True).encode()
    ts = str(int(time.time()))
    nonce = secrets.token_hex(16)
    sig = sign_ed25519(priv, original_body, ts, nonce)

    tampered_payload = dict(original_payload, min_trust=0.0)
    tampered_body = json.dumps(tampered_payload, separators=(",", ":"), sort_keys=True).encode()

    resp = env["client"].post(
        "/discover",
        content=tampered_body,
        headers={
            "Content-Type": "application/json",
            "X-Agent-Id": agent_id,
            "X-Timestamp": ts,
            "X-Nonce": nonce,
            "X-Auth-Proof": sig,
        },
    )
    assert resp.status_code == 401
    assert resp.json()["detail"]["code"] == "IMPERSONATION_DETECTED"


def test_identity_verifier_protocol_remains_swappable() -> None:
    priv, pub_cred = generate_ed25519_keypair()
    ed_agent = Agent(
        id="ed_a", name="Ed", owner_id="t", public_credential=pub_cred
    )
    ed_verifier = Ed25519Verifier()
    sig = sign_ed25519(priv, b"hello", "100", "n1")
    assert ed_verifier.verify(ed_agent, b"hello", "100", "n1", sig) is True
    assert ed_verifier.verify(ed_agent, b"tampered", "100", "n1", sig) is False

    secret = "runtime-test-secret"
    hmac_agent = Agent(
        id="hm_a", name="HM", owner_id="t", public_credential=encode_hmac_credential(secret)
    )
    hmac_verifier = HMACTokenVerifier()
    proof = sign_hmac(secret, b"hello", "100", "n1")
    assert hmac_verifier.verify(hmac_agent, b"hello", "100", "n1", proof) is True
    assert hmac_verifier.verify(hmac_agent, b"tampered", "100", "n1", proof) is False
