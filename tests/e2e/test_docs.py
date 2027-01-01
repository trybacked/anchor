"""Documentation that cannot rot: links resolve, samples parse, nothing secret is embedded."""

import ast
import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[2]
PAGES = [
    *ROOT.glob("*.md"),
    *(ROOT / "docs").rglob("*.md"),
    *(ROOT / "examples").rglob("*.md"),
    *(ROOT / "packages").glob("*/*.md"),
    *(ROOT / "apps").glob("*/*.md"),
]


def heading_ids(path):
    text = re.sub(r"```.*?```", "", path.read_text(encoding="utf8"), flags=re.DOTALL)
    for title in re.findall(r"^#{1,6} (.+)$", text, re.MULTILINE):
        yield re.sub(r"[^\w -]", "", title.lower()).replace(" ", "-")


def test_every_package_and_guide_is_covered():
    names = {path.relative_to(ROOT).as_posix() for path in PAGES}
    assert {
        "README.md",
        "MIGRATION.md",
        "CONTRIBUTING.md",
        "docs/README.md",
        "docs/models.md",
        "packages/engine/README.md",
        "apps/server/README.md",
    } <= names
    index = (ROOT / "docs" / "README.md").read_text(encoding="utf8")
    for page in (ROOT / "docs").glob("*.md"):
        assert page.name == "README.md" or f"({page.name})" in index, f"{page.name} is not indexed"


def test_local_documentation_links():
    for path in PAGES:
        text = path.read_text(encoding="utf8")
        for target in re.findall(r'(?:\]\(|(?:href|src|srcset)=")([^)"\s]+)', text):
            if target.startswith(("http://", "https://", "mailto:")):
                continue
            name, _, fragment = unquote(target).partition("#")
            destination = path.parent / name if name else path
            assert destination.exists(), (path.name, target)
            if fragment and destination.suffix == ".md":
                assert fragment in heading_ids(destination), (path.name, target)


def test_documentation_contains_no_embedded_credentials():
    patterns = (
        r"anchor_(?:live_|local_|test_)?[A-Za-z0-9_-]{32,}",
        r"postgres(?:ql)?://[^:\s]+:[A-Za-z0-9%_-]+@",
        r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----",
        r"(?:nvapi-|sk-|sk-ant-)[A-Za-z0-9_-]{20,}",
    )
    for path in [*PAGES, ROOT / ".env.example", ROOT / "compose.yaml"]:
        text = path.read_text(encoding="utf8")
        for pattern in patterns:
            if re.search(pattern, text):
                raise AssertionError(f"Possible credential in {path.name}")


def test_documentation_names_no_model_it_cannot_vouch_for():
    """Model ids go stale within months. Guides tell readers to list what their key offers."""
    dated = re.compile(r"\b(?:gpt-\d|claude-(?:opus|sonnet|haiku|fable)-\d|o\d-(?:mini|pro))", re.I)
    for path in PAGES:
        found = dated.findall(path.read_text(encoding="utf8"))
        assert not found, f"{path.name} hard-codes model ids: {sorted(set(found))}"


def test_shell_samples_survive_being_pasted_into_zsh():
    """macOS terminals run zsh, which does not treat ``#`` as a comment at the prompt."""
    for path in PAGES:
        text = path.read_text(encoding="utf8")
        for block in re.findall(r"```(?:sh|bash|shell)\n(.*?)```", text, flags=re.DOTALL):
            for line in block.splitlines():
                assert not re.search(r"(?:^|\s)#", line), f"{path.name}: {line}"


def test_readme_contract():
    text = (ROOT / "README.md").read_text(encoding="utf8")
    assert re.findall(r"^## (.+)$", text, re.MULTILINE) == [
        "What it does",
        "Does it help?",
        "Quickstart",
        "Use it from code",
        "What gets built",
        "Repository",
        "Status",
        "Deployment options",
        "Documentation",
        "Contributing",
        "License and acknowledgements",
    ]
    (example,) = re.findall(r"```python\n(.*?)```", text, flags=re.DOTALL)
    ast.parse(example)
    assert "anchor.connect" in example and ".wait()" in example
    help_text = subprocess.check_output([sys.executable, "-m", "anchor.cli", "--help"], text=True)
    commands = re.findall(r"^anchor ([a-z-]+)", text, flags=re.MULTILINE)
    assert {"connect", "upload", "models", "build", "ask"} <= set(commands)
    for command in commands:
        assert command in help_text


def test_the_readme_quotes_the_published_results():
    text = (ROOT / "README.md").read_text(encoding="utf8")
    results = (ROOT / "benchmarks" / "RESULTS.md").read_text(encoding="utf8")
    for quoted, published in {"42%": "41.9%", "96%": "95.6%", "97%": "96.9%"}.items():
        assert quoted in text and f"**{published}**" in results


def test_cli_reference_lists_every_command():
    help_text = subprocess.check_output([sys.executable, "-m", "anchor.cli", "--help"], text=True)
    commands = set(re.findall(r"^    ([a-z][a-z-]+)", help_text, flags=re.MULTILINE))
    reference = (ROOT / "docs" / "cli.md").read_text(encoding="utf8")
    documented = set(re.findall(r"`([a-z][a-z-]+)[ `]", reference))
    assert len(commands) >= 25 and commands <= documented, sorted(commands - documented)


def test_configuration_reference_matches_the_code():
    """Every ANCHOR_ variable the server or the engine reads is documented, and vice versa."""
    sources = [
        *(ROOT / "apps/server/src").rglob("*.py"),
        *(ROOT / "packages/engine/src").rglob("*.py"),
    ]
    read = set()
    for path in sources:
        read |= set(re.findall(r'"(ANCHOR_[A-Z_]+)"', path.read_text(encoding="utf8")))
    documented = set(
        re.findall(
            r"`(ANCHOR_[A-Z_]+)`", (ROOT / "docs/configuration.md").read_text(encoding="utf8")
        )
    )
    clients = {"ANCHOR_BASE_URL", "ANCHOR_TIMEOUT"}
    compose = {"ANCHOR_HOST_PORT", "ANCHOR_DEMO_REPLICAS", "ANCHOR_METADATA_VOLUME"}
    assert read - documented == set(), "undocumented settings"
    assert documented - read - clients - compose == set(), "documented settings nothing reads"


def test_api_reference_lists_every_operation_and_error_code():
    contract = json.loads((ROOT / "docs/openapi.json").read_text(encoding="utf8"))
    reference = (ROOT / "docs/api.md").read_text(encoding="utf8")
    for path in contract["paths"]:
        assert f"`{path}" in reference, f"{path} is missing from docs/api.md"
    codes = set()
    for path in (ROOT / "apps/server/src").rglob("*.py"):
        codes |= set(
            re.findall(r'ApiError\(\s*\d{3},\s*"([a-z_]+)"', path.read_text(encoding="utf8"))
        )
    for path in (ROOT / "packages/engine/src").rglob("*.py"):
        codes |= set(re.findall(r'^\s+code = "([a-z_]+)"', path.read_text(encoding="utf8"), re.M))
    # Operator-facing failures and internals that never reach a workspace key.
    internal = {
        "credential_error", "decryption_failed", "snapshot_corrupt", "tenant_required",
        "missing_workspace", "key_conflict", "reserved_tenant", "engine_error",
        "invalid_configuration", "cancelled", "invalid_ontology",
    }  # fmt: skip
    missing = {code for code in codes - internal if f"`{code}`" not in reference}
    assert not missing, sorted(missing)
