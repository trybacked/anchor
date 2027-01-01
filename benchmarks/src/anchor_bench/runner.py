"""An agent that works through a model's API, for anybody who has a key.

It sits in the same seats as any other agent: same task, same program, same journal. A model
behind an API cannot run a program, so it writes the calls it wants to make and gets back
what the program printed.
"""

from __future__ import annotations

import threading
from collections.abc import Sequence

from pydantic import BaseModel

from anchor_engine import EngineError
from anchor_engine.llm.base import ChatModel, UsageLedger
from anchor_engine.llm.structured import generate

from .seats import Room, Seat

_MOST_STEPS = 60
_SYSTEM = """\
You complete the task below. You have no shell: write the calls of ./tool that you want to
make, and their output comes back in the next message.

- `tool` is the word after ./tool, for example "sql" or "submit".
- `argument` is what follows it on the command line or on standard input, without quotes around it.
- Make several calls at once when none of them needs the result of another.
- When every answer has been received, reply with no calls and "finished": true.
"""


class Call(BaseModel):
    tool: str
    argument: str


class Step(BaseModel):
    calls: list[Call]
    finished: bool


class Budget:
    """The most tokens a whole run may use. Shared by its agents, checked before each step."""

    def __init__(self, tokens: int):
        self._tokens = tokens
        self.ledger = UsageLedger()

    @property
    def used(self) -> int:
        total = self.ledger.total()
        return total.input_tokens + total.output_tokens

    @property
    def spent(self) -> bool:
        return self.used >= self._tokens


def work(seat: Seat, task: str, room: Room, chat: ChatModel, budget: Budget) -> str:
    """Let a model do one task to the end. Returns why it stopped."""
    said: list[str] = []
    for _ in range(_MOST_STEPS):
        if budget.spent:
            return "token budget used up"
        prompt = "\n\n".join([task, *said])
        try:
            step = generate(chat, system=_SYSTEM, prompt=prompt, output=Step, ledger=budget.ledger)
        except EngineError as error:
            return f"model error: {error}"
        for call in step.calls:
            _, output = room.use(seat.token, call.tool, call.argument)
            said.append(f"$ ./tool {call.tool} {call.argument}\n{output}")
        if step.finished or not step.calls:
            return "finished"
    return f"no end after {_MOST_STEPS} steps"


def work_all(
    seats: Sequence[tuple[Seat, str]],
    room: Room,
    chat: ChatModel,
    budget: Budget,
    *,
    parallel: int,
) -> dict[str, str]:
    """Every seat once, a few at a time. Returns how each one ended."""
    waiting = list(seats)
    ended: dict[str, str] = {}
    lock = threading.Lock()

    def agent() -> None:
        while True:
            with lock:
                if not waiting:
                    return
                seat, task = waiting.pop(0)
            outcome = work(seat, task, room, chat, budget)
            with lock:
                ended[seat.token] = outcome

    threads = [threading.Thread(target=agent) for _ in range(min(parallel, len(waiting)))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return ended
