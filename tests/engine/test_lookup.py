"""What an agent is told: about one question, and about the whole organization."""

import pytest

from anchor_engine import Document, SearchIndex, build, look_up, overview
from anchor_engine.errors import EngineError
from anchor_engine.ontology.model import (
    FORMAT,
    Catalog,
    Column,
    ColumnProfile,
    Domain,
    Evidence,
    ForeignKey,
    Generator,
    Metric,
    Ontology,
    Rule,
    SourceInfo,
    Table,
    Term,
)
from anchor_engine.retrieval.passages import Passage, cut, from_bytes, to_bytes
from anchor_engine.testing import HashingEmbedder, ScriptedChat
from support.store import POLICY, store_responder


def said(source: str, quote: str) -> list[Evidence]:
    return [Evidence(source=source, quote=quote)]


@pytest.fixture
def company() -> SearchIndex:
    """Two departments that say MRR and mean different things, and a rule that changed."""
    tables = [
        Table(
            id="sales.plans",
            source="db",
            schema="sales",
            name="plans",
            columns=[
                Column(name="id", type="integer", nullable=False),
                Column(
                    name="state",
                    type="character varying(20)",
                    profile=ColumnProfile(distinct=2, examples=["live", "gone"]),
                ),
            ],
            primary_key=["id"],
            rows=40,
        ),
        Table(
            id="sales.invoices",
            source="db",
            schema="sales",
            name="invoices",
            columns=[
                Column(name="id", type="integer", nullable=False),
                Column(name="plan_id", type="integer"),
            ],
            primary_key=["id"],
        ),
        Table(
            id="sales.refunds",
            source="db",
            schema="sales",
            name="refunds",
            columns=[Column(name="invoice_id", type="integer")],
        ),
        Table(
            id="hr.badges",
            source="db",
            schema="hr",
            name="badges",
            columns=[Column(name="id", type="int")],
        ),
    ]
    keys = [
        ForeignKey(
            id="refunds_invoice",
            table="sales.refunds",
            columns=["invoice_id"],
            references="sales.invoices",
            referenced_columns=["id"],
        ),
        ForeignKey(
            id="invoices_plan",
            table="sales.invoices",
            columns=["plan_id"],
            references="sales.plans",
            referenced_columns=["id"],
        ),
    ]
    ontology = Ontology(
        format=FORMAT,
        generated_at="2026-01-01T00:00:00Z",
        generator=Generator(engine="test", mode="llm"),
        name="company",
        sources=[
            SourceInfo(id="db", kind="database", name="company"),
            SourceInfo(id="doc.old", kind="document", name="policy-2024.md"),
            SourceInfo(id="doc.new", kind="document", name="notice-2026.md"),
        ],
        catalog=Catalog(tables=tables, foreign_keys=keys),
        terms=[
            Term(id="plan", name="Plan", description="A subscription.", tables=["sales.plans"]),
            Term(id="refund", name="Refund", description="Money back.", tables=["sales.refunds"]),
            Term(id="badge", name="Badge", description="Opens doors.", tables=["hr.badges"]),
            Term(
                id="gold",
                name="Gold lane",
                kind="concept",
                description="Plans of the first tier.",
                synonyms=["VIP plan"],
                evidence=said("doc.old", "The gold lane is for the first tier."),
                origin="document",
            ),
        ],
        metrics=[
            Metric(
                id="mrr_sales",
                name="MRR (subscriptions)",
                synonyms=["Monthly recurring revenue"],
                description="Monthly value of live plans.",
                sql="SELECT 1 AS value FROM sales.plans",
                tables=["sales.plans"],
                evidence=said("doc.old", "MRR is the monthly value of live plans."),
                origin="document",
            ),
            Metric(
                id="mrr_hr",
                name="MRR (people)",
                description="Monthly retention rate of staff.",
                formula="people who stayed divided by people",
                evidence=said("doc.new", "MRR is the monthly retention rate."),
                origin="document",
            ),
            Metric(
                id="badge_count",
                name="Badge count",
                description="Badges issued.",
                sql="SELECT count(*) AS value FROM hr.badges",
                tables=["hr.badges"],
            ),
        ],
        rules=[
            Rule(
                id="old",
                statement="Refunds above 50 euro need approval.",
                evidence=said("doc.old", "Refunds above 50 euro need approval."),
                superseded_by="new",
            ),
            Rule(
                id="new",
                statement="From 1 March 2026 the limit for approval is 80 euro.",
                evidence=said("doc.new", "the limit is 80 euro"),
            ),
            Rule(id="other", statement="Badges are returned on the last day."),
        ],
    )
    passages = [Passage("doc.old#0", "doc.old", "Parking is free for visitors on Sundays.")]
    return SearchIndex(ontology, passages=passages)


