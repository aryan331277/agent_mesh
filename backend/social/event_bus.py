"""Internal Slack-style channel event bus backed by SQLite."""

from __future__ import annotations

from typing import Optional

from sqlmodel import Session, select

from backend.models import ChannelMessage
from backend.social import discord_bridge, slack_bridge


def publish(
    session: Session,
    channel: str,
    sender_id: str,
    content: str,
    thread_id: Optional[str] = None,
) -> ChannelMessage:
    """Persist a channel message and optionally mirror it to a private Slack webhook."""
    msg = ChannelMessage(
        channel=channel,
        thread_id=thread_id,
        sender_id=sender_id,
        content=content,
    )
    session.add(msg)
    session.commit()
    session.refresh(msg)

    slack_bridge.mirror_message(
        channel=channel,
        thread_id=thread_id,
        sender_id=sender_id,
        content=content,
    )
    discord_bridge.mirror_message(
        channel=channel,
        thread_id=thread_id,
        sender_id=sender_id,
        content=content,
    )
    return msg


def list_messages(
    session: Session,
    channel: Optional[str] = None,
    thread_id: Optional[str] = None,
    limit: int = 200,
) -> list[ChannelMessage]:
    """Return channel messages ordered oldest-first for feed rendering."""
    stmt = select(ChannelMessage)
    if channel:
        stmt = stmt.where(ChannelMessage.channel == channel)
    if thread_id:
        stmt = stmt.where(ChannelMessage.thread_id == thread_id)
    stmt = stmt.order_by(ChannelMessage.id.asc()).limit(limit)
    return list(session.exec(stmt).all())
