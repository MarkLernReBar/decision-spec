"""Closed-set capability inference: compose per-item probabilities in code.

The companion to :mod:`decision_spec.compiler`, which expands an ``inferences``
block into grouped Nouls. This module reads those Nouls back and produces one
probability per catalog item.

The composition rule, in order:

1. **An explicit mention wins.** If the site names the item, its own probability
   is the answer, labelled ``named``. Nothing downstream can override direct
   evidence with an inference.
2. **Otherwise the map implies it**, gated: ``P(gate >= threshold)`` times the
   aggregation over the capability edges. The gate is the "is this even the kind
   of business that has this inventory" question, so a site that fails it
   implies nothing.
3. **Below the floor, drop it.** ``min_confidence`` keeps a long tail of weak
   implications out of the output.

Aggregation is ``max`` by default because correlated capabilities must not
compound; ``noisy_or`` is opt-in for edges known to be independent.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from decision_spec.models import Aggregation, Inference

#: A value keyed by field with a probability distribution over option ids.
Distribution = Mapping[str, Mapping[str, float]]


@dataclass
class ItemResult:
    """One catalog item's composed probability and why it holds."""

    item_id: str
    p: float
    basis: str
    gate_p: float
    capabilities: dict[str, float] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "item_id": self.item_id,
            "p": round(self.p, 4),
            "basis": self.basis,
            "gate_p": round(self.gate_p, 4),
            "capabilities": {key: round(value, 4) for key, value in self.capabilities.items()},
        }


def _p_true(row: Mapping[str, float] | None) -> float:
    if row is None:
        return 0.0
    return float(row.get("true", 0.0))


def item_field(field_name: str, item_id: str) -> str:
    """The generated Noul field that answers an explicit item mention."""
    return f"{field_name}:item_{item_id}"


def aggregate(edges: Mapping[str, float], capability_p: Mapping[str, float], mode: Aggregation) -> float:
    """Combine weighted capability edges into one implied probability."""
    if mode == Aggregation.NOISY_OR:
        survival = 1.0
        for capability_id, weight in edges.items():
            survival *= 1.0 - min(1.0, capability_p.get(capability_id, 0.0) * weight)
        return 1.0 - survival
    return max(
        (capability_p.get(capability_id, 0.0) * weight for capability_id, weight in edges.items()),
        default=0.0,
    )


def evaluate_inference(
    inference: Inference, decisions: Distribution
) -> dict[str, ItemResult]:
    """Compose one probability per catalog item from decided distributions."""
    gate_row = decisions.get(f"{inference.field}:gate")
    gate_p = _p_true(gate_row)
    gate_ok = inference.gate is None or gate_p >= inference.gate_threshold

    capability_p = {
        capability_id: _p_true(decisions.get(f"{inference.field}:cap_{capability_id}"))
        for capability_id in inference.capabilities
    }

    results: dict[str, ItemResult] = {}
    for item_id in inference.catalog:
        explicit = _p_true(decisions.get(item_field(inference.field, item_id)))
        edges = inference.capability_map.get(item_id, {})
        implied = aggregate(edges, capability_p, inference.aggregation)
        final = max(explicit, gate_ok * implied)
        if final < inference.min_confidence:
            continue
        named = explicit >= final - 1e-9 and explicit > 0.0
        results[item_id] = ItemResult(
            item_id=item_id,
            p=final,
            basis="named" if named else "implied",
            gate_p=gate_p,
            capabilities={
                capability_id: capability_p.get(capability_id, 0.0) for capability_id in edges
            },
        )
    return results


def evaluate_inferences(
    inferences: Mapping[str, Inference] | list[Inference], decisions: Distribution
) -> dict[str, dict[str, ItemResult]]:
    """Evaluate every inference block. Keys are the inferred field names."""
    blocks = inferences.values() if isinstance(inferences, Mapping) else inferences
    return {block.field: evaluate_inference(block, decisions) for block in blocks}


def summarize(results: Mapping[str, ItemResult]) -> tuple[str, dict[str, float]]:
    """The summary row: item ids ordered by probability, plus the distribution."""
    ordered = sorted(results.items(), key=lambda item: (-item[1].p, item[0]))
    value = ";".join(item_id for item_id, _ in ordered)
    probabilities = {item_id: round(result.p, 6) for item_id, result in ordered}
    return value, probabilities
