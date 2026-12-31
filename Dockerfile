# syntax=docker/dockerfile:1
# The Anchor server: REST API and build worker in one image.
#
#   docker build -t anchor-server .
#   docker run --rm anchor-server anchor-server --help
#
# Base images are pinned by digest. Update a digest together with its tag.

FROM ghcr.io/astral-sh/uv:0.13.7@sha256:96f40d3904aad8d0bd010539001d36c8e2188b981e1334471a90c4a1d93bb490 AS uv
FROM public.ecr.aws/docker/library/python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS base

FROM base AS builder
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/anchor
WORKDIR /src
# The lockfile covers the whole workspace, so every member's metadata must be present.
COPY pyproject.toml uv.lock ./
COPY packages/engine/ packages/engine/
COPY packages/python/ packages/python/
COPY packages/mcp/ packages/mcp/
COPY apps/server/ apps/server/
RUN uv sync --frozen --no-dev --no-editable --package anchor-server

FROM base AS runtime
ENV PATH="/opt/anchor/bin:${PATH}" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
RUN apt-get update \
    && apt-get install -y --no-install-recommends tini \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 10001 --create-home --shell /usr/sbin/nologin anchor
COPY --from=builder /opt/anchor /opt/anchor
COPY LICENSE NOTICE /licenses/
USER anchor
WORKDIR /home/anchor
RUN anchor-server --help >/dev/null
EXPOSE 8000
ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["anchor-server", "serve"]
