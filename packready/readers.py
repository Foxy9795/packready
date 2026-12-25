"""Static reference readers. Readers receive text only and never touch disk or the network."""

from __future__ import annotations

import html
import json
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from html.parser import HTMLParser
from pathlib import PurePosixPath
from xml.parsers import expat


@dataclass(frozen=True)
class Reference:
    target: str
    line: int | None = None
    kind: str = "asset"
    part: str = ""
    web_base: str = ""


Reader = Callable[[str], Iterator[Reference]]
READERS: dict[str, tuple[str, Reader]] = {}


def reader(name: str, *extensions: str):
    def register(function: Reader) -> Reader:
        for extension in extensions:
            READERS[extension] = (name, function)
        return function

    return register


def reader_for(path: str) -> tuple[str, Reader] | None:
    filename = PurePosixPath(path)
    return READERS.get(filename.name.casefold()) or READERS.get(filename.suffix.casefold())


_ORG_FILE = re.compile(r"\[\[file:([^\]]+)\](?:\[[^\]]*\])?\]", re.IGNORECASE)


@reader("Org mode", ".org")
def org(text: str) -> Iterator[Reference]:
    in_source = False
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.lstrip()
        if in_source:
            if stripped.casefold().rstrip() == "#+end_src":
                in_source = False
            continue
        if re.match(r"#\+begin_src\b", stripped, re.IGNORECASE):
            in_source = True
        elif not stripped.startswith("#"):
            for match in _ORG_FILE.finditer(line):
                yield Reference(match[1], number, "path")


def _line(text: str, index: int, start: int, number: int) -> int:
    return number + text.count("\n", start, index)


_CSS_URL = re.compile(
    r"""url\(\s*(?:"(?P<double>[^"]*)"|'(?P<single>[^']*)'|(?P<plain>[^()"']*))\s*\)""",
    re.IGNORECASE | re.DOTALL,
)
_CSS_TOKEN = re.compile(
    r"""(?P<string>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|"""
    r"""(?P<comment>/\*.*?\*/)|"""
    r"""@import\s+["'](?P<import>[^"']+)["']|"""
    r"""(?P<url>url\(\s*(?:"[^"]*"|'[^']*'|[^()"']*)\s*\))|"""
    r"""(?P<imageset>(?:-webkit-)?image-set\()""",
    re.IGNORECASE | re.DOTALL,
)


def _css_url_target(match: re.Match[str]) -> str:
    value = match["double"] if match["double"] is not None else match["single"] if match["single"] is not None else match["plain"]
    return value.strip()


def _image_set(text: str, start: int, previous: int, number: int) -> tuple[list[Reference], int, int, int]:
    references: list[Reference] = []
    depth, index, length = 1, start, len(text)
    while index < length and depth > 0:
        if text.startswith("/*", index):
            end = text.find("*/", index + 2)
            index = length if end < 0 else end + 2
        elif depth == 1 and (url_match := _CSS_URL.match(text, index)):
            number = _line(text, index, previous, number)
            previous = index
            references.append(Reference(_css_url_target(url_match), number))
            index = url_match.end()
        elif text[index] in {'"', "'"}:
            quote = text[index]
            end = index + 1
            while end < length and text[end] != quote:
                end += 2 if text[end] == "\\" and end + 1 < length else 1
            if end >= length:
                index = length
            else:
                if depth == 1:
                    number = _line(text, index, previous, number)
                    previous = index
                    target = text[index + 1 : end].strip()
                    if target:
                        references.append(Reference(target, number))
                index = end + 1
        elif text[index] == "(":
            depth += 1
            index += 1
        elif text[index] == ")":
            depth -= 1
            index += 1
        else:
            index += 1
    return references, index, previous, number


