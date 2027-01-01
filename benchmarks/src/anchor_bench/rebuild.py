"""Build a published ontology again, from the same documents and the recorded replies.

No key and no network: every request the engine makes must be one that was made before. If
the engine, a document or the schema changes, a request changes, and the build says so.
"""

from __future__ import annotations

import gzip

from psycopg.conninfo import conninfo_to_dict

from anchor_engine import (
    BuildOptions,
    BuildResult,
    Document,
    ModelSettings,
    Ontology,
    PostgresSource,
    build,
    from_yaml,
)

from .bench import Bench
from .embedding import DIMENSIONS, MODEL
from .provider import Provider, recorded
from .sessions import documents_of
from .tools import ONTOLOGIES


def rebuild(bench: Bench, name: str) -> BuildResult:
    """The ontology of one company, or of the group, as the engine of this repository builds it."""
    parts = conninfo_to_dict(bench.address(name))
    address = "postgresql://{user}:{password}@{host}:{port}/{dbname}".format(**parts)
    with Provider(recorded(ONTOLOGIES / f"{name}.replies.json.gz")) as provider:
        shared = {
            "provider": "openai-compatible",
            "base_url": provider.url,
            "api_key": provider.key,
        }
        models = ModelSettings.parse(
            {
                "chat": {**shared, "model": "bench-model"},
                "embedding": {**shared, "model": MODEL, "dimensions": DIMENSIONS},
            }
        ).build()
        return build(
            database=PostgresSource(address),
            documents=[
                Document(name=label, data=path.read_bytes(), media_type="text/markdown")
                for label, path in documents_of(name)
            ],
            chat=models.chat,
            embedder=models.embedder,
            options=BuildOptions(mode="llm", concurrency=8),
        )


def stored(name: str) -> Ontology:
    return from_yaml(gzip.decompress((ONTOLOGIES / f"{name}.yaml.gz").read_bytes()))


def same(result: BuildResult, name: str) -> bool:
    """Whether a build gives the stored ontology. Only its date may differ."""
    known = stored(name)
    return result.ontology.model_copy(update={"generated_at": known.generated_at}) == known


def save(result: BuildResult, name: str) -> None:
    (ONTOLOGIES / f"{name}.yaml.gz").write_bytes(gzip.compress(result.document, mtime=0))
