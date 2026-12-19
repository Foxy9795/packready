# PackReady

Check a folder for missing assets before sharing it or going offline. Scan Markdown notes, HTML, CSS, SVG, notebooks, Office documents, playlists and game assets. Requires Python 3.11 or newer and has no third-party runtime dependencies.

## Install

When installing from PyPI, use `python -m pip install packready`. To install a specific release directly from GitHub, use this line in a requirements file:

```text
packready @ https://github.com/Foxy9795/packready/releases/download/v0.3.0/packready-0.3.0-py3-none-any.whl#sha256=1773c68a6a89f1fe55a2d82fe86388b9726ea872f68b7965f8321453dd11e7d5
```

## Run a check in CI

```sh
packready formats
packready scan docs --fail-on blockers
```

The second command exits with status 1 if there are blockers. Check coverage separately. An inventory with no parsed sources cannot establish that all assets are available.

## Use the scanner in a Python project

```python
from packready.scanner import scan

report = scan("docs")
if not report["summary"]["sources"]:
    raise SystemExit("No supported sources were parsed")
for finding in report["findings"]:
    print(finding["severity"], finding["target"])
if report["summary"]["blockers"]:
    raise SystemExit(1)
```

Pass a local folder. The scanner reads supported files and checks references against the local inventory. It does not fetch web URLs or execute source code. Treat exported reports as private if they include sensitive file names or references.

## Try the dashboard

Run `packready ui --sample` for a sample project with deliberate mistakes. Run `packready ui` to choose your own folder.

[Supported formats](https://github.com/Foxy9795/packready#what-it-checks) · [Coverage limits](https://github.com/Foxy9795/packready/blob/main/docs/coverage.md) · [Report a problem](https://github.com/Foxy9795/packready/issues)
