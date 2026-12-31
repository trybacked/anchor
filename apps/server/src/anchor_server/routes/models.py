"""Model settings of a workspace: connect a provider key and choose the models."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Response
from pydantic import SecretStr

from anchor_engine import ConfigurationError, EngineError, ModelSettings
from anchor_engine import available_models as engine_models

from ..errors import ApiError, from_engine
from ..runtime import Runtime
from ..schemas import AvailableModels, ModelsUpdate, ModelsView, ProviderProbe
from ..store import Store
from .deps import Services, Workspace

router = APIRouter(prefix="/settings/models")


def _unlocked(runtime: Runtime) -> None:
    if not runtime.settings.workspace_models:
        raise ApiError(403, "models_locked", "Model settings are managed by the operator.")


def merge(update: ModelsUpdate, stored: ModelSettings | None) -> ModelSettings:
    """Complete an update with keys the caller chose not to resend.

    A section keeps its stored key when provider and endpoint are unchanged, and
    embeddings reuse the chat key when both use the same provider and endpoint.
    A key is never carried over to a different endpoint.
    """
    data: dict[str, Any] = {}
    for name in ("chat", "embedding"):
        section = getattr(update, name)
        if section is None:
            continue
        values = section.model_dump(exclude_none=True, exclude={"api_key"})
        key = section.api_key.get_secret_value() if section.api_key else None
        candidates = [getattr(stored, name) if stored else None]
        if name == "embedding" and "chat" in data:
            candidates.append(data["chat"])
        for known in candidates:
            if key or known is None:
                continue
            fields = known if isinstance(known, dict) else known.model_dump()
            known_key = fields.get("api_key")
            if isinstance(known_key, SecretStr):
                known_key = known_key.get_secret_value()
            same_endpoint = (fields.get("base_url") or None) == (values.get("base_url") or None)
            if fields.get("provider") == values["provider"] and same_endpoint:
                key = known_key
        data[name] = {**values, "api_key": key}
    try:
        return ModelSettings.parse(data)
    except ConfigurationError as error:
        raise ApiError(422, "invalid_models", str(error)) from None


@router.get("", response_model=ModelsView, summary="Get model settings", tags=["Models"])
def get_models(store: Workspace, runtime: Services) -> dict[str, Any]:
    """The models in effect for this workspace. Keys are never returned."""
    return runtime.resolver.describe(store)


@router.put("", response_model=ModelsView, summary="Set model settings", tags=["Models"])
def set_models(body: ModelsUpdate, store: Workspace, runtime: Services) -> dict[str, Any]:
    """Store this workspace's provider keys and model choice, encrypted at rest.

    From then on the workspace uses only these settings and never the operator's.
    """
    _unlocked(runtime)
    settings = merge(body, runtime.resolver.stored(store))
    if settings.chat is None and settings.embedding is None:
        raise ApiError(422, "invalid_models", "Provide chat or embedding settings.")
    runtime.resolver.check(settings)
    store.tenants.set_models(settings.dump_secret())
    return runtime.resolver.describe(store)


@router.delete("", status_code=204, summary="Reset model settings", tags=["Models"])
def reset_models(store: Workspace, runtime: Services) -> Response:
    """Forget this workspace's settings and return to the server defaults."""
    _unlocked(runtime)
    store.tenants.set_models(None)
    return Response(status_code=204)


@router.get(
    "/available",
    response_model=AvailableModels,
    summary="List the configured provider's models",
    tags=["Models"],
)
def available_models(store: Workspace, runtime: Services) -> dict[str, Any]:
    """Models the configured chat provider offers to the stored key."""
    return list_models(store, runtime)


@router.post(
    "/available",
    response_model=AvailableModels,
    summary="List a provider's models before saving",
    tags=["Models"],
)
def probe_models(body: ProviderProbe, store: Workspace, runtime: Services) -> dict[str, Any]:
    """Check a provider key and list the models it can use. Nothing is stored.

    This is how a setup screen works: take the key, show the models, save the choice.
    Omit ``api_key`` to probe with the key already stored for that provider and endpoint.
    """
    _unlocked(runtime)
    key = body.api_key.get_secret_value() if body.api_key else None
    stored = runtime.resolver.stored(store)
    chat = stored.chat if stored else None
    same_endpoint = chat is not None and (chat.provider, chat.base_url or None) == (
        body.provider,
        body.base_url or None,
    )
    if key is None and chat is not None and chat.api_key is not None and same_endpoint:
        key = chat.api_key.get_secret_value()
    try:
        candidate = ModelSettings.parse(
            {
                "chat": {
                    "provider": body.provider,
                    "model": "unspecified",
                    "api_key": key,
                    "base_url": body.base_url,
                }
            }
        )
        runtime.resolver.check(candidate)
        models = engine_models(
            body.provider, api_key=key, base_url=body.base_url, api_version=body.api_version
        )
    except ConfigurationError as error:
        raise ApiError(422, "invalid_models", str(error)) from None
    except EngineError as error:
        raise from_engine(error) from None
    return {
        "provider": body.provider,
        "models": [{"id": model.id, "name": model.name} for model in models],
    }


def list_models(store: Store, runtime: Runtime) -> dict[str, Any]:
    chat = runtime.resolver.models_for(store).chat
    lister = getattr(chat, "list_models", None)
    if chat is None or lister is None:
        raise ApiError(503, "models_disabled", "Configure a model provider first.")
    try:
        models = lister()
    except EngineError as error:
        raise from_engine(error) from None
    return {
        "provider": chat.provider,
        "models": [{"id": model.id, "name": model.name} for model in models],
    }
