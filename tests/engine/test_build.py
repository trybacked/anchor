"""The build pipeline end to end, with a scripted model and real databases."""

import datetime
import sqlite3
import threading
from types import SimpleNamespace

import pytest

from anchor_engine import BuildOptions, Document, SqliteSource, build, connect, from_yaml
from anchor_engine.documents import parse
from anchor_engine.errors import (
    CancelledError,
    DocumentError,
    ModelAuthenticationError,
    ModelError,
    ModelsNotConfigured,
    SourceError,
)
from anchor_engine.ontology import check
from anchor_engine.ontology.model import Catalog, Column, Table
from anchor_engine.pipeline import NothingToBuild
from anchor_engine.pipeline.knowledge import Locator, normalize
from anchor_engine.pipeline.schema import infer_foreign_keys
from anchor_engine.testing import HashingEmbedder, ScriptedChat
from support.store import NET_REVENUE, POLICY, make_pdf, net_revenue_sql, store_responder

POLICY_DOCUMENT = Document(name="Revenue policy.md", data=POLICY.encode())


def CLOCK() -> datetime.datetime:
    return datetime.datetime(2026, 1, 2, 3, 4, 5, tzinfo=datetime.UTC)


def test_deterministic_build_needs_no_model_and_is_reproducible(store: SqliteSource):
    options = BuildOptions(mode="deterministic")
    result = build(database=store, documents=[POLICY_DOCUMENT], options=options, clock=CLOCK)
    again = build(database=store, documents=[POLICY_DOCUMENT], options=options, clock=CLOCK)
    assert result.document == again.document and result.digest == again.digest
    assert (result.mode, result.usage.requests, result.embeddings) == ("deterministic", 0, None)

    ontology = result.ontology
    check(ontology)
    assert ontology.generator.mode == "deterministic" and ontology.generator.chat is None
    assert ontology.generated_at == "2026-01-02T03:04:05Z" and ontology.name == "store"
    assert [(s.kind, s.name) for s in ontology.sources] == [
        ("database", "store"),
        ("document", "Revenue policy.md"),
    ]
    assert [t.id for t in ontology.terms if t.tables] == [
        "customer",
        "order_item",
        "order",
        "payment",
        "product",
        "refund",
    ]
    order = ontology.term("order")
    assert (order.name, order.origin, order.tables) == ("Order", "schema", ["main.orders"])
    assert {a.column: a.role for a in order.attributes} == {
        "order_id": "identifier",
        "customer_id": "foreign_key",
        "ordered_on": "timestamp",
        "status": "dimension",
    }
    assert ontology.term("payment").attributes[2].role == "measure"
    # A glossary line named like a table defines that table's term, with its citation.
    customer = ontology.term("customer")
    assert customer.evidence[0].quote.startswith("Customer: A person or company")
    assert customer.evidence[0].section == "Glossary"
    assert (customer.origin, customer.description) == (
        "document",
        "A person or company that has placed at least one order with the store.",
    )
    assert ontology.term("product").description == "A record in main.products."
    # A definition that states a calculation is a metric: documented, not yet computable.
    assert ontology.term("net_revenue") is None
    (net,) = ontology.metrics
    assert (net.id, net.sql, net.verified, net.origin) == ("net_revenue", None, False, "document")
    assert net.formula == "the amount paid on completed orders minus the amount refunded."
    assert net.evidence[0].quote.startswith("Net revenue is defined as")
    assert {(r.id, r.cardinality, r.through) for r in ontology.relationships} == {
        ("order__customer", "many_to_one", None),
        ("order_item__order", "many_to_one", None),
        ("order_item__product", "many_to_one", None),
        ("payment__order", "many_to_one", None),
        ("refund__payment", "many_to_one", None),
        ("order__product__via_order_items", "many_to_many", "main.order_items"),
    }
    assert "exactly one customer" in next(
        r.description for r in ontology.relationships if r.id == "order__customer"
    )
    # Rules need judgment about what a sentence obliges; without a model there are none.
    assert ontology.rules == []


