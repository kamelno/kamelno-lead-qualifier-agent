"""
WhatsApp Multi-turn Conversation Service.

Manages the conversation state machine for a lead across multiple messages.
Each call to process_turn():
  1. Gets or creates the Conversation row for this lead
  2. Updates collected requirements from latest LLM extraction
  3. Advances the state machine
  4. Returns the next bot message + any property matches

State machine:
  GREETING → COLLECTING_BUDGET → COLLECTING_AREA →
  COLLECTING_UNIT_TYPE → MATCHING → BOOKING → CONFIRMED
                                             ↘ HANDOFF (if complex)

The conversation service is called AFTER the main lead_service classifies
the message — it receives the already-classified LLM output and extends it
with conversation context.
"""

import uuid

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.conversation import Conversation
from app.models.enums import ConversationState, PropertyType
from app.repositories.property_repository import (
    MatchCriteria,
    PostgresPropertyRepository,
    PropertyMatch,
)
from app.schemas.llm import LLMClassifierOutput

logger = structlog.get_logger(__name__)

# How many properties to show in WhatsApp reply
MAX_PROPERTIES_TO_SHOW = 3

# After N turns with no resolution, hand off to human
MAX_AUTO_TURNS = 8


async def process_turn(
    db: AsyncSession,
    lead_id: uuid.UUID,
    llm_output: LLMClassifierOutput,
) -> tuple[str, list[PropertyMatch]]:
    """
    Process one conversation turn. Returns (bot_reply, matched_properties).

    Args:
        db:         DB session
        lead_id:    The lead this message belongs to
        llm_output: Already-validated LLM classification for the current message

    Returns:
        (bot_reply_text, property_matches)
        property_matches is non-empty only when state reaches MATCHING.
    """
    conv = await _get_or_create_conversation(db, lead_id)

    # Update collected requirements from latest LLM extraction
    _merge_requirements(conv, llm_output)
    conv.turn_count += 1

    # Force handoff after max turns
    if conv.turn_count >= MAX_AUTO_TURNS and conv.state not in (
        ConversationState.CONFIRMED,
        ConversationState.HANDOFF,
        ConversationState.CLOSED,
    ):
        conv.state = ConversationState.HANDOFF
        conv.handoff_reason = f"max_turns_reached ({MAX_AUTO_TURNS})"

    # Advance state
    matches: list[PropertyMatch] = []
    reply = ""

    match conv.state:
        case ConversationState.GREETING:
            reply, conv.state = _handle_greeting(conv)

        case ConversationState.COLLECTING_BUDGET:
            reply, conv.state = _handle_collecting_budget(conv)

        case ConversationState.COLLECTING_AREA:
            reply, conv.state = _handle_collecting_area(conv)

        case ConversationState.COLLECTING_UNIT_TYPE:
            reply, conv.state = _handle_collecting_unit_type(conv)

        case ConversationState.MATCHING:
            reply, matches, conv.state = await _handle_matching(db, conv)

        case ConversationState.BOOKING:
            reply, conv.state = _handle_booking(conv)

        case ConversationState.HANDOFF:
            reply = _handoff_message(conv.handoff_reason)

        case _:
            reply = "شكراً لتواصلك! 🏠 فريقنا هيتواصل معاك قريباً."

    conv.last_bot_message = reply

    logger.info(
        "conversation_turn_processed",
        lead_id=str(lead_id),
        state=conv.state,
        turn=conv.turn_count,
        missing=conv.missing_fields(),
        matches=len(matches),
    )

    return reply, matches


# ── State handlers ────────────────────────────────────────────────────────────

def _handle_greeting(conv: Conversation) -> tuple[str, ConversationState]:
    """Initial contact — check what we already know and skip to the right state."""
    missing = conv.missing_fields()

    if not missing:
        # Got everything in first message — go straight to matching
        return "", ConversationState.MATCHING

    if "budget" in missing:
        return (
            "أهلاً وسهلاً! 🏠\n\n"
            "يسعدنا نساعدك تلاقي الوحدة المناسبة.\n"
            "ممكن تعرفنا على ميزانيتك التقريبية؟ (مثال: 2 مليون، 3.5 مليون)",
            ConversationState.COLLECTING_BUDGET,
        )
    if "area" in missing:
        return (
            "أهلاً! 🏠\n\nإيه المنطقة اللي بتفضلها؟\n"
            "(مثال: التجمع الخامس، الشيخ زايد، المعادي، الزمالك)",
            ConversationState.COLLECTING_AREA,
        )
    return (
        "أهلاً! 🏠\nإيه نوع الوحدة اللي بتدور عليها؟\n"
        "(شقة / فيلا / دوبلكس / تاون هاوس)",
        ConversationState.COLLECTING_UNIT_TYPE,
    )


