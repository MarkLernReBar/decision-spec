"""Probability-mass scoring, tier interpolation, derived values, readiness."""

from __future__ import annotations

import pytest

from decision_spec.inferences import Inference
from decision_spec.models import MissingSignal, NoulDecision, ScoringComponent
from decision_spec.scoring import DecisionValue, parse_number, score_account, source_kind


def dist(true_p: float) -> dict[str, float]:
    return {"true": true_p, "false": 1.0 - true_p}


def test_noul_is_max_times_probability(make_spec):
    spec = make_spec()
    scored = score_account(spec, {"mfa": DecisionValue(probabilities=dist(0.9))})
    assert scored.components["mfa"] == 27.0


def test_invert_reads_the_false_side(make_spec):
    spec = make_spec()
    spec.decisions[1].invert = True
    scored = score_account(spec, {"mfa": DecisionValue(probabilities=dist(0.9))})
    assert scored.components["mfa"] == pytest.approx(3.0)


def test_choice_earns_probability_mass_not_a_point_share(make_spec):
    spec = make_spec()
    scored = score_account(
        spec,
        {
            "posture": DecisionValue(
                probabilities={"certified": 0.6, "unclear": 0.2, "none_published": 0.2}
            )
        },
    )
    # 40 * (0.6*1.0 + 0.2*0.5 + 0.2*0.0) = 28.0. An even split could not exceed 20.
    assert scored.components["posture"] == pytest.approx(28.0)


def test_escape_option_earns_the_neutral_half(make_spec):
    spec = make_spec()
    scored = score_account(spec, {"posture": DecisionValue(probabilities={"unclear": 1.0})})
    assert scored.components["posture"] == pytest.approx(20.0)


def test_dq_if_zeroes_and_sets_the_dq_band(make_spec):
    spec = make_spec()
    scored = score_account(
        spec,
        {"posture": DecisionValue(probabilities={"none_published": 0.8, "certified": 0.2})},
    )
    assert scored.components["posture"] == 0.0
    assert scored.fit_band == "DQ"
    assert scored.reason_code.startswith("DQ-")


def test_tier_interpolation_and_open_top_saturates(make_spec):
    spec = make_spec()
    low = score_account(spec, {"seats": DecisionValue(value="4")})
    high = score_account(spec, {"seats": DecisionValue(value="40")})
    # Tiers: small [0, 9], big [10, inf). The ramp runs 0..9 then saturates.
    assert low.components["seats"] == pytest.approx(4 / 9 * 20, rel=1e-3)
    assert high.components["seats"] == pytest.approx(20.0)


def test_measure_with_no_tiers_is_neutral(make_spec):
    spec = make_spec()
    spec.tiers = []
    scored = score_account(spec, {"seats": DecisionValue(value="4")})
    assert scored.components["seats"] == pytest.approx(10.0)


def test_missing_signal_neutral_versus_zero(make_spec):
    neutral = make_spec()
    assert score_account(neutral, {}).components["posture"] == pytest.approx(20.0)
    strict = make_spec()
    strict.scoring.missing_signal = MissingSignal.ZERO
    assert score_account(strict, {}).components["posture"] == pytest.approx(0.0)


def test_derived_scored_by_value_then_neutral_fallback(make_spec):
    spec = make_spec()
    live = score_account(spec, {"page_status": DecisionValue(value="live")})
    unreachable = score_account(spec, {"page_status": DecisionValue(value="unreachable")})
    undeclared = score_account(spec, {"page_status": DecisionValue(value="weird")})
    assert live.components["page"] == pytest.approx(10.0)
    assert unreachable.components["page"] == pytest.approx(0.0)
    assert undeclared.components["page"] == pytest.approx(5.0)


def test_inference_component_scores_noisy_or_over_items(make_spec):
    spec = make_spec(
        inferences=[
            {
                "field": "frameworks",
                "capabilities": {"c": "cap"},
                "catalog": {"a": "item a", "b": "item b"},
                "capability_map": {"a": {"c": 1.0}, "b": {"c": 1.0}},
            }
        ]
    )
    spec.scoring.components.append(
        ScoringComponent(id="fw", max=20, **{"from": "frameworks"})
    )
    scored = score_account(
        spec,
        {"frameworks": DecisionValue(value="a;b", probabilities={"a": 0.5, "b": 0.5})},
    )
    assert scored.components["fw"] == pytest.approx(15.0)


def test_confidence_component_uses_mean_confidence(make_spec):
    spec = make_spec()
    spec.scoring.components.append(
        ScoringComponent(id="conf", max=10, **{"from": "$confidence"})
    )
    scored = score_account(spec, {"posture": DecisionValue(value="certified", confidence=0.8)})
    assert scored.components["conf"] == pytest.approx(8.0)


def test_readiness_is_decoupled_from_fit_score(make_spec):
    spec = make_spec()
    spec.decisions.append(
        NoulDecision(
            field="audit_log",
            instructions="Documentation states an audit log is exported.",
            criteria={"true": "A docs page lists exports.", "false": "No export is documented."},
        )
    )
    spec.routing.must_fields = ["posture", "seats", "audit_log"]
    full = {
        "posture": DecisionValue(value="certified", probabilities={"certified": 1.0}),
        "seats": DecisionValue(value="20"),
        "audit_log": DecisionValue(probabilities=dist(1.0)),
    }
    partial = {k: v for k, v in full.items() if k != "audit_log"}
    scored_full = score_account(spec, full)
    scored_partial = score_account(spec, partial)
    # The fit score is unaffected by the missing unscored field; only readiness moves.
    assert scored_full.fit_score == scored_partial.fit_score
    assert scored_full.readiness == 100.0
    assert scored_partial.readiness == pytest.approx(66.7)
    assert "audit_log" in scored_partial.missing


def test_bands_and_verdicts(make_spec):
    spec = make_spec()
    scored = score_account(
        spec,
        {
            "posture": DecisionValue(probabilities={"certified": 1.0}),
            "mfa": DecisionValue(probabilities=dist(1.0)),
            "seats": DecisionValue(value="20"),
            "page_status": DecisionValue(value="live"),
        },
    )
    assert scored.fit_score == pytest.approx(100.0)
    assert scored.fit_band == "A"
    assert scored.fit_verdict == "Fit"


def test_parse_number_and_source_kind(make_spec):
    spec = make_spec()
    assert parse_number("120 (approx)") == 120.0
    assert parse_number("n/a") is None
    assert source_kind(spec, "posture") == "choice"
    assert source_kind(spec, "mfa") == "noul"
    assert source_kind(spec, "seats") == "measure"
    assert source_kind(spec, "page_status") == "derived"
    assert source_kind(spec, "ghost") == "unknown"


def test_inference_source_kind(make_spec):
    spec = make_spec(
        inferences=[
            Inference(
                field="frameworks",
                capabilities={"c": "cap"},
                catalog={"a": "item"},
                capability_map={"a": {"c": 1.0}},
            )
        ]
    )
    assert source_kind(spec, "frameworks") == "inference"
