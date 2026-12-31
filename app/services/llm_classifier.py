"""
LLM Classifier Service.

Sends the lead message (+ conversation history) to the configured LLM,
parses the response, and returns a validated LLMClassifierOutput.

Design decisions:
  - System prompt loaded from file — not hardcoded in Python
  - LLM provider abstracted behind a protocol — swappable without touching routes
  - Provider selected via LLM_PROVIDER env var (anthropic | gemini)
  - Retry with exponential backoff on transient errors
  - Pydantic validation of LLM output — bad JSON → fallback, not crash
  - Latency measured and returned for observability
"""

import json
import time
from pathlib import Path
from typing import Protocol, runtime_checkable

import structlog
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.core.config import Settings, get_settings
from app.schemas.llm import LLMClassifierOutput

logger = structlog.get_logger(__name__)

# System prompt loaded once at module import — not on every request
_SYSTEM_PROMPT_PATH = Path(__file__).parent / "prompts" / "classifier_system.txt"
_SYSTEM_PROMPT: str = _SYSTEM_PROMPT_PATH.read_text(encoding="utf-8")


# ── Protocol (interface) ──────────────────────────────────────────────────────

@runtime_checkable
class LLMClassifier(Protocol):
    """
    Protocol for any LLM classifier implementation.
    Concrete implementations: AnthropicClassifier, GeminiClassifier,
    and MockClassifier (used in tests).
    """

    async def classify(
        self,
        message: str,
        history: list[dict[str, str]],
    ) -> tuple[LLMClassifierOutput, int]:
        """
        Classify a lead message.

        Args:
            message: The current inbound message text.
            history: Prior messages [{role, content}, ...] in chronological order.

        Returns:
            (LLMClassifierOutput, latency_ms)
        """
        ...


# ── Anthropic (Claude) implementation ─────────────────────────────────────────

class AnthropicClassifier:
    """
    Concrete LLM classifier using Anthropic Claude.
    Retry on transient errors, Pydantic validation of output.
    """

    def __init__(self, settings: Settings | None = None) -> None:
        from anthropic import AsyncAnthropic

        cfg = settings or get_settings()
        if cfg.anthropic_api_key is None:
            raise ValueError(
                "ANTHROPIC_API_KEY is not set. "
                "Either set it in .env or switch LLM_PROVIDER=gemini."
            )
        self._client = AsyncAnthropic(
            api_key=cfg.anthropic_api_key.get_secret_value()
        )
        self._settings = cfg

    async def classify(
        self,
        message: str,
        history: list[dict[str, str]],
    ) -> tuple[LLMClassifierOutput, int]:
        """Call the LLM and return validated output + latency."""
        messages = self._build_messages(message, history)

        start = time.monotonic()
        raw_response = await self._call_with_retry(messages)
        latency_ms = int((time.monotonic() - start) * 1000)

        output = self._parse_response(raw_response)

        logger.info(
            "llm_classification_complete",
            provider="anthropic",
            category=output.category,
            score=output.score,
            latency_ms=latency_ms,
            model=self._settings.llm_model,
            history_count=len(history),
        )

        return output, latency_ms

    def _build_messages(
        self,
        message: str,
        history: list[dict[str, str]],
    ) -> list[dict[str, str]]:
        """
        Build the messages array for the LLM API call.

        History format: [{"role": "user"|"assistant", "content": "..."}]
        Current message is always the last user message.
        """
        messages: list[dict[str, str]] = []

        # Include conversation history (last N messages)
        for item in history[: self._settings.conversation_history_limit]:
            messages.append({"role": item["role"], "content": item["content"]})

        # Current message
        messages.append({"role": "user", "content": message})

        return messages

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type(Exception),
        reraise=True,
    )
    async def _call_with_retry(
        self, messages: list[dict[str, str]]
    ) -> str:
        """Make the API call with exponential backoff retry."""
        response = await self._client.messages.create(
            model=self._settings.llm_model,
            max_tokens=self._settings.llm_max_tokens,
            temperature=self._settings.llm_temperature,
            system=_SYSTEM_PROMPT,
            messages=messages,  # type: ignore[arg-type]
        )
        return response.content[0].text  # type: ignore[union-attr]

    def _parse_response(self, raw: str) -> LLMClassifierOutput:
        """
        Parse and validate LLM JSON output.
        Raises ValueError if parsing or validation fails.
        Caller (lead_service) handles the fallback.
        """
        return _parse_llm_json(raw)


# ── Google Gemini implementation ───────────────────────────────────────────────

