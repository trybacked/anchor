"""Canonical YAML encoding of an ontology.

A published ontology is identified by the SHA-256 of these exact bytes. The
encoding is deterministic: fields keep the order of the model, defaults are
omitted and nothing depends on dictionary iteration or locale.
"""

from __future__ import annotations

from hashlib import sha256
from typing import Any

import yaml
from pydantic import ValidationError

from ..errors import OntologyError
from .model import FORMAT, Ontology

MAX_BYTES = 32 * 1024 * 1024
_SECTIONS = ("sources", "domains", "catalog", "terms", "relationships", "metrics", "rules")
# Left out when empty: most organizations have one vocabulary.
_OPTIONAL = frozenset({"domains"})


class _Dumper(yaml.SafeDumper):
    """Block style throughout, with readable multi-line SQL and descriptions."""


def _text(dumper: yaml.SafeDumper, value: str) -> yaml.ScalarNode:
    style = "|" if "\n" in value.strip() else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)


_Dumper.add_representer(str, _text)


def to_json(ontology: Ontology) -> dict[str, Any]:
    """The complete document with every field explicit, as served by the API."""
    return ontology.model_dump(mode="json", by_alias=True)


def to_yaml(ontology: Ontology) -> bytes:
    data = ontology.model_dump(mode="json", by_alias=True, exclude_defaults=True)
    # A reader should see every section even when a build produced nothing for it.
    ordered: dict[str, Any] = {
        key: data[key] for key in ("format", "name", "generated_at", "generator") if key in data
    }
    for section in _SECTIONS:
        if section in data or section not in _OPTIONAL:
            ordered[section] = data.get(section, {} if section == "catalog" else [])
    text = yaml.dump(
        ordered,
        Dumper=_Dumper,
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
        width=100,
    )
    return text.encode("utf-8")


def from_yaml(data: bytes | str) -> Ontology:
    raw = data.encode("utf-8") if isinstance(data, str) else data
    if len(raw) > MAX_BYTES:
        raise OntologyError("Ontology document is too large.")
    try:
        parsed = yaml.safe_load(raw.decode("utf-8"))
    except (UnicodeDecodeError, yaml.YAMLError):
        raise OntologyError("Ontology document is not valid YAML.") from None
    return from_json(parsed)


def from_json(data: Any) -> Ontology:
    if not isinstance(data, dict):
        raise OntologyError("Ontology document must be a mapping.")
    if data.get("format") != FORMAT:
        raise OntologyError(f"Unsupported ontology format. Expected {FORMAT}.")
    try:
        return Ontology.model_validate(data)
    except ValidationError as exc:
        issues = [
            f"{'.'.join(str(p) for p in error['loc'])}: {error['type']}"
            for error in exc.errors(include_input=False, include_url=False)[:20]
        ]
        raise OntologyError("Ontology document does not match the schema.", issues=issues) from None


def digest(data: bytes) -> str:
    return sha256(data).hexdigest()
