"""Read-only MCP tools over an Anchor workspace, for agents that speak stdio."""

from collections.abc import Callable
from typing import Annotated, TypeVar

from anyio import to_thread
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import Field

from anchor import Anchor, Metric, Page, Readiness, Relationship, Term

T = TypeVar("T")
Limit = Annotated[int, Field(ge=1, le=100)]
Skip = Annotated[int, Field(ge=0)]
Text = Annotated[str, Field(min_length=1, pattern=r"\S")]
READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False)

__version__ = "0.2.0"


def build_server(client_factory: Callable[[], Anchor] = Anchor) -> FastMCP:
    """An MCP server whose every tool is a read on the published ontology.

    There are no tools that register sources, upload documents, start builds or
    change model settings: an agent can consult the ontology, never alter it.
    """
    server = FastMCP("Anchor", log_level="WARNING")

    async def request(operation: Callable[[Anchor], T]) -> T:
        def run() -> T:
            with client_factory() as client:
                return operation(client)

        return await to_thread.run_sync(run)

    @server.tool(annotations=READ_ONLY)
    async def check_readiness() -> Readiness:
        """Check whether Anchor has a published ontology and return its build ID."""
        return await request(Anchor.readiness)

    @server.tool(annotations=READ_ONLY)
    async def search_terms(query: Text, limit: Limit = 50) -> Page[Term]:
        """Search the business glossary for ranked terms before asking a question."""
        return await request(lambda client: client.search(query, limit=limit))

    @server.tool(annotations=READ_ONLY)
    async def get_term(term_id: Text) -> Term:
        """Inspect a term by ID from search_terms: its definition, the columns it maps
        to, its metrics and the document passages that support it."""
        return await request(lambda client: client.get(term_id))

    @server.tool(annotations=READ_ONLY)
    async def relationships(skip: Skip = 0, limit: Limit = 50) -> Page[Relationship]:
        """List how terms relate, with cardinality. Check this before joining tables."""
        return await request(lambda client: client.relationships(skip=skip, limit=limit))

    @server.tool(annotations=READ_ONLY)
    async def list_metrics(skip: Skip = 0, limit: Limit = 50) -> Page[Metric]:
        """List defined metrics with their verified SQL and documented formula."""
        return await request(lambda client: client.metrics(skip=skip, limit=limit))

    @server.tool(annotations=READ_ONLY, structured_output=False)
    async def ask_question(question: Text) -> str:
        """Ask Anchor a business question and return only the final answer text."""
        return await request(lambda client: client.ask(question).answer)

    return server


def main() -> None:
    build_server().run(transport="stdio")
