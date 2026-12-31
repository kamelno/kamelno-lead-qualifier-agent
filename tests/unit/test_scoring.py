"""
Unit tests for the business rule scoring service.

Tests score adjustments, category derivation from thresholds,
and edge cases like junk bypass and repeat cold senders.
"""

import pytest

from app.models.enums import LeadCategory, LeadIntent, UrgencyLevel
from app.schemas.llm import LLMClassifierOutput, LLMExtracted
from app.services.scoring import apply_business_rules, _score_to_category


# ── Helpers ───────────────────────────────────────────────────────────────────

def make_output(
    category: LeadCategory = LeadCategory.WARM,
    score: int = 55,
    urgency: UrgencyLevel = UrgencyLevel.NONE,
    budget_max: int | None = None,
    area: str | None = None,
) -> LLMClassifierOutput:
    return LLMClassifierOutput(
        category=category,
        score=score,
        intent=LeadIntent.BUY,
        extracted=LLMExtracted(
            budget_max=budget_max,
            area=area,
            urgency=urgency,
        ),
        reasoning="test",
        needs_clarification=False,
        handoff_recommended=False,
    )


# ── Junk bypass ───────────────────────────────────────────────────────────────

def test_junk_is_absolute() -> None:
    """Junk category cannot be overridden by any business rule."""
    output = make_output(category=LeadCategory.JUNK, score=0)
    score, category = apply_business_rules(output)
    assert category == LeadCategory.JUNK
    assert score == 0


# ── Budget + area boost ───────────────────────────────────────────────────────

def test_boost_when_budget_and_area_present() -> None:
    output = make_output(score=65, budget_max=2_000_000, area="التجمع")
    score, _ = apply_business_rules(output)
    assert score == 70  # +5 boost


def test_no_boost_when_only_budget() -> None:
    output = make_output(score=65, budget_max=2_000_000, area=None)
    score, _ = apply_business_rules(output)
    assert score == 65  # no boost


def test_no_boost_when_only_area() -> None:
    output = make_output(score=65, budget_max=None, area="التجمع")
    score, _ = apply_business_rules(output)
    assert score == 65


# ── High urgency boost ────────────────────────────────────────────────────────

def test_high_urgency_boost_near_threshold() -> None:
    """High urgency + score >= 65 pushes borderline warm → hot."""
    output = make_output(score=66, urgency=UrgencyLevel.HIGH)
    score, category = apply_business_rules(output)
    assert score == 71
    assert category == LeadCategory.HOT


def test_high_urgency_no_boost_below_threshold() -> None:
    """High urgency below 65 does not get the urgency boost."""
    output = make_output(score=60, urgency=UrgencyLevel.HIGH)
    score, _ = apply_business_rules(output)
    assert score == 60


# ── Repeat cold penalty ───────────────────────────────────────────────────────

def test_repeat_cold_penalty_applied() -> None:
    output = make_output(score=50)
    score, _ = apply_business_rules(output, prior_cold_count=3)
    assert score == 44  # -6 penalty (3 × 2)


def test_repeat_cold_penalty_capped_at_10() -> None:
    output = make_output(score=50)
    score, _ = apply_business_rules(output, prior_cold_count=10)
    assert score == 40  # penalty capped at 10


def test_score_cannot_go_below_zero() -> None:
    output = make_output(score=5)
    score, _ = apply_business_rules(output, prior_cold_count=10)
    assert score == 0


# ── Category derivation ───────────────────────────────────────────────────────

@pytest.mark.parametrize("score,expected_category", [
    (0, LeadCategory.COLD),
    (39, LeadCategory.COLD),
    (40, LeadCategory.WARM),
    (69, LeadCategory.WARM),
    (70, LeadCategory.HOT),
    (100, LeadCategory.HOT),
])
def test_score_to_category(score: int, expected_category: LeadCategory) -> None:
    assert _score_to_category(score) == expected_category


# ── Score capped at 100 ───────────────────────────────────────────────────────

def test_score_does_not_exceed_100() -> None:
    output = make_output(
        score=98,
        budget_max=2_000_000,
        area="التجمع",
        urgency=UrgencyLevel.HIGH,
    )
    score, _ = apply_business_rules(output)
    assert score <= 100
