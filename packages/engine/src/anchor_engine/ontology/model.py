"""The Anchor ontology document.

An ontology has two layers:

* the **catalog** is the physical layer discovered from a database: tables,
  columns, keys and bounded profiles. It is always deterministic.
* the **semantic layer** (terms, relationships, metrics and rules) says what the
  data means. It is written by a model or by deterministic heuristics and may be
  grounded in documents through :class:`Evidence`.

An organization can be made of parts that use the same word for different things: the
companies of a group, autonomous divisions, countries. Each is a :class:`Domain`, and what
only holds there says so. An organization with one vocabulary has no domains.

Every cross reference is an identifier that :mod:`anchor_engine.ontology.validation`
can check, so a published document is always internally consistent.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

FORMAT: Literal["anchor.ontology/v1"] = "anchor.ontology/v1"

Origin = Literal["schema", "model", "document"]
Role = Literal[
    "identifier",
    "foreign_key",
    "dimension",
    "measure",
    "timestamp",
    "flag",
    "text",
    "other",
]
TermKind = Literal["entity", "event", "bridge", "lookup", "concept"]
Cardinality = Literal["one_to_one", "many_to_one", "one_to_many", "many_to_many"]


class Node(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class Evidence(Node):
    """A verbatim passage that supports a definition."""

    source: str
    quote: str
    page: int | None = None
    section: str | None = None
    # False when the passage could not be checked against extracted text, which
    # happens only for scanned documents a model read as images.
    verified: bool = True


class ColumnProfile(Node):
    null_fraction: float | None = None
    distinct: int | None = None
    examples: list[str] = Field(default_factory=list)


class Column(Node):
    name: str
    type: str
    nullable: bool = True
    description: str = ""
    # Sensitive columns never contribute example values to prompts or exports.
    sensitive: bool = False
    profile: ColumnProfile | None = None


class Table(Node):
    id: str
    source: str
    schema_name: str = Field(alias="schema")
    name: str
    kind: Literal["table", "view"] = "table"
    description: str = ""
    rows: int | None = None
    primary_key: list[str] = Field(default_factory=list)
    columns: list[Column]

    def column(self, name: str) -> Column | None:
        return next((c for c in self.columns if c.name == name), None)


class ForeignKey(Node):
    id: str
    table: str
    columns: list[str]
    references: str
    referenced_columns: list[str]
    # Declared keys come from the database; inferred ones were confirmed on data.
    origin: Literal["declared", "inferred"] = "declared"
    confidence: float = 1.0


class Catalog(Node):
    tables: list[Table] = Field(default_factory=list)
    foreign_keys: list[ForeignKey] = Field(default_factory=list)

    def table(self, id: str) -> Table | None:
        return next((t for t in self.tables if t.id == id), None)


class SourceInfo(Node):
    id: str
    kind: Literal["database", "document"]
    name: str
    dialect: str | None = None
    media_type: str | None = None
    sha256: str | None = None
    pages: int | None = None


class Domain(Node):
    """A part of the organization that keeps a vocabulary of its own."""

    id: str
    name: str
    # Shorter names people use for it.
    aliases: list[str] = Field(default_factory=list)
    # Database schemas that hold its data, and documents that speak only for it.
    schemas: list[str] = Field(default_factory=list)
    documents: list[str] = Field(default_factory=list)


class Attribute(Node):
    id: str
    name: str
    description: str = ""
    table: str
    column: str
    role: Role = "other"
    unit: str | None = None


class Term(Node):
    id: str
    name: str
    kind: TermKind = "entity"
    description: str = ""
    synonyms: list[str] = Field(default_factory=list)
    tables: list[str] = Field(default_factory=list)
    attributes: list[Attribute] = Field(default_factory=list)
    # Where the meaning holds. ``None`` is the whole organization.
    domain: str | None = None
    evidence: list[Evidence] = Field(default_factory=list)
    origin: Origin = "schema"


class Relationship(Node):
    id: str
    name: str
    description: str = ""
    from_term: str
    to_term: str
    cardinality: Cardinality
    foreign_keys: list[str] = Field(default_factory=list)
    # The link table that realizes a many-to-many relationship.
    through: str | None = None
    evidence: list[Evidence] = Field(default_factory=list)
    origin: Origin = "schema"


class Metric(Node):
    id: str
    name: str
    # Acronyms and other names it goes by.
    synonyms: list[str] = Field(default_factory=list)
    description: str = ""
    term: str | None = None
    # How the business states the calculation, usually taken from a document.
    formula: str | None = None
    # A complete read-only query that returns the metric as a single value.
    sql: str | None = None
    tables: list[str] = Field(default_factory=list)
    unit: str | None = None
    domain: str | None = None
    # True only when the SQL compiled against the source during validation.
    verified: bool = False
    evidence: list[Evidence] = Field(default_factory=list)
    origin: Origin = "model"


class Rule(Node):
    id: str
    statement: str
    terms: list[str] = Field(default_factory=list)
    domain: str | None = None
    # Holds for every figure about its data, even when a question does not mention it:
    # test records that never count, for example.
    always: bool = False
    evidence: list[Evidence] = Field(default_factory=list)
    # The rule that replaces this one, when a newer document says so.
    superseded_by: str | None = None


class ModelRef(Node):
    provider: str
    model: str


class Generator(Node):
    engine: str
    mode: Literal["deterministic", "llm"]
    chat: ModelRef | None = None
    embedding: ModelRef | None = None


class Ontology(Node):
    format: Literal["anchor.ontology/v1"]
    name: str = ""
    generated_at: str
    generator: Generator
    sources: list[SourceInfo] = Field(default_factory=list)
    domains: list[Domain] = Field(default_factory=list)
    catalog: Catalog = Field(default_factory=Catalog)
    terms: list[Term] = Field(default_factory=list)
    relationships: list[Relationship] = Field(default_factory=list)
    metrics: list[Metric] = Field(default_factory=list)
    rules: list[Rule] = Field(default_factory=list)

    def term(self, id: str) -> Term | None:
        return next((t for t in self.terms if t.id == id), None)

    def metric(self, id: str) -> Metric | None:
        return next((m for m in self.metrics if m.id == id), None)

    def domain(self, id: str | None) -> Domain | None:
        return next((d for d in self.domains if d.id == id), None)

    def domain_of(self, table: str) -> str | None:
        """The domain whose schema holds a table."""
        schema = table.rpartition(".")[0]
        return next((d.id for d in self.domains if schema in d.schemas), None)

    def database(self) -> SourceInfo | None:
        return next((s for s in self.sources if s.kind == "database"), None)
