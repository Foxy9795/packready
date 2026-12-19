"""Command-line entry points for scanning, verifying copies and the local dashboard."""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

from . import __version__
from .manifest import read_report, verify
from .office import OFFICE_FORMATS
from .readers import READERS
from .scanner import markdown_links, sample, scan


def _write(path: Path, data: bytes, overwrite: bool):
    """Publish only a complete report. Preserve an existing destination by default."""
    if not overwrite and os.path.lexists(path):
        raise ValueError(f"Report already exists: {path}. Choose another name or pass --force.")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
        except BaseException:
            stream.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        if overwrite:
            temporary.replace(path)
        elif os.name == "nt":
            temporary.rename(path)
        else:
            os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _terminal(value: str) -> str:
    return "".join(c if c.isprintable() else "?" for c in value)


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"


def _print_report(report):
    stats = report["summary"]
    print(f"PackReady · {_terminal(report['project'])} · {report['status']}")
    print(
        f"{stats['local_files']} of {_count(stats['files'], 'file')} local · "
        f"{_count(stats['sources'], 'source')} inspected · {_count(stats['references'], 'reference')}"
    )
    print(f"{_count(stats['blockers'], 'blocker')} · {stats['review']} to review · {stats['excluded']} excluded")
    if stats["cloud_files"]:
        print(f"Cloud file sizes total {stats['cloud_bytes']:,} bytes. Download size may differ.")
    if not stats["sources"]:
        print("Inventory only. No supported source files were parsed.")
    for issue in report["findings"]:
        print(f"\n[{issue['title']}] {_terminal(issue['target'])}")
        if issue["hint"]:
            print(f"  {_terminal(issue['hint'])}")
        for source in issue["sources"][:5]:
            line = f":{source['line']}" if source["line"] else ""
            part = f" · {_terminal(source['part'])}" if source.get("part") else ""
            print(f"  {_terminal(source['file'])}{part}{line}")
        if issue["occurrences"] > 5:
            print(f"  {issue['occurrences']} references in total")
        print(f"  {issue['action']}")


def _check_links(options):
    report = markdown_links(options.folder, exclude=options.exclude)
    count = report["summary"]["sources"]
    if not count:
        print("No readable Markdown sources found.")
    failed = not count
    for item in report["findings"]:
        if item["kind"] == "remote":
            continue
        failed = True
        print(f"[{item['title']}] {_terminal(item['target'])}")
        for source in item["sources"]:
            print(f"  {_terminal(source['file'])}:{source['line'] or '?'}")
        if item["sources_truncated"]:
            print(f"  {item['occurrences']} references in total")
    print(f"Checked {_count(count, 'Markdown source')} for local references.")
    return int(failed)


def _scan(options):
    if options.sample and options.folder is not None:
        raise ValueError("Choose either a folder or --sample.")
    settings = {"exclude": options.exclude, "hashes": options.hash}
    report = sample(**settings) if options.sample else scan(options.folder or Path.cwd(), **settings)
    destinations = [Path(item) for item in (options.html, options.json) if item and item != "-"]
    if len({path.absolute() for path in destinations}) < len(destinations):
        raise ValueError("Choose separate HTML and JSON destinations.")
    if options.html == "-":
        raise ValueError("Choose a filename for the HTML report.")
    if not options.force and any(os.path.lexists(path) for path in destinations):
        raise ValueError("Report already exists. Choose another name or pass --force.")
    if options.html:
        from .report import render

        _write(Path(options.html), render(report), options.force)
    if options.json:
        content = json.dumps(report, indent=2, allow_nan=False) + "\n"
        if options.json == "-":
            sys.stdout.write(content)
        else:
            _write(Path(options.json), content.encode("utf-8"), options.force)
    if options.json != "-":
        _print_report(report)
    if options.fail_on == "any":
        return int(report["status"] != "clear")
    return int(options.fail_on == "blockers" and report["summary"]["blockers"] > 0)


