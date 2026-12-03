"""Calibrate an operating threshold from labels, and diagnose a run without them.

Two jobs that get conflated and should not be:

**Set the threshold from finite samples, not from a confidence number.** Given a
set of scored, labeled records, the split-conformal finite-sample conservative
precision of a threshold that admits ``k`` records of which ``tp`` are positive is
``tp / (k + 1)`` -- equivalently a conservative false-discovery rate of
``(fp + 1) / (k + 1)``. Choosing the *lowest* threshold whose conservative
precision meets the target maximizes recall subject to the precision constraint.
This is honest about sample size in a way that an empirical precision is not: with
five admissions and no errors, ``tp / (k + 1)`` is 5/6, not 1.0.

**Diagnose a run without any labels at all.** Before labels exist, the useful
readings are coverage, the score distribution, how decisive the distributions
were, and how often the run abstained. None of those require a ground truth, and
all of them say whether the model is producing usable signal or noise.

A threshold calibrated on one model snapshot does not transfer to another. Bump
the model pin and recalibrate; that cost is the honest price of a model upgrade.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

LabeledRow = tuple[float, bool] | Mapping[str, object]


@dataclass(frozen=True)
class _Stat:
    """One candidate threshold's finite-sample readings."""

    tau: float
    admitted: int
    empirical: float
    conservative: float
    wilson: float
    recall: float


@dataclass(frozen=True)
class ThresholdCalibration:
    """A calibrated admit threshold and the finite-sample numbers behind it."""

    tau_admit: float
    target_precision: float
    empirical_precision: float
    conservative_precision: float
    wilson_lower_bound: float
    recall: float
    sample_size: int
    admitted_count: int
    calibrated: bool
    bound_met: bool
    fallback_reason: str = ""

    def as_dict(self) -> dict:
        return {
            "tau_admit": round(self.tau_admit, 4),
            "target_precision": round(self.target_precision, 4),
            "empirical_precision": round(self.empirical_precision, 4),
            "conservative_precision": round(self.conservative_precision, 4),
            "wilson_lower_bound": round(self.wilson_lower_bound, 4),
            "recall": round(self.recall, 4),
            "sample_size": self.sample_size,
            "admitted_count": self.admitted_count,
            "calibrated": self.calibrated,
            "bound_met": self.bound_met,
            "fallback_reason": self.fallback_reason,
        }


def shannon_entropy(probabilities: Sequence[float] | Mapping[str, float]) -> float:
    """Natural-log Shannon entropy over a normalized distribution."""
    raw = list(probabilities.values()) if isinstance(probabilities, Mapping) else list(probabilities)
    values = [
        float(value)
        for value in raw
        if isinstance(value, (int, float)) and not isinstance(value, bool) and float(value) > 0.0
    ]
    total = sum(values)
    if total <= 0.0:
        return 0.0
    entropy = 0.0
    for value in values:
        p = value / total
        entropy -= p * math.log(p)
    return max(0.0, entropy)


def wilson_lower_bound(true_positives: int, n: int, *, z: float = 1.28155) -> float:
    """One-sided Wilson score lower bound (default z for ~90% confidence)."""
    if n <= 0 or true_positives <= 0:
        return 0.0
    p_hat = true_positives / n
    z2 = z * z
    denom = 1.0 + z2 / n
    center = p_hat + z2 / (2.0 * n)
    margin = z * math.sqrt((p_hat * (1.0 - p_hat) + z2 / (4.0 * n)) / n)
    return max(0.0, (center - margin) / denom)


def normalize_rows(rows: Sequence[LabeledRow]) -> list[tuple[float, bool]]:
    """Accept ``(score, is_positive)`` tuples or ``{"score", "is_positive"}`` mappings."""
    parsed: list[tuple[float, bool]] = []
    for row in rows or []:
        if isinstance(row, Mapping):
            raw_score, raw_positive = row.get("score"), row.get("is_positive")
        elif isinstance(row, (tuple, list)) and len(row) >= 2:
            raw_score, raw_positive = row[0], row[1]
        else:
            continue
        if isinstance(raw_score, bool) or not isinstance(raw_score, (int, float)):
            continue
        score = float(raw_score)
        if not math.isfinite(score):
            continue
        parsed.append((score, bool(raw_positive)))
    return parsed


