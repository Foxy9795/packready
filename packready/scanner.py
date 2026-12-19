"""Build a read-only inventory, then check references using only that inventory."""

from __future__ import annotations

import fnmatch
import hashlib
import os
import platform
import time
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from threading import Event

from . import __version__, storage
from .office import MAX_PACKAGE, OFFICE_FORMATS, OfficeError, read_office
from .readers import READERS, Reference, reader_for
from .reasons import REASONS
from .resolve import Index

MAX_ENTRIES = 100_000
MAX_REFERENCES = 100_000
MAX_SOURCE = 4 * 1024 * 1024
MAX_LINE = 128 * 1024
MAX_LOCATIONS = 40
DEFAULT_SKIPS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "node_modules",
        "__pycache__",
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
        ".packready",
        ".DS_Store",
        "Thumbs.db",
    }
)
OPAQUE_PROJECTS = {".blend", ".blend1", ".prproj", ".aep", ".afdesign", ".indd", ".drp"}
SAMPLE_ROOT = Path(__file__).parent / "sample"


class Cancelled(Exception):
    """The operator cancelled the current scan."""


class _Limit(Exception):
    """A configured bound was reached before all inputs could be checked."""


class _Changed(Exception):
    """File contents changed during inspection."""


def scan(
    folder: Path | str,
    *,
    hashes: bool = False,
    exclude: Iterable[str] = (),
    progress: Callable[[str, int, int], None] | None = None,
    cancel: Event | None = None,
) -> dict:
    """Scan a single chosen local folder. Only relative names appear in the report."""
    root = Path(os.path.abspath(Path(folder).expanduser()))
    drive = storage.check_root(root)
    operation = _Scan(root, hashes, tuple(exclude), progress, cancel)
    if drive == "removable":
        operation.issue("removable", ".")
    return operation.run()


def markdown_links(folder: Path | str, *, exclude: Iterable[str] = ()) -> dict:
    """Index all targets but read only Markdown sources for a local CI check."""
    root = Path(os.path.abspath(Path(folder).expanduser()))
    storage.check_root(root)
    check = _Scan(root, False, tuple(exclude), None, None)
    return check.run(source_suffixes=(".md", ".markdown", ".mdown"))


def sample(**options) -> dict:
    report = scan(SAMPLE_ROOT, **options)
    report["project"] = "Alpine field guide"
    report["sample"] = True
    return report


