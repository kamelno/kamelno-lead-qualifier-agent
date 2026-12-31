"""
Property ORM model.

Stores the internal property catalog used for matching.
Data source is this PostgreSQL table — but the matching engine
only talks to PropertyRepository (Protocol), so swapping to an
external API requires zero changes to business logic.
"""

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.lead import Base
from app.models.enums import PropertyStatus, PropertyType


class Property(Base):
    """
    One row per available property unit.
    Seeded with sample data — in production, synced from external CRM/API.
    """

    __tablename__ = "properties"

    id: Mapped[uuid.UUID] = mapped_column(
        "id",
        primary_key=True,
        default=uuid.uuid4,
    )

    # ── Identity ──────────────────────────────────────────────────────────────
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    external_id: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        unique=True,
        comment="ID in external CRM/API — null for internally-seeded records",
    )

    # ── Location ──────────────────────────────────────────────────────────────
    area: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        index=True,
        comment="Primary area name — normalized (e.g. 'التجمع الخامس')",
    )
    area_aliases: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
        comment="Comma-separated alternative names for matching (e.g. 'New Cairo,Fifth Settlement')",
    )
    compound: Mapped[str | None] = mapped_column(String(255), nullable=True)
    district: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # ── Unit specs ────────────────────────────────────────────────────────────
    property_type: Mapped[PropertyType] = mapped_column(
        String(50),
        nullable=False,
        index=True,
    )
    bedrooms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    bathrooms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    area_sqm: Mapped[int | None] = mapped_column(
        Integer, nullable=True, comment="Floor area in square meters"
    )
    floor: Mapped[int | None] = mapped_column(Integer, nullable=True)
    has_garden: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    has_pool: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # ── Pricing ───────────────────────────────────────────────────────────────
    price_egp: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        index=True,
        comment="Price in EGP",
    )
    price_negotiable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    down_payment_egp: Mapped[int | None] = mapped_column(BigInteger, nullable=True)

    # ── Availability ──────────────────────────────────────────────────────────
    status: Mapped[PropertyStatus] = mapped_column(
        String(20),
        nullable=False,
        default=PropertyStatus.AVAILABLE,
        index=True,
    )
    delivery_date: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
        comment="e.g. 'Q4 2026', 'immediate', 'تسليم فوري'",
    )
    immediate_delivery: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, index=True
    )

    # ── Timestamps ────────────────────────────────────────────────────────────
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    def __repr__(self) -> str:
        return (
            f"<Property id={self.id} type={self.property_type} "
            f"area={self.area} price={self.price_egp:,}>"
        )
