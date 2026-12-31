"""
Auto-Reply Generator.

Generates personalized reply text based on lead category and
extracted requirements. No LLM call needed here — templated replies
are fast, cheap, and consistent.

Replies are in Arabic (Egyptian colloquial) with English fallback
for leads identified as non-Arabic speakers.
"""

from app.models.enums import LeadCategory
from app.schemas.llm import LLMClassifierOutput


def generate_reply(
    llm_output: LLMClassifierOutput,
    final_category: LeadCategory,
    sender_name: str | None = None,
) -> str | None:
    """
    Generate an auto-reply for the buyer.

    Returns:
        Reply text string, or None for JUNK (no reply sent).
    """
    if final_category == LeadCategory.JUNK:
        return None

    greeting = f"أهلاً {sender_name}! " if sender_name else "أهلاً! "

    if final_category == LeadCategory.HOT:
        return _hot_reply(llm_output, greeting)
    if final_category == LeadCategory.WARM:
        return _warm_reply(llm_output, greeting)
    return _cold_reply(greeting)


def _hot_reply(output: LLMClassifierOutput, greeting: str) -> str:
    """
    Personalized reply for hot leads — references extracted details.
    Agent will follow up personally within minutes (Slack handoff triggered).
    """
    area_part = f" في {output.extracted.area}" if output.extracted.area else ""

    budget_part = ""
    if output.extracted.budget_max:
        budget_egp = f"{output.extracted.budget_max:,}"
        budget_part = f" في حدود {budget_egp} جنيه"

    return (
        f"{greeting}شكراً لتواصلك معنا! 🏠\n\n"
        f"فهمنا إنك بتدور على وحدة{area_part}{budget_part}.\n\n"
        f"هيتواصل معاك أحد من فريقنا خلال دقائق قليلة بعروض مناسبة لمتطلباتك.\n\n"
        f"لو عندك أي تفاصيل تانية (عدد الغرف، الدور المفضل، وقت التسليم)، "
        f"ابعتها علشان نقدر نساعدك أحسن! 😊"
    )


def _warm_reply(output: LLMClassifierOutput, greeting: str) -> str:
    """
    Reply for warm leads — acknowledges interest and asks the missing question.
    """
    missing = []
    if not output.extracted.budget_max and not output.extracted.budget_min:
        missing.append("ميزانيتك التقريبية")
    if not output.extracted.area:
        missing.append("المنطقة اللي بتفضلها")
    if not output.extracted.unit_type:
        missing.append("نوع الوحدة (شقة / فيلا / دوبلكس)")

    question_part = " و".join(missing) if missing else "تفاصيل إضافية"

    return (
        f"{greeting}شكراً لاهتمامك! 🏠\n\n"
        f"عندنا خيارات كتيرة تناسبك. "
        f"ممكن تعرفنا على {question_part} "
        f"علشان نقدر نرشح إلك الأنسب؟\n\n"
        f"هنرد عليك بأسرع وقت! 😊"
    )


def generate_reactivation_reply(
    category: "LeadCategory",
    area: str | None,
    budget_max: int | None,
    reason: "ReactivationReason",
) -> str:
    """Generate a follow-up / reactivation message for stale warm leads."""
    from app.models.enums import ReactivationReason

    area_part = f" في {area}" if area else ""
    budget_part = f" في حدود {budget_max:,} جنيه" if budget_max else ""

    if reason == ReactivationReason.NO_RESPONSE_24H:
        return (
            f"أهلاً! 👋\n\n"
            f"بس بتابع معاك بخصوص استفسارك عن وحدة{area_part}{budget_part}.\n"
            f"لو لسه مهتم، يسعدنا نساعدك تلاقي أنسب خيار! 🏠"
        )
    else:  # 72h
        return (
            f"أهلاً مجدداً! 🏠\n\n"
            f"عندنا وحدات جديدة متاحة{area_part} ممكن تهمك.\n"
            f"هل لسه بتدور على وحدة؟ قولنا وهنعتني بيك فوراً! 😊"
        )


def _cold_reply(greeting: str) -> str:
    """
    Brief reply for cold leads — acknowledges and invites engagement.
    """
    return (
        f"{greeting}شكراً لتواصلك مع فريقنا! 🏠\n\n"
        f"يسعدنا مساعدتك في إيجاد الوحدة المناسبة. "
        f"لو عندك استفسار محدد أو محتاج تفاصيل عن مشاريعنا، "
        f"ابعتلنا وهنرد عليك بكل سرور!"
    )
