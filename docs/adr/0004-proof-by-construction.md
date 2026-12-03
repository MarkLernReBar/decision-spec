# ADR 0004: Proof is constructed, not checked afterwards

Status: accepted.

## Context

A fabricated citation is the worst failure a research pipeline can ship, because
it looks identical to a real one. Asking a model for a value *and* a supporting
quote, then verifying the quote, is a detector: the model generates first and the
check runs second. A plausible number with a quote that happens to appear passes,
and a model that can generate a value can generate a quote that is nearly right.

The property to aim for is not "we check proof" but "an unprovable value cannot be
produced".

## Decision

- **Every value has a proof class.** A value is a selected span (extract), an
  enumerated pattern result (counting), a code computation (derived), or a
  probability distribution over declared options (decisions). There is no fifth
  class, and no field is written without one.
- **The store is immutable.** A stored span's text is never edited after insert,
  so a later re-crawl cannot change old proof.
- **Extract copies; it never writes.** The selected span is verified to be a
  substring of the cited chunk before it is returned. A fabricated citation is
  therefore not representable rather than detected.
- **Weak proof de-weights visibly.** A field that a proof question marks as
  weakly supported stays in the data but lowers the readiness reading (ADR 0007);
  it is not silently deleted.
- **The distribution stays on the audit row, not the scored row.** A provider's
  distribution is over the options *it* was shown (candidate spans for extract,
  catalog items for an inference). Putting it on the scored row would make the
  scorer read a span id as an option and pay the component zero.

## Consequences

- Every written value traces to a document, a pattern, or a line of code.
- Parsers become the weak link, not the model (ADR 0009), which is a better place
  for the weakness: a parser is reviewable and testable.

## Alternatives considered

- **Trusting the judge's answer without a proof pass.** Rejected: it makes the
  audit trail a claim rather than a guarantee.
- **Storing page URLs as proof.** Rejected: pages change. Only content-hashed,
  immutable chunks are stable evidence.
