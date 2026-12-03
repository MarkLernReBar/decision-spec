# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-03

Initial release.

### Added

- **One typed contract.** `DecisionSpec` (`models.py`) validates a YAML decision
  model: gates, `noul`/`choice` decisions, measures, extractors, counters,
  derived labels, closed-set inferences, predicates and DNF tier rules, scoring
  components, routing thresholds, tiers, and the token budget. Criteria keys are
  constrained to `true`/`false` at parse time, and YAML's boolean reading of a
  bare `true:` key is coerced back to a string.
- **Linter** (`linter.py`): one rule per known failure shape, including a
  rejected `provider_model` containing `latest` (`RULE_MODEL_PIN`), criteria that
  state a verdict, negation in a positively phrased question, missing escape
  options, and question-budget overruns.
- **Compiler** (`compiler.py`): inference expansion into grouped Nouls, DNF
  predicate compilation, tier-rule warnings, and per-question token estimates.
- **Four execution lanes**: `extract.py` selects a value from candidate spans so
  a fabricated citation is not representable; `counting.py` enumerates distinct
  entry keys with a persisted, re-derivable basis; `inferences.py` composes a
  closed catalog from capability evidence; `derived.py` labels what code can
  already see, with no model call.
- **Probability-mass scoring** (`scoring.py`): each component earns
  `max * P(acceptable)`, credit-weighted for escape options, with readiness
  reported separately from the fit score.
- **Routing** (`routing.py`): an asymmetric gate that drops only below
  `drop_below`, an explicit `no_evidence` abstention, a rejudge path for
  low-confidence fields, and escalation that annotates rather than drops.
- **Calibration** (`calibration.py`): conformal admit thresholds from labeled
  records with a finite-sample conservative precision bound, plus label-free
  diagnostics (coverage, spread, entropy, abstention rate).
- **Providers** (`client.py`): `HTTPDecisionProvider` over a JSON contract with
  retry, `Retry-After` handling, and backoff; the pinned model is sent on every
  attempt and the server's resolved model is recorded on every response.
  `MockProvider` and `LexicalProvider` run the whole pipeline offline.
- **CLI** (`cli.py`): `decision-spec validate`, `compile`, and `eval`.
- **PEP 561 typing**: the package ships `py.typed` and type-checks clean under
  `mypy src --ignore-missing-imports`.
- **CI** (`.github/workflows/ci.yml`): lint, type-check, test, and package build
  on Python 3.11 through 3.14.
- An offline end-to-end demo (`examples/demo.py`) and a domain-neutral example
  spec (`examples/vendor_eval.yaml`).
- Architecture documentation and eleven ADRs under `docs/`.

[0.1.0]: https://github.com/MarkLernReBar/decision-spec/releases/tag/v0.1.0