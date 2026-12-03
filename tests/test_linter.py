"""One test per lint rule: a clean spec, then exactly one thing broken."""

from __future__ import annotations

from decision_spec.linter import (
    RULE_BUDGET,
    RULE_COUNTING,
    RULE_CRITERIA,
    RULE_DATES,
    RULE_ESCAPE,
    RULE_INFERENCE,
    RULE_MODEL_PIN,
    RULE_NEGATION,
    RULE_PLACEHOLDER,
    RULE_SCORED_FIELD,
    RULE_SINGLE_IDEA,
    RULE_TIER_RULE,
    RULE_TIERED_CURVE,
    RULE_UNSCORED,
    errors_only,
    lint_spec,
)
from decision_spec.models import Inference, Method, NoulDecision, ScoringComponent, TierRule


def rules(spec) -> set[int]:
    return {violation.rule for violation in lint_spec(spec)}


def test_clean_spec_has_no_violations(make_spec):
    assert lint_spec(make_spec()) == []


def test_negation_rule(make_spec):
    spec = make_spec()
    spec.decisions[1].instructions = "Documentation never states multi-factor authentication."
    assert RULE_NEGATION in rules(spec)


def test_counting_rule(make_spec):
    spec = make_spec()
    spec.decisions[1].instructions = "The site lists the number of employees at the company."
    assert RULE_COUNTING in rules(spec)


def test_counting_allowed_for_crosscheck_only(make_spec):
    spec = make_spec()
    spec.decisions[1].instructions = "The site states the number of employees."
    spec.decisions[1].method = Method.CROSSCHECK_ONLY
    assert RULE_COUNTING not in rules(spec)


def test_dates_rule(make_spec):
    spec = make_spec()
    spec.decisions[1].instructions = "The vendor published a notice in the last 12 months."
    assert RULE_DATES in rules(spec)


def test_single_idea_rule(make_spec):
    spec = make_spec()
    spec.decisions[1].instructions = (
        "Documentation states multi-factor authentication and single sign-on are supported."
    )
    assert RULE_SINGLE_IDEA in rules(spec)


def test_escape_rule(make_spec):
    spec = make_spec()
    spec.decisions[0].options = {"certified": "An audit report is linked."}
    spec.decisions[0].criteria = {"certified": "A trust page links a report."}
    assert RULE_ESCAPE in rules(spec)


def test_criteria_missing_rule(make_spec):
    spec = make_spec()
    del spec.decisions[1].criteria["true"]
    assert RULE_CRITERIA in rules(spec)


def test_criteria_cannot_state_a_verdict(make_spec):
    spec = make_spec()
    spec.decisions[1].criteria["true"] = "The vendor qualifies as a fit here."
    assert RULE_CRITERIA in rules(spec)


def test_budget_rule(make_spec):
    spec = make_spec()
    spec.token_budget.question_max_tokens = 5
    assert RULE_BUDGET in rules(spec)


def test_state_budget_rule(make_spec):
    spec = make_spec()
    spec.token_budget.state_max_tokens = 5
    assert RULE_BUDGET in rules(spec)


def test_scored_field_with_no_producer(make_spec):
    spec = make_spec()
    spec.scoring.components.append(ScoringComponent(id="ghost", max=10, **{"from": "ghost"}))
    assert RULE_SCORED_FIELD in rules(spec)


def test_tiered_curve_without_tiers(make_spec):
    spec = make_spec()
    spec.scoring.components.append(
        ScoringComponent(id="mfa_tiers", max=10, curve="tiers", **{"from": "mfa"})
    )
    assert RULE_TIERED_CURVE in rules(spec)


def test_model_must_be_pinned(make_spec):
    spec = make_spec()
    spec.provider_model = "typesafe/jev-latest"
    assert RULE_MODEL_PIN in rules(spec)


def test_placeholder_rule(make_spec):
    spec = make_spec()
    spec.decisions[1].instructions = "Documentation states [FEATURE] is supported."
    assert RULE_PLACEHOLDER in rules(spec)


def test_unscored_field_is_advisory(make_spec):
    spec = make_spec()
    spec.decisions.append(
        NoulDecision(
            field="extra",
            instructions="Documentation states an audit log is exported.",
            criteria={"true": "A docs page lists exports.", "false": "No export is documented."},
        )
    )
    violations = lint_spec(spec)
    assert any(v.rule == RULE_UNSCORED and v.severity == "advisory" for v in violations)
    assert errors_only(violations) == []


def test_inference_reference_error(make_spec):
    spec = make_spec()
    spec.inferences.append(
        Inference(
            field="caps",
            gate="missing_capability",
            capabilities={"c": "The vendor publishes a trust page."},
            catalog={"i": "The source names SOC 2."},
        )
    )
    assert RULE_INFERENCE in rules(spec)


def test_tier_rule_dangling_literal(make_spec):
    spec = make_spec()
    spec.tier_rules.append(TierRule(tier="A", clauses_dnf=[["does_not_exist"]]))
    assert RULE_TIER_RULE in rules(spec)


def test_advisories_do_not_fail_the_build(make_spec):
    spec = make_spec()
    spec.predicates = []
    spec.tier_rules = [TierRule(tier="A", clauses_dnf=[])]
    violations = lint_spec(spec)
    assert errors_only(violations) == []
    assert all(v.severity == "advisory" for v in violations)
