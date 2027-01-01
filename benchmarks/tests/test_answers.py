"""The grader must not depend on luck: row order, close numbers, zeros and spelling."""

import pytest

from anchor_bench.answers import same_rows, same_text
from anchor_bench.database import Rows


def rows(*values, columns=None):
    width = len(values[0]) if values else 1
    return Rows(columns or [f"c{n}" for n in range(width)], list(values))


def test_order_of_rows_and_columns_does_not_matter():
    expected = rows(("a", 1), ("b", 2))
    assert same_rows(expected, rows((2, "b"), (1, "a")))
    assert not same_rows(expected, rows((1, "b"), (2, "a")))


def test_numbers_that_are_almost_equal_do_not_steal_each_others_row():
    # Found in the first scoring of the group run: a right answer was refused because the
    # first close number that fitted was taken, and nothing was left for the last row.
    expected = rows(
        ("FB", 99.4),
        ("MSFT", 99.4286),
        ("JPM", 99.4286),
        ("TSLA", 99.4583),
        ("VXUS", 99.4091),
        ("QQQ", 99.34375),
    )
    given = rows(
        ("MSFT", 99.4286),
        ("JPM", 99.4286),
        ("VXUS", 99.4091),
        ("QQQ", 99.34375),
        ("FB", 99.4),
        ("TSLA", 99.4583),
    )
    assert same_rows(expected, given) and same_rows(given, expected)


def test_an_extra_column_is_fine_but_an_extra_row_is_not():
    assert same_rows(rows((3,)), rows(("ignored", 3)))
    assert not same_rows(rows((3,)), rows((3,), (3,)))


@pytest.mark.parametrize(
    ("given", "right"), [(0.25, True), (25.0, True), (24.99, True), (24.8, False)]
)
def test_a_rate_may_be_a_fraction_or_a_percentage(given, right):
    assert same_rows(rows((25.0,)), rows((given,))) is right


def test_whole_numbers_must_be_exact():
    assert not same_rows(rows((10_000,)), rows((10_001,)))


def test_periods_without_data_are_optional_only_when_the_question_says_so():
    expected, given = rows(("2026-01", 5)), rows(("2026-01-01", 5), ("2026-02-01", 0))
    assert not same_rows(expected, given)
    assert same_rows(expected, given, empty_periods_optional=True)


def test_texts():
    assert same_text("Finance Director (Anna Berg)", ["finance director"])
    assert same_text("25 kg", ["25"]) and not same_text("31.5 kg, since July 25", ["25"])


def test_a_text_that_also_mentions_a_wrong_answer():
    assert same_text("the CFO, not the CEO", ["cfo"], rejected=["ceo"])
    assert not same_text("the CEO, with the CFO", ["cfo"], rejected=["ceo"])
    assert not same_text("the CEO", ["cfo"], rejected=["ceo"])
    assert same_text("50 pieces each, 2,000 euro in all", ["50 pieces"], rejected=["2,000"])


def test_lenient_forgives_presentation_and_nothing_else():
    expected, given = rows(("EN", 3), ("ES", 0)), rows(("EN", 3), ("ES", None), ("FR", 0))
    assert not same_rows(expected, given)
    assert same_rows(expected, given, lenient=True)
    assert not same_rows(expected, rows(("EN", 4)), lenient=True)
    # Names alone are data too: a missing one is a mistake.
    assert not same_rows(rows(("a",), ("b",)), rows(("a",)), lenient=True)
