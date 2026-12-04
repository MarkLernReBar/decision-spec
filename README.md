# decision-spec

Compile a YAML decision model into executable, auditable judgments.

`decision-spec` turns a written rubric — *what counts as a good vendor, which
accounts are worth a rep's time, which records satisfy a policy* — into a typed
spec that a pipeline can run. Every field it produces is either **selected** from
a stored document, **enumerated** from a declared pattern, or **computed** in
code. Nothing is generated from a model's memory, and nothing is written without
a proof you can re-derive.

It is a small library, not a framework: a schema, a linter, a compiler, four
execution lanes, a scorer, a router, and a calibrator, all readable in an
afternoon.


## Demo Video

[![Watch decision-spec demo](assets/demo-poster.png)](assets/demo.mp4)

*[Watch the 15-second interactive product demo (MP4)](assets/demo.mp4)*

## The problem: prompt-and-parse

The default way to get a structured decision out of a language model is to ask
for JSON and parse it. That is generation, and it has three failure modes that
look identical to success in a database:

1. **It can invent a value.** Ask a model for a number and a quote and it can
   return a plausible number with a quote that does not appear in the source. If
   you check the quote afterwards, you have built a detector, not a guarantee.
2. **It hides its uncertainty.** A bare `"fit": true` carries no probability, so
   a confident wrong answer and a hesitant right one arrive looking the same.
3. **It drifts silently.** A prompt edit, a model version bump, or a paraphrase
   changes the answers, and nothing in the repository records what changed.

`decision-spec` is built the other way around. The judgment is a **System-1
decision model**: a typed contract with calibrated probabilities, compiled into
questions with a known shape, scored as a probability mass, and gated so that an
uncertain case is escalated rather than dropped. The document is the contract,
the run is its evaluation, and a change to the contract is a new version.

## What's in the box

| Lane | What it does | Why it's safe |
| --- | --- | --- |
| **Extract** | Selects a field's value from candidate spans a regex found in the text. | The stored value is a substring of a stored document by construction, so a fabricated citation is not representable. |
| **Counting** | Counts *distinct* entries a declared pattern matches. | The value is reproducible by re-running the pattern; the basis is persisted beside it. |
| **Inferences** | Composes a closed catalog from capability evidence. | An explicit mention wins; otherwise a versioned capability map implies it, with the probability written down. |
| **Derived** | Labels a source from what code can already see. | No model call, so it cannot hallucinate. |
| **Scoring** | Sums components as `max * P(acceptable)`. | The score is a probability mass, and readiness is reported separately. |
| **Routing** | Gate, abstain, rejudge, or escalate. | An uncertain account is escalated and annotated, never dropped. |

Plus a **linter** that fails a bad spec before it spends a run, a **compiler**
that expands inference blocks and DNF tier rules, and a **calibrator** that sets
an admit threshold from labeled records.

## The pipeline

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

Each arrow is a refusal, not just a handoff. The linter refuses a spec whose
questions are unanswerable; the compiler refuses one whose inferences cannot
expand; the four lanes refuse to produce a value with no evidence behind it; the
scorer refuses to call a share of points a probability; the gate refuses to drop
an uncertain account; and calibration refuses to hand out a threshold the labels
do not support.

## Why prompt-and-parse fails, in one worked example

A model asked to read a page and return a portfolio size returned `8` for a site
whose only relevant text was `3 COTTAGES` — the name of the retreat. The number
`8` is not in the page. A checker that looks for the quote catches it only if the
quote happens to be there.

The same page asked as a **selection** — *here are the spans a parser found;
which one fills this field, or none?* — returns `none`, because `8` is not among
the options and `none` is. Selection cannot produce a number that is not in the
text. That difference, not a better prompt, is the fix.

## Install

```sh
pip install "git+https://github.com/MarkLernReBar/decision-spec.git"
# or, from a checkout:
pip install -e ".[dev]"
```

Python 3.11+. Runtime dependencies: `pydantic`, `pyyaml`, `httpx`.

## Quickstart

```sh
decision-spec validate examples/vendor_eval.yaml
decision-spec compile  examples/vendor_eval.yaml --out compiled.yaml
decision-spec eval     examples/vendor_eval.yaml --corpus corpus.json
```

Run the whole thing with no key and no network:

```sh
PYTHONPATH=src python3 examples/demo.py
```

From Python:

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

## The spec at a glance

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

## Design principles

Each of these is the fix for a failure that was observed, not a preference. The
reasoning is recorded in [`docs/adr/`](docs/adr/).

1. **One typed contract per version.** Gates, decisions, measures, extractors,
   counters, inferences, scoring, routing, and the token budget live in one
   file. A change is a new version, never a silent edit.
2. **The gate is asymmetric.** Drop only below a floor; everything else passes,
   including the uncertain. Silent supply loss is the worst outcome, so the gate
   is deliberately one-sided.
3. **Pin the model.** Thresholds calibrated on one snapshot do not transfer to
   another, so `provider_model` must name a dated version and the linter rejects
   `latest`.
4. **Proof by construction.** A value is evidence: a span, a pattern, or a code
   computation. A citation that was never in the document is not representable.
5. **Escalation annotates, never drops.** A reviewer's output is written beside
   the pipeline's own decision. The worst case of a review is a wasted
   annotation, not a lost account.
6. **Inference over a closed set.** Open-ended "list what this company probably
   has" becomes auditable once the output space is a frozen catalog and the
   norms are a versioned capability map.
7. **A score is a probability mass.** A multi-option component earns
   `max * P(acceptable)`, credit-weighted so an escape option earns the neutral
   half. A share-of-points split caps the reachable score for reasons nothing
   can see.
8. **Abstention is a third outcome.** "No evidence was selected" is not "not a
   fit". An account with nothing to judge is never scored, banded, or written.
9. **Extract selects; it does not generate.** The parser's candidates are the
   weak link, so URLs and markdown are masked and the offer is bounded by
   `min_value` and `max_candidates`.
10. **Counting is enumeration.** Distinct keys across the whole corpus, with a
    belief floor and a persisted basis. A link count is a page count, and it was
    measured up to seven times low on the sites that matter.

## Calibration

A confidence number is not a threshold. `calibrate_threshold` takes labeled
records and picks the **lowest** admit threshold whose finite-sample conservative
precision meets a target. The conservative precision of admitting `k` records of
which `tp` are positive is `tp / (k + 1)` — five admissions with no error is
`5/6`, not `1.0`, until the sample is larger. When the bound cannot be reached,
the result says so (`bound_met=False`) and returns the most conservative
observed threshold instead of pretending.

Before any labels exist, `label_free_diagnostics` reports coverage, score spread,
distribution entropy, and the abstention rate — all of which say whether the run
is producing usable signal without a ground truth.

## Project layout

```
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
docs/adr/         the distilled decisions
```

## Development

```sh
ruff check src tests examples
mypy src --ignore-missing-imports
pytest -v
PYTHONPATH=src python3 examples/demo.py
```

The package ships `py.typed`, so downstream projects type-check against it.

## Documentation

- [`docs/architecture.md`](docs/architecture.md) — modules, data flow, and the
  spec lifecycle.
- [`docs/adr/`](docs/adr/) — the distilled architecture decisions.

## License

MIT © 2026 Mark Lerner.
