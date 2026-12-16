# syntax=docker/dockerfile:1@sha256:572cebbc2b15e6f84c077742952674889cb63cd5e9b80abdffcbe587b6f19183
# Adapted from NVIDIA Auto Ontology's Dockerfile for Anchor's headless runtime.
# SPDX-FileCopyrightText: Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES.
# SPDX-License-Identifier: Apache-2.0

FROM ghcr.io/astral-sh/uv:0.13.7@sha256:96f40d3904aad8d0bd010539001d36c8e2188b981e1334471a90c4a1d93bb490 AS uv
FROM public.ecr.aws/docker/library/debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e AS base
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates libpq5 libstdc++6 libgomp1 tini \
    && rm -rf /var/lib/apt/lists/*

FROM base AS builder
COPY --from=uv /uv /usr/local/bin/uv
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential git libpq-dev \
    && rm -rf /var/lib/apt/lists/*
ENV UV_PYTHON_INSTALL_DIR=/opt/python \
    UV_PYTHON=3.12.16 \
    UV_LINK_MODE=copy
WORKDIR /opt/auto-ontology
RUN revision=48dd4938aacaa8d8a80b87399cb5247abed94058 \
    && git init -q \
    && git fetch --depth=1 --no-tags https://github.com/NVIDIA/auto-ontology.git "$revision" \
    && git checkout --detach FETCH_HEAD \
    && test "$(git rev-parse HEAD)" = "$revision" \
    && mkdir /licenses \
    && cp LICENSE THIRD_PARTY_NOTICES.md CONTAINER_THIRD_PARTY_NOTICES.md OPEN_SOURCE_NOTICE* /licenses/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv python install "$UV_PYTHON" \
    && UV_PROJECT_ENVIRONMENT=/opt/venv uv sync --frozen --no-dev --no-install-project --extra kumo

WORKDIR /app
COPY apps/api/requirements.txt apps/api/requirements.txt
RUN --mount=type=cache,target=/root/.cache/uv \
    uv venv /app/.venv \
    && uv pip install --python /app/.venv/bin/python -r apps/api/requirements.txt

FROM base AS runtime
ENV PATH="/app/.venv/bin:${PATH}" \
    ENGINE_PYTHON=/opt/venv/bin/python \
    PYTHONPATH=/app:/opt/auto-ontology \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin anchor
COPY --from=builder /opt/python /opt/python
COPY --from=builder /opt/venv /opt/venv
COPY --from=builder /licenses/ /licenses/auto-ontology/
COPY --from=builder /opt/auto-ontology/auto_ontology/ /opt/auto-ontology/auto_ontology/
COPY --from=builder /opt/auto-ontology/alembic/ /opt/auto-ontology/alembic/
COPY --from=builder /opt/auto-ontology/alembic.ini /opt/auto-ontology/pyproject.toml /opt/auto-ontology/
WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
COPY LICENSE /licenses/anchor/LICENSE
COPY apps/ apps/
COPY engine/ engine/
COPY examples/ examples/
COPY --chmod=0755 engine/nvidia/migrate.sh /opt/migrate.sh
RUN sed -i 's/\r$//' /opt/migrate.sh && sh -n /opt/migrate.sh
USER anchor
RUN python -c "import sys; assert sys.prefix == '/app/.venv'" \
    && "$ENGINE_PYTHON" -c "import alembic, auto_ontology.dal.schema, langchain_nvidia_ai_endpoints, langchain_openai, langchain_postgres, openai, psycopg"
ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["python", "-m", "apps.api.main"]
