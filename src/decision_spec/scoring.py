"""Scoring: a component is worth ``max * P(acceptable)``, not a share of points.

The bug this module is written against is subtle and was found only by measuring
a real cohort. A component's ``max`` was split evenly across its acceptable
options and then multiplied by the answer's probabilities. Because probabilities
sum to one, that expression is a weighted *average* of the shares, bounded by the
largest share: a 30-point component could never earn more than a fifth of its
declared value, however certain the answer, and a whole band became unreachable
for reasons nothing in the spec or the tests could see.

So the rule is stated plainly:

* A multi-option component earns ``max * P(acceptable)`` where "acceptable" is
  credit-weighted: a real option earns the component, a ``dq_if`` option earns
  nothing, and an **escape option earns the neutral half**. ``unclear`` means the
  evidence did not settle it, which is the case the neutral half exists for.
  Without that, scoring the raw mass hands full marks to an account the model
  could not classify.
* A component that declares ``points`` keeps the author's scale.
* A value with no distribution (a derived label, an inferred summary) is scored
  against the declared ``points`` by value, falling back to the neutral half when
  the value is not declared; an unexpected value is visible rather than silently
  worth zero.
* A numeric measure under ``curve: tiers`` ramps between the lowest tier floor
  and the highest closed ceiling, and saturates: an open-ended top tier is full
  marks, not a division by infinity.

**Fit score and readiness are decoupled.** The fit score is what the evidence
says about the account. Readiness is how much evidence there was. A thin record
must not be able to look like a poor fit, so readiness is reported beside the
score and never added to it.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field

from decision_spec.models import (
    ChoiceDecision,
    Decision,
    DecisionSpec,
    MissingSignal,
    NoulDecision,
    ScoringComponent,
)

NEUTRAL_FRACTION = 0.5
ESCAPE_PREFIXES = ("other", "unclear", "unknown", "none")
DEFAULT_VERDICTS = {"A": "Fit", "B": "Fit", "C": "Nurture", "D": "Not a fit", "DQ": "Not a fit"}


@dataclass
class DecisionValue:
    """One field's decided value as the scorer reads it.

    ``probabilities`` is the distribution over option ids (empty for a derived
    label or a numeric measure). ``confidence`` is the provider's confidence in
    its own answer, which feeds only the readiness side, never the fit score.
    """

    value: str = ""
    probabilities: dict[str, float] = field(default_factory=dict)
    confidence: float = 0.0
    proof_status: str = "ok"
    source: str = ""


@dataclass
class Scored:
    """A fit score with its band, plus the readiness reading kept separate."""

    fit_score: float
    fit_band: str
    fit_verdict: str
    reason_code: str
    components: dict[str, float]
    readiness: float
    missing: list[str]
    dq_source: str = ""

    def as_dict(self) -> dict:
        return {
            "fit_score": self.fit_score,
            "fit_band": self.fit_band,
            "fit_verdict": self.fit_verdict,
            "reason_code": self.reason_code,
            "components": dict(self.components),
            "readiness": self.readiness,
            "missing": list(self.missing),
            "dq_source": self.dq_source,
        }


def parse_number(value: str) -> float | None:
    """Read a leading number out of a measured string like ``120 (approx)``."""
    digits = "".join(char for char in value.split("(")[0] if char.isdigit() or char == ".")
    try:
        return float(digits) if digits else None
    except ValueError:  # pragma: no cover - digits filter already guards this
        return None


def is_escape(option: str) -> bool:
    return option.lower().startswith(ESCAPE_PREFIXES)


def option_credit(component: ScoringComponent, option: str) -> float:
    """How much of the component a probability on ``option`` is worth."""
    if option in component.dq_if:
        return 0.0
    if is_escape(option):
        return NEUTRAL_FRACTION
    return 1.0


def source_kind(spec: DecisionSpec, field_name: str) -> str:
    """Which primitive produces a field, or ``unknown``."""
    if any(inference.field == field_name for inference in spec.inferences):
        return "inference"
    if any(measure.field == field_name for measure in spec.measures):
        return "measure"
    if any(count.field == field_name for count in spec.counts):
        return "measure"
    if any(derived.field == field_name for derived in spec.derived):
        return "derived"
    if any(extract.field == field_name for extract in spec.extract):
        return "extract"
    decision = spec.decision_for(field_name)
    if decision is not None:
        return decision.type
    return "unknown"


def _decision_options(decision: Decision | None, field_name: str) -> list[str]:
    if isinstance(decision, NoulDecision):
        return ["true", "false"]
    if isinstance(decision, ChoiceDecision):
        return list(decision.options)
    return []


def _distribution_for(
    spec: DecisionSpec, field_name: str, row: DecisionValue
) -> dict[str, float]:
    """The option distribution, with ``invert`` already applied.

    A positively phrased noul with ``invert: true`` is scored on the probability
    of the *false* side, so the flip lives here rather than in every component.
    """
    decision = spec.decision_for(field_name)
    probabilities = dict(row.probabilities)
    if isinstance(decision, NoulDecision) and decision.invert and probabilities:
        probabilities = {key: 1.0 - value for key, value in probabilities.items()}
    return probabilities


def measure_points(spec: DecisionSpec, component: ScoringComponent, value: float) -> float:
    """Tier-interpolated points for a numeric measure."""
    tiers = [tier for tier in spec.tiers if tier.field == component.from_]
    if not tiers:
        return NEUTRAL_FRACTION * component.max
    lo = min(tier.min_value for tier in tiers)
    closed = [tier.max_value for tier in tiers if math.isfinite(tier.max_value)]
    if not closed:
        return float(component.max)
    hi = max(closed)
    if hi <= lo:
        return float(component.max) if value >= hi else 0.0
    if value <= lo:
        return 0.0
    if value >= hi:
        return float(component.max)
    return (value - lo) / (hi - lo) * component.max


def points_by_value(
    spec: DecisionSpec, component: ScoringComponent, row: DecisionValue
) -> float:
    """Score a value with no distribution against the declared points map."""
    if component.points:
        return component.points.get(row.value, NEUTRAL_FRACTION * component.max)
    return NEUTRAL_FRACTION * component.max


def choice_points(spec: DecisionSpec, component: ScoringComponent, probabilities: Mapping[str, float]) -> float:
    """Scale a multi-option distribution to the component's declared max."""
    if component.points:
        return sum(
            probabilities.get(option, 0.0) * weight for option, weight in component.points.items()
        )
    options = _decision_options(spec.decision_for(component.from_), component.from_)
    return component.max * sum(
        probabilities.get(option, 0.0) * option_credit(component, option) for option in options
    )


