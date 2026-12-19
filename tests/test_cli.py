import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from packready.cli import _write, main
from packready.manifest import verify
from packready.scanner import scan


class CommandTests(unittest.TestCase):
    def test_markdown_links_check_paths_without_requiring_offline_assets(self):
        (self.source / "style.css").write_text("url(missing.png)", encoding="utf-8")
        (self.source / "My guide.md").write_text("## Intro", encoding="utf-8")
        (self.source / "B.MD").write_text(
            "[guide](My%20guide.md#intro)\n![badge](https://example.org/logo.png)\n"
            "See [^note].\n[^note]: All users need [styles](style.css).\n",
            encoding="utf-8",
        )
        clean = self.cli("check-links", self.source)
        self.assertEqual(clean.returncode, 0, clean.stdout)
        self.assertIn("3 Markdown sources", clean.stdout)
        (self.source / "My guide.md").rename(self.source / "new.md")
        broken = self.cli("check-links", self.source)
        self.assertEqual(broken.returncode, 1)
        self.assertIn("My guide.md", broken.stdout)
        self.assertIn("B.MD:1", broken.stdout)
        self.assertNotIn("missing.png", broken.stdout)

    def test_markdown_links_reject_empty_scope_and_case_errors(self):
        result = self.cli("check-links", self.source, "--exclude", "*.md")
        self.assertEqual(result.returncode, 1)
        self.assertIn("No readable Markdown", result.stdout)
        (self.source / "A.md").write_text("![Photo](Mountain.jpg)", encoding="utf-8")
        result = self.cli("check-links", self.source)
        self.assertEqual(result.returncode, 1)
        self.assertIn("A.md:1", result.stdout)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.source = self.base / "Test project"
        self.source.mkdir()
        (self.source / "A.md").write_text("![Photo](mountain.jpg)", encoding="utf-8")
        (self.source / "mountain.jpg").write_bytes(b"demo")
        self.manifest = self.base / "trip.packready.json"

    @staticmethod
    def cli(*args):
        return subprocess.run(
            [sys.executable, "-m", "packready", *map(str, args)],
            env={**os.environ, "PYTHONUTF8": "1"},
            capture_output=True,
            encoding="utf-8",
            timeout=15,
        )

    def test_formats_lists_readers_without_scanning_or_opening_the_dashboard(self):
        output = io.StringIO()
        with (
            patch("sys.stdout", output),
            patch("packready.cli.scan") as scan_project,
            patch.dict(sys.modules, {"packready.ui": None, "tkinter": None}),
        ):
            self.assertEqual(main(["formats"]), 0)
        scan_project.assert_not_called()
        lines = output.getvalue().splitlines()
        self.assertEqual(lines, sorted(lines, key=str.casefold))
        formats = dict(line.split(": ", 1) for line in lines)
        self.assertIn("project.godot", formats["Godot"].split(", "))
        for name, extension in (("Word", ".docx"), ("Excel", ".xlsx"), ("PowerPoint", ".pptx")):
            self.assertIn(extension, formats[name].split(", "))

    def test_scan_verify_and_compare_files_with_identical_lengths(self):
        result = self.cli("scan", self.source, "--json", self.manifest, "--hash", "--fail-on", "any")
        self.assertEqual(result.returncode, 0, result.stderr)
        copy = self.base / "Destination"
        shutil.copytree(self.source, copy)
        verified = self.cli("verify", copy, self.manifest)
        self.assertEqual(verified.returncode, 0, verified.stderr)
        self.assertIn("2 of 2", verified.stdout)
        (copy / "mountain.jpg").write_bytes(b"edit")
        (copy / "A.md").rename(copy / "B.md")
        mismatch = self.cli("verify", copy, self.manifest, "--json")
        self.assertEqual(mismatch.returncode, 1, mismatch.stderr)
        changes = json.loads(mismatch.stdout)
        self.assertEqual(changes["changed"], ["mountain.jpg"])
        self.assertEqual(changes["extra"], ["B.md"])
        self.assertEqual(changes["missing"], ["A.md"])
        self.assertFalse(changes["match"])

    def test_incomplete_or_invalid_reference_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "hash"):
            verify(self.source, scan(self.source))
        valid = scan(self.source, hashes=True)
        for invalid in (
            None,
            [],
            {},
            {"schema": 77},
            {**valid, "summary": None},
            {**valid, "files": [valid["files"][0]] * 2},
        ):
            with self.subTest(report=invalid), self.assertRaises(ValueError):
                verify(self.source, invalid)
        valid["coverage"]["limit_reached"] = True
        with self.assertRaisesRegex(ValueError, "incomplete"):
            verify(self.source, valid)
        self.manifest.write_text("broken json", encoding="utf-8")
        result = self.cli("verify", self.source, self.manifest)
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("Traceback", result.stderr)

    def test_manifest_paths_never_control_reads_or_exclusions(self):
        report = scan(self.source, hashes=True)
        report["files"][0]["path"] = "../private.txt"
        report["coverage"]["exclude"] = ["*"]
        comparison = verify(self.source, report)
        self.assertEqual(comparison["matched"], 1)
        self.assertEqual(comparison["missing"], ["../private.txt"])
        self.assertEqual(comparison["extra"], ["A.md"])

    def test_scan_summary_uses_singular_for_one(self):
        project = self.base / "One file"
        project.mkdir()
        (project / "index.md").write_text("![photo](missing.jpg)", encoding="utf-8")
        result = self.cli("scan", project)
        self.assertIn("1 of 1 file local · 1 source inspected · 1 reference\n", result.stdout)
        self.assertIn("1 blocker · 0 to review · 0 excluded\n", result.stdout)

    def test_scan_summary_uses_plural_for_zero_and_many(self):
        empty = self.base / "Empty"
        empty.mkdir()
        result = self.cli("scan", empty)
        self.assertIn("0 of 0 files local · 0 sources inspected · 0 references\n", result.stdout)
        self.assertIn("0 blockers · 0 to review · 0 excluded\n", result.stdout)

        many = self.base / "Many"
        many.mkdir()
        (many / "a.md").write_text("![a](gone.jpg)\n![b](lost.jpg)", encoding="utf-8")
        (many / "b.md").write_text("![c](here.jpg)", encoding="utf-8")
        (many / "here.jpg").write_bytes(b"demo")
        result = self.cli("scan", many)
        self.assertIn("3 of 3 files local · 2 sources inspected · 3 references\n", result.stdout)
        self.assertIn("2 blockers · 0 to review · 0 excluded\n", result.stdout)

    def test_json_stdout_and_exit_codes(self):
        result = self.cli("scan", "--sample", "--fail-on", "blockers", "--json", "-")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["status"], "blocked")
        result = self.cli("scan", "--sample")
        self.assertEqual(result.returncode, 0)
        self.assertIn("Field guide.md:5", result.stdout)
        invalid = self.cli("scan", self.source, "--sample")
        self.assertEqual(invalid.returncode, 2)
        self.assertNotIn("Traceback", invalid.stderr)

    def test_exclusions_and_empty_status(self):
        result = self.cli("scan", self.source, "--exclude", "*", "--fail-on", "any", "--json", "-")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["status"], "empty")

    def test_export_inside_folder_is_not_its_own_dependency(self):
        output = self.source / "trip.packready.json"
        result = self.cli("scan", self.source, "--json", output, "--hash")
        self.assertEqual(result.returncode, 0)
        result = self.cli("verify", self.source, output)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("2 of 2", result.stdout)

    def test_reports_require_explicit_overwrite(self):
        self.manifest.write_text("original", encoding="utf-8")
        result = self.cli("scan", self.source, "--json", self.manifest)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(self.manifest.read_text(encoding="utf-8"), "original")
        result = self.cli("scan", self.source, "--json", self.manifest, "--force")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(self.manifest.read_bytes())["status"], "clear")

    def test_failure_publishing_keeps_previous_report_and_cleans_temporary_file(self):
        self.manifest.write_text("original", encoding="utf-8")
        before = set(self.base.iterdir())
        with (
            patch.object(Path, "replace", side_effect=PermissionError),
            self.assertRaises(PermissionError),
        ):
            _write(self.manifest, b"replacement", True)
        self.assertEqual(self.manifest.read_bytes(), b"original")
        self.assertEqual(set(self.base.iterdir()), before)
