"""
Pytest fixtures shared across all test modules.

Key fixtures:
  - db_session: async DB session using an in-memory SQLite (for speed)
  - mock_classifier: returns predictable LLM output without API calls
  - test_client: async httpx client for endpoint tests
"""

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.session import get_db
from app.main import create_app
from app.models.lead import Base
from app.models.enums import LeadCategory, LeadIntent, UrgencyLevel
from app.schemas.llm import LLMClassifierOutput, LLMExtracted

# ── Test DB (SQLite async — no Docker needed for tests) ───────────────────────

TEST_DATABASE_URL = "sqlite+aiosqlite:///:memory:"


@pytest_asyncio.fixture(scope="function")
async def db_engine():
    engine = create_async_engine(TEST_DATABASE_URL, echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest_asyncio.fixture(scope="function")
async def db_session(db_engine):
    session_factory = async_sessionmaker(
        bind=db_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
    async with session_factory() as session:
        yield session
        await session.rollback()


# ── Mock LLM classifier ───────────────────────────────────────────────────────

class MockClassifier:
    """
    Deterministic mock — returns HOT classification by default.
    Tests can override output by setting .next_output before calling classify().
    """

    def __init__(self) -> None:
        self.next_output: LLMClassifierOutput = _make_hot_output()
        self.call_count: int = 0

    async def classify(
        self,
        message: str,
        history: list[dict],
    ) -> tuple[LLMClassifierOutput, int]:
        self.call_count += 1
        return self.next_output, 42  # 42ms fake latency


@pytest.fixture
def mock_classifier():
    return MockClassifier()


# ── Test app + HTTP client ────────────────────────────────────────────────────

@pytest_asyncio.fixture
async def test_client(db_session, mock_classifier, monkeypatch):
    """
    Full async HTTP client with:
      - DB dependency overridden → uses test SQLite session
      - API key set to "test-key" (cache-cleared so require_api_key sees it)
      - LLM classifier mocked (no real API calls)
    """
    # ── Patch env vars BEFORE clearing the lru_cache ─────────────────────────
    # get_settings() is an lru_cache singleton.  It gets primed at import time
    # (lead_service.py builds LeadService() at module level, which calls
    # build_classifier() → get_settings()).  By the time conftest runs,
    # the cache already holds the real API key from .env.
    # Clearing the cache here forces a fresh Settings() build from our
    # patched environment so require_api_key() sees "test-key".
    #
    # NOTE: We do NOT override DATABASE_URL — pydantic validates it as
    # PostgresDsn and rejects the SQLite URL.  The real postgres URL from
    # .env is used for Settings validation only; the actual DB session is
    # replaced by the override_get_db dependency below, so no postgres
    # connection is ever made during tests.
    monkeypatch.setenv("API_KEY", "test-key")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-fake-for-tests-only")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-gemini-key-for-tests-only")
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")

    from app.core.config import get_settings
    get_settings.cache_clear()

    app = create_app()

    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db

    # Inject mock classifier into lead_service so no real API calls happen
    from app.services import lead_service as ls_module
    ls_module.lead_service._classifier = mock_classifier

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"X-API-Key": "test-key"},
    ) as client:
        yield client

    # Restore settings cache so other imports aren't affected
    get_settings.cache_clear()



# ── Sample data factories ─────────────────────────────────────────────────────

def make_ingest_payload(
    sender_id: str = "201012345678",
    source: str = "whatsapp",
    raw_text: str = "عندي 3 مليون وعايز شقة في التجمع، تسليم فوري",
    sender_name: str = "Ahmed Hassan",
) -> dict:
    return {
        "sender_id": sender_id,
        "source": source,
        "raw_text": raw_text,
        "timestamp": "2026-08-15T10:30:00Z",
        "metadata": {
            "sender_name": sender_name,
            "channel_message_id": "wamid.test123",
        },
    }


def _make_hot_output() -> LLMClassifierOutput:
    return LLMClassifierOutput(
        category=LeadCategory.HOT,
        score=85,
        intent=LeadIntent.BUY,
        extracted=LLMExtracted(
            budget_max=3_000_000,
            area="التجمع الخامس",
            urgency=UrgencyLevel.HIGH,
        ),
        reasoning="Buyer has specific budget, area, and high urgency.",
        needs_clarification=False,
        handoff_recommended=True,
    )


def make_cold_output() -> LLMClassifierOutput:
    return LLMClassifierOutput(
        category=LeadCategory.COLD,
        score=15,
        intent=LeadIntent.INQUIRE,
        extracted=LLMExtracted(urgency=UrgencyLevel.NONE),
        reasoning="Vague inquiry, no specifics provided.",
        needs_clarification=True,
        handoff_recommended=False,
    )


def make_junk_output() -> LLMClassifierOutput:
    return LLMClassifierOutput(
        category=LeadCategory.JUNK,
        score=0,
        intent=LeadIntent.SPAM,
        extracted=LLMExtracted(urgency=UrgencyLevel.NONE),
        reasoning="Spam message.",
        needs_clarification=False,
        handoff_recommended=False,
    )
