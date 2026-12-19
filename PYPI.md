# PackReady

Check a folder for missing assets before sharing it or going offline. Scan Markdown notes, HTML, CSS, SVG, notebooks, Office documents, playlists and game assets. Requires Python 3.11 or newer and has no third-party runtime dependencies.

## Install

Use Python 3.11 or newer in a virtual environment.

```sh
python -m pip install packready
```

## Check Markdown paths in CI

Run `packready check-links .` in a clean checkout. It checks local files referenced by Markdown, including links inside footnotes, without fetching external URLs or failing on remote badges. It checks file paths, not heading anchors. It fails on missing references, case mismatches, incomplete scans or an empty Markdown inventory.

For offline trips use `packready scan docs --fail-on blockers` to include other supported formats and flag remote assets too.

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
