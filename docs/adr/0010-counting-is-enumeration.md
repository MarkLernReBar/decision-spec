# ADR 0010: A count is enumerated, and a floor is not a total

Status: accepted.

## Context

Extract (ADR 0009) fills a field by selecting a stated value. It correctly
returns nothing for a source that states no total but *does* expose its
inventory — a listing engine that renders one URL per entry. The declared
waterfall had named a provider for this class for a long time; it was a name with
no implementation.

The obvious way to widen coverage is to count listing-like internal links. It was
measured and rejected. A link count is a page count, not an entry count, and it
was low by up to seven times on the sources that mattered, in the direction that
looks plausible.

## Decision

- **`counts` is a spec block.** Per field: `source`, `entry_pattern` (a regex
  whose named `key` group identifies one entry), `key_group`, `min_entries`,
  `max_entries`. The pattern must compile and must have a `key` group, checked at
  load, so a spec that cannot enumerate fails to load rather than silently
  counting nothing.
- **The value is the number of *distinct* keys**, first sighting wins. The same
  card rendered on two pages is one entry. The proof is the pattern plus the
  corpus: the count is reproducible by re-running the pattern.
- **The basis is persisted, not asserted.** The audit row records
  `distinct=N;chunks=M;keys=<sample>`, and `verify_basis` recomputes the value
  from the corpus. Proof classes are reported separately — a selected span, a
  client-supplied value, and an enumerated count are proven differently, and
  collapsing them into one number hides which guarantee is holding.
- **`min_entries` is a floor on belief, not on size.** One match is evidence of a
  page that did not render, not of a small operator. Below the floor the block is
  skipped and the waterfall continues.
- **A stated total sits ahead of an enumerated one.** An operator's own claimed
  size beats what one page happened to render.

## Consequences

- Enumerated values carry a re-derivable audit trail, unlike a selected span.
- Coverage depends on the crawl and on each engine having its own pattern,
  declared in the spec and versioned with it. That is the intended extension
  path, not a limitation to code around.
- A real count can score *below* the neutral placeholder the spec gives for
  knowing nothing, because the tier ramp pays for size. Filling in data can look
  like a regression on a metric that rewards the placeholder; this is recorded so
  it is not rediscovered as a bug.

## Alternatives considered

- **Count listing-like links for wider coverage.** Rejected on measurement, up to
  seven times low, and pinned by a test.
- **Merge counting into extract as another candidate source.** Rejected:
  selection picks one span and its proof is that span; enumeration counts many and
  its proof is the pattern plus the corpus. Different guarantees need different
  audit.
- **Count entries per chunk and sum.** Rejected: the same entry renders on several
  pages, so summing double-counts. Distinct keys across the corpus is the only
  reading that matches what the number means.
