"""
CRM Write-back Service — HubSpot (or Pipedrive via same interface).

Triggered after every HOT classification to upsert a contact and deal.
Uses the HubSpot v3 CRM API.

Design:
  - Fire-and-forget: CRM failure never blocks the lead response
  - Idempotent: upsert by sender_id (email or phone) — no duplicates
  - Graceful degradation: if HUBSPOT_API_KEY not set, logs and returns None

To swap to Pipedrive: implement the same interface with Pipedrive API calls.
"""

import structlog
import httpx

from app.core.config import get_settings
from app.models.enums import LeadCategory
from app.schemas.lead import LeadIngestResponse

logger = structlog.get_logger(__name__)
settings = get_settings()

HUBSPOT_API_BASE = "https://api.hubapi.com/crm/v3"


class HubSpotService:
    """
    Writes hot leads to HubSpot CRM as contacts + deals.
    Requires HUBSPOT_API_KEY in .env.

    If not configured: logs a warning and returns None gracefully.
    The main lead flow is never blocked by CRM failures.
    """

    def __init__(self) -> None:
        self._api_key = getattr(settings, "hubspot_api_key", None)
        self._configured = bool(self._api_key)
        if not self._configured:
            logger.warning(
                "hubspot_not_configured",
                detail="Set HUBSPOT_API_KEY to enable CRM write-back",
            )

    async def sync_hot_lead(
        self,
        response: LeadIngestResponse,
        sender_name: str | None = None,
        phone: str | None = None,
        email: str | None = None,
    ) -> str | None:
        """
        Upsert contact + deal in HubSpot for a HOT lead.

        Returns the HubSpot contact ID on success, None on skip/failure.
        Never raises — CRM failure is logged and swallowed.
        """
        if response.category != LeadCategory.HOT:
            return None  # only sync hot leads

        if not self._configured:
            logger.info(
                "hubspot_sync_skipped",
                lead_id=str(response.lead_id),
                reason="not_configured",
            )
            return None

        try:
            contact_id = await self._upsert_contact(
                lead_id=str(response.lead_id),
                sender_name=sender_name,
                phone=phone,
                email=email,
                score=response.score,
                extracted=response.extracted,
            )
            await self._create_deal(
                contact_id=contact_id,
                lead_id=str(response.lead_id),
                score=response.score,
                extracted=response.extracted,
            )
            logger.info(
                "hubspot_sync_success",
                lead_id=str(response.lead_id),
                contact_id=contact_id,
            )
            return contact_id

        except Exception as exc:
            logger.error(
                "hubspot_sync_error",
                lead_id=str(response.lead_id),
                error=str(exc),
            )
            return None

    # ── Private: HubSpot API calls ────────────────────────────────────────────

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._api_key.get_secret_value()}",  # type: ignore[union-attr]
            "Content-Type": "application/json",
        }

    async def _upsert_contact(
        self,
        lead_id: str,
        sender_name: str | None,
        phone: str | None,
        email: str | None,
        score: int,
        extracted: object,
    ) -> str:
        """Create or update a HubSpot contact. Returns the contact ID."""
        properties: dict[str, str] = {
            "lead_qualifier_id": lead_id,
            "lead_score": str(score),
            "lead_category": "hot",
        }
        if sender_name:
            parts = sender_name.strip().split(" ", 1)
            properties["firstname"] = parts[0]
            if len(parts) > 1:
                properties["lastname"] = parts[1]
        if phone:
            properties["phone"] = phone
        if email:
            properties["email"] = email
        if hasattr(extracted, "area") and extracted.area:  # type: ignore[union-attr]
            properties["city"] = extracted.area  # type: ignore[union-attr]
        if hasattr(extracted, "budget_max") and extracted.budget_max:  # type: ignore[union-attr]
            properties["budget_egp"] = str(extracted.budget_max)  # type: ignore[union-attr]

        async with httpx.AsyncClient() as client:
            # Try to find existing contact by phone or email
            search_value = email or phone
            if search_value:
                search_resp = await client.post(
                    f"{HUBSPOT_API_BASE}/objects/contacts/search",
                    headers=self._headers(),
                    json={
                        "filterGroups": [{
                            "filters": [{
                                "propertyName": "email" if email else "phone",
                                "operator": "EQ",
                                "value": search_value,
                            }]
                        }],
                        "limit": 1,
                    },
                    timeout=10,
                )
                if search_resp.status_code == 200:
                    results = search_resp.json().get("results", [])
                    if results:
                        # Update existing
                        contact_id = results[0]["id"]
                        await client.patch(
                            f"{HUBSPOT_API_BASE}/objects/contacts/{contact_id}",
                            headers=self._headers(),
                            json={"properties": properties},
                            timeout=10,
                        )
                        return contact_id

            # Create new
            resp = await client.post(
                f"{HUBSPOT_API_BASE}/objects/contacts",
                headers=self._headers(),
                json={"properties": properties},
                timeout=10,
            )
            resp.raise_for_status()
            return resp.json()["id"]

    async def _create_deal(
        self,
        contact_id: str,
        lead_id: str,
        score: int,
        extracted: object,
    ) -> str:
        """Create a HubSpot deal linked to the contact. Returns deal ID."""
        area = getattr(extracted, "area", None) or ""
        budget = getattr(extracted, "budget_max", None)

        deal_name = f"Lead #{lead_id[:8]} — {area or 'Real Estate'}"

        properties: dict[str, str | int] = {
            "dealname": deal_name,
            "dealstage": "appointmentscheduled",
            "pipeline": "default",
            "lead_qualifier_score": score,
            "lead_qualifier_id": lead_id,
        }
        if budget:
            properties["amount"] = budget

        async with httpx.AsyncClient() as client:
            resp = await client.post(
                f"{HUBSPOT_API_BASE}/objects/deals",
                headers=self._headers(),
                json={
                    "properties": properties,
                    "associations": [{
                        "to": {"id": contact_id},
                        "types": [{"associationCategory": "HUBSPOT_DEFINED", "associationTypeId": 3}],
                    }],
                },
                timeout=10,
            )
            resp.raise_for_status()
            return resp.json()["id"]
