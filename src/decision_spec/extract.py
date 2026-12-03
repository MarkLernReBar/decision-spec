"""Extract: a value is *selected* from candidate spans, never written.

A regex runs over every stored chunk and produces candidate spans. The provider
is asked a Choice question whose options are the candidate ids plus ``none``; the
winner's text is copied verbatim into the row. So the stored value is a substring
of a stored chunk by construction, and a fabricated citation is not representable
rather than merely checked for afterwards.

Contrast with asking a chat model for a number and a quote and then rejecting the
quote if it does not appear. Selection cannot produce a number that is not in the
text; generation can, and the failure looks identical to success in a database.

``none`` is a real answer and is preserved: the field stays unfilled, the score
takes the spec's ``missing_signal`` treatment, and nothing is estimated to fill
the gap.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from dataclasses import field as dc_field

from decision_spec.client import (
    ChoiceAnswer,
    ChoiceQuestion,
    DecisionProvider,
    ProviderError,
)
from decision_spec.corpus import Chunk
from decision_spec.models import Extract

NONE = "none"

#: URLs, markdown links, images, and link targets. Matched to be blanked out.
URL_SPAN = re.compile(r"https?://\S+|www\.\S+|\]\(\S*?\)|!\[[^\]]*\]")


@dataclass
class Candidate:
    """One span that could fill a field, with the chunk it came from."""

    id: str
    field: str
    text: str
    value: str
    context: str
    chunk_id: str
    url: str


@dataclass
class Extracted:
    """A selected value and the proof that it exists in the corpus."""

    field: str
    text: str
    value: str
    chunk_id: str
    url: str
    confidence: float
    probabilities: dict[str, float] = dc_field(default_factory=dict)
    candidates: int = 0
    chosen_id: str = ""

    @property
    def proof_status(self) -> str:
        return "proof_ok" if self.chunk_id else "none"


def mask_non_prose(text: str) -> str:
    """Blank out URLs and markdown link/image syntax, preserving length.

    Replacing a match with spaces of the same length keeps every offset valid, so
    a span matched in the masked text is still a verbatim substring of the
    original chunk and the proof guarantee is untouched. Without this the
    candidate list is dominated by URL fragments, and a selection cannot be
    better than the candidates it is given.
    """
    return URL_SPAN.sub(lambda match: " " * len(match.group(0)), text)


def _numeric(value: str) -> float | None:
    try:
        return float(value.replace(",", ""))
    except ValueError:
        return None


def candidates_for(
    block: Extract, chunks: Sequence[Chunk], field_prefix: str = ""
) -> list[Candidate]:
    """Every span in the corpus that could fill this field, deduplicated."""
    pattern = re.compile(block.pattern, re.IGNORECASE)
    seen: set[tuple[str, str]] = set()
    out: list[Candidate] = []
    for chunk in chunks:
        haystack = mask_non_prose(chunk.text)
        for match in pattern.finditer(haystack):
            text = match.group(0).strip()
            if block.value_group:
                value = str(match.groupdict().get(block.value_group) or "").strip()
            else:
                value = text
            if not text or not value:
                continue
            if text not in chunk.text or value not in chunk.text:
                # Stripping or masking must not break the verbatim guarantee.
                # Skip rather than offer a span that cannot be quoted.
                continue
            number = _numeric(value)
            if block.min_value is not None and number is not None and number < block.min_value:
                continue
            key = (chunk.id, text.lower())
            if key in seen:
                continue
            seen.add(key)
            if len(out) >= block.max_candidates:
                return out
            start = max(0, match.start() - block.context_chars)
            end = min(len(haystack), match.end() + block.context_chars)
            out.append(
                Candidate(
                    id=f"{field_prefix}{block.field}:{len(out)}",
                    field=block.field,
                    text=text,
                    value=value,
                    context=" ".join(haystack[start:end].split()),
                    chunk_id=chunk.id,
                    url=chunk.url,
                )
            )
    return out


def build_questions(
    blocks: Sequence[Extract], by_field: Mapping[str, list[Candidate]]
) -> dict[str, ChoiceQuestion]:
    """One Choice question per field, with ``none`` always an option."""
    questions: dict[str, ChoiceQuestion] = {}
    for block in blocks:
        candidates = by_field.get(block.field, [])
        if not candidates:
            # Nothing to choose from, so there is nothing to ask. Recording the
            # empty set keeps the field unfilled without spending a call.
            continue
        criteria = {candidate.id: f"{candidate.text} — {candidate.context}" for candidate in candidates}
        criteria[NONE] = block.none_criteria
        questions[block.field] = ChoiceQuestion(instructions=block.role, criteria=criteria)
    return questions


def select_extracts(
    blocks: Sequence[Extract],
    chunks: Sequence[Chunk],
    provider: DecisionProvider,
    *,
    state: Mapping[str, object] | None = None,
) -> dict[str, Extracted]:
    """Select a value for every block, or leave it unfilled on ``none``.

    One provider call carries every field's questions, so the cost does not grow
    with the number of fields. A provider that returns an option id we did not
    offer is a broken response, not a missing value: it raises rather than
    writing an empty field that would hide the defect.
    """
    if not blocks or not chunks:
        return {}
    by_field = {block.field: candidates_for(block, chunks) for block in blocks}
    questions = build_questions(blocks, by_field)
    if not questions:
        return {}
    asked = [block for block in blocks if block.field in questions]
    payload: dict[str, object] = {
        "candidates": [
            {
                "id": candidate.id,
                "field": candidate.field,
                "text": candidate.text,
                "context": candidate.context,
                "source": candidate.url,
            }
            for block in asked
            for candidate in by_field[block.field]
        ],
        "excludes": {block.field: block.excludes for block in asked if block.excludes},
    }
    if state:
        payload.update(state)
    response = provider.decide(payload, questions)

    chosen: dict[str, Extracted] = {}
    for block in asked:
        answer = response.answers.get(block.field)
        if answer is None:
            raise ProviderError(f"provider returned no answer for {block.field!r}")
        if not isinstance(answer, ChoiceAnswer):
            raise ProviderError(f"provider returned a non-choice answer for {block.field!r}")
        if answer.choice == NONE:
            continue
        candidate = next(
            (candidate for candidate in by_field[block.field] if candidate.id == answer.choice),
            None,
        )
        if candidate is None:
            raise ProviderError(
                f"extract for {block.field!r} selected unknown candidate {answer.choice!r}"
            )
        chunk = next((entry for entry in chunks if entry.id == candidate.chunk_id), None)
        if chunk is None or candidate.text not in chunk.text or candidate.value not in chunk.text:
            raise ProviderError(
                f"extract for {block.field!r} selected a span that is not in chunk"
                f" {candidate.chunk_id!r}"
            )
        chosen[block.field] = Extracted(
            field=block.field,
            text=candidate.text,
            value=candidate.value,
            chunk_id=candidate.chunk_id,
            url=candidate.url,
            confidence=answer.confidence,
            probabilities={key: round(value, 6) for key, value in answer.probabilities.items()},
            candidates=len(by_field[block.field]),
            chosen_id=candidate.id,
        )
    return chosen
