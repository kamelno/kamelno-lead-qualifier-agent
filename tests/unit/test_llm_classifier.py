"""
Unit tests for the LLM classifier service.

The actual Anthropic and Gemini API calls are mocked — these tests verify:
  - Response parsing and Pydantic validation (shared _parse_llm_json)
  - Fallback behavior on API failure
  - Message/content history building for each provider
  - JSON cleaning (stripping markdown fences)
  - Provider factory (build_classifier) routes to correct implementation
  - GeminiClassifier — instantiation, content building, response parsing
  - Error handling: missing key, invalid JSON, schema failure
"""

import json

import pytest

from app.models.enums import LeadCategory, LeadIntent, UrgencyLevel
from app.schemas.llm import LLMClassifierOutput, LLMExtracted
from app.services.llm_classifier import (
    AnthropicClassifier,
    GeminiClassifier,
    LLMClassifier,
    _parse_llm_json,
    build_classifier,
    get_fallback_output,
)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _valid_llm_json(
    category: str = "hot",
    score: int = 82,
    intent: str = "buy",
    area: str | None = "التجمع",
    budget_max: int | None = 3_000_000,
    urgency: str = "high",
) -> str:
    return json.dumps({
        "category": category,
        "score": score,
        "intent": intent,
        "extracted": {
            "budget_min": None,
            "budget_max": budget_max,
            "area": area,
            "unit_type": None,
            "urgency": urgency,
        },
        "reasoning": "Buyer specifies budget and area with high urgency.",
        "needs_clarification": False,
        "handoff_recommended": True,
    })


def _make_fake_settings(
    provider: str = "anthropic",
    anthropic_key: str | None = "sk-ant-fake",
    gemini_key: str | None = "fake-gemini-key",
) -> object:
    """Build a minimal Settings-like object for testing without .env loading."""
    from unittest.mock import MagicMock
    from pydantic import SecretStr

    s = MagicMock()
    s.llm_provider = provider
    s.llm_model = "claude-sonnet-4-6"
    s.gemini_model = "gemini-2.0-flash"
    s.llm_max_tokens = 1000
    s.llm_temperature = 0.1
    s.conversation_history_limit = 5
    s.anthropic_api_key = SecretStr(anthropic_key) if anthropic_key else None
    s.gemini_api_key = SecretStr(gemini_key) if gemini_key else None
    return s


# ── _parse_llm_json (shared parser) ──────────────────────────────────────────

def test_parse_valid_json() -> None:
    result = _parse_llm_json(_valid_llm_json())
    assert isinstance(result, LLMClassifierOutput)
    assert result.category == LeadCategory.HOT
    assert result.score == 82
    assert result.extracted.area == "التجمع"
    assert result.extracted.budget_max == 3_000_000
    assert result.extracted.urgency == UrgencyLevel.HIGH


def test_parse_strips_markdown_fences() -> None:
    """LLM sometimes wraps JSON in ```json despite instructions."""
    wrapped = f"```json\n{_valid_llm_json()}\n```"
    result = _parse_llm_json(wrapped)
    assert result.category == LeadCategory.HOT


def test_parse_invalid_json_raises() -> None:
    with pytest.raises(ValueError, match="invalid JSON"):
        _parse_llm_json("not json at all")


def test_parse_invalid_enum_raises() -> None:
    """Unknown category value should fail Pydantic validation."""
    bad_json = _valid_llm_json(category="super_hot")  # not a valid LeadCategory
    with pytest.raises(ValueError, match="schema validation"):
        _parse_llm_json(bad_json)


def test_parse_score_out_of_range_raises() -> None:
    bad_json = _valid_llm_json(score=150)  # > 100
    with pytest.raises(ValueError, match="schema validation"):
        _parse_llm_json(bad_json)


def test_parse_cold_with_nulls() -> None:
    """Cold leads may have all extracted fields as null."""
    result = _parse_llm_json(
        _valid_llm_json(category="cold", score=10, area=None, budget_max=None, urgency="none")
    )
    assert result.category == LeadCategory.COLD
    assert result.extracted.area is None
    assert result.extracted.budget_max is None


# ── AnthropicClassifier — _parse_response (delegates to shared parser) ────────

def test_anthropic_parse_response_valid() -> None:
    """AnthropicClassifier._parse_response wraps _parse_llm_json."""
    classifier = AnthropicClassifier.__new__(AnthropicClassifier)
    result = classifier._parse_response(_valid_llm_json())
    assert result.category == LeadCategory.HOT


