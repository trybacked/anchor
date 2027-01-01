"""Search and question answering over a built ontology."""

import pytest

from anchor_engine import AskOptions, Document, Embeddings, SearchIndex, answer, ask, build
from anchor_engine.ask import AskFailed, Progress
from anchor_engine.errors import EngineError, ModelError, ModelsNotConfigured
from anchor_engine.retrieval import texts, tokenize
from anchor_engine.testing import HashingEmbedder, ScriptedChat
from support.store import NET_REVENUE, POLICY, net_revenue_sql, store_responder


@pytest.fixture
def built(store):
    chat = ScriptedChat(store_responder("main"))
    result = build(
        database=store,
        documents=[Document(name="Revenue policy.md", data=POLICY.encode())],
        chat=chat,
        embedder=HashingEmbedder(),
    )
    chat.calls.clear()
    return result, chat


def test_lexical_search_ranks_names_synonyms_and_metrics(built):
    result, _ = built
    index = SearchIndex(result.ontology)
    assert tokenize("How many Customers are there?") == ["customer", "there"]

    def top(query, limit=3):
        return [(hit.kind, hit.id) for hit in index.search(query, limit=limit)]

    assert top("customers")[0] == ("term", "customer")
    assert top("client")[0] == ("term", "customer"), "document synonym"
    assert top("purchase")[0] == ("term", "order"), "model synonym"
    assert top("order_items")[0] == ("term", "order_item"), "physical table name"
    assert top("net revenue")[0] == ("metric", "net_revenue")
    assert top("churn")[:1] == [] and top("churned")[0] == ("term", "churned_customer")
    assert top("") == [] and top("zzz unknown") == [] and index.search("customer", limit=0) == []
    hits = index.search("order", limit=10)
    assert hits[0].score == 1.0 and all(0 < h.score <= 1 for h in hits)
    assert [h.score for h in hits] == sorted((h.score for h in hits), reverse=True)
    # A metric hit counts for the term that owns it.
    assert next(term.id for term, _ in index.terms("net revenue", limit=2)) == "payment"
    assert index.search("order", limit=10) == index.search("order", limit=10), "stable"


def test_vectors_add_recall_and_degrade_gracefully(built):
    result, _ = built
    stored = Embeddings.from_bytes(result.embeddings.to_bytes())
    assert stored == result.embeddings and stored.dimensions == 64
    assert [key for key, _ in texts(result.ontology, result.passages)] == list(stored.keys)
    index = SearchIndex(result.ontology, stored)
    embedder = HashingEmbedder()
    # "someone" appears only in a description; the vector ranking still surfaces the term.
    lexical = [h.id for h in index.search("someone buying", limit=3)]
    hybrid = [h.id for h in index.search("someone buying", limit=3, embedder=embedder)]
    assert "customer" in hybrid and len(hybrid) >= len(lexical)

    other_model = HashingEmbedder(model="another-model")
    assert index.search("customers", limit=3, embedder=other_model) == index.search(
        "customers", limit=3
    )

    def down(texts):
        raise ModelError("embedding provider down", status=503)

    embedder.embed = down
    assert index.search("customers", limit=3, embedder=embedder)[0].id == "customer"
    with pytest.raises(EngineError, match="corrupt"):
        Embeddings.from_bytes(b"not vectors")
    with pytest.raises(EngineError, match="corrupt"):
        Embeddings.from_bytes(result.embeddings.to_bytes()[:-3])


def test_ask_runs_verified_sql_and_reports_stages(built, store):
    result, chat = built
    events = list(ask("What is net revenue?", ontology=result.ontology, chat=chat, database=store))
    assert [e.stage for e in events[:-1]] == ["searching", "planning", "querying", "answering"]
    assert all(isinstance(e, Progress) for e in events[:-1])
    final = events[-1]
    assert final.answer == f"Net revenue is {NET_REVENUE} EUR."
    assert final.sql == net_revenue_sql("main")
    assert (final.columns, final.rows) == (["value"], [{"value": NET_REVENUE}])
    assert final.terms == ["payment", "refund"], "unknown term ids from the model are dropped"
    assert (final.attempts, final.usage.requests, final.truncated) == (1, 2, False)

    plan = chat.requests("AskPlan")[0]
    assert "sqlite SELECT" in plan.system and "Question: What is net revenue?" in plan.prompt
    for fragment in (
        "### main.payments",
        "main.refunds.payment_id = main.payments.payment_id",
        "- net_revenue: Net revenue [EUR]",
        "Only completed orders count toward revenue.",
        "## Definitions",
    ):
        assert fragment in plan.prompt
    summary = chat.requests("AskAnswer")[0].prompt
    assert '["value"]\n[140]' in summary and "## Tables" not in summary


def test_ask_repairs_failed_queries_and_never_runs_unsafe_sql(built, store):
    result, chat = built
    repaired = answer(
        "What is broken net revenue?", ontology=result.ontology, chat=chat, database=store
    )
    assert repaired.attempts == 2 and repaired.rows == [{"value": NET_REVENUE}]
    assert repaired.terms == ["order", "payment", "refund"], "falls back to the tables' terms"
    retry = chat.requests("AskPlan")[-1].prompt
    assert "Problem: no such column: p.total" in retry

    with pytest.raises(AskFailed):
        answer(
            "please delete everything",
            ontology=result.ontology,
            chat=chat,
            database=store,
            options=AskOptions(repairs=1),
        )
    assert store.query("SELECT count(*) FROM orders").rows == [[4]]
    assert "Only SELECT queries are allowed." in chat.requests("AskPlan")[-1].prompt


def test_ask_answers_from_definitions_and_without_a_database(built, store):
    result, chat = built
    definition = answer("What is a customer?", ontology=result.ontology, chat=chat, database=store)
    assert definition.sql is None and definition.rows == [] and definition.terms == ["customer"]
    assert "person or company" in definition.answer

    offline = answer("What is net revenue?", ontology=result.ontology, chat=chat)
    assert offline.sql is None, "no database means no SQL is ever attempted"
    assert 'action must be "answer"' in chat.requests("AskPlan")[-1].system

    with pytest.raises(ModelsNotConfigured):
        answer("anything", ontology=result.ontology, chat=None, database=store)
    # A model that ignores the instructions is corrected, then given up on.
    stubborn = ScriptedChat(
        lambda request: {"action": "sql", "sql": "SELECT 1", "answer": "", "terms": []}
    )
    with pytest.raises(AskFailed):
        answer("anything", ontology=result.ontology, chat=stubborn)
    assert len(stubborn.calls) == 3 and "No database is connected" in stubborn.calls[-1].prompt


def test_large_ontologies_send_only_the_relevant_part(built, store):
    result, chat = built
    ontology = result.ontology
    padding = [
        ontology.term("churned_customer").model_copy(
            update={"id": f"filler_{n}", "name": f"Filler {n}"}
        )
        for n in range(40)
    ]
    large = ontology.model_copy(update={"terms": [*ontology.terms, *padding]})
    answer("What is net revenue?", ontology=large, chat=chat, database=store)
    prompt = chat.requests("AskPlan")[-1].prompt
    assert "TABLES in schema main" in prompt
    assert "- payments (" in prompt and "- refunds (" in prompt
    entries = prompt.partition("FROM THE DOCUMENTS")[0]
    assert "Filler" not in prompt and "churned" not in entries.lower()
