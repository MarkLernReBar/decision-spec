"""Command line: validate, compile, and evaluate a Decision Spec.

Three verbs:

* ``validate <spec.yaml>`` -- parse, lint, report cost. Fails on any error-severity
  violation; advisories are printed but do not fail.
* ``compile <spec.yaml>`` -- validate cross-references, expand inferences, compile
  DNF tier rules, check budgets, and (optionally) write the expanded spec.
* ``eval <spec.yaml> --corpus <corpus.json>`` -- run the whole pipeline offline
  over a corpus and print a JSON summary. With ``--script`` it uses the
  deterministic scripted provider; otherwise it uses the deterministic lexical
  baseline, so this verb needs no network and no key.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from decision_spec.calibration import calibrate_threshold, label_free_diagnostics
from decision_spec.client import (
    Answer,
    ChoiceAnswer,
    ChoiceQuestion,
    DecisionProvider,
    LexicalProvider,
    MockProvider,
    NoulAnswer,
    NoulQuestion,
    choice_question,
    noul_question,
)
from decision_spec.compiler import CompileError, compile_spec
from decision_spec.corpus import Chunk
from decision_spec.counting import count_fields
from decision_spec.derived import derive_fields
from decision_spec.extract import select_extracts
from decision_spec.inferences import evaluate_inference, summarize
from decision_spec.linter import Violation, errors_only, lint_spec
from decision_spec.models import ChoiceDecision, DecisionSpec, NoulDecision
from decision_spec.routing import route_account
from decision_spec.scoring import DecisionValue, score_account
from decision_spec.spec_io import dump_spec, load_spec


def _print_violations(violations: Sequence[Violation]) -> None:
    for violation in violations:
        label = "advisory" if violation.severity == "advisory" else "rule"
        print(f"{label} {violation.rule}  {violation.target}  {violation.message}")


def cmd_validate(path: str) -> int:
    spec = load_spec(path)
    violations = lint_spec(spec)
    _print_violations(violations)
    errors = errors_only(violations)
    if errors:
        print(f"{spec.spec} v{spec.version}: {len(errors)} error(s)")
        return 1
    print(f"{spec.spec} v{spec.version}: lint clean")
    report = compile_spec(spec).budget
    for cost in report.questions:
        print(f"  {cost.target}: ~{cost.tokens} tokens")
    print(f"  state: ~{report.state_tokens} / {report.state_budget} tokens")
    return 0


def cmd_compile(path: str, out: str | None) -> int:
    spec = load_spec(path)
    try:
        compiled = compile_spec(spec)
    except CompileError as error:
        print(f"compile failed: {error}")
        return 1
    print(f"{spec.spec} v{spec.version}: compiled")
    print(f"  decisions: {len(compiled.decisions)} ({len(compiled.generated)} from inferences)")
    print(f"  tier rules: {len(compiled.predicates.clauses)}")
    for warning in compiled.predicates.warnings:
        print(f"  advisory: {warning}")
    print(f"  state: ~{compiled.budget.state_tokens} / {compiled.budget.state_budget} tokens")
    if out:
        dump_spec(compiled.spec, out)
        print(f"  wrote {out}")
    return 0


def _question_plan(spec: DecisionSpec) -> dict[str, NoulQuestion | ChoiceQuestion]:
    """The single call's question set: gates, decisions, signals, inference Nouls."""
    questions: dict[str, NoulQuestion | ChoiceQuestion] = {}
    for gate in spec.gates:
        questions[gate.id] = noul_question(gate.instructions, gate.criteria)
    for decision in spec.decisions:
        if isinstance(decision, NoulDecision):
            questions[decision.field] = noul_question(decision.instructions, decision.criteria)
        elif isinstance(decision, ChoiceDecision):
            questions[decision.field] = choice_question(decision.instructions, decision.criteria)
    for signal in spec.signals:
        if signal.kind == "presence_noul":
            questions[signal.field] = noul_question(signal.instructions, signal.criteria or {})
    for inference in spec.inferences:
        for capability_id, instructions in inference.capabilities.items():
            questions[f"{inference.field}:cap_{capability_id}"] = noul_question(instructions)
        for item_id, instructions in inference.catalog.items():
            questions[f"{inference.field}:item_{item_id}"] = noul_question(instructions)
        if inference.gate is not None:
            questions[f"{inference.field}:gate"] = noul_question(
                inference.capabilities[inference.gate]
            )
    return questions


