"""Ensure the public demo stays separate from user projects."""

import unittest

from tools.build_demo import build


class DemoTests(unittest.TestCase):
    def test_demo_uses_offline_fixture_and_no_server(self):
        page = build()
        self.assertIn("Alpine field guide", page)
        self.assertIn("maps/Contour map.pdf", page)
        self.assertIn('data-mode="report"', page)
        self.assertIn("connect-src 'none'", page)
        self.assertNotIn("127.0.0.1:", page)
        self.assertEqual(page.count('class="demo"'), 1)
        self.assertIn("https://pypi.org/project/packready/", page)
