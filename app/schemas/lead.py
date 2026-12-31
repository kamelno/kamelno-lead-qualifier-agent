"""
Pydantic v2 schemas for API request/response validation.

Separate from SQLAlchemy models — schemas represent the API contract,
models represent the database structure. They share enums but nothing else.
"""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.models.enums import (
    LeadCategory,
    LeadIntent,
    LeadSource,
    LeadStatus,
    MessageDirection,
    UrgencyLevel,
)


# ── Inbound (request) ────────────────────────────────────────────────────────

class LeadIngestRequest(BaseModel):
    """
    Payload sent by n8n after normalizing a message from any channel.
    This is the main entry point for all lead data.
    """

    sender_id: str = Field(
        min_length=1,
        max_length=255,
        description="Phone number, email, or form submission fingerprint",
        examples=["201012345678", "ahmed@example.com"],
    )
    source: LeadSource = Field(
        description="Channel the message arrived through",
    )
    raw_text: str = Field(
        min_length=1,
        max_length=5000,
        description="Original message text — preserved as-is for audit",
        examples=["عندي 3 مليون وعايز شقة في التجمع، تسليم فوري"],
    )

    @field_validator("raw_text")
    @classmethod
    def strip_raw_text(cls, v: str) -> str:
        return v.strip()
    timestamp: datetime = Field(
        description="When the message was sent (from the channel)",
    )
    metadata: dict[str, str] = Field(
        default_factory=dict,
        description="Optional channel-specific metadata (message ID, sender name, etc.)",
    )

    @field_validator("sender_id")
    @classmethod
    def strip_sender_id(cls, v: str) -> str:
        """Normalize phone numbers: strip spaces and leading +."""
        return v.strip().lstrip("+")


# ── Extracted requirements sub-schema ────────────────────────────────────────

class ExtractedRequirements(BaseModel):
    """LLM-extracted buyer requirements. All fields nullable — partial extraction is valid."""

    budget_min: int | None = Field(
        default=None,
        ge=0,
        description="Minimum budget in EGP",
    )
    budget_max: int | None = Field(
        default=None,
        ge=0,
        description="Maximum budget in EGP",
    )
    area: str | None = Field(
        default=None,
        max_length=255,
        description="Preferred area or neighborhood",
        examples=["التجمع الخامس", "New Cairo", "الشيخ زايد"],
    )
    unit_type: str | None = Field(
        default=None,
        max_length=100,
        description="Type of unit requested",
        examples=["apartment", "villa", "duplex", "شقة", "فيلا"],
    )
    urgency: UrgencyLevel = Field(default=UrgencyLevel.NONE)


# ── Outbound (response) ──────────────────────────────────────────────────────

class LeadIngestResponse(BaseModel):
    """Response returned to n8n after classification. n8n uses this to route the message."""

    lead_id: uuid.UUID
    category: LeadCategory
    score: int = Field(ge=0, le=100)
    intent: LeadIntent | None
    extracted: ExtractedRequirements
    reasoning: str | None = Field(
        description="LLM one-sentence explanation of the classification",
    )
    reply_text: str | None = Field(
        description="Auto-generated reply text to send back to the buyer. Null for JUNK.",
    )
    handoff_recommended: bool = Field(
        description="True if n8n should send a Slack notification",
    )
    is_new_lead: bool = Field(
        description="True if this is the first message from this sender",
    )
    score_changed: bool = Field(
        description="True if the score changed from the previous classification",
    )
    previous_score: int | None = Field(
        default=None,
        description="Previous score, if this is a returning lead",
    )
    injection_flagged: bool = Field(
        default=False,
        description="True if a prompt injection attempt was detected",
    )
    fallback_used: bool = Field(
        default=False,
        description="True if LLM failed and cold/0 fallback was used",
    )


class LeadDetail(BaseModel):
    """Full lead detail including scoring history — for GET /leads/{id}."""

    id: uuid.UUID
    sender_id: str
    source: LeadSource
    category: LeadCategory
    score: int
    status: LeadStatus
    intent: LeadIntent | None
    extracted: ExtractedRequirements
    handoff_sent: bool
    injection_attempted: bool
    created_at: datetime
    updated_at: datetime
    scoring_events_count: int

    model_config = {"from_attributes": True}


class LeadListItem(BaseModel):
    """Compact lead summary for GET /leads/ list view."""

    id: uuid.UUID
    sender_id: str
    source: LeadSource
    category: LeadCategory
    score: int
    status: LeadStatus
    handoff_sent: bool
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class LeadListResponse(BaseModel):
    """Paginated list response."""

    items: list[LeadListItem]
    total: int
    page: int
    page_size: int


class MessageDetail(BaseModel):
    """Single message in conversation history."""

    id: uuid.UUID
    direction: MessageDirection
    raw_text: str
    channel: LeadSource
    created_at: datetime

    model_config = {"from_attributes": True}


class ConversationHistoryResponse(BaseModel):
    """Full conversation history for a lead — GET /leads/{id}/messages."""

    lead_id: uuid.UUID
    messages: list[MessageDetail]
    total: int
