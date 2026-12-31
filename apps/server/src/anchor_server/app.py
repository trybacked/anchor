"""The ASGI application: routes, authentication, error envelope and lifecycle."""

from __future__ import annotations

import os
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import APIRouter, Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from anchor_engine import EngineError

from . import source_admission
from .auth import MultiTenant, SingleTenant, Tenancy
from .contract import VERSION, describe
from .errors import ApiError, from_engine
from .routes import models, ontology, resources
from .routes.admin import admin_router
from .routes.deps import workspace
from .runtime import Runtime
from .schemas import Failure, Health
from .settings import Settings
from .store import Store
from .worker import Worker

_DOCUMENTED_ERRORS = (400, 401, 402, 403, 404, 409, 413, 422, 429, 500, 502, 503, 504)


def create_app(
    runtime: Runtime,
    *,
    tenancy: Tenancy | None = None,
    worker: bool = True,
) -> FastAPI:
    """Build the application around a runtime.

    ``worker=False`` serves the API only, for replicas that leave builds to
    dedicated ``anchor-server worker`` processes, and for tests.
    """
    settings = runtime.settings
    tenancy = tenancy or (
        MultiTenant(runtime.store)
        if settings.multi_tenant
        else SingleTenant(runtime.store, settings.api_key or "")
    )
    builder = Worker(runtime)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        runtime.store.migrate()
        if worker:
            builder.start()
        try:
            yield
        finally:
            runtime.stop.set()
            builder.join(timeout=max(1, settings.shutdown // 3))

    app = FastAPI(title="Anchor", version=VERSION, lifespan=lifespan, redoc_url=None)
    app.state.runtime = runtime
    app.state.tenancy = tenancy

    def failure(request: Request, status: int, code: str, message: str) -> JSONResponse:
        return JSONResponse(
            {"error": {"code": code, "message": message, "request_id": request.state.id}},
            status_code=status,
            headers={"WWW-Authenticate": "Bearer"} if status == 401 else None,
        )

    @app.middleware("http")
    async def protect(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request.state.id = "req_" + uuid4().hex
        started = time.monotonic()
        try:
            response = await call_next(request)
        except Exception:  # noqa: BLE001 - last line of defence: answer 500 without details
            response = failure(request, 500, "internal_error", "Operation failed.")
        response.headers["X-Request-ID"] = request.state.id
        response.headers["X-Anchor-Version"] = VERSION
        response.headers["Cache-Control"] = "no-store"
        # Log the registered operation only: never the raw path, query, headers or body.
        route = request.scope.get("route")
        runtime.log(
            event="http.response",
            request_id=request.state.id,
            operation=route.name if route else "unmatched",
            http_status=response.status_code,
            time_to_headers_ms=int((time.monotonic() - started) * 1000),
        )
        return response

    @app.exception_handler(ApiError)
    async def api_error(request: Request, error: ApiError) -> JSONResponse:
        return failure(request, error.status, error.code, str(error))

    @app.exception_handler(EngineError)
    async def engine_error(request: Request, error: EngineError) -> JSONResponse:
        public = from_engine(error)
        return failure(request, public.status, public.code, str(public))

    @app.exception_handler(source_admission.SourceError)
    async def invalid_source(request: Request, error: source_admission.SourceError) -> JSONResponse:
        return failure(request, 422, "invalid_source", str(error))

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, error: RequestValidationError) -> JSONResponse:
        # Validation details can echo the request body, including secrets. Never return them.
        return failure(
            request, 422, "invalid_request", "Invalid input. See /docs for the request schema."
        )

    @app.exception_handler(HTTPException)
    async def http(request: Request, error: HTTPException) -> JSONResponse:
        return failure(request, error.status_code, "http_error", "Request rejected.")

    @app.get("/v1/health", summary="Check that the process is alive", tags=["Service"])
    def health() -> Health:
        """Process liveness. Anonymous, and says nothing about readiness."""
        return Health()

    api = APIRouter(
        prefix="/v1",
        dependencies=[Depends(workspace)],
        responses={status: {"model": Failure} for status in _DOCUMENTED_ERRORS},
    )
    api.include_router(resources.router)
    api.include_router(ontology.router)
    api.include_router(models.router)
    app.include_router(api)
    if settings.admin_key:
        app.include_router(admin_router(runtime, settings.admin_key))
    describe(app)
    return app


def application(env: Mapping[str, str] | None = None) -> FastAPI:
    """The application configured from the environment. Opens no connection yet."""
    env = os.environ if env is None else env
    settings = Settings.from_env(env)
    store = Store(
        settings.dsn, settings.encryption_key, role=settings.app_role, pool_size=settings.pool_size
    )
    return create_app(Runtime(settings, store, env))
