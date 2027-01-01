"""What holds today, when documents disagree.

Real document sets contradict themselves: a notice changes a policy that is still on
the shared drive, and two departments use one acronym for two things. Settling that
once, while building, is what saves every agent from having to do it on every question.

The model only decides how the statements relate. It works from quoted passages, and
nothing it returns is accepted unless it refers to statements that were given to it.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..errors import ModelError
from ..ontology.model import Rule, Term
from ..ontology.naming import match_key, words
from . import prompts
from .context import BuildContext

if TYPE_CHECKING:
    from .knowledge import Concept, DocumentedMetric

_GROUPS_PER_REQUEST = 12
_CLAIMS_PER_REQUEST = 60
# Two claims are worth comparing when they share this much of what is particular about them.
_CLOSE, _SAME_TOPIC = 0.3, 0.2
_GROUP_CLAIMS = 12
_COMMON, _COUNTED = 0.05, 40
_STEM = 6


@dataclass
class Statement:
    """One document's words about a name."""

    source: str
    text: str


@dataclass
class Meaning:
    """One thing a name stands for."""

    name: str
    definition: str
    formula: str
    # Positions of the statements that belong to it.
    members: list[int]


def _sources(names: dict[str, str], items: Iterable[Concept | DocumentedMetric]) -> list[Statement]:
    statements = []
    for item in items:
        source = item.evidence[0].source if item.evidence else ""
        quote = item.evidence[0].quote if item.evidence else ""
        formula = getattr(item, "formula", "")
        text = item.definition + (f" Formula: {formula}" if formula else "")
        text += f' Quote: "{quote}"' if quote else ""
        statements.append(Statement(names.get(source, source), text))
    return statements


def disagree(items: Sequence[Concept | DocumentedMetric]) -> bool:
    """Whether more than one document defines the name, in different words."""
    sources = {item.evidence[0].source for item in items if item.evidence}
    return len(sources) > 1 and len({match_key(item.definition) for item in items}) > 1


def settle(
    ctx: BuildContext,
    names: dict[str, str],
    groups: Sequence[tuple[str, Sequence[Concept | DocumentedMetric]]],
) -> list[list[Meaning]]:
    """The meanings of every group. An empty list means the model could not tell."""
    batches = [
        range(start, min(start + _GROUPS_PER_REQUEST, len(groups)))
        for start in range(0, len(groups), _GROUPS_PER_REQUEST)
    ]
    settled: list[list[Meaning]] = [[] for _ in groups]

    def ask(batch: range) -> prompts.Meanings | None:
        blocks = []
        for number in batch:
            name, items = groups[number]
            lines = [
                f"  {number}.{position} ({statement.source}) {statement.text}"
                for position, statement in enumerate(_sources(names, items))
            ]
            blocks.append(f"Group {number}: {name}\n" + "\n".join(lines))
        try:
            return ctx.ask(
                system=prompts.system(
                    prompts.SETTLE,
                    language=ctx.options.language,
                    instructions=ctx.options.instructions,
                ),
                prompt="\n\n".join(blocks),
                output=prompts.Meanings,
            )
        except ModelError as error:
            if error.status in (401, 403):
                raise
            ctx.warn("Conflicting definitions could not be settled; the longest was kept.")
            return None

    for batch, reply in zip(
        batches, ctx.map(ask, batches, stage="compiling", step="definitions"), strict=True
    ):
        for meaning in reply.meanings if reply else ():
            if meaning.group not in batch or not meaning.definition.strip():
                continue
            size = len(groups[meaning.group][1])
            prefix = f"{meaning.group}."
            members = [
                int(position)
                for id in meaning.statements
                if id.startswith(prefix)
                and (position := id.removeprefix(prefix)).isdigit()
                and int(position) < size
            ]
            if members:
                settled[meaning.group].append(
                    Meaning(
                        name=meaning.name.strip() or groups[meaning.group][0],
                        definition=meaning.definition.strip(),
                        formula=meaning.formula.strip(),
                        members=members,
                    )
                )
    return settled


@dataclass
class Claim:
    """Something a document states: a rule, or the definition of a term or measure."""

    text: str
    source: str
    quote: str
    topics: frozenset[str]
    domain: str | None
    # What to do when another claim replaces it.
    rule: Rule | None = None
    term: Term | None = None
    metric: DocumentedMetric | None = None


def _claims(
    rules: Sequence[Rule], terms: Sequence[Term], metrics: Sequence[DocumentedMetric]
) -> list[Claim]:
    claims = [
        Claim(r.statement, e[0].source, e[0].quote, frozenset(r.terms), r.domain, rule=r)
        for r in rules
        if (e := r.evidence)
    ]
    claims += [
        Claim(
            f"{t.name}: {t.description}",
            e[0].source,
            e[0].quote,
            frozenset({t.id}),
            t.domain,
            term=t,
        )
        for t in terms
        if (e := t.evidence) and t.description and len({item.source for item in e}) == 1
    ]
    claims += [
        Claim(
            f"{m.name}: {m.definition} {m.formula}".strip(),
            e[0].source,
            e[0].quote,
            frozenset({match_key(m.name)}),
            m.domain,
            metric=m,
        )
        for m in metrics
        if (e := m.evidence) and len({item.source for item in e}) == 1
    ]
    return claims


