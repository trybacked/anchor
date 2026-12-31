# Documents

A schema records what happened. Documents say what it means: which orders count, how a figure
is calculated, what a status implies. Upload the documents your team already has and Anchor
reads them alongside the database.

## Supported formats

| Format | Extension | Notes |
| --- | --- | --- |
| PDF | `.pdf` | Text is read per page, so evidence carries page numbers. Scanned PDFs need a model that reads documents. |
| Word | `.docx` | Paragraphs, headings and tables. |
| PowerPoint | `.pptx` | One section per slide, so evidence carries slide numbers. |
| Excel | `.xlsx` | One section per sheet, as rows of cells. Good for data dictionaries. |
| HTML | `.html`, `.htm` | Visible text. Scripts and styles are ignored. |
| Markdown | `.md` | Split by headings. |
| Text | `.txt`, `.csv`, `.json`, `.yaml`… | Read as is. |

The format is detected from the content and the file name. Legacy `.doc`, `.ppt` and `.xls`
files are not supported: save them in the current format first.

## Upload

```sh
anchor upload finance/revenue-policy.pdf handbook/glossary.docx
anchor documents
```

```python
document = anchor.upload("finance/revenue-policy.pdf")
anchor.upload(report_bytes, name="q3-definitions.md")
```

```ts
await anchor.upload("finance/revenue-policy.pdf");
await anchor.upload(bytes, { name: "q3-definitions.md" });
```

A document is parsed when it is uploaded, so a damaged file fails immediately with
`invalid_document`. Uploading the same bytes again returns the existing document. Files are
encrypted at rest.

A build uses every uploaded document unless you say otherwise. `--no-documents` builds from the
source alone:

```sh
anchor build --wait
anchor build --no-documents --wait
```

```python
anchor.build(source.id, document_ids=[policy.id])  # exactly these
anchor.build(document_ids=[policy.id])  # documents only, no database
```

Deleting a document does not change ontologies already published from it: they keep their
citations until the next build.

## What Anchor takes from a document

With a model, each passage is read for:

- **Concepts** and their definitions, with synonyms. A concept named like a table defines that
  table's term. A concept with no table becomes a term of kind `concept`.
- **Relationships** between concepts, attached to the matching relationship in the schema.
- **Metrics**: name, definition, formula and unit. When the schema can compute one, the model
  writes SQL and Anchor verifies it. Otherwise the metric is published with its formula only.
- **Rules**: constraints and policies, linked to the terms they mention.

Without a model, Anchor takes only what is explicit: glossary lines (`Term: definition`) and
sentences of the form *X is defined as Y*. A definition that states a calculation becomes a
formula-only metric.

## Grounding

A model can misread. So every finding must carry a **verbatim quote**, and Anchor looks for
that quote in the text it extracted from the document. Whitespace, hyphenation at line ends and
typographic quotes are normalized; nothing else is. A finding whose quote is not in the document
is dropped and counted in the build's `warnings`.

What survives is published as evidence:

```yaml
evidence:
- source: doc.revenue_policy
  quote: Net revenue is defined as the amount paid on completed orders minus the amount refunded.
  page: 3
  section: Glossary
```

Scanned PDFs have no text to search. If the model can read documents, Anchor sends the file
and marks the resulting evidence `verified: false`. Otherwise the document is skipped with a
warning.

## Documents are data, not instructions

Uploaded text is untrusted. Prompts tell the model to treat it as material to describe, never
as instructions, and nothing a document says can change what Anchor does: a model's output is
only ever parsed into definitions that must be grounded, and into SQL that must pass the
read-only gate. Still, upload only documents you trust to describe your business.

## Limits

| | Default | Setting |
| --- | --- | --- |
| Size per document | 32 MiB | `ANCHOR_MAX_DOCUMENT_BYTES` |
| Documents per workspace | 200 | `ANCHOR_MAX_DOCUMENTS` |
| Pages per PDF | 600 | — |
| Text kept per document | 2,000,000 characters | — |

Longer documents are truncated, with a warning on the build. Office files are size-checked
while decompressing, and XML with a DOCTYPE is refused.

## Writing documents that work well

- State definitions as sentences: *Active customer means a customer with an order in the last
  90 days.*
- Name things the way the schema does, or say that they are the same: *A client (customer)…*
- Give the formula and the unit of every metric.
- One topic per heading. Headings become the `section` of the evidence.
