"""The stored corpus a decision run reads.

A :class:`Chunk` is immutable evidence: its text is never edited after insert, so
a span selected today is still a verbatim substring of the same chunk tomorrow.
Both the extraction and the counting lane operate on a list of chunks, and both
prove their output against the corpus rather than against a model's memory.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Chunk:
    """One stored, immutable span of source text."""

    id: str
    url: str
    text: str

    def __post_init__(self) -> None:
        if not self.id:
            raise ValueError("chunk id must be non-empty")
