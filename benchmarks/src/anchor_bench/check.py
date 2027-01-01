"""Is an organization fit for the test? Run before any agent sees a question."""

from __future__ import annotations

import re
import secrets
from collections.abc import Sequence

import psycopg

from .answers import same_rows
from .database import Database, Rows, create
from .organizations import CATEGORIES, Organization, Question, Reference

# Where somebody who has not read the documents must get a visibly different result.
_NEEDS_NAIVE = {"definition", "relation", "superseded", "combined"}
_NEEDS_NO_SOURCE = {"generic", "undefined"}


def _squash(text: str) -> str:
    return re.sub(r"[\s*_`>|#-]+", " ", text).casefold().strip()


def _blank(rows: Rows) -> bool:
    values = [value for row in rows.rows for value in row]
    return not values or all(value is None or value == 0 for value in values)


def check(organization: Organization, admin: str) -> list[str]:
    """Problems found, in words an author can act on. An empty list means it is fit."""
    references = organization.references()
    # The questions of a public benchmark come without queries that must be wrong.
    ours = any(reference.naive_sql for reference in references.values())
    problems = _shape(organization, set(references))
    sources = [*organization.documents, *organization.papers]
    written = _squash(" ".join(path.read_text(encoding="utf-8") for path in sources))
    name = f"check_{secrets.token_hex(4)}"
    try:
        dsn = create(admin, name, [(organization, None)], secrets.token_urlsafe(16))
    except psycopg.Error as error:
        return [*problems, f"schema.sql or data.sql does not load: {error}"]
    try:
        database = Database(dsn, organization.today)
        for question in organization.questions:
            if (reference := references.get(question.id)) is not None:
                found = _reference(question, reference, written, database, ours=ours)
                problems += [f"{question.id} ({question.category}): {text}" for text in found]
    finally:
        with psycopg.connect(admin, autocommit=True) as db:
            db.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'.encode())
            db.execute(f'DROP ROLE IF EXISTS "{name}_reader"'.encode())
    return problems


def _shape(organization: Organization, answered: set[str]) -> list[str]:
    problems = []
    ids = [question.id for question in organization.questions]
    if len(set(ids)) != len(ids):
        problems.append("question ids repeat")
    if set(ids) != answered:
        problems.append(f"questions and answers differ: {sorted(set(ids) ^ answered)}")
    if unknown := {question.category for question in organization.questions} - set(CATEGORIES):
        problems.append(f"unknown categories: {sorted(unknown)}")
    if not organization.documents:
        problems.append("documents/ has no .md files")
    return problems


def _reference(
    question: Question, reference: Reference, written: str, database: Database, *, ours: bool
) -> list[str]:
    problems = []
    if reference.source and _squash(reference.source) not in written:
        problems.append("source is not a verbatim quote from the documents")
    if not reference.source and question.category not in _NEEDS_NO_SOURCE:
        problems.append("needs a source quote")
    if reference.kind == "text" and not reference.texts:
        problems.append("needs accepted texts")
    if reference.kind != "sql":
        return problems
    results = []
    for statement in reference.sql:
        try:
            results.append(database.query(statement))
        except ValueError as error:
            problems.append(f"reference sql fails: {error}")
    if not results:
        return [*problems, "needs a reference sql that runs"]
    if not ours:
        return problems
    if _blank(results[0]):
        problems.append("the reference result is empty or all zero")
    return [*problems, *_naive(question, reference, results, database)]


def _naive(
    question: Question, reference: Reference, results: Sequence[Rows], database: Database
) -> list[str]:
    if not reference.naive_sql:
        return ["needs naive_sql"] if question.category in _NEEDS_NAIVE else []
    try:
        naive = database.query(reference.naive_sql)
    except ValueError as error:
        return [f"naive_sql fails: {error}"]
    if any(same_rows(result, naive) for result in results):
        return ["naive_sql gives the right result, so it proves nothing"]
    return []