@reader("CSS", ".css")
def css(text: str) -> Iterator[Reference]:
    previous, number, pos = 0, 1, 0
    while match := _CSS_TOKEN.search(text, pos):
        number = _line(text, match.start(), previous, number)
        previous = match.start()
        pos = match.end()
        kind = match.lastgroup
        if kind in ("comment", "string"):
            continue
        if kind == "import":
            yield Reference(match["import"].strip(), number)
        elif kind == "url":
            url_match = _CSS_URL.match(text, match.start())
            if url_match:
                yield Reference(_css_url_target(url_match), number)
        elif kind == "imageset":
            refs, pos, previous, number = _image_set(text, match.end(), previous, number)
            yield from refs


def _srcset(value: str) -> Iterator[str]:
    # A data URI may itself contain commas. Descriptors end at the next separator.
    start = 0
    while start < len(value):
        while start < len(value) and (value[start].isspace() or value[start] == ","):
            start += 1
        end = start
        while end < len(value) and not value[end].isspace():
            end += 1
        item = value[start:end]
        if item:
            yield item.rstrip(",")
        if item.endswith(","):
            start = end
        else:
            comma = value.find(",", end)
            start = len(value) if comma < 0 else comma + 1


class WebReader(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.references: list[Reference] = []
        self.base: str | None = None
        self.in_style = False
        self.svg_depth = 0

    def add_css(self, text: str):
        offset = self.getpos()[0] - 1
        self.references.extend(Reference(ref.target, offset + ref.line) for ref in css(text))

    def handle_starttag(self, tag: str, attrs):
        values = dict(attrs)
        line = self.getpos()[0]
        self.in_style = tag == "style"
        if tag == "svg":
            self.svg_depth += 1
        if tag == "base" and "href" in values and self.base is None:
            self.base = (values["href"] or "").strip()
            if self.base:
                self.references.append(Reference(self.base, line, "base"))
        if tag in {"a", "area"} and values.get("href"):
            self.references.append(Reference(values["href"], line, "link"))
        if tag == "link":
            rel = set((values.get("rel") or "").lower().split())
            if values.get("href") and rel & {
                "stylesheet",
                "icon",
                "preload",
                "modulepreload",
                "manifest",
                "apple-touch-icon",
            }:
                self.references.append(Reference(values["href"], line))
            if "preload" in rel and (values.get("as") or "").lower() == "image":
                self.references.extend(Reference(url, line) for url in _srcset(values.get("imagesrcset") or ""))
        if tag in {"image", "use"}:
            link = values.get("href") or values.get("xlink:href")
            if link:
                self.references.append(Reference(link, line))
        if tag == "object" and values.get("data"):
            self.references.append(Reference(values["data"], line))
        if tag in {"body", "table", "tr", "td", "th"}:
            background = (values.get("background") or "").strip()
            if background:
                self.references.append(Reference(background, line))
        for field in ("src", "poster"):
            if values.get(field):
                self.references.append(Reference(values[field], line))
        if values.get("srcset"):
            self.references.extend(Reference(url, line) for url in _srcset(values["srcset"]))
        # SVG presentation attributes can reference another document just like inline CSS.
        fields = ("fill", "stroke", "style")
        if self.svg_depth:
            fields += ("clip-path", "mask", "filter", "marker", "marker-start", "marker-mid", "marker-end")
        for field in fields:
            if values.get(field):
                self.add_css(values[field])

    def handle_endtag(self, tag: str):
        if tag == "svg" and self.svg_depth:
            self.svg_depth -= 1
        if tag == "style":
            self.in_style = False

    def handle_data(self, data: str):
        if self.in_style:
            self.add_css(data)


@reader("Web page", ".html", ".htm", ".svg", ".xhtml")
def web(text: str) -> Iterator[Reference]:
    parser = WebReader()
    parser.feed(text)
    parser.close()
    for ref in parser.references:
        yield replace(ref, web_base=parser.base) if parser.base and ref.kind != "base" else ref


_VTT_TIME = r"(?:[0-9]{2,}:)?[0-5][0-9]:[0-5][0-9]\.[0-9]{3}"
_VTT_TIMING = re.compile(rf"{_VTT_TIME}[ \t]+-->[ \t]+{_VTT_TIME}(?:[ \t]+[a-z]+:\S+)*")
_VTT_THUMBNAIL = re.compile(
    r'([^\s?#<>"]+\.(?i:jpe?g|png|webp|gif|avif)(?:\?[^\s#<>"]*)?)'
    r"#xywh=(?:pixel:|percent:)?[0-9]+,[0-9]+,[0-9]+,[0-9]+"
)


@reader("WebVTT", ".vtt")
def webvtt(text: str) -> Iterator[Reference]:
    lines = text.splitlines()
    if not lines or not re.fullmatch(r"WEBVTT(?:[ \t].*)?", lines[0]):
        return

    # Inspect whole blocks so one line of a longer caption cannot become an asset.
    lines.append("")
    start = 0
    for number, line in enumerate(lines, 1):
        if line.strip():
            continue
        block = lines[start : number - 1]
        start = number
        if len(block) == 3:
            marker = block[0].split(maxsplit=1)[0]
            if marker in {"WEBVTT", "NOTE", "STYLE", "REGION"} or "-->" in block[0]:
                continue
            block = block[1:]
        if len(block) != 2 or not _VTT_TIMING.fullmatch(block[0].strip()):
            continue
        if match := _VTT_THUMBNAIL.fullmatch(block[1].strip()):
            yield Reference(match[1], number - 1)


_FENCE = re.compile(r"^ {0,3}([`]{3,}|~{3,})")
_WIKI = re.compile(r"(?<!\\)!?\[\[([^\]\n]+)\]\]")
_INLINE = re.compile(r"(?<![\\\[])(\[!|!?)\[(?:\\.|[^\[\]\\])*\]\(\s*")
_AFTER_THUMBNAIL = re.compile(
    r"""(?:\s+(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\((?:\\.|[^)\\])*\)))?"""  # Optional image title
    r"\s*\)\]\(\s*"
)
_DEFINITION = re.compile(r"^ {0,3}\[([^\]]+)\]:\s*(?:<([^>]+)>|(\S+))")
_REFERENCED = re.compile(r"(?<![\\\[])(!?)\[([^\]\[]+)\](?:\[([^\]]*)\])?(?![\[(])")
_ESCAPED = re.compile(r"\\([()\[\]<>#* _!])")


def _destination(text: str, start: int) -> tuple[str, int] | None:
    """Return the raw destination and the position just before any title or closing parenthesis."""
    if text.startswith("<", start):
        end = text.find(">", start + 1)
        return (text[start + 1 : end], end + 1) if end >= 0 else None
    depth, index = 0, start
    while index < len(text):
        char = text[index]
        if char == "\\" and index + 1 < len(text):
            index += 2
            continue
        if char == ")" and depth == 0:
            return text[start:index], index
        if char.isspace() and depth == 0:
            return (text[start:index], index) if ")" in text[index:] else None
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        index += 1
    return None


def _inline_targets(line: str) -> Iterator[tuple[str, str]]:
    for match in _INLINE.finditer(line):
        destination = _destination(line, match.end())
        if destination is None:
            continue
        value, end = destination
        yield value, "asset" if match[1] else "link"
        # A single image can be the entire label of a link, as in [![map](map.png)](guide.pdf).
        if match[1] == "[!" and (outer := _AFTER_THUMBNAIL.match(line, end)):
            if target := _destination(line, outer.end()):
                yield target[0], "link"


def _without_code(text: str) -> Iterator[tuple[int, str]]:
    fence = ""
    comment = False
    cleaned: list[tuple[int, str, bool]] = []
    for number, line in enumerate(text.splitlines(), 1):
        match = _FENCE.match(line)
        if fence:
            if match and match[1].startswith(fence) and not line[match.end() :].strip():
                fence = ""
            continue
        if match:
            fence = match[1]
            continue
        indented = line.startswith(("    ", "\t"))
        if not indented:
            if comment:
                _, end, line = line.partition("-->")
                if not end:
                    continue
                comment = False
            line = re.sub(r"<!--.*?-->", " ", line)
            if "<!--" in line:
                line = line.split("<!--", 1)[0]
                comment = True
            line = re.sub(r"(`+).*?\1", " ", line)
        cleaned.append((number, line, indented))

    # Strip only paired Obsidian %% ... %% comments; unmatched %% leaves later lines visible.
    total = len(cleaned)
    idx = 0
    while idx < total:
        number, line, indented = cleaned[idx]
        if indented or not line.strip():
            idx += 1
            continue
        line = re.sub(r"%%.*?%%", " ", line)
        if "%%" in line:
            close_idx = next((j for j in range(idx + 1, total) if "%%" in cleaned[j][1]), None)
            if close_idx is not None:
                prefix = line.split("%%", 1)[0]
                if prefix.strip():
                    yield number, prefix
                close_number, close_line, _ = cleaned[close_idx]
                tail = close_line.partition("%%")[2]
                cleaned[close_idx] = (close_number, tail, False)
                idx = close_idx
                continue
        yield number, line
        idx += 1


@reader("Markdown & Obsidian", ".md", ".markdown", ".mdown")
def markdown(text: str) -> Iterator[Reference]:
    definitions = {}
    uses = []
    for number, line in _without_code(text):
        definition = _DEFINITION.match(line)
        # Footnote definitions contain prose that can itself include links.
        if definition and not definition[1].startswith("^"):
            definitions.setdefault(definition[1].casefold(), definition[2] or definition[3])
            continue
        for match in _WIKI.finditer(line):
            target = match[1].split("|", 1)[0].split("#", 1)[0].strip()
            if target:
                yield Reference(target, number, "wiki")
        for value, kind in _inline_targets(line):
            if value:
                value = html.unescape(_ESCAPED.sub(r"\1", value))
                yield Reference(value, number, kind)
        for match in _REFERENCED.finditer(line):
            uses.append(((match[3] or match[2]).casefold(), number, "asset" if match[1] else "link"))
        if "<" in line:
            for ref in web(line):
                yield Reference(ref.target, number, ref.kind)
    for key, number, kind in uses:
        if key in definitions:
            yield Reference(definitions[key], number, kind)


@reader("reStructuredText", ".rst")
def rst(text: str) -> Iterator[Reference]:
    """Read single-line image targets outside literal blocks and directive bodies."""
    skip_indent = None
    for number, line in enumerate(text.expandtabs().splitlines(), 1):
        body = line.lstrip()
        if not body:
            continue
        indent = len(line) - len(body)
        if skip_indent is not None and indent > skip_indent:
            continue
        skip_indent = None
        match = re.fullmatch(r"\.\.\s+(image|figure)::\s+(.+)", body, re.IGNORECASE)
        if match:
            yield Reference(match[2].strip(), number)
            skip_indent = indent
        elif body.rstrip().endswith("::") or re.match(
            r"\.\.\s+(code|code-block|sourcecode|parsed-literal)::", body, re.IGNORECASE
        ):
            skip_indent = indent


def _object(text: str) -> dict:
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object.")
    return data


def _objects(data: dict, key: str) -> Iterator[dict]:
    items = data.get(key, [])
    if not isinstance(items, list):
        raise ValueError("Expected a list.")
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("Expected an object.")
        yield item


@reader("Web app manifest", ".webmanifest")
def webmanifest(text: str) -> Iterator[Reference]:
    data = _object(text)
    for section in ("icons", "screenshots"):
        for item in _objects(data, section):
            src = item.get("src")
            if not isinstance(src, str) or not src.strip():
                raise ValueError(f"Invalid image source in {section}.")
            yield Reference(src)


# A second token could be another library or part of a filename. Only accept
# one plain or double-quoted path, optionally followed by a comment.
_WAVEFRONT_PATH = re.compile(r"""(?:"([^"]+)"|(?![-#])([^\s"']+))(?:\s+#.*)?""")


def _wavefront_paths(
    text: str, statements: set[str], *, review_texture_options: bool = False
) -> Iterator[Reference]:
    for number, line in enumerate(text.splitlines(), 1):
        fields = line.strip().split(maxsplit=1)
        if len(fields) != 2 or fields[0] not in statements:
            continue
        if review_texture_options and fields[1].startswith("-"):
            yield Reference(fields[0], number, "wavefront_options")
        elif match := _WAVEFRONT_PATH.fullmatch(fields[1]):
            target = match[1] or match[2]
            if target.strip() and not target.endswith("\\"):
                yield Reference(target, number, "path")


@reader("Wavefront OBJ", ".obj")
def obj(text: str) -> Iterator[Reference]:
    yield from _wavefront_paths(text, {"mtllib"})


@reader("Wavefront MTL", ".mtl")
def mtl(text: str) -> Iterator[Reference]:
    maps = {"map_Ka", "map_Kd", "map_Ks", "map_Ns", "map_d", "map_bump", "map_Bump", "bump"}
    yield from _wavefront_paths(text, maps, review_texture_options=True)


@reader("glTF scene", ".gltf")
def gltf(text: str) -> Iterator[Reference]:
    data = _object(text)
    if not isinstance(data.get("asset"), dict):
        raise ValueError("Missing glTF asset metadata.")
    for section in ("buffers", "images"):
        for item in _objects(data, section):
            if "uri" in item:
                if not isinstance(item["uri"], str):
                    raise ValueError("Invalid resource URI.")
                yield Reference(item["uri"])


def _tiled_path(data: dict, field: str) -> Iterator[Reference]:
    if field in data:
        value = data[field]
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Invalid Tiled {field} path.")
        yield Reference(value, kind="path")


def _tiled_images(data: dict) -> Iterator[Reference]:
    yield from _tiled_path(data, "image")
    for tile in _objects(data, "tiles"):
        yield from _tiled_path(tile, "image")


@reader("Tiled JSON", ".tmj")
def tiled_map(text: str) -> Iterator[Reference]:
    data = _object(text)
    for tileset in _objects(data, "tilesets"):
        if "source" in tileset:
            yield from _tiled_path(tileset, "source")
        else:
            yield from _tiled_images(tileset)

    layers = [iter(_objects(data, "layers"))]
    while layers:
        layer = next(layers[-1], None)
        if layer is None:
            layers.pop()
        elif layer.get("type") == "group":
            layers.append(iter(_objects(layer, "layers")))
        elif layer.get("type") == "imagelayer":
            yield from _tiled_path(layer, "image")


@reader("Tiled JSON", ".tsj")
def tiled_tileset(text: str) -> Iterator[Reference]:
    yield from _tiled_images(_object(text))


@reader("Obsidian Canvas", ".canvas")
def canvas(text: str) -> Iterator[Reference]:
    for item in _objects(_object(text), "nodes"):
        if item.get("type") == "file" and isinstance(item.get("file"), str):
            yield Reference(item["file"], kind="root")
        elif item.get("type") == "text" and isinstance(item.get("text"), str):
            for ref in markdown(item["text"]):
                yield Reference(ref.target, kind=ref.kind)


def _attachment_has_data(value: object) -> bool:
    # Multiline attachment data is stored as a list of chunks, so a
    # non-empty list can still mean no image data at all.
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple)):
        return any(_attachment_has_data(item) for item in value)
    if isinstance(value, dict):
        return any(_attachment_has_data(item) for item in value.values())
    return bool(value)


