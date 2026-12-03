"""Counting: enumerate the entries a declared pattern matches.

Some sources state no total but do expose their inventory: a listing engine
renders one URL per entry. The count is the number of distinct entry keys a
declared pattern matches, so it is reproducible from the stored corpus rather
than asserted.

The proof model is different from Extract and it is stated rather than smuggled
in. A count has no single span to quote, so its proof is the pattern plus the
corpus: the value is reproducible by re-running the declared pattern over the
stored chunks. The distinct key count, the contributing chunk count, and a key
sample are recorded as the value's *basis*, so a checker can confirm the number
equals the enumeration instead of trusting it.

A count of listing-like links is a page count, not an entry count, and was
measured up to seven times low on sites that matter. Enumerating distinct entry
keys across the whole corpus is the only reading that matches what the number
means, because the same entry rendered on two pages is one entry.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from dataclasses import field as dc_field

from decision_spec.corpus import Chunk
from decision_spec.models import Count, DecisionSpec

SAMPLE_KEYS = 8


@dataclass
class Entry:
    """First sighting of one distinct entry key."""

    key: str
    chunk_id: str
    url: str


@dataclass
class Counted:
    """An enumerated value and the basis a checker can re-derive."""

    field: str
    source: str
    value: int
    entries: int
    chunks: int
    top_chunk_id: str
    sample: list[str] = dc_field(default_factory=list)

    def basis(self) -> str:
        """The audit trail: enough to confirm the value equals the enumeration."""
        return (
            f"distinct={self.entries};chunks={self.chunks};"
            f"keys={','.join(self.sample[:SAMPLE_KEYS])}"
        )


def enumerate_entries(block: Count, chunks: Sequence[Chunk]) -> dict[str, Entry]:
    """Distinct entries keyed by the pattern's ``key`` group, first sighting wins."""
    pattern = re.compile(block.entry_pattern, re.IGNORECASE)
    found: dict[str, Entry] = {}
    for chunk in chunks:
        for match in pattern.finditer(chunk.text):
            key = (match.groupdict().get(block.key_group) or "").strip()
            if not key or key in found:
                continue
            found[key] = Entry(key=key, chunk_id=chunk.id, url=chunk.url)
            if len(found) >= block.max_entries:
                return found
    return found


def _richest_chunk(entries: dict[str, Entry]) -> tuple[str, int]:
    per_chunk: dict[str, int] = {}
    for entry in entries.values():
        per_chunk[entry.chunk_id] = per_chunk.get(entry.chunk_id, 0) + 1
    if not per_chunk:
        return "", 0
    return max(per_chunk.items(), key=lambda item: item[1])


def count_fields(spec: DecisionSpec, chunks: Sequence[Chunk]) -> dict[str, Counted]:
    """One counted value per field, from the first block that clears its floor.

    Blocks are tried in declared order, so a spec can prefer an exact inventory
    over a broader one. A block that matches fewer than ``min_entries`` is
    skipped rather than reported as a small inventory: a partial page is not
    evidence of a small operator, it is evidence of a page that did not render.
    """
    if not spec.counts or not chunks:
        return {}
    out: dict[str, Counted] = {}
    for block in spec.counts:
        if block.field in out:
            continue
        entries = enumerate_entries(block, chunks)
        if len(entries) < block.min_entries:
            continue
        top_chunk_id, _ = _richest_chunk(entries)
        out[block.field] = Counted(
            field=block.field,
            source=block.source,
            value=len(entries),
            entries=len(entries),
            chunks=len({entry.chunk_id for entry in entries.values()}),
            top_chunk_id=top_chunk_id,
            sample=sorted(entries)[:SAMPLE_KEYS],
        )
    return out


def verify_basis(block: Count, chunks: Sequence[Chunk], counted: Counted) -> bool:
    """Re-derive a stored count from the corpus and confirm it equals the value.

    This is the counting lane's self-check: it recomputes from the same inputs a
    reader has, so a persisted value can be audited without the pipeline.
    """
    return counted.value == len(enumerate_entries(block, chunks))
