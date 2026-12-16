"""Private, one-operation-per-process boundary to NVIDIA Auto Ontology."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from importlib import import_module
from types import ModuleType
from typing import Any


def _ao(module: str) -> ModuleType:
    # Some modules construct model clients at import time. Only the provisioned
    # child may load them, after the parent has installed its environment.
    return import_module(f"auto_ontology.{module}")


@contextmanager
def _runtime() -> Iterator[None]:
    retrievers = _ao("utils.retriever")
    try:
        yield
    finally:
        retrievers.close_retrievers()


def _connector() -> Any:
    connectors = _ao("connectors.registry").get_connectors()
    if len(connectors) != 1 or connectors[0].dialect != "postgres":
        raise RuntimeError("Expected a single PostgreSQL source")
    return connectors[0]


def _database(name: str | None = None) -> dict:
    databases = _ao("dal.datasources").fetch_databases()
    if len(databases) != 1 or not databases[0]["id"] or not databases[0]["name"]:
        raise RuntimeError("Expected a single populated catalog")
    if name is not None and databases[0]["name"] != name:
        raise RuntimeError("Source and catalog do not match")
    return databases[0]


def _ids(objects: Iterable[Any]) -> set[str]:
    ids: set[str] = set()
    for obj in objects:
        if not obj.id.strip() or obj.id in ids:
            raise RuntimeError("Missing or duplicate model identifier")
        ids.add(obj.id)
    return ids


def _check(valid: bool) -> None:
    if not valid:
        raise RuntimeError("Incomplete or inconsistent native model")


def _validate(document: Any, database: dict, expected: set[tuple[str, str]]) -> None:
    data = document.data_layer
    semantic = document.semantic_layer
    _check(len(data.databases) == 1)
    db = data.databases[0]
    name = database["name"]
    _check(db.id == str(database["id"]) and db.dialect == "postgres")
    _ids(db.schemas)
    tables: dict[str, set[str]] = {}
    paths = set()
    columns = _ids(c for s in db.schemas for t in s.tables for c in t.columns)
    for schema in db.schemas:
        _check(schema.database_name == name)
        for table in schema.tables:
            _check(bool(table.id.strip()) and table.id not in tables)
            names = {c.name for c in table.columns}
            _check(bool(names) and len(names) == len(table.columns))
            _check(set(table.pk) <= names)
            tables[table.id] = names
            paths.add((schema.name, table.name))
    _check(bool(expected) and paths == expected and len(tables) == len(expected))
    for fk in data.foreign_keys:
        _check({fk.source_column_id, fk.target_column_id} <= columns)
    for join in data.joins:
        _check(join.source_table_id in tables and join.target_table_id in tables)
        for pair in join.join_columns:
            _check(pair.get("source") in tables[join.source_table_id])
            _check(pair.get("target") in tables[join.target_table_id])

    terms = _ids(semantic.terms)
    attributes = _ids(a for t in semantic.terms for a in t.columns_attributes)
    represented = set()
    for term in semantic.terms:
        _check(term.generation_status == "generated" and bool(term.name.strip()))
        _check(bool(term.represents))
        represented.update(term.represents)
        _check(all(a.column_id in columns for a in term.columns_attributes))
    _check(represented == tables.keys())
    for fk in semantic.semantic_fks:
        _check(fk.column_attribute_id in attributes and fk.column_id in columns)
    sql = semantic.sql_attributes
    formulas = [*sql.manual, *sql.table, *sql.sql, *sql.bridge_table]
    _ids(formulas)
    _ids(semantic.custom_analyses)
    _check(all(f.term_id in terms for f in formulas))
    for item in [*formulas, *semantic.custom_analyses]:
        _check(set(item.sql_column_is) <= columns)

    # A normal ingest can skip failed embedding chunks without raising.
    vdb = _ao("vdb")
    data_store = vdb.get_data_vdb()
    term_store = vdb.get_semantic_vdb()
    for store, label, ids in (
        (data_store, "Table", tables.keys()),
        (data_store, "Column", columns),
        (term_store, "Term", terms),
        (term_store, "ColumnAttribute", attributes),
    ):
        _check(store.fetch_rows_for_diff(name, [label]).keys() == ids)


def build(on_stage: Callable[[str], None]) -> bytes:
    """Publish only the unmodified, scoped native export of a complete build."""
    with _runtime():
        connector = _connector()
        name = connector.database_name
        expected = {
            (row.table_schema, row.table_name)
            for row in connector.get_tables().itertuples()
        }
        _check(bool(expected))
        _ao("ingestion_service.ingest").run_ingest(connector)
        database = _database(name)
        on_stage("compiling")
        count = _ao("semantic.compile").run_semantic_compilation(name)
        on_stage("validating")
        _check(count == len(expected) and not _ao("semantic.cancellation").is_cancelled())
        if _ao("dal.terms").fetch_fallback_term_names_for_database(name):
            raise RuntimeError("Compilation produced placeholder terms")
        schemas = _ao("server.model_interchange.schemas")
        request = schemas.ExportRequest(databases=[str(database["id"])])
        native = _ao("server.model_interchange.service").export_model(request)
        parsed = import_module("yaml").safe_load(native)
        model = schemas.AutoOntologyModelDocument.model_validate(parsed)
        _validate(model, database, expected)
        return native.encode("utf-8")


_STAGES = {
    "react_sql_agent": "searching",
    "format_and_respond": "formatting",
    "unconstructable_sql_response": "formatting",
}


def ask(question: str) -> Iterator[dict]:
    """Allowlist public fields; never forward native steps, partial answers or errors."""
    with _runtime():
        connector = _connector()
        database = _database(connector.database_name)
        agent = _ao("retrieval.text_to_sql.main")
        payload = {
            "question": question,
            "connectors": [connector],
            "target_db": database["name"],
            "calculation": True,
            "information": True,
            "conversation": False,
            "prediction": False,
        }
        for event in agent.stream_agent_response(payload):
            if event["type"] == "error":
                break
            if event["type"] == "step" and event.get("phase") == "start":
                stage = _STAGES.get(event.get("node"))
                if stage:
                    yield {"type": "progress", "stage": stage}
            if event["type"] != "result":
                continue
            answer = event["answer"]
            text = answer["response"]
            sql = answer.get("sql_code") or None
            if not isinstance(text, str) or (sql is not None and not isinstance(sql, str)):
                break
            rows = _ao("retrieval.text_to_sql.react.answer_synthesis").rows_from_result(
                answer.get("sql_response_from_db")
            )
            yield {
                "type": "result",
                "answer": text,
                "sql": sql,
                "rows": rows,
                "terms": [],
                "sources": [],
                "metadata": {},
            }
            return
        raise RuntimeError("Agent did not produce a valid answer")


def search(query: str, limit: int) -> list[str]:
    """Return distinct native Term IDs in vector-distance order."""
    if limit < 1 or not query.strip():
        return []
    with _runtime():
        hits = _ao("retrieval.data_access.semantic_search").search_semantic_index(
            _ao("utils.retriever").get_semantic_objects_retriever(),
            query,
            label_filter=["Term"],
            per_label_k=limit,
            database_name=_database()["name"],
        )
        ids = (str(hit["id"]) for hit in hits if hit.get("id"))
        return list(dict.fromkeys(ids))[:limit]
