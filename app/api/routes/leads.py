"""
Leads API routes.

POST /api/v1/leads/ingest   — main entry point (called by n8n)
GET  /api/v1/leads/         — list leads with filters
GET  /api/v1/leads/{id}     — single lead detail
GET  /api/v1/leads/{id}/messages — conversation history
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, require_api_key
from app.models.lead import Lead, Message, ScoringEvent
from app.models.enums import LeadCategory, LeadSource
from app.schemas.lead import (
    ConversationHistoryResponse,
    ExtractedRequirements,
    LeadDetail,
    LeadIngestRequest,
    LeadIngestResponse,
    LeadListItem,
    LeadListResponse,
    MessageDetail,
)
from app.services.lead_service import lead_service

router = APIRouter(prefix="/leads", tags=["leads"])


# ── POST /leads/ingest ────────────────────────────────────────────────────────

@router.post(
    "/ingest",
    response_model=LeadIngestResponse,
    status_code=status.HTTP_200_OK,
    summary="Ingest a new lead message",
    description=(
        "Main entry point. Called by n8n after normalizing a message from any channel. "
        "Runs injection check → LLM classification → scoring → DB write → reply generation."
    ),
)
async def ingest_lead(
    payload: LeadIngestRequest,
    db: AsyncSession = Depends(get_db),
    _: str = Depends(require_api_key),
) -> LeadIngestResponse:
    return await lead_service.ingest(db=db, payload=payload)


# ── GET /leads/ ───────────────────────────────────────────────────────────────

@router.get(
    "/",
    response_model=LeadListResponse,
    summary="List leads",
)
async def list_leads(
    category: LeadCategory | None = Query(default=None),
    source: LeadSource | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    _: str = Depends(require_api_key),
) -> LeadListResponse:
    query = select(Lead).order_by(Lead.created_at.desc())

    if category:
        query = query.where(Lead.category == category)
    if source:
        query = query.where(Lead.source == source)

    # Total count
    count_result = await db.execute(
        select(func.count()).select_from(query.subquery())
    )
    total = count_result.scalar_one()

    # Paginated results
    offset = (page - 1) * page_size
    result = await db.execute(query.offset(offset).limit(page_size))
    leads = result.scalars().all()

    return LeadListResponse(
        items=[LeadListItem.model_validate(lead) for lead in leads],
        total=total,
        page=page,
        page_size=page_size,
    )


# ── GET /leads/{lead_id} ──────────────────────────────────────────────────────

@router.get(
    "/{lead_id}",
    response_model=LeadDetail,
    summary="Get lead detail",
)
async def get_lead(
    lead_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _: str = Depends(require_api_key),
) -> LeadDetail:
    result = await db.execute(select(Lead).where(Lead.id == lead_id))
    lead = result.scalar_one_or_none()

    if not lead:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Lead {lead_id} not found",
        )

    # Count scoring events
    count_result = await db.execute(
        select(func.count(ScoringEvent.id)).where(ScoringEvent.lead_id == lead_id)
    )
    events_count = count_result.scalar_one()

    return LeadDetail(
        id=lead.id,
        sender_id=lead.sender_id,
        source=lead.source,
        category=lead.category,
        score=lead.score,
        status=lead.status,
        intent=lead.intent,
        extracted=ExtractedRequirements(
            budget_min=lead.extracted_budget_min,
            budget_max=lead.extracted_budget_max,
            area=lead.extracted_area,
            unit_type=lead.extracted_unit_type,
            urgency=lead.extracted_urgency,
        ),
        handoff_sent=lead.handoff_sent,
        injection_attempted=lead.injection_attempted,
        created_at=lead.created_at,
        updated_at=lead.updated_at,
        scoring_events_count=events_count,
    )


# ── GET /leads/{lead_id}/messages ─────────────────────────────────────────────

@router.get(
    "/{lead_id}/messages",
    response_model=ConversationHistoryResponse,
    summary="Get conversation history for a lead",
)
async def get_lead_messages(
    lead_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _: str = Depends(require_api_key),
) -> ConversationHistoryResponse:
    # Verify lead exists
    lead_result = await db.execute(select(Lead.id).where(Lead.id == lead_id))
    if not lead_result.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Lead {lead_id} not found",
        )

    result = await db.execute(
        select(Message)
        .where(Message.lead_id == lead_id)
        .order_by(Message.created_at.asc())
    )
    messages = result.scalars().all()

    return ConversationHistoryResponse(
        lead_id=lead_id,
        messages=[MessageDetail.model_validate(m) for m in messages],
        total=len(messages),
    )