def test_anthropic_parse_response_invalid_json_raises() -> None:
    classifier = AnthropicClassifier.__new__(AnthropicClassifier)
    with pytest.raises(ValueError, match="invalid JSON"):
        classifier._parse_response("bad json")


# ── AnthropicClassifier — _build_messages ─────────────────────────────────────

def _make_anthropic_classifier_no_init() -> AnthropicClassifier:
    """Create AnthropicClassifier bypassing __init__ (no real API client needed)."""
    c = AnthropicClassifier.__new__(AnthropicClassifier)
    c._settings = _make_fake_settings()  # type: ignore[assignment]
    return c


def test_build_messages_no_history() -> None:
    classifier = _make_anthropic_classifier_no_init()
    messages = classifier._build_messages("Hello", [])
    assert messages == [{"role": "user", "content": "Hello"}]


def test_build_messages_with_history() -> None:
    classifier = _make_anthropic_classifier_no_init()
    history = [
        {"role": "user", "content": "First message"},
        {"role": "assistant", "content": "First reply"},
    ]
    messages = classifier._build_messages("Second message", history)
    assert len(messages) == 3
    assert messages[-1] == {"role": "user", "content": "Second message"}


def test_build_messages_history_truncated_to_limit() -> None:
    """History is truncated to CONVERSATION_HISTORY_LIMIT."""
    classifier = _make_anthropic_classifier_no_init()
    # 10 history items — should be truncated to config limit (default 5)
    history = [{"role": "user", "content": f"msg {i}"} for i in range(10)]
    messages = classifier._build_messages("current", history)
    # 5 history + 1 current = 6
    assert len(messages) == 6


# ── AnthropicClassifier — missing key validation ───────────────────────────────

def test_anthropic_classifier_raises_if_key_missing() -> None:
    """ValueError raised immediately if ANTHROPIC_API_KEY is None."""
    fake = _make_fake_settings(anthropic_key=None)
    with pytest.raises(ValueError, match="ANTHROPIC_API_KEY"):
        AnthropicClassifier(settings=fake)  # type: ignore[arg-type]


# ── GeminiClassifier — _build_contents ────────────────────────────────────────

def _make_gemini_classifier_no_init() -> GeminiClassifier:
    """Create GeminiClassifier bypassing __init__ (no real google-genai client)."""
    c = GeminiClassifier.__new__(GeminiClassifier)
    c._settings = _make_fake_settings(provider="gemini")  # type: ignore[assignment]
    return c


def test_gemini_build_contents_no_history() -> None:
    """Current message is the only content when history is empty."""
    classifier = _make_gemini_classifier_no_init()
    contents = classifier._build_contents("مرحبا", [])
    assert contents == [{"role": "user", "parts": "مرحبا"}]


def test_gemini_build_contents_with_history() -> None:
    """History roles are mapped: 'assistant' → 'model'."""
    classifier = _make_gemini_classifier_no_init()
    history = [
        {"role": "user", "content": "First message"},
        {"role": "assistant", "content": "Bot reply"},
    ]
    contents = classifier._build_contents("New message", history)
    assert len(contents) == 3
    assert contents[0] == {"role": "user", "parts": "First message"}
    assert contents[1] == {"role": "model", "parts": "Bot reply"}
    assert contents[2] == {"role": "user", "parts": "New message"}


def test_gemini_build_contents_history_truncated() -> None:
    """History is truncated to conversation_history_limit."""
    classifier = _make_gemini_classifier_no_init()
    history = [{"role": "user", "content": f"msg {i}"} for i in range(10)]
    contents = classifier._build_contents("current", history)
    # 5 history + 1 current = 6
    assert len(contents) == 6


def test_gemini_parse_response_valid() -> None:
    """GeminiClassifier._parse_response delegates to shared parser."""
    classifier = _make_gemini_classifier_no_init()
    result = classifier._parse_response(_valid_llm_json())
    assert result.category == LeadCategory.HOT
    assert result.score == 82


def test_gemini_parse_response_invalid_json_raises() -> None:
    classifier = _make_gemini_classifier_no_init()
    with pytest.raises(ValueError, match="invalid JSON"):
        classifier._parse_response("{not valid json}")


def test_gemini_classifier_raises_if_key_missing() -> None:
    """ValueError raised immediately if GEMINI_API_KEY is None."""
    fake = _make_fake_settings(provider="gemini", gemini_key=None)
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        GeminiClassifier(settings=fake)  # type: ignore[arg-type]


