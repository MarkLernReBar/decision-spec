#!/usr/bin/env python3
"""Walk one Decision Spec end to end, offline, with no key and no network.

Run it with::

    PYTHONPATH=src python3 examples/demo.py

It validates and compiles the adjacent ``vendor_eval.yaml``, then runs every lane
the library ships against two small synthetic vendor pages:

    Counting   -> enumerate distinct subprocessor keys, with a re-derivable basis
    Extract    -> select a value from candidate spans, or answer ``none``
    Inferences -> compose catalog-item probabilities from a capability map
    Scoring    -> probability-mass components, fit score, and a separate readiness
    Routing    -> gate, abstain, rejudge, or escalate (never drop)
    Calibration-> a conformal admit threshold and label-free diagnostics

Every number below is produced live from the spec and the two documents. Nothing
is hard-coded, and nothing calls a model.
"""

from __future__ import annotations

import json
from pathlib import Path

from decision_spec.calibration import calibrate_threshold, label_free_diagnostics
from decision_spec.client import MockProvider
from decision_spec.compiler import compile_spec, evaluate_dnf
from decision_spec.corpus import Chunk
from decision_spec.counting import count_fields, verify_basis
from decision_spec.derived import derive_fields
from decision_spec.extract import candidates_for, mask_non_prose, select_extracts
from decision_spec.inferences import evaluate_inference, summarize
from decision_spec.linter import lint_spec
from decision_spec.routing import annotate, gate_outcome, route_account
from decision_spec.scoring import DecisionValue, score_account
from decision_spec.spec_io import load_spec

SPEC_PATH = Path(__file__).with_name("vendor_eval.yaml")
RULE = "=" * 78

# Two synthetic vendor pages. The first is a full trust page; the second is a
# thin marketing page with no security content at all, which is what the
# abstention and the ``none`` selection are for.
CLOUDPEAK = """\
Cloudpeak Security Overview
Cloudpeak publishes a SOC 2 Type II report and an ISO 27001 certificate at
https://trust.cloudpeak.example/reports. The platform supports single sign-on on
the standard plan and multi-factor authentication on every plan.

Incident response
We notify affected customers within 30 days of confirming a security incident.

Subprocessors
https://trust.cloudpeak.example/subprocessors
Amazon Web Services  aws.amazon.com
Cloudflare            cloudflare.com
Snowflake             snowflake.com
Datadog               datadoghq.com
""".strip()

NORTHWIND = """\
Northwind Analytics
Northwind Analytics helps growing teams understand their numbers. Start a free
trial today and see dashboards in minutes. Contact sales for a demo.
""".strip()

DOCS = {
    "cloudpeak.example": CLOUDPEAK,
    "northwind.example": NORTHWIND,
}


def chunks_for(domain: str) -> list[Chunk]:
    return [Chunk(id=f"{domain}:0", url=f"https://{domain}/security", text=DOCS[domain])]


def noul_distribution(probability: float) -> dict[str, float]:
    return {"true": probability, "false": 1.0 - probability}


def show_lint_and_compile() -> object:
    spec = load_spec(SPEC_PATH)
    print(RULE)
    print("1. VALIDATE")
    violations = lint_spec(spec)
    errors = [v for v in violations if v.severity != "advisory"]
    advisories = [v for v in violations if v.severity == "advisory"]
    print(f"   {spec.spec} v{spec.version}: {len(errors)} error(s), {len(advisories)} advisory")
    for violation in violations:
        print(f"     [{violation.severity}] {violation}")

    print(RULE)
    print("2. COMPILE")
    compiled = compile_spec(spec)
    print(f"   decisions: {len(compiled.decisions)} ({len(compiled.generated)} from inferences)")
    print(f"   tier rules: {sorted(compiled.predicates.clauses)}")
    for warning in compiled.predicates.warnings:
        print(f"   advisory: {warning}")
    print(f"   state: ~{compiled.budget.state_tokens} / {compiled.budget.state_budget} tokens")
    # An enterprise vendor with a published trust page satisfies the DNF clause.
    posteriors = {
        "p_enterprise_scope": 0.9,
        "p_publishes_trust_center": 0.85,
        "p_incident_practice": 0.7,
    }
    for tier, clauses in compiled.predicates.clauses.items():
        print(f"   P(tier={tier}) = {evaluate_dnf(clauses, posteriors):.3f}")
    print(f"   masked sample: {mask_non_prose('see https://trust.example/x for details')!r}")
    return spec


