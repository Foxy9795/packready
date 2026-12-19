"""Exercise the installed wheel as a downstream user, outside the checkout."""

import json
import os
import subprocess
import tempfile
from importlib.metadata import version
from pathlib import Path

from packready import __version__
from packready.scanner import scan

assert version("packready") == __version__
if os.environ.get("GITHUB_REF_TYPE") == "tag":
    assert os.environ["GITHUB_REF_NAME"] == f"v{__version__}"

with tempfile.TemporaryDirectory() as folder:
    root = Path(folder)
    (root / "index.md").write_text("![Photo](photo.png)", encoding="utf-8")
    report = scan(root)
    assert report["summary"]["sources"] == 1
    assert report["summary"]["blockers"] == 1
    assert report["findings"][0]["target"] == "photo.png"
    command = ["packready", "scan", folder, "--fail-on", "blockers", "--json", "-"]
    before = subprocess.run(command, capture_output=True, check=False)
    assert before.returncode == 1 and json.loads(before.stdout)["status"] == "blocked"
    (root / "photo.png").write_bytes(b"fixture")
    assert scan(root)["status"] == "clear"
    assert json.loads(subprocess.check_output(command))["status"] == "clear"
    assert scan(root)["summary"]["resolved"] == 1
print(f"PackReady {__version__} passed the installed CLI and library checks.")
