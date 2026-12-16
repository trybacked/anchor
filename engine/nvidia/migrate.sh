#!/bin/sh
set -eu

: "${POSTGRES_HOST:?missing POSTGRES_HOST}" "${POSTGRES_PORT:?missing POSTGRES_PORT}"
: "${POSTGRES_USER:?missing POSTGRES_USER}" "${POSTGRES_PASSWORD:?missing POSTGRES_PASSWORD}"
: "${POSTGRES_DB:?missing POSTGRES_DB}"
# The database selected by Anchor always wins over an inherited upstream default.
export POSTGRES_DATABASE="$POSTGRES_DB"
cd /opt/auto-ontology
"$ENGINE_PYTHON" -m alembic upgrade head

# Headless subset adapted from NVIDIA Auto Ontology frontend/prisma/schema.prisma
# Copyright (c) 2026, NVIDIA CORPORATION & AFFILIATES. SPDX-License-Identifier: Apache-2.0
# Keep the empty user relation for catalog audit joins; Anchor owns identities.
exec "$ENGINE_PYTHON" - <<'PY'
import psycopg

from auto_ontology.infra.postgres import get_postgres_connection_string

with psycopg.connect(get_postgres_connection_string()) as db:
    db.execute("""
        CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public;
        CREATE SCHEMA IF NOT EXISTS vdb;
        CREATE SCHEMA IF NOT EXISTS frontend;
        CREATE TABLE IF NOT EXISTS frontend.configurations (
            key text PRIMARY KEY,
            value text NOT NULL,
            updated_at timestamptz(6) NOT NULL
        );
        CREATE TABLE IF NOT EXISTS frontend.prompts (
            id uuid PRIMARY KEY,
            content text NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS frontend.acronyms (
            id uuid PRIMARY KEY,
            name text NOT NULL UNIQUE,
            description text NOT NULL DEFAULT '',
            created_at timestamptz(6) NOT NULL DEFAULT now(),
            updated_at timestamptz(6) NOT NULL
        );
        CREATE TABLE IF NOT EXISTS frontend."user" (
            id text PRIMARY KEY,
            name text NOT NULL,
            email text NOT NULL UNIQUE,
            "emailVerified" boolean NOT NULL DEFAULT false,
            image text,
            birthday text,
            "createdAt" timestamp(3) NOT NULL DEFAULT now(),
            "updatedAt" timestamp(3) NOT NULL,
            role text,
            banned boolean DEFAULT false,
            "banReason" text,
            "banExpires" timestamp(3)
        );
    """)
PY
