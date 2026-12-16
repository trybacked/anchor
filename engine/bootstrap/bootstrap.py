"""Provision private named volumes once, before either cluster starts."""

import argparse
import base64
import os
import re
import secrets
from pathlib import Path
from tempfile import NamedTemporaryFile

WORKSPACE_KEY = re.compile(rb"anchor_(?:local_)?[A-Za-z0-9_-]{43}")
INVALID = "Incomplete or invalid secrets; restore all matching volumes before startup."


def replace_key(path: Path, value: str, uid: int) -> None:
    # Publish only a fully written, API-readable file on the same filesystem.
    with NamedTemporaryFile(dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(value.encode("ascii"))
            file.flush()
            os.fchmod(file.fileno(), 0o400)
            os.fchown(file.fileno(), uid, uid)
            os.fsync(file.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
    directory = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def demo_url(password: str) -> str:
    return f"postgresql://anchor_reader:{password}@demo:5432/anchor_demo"


def validate(values: dict[Path, str], api: Path, postgres: Path, demo: Path) -> None:
    key = api / "api_key"
    for path, value in values.items():
        if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
            raise SystemExit(INVALID)
        if path == key:
            if path.stat().st_size > len(value) or not WORKSPACE_KEY.fullmatch(path.read_bytes()):
                raise SystemExit(INVALID)
        elif path.stat().st_size != len(value):
            raise SystemExit(INVALID)

    reader = (demo / "reader_password").read_bytes()
    if not re.fullmatch(rb"[0-9a-f]{64}", reader):
        raise SystemExit(INVALID)
    same_db = (api / "db_password").read_bytes() == (postgres / "db_password").read_bytes()
    same_reader = (api / "demo_url").read_bytes() == demo_url(reader.decode()).encode()
    if not same_db or not same_reader:
        raise SystemExit("Mismatched secrets; restore all matching volumes before startup.")


def bootstrap(root: Path, *, rotate: bool = False) -> None:
    api, postgres, demo = (root / name for name in ("api", "postgres", "demo"))
    # Debian PostgreSQL images re-read POSTGRES_PASSWORD_FILE as postgres.
    owners = {api: 10001, postgres: 999, demo: 999}
    for directory, uid in owners.items():
        directory.chmod(0o700)
        os.chown(directory, uid, uid)

    key = api / "api_key"
    db_password = secrets.token_hex(32)
    reader = secrets.token_hex(32)
    values = {
        key: "anchor_local_" + secrets.token_urlsafe(32),
        api / "encryption_key": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii"),
        api / "db_password": db_password,
        postgres / "db_password": db_password,
        demo / "admin_password": secrets.token_hex(32),
        demo / "reader_password": reader,
        api / "demo_url": demo_url(reader),
    }

    if rotate or any(path.exists() or path.is_symlink() for path in values):
        validate(values, api, postgres, demo)
        if rotate:
            replace_key(key, values[key], owners[api])
            return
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
    parser = argparse.ArgumentParser()
    parser.add_argument("action", nargs="?", choices=("init", "rotate-key"), default="init")
    os.umask(0o077)
    bootstrap(Path("/secrets"), rotate=parser.parse_args().action == "rotate-key")
