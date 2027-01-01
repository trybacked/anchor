"""The few statistical tools the comparison needs, in plain Python.

Every function is deterministic: resampling uses a fixed seed, so anyone who repeats
the analysis of the published answers gets the same numbers.
"""

from __future__ import annotations

import math
import random
from collections.abc import Hashable, Mapping, Sequence
from dataclasses import dataclass

_Z = 1.959963984540054
_SEED = 20261231


def wilson(right: int, total: int) -> tuple[float, float]:
    """95% interval for a proportion. Stays inside 0 and 1 and works for small samples."""
    if total == 0:
        return 0.0, 1.0
    share = right / total
    center = share + _Z**2 / (2 * total)
    margin = _Z * math.sqrt(share * (1 - share) / total + _Z**2 / (4 * total**2))
    scale = 1 + _Z**2 / total
    return max(0.0, (center - margin) / scale), min(1.0, (center + margin) / scale)


def mcnemar(only_first: int, only_second: int) -> float:
    """Exact two-sided p-value for paired yes/no outcomes.

    Pairs where both sides did the same say nothing about which is better. Among the
    others, if neither side were better, each would win half of them: a fair coin.
    """
    total = only_first + only_second
    if total == 0:
        return 1.0
    tail = sum(math.comb(total, k) for k in range(min(only_first, only_second) + 1))
    return float(min(1.0, 2 * tail / 2**total))


def holm(p_values: Mapping[str, float]) -> dict[str, float]:
    """P-values corrected for asking several questions of the same data."""
    ordered = sorted(p_values.items(), key=lambda item: item[1])
    corrected: dict[str, float] = {}
    highest = 0.0
    for rank, (name, value) in enumerate(ordered):
        highest = max(highest, min(1.0, value * (len(ordered) - rank)))
        corrected[name] = highest
    return {name: corrected[name] for name in p_values}


@dataclass(frozen=True)
class Paired:
    """Two arms on the same questions."""

    questions: int
    first: float
    second: float
    # Questions that only one of the two got right.
    only_first: int
    only_second: int
    p_value: float
    # 95% interval of ``first - second``, resampling whole sessions.
    low: float
    high: float

    @property
    def difference(self) -> float:
        return self.first - self.second


def compare(
    first: Mapping[Hashable, bool],
    second: Mapping[Hashable, bool],
    cluster: Mapping[Hashable, Hashable],
    *,
    samples: int = 10_000,
) -> Paired:
    """Compare two arms question by question.

    Answers of one session share an agent, a company and its luck, so the interval
    resamples whole clusters instead of pretending that every answer is independent.
    """
    keys = sorted(first.keys() & second.keys(), key=repr)
    if not keys:
        raise ValueError("The arms share no question.")
    groups: dict[Hashable, list[int]] = {}
    for key in keys:
        groups.setdefault(cluster[key], []).append(int(first[key]) - int(second[key]))
    sums = [(sum(values), len(values)) for _, values in sorted(groups.items(), key=repr)]
    generator = random.Random(_SEED)
    draws = []
    for _ in range(samples):
        picked = generator.choices(sums, k=len(sums))
        draws.append(sum(total for total, _ in picked) / sum(size for _, size in picked))
    draws.sort()
    only_first = sum(first[key] and not second[key] for key in keys)
    only_second = sum(second[key] and not first[key] for key in keys)
    return Paired(
        questions=len(keys),
        first=sum(first[key] for key in keys) / len(keys),
        second=sum(second[key] for key in keys) / len(keys),
        only_first=only_first,
        only_second=only_second,
        p_value=mcnemar(only_first, only_second),
        low=draws[int(0.025 * samples)],
        high=draws[int(0.975 * samples) - 1],
    )


def agreement(answers: Sequence[Mapping[Hashable, Hashable]]) -> float:
    """How often two agents, taken at random, give the same answer to a question."""
    same = pairs = 0
    for position, one in enumerate(answers):
        for other in answers[position + 1 :]:
            for key in one.keys() & other.keys():
                pairs += 1
                same += one[key] == other[key]
    return same / pairs if pairs else 0.0