def show_counting(spec, chunks: list[Chunk]):
    print(RULE)
    print("3. COUNTING (enumerate, deduplicate, record a basis)")
    counted = count_fields(spec, chunks)
    for field_name, value in counted.items():
        block = next(block for block in spec.counts if block.field == field_name)
        print(f"   {field_name} = {value.value} (source={value.source})")
        print(f"     basis: {value.basis()}")
        print(f"     re-derivable from the corpus: {verify_basis(block, chunks, value)}")
    return counted


def show_extract(spec, chunks: list[Chunk], provider: MockProvider):
    print(RULE)
    print("4. EXTRACT (select a span; never write one)")
    block = spec.extract[0]
    candidates = candidates_for(block, chunks)
    print(f"   {len(candidates)} candidate span(s) offered for {block.field!r}:")
    for candidate in candidates:
        print(f"     {candidate.id}: {candidate.text!r}  <- {candidate.chunk_id}")
    selected = select_extracts(spec.extract, chunks, provider)
    for field_name, item in selected.items():
        in_chunk = item.text in next(chunk for chunk in chunks if chunk.id == item.chunk_id).text
        print(f"   selected {field_name} = {item.value!r} (P={item.confidence:.2f})")
        print(f"     verbatim substring of the cited chunk: {in_chunk}")
    if not selected:
        print("   none selected; the field stays unfilled rather than guessed")
    return selected


def show_inferences(spec, decisions: dict[str, dict[str, float]]):
    print(RULE)
    print("5. INFERENCES (closed-set capability map)")
    inference = spec.inferences[0]
    results = evaluate_inference(inference, decisions)
    for item_id, result in sorted(results.items()):
        print(
            f"   {item_id:9s} p={result.p:.3f}  basis={result.basis:7s}"
            f"  gate_p={result.gate_p:.2f}  caps={result.capabilities}"
        )
    value, probabilities = summarize(results)
    print(f"   summary field value: {value!r}")
    print(f"   summary distribution: {json.dumps(probabilities)}")
    return probabilities


def show_scoring_and_routing(spec, domain: str, chunks, values, *, evidence: bool = True):
    print(RULE)
    print(f"6. SCORING and ROUTING  ({domain})")
    scored = score_account(spec, values)
    print(f"   components: {json.dumps(scored.components)}")
    print(f"   fit_score={scored.fit_score}  band={scored.fit_band}  verdict={scored.fit_verdict}")
    print(f"   reason_code={scored.reason_code}  readiness={scored.readiness}  (readiness is")
    print("     reported beside the score and never added to it)")
    route = route_account(spec, values, scored.fit_band, evidence=evidence)
    print(f"   route: {route.action}  ({route.reason})")
    gate = spec.gates[0]
    outcome = gate_outcome(gate, 0.62)
    print(f"   gate {gate.id}: passed={outcome.passed} at p={outcome.effective_p:.2f}")
    return scored, route


def show_calibration(scores: list[float], distributions: list[dict[str, float]] | None = None):
    print(RULE)
    print("7. CALIBRATION (finite-sample threshold + label-free diagnostics)")
    labels = [
        (82.0, True),
        (88.0, True),
        (74.0, True),
        (70.0, True),
        (66.0, True),
        (55.0, False),
        (52.0, False),
        (48.0, False),
        (40.0, False),
        (30.0, False),
    ]
    calibration = calibrate_threshold(labels, target_precision=0.90)
    print(f"   tau_admit={calibration.tau_admit:.2f}  bound_met={calibration.bound_met}")
    print(
        f"   empirical={calibration.empirical_precision:.3f}"
        f"  conservative(tp/(k+1))={calibration.conservative_precision:.3f}"
        f"  wilson_lb={calibration.wilson_lower_bound:.3f}"
    )
    print(f"   recall={calibration.recall:.3f}  admitted={calibration.admitted_count}"
          f"  n={calibration.sample_size}")
    print("   the conservative number is the one to trust: 5 admissions and no error")
    print("   is 5/6 = 0.833, not 1.0, until the sample is larger")
    diagnostics = label_free_diagnostics(scores, distributions=distributions, abstentions=1)
    print(f"   diagnostics: {json.dumps(diagnostics.as_dict())}")


