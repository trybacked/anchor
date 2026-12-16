import os
import subprocess
import sys
from pathlib import Path


def test_clean_wheel_install(tmp_path):
    package = Path(__file__).resolve().parents[1] / "packages" / "python"
    env = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith("ANCHOR_")
        and name not in {"DATABASE_URL", "PYTHONPATH", "VIRTUAL_ENV"}
    }

    def run(*args):
        return subprocess.run(
            args, check=True, cwd=tmp_path, env=env, text=True, stdout=subprocess.PIPE
        ).stdout

    run("uv", "build", package, "--python", sys.executable, "--out-dir", tmp_path)
    (wheel,) = tmp_path.glob("trybacked_anchor-1.0.0rc1-*.whl")
    run("uv", "venv", "--python", sys.executable, "clean")
    scripts = tmp_path / "clean" / ("Scripts" if os.name == "nt" else "bin")
    python = scripts / ("python.exe" if os.name == "nt" else "python")
    run("uv", "pip", "install", "--python", python, wheel)
    env["ANCHOR_API_KEY"] = "anchor_live_fixture"
    run(
        python,
        "-I",
        "-c",
        """
from importlib.metadata import distribution
from pathlib import Path
import anchor
import httpx

dist = distribution("trybacked-anchor")
assert dist.version == "1.0.0rc1"
assert Path(anchor.__file__).with_name("py.typed").exists()
assert any(path.name == "LICENSE" for path in dist.files)
def respond(request):
    assert str(request.url) == "https://api.backed.app/v1/readiness"
    return httpx.Response(200, json={"ready": False, "build_id": None})
with anchor.Anchor(transport=httpx.MockTransport(respond)) as client:
    assert not client.readiness().ready
""",
    )
    cli = scripts / ("anchor.exe" if os.name == "nt" else "anchor")
    assert "doctor" in run(cli, "--help")
