"""Conformal threshold calibration and label-free diagnostics."""

from __future__ import annotations

import pytest

from decision_spec.calibration import (
    calibrate_balanced_threshold,
    calibrate_threshold,
    label_free_diagnostics,
    normalize_rows,
    shannon_entropy,
    wilson_lower_bound,
)

SEPARABLE = [
    (0.90, True),
    (0.88, True),
    (0.85, True),
    (0.82, True),
    (0.80, True),
    (0.78, True),
    (0.76, True),
    (0.74, True),
    (0.72, True),
    (0.60, False),
    (0.50, False),
    (0.40, False),
    (0.30, False),
]


def test_conformal_precision_is_finite_sample_conservative():
    calibration = calibrate_threshold(SEPARABLE, target_precision=0.9)
    assert calibration.calibrated
    assert calibration.bound_met
    # Nine admissions with no error is 9/10 = 0.9, not 1.0.
    assert calibration.conservative_precision == pytest.approx(9 / 10, abs=1e-6)
    assert calibration.conservative_precision < calibration.empirical_precision


def test_threshold_maximizes_recall_under_the_bound():
    calibration = calibrate_threshold(SEPARABLE, target_precision=0.8)
    # Nine positives admitted with no error gives 9/10, which clears 0.8, so the
    # chosen threshold keeps full recall while excluding every negative.
    assert calibration.tau_admit > 0.6
    assert calibration.recall == pytest.approx(1.0)
    assert calibration.admitted_count == 9


def test_insufficient_samples_falls_back():
    calibration = calibrate_threshold([(0.9, True)], min_samples=6)
    assert calibration.calibrated is False
    assert calibration.fallback_reason.startswith("insufficient_samples")
    assert calibration.tau_admit == pytest.approx(0.7)


def test_no_positives_falls_back():
    rows = [(0.9, False), (0.8, False), (0.7, False), (0.6, False), (0.5, False), (0.4, False)]
    calibration = calibrate_threshold(rows)
    assert calibration.calibrated is False
    assert calibration.fallback_reason == "no_positive_examples"


def test_finite_sample_fallback_reports_unmet_bound():
    rows = [(0.9, True), (0.8, True), (0.7, False), (0.6, False), (0.5, False), (0.4, False)]
    calibration = calibrate_threshold(rows, target_precision=0.99)
    assert calibration.calibrated
    assert calibration.bound_met is False
    assert "unattainable" in calibration.fallback_reason


def test_normalize_rows_accepts_mappings_and_rejects_junk():
    rows = normalize_rows(
        [
            {"score": 0.9, "is_positive": True},
            (0.4, False),
            {"score": "nope", "is_positive": True},
            (float("nan"), True),
        ]
    )
    assert rows == [(0.9, True), (0.4, False)]


def test_wilson_is_below_empirical_and_zero_at_edge():
    assert wilson_lower_bound(0, 5) == 0.0
    assert wilson_lower_bound(5, 5) < 1.0
    assert wilson_lower_bound(5, 5) > 0.5


def test_balanced_threshold_improves_or_declines():
    positive = [0.72, 0.66, 0.61, 0.58]
    negative = [0.4, 0.45, 0.5, 0.3]
    improved = calibrate_balanced_threshold(positive, negative, default_tau=0.4)
    assert improved is not None
    tau, recall, rejection = improved
    assert 0.4 <= tau <= 0.7
    assert recall == pytest.approx(1.0)
    # Already separable at the default: no gain, so the caller keeps its default.
    assert calibrate_balanced_threshold(positive, negative, default_tau=0.55) is None
    assert calibrate_balanced_threshold([0.9], [0.1], default_tau=0.5) is None


def test_shannon_entropy():
    assert shannon_entropy([1.0, 0.0]) == pytest.approx(0.0)
    assert shannon_entropy([0.5, 0.5]) == pytest.approx(0.6931, abs=1e-4)
    assert shannon_entropy({}) == 0.0


def test_label_free_diagnostics_reports_coverage_and_entropy():
    diagnostics = label_free_diagnostics(
        [10.0, 20.0, 30.0], distributions=[{"a": 0.5, "b": 0.5}], abstentions=1
    )
    assert diagnostics.count == 3
    assert diagnostics.mean == pytest.approx(20.0)
    assert diagnostics.abstentions == 1
    assert diagnostics.coverage == pytest.approx(0.75)
    assert diagnostics.abstention_rate == pytest.approx(0.25)
    assert diagnostics.mean_entropy > 0.0
