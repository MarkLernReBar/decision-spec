# ADR 0002: The gate is asymmetric

Status: accepted.

## Context

A first-pass gate exists to avoid paying to evaluate obviously irrelevant
records. The obvious design is symmetric: keep the confident positives and the
confident negatives, and send only the uncertain middle onward. That design is
wrong for this pipeline, because the two errors are not equal.

Dropping a record that should have passed is **silent supply loss**: the account
simply never appears downstream, and nobody sees it. Letting an irrelevant record
through costs a cheap evaluation. A symmetric gate loses more good records for
the same reduction in junk.

## Decision

- A record is dropped only when the effective probability of a positive is below
  the gate's `drop_below` (default `0.10`). Everything else passes, **including
  the uncertain**.
- The effective probability applies `invert` in code, so an inverted gate reads
  the other side without the question containing a negation.
- The gate is the only component that drops. Every drop is attributable to a
  named gate and a recorded threshold, so supply loss is auditable rather than
  distributed across the pipeline.

## Consequences

- Most junk is filtered only when the judge is *confident* it is junk; borderline
  records cost a downstream evaluation. That is the intended trade: an evaluation
  is cheap, a lost record is not.
- The metric to defend is supply loss at or below a small target, measured with
  abstentions counted against it (see ADR 0008), not raw junk reduction.

## Alternatives considered

- **A symmetric threshold** (drop below `0.10` or above `0.90` on the negative).
  Rejected: it loses more good records for the same junk reduction.
- **Hard cutoffs on the fit score without probabilities.** Rejected: it loses the
  audit trail from evidence to decision and makes the gate unexplainable.
