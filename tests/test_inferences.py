"""Closed-set inference: max vs noisy_or, gating, explicit-wins, and the floor."""

from __future__ import annotations

import pytest

from decision_spec.inferences import evaluate_inference, evaluate_inferences, summarize
from decision_spec.models import Aggregation, Inference


def make_inference(**overrides) -> Inference:
    data = {
        "field": "caps",
        "gate": "trust",
        "gate_threshold": 0.5,
        "min_confidence": 0.3,
        "aggregation": "max",
        "capabilities": {"trust": "Publishes a trust page.", "scale": "Serves enterprise."},
        "catalog": {"soc2": "Names SOC 2.", "iso": "Names ISO 27001."},
        "capability_map": {"soc2": {"trust": 0.8, "scale": 0.5}, "iso": {"trust": 0.6}},
    }
    data.update(overrides)
    return Inference.model_validate(data)


def dist(**probabilities: float) -> dict[str, dict[str, float]]:
    return {field: {"true": p, "false": 1.0 - p} for field, p in probabilities.items()}


def test_max_aggregation_is_default_and_robust():
    inference = make_inference()
    decisions = dist(**{"caps:gate": 1.0, "caps:cap_trust": 0.5, "caps:cap_scale": 0.5})
    results = evaluate_inference(inference, decisions)
    # max(0.5 * 0.8, 0.5 * 0.5) = 0.4; correlated edges do not compound.
    assert results["soc2"].p == pytest.approx(0.4)
    assert results["soc2"].basis == "implied"


def test_noisy_or_compounds_independent_edges():
    inference = make_inference(aggregation="noisy_or")
    decisions = dist(**{"caps:gate": 1.0, "caps:cap_trust": 0.5, "caps:cap_scale": 0.5})
    results = evaluate_inference(inference, decisions)
    # 1 - (1 - 0.4)(1 - 0.25) = 0.55
    assert results["soc2"].p == pytest.approx(0.55)


def test_explicit_mention_wins_over_implied():
    inference = make_inference()
    decisions = dist(
        **{
            "caps:gate": 1.0,
            "caps:cap_trust": 0.5,
            "caps:cap_scale": 0.5,
            "caps:item_soc2": 0.95,
        }
    )
    results = evaluate_inference(inference, decisions)
    assert results["soc2"].p == pytest.approx(0.95)
    assert results["soc2"].basis == "named"


def test_gate_below_threshold_suppresses_implied_but_not_named():
    inference = make_inference()
    decisions = dist(
        **{
            "caps:gate": 0.2,
            "caps:cap_trust": 1.0,
            "caps:cap_scale": 1.0,
            "caps:item_iso": 0.9,
        }
    )
    results = evaluate_inference(inference, decisions)
    assert "soc2" not in results  # implied and gated out
    assert results["iso"].p == pytest.approx(0.9)  # explicit survives
    assert results["iso"].basis == "named"


def test_min_confidence_drops_the_tail():
    inference = make_inference(min_confidence=0.5)
    decisions = dist(**{"caps:gate": 1.0, "caps:cap_trust": 0.4, "caps:cap_scale": 0.4})
    results = evaluate_inference(inference, decisions)
    assert results == {}


def test_no_gate_means_implied_always_applies():
    inference = make_inference(gate=None, capability_map={"soc2": {"trust": 1.0}})
    decisions = dist(**{"caps:cap_trust": 0.7})
    results = evaluate_inference(inference, decisions)
    assert results["soc2"].p == pytest.approx(0.7)


def test_summarize_orders_by_probability():
    inference = make_inference()
    decisions = dist(
        **{
            "caps:gate": 1.0,
            "caps:cap_trust": 1.0,
            "caps:cap_scale": 1.0,
            "caps:item_iso": 0.45,
        }
    )
    results = evaluate_inference(inference, decisions)
    value, probabilities = summarize(results)
    assert value == "soc2;iso"
    assert probabilities["soc2"] == pytest.approx(0.8)
    assert probabilities["iso"] == pytest.approx(0.6)


def test_evaluate_inferences_over_a_list():
    inference = make_inference()
    results = evaluate_inferences([inference], dist(**{"caps:gate": 1.0, "caps:cap_trust": 1.0}))
    assert set(results) == {"caps"}


def test_aggregation_enum_exported():
    assert Aggregation.NOISY_OR == "noisy_or"
