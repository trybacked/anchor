import ast
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
PAGES = [
    *ROOT.glob("*.md"),
    *(ROOT / "docs").rglob("*.md"),
    *(ROOT / "engine").rglob("*.md"),
    *(ROOT / "examples").rglob("*.md"),
    *(ROOT / "packages").glob("*/*.md"),
    *(ROOT / "packages/python/cli").glob("*.md"),
]


def heading_ids(path):
    text = re.sub(r"```.*?```", "", path.read_text(encoding="utf8"), flags=re.DOTALL)
    for title in re.findall(r"^#{1,6} (.+)$", text, re.MULTILINE):
        yield re.sub(r"[^\w -]", "", title.lower()).replace(" ", "-")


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
        r"(?:nvapi-|sk-)[A-Za-z0-9_-]{20,}",
    )
    for path in PAGES:
        text = path.read_text(encoding="utf8")
        for pattern in patterns:
            if re.search(pattern, text):
                raise AssertionError(f"Possible credential in {path.name}")


def test_readme_contract():
    text = (ROOT / "README.md").read_text(encoding="utf8")
    assert re.findall(r"^## (.+)$", text, re.MULTILINE) == [
        "Quickstart",
        "SDK examples",
        "Core capabilities",
        "How it works",
        "Integrations",
        "Deployment options",
        "Self-hosting",
        "Documentation",
        "Contributing",
        "License and acknowledgements",
    ]
    assert "docker compose" not in text.split("## Deployment options")[0].lower()
    (example,) = re.findall(r"```python\n(.*?)```", text, flags=re.DOTALL)
    ast.parse(example)
    assert "anchor.connect" in example and "job.wait" in example
    help_text = subprocess.check_output(
        [sys.executable, "-m", "anchor.cli", "--help"], text=True
    )
    for command in re.findall(r"^anchor ([a-z-]+)", text, flags=re.MULTILINE):
        assert command in help_text