def _verify(options):
    result = verify(options.folder, read_report(options.manifest), exclude=options.exclude)
    if options.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"{result['matched']} of {result['expected']} recorded files matched by SHA-256.")
        for key in ("changed", "missing", "extra", "unverified"):
            for path in result[key]:
                print(f"{key}: {_terminal(path)}")
        if result["partial"]:
            print("Some directories or files could not be inspected.")
        print(f"Current offline check: {result['readiness']}.")
    return 0 if result["match"] else 1


def _print_formats():
    formats: dict[str, list[str]] = {}
    for pattern, (name, _) in READERS.items():
        formats.setdefault(name, []).append(pattern)
    for extension, name in OFFICE_FORMATS.items():
        formats.setdefault(name, []).append(extension)
    for name in sorted(formats, key=str.casefold):
        print(f"{name}: {', '.join(sorted(formats[name]))}")


def _parser():
    parser = argparse.ArgumentParser(
        prog="packready", description="Check a project before going offline."
    )
    parser.add_argument("--version", action="version", version=f"PackReady {__version__}")
    modes = parser.add_subparsers(dest="mode")
    dashboard = modes.add_parser("ui", help="Open the local dashboard (default)")
    dashboard.add_argument("folder", nargs="?", type=Path, help="Initial project folder")
    dashboard.add_argument("--sample", action="store_true", help="Scan the bundled sample")
    dashboard.add_argument("--no-browser", action="store_true", help="Only print the local URL")
    modes.add_parser("formats", help="List recognized file extensions and filenames")
    links = modes.add_parser("check-links", help="Check local Markdown paths without fetching URLs")
    links.add_argument("folder", nargs="?", type=Path, default=Path.cwd())
    check = modes.add_parser("scan", help="Scan a local project or the sample")
    check.add_argument(
        "folder", nargs="?", type=Path, help="Project directory (default: current folder)"
    )
    check.add_argument("--sample", action="store_true", help="Scan the bundled sample")
    check.add_argument("--json", metavar="FILE", help="Save JSON or write to stdout with -")
    check.add_argument("--html", metavar="FILE", help="Save a self-contained interactive report")
    check.add_argument(
        "--hash", action="store_true", help="Hash every local file to verify a copy later"
    )
    check.add_argument("--force", action="store_true", help="Replace existing report files")
    check.add_argument(
        "--fail-on",
        choices=("none", "blockers", "any"),
        default="none",
        help="Exit 1 for blockers, or for any result other than clear",
    )
    compare = modes.add_parser("verify", help="Check a copy against a JSON report from scan --hash")
    compare.add_argument("folder", type=Path)
    compare.add_argument("manifest", type=Path, help="Reference JSON report")
    compare.add_argument("--json", action="store_true", help="Write machine-readable differences")
    bundle = modes.add_parser("bundle", help="Make a verified travel ZIP outside the source folder")
    bundle.add_argument("folder", type=Path)
    bundle.add_argument("destination", type=Path, help="New local .zip destination")
    for command in (check, compare, bundle, links):
        command.add_argument(
            "--exclude",
            action="append",
            default=[],
            metavar="GLOB",
            help="Skip a name or project-relative glob, repeatable",
        )
    return parser


def main(argv=None):
    parser = _parser()
    options = parser.parse_args(argv)
    if not options.mode:
        options = parser.parse_args(["ui"])
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    try:
        if options.mode == "formats":
            _print_formats()
            return 0
        if options.mode == "check-links":
            return _check_links(options)
        if options.mode == "scan":
            return _scan(options)
        if options.mode == "verify":
            return _verify(options)
        if options.mode == "bundle":
            from .bundle import create_bundle

            report = create_bundle(options.folder, options.destination, exclude=options.exclude)
            bundle = report["bundle"]
            print(f"Verified {bundle['verified']} files in {_terminal(bundle['name'])}.")
            print(
                f"Manual checks: {report['summary']['review']}. Excluded entries: {report['summary']['excluded']}."
            )
            return 0
        if options.sample and options.folder is not None:
            raise ValueError("Choose either a folder or --sample.")
        from .ui import serve

        serve(options.folder, use_sample=options.sample, launch=not options.no_browser)
        return 0
    except (OSError, ValueError) as exc:
        print(f"PackReady: {_terminal(str(exc))}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
