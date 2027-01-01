# Concepts

## The ontology

An ontology is a shared description of a business that both people and agents can read. Anchor's
has two layers.

The **catalog** is the physical layer: tables, columns, keys and bounded statistics, read from the
database. It is always deterministic.

The **semantic layer** says what the data means:

| | What it is | Example |
| --- | --- | --- |
| **Term** | A business concept, usually backed by a table. | *Order*: a request to buy one or more products. |
| **Attribute** | A property of a term, mapped to one column, with a role and a unit. | *Order → Status*, a dimension. |
| **Relationship** | How two terms relate, with the keys that realize it. | *Order is placed by Customer*, many to one. |
| **Metric** | A named measure: a formula, and SQL when it can be computed. | *Net revenue*. |
| **Rule** | A statement the business holds true. | *Only completed orders count toward revenue.* |
| **Domain** | A part of the organization with a vocabulary of its own. | *Kestrand*, one company of a group. |
| **Evidence** | The verbatim passage of a document that supports any of the above. | Page 1 of the revenue policy. |

Every reference in the document is an identifier that is checked before publishing, so a
published ontology is always internally consistent. The full format is in
[ontology-format.md](ontology-format.md).

### Rules: what always holds, and what changed

Some rules hold for every figure although no question ever mentions them: *test customers never
count*. They are marked `always` and travel with every look-up about their data.

When a newer document changes an older rule, both stay: the older one points to the newer
(`superseded_by`), and neither is ever shown without the other.

### Domains: one word, two meanings

In a group of companies *active customer* can mean a purchase in 90 days for one and in a year
for another. When the documents and schemas show such parts, Anchor finds them during the build
and keeps their definitions apart: a question that names a part is answered from that part only,
and a question that names none is told that there are several meanings. An organization with one
vocabulary has no domains.

## Where meaning comes from

- **Schema.** Table and column names, types, primary and foreign keys. Joins that the schema
  does not declare are proposed from naming and kept only when the data agrees.
- **Documents.** Policies, glossaries, handbooks, data dictionaries. They say what the schema
  cannot: what counts, what is excluded, how a figure is calculated.
- **A model.** It reads both, writes definitions in plain language, connects a document's
  concepts to the tables that record them, and proposes SQL for metrics.

Each entry records its `origin`: `schema`, `document` or `model`.

## Build modes

| Mode | Uses a model | What you get |
| --- | --- | --- |
| `llm` | Yes | Written definitions, documents read in full, relationships described, metrics with verified SQL, rules. Answers to questions. |
| `deterministic` | No | Terms from tables, attribute roles, declared and data-confirmed joins, glossary definitions and formulas taken from documents by pattern. |
| `auto` (default) | If configured | `llm` when the workspace has a model, `deterministic` otherwise. |

Deterministic builds are reproducible: the same schema and documents give the same ontology.
They are a useful baseline, a fallback and a way to evaluate Anchor before sending anything to a
provider.

## What keeps a model honest

A model is useful and fallible. Anchor does not publish what it cannot check.

- **Grounding.** Every definition, rule or metric a model takes from a document must come with
  a verbatim quote. Anchor searches the document for that quote. If it is not there, the finding
  is dropped. For scanned PDFs, read by the model as images, quotes cannot be checked and are
  marked `verified: false`.
- **SQL gate.** Any SQL a model writes must be a single read-only `SELECT` over tables in the
  catalog. Everything else is rejected before it reaches a database.
- **Verification.** A metric's SQL is compiled against the source with `EXPLAIN`. If it fails,
  the model gets one chance to repair it. SQL that still fails is never published: the metric
  is dropped with a warning on the build or, when a document defines it, kept with its formula
  and **without** SQL. `verified: true` means the query compiled, not that the number is right:
  review metrics as you would review code.
- **Validation.** The finished document is checked for referential integrity. An inconsistent
  ontology is never published.

## Builds and publications

A build is a background job: `queued → ingesting → compiling → validating → ready`, or `failed`
or `cancelled`. Only `ready` publishes. Publishing is atomic: readers see the previous ontology
until the new one is complete, and a failed rebuild leaves the previous one in place.

Each publication is an immutable YAML document identified by the SHA-256 of its bytes. Export
it, keep it in version control and [compare versions](typescript.md#compare-two-exports) to
review what a rebuild changed before agents rely on it.

Build once during setup and again when the schema or the documents change. Do not build before
each question.

## What an agent reads

An agent that reasons and writes SQL by itself needs knowledge, not answers. Two operations give
it exactly that, as short texts and without calling a model:

- **Overview**, read once at the start. A small ontology comes whole. A large one comes as a map:
  its parts, the official measures and the terms defined.
- **Context**, read for one question. It holds what the question depends on and stays about the
  same size however large the organization is.

A context starts from similar words, but what makes it complete are the links of the ontology. A
definition brings the definitions it rests on; a measure brings its tables and the rules that
speak of it; a table brings the ones it joins; rules that always hold come along. Every entry
names its document. Words that are defined nowhere are listed, so that an agent can say so
instead of guessing.

This is what makes an ontology *shared*: agents with different models, prompts and owners read
the same definitions, and one rebuild updates all of them. [The evidence](../benchmarks/README.md)
says when that is worth it and when a document pasted into the prompt does the same.

## Search and answers

**Search** ranks terms for a phrase by keyword relevance. With an embedding model it also uses
meaning, and combines the two rankings.

**Ask** answers a question in four steps: find the relevant terms, have the model plan (answer
from definitions, or write SQL), run the SQL read-only through the same gate, and compose the
answer from the result. A rejected or failing query is sent back for correction a bounded number
of times. The response carries the answer, the SQL, the rows and the terms used, so you can
always inspect how an answer was produced.

## Workspaces

A workspace owns its sources, documents, builds, published ontology and model settings. A
self-hosted server is one workspace by default. [Multi-tenant mode](multi-tenancy.md) hosts many,
isolated by PostgreSQL row-level security and separate encryption keys.