def _mean_confidence(spec: DecisionSpec, values: Mapping[str, DecisionValue]) -> float:
    must = [field_name for field_name in spec.routing.must_fields if field_name in values]
    pool = must or list(values)
    if not pool:
        return 0.0
    return sum(values[field_name].confidence for field_name in pool) / len(pool)


def _score_component(
    spec: DecisionSpec,
    component: ScoringComponent,
    values: Mapping[str, DecisionValue],
    *,
    mean_confidence: float,
    dq_threshold: float,
) -> tuple[float, bool]:
    source = component.from_
    if source == "$confidence":
        return mean_confidence * component.max, False

    row = values.get(source)
    if row is None:
        missing_credit = (
            NEUTRAL_FRACTION if spec.scoring and spec.scoring.missing_signal == MissingSignal.NEUTRAL else 0.0
        )
        return missing_credit * component.max, False

    kind = source_kind(spec, source)
    if kind == "measure":
        value = parse_number(row.value)
        if value is not None and component.curve is not None:
            return measure_points(spec, component, value), False
        return points_by_value(spec, component, row), False

    if kind == "inference":
        if row.probabilities:
            survival = 1.0
            for probability in row.probabilities.values():
                survival *= 1.0 - max(0.0, min(1.0, float(probability)))
            return component.max * (1.0 - survival), False
        return points_by_value(spec, component, row), False

    if kind in ("choice", "noul"):
        probabilities = _distribution_for(spec, source, row)
        if not probabilities:
            return points_by_value(spec, component, row), False
        for option in component.dq_if:
            if probabilities.get(option, 0.0) >= dq_threshold:
                return 0.0, True
        if component.points:
            return choice_points(spec, component, probabilities), False
        if set(probabilities) == {"true", "false"}:
            return probabilities.get("true", 0.0) * component.max, False
        return choice_points(spec, component, probabilities), False

    # derived, extract, or an unknown primitive: a value with no distribution.
    return points_by_value(spec, component, row), False


def _abbreviate(component_id: str) -> str:
    return component_id.split("_")[0].upper()


def _band_for(scoring_spec, fit_score: float) -> str:
    for name, floor in sorted(scoring_spec.bands.items(), key=lambda item: -item[1]):
        if fit_score >= floor:
            return name
    return "D"


def score_account(
    spec: DecisionSpec,
    values: Mapping[str, DecisionValue],
    *,
    dq_threshold: float | None = None,
) -> Scored:
    """Score one account from its decided values.

    The fit score is the sum of component points. Readiness is computed from
    coverage and proof quality only, so a missing value can never move the fit
    score in either direction beyond the spec's own ``missing_signal`` policy.
    """
    scoring_spec = spec.scoring
    if scoring_spec is None:
        raise ValueError("spec has no scoring section")
    threshold = spec.routing.dq_threshold if dq_threshold is None else dq_threshold
    mean_confidence = _mean_confidence(spec, values)

    components: dict[str, float] = {}
    dq_source = ""
    for component in scoring_spec.components:
        earned, is_dq = _score_component(
            spec,
            component,
            values,
            mean_confidence=mean_confidence,
            dq_threshold=threshold,
        )
        components[component.id] = round(earned, 2)
        if is_dq and not dq_source:
            dq_source = component.id

    fit_score = round(sum(components.values()), 1)
    band = "DQ" if dq_source else _band_for(scoring_spec, fit_score)

    verdicts = dict(DEFAULT_VERDICTS)
    verdicts.update(scoring_spec.verdicts)
    if dq_source:
        reason_code = f"DQ-{_abbreviate(dq_source).lower()}"
    else:
        top = sorted(components.items(), key=lambda item: -item[1])[:3]
        reason_code = "FIT-" + "-".join(_abbreviate(comp_id) for comp_id, _ in top)

    missing = [field_name for field_name in spec.routing.must_fields if field_name not in values]
    settled = len(spec.routing.must_fields) - len(missing)
    coverage = settled / len(spec.routing.must_fields) if spec.routing.must_fields else 1.0
    weak = sum(1 for row in values.values() if row.proof_status == "weak")
    readiness = max(0.0, coverage * 100.0 - scoring_spec.weak_proof_penalty * weak)

    return Scored(
        fit_score=fit_score,
        fit_band=band,
        fit_verdict=verdicts.get(band, "Not a fit"),
        reason_code=reason_code,
        components=components,
        readiness=round(readiness, 1),
        missing=missing,
        dq_source=dq_source,
    )
