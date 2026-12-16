"""Provider-free contract check for the dedicated synthetic store only."""

import yaml
from auto_ontology.catalog.ingest import ingest_catalog
from auto_ontology.dal.schema_version import require_current_schema
from auto_ontology.server.model_interchange.schemas import ExportRequest
from auto_ontology.server.model_interchange.service import export_model

from .adapter import _connector, _database


def main():
    require_current_schema()
    connector = _connector()
    assert connector.database_name == "anchor_demo"
    ingest_catalog(connector)
    database = _database("anchor_demo")
    native = export_model(ExportRequest(databases=[str(database["id"])]))
    data = yaml.safe_load(native)["data_layer"]
    (source,) = data["databases"]
    tables = [t for s in source["schemas"] for t in s["tables"]]
    assert len(tables) == 6 and len(data["foreign_keys"]) == 5
    assert source["dialect"] == "postgres"
    assert all(set(t["pk"]) <= {c["name"] for c in t["columns"]} for t in tables)


if __name__ == "__main__":
    main()
