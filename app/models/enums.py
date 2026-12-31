"""
Shared enums for ORM models and Pydantic schemas.
Defined once here — imported everywhere else.
"""

import enum


class LeadCategory(str, enum.Enum):
    HOT = "hot"
    WARM = "warm"
    COLD = "cold"
    JUNK = "junk"


class LeadSource(str, enum.Enum):
    WEB_FORM = "web_form"
    WHATSAPP = "whatsapp"
    EMAIL = "email"


class LeadStatus(str, enum.Enum):
    NEW = "new"
    REPLIED = "replied"
    HANDOFF = "handoff"
    CLOSED = "closed"


class UrgencyLevel(str, enum.Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    NONE = "none"


class MessageDirection(str, enum.Enum):
    INBOUND = "inbound"
    OUTBOUND = "outbound"


class LeadIntent(str, enum.Enum):
    BUY = "buy"
    INQUIRE = "inquire"
    INVEST = "invest"
    SPAM = "spam"
    UNCLEAR = "unclear"


# ── V2 Enums ──────────────────────────────────────────────────────────────────

class PropertyType(str, enum.Enum):
    APARTMENT = "apartment"
    VILLA = "villa"
    DUPLEX = "duplex"
    TOWNHOUSE = "townhouse"
    STUDIO = "studio"
    PENTHOUSE = "penthouse"


class PropertyStatus(str, enum.Enum):
    AVAILABLE = "available"
    RESERVED = "reserved"
    SOLD = "sold"


class ConversationState(str, enum.Enum):
    """State machine for WhatsApp multi-turn conversations."""
    GREETING = "greeting"               # initial contact
    COLLECTING_BUDGET = "collecting_budget"
    COLLECTING_AREA = "collecting_area"
    COLLECTING_UNIT_TYPE = "collecting_unit_type"
    MATCHING = "matching"               # requirements complete, showing properties
    BOOKING = "booking"                 # buyer chose a property, booking appointment
    CONFIRMED = "confirmed"             # appointment booked
    HANDOFF = "handoff"                 # passed to human agent
    CLOSED = "closed"                   # conversation ended


class AppointmentStatus(str, enum.Enum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"
    COMPLETED = "completed"


class ReactivationReason(str, enum.Enum):
    NO_RESPONSE_24H = "no_response_24h"
    NO_RESPONSE_72H = "no_response_72h"
    WARM_GONE_COLD = "warm_gone_cold"
    MANUAL = "manual"
