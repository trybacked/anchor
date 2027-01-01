"""The synthetic store used across the test suite, and a scripted model that knows it.

Six tables (customers, products, orders, order_items, payments, refunds) and one
policy document. Net revenue for completed orders after refunds is 140: payments
of 100 and 70 on completed orders, less refunds of 10 and 20 on the first payment.
A query that joins refunds before aggregating them counts the first payment twice,
which is exactly the mistake the ontology exists to prevent.
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from anchor_engine.llm.base import ChatRequest

TABLES = """
CREATE TABLE customers (
    customer_id integer PRIMARY KEY,
    name text NOT NULL,
    country text NOT NULL
);
CREATE TABLE products (
    product_id integer PRIMARY KEY,
    name text NOT NULL,
    unit_price numeric(10,2) NOT NULL
);
CREATE TABLE orders (
    order_id integer PRIMARY KEY,
    customer_id integer NOT NULL REFERENCES customers (customer_id),
    ordered_on date NOT NULL,
    status text NOT NULL
);
CREATE TABLE order_items (
    order_id integer REFERENCES orders (order_id),
    product_id integer REFERENCES products (product_id),
    quantity integer NOT NULL,
    unit_price numeric(10,2) NOT NULL,
    PRIMARY KEY (order_id, product_id)
);
CREATE TABLE payments (
    payment_id integer PRIMARY KEY,
    order_id integer NOT NULL REFERENCES orders (order_id),
    amount numeric(10,2) NOT NULL
);
CREATE TABLE refunds (
    refund_id integer PRIMARY KEY,
    payment_id integer NOT NULL REFERENCES payments (payment_id),
    amount numeric(10,2) NOT NULL
);
"""
ROWS = """
INSERT INTO customers VALUES (1, 'Mira', 'IT'), (2, 'Lin', 'FR'), (3, 'Alex', 'DE');
INSERT INTO products VALUES (1, 'Lamp', 60), (2, 'Tray', 20), (3, 'Clock', 70);
INSERT INTO orders VALUES
    (101, 1, '2026-01-03', 'completed'),
    (102, 2, '2026-01-04', 'completed'),
    (103, 1, '2026-01-05', 'pending'),
    (104, 3, '2026-01-06', 'cancelled');
INSERT INTO order_items VALUES
    (101, 1, 1, 60), (101, 2, 2, 20), (102, 3, 1, 70), (103, 2, 1, 20), (104, 1, 1, 60);
INSERT INTO payments VALUES (1, 101, 100), (2, 102, 70), (3, 103, 20);
INSERT INTO refunds VALUES (1, 1, 10), (2, 1, 20);
"""
NET_REVENUE = 140

POLICY = """\
# Revenue policy

## Glossary

Customer: A person or company that has placed at least one order with the store.

Net revenue is defined as the amount paid on completed orders minus the amount refunded.

## Rules

Only orders with status completed count toward revenue; pending and cancelled orders are excluded.

Each order is placed by exactly one customer.

