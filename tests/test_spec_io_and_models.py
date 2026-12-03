"""Schema validation and the YAML round trip."""

from __future__ import annotations

import pytest
from conftest import EXAMPLE_SPEC
from pydantic import ValidationError

from decision_spec.models import Count, DecisionSpec, Extract, Inference, NoulDecision, Tier
from decision_spec.spec_io import dump_spec, load_spec, loads_spec


def test_bool_keys_from_yaml_are_coerced():
    yaml_text = """
spec: t
version: 1
provider_model: typesafe/jev-1.13
gates:
  - id: g
    instructions: The company sells software to businesses.
    criteria:
      true: A pricing page lists plans.
      false: The site sells a product.
decisions:
  - field: mfa
    type: noul
    instructions: Documentation states multi-factor authentication is supported.
    criteria:
      true: A help article lists it.
      false: Docs list a password alone.
"""
    spec = loads_spec(yaml_text)
    assert set(spec.gates[0].criteria) == {"true", "false"}
    assert set(spec.decisions[0].criteria) == {"true", "false"}


def test_criteria_rejects_a_third_side():
    """A yes/no question has two sides; any other key would never be read."""
    with pytest.raises(ValidationError):
        NoulDecision(
            field="mfa",
            instructions="Documentation states multi-factor authentication is supported.",
            criteria={"true": "a", "false": "b", "certified": "c"},
        )


def test_criteria_accepts_one_side_so_the_linter_can_report_it():
    """A half-written mapping parses; the missing side is a lint violation, not a crash."""
    decision = NoulDecision(
        field="mfa",
        instructions="Documentation states multi-factor authentication is supported.",
        criteria={"true": "A help article lists it."},
    )
    assert decision.criteria == {"true": "A help article lists it."}


def test_extract_pattern_must_compile():
    with pytest.raises(ValidationError):
        Extract(field="f", role="Select a value.", pattern="(", none_criteria="none here")


def test_count_pattern_needs_key_group():
    with pytest.raises(ValidationError):
        Count(field="f", source="s", entry_pattern=r"\d+")


def test_count_max_below_min_rejected():
    with pytest.raises(ValidationError):
        Count(field="f", source="s", entry_pattern=r"(?P<key>\d+)", min_entries=5, max_entries=2)


def test_inference_weight_range():
    with pytest.raises(ValidationError):
        Inference(
            field="caps",
            capabilities={"c": "cap"},
            catalog={"i": "item"},
            capability_map={"i": {"c": 1.5}},
        )


def test_duplicate_ids_rejected(make_spec):
    spec = make_spec()
    data = spec.model_dump(by_alias=True, exclude_none=True)
    data["decisions"].append(dict(data["decisions"][0]))
    with pytest.raises(ValidationError):
        DecisionSpec.model_validate(data)


def test_tier_order_rejected():
    with pytest.raises(ValidationError):
        Tier(name="x", field="f", min_value=10, max_value=1)


def test_gate_drop_below_range():
    with pytest.raises(ValidationError):
        DecisionSpec.model_validate(
            {
                "spec": "t",
                "provider_model": "typesafe/jev-1.13",
                "gates": [
                    {
                        "id": "g",
                        "instructions": "The company sells software.",
                        "criteria": {"true": "a", "false": "b"},
                        "drop_below": 1.5,
                    }
                ],
            }
        )


def test_dump_quotes_bool_like_strings(make_spec):
    spec = make_spec()
    spec.routing.must_fields = ["no"]
    text = dump_spec(spec)
    assert "'no'" in text
    # And it survives a round trip as a string, not a boolean.
    assert loads_spec(text).routing.must_fields == ["no"]


def test_round_trip_preserves_fields(make_spec):
    spec = make_spec()
    text = dump_spec(spec)
    again = loads_spec(text)
    assert again.spec == spec.spec
    assert again.produced_fields() == spec.produced_fields()
    assert {c.id for c in again.scoring.components} == {c.id for c in spec.scoring.components}


def test_example_spec_loads():
    spec = load_spec(EXAMPLE_SPEC)
    assert spec.spec == "vendor-qualification"
    assert spec.inferences and spec.counts and spec.extract and spec.tiers
