"""The tools behind every claim, checked against values worked out by hand."""

import pytest

from anchor_bench.statistics import compare, holm, mcnemar, wilson


def test_wilson_interval_stays_between_nothing_and_everything():
    assert wilson(0, 0) == (0.0, 1.0)
    low, high = wilson(64, 64)
    assert low == pytest.approx(0.9434, abs=1e-4) and high == 1.0
    low, high = wilson(50, 100)
    assert (low, high) == pytest.approx((0.4038, 0.5962), abs=1e-4)


def test_mcnemar_is_a_coin_toss_over_the_pairs_that_differ():
    assert mcnemar(0, 0) == 1.0
    # Six heads in a row, or six tails: 2 / 2**6.
    assert mcnemar(6, 0) == mcnemar(0, 6) == pytest.approx(0.03125)
    # 12 against 3 of 15: twice the sum of the binomial tail.
    assert mcnemar(12, 3) == pytest.approx(2 * (1 + 15 + 105 + 455) / 2**15)
    assert mcnemar(5, 5) == 1.0


def test_holm_asks_more_of_the_smallest_p_value():
    assert holm({"a": 0.01, "b": 0.04, "c": 0.03}) == pytest.approx(
        {"a": 0.03, "b": 0.06, "c": 0.06}
    )
    assert holm({"a": 0.9, "b": 0.8}) == {"a": 1.0, "b": 1.0}


def test_two_arms_are_compared_on_the_questions_they_share():
    first = {n: n % 10 != 0 for n in range(100)}
    second = {n: n % 5 != 0 for n in range(120)}
    cluster = {n: n // 20 for n in range(100)}
    found = compare(first, second, cluster, samples=500)
    assert (found.questions, found.only_first, found.only_second) == (100, 10, 0)
    assert found.difference == pytest.approx(0.1)
    # Every session has the same difference, so resampling sessions cannot move it.
    assert (found.low, found.high) == pytest.approx((0.1, 0.1))
    assert compare(first, second, cluster, samples=500) == found