class GeminiClassifier:
    """
    Concrete LLM classifier using Google Gemini via the official google-genai SDK.

    Uses genai.Client with async generation (client.aio.models.generate_content).
    System instruction is passed via GenerateContentConfig.
    response_mime_type="application/json" instructs Gemini to return strict JSON.
    Retry logic mirrors AnthropicClassifier.
    """

    def __init__(self, settings: Settings | None = None) -> None:
        try:
            from google import genai  # type: ignore[import-untyped]
            from google.genai import types as genai_types  # type: ignore[import-untyped]
        except ImportError as exc:
            raise ImportError(
                "The 'google-genai' package is not installed. "
                "Run: pip install google-genai"
            ) from exc

        cfg = settings or get_settings()
        if cfg.gemini_api_key is None:
            raise ValueError(
                "GEMINI_API_KEY is not set. "
                "Either set it in .env or switch LLM_PROVIDER=anthropic."
            )

        self._client = genai.Client(
            api_key=cfg.gemini_api_key.get_secret_value()
        )
        self._genai_types = genai_types
        self._settings = cfg

    async def classify(
        self,
        message: str,
        history: list[dict[str, str]],
    ) -> tuple[LLMClassifierOutput, int]:
        """Call Gemini and return validated output + latency."""
        contents = self._build_contents(message, history)

        start = time.monotonic()
        raw_response = await self._call_with_retry(contents)
        latency_ms = int((time.monotonic() - start) * 1000)

        output = self._parse_response(raw_response)

        logger.info(
            "llm_classification_complete",
            provider="gemini",
            category=output.category,
            score=output.score,
            latency_ms=latency_ms,
            model=self._settings.gemini_model,
            history_count=len(history),
        )

        return output, latency_ms

    def _build_contents(
        self,
        message: str,
        history: list[dict[str, str]],
    ) -> list[dict[str, str]]:
        """
        Build the contents list for Gemini.
        Gemini uses 'user' and 'model' roles (not 'assistant').
        """
        contents: list[dict[str, str]] = []

        limit = self._settings.conversation_history_limit
        for item in history[:limit]:
            # Map OpenAI-style roles to Gemini roles
            role = "model" if item["role"] == "assistant" else "user"
            contents.append({"role": role, "parts": item["content"]})

        # Current message
        contents.append({"role": "user", "parts": message})

        return contents

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type(Exception),
        reraise=True,
    )
    async def _call_with_retry(self, contents: list[dict[str, str]]) -> str:
        """Make the Gemini API call with exponential backoff retry."""
        config = self._genai_types.GenerateContentConfig(
            system_instruction=_SYSTEM_PROMPT,
            temperature=self._settings.llm_temperature,
            response_mime_type="application/json",
        )

        response = await self._client.aio.models.generate_content(
            model=self._settings.gemini_model,
            contents=contents,  # type: ignore[arg-type]
            config=config,
        )
        return response.text  # type: ignore[union-attr]

    def _parse_response(self, raw: str) -> LLMClassifierOutput:
        """Parse and validate Gemini JSON output."""
        return _parse_llm_json(raw)


# ── Shared JSON parser ────────────────────────────────────────────────────────

def _parse_llm_json(raw: str) -> LLMClassifierOutput:
    """
    Parse and validate LLM JSON output (shared by all providers).
    Raises ValueError if parsing or Pydantic validation fails.
    """
    # Strip markdown code blocks if the LLM added them despite instructions
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        lines = cleaned.split("\n")
        cleaned = "\n".join(lines[1:-1])

    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        logger.error("llm_json_parse_error", raw_response=raw[:500], error=str(exc))
        raise ValueError(f"LLM returned invalid JSON: {exc}") from exc

    try:
        return LLMClassifierOutput.model_validate(data)
    except Exception as exc:
        logger.error(
            "llm_schema_validation_error",
            parsed_data=data,
            error=str(exc),
        )
        raise ValueError(f"LLM output failed schema validation: {exc}") from exc


# ── Provider factory ──────────────────────────────────────────────────────────

def build_classifier(settings: Settings | None = None) -> LLMClassifier:
    """
    Build and return the appropriate LLM classifier based on LLM_PROVIDER config.

    Returns:
        AnthropicClassifier when llm_provider == "anthropic" (default)
        GeminiClassifier    when llm_provider == "gemini"

    Raises:
        ValueError  if the required API key is missing for the selected provider.
        ImportError if google-genai is not installed and provider is gemini.
    """
    cfg = settings or get_settings()

    logger.info("llm_provider_selected", provider=cfg.llm_provider)

    if cfg.llm_provider == "gemini":
        return GeminiClassifier(settings=cfg)

    # Default: Anthropic
    return AnthropicClassifier(settings=cfg)


# ── Fallback output (used when LLM fails after retries) ──────────────────────

def get_fallback_output() -> LLMClassifierOutput:
    """
    Safe fallback classification used when the LLM call fails.
    Classifies as cold/0 — errs on the side of caution.
    Caller flags the scoring_event with fallback_used=True.
    """
    from app.models.enums import LeadCategory, LeadIntent, UrgencyLevel
    from app.schemas.llm import LLMExtracted

    return LLMClassifierOutput(
        category=LeadCategory.COLD,
        score=0,
        intent=LeadIntent.UNCLEAR,
        extracted=LLMExtracted(urgency=UrgencyLevel.NONE),
        reasoning="LLM service unavailable — fallback classification applied",
        needs_clarification=True,
        handoff_recommended=False,
    )
