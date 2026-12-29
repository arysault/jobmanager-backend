"""Pure text normalization and hashing helpers (ADR 0001).

Used by services to compute ``applications.job_hash`` and ``resumes.content_hash``.
Changing the normalization rules changes every hash, so treat them as versioned: bump
``HASH_NORMALIZATION_VERSION`` and plan a rehash of stored values.
"""

import hashlib
import unicodedata

HASH_NORMALIZATION_VERSION = 1
HASH_LENGTH = 64
"""Length of a SHA-256 hex digest, the size of the ``job_hash`` / ``content_hash`` columns."""
HASH_PATTERN = "^[0-9a-f]{64}$"
"""POSIX regex for a stored hash, used by the CHECK constraints."""


def normalize_text(text: str) -> str:
    """NFC normalize, strip, and collapse every whitespace run into a single space."""
    return " ".join(unicodedata.normalize("NFC", text).split())


def text_hash(text: str) -> str:
    """SHA-256 hex digest (64 lowercase chars) of the normalized text."""
    return hashlib.sha256(normalize_text(text).encode("utf-8")).hexdigest()