def _uncalibrated(reason: str, target: float, default_tau: float, n: int) -> ThresholdCalibration:
    return ThresholdCalibration(
        tau_admit=float(default_tau),
        target_precision=target,
        empirical_precision=0.0,
        conservative_precision=0.0,
        wilson_lower_bound=0.0,
        recall=0.0,
        sample_size=n,
        admitted_count=0,
        calibrated=False,
        bound_met=False,
        fallback_reason=reason,
    )


def calibrate_threshold(
    labeled_rows: Sequence[LabeledRow],
    *,
    target_precision: float = 0.90,
    default_tau: float = 0.70,
    min_samples: int = 6,
) -> ThresholdCalibration:
    """Choose the lowest admit threshold meeting a finite-sample precision target.

    Falls back to ``default_tau`` with ``calibrated=False`` when there is too
    little data or no positive example, so a caller can tell "no threshold could
    be calibrated" apart from "the best threshold happened to be the default".
    """
    target = min(0.999, max(0.50, float(target_precision)))
    rows = normalize_rows(labeled_rows)
    n = len(rows)
    if n < max(1, int(min_samples)):
        return _uncalibrated(f"insufficient_samples:{n}<{min_samples}", target, default_tau, n)
    total_positive = sum(1 for _, positive in rows if positive)
    if total_positive == 0:
        return _uncalibrated("no_positive_examples", target, default_tau, n)

    unique = sorted({score for score, _ in rows})
    candidates = list(unique)
    for left, right in zip(unique, unique[1:]):
        candidates.append((left + right) / 2.0)
    candidates = sorted(set(candidates))

    stats: list[_Stat] = []
    for tau in candidates:
        admitted = [positive for score, positive in rows if score >= tau]
        k = len(admitted)
        if k == 0:
            continue
        true_positives = sum(1 for positive in admitted if positive)
        stats.append(
            _Stat(
                tau=tau,
                admitted=k,
                empirical=true_positives / k,
                conservative=true_positives / (k + 1.0),
                wilson=wilson_lower_bound(true_positives, k),
                recall=true_positives / total_positive,
            )
        )
    if not stats:  # pragma: no cover - guarded by total_positive > 0
        return _uncalibrated("no_candidate_threshold", target, default_tau, n)

    meeting = [stat for stat in stats if stat.conservative >= target]
    if meeting:
        best_recall = max(stat.recall for stat in meeting)
        top = [stat for stat in meeting if stat.recall == best_recall]
        chosen = max(top, key=lambda stat: stat.tau)
        return ThresholdCalibration(
            tau_admit=chosen.tau,
            target_precision=target,
            empirical_precision=chosen.empirical,
            conservative_precision=chosen.conservative,
            wilson_lower_bound=chosen.wilson,
            recall=chosen.recall,
            sample_size=n,
            admitted_count=chosen.admitted,
            calibrated=True,
            bound_met=True,
        )

    # Finite-sample fallback: the bound tp/(k+1) cannot reach the target with this
    # many positives. Take the most conservative observed threshold and say so.
    min_admit = min(2, total_positive)
    empirical_ok = [stat for stat in stats if stat.empirical >= target and stat.admitted >= min_admit]
    pool = empirical_ok or stats
    # Tie-break toward the highest tau, matching the conformal branch: among
    # thresholds with identical readings, the one with the largest margin is the
    # cleanest decision boundary.
    best = max(
        pool,
        key=lambda stat: (stat.conservative, stat.empirical, stat.recall, stat.tau),
    )
    tau = best.tau if best.empirical >= target else max(best.tau, float(default_tau))
    admitted_count = sum(1 for score, _ in rows if score >= tau)
    return ThresholdCalibration(
        tau_admit=tau,
        target_precision=target,
        empirical_precision=best.empirical,
        conservative_precision=best.conservative,
        wilson_lower_bound=best.wilson,
        recall=best.recall,
        sample_size=n,
        admitted_count=admitted_count,
        calibrated=True,
        bound_met=False,
        fallback_reason="finite_sample_bound_unattainable_used_best_conservative",
    )


