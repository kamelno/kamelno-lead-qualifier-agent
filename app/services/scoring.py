"""
Business Rule Scoring Service.

Applies domain-specific rules on top of the LLM classification.
The LLM scores based on linguistic signals; this service applies
business context the LLM doesn't have (e.g. repeat cold senders).

The final category is derived from the adjusted score using thresholds
from config — so thresholds can be tuned without code changes.
"""

import structlog

from app.core.config import get_settings
from app.models.enums import LeadCategory, UrgencyLevel
from app.schemas.llm import LLMClassifierOutput

logger = structlog.get_logger(__name__)

settings = get_settings()


def apply_business_rules(
    llm_output: LLMClassifierOutput,
    prior_cold_count: int = 0,
    prior_score: int | None = None,
) -> tuple[int, LeadCategory]:
    """
    Apply business rules to produce the final score and category.

    Args:
        llm_output: Validated LLM classification output.
        prior_cold_count: How many times this sender was classified cold before.
        prior_score: The previous score for this lead (if returning).

    Returns:
        (final_score, final_category)
    """
    # Junk is absolute — no business rule can override it
    if llm_output.category == LeadCategory.JUNK:
        logger.debug("scoring_junk_bypass", reason="junk is absolute")
        return 0, LeadCategory.JUNK

    score = llm_output.score

    # ── Boost: both budget AND area extracted → strong buying signal ──────────
    has_budget = (
        llm_output.extracted.budget_min is not None
        or llm_output.extracted.budget_max is not None
    )
    has_area = llm_output.extracted.area is not None

    if has_budget and has_area:
        score = min(100, score + 5)
        logger.debug("scoring_boost_budget_and_area", boost=5, new_score=score)

    # ── Boost: high urgency pushes borderline warm → hot ─────────────────────
    if llm_output.extracted.urgency == UrgencyLevel.HIGH and score >= 65:
        score = min(100, score + 5)
        logger.debug("scoring_boost_high_urgency", boost=5, new_score=score)

    # ── Penalty: repeat cold sender → less weight on vague messages ──────────
    if prior_cold_count >= 3:
        penalty = min(10, prior_cold_count * 2)
        score = max(0, score - penalty)
        logger.debug(
            "scoring_penalty_repeat_cold",
            prior_cold_count=prior_cold_count,
            penalty=penalty,
            new_score=score,
        )

    # ── Derive final category from score thresholds ───────────────────────────
    final_category = _score_to_category(score)

    logger.info(
        "scoring_complete",
        llm_score=llm_output.score,
        llm_category=llm_output.category,
        final_score=score,
        final_category=final_category,
        prior_cold_count=prior_cold_count,
    )

    return score, final_category


def _score_to_category(score: int) -> LeadCategory:
    """Derive category from score using config thresholds."""
    if score >= settings.hot_score_threshold:
        return LeadCategory.HOT
    if score >= settings.warm_score_threshold:
        return LeadCategory.WARM
    return LeadCategory.COLD