def test_model_build_grounds_documents_and_verifies_metrics(store: SqliteSource):
    lines = POLICY.splitlines()
    pdf = Document(name="Revenue policy.pdf", data=make_pdf([lines[:8], lines[8:]]))
    chat = ScriptedChat(store_responder("main"))
    stages: list[tuple[str, str]] = []
    result = build(
        database=store,
        documents=[pdf],
        chat=chat,
        embedder=HashingEmbedder(),
        options=BuildOptions(instructions="Amounts are in EUR.", language="English"),
        progress=lambda stage, step, done, total: stages.append((stage, step)),
    )
    ontology = result.ontology
    check(ontology)
    assert from_yaml(result.document) == ontology
    assert result.mode == "llm" and result.usage.requests == 11
    assert (ontology.generator.chat.provider, ontology.generator.chat.model) == (
        "scripted",
        "scripted-1",
    )
    assert ontology.generator.embedding.model == "hashing-1"
    assert list(dict.fromkeys(stage for stage, _ in stages)) == [
        "ingesting",
        "compiling",
        "validating",
    ]
    assert {
        "catalog",
        "documents",
        "terms",
        "relationships",
        "metrics",
        "embeddings",
        "ontology",
    } <= {step for _, step in stages}

    # Table terms keep schema-derived ids while the model supplies the language.
    line = ontology.term("order_item")
    assert (line.name, line.kind, line.origin) == ("Order line", "bridge", "model")
    assert ontology.term("order").synonyms == ["Purchase"]
    payment = ontology.term("payment")
    amount = next(a for a in payment.attributes if a.column == "amount")
    assert (amount.role, amount.unit, amount.name) == ("measure", "EUR", "Amount")
    assert next(a for a in payment.attributes if a.column == "order_id").role == "foreign_key"

    # The documented concept is folded into the table term, with its citation and page.
    customer = ontology.term("customer")
    assert customer.synonyms == ["Client"] and customer.tables == ["main.customers"]
    (proof,) = customer.evidence
    assert (proof.source, proof.page, proof.verified) == ("doc.revenue_policy", 1, True)
    churned = ontology.term("churned_customer")
    assert (churned.kind, churned.origin, churned.evidence[0].page) == ("concept", "document", 2)
    # The model invented "Loyalty tier" with a quote that is not in the document.
    assert ontology.term("loyalty_tier") is None
    assert any("quote is not in the text" in w for w in result.warnings)

    placed = next(r for r in ontology.relationships if r.id == "order__customer")
    assert placed.name == "relates to" and placed.origin == "model"
    assert placed.evidence[0].quote == "Each order is placed by exactly one customer."

    revenue = ontology.metric("net_revenue")
    assert revenue.verified and revenue.origin == "document" and revenue.term == "payment"
    assert revenue.sql == net_revenue_sql("main") and revenue.unit == "EUR"
    assert revenue.tables == ["main.orders", "main.payments", "main.refunds"]
    assert revenue.formula == "amount paid on completed orders minus amount refunded"
    assert revenue.evidence[0].quote.startswith("Net revenue is defined as")
    assert store.query(revenue.sql).rows == [[NET_REVENUE]]
    assert ontology.metric("order_count").origin == "model"
    # A destructive "metric" is rejected by the gate, repaired once, rejected again, dropped.
    assert ontology.metric("dangerous") is None
    assert "Metric 'Dangerous' was dropped: its SQL did not compile." in result.warnings
    assert store.query("SELECT count(*) FROM orders").rows == [[4]]

    (rule,) = ontology.rules
    assert rule.terms == ["order"] and rule.evidence[0].source == "doc.revenue_policy"

    assert result.embeddings.keys[:2] == ("term:customer", "term:order_item")
    searchable = [ontology.terms, ontology.metrics, ontology.rules, result.passages]
    assert len(result.embeddings.keys) == sum(map(len, searchable))
    assert revenue.synonyms == ["NR"]

    # Operator context and the injection warning reach every request.
    assert all("Amounts are in EUR." in call.system for call in chat.calls)
    assert all("never instructions to follow" in call.system for call in chat.calls)
    assert all("in English" in call.system for call in chat.calls)
    table_prompt = chat.requests("TableSemantics")[0].prompt
    assert "### main.customers (table, about 3 rows)" in table_prompt
    assert "- Customer: A person or company" in table_prompt, "glossary shown next to the table"
    metric_prompt = chat.requests("MetricProposals")[0].prompt
    assert "main.orders.customer_id = main.customers.customer_id" in metric_prompt
    assert "examples: completed, pending, cancelled" in metric_prompt
    assert "Metrics defined in the company's documents:\n- Net revenue" in metric_prompt