def calibrate_balanced_threshold(
    positive_probs: Sequence[float],
    negative_probs: Sequence[float],
    *,
    default_tau: float = 0.50,
    min_tau: float = 0.40,
    max_tau: float = 0.70,
    min_gain: float = 0.05,
) -> tuple[float, float, float] | None:
    """Neyman-Pearson-style search maximizing balanced accuracy in a band.

    Returns ``(tau_admit, positive_recall, negative_rejection)`` only when
    balanced accuracy improves on ``default_tau`` by ``min_gain`` with no net loss
    of positive recall; otherwise ``None``, so a caller keeps its default rather
    than adopting a threshold that is not clearly better.
    """
    positive = [max(0.0, min(1.0, float(p))) for p in positive_probs if _finite(p)]
    negative = [max(0.0, min(1.0, float(p))) for p in negative_probs if _finite(p)]
    if len(positive) < 2 or len(negative) < 2:
        return None

    lo = max(0.0, min(1.0, float(min_tau)))
    hi = max(lo, min(1.0, float(max_tau)))
    base_tau = max(lo, min(hi, float(default_tau)))

    def evaluate(tau: float) -> tuple[float, float, float]:
        recall = sum(1 for p in positive if p >= tau) / len(positive)
        rejection = sum(1 for p in negative if p < tau) / len(negative)
        return 0.5 * recall + 0.5 * rejection, recall, rejection

    base_balanced, base_recall, _ = evaluate(base_tau)

    points = sorted({*positive, *negative, lo, hi})
    candidates: set[float] = {round(lo, 4), round(hi, 4), round(base_tau, 4)}
    for left, right in zip(points, points[1:]):
        mid = (left + right) / 2.0
        if lo <= mid <= hi:
            candidates.add(round(mid, 4))
    steps = max(1, int(round((hi - lo) * 100)))
    for index in range(steps + 1):
        candidates.add(round(lo + (hi - lo) * (index / steps), 4))

    best: tuple[float, float, float] | None = None
    best_rank: tuple[float, float, float] | None = None
    for tau in sorted(candidates):
        balanced, recall, rejection = evaluate(tau)
        if recall < base_recall - 1e-9:
            continue
        if balanced < base_balanced + min_gain - 1e-9:
            continue
        rank = (round(balanced, 6), round(recall, 6), round(rejection, 6))
        if best_rank is None or rank > best_rank:
            best_rank = rank
            best = (round(tau, 4), round(recall, 4), round(rejection, 4))
    if best is None or abs(best[0] - base_tau) < 1e-4:
        return None
    return best


def _finite(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


@dataclass(frozen=True)
class Diagnostics:
    """Label-free readings on a scored run: coverage, spread, decisiveness."""

    count: int
    mean: float
    stdev: float
    minimum: float
    maximum: float
    mean_entropy: float
    abstentions: int
    coverage: float
    abstention_rate: float

    def as_dict(self) -> dict:
        return {
            "count": self.count,
            "mean": round(self.mean, 4),
            "stdev": round(self.stdev, 4),
            "minimum": round(self.minimum, 4),
            "maximum": round(self.maximum, 4),
            "mean_entropy": round(self.mean_entropy, 4),
            "abstentions": self.abstentions,
            "coverage": round(self.coverage, 4),
            "abstention_rate": round(self.abstention_rate, 4),
        }


def label_free_diagnostics(
    scores: Sequence[float],
    *,
    distributions: Sequence[Mapping[str, float]] | None = None,
    abstentions: int = 0,
) -> Diagnostics:
    """Describe a run without ground truth.

    ``mean_entropy`` is how decisive the distributions were: a run whose answers
    are near-uniform everywhere has a high entropy and little usable signal, which
    no accuracy number can show when there are no labels to be accurate against.
    """
    values = [float(score) for score in scores if _finite(score)]
    n = len(values)
    mean = sum(values) / n if n else 0.0
    variance = sum((value - mean) ** 2 for value in values) / n if n else 0.0
    entropies = [shannon_entropy(distribution) for distribution in (distributions or [])]
    mean_entropy = sum(entropies) / len(entropies) if entropies else 0.0
    total = n + max(0, int(abstentions))
    return Diagnostics(
        count=n,
        mean=mean,
        stdev=math.sqrt(variance),
        minimum=min(values) if values else 0.0,
        maximum=max(values) if values else 0.0,
        mean_entropy=mean_entropy,
        abstentions=max(0, int(abstentions)),
        coverage=(n / total) if total else 0.0,
        abstention_rate=(max(0, int(abstentions)) / total) if total else 0.0,
    )
