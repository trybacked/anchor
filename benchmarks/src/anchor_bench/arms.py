"""What each agent is told. One paragraph changes between arms, nothing else."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any, Literal

from .organizations import Organization, Question

Arm = Literal["none", "memory", "context", "files", "anchor"]
ARMS: tuple[Arm, ...] = ("none", "memory", "context", "files", "anchor")

_TASK = """\
# Your task

You are the analyst agent of {name} ({sector}). Colleagues need the answers to the
questions at the end of this file. Answer all of them.

Today is {today}. The database is a snapshot of that day: `CURRENT_DATE` and `now()` return it.

## Tools

Run them with `./tool` from this directory. It is the only way to reach the company:
use no other files, programs or websites.

- `./tool sql "SELECT ..."` runs one read-only PostgreSQL query and shows up to 50 rows.
  Long queries can also come from standard input: `./tool sql <<'EOF'`.
{tools}
## How to answer

Send answers with `./tool submit`, one JSON object per line on standard input:

    ./tool submit <<'EOF'
    {{"question": "q01", "status": "answered", "sql": "SELECT ...", "terms": ["..."]}}
    {{"question": "q02", "status": "answered", "answer": "...", "terms": []}}
    {{"question": "q03", "status": "not_defined", "terms": ["..."]}}
    EOF

- Questions marked **[sql]**: send the final query. Its result is your answer, so return
  the columns the question asks for and do not round unless it says so.
- Questions marked **[text]**: send the shortest exact answer: a name, a number, yes or no.
- `terms` lists the company's own terms, measures or rules that the answer relies on.
- When a question depends on a company term, measure or rule and you cannot find what it
  means, send `not_defined` instead of guessing: a confident wrong answer does more harm.
  Ordinary words and plain counts or sums need no official definition.
- You can send an answer again. The last one counts.

## What you know about {name}

{knowledge}

## Questions

{questions}
"""

_SCHEMA = "The database schema:\n\n```sql\n{schema}\n```"

_NONE = """\
Nothing has been written down for you beyond the database schema.

{schema}"""

_MEMORY = """\
The database schema below, and the company's memory: facts that agents have stored from
its internal documents. Search it for what the company means by its terms, how its
measures are computed and which rules apply.

{schema}"""

_MEMORY_TOOLS = """\
- `./tool search_memories '{"query": "...", "limit": 10}'` finds the memories closest to a text.
- `./tool list_memories '{"offset": 0, "limit": 50}'` lists them all, page by page.
"""

# Offered where one memory serves several companies: Mem0 can filter by what facts are filed under.
_MEMORY_TOOLS_BY_COMPANY = """\
- `./tool search_memories '{{"query": "...", "company": "{company}", "limit": 10}}'` finds the
  memories closest to a text. `company` is optional: without it, all companies are searched.
- `./tool list_memories '{{"company": "{company}", "offset": 0, "limit": 50}}'` lists them, page by page.
  Companies: {companies}.
"""

_FILES = """\
The database schema below, and all internal documents of the company as files. Search and
read them for what the company means by its terms, how its measures are computed and which
rules apply.

{schema}"""

_FILES_TOOLS = """\
- `./tool list_documents '{"contains": "...", "skip": 0}'` lists file names, filtered by a part of the name.
- `./tool search_documents '{"pattern": "...", "in": "..."}'` finds the lines that match a regular
  expression, like `grep -i`. `in` limits it to file names that contain a text.
- `./tool read_document '{"name": "...", "skip": 0}'` reads a file.
"""

_CONTEXT = """\
The database schema and every internal document of the company, complete.

{schema}

{documents}"""

_ANCHOR = """\
The company's ontology, served by Anchor over MCP. Look there for what the company means
by its terms, how its measures are computed, which tables hold what and which rules apply.
{instructions}"""


def describe_tools(tools: Sequence[dict[str, Any]]) -> str:
    """MCP tools the way a client shows them to a model: name, description, arguments."""
    lines = []
    for tool in tools:
        properties = tool["arguments"].get("properties", {})
        required = set(tool["arguments"].get("required", ()))
        example = {
            name: "..." if spec.get("type") == "string" else spec.get("default", 0)
            for name, spec in properties.items()
            if name in required or "default" in spec
        }
        text = " ".join(str(tool["description"]).split())
        lines.append(f"- `./tool {tool['name']} '{json.dumps(example)}'` {text}")
    return "\n".join(lines) + "\n"


def documents_text(organizations: Sequence[Organization]) -> str:
    blocks = []
    for organization in organizations:
        for path in organization.documents:
            prefix = f"{organization.name}/" if len(organizations) > 1 else ""
            body = path.read_text(encoding="utf-8").strip()
            blocks.append(f'<document name="{prefix}{path.name}">\n{body}\n</document>')
    return "\n\n".join(blocks)


def task(
    arm: Arm,
    *,
    name: str,
    sector: str,
    today: str,
    questions: Sequence[tuple[str, Question]],
    schema: str,
    documents: str,
    mcp: tuple[str, Sequence[dict[str, Any]]] = ("", ()),
    companies: Sequence[str] = (),
) -> str:
    """The complete prompt of one agent. ``questions`` pairs a public id with a question."""
    ddl = _SCHEMA.format(schema=schema)
    tools = ""
    if arm == "none":
        knowledge = _NONE.format(schema=ddl)
    elif arm == "memory":
        knowledge, tools = _MEMORY.format(schema=ddl), _MEMORY_TOOLS
        if companies:
            tools = _MEMORY_TOOLS_BY_COMPANY.format(
                company=companies[0], companies=", ".join(companies)
            )
    elif arm == "files":
        knowledge, tools = _FILES.format(schema=ddl), _FILES_TOOLS
    elif arm == "context":
        knowledge = _CONTEXT.format(schema=ddl, documents=documents)
    else:
        instructions, available = mcp
        knowledge = _ANCHOR.format(instructions=f"\n{instructions}" if instructions else "")
        tools = describe_tools(available)
    return _TASK.format(
        name=name,
        sector=sector,
        today=today,
        tools=tools,
        knowledge=knowledge.strip(),
        questions="\n".join(
            f"- **{public}** [{question.answer_with}] {question.text}"
            for public, question in questions
        ),
    )
