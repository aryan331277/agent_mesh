"""Pluggable agent identity verification interface.

Phase 2 (active default): ``Ed25519Verifier`` — asymmetric Ed25519 public/private
key signatures. Only public keys are stored in ``Agent.public_credential``; the
server never holds agent signing secrets.

Phase 1 (retained for comparison): ``HMACTokenVerifier`` — symmetric HMAC-SHA256.
"""

from __future__ import annotations

import hashlib
import hmac
import time
from typing import Protocol

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
)

from backend.models import Agent

ED25519_PREFIX = "ed25519:"
HMAC_PREFIX = "hmac-sha256:"
MAX_CLOCK_SKEW_SECONDS = 60


class IdentityVerifier(Protocol):
    """Protocol implemented by all agent authentication schemes."""

    scheme: str

    def verify(
        self, agent: Agent, payload: bytes, timestamp: str, nonce: str, proof: str
    ) -> bool: ...


def canonical_signing_message(payload: bytes, timestamp: str, nonce: str) -> bytes:
    """Build the canonical byte sequence signed by agents and verified by the server."""
    return payload + b"." + timestamp.encode("utf-8") + b"." + nonce.encode("utf-8")


def is_timestamp_fresh(
    timestamp: str, max_skew_seconds: int = MAX_CLOCK_SKEW_SECONDS, now: float | None = None
) -> bool:
    """Return True if timestamp parses as epoch seconds within allowed clock skew."""
    try:
        ts = float(timestamp)
    except (TypeError, ValueError):
        return False
    current = time.time() if now is None else now
    return abs(current - ts) <= max_skew_seconds


# ---------------------------------------------------------------------------
# Phase 2: Asymmetric Ed25519 Verification (Active Default)
# ---------------------------------------------------------------------------


def generate_ed25519_keypair() -> tuple[str, str]:
    """Generate an Ed25519 keypair, returning (private_key_hex, public_credential)."""
    private_key = Ed25519PrivateKey.generate()
    private_bytes = private_key.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    public_bytes = private_key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return private_bytes.hex(), f"{ED25519_PREFIX}{public_bytes.hex()}"


def normalize_ed25519_public_key(public_key: str) -> str:
    """Validate and normalize a caller-supplied raw Ed25519 public key into ed25519:<hex>."""
    raw_hex = public_key.strip()
    if raw_hex.startswith(ED25519_PREFIX):
        raw_hex = raw_hex[len(ED25519_PREFIX) :]
    try:
        key_bytes = bytes.fromhex(raw_hex)
    except ValueError as exc:
        raise ValueError("Ed25519 public key must be valid hex.") from exc
    if len(key_bytes) != 32:
        raise ValueError("Ed25519 public key must be exactly 32 bytes (64 hex chars).")
    # Validate bytes construct a valid curve point.
    Ed25519PublicKey.from_public_bytes(key_bytes)
    return f"{ED25519_PREFIX}{key_bytes.hex()}"


def extract_ed25519_public_key(credential: str) -> Ed25519PublicKey | None:
    """Parse an ``ed25519:<hex>`` credential into an Ed25519PublicKey."""
    if not credential.startswith(ED25519_PREFIX):
        return None
    hex_key = credential[len(ED25519_PREFIX) :]
    try:
        key_bytes = bytes.fromhex(hex_key)
        if len(key_bytes) != 32:
            return None
        return Ed25519PublicKey.from_public_bytes(key_bytes)
    except ValueError:
        return None


def sign_ed25519(private_key_hex: str, payload: bytes, timestamp: str, nonce: str) -> str:
    """Sign payload.timestamp.nonce using an agent's Ed25519 private key (returns hex)."""
    key_bytes = bytes.fromhex(private_key_hex.strip())
    private_key = Ed25519PrivateKey.from_private_bytes(key_bytes)
    message = canonical_signing_message(payload, timestamp, nonce)
    return private_key.sign(message).hex()


class Ed25519Verifier:
    """Phase 2 asymmetric proof verifier using Ed25519 public keys stored per agent."""

    scheme = "ed25519"

    def verify(
        self, agent: Agent, payload: bytes, timestamp: str, nonce: str, proof: str
    ) -> bool:
        public_key = extract_ed25519_public_key(agent.public_credential)
        if public_key is None or not proof:
            return False
        try:
            signature = bytes.fromhex(proof)
            public_key.verify(signature, canonical_signing_message(payload, timestamp, nonce))
            return True
        except (ValueError, InvalidSignature):
            return False


# ---------------------------------------------------------------------------
# Phase 1: Symmetric HMAC-SHA256 Verification (Retained as Pluggable Drop-in)
# ---------------------------------------------------------------------------


def encode_hmac_credential(secret: str) -> str:
    """Format a Phase 1 per-agent symmetric secret for storage."""
    return f"{HMAC_PREFIX}{secret}"


def extract_hmac_secret(credential: str) -> str | None:
    """Extract the Phase 1 HMAC secret, returning None if format doesn't match."""
    if not credential.startswith(HMAC_PREFIX):
        return None
    secret = credential[len(HMAC_PREFIX) :]
    return secret or None


def sign_hmac(secret: str, payload: bytes, timestamp: str, nonce: str) -> str:
    """Compute canonical HMAC-SHA256 hex digest over payload, timestamp, and nonce."""
    message = canonical_signing_message(payload, timestamp, nonce)
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


class HMACTokenVerifier:
    """Phase 1 symmetric proof verifier using HMAC-SHA256(secret, payload.ts.nonce)."""

    scheme = "hmac-sha256"

    def verify(
        self, agent: Agent, payload: bytes, timestamp: str, nonce: str, proof: str
    ) -> bool:
        secret = extract_hmac_secret(agent.public_credential)
        if not secret or not proof:
            return False
        expected = sign_hmac(secret, payload, timestamp, nonce)
        return hmac.compare_digest(expected, proof)
