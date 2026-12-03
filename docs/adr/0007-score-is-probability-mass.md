# ADR 0007: A score is a probability mass, not a share of points

Status: accepted.

## Context

The first version of the scorer split a component's `max` evenly across its
acceptable options and multiplied by the answer's probabilities:

```python
share = comp.max / len(free)                       # 30 / 4 = 7.5
earned = sum(probabilities[o] * share for o in free)
```

Probabilities sum to one, so that expression is a weighted **average** of the
shares, bounded by the largest share. A 30-point component could never earn more
than a fifth of its declared value, however certain the answer. A whole band was
unreachable not because the criteria were hard but because 24 points could not be
earned by any record. Nothing in the spec or the tests could see it: the tests had
been written around the bug.

A second defect hid in the same code: a derived label has no probability
distribution, so it fell through to the neutral half regardless of its value,
even when the component declared a points map.

## Decision

- **A multi-option component earns `max * P(acceptable)`**, credit-weighted: a
  real option earns the component, a `dq_if` option earns nothing, and an
  **escape option earns the neutral half**. `unclear` means the evidence did not
  settle it, which is exactly the case the neutral half exists for. Scoring the
  raw acceptable mass would hand full marks to a record the model could not
  classify.
- **A component that declares `points` keeps the author's scale**, weighted by the
  distribution.
- **A value with no distribution is scored against the declared `points` by
  value**, falling back to the neutral half for an undeclared value, so an
  unexpected value is visible rather than silently worth zero.
- **A numeric measure under `curve: tiers` ramps between the lowest tier floor
  and the highest closed ceiling, then saturates.** An open-ended top tier is
  full marks, not a division by infinity.
- **Fit score and readiness are decoupled.** The fit score is what the evidence
  says; readiness is how much evidence there was and its proof quality. Readiness
  is reported beside the score and is never added into it.

## Consequences

- The declared `max` values are meaningful weights again, and the top band is
  reachable.
- Crediting an escape option at half moves borderline records out of the positive
  band: a tool that calls an unclassifiable record a fit is the failure that costs
  a user's trust, so the guardrail should catch exactly that.
- A record can score *below* the neutral placeholder when a real measurement is
  worse than knowing nothing. That is the ramp working as declared, and it is
  recorded here because it will otherwise be rediscovered as a bug.

## Alternatives considered

- **Keep the even split and raise every `max`.** Rejected: it leaves the scale
  wrong and makes the numbers meaningless as weights.
- **Require explicit per-option weights.** Deferred: it is a real improvement,
  but the weights are a judgment nobody has supplied, so the default stays
  neutral between options.
