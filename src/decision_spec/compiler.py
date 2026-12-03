"""Compile a Decision Spec into the concrete questions a run will ask.

Three jobs:

1. **Expand inferences.** A closed-set ``inferences`` block is a compact authoring
   form; the run needs grouped Nouls (``{field}:gate``, ``{field}:cap_{id}``,
   ``{field}:item_{id}``) so evidence selection, batching, the linter's rules,
   caching, and the token budget apply to them unchanged.
2. **Compile DNF tier rules.** Tier rules are an OR of AND-clauses over atomic
   predicate ids; compilation normalises the DNF, rejects dangling references,
   and produces a form the evaluator can score probabilistically.
3. **Check the budget.** A question's estimated size and the whole state's size
   are compared against the spec's ceilings before anything is sent.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from decision_spec.models import (
    DecisionSpec,
    Inference,
    NoulDecision,
    Predicate,
    TierRule,
)

_CHARS_PER_TOKEN = 3


class CompileError(ValueError):
    """A spec can be parsed but cannot be compiled into a runnable plan."""


class InferenceError(CompileError):
    """An inference block references a capability, item, or gate that does not exist."""


# -- budget ------------------------------------------------------------------


def est_tokens(text: str) -> int:
    """A deliberately conservative estimate: ``ceil(chars / 3)``.

    The provider's tokenizer is unknown, so the estimate errs large. Widening a
    budget is a calibration decision, not a lint tweak.
    """
    return max(1, math.ceil(len(text) / _CHARS_PER_TOKEN))


@dataclass
class QuestionCost:
    """Estimated size of one question against its budget."""

    target: str
    question: str
    tokens: int
    budget: int

    @property
    def over_budget(self) -> bool:
        return self.tokens > self.budget


def _criteria_text(criteria: Mapping[str, str] | None) -> str:
    return " ".join(str(value) for value in (criteria or {}).values())


def question_cost(spec: DecisionSpec, *, include_generated: bool = True) -> list[QuestionCost]:
    """Estimated token cost of every Noul/choice question the spec declares."""
    budget = spec.token_budget.question_max_tokens
    rows: list[QuestionCost] = []

    def _add(target: str, instructions: str, criteria: Mapping[str, str] | None) -> None:
        tokens = est_tokens(f"{instructions} {_criteria_text(criteria)}")
        rows.append(QuestionCost(target=target, question=instructions, tokens=tokens, budget=budget))

    for gate in spec.gates:
        _add(f"gate:{gate.id}", gate.instructions, gate.criteria)
    decisions: Sequence = spec.decisions
    if include_generated:
        try:
            decisions, _ = _expand(spec)
        except CompileError:
            # The linter reports inference errors on their own; costing must not
            # raise before it gets the chance to.
            decisions = spec.decisions
    for decision in decisions:
        _add(f"decision:{decision.field}", decision.instructions, decision.criteria)
    for signal in spec.signals:
        if signal.kind == "presence_noul":
            _add(f"signal:{signal.field}", signal.instructions, signal.criteria or {})
    for extract in spec.extract:
        _add(f"extract:{extract.field}", extract.role, {"none": extract.none_criteria})
    if not include_generated:
        # Without expansion, the inference questions are not among the decisions,
        # so cost them directly. With expansion they are already counted above and
        # adding them again would double the state estimate.
        for inference in spec.inferences:
            for capability_id, instructions in inference.capabilities.items():
                _add(f"inference:{inference.field}:cap_{capability_id}", instructions, None)
            for item_id, instructions in inference.catalog.items():
                _add(f"inference:{inference.field}:item_{item_id}", instructions, None)
    return rows


@dataclass
class BudgetReport:
    """Every question cost plus the aggregate state estimate."""

    questions: list[QuestionCost]
    state_tokens: int
    state_budget: int

    @property
    def over_budget(self) -> list[QuestionCost]:
        return [cost for cost in self.questions if cost.over_budget]

    @property
    def state_over_budget(self) -> bool:
        return self.state_tokens > self.state_budget


def check_budget(spec: DecisionSpec) -> BudgetReport:
    """Build the budget report for a spec (does not raise; the linter reports)."""
    questions = question_cost(spec)
    state_tokens = sum(cost.tokens for cost in questions)
    return BudgetReport(
        questions=questions,
        state_tokens=state_tokens,
        state_budget=spec.token_budget.state_max_tokens,
    )


# -- inference expansion -----------------------------------------------------


_DEFAULT_CRITERIA = {
    "true": "The source shows the capability.",
    "false": "The source shows the opposite kind of business.",
}


def _generated_for(inference: Inference) -> list[NoulDecision]:
    """The grouped Nouls one inference block expands into."""
    generated: list[NoulDecision] = []
    if inference.gate is not None:
        generated.append(
            NoulDecision(
                field=f"{inference.field}:gate",
                group=inference.field,
                instructions=inference.capabilities[inference.gate],
                criteria=dict(_DEFAULT_CRITERIA),
                status=inference.status,
            )
        )
    for capability_id, instructions in inference.capabilities.items():
        generated.append(
            NoulDecision(
                field=f"{inference.field}:cap_{capability_id}",
                group=inference.field,
                instructions=instructions,
                criteria=dict(_DEFAULT_CRITERIA),
                status=inference.status,
            )
        )
    for item_id, instructions in inference.catalog.items():
        generated.append(
            NoulDecision(
                field=f"{inference.field}:item_{item_id}",
                group=inference.field,
                instructions=instructions,
                criteria=dict(_DEFAULT_CRITERIA),
                status=inference.status,
            )
        )
    return generated


def _generated_decisions(spec: DecisionSpec) -> list[NoulDecision]:
    """The grouped Nouls for every inference block, in deterministic order."""
    return [decision for inference in spec.inferences for decision in _generated_for(inference)]


def _validate_inference(inference: Inference, seen_fields: set[str]) -> None:
    if inference.field in seen_fields:
        raise InferenceError(f"duplicate inference field: {inference.field!r} appears twice")
    if inference.gate is not None and inference.gate not in inference.capabilities:
        raise InferenceError(
            f"inference {inference.field!r}: gate {inference.gate!r} is not a defined capability"
        )
    for item_id, edges in inference.capability_map.items():
        if item_id not in inference.catalog:
            raise InferenceError(
                f"inference {inference.field!r}: capability_map item {item_id!r} is not in"
                " the catalog"
            )
        for capability_id in edges:
            if capability_id not in inference.capabilities:
                raise InferenceError(
                    f"inference {inference.field!r}: capability_map edge {capability_id!r} is"
                    " not a defined capability"
                )
    if not inference.catalog:
        raise InferenceError(f"inference {inference.field!r}: catalog is empty")


def _is_generated(decision: object, inference_fields: set[str]) -> bool:
    """True for a decision this compiler generated for an inference block.

    Marked by the combination the generator sets: ``group`` names the inference
    field, and the decision's own field is namespaced under it. Using the group
    rather than a bare ``field:`` prefix means a decision the author declared
    with a colliding name still counts as a collision instead of being silently
    dropped.
    """
    group = getattr(decision, "group", None)
    field_name = getattr(decision, "field", "")
    return group in inference_fields and field_name.startswith(f"{group}:")


def _base_decisions(spec: DecisionSpec) -> tuple[list, set[str]]:
    """Declared decisions with any previously generated inference decisions removed.

    Dropping them first is what makes expansion idempotent: expanding an already
    expanded spec regenerates the same fields instead of reading them as
    collisions with themselves.
    """
    inference_fields = {inference.field for inference in spec.inferences}
    base = [
        decision for decision in spec.decisions if not _is_generated(decision, inference_fields)
    ]
    return base, {decision.field for decision in base}


def _expand(spec: DecisionSpec) -> tuple[list, list[NoulDecision]]:
    """Validate then generate. Returns (all decisions, generated decisions)."""
    seen: set[str] = set()
    for inference in spec.inferences:
        _validate_inference(inference, seen)
        seen.add(inference.field)
    base, existing = _base_decisions(spec)
    generated = _generated_decisions(spec)
    for decision in generated:
        if decision.field in existing:
            raise InferenceError(
                f"inference decision {decision.field!r} collides with an existing decision field"
            )
        existing.add(decision.field)
    return [*base, *generated], generated


def inference_issues(spec: DecisionSpec) -> list[tuple[str, str]]:
    """Non-fatal form of inference validation for the linter.

    Returns ``(target, message)`` pairs instead of raising, so a broken
    inference produces a lint violation rather than a traceback.
    """
    issues: list[tuple[str, str]] = []
    _, existing = _base_decisions(spec)
    seen: set[str] = set()
    for inference in spec.inferences:
        valid = True
        try:
            _validate_inference(inference, seen)
        except InferenceError as error:
            issues.append((f"inference:{inference.field}", str(error)))
            valid = False
        if valid:
            for decision in _generated_for(inference):
                if decision.field in existing:
                    issues.append(
                        (
                            f"inference:{inference.field}",
                            f"generated decision {decision.field!r} collides with an existing field",
                        )
                    )
                existing.add(decision.field)
        seen.add(inference.field)
    return issues


def expand_inferences(spec: DecisionSpec) -> DecisionSpec:
    """Return a copy of ``spec`` with every inference block expanded into Nouls.

    The original spec is left untouched so a compile from a cached spec is
    reproducible and the expansion is never applied twice.
    """
    decisions, _ = _expand(spec)
    expanded = spec.model_copy(deep=True)
    expanded.decisions = decisions
    return expanded


# -- DNF predicate compilation ----------------------------------------------


@dataclass
class CompiledPredicates:
    """Normalised DNF tier rules over a validated predicate inventory."""

    predicates: dict[str, Predicate]
    clauses: dict[str, list[list[str]]] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def referenced(self) -> set[str]:
        refs: set[str] = set()
        for clauses in self.clauses.values():
            for clause in clauses:
                for literal in clause:
                    refs.add(literal.lstrip("!"))
        return refs


def _normalize_clause(clause: Sequence[str], known: set[str], where: str) -> list[str]:
    cleaned: list[str] = []
    for raw in clause:
        literal = str(raw).strip()
        if not literal:
            continue
        pid = literal[1:] if literal.startswith("!") else literal
        if pid not in known:
            raise CompileError(f"{where}: literal {literal!r} references an unknown predicate")
        if literal not in cleaned:
            cleaned.append(literal)
    return cleaned


def compile_predicates(spec: DecisionSpec) -> CompiledPredicates:
    """Validate and normalise every DNF tier rule against the predicate inventory.

    Rejects dangling literals and reports rules that cannot fire (an empty DNF is
    an OR of nothing). A predicate declared but referenced by no rule is a
    warning: it is authoring surface that a run will never evaluate.
    """
    known = {predicate.id for predicate in spec.predicates}
    compiled = CompiledPredicates(predicates={p.id: p for p in spec.predicates})
    for rule in spec.tier_rules:
        normalized = [
            _normalize_clause(clause, known, f"tier_rule {rule.tier!r}")
            for clause in rule.clauses_dnf
        ]
        clauses: list[list[str]] = []
        for clause in normalized:
            # Empty clauses are dropped; duplicate clauses are collapsed so the
            # compiled form is a set-like OR and recompiling is idempotent.
            if clause and clause not in clauses:
                clauses.append(clause)
        compiled.clauses[rule.tier] = clauses
        if not clauses:
            compiled.warnings.append(
                f"tier_rule {rule.tier!r} has no firable clause and can never be reached"
            )
    unused = sorted(known - compiled.referenced())
    if unused:
        compiled.warnings.append(f"predicates referenced by no tier rule: {', '.join(unused)}")
    return compiled


def evaluate_dnf(clauses_dnf: Sequence[Sequence[str]], posteriors: Mapping[str, float]) -> float:
    """Probability that at least one AND-clause holds.

    Each clause multiplies its literals' probabilities (``!id`` uses
    ``1 - p``); the clauses combine as a noisy OR. A missing posterior reads as
    0.0, so an unanswered predicate cannot manufacture a match.
    """
    if not clauses_dnf:
        return 0.0
    not_any = 1.0
    for clause in clauses_dnf:
        if not clause:
            continue
        p_clause = 1.0
        for literal in clause:
            negated = literal.startswith("!")
            pid = literal[1:] if negated else literal
            p = float(posteriors.get(pid, 0.0))
            p = max(0.0, min(1.0, p))
            p_clause *= (1.0 - p) if negated else p
        not_any *= 1.0 - p_clause
    return max(0.0, min(1.0, 1.0 - not_any))


def best_clause(clauses_dnf: Sequence[Sequence[str]], posteriors: Mapping[str, float]) -> float:
    """The single best AND-clause's probability (max aggregation)."""
    best = 0.0
    for clause in clauses_dnf:
        if not clause:
            continue
        p_clause = 1.0
        for literal in clause:
            negated = literal.startswith("!")
            pid = literal[1:] if negated else literal
            p = max(0.0, min(1.0, float(posteriors.get(pid, 0.0))))
            p_clause *= (1.0 - p) if negated else p
        best = max(best, p_clause)
    return best