# ── GeminiClassifier — classify() with mocked async client ────────────────────

@pytest.mark.asyncio
async def test_gemini_classify_calls_api_and_parses() -> None:
    """
    classify() calls the async Gemini API and returns parsed output.
    The API client and its async generate_content method are fully mocked —
    no real network call or API key is needed.
    """
    from unittest.mock import AsyncMock, MagicMock, patch

    classifier = _make_gemini_classifier_no_init()

    # Build a mock that returns valid JSON when generate_content is called
    mock_response = MagicMock()
    mock_response.text = _valid_llm_json(category="warm", score=55)

    mock_aio = MagicMock()
    mock_aio.models.generate_content = AsyncMock(return_value=mock_response)

    mock_client = MagicMock()
    mock_client.aio = mock_aio

    classifier._client = mock_client  # type: ignore[assignment]

    # Also need _genai_types for the config object
    mock_types = MagicMock()
    mock_types.GenerateContentConfig.return_value = MagicMock()
    classifier._genai_types = mock_types  # type: ignore[assignment]

    output, latency_ms = await classifier.classify(
        message="عندي 2 مليون وعايز المعادي",
        history=[],
    )

    assert output.category == LeadCategory.WARM
    assert output.score == 55
    assert latency_ms >= 0
    mock_aio.models.generate_content.assert_awaited_once()


@pytest.mark.asyncio
async def test_gemini_classify_raises_on_api_error() -> None:
    """
    If the Gemini API raises an exception, it propagates after retries.
    We patch tenacity stop_after_attempt to 1 to keep the test fast.
    """
    from unittest.mock import AsyncMock, MagicMock

    classifier = _make_gemini_classifier_no_init()

    mock_aio = MagicMock()
    mock_aio.models.generate_content = AsyncMock(
        side_effect=RuntimeError("quota exceeded")
    )
    mock_client = MagicMock()
    mock_client.aio = mock_aio
    classifier._client = mock_client  # type: ignore[assignment]

    mock_types = MagicMock()
    mock_types.GenerateContentConfig.return_value = MagicMock()
    classifier._genai_types = mock_types  # type: ignore[assignment]

    # Override retry decorator: wrap _call_with_retry to not retry in tests
    original = classifier._call_with_retry
    async def no_retry(contents):  # type: ignore[no-untyped-def]
        return await mock_aio.models.generate_content(model="x", contents=contents, config=None)
    classifier._call_with_retry = no_retry  # type: ignore[method-assign]

    with pytest.raises(RuntimeError, match="quota exceeded"):
        await classifier.classify("test", [])


# ── build_classifier factory ──────────────────────────────────────────────────

def test_build_classifier_returns_anthropic_by_default() -> None:
    """build_classifier routes to AnthropicClassifier when provider is 'anthropic'."""
    fake = _make_fake_settings(provider="anthropic")
    from unittest.mock import patch
    with patch(
        "app.services.llm_classifier.AnthropicClassifier.__init__",
        return_value=None,
    ) as mock_init:
        result = build_classifier(settings=fake)  # type: ignore[arg-type]
        assert isinstance(result, AnthropicClassifier)
        mock_init.assert_called_once_with(settings=fake)


def test_build_classifier_returns_gemini_when_configured() -> None:
    fake = _make_fake_settings(provider="gemini")
    from unittest.mock import patch
    with patch(
        "app.services.llm_classifier.GeminiClassifier.__init__",
        return_value=None,
    ) as mock_init:
        result = build_classifier(settings=fake)  # type: ignore[arg-type]
        assert isinstance(result, GeminiClassifier)
        mock_init.assert_called_once_with(settings=fake)


# ── LLMClassifier protocol check ──────────────────────────────────────────────

def test_mock_classifier_satisfies_protocol() -> None:
    """MockClassifier from conftest satisfies the LLMClassifier protocol."""
    from tests.conftest import MockClassifier
    assert isinstance(MockClassifier(), LLMClassifier)


# ── Fallback output ───────────────────────────────────────────────────────────

def test_fallback_output_is_cold() -> None:
    output = get_fallback_output()
    assert output.category == LeadCategory.COLD
    assert output.score == 0
    assert output.handoff_recommended is False
    assert output.needs_clarification is True


def test_fallback_output_is_valid_schema() -> None:
    """Fallback must be a valid LLMClassifierOutput (Pydantic passes)."""
    output = get_fallback_output()
    assert isinstance(output, LLMClassifierOutput)
