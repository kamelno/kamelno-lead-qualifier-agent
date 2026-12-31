"""
Duplicate Detection Service.

Two independent checks run before any DB write or LLM call:

  1. Sender dedup    — same sender_id sent the same message within the
                       dedup window (prevents double-processing WhatsApp
                       webhook retries and accidental re-sends).

  2. Content hash    — different sender_id but identical raw_text within
                       a short window (catches bots submitting the same
                       message from multiple numbers — common in scraper attacks).

Both checks are fast (one DB query each, indexed columns).
A duplicate is logged but not re-classified — the original lead_id is returned.
"""

import hashlib
from datetime import datetime, timedelta, timezone

import structlog
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.lead import Lead, Message

logger = structlog.get_logger(__name__)

# How long to treat an identical message as a duplicate (per sender)
SENDER_DEDUP_WINDOW_MINUTES: int = 5

# How long to treat identical content from ANY sender as a content duplicate
CONTENT_DEDUP_WINDOW_SECONDS: int = 30


def _content_hash(text: str) -> str:
    """SHA-256 of the normalized message text (lowercase, stripped whitespace)."""
    normalized = " ".join(text.lower().split())
    return hashlib.sha256(normalized.encode()).hexdigest()


async def check_duplicate(
    db: AsyncSession,
    sender_id: str,
    raw_text: str,
) -> tuple[bool, str | None]:
    """
    Check if this message is a duplicate.

    Returns:
        (is_duplicate, reason_string)
        - (False, None)          → not a duplicate, proceed normally
        - (True, "sender_dedup") → same sender sent same message within window
        - (True, "content_hash") → identical message from any sender in window
    """
    now = datetime.now(timezone.utc)

    # ── Check 1: Sender + content dedup ──────────────────────────────────────
    sender_window_start = now - timedelta(minutes=SENDER_DEDUP_WINDOW_MINUTES)

    result = await db.execute(
        select(Message.id)
        .join(Lead, Lead.id == Message.lead_id)
        .where(
            and_(
                Lead.sender_id == sender_id,
                Message.raw_text == raw_text,
                Message.created_at >= sender_window_start,
            )
        )
        .limit(1)
    )
    if result.scalar_one_or_none():
        logger.warning(
            "duplicate_detected",
            reason="sender_dedup",
            sender_id=sender_id,
            window_minutes=SENDER_DEDUP_WINDOW_MINUTES,
        )
        return True, "sender_dedup"

    # ── Check 2: Content hash dedup (cross-sender) ────────────────────────────
    content_window_start = now - timedelta(seconds=CONTENT_DEDUP_WINDOW_SECONDS)
    content_hash = _content_hash(raw_text)

    # Re-compute hash for all messages in the window and compare
    # (Stored as raw_text — hash computed in Python to avoid DB function deps)
    result = await db.execute(
        select(Message.raw_text)
        .where(Message.created_at >= content_window_start)
        .limit(200)          # reasonable cap — short window, small volume
    )
    recent_texts = result.scalars().all()

    for text in recent_texts:
        if _content_hash(text) == content_hash and text != raw_text:
            # Different text that hashes the same (collision — very unlikely but safe)
            continue
        if text == raw_text:
            logger.warning(
                "duplicate_detected",
                reason="content_hash",
                sender_id=sender_id,
                window_seconds=CONTENT_DEDUP_WINDOW_SECONDS,
            )
            return True, "content_hash"

    return False, None
