"""Stable identifiers and human-readable names derived from schema objects."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Container

_NON_WORD = re.compile(r"[^a-z0-9]+")
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_UNCHANGED = ("ss", "us", "is", "news")


def fold(text: str) -> str:
    """Lowercase ASCII form used for matching names across sources."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower()


def slugify(text: str, *, fallback: str = "item") -> str:
    """``Net revenue (EUR)`` -> ``net_revenue_eur``."""
    slug = _NON_WORD.sub("_", fold(_CAMEL.sub(" ", text))).strip("_")
    return slug or fallback


def unique(base: str, taken: Container[str]) -> str:
    """Return ``base`` or the first ``base_N`` that is not taken."""
    if base not in taken:
        return base
    suffix = 2
    while f"{base}_{suffix}" in taken:
        suffix += 1
    return f"{base}_{suffix}"


def singularize(word: str) -> str:
    """Light English singular used only for display names and identifiers."""
    lower = word.lower()
    if len(lower) < 4 or lower.endswith(_UNCHANGED):
        return word
    if lower.endswith("ies"):
        return word[:-3] + "y"
    if lower.endswith(("sses", "shes", "ches", "xes", "zes", "uses")):
        return word[:-2]
    if lower.endswith("s"):
        return word[:-1]
    return word


def words(identifier: str) -> list[str]:
    """Split ``order_items`` or ``orderItems`` into lowercase words."""
    return [w for w in _NON_WORD.split(fold(_CAMEL.sub(" ", identifier))) if w]


def humanize(identifier: str, *, singular: bool = False) -> str:
    """``order_items`` -> ``Order items`` (or ``Order item``)."""
    parts = words(identifier)
    if not parts:
        return identifier
    if singular:
        parts[-1] = singularize(parts[-1])
    text = " ".join(parts)
    return text[:1].upper() + text[1:]


def match_key(text: str) -> str:
    """Key that treats ``Customers``, ``customer`` and ``CUSTOMER_`` as equal."""
    parts = words(text)
    return " ".join(singularize(p) for p in parts)