def _handle_collecting_budget(conv: Conversation) -> tuple[str, ConversationState]:
    if not conv.collected_budget_max and not conv.collected_budget_min:
        return (
            "لم نتمكن من فهم الميزانية. ممكن تكتبها كأرقام؟\n"
            "مثال: «عندي 3 مليون» أو «ميزانيتي 2,500,000 جنيه»",
            ConversationState.COLLECTING_BUDGET,
        )
    if conv.collected_area:
        return "", ConversationState.MATCHING
    return (
        "تمام! 👍\n\nإيه المنطقة اللي بتفضلها؟\n"
        "(مثال: التجمع الخامس، الشيخ زايد، المعادي، الزمالك)",
        ConversationState.COLLECTING_AREA,
    )


def _handle_collecting_area(conv: Conversation) -> tuple[str, ConversationState]:
    if not conv.collected_area:
        return (
            "مش واضحة المنطقة. ممكن تكتب اسم المنطقة أو الحي اللي بتفضله؟",
            ConversationState.COLLECTING_AREA,
        )
    if conv.collected_unit_type:
        return "", ConversationState.MATCHING
    return (
        "ممتاز! 🏙️\n\nإيه نوع الوحدة اللي بتدور عليها؟\n"
        "• شقة\n• فيلا\n• دوبلكس\n• تاون هاوس\n• أو أي نوع مناسبك",
        ConversationState.COLLECTING_UNIT_TYPE,
    )


def _handle_collecting_unit_type(conv: Conversation) -> tuple[str, ConversationState]:
    # Unit type is optional — proceed to matching even without it
    return "", ConversationState.MATCHING


async def _handle_matching(
    db: AsyncSession,
    conv: Conversation,
) -> tuple[str, list[PropertyMatch], ConversationState]:
    """Run property matching and format the reply."""
    repo = PostgresPropertyRepository(db)

    # Map collected unit_type string to enum
    prop_type: PropertyType | None = None
    if conv.collected_unit_type:
        type_map = {
            "شقة": PropertyType.APARTMENT, "apartment": PropertyType.APARTMENT,
            "فيلا": PropertyType.VILLA, "villa": PropertyType.VILLA,
            "دوبلكس": PropertyType.DUPLEX, "duplex": PropertyType.DUPLEX,
            "تاون هاوس": PropertyType.TOWNHOUSE, "townhouse": PropertyType.TOWNHOUSE,
            "ستوديو": PropertyType.STUDIO, "studio": PropertyType.STUDIO,
        }
        for key, val in type_map.items():
            if key in (conv.collected_unit_type or "").lower():
                prop_type = val
                break

    criteria = MatchCriteria(
        budget_min=conv.collected_budget_min,
        budget_max=conv.collected_budget_max,
        area=conv.collected_area,
        property_type=prop_type,
    )

    matches = await repo.search(criteria, limit=MAX_PROPERTIES_TO_SHOW)

    if not matches:
        return (
            "للأسف مش لاقيين وحدات متاحة بالمواصفات دي دلوقتي.\n\n"
            "هيتواصل معاك أحد من فريقنا قريباً لمساعدتك أكتر. 🙏",
            [],
            ConversationState.HANDOFF,
        )

    # Build WhatsApp reply
    lines = ["عندنا الخيارات دي ممكن تناسبك: 🏠\n"]
    for i, m in enumerate(matches, 1):
        lines.append(f"{i}. {m.summary()}\n")

    lines.append("\nإيه اللي عجبك؟ قولنا رقم الوحدة وهنحجزلك معاينة! 📅")

    conv.matched_property_ids = [str(m.property.id) for m in matches]

    return "\n".join(lines), matches, ConversationState.BOOKING


def _handle_booking(conv: Conversation) -> tuple[str, ConversationState]:
    return (
        "تمام! 🎉\n\nهيتواصل معاك أحد من فريقنا خلال دقائق لتأكيد موعد المعاينة.\n"
        "لو عندك وقت مفضل، قولنا وهنحاول نوفره! ⏰",
        ConversationState.CONFIRMED,
    )


def _handoff_message(reason: str | None) -> str:
    return (
        "شكراً على صبرك! 🙏\n\n"
        "هيتواصل معاك أحد من فريق المبيعات قريباً لمساعدتك بشكل أفضل.\n"
        "في أي استفسار تاني، إحنا هنا! 😊"
    )


# ── Helpers ───────────────────────────────────────────────────────────────────

def _merge_requirements(conv: Conversation, llm: LLMClassifierOutput) -> None:
    """Update conversation with latest LLM extractions — never overwrite with None."""
    if llm.extracted.budget_min is not None:
        conv.collected_budget_min = llm.extracted.budget_min
    if llm.extracted.budget_max is not None:
        conv.collected_budget_max = llm.extracted.budget_max
    if llm.extracted.area is not None:
        conv.collected_area = llm.extracted.area
    if llm.extracted.unit_type is not None:
        conv.collected_unit_type = llm.extracted.unit_type


async def _get_or_create_conversation(
    db: AsyncSession,
    lead_id: uuid.UUID,
) -> Conversation:
    result = await db.execute(
        select(Conversation).where(Conversation.lead_id == lead_id)
    )
    conv = result.scalar_one_or_none()

    if conv is None:
        conv = Conversation(
            lead_id=lead_id,
            state=ConversationState.GREETING,
            turn_count=0,
        )
        db.add(conv)
        await db.flush()

    return conv
