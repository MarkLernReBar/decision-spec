"""The YAML Decision Spec: one typed contract that a whole judgment run reads.

A spec is the unit of review and the unit of versioning. Gates, decisions,
measures, extractors, counters, derived labels, closed-set inferences, scoring,
routing, tiers, and the token budget all live in one file, so a change to what
the run believes is a new version rather than a silent edit.

Two conventions carry most of the design weight and are worth stating once:

* **Negation is data, not prose.** A question is always phrased positively; a
  negative reading is expressed with ``invert: true`` and flipped in code. The
  linter refuses a question that contains a negation word.
* **A score is a probability mass, not a share of points.** Components carry a
  ``max`` and a source; the earned value is derived from the probability
  distribution the source produced. See :mod:`decision_spec.scoring`.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

CRITERIA_SIDES = ("true", "false")


def _stringify_bool_keys(value: object) -> object:
    """Turn YAML's parse of a bare ``true:``/``false:`` key back into a string key.

    YAML reads an unquoted ``true`` key as the boolean ``True``, which would make
    a criteria mapping fail validation for a reason that has nothing to do with
    the criteria. Coercing here means a spec author never has to remember to
    quote the key.
    """
    if not isinstance(value, dict):
        return value
    out: dict = {}
    for key, item in value.items():
        if isinstance(key, bool):
            out["true" if key else "false"] = item
        else:
            out[key] = item
    return out


def _only_two_sides(value: dict[str, str]) -> dict[str, str]:
    """Reject any criteria key that is not one of the two sides of a yes/no question.

    A key such as ``certified`` on a Noul question is a third side of a question
    that has two, and would simply never be read, so it is rejected at parse time
    instead of silently ignored. Requiring *both* sides is the linter's job, so a
    partially written spec still parses and reports a readable violation.
    """
    unexpected = [key for key in value if key not in CRITERIA_SIDES]
    if unexpected:
        raise ValueError(
            f"criteria keys must be {list(CRITERIA_SIDES)!r}, got unexpected {unexpected!r}"
        )
    return value


#: Criteria for a yes/no question. Keys are constrained to ``true``/``false`` at
#: parse time, but the mapping stays a plain ``str``-keyed mapping so every lane
#: that reads it can share one type.
NoulCriteria = Annotated[
    dict[str, str],
    BeforeValidator(_stringify_bool_keys),
    AfterValidator(_only_two_sides),
]


class Status(StrEnum):
    """Authoring state of a question.

    ``calibrate`` means the question is not yet trusted against labeled data and
    must not reach a production destination until a threshold exists for it.
    """

    CONFIRMED = "confirmed"
    PROPOSED = "proposed"
    NEEDS_INPUT = "needs_input"
    CALIBRATE = "calibrate"


class Method(StrEnum):
    """How a question is answered. ``crosscheck_only`` keeps a band question
    that asks for a count, because a cross-check may legitimately compare
    magnitudes; every other method must avoid measurement wording."""

    NORMAL = "normal"
    CROSSCHECK_ONLY = "crosscheck_only"


class Primitive(StrEnum):
    """How a field's value is produced."""

    CHOICE = "choice"
    MULTI = "multi"
    NOUL = "noul"
    MEASURE = "measure"
    DERIVED = "derived"
    TEXT = "text"
    EXTRACT = "extract"


class Aggregation(StrEnum):
    """How capability evidence composes into a catalog-item probability."""

    MAX = "max"
    NOISY_OR = "noisy_or"


class MissingSignal(StrEnum):
    """What an absent value is worth.

    ``neutral`` prices it at half and lets the run continue; ``zero`` treats it
    as a real penalty. The routing rule reads this rather than overriding it, so
    a spec states once whether missing data blocks a write.
    """

    NEUTRAL = "neutral"
    ZERO = "zero"


class Curve(StrEnum):
    """How a numeric measure maps to component points."""

    LINEAR = "linear"
    TIERS = "tiers"


class Gate(BaseModel):
    """An asymmetric first-pass filter.

    An account is dropped only when P(positive) is below ``drop_below``;
    everything else passes, including uncertain cases. Silent supply loss is the
    failure mode this gate exists to avoid, so it is deliberately one-sided.
    """

    model_config = ConfigDict(populate_by_name=True)

    id: str = Field(min_length=1)
    type: Literal["noul"] = "noul"
    instructions: str = Field(min_length=1)
    criteria: NoulCriteria
    drop_below: float = Field(default=0.10, gt=0.0, lt=1.0)
    invert: bool = False
    status: Status = Status.NEEDS_INPUT


