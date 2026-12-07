# decision-spec

**Selection over Generation makes hallucinated citations unrepresentable in the type system instead of relying on post-hoc prompt-and-parse checks.**
`decision-spec` compiles a versioned YAML decision model into four proof-bound execution lanes, probability-mass scoring, abstention as a third routing outcome, and finite-sample conformal calibration (`tp / (k + 1)`) on Python 3.11+ with `pydantic`, `pyyaml`, and `httpx`.

[![CI](https://github.com/MarkLernReBar/decision-spec/actions/workflows/ci.yml/badge.svg)](https://github.com/MarkLernReBar/decision-spec/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)
![Tests: 143 passed](https://img.shields.io/badge/tests-143%20passed-brightgreen)
![Deps: pydantic | pyyaml | httpx](https://img.shields.io/badge/deps-pydantic%20%7C%20pyyaml%20%7C%20httpx-informational)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

![decision-spec demo](assets/demo.gif)

[Watch full-resolution MP4](assets/demo.mp4)

## Why standard approaches break

Asking a language model for JSON and parsing the reply relies on generation. Its failures look identical to valid rows in a database.

| Failure mode | What naive setups do | What decision-spec guarantees mechanically |
| --- | --- | --- |
| Fabricated values and quotes | Ask an LLM for JSON and check quotes after generation. A model asked for portfolio size on a page reading "3 COTTAGES" returned `8`, a number absent from the text. | `select_extracts` offers only masked regex spans from stored chunks plus `none`. Every stored value is a verbatim substring of a stored document by construction. |
| Hidden uncertainty in booleans | Emit bare `"fit": true` or `false` flags, so a confident wrong answer and a hesitant right answer arrive looking identical. | `score_account` computes probability mass (`max * P(acceptable)`) and reports readiness apart from the score instead of treating a point share as a probability. |
| Missing evidence treated as rejection | Score thin or unreadable pages as zero and drop valid accounts from downstream queues without a trace. | `route_account` treats abstention (`no_evidence`) as a third outcome. An account with nothing to judge is never scored, banded, or written, and escalations only add annotations. |
| Unverified count hallucinations | Ask a model to count items or links across scraped pages, producing counts measured up to seven times low on dense sites. | `count_fields` enumerates distinct pattern keys across the corpus and persists the key basis so any audit can re-derive the count. |
| Overconfident thresholds and silent drift | Hardcode a raw confidence cutoff on unpinned `latest` models, where 5 clean admissions out of 5 looks like `1.00` precision. | `lint_spec` rejects `latest` model tags, and `calibrate_threshold` enforces finite-sample conservative precision `tp / (k + 1)`, scoring 5/5 as `5/6 = 0.833`. |

## Verify in 30 seconds

Install the package, run the 143-test suite, and execute the full offline pipeline with zero API keys and zero network access:

```sh
pip install -e ".[dev]"
pytest -q
PYTHONPATH=src python3 examples/demo.py
```

Or install directly from GitHub:

```sh
pip install "git+https://github.com/MarkLernReBar/decision-spec.git"
```

Run the CLI verbs against the bundled vendor-qualification spec:

```sh
decision-spec validate examples/vendor_eval.yaml
decision-spec compile  examples/vendor_eval.yaml --out compiled.yaml
decision-spec eval     examples/vendor_eval.yaml --corpus corpus.json
```

Excerpt from running `PYTHONPATH=src python3 examples/demo.py`:

```text
1. VALIDATE
   vendor-qualification v1: 0 error(s), 0 advisory
3. COUNTING (enumerate, deduplicate, record a basis)
   subprocessor_count = 3 (source=trust_center_subprocessors)
     basis: distinct=3;chunks=1;keys=amazon,cloudflare,snowflake
     re-derivable from the corpus: True
4. EXTRACT (select a span; never write one)
   1 candidate span(s) offered for 'incident_disclosure_days':
     incident_disclosure_days:0: '30 days'  <- cloudpeak.example:0
   selected incident_disclosure_days = '30' (P=0.90)
     verbatim substring of the cited chunk: True
6. SCORING and ROUTING  (cloudpeak.example)
   fit_score=81.8  band=A  verdict=Qualified
   route: escalate  (fit band A)
8. ABSTENTION  (northwind.example: a thin page with no security content)
   extract selected: nothing
   route: no_evidence (no evidence) / no_evidence (no chunks)
7. CALIBRATION (finite-sample threshold + label-free diagnostics)
   tau_admit=66.00  bound_met=False
   empirical=1.000  conservative(tp/(k+1))=0.833  wilson_lb=0.753
demo complete: validate -> compile -> counting -> extract -> inferences
-> scoring -> routing -> calibration, all offline
```

## Architecture and core mechanics

`decision-spec` evaluates a System-1 decision model as a versioned typed contract. Every arrow in the pipeline is a refusal point. The linter refuses unanswerable specs, the compiler refuses unexpandable inferences, the four lanes refuse values with no evidence behind them, the scorer refuses to call a point share a probability, the gate refuses to drop an uncertain account, and calibration refuses to emit a threshold that the labels do not support.

```mermaid
flowchart TD
    SPEC["YAML Spec<br/>one typed contract, one version, one pinned model"]
    LINT["Linter<br/>fail before the run spends a token"]
    COMPILE["Compiler<br/>expand inferences, compile DNF, check budget"]
    LANES{"every field is selected, enumerated, or computed"}
    EXTRACT["Extract<br/>pick a span that is already in the text"]
    COUNT["Counting<br/>count distinct keys, persist the basis"]
    INFER["Inferences<br/>compose a closed catalog"]
    DERIVED["Derived<br/>label from what code can see"]
    SCORE["Probability-Mass Scoring<br/>max * P(acceptable), readiness reported apart"]
    GATE["Asymmetric Gate<br/>drop only below the floor; abstain is a third outcome"]
    CAL["Calibration<br/>thresholds from labels, diagnostics without"]

    SPEC --> LINT --> COMPILE --> LANES
    LANES --> EXTRACT
    LANES --> COUNT
    LANES --> INFER
    LANES --> DERIVED
    EXTRACT --> SCORE
    COUNT --> SCORE
    INFER --> SCORE
    DERIVED --> SCORE
    SCORE --> GATE --> CAL
```

### Execution lanes

| Lane | What it does | Why it is safe |
| --- | --- | --- |
| Extract | Selects a field value from candidate spans a regex found in the text. | The stored value is a substring of a stored document by construction, so a fabricated citation is not representable. |
| Counting | Counts distinct entries that match a declared pattern. | Re-running the pattern reproduces the count, and the key basis is persisted beside it. |
| Inferences | Composes a closed catalog from capability evidence. | An explicit mention wins. Otherwise, a versioned capability map implies the item with its probability written down. |
| Derived | Labels a source from what code can already inspect. | No model call executes, so it cannot hallucinate. |
| Scoring | Sums components as `max * P(acceptable)`. | The score is a probability mass, and readiness is reported separately. |
| Routing | Applies gate, abstention, rejudge, or escalation rules. | An uncertain account is escalated and annotated, never dropped. |

Alongside the lanes, `lint_spec` rejects malformed contracts before spending a run, `compile_spec` expands inference blocks and DNF tier rules, and `calibrate_threshold` computes admit thresholds from labeled records.

### Python API example

```python
from decision_spec import (
    Chunk, DecisionValue, MockProvider,
    load_spec, lint_spec, compile_spec,
    select_extracts, count_fields, score_account, route_account,
)

spec = load_spec("examples/vendor_eval.yaml")
assert not [v for v in lint_spec(spec) if v.severity != "advisory"]
compiled = compile_spec(spec)

PAGE_TEXT = (
    "CloudPeak Trust Center. Incident response notifications are sent within 30 days. "
    "Subprocessors: amazon.com, cloudflare.com, snowflake.com. SOC 2 Type II certified."
)
chunks = [Chunk(id="c1", url="https://acme.test/security", text=PAGE_TEXT)]
values = {}

# Extract: the provider selects a candidate span or none.
for field, selected in select_extracts(spec.extract, chunks, MockProvider()).items():
    values[field] = DecisionValue(value=selected.value, confidence=selected.confidence)

# Counting: enumerate distinct keys with a persisted basis.
for field, counted in count_fields(spec, chunks).items():
    values[field] = DecisionValue(value=str(counted.value), confidence=0.8)

scored = score_account(spec, values)
route = route_account(spec, values, scored.fit_band)
print(scored.fit_score, scored.fit_band, scored.readiness, route.action)
```

### The spec at a glance

```yaml
spec: vendor-qualification
version: 1
provider_model: typesafe/jev-1.13      # pinned to a dated snapshot, never "latest"

gates:                                  # asymmetric: drop only below the floor
  - id: is_software_vendor
    instructions: The organization sells subscription software to businesses.
    criteria: {true: "A pricing page lists plans.", false: "The site sells a product."}
    drop_below: 0.1

decisions:
  - field: security_posture
    type: choice
    options: {certified: ..., in_progress: ..., none_published: ..., unclear: ...}
    criteria: {certified: "A trust page links a current report.", ...}

extract:                                # select a span, never write one
  - field: incident_disclosure_days
    pattern: "(?P<value>\\d{1,3})\\s*days"
    value_group: value
    none_criteria: The source states no notification period.

counts:                                 # enumerate distinct keys
  - field: subprocessor_count
    source: trust_center_subprocessors
    entry_pattern: "(?P<key>[a-z0-9-]+)\\.(?:com|io|net)"
    min_entries: 2

inferences:                             # closed-set capability map
  - field: compliance_frameworks
    gate: publishes_trust_center
    aggregation: noisy_or
    capabilities: {publishes_trust_center: ..., serves_enterprise: ...}
    catalog: {soc2: ..., iso27001: ...}
    capability_map: {soc2: {publishes_trust_center: 0.8, serves_enterprise: 0.4}}

scoring:
  missing_signal: neutral
  components:
    - {id: security_posture, max: 30, from: security_posture, dq_if: [none_published]}
    - {id: subprocessor_scale, max: 15, from: subprocessor_count, curve: tiers}
  bands: {A: 80, B: 65, C: 45, D: 0}
```

## Calibration

A raw confidence number is not an operating threshold. `calibrate_threshold` takes labeled records and selects the lowest admit threshold whose finite-sample conservative precision meets a target. The conservative precision of admitting `k` records where `tp` are positive is `tp / (k + 1)`. Five admissions with zero errors give `5/6 = 0.833`, not `1.0`, until the labeled sample grows. When the sample cannot reach the target bound, `calibrate_threshold` sets `bound_met=False` and returns the most conservative observed threshold instead of fabricating certainty.

Before labels exist, `label_free_diagnostics` reports coverage, score spread, distribution entropy, and abstention rate so you can verify whether a run produces usable signal without ground truth.

## Design principles

Each rule fixes an observed production failure and is documented in [`docs/adr/`](docs/adr/).

1. **One typed contract per version.** Gates, decisions, measures, extractors, counters, inferences, scoring, routing, and token budgets live in one file. A change requires a new version instead of a silent edit.
2. **Asymmetric gating.** Drop only below a floor and pass everything else, including uncertain cases. Silent supply loss is worse than a deferred review.
3. **Model pinning.** Thresholds calibrated on one snapshot do not transfer to another, so `provider_model` must name a dated version and `lint_spec` rejects `latest`.
4. **Proof by construction.** Every value binds to a span, a pattern match, or a code computation. A citation absent from the document is unrepresentable.
5. **Additive escalation.** A reviewer writes annotations beside the pipeline decision. The worst case of review is a wasted annotation, never a dropped account.
6. **Closed-set inference.** Open-ended guessing becomes auditable when the output space is a frozen catalog backed by a versioned capability map.
7. **Probability-mass scoring.** Each multi-option component earns `max * P(acceptable)`, with credit weighting so escape options earn the neutral half instead of distorting reachable maxima.
8. **Abstention as a third outcome.** Selecting no evidence is distinct from failing fit. An account with nothing to judge is never scored, banded, or written.
9. **Selection in extraction.** Because regex candidates bound what the model can see, URLs and markdown are masked and offers are bounded by `min_value` and `max_candidates`.
10. **Enumeration in counting.** `count_fields` deduplicates keys across the corpus with a belief floor and persisted basis instead of trusting link or page counts.

## Project layout

```text
src/decision_spec/
  models.py       the YAML schema and its validators
  linter.py       compile-time rules (one per known failure shape)
  compiler.py     inference expansion, DNF predicates, budget checks
  extract.py      masking, candidate generation, selection
  counting.py     distinct-key enumeration and the basis
  inferences.py   closed-set capability composition
  scoring.py      probability-mass scoring and readiness
  routing.py      gate, abstention, rejudge, escalation
  calibration.py  conformal thresholds and label-free diagnostics
  client.py       provider protocol, HTTP client, offline providers
  cli.py          validate / compile / eval
examples/         a domain-neutral spec and an offline end-to-end demo
tests/            one test per lint rule, per lane, and per CLI verb
docs/adr/         the distilled architecture decisions
```

## Development

```sh
ruff check src tests examples
mypy src --ignore-missing-imports
pytest -v
PYTHONPATH=src python3 examples/demo.py
```

The package ships `py.typed` (PEP 561) so downstream projects type-check against it directly.

## Documentation

- [Architecture overview](docs/architecture.md) covers modules, data flow, and the spec lifecycle.
- [Architecture decision records](docs/adr/) record the observed failures behind each rule.

<!-- PORTFOLIO_STACK_START -->
## Part of the Proof-Carrying Agents stack

This repository belongs to **Layer 1. Honest perception, prospect intelligence, and grounded decisions** in Mark Lerner's open-source [Proof-Carrying Agents portfolio](https://github.com/MarkLernReBar). Every repository replaces prompt guesswork with a mechanical check you can verify offline.

| Repository | Mechanical guarantee |
| --- | --- |
| [openprospect](https://github.com/MarkLernReBar/openprospect) | Open-source, provider-agnostic B2B prospect research and enrichment plugin for Claude Code, Codex, Cursor, and Antigravity (8 skills, 10 MCP tools) |
| [domain-footprint-probe](https://github.com/MarkLernReBar/domain-footprint-probe) | Zero-LLM operational software fingerprinter, static-plus-XHR inventory counter, zero-eval recipe compiler, and public registry clients |
| [localcrawl](https://github.com/MarkLernReBar/localcrawl) | Self-hosted, SSRF-hardened Firecrawl-compatible API, CLI, Python SDK, and MCP server |
| [conformal-discovery-bandit](https://github.com/MarkLernReBar/conformal-discovery-bandit) | Cold-start conformal threshold calibrator, 4-channel SPRT discovery bandit, and ground-truth-free decision-drift ledger |
| **decision-spec** (this repo) | YAML decision compiler with selection over generation and conformal calibration |
| [evidence-web](https://github.com/MarkLernReBar/evidence-web) | SSRF DNS-pinned web fetch, HTTP 200 CAPTCHA guards, and CDP render checks |
| [quotebank](https://github.com/MarkLernReBar/quotebank) | Zero-AWS TypeScript HMAC search relays, R2 Page Bank, DO pacer, and 0ms quote verification |
| [fact-truth-spine](https://github.com/MarkLernReBar/fact-truth-spine) | Prompt-injection HTML sanitizer, exact-offset UUIDv5 fact spine, 6-stage eligibility DAG, and 9-dim supply safety |
| [mail-oracle](https://github.com/MarkLernReBar/mail-oracle) | Pure-Python RFC 1035 DNS topology, 4-tier email lattice, and zero-false-verified QA |
| [measured-osint-skills](https://github.com/MarkLernReBar/measured-osint-skills) | Holdout-measured OSINT agent skills with explicit refusal contracts |
| [mobile-intel-waterfall](https://github.com/MarkLernReBar/mobile-intel-waterfall) | 4-tier early-stop mobile discovery waterfall with cached Twilio Lookup validation |

Explore all 6 layers and the complete 50-repository architecture map on the [MarkLernReBar profile](https://github.com/MarkLernReBar).
<!-- PORTFOLIO_STACK_END -->

## License

MIT License. Copyright (c) 2026 Mark Lerner. See [LICENSE](LICENSE).