def _distributions(answers: Mapping[str, Answer]) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for qid, answer in answers.items():
        if isinstance(answer, NoulAnswer):
            out[qid] = {"true": answer.probability, "false": 1.0 - answer.probability}
        elif isinstance(answer, ChoiceAnswer):
            out[qid] = dict(answer.probabilities)
    return out


def _value_from(answer: Answer, probabilities: Mapping[str, float]) -> DecisionValue:
    if probabilities:
        value = max(probabilities, key=lambda option: probabilities[option])
        confidence = float(probabilities[value])
    else:  # pragma: no cover - every answer carries a distribution
        value, confidence = "", 0.0
    if isinstance(answer, ChoiceAnswer):
        confidence = answer.confidence
    return DecisionValue(value=value, probabilities=dict(probabilities), confidence=confidence)


def _chunks_for(record: Mapping[str, Any]) -> list[Chunk]:
    record_id = str(record.get("id") or record.get("domain") or "record")
    url = str(record.get("url") or "")
    raw_chunks = record.get("chunks")
    if isinstance(raw_chunks, list) and raw_chunks:
        out: list[Chunk] = []
        for index, entry in enumerate(raw_chunks):
            if not isinstance(entry, Mapping):
                continue
            out.append(
                Chunk(
                    id=str(entry.get("id") or f"{record_id}:{index}"),
                    url=str(entry.get("url") or url),
                    text=str(entry.get("text") or ""),
                )
            )
        return out
    text = str(record.get("text") or "")
    if not text:
        return []
    return [Chunk(id=f"{record_id}:0", url=url, text=text)]


def evaluate_record(
    spec: DecisionSpec,
    chunks: Sequence[Chunk],
    provider: DecisionProvider,
    *,
    record_id: str = "",
) -> tuple[dict[str, DecisionValue], Any, Any]:
    """Run every declared lane for one record and return values, score, and route."""
    questions = _question_plan(spec)
    state = {
        "id": record_id,
        "text": " ".join(chunk.text for chunk in chunks),
        "chunks": [{"id": chunk.id, "url": chunk.url} for chunk in chunks],
    }
    response = provider.decide(state, questions) if questions else None
    answers = response.answers if response is not None else {}
    distributions = _distributions(answers)

    values: dict[str, DecisionValue] = {}
    for field_name, probabilities in distributions.items():
        if field_name in spec.produced_fields() or any(
            field_name.startswith(f"{inference.field}:")
            for inference in spec.inferences
        ):
            values[field_name] = _value_from(answers[field_name], probabilities)

    for field_name, extracted in select_extracts(spec.extract, chunks, provider, state=state).items():
        values[field_name] = DecisionValue(
            value=extracted.value,
            probabilities=extracted.probabilities,
            confidence=extracted.confidence,
            proof_status=extracted.proof_status,
            source=extracted.url,
        )
    for field_name, counted in count_fields(spec, chunks).items():
        values[field_name] = DecisionValue(
            value=str(counted.value),
            confidence=0.8,
            source=counted.basis(),
        )
    for field_name, coverage in derive_fields(spec, chunks).items():
        values[field_name] = DecisionValue(
            value=coverage.value,
            confidence=1.0,
            proof_status=coverage.proof_status,
        )
    for inference in spec.inferences:
        results = evaluate_inference(inference, distributions)
        if not results:
            continue
        summary_value, summary_probabilities = summarize(results)
        values[inference.field] = DecisionValue(
            value=summary_value,
            probabilities=summary_probabilities,
            confidence=max(result.p for result in results.values()),
        )

    scored = score_account(spec, values)
    route = route_account(spec, values, scored.fit_band, evidence=bool(chunks))
    return values, scored, route


