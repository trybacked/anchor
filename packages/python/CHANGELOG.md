# Changelog

## 1.0.0rc2

- Documents: `upload`, `documents`, `document`, `remove_document`; `anchor upload`.
- Models: `models`, `configure_models`, `reset_models`, `available_models`; `anchor models`.
  `anchor models set` checks the key and the model id with the provider before saving.
- `build` accepts `document_ids`, `mode`, `instructions` and `language`, and no longer requires
  a source. Builds report `mode`, `progress`, `usage` and `warnings`.
- `metrics`, `rules` and `builds`.
- `overview` and `context`: what an agent should read before it writes its own SQL, as text;
  `anchor overview` and `anchor context`.
- New shapes for terms, relationships and answers, matching the `anchor.ontology/v1` format.
- `PayloadTooLargeError`, `ModelsDisabledError` and `StreamError`.
- Every CLI command has a help line.

## 1.0.0rc1

- Renamed the distribution from `anchor-sdk` to `trybacked-anchor`; the import and CLI remain `anchor`.
- Added environment-aware endpoint selection, legacy key protection, configurable request timeouts and typed API errors.
- Added `anchor doctor` and optional arguments for `build`, `status` and `export`.