def ask(company: SearchIndex, question: str, **options):
    return look_up(question, ontology=company.ontology, index=company, **options)


def test_one_name_with_two_meanings_shows_both(company):
    found = ask(company, "What was MRR in May?")
    assert found.named == ["metric:mrr_sales", "metric:mrr_hr"]
    assert "Monthly value of live plans" in found.text and "retention rate" in found.text
    # File names are long: each is written once, at the end.
    assert "[official, a]" in found.text and "[official, b]" in found.text
    assert found.text.endswith("SOURCES: a = policy-2024.md; b = notice-2026.md")
    assert found.tables[0] == "sales.plans" and "badge" not in found.text.lower()


def test_a_changed_rule_travels_with_the_one_that_changed_it(company):
    # Only the old rule shares words with the question.
    found = ask(company, "Which refunds need approval?")
    assert found.rules == ["new", "old"]
    assert "1. From 1 March 2026 the limit for approval is 80 euro. [a]" in found.text
    assert "2. Refunds above 50 euro need approval. [b] (OLDER: changed by rule 1)" in found.text


def test_tables_come_with_codes_keys_and_the_way_to_join_them(company):
    found = ask(company, "How many refunds does each plan have?")
    # Invoices were not asked for, but there is no way from refunds to plans without them.
    assert set(found.tables) == {"sales.refunds", "sales.plans", "sales.invoices"}
    # The schema is said once, and a column shows its codes and the table it joins.
    assert "TABLES in schema sales" in found.text and "- plans (40 rows)" in found.text
    assert "state {live, gone}" in found.text and "invoice_id -> invoices.id" in found.text


def test_a_coded_value_leads_to_its_table(company):
    """Nobody says "the state column of plans": people say "gone"."""
    assert "sales.plans" in ask(company, "How many are gone?").tables


def test_a_definition_brings_what_it_rests_on(company):
    """ "Overbooked" means nothing without "seats in use", which means nothing without its rule."""
    ontology = company.ontology
    extra = {
        "terms": [
            *ontology.terms,
            Term(
                id="overbooked",
                name="Overbooked",
                kind="concept",
                description="A plan whose seats in use exceed its seats.",
                evidence=said("doc.old", "overbooked"),
            ),
        ],
        "metrics": [
            *ontology.metrics,
            Metric(
                id="seats",
                name="Seats in use",
                description="People who hold a seat.",
                sql="SELECT 7 AS value FROM sales.plans",
                tables=["sales.plans"],
                evidence=said("doc.old", "seats in use"),
                origin="document",
            ),
        ],
        "rules": [
            *ontology.rules,
            # Nobody linked these to the measure: they name it.
            Rule(
                id="weekly",
                statement="Seats in use are reviewed every week.",
                evidence=said("doc.new", "reviewed every week"),
            ),
            Rule(
                id="robots",
                statement="Seats in use leave out robots.",
                evidence=said("doc.old", "leave out robots"),
            ),
        ],
    }
    index = SearchIndex(ontology.model_copy(update=extra))
    found = ask(index, "Who is overbooked today?")
    assert found.named == ["term:overbooked", "metric:seats"]
    assert "SELECT 7 AS value" in found.text and "leave out robots" in found.text
    # What is written next to the definition comes before what is written elsewhere.
    assert found.rules[:2] == ["robots", "weekly"]


def test_a_concept_brings_its_measure_and_the_tables_of_its_codes(company):
    ontology = company.ontology
    lapsed = Term(
        id="lapsed",
        name="Lapsed",
        kind="concept",
        description="A plan whose state is gone.",
        evidence=said("doc.old", "lapsed"),
    )
    index = SearchIndex(ontology.model_copy(update={"terms": [*ontology.terms, lapsed]}))
    # The definition names a code, and only one table holds it.
    found = ask(index, "Who lapsed?")
    assert found.named == ["term:lapsed"] and found.tables[0] == "sales.plans"

    share = Metric(
        id="lapsed_share",
        name="Lapsed share",
        description="How many are lost.",
        sql="SELECT 3 AS value FROM sales.plans",
        tables=["sales.plans"],
    )
    metrics = [*ontology.metrics, share]
    terms = [*ontology.terms, lapsed]
    index = SearchIndex(ontology.model_copy(update={"terms": terms, "metrics": metrics}))
    assert "SELECT 3 AS value" in ask(index, "Who lapsed?").text


