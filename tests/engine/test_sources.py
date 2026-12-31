import sqlite3

import psycopg
import pytest

from anchor_engine.errors import SourceError, UnsafeSqlError
from anchor_engine.ontology import Catalog, Column, Table
from anchor_engine.sources import (
    PostgresSource,
    ProfileOptions,
    SqliteSource,
    connect,
    inspect_select,
)
from anchor_engine.sources.base import is_sensitive, jsonable, profile_column

TABLES = ["customers", "order_items", "orders", "payments", "products", "refunds"]


def check_store_catalog(catalog: Catalog, schema: str) -> None:
    assert [table.name for table in catalog.tables] == TABLES
    orders = catalog.table(f"{schema}.orders")
    assert orders.primary_key == ["order_id"] and orders.rows == 4
    assert [(c.name, c.nullable) for c in orders.columns] == [
        ("order_id", False),
        ("customer_id", False),
        ("ordered_on", False),
        ("status", False),
    ]
    status = orders.column("status")
    assert status.profile.distinct == 3 and status.profile.null_fraction == 0
    assert set(status.profile.examples) == {"completed", "pending", "cancelled"}
    assert status.profile.examples[0] == "completed", "most common value first"
    assert catalog.table(f"{schema}.order_items").primary_key == ["order_id", "product_id"]
    assert {
        (fk.table, tuple(fk.columns), fk.references, tuple(fk.referenced_columns))
        for fk in catalog.foreign_keys
    } == {
        (f"{schema}.orders", ("customer_id",), f"{schema}.customers", ("customer_id",)),
        (f"{schema}.order_items", ("order_id",), f"{schema}.orders", ("order_id",)),
        (f"{schema}.order_items", ("product_id",), f"{schema}.products", ("product_id",)),
        (f"{schema}.payments", ("order_id",), f"{schema}.orders", ("order_id",)),
        (f"{schema}.refunds", ("payment_id",), f"{schema}.payments", ("payment_id",)),
    }
    assert all(fk.origin == "declared" for fk in catalog.foreign_keys)


def test_sqlite_catalog_profile_and_keys(store: SqliteSource):
    assert (store.id, store.name, store.dialect) == ("db.store", "store", "sqlite")
    check_store_catalog(store.catalog(), "main")
    bare = store.catalog(ProfileOptions(examples=0))
    assert all(not c.profile.examples for t in bare.tables for c in t.columns if c.profile)
    unprofiled = store.catalog(ProfileOptions(sample_rows=0))
    assert all(c.profile is None for t in unprofiled.tables for c in t.columns)
    assert len(store.catalog(ProfileOptions(max_tables=2)).tables) == 2


def test_sqlite_is_read_only_bounded_and_explains(store: SqliteSource):
    result = store.query("SELECT status, count(*) AS n FROM orders GROUP BY status ORDER BY 1")
    assert result.columns == ["status", "n"]
    assert result.records() == [
        {"status": "cancelled", "n": 1},
        {"status": "completed", "n": 2},
        {"status": "pending", "n": 1},
    ]
    limited = store.query("SELECT * FROM order_items", max_rows=2)
    assert len(limited.rows) == 2 and limited.truncated
    with pytest.raises(SourceError) as error:
        store.query("DELETE FROM orders")
    assert "readonly" in error.value.detail or "read-only" in error.value.detail
    assert store.query("SELECT count(*) FROM orders").rows == [[4]]
    store.explain("SELECT * FROM orders")
    with pytest.raises(SourceError) as error:
        store.explain("SELECT missing FROM orders")
    assert "missing" in error.value.detail and "missing" not in str(error.value)
    slow = "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n) SELECT count(*) FROM n"
    with pytest.raises(SourceError, match="timed out"):
        store.query(slow, timeout=0.2)
    assert store.inclusion(
        ("main", "orders", "customer_id"), ("main", "customers", "customer_id")
    ) == (3, 3)
    assert store.inclusion(
        ("main", "orders", "order_id"), ("main", "customers", "customer_id")
    ) == (4, 0)
    assert store.inclusion(("main", "orders", "nope"), ("main", "absent", "id")) is None