class NoulDecision(BaseModel):
    """A yes/no question answered as a calibrated probability."""

    model_config = ConfigDict(populate_by_name=True)

    field: str = Field(min_length=1)
    type: Literal["noul"] = "noul"
    group: str | None = None
    instructions: str = Field(min_length=1)
    criteria: NoulCriteria
    invert: bool = False
    method: Method = Method.NORMAL
    status: Status = Status.NEEDS_INPUT


class ChoiceDecision(BaseModel):
    """A one-of-N question with a declared option set.

    A choice must carry an escape option (a key starting with ``other``,
    ``unclear``, ``unknown`` or ``none``). Without one, an account the model
    cannot classify is forced onto a real option, which is how a confident wrong
    answer gets written.
    """

    model_config = ConfigDict(populate_by_name=True)

    field: str = Field(min_length=1)
    type: Literal["choice"] = "choice"
    group: str | None = None
    instructions: str = Field(min_length=1)
    options: dict[str, str]
    criteria: dict[str, str]
    method: Method = Method.NORMAL
    status: Status = Status.NEEDS_INPUT


Decision = Annotated[NoulDecision | ChoiceDecision, Field(discriminator="type")]


class Measure(BaseModel):
    """A numeric field filled by a declared waterfall of providers.

    ``excludes`` is not optional in spirit: every unexcluded count is an
    ambiguity bug waiting to happen. A measure with no value is absence of data,
    and the spec's ``scoring.missing_signal`` says what that is worth.
    """

    model_config = ConfigDict(populate_by_name=True)

    field: str = Field(min_length=1)
    waterfall: list[str] = Field(default_factory=list)
    unit: str = ""
    excludes: list[str] = Field(default_factory=list)
    crosscheck_field: str | None = None


class Signal(BaseModel):
    """A dated timing observation, judged rather than computed."""

    model_config = ConfigDict(populate_by_name=True)

    field: str = Field(min_length=1)
    kind: Literal["presence_noul", "dated_llm"] = "presence_noul"
    instructions: str = Field(min_length=1)
    criteria: NoulCriteria | None = None
    status: Status = Status.NEEDS_INPUT


