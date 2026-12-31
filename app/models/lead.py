"""
SQLAlchemy 2 async ORM models.

Three tables:
  leads          — one row per unique sender (upserted on each message)
  messages       — one row per inbound/outbound message (append-only)
  scoring_events — one row per classification run (append-only, full audit trail)
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.models.enums import (
    LeadCategory,
    LeadIntent,
    LeadSource,
    LeadStatus,
    MessageDirection,
    UrgencyLevel,
)


class Base(DeclarativeBase):
    pass


class Lead(Base):
    """
    One row per unique sender (identified by sender_id).
    Represents the *current* state of a lead — updated on each re-classification.
    Full history is in scoring_events.
    """

    __tablename__ = "leads"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    sender_id: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        index=True,
        unique=True,
        comment="Phone number / email / form submission fingerprint",
    )
    source: Mapped[LeadSource] = mapped_column(
        String(50),
        nullable=False,
        comment="Channel where the first message arrived",
    )

    # --- Current classification state (updated on each re-classification) ---
    category: Mapped[LeadCategory] = mapped_column(
        String(20),
        nullable=False,
        default=LeadCategory.COLD,
        index=True,
    )
    score: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        comment="0–100, latest score from scoring service",
    )
    status: Mapped[LeadStatus] = mapped_column(
        String(20),
        nullable=False,
        default=LeadStatus.NEW,
    )
    intent: Mapped[LeadIntent | None] = mapped_column(
        String(20),
        nullable=True,
    )

    # --- Extracted requirements (latest values) ---
    extracted_budget_min: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
        comment="EGP, null if not extracted",
    )
    extracted_budget_max: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
        comment="EGP, null if not extracted",
    )
    extracted_area: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )
    extracted_unit_type: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
        comment="e.g. apartment, villa, duplex",
    )
    extracted_urgency: Mapped[UrgencyLevel] = mapped_column(
        String(20),
        nullable=False,
        default=UrgencyLevel.NONE,
    )

    # --- Action flags ---
    handoff_sent: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        comment="True if Slack notification was sent for this lead",
    )
    injection_attempted: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        comment="True if a prompt injection attempt was detected",
    )

    # --- Timestamps ---
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        index=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    # --- Relationships ---
    messages: Mapped[list["Message"]] = relationship(
        back_populates="lead",
        order_by="Message.created_at",
        lazy="selectin",
    )
    scoring_events: Mapped[list["ScoringEvent"]] = relationship(
        back_populates="lead",
        order_by="ScoringEvent.created_at",
        lazy="selectin",
    )

    def __repr__(self) -> str:
        return f"<Lead id={self.id} sender={self.sender_id} category={self.category} score={self.score}>"


class Message(Base):
    """
    Append-only log of every message sent and received per lead.
    raw_text is never modified after insert.
    """

    __tablename__ = "messages"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    direction: Mapped[MessageDirection] = mapped_column(
        String(20),
        nullable=False,
    )
    raw_text: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        comment="Original message text — never modified",
    )
    channel: Mapped[LeadSource] = mapped_column(
        String(50),
        nullable=False,
        comment="Channel this specific message came through",
    )
    channel_message_id: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        comment="External message ID (e.g. WhatsApp message ID)",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        index=True,
    )

    # --- Relationships ---
    lead: Mapped["Lead"] = relationship(back_populates="messages")

    def __repr__(self) -> str:
        return f"<Message id={self.id} lead={self.lead_id} direction={self.direction}>"


class ScoringEvent(Base):
    """
    Append-only audit log of every classification run.
    One row per LLM call — stores full LLM output for debugging and evaluation.
    """

    __tablename__ = "scoring_events"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # --- Score delta ---
    score_before: Mapped[int] = mapped_column(Integer, nullable=False)
    score_after: Mapped[int] = mapped_column(Integer, nullable=False)
    category_before: Mapped[LeadCategory] = mapped_column(String(20), nullable=False)
    category_after: Mapped[LeadCategory] = mapped_column(String(20), nullable=False)

    # --- LLM audit ---
    llm_raw_response: Mapped[dict | None] = mapped_column(
        JSONB,
        nullable=True,
        comment="Full LLM JSON output stored for audit and evaluation",
    )
    reasoning: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        comment="LLM one-sentence explanation",
    )
    model_used: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
        comment="e.g. claude-sonnet-4-6",
    )
    latency_ms: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        comment="LLM API call duration in milliseconds",
    )
    history_messages_used: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        comment="Number of prior messages included in LLM context",
    )

    # --- Flags ---
    injection_flagged: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        comment="True if pre-LLM injection check triggered",
    )
    llm_error: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        comment="True if LLM call failed and fallback was used",
    )
    fallback_used: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        comment="True if scoring fell back to cold/0 due to LLM error",
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        index=True,
    )

    # --- Relationships ---
    lead: Mapped["Lead"] = relationship(back_populates="scoring_events")

    def __repr__(self) -> str:
        return (
            f"<ScoringEvent id={self.id} lead={self.lead_id} "
            f"{self.category_before}→{self.category_after} "
            f"score={self.score_before}→{self.score_after}>"
        )
