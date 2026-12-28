"""Upload custom AgentMesh avatars directly to Discord webhooks and bot profile.

Uses base64 data URIs via Discord's REST API so avatars work permanently on
Discord's CDN even when the GitHub repository is private (zero external hosting).

Usage:
    python -m backend.social.set_discord_avatars
"""

from __future__ import annotations

import base64
import os
import sys
from pathlib import Path

import httpx
from dotenv import load_dotenv

from backend.social.discord_bridge import AVATARS_DIR

load_dotenv()

WEBHOOK_AVATARS = (
    ("DISCORD_WEBHOOK_TASK_BOARD", "scout.png", "AgentMesh · Task Board"),
    ("DISCORD_WEBHOOK_WORK_THREADS", "analyst.png", "AgentMesh · Work Threads"),
    ("DISCORD_WEBHOOK_SECURITY_ALERTS", "security.png", "AgentMesh · Security Alerts"),
    ("DISCORD_WEBHOOK_PROFILES", "verifier.png", "AgentMesh · Profiles"),
)


def _png_data_uri(path: Path) -> str:
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def update_webhook_avatar(webhook_url: str, image_path: Path, name: str | None = None) -> tuple[bool, int]:
    """PATCH a Discord webhook's permanent profile picture (and optional default name)."""
    payload: dict[str, str] = {"avatar": _png_data_uri(image_path)}
    if name:
        payload["name"] = name
    resp = httpx.patch(webhook_url, json=payload, timeout=15.0)
    return 200 <= resp.status_code < 300, resp.status_code


def update_bot_avatar(bot_token: str, image_path: Path) -> tuple[bool, int]:
    """PATCH the Discord bot user's permanent profile picture via /users/@me."""
    resp = httpx.patch(
        "https://discord.com/api/v10/users/@me",
        headers={"Authorization": f"Bot {bot_token}"},
        json={"avatar": _png_data_uri(image_path)},
        timeout=15.0,
    )
    return 200 <= resp.status_code < 300, resp.status_code


def main() -> int:
    ok_all = True
    updated_urls: set[str] = set()

    for env_var, filename, default_name in WEBHOOK_AVATARS:
        url = os.getenv(env_var, "").strip()
        if not url or url in updated_urls:
            continue
        img_path = AVATARS_DIR / filename
        if not img_path.exists():
            print(f"[SKIP] {env_var}: missing {filename}")
            ok_all = False
            continue
        ok, status = update_webhook_avatar(url, img_path, name=default_name)
        updated_urls.add(url)
        print(f"[{'OK' if ok else 'FAIL'}] {env_var} -> {filename} (HTTP {status})")
        if not ok:
            ok_all = False

    bot_token = os.getenv("DISCORD_BOT_TOKEN", "").strip()
    if bot_token:
        scout_path = AVATARS_DIR / "scout.png"
        ok, status = update_bot_avatar(bot_token, scout_path)
        print(f"[{'OK' if ok else 'FAIL'}] DISCORD_BOT_USER -> scout.png (HTTP {status})")
        if not ok:
            ok_all = False
    else:
        print("[SKIP] DISCORD_BOT_TOKEN not set")

    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
