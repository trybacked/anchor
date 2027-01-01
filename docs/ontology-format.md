# Ontology format

A published ontology is one YAML document. `format` is `anchor.ontology/v1`. The same content is
returned as JSON by `GET /v1/ontology`.

The document is canonical: fields at their default are omitted, lists are in a stable order, and
the SHA-256 of the bytes is the publication's `digest`. Read it with any YAML parser, with
`anchor_engine.from_yaml`, or with `@trybacked/anchor` for [diffing](typescript.md#compare-two-exports).

```yaml
format: anchor.ontology/v1
name: store
generated_at: '2026-12-31T11:13:17Z'
generator:
  engine: 1.0.0rc2
  mode: llm                       # or deterministic
  chat: {provider: anthropic, model: <model id>}
sources: [...]
domains: [...]                    # only when parts of the organization speak differently
catalog:
  tables: [...]
  foreign_keys: [...]
terms: [...]
relationships: [...]
metrics: [...]
rules: [...]
```

Unknown fields are rejected by the engine: the format changes only with its version.

## `sources`

What the ontology was built from. Evidence and tables refer to these ids.

| Field | | |
| --- | --- | --- |
| `id` | string | `db.<name>` or `doc.<name>`. |
| `kind` | `database` \| `document` | |
| `name` | string | Database name or file name. |
| `dialect` | string | Databases: `postgres` or `sqlite`. |
| `media_type`, `sha256`, `pages` | | Documents. |

## `domains`

Parts of the organization that keep a vocabulary of their own: the companies of a group,
autonomous divisions, countries. Absent when there is one vocabulary for all.

| Field | | |
| --- | --- | --- |
| `id`, `name` | string | |
| `aliases` | string[] | Shorter names people use for it. |
| `schemas` | string[] | Database schemas that hold its data. |
| `documents` | string[] | Source ids of the documents that speak only for it. |

A term, metric or rule with a `domain` holds only there. Without one it holds everywhere.

## `catalog`

The physical layer. Always read from the database, never written by a model.

**`tables[]`**

| Field | | |
| --- | --- | --- |
| `id` | string | `<schema>.<name>`. |
| `source` | string | A source id. |
| `schema`, `name` | string | |
| `kind` | `table` \| `view` | Default `table`. |
| `description` | string | The database comment, if any. |
| `rows` | integer | Estimate at build time. |
| `primary_key` | string[] | Column names. |
| `columns[]` | | `name`, `type`, `nullable`, `description`, `sensitive`, `profile`. |

`profile` holds `null_fraction`, `distinct` and up to five `examples`. A `sensitive` column
never has examples. With sampling disabled there are no examples at all.

**`foreign_keys[]`**

| Field | | |
| --- | --- | --- |
| `id` | string | `<table>.<column>`. |
| `table`, `columns` | | The referencing side. |
| `references`, `referenced_columns` | | The referenced side. |
| `origin` | `declared` \| `inferred` | Inferred keys were confirmed against the data. |
| `confidence` | number | 1.0 for declared keys. |

## `terms[]`

| Field | | |
| --- | --- | --- |
| `id` | string | Stable slug, for example `order_item`. |
| `name` | string | |
| `kind` | `entity` \| `event` \| `bridge` \| `lookup` \| `concept` | A `concept` has no table. |
| `description` | string | |
| `synonyms` | string[] | |
| `domain` | string | The part of the organization where it holds. |
| `tables` | string[] | Table ids the term represents. |
| `attributes[]` | | See below. |
| `evidence[]` | | See [evidence](#evidence). |
| `origin` | `schema` \| `document` \| `model` | Who wrote the description. |

**`attributes[]`**: `id` (`<term>.<column>`), `name`, `description`, `table`, `column`, `unit`
and `role`, one of `identifier`, `foreign_key`, `dimension`, `measure`, `timestamp`, `flag`,
`text`, `other`.

## `relationships[]`

| Field | | |
| --- | --- | --- |
| `id` | string | `<from>__<to>`, or `<a>__<b>__via_<table>` for many-to-many. |
| `name`, `description` | string | *is placed by*… |
| `from_term`, `to_term` | string | Term ids. |
| `cardinality` | `one_to_one` \| `many_to_one` \| `one_to_many` \| `many_to_many` | |
| `foreign_keys` | string[] | The keys that realize the relationship. |
| `through` | string | The link table of a many-to-many relationship. |
| `evidence[]`, `origin` | | |

## `metrics[]`

| Field | | |
| --- | --- | --- |
| `id`, `name`, `description` | string | |
| `synonyms` | string[] | Acronyms and other names it goes by. |
| `domain` | string | The part of the organization where it holds. |
| `term` | string | The term the metric belongs to, if any. |
| `formula` | string | How the business states the calculation. |
| `sql` | string | One read-only `SELECT` returning the metric as a single value. |
| `tables` | string[] | Tables the SQL reads. |
| `unit` | string | |
| `verified` | boolean | `true` only when the SQL compiled against the source. |
| `evidence[]`, `origin` | | |

A metric has SQL, a formula, or both. Published SQL is always `verified`. A metric with only a
formula is defined by a document but could not be computed from this schema.

## `rules[]`

| Field | | |
| --- | --- | --- |
| `id`, `statement` | string | |
| `terms` | string[] | The term ids the rule mentions. |
| `domain` | string | The part of the organization where it holds. |
| `always` | boolean | Holds for every figure about its data, also when a question does not mention it. Default `false`. |
| `superseded_by` | string | The id of the rule that replaced this one, when a newer document says so. |
| `evidence[]` | | |

## Evidence

| Field | | |
| --- | --- | --- |
| `source` | string | A document source id. |
| `quote` | string | Verbatim text from the document. |
| `page` | integer | PDF page or slide number. |
| `section` | string | The heading the quote sits under. |
| `verified` | boolean | `false` only for scanned documents, whose text cannot be searched. Default `true`. |

## Integrity

Before publishing, the engine checks that ids are unique and that every reference resolves:
tables to sources, keys and attributes to columns, terms to tables, relationships to terms and
keys, metrics to terms and tables, rules to terms and to the rules that replaced them, entries to
domains, domains to schemas and documents, evidence to sources. A document that fails
is not published. `inspect` runs the same checks on a file and prints a summary:

```sh
anchor-engine inspect ontology.yaml
```
