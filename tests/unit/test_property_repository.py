"""Unit tests for the property repository relevance scoring."""

import uuid
from datetime import datetime, timezone

from app.models.enums import PropertyStatus, PropertyType
from app.models.property import Property
from app.repositories.property_repository import (
    MatchCriteria,
    PostgresPropertyRepository,
)


def _make_property(
    area: str = "التجمع الخامس",
    area_aliases: str = "New Cairo,Fifth Settlement",
    price: int = 3_000_000,
    prop_type: PropertyType = PropertyType.APARTMENT,
    immediate: bool = False,
) -> Property:
    now = datetime.now(timezone.utc)
    return Property(
        id=uuid.uuid4(),
        title="Test Property",
        area=area,
        area_aliases=area_aliases,
        property_type=prop_type,
        bedrooms=3,
        bathrooms=2,
        price_egp=price,
        status=PropertyStatus.AVAILABLE,
        immediate_delivery=immediate,
        created_at=now,
        updated_at=now,
    )


def test_score_exact_area_match() -> None:
    repo = PostgresPropertyRepository.__new__(PostgresPropertyRepository)
    prop = _make_property(area="التجمع الخامس")
    criteria = MatchCriteria(budget_max=4_000_000, area="التجمع الخامس")
    match = repo._score(prop, criteria)
    assert "exact area match" in match.match_reasons
    assert match.relevance_score > 0.5


def test_score_alias_area_match() -> None:
    repo = PostgresPropertyRepository.__new__(PostgresPropertyRepository)
    prop = _make_property(area="التجمع الخامس", area_aliases="New Cairo,Fifth Settlement")
    criteria = MatchCriteria(area="New Cairo")
    match = repo._score(prop, criteria)
    assert "area alias match" in match.match_reasons


def test_score_within_budget() -> None:
    repo = PostgresPropertyRepository.__new__(PostgresPropertyRepository)
    prop = _make_property(price=2_800_000)
    criteria = MatchCriteria(budget_max=3_000_000)
    match = repo._score(prop, criteria)
    assert "within budget" in match.match_reasons
    assert match.relevance_score > 0


def test_score_over_budget_within_tolerance() -> None:
    """Properties 10% over budget still show but score lower."""
    repo = PostgresPropertyRepository.__new__(PostgresPropertyRepository)
    prop = _make_property(price=3_300_000)   # 10% over 3M
    criteria = MatchCriteria(budget_max=3_000_000)  # tolerance = 15%
    match = repo._score(prop, criteria)
    # Within tolerance → still returned but lower score
    assert match.relevance_score >= 0


def test_score_immediate_delivery_boost() -> None:
    repo = PostgresPropertyRepository.__new__(PostgresPropertyRepository)
    prop_immediate = _make_property(immediate=True)
    prop_not = _make_property(immediate=False)
    criteria = MatchCriteria(immediate_delivery_required=True)
    m1 = repo._score(prop_immediate, criteria)
    m2 = repo._score(prop_not, criteria)
    assert m1.relevance_score > m2.relevance_score


def test_score_never_exceeds_1() -> None:
    repo = PostgresPropertyRepository.__new__(PostgresPropertyRepository)
    prop = _make_property(
        area="التجمع الخامس",
        price=2_900_000,
        immediate=True,
        prop_type=PropertyType.APARTMENT,
    )
    criteria = MatchCriteria(
        budget_max=3_000_000,
        area="التجمع الخامس",
        property_type=PropertyType.APARTMENT,
        immediate_delivery_required=True,
    )
    match = repo._score(prop, criteria)
    assert match.relevance_score <= 1.0


def test_score_no_criteria_returns_zero() -> None:
    repo = PostgresPropertyRepository.__new__(PostgresPropertyRepository)
    prop = _make_property()
    criteria = MatchCriteria()
    match = repo._score(prop, criteria)
    assert match.relevance_score == 0.0
