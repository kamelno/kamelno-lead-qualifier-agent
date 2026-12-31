"""
Lead Service — main orchestration for the ingest flow.

Coordinates: validation → history lookup → injection check →
LLM classification → scoring → DB write → reply generation.

This service owns the transaction boundary. All DB writes happen here.
Route handlers call this service and return its output directly.
"""

import uuid
from datetime import datetime

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import (
    LeadCategory,
    LeadSource,
    LeadStatus,
    MessageDirection,
    UrgencyLevel,
)
from app.models.lead import Lead, Message, ScoringEvent
from app.schemas.lead import (
    ExtractedRequirements,
    LeadIngestRequest,
    LeadIngestResponse,
)
from app.schemas.llm import LLMClassifierOutput
from app.services.injection_guard import check_injection
from app.services.llm_classifier import (
    LLMClassifier,
    build_classifier,
    get_fallback_output,
)
from app.services.reply_generator import generate_reply
from app.services.scoring import apply_business_rules

logger = structlog.get_logger(__name__)


class LeadService:
    """
    Orchestrates the full lead ingest flow.
    One instance per application — stateless, thread-safe.
    """

    def __init__(self, classifier: LLMClassifier | None = None) -> None:
        # Allow injection for testing (pass MockClassifier in tests).
        # build_classifier() reads LLM_PROVIDER from config to select the right
        # implementation (Anthropic or Gemini) without touching this class.
        self._classifier: LLMClassifier = classifier or build_classifier()

    async def ingest(
        self,
        db: AsyncSession,
        payload: LeadIngestRequest,
    ) -> LeadIngestResponse:
        """
        Full ingest flow for one inbound message.

        Steps:
          1. Look up existing lead by sender_id
          2. Save inbound message
          3. Check for prompt injection (pre-LLM)
          4. If injection: classify as JUNK, skip LLM
          5. Else: fetch history, call LLM, apply business rules
          6. Update lead row, insert scoring_event
          7. Generate auto-reply
          8. Return response to n8n
        """
        log = logger.bind(sender_id=payload.sender_id, source=payload.source)
        log.info("lead_ingest_start")

        # ── Step 1: Find or create lead ──────────────────────────────────────
        lead, is_new = await self._get_or_create_lead(db, payload)
        prior_score = lead.score if not is_new else None
        prior_category = lead.category

        # ── Step 2: Save inbound message ─────────────────────────────────────
        message = Message(
            lead_id=lead.id,
            direction=MessageDirection.INBOUND,
            raw_text=payload.raw_text,
            channel=payload.source,
            channel_message_id=payload.metadata.get("channel_message_id"),
        )
        db.add(message)
        await db.flush()  # get message.id without committing

        # ── Step 3: Injection check ───────────────────────────────────────────
        is_injection, injection_detail = check_injection(payload.raw_text)

        # ── Step 4 / 5: Classification ────────────────────────────────────────
        llm_output: LLMClassifierOutput
        latency_ms: int = 0
        llm_error: bool = False
        fallback_used: bool = False
        history_count: int = 0

        if is_injection:
            log.warning("injection_flagged", detail=injection_detail)
            llm_output = _make_injection_junk_output()
            lead.injection_attempted = True
        else:
            # Fetch conversation history for LLM context
            history = await self._get_conversation_history(db, lead.id)
            history_count = len(history)

            # Count prior cold classifications for scoring penalty
            prior_cold_count = await self._count_prior_cold_events(db, lead.id)

            # Call LLM (with retry + fallback)
            try:
                llm_output, latency_ms = await self._classifier.classify(
                    message=payload.raw_text,
                    history=history,
                )
            except Exception as exc:
                log.error("llm_classification_failed", error=str(exc))
                llm_output = get_fallback_output()
                llm_error = True
                fallback_used = True

            # Apply business rules on top of LLM score
            if not fallback_used:
                final_score, final_category = apply_business_rules(
                    llm_output=llm_output,
                    prior_cold_count=prior_cold_count,
                    prior_score=prior_score,
                )
                # Override LLM output with business-adjusted values
                # (category/score only — reasoning stays as-is)
                llm_output = llm_output.model_copy(
                    update={"score": final_score, "category": final_category}
                )

        # ── Step 6: Update lead + insert scoring event ────────────────────────
        score_changed = (prior_score != llm_output.score) if prior_score is not None else True

        # Update lead with latest classification
        lead.category = llm_output.category
        lead.score = llm_output.score
        lead.intent = llm_output.intent
        lead.extracted_budget_min = llm_output.extracted.budget_min
        lead.extracted_budget_max = llm_output.extracted.budget_max
        lead.extracted_area = llm_output.extracted.area
        lead.extracted_unit_type = llm_output.extracted.unit_type
        lead.extracted_urgency = llm_output.extracted.urgency

        if llm_output.handoff_recommended and not lead.handoff_sent:
            lead.handoff_sent = True
            lead.status = LeadStatus.HANDOFF

        # Insert scoring event (audit trail)
        scoring_event = ScoringEvent(
            lead_id=lead.id,
            score_before=prior_score or 0,
            score_after=llm_output.score,
            category_before=prior_category,
            category_after=llm_output.category,
            llm_raw_response=llm_output.model_dump(),
            reasoning=llm_output.reasoning,
            model_used=_active_model_name() if not llm_error else None,
            latency_ms=latency_ms,
            history_messages_used=history_count,
            injection_flagged=is_injection,
            llm_error=llm_error,
            fallback_used=fallback_used,
        )
        db.add(scoring_event)

        # ── Step 7: Generate auto-reply ───────────────────────────────────────
        sender_name = payload.metadata.get("sender_name")
        reply_text = generate_reply(
            llm_output=llm_output,
            final_category=llm_output.category,
            sender_name=sender_name,
        )

        # Save outbound reply as a message (if reply exists)
        if reply_text:
            outbound = Message(
                lead_id=lead.id,
                direction=MessageDirection.OUTBOUND,
                raw_text=reply_text,
                channel=payload.source,
            )
            db.add(outbound)
            if lead.status == LeadStatus.NEW:
                lead.status = LeadStatus.REPLIED

        # Session commit happens in get_db() dependency after this returns

        log.info(
            "lead_ingest_complete",
            lead_id=str(lead.id),
            category=llm_output.category,
            score=llm_output.score,
            score_changed=score_changed,
            is_new=is_new,
            handoff=llm_output.handoff_recommended,
            injection=is_injection,
            fallback=fallback_used,
        )

        # ── Step 8: Return response ───────────────────────────────────────────
        return LeadIngestResponse(
            lead_id=lead.id,
            category=llm_output.category,
            score=llm_output.score,
            intent=llm_output.intent,
            extracted=ExtractedRequirements(
                budget_min=llm_output.extracted.budget_min,
                budget_max=llm_output.extracted.budget_max,
                area=llm_output.extracted.area,
                unit_type=llm_output.extracted.unit_type,
                urgency=llm_output.extracted.urgency,
            ),
            reasoning=llm_output.reasoning,
            reply_text=reply_text,
            handoff_recommended=llm_output.handoff_recommended,
            is_new_lead=is_new,
            score_changed=score_changed,
            previous_score=prior_score,
            injection_flagged=is_injection,
            fallback_used=fallback_used,
        )

    # ── Private helpers ───────────────────────────────────────────────────────

    async def _get_or_create_lead(
        self,
        db: AsyncSession,
        payload: LeadIngestRequest,
    ) -> tuple[Lead, bool]:
        """Return (lead, is_new). Creates the lead row if first message."""
        result = await db.execute(
            select(Lead).where(Lead.sender_id == payload.sender_id)
        )
        lead = result.scalar_one_or_none()

        if lead:
            return lead, False

        lead = Lead(
            sender_id=payload.sender_id,
            source=payload.source,
            category=LeadCategory.COLD,
            score=0,
            status=LeadStatus.NEW,
            extracted_urgency=UrgencyLevel.NONE,
        )
        db.add(lead)
        await db.flush()  # get lead.id
        return lead, True

    async def _get_conversation_history(
        self,
        db: AsyncSession,
        lead_id: uuid.UUID,
    ) -> list[dict[str, str]]:
        """
        Fetch prior messages for LLM context.
        Returns [{role, content}, ...] in chronological order.
        """
        from app.core.config import get_settings

        settings = get_settings()

        result = await db.execute(
            select(Message)
            .where(Message.lead_id == lead_id)
            .order_by(Message.created_at.desc())
            .limit(settings.conversation_history_limit)
        )
        messages = result.scalars().all()

        # Reverse to chronological order, map direction to LLM role
        return [
            {
                "role": "user" if m.direction == MessageDirection.INBOUND else "assistant",
                "content": m.raw_text,
            }
            for m in reversed(messages)
        ]

    async def _count_prior_cold_events(
        self,
        db: AsyncSession,
        lead_id: uuid.UUID,
    ) -> int:
        """Count how many times this lead was classified cold (for scoring penalty)."""
        result = await db.execute(
            select(func.count(ScoringEvent.id)).where(
                ScoringEvent.lead_id == lead_id,
                ScoringEvent.category_after == LeadCategory.COLD,
            )
        )
        return result.scalar_one() or 0


# ── Module-level singleton ─────────────────────────────────────────────────────

lead_service = LeadService()


# ── Helpers ────────────────────────────────────────────────────────────────────

def _make_injection_junk_output() -> LLMClassifierOutput:
    """Create a JUNK classification output for detected injection attempts."""
    from app.models.enums import LeadCategory, LeadIntent, UrgencyLevel
    from app.schemas.llm import LLMExtracted

    return LLMClassifierOutput(
        category=LeadCategory.JUNK,
        score=0,
        intent=LeadIntent.SPAM,
        extracted=LLMExtracted(urgency=UrgencyLevel.NONE),
        reasoning="injection_attempt — pre-LLM guard triggered",
        needs_clarification=False,
        handoff_recommended=False,
    )


def _active_model_name() -> str:
    """Return the model name that was used, based on the configured provider."""
    from app.core.config import get_settings
    cfg = get_settings()
    if cfg.llm_provider == "gemini":
        return cfg.gemini_model
    return cfg.llm_model

