"""Run inside the acceptance API container. Real catalog ingestion, no model requests."""

import os
import subprocess
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg import sql


def run():
    secrets = Path("/run/anchor")
    name = "smoke_" + uuid4().hex
    env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY")}
    env.update(
        POSTGRES_DB=name,
        POSTGRES_DATABASE=name,
        POSTGRES_PASSWORD=(secrets / "db_password").read_text().strip(),
        CONNECTION_STRINGS=(secrets / "demo_url").read_text().strip(),
    )
    with psycopg.connect(
        host=env["POSTGRES_HOST"],
        user=env["POSTGRES_USER"],
        password=env["POSTGRES_PASSWORD"],
        dbname=os.environ["POSTGRES_DB"],
        autocommit=True,
    ) as db:
        db.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            for command in (
                ["/opt/migrate.sh"],
                [env["ENGINE_PYTHON"], "-m", "engine.nvidia.catalog_check"],
            ):
                subprocess.run(
                    command,
                    check=True,
                    env=env,
                    timeout=180,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
        finally:
            db.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))
    print("Native migrations, demo catalog, foreign keys and scoped export passed.")


if __name__ == "__main__":
    run()