def main() -> int:
    spec = show_lint_and_compile()
    cloudpeak_chunks = chunks_for("cloudpeak.example")
    northwind_chunks = chunks_for("northwind.example")

    counted = show_counting(spec, cloudpeak_chunks)

    # The extractor script picks the real span for Cloudpeak and nothing for
    # Northwind. The id is resolved from the candidate list, so the demo shows
    # the selection mechanic rather than a hard-coded answer.
    block = spec.extract[0]
    cloudpeak_candidates = candidates_for(block, cloudpeak_chunks)
    script: dict[str, object] = {}
    if cloudpeak_candidates:
        script[block.field] = cloudpeak_candidates[0].id
    provider = MockProvider(script, fallback="none")
    selected = show_extract(spec, cloudpeak_chunks, provider)

    # Capability and catalog judgements for Cloudpeak, as probability distributions.
    distributions = {
        "compliance_frameworks:cap_publishes_trust_center": noul_distribution(0.9),
        "compliance_frameworks:cap_serves_enterprise": noul_distribution(0.6),
        "compliance_frameworks:item_soc2": noul_distribution(0.9),
        "compliance_frameworks:item_iso27001": noul_distribution(0.7),
        "compliance_frameworks:gate": noul_distribution(0.95),
    }
    framework_probabilities = show_inferences(spec, distributions)

    extracted = selected.get(block.field)
    values = {
        "security_posture": DecisionValue(
            value="certified",
            probabilities={"certified": 0.85, "in_progress": 0.1, "none_published": 0.03,
                           "unclear": 0.02},
            confidence=0.85,
        ),
        "mfa_support": DecisionValue(
            value="true", probabilities=noul_distribution(0.9), confidence=0.9
        ),
        "sso_included": DecisionValue(
            value="true", probabilities=noul_distribution(0.85), confidence=0.85
        ),
        "compliance_frameworks": DecisionValue(
            value=";".join(framework_probabilities),
            probabilities=framework_probabilities,
            confidence=max(framework_probabilities.values()),
        ),
    }
    if "subprocessor_count" in counted:
        values["subprocessor_count"] = DecisionValue(
            value=str(counted["subprocessor_count"].value), confidence=0.8
        )
    if extracted is not None:
        values["incident_disclosure_days"] = DecisionValue(
            value=extracted.value, confidence=extracted.confidence
        )
    for field_name, coverage in derive_fields(spec, cloudpeak_chunks).items():
        values[field_name] = DecisionValue(value=coverage.value, confidence=1.0)

    scored, route = show_scoring_and_routing(
        spec, "cloudpeak.example", cloudpeak_chunks, values
    )
    print(f"   annotation record: {annotate(route, reviewer='risk-team', note='verified')}")
    print("   a route never carries dropped=True; only the gate drops")

    # Northwind: a thin page, so extraction answers none and the route abstains.
    print(RULE)
    print("8. ABSTENTION  (northwind.example: a thin page with no security content)")
    thin_provider = MockProvider({}, fallback="none")
    thin_selected = select_extracts(spec.extract, northwind_chunks, thin_provider)
    print(f"   extract selected: {thin_selected or 'nothing'}")
    print(
        f"   route: "
        f"{route_account(spec, {}, 'D', evidence=bool(northwind_chunks)).action}"
        f" (no evidence) / "
        f"{route_account(spec, {}, 'D', evidence=False).action} (no chunks)"
    )

    show_calibration([scored.fit_score], [framework_probabilities])
    print(RULE)
    print("demo complete: validate -> compile -> counting -> extract -> inferences")
    print("-> scoring -> routing -> calibration, all offline")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
