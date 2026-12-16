"""Offline tests for the private NVIDIA process boundary."""

import ast
import json
import os
import subprocess
import unittest
from pathlib import Path
from types import SimpleNamespace as Node
from unittest.mock import Mock, patch

from engine.nvidia import adapter

PIN = "48dd4938aacaa8d8a80b87399cb5247abed94058"


def document():
    table = Node(id="t", name="orders", columns=[Node(id="c", name="id")], pk=["id"])
    schema = Node(id="s", name="shop", database_name="store", tables=[table])
    database = Node(id="d", dialect="postgres", schemas=[schema])
    term = Node(
        id="term",
        name="Order",
        generation_status="generated",
        represents=["t"],
        columns_attributes=[Node(id="attr", column_id="c")],
    )
    return Node(
        data_layer=Node(databases=[database], foreign_keys=[], joins=[]),
        semantic_layer=Node(
            terms=[term],
            semantic_fks=[],
            sql_attributes=Node(manual=[], table=[], sql=[], bridge_table=[]),
            custom_analyses=[],
        ),
    )


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.model = document()
        self.native = "# Original UTF-8: città\ndata_layer: {}\n"
        self.connector = Mock(database_name="store", dialect="postgres")
        self.connector.get_tables.return_value.itertuples.return_value = [
            Node(table_schema="shop", table_name="orders"),
        ]
        self.api = Mock()
        self.api.get_connectors.return_value = [self.connector]
        self.api.fetch_databases.return_value = [{"id": "d", "name": "store"}]
        self.api.run_semantic_compilation.return_value = 1
        self.api.is_cancelled.return_value = False
        self.api.fetch_fallback_term_names_for_database.return_value = []
        self.api.export_model.return_value = self.native
        self.api.AutoOntologyModelDocument.model_validate.return_value = self.model
        self.vectors = {
            "Table": {"t": [1]},
            "Column": {"c": [1]},
            "Term": {"term": [1]},
            "ColumnAttribute": {"attr": [1]},
        }
        for store in (self.api.get_data_vdb(), self.api.get_semantic_vdb()):
            store.fetch_rows_for_diff.side_effect = lambda db, labels: self.vectors[
                labels[0]
            ]
        self.enterContext(patch.object(adapter, "import_module", return_value=self.api))

    def test_scoped_native_export_and_stage_order(self):
        stages = []
        self.api.run_ingest.side_effect = lambda c: stages.append(c)
        self.api.run_semantic_compilation.side_effect = lambda db: (
            stages.append(db) or 1
        )
        self.assertEqual(adapter.build(stages.append), self.native.encode())
        self.assertEqual(stages, [self.connector, "compiling", "store", "validating"])
        self.api.ExportRequest.assert_called_once_with(databases=["d"])
        self.api.export_model.assert_called_once_with(
            self.api.ExportRequest.return_value
        )
        self.api.safe_load.assert_called_once_with(self.native)
        self.api.close_retrievers.assert_called_once()

    def test_rejects_partial_build_before_export(self):
        for operation, result in [
            ("run_semantic_compilation", 0),
            ("is_cancelled", True),
            ("fetch_fallback_term_names_for_database", ["Order"]),
            ("fetch_databases", []),
            ("get_connectors", [self.connector, self.connector]),
        ]:
            with (
                self.subTest(operation),
                patch.object(self.api, operation, return_value=result),
            ):
                with self.assertRaises(RuntimeError):
                    adapter.build(Mock())
                self.api.export_model.assert_not_called()

    def test_rejects_missing_semantic_vectors(self):
        for label in self.vectors:
            with (
                self.subTest(label),
                patch.dict(self.vectors, {label: {}}),
                self.assertRaises(RuntimeError),
            ):
                adapter.build(Mock())

    def test_rejects_bad_coverage_references_and_provenance(self):
        for field, value in [
            ("represents", []),
            ("represents", ["t", "outside"]),
            ("generation_status", "fallback"),
            ("columns_attributes", [Node(id="a", column_id="outside")]),
        ]:
            with self.subTest(field=field, value=value):
                term = self.model.semantic_layer.terms[0]
                with patch.object(term, field, value), self.assertRaises(RuntimeError):
                    adapter.build(Mock())
        self.model.data_layer.databases[0].schemas[0].name = "other"
        with self.assertRaises(RuntimeError):
            adapter.build(Mock())

    def test_ask_only_emits_public_fields(self):
        encoded = ['[{"count": 5}]']
        self.api.rows_from_result.side_effect = lambda items: json.loads(items[0])
        self.api.stream_agent_response.return_value = [
            {"type": "step", "phase": "start", "node": "react_sql_agent"},
            {"type": "step", "phase": "end", "thought": "private"},
            {"type": "step", "phase": "start", "node": "private"},
            {"type": "sql", "sql": "private"},
            {
                "type": "result",
                "answer": {
                    "response": "Five.",
                    "sql_code": "SELECT 5",
                    "thoughts": "private",
                    "sql_response_from_db": encoded,
                },
            },
        ]
        self.assertEqual(
            list(adapter.ask("How many?")),
            [
                {"type": "progress", "stage": "searching"},
                {
                    "type": "result",
                    "answer": "Five.",
                    "sql": "SELECT 5",
                    "rows": [{"count": 5}],
                    "terms": [],
                    "sources": [],
                    "metadata": {},
                },
            ],
        )
        payload = self.api.stream_agent_response.call_args.args[0]
        self.assertEqual(payload["connectors"], [self.connector])
        self.assertEqual(payload["target_db"], "store")
        self.assertFalse(payload["conversation"])

    def test_no_partial_answers_or_internal_errors(self):
        for events in [
            [],
            [{"type": "error", "message": "private", "partial_answer": {}}],
        ]:
            self.api.stream_agent_response.return_value = events
            with self.assertRaisesRegex(
                RuntimeError, "^Agent did not produce a valid answer$"
            ):
                list(adapter.ask("Question"))

    def test_semantic_search_is_scoped_ranked_and_deduplicated(self):
        self.api.search_semantic_index.return_value = [
            {"id": x} for x in ["b", "b", "a"]
        ]
        self.assertEqual(adapter.search("Orders", 3), ["b", "a"])
        self.api.search_semantic_index.assert_called_once_with(
            self.api.get_semantic_objects_retriever.return_value,
            "Orders",
            label_filter=["Term"],
            per_label_k=3,
            database_name="store",
        )