def _comparable(left: Claim, right: Claim) -> bool:
    """A part of the organization cannot change the rules of another one."""
    return left.source != right.source and (
        left.domain == right.domain or left.domain is None or right.domain is None
    )


def _tokens(text: str) -> set[str]:
    """Words by their beginning (*approves*, *approval*), and numbers as they are: a change
    usually mentions the value it changes."""
    return {
        word if word.isdigit() else match_key(word)[:_STEM]
        for word in words(text)
        if word.isdigit() or len(word) > 2
    }


def _alike(claims: Sequence[Claim]) -> list[list[int]]:
    """Small groups of claims from different documents that talk about the same thing.

    Two claims are close when they share words that few others use. The closest pairs are
    joined first and groups stay small: joining everything that is linked to something
    would soon put a whole company into one group, where no pair can be told apart.
    """
    tokens = [_tokens(claim.text) for claim in claims]
    found: defaultdict[str, list[int]] = defaultdict(list)
    for index, vocabulary in enumerate(tokens):
        for token in vocabulary:
            found[token].append(index)
    rarity = {token: math.log(len(claims) / len(users)) for token, users in found.items()}
    weight = [sum(rarity[token] for token in vocabulary) or 1.0 for vocabulary in tokens]
    # Words that many claims contain weigh little: with many claims they are not even counted.
    common = max(_COUNTED, int(len(claims) * _COMMON))
    shared: defaultdict[tuple[int, int], float] = defaultdict(float)
    for token, users in found.items():
        if len(users) <= common:
            for position, left in enumerate(users):
                for right in users[position + 1 :]:
                    if _comparable(claims[left], claims[right]):
                        shared[left, right] += rarity[token]
    pairs = []
    for (left, right), common_weight in shared.items():
        closeness = common_weight / min(weight[left], weight[right])
        if claims[left].topics & claims[right].topics:
            closeness += _SAME_TOPIC
        if closeness >= _CLOSE:
            pairs.append((-closeness, left, right))
    groups: dict[int, list[int]] = {}
    place: dict[int, int] = {}
    for _, left, right in sorted(pairs):
        one = groups.setdefault(place.setdefault(left, left), [left])
        other = groups.setdefault(place.setdefault(right, right), [right])
        if one is not other and len(one) + len(other) <= _GROUP_CLAIMS:
            groups.pop(place[right])
            one += other
            place.update(dict.fromkeys(other, place[left]))
    return [sorted(members) for members in groups.values() if len(members) > 1]


def in_force(
    ctx: BuildContext,
    rules: list[Rule],
    terms: list[Term],
    metrics: list[DocumentedMetric],
    names: dict[str, str],
) -> tuple[list[Rule], list[Term]]:
    """Mark what a newer document replaces: rules point to the newer rule, definitions of
    terms and measures say what changed."""
    claims = _claims(rules, terms, metrics) if ctx.uses_model and len(names) > 1 else []
    groups = _alike(claims)
    if not groups:
        return rules, terms
    # One request compares a limited number of claims, however many documents there are.
    batches: list[list[list[int]]] = []
    for group in groups:
        if batches and sum(map(len, batches[-1])) + len(group) <= _CLAIMS_PER_REQUEST:
            batches[-1].append(group)
        else:
            batches.append([group])

    def ask(batch: list[list[int]]) -> prompts.Replacements | None:
        blocks = [
            "\n".join(
                f"- r{index} ({names.get(claims[index].source, claims[index].source)}) "
                f'{claims[index].text} Quote: "{claims[index].quote}"'
                for index in group
            )
            for group in batch
        ]
        try:
            return ctx.ask(
                system=prompts.system(
                    prompts.IN_FORCE,
                    language=ctx.options.language,
                    instructions=ctx.options.instructions,
                ),
                prompt="\n\n".join(blocks),
                output=prompts.Replacements,
            )
        except ModelError as error:
            if error.status in (401, 403):
                raise
            ctx.warn("Rules were not compared: some may have been replaced by newer ones.")
            return None

    newer_of: dict[int, int] = {}
    for reply in ctx.map(ask, batches, stage="compiling", step="rules"):
        for pair in reply.replacements if reply else ():
            older, newer = _index(pair.older, claims), _index(pair.newer, claims)
            if older is None or newer is None or claims[older].source == claims[newer].source:
                continue
            # Follow the chain: nothing can end up replaced by itself.
            step: int | None = newer
            while step is not None and step != older:
                step = newer_of.get(step)
            if step is None:
                newer_of[older] = newer
    replaced: dict[str, str] = {}
    changed: dict[str, str] = {}
    for older, newer in newer_of.items():
        claim, change = claims[older], claims[newer]
        note = f" Changed by a newer document ({names.get(change.source, '')}): {change.text}"
        if claim.rule is not None and change.rule is not None:
            replaced[claim.rule.id] = change.rule.id
        elif claim.term is not None:
            changed[claim.term.id] = note
        elif claim.metric is not None:
            claim.metric.definition += note
    return (
        [
            r.model_copy(update={"superseded_by": replaced[r.id]}) if r.id in replaced else r
            for r in rules
        ],
        [
            t.model_copy(update={"description": t.description + changed[t.id]})
            if t.id in changed
            else t
            for t in terms
        ],
    )


def _index(id: str, claims: Sequence[Claim]) -> int | None:
    number = id.strip().removeprefix("r")
    return int(number) if number.isdigit() and int(number) < len(claims) else None
