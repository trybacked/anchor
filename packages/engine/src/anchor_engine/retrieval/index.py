"""Search over an ontology: BM25 always, fused with vectors when they exist.

Lexical search needs no model and no external service, so a published ontology is
searchable the moment it exists. When the build stored embeddings and the same
embedding model is available at query time, both rankings are combined with
reciprocal rank fusion, which needs no score calibration between the two.

Terms, metrics, rules and document passages share one index and one vocabulary.
Only entries that contain a word of the query are visited, so the cost of a search
follows the number of matches and not the size of the ontology.

When parts of the organization keep vocabularies of their own, a query that names one
is answered from that part and from what holds everywhere. The rest is not worse
ranked: it is not looked at.
"""

from __future__ import annotations

import math
import re
from bisect import bisect_left
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Iterator, Sequence
from dataclasses import dataclass
from functools import cached_property
from typing import Literal, get_args

from ..errors import ModelError
from ..llm.base import Embedder
from ..ontology.model import Evidence, Ontology, Term
from ..ontology.naming import match_key, words
from .embeddings import Embeddings
from .passages import Passage
from .structure import Structure, coded

Kind = Literal["term", "metric", "rule", "passage"]
KINDS: tuple[Kind, ...] = get_args(Kind)
# How close every stored vector is to a query, in the order of the vectors.
Similarity = list[float]

_K1, _B = 1.5, 0.75
_RRF = 60
_QUALIFIER = re.compile(r"\s*\([^)]*\)\s*$")
_STOPWORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "how",
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "that",
        "the",
        "to",
        "what",
        "which",
        "who",
        "with",
        "il",
        "lo",
        "la",
        "i",
        "gli",
        "le",
        "un",
        "una",
        "di",
        "del",
        "della",
        "dei",
        "delle",
        "e",
        "o",
        "che",
        "per",
        "con",
        "su",
        "da",
        "in",
        "come",
        "quale",
        "quali",
        "many",
        "much",
        "does",
        "do",
    ]
)

# Words of ordinary questions. Not finding them in an ontology means nothing.
_ORDINARY = _STOPWORDS | frozenset(
    """
    after all also any been before between both can could current currently did down during
    each every find from get give got had has have her his how if into its just last latest
    let list made make may me might more most much must my need new next no not now number
    only our out over own please return right shall she should show since so some still
    such than their them then there these they this those through today total under until up
    us use used using want was we were when where whether while whom whose why will within
    without would year years yesterday you your month months week weeks day days
    abbiamo agli ai al alla alle allo anche anno anni avuto ci chi cosa cui dal dalla dalle
    dallo degli dello dove era erano essere fa fino fra già giorni giorno ha hanno
    indica loro ma mese mesi mi mostra ne negli nei nel nella nelle nello noi non nostra
    nostre nostri nostro numero oggi ogni oltre oppure poi prima quando quanta quante quanti
    quanto quella quelle quelli quello questa queste questi questo se sei senza si sia siamo
    sono sta stata stati stato sugli sui sul sulla sulle suo tra tutte tutti ultimi
    ultimo uno viene voi settimana settimane totale
    """.split()  # noqa: SIM905 - a word list, not two hundred quoted strings
)
_FAINT = 0.2
_ORIGIN = 1.3
# Longer words also match on their beginning: approve, approved, approval, approver.
_STEM = 6
# How far above the average an entry's similarity must be to count without shared words.
_STANDS_OUT = 1.75
# A value found in more tables than this ("active") says nothing about which one is meant.
_SHARED_VALUE = 3


def tokenize(text: str) -> list[str]:
    return [key for word in words(text) if word not in _STOPWORDS and (key := match_key(word))]


def speaks_of(text: str, names: Iterable[str]) -> bool:
    """Whether a text contains one of the names, word for word."""
    tokens = tuple(tokenize(text))
    wanted = [sequence for name in names if (sequence := tuple(tokenize(name)))]
    return any(
        tokens[start : start + len(sequence)] == sequence
        for sequence in wanted
        for start in range(len(tokens) - len(sequence) + 1)
    )


def _forms(tokens: Iterable[str]) -> Iterator[tuple[str, float]]:
    """Each token, and the stem of a long one at half the weight."""
    for token in tokens:
        yield token, 1.0
        if len(token) > _STEM:
            yield token[:_STEM] + "*", 0.5
        elif len(token) == _STEM:
            yield token + "*", 0.5