class SourceContractTests(unittest.TestCase):
    def test_image_pin(self):
        dockerfile = (
            Path(adapter.__file__).with_name("Dockerfile").read_text(encoding="utf-8")
        )
        self.assertIn(f"revision={PIN}", dockerfile)

    @unittest.skipUnless(os.getenv("AO_SOURCE"), "Set AO_SOURCE to the pinned checkout")
    def test_revision_and_bound_library_methods(self):
        root = Path(os.environ["AO_SOURCE"])
        revision = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=root, text=True
        )
        self.assertEqual(revision.strip(), PIN)
        for module, function in [
            ("ingestion_service/ingest", "run_ingest"),
            ("semantic/compile", "run_semantic_compilation"),
            ("server/model_interchange/service", "export_model"),
            ("retrieval/text_to_sql/main", "stream_agent_response"),
            ("retrieval/text_to_sql/react/answer_synthesis", "rows_from_result"),
            ("retrieval/data_access/semantic_search", "search_semantic_index"),
            ("utils/retriever", "get_semantic_objects_retriever"),
            ("vdb/postgres", "fetch_rows_for_diff"),
        ]:
            source = (root / "auto_ontology" / f"{module}.py").read_text(
                encoding="utf-8"
            )
            methods = {
                n.name
                for n in ast.walk(ast.parse(source))
                if isinstance(n, ast.FunctionDef)
            }
            self.assertIn(function, methods)
