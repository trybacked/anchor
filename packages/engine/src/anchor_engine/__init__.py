"""Anchor engine: build, search and query business ontologies.

The engine turns a database, a set of documents or both into one ontology
document, using the chat model you choose (OpenAI, Anthropic or any
OpenAI-compatible endpoint) or no model at all.

    from anchor_engine import Document, ModelSettings, build, connect

    models = ModelSettings.from_env(os.environ).build()
    result = build(
        database=connect("sqlite:///shop.db"),
        documents=[Document.from_path("revenue-policy.pdf")],
        chat=models.chat,
        embedder=models.embedder,
    )
    Path("ontology.yaml").write_bytes(result.document)
"""

from ._version import __version__
from .ask import Answer, AskOptions, Progress, answer, ask
from .documents import Document, DocumentLimits
from .errors import (
    CancelledError,
    ConfigurationError,
    DeadlineExceeded,
    DocumentError,
    EngineError,
    ModelError,
    ModelsNotConfigured,
    OntologyError,
    SourceError,
    UnsafeSqlError,
)
from .llm import Models, ModelSettings, available_models
from .ontology import Ontology, from_yaml, to_yaml
from .pipeline import BuildOptions, BuildResult, build
from .retrieval import (
    Context,
    Embeddings,
    Overview,
    Passage,
    SearchIndex,
    look_up,
    overview,
)
from .sources import DataSource, PostgresSource, ProfileOptions, SqliteSource, connect

__all__ = [
    "Answer",
    "AskOptions",
    "BuildOptions",
    "BuildResult",
    "CancelledError",
    "ConfigurationError",
    "Context",
    "DataSource",
    "DeadlineExceeded",
    "Document",
    "DocumentError",
    "DocumentLimits",
    "Embeddings",
    "EngineError",
    "ModelError",
    "ModelSettings",
    "Models",
    "ModelsNotConfigured",
    "Ontology",
    "OntologyError",
    "Overview",
    "Passage",
    "PostgresSource",
    "ProfileOptions",
    "Progress",
    "SearchIndex",
    "SourceError",
    "SqliteSource",
    "UnsafeSqlError",
    "__version__",
    "answer",
    "ask",
    "available_models",
    "build",
    "connect",
    "from_yaml",
    "look_up",
    "overview",
    "to_yaml",
]