def evaluate_corpus(
    spec: DecisionSpec,
    records: Sequence[Mapping[str, Any]],
    provider: DecisionProvider,
    *,
    target_precision: float = 0.90,
) -> dict:
    """Run the whole pipeline over a corpus and return a JSON-ready summary."""
    rows: list[dict] = []
    scores: list[float] = []
    distributions: list[dict[str, float]] = []
    labels: list[tuple[float, bool]] = []
    abstentions = 0

    for record in records:
        record_id = str(record.get("id") or record.get("domain") or "record")
        chunks = _chunks_for(record)
        if not chunks:
            abstentions += 1
            rows.append({"id": record_id, "route": "no_evidence", "reason": "no chunks"})
            continue
        values, scored, route = evaluate_record(spec, chunks, provider, record_id=record_id)
        if route.action == "no_evidence":
            abstentions += 1
        else:
            scores.append(scored.fit_score)
        distributions.extend(
            value.probabilities for value in values.values() if value.probabilities
        )
        label = record.get("label")
        if isinstance(label, bool):
            labels.append((scored.fit_score, label))
        rows.append(
            {
                "id": record_id,
                "fit_score": scored.fit_score,
                "fit_band": scored.fit_band,
                "fit_verdict": scored.fit_verdict,
                "reason_code": scored.reason_code,
                "readiness": scored.readiness,
                "missing": scored.missing,
                "route": route.action,
                "route_reason": route.reason,
                "values": len(values),
            }
        )

    diagnostics = label_free_diagnostics(scores, distributions=distributions, abstentions=abstentions)
    summary: dict = {
        "spec": spec.spec,
        "version": spec.version,
        "records": rows,
        "diagnostics": diagnostics.as_dict(),
        "calibration": None,
    }
    if labels:
        summary["calibration"] = calibrate_threshold(
            labels, target_precision=target_precision
        ).as_dict()
    return summary


def cmd_eval(path: str, corpus: str, script: str | None, target_precision: float) -> int:
    spec = load_spec(path)
    try:
        compile_spec(spec)
    except CompileError as error:
        print(f"spec does not compile: {error}")
        return 1
    payload = json.loads(Path(corpus).read_text(encoding="utf-8"))
    records = payload.get("records") if isinstance(payload, Mapping) else payload
    if not isinstance(records, list):
        print("corpus must be a list of records or an object with a 'records' list")
        return 2
    provider: DecisionProvider = LexicalProvider()
    if script:
        provider = MockProvider(json.loads(Path(script).read_text(encoding="utf-8")))
    summary = evaluate_corpus(spec, records, provider, target_precision=target_precision)
    print(json.dumps(summary, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="decision-spec")
    sub = parser.add_subparsers(dest="command", required=True)

    validate = sub.add_parser("validate", help="load a spec, lint it, report token cost")
    validate.add_argument("path")

    compile_cmd = sub.add_parser("compile", help="compile a spec into a runnable plan")
    compile_cmd.add_argument("path")
    compile_cmd.add_argument("--out", default=None, help="write the expanded spec to this path")

    eval_cmd = sub.add_parser("eval", help="run the pipeline over a corpus, offline")
    eval_cmd.add_argument("path")
    eval_cmd.add_argument("--corpus", required=True)
    eval_cmd.add_argument("--script", default=None, help="JSON mapping of question id to answer")
    eval_cmd.add_argument("--target-precision", type=float, default=0.90)

    args = parser.parse_args(argv)
    if args.command == "validate":
        return cmd_validate(args.path)
    if args.command == "compile":
        return cmd_compile(args.path, args.out)
    if args.command == "eval":
        return cmd_eval(args.path, args.corpus, args.script, args.target_precision)
    return 2  # pragma: no cover - argparse enforces a known command


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
