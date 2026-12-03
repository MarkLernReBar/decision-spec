# ADR 0005: Escalation annotates, never drops

Status: accepted.

## Context

When the pipeline is unsure, it can hand a record to a more expensive reviewer or
a human. The tempting design gives that reviewer the final say, including the
power to reject. Measured against labeled data, that authority is dangerous: a
reviewer model allowed to override a verdict to "reject" agreed with the labels a
minority of the time on the cases it rejected, and its self-reported confidence
did not separate its right calls from its wrong ones. Letting it drop raised
supply loss several-fold while agreement barely moved.

The reviewer is useful, but not as a dropper. Its real value is the fields and
notes it can add and the evidence it can surface to a person.

## Decision

- The escalation lane **annotates, never drops**. Its output (a draft verdict, a
  confidence, a verbatim quote, notes) is written as annotations beside the
  pipeline's own decision, on the same record.
- Final authority stays with the asymmetric gate (ADR 0002) and the score
  (ADR 0007). A `Route` cannot be constructed with `dropped=True`.
- Escalation categories are namespaced: review escalations may be annotated and
  resumed automatically; operational escalations (unreachable source, crawl
  failure, provider unavailable) stay unresolved in a queue and are retried or
  surfaced, never silently resolved.
- A review is only resolved when a proof-backed annotation is persisted. A missing
  annotator, exhausted retries, or an unprovable quote leaves the item unresolved.

## Consequences

- The worst-case failure of the escalation lane is a wasted annotation, not a
  lost record.
- Reviewer output needs its own calibration before it could ever hold drop
  authority, and that calibration uses human feedback, not self-reported
  confidence.
- Agreement metrics reflect the gate and the score only; the review lane improves
  the quality of written fields, not the verdict.

## Alternatives considered

- **Reviewer as a tie-breaker with drop authority.** Rejected on measured
  precision: it converts review cost into supply loss.
- **No escalation lane at all.** Rejected: it fills the free-text fields and its
  annotations feed the learning loop.