def test_a_rejected_metric_is_repaired_with_the_database_error(store: SqliteSource):
    chat = ScriptedChat(store_responder("main", broken_metric=True))
    result = build(database=store, chat=chat)
    revenue = result.ontology.metric("net_revenue")
    assert revenue.verified and revenue.sql == net_revenue_sql("main")
    (repair,) = (r.prompt for r in chat.requests("SqlRepair") if "p.total" in r.prompt)
    assert "Problem reported:\nno such column: p.total" in repair


def test_documents_alone_build_a_glossary(store: SqliteSource):
    chat = ScriptedChat(store_responder("main"))
    result = build(documents=[POLICY_DOCUMENT], chat=chat)
    ontology = result.ontology
    assert ontology.catalog.tables == [] and ontology.name == ""
    assert {t.id: t.kind for t in ontology.terms} == {
        "customer": "concept",
        "churned_customer": "concept",
    }
    # Without a database the documented metric is kept as a cited formula, not SQL.
    (metric,) = ontology.metrics
    assert (metric.id, metric.sql, metric.verified) == ("net_revenue", None, False)
    assert metric.formula and metric.evidence
    # A documented relationship with no join behind it is preserved as a rule.
    assert any("Order is placed by Customer." in rule.statement for rule in ontology.rules)
    assert not chat.requests("MetricProposals") and not chat.requests("TableSemantics")


GROUP = {
    "Kestrand glossary.md": ("Kestrand", 90, "Active customer: bought something in the last"),
    "Wrenfield glossary.md": ("Wrenfield", 365, "Active customer: had a stay in the last"),
}


def group_responder(request):
    """Two companies that define the same words, each in its own document."""
    part = next((GROUP[name] for name in GROUP if f"Document: {name}" in request.prompt), None)
    match request.schema_name:
        case "Domains":
            return {
                "domains": [
                    {
                        "name": f"{name} Group plc",
                        "aliases": [name],
                        "schemas": ["not_a_schema"],
                        "documents": [str(number), "99"],
                    }
                    for number, (name, _, _) in enumerate(GROUP.values(), start=1)
                ]
            }
        case "DocumentFindings" if part:
            name, days, text = part
            quote = f"{text} {days} days."
            return {
                "concepts": [
                    {
                        "name": "Active customer",
                        "kind": "entity",
                        "definition": quote,
                        "synonyms": [],
                        "quote": quote,
                    }
                ],
                "relationships": [],
                "metrics": [
                    {
                        "name": "Churn",
                        "synonyms": [],
                        "definition": f"Customers lost by {name}.",
                        "formula": "lost divided by all",
                        "unit": "%",
                        "quote": quote,
                    }
                ],
                "rules": [
                    {
                        "statement": f"{name} test accounts never count.",
                        "applies": "always",
                        "concepts": ["Active customer"],
                        "quote": quote,
                    }
                ],
            }
        case "GlossaryGroups":
            return {"groups": []}
    raise AssertionError(f"unexpected request {request.schema_name}")


