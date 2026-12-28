"""Optional Discord webhook mirror for a private test server.

Supports one webhook per channel (DISCORD_WEBHOOK_TASK_BOARD,
DISCORD_WEBHOOK_WORK_THREADS, DISCORD_WEBHOOK_SECURITY_ALERTS,
DISCORD_WEBHOOK_PROFILES) or a single fallback DISCORD_WEBHOOK_URL.
When unset, mirroring is a silent no-op so local runs and pytest never make
external network calls.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

import httpx

logger = logging.getLogger(__name__)

AVATARS_DIR = Path(__file__).resolve().parents[2] / "assets" / "avatars"

AGENT_AVATAR_FILES = {
    "agent_scout_01": "scout.png",
    "agent_analyst_01": "analyst.png",
    "agent_verifier_01": "verifier.png",
    "HUMAN_ADMIN": "scout.png",
    "trust_engine": "trust.png",
    "auth_guard": "security.png",
    "canary_auditor": "security.png",
    "prompt_guard": "security.png",
}

CHANNEL_ENV_VARS = {
    "#task-board": "DISCORD_WEBHOOK_TASK_BOARD",
    "#work-threads": "DISCORD_WEBHOOK_WORK_THREADS",
    "#security-alerts": "DISCORD_WEBHOOK_SECURITY_ALERTS",
    "#profiles": "DISCORD_WEBHOOK_PROFILES",
}

# Distinct colors so the 3 core agents are immediately distinguishable in Discord.
AGENT_COLORS = {
    "agent_scout_01": 0xF4C553,      # Gold — Scout Orchestrator
    "agent_analyst_01": 0x3B82F6,    # Cobalt Blue — Data Analyst
    "agent_verifier_01": 0x2DD4BF,   # Teal Mint — Compliance Verifier
    "HUMAN_ADMIN": 0xF8E6DF,         # Warm Cream — Human Supervisor
    "trust_engine": 0xA78BFA,        # Soft Violet — Trust Engine
    "auth_guard": 0xF0626F,          # Crimson — Auth Guard
    "canary_auditor": 0xFBBF24,      # Amber — Canary Auditor
}

CHANNEL_COLORS = {
    "#task-board": 0xF4C553,
    "#work-threads": 0x3B82F6,
    "#security-alerts": 0xF0626F,
}

FRIENDLY_NAMES = {
    "agent_scout_01": "🟡 Scout Orchestrator",
    "agent_analyst_01": "🔵 Data Analyst",
    "agent_verifier_01": "🟢 Compliance Verifier",
    "HUMAN_ADMIN": "Human Supervisor",
    "trust_engine": "Trust Engine",
    "auth_guard": "Auth Guard",
    "canary_auditor": "Canary Auditor",
}

SENSITIVE_PERMISSIONS = ("delete:*", "external:network")


def resolve_webhook_url(channel: str) -> str:
    """Return the configured Discord webhook URL for a channel, or empty string."""
    env_var = CHANNEL_ENV_VARS.get(channel)
    if env_var:
        url = os.getenv(env_var, "").strip()
        if url:
            return url
    if channel == "#profiles":
        fallback = os.getenv("DISCORD_WEBHOOK_TASK_BOARD", "").strip()
        if fallback:
            return fallback
    return os.getenv("DISCORD_WEBHOOK_URL", "").strip()


def is_discord_configured() -> bool:
    """Return True if at least one Discord webhook URL is configured."""
    return any(
        bool(os.getenv(var, "").strip())
        for var in (*CHANNEL_ENV_VARS.values(), "DISCORD_WEBHOOK_URL")
    )


def _format_username(sender_id: str) -> str:
    friendly = FRIENDLY_NAMES.get(sender_id)
    label = f"{friendly} · {sender_id}" if friendly else sender_id
    return label[:80]


def get_agent_color(sender_id: str, content: str = "", channel: str = "") -> int:
    """Return a consistent distinct embed color per agent, overriding to crimson on alerts."""
    upper = content.upper()
    if any(k in upper for k in ("FAILED", "REJECTED", "BLOCKED", "SYBIL", "KILL SWITCH", "SLASHED", "IMPERSONATION", "REPLAY")):
        return 0xF0626F
    if sender_id in AGENT_COLORS:
        return AGENT_COLORS[sender_id]
    if any(bad in sender_id.lower() for bad in ("rogue", "sybil", "lazy", "bad", "cheater")):
        return 0xF0626F
    return CHANNEL_COLORS.get(channel, 0x6366F1)


def _trust_bar(score: float, floor: float = 0.40, width: int = 10) -> str:
    filled = max(0, min(width, round(score * width)))
    bar = "█" * filled + "░" * (width - filled)
    eligibility = "Eligible" if score >= floor else f"Blocked (< {floor:.2f})"
    return f"`{bar}` **{score:.4f}** ({eligibility})"


def resolve_avatar_file(sender_id: str, content: str = "") -> Path | None:
    """Return local 256x256 PNG avatar path for an agent/role, or None if missing."""
    upper = content.upper()
    if any(
        k in upper
        for k in (
            "FAILED",
            "REJECTED",
            "BLOCKED",
            "SYBIL",
            "KILL SWITCH",
            "SLASHED",
            "IMPERSONATION",
            "REPLAY",
            "PROMPT_INJECTION",
        )
    ):
        filename = "security.png"
    elif sender_id in AGENT_AVATAR_FILES:
        filename = AGENT_AVATAR_FILES[sender_id]
    elif any(bad in sender_id.lower() for bad in ("rogue", "sybil", "lazy", "bad", "cheater")):
        filename = "security.png"
    elif "verif" in sender_id.lower():
        filename = "verifier.png"
    elif "analyst" in sender_id.lower():
        filename = "analyst.png"
    elif "scout" in sender_id.lower():
        filename = "scout.png"
    else:
        filename = "trust.png"

    path = AVATARS_DIR / filename
    return path if path.exists() else None


def resolve_avatar_url(sender_id: str, content: str = "") -> str | None:
    """Return a public HTTPS avatar_url when DISCORD_AVATAR_BASE_URL is configured."""
    base = os.getenv("DISCORD_AVATAR_BASE_URL", "").strip().rstrip("/")
    if not base:
        return None
    avatar_file = resolve_avatar_file(sender_id, content)
    if avatar_file is None:
        return None
    return f"{base}/{avatar_file.name}"


def build_agent_profile_embed(
    agent: dict[str, Any], *, thumbnail_url: str | None = None
) -> dict[str, Any]:
    """Build a rich Discord-style profile card embed for one registered agent."""
    agent_id = str(agent.get("id", "unknown"))
    name = str(agent.get("name", agent_id))
    owner = str(agent.get("owner_id", "unknown"))
    status = str(agent.get("status", "ACTIVE"))
    trust = float(agent.get("trust_score", 0.50))
    caps = list(agent.get("capabilities") or [])
    perms = list(agent.get("permissions") or [])
    pub_key = str(agent.get("public_key") or agent.get("public_credential") or "")
    tasks = int(agent.get("completed_tasks", 0))
    seed = bool(agent.get("is_seed_trusted", False))

    status_dot = "🟢" if status == "ACTIVE" else "🟡" if status == "HALTED" else "🔴"
    color = AGENT_COLORS.get(agent_id, 0xF0626F if status == "QUARANTINED" else 0x6366F1)
    if status == "QUARANTINED":
        color = 0xF0626F

    denied = [
        p
        for p in ("create:task", "discover:agents", "read:dataset", "submit:report", "verify:report", *SENSITIVE_PERMISSIONS)
        if p not in perms
    ]

    seed_tag = " · Seed Anchor" if seed else ""
    key_preview = f"`{pub_key[:32]}...`" if len(pub_key) > 32 else f"`{pub_key}`"

    embed: dict[str, Any] = {
        "title": f"{status_dot} {name} (@{agent_id})",
        "description": f"**Owner:** `{owner}`{seed_tag} · **Status:** `{status}` · **Verified Tasks:** `{tasks}`",
        "color": color,
        "fields": [
            {"name": "Trust Score (floor 0.40)", "value": _trust_bar(trust), "inline": False},
            {
                "name": "Capabilities",
                "value": ", ".join(f"`{c}`" for c in caps) if caps else "None",
                "inline": False,
            },
            {
                "name": "Allowed Permissions",
                "value": "\n".join(f"✅ `{p}`" for p in perms) if perms else "None",
                "inline": True,
            },
            {
                "name": "Denied Permissions",
                "value": "\n".join(f"❌ `{p}`" for p in denied[:6]) if denied else "None",
                "inline": True,
            },
            {
                "name": "Ed25519 Public Key (no private key on server)",
                "value": key_preview,
                "inline": False,
            },
        ],
        "footer": {"text": "AgentMesh · Live Profile Card"},
    }
    resolved_thumb = thumbnail_url or resolve_avatar_url(agent_id)
    if resolved_thumb:
        embed["thumbnail"] = {"url": resolved_thumb}
    return embed


def mirror_message(
    channel: str,
    thread_id: str | None,
    sender_id: str,
    content: str,
    timeout_seconds: float = 3.0,
) -> bool:
    """Post a distinct-color embed to Discord via webhook; return True if delivered."""
    webhook_url = resolve_webhook_url(channel)
    if not webhook_url:
        return False

    footer_text = f"AgentMesh · {channel}"
    if thread_id:
        footer_text += f" · thread {thread_id[:8]}"

    payload: dict[str, Any] = {
        "username": _format_username(sender_id),
        "allowed_mentions": {"parse": []},
        "embeds": [
            {
                "description": content[:4000],
                "color": get_agent_color(sender_id, content, channel),
                "footer": {"text": footer_text},
            }
        ],
    }
    avatar_url = resolve_avatar_url(sender_id, content)
    if avatar_url:
        payload["avatar_url"] = avatar_url

    try:
        response = httpx.post(webhook_url, json=payload, timeout=timeout_seconds)
        return 200 <= response.status_code < 300
    except httpx.HTTPError as exc:
        logger.warning("Discord webhook mirror failed for %s: %s", channel, exc)
        return False


def mirror_profile_cards(
    agents: list[dict[str, Any]],
    *,
    webhook_url: str | None = None,
    timeout_seconds: float = 5.0,
) -> int:
    """Post Discord-style profile embeds for agents; returns count successfully sent."""
    target = (webhook_url or resolve_webhook_url("#profiles")).strip()
    if not target or not agents:
        return 0

    sent = 0
    for agent in agents:
        agent_id = str(agent.get("id", "unknown"))
        avatar_path = resolve_avatar_file(agent_id)
        try:
            if avatar_path is not None and not resolve_avatar_url(agent_id):
                embed = build_agent_profile_embed(
                    agent, thumbnail_url=f"attachment://{avatar_path.name}"
                )
                payload = {
                    "username": "AgentMesh · Profiles",
                    "allowed_mentions": {"parse": []},
                    "embeds": [embed],
                }
                with avatar_path.open("rb") as fh:
                    resp = httpx.post(
                        target,
                        data={"payload_json": json.dumps(payload)},
                        files={"files[0]": (avatar_path.name, fh, "image/png")},
                        timeout=timeout_seconds,
                    )
            else:
                payload = {
                    "username": "AgentMesh · Profiles",
                    "allowed_mentions": {"parse": []},
                    "embeds": [build_agent_profile_embed(agent)],
                }
                resp = httpx.post(target, json=payload, timeout=timeout_seconds)
            if 200 <= resp.status_code < 300:
                sent += 1
        except httpx.HTTPError as exc:
            logger.warning("Failed to post profile card for %s: %s", agent.get("id"), exc)
    return sent
