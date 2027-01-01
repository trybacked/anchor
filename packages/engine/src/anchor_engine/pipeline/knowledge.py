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
from ..ontology.model import Domain, Evidence
from ..ontology.naming import match_key
from . import prompts, reconcile
from .context import BuildContext

_MAX_EVIDENCE = 4
_GLOSSARY_BATCH = 250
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
    domain: str | None = None
    linked: bool = False


@dataclass
class Relation:
    subject: str
    predicate: str
    object: str
    description: str
    evidence: list[Evidence]
    domain: str | None = None


@dataclass
class DocumentedMetric:
    name: str
    definition: str
    formula: str
    unit: str
    evidence: list[Evidence]
    synonyms: list[str] = field(default_factory=list)
    domain: str | None = None
    implemented: bool = False


@dataclass
class DocumentedRule:
    statement: str
    concepts: list[str]
    evidence: list[Evidence]
    always: bool = False
    domain: str | None = None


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

    def place(self, domain: str | None) -> Knowledge:
        """The same knowledge, holding in one part of the organization."""
        for concept in self.concepts:
            concept.domain = domain
        for relation in self.relations:
            relation.domain = domain
        for metric in self.metrics:
            metric.domain = domain
        for rule in self.rules:
            rule.domain = domain
        return self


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
                    synonyms=[s.strip() for s in metric.synonyms if s.strip()],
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
                    always=rule.applies == "always",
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
        domain=members[0].domain,
    )


