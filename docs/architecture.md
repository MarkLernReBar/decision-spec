# Architecture

`decision-spec` is a pipeline with one contract and four ways to fill a field.
This document describes the modules, the data flow, and the invariants each stage
is responsible for.

## The one contract

A run reads exactly one artifact: a **Decision Spec** (`models.DecisionSpec`), a
YAML document pinned to a version and a model snapshot. Everything else — the
corpus, the provider, the thresholds — is an input a caller supplies or a
decision the spec declares. The spec is the unit of review, the unit of
versioning, and the object the linter and compiler operate on.

Its sections:

| Section | Meaning |
| --- | --- |
| `gates` | Asymmetric first-pass filters. |
| `decisions` | `noul` (yes/no probability) and `choice` (one of N) questions. |
| `measures` | Numeric fields with a provider waterfall and `excludes`. |
| `extract` | Fields filled by selecting a candidate span. |
| `counts` | Fields filled by enumerating distinct entries. |
| `derived` | Fields computed in code from stored state. |
| `inferences` | Closed-set capability blocks. |
| `predicates` / `tier_rules` | Atomic conditions and DNF tier rules over them. |
| `scoring` | Additive components, bands, and the missing-signal policy. |
| `routing` | Must-settle fields and the operating thresholds. |
| `tiers` | Named numeric bands for tier interpolation. |
| `token_budget` | Per-question and per-state ceilings. |

## Stages

```
                 spec.yaml
                    │
          ┌─────────▼─────────┐
          │  spec_io.load_spec │  parse + validate (never rewrites)
          └─────────┬─────────┘
                    │
          ┌─────────▼─────────┐
          │    linter.lint     │  fail before spending a run
          └─────────┬─────────┘
                    │
          ┌─────────▼─────────┐
          │  compiler.compile  │  expand inferences, compile DNF, check budget
          └─────────┬─────────┘
                    │
   ┌────────────────┼───────────────────────────────────┐
   │                │                                   │
┌──▼───┐      ┌─────▼─────┐      ┌──────────┐      ┌─────▼─────┐
│extract│      │ counting  │      │ derived  │      │ questions │
│select │      │ enumerate │      │ label    │      │ provider  │
└──┬───┘      └─────┬─────┘      └────┬─────┘      └─────┬─────┘
   │                │                 │                  │
   │                │                 │        ┌─────────▼─────────┐
   │                │                 │        │ inferences.compose │
   │                │                 │        └─────────┬─────────┘
   └────────────────┴─────────────────┴──────────────────┘
                    │
          ┌─────────▼─────────┐
          │  scoring.score     │  components -> fit score + readiness
          └─────────┬─────────┘
                    │
          ┌─────────▼─────────┐
          │  routing.route     │  gate / abstain / rejudge / escalate
          └─────────┬─────────┘
                    │
          ┌─────────▼─────────┐
          │ calibration        │  thresholds from labels; diagnostics without
          └───────────────────┘
```

## Modules

- **`models.py`** — the schema. Validators enforce what can be checked locally:
  an extract pattern compiles, a count pattern has a `key` group, capability
  weights lie in `[0, 1]`, gate `drop_below` is in `(0, 1)`, ids are unique.
  A `before` validator coerces YAML's boolean reading of a bare `true:` key back
  into a string, so an author never has to quote criteria keys.
- **`linter.py`** — deterministic rules, run on every version. Text rules catch
  the known-weak shapes for a System-1 judge (negation, counting, dates,
  compound questions). Structural rules catch specs that parse but cannot move:
  a scored component nothing produces, a tiered curve with no tiers, a choice
  with no escape option, criteria that are missing or state a verdict. Rule
  numbers are stable and each has a test.
- **`compiler.py`** — three jobs: expand inferences into grouped Nouls, compile
  DNF tier rules over atomic predicates, and check the token budget. Expansion
  is idempotent and validates every cross-reference; a dangling capability, a
  missing catalog item, or a collision fails loud.
- **`extract.py`** — masks non-prose, generates candidate spans, and asks a
  Choice question whose options are the candidate ids plus `none`. The winning
  span is verified to be a substring of the cited chunk before it is returned.
- **`counting.py`** — enumerates distinct `key` group values across the corpus,
  applies the `min_entries` belief floor, and records a re-derivable basis.
- **`inferences.py`** — composes per-item probabilities: an explicit mention
  wins, otherwise the gate times the aggregation over the capability map.
- **`derived.py`** — code-computed labels with no distribution.
- **`scoring.py`** — the probability-mass rule, tier interpolation, derived and
  inferred scoring, and the readiness reading kept separate from the fit score.
- **`routing.py`** — the asymmetric gate, the third abstention outcome, the
  confident-escape rejudge trigger, and the annotation shape that never drops.
- **`calibration.py`** — the conformal finite-sample threshold, a
  balanced two-class search, and label-free diagnostics.
- **`client.py`** — the `DecisionProvider` protocol, an HTTP provider, and two
  deterministic offline providers (scripted and lexical).
- **`cli.py`** — `validate`, `compile`, and `eval`, plus the offline evaluation
  engine the `eval` verb runs.

## Invariants

1. **A value has a proof class.** A span (extract), a pattern (counting), a code
   computation (derived), or a probability distribution (decisions). A field with
   none of these cannot be scored, and the linter says so.
2. **Expansion is idempotent.** Compiling an already-expanded spec regenerates
   the same decisions rather than reading them as collisions.
3. **The gate is the only thing that drops.** A `Route` cannot be constructed
   with `dropped=True`; escalation annotates.
4. **Fit and readiness never mix.** Readiness is reported beside the score and is
   never added into it.
5. **Abstention is explicit.** "No evidence" is a named outcome, not a low score.

## The spec lifecycle

```
author YAML  ->  validate (lint)  ->  compile  ->  run the lanes  ->  score
     ^                                                                    |
     |                                                                    v
     +------------------ new version on any change <---------- route / measure
```

A calibrated threshold belongs to a spec version *and* a model snapshot. Bumping
the model pin is a new version with a recalibration; it is never a silent edit.