class _Scan:
    def __init__(self, root, hashes, exclude, progress, cancel):
        self.root = root
        self.hashes = hashes
        self.exclude = exclude
        self.progress = progress
        self.cancel = cancel
        self.started = time.monotonic()
        self.files = {}
        self.directories = {"."}
        self.skipped = set()
        self.partial_folders = {}
        self.findings = {}
        self.formats = Counter()
        self.visited = 0
        self.references = 0
        self.resolved = 0
        self.pending: list[tuple[str, str, int | None, str]] = []
        self.navigation = 0
        self.inspected = 0
        self.partial = False
        self.last_update = 0.0

    def _tick(self, phase="Checking references", *, force=False):
        if self.cancel is not None and self.cancel.is_set():
            raise Cancelled
        if self.progress and (force or time.monotonic() - self.last_update > 0.08):
            self.progress(phase, len(self.files), self.inspected)
            self.last_update = time.monotonic()

    def issue(self, kind, target, *, source=None, line=None, part="", hint="", size=None):
        key = kind, target
        if key not in self.findings:
            self.findings[key] = {
                "kind": kind,
                "target": target,
                **asdict(REASONS[kind]),
                "hint": hint,
                "size": size,
                "sources": [],
                "sources_truncated": False,
                "occurrences": 0,
            }
        item = self.findings[key]
        if source is not None:
            item["occurrences"] += 1
            location = {"file": source, "line": line}
            if part:
                location["part"] = part
            if item["sources_truncated"] or location in item["sources"]:
                return
            if len(item["sources"]) < MAX_LOCATIONS:
                item["sources"].append(location)
            else:
                item["sources_truncated"] = True

    def _excluded(self, relative: str, name: str, directory: bool) -> bool:
        if name in DEFAULT_SKIPS or name.endswith((".packready.json", ".packready.html")):
            return True
        for pattern in self.exclude:
            if pattern.endswith("/") and not directory:
                continue
            glob = pattern.rstrip("/")
            if fnmatch.fnmatchcase(relative if "/" in glob else name, glob):
                return True
        return False

    def _walk(self):
        pending = [(self.root, "")]
        self._tick("Listing files", force=True)
        while pending:
            folder, base = pending.pop()
            try:
                if base:
                    # A subfolder may have been replaced since its parent was enumerated.
                    check = storage.inspect_path(folder)
                    if not check.directory or check.availability != "local":
                        self._unlisted(base, check.availability if check.directory else "unknown")
                        continue
                for entry in storage.children(folder):
                    self._tick("Listing files")
                    self.visited += 1
                    if self.visited > MAX_ENTRIES:
                        raise _Limit
                    relative = f"{base}/{entry.name}" if base else entry.name
                    if self._excluded(relative, entry.name, entry.directory):
                        self.skipped.add(relative)
                        continue
                    if entry.directory:
                        if entry.availability != "local":
                            self._unlisted(relative, entry.availability)
                        else:
                            self.directories.add(relative)
                            pending.append((folder / entry.name, relative))
                        continue
                    self.files[relative] = {
                        "path": relative,
                        "size": entry.size,
                        "availability": entry.availability,
                    }
                    if entry.availability != "local":
                        self.issue(entry.availability, relative, size=entry.size)
            except OSError:
                self._unlisted(base or ".", "unknown")

    def _unlisted(self, relative, kind):
        self.partial_folders[relative] = kind
        self.directories.discard(relative)
        self.issue(kind, relative, hint="The folder contents were not enumerated.")

    def _read(self, record: dict, parse_source: bool, office: bool) -> bytes | list[Reference] | None:
        digest = hashlib.sha256() if self.hashes else None
        contents = bytearray()
        refs = None
        with storage.open_local(self.root / record["path"]) as stream:
            before = os.fstat(stream.fileno())
            if before.st_size != record["size"]:
                raise _Changed
            if digest or parse_source:
                while chunk := stream.read(1024 * 1024):
                    self._tick()
                    if digest:
                        digest.update(chunk)
                    if parse_source:
                        if len(contents) + len(chunk) > MAX_SOURCE:
                            raise _Changed
                        contents.extend(chunk)
            if office:
                stream.seek(0)
                try:
                    refs = read_office(stream, self._tick)
                except OfficeError:
                    self.issue("office", record["path"])
            after = os.fstat(stream.fileno())
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise _Changed
        if digest:
            record["sha256"] = digest.hexdigest()
        return refs if office else bytes(contents)

    def _record_references(self, path, index, refs):
        count = 0
        for ref in refs:
            self._tick()
            if self.references + self.navigation >= MAX_REFERENCES:
                raise _Limit
            result = index.resolve(path, ref)
            if not result:
                continue
            if result.kind == "navigation":
                self.navigation += 1
                continue
            self.references += 1
            count += 1
            target, kind = result.target, result.kind
            if kind == "resolved":
                # Reading or hashing a later file can still change its availability.
                self.pending.append((target, path, ref.line, ref.part))
                continue
            if kind == "excluded":
                if target in self.partial_folders:
                    kind = self.partial_folders[target]
                elif target in self.files:
                    kind = self.files[target]["availability"]
            self.issue(kind, target, source=path, line=ref.line, part=ref.part, hint=result.hint)
        return count

    def _finish_references(self):
        for target, source, line, part in self.pending:
            item = self.files.get(target)
            if not item or item["availability"] == "local":
                self.resolved += 1
            else:
                kind = "unstable" if ("unstable", target) in self.findings else item["availability"]
                self.issue(kind, target, source=source, line=line, part=part)
        self.pending.clear()

    def _inspect(self, path: str, index: Index):
        record = self.files[path]
        if record["availability"] != "local":
            return
        reader = reader_for(path)
        suffix = Path(path).suffix.lower()
        office = OFFICE_FORMATS.get(suffix)
        if suffix in OPAQUE_PROJECTS:
            self.issue("opaque", path)
        if office and record["size"] > MAX_PACKAGE:
            self.issue("office", path, hint="The Office document is larger than 512 MiB.")
            office = None
        if reader and record["size"] > MAX_SOURCE:
            self.issue("large", path)
            reader = None
        if not reader and not office and not self.hashes:
            return
        try:
            raw = self._read(record, bool(reader), bool(office))
        except (OSError, _Changed):
            record["availability"] = "unknown"
            self.issue("unstable", path)
            return
        if office and isinstance(raw, list):
            count = self._record_references(path, index, raw)
            self.formats[office] += 1
            record.update(reader=office, references=count)
            return
        if not reader or not isinstance(raw, bytes):
            return
        name, parse = reader
        try:
            encoding = "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
            text = raw.decode(encoding)
            if "\0" in text:
                raise ValueError("Binary source")
            if name in {"Markdown & Obsidian", "CSS", "Web page"} and any(
                len(line) > MAX_LINE for line in text.splitlines()
            ):
                self.issue("large", path, hint="A single line exceeds 128 KiB.")
                return
            count = self._record_references(path, index, parse(text))
            self.formats[name] += 1
            record.update(reader=name, references=count)
        except (ValueError, TypeError, AssertionError, RecursionError):
            self.issue("unreadable", path)

    def run(self, *, source_suffixes=None):
        try:
            self._walk()
            links = {p for p, item in self.files.items() if item["availability"] == "link"}
            index = Index(
                set(self.files), self.directories, self.skipped | self.partial_folders.keys() | links
            )
            self._tick(force=True)
            for path in sorted(self.files):
                self._tick()
                if source_suffixes and not path.lower().endswith(source_suffixes):
                    continue
                self._inspect(path, index)
                self.inspected += 1
        except _Limit:
            self.partial = True
            self.issue("limit", ".")
        self._tick(force=True)
        self._finish_references()
        return self._report()

    def _report(self):
        findings = sorted(
            self.findings.values(),
            key=lambda f: (
                f["severity"],
                f["title"],
                f["target"].casefold(),
                f["target"],
            ),
        )
        files = [self.files[path] for path in sorted(self.files)]
        local = [f for f in files if f["availability"] == "local"]
        cloud = [f for f in files if f["availability"] == "cloud"]
        blockers = sum(f["severity"] == "blocker" for f in findings)
        status = "blocked" if blockers else "review" if findings else "clear" if files else "empty"
        return {
            "schema": 1,
            "version": __version__,
            "project": self.root.name,
            "sample": False,
            "system": platform.system(),
            "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "elapsed_ms": round((time.monotonic() - self.started) * 1000),
            "status": status,
            "summary": {
                "files": len(files),
                "local_files": len(local),
                "local_bytes": sum(f["size"] for f in local),
                "cloud_files": len(cloud),
                "cloud_bytes": sum(f["size"] for f in cloud),
                "unlisted_folders": len(self.partial_folders),
                "excluded": len(self.skipped),
                "sources": sum(self.formats.values()),
                "references": self.references,
                "resolved": self.resolved,
                "web_links_skipped": self.navigation,
                "blockers": blockers,
                "review": len(findings) - blockers,
            },
            "coverage": {
                "hashed": self.hashes,
                "limit_reached": self.partial,
                "formats": dict(sorted(self.formats.items())),
                "supported": sorted(
                    {item[0] for item in READERS.values()} | set(OFFICE_FORMATS.values())
                ),
                "default_exclusions": sorted(DEFAULT_SKIPS),
                "exclude": list(self.exclude),
            },
            "findings": findings,
            "files": files,
        }
