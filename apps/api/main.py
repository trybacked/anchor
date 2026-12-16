import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Thread
from typing import Annotated
from uuid import uuid4

import uvicorn
from fastapi import APIRouter, Depends, FastAPI, Header, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg.conninfo import make_conninfo
from starlette.exceptions import HTTPException

from . import source
from .engine import Engine, require_models
from .models import Build, BuildRequest, Connect, Failure, Page, Source
from .ontology import ontology_router, page
from .store import Store, StoreError


def create_app(store: Store, key: str, engine: Engine, *, worker=True):
    if not key.startswith("anchor_") or len(key) < 32:
        raise RuntimeError("Missing workspace key")

    @asynccontextmanager
    async def lifespan(app):
        store.migrate()
        if worker:
            thread = Thread(target=engine.serve, daemon=True)
            thread.start()
        try:
            yield
        finally:
            if worker:
                engine.stop.set()
                thread.join(timeout=5)

    app = FastAPI(title="Anchor", version="1.0.0", lifespan=lifespan, redoc_url=None)

    def failure(request, status, code, message):
        return JSONResponse(
            {
                "error": {
                    "code": code,
                    "message": message,
                    "request_id": request.state.id,
                }
            },
            status_code=status,
            headers={"WWW-Authenticate": "Bearer"} if status == 401 else None,
        )

    @app.middleware("http")
    async def protect(request: Request, call_next):
        request.state.id = uuid4().hex
        try:
            result = await call_next(request)
        except Exception:  # noqa: BLE001 - never reflect driver or model diagnostics
            result = failure(request, 500, "internal_error", "Operation failed.")
        result.headers["X-Request-ID"] = request.state.id
        result.headers["Cache-Control"] = "no-store"
        return result

    @app.exception_handler(StoreError)
    async def operational(request, exc):
        return failure(request, exc.status, exc.code, str(exc))

    @app.exception_handler(source.SourceError)
    async def invalid_source(request, exc):
        return failure(request, 422, "invalid_source", str(exc))

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return failure(
            request,
            422,
            "invalid_request",
            "Invalid input. See /docs for the request schema.",
        )

    @app.exception_handler(HTTPException)
    async def http(request, exc):
        return failure(request, exc.status_code, "http_error", "Request rejected.")

    def authorize(
        credentials: Annotated[
            HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
        ],
    ):
        if not credentials or not secrets.compare_digest(
            credentials.credentials.encode(), key.encode()
        ):
            raise StoreError(401, "unauthorized", "Provide a valid workspace key.")

    @app.get("/v1/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    api = APIRouter(
        prefix="/v1",
        dependencies=[Depends(authorize)],
        responses={
            s: {"model": Failure} for s in (401, 404, 409, 422, 429, 500, 502, 503, 504)
        },
    )

    @api.get("/readiness")
    def readiness() -> dict[str, bool | str | None]:
        current = store.current()
        return {"ready": bool(current), "build_id": current["id"] if current else None}

    @api.post("/sources", status_code=201, response_model=Source)
    def connect(body: Connect):
        return store.connect(source.validate(body.url.get_secret_value()), single=True)

    @api.get("/sources", response_model=Page[Source])
    def sources(skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100)):
        return page(store.sources(), skip, limit)

    @api.get("/sources/{id}", response_model=Source)
    def get_source(id: str):
        return store.source(id)

    @api.delete("/sources/{id}", status_code=204)
    def remove(id: str):
        store.remove(id)
        return Response(status_code=204)

    @api.post("/builds", status_code=202, response_model=Build)
    def build(body: BuildRequest, idempotency_key: str | None = Header(None)):
        require_models()
        return store.enqueue(body.source_id, idempotency_key)

    @api.get("/builds/{id}", response_model=Build)
    def status(id: str):
        return store.job(id)

    @api.delete("/builds/{id}", response_model=Build)
    def cancel(id: str):
        return store.cancel(id)

    api.include_router(ontology_router(store, engine))
    app.include_router(api)
    return app


def application():
    root = Path("/run/anchor")
    dsn = make_conninfo(
        host=os.environ["POSTGRES_HOST"],
        port=os.environ["POSTGRES_PORT"],
        user=os.environ["POSTGRES_USER"],
        dbname=os.environ["POSTGRES_DB"],
        password=(root / "db_password").read_text().strip(),
        connect_timeout=5,
    )
    store = Store(dsn, (root / "encryption_key").read_bytes().strip())
    return create_app(store, (root / "api_key").read_text().strip(), Engine(store, dsn))


if __name__ == "__main__":
    uvicorn.run(
        application(), host="0.0.0.0", port=8000, access_log=False, proxy_headers=False
    )
