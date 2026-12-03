# ADR 0006: Closed-set inference over a capability map

Status: accepted.

## Context

A common deliverable is "list what this company probably has" — equipment,
software, certifications, service lines. As free text, that is generation:
unauditable, hallucination-prone, expensive per record, and unbounded. But the
task is only open-ended because the output space was left open. Freeze the space
and move the domain knowledge out of the model's head and into the spec, and the
same task becomes a set of ordinary judgments.

## Decision

- An `inferences` block holds:
  - a **gate** capability ("is this even the kind of business that has this
    inventory"),
  - a set of **capability** questions (one per capability),
  - a frozen **catalog** of items (one question each: "does the source name X?"),
  - a **capability_map** of weighted edges from capabilities to catalog items.
- The compiler expands the block into grouped Nouls (`{field}:gate`,
  `{field}:cap_{id}`, `{field}:item_{id}`) so evidence selection, batching, the
  linter rules, caching, and the token budget apply to them unchanged.
- The evaluator composes per-item probabilities in code: an explicit mention
  wins (`named`); otherwise the gate at its threshold times the aggregation over
  the map edges. Aggregation is `max` by default because correlated capabilities
  must not compound; `noisy_or` is opt-in where edges are known independent.
  Items below `min_confidence` are dropped.
- Thresholds and every edge weight are bounded to `[0, 1]` and validated at load.
  Expansion validates every reference and fails loud on a dangling one.
- Growing the catalog is a spec version bump, never a runtime path. The catalog
  is proposed by an offline miner and frozen by a human.

## Consequences

- Every inferred item traces to a question, a probability, map weights, and a
  quote — an auditable row, not a paragraph.
- Correlated edges must use `max`; `noisy_or` on them overstates confidence.
- The evaluator adds no provider calls: the cost is the catalog plus capability
  questions already batched in the spec's budget.

## Alternatives considered

- **Runtime free-text list generation.** Rejected: unauditable, unbounded, and
  orders of magnitude more expensive per record.
- **One choice over N catalog options.** Rejected: it forces a single answer on a
  multi-label world and hits the option-count ceiling.
