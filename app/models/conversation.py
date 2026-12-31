"""
V2 ORM models:
  - Conversation   : WhatsApp multi-turn state machine (one per lead)
  - Appointment    : Google Calendar booking record
  - ReactivationEvent : scheduled follow-up/reactivation log
"""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.lead import Base
from app.models.enums import (
    AppointmentStatus,
    ConversationState,
    ReactivationReason,
)


class Conversation(Base):
    """
    One row per lead — tracks the WhatsApp multi-turn conversation state.

    The state machine drives which question the AI asks next:
      GREETING → COLLECTING_BUDGET → COLLECTING_AREA →
      COLLECTING_UNIT_TYPE → MATCHING → BOOKING → CONFIRMED / HANDOFF

    All collected data is mirrored onto the Lead row after each turn
    (the Lead row remains the source of truth for classification).
    """

    __tablename__ = "conversations"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,        # one conversation per lead
        index=True,
    )

    # ── State machine ─────────────────────────────────────────────────────────
    state: Mapped[ConversationState] = mapped_column(
        String(50),
        nullable=False,
        default=ConversationState.GREETING,
        comment="Current step in the conversation flow",
    )
    turn_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0,
        comment="Number of buyer messages processed in this conversation",
    )

    # ── Collected data (accumulated across turns) ─────────────────────────────
    # These mirror the lead.extracted_* fields but are written per-turn
    # so the conversation service can track what's still missing.
    collected_budget_min: Mapped[int | None] = mapped_column("collected_budget_min", nullable=True)
    collected_budget_max: Mapped[int | None] = mapped_column("collected_budget_max", nullable=True)
    collected_area: Mapped[str | None] = mapped_column(String(255), nullable=True)
    collected_unit_type: Mapped[str | None] = mapped_column(String(100), nullable=True)

    # ── Matched properties ────────────────────────────────────────────────────
    matched_property_ids: Mapped[list | None] = mapped_column(
        JSONB,
        nullable=True,
        comment="List of property UUIDs returned by the matching engine",
    )
    selected_property_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("properties.id", ondelete="SET NULL"),
        nullable=True,
        comment="Property the buyer expressed interest in booking",
    )

    # ── Meta ──────────────────────────────────────────────────────────────────
    last_bot_message: Mapped[str | None] = mapped_column(
        Text, nullable=True, comment="Last message sent by the AI — for context"
    )
    handoff_reason: Mapped[str | None] = mapped_column(
        String(255), nullable=True,
        comment="Why the conversation was escalated to a human",
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=func.now(), onupdate=func.now(),
    )

    def __repr__(self) -> str:
        return f"<Conversation lead={self.lead_id} state={self.state} turns={self.turn_count}>"

    def missing_fields(self) -> list[str]:
        """Return list of required fields not yet collected."""
        missing = []
        if not self.collected_budget_max and not self.collected_budget_min:
            missing.append("budget")
        if not self.collected_area:
            missing.append("area")
        if not self.collected_unit_type:
            missing.append("unit_type")
        return missing

    def is_requirements_complete(self) -> bool:
        """True when enough data exists to run property matching."""
        return bool(
            (self.collected_budget_min or self.collected_budget_max)
            and self.collected_area
        )


class Appointment(Base):
    """
    Google Calendar appointment booked for a lead.
    One lead can have multiple appointments (e.g. rescheduled).
    """

    __tablename__ = "appointments"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    property_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("properties.id", ondelete="SET NULL"),
        nullable=True,
        comment="Property this appointment is for (if known)",
    )

    # ── Calendar details ──────────────────────────────────────────────────────
    google_event_id: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        unique=True,
        comment="Google Calendar event ID for updates/cancellation",
    )
    google_meet_link: Mapped[str | None] = mapped_column(
        String(500), nullable=True, comment="Google Meet link if virtual"
    )
    start_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    end_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    location: Mapped[str | None] = mapped_column(
        String(500), nullable=True,
        comment="Physical address or 'Google Meet'",
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    # ── Status ────────────────────────────────────────────────────────────────
    status: Mapped[AppointmentStatus] = mapped_column(
        String(20), nullable=False, default=AppointmentStatus.PENDING
    )
    confirmation_sent: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    reminder_sent: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False,
        server_default=func.now(), onupdate=func.now(),
    )

    def __repr__(self) -> str:
        return (
            f"<Appointment id={self.id} lead={self.lead_id} "
            f"start={self.start_time} status={self.status}>"
        )


class ReactivationEvent(Base):
    """
    Log of every follow-up / reactivation attempt for a lead.
    Triggered by n8n scheduled tasks or manually.
    """

    __tablename__ = "reactivation_events"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    reason: Mapped[ReactivationReason] = mapped_column(
        String(50), nullable=False
    )
    message_sent: Mapped[str | None] = mapped_column(
        Text, nullable=True, comment="The reactivation message that was sent"
    )
    score_before: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    score_after: Mapped[int | None] = mapped_column(
        Integer, nullable=True, comment="Score after buyer responded (if they did)"
    )
    buyer_responded: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    def __repr__(self) -> str:
        return (
            f"<ReactivationEvent lead={self.lead_id} "
            f"reason={self.reason} responded={self.buyer_responded}>"
        )