# -- full compile ------------------------------------------------------------


@dataclass
class CompiledSpec:
    """Everything a run needs, produced by one compilation pass."""

    spec: DecisionSpec
    decisions: list[Any]
    generated: list[NoulDecision]
    predicates: CompiledPredicates
    budget: BudgetReport
    inference_by_field: dict[str, Inference]

    @property
    def decision_fields(self) -> list[str]:
        return [decision.field for decision in self.decisions]


def compile_spec(spec: DecisionSpec) -> CompiledSpec:
    """Validate every cross-reference and return the runnable plan.

    Raises :class:`CompileError` on a dangling tier-rule literal, a broken
    inference reference, or a question or state that cannot fit its budget.
    """
    decisions, generated = _expand(spec)
    predicates = compile_predicates(spec)
    budget = check_budget(spec)
    over = budget.over_budget
    if over:
        worst = max(over, key=lambda cost: cost.tokens)
        raise CompileError(
            f"{len(over)} question(s) exceed the {worst.budget}-token budget; "
            f"largest is {worst.target} at ~{worst.tokens} tokens"
        )
    if budget.state_over_budget:
        raise CompileError(
            f"estimated state ~{budget.state_tokens} tokens exceeds the "
            f"{budget.state_budget}-token state budget"
        )
    expanded = spec.model_copy(deep=True)
    expanded.decisions = decisions
    return CompiledSpec(
        spec=expanded,
        decisions=decisions,
        generated=generated,
        predicates=predicates,
        budget=budget,
        inference_by_field={inference.field: inference for inference in spec.inferences},
    )


def expand_rule_probe(rule: TierRule, posteriors: Mapping[str, float]) -> dict[str, float]:  # pragma: no cover - convenience
    """Convenience wrapper used in notebooks and the demo output."""
    return {
        "dnf": evaluate_dnf(rule.clauses_dnf, posteriors),
        "best_clause": best_clause(rule.clauses_dnf, posteriors),
    }
