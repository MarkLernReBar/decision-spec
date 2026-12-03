"""Routing: decide what to do with an account, and never drop one by accident.

Three ideas, each the result of a measured failure:

**The gate is asymmetric.** An account is dropped only when the probability it is
a fit falls below ``drop_below``. Everything else passes, including uncertain
cases. A symmetric gate loses more good accounts for the same junk reduction, and
silent supply loss is the worst failure a filtering pipeline can ship: the
account that should have passed is simply gone, and nobody sees it.

**Abstention is a third outcome.** "No evidence was selected" is not "not a fit".
An account with nothing to judge is routed to ``no_evidence`` and is never
scored, banded, or written. A metric that counts abstentions as drops and a
metric that hides them are both choices made silently; the honest design names
the third outcome and lets each metric decide how to count it.

**Escalation annotates, never drops.** The reviewer's output is written as an
annotation beside the pipeline's own decision. Final authority stays with the
gate and the score. The worst case of an escalation is then a wasted annotation,
not a lost account, which is the trade this pipeline is willing to make.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from decision_spec.models import DecisionSpec, Gate, MissingSignal
from decision_spec.scoring import DecisionValue, is_escape

ACTIONS = ("accept", "rejudge", "escalate", "no_evidence")


@dataclass
class GateOutcome:
    """Whether the gate dropped the account, and the probability it read."""

    passed: bool
    effective_p: float
    reason: str

    @property
    def dropped(self) -> bool:
        return not self.passed


@dataclass
class Route:
    """The routing decision. ``dropped`` is always false: routing never drops."""

    action: str
    reason: str
    priority_tier: str = ""
    annotations: dict = field(default_factory=dict)
    dropped: bool = False

    def __post_init__(self) -> None:
        if self.action not in ACTIONS:
            raise ValueError(f"unknown route action {self.action!r}")
        # A routing decision is never a drop; only the gate drops. Asserting it
        # here means a bug that tries to set it is caught at construction.
        if self.dropped:
            raise ValueError("a Route never drops an account; escalation annotates")

    def as_dict(self) -> dict:
        return {
            "action": self.action,
            "reason": self.reason,
            "priority_tier": self.priority_tier,
            "dropped": self.dropped,
        }


def gate_probability(gate: Gate, probability: float) -> float:
    """The probability the gate actually reads, with ``invert`` applied."""
    value = max(0.0, min(1.0, float(probability)))
    return 1.0 - value if gate.invert else value


def gate_outcome(gate: Gate, probability: float) -> GateOutcome:
    """Pass unless the effective probability is below the gate's floor."""
    effective = gate_probability(gate, probability)
    if effective < gate.drop_below:
        return GateOutcome(
            passed=False,
            effective_p=effective,
            reason=f"{gate.id}: p={effective:.3f} below {gate.drop_below:.2f}",
        )
    return GateOutcome(passed=True, effective_p=effective, reason=f"{gate.id}: passed")


def priority_tier(spec: DecisionSpec, values: Mapping[str, DecisionValue]) -> str:
    """The first declared tier whose range contains a decided numeric value."""
    from decision_spec.scoring import parse_number

    for tier in spec.tiers:
        row = values.get(tier.field)
        if row is None:
            continue
        value = parse_number(row.value)
        if value is None:
            continue
        if tier.min_value <= value <= tier.max_value:
            return tier.name
    return ""


def confident_escape(
    spec: DecisionSpec, field_name: str, row: DecisionValue, *, threshold: float = 0.7
) -> bool:
    """True when the top answer is an escape option.

    A confident escape answer is not a settled one: the model is sure the
    evidence does not say, which is exactly the account worth asking about twice.
    Confidence below the threshold is ordinary low confidence and is already
    caught by the accept threshold.
    """
    if not row.probabilities:
        return False
    top = max(row.probabilities, key=lambda option: row.probabilities[option])
    return is_escape(top) and row.probabilities[top] >= threshold


def _measure_fields(spec: DecisionSpec) -> set[str]:
    return {measure.field for measure in spec.measures} | {count.field for count in spec.counts}


def route_account(
    spec: DecisionSpec,
    values: Mapping[str, DecisionValue],
    fit_band: str,
    *,
    accept_threshold: float | None = None,
    evidence: bool = True,
) -> Route:
    """Route one account after scoring.

    ``evidence=False`` (or an empty value set) is an abstention: the account is
    not scored and is never written. A must choice or noul with no value is a
    pipeline defect and triggers a rejudge; a must measure with no value is
    absence of data, and the spec's ``missing_signal`` already prices that, so it
    is recorded and allowed through.
    """
    if not evidence or not values:
        return Route(action="no_evidence", reason="no evidence selected for any facet")

    accept = spec.routing.accept_threshold if accept_threshold is None else accept_threshold
    missing_is_acceptable = (
        spec.scoring is not None and spec.scoring.missing_signal == MissingSignal.NEUTRAL
    )
    measures = _measure_fields(spec)

    low: list[str] = []
    unfilled: list[str] = []
    for field_name in spec.routing.must_fields:
        row = values.get(field_name)
        if row is None:
            if field_name in measures and missing_is_acceptable:
                unfilled.append(field_name)
            else:
                low.append(field_name)
            continue
        if row.confidence < accept:
            low.append(field_name)
        elif confident_escape(spec, field_name, row, threshold=accept):
            low.append(f"{field_name}(unsettled)")
    if low:
        return Route(action="rejudge", reason=f"low confidence on {','.join(low)}")

    tier_name = priority_tier(spec, values)
    if tier_name and tier_name in spec.routing.priority_tiers:
        return Route(action="escalate", reason="priority tier", priority_tier=tier_name)

    scoring = spec.scoring
    top_band = "A"
    if scoring is not None and scoring.bands:
        top_band = max(scoring.bands, key=lambda name: scoring.bands[name])
    if fit_band == top_band:
        return Route(action="escalate", reason=f"fit band {fit_band}")

    reason = "all must fields confident"
    if unfilled:
        reason += f"; measures unfilled: {','.join(sorted(unfilled))}"
    return Route(action="accept", reason=reason)


def annotate(route: Route, **fields: object) -> dict:
    """Produce the persisted record for a route.

    An escalation carries annotations beside the pipeline's own decision; it
    never sets ``dropped``. This is the enforcement point for the
    escalation-never-drops rule, so a caller cannot accidentally turn a review
    queue item into a lost account.
    """
    record = route.as_dict()
    record["dropped"] = False
    if fields:
        record["annotations"] = dict(fields)
    return record
