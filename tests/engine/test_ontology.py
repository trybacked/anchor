import pytest

from anchor_engine.errors import OntologyError
from anchor_engine.ontology import (
    Attribute,
    Catalog,
    Column,
    Evidence,
    ForeignKey,
    Generator,
    Metric,
    Ontology,
    Relationship,
    Rule,
    SourceInfo,
    Table,
    Term,
    check,
    digest,
    from_yaml,
    issues,
    to_json,
    to_yaml,
)
from anchor_engine.ontology.naming import humanize, match_key, singularize, slugify, unique
from anchor_engine.ontology.render import describe


def sample() -> Ontology:
    orders = Table(
        id="public.orders",
        source="db.shop",
        schema="public",
        name="orders",
        primary_key=["order_id"],
        columns=[
            Column(name="order_id", type="integer", nullable=False),
            Column(name="customer_id", type="integer", nullable=False),
            Column(name="note", type="text"),
        ],
    )
    customers = Table(
        id="public.customers",
        source="db.shop",
        schema="public",
        name="customers",
        primary_key=["customer_id"],
        columns=[Column(name="customer_id", type="integer", nullable=False)],
    )
    proof = Evidence(source="doc.policy", quote="Each order has one customer.", page=2)
    return Ontology(
        format="anchor.ontology/v1",
        name="shop",
        generated_at="2026-01-01T00:00:00Z",
        generator=Generator(engine="test", mode="deterministic"),
        sources=[
            SourceInfo(id="db.shop", kind="database", name="shop", dialect="postgres"),
            SourceInfo(id="doc.policy", kind="document", name="policy.pdf", pages=3),
        ],
        catalog=Catalog(
            tables=[orders, customers],
            foreign_keys=[
                ForeignKey(
                    id="public.orders.customer_id",
                    table="public.orders",
                    columns=["customer_id"],
                    references="public.customers",
                    referenced_columns=["customer_id"],
                )
            ],
        ),
        terms=[
            Term(
                id="order",
                name="Order",
                tables=["public.orders"],
                attributes=[
                    Attribute(id="order.note", name="Note", table="public.orders", column="note")
                ],
            ),
            Term(id="customer", name="Customer", tables=["public.customers"], evidence=[proof]),
        ],
        relationships=[
            Relationship(
                id="order__customer",
                name="is placed by",
                from_term="order",
                to_term="customer",
                cardinality="many_to_one",
                foreign_keys=["public.orders.customer_id"],
                evidence=[proof],
            )
        ],
        metrics=[
            Metric(
                id="orders",
                name="Orders",
                term="order",
                sql="SELECT count(*) AS value\nFROM public.orders",
                tables=["public.orders"],
            )
        ],
        rules=[Rule(id="one_customer", statement="One customer per order.", terms=["order"])],
    )


def test_yaml_is_canonical_and_round_trips():
    ontology = sample()
    encoded = to_yaml(ontology)
    assert to_yaml(from_yaml(encoded)) == encoded
    assert from_yaml(encoded) == ontology
    assert digest(encoded) == digest(to_yaml(sample()))
    text = encoded.decode()
    # Defaults are omitted, sections are always present, multi-line SQL stays readable.
    assert "nullable: true" not in text and "origin: schema" not in text
    assert text.index("sources:") < text.index("catalog:") < text.index("terms:")
    assert "sql: |-" in text
    assert to_json(ontology)["catalog"]["tables"][0]["schema"] == "public"


def test_empty_sections_survive_encoding():
    empty = Ontology(
        format="anchor.ontology/v1",
        generated_at="2026-01-01T00:00:00Z",
        generator=Generator(engine="test", mode="deterministic"),
    )
    text = to_yaml(empty).decode()
    for section in ("sources: []", "terms: []", "metrics: []", "rules: []", "catalog: {}"):
        assert section in text
    assert from_yaml(text) == empty


@pytest.mark.parametrize(
    "document",
    [
        b"\xff\xfe not text",
        b"- a list",
        b"format: anchor.ontology/v0\n",
        b"format: anchor.ontology/v1\ngenerated_at: x\ngenerator: {engine: e, mode: magic}\n",
        b"format: anchor.ontology/v1\ngenerated_at: x\ngenerator: {engine: e, mode: llm}\nextra: 1\n",
        b"a: &a [1]\nb: [*a, *a]\n" * 2,
    ],
)
def test_malformed_documents_are_rejected_without_echoing_input(document):
    with pytest.raises(OntologyError) as error:
        from_yaml(document)
    assert "magic" not in str(error.value) + " ".join(error.value.issues)


def test_validation_reports_every_broken_reference():
    assert issues(sample()) == []
    broken = sample()
    broken.terms[0].tables.append("public.missing")
    broken.terms[0].attributes[0].column = "missing"
    broken.terms.append(broken.terms[1].model_copy())
    broken.relationships[0].to_term = "nobody"
    broken.relationships[0].foreign_keys.append("fk.missing")
    broken.metrics[0].term = "nobody"
    broken.metrics.append(Metric(id="empty", name="Empty"))
    broken.rules[0].terms = ["nobody"]
    broken.terms[1].evidence[0].source = "doc.unknown"
    broken.catalog.foreign_keys[0].referenced_columns = ["nope"]
    broken.catalog.tables[0].primary_key = ["nope"]
    found = "\n".join(issues(broken))
    for fragment in (
        "duplicate term id: customer",
        "term order represents unknown table public.missing",
        "attribute order.note maps unknown column public.orders.missing",
        "relationship order__customer uses unknown term nobody",
        "relationship order__customer uses unknown foreign key fk.missing",
        "metric orders belongs to unknown term nobody",
        "metric empty has neither SQL nor a formula",
        "rule one_customer mentions unknown term nobody",
        "cites unknown source doc.unknown",
        "uses unknown column public.customers.nope",
        "primary key uses unknown column nope",
    ):
        assert fragment in found
    with pytest.raises(OntologyError) as error:
        check(broken)
    assert len(error.value.issues) >= 11


def test_names_and_identifiers():
    assert slugify("Net revenue (EUR)") == "net_revenue_eur"
    assert slugify("Città più grande") == "citta_piu_grande"
    assert slugify("orderItems") == "order_items"
    assert slugify("***") == "item"
    assert unique("order", {"order", "order_2"}) == "order_3"
    assert [
        singularize(w) for w in ("customers", "categories", "addresses", "status", "boxes")
    ] == [
        "customer",
        "category",
        "address",
        "status",
        "box",
    ]
    assert humanize("order_items", singular=True) == "Order item"
    assert match_key("Customers") == match_key("customer_") == "customer"
    assert match_key("Order Items") == match_key("order_item")


def test_rendering_narrows_to_selected_terms_and_their_joins():
    ontology = sample()
    full = describe(ontology)
    assert "### public.orders (table) — term order: Order" in full
    assert "references public.customers.customer_id" in full
    assert "public.orders.customer_id = public.customers.customer_id" in full
    assert "SQL: SELECT count(*) AS value FROM public.orders" in full
    assert '"Each order has one customer." (policy.pdf, p. 2)' in full
    only_customer = describe(ontology, {"customer"})
    # The relationship pulls in the table needed to join, but not unrelated metrics' owners.
    assert "### public.customers" in only_customer and "order__customer" in only_customer
    assert "public.orders" not in describe(ontology, {"nothing"})
