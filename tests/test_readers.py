"""Small, shareable format fixtures. Readers must work without the original app."""

import json
import unittest

from packready import readers
from packready.readers import Reference


class ReferenceTests(unittest.TestCase):
    def test_org_explicit_file_links(self):
        _, read = readers.reader_for("trip.ORG")
        text = """  # [[file:private.png]]
[[*Section]] [[https://example.org][Web]]
  #+BEGIN_SRC text
[[file:sample.jpg]]
  #+END_SRC
[[file:lake view.jpg]] and [[file:guide.pdf][Guide]]"""
        self.assertEqual(list(read(text)), [
            Reference("lake view.jpg", 6, "path"),
            Reference("guide.pdf", 6, "path"),
        ])

    def test_webvtt_only_reads_single_image_payloads(self):
        _, read = readers.reader_for("preview.VTT")
        timing = "00:01.000 --> 00:02.000"
        image = "thumbs/lake%20day.WEBP?rev=2#xywh=0,0,160,90"
        cue = f"{timing}\n{image}"
        text = "\n\n".join([
            "WEBVTT",
            f"preview 1\n{timing} align:start\n{image}",
            f"NOTE example\n{cue}",
            f"STYLE\n{cue}",
            f"REGION\n{cue}",
            f"without a timestamp\n{image}",
            f"{image}\n{timing}\nA caption",
            f"{timing}\nSee {image}",
            f"{cue}\nMore dialogue",
            f"{timing}\nplain.jpg",
            f"{timing}\nclip.mp4#xywh=0,0,160,90",
            f"{timing}\nbroken.jpg#xywh=1,2,3",
        ])
        self.assertEqual(list(read(text)), [Reference("thumbs/lake%20day.WEBP?rev=2", 5)])
        self.assertEqual(list(read(f"Missing header\n\n{cue}")), [])

    def test_tiled_declared_paths_ignore_properties(self):
        _, read_map = readers.reader_for("level.TMJ")
        _, read_tileset = readers.reader_for("ground.tsj")
        for name in ("map.json", "map.tmx", "ground.tsx"):
            self.assertIsNone(readers.reader_for(name))
        self.assertEqual(list(read_map('''{
          "tilesets":[
            {"source":"../art/ground.tsj"},
            {"image":"atlas.png","tiles":[{"id":1,"image":"tile.png"}]}
          ],
          "layers":[
            {"type":"group","layers":[{"type":"imagelayer","image":"sky.png"}]},
            {"type":"objectgroup","properties":[{"name":"label","value":"ignored.png"}]}
          ],
          "properties":[{"name":"file","type":"file","value":"ignored.png"}]
        }''')), [
            Reference("../art/ground.tsj", kind="path"),
            Reference("atlas.png", kind="path"),
            Reference("tile.png", kind="path"),
            Reference("sky.png", kind="path"),
        ])
        self.assertEqual(list(read_tileset('''{
          "image":"terrain #3.png",
          "tiles":[{"id":1,"image":"piece.png"},{"id":2}],
          "properties":[{"name":"meta","value":"ignored.png"}]
        }''')), [
            Reference("terrain #3.png", kind="path"),
            Reference("piece.png", kind="path"),
        ])

    def test_tiled_rejects_invalid_declared_image(self):
        _, read_tileset = readers.reader_for("ground.tsj")
        with self.assertRaisesRegex(ValueError, "image"):
            list(read_tileset('{"image":12}'))

    def test_rst_directives_skip_options_captions_and_literal_examples(self):
        text = """.. image:: images/present.png
   :alt: A lake

.. figure:: images/missing.png

   A map of the route.

.. code-block:: rst

   .. image:: sample-only.png

Example::

   .. figure:: also-example.png

.. IMAGE:: a file.png
"""
        self.assertEqual(list(readers.rst(text)), [
            Reference("images/present.png", 1),
            Reference("images/missing.png", 4),
            Reference("a file.png", 16),
        ])

    def test_markdown_destination_syntax_and_title(self):
        text = r"""# Cover
![Cover](<images/Alpine lake.png> "Cover")
[Trail](docs/track_(a).md#lake)
![Escaped](a\(1\).png)
![Map][key]

[Key]: maps/file.png 'Map'
[unused]: ignored.png
"""
        self.assertEqual(
            list(readers.markdown(text)),
            [
                Reference("images/Alpine lake.png", 2),
                Reference("docs/track_(a).md#lake", 3, "link"),
                Reference("a(1).png", 4),
                Reference("maps/file.png", 5),
            ],
        )

    def test_footnote_prose_is_not_a_path_but_its_links_are_checked(self):
        text = """See the note[^pat] and [guide][ref].

[^pat]: All users need [instructions](setup.md) and ![map](map.svg).
[ref]: guide.md
"""
        self.assertEqual(list(readers.markdown(text)), [
            Reference("setup.md", 3, "link"),
            Reference("map.svg", 3),
            Reference("guide.md", 1, "link"),
        ])

    def test_markdown_linked_thumbnails_keep_both_targets(self):
        text = r"""`[![example](ignored.png)](ignored.pdf)`
[![map](images/map_(a).png)](<trail guide.pdf>) [key](key.md)
[![lake](<lake view.png> "The \"blue\" lake")](https://example.org/lake)
~~~md
[![example](ignored.png)](ignored.pdf)
~~~
"""
        self.assertEqual(list(readers.markdown(text)), [
            Reference("images/map_(a).png", 2),
            Reference("trail guide.pdf", 2, "link"),
            Reference("key.md", 2, "link"),
            Reference("lake view.png", 3),
            Reference("https://example.org/lake", 3, "link"),
        ])

    def test_markdown_ignores_code_blocks_comments_and_escaped_syntax(self):
        text = r"""<!--
![Hidden](hidden)
-->
~~~md
[skip](missing)
~~~
    ![Indented](test)
`![Code](code)` \[[skip]] <img src="actual.png">
[[Guide#Pass|read this]] ![[view.png|640]]
"""
        self.assertEqual(
            list(readers.markdown(text)),
            [
                Reference("actual.png", 8),
                Reference("Guide", 9, "wiki"),
                Reference("view.png", 9, "wiki"),
            ],
        )

    def test_markdown_ignores_obsidian_comments_and_keeps_visible_links(self):
        text = """%% ![[hidden-inline.png]] %%
![[real.png]]
![[before.png]] %% ![[middle.png]] %% ![[after.png]]
%%
![[hidden-block.png]]
still hidden %% ![[same-line-visible.png]]
Use `%%` in code and keep ![[after-code.png]]
```md
%%
```
![[after-fence.png]]
"""
        self.assertEqual(
            list(readers.markdown(text)),
            [
                Reference("real.png", 2, "wiki"),
                Reference("before.png", 3, "wiki"),
                Reference("after.png", 3, "wiki"),
                Reference("same-line-visible.png", 6, "wiki"),
                Reference("after-code.png", 7, "wiki"),
                Reference("after-fence.png", 11, "wiki"),
            ],
        )

    def test_markdown_obsidian_unmatched_opener_and_indented_closer(self):
        unmatched = """Progress 75%%
![[actual.png]]
"""
        self.assertEqual(
            list(readers.markdown(unmatched)),
            [Reference("actual.png", 2, "wiki")],
        )

        indented_close = """%%
    %%
![[actual.png]]
"""
        self.assertEqual(
            list(readers.markdown(indented_close)),
            [Reference("actual.png", 3, "wiki")],
        )

        indented_opener = """    %%
![[actual.png]]
"""
        self.assertEqual(
            list(readers.markdown(indented_opener)),
            [Reference("actual.png", 2, "wiki")],
        )

    def test_html_combines_sources_and_css(self):
        text = """<link rel="stylesheet" href="styles.css">
<link rel="canonical" href="ignore">
<video src="film.mp4" poster="cover.png"></video>
<source srcset="small.jpg 1x, big.jpg 2x">
<style>
body {background:url('sky.jpg')}
</style>
<!-- <img src="no"> -->
<div style="background: url(b.png)"></div>"""
        refs = list(readers.web(text))
        self.assertEqual(
            [(r.target, r.line) for r in refs],
            [
                ("styles.css", 1),
                ("film.mp4", 3),
                ("cover.png", 3),
                ("small.jpg", 4),
                ("big.jpg", 4),
                ("sky.jpg", 6),
                ("b.png", 9),
            ],
        )

    def test_html_uses_first_base_with_href_for_the_whole_page(self):
        text = """<base target="_blank"><img src="before.png">
<base href="assets/"><base href="ignored/">
<style>body { background: url(after.png) }</style>"""
        self.assertEqual(list(readers.web(text)), [
            Reference("before.png", 1, web_base="assets/"),
            Reference("assets/", 2, "base"),
            Reference("after.png", 3, web_base="assets/"),
        ])

    def test_html_legacy_backgrounds_are_assets_only_on_supported_elements(self):
        text = '''<base href="art/">
<BODY BACKGROUND="paper &amp; ink.jpg">
<table background="grid.png" style="background-image: url(tile.png)">
<tr background="row.png">
<th background="head.png">Title</th>
<td background="cell.png">Text</td></tr>
<tr><td background></td><td background=""></td><td background="  "></td></tr>
<tr><td data-background="ignored.png"><div background="skip.png"></div></td></tr>
</table></body>'''
        self.assertEqual(list(readers.web(text)), [
            Reference("art/", 1, "base"),
            Reference("paper & ink.jpg", 2, web_base="art/"),
            Reference("grid.png", 3, web_base="art/"),
            Reference("tile.png", 3, web_base="art/"),
            Reference("row.png", 4, web_base="art/"),
            Reference("head.png", 5, web_base="art/"),
            Reference("cell.png", 6, web_base="art/"),
        ])

    def test_external_svg_effects_keep_base_and_line_numbers(self):
        text = """<base href="assets/">
<svg>
<path clip-path="url(shape.svg#clip)" mask="url(mask.svg#m)" filter="blur(2px) url(fx.svg#fx)"/>
<path marker-start="url(a.svg#s)" marker-mid="url(b.svg#m)" marker-end="url(c.svg#e)"/>
<path clip-path="circle(50%)" filter="none" marker="url(all.svg#a)"/>
</svg>
<div filter="url(unrelated.svg)"></div>"""
        self.assertEqual(list(readers.web(text)), [
            Reference("assets/", 1, "base"),
            Reference("shape.svg#clip", 3, web_base="assets/"),
            Reference("mask.svg#m", 3, web_base="assets/"),
            Reference("fx.svg#fx", 3, web_base="assets/"),
            Reference("a.svg#s", 4, web_base="assets/"),
            Reference("b.svg#m", 4, web_base="assets/"),
            Reference("c.svg#e", 4, web_base="assets/"),
            Reference("all.svg#a", 5, web_base="assets/"),
        ])

    def test_svg_paint_attributes_reuse_css_urls_and_keep_source_lines(self):
        text = '''<base href="art/">
<svg xmlns="http://www.w3.org/2000/svg">
<rect fill='url("paint%20box.svg#blue")' stroke="URL( outline.svg#edge )"/>
<path fill="url(#local)" stroke="none" style="filter: url(effect.svg#shadow)"/>
<path fill="red" stroke="currentColor" style="fill: url(style.svg#paint)"/>
</svg>'''
        self.assertEqual(list(readers.web(text)), [
            Reference("art/", 1, "base"),
            Reference("paint%20box.svg#blue", 3, web_base="art/"),
            Reference("outline.svg#edge", 3, web_base="art/"),
            Reference("#local", 4, web_base="art/"),
            Reference("effect.svg#shadow", 4, web_base="art/"),
            Reference("style.svg#paint", 5, web_base="art/"),
        ])

    def test_html_reads_candidates_only_for_image_preloads(self):
        text = '''<html>
<link rel="alternate PRELOAD" as="ImAgE" href="fallback.png"
      imagesrcset="small.png 1x, big.png 2x, https://example.org/huge.png 3x,
                   data:image/png;base64,abcd 4x">
<link rel="preload" as="script" imagesrcset="ignore-script.png 2x">
<link rel="icon" as="image" imagesrcset="ignore-icon.png 2x">
<link rel="preload" as imagesrcset="ignore-valueless.png 2x">'''
        self.assertEqual(list(readers.web(text)), [
            Reference("fallback.png", 2),
            Reference("small.png", 2),
            Reference("big.png", 2),
            Reference("https://example.org/huge.png", 2),
            Reference("data:image/png;base64,abcd", 2),
        ])

    def test_data_urls_in_srcset_keep_their_commas(self):
        refs = list(readers.web('<img srcset="data:image/png;base64,abcd 1x, full.png 2x">'))
        self.assertEqual([r.target for r in refs], ["data:image/png;base64,abcd", "full.png"])

    def test_css_import_url_and_comment(self):
        text = "/* url(no) */\n@import 'part.css';\n.x { background: url( a.png ) }"
        self.assertEqual(list(readers.css(text)), [Reference("part.css", 2), Reference("a.png", 3)])

    def test_css_image_set_quoted_and_url_candidates(self):
        text = """/* image-set("commented.jpg" 1x) */
.note::after { content: "ignored.jpg"; }
body {
  background: image-set(
    "lake.jpg" 1x,
    url("lake2.jpg") 2x,
    'lake3.avif' type("image/avif") 2x,
    url(lake4.webp) 3x
  );
}"""
        self.assertEqual(
            list(readers.css(text)),
            [
                Reference("lake.jpg", 5),
                Reference("lake2.jpg", 6),
                Reference("lake3.avif", 7),
                Reference("lake4.webp", 8),
            ],
        )

    def test_css_quoted_literal_text_is_not_scanned_for_tokens(self):
        text = """\
.test::before { content: 'image-set("example.png" 1x)'; }
.note::after { content: "see url(fake.png) and @import 'fake.css'"; }
.escaped { content: 'it\\'s just url(also-fake.png) text'; }
.real { background: image-set("real.png" 1x); }"""
        self.assertEqual(list(readers.css(text)), [Reference("real.png", 4)])

    def test_canvas_resolves_vault_files_and_text(self):
        canvas = r'{"nodes":[{"type":"file","file":"shots/f.png"},{"type":"text","text":"[[FAQ]]"}]}'
        self.assertEqual(
            list(readers.canvas(canvas)),
            [
                Reference("shots/f.png", kind="root"),
                Reference("FAQ", kind="wiki"),
            ],
        )

    def test_godot_ignores_comments(self):
        source = '; header "res://ignore"\n[ext_resource path="res://assets/t.png" id="1"]'
        self.assertEqual(list(readers.godot(source)), [Reference("assets/t.png", 2, "godot")])

    def test_webmanifest_reads_only_icons_and_screenshots(self):
        text = '{"icons":[{"src":"a.png"}],"screenshots":[{"src":"b.png"}],"start_url":"home"}'
        self.assertEqual(list(readers.webmanifest(text)), [Reference("a.png"), Reference("b.png")])
        self.assertEqual(list(readers.webmanifest("{}")), [])
        for invalid in ('{"icons":{}}', '{"icons":[{}]}', '{"screenshots":[{"src":42}]}',
                        '{"icons":[{"src":" "}]}'):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                list(readers.webmanifest(invalid))

    def test_obj_reads_one_library_per_statement(self):
        _, read = readers.reader_for("chair.OBJ")
        text = """# mtllib ignored.mtl

  mtllib materials/chair.mtl  # frame
usemtl fabric
mtllib "materials/seat cover.mtl"
mtllib one.mtl two.mtl
mtllib unquoted name.mtl
mtllib "unfinished.mtl
mtllib folder\\
mtllib
map_Kd ignored.png"""
        self.assertEqual(list(read(text)), [
            Reference("materials/chair.mtl", 3, "path"),
            Reference("materials/seat cover.mtl", 5, "path"),
        ])

    def test_mtl_reads_plain_texture_maps_and_flags_unsupported_options(self):
        _, read = readers.reader_for("chair.MTL")
        text = """newmtl fabric
  # map_Ks skipped.png
map_Kd\t../textures/linen.png
map_Ks "weave #2.png" # gloss
map_Kd -s 1 1 1 scaled.png
bump -bm 0.2 height.png
map_Kd # missing argument
map_Kd "one.png" "two.png"
map_Ks unquoted name.png
mtllib ignored.mtl
map_d C:\\art\\mask.png
map_Bump weave.png
map_Kd -clamp
map_Kd "-dash.png"
"""
        self.assertEqual(list(read(text)), [
            Reference("../textures/linen.png", 3, "path"),
            Reference("weave #2.png", 4, "path"),
            Reference("map_Kd", 5, "wavefront_options"),
            Reference("bump", 6, "wavefront_options"),
            Reference(r"C:\art\mask.png", 11, "path"),
            Reference("weave.png", 12, "path"),
            Reference("map_Kd", 13, "wavefront_options"),
            Reference("-dash.png", 14, "path"),
        ])

    def test_gltf_collects_external_images_and_buffers(self):
        text = '{"asset":{"version":"2.0"},"buffers":[{"uri":"a.bin"}],"images":[{"uri":"b.png"}]}'
        self.assertEqual(list(readers.gltf(text)), [Reference("a.bin"), Reference("b.png")])
        for invalid in ("{}", "[1]", '{"asset":{},"images":[1]}', '{"asset":{},"buffers":{}}'):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                list(readers.gltf(invalid))

    def test_notebook_does_not_interpret_code_cells(self):
        text = """{"cells":[
            {"cell_type":"code","source":"![ignore](fake.png)"},
            {"cell_type":"markdown","source":["![ok](attachment:ok)"," ![bad](attachment:oops)"],
             "attachments":{"ok":{"image/png":"aGVsbG8="}}},
            {"cell_type":"markdown","source":"![hi](../image.jpg)"}
        ]}"""
        self.assertEqual(
            list(readers.notebook(text)),
            [
                Reference("oops", kind="missing_attachment"),
                Reference("../image.jpg"),
            ],
        )

    def test_notebook_empty_attachment_data_is_unavailable(self):
        def notebook(attachments):
            cell = {"cell_type": "markdown",
                    "source": ["![photo](attachment:missing.png)"],
                    "attachments": attachments}
            return list(readers.notebook(json.dumps({"cells": [cell]})))

        missing = [Reference("missing.png", kind="missing_attachment")]
        self.assertEqual(notebook({"missing.png": {}}), missing)
        self.assertEqual(notebook({"missing.png": {"image/png": ""}}), missing)
        self.assertEqual(notebook({"missing.png": {"image/png": "  "}}), missing)
        self.assertEqual(notebook({"other.png": {"image/png": "aGVsbG8="}}), missing)
        self.assertEqual(notebook({"missing.png": {"image/png": "aGVsbG8="}}), [])
        # Multiline image data is stored as a list of strings: all-blank
        # chunks contain no image data, but any real chunk counts.
        self.assertEqual(notebook({"missing.png": {"image/png": ["", "  "]}}), missing)
        self.assertEqual(notebook({"missing.png": {"image/png": []}}), missing)
        self.assertEqual(notebook({"missing.png": {"image/png": ["aGVs", "bG8="]}}), [])
        self.assertEqual(notebook({"missing.png": {"image/png": ["", "aGVsbG8="]}}), [])
        # Another usable representation in the MIME bundle still counts.
        self.assertEqual(
            notebook({"missing.png": {"image/png": ["", " "], "text/plain": "aGVsbG8="}}),
            [],
        )
        with self.assertRaises(ValueError):
            notebook(["missing.png"])

    def test_pls_numbered_entries(self):
        text = ("[playlist]\n  fIlE1 = audio/Lake day.ogg  \nTitle1=Lake day\n"
                "File2=audio/missing.ogg\nFile3=https://example.org/radio?a=b\n"
                "Length1=42\n;File4=skip\n#File5=skip\nFile=skip\nFile6=  \n")
        self.assertEqual(list(readers.pls(text)), [
            Reference("audio/Lake day.ogg", 2, "path"),
            Reference("audio/missing.ogg", 4, "path"),
            Reference("https://example.org/radio?a=b", 5, "path"),
        ])

    def test_playlist_and_hls_media(self):
        text = '#EXTM3U\n#EXT-X-MAP:URI="seg0.mp4"\nC:\\Videos\\Episode 1.mp4\n'
        self.assertEqual(
            list(readers.playlist(text)),
            [
                Reference("seg0.mp4", 2),
                Reference("C:\\Videos\\Episode 1.mp4", 3, "path"),
            ],
        )

    def test_xspf_reads_track_media_and_ignores_descriptive_fields(self):
        text = """<?xml version="1.0"?>
<p:playlist xmlns:p="http://xspf.org/ns/0/" xmlns:ext="urn:metadata">
  <p:trackList>
    <p:track>
      <p:title>music/not-a-dependency.ogg</p:title>
      <p:location>music/Lake%20day.ogg</p:location>
      <p:image>covers/lake.jpg</p:image>
      <ext:location>metadata-only.ogg</ext:location>
    </p:track>
    <p:track>
      <p:location>https://audio.example.org/trail.ogg</p:location>
      <p:image> </p:image>
    </p:track>
  </p:trackList>
</p:playlist>"""
        _, read = readers.reader_for("Walk.XSPF")
        self.assertEqual(list(read(text)), [
            Reference("music/Lake%20day.ogg", 6),
            Reference("covers/lake.jpg", 7),
            Reference("https://audio.example.org/trail.ogg", 11),
        ])

    def test_xspf_refuses_document_types_and_malformed_xml(self):
        with self.assertRaisesRegex(ValueError, "Unsupported document declaration"):
            list(readers.xspf("<!DOCTYPE playlist><playlist/>"))
        with self.assertRaisesRegex(ValueError, "Invalid project XML"):
            list(readers.xspf("<playlist><trackList>"))

    def test_kdenlive_proxy_timewarp_and_generated_colour(self):
        text = """<mlt><producer>
<property name="resource">timewarp:2.0:clip.mp4</property>
<property name="kdenlive:proxy">proxy/clip.mp4</property>
<property name="resource">#ffffff</property>
<property name="kdenlive:proxy">-</property>
</producer></mlt>"""
        self.assertEqual(
            list(readers.kdenlive(text)),
            [
                Reference("clip.mp4", 2, "path"),
                Reference("proxy/clip.mp4", 3, "path"),
            ],
        )
        with self.assertRaises(ValueError):
            list(readers.kdenlive("<!DOCTYPE mlt><mlt/>"))
