"""Dependencies shared by every route: the caller's workspace and process services."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import Depends, Query, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from ..errors import ApiError
from ..runtime import Runtime
from ..store import Store

_bearer = HTTPBearer(auto_error=False)


def workspace(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Store:
    """The store of the tenant that owns the presented key.

    Exactly one ``Authorization`` header is accepted, so a proxy that appends its
    own header can never be confused with the caller's.
    """
    store = (
        request.app.state.tenancy.resolve(credentials.credentials)
        if credentials and len(request.headers.getlist("authorization")) == 1
        else None
    )
    if store is None:
        raise ApiError(401, "unauthorized", "Provide a valid workspace key.")
    return store  # type: ignore[no-any-return]


def services(request: Request) -> Runtime:
    return request.app.state.runtime  # type: ignore[no-any-return]


Workspace = Annotated[Store, Depends(workspace)]
Services = Annotated[Runtime, Depends(services)]
Skip = Annotated[int, Query(ge=0)]
Limit = Annotated[int, Query(ge=1, le=100)]


def page(items: list[Any], skip: int, limit: int) -> dict[str, Any]:
    return {"items": items[skip : skip + limit], "skip": skip, "limit": limit, "total": len(items)}
