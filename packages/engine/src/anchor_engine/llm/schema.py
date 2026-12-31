"""JSON Schema in the strict subset every supported provider enforces.

Provider-side structured output accepts only a subset of JSON Schema: every object
lists all of its keys as required, forbids extra keys, and validation keywords such
as lengths or patterns are ignored or rejected. This module rewrites a Pydantic
schema into that subset. Pydantic still validates the reply afterwards, so nothing
the provider skips goes unchecked.
"""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic import BaseModel

_DROPPED = frozenset(
    {
        "title",
        "default",
        "examples",
        "minLength",
        "maxLength",
        "pattern",
        "format",
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "multipleOf",
        "minItems",
        "maxItems",
        "uniqueItems",
        "discriminator",
        "$defs",
    }
)
_FENCE = re.compile(r"^\s*```[a-zA-Z0-9_-]*\s*\n(.*?)\n?```\s*$", re.DOTALL)


def _strict(node: Any, definitions: dict[str, Any], seen: tuple[str, ...]) -> Any:
    if isinstance(node, list):
        return [_strict(item, definitions, seen) for item in node]
    if not isinstance(node, dict):
        return node
    if "$ref" in node:
        name = node["$ref"].rsplit("/", 1)[-1]
        if name in seen:
            raise ValueError(f"Recursive schema is not supported: {name}")
        resolved = _strict(definitions[name], definitions, (*seen, name))
        if "description" in node and isinstance(resolved, dict):
            resolved = {**resolved, "description": node["description"]}
        return resolved
    result = {
        key: _strict(value, definitions, seen) if key != "properties" else value
        for key, value in node.items()
        if key not in _DROPPED
    }
    if "properties" in result:
        result["properties"] = {
            name: _strict(value, definitions, seen) for name, value in result["properties"].items()
        }
        result["required"] = list(result["properties"])
        result["additionalProperties"] = False
    return result


def strict_schema(model: type[BaseModel]) -> dict[str, Any]:
    """The strict JSON Schema for a Pydantic output model."""
    schema = model.model_json_schema()
    strict: dict[str, Any] = _strict(schema, schema.get("$defs", {}), ())
    return strict


def parse_json(text: str) -> Any:
    """Parse a model reply that should be one JSON value.

    Tolerates the two deviations models make without native structured output:
    a Markdown code fence, and prose around the object.
    """
    candidate = text.strip()
    fenced = _FENCE.match(candidate)
    if fenced:
        candidate = fenced.group(1).strip()
    try:
        return json.loads(candidate)
    except ValueError:
        pass
    start, end = candidate.find("{"), candidate.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("Reply does not contain a JSON object.")
    return json.loads(candidate[start : end + 1])


def schema_instructions(schema: dict[str, Any]) -> str:
    """Appended to the system prompt when a provider cannot enforce the schema itself."""
    return (
        "\n\nReply with exactly one JSON object and nothing else: no prose, no Markdown "
        "fences. The object must conform to this JSON Schema:\n"
        + json.dumps(schema, separators=(",", ":"), ensure_ascii=False)
    )
