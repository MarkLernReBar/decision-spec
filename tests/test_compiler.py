"""Inference expansion, DNF compilation, and budget checks."""

from __future__ import annotations

import pytest

from decision_spec.compiler import (
    CompileError,
    InferenceError,
    best_clause,
    check_budget,
    compile_predicates,
    compile_spec,
    est_tokens,
    evaluate_dnf,
    expand_inferences,
    inference_issues,
    question_cost,
)
from decision_spec.models import NoulDecision, Predicate

INFERENCE = {
    "field": "frameworks",
    "gate": "trust_page",
    "gate_threshold": 0.5,
    "min_confidence": 0.3,
    "aggregation": "noisy_or",
    "capabilities": {
        "trust_page": "The vendor publishes a trust page.",
        "enterprise": "The site names enterprise customers.",
    },
    "catalog": {"soc2": "The source names SOC 2.", "iso": "The source names ISO 27001."},
    "capability_map": {
        "soc2": {"trust_page": 0.8, "enterprise": 0.4},
        "iso": {"trust_page": 0.6},
    },
}


def with_inference(make_spec, inference=INFERENCE):
    return make_spec(inferences=[inference])


def test_expand_generates_grouped_fields(make_spec):
    spec = with_inference(make_spec)
    expanded = expand_inferences(spec)
    fields = {decision.field for decision in expanded.decisions}
    assert {
        "frameworks:gate",
        "frameworks:cap_trust_page",
        "frameworks:cap_enterprise",
        "frameworks:item_soc2",
        "frameworks:item_iso",
    } <= fields
    # The original is untouched, so expansion is idempotent and reproducible.
    assert "frameworks:gate" not in {decision.field for decision in spec.decisions}


def test_expand_is_idempotent(make_spec):
    once = expand_inferences(with_inference(make_spec))
    twice = expand_inferences(once)
    assert [d.field for d in once.decisions] == [d.field for d in twice.decisions]


def test_double_expansion_via_compile_does_not_duplicate(make_spec):
    spec = with_inference(make_spec)
    compiled = compile_spec(expand_inferences(spec))
    assert len(compiled.decisions) == len({d.field for d in compiled.decisions})


def test_unknown_gate_capability_raises(make_spec):
    bad = dict(INFERENCE, gate="nope")
    with pytest.raises(InferenceError):
        expand_inferences(with_inference(make_spec, bad))


def test_unknown_map_item_raises(make_spec):
    bad = dict(INFERENCE, capability_map={"ghost": {"trust_page": 0.5}})
    with pytest.raises(InferenceError):
        expand_inferences(with_inference(make_spec, bad))


def test_unknown_map_capability_raises(make_spec):
    bad = dict(INFERENCE, capability_map={"soc2": {"ghost": 0.5}})
    with pytest.raises(InferenceError):
        expand_inferences(with_inference(make_spec, bad))


def test_empty_catalog_raises(make_spec):
    bad = dict(INFERENCE, catalog={})
    with pytest.raises(InferenceError):
        expand_inferences(with_inference(make_spec, bad))


def test_collision_with_declared_field_raises(make_spec):
    spec = with_inference(make_spec)
    # A declared decision that already owns a generated inference field name.
    spec.decisions.append(
        NoulDecision(
            field="frameworks:item_soc2",
            instructions="The source names SOC 2.",
            criteria={"true": "named", "false": "not named"},
        )
    )
    with pytest.raises(InferenceError):
        expand_inferences(spec)


def test_inference_issues_is_non_fatal(make_spec):
    bad = dict(INFERENCE, gate="nope")
    issues = inference_issues(with_inference(make_spec, bad))
    assert issues and "gate" in issues[0][1]


def test_question_cost_counts_each_inference_question_once(make_spec):
    spec = with_inference(make_spec)
    targets = [cost.target for cost in question_cost(spec)]
    generated = [t for t in targets if t.startswith("decision:frameworks:")]
    assert len(generated) == len(set(generated)) == 5  # gate + 2 caps + 2 items
    assert not [t for t in targets if t.startswith("inference:frameworks:")]


def test_est_tokens_conservative():
    assert est_tokens("") == 1
    assert est_tokens("abcd") == 2  # ceil(4 / 3)


def test_budget_report_over_budget(make_spec):
    spec = make_spec()
    spec.token_budget.question_max_tokens = 5
    report = check_budget(spec)
    assert report.over_budget
    with pytest.raises(CompileError):
        compile_spec(spec)


# -- DNF predicate compilation ----------------------------------------------


def predicates(*ids):
    return [
        Predicate(
            id=pid,
            text=f"Condition {pid}.",
            criteria_met="met",
            criteria_violated="violated",
            criteria_not_stated="not stated",
        )
        for pid in ids
    ]


def test_compile_predicates_normalizes(make_spec):
    spec = make_spec(
        predicates=predicates("a", "b", "c"),
        tier_rules=[
            {"tier": "A", "clauses_dnf": [["a", "!b"], ["a", "!b"]], "description": "x"},
        ],
    )
    compiled = compile_predicates(spec)
    # The duplicated clause is collapsed and remains a list of clauses.
    assert compiled.clauses["A"] == [["a", "!b"]]
    assert compiled.referenced() == {"a", "b"}


def test_compile_predicates_dangling_literal(make_spec):
    spec = make_spec(predicates=predicates("a"), tier_rules=[{"tier": "A", "clauses_dnf": [["a", "z"]]}])
    with pytest.raises(CompileError):
        compile_predicates(spec)


def test_compile_predicates_warns_on_empty_rule(make_spec):
    spec = make_spec(predicates=predicates("a"), tier_rules=[{"tier": "A", "clauses_dnf": []}])
    compiled = compile_predicates(spec)
    assert any("can never be reached" in warning for warning in compiled.warnings)


def test_compile_predicates_warns_on_unused(make_spec):
    spec = make_spec(
        predicates=predicates("a", "unused"),
        tier_rules=[{"tier": "A", "clauses_dnf": [["a"]]}],
    )
    compiled = compile_predicates(spec)
    assert any("referenced by no tier rule" in warning for warning in compiled.warnings)


def test_evaluate_dnf_or_of_and():
    # (a AND b) OR (c)
    clauses = [["a", "b"], ["c"]]
    assert evaluate_dnf(clauses, {"a": 1.0, "b": 1.0, "c": 0.0}) == pytest.approx(1.0)
    assert evaluate_dnf(clauses, {"a": 1.0, "b": 0.0, "c": 0.0}) == pytest.approx(0.0)
    assert evaluate_dnf(clauses, {"a": 0.5, "b": 0.5, "c": 0.0}) == pytest.approx(0.25)


def test_evaluate_dnf_negation():
    assert evaluate_dnf([["!a"]], {"a": 0.2}) == pytest.approx(0.8)
    assert evaluate_dnf([], {}) == 0.0


def test_evaluate_dnf_missing_posterior_is_zero():
    assert evaluate_dnf([["a"]], {}) == 0.0


def test_best_clause():
    assert best_clause([["a"], ["b"]], {"a": 0.3, "b": 0.9}) == pytest.approx(0.9)
