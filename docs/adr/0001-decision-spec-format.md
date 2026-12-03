# ADR 0001: One typed Decision Spec per version

Status: accepted.

## Context

A judgment pipeline has stages that all need to agree on the same questions: a
gate, a set of facets, a measurement lane, a scorer, and a router. If each stage
carries its own prompt or its own field list, they drift. A change to one stage
is invisible to the others, and a run can no longer be reproduced from a single
artifact. Two further facts constrain the format:

- The judge has known-weak question shapes (negation, counting, dates, compound
  questions), so the format must be able to *express* a clean question and
  *reject* a weak one.
- A field's value can be produced in several fundamentally different ways
  (a probability, a selected span, an enumeration, a computation), and conflating
  them is how unprovable values get written.

## Decision

- One YAML **Decision Spec** per contract and version, holding `gates`,
  `decisions` (`noul` or `choice`), `measures`, `extract`, `counts`, `derived`,
  `inferences`, `predicates`/`tier_rules`, `scoring`, `routing`, `tiers`, and a
  `token_budget`, alongside a pinned `provider_model`.
- Negation is data, not prose: a question is phrased positively and carries
  `invert: true`; the client flips the probability in code.
- Every choice carries an escape option (a key starting with `other`, `unclear`,
  `unknown`, or `none`). Every question carries criteria that describe observable
  evidence, never a verdict label.
- The spec is immutable per version. A changed spec is a new version.
- Statuses (`confirmed`, `proposed`, `needs_input`, `calibrate`) travel with each
  question; `calibrate` never reaches a production destination.

## Consequences

- The linter and compiler can fail loud *before* a run spends money, instead of
  during it.
- Criteria text must be maintained per option. Generated criteria default to
  `needs_input` until a human reviews them.
- The format is more verbose than a prompt. That verbosity is the review surface.

## Alternatives considered

- **Free-form prompts per stage.** Rejected: no audit trail, no linter, silent
  drift across runs.
- **A JSON Schema per field instead of one spec.** Rejected: it duplicates the
  field vocabulary and loses the single compiled contract.
