import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from examples.check_installed_assets import check


class InstalledAssetsTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.help = self.root / "guide" / "help"
        self.help.mkdir(parents=True)
        metadata = patch("examples.check_installed_assets.distribution")
        dist = metadata.start().return_value
        self.addCleanup(metadata.stop)
        dist.version = "1.0"
        dist.locate_file.side_effect = self.root.joinpath

    def run_check(self, path="guide/help"):
        output = io.StringIO()
        with redirect_stdout(output):
            code = check("guide", path)
        return code, output.getvalue()

    def test_missing_asset_then_repaired(self):
        (self.help / "index.md").write_text("![Map](map.svg)", encoding="utf-8")
        code, text = self.run_check()
        self.assertEqual(code, 1)
        self.assertIn("map.svg", text)
        self.assertIn("index.md:1", text)
        (self.help / "map.svg").write_text("<svg/>", encoding="utf-8")
        self.assertEqual(self.run_check()[0], 0)

    def test_empty_and_missing_folders_are_not_success(self):
        self.assertEqual(self.run_check()[0], 1)
        self.assertEqual(self.run_check("guide/absent")[0], 1)

    def test_rejects_paths_outside_installation(self):
        for path in ("", "../help", str(self.help)):
            with self.subTest(path=path):
                self.assertEqual(self.run_check(path)[0], 2)
