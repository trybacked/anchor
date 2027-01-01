"""A PostgreSQL of its own for the bench, in one folder, with the databases of the test."""

from __future__ import annotations

import json
import secrets
import socket
from pathlib import Path
from types import TracebackType
from typing import Self

import psycopg

from .database import Database, create, start_cluster, stop_cluster
from .organizations import GROUP, Organization, load_all

HOME = Path(".bench")


class Bench:
    """Started when needed, stopped at the end unless it was already running."""

    def __init__(self, directory: Path = HOME):
        self.directory = directory.resolve()
        self.directory.mkdir(parents=True, exist_ok=True)
        self._file = self.directory / "state.json"
        self._companies = {organization.id: organization for organization in load_all()}
        self._addresses: dict[str, str] = {}
        self._started = False
        if self._file.exists():
            state = json.loads(self._file.read_text(encoding="utf-8"))
        else:
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                state = {"port": probe.getsockname()[1], "password": secrets.token_urlsafe(24)}
        self._port, self._password = int(state["port"]), str(state["password"])
        self._addresses = dict(state.get("databases", {}))
        self.admin = str(state.get("admin", ""))

    def __enter__(self) -> Self:
        if not self._answers():
            self.admin = start_cluster(self.directory / "postgres", self._port, self._password)
            self._started = True
            self._save()
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        if self._started:
            stop_cluster(self.directory / "postgres")

    def _answers(self) -> bool:
        try:
            with psycopg.connect(self.admin, connect_timeout=2):
                return bool(self.admin)
        except psycopg.Error:
            return False

    def _save(self) -> None:
        self._file.touch(mode=0o600)
        state = {
            "port": self._port,
            "password": self._password,
            "admin": self.admin,
            "databases": self._addresses,
        }
        self._file.write_text(json.dumps(state, indent=1), encoding="utf-8")

    def address(self, name: str) -> str:
        """The read-only address of one company's database, or of the whole group's."""
        if name not in self._addresses:
            members: list[tuple[Organization, str | None]] = (
                [(company, company.group_schema) for company in self._companies.values()]
                if name == GROUP
                else [(self._companies[name], None)]
            )
            self._addresses[name] = create(self.admin, f"bench_{name}", members, self._password)
            self._save()
        return self._addresses[name]

    def database(self, name: str) -> Database:
        today = next(iter(self._companies.values())).today
        if name in self._companies:
            today = self._companies[name].today
        return Database(self.address(name), today)