def test_a_rule_is_found_by_the_words_of_its_document(company):
    ontology = company.ontology
    rule = Rule(
        id="keys",
        statement="Lost badges are reported within one hour.",
        evidence=said("doc.old", "Chi smarrisce il tesserino avvisa la portineria entro un'ora."),
    )
    index = SearchIndex(ontology.model_copy(update={"rules": [*ontology.rules, rule]}))
    assert ask(index, "Tesserino smarrito: chi avvisa la portineria?").rules == ["keys"]


def test_what_always_applies_comes_without_being_asked(company):
    ontology = company.ontology
    standing = Rule(id="test", statement="Accounts of type T never count.", always=True)
    index = SearchIndex(ontology.model_copy(update={"rules": [*ontology.rules, standing]}))
    found = ask(index, "What was MRR in May?")
    assert found.rules[0] == "test"
    assert "ALWAYS APPLIES" in found.text and "1. Accounts of type T never count." in found.text


@pytest.fixture
def group() -> SearchIndex:
    """Two companies of one group. Both have active customers and test accounts."""
    parts = {"kestrand": ("Kestrand Freight & Parcel", 90), "wrenfield": ("Wrenfield Hotels", 365)}
    ontology = Ontology(
        format=FORMAT,
        generated_at="2026-01-01T00:00:00Z",
        generator=Generator(engine="test", mode="llm"),
        name="group",
        sources=[
            SourceInfo(id="db", kind="database", name="group"),
            *(SourceInfo(id=f"doc.{id}", kind="document", name=f"{id}.md") for id in parts),
        ],
        domains=[
            Domain(id=id, name=name, schemas=[id], documents=[f"doc.{id}"])
            for id, (name, _) in parts.items()
        ],
        catalog=Catalog(
            tables=[
                Table(
                    id=f"{id}.customers",
                    source="db",
                    schema=id,
                    name="customers",
                    columns=[Column(name="id", type="integer")],
                )
                for id in parts
            ]
        ),
        terms=[
            Term(
                id=f"{id}_active",
                name="Active customer",
                kind="concept",
                description=f"Bought something in the last {days} days.",
                domain=id,
                evidence=said(f"doc.{id}", f"in the last {days} days"),
            )
            for id, (_, days) in parts.items()
        ],
        rules=[
            Rule(
                id=f"{id}_test",
                statement=f"Test accounts of {name} never count.",
                domain=id,
                always=True,
            )
            for id, (name, _) in parts.items()
        ],
    )
    return SearchIndex(ontology, passages=[Passage("p", "doc.kestrand", "Kestrand parks trucks.")])


def test_a_named_part_of_the_organization_is_the_only_one_shown(group):
    # The short name is enough when nobody else uses that word.
    found = ask(group, "How many active customers does Kestrand have?")
    assert found.domains == ["kestrand"] and found.named == ["term:kestrand_active"]
    assert "last 90 days" in found.text and "365" not in found.text
    assert found.rules == ["kestrand_test"] and "Wrenfield" not in found.text
    assert [hit.id for hit in group.search("active customer at Wrenfield Hotels")] == [
        "wrenfield_active"
    ]


def test_the_name_of_a_part_says_where_to_look_not_what_for(group):
    """A company called "Freight & Parcel" says freight and parcel in every document."""
    assert group.asked("(Kestrand Freight & Parcel) Who are active customers?") == (
        "who are active customers"
    )
    # Nothing is left but the name: then the name is the question.
    assert group.asked("Kestrand Freight & Parcel") == "Kestrand Freight & Parcel"
    assert group.asked("Who are active customers?") == "Who are active customers?"
    # The passage says "Kestrand" too, and that alone does not make it an answer.
    assert ask(group, "Kestrand: who are active customers?").passages == []


def test_without_a_part_every_meaning_is_shown_with_its_place(group):
    found = ask(group, "How many active customers do we have?")
    assert found.domains == [] and len(found.named) == 2
    assert "last 90 days" in found.text and "last 365 days" in found.text
    assert (
        "These parts of the organization define them separately: Kestrand Freight & Parcel, "
        "Wrenfield Hotels. Name one." in found.text
    )


