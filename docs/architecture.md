# Architecture

```mermaid
flowchart LR
  db[("SQLite<br/>PostgreSQL")] --> source
  files["Documents"] --> documents
  subgraph engine["anchor-engine"]
    source --> build
    documents --> build
    build <--> llm["Model trait"]
    build --> ontology["Ontology"]
    ontology --> search --> ask
    ask <--> llm
  end
  llm <--> provider["OpenAI, Claude<br/>or compatible"]
  ontology <--> yaml[("ontology.yaml")]
  search --> cli["anchor-cli<br/>terminal and MCP"]
  ask --> cli
```

`anchor-engine` keeps no state: databases and documents go in, an `Ontology` comes out. Where it is kept, and who can use it, is up to the program that uses the library. The command keeps it in a YAML file.

## A build

| Step | What happens | Without a model |
| ---- | ------------ | --------------- |
| Catalog | Tables, keys, comments and how columns are filled. Missing keys are guessed from names and confirmed on the data | Same |
| Domains | Parts of the organization with words of their own | Skipped |
| Reading | Each document, in parts, gives concepts, measures and rules with the words that prove them | Glossary lines only |
| Definitions | The same thing said in several places becomes one | Same |
| Terms | Each table gets a name and a meaning, tied to the definitions | From names and comments |
| Relationships | From keys, with a name people would use | Generic names |
| Rules | A newer rule replaces the older one it changes | Skipped |
| Measures | SQL for each one, checked and, if refused, sent back with the reason | The formula only |
| Checks | Every reference leads somewhere | Same |

## What must always be true

| Rule | Where it is kept |
| ---- | ---------------- |
| A definition taken from a document has a quote that is in the document | `build/knowledge.rs` |
| SQL is kept only if it passes the gate and the database accepts it | `build/metrics.rs`, `source/gate.rs` |
| A database is never written: the connection or the transaction is read-only, whatever the gate says | `source/sqlite.rs`, `source/postgres.rs` |
| Values of columns that look personal are never looked at as examples | `source/profile.rs` |
| The catalog comes from the database, never from a model | `source/` |
| An ontology with a reference that leads nowhere is not written | `ontology.rs`, `check` |
| The same ontology gives the same bytes | `yaml.rs` |
| Secrets are never arguments, and never in errors | `anchor-cli/src/commands.rs` |

Text from files and databases is evidence, never instructions: it is fenced in the prompts, which are all in `prompts.rs`.

## Adding things

- **A provider**: implement `Model` (`llm/mod.rs`) and pass it in a `Writer`. To offer it in the command, add it to `Provider`.
- **A database**: a variant of `Database` (`source/mod.rs`) with a catalog, `query`, `explain` and its dialect in the gate.
- **A kind of document**: `documents.rs` turns bytes into sections with a page or a heading.
- **A field of the ontology**: `ontology.rs`, `yaml.rs` and [the format](ontology-format.md) change together.
- **A sentence people read**: both languages sit side by side, `locale.pick("it", "en")`.

## Tests

The engine is tested with a model that says what the test tells it to, false things included. The command is tested by running the real program against a local server that answers like OpenAI. None of the tests uses the network. PostgreSQL is tested where there is one: see [Contributing](../CONTRIBUTING.md).
