"""An organization's ontology as three read-only MCP tools, for agents that speak stdio."""

from collections.abc import Callable
from typing import Annotated, Any, TypeVar

from anyio import to_thread
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from anchor import Anchor

T = TypeVar("T")
Text = Annotated[str, Field(min_length=1, pattern=r"\S")]
READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False)
_ROWS = 50

__version__ = "0.4.0"

INSTRUCTIONS = """\
Anchor is this organization's shared ontology: what its terms mean, how its measures are \
computed, which tables hold them, how they join and which rules apply, each with its source. \
Every agent of the organization reads the same one.

1. Call get_overview once, before anything else. A small ontology comes whole: then you \
know everything and need no other look-up. A large one comes as a map.
2. With a map, call get_context for each question, in its own words. Name the part of the \
organization it is about. One call per question is usually enough.

How to use what you read:
- Measures marked [official] come from the organization's documents: use their SQL and add \
only the period or grouping you were asked for. Measures marked [suggested] are not official.
- What is listed under ALWAYS APPLIES holds for every figure, also when nobody mentions it. \
Any other exclusion holds only for what it is stated for.
- Where a newer rule changed an older one, the older still holds for what the newer does \
not mention.
- Definitions outrank what a table or column name seems to say.
- When nothing defines a term, say that it is not defined here. Do not make up a definition."""


class Reply(BaseModel):
    """An answer with what it rests on."""

    answer: str
    terms: list[str]
    sql: str | None
    rows: list[dict[str, Any]]
    # Whether the query returned more rows than these.
    truncated: bool


def build_server(client_factory: Callable[[], Anchor] = Anchor) -> FastMCP:
    """An MCP server whose every tool is a read on the published ontology.

    There are no tools that register sources, upload documents, start builds or
    change model settings: an agent can consult the ontology, never alter it.
    """
    server = FastMCP("Anchor", instructions=INSTRUCTIONS, log_level="WARNING")

    async def request(operation: Callable[[Anchor], T]) -> T:
        def run() -> T:
            with client_factory() as client:
                return operation(client)

        return await to_thread.run_sync(run)

    @server.tool(annotations=READ_ONLY, structured_output=False)
    async def get_overview() -> str:
        """Start here, once. The whole ontology of this organization if it is small:
        definitions, measures with SQL, rules and tables. If it is large, a map of it:
        the parts there are, the official measures and the terms defined."""
        return await request(lambda client: client.overview().text)

    @server.tool(annotations=READ_ONLY, structured_output=False)
    async def get_context(
        question: Text, budget: Annotated[int, Field(ge=1000, le=60000)] = 8000
    ) -> str:
        """Everything this organization knows that matters for one question: definitions,
        measures with SQL, rules in force, tables and document passages. Not needed when
        get_overview returned the whole ontology. Raise budget (characters) only if the
        reply says that something was left out."""

        def find(client: Anchor) -> str:
            found = client.context(question, budget)
            more = "\n\n(Something was left out: ask more precisely or raise budget.)"
            return found.text + (more if found.truncated else "")

        return await request(find)

    @server.tool(annotations=READ_ONLY)
    async def ask_question(question: Text) -> Reply:
        """Let Anchor answer a question itself: it writes and runs the SQL. Returns the
        answer with the terms, the query and the rows it rests on."""

        def ask(client: Anchor) -> Reply:
            found = client.ask(question)
            return Reply(
                answer=found.answer,
                terms=found.terms,
                sql=found.sql,
                rows=found.rows[:_ROWS],
                truncated=len(found.rows) > _ROWS or bool(found.metadata.get("truncated")),
            )

        return await request(ask)

    return server


def main() -> None:
    build_server().run(transport="stdio")
