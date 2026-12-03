"""The three CLI verbs, driven through ``main`` with captured output."""

from __future__ import annotations

import json

from conftest import EXAMPLE_SPEC

from decision_spec.cli import evaluate_corpus, main
from decision_spec.client import MockProvider
from decision_spec.spec_io import dump_spec, load_spec

CORPUS = [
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
        "id": "thin",
        "url": "https://thin.example",
        "label": False,
        "text": "Thin Co helps teams move faster. Start a free trial today.",
    },
]


def test_validate_clean(capsys):
    assert main(["validate", str(EXAMPLE_SPEC)]) == 0
    assert "lint clean" in capsys.readouterr().out


def test_validate_fails_on_an_error(tmp_path, make_spec, capsys):
    spec = make_spec()
    spec.provider_model = "typesafe/jev-latest"
    path = tmp_path / "bad.yaml"
    path.write_text(dump_spec(spec), encoding="utf-8")
    assert main(["validate", str(path)]) == 1
    assert "error" in capsys.readouterr().out


def test_compile_writes_the_expanded_spec(tmp_path, capsys):
    out = tmp_path / "compiled.yaml"
    assert main(["compile", str(EXAMPLE_SPEC), "--out", str(out)]) == 0
    assert out.exists()
    assert "compiled" in capsys.readouterr().out
    # The written spec still validates (the generated decisions round-trip).
    assert load_spec(out).spec == "vendor-qualification"


def test_compile_reports_a_broken_spec(tmp_path, make_spec, capsys):
    spec = make_spec()
    spec.token_budget.question_max_tokens = 5
    path = tmp_path / "recursive.yaml"
    path.write_text(dump_spec(spec), encoding="utf-8")
    assert main(["compile", str(path)]) == 1
    assert "compile failed" in capsys.readouterr().out


def test_eval_runs_offline(tmp_path, capsys):
    corpus = tmp_path / "corpus.json"
    corpus.write_text(json.dumps({"records": CORPUS}), encoding="utf-8")
    assert main(["eval", str(EXAMPLE_SPEC), "--corpus", str(corpus)]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["spec"] == "vendor-qualification"
    assert len(summary["records"]) == 2
    assert "diagnostics" in summary
    assert summary["calibration"] is not None  # the corpus carries labels


def test_eval_with_a_script_picks_the_extract_value(tmp_path, capsys):
    corpus = tmp_path / "corpus.json"
    corpus.write_text(json.dumps(CORPUS[:1]), encoding="utf-8")
    script = tmp_path / "script.json"
    script.write_text(json.dumps({"incident_disclosure_days": "incident_disclosure_days:0"}))
    assert main(
        ["eval", str(EXAMPLE_SPEC), "--corpus", str(corpus), "--script", str(script)]
    ) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["records"][0]["fit_score"] >= 0


def test_eval_rejects_a_bad_corpus(tmp_path, capsys):
    corpus = tmp_path / "corpus.json"
    corpus.write_text(json.dumps({"nope": 1}), encoding="utf-8")
    assert main(["eval", str(EXAMPLE_SPEC), "--corpus", str(corpus)]) == 2


def test_evaluate_corpus_summary_shape():
    spec = load_spec(EXAMPLE_SPEC)
    summary = evaluate_corpus(spec, CORPUS, MockProvider(fallback="none"))
    assert set(summary) >= {"spec", "version", "records", "diagnostics", "calibration"}
    assert summary["diagnostics"]["count"] + summary["diagnostics"]["abstentions"] == 2
