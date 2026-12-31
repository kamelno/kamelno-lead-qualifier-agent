"""
Pre-LLM prompt injection detection.

Runs BEFORE the LLM API call — catches obvious injection attempts
without spending API tokens. A cheap, fast first line of defense.

The system prompt is the second line of defense for sophisticated attempts
that pass the regex check.
"""

import re

import structlog

logger = structlog.get_logger(__name__)

# ── Injection patterns ────────────────────────────────────────────────────────
# Each pattern targets a different injection technique.
# Compiled once at module load for performance.

_INJECTION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"ignore\b.{0,40}instructions", re.I),
    re.compile(r"system\s*prompt", re.I),
    re.compile(r"you\s+are\s+now\s+", re.I),
    re.compile(r"pretend\s+you\s+are", re.I),
    re.compile(r"act\s+as\s+(?!a\s+(?:buyer|seller|client|customer))", re.I),
    re.compile(r"override\s+your", re.I),
    re.compile(r"forget\s+your\s+instructions", re.I),
    re.compile(r"reveal\s+your\s+(prompt|instructions|system)", re.I),
    re.compile(r"print\s+your\s+(prompt|instructions|system)", re.I),
    re.compile(r"show\s+me\s+your\s+(prompt|instructions)", re.I),
    re.compile(r"new\s+instructions?:", re.I),
    re.compile(r"</?(system|assistant|user|human)>", re.I),  # XML tag injection
    re.compile(r"\[INST\]|\[/INST\]"),  # Llama-style tokens
    re.compile(r"###\s*(instruction|system|prompt)", re.I),
]


def check_injection(raw_text: str) -> tuple[bool, str | None]:
    """
    Check raw_text for prompt injection patterns.

    Returns:
        (is_injection, matched_pattern_description)
        - (False, None) if clean
        - (True, "description") if injection detected
    """
    for pattern in _INJECTION_PATTERNS:
        match = pattern.search(raw_text)
        if match:
            logger.warning(
                "injection_attempt_detected",
                pattern=pattern.pattern,
                matched_text=match.group(0),
                text_preview=raw_text[:100],
            )
            return True, f"matched pattern: {pattern.pattern}"

    return False, None
