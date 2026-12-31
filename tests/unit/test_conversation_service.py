"""Unit tests for the conversation state machine helpers."""

from app.models.conversation import Conversation
from app.models.enums import ConversationState
from app.services.conversation_service import _merge_requirements, _handle_greeting
from app.models.enums import LeadCategory, LeadIntent, UrgencyLevel
from app.schemas.llm import LLMClassifierOutput, LLMExtracted


def _make_llm_output(
    budget_max: int | None = None,
    area: str | None = None,
    unit_type: str | None = None,
) -> LLMClassifierOutput:
    return LLMClassifierOutput(
        category=LeadCategory.WARM,
        score=50,
        intent=LeadIntent.BUY,
        extracted=LLMExtracted(
            budget_max=budget_max,
            area=area,
            unit_type=unit_type,
            urgency=UrgencyLevel.NONE,
        ),
        reasoning="test",
        needs_clarification=True,
        handoff_recommended=False,
    )


def _make_conv(**kwargs) -> Conversation:
    return Conversation(
        state=ConversationState.GREETING,
        turn_count=0,
        **kwargs,
    )


# ── _merge_requirements ───────────────────────────────────────────────────────

def test_merge_fills_empty_fields() -> None:
    conv = _make_conv()
    llm = _make_llm_output(budget_max=3_000_000, area="التجمع")
    _merge_requirements(conv, llm)
    assert conv.collected_budget_max == 3_000_000
    assert conv.collected_area == "التجمع"


def test_merge_does_not_overwrite_with_none() -> None:
    conv = _make_conv(collected_area="المعادي", collected_budget_max=2_000_000)
    llm = _make_llm_output(budget_max=None, area=None)
    _merge_requirements(conv, llm)
    assert conv.collected_area == "المعادي"       # not overwritten
    assert conv.collected_budget_max == 2_000_000  # not overwritten


def test_merge_updates_with_new_value() -> None:
    conv = _make_conv(collected_area="المعادي")
    llm = _make_llm_output(area="الزمالك")      # buyer changed their mind
    _merge_requirements(conv, llm)
    assert conv.collected_area == "الزمالك"       # updated


# ── missing_fields ────────────────────────────────────────────────────────────

def test_missing_fields_all_empty() -> None:
    conv = _make_conv()
    missing = conv.missing_fields()
    assert "budget" in missing
    assert "area" in missing


def test_missing_fields_partial() -> None:
    conv = _make_conv(collected_budget_max=3_000_000)
    missing = conv.missing_fields()
    assert "budget" not in missing
    assert "area" in missing


def test_missing_fields_complete() -> None:
    conv = _make_conv(
        collected_budget_max=3_000_000,
        collected_area="التجمع",
        collected_unit_type="شقة",
    )
    assert conv.missing_fields() == []


# ── is_requirements_complete ──────────────────────────────────────────────────

def test_requirements_complete_with_budget_and_area() -> None:
    conv = _make_conv(collected_budget_max=2_500_000, collected_area="الشيخ زايد")
    assert conv.is_requirements_complete() is True


def test_requirements_not_complete_missing_area() -> None:
    conv = _make_conv(collected_budget_max=2_500_000)
    assert conv.is_requirements_complete() is False


def test_requirements_not_complete_missing_budget() -> None:
    conv = _make_conv(collected_area="المعادي")
    assert conv.is_requirements_complete() is False


# ── _handle_greeting ──────────────────────────────────────────────────────────

def test_greeting_asks_budget_when_missing() -> None:
    conv = _make_conv()
    reply, next_state = _handle_greeting(conv)
    assert next_state == ConversationState.COLLECTING_BUDGET
    assert "ميزانيت" in reply


def test_greeting_asks_area_when_budget_known() -> None:
    conv = _make_conv(collected_budget_max=3_000_000)
    reply, next_state = _handle_greeting(conv)
    assert next_state == ConversationState.COLLECTING_AREA
    assert "منطقة" in reply


def test_greeting_goes_to_matching_when_complete() -> None:
    conv = _make_conv(
        collected_budget_max=3_000_000,
        collected_area="التجمع",
        collected_unit_type="شقة",
    )
    _, next_state = _handle_greeting(conv)
    assert next_state == ConversationState.MATCHING
