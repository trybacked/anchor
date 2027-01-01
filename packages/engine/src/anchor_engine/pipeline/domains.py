"""Parts of the organization that use words in their own way.

In a group of companies "active customer" can have eight definitions, all correct. If
they end up in one list, every one of them is wrong for seven companies. So before
anything is extracted, one short request asks which parts there are and which documents
and database schemas belong to each. From then on every definition stays in its part.

Most organizations have a single vocabulary, and then there are no domains at all.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Mapping, Sequence

from ..documents import ParsedDocument
from ..errors import ModelError
from ..ontology.model import Catalog, Domain
from ..ontology.naming import match_key, slugify, unique
from . import prompts
from .context import BuildContext

# Documents whose beginning fits in one request, and names that do.
_DOCUMENTS, _NAMES = 80, 400
_START = 300
_TABLES = 25
_HINTS, _HINT = 30, 240


def _schemas(catalog: Catalog) -> dict[str, list[str]]:
    tables: defaultdict[str, list[str]] = defaultdict(list)
    for table in catalog.tables:
        tables[table.schema_name].append(table.name)
    return dict(tables)


def _start(document: ParsedDocument) -> str:
    text = " ".join(section.text for section in document.sections[:3])
    return " ".join(text.split())[:_START]


def _hints(documents: Sequence[ParsedDocument], schemas: Sequence[str]) -> list[str]:
    """Lines that say which schema is whose, wherever in the documents they are."""
    if len(schemas) < 2:
        return []
    names = "|".join(re.escape(name) for name in schemas)
    quoted = re.compile(rf"[`'\"](?:{names})[`'\".]|\bschema\b.*\b(?:{names})\b", re.IGNORECASE)
    found = (
        f"- {document.name}: {' '.join(line.split())[:_HINT]}"
        for document in documents
        for section in document.sections
        for line in section.text.splitlines()
        if quoted.search(line)
    )
    return list(dict.fromkeys(found))[:_HINTS]


def find_domains(
    ctx: BuildContext, catalog: Catalog, documents: Sequence[ParsedDocument]
) -> list[Domain]:
    """The parts with their own vocabulary, or an empty list when there is just one."""
    schemas = _schemas(catalog)
    if not ctx.uses_model or len(schemas) + len(documents) < 2:
        return []
    # Documents go by number: a reply that repeats hundreds of ids is slow and gets them wrong.
    numbered = {str(number): document for number, document in enumerate(documents, start=1)}
    ids = {number: document.id for number, document in numbered.items()}
    few = len(documents) <= _DOCUMENTS
    listing = "\n".join(
        f"- {name}: {', '.join(tables[:_TABLES])}" + (", …" if len(tables) > _TABLES else "")
        for name, tables in schemas.items()
    )
    prompt = f"Database schemas and their tables:\n{listing or '(no database)'}"
    if hints := _hints(documents, list(schemas)):
        prompt += "\n\nLines of the documents that mention a schema:\n" + "\n".join(hints)
    if few:
        prompt += "\n\nDocuments:\n" + _beginnings(numbered)
    else:
        # An even sample of names shows which parts there are, whatever their number.
        step = -(-len(documents) // _NAMES)
        names = "\n".join(f"{n}. {d.name}" for n, d in list(numbered.items())[::step])
        prompt += f"\n\nNames of the documents:\n{names}\n\nLeave every list of documents empty."
    found = _ask(ctx, prompts.DOMAINS, [prompt])
    if few or not found:
        return _by_name(_merge(found, set(schemas), ids), documents)

    # The parts are known: now give each one its documents, some at a time.
    parts = "\n".join(
        f"- {item.name}" + (f" ({', '.join(item.aliases)})" if item.aliases else "")
        for item in found
    )
    numbers = list(numbered)
    batches = [numbers[i : i + _DOCUMENTS] for i in range(0, len(numbers), _DOCUMENTS)]
    assigned = _ask(
        ctx,
        prompts.DOMAIN_DOCUMENTS,
        [
            f"Parts of the organization:\n{parts}\n\nDocuments:\n"
            + _beginnings({number: numbered[number] for number in batch})
            for batch in batches
        ],
    )
    known = {match_key(name) for item in found for name in (item.name, *item.aliases)}
    owned = [item for item in assigned if match_key(item.name) in known]
    # What the first request guessed from names alone gives way to the second.
    parts_only = [item.model_copy(update={"documents": []}) for item in found]
    return _by_name(_merge([*parts_only, *owned], set(schemas), ids), documents)


def _by_name(domains: list[Domain], documents: Sequence[ParsedDocument]) -> list[Domain]:
    """Give a part the documents called after it that a model forgot to mention."""
    taken = {id for domain in domains for id in domain.documents}
    names = [(match_key(n), i) for i, d in enumerate(domains) for n in (d.name, *d.aliases)]
    extra: defaultdict[int, list[str]] = defaultdict(list)
    for document in documents:
        title = match_key(document.name)
        owners = {i for name, i in names if name and title.startswith(f"{name} ")}
        if document.id not in taken and len(owners) == 1:
            extra[owners.pop()].append(document.id)
    return [
        domain.model_copy(update={"documents": [*domain.documents, *extra[i]]})
        for i, domain in enumerate(domains)
    ]


def _beginnings(documents: Mapping[str, ParsedDocument]) -> str:
    return "\n".join(f"{n}. {d.name}: {_start(d)}" for n, d in documents.items())


def _ask(ctx: BuildContext, task: str, inputs: Sequence[str]) -> list[prompts.DomainOut]:
    def ask(text: str) -> list[prompts.DomainOut]:
        try:
            return ctx.ask(
                system=prompts.system(
                    task, language=ctx.options.language, instructions=ctx.options.instructions
                ),
                prompt=text,
                output=prompts.Domains,
            ).domains
        except ModelError as error:
            if error.status in (401, 403):
                raise
            ctx.warn("Parts of the organization were not told apart: a model request failed.")
            return []

    replies = ctx.map(ask, inputs, stage="compiling", step="domains")
    return [item for reply in replies for item in reply]


def _merge(
    found: Sequence[prompts.DomainOut], schemas: set[str], documents: Mapping[str, str]
) -> list[Domain]:
    """One domain for each part, keeping only documents and schemas that exist."""
    domains: list[Domain] = []
    by_name: dict[str, int] = {}
    taken: set[str] = set()
    claimed: set[str] = set()
    for item in found:
        names = [name.strip() for name in (item.name, *item.aliases) if name.strip()]
        if not names:
            continue
        # What two parts claim belongs to the first that did.
        schema_ids = [s for s in dict.fromkeys(item.schemas) if s in schemas and s not in claimed]
        numbers = (number.strip(" .") for number in item.documents)
        document_ids = [
            id for n in dict.fromkeys(numbers) if (id := documents.get(n)) and id not in claimed
        ]
        claimed.update(schema_ids, document_ids)
        place = next((by_name[k] for name in names if (k := match_key(name)) in by_name), None)
        if place is None:
            id = unique(slugify(names[0], fallback="domain"), taken)
            taken.add(id)
            place = len(domains)
            domains.append(Domain(id=id, name=names[0]))
        current = domains[place]
        aliases = [n for n in names if match_key(n) != match_key(current.name)]
        domains[place] = current.model_copy(
            update={
                "aliases": list(dict.fromkeys([*current.aliases, *aliases])),
                "schemas": [*current.schemas, *schema_ids],
                "documents": [*current.documents, *document_ids],
            }
        )
        for name in names:
            by_name.setdefault(match_key(name), place)
    domains = [domain for domain in domains if domain.schemas or domain.documents]
    # One part next to nothing else is the whole organization.
    return domains if len(domains) > 1 else []
