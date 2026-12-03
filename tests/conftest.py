"""Shared fixtures.

``make_spec`` returns a fresh, lint-clean spec on every call. Tests then break
exactly one thing and assert the matching rule fires, which keeps each test's
intent visible and stops a change to one lane from silently changing another.
"""

from __future__ import annotations

import copy
import math
from pathlib import Path

import pytest

from decision_spec.corpus import Chunk
from decision_spec.models import DecisionSpec

EXAMPLE_SPEC = Path(__file__).resolve().parents[1] / "examples" / "vendor_eval.yaml"

BASE: dict = {
    "spec": "test-spec",
    "version": 1,
    "provider_model": "typesafe/jev-1.13",
    "gates": [
        {
            "id": "is_vendor",
            "instructions": "The company sells software to businesses.",
            "criteria": {
                "true": "A pricing page lists software plans.",
                "false": "The site sells a physical product.",
            },
            "drop_below": 0.1,
            "status": "confirmed",
        }
    ],
    "decisions": [
        {
            "field": "posture",
            "type": "choice",
            "instructions": "The vendor publishes an independent certification.",
            "options": {
                "certified": "An audit report is linked.",
                "none_published": "No report is linked.",
                "unclear": "The source leaves it unspecified.",
            },
            "criteria": {
                "certified": "A trust page links a current audit report.",
                "none_published": "The site describes practices with no report linked.",
                "unclear": "The source leaves the certification state unspecified.",
            },
            "status": "confirmed",
        },
        {
            "field": "mfa",
            "type": "noul",
            "instructions": "Documentation states multi-factor authentication is supported.",
            "criteria": {
                "true": "A help article lists multi-factor authentication.",
                "false": "Sign-in documentation lists a password alone.",
            },
            "status": "confirmed",
        },
    ],
    "measures": [{"field": "seats", "unit": "seats", "excludes": ["customer logos"]}],
    "counts": [
        {
            "field": "seats",
            "source": "inventory",
            "entry_pattern": "(?P<key>[a-z0-9-]{3,})",
            "key_group": "key",
            "min_entries": 2,
            "status": "confirmed",
        }
    ],
    "derived": [
        {
            "field": "page_status",
            "kind": "page_coverage",
            "options": {"live": "enough text", "thin": "little text", "unreachable": "nothing"},
            "status": "confirmed",
        }
    ],
    "scoring": {
        "missing_signal": "neutral",
        "bands": {"A": 70, "B": 50, "C": 30, "D": 0},
        "components": [
            {"id": "posture", "max": 40, "from": "posture", "dq_if": ["none_published"]},
            {"id": "mfa", "max": 30, "from": "mfa"},
            {"id": "seats", "max": 20, "from": "seats", "curve": "tiers"},
            {
                "id": "page",
                "max": 10,
                "from": "page_status",
                "points": {"live": 10, "thin": 5, "unreachable": 0},
            },
        ],
    },
    "tiers": [
        {"name": "big", "field": "seats", "min_value": 10, "max_value": math.inf},
        {"name": "small", "field": "seats", "min_value": 0, "max_value": 9},
    ],
    "routing": {
        "must_fields": ["posture", "seats"],
        "priority_tiers": ["big"],
        "accept_threshold": 0.7,
        "dq_threshold": 0.7,
    },
}


def _merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


@pytest.fixture
def spec_data() -> dict:
    return copy.deepcopy(BASE)


@pytest.fixture
def make_spec():
    def _make(**overrides: object) -> DecisionSpec:
        data = _merge(BASE, overrides)
        return DecisionSpec.model_validate(data)

    return _make


@pytest.fixture
def chunk_factory():
    def _make(chunk_id: str, text: str, url: str = "https://example.test/page") -> Chunk:
        return Chunk(id=chunk_id, url=url, text=text)

    return _make
