# Changelog

## 1.0.0-rc.1 (private, unpublished)

- Use the default `Anchor` class or its identical named export. The npm
  `0.6.0` factory `createBackedClient` is not part of this API.
- Route by credential type, preserve legacy local defaults and accept `baseURL`
  alongside `baseUrl`. Reject unsafe endpoints and redirects.
- Add request deadlines, cancellation and sanitized, typed HTTP and SSE errors.
- Retain v1 sources, builds, ontology, questions, exports, snapshots and CLI.
