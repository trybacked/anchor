from collections.abc import Callable
from typing import Annotated, TypeVar

from anchor import Anchor, Page, Readiness, Relationship, Term
from anyio import to_thread
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import Field

T = TypeVar("T")
Limit = Annotated[int, Field(ge=1, le=100)]
Text = Annotated[str, Field(min_length=1, pattern=r"\S")]
READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False)


def build_server(client_factory: Callable[[], Anchor] = Anchor) -> FastMCP:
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
        """Inspect a term's definition, columns and metrics by ID from search_terms."""
        return await request(lambda client: client.get(term_id))

    @server.tool(annotations=READ_ONLY)
    async def relationships(
        skip: Annotated[int, Field(ge=0)] = 0, limit: Limit = 50
    ) -> Page[Relationship]:
        """List a page of relationships in the published ontology."""
        return await request(lambda client: client.relationships(skip=skip, limit=limit))

    @server.tool(annotations=READ_ONLY, structured_output=False)
    async def ask_question(question: Text) -> str:
        """Ask Anchor a business question and return only the final answer text."""
        return await request(lambda client: client.ask(question).answer)

    return server


def main() -> None:
    build_server().run(transport="stdio")
