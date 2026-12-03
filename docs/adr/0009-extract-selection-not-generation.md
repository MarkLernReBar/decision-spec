# ADR 0009: Extract selects a value; it never writes one

Status: accepted.

## Context

Some fields could not be filled by any mechanism the pipeline had: a portfolio
size, a country, a growth signal. The measurement lane asked a model for a number
and a quote and rejected the quote if it did not appear. It produced a defensible
value for a small fraction of reachable sources, and it produced at least one
value that was simply invented — a number that appeared nowhere in the source
document.

The insight that fixes this is not a better prompt. It is that a value can be
**selected** from candidates a parser produced. A provider asked *"here are the
spans a parser found; which one fills this field, or none?"* cannot return a value
that is not in the text.

A probe settled it: for a source whose only relevant span was the name of the
retreat and not a portfolio count, selection answered `none` while the
generate-and-verify lane had answered a number that was not present.

## Decision

- **`extract` is a spec block.** Per field: `role`, `pattern` (validated at load),
  `value_group`, `none_criteria`, `excludes`, `max_candidates`, `min_value`. A
  block whose pattern does not compile fails the spec, not the run.
- **The value is copied, never generated.** The winning span is verified to be a
  substring of the cited chunk before it is returned, and the record carries that
  chunk as its proof.
- **`none` is a real answer and is preserved.** The field stays unfilled, the score
  takes the spec's `missing_signal` treatment, and nothing is estimated to fill it.
- **Non-prose is masked before matching.** URLs and markdown link/image syntax are
  replaced with spaces **of equal length**, so every offset stays valid and a
  surviving span is still a verbatim substring. Without this the candidate list is
  dominated by URL fragments, and selection cannot be better than its candidates.
- **`min_value` floors the offer.** A rendered stat block can read verbatim and
  still not be a portfolio.
- **Candidate generation is ours and is the weak link.** It is deliberately
  simple, reviewable, and testable, rather than hidden inside a model call.

## Consequences

- A fabricated span is not representable, so the proof model holds by
  construction rather than by inspection.
- Recall is bounded by the parser, not by the model. A source that states no value
  anywhere yields nothing, which is correct; a source whose inventory is only
  enumerated is a counting problem (ADR 0010), not an extraction one.
- The measure lane's generate-and-verify path becomes a last-resort backstop
  rather than the primary defence.

## Alternatives considered

- **Keep the generate-and-verify lane and tighten the quote check.** Rejected: it
  verifies after generating, so the failure mode is a plausible value with a quote
  that happens to appear.
- **Ask the model to read the whole source and return the fields.** Rejected: that
  is generation with extra steps; it loses the per-field `none` route and puts the
  whole document in state instead of a few candidate spans.
- **Put the candidate patterns in code instead of the spec.** Rejected: the
  pattern is the contract for what counts as evidence of a field, and a contract
  that lives in code cannot be reviewed or versioned with the criteria it serves.
