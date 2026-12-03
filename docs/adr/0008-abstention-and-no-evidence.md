# ADR 0008: Abstention is a third outcome

Status: accepted.

## Context

Two problems appeared together once the score was trustworthy.

First, **every record went to review**. A `must` field with no value triggered a
rejudge and then an escalation. One of the `must` fields was a measurement no
provider could fill without an external export, so every record escalated and
nothing could ever be auto-written — contradicting the spec's own
`missing_signal: neutral`, which already said a missing measurement is acceptable
and prices it at half.

Second, **records were judged on no evidence at all**. When evidence selection
returned nothing, the proof step never ran and the field was written with an empty
proof, which the proof model (ADR 0004) exists to prevent. Those records were
scored and banded anyway.

Third, the metric had no word for "we did not decide". Counting an abstention as a
drop and ignoring it are both choices, and either one alone is silent.

## Decision

- **An unfilled measure is absence of data, not absence of confidence.** The
  routing rule follows `missing_signal`: when it is `neutral`, a `must` measure
  with no value does not block. A `must` choice or noul with no value still does —
  that means the pipeline failed to ask, which is a defect. The unfilled field is
  named in the accept reason so a write without it stays auditable.
- **A confident escape answer is unsettled and earns a second look.** `unclear` at
  high confidence means the model is sure the evidence does not say; that is the
  record a rejudge is for.
- **No evidence means no verdict.** If selection returns no chunk for any facet,
  the record is routed `no_evidence` and is never judged, scored, or written.
  Forcing ranked-but-rejected chunks would manufacture the citation ADR 0004
  forbids, so the fallback was removed rather than repaired.
- **Abstention is reported as a third outcome.** Every metric is reported twice:
  **strict**, where an abstention counts as a drop, and **decided-only**, where
  abstentions leave the denominator. Coverage is reported beside them. The
  guardrail is held to the strict number until the review queue has a named owner,
  because an unworked queue is a drop with extra steps.

## Consequences

- The pipeline can auto-write: records route `accept` and reach a destination
  instead of a queue nobody can clear.
- The binding constraint moves from scoring to **evidence coverage**. Accounts
  that abstain are honest but are supply a user never sees; the fix is upstream
  (a wider crawl, better selection), not in the scorer.
- A metric that cannot run says so and fails, rather than passing on an empty
  cohort.

## Alternatives considered

- **Keep escalating on every unfilled measure.** Rejected: it makes the product
  unusable and contradicts the spec's own `missing_signal`.
- **Report only the decided-only number.** Rejected: it hides the records sitting
  in a queue with no owner.
- **Score an abstention as a negative and report one number.** Rejected: it makes
  an honest "we could not tell" indistinguishable from a confident rejection.
