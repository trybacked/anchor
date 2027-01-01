"""Answer a question from an ontology, with data when a source is connected.

The loop is short and every step is checked:

1. retrieve the part of the ontology the question is about;
2. a model either answers from definitions or writes one SQL query;
3. the query passes the read-only gate and runs with a row limit and a timeout;
   a rejected or failing query goes back to the model with the exact reason;
4. the model states the answer from the returned rows.

Callers receive coarse progress events and the final answer. Model reasoning and
intermediate queries are never exposed.
"""

from __future__ import annotations

import json
from collections.abc import Generator
from dataclasses import dataclass, field
from typing import Any

from ..errors import EngineError, ModelsNotConfigured, SourceError, UnsafeSqlError
from ..llm import generate
from ..llm.base import ChatModel, Checkpoint, Embedder, Usage, UsageLedger
from ..ontology.model import Ontology
from ..ontology.naming import match_key
from ..ontology.render import describe
from ..pipeline import prompts
from ..retrieval.index import SearchIndex
from ..retrieval.lookup import look_up
from ..sources.base import DataSource, QueryResult
from ..sources.sql import inspect_select

# Below this size the whole ontology fits in one request and retrieval only loses context.
_WHOLE_ONTOLOGY_TERMS = 25
_RESULT_CHARS = 8000


class AskFailed(EngineError):
    code = "ask_failed"

    def __init__(self) -> None:
        super().__init__("The question could not be answered with a valid query.")


@dataclass(frozen=True)
class AskOptions:
    # Rows returned to the caller.
    max_rows: int = 200
    # Rows shown to the model when it writes the answer.
    answer_rows: int = 50
    timeout: float = 30.0
    # Times a rejected or failing query is sent back for correction.
    repairs: int = 2
    # Characters of ontology shown to the model when it does not fit whole.
    context_chars: int = 16_000
    language: str | None = None


@dataclass(frozen=True)
class Progress:
    stage: str


@dataclass(frozen=True)
class Answer:
    answer: str
    sql: str | None = None
    columns: list[str] = field(default_factory=list)
    rows: list[dict[str, Any]] = field(default_factory=list)
    terms: list[str] = field(default_factory=list)
    truncated: bool = False
    attempts: int = 1
    usage: Usage = field(default_factory=Usage)


def _knowledge(
    ontology: Ontology, index: SearchIndex, question: str, embedder: Embedder | None, budget: int
) -> str:
    """What the model gets to know: everything while that is short, else what is relevant."""
    found = look_up(question, ontology=ontology, index=index, embedder=embedder, budget=budget)
    if len(ontology.terms) > _WHOLE_ONTOLOGY_TERMS:
        return found.text
    passages = [index.passages[id] for id in found.passages]
    quoted = "\n\n".join(f"> {passage.text}" for passage in passages)
    return describe(ontology) + (f"\n\n## From the documents\n\n{quoted}" if quoted else "")


def _result_text(result: QueryResult, limit: int) -> str:
    lines = [json.dumps(result.columns, ensure_ascii=False)]
    size = len(lines[0])
    shown = 0
    for row in result.rows[:limit]:
        line = json.dumps(row, ensure_ascii=False, default=str)
        size += len(line)
        if size > _RESULT_CHARS:
            break
        lines.append(line)
        shown += 1
    note = ""
    if shown < len(result.rows) or result.truncated:
        note = f"\n(Showing {shown} rows; the full result has more.)"
    return "\n".join(lines) + note


def ask(
    question: str,
    *,
    ontology: Ontology,
    chat: ChatModel | None,
    database: DataSource | None = None,
    index: SearchIndex | None = None,
    embedder: Embedder | None = None,
    options: AskOptions | None = None,
    checkpoint: Checkpoint | None = None,
) -> Generator[Progress | Answer, None, None]:
    """Yield progress events, then exactly one :class:`Answer`.

    Close the generator to abandon a question: no further request is issued.
    """
    if chat is None:
        raise ModelsNotConfigured()
    options = options or AskOptions()
    ledger = UsageLedger()
    index = index or SearchIndex(ontology)

    yield Progress("searching")
    context = _knowledge(ontology, index, question, embedder, options.context_chars)
    # Models refer to terms by id or by name.
    term_ids = {
        match_key(name): term.id for term in ontology.terms for name in (term.name, term.id)
    }
    table_owner = {table: term.id for term in ontology.terms for table in term.tables}
    queryable = database is not None and bool(ontology.catalog.tables)
    task = (
        prompts.ASK_PLAN.format(dialect=database.dialect, max_rows=options.max_rows)
        if queryable and database is not None
        else prompts.ASK_PLAN_NO_DATA
    )
    system = prompts.system(task, language=options.language)
    base_prompt = f"{context}\n\nQuestion: {question}"
    prompt = base_prompt

    for attempt in range(1, options.repairs + 2):
        yield Progress("planning")
        plan = generate(
            chat,
            system=system,
            prompt=prompt,
            output=prompts.AskPlan,
            ledger=ledger,
            checkpoint=checkpoint,
        )
        cited = list(
            dict.fromkeys(id for term in plan.terms if (id := term_ids.get(match_key(term))))
        )
        if plan.action == "answer" and plan.answer.strip():
            yield Answer(
                answer=plan.answer.strip(), terms=cited, attempts=attempt, usage=ledger.total()
            )
            return
        if not queryable or database is None or plan.action == "answer":
            prompt = f"{base_prompt}\n\nYour previous reply was not usable. " + (
                "No database is connected: set action to answer and write the answer."
                if not queryable
                else "Write the answer text, or write a query."
            )
            continue
        try:
            info = inspect_select(plan.sql, dialect=database.dialect, catalog=ontology.catalog)
            yield Progress("querying")
            result = database.query(info.sql, max_rows=options.max_rows, timeout=options.timeout)
        except (UnsafeSqlError, SourceError) as error:
            problem = getattr(error, "detail", None) or str(error)
            prompt = (
                f"{base_prompt}\n\nYour previous query was rejected.\nQuery:\n{plan.sql}\n"
                f"Problem: {problem}\nWrite a corrected query, or answer without data if the "
                "ontology cannot support this question."
            )
            continue

        yield Progress("answering")
        final = generate(
            chat,
            system=prompts.system(prompts.ASK_ANSWER, language=options.language),
            prompt=(
                f"Question: {question}\n\nQuery:\n{info.sql}\n\n"
                f"Result (first row is the column names):\n"
                f"{_result_text(result, options.answer_rows)}"
            ),
            output=prompts.AskAnswer,
            ledger=ledger,
            checkpoint=checkpoint,
        )
        used = cited or list(dict.fromkeys(table_owner[t] for t in info.tables if t in table_owner))
        yield Answer(
            answer=final.answer.strip(),
            sql=info.sql,
            columns=result.columns,
            rows=result.records(),
            terms=used,
            truncated=result.truncated,
            attempts=attempt,
            usage=ledger.total(),
        )
        return
    raise AskFailed()


def answer(question: str, **kwargs: Any) -> Answer:
    """Run :func:`ask` to completion and return only the answer."""
    for event in ask(question, **kwargs):
        if isinstance(event, Answer):
            return event
    raise AskFailed()
