"""Load and dump Decision Specs without losing the spec's meaning to YAML itself.

Loading validates the schema. Expansion of inference blocks is a separate,
explicit step (:func:`decision_spec.compiler.expand_inferences`) so a spec is
never silently rewritten on read.

Dumping quotes strings that YAML would otherwise read as booleans or null. A
criteria value of ``no`` that comes back as ``False`` is a silent contract
change, which is exactly the kind of drift the spec format exists to prevent.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from decision_spec.models import DecisionSpec

BOOL_LIKE = frozenset({"true", "false", "yes", "no", "on", "off", "null", "none", "~"})


class _SpecDumper(yaml.SafeDumper):
    pass


def _represent_string(dumper: _SpecDumper, data: str) -> Any:
    if data.lower() in BOOL_LIKE:
        return dumper.represent_scalar("tag:yaml.org,2002:str", data, style="'")
    return dumper.represent_str(data)


_SpecDumper.add_representer(str, _represent_string)


def load_spec(path: str | Path, *, expand: bool = False) -> DecisionSpec:
    """Parse and validate a spec from a YAML file."""
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: spec must be a YAML mapping")
    spec = DecisionSpec.model_validate(data)
    if expand:
        from decision_spec.compiler import expand_inferences

        return expand_inferences(spec)
    return spec


def loads_spec(text: str, *, expand: bool = False) -> DecisionSpec:
    """Parse and validate a spec from a YAML string."""
    data = yaml.safe_load(text)
    if not isinstance(data, dict):
        raise ValueError("spec must be a YAML mapping")
    spec = DecisionSpec.model_validate(data)
    if expand:
        from decision_spec.compiler import expand_inferences

        return expand_inferences(spec)
    return spec


def dump_spec(spec: DecisionSpec, path: str | Path | None = None) -> str:
    """Serialize a spec to YAML, optionally writing it to ``path``."""
    data = spec.model_dump(by_alias=True, exclude_none=True, mode="json")
    text = yaml.dump(data, Dumper=_SpecDumper, sort_keys=False, allow_unicode=True, width=100)
    if path is not None:
        Path(path).write_text(text, encoding="utf-8")
    return text
