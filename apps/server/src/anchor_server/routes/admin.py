"""Tenant lifecycle for the operator. Not part of the public contract."""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field

from ..auth import same_secret
from ..errors import ApiError
from ..runtime import Runtime
from ..schemas import ModelsUpdate
from .models import merge

Endpoint = Annotated[str, Field(pattern=r"^[A-Za-z0-9.\-]{1,253}:[1-9][0-9]{0,4}$")]


class Tenant(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Supplying the id makes creation repeatable for the same tenant.
    id: UUID | None = None
    name: Annotated[str, Field(min_length=1, max_length=100)]
    # Exact host:port endpoints. Empty means the tenant cannot register any source.
    allowed_sources: list[Endpoint] = []
    # Provider settings for this tenant. Omitted leaves them unchanged.
    models: ModelsUpdate | None = None


class Allowlist(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allowed_sources: list[Endpoint]


def admin_router(runtime: Runtime, admin_key: str) -> APIRouter:
    if len(admin_key) < 32:
        raise RuntimeError("ANCHOR_ADMIN_KEY must be at least 32 characters.")
    system = runtime.system

    def administrator(
        credentials: Annotated[
            HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
        ],
    ) -> None:
        if not credentials or not same_secret(credentials.credentials, admin_key):
            raise ApiError(401, "unauthorized", "Provide a valid administrator key.")

    router = APIRouter(
        prefix="/v1/admin", dependencies=[Depends(administrator)], include_in_schema=False
    )

    def store_models(tenant: str, update: ModelsUpdate) -> None:
        scoped = system.scoped(UUID(tenant))
        # The operator chooses endpoints deliberately, so no allowlist applies here.
        settings = merge(update, runtime.resolver.stored(scoped))
        scoped.tenants.set_models(settings.dump_secret())

    @router.post("/tenants", status_code=201)
    def create(body: Tenant) -> dict[str, Any]:
        tenant = system.tenants.create(body.name, body.allowed_sources, body.id)
        if body.models is not None:
            store_models(tenant["id"], body.models)
        return tenant

    @router.put("/tenants/{id}/models", status_code=204)
    def configure(id: UUID, body: ModelsUpdate) -> Response:
        store_models(str(id), body)
        return Response(status_code=204)

    @router.delete("/tenants/{id}/models", status_code=204)
    def reset(id: UUID) -> Response:
        """Return the tenant to the operator's default models."""
        system.scoped(id).tenants.set_models(None)
        return Response(status_code=204)

    @router.put("/tenants/{id}/allowed-sources", status_code=204)
    def allow(id: str, body: Allowlist) -> Response:
        system.tenants.set_allowed_sources(id, body.allowed_sources)
        return Response(status_code=204)

    @router.post("/tenants/{id}/key")
    def rotate(id: str) -> dict[str, str]:
        return {"api_key": system.tenants.rotate_key(id)}

    @router.delete("/tenants/{id}", status_code=204)
    def delete(id: str) -> Response:
        system.tenants.delete(id)
        return Response(status_code=204)

    return router
