"""Compile-time linting: fail the spec before it spends a run.

Every rule here exists because a class of question is measurably unreliable when
asked of a model as free text, or because a structural gap silently caps what a
score can reach. The rules are cheap, deterministic, and run on every version, so
an author gets the same answer locally and in CI.

The text rules are not style preferences. Negations, counting, arithmetic,
date windows, and compound questions are the known-weak shapes for a
System-1 judge; each has a representation that works instead:

* negation -> phrase positively and set ``invert: true``
* counting / comparison -> move it to a measure lane and compute it
* dates / recency -> move it to code over extracted dates
* ``and`` / ``;`` -> one question per idea, combined in code

The structural rules catch specs that parse and lint clean but cannot move: a
scored component nothing produces, a tiered curve with no tiers, a choice with
no escape option, a question whose criteria are missing or state a verdict.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

from decision_spec.compiler import check_budget, inference_issues
from decision_spec.models import ChoiceDecision, DecisionSpec, Method

RULE_NEGATION = 1
RULE_COUNTING = 2
RULE_DATES = 3
RULE_SINGLE_IDEA = 4
RULE_ESCAPE = 5
RULE_CRITERIA = 6
RULE_BUDGET = 7
RULE_SCORED_FIELD = 8
RULE_TIERED_CURVE = 9
RULE_MODEL_PIN = 10
RULE_PLACEHOLDER = 11
RULE_UNSCORED = 12
RULE_INFERENCE = 13
RULE_TIER_RULE = 14

NEGATION = re.compile(r"\b(?:not|no|never|none|without|nor|cannot|\w+n't)\b", re.IGNORECASE)
COUNTING = re.compile(
    r"\b(?:how many|how much|number of|more than|less than|fewer than|at least|at most)\b"
    r"|\b(?:over|under|up to|count of)\b"
    r"|\b\d+\s*(?:or more|or fewer|plus|[-–—]|to)\s*\d*\b"
    r"|\b\d+\+\b",
    re.IGNORECASE,
)
DATES = re.compile(
    r"\bin the (?:last|past)\b"
    r"|\b(?:last|past|within|since|during)\s+(?:the\s+)?(?:\d+\s+)?(?:day|week|month|quarter|year)s?\b"
    r"|\brecent(?:ly)?\b"
    r"|\b20\d{2}\b"
    r"|\bdated\b",
    re.IGNORECASE,
)
MULTI_IDEA = re.compile(r"\band\b|;", re.IGNORECASE)
LABEL_LANGUAGE = re.compile(
    r"\b(?:fit|qualifies|qualified|qualifying|tier [a-d]|icp)\b", re.IGNORECASE
)
ESCAPE_KEYS = ("other", "unclear", "unknown", "none")


@dataclass
class Violation:
    """One lint finding. ``severity='advisory'`` does not fail the build."""

    rule: int
    target: str
    message: str
    severity: str = "error"

    def __str__(self) -> str:  # pragma: no cover - display convenience
        return f"[{self.severity}] rule {self.rule} {self.target}: {self.message}"


def _text_rules(target: str, instructions: str, method: Method | None) -> list[Violation]:
    out: list[Violation] = []
    if NEGATION.search(instructions):
        out.append(
            Violation(
                RULE_NEGATION, target, "question contains a negation; ask positively and set invert"
            )
        )
    if COUNTING.search(instructions) and method != Method.CROSSCHECK_ONLY:
        out.append(
            Violation(
                RULE_COUNTING,
                target,
                "question asks to count or compare; move it to a measure lane"
                " (crosscheck_only may keep a magnitude question)",
            )
        )
    if DATES.search(instructions):
        out.append(
            Violation(
                RULE_DATES,
                target,
                "question contains a date or recency window; move it to code over extracted dates",
            )
        )
    if MULTI_IDEA.search(instructions):
        out.append(
            Violation(
                RULE_SINGLE_IDEA,
                target,
                "question contains 'and' or ';'; split into one-idea questions and combine in code",
            )
        )
    return out


def _criteria_rules(
    target: str, criteria: Mapping[str, str], options: Mapping[str, str] | None
) -> list[Violation]:
    out: list[Violation] = []
    if options is None:
        sides = ("true", "false")
        for side in sides:
            if not str(criteria.get(side, "")).strip():
                out.append(Violation(RULE_CRITERIA, target, f"missing criteria text for '{side}'"))
        checked = [str(criteria.get(side, "")) for side in sides]
    else:
        checked = []
        for key in options:
            text = str(criteria.get(key, ""))
            checked.append(text)
            if not text.strip():
                out.append(
                    Violation(RULE_CRITERIA, target, f"missing criteria text for option '{key}'")
                )
    for text in checked:
        if text.strip() and LABEL_LANGUAGE.search(text):
            out.append(
                Violation(
                    RULE_CRITERIA,
                    target,
                    f"criteria states a verdict instead of what the evidence looks like: {text!r}",
                )
            )
    return out


def _escape_rules(target: str, options: Mapping[str, str]) -> list[Violation]:
    for key in options:
        if any(key.lower().startswith(prefix) for prefix in ESCAPE_KEYS):
            return []
    return [
        Violation(
            RULE_ESCAPE,
            target,
            f"choice has no escape option (one of {', '.join(ESCAPE_KEYS)})",
        )
    ]


def _placeholder_rules(target: str, texts: list[str]) -> list[Violation]:
    out: list[Violation] = []
    for text in texts:
        if "[" in str(text):
            out.append(
                Violation(RULE_PLACEHOLDER, target, f"placeholder survives: {text!r}")
            )
    return out


def _scoring_rules(spec: DecisionSpec) -> list[Violation]:
    """Structural rules about whether a score can move at all.

    A component whose source nothing produces can only ever earn its neutral
    half; a ``curve: tiers`` component with no tiers is a constant. Both are
    invisible to the text rules and both silently cap a spec's reachable score,
    so they are caught here rather than discovered as a flat run.
    """
    out: list[Violation] = []
    if spec.scoring is None:
        return out
    produced = spec.produced_fields()
    for component in spec.scoring.components:
        source = component.from_
        if source == "$confidence" or source in produced:
            continue
        out.append(
            Violation(
                RULE_SCORED_FIELD,
                f"scoring:{component.id}",
                f"scores {component.max} points from {source!r}, which no decision, measure,"
                " extract, count, derived field, or inference produces; it can only ever earn"
                " its neutral half",
            )
        )
    tiered = {
        component.from_ for component in spec.scoring.components if component.curve == "tiers"
    }
    declared = {tier.field for tier in spec.tiers}
    for field in sorted(tiered - declared):
        out.append(
            Violation(
                RULE_TIERED_CURVE,
                f"scoring:{field}",
                "uses curve: tiers but the spec declares no tiers for this field, so the curve"
                " is a constant and cannot rank accounts",
            )
        )
    return out


def _unscored_rules(spec: DecisionSpec) -> list[Violation]:
    """Advisory: a produced field nothing else reads.

    It is legal to declare an informational field, so this never fails a build.
    It is reported because an unscored field is often a component the author
    meant to add, and the cost of a missing component is a reachable band that
    nothing can reach.
    """
    used: set[str] = set()
    if spec.scoring is not None:
        used |= {component.from_ for component in spec.scoring.components}
    used |= set(spec.routing.must_fields)
    used |= {
        measure.crosscheck_field for measure in spec.measures if measure.crosscheck_field
    }
    for predicate in spec.predicates:
        used |= set(predicate.bound_fields)
    for inference in spec.inferences:
        used.add(inference.field)
    declared = {decision.field for decision in spec.decisions}
    declared |= {measure.field for measure in spec.measures}
    declared |= {extract.field for extract in spec.extract}
    declared |= {count.field for count in spec.counts}
    declared |= {derived.field for derived in spec.derived}
    declared |= {signal.field for signal in spec.signals}
    declared |= {inference.field for inference in spec.inferences}
    return [
        Violation(
            RULE_UNSCORED,
            f"field:{field}",
            "is produced but no scoring component, routing rule, or predicate reads it",
            severity="advisory",
        )
        for field in sorted(declared - used)
    ]


def _tier_rule_rules(spec: DecisionSpec) -> list[Violation]:
    from decision_spec.compiler import compile_predicates

    try:
        compiled = compile_predicates(spec)
    except ValueError as error:
        return [Violation(RULE_TIER_RULE, "tier_rules", str(error))]
    return [
        Violation(RULE_TIER_RULE, "tier_rules", warning, severity="advisory")
        for warning in compiled.warnings
    ]


def lint_spec(spec: DecisionSpec) -> list[Violation]:
    """Return every violation for a spec, errors first then advisories."""
    violations: list[Violation] = []

    for gate in spec.gates:
        target = f"gate:{gate.id}"
        violations.extend(_text_rules(target, gate.instructions, None))
        violations.extend(_criteria_rules(target, gate.criteria, None))
        violations.extend(_placeholder_rules(target, [gate.instructions, *gate.criteria.values()]))

    for decision in spec.decisions:
        target = f"decision:{decision.field}"
        options = decision.options if isinstance(decision, ChoiceDecision) else None
        violations.extend(_text_rules(target, decision.instructions, decision.method))
        violations.extend(_criteria_rules(target, decision.criteria, options))
        violations.extend(
            _placeholder_rules(target, [decision.instructions, *decision.criteria.values()])
        )
        if options is not None:
            violations.extend(_escape_rules(target, options))

    for signal in spec.signals:
        if signal.kind != "presence_noul":
            continue
        target = f"signal:{signal.field}"
        violations.extend(_text_rules(target, signal.instructions, None))
        violations.extend(_criteria_rules(target, signal.criteria or {}, None))

    for extract in spec.extract:
        target = f"extract:{extract.field}"
        violations.extend(_text_rules(target, extract.role, None))
        violations.extend(_placeholder_rules(target, [extract.role, extract.none_criteria]))

    for inference in spec.inferences:
        for capability_id, instructions in inference.capabilities.items():
            violations.extend(
                _text_rules(f"inference:{inference.field}:cap_{capability_id}", instructions, None)
            )
        for item_id, instructions in inference.catalog.items():
            violations.extend(
                _text_rules(f"inference:{inference.field}:item_{item_id}", instructions, None)
            )
    for target, message in inference_issues(spec):
        violations.append(Violation(RULE_INFERENCE, target, message))

    if "latest" in spec.provider_model.lower():
        violations.append(
            Violation(
                RULE_MODEL_PIN,
                "provider_model",
                f"provider_model must name a dated snapshot, never {spec.provider_model!r}",
            )
        )

    budget = check_budget(spec)
    for cost in budget.over_budget:
        violations.append(
            Violation(
                RULE_BUDGET,
                cost.target,
                f"estimated {cost.tokens} tokens exceeds question budget {cost.budget}",
            )
        )
    if budget.state_over_budget:
        violations.append(
            Violation(
                RULE_BUDGET,
                "token_budget.state_max_tokens",
                f"estimated state ~{budget.state_tokens} tokens exceeds state budget"
                f" {budget.state_budget}",
            )
        )

    violations.extend(_scoring_rules(spec))
    violations.extend(_tier_rule_rules(spec))
    violations.extend(_unscored_rules(spec))
    violations.sort(key=lambda violation: (violation.severity == "advisory", violation.rule))
    return violations


def errors_only(violations: list[Violation]) -> list[Violation]:
    """The subset that must fail a build."""
    return [violation for violation in violations if violation.severity != "advisory"]
