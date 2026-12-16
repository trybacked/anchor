import ast
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_readme_contract():
    text = (ROOT / "README.md").read_text(encoding="utf8")
    for target in re.findall(r"\]\(([^)]+)\)", text):
        if not target.startswith(("http://", "https://", "#")):
            assert (ROOT / target.split("#")[0]).is_file(), target
    (example,) = re.findall(r"```python\n(.*?)```", text, flags=re.DOTALL)
    ast.parse(example)
    assert "anchor.connect" in example and "job.wait" in example
    help_text = subprocess.check_output(
        [sys.executable, "-m", "anchor.cli", "--help"], text=True
    )
    for command in re.findall(r"^anchor ([a-z-]+)", text, flags=re.MULTILINE):
        assert command in help_text
