"""Provision private named volumes once, before either cluster starts."""

import base64
import os
import secrets
from pathlib import Path


def demo_url(password: str) -> str:
    return f"postgresql://anchor_reader:{password}@demo:5432/anchor_demo"


def bootstrap(root: Path) -> None:
    os.umask(0o077)
    api, postgres, demo = (root / name for name in ("api", "postgres", "demo"))
    # Debian PostgreSQL images re-read POSTGRES_PASSWORD_FILE as postgres.
    owners = {api: 10001, postgres: 999, demo: 999}
    for directory, uid in owners.items():
        directory.chmod(0o700)
        os.chown(directory, uid, uid)

    db_password = secrets.token_hex(32)
    reader = secrets.token_hex(32)
    values = {
        api / "api_key": "anchor_" + secrets.token_urlsafe(32),
        api / "encryption_key": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii"),
        api / "db_password": db_password,
        postgres / "db_password": db_password,
        demo / "admin_password": secrets.token_hex(32),
        demo / "reader_password": reader,
        api / "demo_url": demo_url(reader),
    }

    if any(path.exists() for path in values):
        if not all(path.is_file() and path.stat().st_size == len(value) for path, value in values.items()):
            raise SystemExit("Incomplete secrets; restore all matching volumes before startup.")
        same_db = (api / "db_password").read_bytes() == (postgres / "db_password").read_bytes()
        same_reader = (api / "demo_url").read_text() == demo_url((demo / "reader_password").read_text())
        if not same_db or not same_reader:
            raise SystemExit("Mismatched secrets; restore all matching volumes before startup.")
    else:
        for path, value in values.items():
            with path.open("x", encoding="ascii") as file:
                file.write(value)
                file.flush()
                os.fsync(file)

    for path in values:
        uid = owners[path.parent]
        path.chmod(0o400)
        os.chown(path, uid, uid)


if __name__ == "__main__":
    bootstrap(Path("/secrets"))
