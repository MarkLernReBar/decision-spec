"""Counting: distinct-key enumeration, the belief floor, and the basis."""

from __future__ import annotations

from decision_spec.corpus import Chunk
from decision_spec.counting import count_fields, enumerate_entries, verify_basis
from decision_spec.models import Count

BLOCK = Count(
    field="units",
    source="listing_engine",
    entry_pattern=r"/listing/(?P<key>[a-z0-9-]+)",
    key_group="key",
    min_entries=2,
    max_entries=100,
)


def chunk(chunk_id, text, url="https://example.test/"):
    return Chunk(id=chunk_id, url=url, text=text)


def test_enumerate_distinct_keys_first_sighting_wins():
    chunks = [
        chunk("c1", "/listing/alpha /listing/beta /listing/alpha"),
        chunk("c2", "/listing/beta /listing/gamma"),
    ]
    entries = enumerate_entries(BLOCK, chunks)
    assert set(entries) == {"alpha", "beta", "gamma"}
    assert entries["alpha"].chunk_id == "c1"
    assert entries["beta"].chunk_id == "c1"


def test_max_entries_caps():
    block = BLOCK.model_copy(update={"max_entries": 2})
    entries = enumerate_entries(block, [chunk("c1", "/listing/a /listing/b /listing/c")])
    assert len(entries) == 2


def test_count_fields_skips_below_floor(make_spec):
    spec = make_spec(counts=[BLOCK.model_dump(by_alias=True)])
    assert count_fields(spec, [chunk("c1", "/listing/only-one")]) == {}
    counted = count_fields(spec, [chunk("c1", "/listing/a /listing/b")])
    assert counted["units"].value == 2


def test_count_basis_and_richest_chunk(make_spec):
    spec = make_spec(counts=[BLOCK.model_dump(by_alias=True)])
    chunks = [chunk("c1", "/listing/a"), chunk("c2", "/listing/b /listing/c")]
    counted = count_fields(spec, chunks)["units"]
    assert counted.top_chunk_id == "c2"
    assert counted.basis().startswith("distinct=3;chunks=2;")
    assert verify_basis(BLOCK, chunks, counted)


def test_verify_basis_detects_a_changed_corpus(make_spec):
    spec = make_spec(counts=[BLOCK.model_dump(by_alias=True)])
    chunks = [chunk("c1", "/listing/a /listing/b")]
    counted = count_fields(spec, chunks)["units"]
    assert not verify_basis(BLOCK, [chunk("c1", "/listing/a")], counted)


def test_first_block_that_clears_floor_wins(make_spec):
    narrow = Count(
        field="units",
        source="narrow",
        entry_pattern=r"/exact/(?P<key>[a-z]+)",
        min_entries=2,
    )
    spec = make_spec(counts=[narrow.model_dump(by_alias=True), BLOCK.model_dump(by_alias=True)])
    chunks = [chunk("c1", "/listing/a /listing/b")]
    # The first block matches nothing and is skipped; the second provides the value.
    counted = count_fields(spec, chunks)
    assert counted["units"].source == "listing_engine"
