"""Opt-in live Compose checks. See docs/acceptance.md for prerequisites."""

import json
import os
import re
import subprocess
import sys
import time
from decimal import Decimal
from hashlib import sha256
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from anchor import Anchor, Answer, APIError

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "http://127.0.0.1:8000"
QUESTION = "What is net revenue for completed orders after refunds?"
ROLES = ("REASONING", "NON_REASONING", "EMBED", "RERANK")
PRIVATE = tuple(
    IPv4Network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
)


def require(condition: bool) -> None:
    if not condition:
        raise ValueError


class ComposeFailure(Exception):
    def __init__(self, stage: str, code: int, stderr: bytes, stdout: bytes):
        self.stage = stage
        self.code = code
        self.hint = compose_hint(code, stderr, stdout)


def compose_hint(code: int, stderr: bytes, stdout: bytes) -> str:
    text = b"\n".join((stderr, stdout)).decode(errors="replace")
    for line in text.splitlines():
        hint = line.strip()
        if not hint or hint.startswith("#"):
            continue
        lower = hint.lower()
        if any(
            token in lower
            for token in (
                "requires buildkit",
                "too many requests",
                "429",
                "address pools",
                "cannot connect to the docker daemon",
                "unknown flag",
                "error response from daemon",
                "failed to solve",
                "failed to resolve",
            )
        ):
            return hint[:240]
    return f"docker compose exited {code}"


def environment(e2e: bool) -> dict[str, str]:
    env = {
        k: v for k, v in os.environ.items() if not k.startswith(("COMPOSE_", "ANCHOR_"))
    }
    env.update(
        COMPOSE_DISABLE_ENV_FILE="1",
        ANCHOR_ALLOWED_SOURCES="demo:5432",
        ANCHOR_MODELS_ENABLED="true" if e2e else "false",
        DOCKER_BUILDKIT="1",
        COMPOSE_DOCKER_CLI_BUILD="1",
    )
    for role in ("DEFAULT_MODELS", *ROLES):
        for field in ("ENDPOINT", "MODEL", "API_KEY"):
            name = f"{role}_{field}"
            env[name] = ""
            if e2e and role in ROLES:
                value = os.environ[f"ACCEPTANCE_{name}"]
                require(bool(value.strip()))
                env[name] = value
        if e2e and role in ROLES:
            url = urlsplit(env[f"{role}_ENDPOINT"])
            require(
                url.scheme in ("http", "https")
                and not url.username
                and not url.password
            )
            require(bool(url.hostname) and not url.query and not url.fragment)
            if url.hostname != "host.docker.internal":
                address = IPv4Address(url.hostname)
                require(any(address in net for net in PRIVATE))
    return env


class Stack:
    def __init__(self, e2e: bool):
        self.project = f"anchor-acceptance-{uuid4().hex}"
        self.env = environment(e2e)
        self.stage = "compose"

    def compose(
        self,
        *args: str,
        stage: str | None = None,
        check: bool = True,
        timeout: int = 30,
        stdin: bytes = b"",
    ) -> str:
        result = subprocess.run(
            [
                "docker",
                "compose",
                "-f",
                "docker-compose.yml",
                "-p",
                self.project,
                *args,
            ],
            cwd=ROOT,
            env=self.env,
            input=stdin,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
        if result.returncode != 0 and check:
            raise ComposeFailure(
                stage or self.stage,
                result.returncode,
                result.stderr,
                result.stdout,
            )
        return result.stdout.decode().strip()

    def compose_up(self) -> None:
        delays = (0, 25, 50)
        last: ComposeFailure | None = None
        self.stage = "compose up"
        for wait in delays:
            if wait:
                time.sleep(wait)
            try:
                self.compose(
                    "up",
                    "-d",
                    "--build",
                    "--wait",
                    "--wait-timeout",
                    "240",
                    timeout=1800,
                    stage=self.stage,
                )
                return
            except ComposeFailure as exc:
                last = exc
                if "too many requests" not in exc.hint.lower() and "429" not in exc.hint:
                    raise
        if last is not None:
            raise last

    def secret(self, name: str) -> str:
        return self.compose("exec", "-T", "api", "cat", f"/run/anchor/{name}")

    def reference(self) -> Decimal:
        value = self.compose(
            "exec",
            "-T",
            "demo",
            "sh",
            "-ec",
            'export PGPASSWORD="$(cat /run/anchor/reader_password)"; '
            "exec psql -XqAtw -v ON_ERROR_STOP=1 -h 127.0.0.1 -U anchor_reader -d anchor_demo",
            stdin=(ROOT / "examples/reference.sql").read_bytes(),
        )
        return number(value)


def number(value: object) -> Decimal:
    text = str(value).strip()
    require(re.fullmatch(r"[+-]?[0-9]+(?:\.[0-9]+)?", text) is not None)
    return Decimal(text)


def revenue(result: Answer) -> Decimal:
    # Structured results are authoritative. Never match one number among many.
    if not result.rows:
        return number(result.answer)
    (row,) = result.rows
    if isinstance(row, dict):
        (row,) = row.values()
    elif isinstance(row, list):
        (row,) = row
    return number(row)


def check_startup() -> None:
    with httpx.Client(base_url=ORIGIN, timeout=5, trust_env=False) as http:
        health = http.get("/v1/health")
        require(health.status_code == 200 and health.json()["status"] == "ok")
        spec = json.loads((ROOT / "docs/openapi.json").read_text(encoding="utf8"))
        require(health.headers["X-Anchor-Version"] == spec["info"]["version"])
        require(http.get("/openapi.json").json() == spec)
        for headers in ({}, {"Authorization": "Bearer invalid"}):
            require(http.get("/v1/readiness", headers=headers).status_code == 401)


def check_clients(key: str) -> None:
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper() in {"PATH", "SYSTEMROOT", "TEMP", "TMP"}
    }
    env.update(ANCHOR_API_KEY=key, ANCHOR_BASE_URL=ORIGIN)

    def run(*args):
        return subprocess.run(
            args,
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
            check=True,
        ).stdout

    doctor = json.loads(run(sys.executable, "-m", "anchor.cli", "doctor"))
    require(doctor == {"authenticated": True, "ready": False})
    if (ROOT / "packages/typescript/dist/index.js").is_file():
        result = run(
            "node",
            "--experimental-strip-types",
            "packages/typescript/examples/quickstart.ts",
        )
        require("Connected: anchor_demo" in result and key not in result)