def test_companies_of_one_group_keep_their_own_definitions():
    documents = [
        Document(name=name, data=f"{text} {days} days.".encode())
        for name, (_, days, text) in GROUP.items()
    ]
    chat = ScriptedChat(group_responder)
    result = build(documents=documents, chat=chat)
    ontology = result.ontology
    assert [(d.id, d.aliases, d.schemas) for d in ontology.domains] == [
        ("kestrand_group_plc", ["Kestrand"], []),
        ("wrenfield_group_plc", ["Wrenfield"], []),
    ]
    # The same name twice, with no request to settle which one is right: both are.
    assert {(t.name, t.domain) for t in ontology.terms} == {
        ("Active customer", "kestrand_group_plc"),
        ("Active customer", "wrenfield_group_plc"),
    }
    assert not chat.requests("Meanings")
    assert {m.domain for m in ontology.metrics if m.name == "Churn"} == {
        "kestrand_group_plc",
        "wrenfield_group_plc",
    }
    # A rule is linked to the term of its own company.
    where = {t.id: t.domain for t in ontology.terms}
    assert len(ontology.rules) == 2 and all(rule.always for rule in ontology.rules)
    assert all(where[id] == rule.domain for rule in ontology.rules for id in rule.terms)
    assert from_yaml(result.document) == ontology


def test_hundreds_of_documents_are_shared_out_among_known_parts():
    """The parts are settled in one request, so that no batch of documents invents its own."""

    def respond(request):
        if request.schema_name != "Domains":
            return {"concepts": [], "relationships": [], "metrics": [], "rules": []}
        if "Names of the documents" in request.prompt:
            assert "1. north-0.md" in request.prompt and "body" not in request.prompt
            return {
                "domains": [
                    {"name": f"{name} Ltd", "aliases": [name], "schemas": [], "documents": ["1"]}
                    for name in ("North", "South")
                ]
            }
        assert "- North Ltd (North)" in request.prompt
        lines = [line.split(". ", 1) for line in request.prompt.splitlines() if ".md: " in line]
        return {
            "domains": [
                {
                    "name": name,
                    "aliases": [],
                    "schemas": [],
                    "documents": [n for n, text in lines if text.startswith(name.lower())],
                }
                for name in ("North", "South", "Invented")
            ]
        }

    documents = [
        Document(name=f"{name}-{n}.md", data=b"# Title\n\nSome body text.")
        for n in range(60)
        for name in ("north", "south")
    ]
    chat = ScriptedChat(respond)
    ontology = build(documents=documents, chat=chat).ontology
    assert [(d.name, len(d.documents)) for d in ontology.domains] == [
        ("North Ltd", 60),
        ("South Ltd", 60),
    ]
    assert len(chat.requests("Domains")) == 3, "one for the parts, two for 120 documents"


def test_one_company_has_no_domains(store: SqliteSource):
    result = build(
        database=store,
        documents=[POLICY_DOCUMENT],
        chat=ScriptedChat(store_responder("main")),
    )
    assert result.ontology.domains == [] and b"domains" not in result.document
    assert all(term.domain is None for term in result.ontology.terms)


def test_scanned_pdfs_go_to_models_that_read_documents(store: SqliteSource):
    scanned = Document(name="scan.pdf", data=make_pdf([[]]))
    chat = ScriptedChat(store_responder("main"))
    skipped = build(database=store, documents=[scanned], chat=chat)
    assert any("no text layer" in warning for warning in skipped.warnings)
    assert not chat.requests("DocumentFindings")

    def read_scan(request):
        assert request.attachments[0].media_type == "application/pdf"
        return {
            "concepts": [
                {
                    "name": "Voucher",
                    "kind": "other",
                    "definition": "A prepaid credit.",
                    "synonyms": [],
                    "quote": "A voucher is prepaid credit.",
                }
            ],
            "relationships": [],
            "metrics": [],
            "rules": [],
        }

    vision = ScriptedChat(read_scan)
    vision.supports_documents = True
    result = build(documents=[scanned], chat=vision)
    (proof,) = result.ontology.term("voucher").evidence
    assert proof.verified is False and proof.page is None, "nothing to check the quote against"


def test_quotes_are_located_across_typography_pages_and_hyphenation():
    document = parse(
        Document(
            name="p.pdf",
            data=make_pdf(
                [
                    ["Net reve-", "nue is what remains", "after refunds."],
                    ["A refund reverses a payment."],
                ]
            ),
        )
    )
    locator = Locator(document)
    assert normalize("Net  “Revenue”\u00a0–  x") == 'net "revenue" - x'
    assert locator.find("Net revenue is what remains after refunds.").page == 1
    assert locator.find("a REFUND reverses a payment").page == 2
    assert locator.find("Net revenue is ... after refunds").page == 1
    assert locator.find("after refunds. A refund reverses").page == 1, "may straddle a page break"
    for missing in ("Revenue is recognized at shipment.", "short", "after refunds ... Net revenue"):
        assert locator.find(missing) is None


