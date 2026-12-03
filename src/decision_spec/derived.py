"""Fields computed in code, with no provider call and no probability distribution.

A ``derived`` field is a closed label read from what earlier stages already
observed. Because it costs nothing and cannot hallucinate, a fact the pipeline
can already see (was the page reachable, how much text came back) belongs here
rather than in a question.

The one kind that ships is ``page_coverage``: label a source from the chunks that
were actually stored, so an unreachable or thin page is visible as such instead
of being scored as if the evidence were simply negative.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from urllib.parse import urlparse

from decision_spec.corpus import Chunk
from decision_spec.models import DecisionSpec

PAGE_TYPE_HOME = "home"
THIN_CHARS = 200


def is_home_page(url: str) -> bool:
    """True for the root path of a URL. A home page can arrive typed ``other``."""
    if not url:
        return False
    path = urlparse(url).path
    return path.rstrip("/") == ""


@dataclass
class Coverage:
    """The page-coverage label and the chunk it was read from."""

    value: str
    chunk_id: str

    @property
    def proof_status(self) -> str:
        return "proof_ok" if self.chunk_id else "none"


def page_coverage_status(chunks: Sequence[Chunk]) -> Coverage:
    """Label a source from its stored chunks.

    ``live`` when enough text came back to judge, ``thin`` when too little came
    back, ``unreachable`` when nothing usable was stored.
    """
    usable = [chunk for chunk in chunks if chunk.text.strip()]
    if not usable:
        return Coverage(value="unreachable", chunk_id="")
    richest = max(usable, key=lambda chunk: len(chunk.text))
    is_live = len(richest.text) >= THIN_CHARS
    return Coverage(value="live" if is_live else "thin", chunk_id=richest.id)


def derive_fields(spec: DecisionSpec, chunks: Sequence[Chunk]) -> dict[str, Coverage]:
    """Compute every ``derived`` field the spec declares."""
    out: dict[str, Coverage] = {}
    for derived in spec.derived:
        if derived.kind == "page_coverage":
            coverage = page_coverage_status(chunks)
        else:  # pragma: no cover - the Literal forbids other kinds
            raise ValueError(f"unknown derived kind: {derived.kind!r}")
        if derived.options and coverage.value not in derived.options:
            raise ValueError(
                f"derived field {derived.field!r} produced {coverage.value!r}, which its"
                f" options do not declare: {sorted(derived.options)}"
            )
        out[derived.field] = coverage
    return out
