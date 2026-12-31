"""What the documents say: concepts, relationships, metrics and rules, with proof.

A model reads each passage and proposes findings. Every finding must quote the
passage, and the quote is then located in the extracted text by plain string
search. Findings whose quote is not there are dropped. That check, not the model,
is what makes a cited definition trustworthy.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field

from ..documents import Chunk, Document, ParsedDocument, chunk, parse
from ..errors import DocumentError, ModelError
from ..llm.base import Attachment
from ..ontology.model import Evidence
from ..ontology.naming import match_key
from . import prompts
from .context import BuildContext

_MAX_EVIDENCE = 4
_MAX_QUOTE = 400
_TYPOGRAPHY = str.maketrans(
    {"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-", "\u00a0": " ", "\u00ad": ""}
)
_LINE_HYPHEN = re.compile(r"-\s*\n\s*")
_SPACE = re.compile(r"\s+")
_ELLIPSIS = re.compile(r"\.{3,}|…")
# "Term: definition" and "Term - definition" glossary lines.
_GLOSSARY_LINE = re.compile(
    r"^\s*(?:[-*•]\s+)?(?:\*\*|__)?(?P<name>[A-ZÀ-Ý][^:*_\n|]{1,58}?)(?:\*\*|__)?\s*"
    r"(?::|\s[—–-]\s)\s*(?P<definition>\S.{14,400})$"
)
_DEFINITION = re.compile(
    r"(?P<name>[A-ZÀ-Ý][\w'’\-]*(?: [\w'’\-]+){0,4}) "
    r"(?:is defined as|are defined as|means|refers to|si intende|è definit[oa] come|significa) "
    r"(?P<definition>[^.\n]{15,300}\.)"
)
# A definition that states a calculation describes a measure, not a thing.
_CALCULATION = re.compile(
    r"\b(?:minus|plus|divided by|multiplied by|sum of|total of|number of|count of|average of|"
    r"ratio of|percentage of|share of|meno|più|diviso per|moltiplicato per|somma d|numero di|"
    r"media d|rapporto tra|percentuale di)\b|[0-9a-z)] [-+/×÷*] [0-9a-z(]",
    re.IGNORECASE,
)


@dataclass
class Concept:
    name: str
    kind: str
    definition: str
    synonyms: list[str] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)
    linked: bool = False


@dataclass
class Relation:
    subject: str
    predicate: str
    object: str
    description: str
    evidence: list[Evidence]


@dataclass
class DocumentedMetric:
    name: str
    definition: str
    formula: str
    unit: str
    evidence: list[Evidence]
    implemented: bool = False


@dataclass
class DocumentedRule:
    statement: str
    concepts: list[str]
    evidence: list[Evidence]


@dataclass
class Knowledge:
    documents: list[ParsedDocument] = field(default_factory=list)
    concepts: list[Concept] = field(default_factory=list)
    relations: list[Relation] = field(default_factory=list)
    metrics: list[DocumentedMetric] = field(default_factory=list)
    rules: list[DocumentedRule] = field(default_factory=list)

    def merge(self, other: Knowledge) -> None:
        self.concepts += other.concepts
        self.relations += other.relations
        self.metrics += other.metrics
        self.rules += other.rules


def normalize(text: str) -> str:
    """The form in which a quote and its source are compared."""
    text = _LINE_HYPHEN.sub("", text.translate(_TYPOGRAPHY))
    return _SPACE.sub(" ", text).casefold().strip()


class Locator:
    """Finds a quote in a document and reports where it is."""

    def __init__(self, document: ParsedDocument):
        self._document = document
        self._starts: list[int] = []
        parts: list[str] = []
        offset = 0
        for section in document.sections:
            text = normalize(section.text)
            self._starts.append(offset)
            parts.append(text)
            offset += len(text) + 1
        self._text = " ".join(parts)

    def find(self, quote: str) -> Evidence | None:
        needle = normalize(quote).strip(" .\"'")
        fragments = [f.strip() for f in _ELLIPSIS.split(needle) if len(f.strip()) >= 8]
        if not fragments:
            return None
        position = self._text.find(fragments[0])
        if position < 0:
            return None
        cursor = position
        for fragment in fragments[1:]:
            cursor = self._text.find(fragment, cursor, cursor + 4000)
            if cursor < 0:
                return None
        section = self._document.sections[bisect_right(self._starts, position) - 1]
        return Evidence(
            source=self._document.id,
            quote=_SPACE.sub(" ", quote).strip()[:_MAX_QUOTE],
            page=section.page,
            section=section.title,
        )


def read_documents(ctx: BuildContext, documents: Sequence[Document]) -> list[ParsedDocument]:
    """Parse every document. One unreadable file fails the build with its name."""
    parsed: list[ParsedDocument] = []
    taken: set[str] = set()
    ctx.progress("ingesting", "documents", 0, len(documents))
    for index, document in enumerate(documents, start=1):
        ctx.checkpoint()
        try:
            result = parse(document, ctx.options.document_limits)
        except DocumentError as error:
            raise DocumentError(f"{document.name}: {error}") from None
        if result.id in taken:
            suffix = 2
            while f"{result.id}_{suffix}" in taken:
                suffix += 1
            result = ParsedDocument(**{**result.__dict__, "id": f"{result.id}_{suffix}"})
        taken.add(result.id)
        if result.truncated:
            ctx.warn(f"{document.name} is longer than the text limit and was truncated.")
        parsed.append(result)
        ctx.progress("ingesting", "documents", index, len(documents))
    return parsed


def _grounded(
    findings: prompts.DocumentFindings, locator: Locator | None, document: ParsedDocument
) -> tuple[Knowledge, int]:
    """Keep findings whose quote is in the document. Returns them and the number dropped."""
    knowledge = Knowledge()
    dropped = 0

    def evidence(quote: str) -> list[Evidence] | None:
        if locator is None:
            # A scanned document has no text to check against. Keep the quote, marked.
            text = _SPACE.sub(" ", quote).strip()[:_MAX_QUOTE]
            return [Evidence(source=document.id, quote=text, verified=False)] if text else None
        found = locator.find(quote)
        return [found] if found else None

    for concept in findings.concepts:
        proof = evidence(concept.quote)
        if proof and concept.name.strip() and concept.definition.strip():
            knowledge.concepts.append(
                Concept(
                    name=concept.name.strip(),
                    kind=concept.kind,
                    definition=concept.definition.strip(),
                    synonyms=[s.strip() for s in concept.synonyms if s.strip()],
                    evidence=proof,
                )
            )
        else:
            dropped += 1
    for relation in findings.relationships:
        proof = evidence(relation.quote)
        if proof and relation.subject.strip() and relation.object.strip():
            knowledge.relations.append(
                Relation(
                    subject=relation.subject.strip(),
                    predicate=relation.predicate.strip(),
                    object=relation.object.strip(),
                    description=relation.description.strip(),
                    evidence=proof,
                )
            )
        else:
            dropped += 1
    for metric in findings.metrics:
        proof = evidence(metric.quote)
        if proof and metric.name.strip():
            knowledge.metrics.append(
                DocumentedMetric(
                    name=metric.name.strip(),
                    definition=metric.definition.strip(),
                    formula=metric.formula.strip(),
                    unit=metric.unit.strip(),
                    evidence=proof,
                )
            )
        else:
            dropped += 1
    for rule in findings.rules:
        proof = evidence(rule.quote)
        if proof and rule.statement.strip():
            knowledge.rules.append(
                DocumentedRule(
                    statement=rule.statement.strip(),
                    concepts=[c.strip() for c in rule.concepts if c.strip()],
                    evidence=proof,
                )
            )
        else:
            dropped += 1
    return knowledge, dropped


def _passage(document: ParsedDocument, part: Chunk) -> str:
    where = ""
    if part.page_start is not None:
        pages = (
            f"page {part.page_start}"
            if part.page_end in (None, part.page_start)
            else f"pages {part.page_start}-{part.page_end}"
        )
        where = f" ({pages})"
    title = f"\nSection: {part.title}" if part.title else ""
    return f"Document: {document.name}{where}{title}\n\n<passage>\n{part.text}\n</passage>"


def _by_pattern(document: ParsedDocument, locator: Locator) -> Knowledge:
    """Glossary lines and explicit definitions, found without a model."""
    knowledge = Knowledge()
    seen: set[str] = set()

    def add(name: str, definition: str, quote: str) -> None:
        name = name.strip(" *_")
        key = match_key(name)
        proof = locator.find(quote)
        if not key or key in seen or len(name.split()) > 6 or proof is None:
            return
        seen.add(key)
        kind = "metric" if _CALCULATION.search(definition) else "other"
        knowledge.concepts.append(
            Concept(name=name, kind=kind, definition=definition.strip(), evidence=[proof])
        )

    for section in document.sections:
        for line in section.text.splitlines():
            found = _GLOSSARY_LINE.match(line)
            if found and not found["name"].strip().endswith((".", "?", "!")):
                add(found["name"], found["definition"], line)
        for found in _DEFINITION.finditer(section.text):
            add(found["name"], found["definition"], found.group(0))
    return knowledge


def _merge_evidence(*groups: list[Evidence]) -> list[Evidence]:
    merged: list[Evidence] = []
    seen: set[tuple[str, str]] = set()
    for group in groups:
        for item in group:
            key = (item.source, normalize(item.quote))
            if key not in seen:
                seen.add(key)
                merged.append(item)
    return merged[:_MAX_EVIDENCE]


def _combine(members: list[Concept], canonical: str | None = None) -> Concept:
    names = Counter(member.name for member in members)
    name = canonical or names.most_common(1)[0][0]
    kinds = Counter(member.kind for member in members if member.kind != "other")
    synonyms: list[str] = []
    taken = {match_key(name)}
    for candidate in [m.name for m in members] + [s for m in members for s in m.synonyms]:
        key = match_key(candidate)
        if key and key not in taken:
            taken.add(key)
            synonyms.append(candidate)
    return Concept(
        name=name,
        kind=kinds.most_common(1)[0][0] if kinds else "other",
        definition=max((m.definition for m in members), key=len),
        synonyms=synonyms,
        evidence=_merge_evidence(*(m.evidence for m in members)),
    )


def _merge_same_names(concepts: list[Concept]) -> list[Concept]:
    """Merge concepts that share a name or synonym after normalization."""
    parent = list(range(len(concepts)))

    def root(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    owner: dict[str, int] = {}
    for index, concept in enumerate(concepts):
        for name in (concept.name, *concept.synonyms):
            key = match_key(name)
            if not key:
                continue
            if key in owner:
                parent[root(index)] = root(owner[key])
            else:
                owner[key] = index
    groups: dict[int, list[Concept]] = {}
    for index, concept in enumerate(concepts):
        groups.setdefault(root(index), []).append(concept)
    return [_combine(members) for members in groups.values()]


def _merge_synonyms(ctx: BuildContext, concepts: list[Concept]) -> list[Concept]:
    """Ask the model which differently named concepts are the same thing."""
    if len(concepts) < 3:
        return concepts
    listing = "\n".join(f"- {c.name}: {c.definition[:200]}" for c in concepts[:300])
    try:
        reply = ctx.ask(
            system=prompts.system(
                prompts.CONSOLIDATE,
                language=ctx.options.language,
                instructions=ctx.options.instructions,
            ),
            prompt=f"Glossary:\n{listing}",
            output=prompts.GlossaryGroups,
        )
    except ModelError as error:
        if error.status in (401, 403):
            raise
        ctx.warn("Glossary consolidation failed; near-duplicate concepts may remain.")
        return concepts
    by_key = {match_key(c.name): c for c in concepts}
    merged_keys: set[str] = set()
    result: list[Concept] = []
    for group in reply.groups:
        members = []
        for name in dict.fromkeys([group.canonical, *group.members]):
            key = match_key(name)
            if key in by_key and key not in merged_keys:
                members.append(by_key[key])
        if len(members) < 2:
            continue
        merged_keys.update(match_key(m.name) for m in members)
        canonical = group.canonical if match_key(group.canonical) in by_key else None
        result.append(_combine(members, canonical))
    result += [c for c in concepts if match_key(c.name) not in merged_keys]
    return result


def extract(ctx: BuildContext, documents: list[ParsedDocument]) -> Knowledge:
    """Read every document and return consolidated, grounded knowledge."""
    knowledge = Knowledge(documents=documents)
    if not documents:
        return knowledge
    uses_model = ctx.uses_model
    locators = {document.id: Locator(document) for document in documents}
    by_id = {document.id: document for document in documents}

    jobs: list[tuple[ParsedDocument, Chunk | None]] = []
    for document in documents:
        if document.needs_vision:
            if uses_model and ctx.chat is not None and ctx.chat.supports_documents:
                jobs.append((document, None))
            else:
                ctx.warn(
                    f"{document.name} has no text layer and was skipped. "
                    "Use a model that reads PDFs to include it."
                )
        elif uses_model:
            jobs += [
                (document, part) for part in chunk(document, max_chars=ctx.options.chunk_chars)
            ]
        else:
            knowledge.merge(_by_pattern(document, locators[document.id]))

    def read(
        job: tuple[ParsedDocument, Chunk | None],
    ) -> tuple[Knowledge | None, int, ModelError | None]:
        document, part = job
        scanned = part is None
        try:
            findings = ctx.ask(
                system=prompts.system(
                    prompts.EXTRACT_SCANNED if scanned else prompts.EXTRACT,
                    language=ctx.options.language,
                    instructions=ctx.options.instructions,
                ),
                prompt=f"Document: {document.name}" if part is None else _passage(document, part),
                output=prompts.DocumentFindings,
                attachments=(
                    [Attachment(document.name, document.media_type, document.data)]
                    if scanned
                    else ()
                ),
            )
        except ModelError as error:
            if error.status in (401, 403):
                raise
            return None, 0, error
        found, lost = _grounded(findings, None if scanned else locators[document.id], document)
        return found, lost, None

    if jobs:
        results = ctx.map(read, jobs, stage="compiling", step="documents")
        errors = [error for _, _, error in results if error is not None]
        dropped = sum(lost for _, lost, _ in results)
        if errors and len(errors) * 2 > len(jobs):
            # A provider that fails on most passages is down or misconfigured.
            raise errors[-1]
        if errors:
            ctx.warn(f"{len(errors)} document passages could not be read by the model.")
        if dropped:
            ctx.warn(f"{dropped} extracted items were discarded: their quote is not in the text.")
        for found, _, _ in results:
            if found is not None:
                knowledge.merge(found)

    knowledge.concepts = _merge_same_names(knowledge.concepts)
    if uses_model:
        knowledge.concepts = _merge_synonyms(ctx, knowledge.concepts)
    knowledge.metrics = _unique_metrics(knowledge.metrics)
    knowledge.rules = _unique_rules(knowledge.rules)
    knowledge.documents = [by_id[document.id] for document in documents]
    return knowledge


def _unique_metrics(metrics: list[DocumentedMetric]) -> list[DocumentedMetric]:
    merged: dict[str, DocumentedMetric] = {}
    for metric in metrics:
        key = match_key(metric.name)
        known = merged.get(key)
        if known is None:
            merged[key] = metric
            continue
        known.evidence = _merge_evidence(known.evidence, metric.evidence)
        known.definition = max(known.definition, metric.definition, key=len)
        known.formula = max(known.formula, metric.formula, key=len)
        known.unit = known.unit or metric.unit
    return list(merged.values())


def _unique_rules(rules: list[DocumentedRule]) -> list[DocumentedRule]:
    merged: dict[str, DocumentedRule] = {}
    for rule in rules:
        key = normalize(rule.statement)
        if key in merged:
            merged[key].evidence = _merge_evidence(merged[key].evidence, rule.evidence)
        else:
            merged[key] = rule
    return list(merged.values())
