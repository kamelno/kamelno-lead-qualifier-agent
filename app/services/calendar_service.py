"""
Google Calendar Service — appointment booking.

Uses Google Calendar API v3 via service account (server-to-server auth).
No OAuth2 user flow needed — the agency's calendar is accessed via
a service account with domain-wide delegation.

Setup:
  1. Create a Google Cloud project
  2. Enable Calendar API
  3. Create a Service Account → download credentials JSON
  4. Share the agent's calendar with the service account email
  5. Set GOOGLE_SERVICE_ACCOUNT_JSON in .env

The service is a thin wrapper — all business logic (which slot to book,
how long appointments are) lives in the calling service (lead_service / routes).
"""

import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import httpx
import structlog

from app.core.config import get_settings

logger = structlog.get_logger(__name__)
settings = get_settings()

APPOINTMENT_DURATION_MINUTES = 60
SCOPES = ["https://www.googleapis.com/auth/calendar"]
CALENDAR_API_BASE = "https://www.googleapis.com/calendar/v3"


@dataclass
class AvailableSlot:
    start: datetime
    end: datetime

    def label(self) -> str:
        """Arabic-friendly slot label for WhatsApp reply."""
        days_ar = ["الإثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]
        day = days_ar[self.start.weekday()]
        return f"{day} {self.start.strftime('%d/%m')} الساعة {self.start.strftime('%I:%M %p')}"


@dataclass
class BookedAppointment:
    google_event_id: str
    start: datetime
    end: datetime
    meet_link: str | None
    calendar_link: str


class GoogleCalendarService:
    """
    Wraps Google Calendar API v3.
    Requires GOOGLE_SERVICE_ACCOUNT_JSON and GOOGLE_CALENDAR_ID in .env.

    If credentials are not configured, methods return graceful fallbacks
    so the rest of the system continues to work without Calendar integration.
    """

    def __init__(self) -> None:
        self._configured = bool(
            getattr(settings, "google_service_account_json", None)
            and getattr(settings, "google_calendar_id", None)
        )
        if not self._configured:
            logger.warning(
                "google_calendar_not_configured",
                detail="Set GOOGLE_SERVICE_ACCOUNT_JSON and GOOGLE_CALENDAR_ID to enable booking",
            )

    async def get_available_slots(
        self,
        from_dt: datetime,
        days_ahead: int = 5,
        slots_per_day: int = 3,
    ) -> list[AvailableSlot]:
        """
        Return available appointment slots in the next `days_ahead` business days.
        Uses Google Calendar freebusy API to check real availability.
        """
        if not self._configured:
            return self._mock_slots(from_dt, days_ahead, slots_per_day)

        try:
            token = await self._get_access_token()
            busy_periods = await self._fetch_busy_periods(token, from_dt, days_ahead)
            return self._compute_free_slots(from_dt, days_ahead, slots_per_day, busy_periods)
        except Exception as exc:
            logger.error("google_calendar_slots_error", error=str(exc))
            return self._mock_slots(from_dt, days_ahead, slots_per_day)

    async def book_appointment(
        self,
        slot: AvailableSlot,
        lead_id: uuid.UUID,
        buyer_name: str,
        buyer_phone: str,
        property_title: str | None = None,
        notes: str | None = None,
    ) -> BookedAppointment | None:
        """
        Create a Google Calendar event for the appointment.
        Returns None if booking fails (graceful degradation).
        """
        if not self._configured:
            return self._mock_booking(slot, lead_id)

        try:
            token = await self._get_access_token()
            event = await self._create_event(
                token=token,
                slot=slot,
                lead_id=lead_id,
                buyer_name=buyer_name,
                buyer_phone=buyer_phone,
                property_title=property_title,
                notes=notes,
            )
            return BookedAppointment(
                google_event_id=event["id"],
                start=slot.start,
                end=slot.end,
                meet_link=event.get("hangoutLink"),
                calendar_link=event.get("htmlLink", ""),
            )
        except Exception as exc:
            logger.error("google_calendar_booking_error", error=str(exc), lead_id=str(lead_id))
            return None

    # ── Private: Google API calls ─────────────────────────────────────────────

    async def _get_access_token(self) -> str:
        """Get short-lived access token from service account credentials."""
        import time
        import jwt  # PyJWT

        sa_json = json.loads(settings.google_service_account_json.get_secret_value())  # type: ignore[attr-defined]
        now = int(time.time())

        claim = {
            "iss": sa_json["client_email"],
            "scope": " ".join(SCOPES),
            "aud": "https://oauth2.googleapis.com/token",
            "iat": now,
            "exp": now + 3600,
        }
        signed = jwt.encode(claim, sa_json["private_key"], algorithm="RS256")

        async with httpx.AsyncClient() as client:
            resp = await client.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "grant_type": "urn:ietf:params:oauth2:grant-type:jwt-bearer",
                    "assertion": signed,
                },
                timeout=10,
            )
            resp.raise_for_status()
            return resp.json()["access_token"]

    async def _fetch_busy_periods(
        self, token: str, from_dt: datetime, days_ahead: int
    ) -> list[dict]:
        to_dt = from_dt + timedelta(days=days_ahead)
        async with httpx.AsyncClient() as client:
            resp = await client.post(
                f"{CALENDAR_API_BASE}/freeBusy",
                headers={"Authorization": f"Bearer {token}"},
                json={
                    "timeMin": from_dt.isoformat(),
                    "timeMax": to_dt.isoformat(),
                    "items": [{"id": settings.google_calendar_id}],  # type: ignore[attr-defined]
                },
                timeout=10,
            )
            resp.raise_for_status()
            data = resp.json()
            return data["calendars"].get(settings.google_calendar_id, {}).get("busy", [])  # type: ignore[attr-defined]

    async def _create_event(
        self,
        token: str,
        slot: AvailableSlot,
        lead_id: uuid.UUID,
        buyer_name: str,
        buyer_phone: str,
        property_title: str | None,
        notes: str | None,
    ) -> dict:
        description_parts = [
            f"Lead ID: {lead_id}",
            f"Buyer: {buyer_name}",
            f"Phone: {buyer_phone}",
        ]
        if property_title:
            description_parts.append(f"Property: {property_title}")
        if notes:
            description_parts.append(f"Notes: {notes}")

        async with httpx.AsyncClient() as client:
            resp = await client.post(
                f"{CALENDAR_API_BASE}/calendars/{settings.google_calendar_id}/events",  # type: ignore[attr-defined]
                headers={"Authorization": f"Bearer {token}"},
                json={
                    "summary": f"Property Viewing — {buyer_name}",
                    "description": "\n".join(description_parts),
                    "start": {"dateTime": slot.start.isoformat(), "timeZone": "Africa/Cairo"},
                    "end": {"dateTime": slot.end.isoformat(), "timeZone": "Africa/Cairo"},
                    "conferenceData": {"createRequest": {"requestId": str(uuid.uuid4())}},
                    "reminders": {
                        "useDefault": False,
                        "overrides": [
                            {"method": "email", "minutes": 60},
                            {"method": "popup", "minutes": 30},
                        ],
                    },
                },
                params={"conferenceDataVersion": 1},
                timeout=10,
            )
            resp.raise_for_status()
            return resp.json()

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _compute_free_slots(
        self,
        from_dt: datetime,
        days_ahead: int,
        slots_per_day: int,
        busy: list[dict],
    ) -> list[AvailableSlot]:
        """Compute free slots by subtracting busy periods from working hours."""
        busy_ranges = [
            (
                datetime.fromisoformat(b["start"]).replace(tzinfo=timezone.utc),
                datetime.fromisoformat(b["end"]).replace(tzinfo=timezone.utc),
            )
            for b in busy
        ]

        slots: list[AvailableSlot] = []
        candidate = from_dt.replace(hour=10, minute=0, second=0, microsecond=0)

        for _ in range(days_ahead):
            if candidate.weekday() == 4:  # skip Friday (Egypt weekend)
                candidate += timedelta(days=1)
                continue

            day_slots = 0
            for hour in [10, 12, 14, 16]:
                if day_slots >= slots_per_day:
                    break
                start = candidate.replace(hour=hour)
                end = start + timedelta(minutes=APPOINTMENT_DURATION_MINUTES)
                is_busy = any(s <= start < e or s < end <= e for s, e in busy_ranges)
                if not is_busy:
                    slots.append(AvailableSlot(start=start, end=end))
                    day_slots += 1

            candidate += timedelta(days=1)

        return slots

    def _mock_slots(
        self, from_dt: datetime, days_ahead: int, slots_per_day: int
    ) -> list[AvailableSlot]:
        """Return mock slots when Google Calendar is not configured."""
        slots = []
        candidate = from_dt + timedelta(days=1)
        candidate = candidate.replace(hour=10, minute=0, second=0, microsecond=0)
        for _ in range(min(days_ahead, 3)):
            if candidate.weekday() != 4:
                slots.append(AvailableSlot(
                    start=candidate,
                    end=candidate + timedelta(minutes=APPOINTMENT_DURATION_MINUTES),
                ))
            candidate += timedelta(days=1)
        return slots[:slots_per_day]

    def _mock_booking(self, slot: AvailableSlot, lead_id: uuid.UUID) -> BookedAppointment:
        """Return a mock booking when Google Calendar is not configured."""
        return BookedAppointment(
            google_event_id=f"mock-{lead_id}",
            start=slot.start,
            end=slot.end,
            meet_link=None,
            calendar_link=f"https://calendar.google.com/calendar/mock/{lead_id}",
        )
