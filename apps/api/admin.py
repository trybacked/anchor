"""Tenant lifecycle for the operator. Not part of the public contract."""

import secrets
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field

from .provider_settings import MODEL_VARIABLE
from .store import Store, StoreError

Endpoint = Annotated[str, Field(pattern=r"^[A-Za-z0-9.\-]{1,253}:[1-9][0-9]{0,4}$")]
# Only the variables the engine reads to reach a provider can be set per tenant.
SourceLimit = Annotated[int, Field(ge=1, le=100)]
ModelSettings = dict[
    Annotated[str, Field(pattern=MODEL_VARIABLE.pattern)],
    Annotated[str, Field(max_length=2048)],
]


class Tenant(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Supplying the id makes creation repeatable for the same tenant.
    id: UUID | None = None
    name: Annotated[str, Field(min_length=1, max_length=100)]
    # Exact host:port endpoints. Empty means the tenant cannot register any source.
    allowed_sources: list[Endpoint] = []
    # Provider settings for this tenant. Omitted leaves them unchanged.
    models: ModelSettings | None = None
    # Sources the tenant may keep connected. Omitted leaves it unchanged (1 for a new tenant).
    max_sources: SourceLimit | None = None


class Limit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_sources: SourceLimit


class Allowlist(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allowed_sources: list[Endpoint]


def admin_router(store: Store, admin_key: str) -> APIRouter:
    if len(admin_key) < 32:
        raise RuntimeError("ANCHOR_ADMIN_KEY must be at least 32 characters.")
    system = store.system()

    def administrator(
        credentials: Annotated[
            HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
        ],
    ):
        if not credentials or not secrets.compare_digest(
            credentials.credentials.encode(), admin_key.encode()
        ):
            raise StoreError(401, "unauthorized", "Provide a valid administrator key.")

    router = APIRouter(
        prefix="/v1/admin",
        dependencies=[Depends(administrator)],
        include_in_schema=False,
    )

    @router.post("/tenants", status_code=201)
    def create(body: Tenant):
        tenant = system.create_tenant(
            body.name, body.allowed_sources, body.id, body.max_sources
        )
        if body.models is not None:
            system.set_models(tenant["id"], body.models)
        return tenant

    @router.put("/tenants/{id}/models", status_code=204)
    def configure(id: str, body: ModelSettings):
        system.set_models(id, body)
        return Response(status_code=204)

    @router.put("/tenants/{id}/allowed-sources", status_code=204)
    def allow(id: str, body: Allowlist):
        system.set_allowed_sources(id, body.allowed_sources)
        return Response(status_code=204)

    @router.put("/tenants/{id}/max-sources", status_code=204)
    def limit(id: str, body: Limit):
        system.set_max_sources(id, body.max_sources)
        return Response(status_code=204)

    @router.post("/tenants/{id}/key")
    def rotate(id: str):
        return {"api_key": system.rotate_tenant_key(id)}

    @router.delete("/tenants/{id}", status_code=204)
    def delete(id: str):
        system.delete_tenant(id)
        return Response(status_code=204)

    return router
