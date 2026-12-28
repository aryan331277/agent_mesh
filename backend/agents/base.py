"""Base authenticated HTTP client shared by autonomous agents (Phase 2 Ed25519)."""

from __future__ import annotations

import json
import secrets
import time
from typing import Any, Optional

from backend.auth.verifier import sign_ed25519


class BaseAgent:
    """Signs outgoing mutating API calls with an Ed25519 private key + fresh nonce."""

    def __init__(self, agent_id: str, private_key: str, client: Any) -> None:
        self.agent_id = agent_id
        self.private_key = private_key
        self.client = client

    def build_auth_headers(
        self,
        body: bytes,
        *,
        timestamp: Optional[str] = None,
        nonce: Optional[str] = None,
        agent_id_override: Optional[str] = None,
        private_key_override: Optional[str] = None,
    ) -> dict[str, str]:
        """Construct X-Agent-Id, X-Timestamp, X-Nonce, and X-Auth-Proof headers."""
        ts = timestamp if timestamp is not None else str(int(time.time()))
        nc = nonce if nonce is not None else secrets.token_hex(16)
        signing_key = private_key_override if private_key_override is not None else self.private_key
        proof = sign_ed25519(signing_key, body, ts, nc)
        return {
            "Content-Type": "application/json",
            "X-Agent-Id": agent_id_override or self.agent_id,
            "X-Timestamp": ts,
            "X-Nonce": nc,
            "X-Auth-Proof": proof,
        }

    def post_signed(
        self,
        path: str,
        payload: dict[str, Any],
        *,
        timestamp: Optional[str] = None,
        nonce: Optional[str] = None,
        agent_id_override: Optional[str] = None,
        private_key_override: Optional[str] = None,
    ) -> Any:
        """POST canonical JSON bytes signed with Ed25519 authentication headers."""
        body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        headers = self.build_auth_headers(
            body,
            timestamp=timestamp,
            nonce=nonce,
            agent_id_override=agent_id_override,
            private_key_override=private_key_override,
        )
        return self.client.post(path, content=body, headers=headers)

    def get(self, path: str, params: Optional[dict[str, Any]] = None) -> Any:
        """Perform an unauthenticated read GET request."""
        return self.client.get(path, params=params)
