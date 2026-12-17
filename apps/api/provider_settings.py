"""Which model providers a tenant uses. A tenant without its own settings uses the process environment."""

import os
import re
from collections.abc import Mapping

from .store import Store, StoreError

ROLES = ("REASONING", "NON_REASONING", "EMBED", "RERANK")
# Everything the engine reads to reach a provider, and nothing else.
MODEL_VARIABLE = re.compile(
    r"^(?:ANCHOR_MODELS_ENABLED"
    r"|(?:REASONING|NON_REASONING|EMBED|RERANK|DEFAULT_MODELS)_(?:API_KEY|ENDPOINT|MODEL)"
    r"|NVIDIA_API_KEY|BASE_URL|MODEL_NAME)$"
)


def settings(store: Store, source_id: str | None = None) -> Mapping[str, str]:
    """The tenant's model settings, or the process environment when it has none."""
    own = store.model_environment(source_id)
    return os.environ if own is None else own


def require_models(models: Mapping[str, str]) -> None:
    if models.get("ANCHOR_MODELS_ENABLED") != "true" or not all(
        models.get(f"{role}_API_KEY") or models.get("DEFAULT_MODELS_API_KEY")
        for role in ROLES
    ):
        raise StoreError(
            503, "models_disabled", "Configure providers and enable models first."
        )