def test_sqlite_implicit_primary_key_reference_and_missing_file(tmp_path):
    path = tmp_path / "implicit.db"
    database = sqlite3.connect(path)
    database.executescript(
        "CREATE TABLE parent (id INTEGER PRIMARY KEY, label TEXT);"
        "CREATE TABLE child (id INTEGER PRIMARY KEY, parent_id INTEGER REFERENCES parent, "
        "ghost INTEGER REFERENCES missing (id));"
        "CREATE VIEW labels AS SELECT label FROM parent;"
    )
    database.close()
    catalog = connect(f"sqlite:///{path}").catalog()
    (fk,) = catalog.foreign_keys
    assert (fk.references, fk.referenced_columns) == ("main.parent", ["id"])
    assert catalog.table("main.labels").kind == "view"
    with pytest.raises(SourceError, match="not found"):
        SqliteSource(tmp_path / "absent.db")
    for url in ("mysql://host/db", "notes.txt"):
        with pytest.raises(SourceError, match="Unsupported"):
            connect(url)


def test_postgres_catalog_matches_sqlite(store_url: str):
    source = connect(store_url)
    assert isinstance(source, PostgresSource)
    assert (source.id, source.name, source.dialect) == ("db.store", "store", "postgres")
    catalog = source.catalog()
    check_store_catalog(catalog, "public")
    orders = catalog.table("public.orders")
    assert orders.description == "Customer purchases"
    assert orders.column("ordered_on").type == "date"
    assert catalog.table("public.payments").column("amount").type == "numeric(10,2)"
    assert PostgresSource(store_url, schemas=["other"]).catalog().tables == []


def test_postgres_sessions_cannot_write_and_time_out(store_url: str):
    source = PostgresSource(store_url)
    result = source.query(
        "SELECT sum(amount) AS total, max(ordered_on) AS latest FROM payments, orders"
    )
    assert result.records() == [{"total": "760.00", "latest": "2026-01-06"}], (
        "exact decimals and ISO dates"
    )
    assert source.query("SELECT * FROM order_items", max_rows=2).truncated
    for statement in ("DELETE FROM orders", "CREATE TABLE x (i int)", "SELECT 1; SELECT 2"):
        with pytest.raises(SourceError):
            source.query(statement)
    with psycopg.connect(store_url) as db:
        assert db.execute("SELECT count(*) FROM orders").fetchone() == (4,)
    with pytest.raises(SourceError, match="timed out"):
        source.query("SELECT pg_sleep(5)", timeout=0.3)
    source.explain("SELECT * FROM public.orders")
    with pytest.raises(SourceError) as error:
        source.explain("SELECT missing FROM public.orders")
    assert 'column "missing" does not exist' in error.value.detail
    assert source.inclusion(
        ("public", "refunds", "payment_id"), ("public", "payments", "payment_id")
    ) == (1, 1)
    assert (
        source.inclusion(("public", "orders", "status"), ("public", "customers", "customer_id"))
        is None
    )


def test_postgres_connection_failures_hide_the_url():
    source = PostgresSource("postgresql://reader:hunter2@127.0.0.1:1/reporting")
    assert source.name == "reporting"
    with pytest.raises(SourceError) as error:
        source.catalog()
    assert "hunter2" not in str(error.value) + str(error.value.detail)


def test_sensitive_columns_never_keep_example_values():
    emails = ["a@example.com", "b@example.org", "c@example.net"]
    assert is_sensitive("contact", emails) and is_sensitive("customer_email")
    assert is_sensitive("iban") and is_sensitive("note", ["+39 02 1234 5678"] * 3)
    assert not is_sensitive("status", ["completed", "pending", "cancelled"])
    # Dates, amounts and bare identifiers share their characters with phone numbers.
    assert not is_sensitive("ordered_on", ["2026-01-05", "2026-01-06", "2026-02-11"])
    assert not is_sensitive("seen", ["05/01/2026", "06/01/2026", "11/02/2026"])
    assert not is_sensitive("total", ["125000.00", "980000.50", "1250000.00"])
    assert not is_sensitive("reference", ["1000234567", "1000234568", "1000234569"])
    assert not is_sensitive("note", ["+39 02 1234 5678"] * 3, "numeric(12,2)")
    assert is_sensitive("note", ["(555) 123-4567", "555-123-4567", "+1 555 123 4567"])
    # Card numbers pass the Luhn check; arbitrary 16-digit references do not.
    assert is_sensitive("ref", ["4242 4242 4242 4242", "4111111111111111", "5555-5555-5555-4444"])
    assert not is_sensitive("ref", ["1000 2000 3000 4001", "1000200030004002", "1000200030004003"])
    assert not is_sensitive("country", ["IT"]), "too few values to judge by content"
    column = profile_column(
        Column(name="contact", type="text"), [*emails, None], complete=True, examples=5
    )
    assert column.sensitive and column.profile.examples == []
    assert column.profile.null_fraction == 0.25 and column.profile.distinct == 3
    plain = profile_column(
        Column(name="status", type="text"),
        ["a", "a", "b", "x" * 80],
        complete=False,
        examples=2,
        null_fraction=0.5,
        distinct=9,
    )
    assert plain.profile.examples == ["a", "b"], "long values are not examples"
    assert (plain.profile.null_fraction, plain.profile.distinct) == (0.5, 9), (
        "database statistics win"
    )
    assert (
        profile_column(Column(name="x", type="text"), [], complete=False, examples=5).profile
        is None
    )


