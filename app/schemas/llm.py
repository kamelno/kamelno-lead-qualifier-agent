"""
Pydantic schema for LLM classifier output.

The LLM is instructed to return JSON matching this schema exactly.
If it doesn't, parse_llm_response() raises ValueError and the
calling service falls back to cold/0 classification.
"""

from pydantic import BaseModel, Field

from app.models.enums import LeadCategory, LeadIntent, UrgencyLevel


class LLMExtracted(BaseModel):
    """Requirements extracted by the LLM from the message."""

    budget_min: int | None = Field(default=None, ge=0)
    budget_max: int | None = Field(default=None, ge=0)
    area: str | None = Field(default=None, max_length=255)
    unit_type: str | None = Field(default=None, max_length=100)
    urgency: UrgencyLevel = Field(default=UrgencyLevel.NONE)


class LLMClassifierOutput(BaseModel):
    """
    The exact JSON structure the LLM must return.
    Validated by Pydantic before any business logic runs.

    If validation fails (wrong types, missing fields, invalid enum values),
    the classifier service catches ValueError and uses the fallback path.
    """

    category: LeadCategory
    score: int = Field(ge=0, le=100)
    intent: LeadIntent
    extracted: LLMExtracted
    reasoning: str = Field(
        max_length=500,
        description="One-sentence explanation of the classification decision",
    )
    needs_clarification: bool = Field(
        description="True if the AI needs more info to classify accurately",
    )
    handoff_recommended: bool = Field(
        description="True if the AI recommends immediate human follow-up",
    )