def _same_names(concepts: list[Concept]) -> list[list[Concept]]:
    """Group concepts of one domain that share a name or synonym after normalization."""
    parent = list(range(len(concepts)))

    def root(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    owner: dict[tuple[str | None, str], int] = {}
    for index, concept in enumerate(concepts):
        for name in (concept.name, *concept.synonyms):
            if not match_key(name):
                continue
            key = concept.domain, match_key(name)
            if key in owner:
                parent[root(index)] = root(owner[key])
            else:
                owner[key] = index
    groups: dict[int, list[Concept]] = {}
    for index, concept in enumerate(concepts):
        groups.setdefault(root(index), []).append(concept)
    return list(groups.values())


def _merge_same_names(
    ctx: BuildContext,
    concepts: list[Concept],
    names: dict[str, str],
    measures: set[tuple[str | None, str]],
) -> list[Concept]:
    """One concept per meaning. Names defined differently by several documents are settled.

    Names in ``measures`` are settled as metrics and need no second opinion here.
    """
    groups = _same_names(concepts)
    disputed = [
        ctx.uses_model
        and reconcile.disagree(group)
        and not all(c.kind == "metric" and (c.domain, match_key(c.name)) in measures for c in group)
        for group in groups
    ]
    conflicts = [(g[0].name, g) for g, open in zip(groups, disputed, strict=True) if open]
    settled = iter(reconcile.settle(ctx, names, conflicts))
    result: list[Concept] = []
    for group, open in zip(groups, disputed, strict=True):
        meanings = next(settled) if open else []
        if not meanings:
            result.append(_combine(group))
            continue
        for meaning in meanings:
            concept = _combine([group[index] for index in meaning.members], meaning.name)
            concept.definition = meaning.definition
            result.append(concept)
    return result


def _merge_synonyms(ctx: BuildContext, concepts: list[Concept]) -> list[Concept]:
    """Ask the model which differently named concepts of a domain are the same thing."""
    by_domain: dict[str | None, list[Concept]] = {}
    for concept in concepts:
        by_domain.setdefault(concept.domain, []).append(concept)
    batches = [
        members[i : i + _GLOSSARY_BATCH]
        for members in by_domain.values()
        if len(members) > 2
        for i in range(0, len(members), _GLOSSARY_BATCH)
    ]

    def ask(batch: list[Concept]) -> list[prompts.SynonymGroup]:
        listing = "\n".join(f"- {c.name}: {c.definition[:200]}" for c in batch)
        try:
            return ctx.ask(
                system=prompts.system(
                    prompts.CONSOLIDATE,
                    language=ctx.options.language,
                    instructions=ctx.options.instructions,
                ),
                prompt=f"Glossary:\n{listing}",
                output=prompts.GlossaryGroups,
            ).groups
        except ModelError as error:
            if error.status in (401, 403):
                raise
            ctx.warn("Glossary consolidation failed; near-duplicate concepts may remain.")
            return []

    merged: set[int] = set()
    result: list[Concept] = []
    replies = ctx.map(ask, batches, stage="compiling", step="glossary")
    for batch, groups in zip(batches, replies, strict=True):
        by_key = {match_key(c.name): c for c in batch}
        for group in groups:
            members = []
            for name in dict.fromkeys([group.canonical, *group.members]):
                member = by_key.get(match_key(name))
                if member is not None and id(member) not in merged:
                    members.append(member)
            if len(members) < 2:
                continue
            merged.update(map(id, members))
            canonical = group.canonical if match_key(group.canonical) in by_key else None
            result.append(_combine(members, canonical))
    return result + [c for c in concepts if id(c) not in merged]


def extract(
    ctx: BuildContext, documents: list[ParsedDocument], domains: Sequence[Domain] = ()
) -> Knowledge:
    """Read every document and return consolidated, grounded knowledge."""
    knowledge = Knowledge(documents=documents)
    if not documents:
        return knowledge
    domain_of = {document: domain.id for domain in domains for document in domain.documents}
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
        return found.place(domain_of.get(document.id)), lost, None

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

    names = {document.id: document.name for document in documents}
    measures = {(metric.domain, match_key(metric.name)) for metric in knowledge.metrics}
    knowledge.concepts = _merge_same_names(ctx, knowledge.concepts, names, measures)
    if uses_model:
        knowledge.concepts = _merge_synonyms(ctx, knowledge.concepts)
    knowledge.metrics = _unique_metrics(ctx, knowledge.metrics, names)
    knowledge.rules = _unique_rules(knowledge.rules)
    knowledge.documents = [by_id[document.id] for document in documents]
    return knowledge


def _merge_metrics(members: list[DocumentedMetric]) -> DocumentedMetric:
    return DocumentedMetric(
        name=members[0].name,
        definition=max((m.definition for m in members), key=len),
        formula=max((m.formula for m in members), key=len),
        unit=next((m.unit for m in members if m.unit), ""),
        evidence=_merge_evidence(*(m.evidence for m in members)),
        synonyms=list(dict.fromkeys(s for m in members for s in m.synonyms)),
        domain=members[0].domain,
    )


def _unique_metrics(
    ctx: BuildContext, metrics: list[DocumentedMetric], names: dict[str, str]
) -> list[DocumentedMetric]:
    """One metric per meaning in each domain, holding the calculation in force."""
    by_name: dict[tuple[str | None, str], list[DocumentedMetric]] = {}
    for metric in metrics:
        by_name.setdefault((metric.domain, match_key(metric.name)), []).append(metric)
    groups = list(by_name.values())
    disputed = [ctx.uses_model and reconcile.disagree(group) for group in groups]
    conflicts = [(g[0].name, g) for g, open in zip(groups, disputed, strict=True) if open]
    settled = iter(reconcile.settle(ctx, names, conflicts))
    result: list[DocumentedMetric] = []
    for group, open in zip(groups, disputed, strict=True):
        meanings = next(settled) if open else []
        if not meanings:
            result.append(_merge_metrics(group))
            continue
        for meaning in meanings:
            metric = _merge_metrics([group[index] for index in meaning.members])
            if match_key(meaning.name) != match_key(metric.name):
                metric.synonyms.insert(0, metric.name)
            metric.name = meaning.name
            metric.definition = meaning.definition
            metric.formula = meaning.formula or metric.formula
            result.append(metric)
    return result


def _unique_rules(rules: list[DocumentedRule]) -> list[DocumentedRule]:
    merged: dict[tuple[str | None, str], DocumentedRule] = {}
    for rule in rules:
        key = rule.domain, normalize(rule.statement)
        if key in merged:
            merged[key].evidence = _merge_evidence(merged[key].evidence, rule.evidence)
            merged[key].always = merged[key].always or rule.always
        else:
            merged[key] = rule
    return list(merged.values())
