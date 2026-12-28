"""Shared request authentication guard enforcing identity proof, freshness, and nonce checks."""

from __future__ import annotations

import json
from typing import Mapping, Optional

from sqlmodel import Session, select

from backend.auth.verifier import IdentityVerifier, is_timestamp_fresh
from backend.core import audit
from backend.models import Agent, AgentStatus, UsedNonce
from backend.social import event_bus


class AuthGuardError(Exception):
    """Raised when an agent request fails authentication, replay, or identity checks."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def _parse_json_dict(raw_body: bytes) -> dict:
    if not raw_body:
        return {}
    try:
        parsed = json.loads(raw_body.decode("utf-8"))
        return parsed if isinstance(parsed, dict) else {}
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {}


def _flag_identity_attack(
    session: Session,
    action: str,
    actor_id: str,
    target_id: Optional[str],
    reason: str,
    metadata: Optional[dict] = None,
) -> None:
    audit.record_audit(
        session=session,
        actor_id=actor_id,
        action=action,
        target_id=target_id,
        reason=reason,
        metadata=metadata,
    )
    event_bus.publish(
        session=session,
        channel="#security-alerts",
        sender_id="auth_guard",
        content=f"{action}: {reason}",
    )


def _header(headers: Mapping[str, str], name: str) -> str:
    lower = name.lower()
    for key, value in headers.items():
        if key.lower() == lower:
            return value.strip()
    return ""


def authenticate_agent_request(
    session: Session,
    verifier: IdentityVerifier,
    headers: Mapping[str, str],
    raw_body: bytes,
    path: str,
) -> Agent:
    """Authenticate an agent request using IdentityVerifier + timestamp + persisted nonce."""
    agent_id = _header(headers, "X-Agent-Id")
    timestamp = _header(headers, "X-Timestamp")
    nonce = _header(headers, "X-Nonce")
    proof = _header(headers, "X-Auth-Proof")

    if not (agent_id and timestamp and nonce and proof):
        _flag_identity_attack(
            session=session,
            action="AUTH_FAILED",
            actor_id=agent_id or "UNKNOWN",
            target_id=agent_id or None,
            reason="Missing required auth headers (X-Agent-Id, X-Timestamp, X-Nonce, X-Auth-Proof).",
            metadata={"path": path, "code": "MISSING_AUTH_HEADERS"},
        )
        raise AuthGuardError(401, "MISSING_AUTH_HEADERS", "Missing required authentication headers.")

    agent = session.get(Agent, agent_id)
    if agent is None:
        _flag_identity_attack(
            session=session,
            action="AUTH_FAILED",
            actor_id=agent_id,
            target_id=agent_id,
            reason=f"Unknown agent ID '{agent_id}' presented on {path}.",
            metadata={"path": path, "code": "AGENT_NOT_FOUND"},
        )
        raise AuthGuardError(404, "AGENT_NOT_FOUND", f"Agent '{agent_id}' not found.")

    if agent.status != AgentStatus.ACTIVE:
        code = "AGENT_HALTED" if agent.status == AgentStatus.HALTED else "AGENT_QUARANTINED"
        audit.record_audit(
            session=session,
            actor_id=agent.id,
            action="ACCESS_BLOCKED",
            target_id=path,
            reason=f"Blocked {agent.id} on {path} because status is {agent.status.value}.",
            metadata={"code": code},
        )
        raise AuthGuardError(403, code, f"Agent '{agent.id}' is {agent.status.value}.")

    if not is_timestamp_fresh(timestamp):
        _flag_identity_attack(
            session=session,
            action="REPLAY_DETECTED",
            actor_id=agent.id,
            target_id=agent.id,
            reason=f"Rejected stale or invalid timestamp '{timestamp}' claiming '{agent.id}' on {path}.",
            metadata={"path": path, "timestamp": timestamp, "nonce": nonce},
        )
        raise AuthGuardError(401, "REPLAY_DETECTED", "Request timestamp expired or invalid.")

    existing_nonce = session.exec(
        select(UsedNonce).where(UsedNonce.agent_id == agent.id, UsedNonce.nonce == nonce)
    ).first()
    if existing_nonce is not None:
        _flag_identity_attack(
            session=session,
            action="REPLAY_DETECTED",
            actor_id=agent.id,
            target_id=agent.id,
            reason=f"Blocked replayed nonce '{nonce}' for agent '{agent.id}' on {path}.",
            metadata={"path": path, "nonce": nonce},
        )
        raise AuthGuardError(401, "REPLAY_DETECTED", "Nonce has already been used.")

    if not verifier.verify(agent, raw_body, timestamp, nonce, proof):
        _flag_identity_attack(
            session=session,
            action="AUTH_FAILED",
            actor_id=agent.id,
            target_id=agent.id,
            reason=f"IMPERSONATION_DETECTED: invalid proof claiming identity '{agent.id}' on {path}.",
            metadata={"path": path, "code": "IMPERSONATION_DETECTED"},
        )
        raise AuthGuardError(
            401, "IMPERSONATION_DETECTED", f"Identity proof failed for agent '{agent.id}'."
        )

    # Persist nonce only after verification succeeds so forged requests cannot burn nonces.
    session.add(UsedNonce(agent_id=agent.id, nonce=nonce))
    session.commit()

    # Prevent a valid signer from spoofing another agent's ID in request JSON fields.
    body_data = _parse_json_dict(raw_body)
    for id_field in ("requester_id", "worker_id", "verifier_id", "reviewer_id"):
        if path == "/contracts" and id_field in ("worker_id", "verifier_id"):
            continue
        claimed = body_data.get(id_field)
        if claimed is not None and claimed != agent.id:
            agent.status = AgentStatus.QUARANTINED
            session.add(agent)
            session.commit()
            _flag_identity_attack(
                session=session,
                action="IDENTITY_MISMATCH",
                actor_id=agent.id,
                target_id=str(claimed),
                reason=(
                    f"Authenticated agent '{agent.id}' attempted to spoof "
                    f"{id_field}='{claimed}' on {path}; quarantined '{agent.id}'."
                ),
                metadata={"path": path, "field": id_field, "claimed": claimed},
            )
            raise AuthGuardError(
                403,
                "IDENTITY_MISMATCH",
                f"Field '{id_field}' does not match authenticated agent '{agent.id}'.",
            )

    return agent