def test_values_become_json_safe():
    import datetime
    import decimal
    import uuid

    assert jsonable(decimal.Decimal("140.00")) == "140.00"
    assert jsonable(datetime.date(2026, 1, 3)) == "2026-01-03"
    assert jsonable(float("nan")) == "nan" and jsonable(1.5) == 1.5 and jsonable(True) is True
    assert jsonable(b"\x00\xff") == "\\x00ff"
    assert jsonable([uuid.UUID(int=1), {"k": decimal.Decimal(1)}]) == [
        "00000000-0000-0000-0000-000000000001",
        {"k": "1"},
    ]
    assert len(jsonable("x" * 5000)) == 2001


@pytest.fixture
def catalog() -> Catalog:
    def table(schema: str, name: str) -> Table:
        return Table(
            id=f"{schema}.{name}",
            source="db.x",
            schema=schema,
            name=name,
            columns=[Column(name="id", type="int")],
        )

    return Catalog(
        tables=[table("public", "orders"), table("public", "refunds"), table("sales", "orders")]
    )


def test_gate_admits_single_read_only_queries(catalog: Catalog):
    info = inspect_select(
        "WITH paid AS (SELECT id FROM public.orders) "
        "SELECT * FROM paid JOIN refunds r ON r.id = paid.id WHERE r.id IN (SELECT id FROM sales.orders);",
        dialect="postgres",
        catalog=catalog,
    )
    assert info.tables == ["public.orders", "public.refunds", "sales.orders"]
    assert not info.sql.endswith(";")
    assert (
        inspect_select("SELECT 1 UNION ALL SELECT 2", dialect="postgres", catalog=catalog).tables
        == []
    )
    assert (
        inspect_select(
            "SELECT * FROM generate_series(1, 3)", dialect="postgres", catalog=catalog
        ).tables
        == []
    )
    assert inspect_select("SELECT * FROM anything", dialect="sqlite").tables == [], (
        "no catalog, no table check"
    )


@pytest.mark.parametrize(
    ("sql", "reason"),
    [
        ("", "empty"),
        ("DELETE FROM public.orders", "Only SELECT"),
        ("UPDATE public.orders SET id = 1", "Only SELECT"),
        ("DROP TABLE public.orders", "Only SELECT"),
        ("SELECT 1; DROP TABLE public.orders", "one statement"),
        ("SELECT * INTO copy FROM public.orders", "read-only"),
        ("SELECT * FROM public.orders FOR UPDATE", "read-only"),
        ("WITH gone AS (DELETE FROM public.orders RETURNING id) SELECT * FROM gone", "read-only"),
        ("COPY public.orders TO '/tmp/out'", "Only SELECT"),
        ("EXPLAIN ANALYZE SELECT 1", "Only SELECT"),
        ("SET statement_timeout = 0", "Only SELECT"),
        ("SELECT pg_sleep(60)", "pg_sleep is not allowed"),
        ("SELECT pg_read_file('/etc/passwd')", "not allowed"),
        ("SELECT lo_import('/etc/passwd')", "not allowed"),
        ("SELECT * FROM dblink('host=evil', 'SELECT 1') AS t(i int)", "not allowed"),
        ("SELECT set_config('default_transaction_read_only', 'off', false)", "not allowed"),
        ("SELECT * FROM pg_catalog.pg_shadow", "not part of the ontology"),
        ("SELECT * FROM information_schema.tables", "not part of the ontology"),
        ("SELECT * FROM secrets", "not part of the ontology"),
        ("SELECT * FROM orders", "Qualify table orders"),
        ("SELECT * FROM other.public.orders", "Cross-database"),
        ("SELECT * FROM (", "could not be parsed"),
    ],
)
def test_gate_rejects_everything_else(catalog: Catalog, sql: str, reason: str):
    with pytest.raises(UnsafeSqlError, match=reason):
        inspect_select(sql, dialect="postgres", catalog=catalog)
