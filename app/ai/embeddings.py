"""Embedding provider abstraction (placeholder).

Anthropic has no embeddings endpoint, so recommendations will use the provider chosen in the
ADR (e.g. Voyage AI or a local sentence-transformers model) behind this protocol. Vectors are
stored in pgvector to rank applications by fit. No implementation yet.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class EmbeddingProvider(Protocol):
    """Turns texts into fixed size vectors."""

    @property
    def dimensions(self) -> int:
        """Vector size, must match the pgvector column."""
        ...

    async def embed(self, texts: list[str]) -> list[list[float]]:
        """Return one vector per input text, in the same order."""
        ...
