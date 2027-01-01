"""Is an answer right? Decided by comparing results, never by a model."""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from .database import Rows

Verdict = Literal["correct", "wrong", "abstained"]
_MONTH = re.compile(r"^(\d{4})-(\d{2})$")
_DAY = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:[T ]00:00(?::00(?:\.0+)?)?(?:\+00(?::?00)?)?)?$")
_NUMBER = re.compile(r"^-?\d+(?:\.\d+)?$")
_NOISE = re.compile(r"[^\w%€$£.]+")


def _plain(value: Any) -> Any:
    """One spelling for equal values: numbers as floats, days as ISO, text folded."""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, (int, float, Decimal)):
        return float(value)
    if isinstance(value, (datetime, date)):
        value = value.isoformat(sep=" ") if isinstance(value, datetime) else value.isoformat()
    text = " ".join(str(value).split()).casefold()
    if match := _MONTH.match(text):
        return f"{match[1]}-{match[2]}-01"
    if match := _DAY.match(text):
        return match[1]
    return float(text) if _NUMBER.match(text) else text


def _close(left: float, right: float) -> bool:
    # Half a cent, or one part in a thousand: rounding is not a mistake.
    return abs(left - right) <= max(0.0051, 0.001 * min(abs(left), abs(right)))


def _same(expected: Any, actual: Any, scale: float) -> bool:
    if isinstance(expected, float) and isinstance(actual, float):
        if scale == 1.0 and expected.is_integer() and actual.is_integer():
            return expected == actual
        return _close(expected * scale, actual)
    return type(expected) is type(actual) and bool(expected == actual)


def _matches(
    expected: Sequence[Sequence[Any]], actual: Sequence[Sequence[Any]], scales: Sequence[float]
) -> bool:
    """Whether the two lists hold the same rows, in any order.

    Close numbers can fit more than one row, so taking the first that fits is not enough:
    a row that is already taken moves to another one when it can.
    """
    if len(expected) != len(actual):
        return False
    owner: dict[int, int] = {}

    def place(row: int, tried: set[int]) -> bool:
        for index, candidate in enumerate(actual):
            if index in tried or not all(map(_same, expected[row], candidate, scales)):
                continue
            tried.add(index)
            if index not in owner or place(owner[index], tried):
                owner[index] = row
                return True
        return False

    return all(place(row, set()) for row in range(len(expected)))


def _holds_data(row: Sequence[Any]) -> bool:
    measured = [value for value in row if value is None or isinstance(value, float)]
    return not measured or any(measured)


def same_rows(
    expected: Rows, actual: Rows, *, empty_periods_optional: bool = False, lenient: bool = False
) -> bool:
    """Whether ``actual`` holds the expected result.

    Column names, column order and row order do not matter, extra columns are
    fine, and a rate may be a fraction or a percentage.

    ``lenient`` also forgives what is only presentation, in every question: nothing written
    as NULL instead of zero, and rows of zeros that one side lists and the other leaves out.
    """
    if lenient and same_rows(expected, actual, empty_periods_optional=empty_periods_optional):
        return True
    wanted = [[_plain(value) for value in row] for row in expected.rows]
    given = [[_plain(value) for value in row] for row in actual.rows]
    if lenient:
        wanted = [[0.0 if value is None else value for value in row] for row in wanted]
        given = [[0.0 if value is None else value for value in row] for row in given]
    if empty_periods_optional or lenient:
        wanted, given = [r for r in wanted if _holds_data(r)], [r for r in given if _holds_data(r)]
    if len(wanted) != len(given):
        return False
    if not wanted:
        return True
    width, available = len(expected.columns), len(actual.columns)
    if available < width:
        return False
    options: list[list[tuple[int, float]]] = []
    for column in range(width):
        left = [[row[column]] for row in wanted]
        fits = [
            (candidate, scale)
            for candidate in range(available)
            for scale in (1.0, 100.0, 0.01)
            if _matches(left, [[row[candidate]] for row in given], [scale])
        ]
        if not fits:
            return False
        options.append(fits)

    def assign(column: int, chosen: list[tuple[int, float]]) -> bool:
        if column == width:
            projected = [[row[index] for index, _ in chosen] for row in given]
            return _matches(wanted, projected, [scale for _, scale in chosen])
        used = {index for index, _ in chosen}
        return any(
            assign(column + 1, [*chosen, option])
            for option in options[column]
            if option[0] not in used
        )

    return assign(0, [])


def _words(text: str) -> str:
    return f" {_NOISE.sub(' ', text.casefold()).strip(' .')} "


def same_text(value: str, accepted: Sequence[str], rejected: Sequence[str] = ()) -> bool:
    """Whether a short text states an accepted answer.

    When it also mentions a rejected one, the first of the two is the answer: "Finance, not
    the panel" is right and "the panel, with Finance" is not.
    """
    given = _words(value)
    wrong = [at for text in rejected if (at := given.find(_words(text))) >= 0]
    numbers = [float(n.replace(",", "")) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", value)]
    for text in accepted:
        if _NUMBER.match(text):
            if numbers and numbers[0] == float(text) and len(set(numbers)) == 1 and not wrong:
                return True
        elif (at := given.find(_words(text))) >= 0 and all(at < other for other in wrong):
            return True
    return False
