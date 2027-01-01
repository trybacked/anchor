# Changelog

## 1.0.0-rc.2 (unpublished)

- Documents: `upload`, `documents`, `document`, `removeDocument`.
- Models: `models`, `configureModels`, `resetModels`, `availableModels`. A key can be checked
  and its models listed before anything is saved.
- `build` accepts `documentIds`, `mode`, `instructions` and `language`, and no longer requires
  a source. Builds report `mode`, `progress`, `usage` and `warnings`.
- `metrics`, `rules` and `builds`.
- `overview` and `context`: what an agent should read before it writes its own SQL, as text.
- Types for the `anchor.ontology/v1` format: terms with attributes and evidence, relationships
  with cardinality, metrics with verified SQL.
- `diff`, `saveSnapshot` and `anchor-diff` read the new format, classify changes
  (`sql-changed`, `definition-changed`, `relationship-changed`, `unverified`…) and ignore build
  provenance and data statistics. Snapshots are labelled by a scope and store `ontology.yaml`.
  Exports of the previous engine are no longer readable.
- `AnchorError.code` passes through well-formed codes from newer servers.

## 1.0.0-rc.1 (private, unpublished)

- Use the default `Anchor` class or its identical named export. The npm
  `0.6.0` factory `createBackedClient` is not part of this API.
- Route by credential type, preserve legacy local defaults and accept `baseURL`
  alongside `baseUrl`. Reject unsafe endpoints and redirects.
- Add request deadlines, cancellation and sanitized, typed HTTP and SSE errors.
- Retain v1 sources, builds, ontology, questions, exports, snapshots and CLI.
