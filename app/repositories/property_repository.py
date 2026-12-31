"""
Property Repository — Repository Pattern implementation.

WHY THIS PATTERN:
  The matching engine calls PropertyRepository (Protocol) only.
  It never imports PostgresPropertyRepository directly.
  Swapping the data source (external API, Elasticsearch, mock) = implement
  the Protocol, inject at startup. Zero changes to matching engine or routes.

CURRENT IMPLEMENTATION:
  PostgresPropertyRepository — reads from the `properties` table.

FUTURE SWAP (External CRM/API):
  class HubSpotPropertyRepository:
      async def search(self, criteria: MatchCriteria) -> list[PropertyMatch]:
          # call HubSpot Deals API
          ...
  # Then in main.py: inject HubSpotPropertyRepository() instead.
"""

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable
from uuid import UUID

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import PropertyStatus, PropertyType
from app.models.property import Property


# ── Data contracts ────────────────────────────────────────────────────────────

@dataclass
class MatchCriteria:
    """
    Buyer requirements extracted from the conversation.
    All fields optional — matching is best-effort with partial data.
    """
    budget_min: int | None = None
    budget_max: int | None = None
    area: str | None = None                      # normalized area name
    property_type: PropertyType | None = None
    bedrooms_min: int | None = None
    immediate_delivery_required: bool = False
    budget_tolerance_pct: float = 0.15           # allow 15% above max budget


@dataclass
class PropertyMatch:
    """A property returned by the matching engine, with its relevance score."""
    property: Property
    relevance_score: float       # 0.0–1.0
    match_reasons: list[str] = field(default_factory=list)

    def summary(self) -> str:
        """One-line Arabic summary for the WhatsApp reply."""
        p = self.property
        price_m = p.price_egp / 1_000_000
        return (
            f"🏠 {p.title} — {p.area}\n"
            f"   {p.bedrooms} غرف | {price_m:.1f} مليون جنيه"
            + (" | تسليم فوري ✅" if p.immediate_delivery else f" | {p.delivery_date or ''}")
        )


# ── Protocol (interface) ──────────────────────────────────────────────────────

@runtime_checkable
class PropertyRepository(Protocol):
    """
    All property data access goes through this protocol.
    Matching engine, conversation service, and routes import THIS — not the
    concrete class.
    """

    async def search(
        self,
        criteria: MatchCriteria,
        limit: int = 5,
    ) -> list[PropertyMatch]:
        """
        Return up to `limit` matching properties ranked by relevance.
        Never raises — returns empty list if no matches.
        """
        ...

    async def get_by_id(self, property_id: UUID) -> Property | None:
        """Fetch a single property by ID. Returns None if not found."""
        ...

    async def list_available(self, limit: int = 50) -> list[Property]:
        """List all available properties (for admin/debug)."""
        ...


# ── PostgreSQL implementation ─────────────────────────────────────────────────

class PostgresPropertyRepository:
    """
    Reads from the `properties` table in PostgreSQL.
    This is the production implementation.
    To swap to an external API: implement PropertyRepository Protocol above.
    """

    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def search(
        self,
        criteria: MatchCriteria,
        limit: int = 5,
    ) -> list[PropertyMatch]:
        """
        Two-phase search:
          1. Filter: area + budget + type + status (SQL)
          2. Rank:   relevance score (Python — cheap for small catalogs)
        """
        query = select(Property).where(
            Property.status == PropertyStatus.AVAILABLE
        )

        # ── Budget filter (with tolerance) ────────────────────────────────────
        if criteria.budget_max is not None:
            max_with_tolerance = int(
                criteria.budget_max * (1 + criteria.budget_tolerance_pct)
            )
            query = query.where(Property.price_egp <= max_with_tolerance)

        if criteria.budget_min is not None:
            query = query.where(Property.price_egp >= criteria.budget_min)

        # ── Area filter (normalized name OR aliases) ───────────────────────────
        if criteria.area:
            normalized = criteria.area.strip()
            query = query.where(
                or_(
                    Property.area.ilike(f"%{normalized}%"),
                    Property.area_aliases.ilike(f"%{normalized}%"),
                    Property.district.ilike(f"%{normalized}%"),
                )
            )

        # ── Property type filter ───────────────────────────────────────────────
        if criteria.property_type:
            query = query.where(Property.property_type == criteria.property_type)

        # ── Immediate delivery filter ──────────────────────────────────────────
        if criteria.immediate_delivery_required:
            query = query.where(Property.immediate_delivery.is_(True))

        # ── Bedroom filter ────────────────────────────────────────────────────
        if criteria.bedrooms_min:
            query = query.where(Property.bedrooms >= criteria.bedrooms_min)

        result = await self._db.execute(query.limit(limit * 3))  # fetch extra, rank, trim
        properties = result.scalars().all()

        # ── Rank by relevance ─────────────────────────────────────────────────
        matches = [self._score(p, criteria) for p in properties]
        matches.sort(key=lambda m: m.relevance_score, reverse=True)
        return matches[:limit]

    async def get_by_id(self, property_id: UUID) -> Property | None:
        result = await self._db.execute(
            select(Property).where(Property.id == property_id)
        )
        return result.scalar_one_or_none()

    async def list_available(self, limit: int = 50) -> list[Property]:
        result = await self._db.execute(
            select(Property)
            .where(Property.status == PropertyStatus.AVAILABLE)
            .order_by(Property.price_egp)
            .limit(limit)
        )
        return list(result.scalars().all())

    # ── Private: relevance scoring ────────────────────────────────────────────

    def _score(self, p: Property, c: MatchCriteria) -> PropertyMatch:
        score = 0.0
        reasons: list[str] = []

        # Budget: how close to the buyer's max (closer = higher score)
        if c.budget_max and p.price_egp <= c.budget_max:
            budget_ratio = p.price_egp / c.budget_max
            budget_score = 1.0 - abs(1.0 - budget_ratio) * 2
            score += max(0.0, budget_score) * 0.40
            reasons.append("within budget")
        elif c.budget_max:
            score += 0.10  # slightly over budget but within tolerance
            reasons.append("slightly over budget")

        # Area: exact match scores higher than partial
        if c.area:
            normalized = c.area.strip().lower()
            if normalized in p.area.lower():
                score += 0.35
                reasons.append("exact area match")
            elif p.area_aliases and normalized in p.area_aliases.lower():
                score += 0.25
                reasons.append("area alias match")

        # Immediate delivery
        if c.immediate_delivery_required and p.immediate_delivery:
            score += 0.15
            reasons.append("immediate delivery")

        # Property type match
        if c.property_type and p.property_type == c.property_type:
            score += 0.10
            reasons.append("type match")

        return PropertyMatch(
            property=p,
            relevance_score=min(1.0, score),
            match_reasons=reasons,
        )