@reader("Jupyter notebook", ".ipynb")
def notebook(text: str) -> Iterator[Reference]:
    for cell in _objects(_object(text), "cells"):
        if cell.get("cell_type") != "markdown":
            continue
        source = cell.get("source", "")
        if isinstance(source, list):
            source = "".join(source)
        if not isinstance(source, str):
            raise ValueError("Invalid notebook Markdown.")
        for ref in markdown(source):
            if ref.target.startswith("attachment:"):
                name = ref.target.removeprefix("attachment:")
                attachments = cell.get("attachments", {})
                if not isinstance(attachments, dict):
                    raise ValueError("Invalid notebook attachments.")
                entry = attachments.get(name)
                present = isinstance(entry, dict) and any(
                    _attachment_has_data(value) for value in entry.values()
                )
                if not present:
                    yield Reference(name, kind="missing_attachment")
            else:
                yield Reference(ref.target, kind=ref.kind)


@reader("Godot", ".tscn", ".tres", "project.godot")
def godot(text: str) -> Iterator[Reference]:
    for number, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith((";", "#")):
            continue
        for match in re.finditer(r'"res://([^"]+)"', line):
            yield Reference(match[1], number, "godot")


@reader("PLS playlist", ".pls")
def pls(text: str) -> Iterator[Reference]:
    for number, line in enumerate(text.splitlines(), 1):
        key, _, value = line.partition("=")
        if re.fullmatch(r"file[0-9]+", key.strip(), re.IGNORECASE) and value.strip():
            yield Reference(value.strip(), number, "path")


