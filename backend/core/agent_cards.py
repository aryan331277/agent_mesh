"""A2A-compatible Registry-Attested Signed Agent Cards (Ed25519).

Aligns AgentMesh discovery with the Google / Linux Foundation Agent2Agent (A2A)
Agent Card format while defending against Agent Card Shadowing: every served
card is signed over canonical JSON by the registry's ephemeral Ed25519 attestation
key, binding the agent's owner, capabilities, permissions, trust score, and
registered agent public key. External agents never share their private keys.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from backend.auth.verifier import ED25519_PREFIX, extract_ed25519_public_key
from backend.core.trust import DISCOVERY_TRUST_FLOOR
from backend.models import Agent, AgentStatus

REGISTRY_ISSUER = "agentmesh-registry"


def _canonical_json(data: dict[str, Any]) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _sign_card_payload(private_key_hex: str, payload: dict[str, Any]) -> str:
    private_key = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(private_key_hex))
    return private_key.sign(_canonical_json(payload)).hex()


def build_agent_card(
    agent: Agent,
    *,
    completed_tasks: int,
    registry_private_key: str,
    registry_public_key: str,
    base_url: str = "http://localhost:8000",
) -> dict[str, Any]:
    """Construct an A2A-style Agent Card signed by the registry's Ed25519 key."""
    base = base_url.rstrip("/")
    card_body: dict[str, Any] = {
        "protocol": "a2a-v1-compat",
        "id": agent.id,
        "name": agent.name,
        "description": (
            f"AgentMesh participant owned by '{agent.owner_id}' "
            f"with least-privilege permissions {list(agent.permissions)}."
        ),
        "url": f"{base}/agents/{agent.id}",
        "provider": {"organization": agent.owner_id},
        "version": "1.0.0",
        "capabilities": {
            "streaming": False,
            "pushNotifications": False,
            "declared": list(agent.capabilities),
        },
        "skills": [
            {"id": cap, "name": cap.replace("_", " ").title()}
            for cap in agent.capabilities
        ],
        "permissions": list(agent.permissions),
        "authentication": {
            "schemes": ["ed25519"],
            "agent_public_key": agent.public_credential,
            "replay_window_seconds": 60,
        },
        "reputation": {
            "trust_score": round(agent.trust_score, 4),
            "discovery_floor": DISCOVERY_TRUST_FLOOR,
            "discovery_eligible": (
                agent.status == AgentStatus.ACTIVE
                and agent.trust_score >= DISCOVERY_TRUST_FLOOR
            ),
            "verified_tasks": completed_tasks,
            "status": agent.status.value,
            "is_seed_trusted": agent.is_seed_trusted,
        },
        "issued_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
    }
    signature = _sign_card_payload(registry_private_key, card_body)
    return {
        **card_body,
        "attestation": {
            "issuer": REGISTRY_ISSUER,
            "algorithm": "ed25519",
            "registry_public_key": registry_public_key,
            "signature": signature,
        },
    }


def build_directory_card(
    agents: list[Agent],
    *,
    completed_counts: dict[str, int],
    registry_private_key: str,
    registry_public_key: str,
    base_url: str = "http://localhost:8000",
) -> dict[str, Any]:
    """Build the signed network directory card served at /.well-known/agent-card.json."""
    base = base_url.rstrip("/")
    sorted_agents = sorted(agents, key=lambda a: (-a.trust_score, a.id))
    body: dict[str, Any] = {
        "protocol": "a2a-v1-compat",
        "kind": "agent_registry_directory",
        "name": "AgentMesh Trust Network",
        "description": (
            "Zero-trust AI agent network with Ed25519 identity proofs, autonomous discovery, "
            "independent verification, Sybil resistance, and hash-chained audit logs."
        ),
        "url": base,
        "endpoints": {
            "discover": f"{base}/discover",
            "agents": f"{base}/agents",
            "contracts": f"{base}/contracts",
            "reviews": f"{base}/reviews",
            "audit_verify": f"{base}/audit/verify",
            "card_verify": f"{base}/agents/cards/verify",
        },
        "authentication": {
            "schemes": ["ed25519"],
            "replay_window_seconds": 60,
            "probation_initial_trust": 0.35,
            "discovery_floor": DISCOVERY_TRUST_FLOOR,
        },
        "agents": [
            {
                "id": a.id,
                "name": a.name,
                "owner_id": a.owner_id,
                "card_url": f"{base}/agents/{a.id}/card",
                "capabilities": list(a.capabilities),
                "trust_score": round(a.trust_score, 4),
                "verified_tasks": completed_counts.get(a.id, 0),
                "status": a.status.value,
                "agent_public_key": a.public_credential,
            }
            for a in sorted_agents
        ],
        "issued_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
    }
    signature = _sign_card_payload(registry_private_key, body)
    return {
        **body,
        "attestation": {
            "issuer": REGISTRY_ISSUER,
            "algorithm": "ed25519",
            "registry_public_key": registry_public_key,
            "signature": signature,
        },
    }


def verify_agent_card(card: dict[str, Any], expected_registry_public_key: str) -> dict[str, Any]:
    """Verify an A2A Agent Card (or directory card) against the registry's public key."""
    attestation = card.get("attestation")
    if not isinstance(attestation, dict):
        return {
            "valid": False,
            "agent_id": card.get("id"),
            "issuer": None,
            "reason": "Card is missing the registry attestation block.",
        }

    card_pub = str(attestation.get("registry_public_key") or "")
    sig_hex = str(attestation.get("signature") or "")
    issuer = str(attestation.get("issuer") or "")

    if not card_pub.startswith(ED25519_PREFIX) or card_pub != expected_registry_public_key:
        return {
            "valid": False,
            "agent_id": card.get("id"),
            "issuer": issuer,
            "registry_public_key": card_pub,
            "reason": (
                "Registry public key mismatch — possible Agent Card Shadowing or untrusted issuer."
            ),
        }

    public_key = extract_ed25519_public_key(expected_registry_public_key)
    if public_key is None or not sig_hex:
        return {
            "valid": False,
            "agent_id": card.get("id"),
            "issuer": issuer,
            "registry_public_key": card_pub,
            "reason": "Malformed registry public key or missing signature.",
        }

    card_body = {k: v for k, v in card.items() if k != "attestation"}
    try:
        public_key.verify(bytes.fromhex(sig_hex), _canonical_json(card_body))
    except (ValueError, InvalidSignature):
        return {
            "valid": False,
            "agent_id": card.get("id"),
            "issuer": issuer,
            "registry_public_key": card_pub,
            "reason": "Ed25519 signature invalid — card contents were modified after signing.",
        }

    return {
        "valid": True,
        "agent_id": card.get("id"),
        "issuer": issuer,
        "registry_public_key": card_pub,
        "agent_public_key": (card.get("authentication") or {}).get("agent_public_key"),
        "reason": "Registry Ed25519 attestation verified; card contents are authentic and untampered.",
    }
