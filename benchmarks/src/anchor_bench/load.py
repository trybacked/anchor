"""How many agents can one Anchor server feed at the same time?

Every simulated agent asks for the context of one question after another over HTTP, with
no pause, which is far more than a real agent does: a model thinks for seconds between two
look-ups. No model answers here, so what is measured is Anchor and nothing else.
"""

from __future__ import annotations

import asyncio
import statistics
import time
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import cycle, islice

import httpx


@dataclass(frozen=True)
class Load:
    agents: int
    requests: int
    failed: int
    per_second: float
    median_ms: float
    slow_ms: float
    slowest_ms: float


async def _agent(
    client: httpx.AsyncClient, questions: Sequence[str], start: int, until: float
) -> list[tuple[float, bool]]:
    seen: list[tuple[float, bool]] = []
    for question in islice(cycle(questions), start, None):
        if time.perf_counter() >= until:
            return seen
        began = time.perf_counter()
        try:
            reply = await client.post("/v1/context", json={"question": question})
            worked = reply.status_code == 200 and bool(reply.json()["text"])
        except httpx.HTTPError:
            worked = False
        seen.append((time.perf_counter() - began, worked))
    return seen


async def _run(url: str, key: str, questions: Sequence[str], agents: int, seconds: float) -> Load:
    limits = httpx.Limits(max_connections=agents, max_keepalive_connections=agents)
    headers = {"Authorization": f"Bearer {key}"}
    async with httpx.AsyncClient(
        base_url=url, headers=headers, limits=limits, timeout=60, trust_env=False
    ) as client:
        # The first question loads the ontology: a server does that once.
        await client.post("/v1/context", json={"question": questions[0]})
        began = time.perf_counter()
        until = began + seconds
        work = [_agent(client, questions, number * 7, until) for number in range(agents)]
        seen = [entry for entries in await asyncio.gather(*work) for entry in entries]
        lasted = time.perf_counter() - began
    times = sorted(1000 * took for took, _ in seen)
    return Load(
        agents=agents,
        requests=len(seen),
        failed=sum(not worked for _, worked in seen),
        per_second=len(seen) / lasted,
        median_ms=statistics.median(times),
        slow_ms=times[int(0.95 * (len(times) - 1))],
        slowest_ms=times[-1],
    )


def run(url: str, key: str, questions: Sequence[str], agents: int, seconds: float = 10.0) -> Load:
    return asyncio.run(_run(url, key, questions, agents, seconds))
