"""Asymmetric gate, abstention, confident-escape rejudge, escalation-never-drops."""

from __future__ import annotations

import pytest

from decision_spec.models import Gate, MissingSignal
from decision_spec.routing import (
    Route,
    annotate,
    confident_escape,
    gate_outcome,
    priority_tier,
    route_account,
)
from decision_spec.scoring import DecisionValue


def settled(value="certified", probability=0.9):
    return DecisionValue(
        value=value,
        probabilities={"certified": probability, "unclear": 1 - probability},
        confidence=probability,
    )


def measured(value="20", confidence=0.9):
    return DecisionValue(value=value, confidence=confidence)


def test_gate_is_asymmetric():
    gate = Gate(
        id="g",
        instructions="The company sells software to businesses.",
        criteria={"true": "a", "false": "b"},
        drop_below=0.1,
    )
    assert gate_outcome(gate, 0.05).passed is False
    assert gate_outcome(gate, 0.15).passed is True
    assert gate_outcome(gate, 0.9).passed is True


def test_gate_invert_reads_the_other_side():
    gate = Gate(
        id="g",
        instructions="The company sells software to businesses.",
        criteria={"true": "a", "false": "b"},
        drop_below=0.1,
        invert=True,
    )
    assert gate_outcome(gate, 0.05).passed is True  # effective 0.95
    assert gate_outcome(gate, 0.95).passed is False  # effective 0.05


def test_no_evidence_when_empty_or_explicitly_absent(make_spec):
    spec = make_spec()
    assert route_account(spec, {}, "D").action == "no_evidence"
    assert route_account(spec, {"mfa": DecisionValue()}, "D", evidence=False).action == "no_evidence"


def test_rejudge_on_low_confidence_must_field(make_spec):
    spec = make_spec()
    values = {"posture": settled(probability=0.4), "seats": DecisionValue(value="20")}
    route = route_account(spec, values, "C")
    assert route.action == "rejudge"
    assert "posture" in route.reason


def test_missing_measure_is_allowed_when_missing_signal_is_neutral(make_spec):
    spec = make_spec()
    values = {"posture": settled(), "page_status": DecisionValue(value="live")}
    route = route_account(spec, values, "C")
    assert route.action in {"accept", "escalate", "rejudge"}
    assert route.action == "accept"
    assert "unfilled" in route.reason


def test_missing_measure_blocks_when_missing_signal_is_zero(make_spec):
    spec = make_spec()
    spec.scoring.missing_signal = MissingSignal.ZERO
    values = {"posture": settled()}
    route = route_account(spec, values, "C")
    assert route.action == "rejudge"
    assert "seats" in route.reason


def test_confident_escape_triggers_rejudge(make_spec):
    spec = make_spec()
    escape = DecisionValue(
        value="unclear", probabilities={"unclear": 0.95, "certified": 0.05}, confidence=0.95
    )
    assert confident_escape(spec, "posture", escape)
    route = route_account(spec, {"posture": escape, "seats": DecisionValue(value="20")}, "C")
    assert route.action == "rejudge"
    assert "unsettled" in route.reason


def test_escalate_on_priority_tier(make_spec):
    spec = make_spec()
    values = {"posture": settled(), "seats": measured("20")}
    route = route_account(spec, values, "C")
    assert route.action == "escalate"
    assert route.priority_tier == "big"


def test_escalate_on_top_band(make_spec):
    spec = make_spec()
    spec.routing.priority_tiers = []
    values = {"posture": settled(), "seats": measured("1")}
    route = route_account(spec, values, "A")
    assert route.action == "escalate"
    assert "band A" in route.reason


def test_accept_when_settled_and_not_priority(make_spec):
    spec = make_spec()
    spec.routing.priority_tiers = []
    values = {"posture": settled(), "seats": measured("1")}
    route = route_account(spec, values, "C")
    assert route.action == "accept"
    assert route.dropped is False


def test_route_rejects_dropped(make_spec):
    with pytest.raises(ValueError):
        Route(action="escalate", reason="x", dropped=True)


def test_annotate_never_drops_and_carries_annotations():
    route = Route(action="escalate", reason="review")
    record = annotate(route, reviewer="risk-team", note="checked")
    assert record["action"] == "escalate"
    assert record["dropped"] is False
    assert record["annotations"] == {"reviewer": "risk-team", "note": "checked"}


def test_priority_tier_reads_the_first_matching_tier(make_spec):
    spec = make_spec()
    assert priority_tier(spec, {"seats": DecisionValue(value="50")}) == "big"
    assert priority_tier(spec, {"seats": DecisionValue(value="3")}) == "small"
    assert priority_tier(spec, {"seats": DecisionValue(value="not a number")}) == ""
