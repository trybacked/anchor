"""Sources, documents and builds: what a workspace owns and what it builds from them."""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import Annotated

from fastapi import APIRouter, Header, Query, Request, Response
from starlette.concurrency import run_in_threadpool

from anchor_engine import Document as EngineDocument
from anchor_engine import DocumentError, DocumentLimits
from anchor_engine.documents import guess_media_type, parse

from .. import source_admission
from ..errors import ApiError
from ..schemas import Build, BuildRequest, Connect, Document, Page, Source
from .deps import Limit, Services, Skip, Workspace, page

router = APIRouter()


# --- Sources -----------------------------------------------------------------


@router.post(
    "/sources",
    status_code=201,
    response_model=Source,
    summary="Register a source",
    tags=["Sources"],
)
def connect(body: Connect, store: Workspace) -> dict[str, object]:
    """Register a read-only PostgreSQL source after checking its grants."""
    checked = source_admission.validate(
        body.url.get_secret_value(), store.tenants.allowed_sources()
    )
    return store.sources.add(checked, single=True)


@router.get("/sources", response_model=Page[Source], summary="List sources", tags=["Sources"])
def sources(store: Workspace, skip: Skip = 0, limit: Limit = 50) -> dict[str, object]:
    return page(store.sources.list(), skip, limit)


@router.get("/sources/{id}", response_model=Source, summary="Get a source", tags=["Sources"])
def get_source(id: str, store: Workspace) -> dict[str, object]:
    return store.sources.get(id)


@router.delete("/sources/{id}", status_code=204, summary="Delete a source", tags=["Sources"])
def remove_source(id: str, store: Workspace) -> Response:
    """Delete a source with its builds and exports. The source database is untouched."""
    store.sources.remove(id)
    return Response(status_code=204)


# --- Documents ---------------------------------------------------------------


def _file_name(raw: str) -> str:
    name = PurePosixPath(raw.replace("\\", "/")).name.strip()
    if not name or name in (".", "..") or len(name) > 200 or any(ord(c) < 32 for c in name):
        raise ApiError(422, "invalid_request", "Provide a valid file name.")
    return name


@router.post(
    "/documents",
    summary="Upload a document",
    tags=["Documents"],
    status_code=201,
    response_model=Document,
    openapi_extra={
        "requestBody": {
            "required": True,
            "description": "The raw file bytes. Not multipart.",
            "content": {
                "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
            },
        }
    },
)
async def upload_document(
    request: Request,
    store: Workspace,
    runtime: Services,
    name: Annotated[
        str,
        Query(
            description="File name. Its extension selects the parser; Content-Type is a fallback."
        ),
    ],
) -> dict[str, object]:
    """Upload a document to learn from: PDF, Word, PowerPoint, Excel, HTML, Markdown or text.

    The file is parsed immediately, so an unreadable document is rejected here and
    not in the middle of a build. Uploading the same bytes again returns the
    existing document.
    """
    file_name = _file_name(name)
    limit = runtime.settings.max_document_bytes
    declared = request.headers.get("content-length", "")
    if declared.isdecimal() and int(declared) > limit:
        raise ApiError(413, "document_too_large", "The document exceeds the size limit.")
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > limit:
            raise ApiError(413, "document_too_large", "The document exceeds the size limit.")
    media_type = guess_media_type(file_name, bytes(data), request.headers.get("content-type"))

    def save() -> dict[str, object]:
        try:
            parsed = parse(
                EngineDocument(name=file_name, data=bytes(data), media_type=media_type),
                DocumentLimits(max_bytes=limit),
            )
        except DocumentError as error:
            raise ApiError(422, "invalid_document", str(error)) from None
        document, _ = store.documents.add(
            name=file_name,
            media_type=parsed.media_type,
            data=bytes(data),
            pages=parsed.pages,
            limit=runtime.settings.max_documents,
        )
        return document

    return await run_in_threadpool(save)


@router.get(
    "/documents",
    response_model=Page[Document],
    summary="List documents",
    tags=["Documents"],
)
def documents(store: Workspace, skip: Skip = 0, limit: Limit = 50) -> dict[str, object]:
    return page(store.documents.list(), skip, limit)


@router.get(
    "/documents/{id}",
    response_model=Document,
    summary="Get a document",
    tags=["Documents"],
)
def get_document(id: str, store: Workspace) -> dict[str, object]:
    return store.documents.get(id)


@router.delete("/documents/{id}", status_code=204, summary="Delete a document", tags=["Documents"])
def remove_document(id: str, store: Workspace) -> Response:
    """Delete a document. Ontologies already published from it keep their citations."""
    store.documents.remove(id)
    return Response(status_code=204)


# --- Builds ------------------------------------------------------------------


@router.post(
    "/builds",
    status_code=202,
    response_model=Build,
    summary="Start a build",
    tags=["Builds"],
)
def build(
    body: BuildRequest,
    store: Workspace,
    runtime: Services,
    idempotency_key: Annotated[str | None, Header()] = None,
) -> Build:
    """Queue a build from a source, documents or both.

    ``mode`` ``auto`` uses the configured model and falls back to a deterministic
    build when none is configured. ``llm`` requires a model and fails fast without one.
    """
    if body.document_ids is None:
        document_ids = [document["id"] for document in store.documents.list()]
    else:
        document_ids = store.documents.existing(body.document_ids)
        if len(document_ids) != len(set(body.document_ids)):
            raise ApiError(404, "not_found", "Document not found.")
    if body.source_id is None and not document_ids:
        raise ApiError(422, "nothing_to_build", "Provide a source, documents or both.")
    if body.mode == "llm" and runtime.resolver.settings_for(store)[0].chat is None:
        raise ApiError(503, "models_disabled", "Configure a model provider first.")
    request = {
        "mode": body.mode,
        "document_ids": document_ids,
        "instructions": body.instructions,
        "language": body.language,
    }
    return Build.from_row(store.jobs.enqueue(body.source_id, idempotency_key, request))


@router.get("/builds", response_model=Page[Build], summary="List builds", tags=["Builds"])
def builds(store: Workspace, skip: Skip = 0, limit: Limit = 50) -> dict[str, object]:
    """Builds of this workspace, newest first."""
    return page([Build.from_row(row) for row in store.jobs.list()], skip, limit)


@router.get("/builds/{id}", response_model=Build, summary="Get a build", tags=["Builds"])
def status(id: str, store: Workspace) -> Build:
    return Build.from_row(store.jobs.get(id))


@router.delete("/builds/{id}", response_model=Build, summary="Cancel a build", tags=["Builds"])
def cancel(id: str, store: Workspace) -> Build:
    """Request cancellation. Work already sent to a model provider cannot be recalled."""
    return Build.from_row(store.jobs.cancel(id))
