"""A small embedding model that comes with a package and runs offline.

It is far weaker than the models of the large providers. Mem0 and Anchor both use it, so it
favors neither, but both would find more with a better one.
"""

from __future__ import annotations

import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any

MODEL = "word-llama-l2-supercat-256"
DIMENSIONS = 256


class LocalEmbedder:
    # Vectors stored in an ontology carry the name of the provider that made them.
    provider = "openai-compatible"
    model = MODEL

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._model: Any = None

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        with self._lock:
            if self._model is None:
                import wordllama

                bundled = Path(wordllama.__file__).parent
                self._model = wordllama.WordLlama.load(cache_dir=bundled, disable_download=True)
            vectors = self._model.embed([text or " " for text in texts], norm=True)
        return [[float(value) for value in vector] for vector in vectors]
