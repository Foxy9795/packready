# PackReady

**Can you open this project without Wi-Fi?** Check the folder before you leave. Find missing images, music on another drive and files Windows still needs to download. Trace each problem back to the note, page or scene that uses it.

[Try the interactive report in your browser](https://foxy9795.github.io/packready/) · [PyPI](https://pypi.org/project/packready/) · [Tests](https://github.com/Foxy9795/packready/actions/workflows/tests.yml) · [MIT license](LICENSE)

[Download for Windows x64](https://github.com/Foxy9795/packready/releases/latest/download/PackReady.exe) · [Try the sample](#try-it-in-a-minute) · [What it checks](#what-it-checks) · [Find a first issue](https://github.com/Foxy9795/packready/labels/good%20first%20issue)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/report-dark.png">
  <img src="docs/report.png" alt="PackReady shows four blockers and one case mismatch in an Alpine field guide. The selected missing map is linked from two notes on line 5.">
</picture>

[Install as a Python dependency and run checks in CI](PYPI.md)

[Check that your Python wheel actually ships the files its help pages reference](docs/python-packages.md).

**For documentation CI**, run `packready check-links .` at the repository root. It checks local paths from Markdown documents, including images and wiki embeds, while skipping remote badges and URLs. It never fetches links. It checks the file portion of a link with a fragment, without validating heading names. Missing files, case mismatches, incomplete scans and an empty set of Markdown sources return a nonzero exit code. Use `packready scan` for full offline readiness.

## Try it in a minute

**Python 3.11+** — install from [PyPI](https://pypi.org/project/packready/) in a virtual environment.

```sh
python -m pip install packready
packready ui --sample
```

[Check your project on every pull request or before committing](docs/integrations.md).


[Check an Obsidian vault for missing embeds and Canvas files](docs/obsidian.md).

Prefer to start from scratch? [Rehearse a broken link, a repair and a verified ZIP in five minutes](docs/offline-rehearsal.md).

**Windows x64** — download [PackReady.exe](https://github.com/Foxy9795/packready/releases/latest/download/PackReady.exe), launch it and choose **Try a sample**. The standalone build is unsigned and needs no Python installation. The [release notes](https://github.com/Foxy9795/packready/releases/latest) include its SHA-256 checksum.

**From source** — extract the [source ZIP](https://github.com/Foxy9795/packready/archive/refs/heads/main.zip) or clone the repo. Use **Python 3.11 or newer**. The scanner and dashboard use the standard library.

- **Windows** — double-click `PackReady.cmd` and choose **Try a sample**. You can also drop a project folder onto the launcher.
- **macOS, Linux or Windows** — in the extracted folder, run `python -m packready ui --sample`. Use `python3` if that is your Python 3 command.
- **Without a folder picker** — run `python -m packready ui "path/to/project"`. The graphical folder and save dialogs use Tk, which is optional for the CLI.

The sample has four blockers and one item to review. Select **Contour map.pdf** to see both notes that refer to it. For your own folder, use **Open folder**, fix issues in your editor, then press **Rescan**. Search the **Files** tab to check what will travel. **Scan details** shows which formats were read and what was skipped.

The dashboard runs on `127.0.0.1` with a new port each time. It keeps scan results in memory and bundles its fonts, icons and illustration. Use the power button or Ctrl+C to quit. A closed tab leaves the server idle for up to 30 minutes.

## What it checks

| Project | References PackReady looks for |
| --- | --- |
| reStructuredText | Single-line image and figure directives in .rst files. Includes, substitutions and custom extensions need manual review. |
| Org mode (.org) | Single-line `[[file:images/lake.jpg]]` and `[[file:docs/guide.pdf][Guide]]` links, including spaces in paths. Skips comment lines and source blocks. Check multiline links, escaped brackets and search suffixes manually. |
| Markdown and Obsidian | Local links, images, reference definitions, wiki links, embeds and Canvas file nodes. Skips paired inline and multiline `%%` Obsidian comments outside code blocks (unmatched `%%` stays visible). For `[![map](map.png)](guide.pdf)`, PackReady checks both files. Check more complex nested links manually. |
| WebVTT thumbnails | Single-line `.vtt` cues like `thumbs/sheet.jpg#xywh=0,0,160,90` (JPEG, PNG, WebP, GIF or AVIF). Check other image formats and multiline cues manually. |
| Static sites | HTML and SVG assets (including external URLs in SVG paint, clip path, mask, filter, and marker attributes), legacy HTML `background` images on `body`, `table`, `tr`, `td` and `th`, simple relative HTML directory bases, stylesheets, responsive images and image preloads, CSS imports and URLs |
| Word, Excel and PowerPoint | Externally linked media and workbooks, local hyperlinks and missing embedded media in supported Open XML packages |
| Jupyter | Markdown cell images, links and missing cell attachments |
| Web app manifests | Icon and screenshot sources in .webmanifest files. Shortcut icons and manifests using a generic .json extension need manual checks. |
| PLS playlists | Numbered file entries, including local tracks and remote streams |
| Wavefront OBJ and MTL | One `mtllib` path per OBJ line. Texture maps (`map_Ka`, `map_Kd`, `map_Ks`, `map_Ns`, `map_d`, `map_bump`, `map_Bump`, `bump`) resolve from the MTL folder. Paths with spaces require double quotes. Texture options trigger a review without guessing the texture path. Check multiple libraries on one line and line continuations manually. |
| Godot and glTF | Quoted `res://` paths in text scenes and resources, external buffers and textures in `.gltf` |
| Tiled JSON | External tilesets, tileset and per-tile images, and image layers in .tmj and .tsj. XML maps and tilesets, generic .json, object templates, and custom property values are not read. |
| Playlists and video | M3U/M3U8 entries, HLS URI attributes, XSPF track locations and artwork, and selected Kdenlive/MLT resource and proxy paths. XSPF relative references are checked from the playlist folder. |
| Every folder | File inventory, skipped links, Windows offline and recall flags, optional SHA-256 hashes |

For HTML, the first `<base href>` can name a relative directory such as `assets/` or `../images/` inside the project. External stylesheets still resolve URLs from their own folder. Check other bases manually, including absolute URLs, paths without a trailing slash and encoded paths. For those, PackReady flags the base and continues checking relative references from the page folder.

A **blocker** means something the project needs may be missing from the copy. A **review** points to uncertainty, such as capitalization, ambiguous filenames or an unreadable source. If a missing file has a namesake elsewhere, PackReady suggests where to look. It never rewrites your project.

A clear scan only covers the references PackReady could read. Open the final copy offline in its original app to test plug-ins, generated paths and other runtime needs. See [coverage, exclusions and limitations](docs/coverage.md).

## Make a travel copy

1. Review the inventory. The ZIP includes **all included files**, even hidden or unreferenced ones. Check for private material before sharing.
2. Choose **Export → Verified travel ZIP** and save outside the project. PackReady scans again, checks filenames for portability, writes a new ZIP and reopens it to check each file by SHA-256. An incomplete inventory or a blocker prevents packing.
3. Extract on the destination computer. Use **Compare copy** against the original, or run `verify` against the included manifest. A matching copy can still have items to review.

You can also export a standalone, interactive HTML report, a text checklist, JSON or a printable summary. Reports include filenames and may include hostnames. Keep them private when the project is private.

## Command line

Use `python -m packready formats` to list the extensions and exact filenames (such as `project.godot`) recognized by this version without scanning a folder or starting the dashboard.

Run these from the checkout, or install with `python -m pip install .` and use `packready` in place of `python -m packready`.

```sh
python -m packready scan ./project
python -m packready scan ./project --html trip.packready.html --hash --json trip.packready.json
python -m packready verify ./copy trip.packready.json

python -m packready bundle ./project ./travel.zip
# After extracting travel.zip into ./destination
python -m packready verify ./destination ./destination/.packready/manifest.json
```

For a build check, run `python -m packready scan ./project --exclude "drafts/" --fail-on blockers --json -`. Repeat `--exclude` for more patterns. Use the same exclusions when comparing a separately copied folder. Report files need new names unless you explicitly pass `--force`. ZIP files always need new names.

| Exit | Meaning |
| --- | --- |
| 0 | Command completed and any selected check passed. Plain `scan` reports findings without failing. |
| 1 | Copy differs, or `--fail-on blockers` / `--fail-on any` was triggered. The latter also flags an empty scan. |
| 2 | Invalid input, unreadable project or failed operation |

## Help improve PackReady

New here? Visit the [pinned issues](https://github.com/Foxy9795/packready/issues) and check for a linked pull request before starting. You can test a reader with just Python. For dashboard work, try the sample first and follow the [browser test guide](CONTRIBUTING.md#test-the-dashboard).

Recent contributors made it possible to [total filtered files](https://github.com/Foxy9795/packready/pull/6), [find missing web app icons](https://github.com/Foxy9795/packready/pull/10) and [search a report with the slash key](https://github.com/Foxy9795/packready/pull/17). Each pull request shows the code and the tests behind one change.

[Pick a good first issue](https://github.com/Foxy9795/packready/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22good%20first%20issue%22) or [report a missed asset](https://github.com/Foxy9795/packready/issues/new/choose). A tiny invented project with one broken reference is especially useful. [CONTRIBUTING.md](CONTRIBUTING.md) explains how to add a file reader and test it without installing the original app.

Code is available under the [MIT license](LICENSE). See [artwork and font credits](docs/credits.md) for bundled assets.
