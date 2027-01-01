"""Vectors for the searchable entries of one published ontology.

An ontology has hundreds or thousands of entries, not millions, so vectors are kept
as one packed ``float32`` buffer and compared by brute force. That needs no vector
database or extension. With numpy installed (the ``vectors`` extra, which the server
brings along) ten thousand entries take a few milliseconds; without it search still
works, about forty times slower.
"""

from __future__ import annotations

import json
import math
import struct
from array import array
from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any

from ..errors import EngineError
from ..ontology.model import Ontology
from .passages import Passage


def _load_numpy() -> Any:
    try:
        import numpy
    except ImportError:
        return None
    return numpy


numpy = _load_numpy()

_MAGIC = b"ANCHORVEC1\n"


@dataclass(frozen=True)
class Embeddings:
    provider: str
    model: str
    dimensions: int
    keys: tuple[str, ...]
    # Row-major float32, little-endian, one L2-normalized row per key.
    data: bytes = field(repr=False)

    @classmethod
    def from_vectors(
        cls, provider: str, model: str, keys: Sequence[str], vectors: Sequence[Sequence[float]]
    ) -> Embeddings:
        if len(keys) != len(vectors) or not vectors:
            raise EngineError("Embedding count does not match the number of entries.")
        dimensions = len(vectors[0])
        packed = array("f")
        for vector in vectors:
            if len(vector) != dimensions:
                raise EngineError("Embeddings have inconsistent dimensions.")
            norm = math.sqrt(math.sumprod(vector, vector)) or 1.0
            packed.extend(value / norm for value in vector)
        if packed.itemsize != 4:
            raise EngineError("Unsupported platform float size.")
        return cls(provider, model, dimensions, tuple(keys), _little_endian(packed).tobytes())

    @cached_property
    def _matrix(self) -> Any:
        """The rows as a numpy matrix over the same bytes, or ``None`` without numpy."""
        if numpy is None:
            return None
        return numpy.frombuffer(self.data, dtype="<f4").reshape(-1, self.dimensions)

    def scores(self, query: Sequence[float]) -> list[float]:
        """Cosine similarity of ``query`` to every entry, in the order of ``keys``."""
        if len(query) != self.dimensions:
            return []
        norm = math.sqrt(math.sumprod(query, query)) or 1.0
        unit = [value / norm for value in query]
        if (matrix := self._matrix) is not None:
            result: list[float] = (matrix @ numpy.asarray(unit, dtype="<f4")).tolist()
            return result
        rows = _little_endian(array("f", self.data))
        size = self.dimensions
        return [
            math.sumprod(rows[start : start + size], unit) for start in range(0, len(rows), size)
        ]

    def to_bytes(self) -> bytes:
        header = json.dumps(
            {
                "provider": self.provider,
                "model": self.model,
                "dimensions": self.dimensions,
                "keys": list(self.keys),
            },
            separators=(",", ":"),
        ).encode("utf-8")
        return _MAGIC + struct.pack("<I", len(header)) + header + self.data

    @classmethod
    def from_bytes(cls, raw: bytes) -> Embeddings:
        try:
            if not raw.startswith(_MAGIC):
                raise ValueError
            start = len(_MAGIC) + 4
            (length,) = struct.unpack("<I", raw[len(_MAGIC) : start])
            header = json.loads(raw[start : start + length])
            data = raw[start + length :]
            keys = tuple(header["keys"])
            dimensions = int(header["dimensions"])
            if len(data) != len(keys) * dimensions * 4:
                raise ValueError
            return cls(header["provider"], header["model"], dimensions, keys, data)
        except (ValueError, KeyError, TypeError, struct.error):
            raise EngineError("Stored embeddings are corrupt.") from None


def _little_endian(values: array[float]) -> array[float]:
    import sys

    if sys.byteorder == "big":
        values.byteswap()
    return values


def texts(ontology: Ontology, passages: Sequence[Passage] = ()) -> list[tuple[str, str]]:
    """The text embedded for each searchable entry, keyed ``<kind>:<id>``."""
    entries: list[tuple[str, str]] = []
    for term in ontology.terms:
        parts = [term.name]
        if term.synonyms:
            parts.append("Also called: " + ", ".join(term.synonyms))
        if term.description:
            parts.append(term.description)
        if term.attributes:
            parts.append("Attributes: " + ", ".join(a.name for a in term.attributes))
        entries.append((f"term:{term.id}", ". ".join(parts)))
    for metric in ontology.metrics:
        parts = [metric.name, *metric.synonyms, metric.description, metric.formula or ""]
        entries.append((f"metric:{metric.id}", ". ".join(p for p in parts if p)))
    entries += [(f"rule:{rule.id}", rule.statement) for rule in ontology.rules]
    entries += [(f"passage:{passage.id}", passage.text) for passage in passages]
    return entries