@reader("Media playlist", ".m3u", ".m3u8")
def playlist(text: str) -> Iterator[Reference]:
    for number, line in enumerate(text.splitlines(), 1):
        value = line.strip()
        if value and not value.startswith("#"):
            yield Reference(value, number, "path")
        elif value.startswith("#EXT-X-"):
            for match in re.finditer(r'URI="([^"]+)"', value):
                yield Reference(match[1], number)


def _parse_project_xml(parser, text: str) -> None:
    def reject_doctype(*_):
        raise ValueError("Unsupported document declaration.")

    parser.StartDoctypeDeclHandler = reject_doctype
    try:
        parser.Parse(text, True)
    except expat.ExpatError as exc:
        raise ValueError("Invalid project XML.") from exc


@reader("XSPF playlist", ".xspf")
def xspf(text: str) -> Iterator[Reference]:
    parser = expat.ParserCreate(namespace_separator=" ")
    path: list[str] = []
    references = []
    pieces: list[str] = []
    line = None

    def start(tag, _attrs):
        nonlocal line
        path.append(tag.removeprefix("http://xspf.org/ns/0/ "))
        if path[:-1] == ["playlist", "trackList", "track"] and path[-1] in {"location", "image"}:
            pieces.clear()
            line = parser.CurrentLineNumber

    def end(_tag):
        nonlocal line
        if line is not None and len(path) == 4:
            target = "".join(pieces).strip()
            if target:
                references.append(Reference(target, line))
            line = None
        path.pop()

    def characters(data):
        if line is not None and len(path) == 4:
            pieces.append(data)

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = characters
    _parse_project_xml(parser, text)
    yield from references


@reader("Kdenlive / MLT", ".kdenlive", ".mlt")
def kdenlive(text: str) -> Iterator[Reference]:
    parser = expat.ParserCreate()
    properties = {"resource", "kdenlive:proxy", "kdenlive:originalurl", "warp_resource"}
    references = []
    name, line, pieces = "", 0, []

    def start(tag, attrs):
        nonlocal name, line, pieces
        if tag == "property":
            name, line, pieces = attrs.get("name", ""), parser.CurrentLineNumber, []

    def end(tag):
        nonlocal name
        if tag == "property" and name in properties:
            value = "".join(pieces).strip()
            if name == "resource":
                value = re.sub(r"^(?:timewarp:)?-?\d+(?:\.\d+)?:", "", value)
            if value and value not in {"-", "<producer>", "black", "white"}:
                if not value.startswith(("#", "0x", "color:", "colour:")):
                    references.append(Reference(value, line, "path"))
        if tag == "property":
            name = ""

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = lambda data: pieces.append(data) if name in properties else None
    _parse_project_xml(parser, text)
    yield from references
