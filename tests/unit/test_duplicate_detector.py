"""Unit tests for the duplicate detection service."""

from app.services.duplicate_detector import _content_hash


def test_content_hash_normalizes_whitespace() -> None:
    h1 = _content_hash("  عندي 3 مليون  ")
    h2 = _content_hash("عندي 3 مليون")
    assert h1 == h2


def test_content_hash_normalizes_case() -> None:
    h1 = _content_hash("Hello World")
    h2 = _content_hash("hello world")
    assert h1 == h2


def test_content_hash_different_texts_differ() -> None:
    h1 = _content_hash("عندي 3 مليون")
    h2 = _content_hash("عندي 4 مليون")
    assert h1 != h2


def test_content_hash_deterministic() -> None:
    text = "عايز شقة في التجمع"
    assert _content_hash(text) == _content_hash(text)