class Extract(BaseModel):
    """A field filled by *selecting* one candidate span from the corpus.

    A regex produces candidate spans; the provider is asked a Choice question
    whose options are the candidate ids plus ``none``. The stored value is a
    substring of a stored chunk by construction, so a fabricated citation is not
    representable rather than merely checked for afterwards. ``none`` is a real
    answer and is preserved.
    """

    model_config = ConfigDict(populate_by_name=True)

    field: str = Field(min_length=1)
    role: str = Field(min_length=1)
    pattern: str
    value_group: str = ""
    context_chars: int = 90
    none_criteria: str = Field(min_length=1)
    excludes: list[str] = Field(default_factory=list)
    max_candidates: int = 40
    min_value: float | None = None
    status: Status = Status.NEEDS_INPUT

    @field_validator("pattern")
    @classmethod
    def _pattern_compiles(cls, value: str) -> str:
        import re

        try:
            re.compile(value)
        except re.error as error:  # pragma: no cover - message path
            raise ValueError(f"extract pattern does not compile: {error}") from error
        return value

    @field_validator("context_chars", "max_candidates")
    @classmethod
    def _positive(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("context_chars and max_candidates must be positive")
        return value


class Count(BaseModel):
    """A measure obtained by enumerating distinct entries, not by selecting a span.

    Some sources state no total but expose their inventory: a listing engine
    renders one URL per entry. The count is the number of distinct ``key`` group
    values the declared pattern matches across the corpus, so it is reproducible
    by re-running the pattern rather than asserted. ``min_entries`` is a floor on
    belief, not on size: one match is evidence of a partial page, not of a small
    operator.
    """

    model_config = ConfigDict(populate_by_name=True)

    field: str = Field(min_length=1)
    source: str = Field(min_length=1)
    entry_pattern: str
    key_group: str = "key"
    min_entries: int = 3
    max_entries: int = 5000
    status: Status = Status.NEEDS_INPUT

    @field_validator("entry_pattern")
    @classmethod
    def _pattern_has_key(cls, value: str) -> str:
        import re

        try:
            compiled = re.compile(value)
        except re.error as error:
            raise ValueError(f"count entry_pattern does not compile: {error}") from error
        if "key" not in (compiled.groupindex or {}):
            raise ValueError("count entry_pattern must have a named group 'key'")
        return value

    @field_validator("min_entries")
    @classmethod
    def _at_least_one(cls, value: int) -> int:
        if value < 1:
            raise ValueError("min_entries must be at least 1")
        return value

    @field_validator("max_entries")
    @classmethod
    def _max_at_least_floor(cls, value: int, info) -> int:
        floor = info.data.get("min_entries")
        if floor is not None and value < floor:
            raise ValueError("max_entries must be at least min_entries")
        return value


class Derived(BaseModel):
    """A field computed in code from what earlier stages already observed.

    No provider call, so no probability distribution: the value is a closed label
    and ``options`` documents what each one means. Provenance is the rows the
    value was read from.
    """

    model_config = ConfigDict(populate_by_name=True)

    field: str = Field(min_length=1)
    kind: Literal["page_coverage"] = "page_coverage"
    options: dict[str, str] = Field(default_factory=dict)
    status: Status = Status.NEEDS_INPUT


class Inference(BaseModel):
    """Closed-set capability inference (catalog x capability map).

    Open-ended "list what this company probably has" is generation, which cannot
    be audited. It becomes a System-1 judgment once the output space is a frozen
    ``catalog`` and the industry norms live in a versioned ``capability_map`` of
    weighted edges from capabilities to catalog items. The compiler expands a
    block into grouped Nouls; the evaluator composes per-item probabilities:
    an explicit catalog mention wins, otherwise the gate and the aggregation.
    """

    model_config = ConfigDict(populate_by_name=True)

    field: str = Field(min_length=1)
    gate: str | None = None
    gate_threshold: float = Field(default=0.5, ge=0.0, le=1.0)
    min_confidence: float = Field(default=0.3, ge=0.0, le=1.0)
    aggregation: Aggregation = Aggregation.MAX
    capabilities: dict[str, str] = Field(default_factory=dict)
    catalog: dict[str, str] = Field(default_factory=dict)
    capability_map: dict[str, dict[str, float]] = Field(default_factory=dict)
    status: Status = Status.NEEDS_INPUT

    @field_validator("capability_map")
    @classmethod
    def _weights_in_range(cls, value: dict[str, dict[str, float]]) -> dict[str, dict[str, float]]:
        for item_id, edges in value.items():
            for capability_id, weight in edges.items():
                if not 0.0 <= weight <= 1.0:
                    raise ValueError(
                        f"capability_map weight {capability_id!r} -> {item_id!r} must be"
                        f" within [0, 1], got {weight}"
                    )
        return value


class ScoringComponent(BaseModel):
    """One additive part of the score, worth at most ``max``.

    ``from`` names the field that feeds it; ``dq_if`` lists option values that
    zero the component; ``points`` optionally declares the author's own scale for
    a value with no probability distribution (a derived label or an inference
    summary). ``curve: tiers`` scores a numeric measure against the spec's tiers.
    """

    model_config = ConfigDict(populate_by_name=True)

    id: str = Field(min_length=1)
    max: int = Field(gt=0)
    from_: str = Field(alias="from", min_length=1)
    dq_if: list[str] = Field(default_factory=list)
    curve: Curve | None = None
    points: dict[str, float] | None = None


class Scoring(BaseModel):
    """The additive fit score and the bands it lands in."""

    model_config = ConfigDict(populate_by_name=True)

    components: list[ScoringComponent] = Field(default_factory=list)
    missing_signal: MissingSignal = MissingSignal.NEUTRAL
    bands: dict[str, int] = Field(default_factory=dict)
    verdicts: dict[str, str] = Field(default_factory=dict)
    weak_proof_penalty: float = 10.0

    @field_validator("components")
    @classmethod
    def _unique_component_ids(
        cls, value: list[ScoringComponent]
    ) -> list[ScoringComponent]:
        ids = [component.id for component in value]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate scoring component id")
        return value


class Tier(BaseModel):
    """A named numeric band. Tier names double as option keys for derived bands."""

    model_config = ConfigDict(populate_by_name=True)

    name: str = Field(min_length=1)
    field: str = Field(min_length=1)
    min_value: float
    max_value: float

    @model_validator(mode="after")
    def _ordered(self) -> Tier:
        if self.max_value < self.min_value:
            raise ValueError(f"tier {self.name!r}: max_value < min_value")
        return self


class Predicate(BaseModel):
    """A single atomic condition a DNF tier rule can reference.

    Criteria describe what observable evidence looks like on each side, plus the
    ``not_stated`` case, which is what makes abstention representable instead of
    forced onto ``false``.
    """

    model_config = ConfigDict(populate_by_name=True)

    id: str = Field(min_length=1)
    kind: Literal["required", "exclusion", "scale", "tier_factor"] = "required"
    text: str = Field(min_length=1)
    criteria_met: str = Field(min_length=1)
    criteria_violated: str = Field(min_length=1)
    criteria_not_stated: str = Field(min_length=1)
    bound_fields: list[str] = Field(default_factory=list)


class TierRule(BaseModel):
    """A declarative DNF tier rule: an OR of AND-clauses over predicate ids.

    A leading ``!`` on a literal negates it. An empty clause list means the rule
    cannot fire, which the compiler reports rather than letting it pass silently.
    """

    model_config = ConfigDict(populate_by_name=True)

    tier: str = Field(min_length=1)
    clauses_dnf: list[list[str]] = Field(default_factory=list)
    description: str = ""


class Routing(BaseModel):
    """Routing policy: which fields must be settled, and the operating thresholds."""

    model_config = ConfigDict(populate_by_name=True)

    must_fields: list[str] = Field(default_factory=list)
    priority_tiers: list[str] = Field(default_factory=list)
    accept_threshold: float = Field(default=0.7, ge=0.0, le=1.0)
    dq_threshold: float = Field(default=0.7, ge=0.0, le=1.0)


class TokenBudget(BaseModel):
    """Per-question and per-state token ceilings, checked at compile time."""

    model_config = ConfigDict(populate_by_name=True)

    question_max_tokens: int = Field(default=4000, gt=0)
    state_max_tokens: int = Field(default=24000, gt=0)
    model_context_tokens: int = Field(default=32000, gt=0)


class DecisionSpec(BaseModel):
    """The compiled contract. Immutable per version; a change is a new version."""

    model_config = ConfigDict(populate_by_name=True)

    spec: str = Field(min_length=1)
    version: int = Field(default=1, ge=1)
    provider_model: str = Field(min_length=1)
    gates: list[Gate] = Field(default_factory=list)
    decisions: list[Decision] = Field(default_factory=list)
    measures: list[Measure] = Field(default_factory=list)
    signals: list[Signal] = Field(default_factory=list)
    extract: list[Extract] = Field(default_factory=list)
    counts: list[Count] = Field(default_factory=list)
    derived: list[Derived] = Field(default_factory=list)
    inferences: list[Inference] = Field(default_factory=list)
    predicates: list[Predicate] = Field(default_factory=list)
    tier_rules: list[TierRule] = Field(default_factory=list)
    scoring: Scoring | None = None
    routing: Routing = Field(default_factory=Routing)
    tiers: list[Tier] = Field(default_factory=list)
    token_budget: TokenBudget = Field(default_factory=TokenBudget)

    @model_validator(mode="after")
    def _unique_ids(self) -> DecisionSpec:
        gate_ids = [gate.id for gate in self.gates]
        if len(gate_ids) != len(set(gate_ids)):
            raise ValueError("duplicate gate id")
        decision_fields = [decision.field for decision in self.decisions]
        if len(decision_fields) != len(set(decision_fields)):
            raise ValueError("duplicate decision field")
        predicate_ids = [predicate.id for predicate in self.predicates]
        if len(predicate_ids) != len(set(predicate_ids)):
            raise ValueError("duplicate predicate id")
        return self

    def produced_fields(self) -> set[str]:
        """Every field some part of the spec can produce a value for."""
        fields = {decision.field for decision in self.decisions}
        fields |= {gate.id for gate in self.gates}
        fields |= {measure.field for measure in self.measures}
        fields |= {extract.field for extract in self.extract}
        fields |= {count.field for count in self.counts}
        fields |= {derived.field for derived in self.derived}
        fields |= {inference.field for inference in self.inferences}
        fields |= {signal.field for signal in self.signals}
        return fields

    def decision_for(self, field: str) -> Decision | None:
        """The decision that produces ``field``, if any (ignores generated ones)."""
        for decision in self.decisions:
            if decision.field == field:
                return decision
        return None