# Domain, or none for what holds everywhere -> entries with the weight of a token in each.
_Places = defaultdict[str | None, list[tuple[int, float]]]


@dataclass(frozen=True)
class Hit:
    kind: Kind
    id: str
    # Relative to the best hit of the same query: the top hit scores 1.0.
    score: float

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.id}"


class SearchIndex:
    """An immutable index over one ontology. Build once per published digest."""

    def __init__(
        self,
        ontology: Ontology,
        embeddings: Embeddings | None = None,
        passages: Sequence[Passage] = (),
    ):
        self.ontology = ontology
        self.embeddings = embeddings
        self.passages = {passage.id: passage for passage in passages}
        self._keys: list[str] = []
        self._kinds: list[Kind] = []
        self._domains: list[str | None] = []
        self._lengths: list[float] = []
        # Token -> domain -> the entries that contain it, with its weighted frequency in
        # each. A query that names its domain never visits the entries of the others, so
        # its cost does not follow the size of the organization.
        self._postings: defaultdict[str, _Places] = defaultdict(lambda: defaultdict(list))
        # Domain and kind -> entries.
        self._members: defaultdict[tuple[str | None, Kind], list[int]] = defaultdict(list)
        # Words of the schemas and documents that entries come from.
        self._origins: defaultdict[str, set[int]] = defaultdict(set)
        # Names and synonyms as token sequences -> the entries they name.
        self._names: defaultdict[tuple[str, ...], list[str]] = defaultdict(list)
        files = {source.id: source.name.rsplit(".", 1)[0] for source in ontology.sources}

        def origin(tables: Iterable[str], evidence: Iterable[Evidence] = ()) -> set[str]:
            """Words of the schemas and documents an entry comes from: a hint about which
            part of the organization it belongs to."""
            schemas = (table.rpartition(".")[0] for table in tables)
            return set(tokenize(" ".join([*schemas, *(files.get(e.source, "") for e in evidence)])))

        for term in ontology.terms:
            fields = [
                (term.name, 4),
                (" ".join(term.synonyms), 3),
                (" ".join(table.rsplit(".", 1)[-1] for table in term.tables), 2),
                (" ".join(f"{a.name} {a.column} {a.description}" for a in term.attributes), 1),
                (term.description, 1),
            ]
            names = [term.name, *term.synonyms]
            place = origin(term.tables, term.evidence)
            self._add("term", term.id, term.domain, fields, place, names)
        for metric in ontology.metrics:
            fields = [
                (metric.name, 4),
                (" ".join(metric.synonyms), 3),
                (metric.description, 1),
                (metric.formula or "", 1),
            ]
            names = [metric.name, *metric.synonyms]
            place = origin(metric.tables, metric.evidence)
            self._add("metric", metric.id, metric.domain, fields, place, names)
        titles = {term.id: term.name for term in ontology.terms}
        for rule in ontology.rules:
            about = " ".join(titles.get(term_id, "") for term_id in rule.terms)
            # People ask in the words of the document as often as in those of the rule.
            said = " ".join(item.quote for item in rule.evidence)
            fields = [(rule.statement, 2), (about, 1), (said, 1)]
            self._add("rule", rule.id, rule.domain, fields, origin((), rule.evidence))
        speaker = {source: d.id for d in ontology.domains for source in d.documents}
        for passage in passages:
            fields = [(passage.text, 1), (passage.section or "", 1)]
            place = set(tokenize(files.get(passage.source, "")))
            self._add("passage", passage.id, speaker.get(passage.source), fields, place)

        totals: defaultdict[Kind, float] = defaultdict(float)
        for kind, length in zip(self._kinds, self._lengths, strict=True):
            totals[kind] += length
        self._entries = {key: entry for entry, key in enumerate(self._keys)}
        # Entry -> the position of its vector.
        self._vectors: dict[int, int] = {}
        for position, key in enumerate(embeddings.keys if embeddings else ()):
            if (entry := self._entries.get(key)) is not None:
                self._vectors[entry] = position
        counts = Counter(self._kinds)
        # Rules are one sentence and terms can list fifty columns: compare like with like.
        self._average = {kind: totals[kind] / counts[kind] or 1.0 for kind in counts}
        count = len(self._keys)
        self._idf = {
            token: math.log(1 + (count - found + 0.5) / (found + 0.5))
            for token, places in self._postings.items()
            for found in [sum(map(len, places.values()))]
        }
        self._longest_name = max(map(len, self._names), default=0)
        self._domain_names = self._name_domains()
        # Coded values as token sequences -> the tables that hold them.
        self._values: defaultdict[tuple[str, ...], list[str]] = defaultdict(list)
        for table in ontology.catalog.tables:
            for column in table.columns:
                for value in coded(column, table.rows):
                    sequence = tuple(tokenize(value))
                    if len("".join(sequence)) > 2 and table.id not in self._values[sequence]:
                        self._values[sequence].append(table.id)
        data = set(self._origins) | {
            token
            for table in ontology.catalog.tables
            for column in table.columns
            for text in (
                table.name,
                column.name,
                *(column.profile.examples if column.profile else ()),
            )
            for token in tokenize(text)
        }
        self._vocabulary = sorted(data | {t for t in self._postings if not t.endswith("*")})

    @cached_property
    def structure(self) -> Structure:
        return Structure(self.ontology)

    @cached_property
    def _rules_about(self) -> dict[str, list[str]]:
        """Rules by the terms and measures they speak of, whoever linked them or not."""
        found: defaultdict[str, list[str]] = defaultdict(list)
        for rule in self.ontology.rules:
            for key in self.named(rule.statement, (rule.domain,) if rule.domain else None):
                found[key].append(rule.id)
        return dict(found)

    def rules_about(self, key: str) -> list[str]:
        """Ids of the rules that mention an entry by name."""
        return self._rules_about.get(key, [])

    @cached_property
    def _measures_about(self) -> dict[str, list[str]]:
        """Measures by the concepts in their names: "Make-good credits" is about make-goods."""
        found: defaultdict[str, list[str]] = defaultdict(list)
        for metric in self.ontology.metrics:
            about: dict[str, None] = {}
            for name in (metric.name, *metric.synonyms):
                tokens = tokenize(name)
                for start in range(len(tokens)):
                    for end in range(start + 1, len(tokens) + 1):
                        about.update(dict.fromkeys(self._names.get(tuple(tokens[start:end]), ())))
            for key in about:
                same = self._domains[self._entries[key]] in (None, metric.domain)
                if key.startswith("term:") and same:
                    found[key].append(metric.id)
        return dict(found)

    def measures_about(self, key: str) -> list[str]:
        """Ids of the measures whose name contains the name of a term."""
        return self._measures_about.get(key, [])

    def _add(
        self,
        kind: Kind,
        id: str,
        domain: str | None,
        fields: list[tuple[str, int]],
        origin: set[str],
        names: Sequence[str] = (),
    ) -> None:
        key = f"{kind}:{id}"
        tokens: defaultdict[str, float] = defaultdict(float)
        for text, weight in fields:
            for token, share in _forms(tokenize(text)):
                tokens[token] += weight * share
        for name in names:
            # "MRR (payments)" is also what people mean by "MRR".
            for form in (name, _QUALIFIER.sub("", name)):
                sequence = tuple(tokenize(form))
                if sequence and key not in self._names[sequence]:
                    self._names[sequence].append(key)
        entry = len(self._keys)
        for token in origin:
            self._origins[token].add(entry)
        self._keys.append(key)
        self._kinds.append(kind)
        self._domains.append(domain)
        self._members[domain, kind].append(entry)
        self._lengths.append(sum(tokens.values()))
        for token, frequency in tokens.items():
            self._postings[token][domain].append((entry, frequency))

    def _name_domains(self) -> dict[tuple[str, ...], str]:
        """What people call each domain: its name, its aliases and any word of them that
        nobody else uses ("Kestrand" for "Kestrand Freight & Parcel")."""
        found: dict[tuple[str, ...], str] = {}
        owners: defaultdict[str, set[str]] = defaultdict(set)
        for domain in self.ontology.domains:
            for name in (domain.name, *domain.aliases):
                if sequence := tuple(tokenize(name)):
                    found.setdefault(sequence, domain.id)
                    for token in sequence:
                        owners[token].add(domain.id)
        for token, domains in owners.items():
            users = set(self._postings[token]) if token in self._postings else set()
            if len(domains) == 1 and users <= {None, *domains} and token not in _ORDINARY:
                found.setdefault((token,), next(iter(domains)))
        return found

    def _address(self, query: str) -> tuple[list[str], set[int]]:
        """The domains a query names, and the positions of the words that name them."""
        tokens = [
            (position, key)
            for position, word in enumerate(words(query))
            if word not in _STOPWORDS and (key := match_key(word))
        ]
        found: dict[str, None] = {}
        taken: set[int] = set()
        longest = max(map(len, self._domain_names), default=0)
        start = 0
        while start < len(tokens):
            for size in range(min(longest, len(tokens) - start), 0, -1):
                span = tokens[start : start + size]
                domain = self._domain_names.get(tuple(key for _, key in span))
                if domain is not None:
                    found[domain] = None
                    taken.update(position for position, _ in span)
                    start += size - 1
                    break
            start += 1
        return list(found), taken

    def domains(self, query: str) -> list[str]:
        """The domains a query names, in the order it names them."""
        return self._address(query)[0]

    def asked(self, query: str) -> str:
        """The query without the names of the domains it is addressed to. "Freight" in the
        name of a company says where to look, not what for."""
        _, taken = self._address(query)
        rest = " ".join(word for at, word in enumerate(words(query)) if at not in taken)
        return rest if taken and tokenize(rest) else query

    def tables_holding(self, query: str, domains: Collection[str] | None = None) -> list[str]:
        """Tables with a coded value that the query mentions: "stocks" is a ticker type."""
        tokens = tokenize(query)
        places = None if domains is None else {None, *domains}
        found: dict[str, None] = {}
        for size in (3, 2, 1):
            for start in range(len(tokens) - size + 1):
                sequence = tuple(tokens[start : start + size])
                tables = self._values.get(sequence, [])
                if places is not None:
                    tables = [t for t in tables if self.structure.domain_of(t) in places]
                if len(tables) <= _SHARED_VALUE and not _ORDINARY.issuperset(sequence):
                    found.update(dict.fromkeys(tables))
        return list(found)

    def named(self, query: str, domains: Collection[str] | None = None) -> list[str]:
        """Entries whose name or synonym appears in the query, longest name first."""
        tokens = tokenize(query)
        found: list[str] = []
        taken: set[int] = set()
        for size in range(min(self._longest_name, len(tokens)), 0, -1):
            for start in range(len(tokens) - size + 1):
                span = range(start, start + size)
                # "Net sales" names the measure, and not also something called "Sale".
                if taken.issuperset(span):
                    continue
                keys = self._names.get(tuple(tokens[start : start + size]), ())
                if keys := [key for key in keys if self._allowed(self._entries[key], domains)]:
                    found += [key for key in keys if key not in found]
                    taken.update(span)
        return found

    def unknown(self, query: str) -> list[str]:
        """Words of the query that appear nowhere: not in the ontology, documents or data."""
        missing = []
        for word in dict.fromkeys(words(query)):
            key = match_key(word)
            if word in _ORDINARY or key in _ORDINARY or len(key) < 2 or key.isdigit():
                continue
            # "owns" is known when a document says "owner".
            start = key[: max(3, round(len(key) * 0.75))]
            place = bisect_left(self._vocabulary, start)
            if place == len(self._vocabulary) or not self._vocabulary[place].startswith(start):
                missing.append(word)
        return missing

    def _lexical(
        self, query: str, kinds: Collection[Kind], domains: Collection[str] | None = None
    ) -> dict[str, float]:
        scores: defaultdict[int, float] = defaultdict(float)
        for token, share in _forms(tokenize(query)):
            if token in _ORDINARY:
                share *= _FAINT
            for entry, frequency in self._found(token, domains):
                kind = self._kinds[entry]
                if kind in kinds:
                    length = self._lengths[entry] / self._average[kind]
                    norm = frequency + _K1 * (1 - _B + _B * length)
                    scores[entry] += share * self._idf[token] * frequency * (_K1 + 1) / norm
        # Where an entry comes from can favor it, but is never a reason to show it.
        for token in tokenize(query):
            for entry in self._origins.get(token, ()):
                if entry in scores:
                    scores[entry] *= _ORIGIN
        return {self._keys[entry]: score for entry, score in scores.items()}

    def _found(self, token: str, domains: Collection[str] | None) -> Iterator[tuple[int, float]]:
        """The entries that contain a token, in the given domains and in what all share."""
        places = self._postings.get(token)
        if places is None:
            return
        for domain in list(places) if domains is None else (None, *domains):
            yield from places.get(domain, ())

    def _allowed(self, entry: int, domains: Collection[str] | None) -> bool:
        domain = self._domains[entry]
        return domains is None or domain is None or domain in domains

    def relevant(
        self,
        query: str,
        kind: Kind,
        *,
        limit: int,
        floor: float,
        similarity: Similarity | None = None,
        domains: Collection[str] | None = None,
    ) -> list[str]:
        """Ids worth showing, best first. Unlike :meth:`search`, it returns nothing when
        nothing fits: an entry must share enough words with the query, or be far more
        similar to it than the others of its kind."""
        lexical = _top(self._lexical(query, (kind,), domains), limit * 2)
        kept = [key for key, score in lexical if score >= floor * lexical[0][1]]
        semantic = self._semantic(similarity, (kind,), domains)
        similar: list[str] = []
        if len(semantic) > 2:
            mean = sum(semantic.values()) / len(semantic)
            spread = math.sqrt(sum((s - mean) ** 2 for s in semantic.values()) / len(semantic))
            similar = [key for key, s in _top(semantic, limit) if s >= mean + _STANDS_OUT * spread]
        else:
            similar = [key for key, _ in _top(semantic, limit)] if not kept else []
        fused: dict[str, float] = {}
        for ranking in (kept, similar):
            for rank, key in enumerate(ranking, start=1):
                fused[key] = fused.get(key, 0.0) + 1.0 / (_RRF + rank)
        return [key.partition(":")[2] for key, _ in _top(fused, limit)]

    def similarity(self, query: str, embedder: Embedder | None) -> Similarity | None:
        """How close every entry is to the query, or ``None`` when vectors cannot help."""
        stored = self.embeddings
        if stored is None or embedder is None or embedder.model != stored.model:
            return None
        try:
            return stored.scores(embedder.embed([query])[0]) or None
        except (ModelError, IndexError):
            # Search must keep working when the embedding provider is down.
            return None

    def _semantic(
        self,
        similarity: Similarity | None,
        kinds: Collection[Kind],
        domains: Collection[str] | None = None,
    ) -> dict[str, float]:
        if similarity is None:
            return {}
        places = {domain for domain, _ in self._members} if domains is None else (None, *domains)
        vectors = self._vectors
        return {
            self._keys[entry]: score
            for place in places
            for kind in kinds
            for entry in self._members.get((place, kind), ())
            if (at := vectors.get(entry)) is not None and (score := similarity[at]) > 0
        }

    def search(
        self,
        query: str,
        *,
        limit: int = 10,
        embedder: Embedder | None = None,
        kinds: Collection[Kind] = ("term", "metric"),
    ) -> list[Hit]:
        """Ranked entries of the given kinds."""
        if limit < 1 or not query.strip():
            return []
        # Naming a part of the organization asks for that part.
        domains = self.domains(query) or None
        query = self.asked(query)
        lexical = self._lexical(query, kinds, domains)
        semantic = self._semantic(self.similarity(query, embedder), kinds, domains)
        if semantic:
            fused: dict[str, float] = {}
            # Vectors always rank everything; only their best matches carry meaning.
            cutoff = max(limit * 3, 10)
            for ranking in (lexical, dict(_top(semantic, cutoff))):
                for rank, (key, _) in enumerate(_top(ranking, len(ranking)), start=1):
                    fused[key] = fused.get(key, 0.0) + 1.0 / (_RRF + rank)
            scores = fused
        else:
            scores = lexical
        ranked = _top(scores, limit)
        best = ranked[0][1] if ranked else 1.0
        hits = []
        for key, score in ranked:
            name, _, entry = key.partition(":")
            kind = next(kind for kind in KINDS if kind == name)
            hits.append(Hit(kind=kind, id=entry, score=score / best))
        return hits

    def terms(
        self, query: str, *, limit: int = 10, embedder: Embedder | None = None
    ) -> list[tuple[Term, float]]:
        """Ranked terms. A metric hit counts for the term that owns the metric."""
        result: dict[str, tuple[Term, float]] = {}
        for hit in self.search(query, limit=limit * 2, embedder=embedder):
            term_id: str | None = hit.id
            if hit.kind == "metric":
                metric = self.ontology.metric(hit.id)
                term_id = metric.term if metric else None
            term = self.ontology.term(term_id) if term_id else None
            if term is not None and term.id not in result:
                result[term.id] = (term, hit.score)
            if len(result) == limit:
                break
        return list(result.values())


def _top(scores: dict[str, float], limit: int) -> list[tuple[str, float]]:
    # Ties break on the key so results are stable across runs.
    return sorted(scores.items(), key=lambda item: (-item[1], item[0]))[:limit]
