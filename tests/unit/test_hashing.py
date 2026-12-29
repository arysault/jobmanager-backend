import hashlib
import re

import pytest

from app.core.hashing import (
    HASH_LENGTH,
    HASH_NORMALIZATION_VERSION,
    HASH_PATTERN,
    normalize_text,
    text_hash,
)

HEX64 = re.compile(r"^[0-9a-f]{64}$")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("", ""),
        ("   ", ""),
        ("\n\t\r ", ""),
        ("hello", "hello"),
        ("  hello  ", "hello"),
        ("hello   world", "hello world"),
        ("hello\n\nworld", "hello world"),
        ("a\tb\r\nc\fd\ve", "a b c d e"),
        ("non\u00a0breaking", "non breaking"),  # NBSP is whitespace for str.split()
        ("ideographic\u3000space", "ideographic space"),
        ("line\u2028separator", "line separator"),
        ("Case Preserved", "Case Preserved"),
        ("日本語  テキスト", "日本語 テキスト"),
        ("emoji 🚀  ok", "emoji 🚀 ok"),
    ],
)
def test_normalize_text(raw: str, expected: str) -> None:
    assert normalize_text(raw) == expected


def test_normalize_text_applies_nfc() -> None:
    decomposed = "Cafe\u0301"  # e + combining acute
    composed = "Caf\u00e9"
    assert decomposed != composed
    assert normalize_text(decomposed) == composed
    assert normalize_text(f"  {decomposed}\n") == composed


def test_normalize_text_does_not_apply_compatibility_forms() -> None:
    # NFC, not NFKC: the "fi" ligature and fullwidth letters are kept.
    assert normalize_text("\ufb01le") == "\ufb01le"
    assert normalize_text("\uff21") == "\uff21"


def test_normalize_text_zero_width_space_is_not_whitespace() -> None:
    assert normalize_text("a\u200bb") == "a\u200bb"


def test_normalize_text_is_idempotent() -> None:
    raw = "  Senior   Python\n\nEngineer\u00a0 Cafe\u0301 "
    once = normalize_text(raw)
    assert normalize_text(once) == once


def test_text_hash_known_vectors() -> None:
    assert text_hash("") == hashlib.sha256(b"").hexdigest()
    assert text_hash("hello world") == (
        "b94d27b9934d3e08a52e52d7da7dabfac484efe37a5380ee9088f7ace2efcde9"
    )


def test_text_hash_is_64_lowercase_hex() -> None:
    for value in ("", "x", "日本語", "a" * 50_000):
        assert HEX64.match(text_hash(value))


def test_text_hash_uses_normalized_utf8() -> None:
    raw = "  Caf\u00e9\n\nAu Lait "
    assert text_hash(raw) == hashlib.sha256("Caf\u00e9 Au Lait".encode()).hexdigest()


def test_text_hash_equal_for_equivalent_texts() -> None:
    assert text_hash("Python  developer\n") == text_hash("Python developer")
    assert text_hash("Cafe\u0301") == text_hash("Caf\u00e9")
    assert text_hash("   ") == text_hash("")


def test_text_hash_differs_for_different_texts() -> None:
    assert text_hash("Python") != text_hash("python")
    assert text_hash("ab") != text_hash("a b")
    assert text_hash("resume v1") != text_hash("resume v2")


def test_hash_constants_match_the_helper() -> None:
    assert HASH_NORMALIZATION_VERSION == 1
    digest = text_hash("anything")
    assert len(digest) == HASH_LENGTH == 64
    assert re.fullmatch(HASH_PATTERN.strip("^$"), digest)
    assert re.match(HASH_PATTERN, digest.upper()) is None
    assert re.match(HASH_PATTERN, digest[:-1]) is None