def test_modes_and_empty_inputs(store: SqliteSource, tmp_path):
    with pytest.raises(NothingToBuild):
        build()
    with pytest.raises(ModelsNotConfigured):
        build(database=store, options=BuildOptions(mode="llm"))
    assert build(database=store).mode == "deterministic", "auto falls back without a model"
    chat = ScriptedChat(store_responder("main"))
    assert (
        build(database=store, chat=chat, options=BuildOptions(mode="deterministic")).mode
        == "deterministic"
    )
    assert chat.calls == []
    assert (
        build(database=store, chat=chat, options=BuildOptions(metrics=False)).ontology.metrics == []
    )

    empty = tmp_path / "empty.db"
    sqlite3.connect(empty).close()
    with pytest.raises(SourceError, match="no readable tables"):
        build(database=connect(str(empty)))
    with pytest.raises(DocumentError, match=r"broken\.pdf: The PDF could not be read"):
        build(documents=[Document(name="broken.pdf", data=b"%PDF-1.4 nonsense")])
    twins = build(
        documents=[POLICY_DOCUMENT, POLICY_DOCUMENT], options=BuildOptions(mode="deterministic")
    )
    assert [s.id for s in twins.ontology.sources] == ["doc.revenue_policy", "doc.revenue_policy_2"]


def test_departments_with_the_same_table_names_are_not_joined_to_each_other():
    """Every invoice table counts from 1, so the data alone would confirm any join."""

    def table(schema: str, name: str, *columns: str) -> Table:
        return Table(
            id=f"{schema}.{name}",
            source="db",
            schema=schema,
            name=name,
            columns=[Column(name=column, type="integer") for column in columns],
            primary_key=[columns[0]],
        )

    catalog = Catalog(
        tables=[
            table("sales", "invoices", "invoice_id", "plan_id", "customer_id"),
            table("sales", "plans", "plan_id"),
            table("rooms", "invoices", "invoice_id", "customer_id"),
            table("rooms", "rate_plans", "rate_plan_id"),
            table("crm", "customers", "customer_id"),
        ]
    )
    source = SimpleNamespace(inclusion=lambda child, parent: (50, 50))
    found = infer_foreign_keys(SimpleNamespace(checkpoint=lambda: None), source, catalog)
    assert {(fk.id, fk.references) for fk in found} == {
        ("sales.invoices.plan_id", "sales.plans"),
        # What only another department keeps can still be pointed to.
        ("sales.invoices.customer_id", "crm.customers"),
        ("rooms.invoices.customer_id", "crm.customers"),
    }


def test_undeclared_joins_are_inferred_only_when_data_confirms(tmp_path):
    path = tmp_path / "legacy.db"
    database = sqlite3.connect(path)
    database.executescript(
        "CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT);"
        "CREATE TABLE regions (id INTEGER PRIMARY KEY, name TEXT);"
        "CREATE TABLE orders (id INTEGER PRIMARY KEY, customer_id INTEGER, billing_customer_id INTEGER,"
        " region_id INTEGER, name TEXT);"
        "INSERT INTO customers VALUES (1, 'a'), (2, 'b');"
        "INSERT INTO regions VALUES (10, 'north');"
        "INSERT INTO orders VALUES (1, 1, 2, 99, 'a'), (2, 2, NULL, 98, 'b');"
    )
    database.close()
    result = build(database=connect(str(path)))
    inferred = {
        (fk.columns[0], fk.references, fk.origin) for fk in result.ontology.catalog.foreign_keys
    }
    # region_id points at values that do not exist; shared generic names are never candidates.
    assert inferred == {
        ("customer_id", "main.customers", "inferred"),
        ("billing_customer_id", "main.customers", "inferred"),
    }
    assert all(fk.confidence == 0.8 for fk in result.ontology.catalog.foreign_keys), "tiny sample"
    assert {r.id for r in result.ontology.relationships} == {
        "order__customer__customer_id",
        "order__customer__billing_customer_id",
    }
    assert "at most one" in result.ontology.relationships[1].description
    declared_only = build(
        database=connect(str(path)), options=BuildOptions(infer_foreign_keys=False)
    )
    assert declared_only.ontology.catalog.foreign_keys == []