A churned customer is a customer with no completed order in the last twelve months.
"""


def create_sqlite(path: Path) -> Path:
    database = sqlite3.connect(path)
    database.executescript(TABLES + ROWS)
    database.commit()
    database.close()
    return path


def net_revenue_sql(schema: str) -> str:
    return (
        "SELECT SUM(p.amount - COALESCE(r.amount, 0)) AS value "
        f"FROM {schema}.orders AS o "
        f"JOIN {schema}.payments AS p ON p.order_id = o.order_id "
        "LEFT JOIN (SELECT payment_id, SUM(amount) AS amount "
        f"FROM {schema}.refunds GROUP BY payment_id) AS r ON r.payment_id = p.payment_id "
        "WHERE o.status = 'completed'"
    )


_FINDINGS = {
    "concepts": [
        {
            "name": "Customer",
            "kind": "entity",
            "definition": "A person or company that has placed at least one order.",
            "synonyms": ["Client"],
            "quote": "A person or company that has placed at least one order with the store.",
        },
        {
            "name": "Churned customer",
            "kind": "other",
            "definition": "A customer with no completed order in the last twelve months.",
            "synonyms": [],
            "quote": "A churned customer is a customer with no completed order in the last twelve months.",
        },
    ],
    "relationships": [
        {
            "subject": "Order",
            "predicate": "is placed by",
            "object": "Customer",
            "description": "Every order has exactly one customer.",
            "quote": "Each order is placed by exactly one customer.",
        }
    ],
    "metrics": [
        {
            "name": "Net revenue",
            "synonyms": ["NR"],
            "definition": "Amount paid on completed orders after refunds.",
            "formula": "amount paid on completed orders minus amount refunded",
            "unit": "EUR",
            "quote": "Net revenue is defined as the amount paid on completed orders minus the amount refunded.",
        }
    ],
    "rules": [
        {
            "statement": "Only completed orders count toward revenue.",
            "applies": "always",
            "concepts": ["Order"],
            "quote": "Only orders with status completed count toward revenue",
        }
    ],
}
_FABRICATED = {
    "name": "Loyalty tier",
    "kind": "other",
    "definition": "Invented by the model; the policy never mentions it.",
    "synonyms": [],
    "quote": "Customers are assigned a loyalty tier every quarter.",
}
_NAMES = {
    "customers": ("Customer", "entity", "Someone who buys from the store."),
    "products": ("Product", "entity", "An item the store sells."),
    "orders": ("Order", "event", "A purchase placed by a customer."),
    "order_items": ("Order line", "bridge", "One product within an order."),
    "payments": ("Payment", "event", "Money received for an order."),
    "refunds": ("Refund", "event", "Money returned against a payment."),
}
_COLUMN = re.compile(r"^- (\w+) ", re.MULTILINE)
_RELATIONSHIP = re.compile(r"^- ([\w]+): ", re.MULTILINE)


def store_responder(schema: str = "main", *, broken_metric: bool = False) -> Any:
    """A scripted model for the store. ``schema`` is ``main`` (SQLite) or ``public``."""

    def respond(request: ChatRequest) -> Any:
        prompt = request.prompt
        match request.schema_name:
            case "Domains":
                return {"domains": []}
            case "DocumentFindings":
                # A real model proposes; the pipeline keeps only quotes found in the text.
                found = {
                    key: [item for item in items if item["quote"] in prompt]
                    for key, items in _FINDINGS.items()
                }
                found["concepts"].append(_FABRICATED)
                return found
            case "GlossaryGroups":
                return {"groups": []}
            case "TableSemantics":
                table = re.search(rf"### {schema}\.(\w+)", prompt)
                assert table, prompt[:200]
                name, kind, description = _NAMES[table[1]]
                columns = _COLUMN.findall(prompt.split("\n\nGlossary")[0])
                return {
                    "name": name,
                    "kind": kind,
                    "description": description,
                    "synonyms": ["Purchase"] if table[1] == "orders" else [],
                    "attributes": [
                        {
                            "column": column,
                            "name": column.replace("_", " ").capitalize(),
                            "description": f"The {column.replace('_', ' ')} of the {name.lower()}.",
                            "role": "measure" if column in ("amount", "quantity") else "other",
                            "unit": "EUR" if column == "amount" else "",
                        }
                        for column in columns
                    ],
                    "concepts": ["Customer"] if table[1] == "customers" else [],
                }
            case "RelationshipTexts":
                listing = prompt.split("Relationships:\n", 1)[1].split("\n\n")[0]
                return {
                    "relationships": [
                        {"id": i, "name": "relates to", "description": f"Described {i}."}
                        for i in _RELATIONSHIP.findall(listing)
                    ]
                }
            case "MetricProposals":
                metrics = [
                    {
                        "name": "Net revenue",
                        "description": "Paid on completed orders after refunds.",
                        "term": "payment",
                        "sql": net_revenue_sql(schema)
                        if not broken_metric
                        else net_revenue_sql(schema).replace("p.amount", "p.total"),
                        "unit": "EUR",
                        "document_metric": "Net revenue",
                    },
                    {
                        "name": "Order count",
                        "description": "Number of orders.",
                        "term": "order",
                        "sql": f"SELECT COUNT(*) AS value FROM {schema}.orders",
                        "unit": "",
                        "document_metric": "",
                    },
                    {
                        "name": "Dangerous",
                        "description": "Must never be published.",
                        "term": "",
                        "sql": f"DELETE FROM {schema}.orders",
                        "unit": "",
                        "document_metric": "",
                    },
                ]
                return {"metrics": metrics}
            case "SqlRepair":
                if "DELETE" in prompt.split("Rejected SQL:")[1]:
                    return {"sql": f"DROP TABLE {schema}.orders"}
                return {"sql": net_revenue_sql(schema)}
            case "AskPlan":
                question = prompt.rsplit("Question: ", 1)[1].split("\n")[0].lower()
                if 'action must be "answer"' in request.system:
                    return {
                        "action": "answer",
                        "sql": "",
                        "answer": "Net revenue is the amount paid on completed orders minus refunds.",
                        "terms": ["payment"],
                    }
                if "net revenue" in question and "previous query was rejected" not in prompt:
                    wrong = "broken" in question
                    return {
                        "action": "sql",
                        "sql": net_revenue_sql(schema).replace("p.amount", "p.total")
                        if wrong
                        else net_revenue_sql(schema),
                        "answer": "",
                        "terms": ["payment", "refund", "nonexistent"],
                    }
                if "net revenue" in question:
                    return {
                        "action": "sql",
                        "sql": net_revenue_sql(schema),
                        "answer": "",
                        "terms": [],
                    }
                if "delete" in question:
                    return {
                        "action": "sql",
                        "sql": f"DELETE FROM {schema}.orders",
                        "answer": "",
                        "terms": [],
                    }
                return {
                    "action": "answer",
                    "sql": "",
                    "answer": "A customer is a person or company that has placed an order.",
                    "terms": ["customer"],
                }
            case "AskAnswer":
                rows = prompt.split("column names):\n", 1)[1].splitlines()
                value = json.loads(rows[1])[0] if len(rows) > 1 else None
                return {"answer": f"Net revenue is {value} EUR."}
        raise AssertionError(f"Unexpected request: {request.schema_name}")

    return respond


def make_pdf(pages: list[list[str]]) -> bytes:
    """A minimal text PDF with one content stream per page, for parser tests."""

    def escape(text: str) -> str:
        return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    objects: list[bytes] = [b"", b"", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for lines in pages:
        text = " ".join(f"({escape(line)}) Tj T*" for line in lines)
        stream = f"BT /F1 11 Tf 56 760 Td 14 TL {text} ET".encode("latin-1")
        page_number = len(objects) + 1
        kids.append(f"{page_number} 0 R")
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {page_number + 1} 0 R >>".encode()
        )
        objects.append(
            b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream"
        )
    objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>".encode()
    output = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(output))
        output += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(output)
    output += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    output += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    output += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return bytes(output)
