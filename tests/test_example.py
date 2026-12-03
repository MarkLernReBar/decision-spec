"""The shipped example spec and demo, locked in as a regression surface."""

from __future__ import annotations

import importlib.util

from conftest import EXAMPLE_SPEC

from decision_spec.cli import evaluate_corpus
from decision_spec.client import LexicalProvider, MockProvider
from decision_spec.compiler import compile_spec
from decision_spec.linter import errors_only, lint_spec
from decision_spec.spec_io import load_spec

DEMO = EXAMPLE_SPEC.parent / "demo.py"

RECORDS = [
    {
        "id": "cloudpeak",
        "url": "https://cloudpeak.example",
        "label": True,
        "text": (
            "Cloudpeak publishes a SOC 2 Type II report and an ISO 27001 certificate. "
            "We notify affected customers within 30 days of confirming an incident. "
            "Subprocessors: aws.amazon.com cloudflare.io snowflake.net datadoghq.com"
        ),
    },
    {
        "id": "northwind",
        "url": "https://northwind.example",
        "label": False,
        "text": "Northwind Analytics helps teams understand their numbers. Start a free trial.",
    },
]


def test_example_is_lint_clean():
    assert errors_only(lint_spec(load_spec(EXAMPLE_SPEC))) == []


def test_example_compiles_and_expands():
    compiled = compile_spec(load_spec(EXAMPLE_SPEC))
    assert compiled.generated
    assert compiled.predicates.clauses["enterprise"] == [
        ["p_enterprise_scope", "p_publishes_trust_center"]
    ]
    literals = [literal for clause in compiled.predicates.clauses["enterprise"] for literal in clause]
    assert "p_publishes_trust_center" in literals


def test_example_runs_end_to_end_offline_with_the_lexical_baseline():
    summary = evaluate_corpus(load_spec(EXAMPLE_SPEC), RECORDS, LexicalProvider())
    assert summary["spec"] == "vendor-qualification"
    assert len(summary["records"]) == 2
    assert summary["diagnostics"]["count"] >= 1
    assert summary["calibration"]["calibrated"] in {True, False}


def test_example_abstains_on_an_empty_record():
    summary = evaluate_corpus(
        load_spec(EXAMPLE_SPEC),
        [{"id": "empty", "text": ""}],
        MockProvider(fallback="none"),
    )
    assert summary["records"][0]["route"] == "no_evidence"
    assert summary["diagnostics"]["abstentions"] == 1


def test_demo_runs():
    loader = importlib.util.spec_from_file_location("decision_spec_demo", DEMO)
    module = importlib.util.module_from_spec(loader)
    loader.loader.exec_module(module)
    assert module.main() == 0