def test_a_small_ontology_is_read_whole(company):
    whole = overview(company.ontology)
    assert whole.complete and whole.text.startswith("This is the whole ontology")
    for part in ("Gold lane", "SELECT 1 AS value", "retention rate", "last day", "badges"):
        assert part in whole.text
    assert "(OLDER: changed by rule 1)" in whole.text


def test_a_large_ontology_comes_as_a_map(group):
    ontology = group.ontology
    many = [
        Term(id=f"t{n}", name=f"Thing {n}", description="Long. " * 40, domain="wrenfield")
        for n in range(200)
    ]
    large = ontology.model_copy(update={"terms": [*ontology.terms, *many]})
    view = overview(large, budget=4000)
    assert not view.complete and len(view.text) <= 4000
    assert "- Kestrand Freight & Parcel. Database schema: kestrand." in view.text
    assert "Kestrand Freight & Parcel: Active customer" in view.text and "Long." not in view.text


def test_it_says_what_it_does_not_know(company):
    found = ask(company, "What is our churn index?")
    assert found.named == [] and found.unknown == ["churn", "index"]
    assert found.text.startswith("The question names no term or measure defined here.")
    assert "Found nowhere in the ontology, documents or data: churn, index." in found.text
    # Ordinary words and other forms of known words are not reported.
    assert ask(company, "Who approves the refund today, please?").unknown == []
    nothing = ask(company, "xyzzy")
    assert nothing.text.endswith("Nothing in the ontology matches.") and not nothing.terms


def test_documents_answer_what_nobody_defined(company):
    found = ask(company, "Is parking free on Sundays?")
    assert found.passages == ["doc.old#0"]
    assert "- Parking is free for visitors on Sundays. [a]" in found.text


def test_synonyms_name_a_term_and_longer_names_win(company):
    assert ask(company, "How many VIP plans are there?").named == ["term:gold"]
    assert ask(company, "monthly recurring revenue").named == ["metric:mrr_sales"]


def test_the_budget_holds_and_leftovers_are_reported(company):
    ontology = company.ontology
    wordy = ontology.model_copy(
        update={
            "rules": [
                Rule(
                    id=f"r{n}", statement=f"Refunds of kind {n} need the approval of desk {n}. " * 5
                )
                for n in range(8)
            ]
        }
    )
    index = SearchIndex(wordy)
    whole = ask(index, "Which refunds need approval?")
    short = ask(index, "Which refunds need approval?", budget=1000)
    assert not whole.truncated and len(whole.rules) == 6 and whole.tables[0] == "sales.refunds"
    assert short.truncated and 0 < len(short.rules) < 6
    assert len(short.text) <= 1000 + 200, "the opening lines are not counted"


def test_size_does_not_follow_the_size_of_the_organization(company):
    """A thousand unrelated terms, rules and passages change nothing in the reply."""
    ontology = company.ontology
    crowd = ontology.model_copy(
        update={
            "terms": [
                *ontology.terms,
                *(
                    Term(id=f"w{n}", name=f"Widget {n}", description="Sprocket.")
                    for n in range(999)
                ),
            ],
            "rules": [
                *ontology.rules,
                *(Rule(id=f"r{n}", statement=f"Sprocket {n} spins.") for n in range(999)),
            ],
        }
    )
    large = SearchIndex(crowd, passages=list(company.passages.values()))
    for question in ("What was MRR in May?", "Which refunds need approval?"):
        assert ask(large, question).text == ask(company, question).text


def test_a_build_keeps_the_documents_text(store):
    result = build(
        database=store,
        documents=[Document(name="policy.md", data=POLICY.encode())],
        chat=ScriptedChat(store_responder("main")),
        embedder=HashingEmbedder(),
    )
    assert "pending and cancelled orders are excluded" in " ".join(p.text for p in result.passages)
    assert from_bytes(to_bytes(result.passages)) == list(result.passages)
    assert to_bytes(result.passages) == to_bytes(result.passages), "stable bytes"
    with pytest.raises(EngineError, match="corrupt"):
        from_bytes(b"not passages")


def test_long_paragraphs_are_cut_without_losing_text():
    from anchor_engine.documents import parse

    text = "# Guide\n\n" + " ".join(f"Sentence number {n} is here." for n in range(200))
    passages = cut([parse(Document(name="guide.md", data=text.encode()))])
    assert all(len(p.text) <= 700 for p in passages) and len(passages) > 5
    joined = " ".join(p.text for p in passages)
    assert all(f"Sentence number {n} is here." in joined for n in range(200))
