# Command line

`anchor` drives a workspace from a shell or a CI job. It is part of the
[Python SDK](python.md). Install it as a tool, or run `uv run anchor` from the repository root
without installing anything:

```sh
uv tool install ./packages/python
anchor --help
```

It reads `ANCHOR_API_KEY` and `ANCHOR_BASE_URL` from the environment and prints JSON, one
document per result. `overview` and `context` print the text itself. **Secrets are never accepted as arguments**: the database URL comes from
`DATABASE_URL`, provider keys from `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` or `ANCHOR_LLM_API_KEY`.

## A complete session

Check access, register `DATABASE_URL`, add documents, choose a model your key can use, build
and ask:

```sh
anchor doctor
anchor connect
anchor upload docs/revenue-policy.pdf docs/glossary.docx
anchor models available --provider anthropic
anchor models set --model <model id> --effort high
anchor build --wait --instructions "B2B SaaS. Amounts are in EUR."
anchor metrics
anchor context "What was net revenue last quarter?"
anchor ask "What was net revenue last quarter?" --show-sql
anchor export ontology.yaml
```

## Commands

| | |
| --- | --- |
| `connect` | Register the source in `DATABASE_URL`. |
| `sources` · `source ID` · `remove-source ID` | |
| `upload FILE…` | Upload documents: PDF, Word, PowerPoint, Excel, HTML, Markdown, text. |
| `documents` · `document ID` · `remove-document ID` | |
| `models [show]` | The models in effect. Keys are never shown. |
| `models available [--provider NAME] [--base-url URL]` | With `--provider`: check the key in the environment and list its models, storing nothing. Without: list the models of the configured provider. |
| `models set --model ID [--provider NAME] [--base-url URL] [--effort LEVEL] [--embedding-model ID]` | Check the key and the model id with the provider, then save. A mistyped id is refused with the closest matches. `--no-verify` saves as given. |
| `models reset` | Forget the workspace's settings. |
| `build [SOURCE_ID] [--mode auto\|llm\|deterministic] [--no-documents] [--instructions TEXT] [--language NAME] [--wait] [--timeout SECONDS]` | Build from the source, the documents or both. Without `SOURCE_ID` the single registered source is used. |
| `builds` · `status [ID]` · `cancel ID` | `status` without an id shows the published build. |
| `readiness` · `doctor` | |
| `terms` · `get ID` · `relationships` · `metrics` · `rules` · `ontology` | The published ontology. |
| `search QUERY [--limit N]` | |
| `overview [--budget N]` | The ontology at a glance, as an agent reads it: whole when it fits in `N` characters (default 30000), otherwise a map. Plain text. |
| `context QUESTION [--budget N]` | What an agent needs to know for a question, in at most `N` characters (default 8000). Plain text, no model. |
| `ask QUESTION [--show-sql] [--show-rows]` | Prints the answer and the terms used. SQL and rows only on request. |
| `stream QUESTION` | The same, with progress events. |
| `export [FILE] [--digest SHA256]` | Save the published YAML. Refuses to overwrite and creates the file private to you. |

List commands take `--skip` and `--limit`.

## Exit codes

`0` success, `1` the operation failed (the message on stderr is safe to show), `2` invalid
arguments. `build --wait` exits `1` unless the build ends `ready`.

## Safety

Output never contains the API key or a provider key: if a response echoes a configured secret,
the CLI withholds it and exits `1`. Error messages come from the SDK, not from the server. `ask`
prints SQL and rows only with `--show-sql` and `--show-rows`, because both can be sensitive.

## The engine's own CLI

`anchor-engine` runs the engine locally, without a server. See [the engine](engine.md).
