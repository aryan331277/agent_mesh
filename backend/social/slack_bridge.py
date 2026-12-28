"""Optional Slack webhook mirror for a private test workspace.

When SLACK_WEBHOOK_URL is unset, mirroring is a silent no-op so local runs
and judge evaluations never make external network calls.
"""

from __future__ import annotations

import logging
import os

import httpx

logger = logging.getLogger(__name__)


def mirror_message(
    channel: str,
    thread_id: str | None,
    sender_id: str,
    content: str,
    timeout_seconds: float = 3.0,
) -> bool:
    """Post a message to the configured Slack webhook; return True if delivered."""
    webhook_url = os.getenv("SLACK_WEBHOOK_URL", "").strip()
    if not webhook_url:
        return False

    prefix = f"[{channel}]" + (f" (thread `{thread_id[:8]}`)" if thread_id else "")
    payload = {"text": f"{prefix} *{sender_id}*: {content}"}

    try:
        response = httpx.post(webhook_url, json=payload, timeout=timeout_seconds)
        return 200 <= response.status_code < 300
    except httpx.HTTPError as exc:
        logger.warning("Slack webhook mirror failed: %s", exc)
        return False
