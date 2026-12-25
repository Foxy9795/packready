import ctypes
import hashlib
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from packready import scanner, storage
from packready.scanner import Cancelled, sample, scan


class ProjectTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "Project"
        self.root.mkdir()

    def put(self, name, contents=""):
        path = self.root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(contents.encode("utf-8") if isinstance(contents, str) else contents)
        return path

    def test_notebook_blank_attachment_list_is_missing_but_data_list_is_present(self):
        def notebook(attachments):
            return json.dumps({"cells": [{
                "cell_type": "markdown",
                "source": ["![a](attachment:a.png)"],
                "attachments": attachments,
            }]})

        self.put("blank.ipynb", notebook({"a.png": {"image/png": ["", "  "]}}))
        self.put("ok.ipynb", notebook({"a.png": {"image/png": ["aGVs", "bG8="]}}))
        finding, = scan(self.root)["findings"]
        self.assertEqual((finding["kind"], finding["target"]), ("attachment", "a.png"))
        self.assertEqual([s["file"] for s in finding["sources"]], ["blank.ipynb"])

        self.put("blank.ipynb", notebook({"a.png": {"image/png": ["aGVsbG8="]}}))
        self.assertEqual(scan(self.root)["findings"], [])

    def test_org_links_resolve_relative_to_note(self):
        self.put("notes/images/lake view.jpg")
        self.put("notes/trip.org", """[[file:images/lake view.jpg]]
#+begin_src text
[[file:example.png]]
#+end_src
[[file:docs/guide.pdf][Guide]]""")
        report = scan(self.root)
        self.assertEqual(report["summary"]["references"], 2)
        self.assertEqual(report["summary"]["resolved"], 1)
        (finding,) = report["findings"]
        self.assertEqual((finding["kind"], finding["target"]), ("missing", "notes/docs/guide.pdf"))
        self.assertEqual(finding["sources"], [{"file": "notes/trip.org", "line": 5}])

    def test_markdown_obsidian_comments_hide_commented_embeds_but_report_visible_missing(self):
        self.put("notes/present.png", b"png")
        self.put(
            "notes/draft.md",
            """%% ![[hidden.png]] %%
![[present.png]]
%%
    %%
Progress 75%%
![[actual.png]]
""",
        )
        report = scan(self.root)
        self.assertEqual(report["summary"]["references"], 2)
        self.assertEqual(report["summary"]["resolved"], 1)
        (finding,) = report["findings"]
        self.assertEqual((finding["kind"], finding["target"]), ("missing", "actual.png"))
        self.assertEqual(finding["sources"], [{"file": "notes/draft.md", "line": 6}])

    def test_webvtt_groups_missing_sprite_sheet_until_it_is_added(self):
        source = "video/previews.vtt"
        self.put(source, """WEBVTT

00:00:00.000 --> 00:00:01.000
thumbs/intro%20frame.png#xywh=0,0,160,90

00:00:01.000 --> 00:00:02.000
thumbs/sheet.jpg#xywh=0,0,160,90

00:00:02.000 --> 00:00:03.000
thumbs/sheet.jpg#xywh=160,0,160,90""")
        self.put("video/thumbs/intro frame.png")
        report = scan(self.root)
        self.assertEqual(report["summary"]["references"], 3)
        self.assertEqual(report["summary"]["resolved"], 1)
        (finding,) = report["findings"]
        self.assertEqual(finding["occurrences"], 2)
        self.assertEqual((finding["kind"], finding["target"]), ("missing", "video/thumbs/sheet.jpg"))
        self.assertEqual(finding["sources"], [{"file": source, "line": 7}, {"file": source, "line": 10}])

        self.put("video/thumbs/sheet.jpg")
        report = scan(self.root)
        self.assertEqual(report["summary"]["resolved"], 3)
        self.assertEqual(report["findings"], [])

    def test_tiled_map_reports_its_tileset_image_until_it_is_added(self):
        self.put("maps/level.tmj", '{"tilesets":[{"firstgid":1,"source":"../art/ground.tsj"}]}')
        self.put("art/ground.tsj", '{"image":"ground.png"}')
        report = scan(self.root)
        self.assertEqual(report["summary"]["sources"], 2)
        self.assertEqual(report["summary"]["references"], 2)
        self.assertEqual(report["summary"]["resolved"], 1)
        self.assertEqual(len(report["findings"]), 1)
        finding = report["findings"][0]
        self.assertEqual((finding["kind"], finding["target"]), ("missing", "art/ground.png"))
        self.assertEqual(finding["sources"], [{"file": "art/ground.tsj", "line": None}])

        self.put("art/ground.png", b"synthetic")
        report = scan(self.root)
        self.assertEqual(report["summary"]["resolved"], 2)
        self.assertEqual(report["findings"], [])

    def test_sample_runs_all_the_way_through_real_readers(self):
        report = sample(hashes=True)
        self.assertEqual(report["status"], "blocked")
        self.assertTrue(report["sample"])
        self.assertEqual(report["summary"]["blockers"], 4)
        self.assertEqual(report["summary"]["review"], 1)
        self.assertEqual(report["summary"]["references"], 14)
        self.assertTrue(all("sha256" in f for f in report["files"]))
        self.assertNotIn(str(scanner.SAMPLE_ROOT), json.dumps(report))

    def test_pls_local_missing_and_remote_tracks(self):
        self.put("music/set.pls", "[playlist]\nFile1=audio/Lake day.ogg\nTitle1=Lake day\n"
                 "File2=audio/missing.ogg\nFile3=https://example.org/radio\n")
        self.put("music/audio/Lake day.ogg")
        report = scan(self.root)
        self.assertEqual(report["summary"]["resolved"], 1)
        by_kind = {item["kind"]: item for item in report["findings"]}
        self.assertEqual(set(by_kind), {"missing", "remote"})
        self.assertEqual(by_kind["missing"]["target"], "music/audio/missing.ogg")
        for kind, line in (("missing", 4), ("remote", 5)):
            self.assertEqual(by_kind[kind]["sources"], [{"file": "music/set.pls", "line": line}])

    def test_xspf_resolves_track_uri_and_reports_missing_cover(self):
        self.put("playlists/lake.xspf", """<playlist xmlns="http://xspf.org/ns/0/">
  <trackList>
    <track>
      <location>music/Lake%20day.ogg</location>
      <image>covers/lake.jpg</image>
    </track>
    <track><location>https://audio.example.org/trail.ogg?key=private</location></track>
  </trackList>
</playlist>""")
        self.put("playlists/music/Lake day.ogg", b"fixture")
        report = scan(self.root)
        self.assertEqual(report["summary"]["resolved"], 1)
        self.assertEqual(report["summary"]["references"], 3)
        findings = {finding["kind"]: finding for finding in report["findings"]}
        self.assertEqual(set(findings), {"missing", "remote"})
        self.assertEqual(findings["missing"]["target"], "playlists/covers/lake.jpg")
        self.assertEqual(findings["missing"]["sources"], [{"file": "playlists/lake.xspf", "line": 5}])
        self.assertNotIn("?key=private", json.dumps(report))

    def test_linked_thumbnail_needs_both_local_files(self):
        self.put("index.md", "# Map\n[![map](missing.png)](guide.pdf)")
        report = scan(self.root)
        self.assertEqual(report["summary"]["references"], 2)
        self.assertCountEqual([f["target"] for f in report["findings"]], ["missing.png", "guide.pdf"])
        for finding in report["findings"]:
            self.assertEqual(finding["sources"], [{"file": "index.md", "line": 2}])

        self.put("missing.png", b"fixture")
        report = scan(self.root)
        self.assertEqual(report["summary"]["resolved"], 1)
        finding, = report["findings"]
        self.assertEqual((finding["kind"], finding["target"]), ("missing", "guide.pdf"))

        self.put("guide.pdf", b"fixture")
        report = scan(self.root)
        self.assertEqual(report["summary"]["resolved"], 2)
        self.assertEqual(report["status"], "clear")

    def test_linked_thumbnail_skips_remote_navigation_only(self):
        self.put("index.md", "[![map](https://example.org/map.png)](https://example.org/guide)")
        report = scan(self.root)
        self.assertEqual(report["summary"]["web_links_skipped"], 1)
        self.assertEqual(report["summary"]["references"], 1)
        finding, = report["findings"]
        self.assertEqual((finding["kind"], finding["target"]), ("remote", "example.org/…/map.png"))

    def test_read_only_hashing_and_unicode(self):
        source = self.put("notes/é.md", "[![Cover](../旅%20map.jpg)](../home.md#hello)")
        self.put("旅 map.jpg", b"fixture")
        self.put("home.md", "# hello")
        before = source.stat().st_mtime_ns
        report = scan(self.root, hashes=True)
        self.assertEqual(report["status"], "clear")
        self.assertEqual(source.stat().st_mtime_ns, before)
        self.assertEqual(report["summary"]["files"], 3)
        self.assertEqual(report["files"][-1]["sha256"], hashlib.sha256(b"fixture").hexdigest())

    def test_html_directory_base_is_local_to_the_page(self):
        self.put("index.html", '<base href="assets/">\n<img src="sky.png">')
        sky = self.put("assets/sky.png", b"fixture")
        self.put("pages/nested.html", '<base href="../assets/"><link rel="stylesheet" href="css/site.css">')
        self.put("assets/css/site.css", "body { background: url(tile.png) }")
        self.put("assets/css/tile.png", b"fixture")
        self.put("plain.html", '<img src="sky.png">')
        self.put("sky.png", b"fixture")

        report = scan(self.root)
        self.assertEqual(report["findings"], [])
        self.assertEqual(report["summary"]["resolved"], 4)

        sky.unlink()
        finding, = scan(self.root)["findings"]
        self.assertEqual((finding["kind"], finding["target"]), ("missing", "assets/sky.png"))
        self.assertEqual(finding["sources"], [{"file": "index.html", "line": 2}])

    def test_email_backgrounds_use_the_page_base_and_report_the_missing_table_image(self):
        self.put("mail/news.html", '''<base href="../art/">
<body background="paper.jpg">
<table background="grid.png"></table></body>''')
        self.put("art/paper.jpg", b"fixture")

        report = scan(self.root)
        self.assertEqual(report["summary"]["resolved"], 1)
        finding, = report["findings"]
        self.assertEqual((finding["kind"], finding["target"]), ("missing", "art/grid.png"))
        self.assertEqual(finding["sources"], [{"file": "mail/news.html", "line": 3}])

        self.put("art/grid.png", b"fixture")
        repaired = scan(self.root)
        self.assertEqual(repaired["summary"]["resolved"], 2)
        self.assertEqual(repaired["findings"], [])

    def test_svg_external_effect_files_are_checked_but_local_fragments_are_not(self):
        self.put("art/plan.svg", """<svg xmlns="http://www.w3.org/2000/svg">
<path filter="url(shadows.svg#drop)" clip-path="url(#here)"/>
<path marker-end="url(arrows.svg#end)"/>
</svg>""")
        self.put("art/shadows.svg", '<svg xmlns="http://www.w3.org/2000/svg"/>')
        report = scan(self.root)
        self.assertEqual(report["summary"]["resolved"], 1)
        finding, = report["findings"]
        self.assertEqual((finding["kind"], finding["target"]), ("missing", "art/arrows.svg"))
        self.assertEqual(finding["sources"], [{"file": "art/plan.svg", "line": 3}])

        self.put("art/arrows.svg", '<svg xmlns="http://www.w3.org/2000/svg"/>')
        repaired = scan(self.root)
        self.assertEqual(repaired["summary"]["resolved"], 2)
        self.assertEqual(repaired["findings"], [])

    def test_svg_paint_files_resolve_external_urls_and_ignore_internal_fragments(self):
        self.put("art/drawing.svg", '''<svg xmlns="http://www.w3.org/2000/svg">
<defs><linearGradient id="local"/></defs>
<rect fill="url(paints.svg#blue)" stroke="url(outlines.svg#edge)"/>
<path fill="url(#local)" stroke="black" style="fill: url(styles.svg#paint)"/>
</svg>''')
        self.put("art/outlines.svg", '<svg xmlns="http://www.w3.org/2000/svg"/>')
        self.put("art/styles.svg", '<svg xmlns="http://www.w3.org/2000/svg"/>')

        report = scan(self.root)
        self.assertEqual(report["summary"]["references"], 3)
        self.assertEqual(report["summary"]["resolved"], 2)
        finding, = report["findings"]
        self.assertEqual((finding["kind"], finding["target"]), ("missing", "art/paints.svg"))
        self.assertEqual(finding["sources"], [{"file": "art/drawing.svg", "line": 3}])

        self.put("art/paints.svg", '<svg xmlns="http://www.w3.org/2000/svg"/>')
        repaired = scan(self.root)
        self.assertEqual(repaired["summary"]["resolved"], 3)
        self.assertEqual(repaired["status"], "clear")
        self.assertEqual(repaired["findings"], [])

    def test_css_image_set_reports_missing_high_res_candidate(self):
        self.put("style.css", 'body {\n  background: image-set("lake.jpg" 1x, "lake2.jpg" 2x);\n}\n')
        self.put("lake.jpg", b"fixture")

        report = scan(self.root)
        self.assertEqual(report["summary"]["resolved"], 1)
        finding, = report["findings"]
        self.assertEqual((finding["kind"], finding["target"]), ("missing", "lake2.jpg"))
        self.assertEqual(finding["sources"], [{"file": "style.css", "line": 2}])

    def test_css_quoted_literal_text_skipped_but_real_missing_image_reported(self):
        self.put(
            "style.css",
            ".test::before { content: 'image-set(\"example.png\" 1x)'; }\n"
            '.real { background: url("real.png"); }\n',
        )

        finding, = scan(self.root)["findings"]
        self.assertEqual((finding["kind"], finding["target"]), ("missing", "real.png"))
        self.assertEqual(finding["sources"], [{"file": "style.css", "line": 2}])

    def test_unsupported_html_base_still_needs_review(self):
        for base in ("https://example.org/", "/root/", "file.html", "../outside/"):
            with self.subTest(base=base):
                self.put("index.html", f'<base href="{base}"><base href="local/">')
                finding, = scan(self.root)["findings"]
                self.assertEqual(finding["kind"], "base")

    def test_responsive_preload_reports_missing_image_until_added(self):
        self.put("web/index.html", '''<!doctype html>
<link rel="preload" as="image" href="base.png"
      imagesrcset="base.png 1x, large.png 2x, data:image/png;base64,abcd 3x">''')
        self.put("web/base.png", b"fixture")

        finding, = scan(self.root)["findings"]
        self.assertEqual((finding["kind"], finding["target"]), ("missing", "web/large.png"))
        self.assertEqual(finding["sources"], [{"file": "web/index.html", "line": 2}])

        self.put("web/large.png", b"fixture")
        report = scan(self.root)
        self.assertEqual(report["status"], "clear")
        self.assertEqual(report["findings"], [])

    def test_missing_deduplicated_and_repaired(self):
        self.put("a.md", "![one](missing.png)\n![two](./missing.png)")
        self.put("web/page.html", '<img src="../missing.png">')
        report = scan(self.root)
        self.assertEqual(report["summary"]["blockers"], 1)
        self.assertEqual(report["findings"][0]["occurrences"], 3)
        self.assertEqual(report["findings"][0]["sources"][-1], {"file": "web/page.html", "line": 1})
        self.put("missing.png", b"fixed")
        self.assertEqual(scan(self.root)["status"], "clear")

    def test_only_omitted_distinct_locations_mark_a_finding_as_truncated(self):
        ref = "![map](missing.png)"
        for lines, repeats, truncated in (
            (41, 0, True),
            (40, 0, False),
            (40, 1, False),
            (1, 40, False),
            (42, 2, True),
        ):
            with self.subTest(lines=lines, repeats=repeats):
                self.put("notes.md", "\n".join([ref] * lines) + (" " + ref) * repeats)
                finding, = scan(self.root)["findings"]
                self.assertEqual(finding["occurrences"], lines + repeats)
                self.assertEqual(finding["sources"], [
                    {"file": "notes.md", "line": n} for n in range(1, min(lines, 40) + 1)
                ])
                self.assertIs(finding["sources_truncated"], truncated)

    def test_external_dependencies_are_never_probed_and_url_details_are_redacted(self):
        self.put(
            "a.md",
            r"""![Outside](../private/finance.jpg)
![Absolute](C:\Users\private\track.jpg)
![Network](https://alice:fake@images.example.org/private/photo.png?key=hidden#fragment)
![Embedded](data:image/png;base64,AAAA)
[Visit](https://elsewhere.example.com)
[Email](mailto:a@example.org)
""",
        )
        with patch("packready.storage.inspect_path", wraps=storage.inspect_path) as probe:
            report = scan(self.root)
        self.assertTrue(all(c.args[0].is_relative_to(self.root) for c in probe.call_args_list))
        self.assertEqual([f["kind"] for f in report["findings"]], ["remote", "external", "external"])
        self.assertEqual(report["summary"]["web_links_skipped"], 1)
        raw = json.dumps(report)
        for private in ("alice", "fake", "private", "hidden", "fragment", "elsewhere.example.com"):
            self.assertNotIn(private, raw)

    def test_obsidian_short_names_and_ambiguous_targets(self):
        self.put("journal/Day 1.md", "[[Guide]] ![[cover.jpg]] [[Map|open]]")
        self.put("reference/Guide.md")
        self.put("assets/cover.jpg")
        self.put("a/Map.md")
        self.put("b/Map.md")
        report = scan(self.root)
        self.assertEqual(report["summary"]["resolved"], 2)
        self.assertEqual(report["findings"][0]["kind"], "ambiguous")

    def test_webmanifest_resolves_artwork_relative_to_manifest(self):
        self.put("app/site.webmanifest", json.dumps({
            "icons": [{"src": "icons/small.png"}, {"src": "icons/large.png"}],
            "screenshots": [{"src": "data:image/png;base64,AA=="}],
        }))
        self.put("app/icons/small.png")
        report = scan(self.root)
        self.assertEqual(report["summary"]["resolved"], 1)
        finding, = report["findings"]
        self.assertEqual(finding["kind"], "missing")
        self.assertEqual(finding["target"], "app/icons/large.png")
        self.assertEqual(finding["sources"][0]["file"], "app/site.webmanifest")

    def test_invalid_webmanifest_requires_review(self):
        self.put("site.webmanifest", '{"screenshots":[{"src":false}]}')
        self.assertEqual(scan(self.root)["status"], "review")

    def test_rst_images_relative_to_document(self):
        self.put("docs/guide.rst", ".. image:: images/Lake day.png\n   :alt: A lake\n\n"
                 ".. figure:: images/missing.png\n\n.. image:: https://example.org/map.png\n")
        self.put("docs/images/Lake day.png")
        report = scan(self.root)
        self.assertEqual(report["summary"]["resolved"], 1)
        findings = {item["kind"]: item for item in report["findings"]}
        self.assertEqual(set(findings), {"missing", "remote"})
        self.assertEqual(findings["missing"]["target"], "docs/images/missing.png")
        self.assertEqual(findings["missing"]["sources"], [{"file": "docs/guide.rst", "line": 4}])

    def test_wavefront_resolves_each_path_from_its_own_source(self):
        self.put("scene/chair.obj", "mtllib materials/chair.mtl")
        material = "scene/materials/chair.mtl"
        self.put(material, "newmtl fabric\n\nmap_Kd ../textures/linen.png")
        report = scan(self.root)
        self.assertEqual(report["summary"]["sources"], 2)
        self.assertEqual(report["summary"]["references"], 2)
        self.assertEqual(report["summary"]["resolved"], 1)
        finding, = report["findings"]
        self.assertEqual((finding["kind"], finding["target"]), ("missing", "scene/textures/linen.png"))
        self.assertEqual(finding["sources"], [{"file": material, "line": 3}])

        self.put("scene/textures/linen.png")
        report = scan(self.root)
        self.assertEqual(report["summary"]["resolved"], 2)
        self.assertEqual(report["findings"], [])

    def test_wavefront_texture_options_prevent_a_clear_scan(self):
        self.put("chair.obj", "mtllib chair.mtl")
        self.put("chair.mtl", "map_Kd -s 1 1 1 missing.png\n"
                 "# map_Ks -clamp on ignored.png\nmap_Kd present.png")
        self.put("present.png")

        report = scan(self.root)

        self.assertEqual(report["status"], "review")
        self.assertEqual(report["summary"]["resolved"], 2)
        finding, = report["findings"]
        self.assertEqual(finding["kind"], "wavefront_options")
        self.assertEqual(finding["target"], "chair.mtl")
        self.assertEqual(finding["severity"], "review")
        self.assertEqual(finding["sources"], [{"file": "chair.mtl", "line": 1}])

    def test_wavefront_reports_external_texture_at_the_map_line(self):
        self.put("scene/chair.obj", "mtllib materials/chair.mtl")
        material = "scene/materials/chair.mtl"
        self.put(material, 'newmtl fabric\nmap_Ks "../../../private/seat gloss.png"')
        report = scan(self.root)
        self.assertEqual(report["summary"]["resolved"], 1)
        finding, = report["findings"]
        self.assertEqual((finding["kind"], finding["target"]), ("external", "…/seat gloss.png"))
        self.assertEqual(finding["sources"], [{"file": material, "line": 2}])

    def test_format_specific_bases(self):
        self.put("nested/game/project.godot", '[application]\nconfig/icon="res://art.png"')
        self.put("nested/game/scenes/test.tscn", '[ext_resource path="res://art.png"]')
        self.put("nested/game/art.png")
        self.put("notes/plan.canvas", '{"nodes":[{"type":"file","file":"nested/game/art.png"}]}')
        self.assertEqual(scan(self.root)["summary"]["resolved"], 3)

    def test_moved_file_suggestion_never_marks_a_broken_reference_resolved(self):
        self.put("index.md", "![before](old/summit.png)")
        self.put("new/summit.png", b"similar")
        report = scan(self.root)
        self.assertIn("new/summit.png", report["findings"][0]["hint"])
        self.assertEqual(report["summary"]["resolved"], 0)
        self.assertEqual(report["status"], "blocked")
        self.put("other/summit.png", b"alternative")
        self.assertIn("2 possible matches", scan(self.root)["findings"][0]["hint"])

    def test_case_review_uses_actual_spelling(self):
        self.put("index.md", "![intro](photos/card.PNG)")
        self.put("Photos/card.png", b"data")
        issue = scan(self.root)["findings"][0]
        self.assertEqual(issue["kind"], "case")
        self.assertIn("Photos/card.png", issue["hint"])

    def test_ignored_targets_are_unverified_instead_of_missing(self):
        self.put("page.html", '<script src="vendor/app.js"></script><img src="images/a.tmp">')
        self.put("vendor/app.js")
        self.put("images/a.tmp")
        self.put("node_modules/hidden.html")
        report = scan(self.root, exclude=("vendor/", "*.tmp"))
        self.assertEqual(report["summary"]["excluded"], 3)
        self.assertEqual(report["summary"]["files"], 1)
        self.assertEqual([i["kind"] for i in report["findings"]], ["excluded", "excluded"])

    def test_bad_json_binary_and_unsupported_projects_are_reviewed(self):
        self.put("notebook.ipynb", "oops")
        self.put("draft.canvas", b"\xff")
        self.put("scene.blend", b"opaque")
        self.put("new.md", b"bad\0file")
        report = scan(self.root)
        self.assertEqual(report["summary"]["review"], 4)
        self.assertEqual(report["summary"]["sources"], 0)

    def test_utf16_and_bom(self):
        self.put("one.md", "[More](next.md)".encode("utf-16"))
        self.put("next.md", "[Back](one.md)".encode("utf-8-sig"))
        self.assertEqual(scan(self.root)["summary"]["resolved"], 2)

    def test_size_limit_avoids_opening_source(self):
        self.put("big.md", "abcdef")
        with patch.object(scanner, "MAX_SOURCE", 3), patch.object(storage, "open_local") as opening:
            report = scan(self.root)
        opening.assert_not_called()
        self.assertEqual(report["findings"][0]["kind"], "large")

    def test_limits_and_cancellation(self):
        self.put("one.md", "[a](a) [b](b)")
        self.put("two.md")
        for limit in ("MAX_REFERENCES", "MAX_ENTRIES"):
            with self.subTest(limit=limit), patch.object(scanner, limit, 1):
                report = scan(self.root)
                self.assertTrue(report["coverage"]["limit_reached"])
                self.assertNotEqual(report["status"], "clear")
        signal = threading.Event()
        signal.set()
        with self.assertRaises(Cancelled):
            scan(self.root, cancel=signal)

    def test_invalid_and_empty_roots(self):
        self.assertEqual(scan(self.root)["status"], "empty")
        with self.assertRaises(ValueError):
            scan(self.root / "gone")
        with self.assertRaises(ValueError):
            scan(self.put("file.md"))

    def test_link_is_never_followed(self):
        outside = self.root.parent / "outside"
        outside.mkdir()
        (outside / "skip.md").write_text("[link](private)")
        link = self.root / "linked"
        if os.name == "nt":
            import _winapi

            _winapi.CreateJunction(str(outside), str(link))
        else:
            link.symlink_to(outside, target_is_directory=True)
        report = scan(self.root, hashes=True)
        self.assertEqual([f["kind"] for f in report["findings"]], ["link"])
        self.assertNotIn("skip.md", json.dumps(report))
        with self.assertRaises(ValueError):
            scan(link)

    def test_change_during_scan_reports_incomplete(self):
        self.put("source.md", "local text")
        with patch.object(storage, "open_local", side_effect=PermissionError):
            report = scan(self.root, hashes=True)
        self.assertEqual(report["summary"]["local_files"], 0)
        self.assertEqual(report["findings"][0]["kind"], "unstable")

    def test_resolved_count_uses_final_availability_even_if_a_later_file_disappears(self):
        self.put("a.md", "![map](z.png)")
        self.put("z.png", b"local")
        real_open = storage.open_local

        def fail_last(path):
            if path.name == "z.png":
                raise PermissionError
            return real_open(path)

        with patch.object(storage, "open_local", fail_last):
            report = scan(self.root, hashes=True)
        self.assertEqual(report["summary"]["resolved"], 0)
        self.assertEqual(report["findings"][0]["sources"], [{"file": "a.md", "line": 1}])
        self.assertEqual(report["findings"][0]["kind"], "unstable")

    def test_path_below_link_is_unverified_without_following_it(self):
        self.put("a.md", "![map](linked/map.png)")
        original = storage.children

        def include_link(folder):
            yield from original(folder)
            yield storage.Entry("linked", False, None, "link")

        with patch.object(storage, "children", include_link):
            report = scan(self.root)
        self.assertEqual([(r["kind"], r["occurrences"]) for r in report["findings"]], [("link", 1)])

    def test_placeholder_and_virtual_directory_never_opened(self):
        self.put("notes.md", "![Cover](image.png) [clip](media/song.mp3)")
        real = storage.children

        def mixed(folder):
            yield from real(folder)
            yield storage.Entry("image.png", False, 2**33 + 4, "cloud")
            yield storage.Entry("media", True, None, "cloud")

        with (
            patch.object(storage, "children", mixed),
            patch.object(storage, "open_local", wraps=storage.open_local) as opened,
        ):
            report = scan(self.root, hashes=True)
        self.assertEqual([c.args[0].name for c in opened.call_args_list], ["notes.md"])
        self.assertEqual(report["summary"]["cloud_bytes"], 2**33 + 4)
        self.assertEqual(report["summary"]["unlisted_folders"], 1)
        self.assertEqual(report["summary"]["blockers"], 2)
        self.assertEqual([i["occurrences"] for i in report["findings"]], [1, 1])
        self.assertNotIn("sha256", report["files"][0])

    @unittest.skipUnless(os.name == "nt", "Windows file attribute integration")
    def test_real_windows_offline_flag_is_observed_before_read(self):
        path = self.put("placeholder.md", "![must not be parsed](file)")
        set_attributes = ctypes.WinDLL("kernel32", use_last_error=True).SetFileAttributesW
        set_attributes.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32]
        set_attributes.restype = ctypes.c_int
        previous = path.stat().st_file_attributes
        self.addCleanup(set_attributes, str(path), previous)
        self.assertTrue(set_attributes(str(path), previous | storage.OFFLINE))
        with patch.object(storage, "open_local") as opening:
            report = scan(self.root, hashes=True)
        opening.assert_not_called()
        self.assertEqual(report["summary"]["cloud_files"], 1)
        self.assertEqual(report["findings"][0]["kind"], "cloud")

    def test_windows_enumeration_uses_recall_and_placeholder_bits(self):
        for flag in (storage.OFFLINE, storage.RECALL_ON_OPEN, storage.RECALL_ON_DATA_ACCESS):
            self.assertEqual(storage.windows_availability(flag), "cloud")
        self.assertEqual(storage.windows_availability(0x100000), "local")
        for tag in (storage.CLOUD_TAG, storage.CLOUD_TAG | 0xF000):
            check = storage.windows_availability
            self.assertEqual(check(0x400, tag, 0x11), "cloud")
            self.assertEqual(check(0x400, tag, 0x31), "cloud")
            self.assertEqual(check(0x400, tag, 0x01), "local")
            self.assertEqual(check(0x400, tag, 0xFFFFFFFF), "unknown")
            self.assertEqual(check(0x400, tag, None), "unknown")
        self.assertEqual(storage.windows_availability(0x400, 0xA0000003), "link")
