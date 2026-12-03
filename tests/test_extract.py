"""Extract: masking, candidate generation, and selection-never-generation."""

from __future__ import annotations

import pytest

from decision_spec.client import MockProvider, NoulAnswer, ProviderError, ProviderResponse
from decision_spec.corpus import Chunk
from decision_spec.extract import (
    NONE,
    build_questions,
    candidates_for,
    mask_non_prose,
    select_extracts,
)
from decision_spec.models import Extract

BLOCK = Extract(
    field="window",
    role="Select the promised incident notification period in days.",
    pattern=r"(?P<value>\d{1,3})\s*days",
    value_group="value",
    none_criteria="The source states no notification period.",
    context_chars=20,
    min_value=1,
    max_candidates=10,
)


def chunk(chunk_id, text, url="https://example.test/p"):
    return Chunk(id=chunk_id, url=url, text=text)


def test_mask_preserves_length_and_blanks_urls():
    text = "go to https://trust.test/x and read ](target) now"
    masked = mask_non_prose(text)
    assert len(masked) == len(text)
    assert "https" not in masked
    assert "trust.test" not in masked
    assert "now" in masked


def test_candidates_extract_value_and_context():
    chunks = [chunk("c1", "We notify affected customers within 30 days of an incident.")]
    candidates = candidates_for(BLOCK, chunks)
    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.text == "30 days"
    assert candidate.value == "30"
    assert candidate.chunk_id == "c1"
    assert "30 days" in candidate.context


def test_url_fragments_are_not_offered():
    # The digit inside the URL must not become a candidate; only the real span.
    block = Extract(
        field="n",
        role="Select a number.",
        pattern=r"(?P<value>\d+)",
        value_group="value",
        none_criteria="No number appears.",
    )
    chunks = [chunk("c1", "See https://trust.test/1/report then 5 items today.")]
    values = [candidate.value for candidate in candidates_for(block, chunks)]
    assert values == ["5"]


def test_candidates_deduplicate_within_a_chunk():
    chunks = [chunk("c1", "Within 30 days. Also within 30 days.")]
    assert len(candidates_for(BLOCK, chunks)) == 1


def test_same_span_in_two_chunks_keeps_distinct_provenance():
    # The same text on two pages is two candidates because the chunk differs; the
    # proof is the chunk, and collapsing them would discard which page it is on.
    chunks = [chunk("c1", "Within 30 days."), chunk("c2", "Within 30 days.")]
    candidates = candidates_for(BLOCK, chunks)
    assert {candidate.chunk_id for candidate in candidates} == {"c1", "c2"}


def test_min_value_filters_and_max_caps():
    block = Extract(
        field="n",
        role="Select a number.",
        pattern=r"(?P<value>\d+)",
        value_group="value",
        none_criteria="No number appears.",
        min_value=5,
        max_candidates=2,
    )
    chunks = [chunk("c1", "0 1 2 5 6 7 8 9")]
    values = [candidate.value for candidate in candidates_for(block, chunks)]
    assert "0" not in values
    assert len(values) == 2


def test_masked_span_is_skipped_not_stored():
    # A pattern that can match across a masked URL is dropped because the match
    # text is no longer a verbatim substring of the original chunk.
    block = Extract(
        field="s",
        role="Select a span.",
        pattern=r"(?P<value>\S+\s+\S+)",
        value_group="value",
        none_criteria="No span.",
    )
    chunks = [chunk("c1", "https://a.test/x words here")]
    for candidate in candidates_for(block, chunks):
        assert candidate.text in "https://a.test/x words here"


def test_build_questions_always_offers_none():
    candidates = candidates_for(BLOCK, [chunk("c1", "Within 30 days.")])
    questions = build_questions([BLOCK], {BLOCK.field: candidates})
    assert NONE in questions[BLOCK.field].criteria


def test_select_extracts_selects_the_scripted_candidate():
    chunks = [chunk("c1", "Within 30 days of confirming an incident.")]
    candidates = candidates_for(BLOCK, chunks)
    provider = MockProvider({BLOCK.field: candidates[0].id})
    chosen = select_extracts([BLOCK], chunks, provider)
    assert chosen[BLOCK.field].value == "30"
    assert chosen[BLOCK.field].text in chunks[0].text
    assert chosen[BLOCK.field].chunk_id == "c1"


def test_select_extracts_preserves_none():
    chunks = [chunk("c1", "Within 30 days.")]
    provider = MockProvider({BLOCK.field: NONE})
    assert select_extracts([BLOCK], chunks, provider) == {}


def test_select_extracts_unknown_candidate_raises():
    chunks = [chunk("c1", "Within 30 days.")]
    provider = MockProvider({BLOCK.field: "window:not_offered"})
    with pytest.raises(ProviderError):
        select_extracts([BLOCK], chunks, provider)


def test_select_extracts_non_choice_answer_raises():
    class BadProvider:
        def decide(self, state, questions):
            return ProviderResponse(answers={BLOCK.field: NoulAnswer(probability=0.5)})

    with pytest.raises(ProviderError):
        select_extracts([BLOCK], [chunk("c1", "Within 30 days.")], BadProvider())


def test_no_candidates_spends_no_call():
    # fallback=raise would explode if the provider were asked anything at all.
    provider = MockProvider(fallback="raise")
    assert select_extracts([BLOCK], [chunk("c1", "nothing relevant here")], provider) == {}