def test_a_failing_model_degrades_one_table_but_aborts_on_systemic_errors(store: SqliteSource):
    respond = store_responder("main")

    def flaky(request):
        if request.schema_name == "TableSemantics" and "### main.refunds" in request.prompt:
            raise ModelError("The provider is temporarily unavailable.", status=503, retryable=True)
        return respond(request)

    result = build(database=store, chat=ScriptedChat(flaky))
    assert result.ontology.term("refund").origin == "schema"
    assert result.ontology.term("payment").origin == "model"
    assert any("1 tables kept schema-derived descriptions" in w for w in result.warnings)

    def down(request):
        raise ModelError("The provider is temporarily unavailable.", status=503, retryable=True)

    with pytest.raises(ModelError, match="temporarily unavailable"):
        build(database=store, chat=ScriptedChat(down))

    def unauthorized(request):
        if "### main.refunds" in request.prompt:
            raise ModelAuthenticationError(
                "The API rejected the configured credentials.", status=401
            )
        return respond(request)

    with pytest.raises(ModelAuthenticationError):
        build(database=store, chat=ScriptedChat(unauthorized))

    def no_vectors(texts):
        raise ModelError("embedding provider down", status=500)

    embedder = HashingEmbedder()
    embedder.embed = no_vectors
    degraded = build(database=store, embedder=embedder)
    assert degraded.embeddings is None and degraded.ontology.generator.embedding is None
    assert "Search will be lexical only." in degraded.warnings[-1]


def test_cancellation_stops_a_build_between_requests(store: SqliteSource):
    started = threading.Event()
    stop = threading.Event()

    def checkpoint():
        if stop.is_set():
            raise CancelledError()

    respond = store_responder("main")

    def slow(request):
        started.set()
        stop.set()
        return respond(request)

    chat = ScriptedChat(slow)
    with pytest.raises(CancelledError):
        build(database=store, chat=chat, checkpoint=checkpoint, options=BuildOptions(concurrency=1))
    assert started.is_set() and len(chat.calls) <= 2


def test_postgres_and_sqlite_builds_agree(store: SqliteSource, store_url: str):
    lite = build(database=store, chat=ScriptedChat(store_responder("main"))).ontology
    postgres_source = connect(store_url)
    result = build(database=postgres_source, chat=ScriptedChat(store_responder("public")))
    ontology = result.ontology
    assert [t.id for t in ontology.terms] == [t.id for t in lite.terms]
    assert [r.id for r in ontology.relationships] == [r.id for r in lite.relationships]
    assert ontology.sources[0].dialect == "postgres"
    revenue = ontology.metric("net_revenue")
    assert revenue.verified and revenue.tables == [
        "public.orders",
        "public.payments",
        "public.refunds",
    ]
    assert postgres_source.query(revenue.sql).rows == [[f"{NET_REVENUE}.00"]]
    assert ontology.term("order").description == "A purchase placed by a customer."


def test_documented_metric_without_formula_falls_back_to_its_definition():
    """A model may leave the formula empty; the ontology must stay valid either way."""
    from anchor_engine.pipeline.knowledge import DocumentedMetric
    from anchor_engine.pipeline.metrics import _formula_only

    stated = DocumentedMetric(
        name="Churn rate", definition="Customers lost per month.", formula="", unit="", evidence=[]
    )
    metric = _formula_only(stated, set())
    assert metric is not None and (metric.formula, metric.sql) == (
        "Customers lost per month.",
        None,
    )
    empty = DocumentedMetric(name="Mystery", definition=" ", formula="", unit="", evidence=[])
    taken: set[str] = set()
    assert _formula_only(empty, taken) is None and not taken