def check_models(client: Anchor, source_id: str, expected: Decimal) -> None:
    print("Checking build and publication", flush=True)
    job = client.build(source_id=source_id).wait(timeout=7200)
    require(job.status == "ready" and job.source_id == source_id and bool(job.digest))
    published = client.readiness()
    require(published.ready and published.build_id == job.id)

    print("Checking generated ontology and search", flush=True)
    terms = client.terms(limit=100)
    ids = {term.id for term in terms.items}
    require(0 < len(ids) == len(terms.items) == terms.total and "" not in ids)
    require(
        all(t.generation_status == "generated" and t.represents for t in terms.items)
    )
    relationships = client.relationships(limit=100)
    require(
        bool(relationships.items) and all(r.kind.strip() for r in relationships.items)
    )
    hits = client.search("money returned to buyers", limit=3)
    require(0 < len(hits.items) <= 3 and all(t.id in ids for t in hits.items))

    print("Checking net revenue against the demo reader", flush=True)
    result = client.ask(
        f"{QUESTION} Return a single numeric value without prose or currency symbols."
    )
    require(revenue(result) == expected)

    print("Checking export integrity", flush=True)
    native = client.export(digest=job.digest)
    require(bool(native.strip()) and sha256(native).hexdigest() == job.digest)


def run(e2e: bool, stage: dict[str, str]) -> None:
    stack = Stack(e2e)
    print(f"Starting {stack.project}", flush=True)
    try:
        stage["name"] = "compose up"
        stack.compose_up()
        stage["name"] = "health and authentication"
        print("Checking health and authentication", flush=True)
        check_startup()
        with Anchor(api_key=stack.secret("api_key"), base_url=ORIGIN) as client:
            initial = client.readiness()
            require(
                not initial.ready
                and initial.build_id is None
                and client.sources().total == 0
            )
            stage["name"] = "demo source registration"
            print("Checking demo source registration", flush=True)
            source = client.connect(url=stack.secret("demo_url"))
            require(
                (source.host, source.port, source.database)
                == ("demo", 5432, "anchor_demo")
            )
            require(source.status == "connected" and client.source(source.id) == source)
            require(client.sources().items == [source])
            stage["name"] = "installed CLI and TypeScript quickstart"
            print("Checking installed CLI and available TypeScript build", flush=True)
            check_clients(stack.secret("api_key"))
            if e2e:
                check_models(client, source.id, stack.reference())
            else:
                try:
                    client.build(source.id)
                except APIError as exc:
                    require(exc.status == 503 and exc.code == "models_disabled")
                else:
                    raise ValueError("Unexpected build without a provider")
                stage["name"] = "reference SQL and native catalog"
                print(
                    "Checking reference SQL, migrations and native catalog", flush=True
                )
                require(stack.reference() == Decimal("140.00"))
                stack.compose(
                    "exec",
                    "-T",
                    "api",
                    "python",
                    "-",
                    stdin=(ROOT / "tests/catalog_smoke.py").read_bytes(),
                    timeout=420,
                )
                client.remove_source(source.id)
                require(client.sources().total == 0)
    finally:
        try:
            stack.stage = "compose stop"
            stack.compose("stop", "--timeout", "15", timeout=90, check=False)
        except subprocess.TimeoutExpired:
            pass


def main(args: list[str]) -> int:
    if not args:
        print("SKIP: pass --startup to run live Compose checks.")
        return 0
    if args not in (["--startup"], ["--startup", "--non-billable-e2e"]):
        print("Usage: acceptance.py --startup [--non-billable-e2e]")
        return 2
    stage = {"name": "startup"}
    try:
        run("--non-billable-e2e" in args, stage)
    except ComposeFailure as exc:
        print(f"FAIL: stage {exc.stage}: {exc.hint}", flush=True)
        return 1
    except (Exception, KeyboardInterrupt):  # noqa: BLE001
        # Compose, SDK and validation exceptions can all include private payloads.
        print(
            f"FAIL: stage {stage['name']}: check configuration and project stop status.",
            flush=True,
        )
        return 1
    print("PASS: acceptance checks completed; project stopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
