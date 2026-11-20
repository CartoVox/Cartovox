"""Bind saved plates, gazetteer, chronology and reference chapters for reading."""
from __future__ import annotations

import html
import io
import json
import os
from pathlib import Path
import tempfile
import textwrap
import uuid
import zipfile

from PIL import Image

from .manifest import read_json
from .offline_web_map import _asset, _layers, _places, _raster, _timeline, LAYERS
from .player_handout import _campaign
from .ui_text import Text
from .web_assets import WebAssets
from .windows_safe import replace_file


def _saved_handbooks(world_dir):
    path = Path(world_dir) / "realm_handbooks.zip"
    if not path.is_file() or not path.resolve().is_relative_to(Path(world_dir).resolve()):
        return []
    rows = []
    with zipfile.ZipFile(path) as source:
        for item in source.infolist():
            local = Path(item.filename)
            if local.parts[:-1] != ("handbooks",) or local.suffix.lower() != ".md" or local.name == "README.md":
                continue
            text = source.read(item).decode("utf-8", errors="replace")
            title = next((line[2:].strip() for line in text.splitlines()
                          if line.startswith("# ")), local.stem)
            rows.append((title, text))
    return rows


def _author_sections(world_dir):
    from .calendar_designer import list_calendars
    from .gazetteer import build_gazetteer_index
    from .reader_packet import _timeline as chronicle

    places, peoples, tongues = [], [], []
    root = (Path(world_dir) / "codex" / "_generated").resolve()
    for row in build_gazetteer_index(world_dir, write_cache=False).get("entries", ()):
        kind = row.get("kind")
        if kind in {"world", "characters", "manuscript"}:
            continue
        text = row.get("subtitle") or ""
        if row.get("page"):
            path = (Path(world_dir) / row["page"]).resolve()
            if path.is_relative_to(root) and path.suffix.lower() == ".md" and path.is_file():
                text = path.read_text(encoding="utf-8", errors="replace")
        group = peoples if kind in {"realms", "cultures", "religions"} else tongues if kind == "tongues" else places
        group.append((str(row["name"]), text))
    # The handbook pipeline saves its compiled prose apart from the
    # Compendium pages. Bind those records too when they exist.
    handbooks = _saved_handbooks(world_dir)
    history = "\n".join(chronicle(world_dir))
    if not history:
        history = "\n".join(" · ".join(part for part in (row["date"], row["title"]) if part)
                            for row in _timeline(world_dir, None))
    calendars = []
    try:
        saved = list_calendars(world_dir)
    except LookupError:
        saved = {}
    if saved.get("world"):
        calendars.append(("World calendar", str(saved["world"].get("summary", ""))))
    for row in saved.get("calendars", ()):
        name = str(row.get("name") or row.get("title") or row.get("id") or "")
        parts = []
        for key in ("summary", "months", "festivals"):
            value = row.get(key)
            if isinstance(value, (list, tuple)):
                value = ", ".join(str(item.get("name") or item.get("label") or "")
                                  if isinstance(item, dict) else str(item) for item in value)
            if value:
                parts.append(str(value))
        if name:
            calendars.append((name, "\n".join(parts)))
    return [("Compendium", places), ("Timeline", [("", history)] if history else []),
            ("Peoples", peoples), ("Realm handbooks", handbooks),
            ("Tongues", tongues), ("Calendars", calendars)]


def _player_sections(world_dir, campaign):
    places, radius = _places(world_dir, campaign)
    sections = [("Compendium", [(row["name"], str(row.get("kind_label") or "")) for row in places]),
                ("Timeline", [(row["title"], "") for row in _timeline(world_dir, campaign)])]
    if campaign.get("clock_label"):
        sections.append(("Calendars", [("", str(campaign["clock_label"]))]))
    return sections, radius


def _picture(source, max_size=2400):
    with Image.open(source) as opened:
        image = opened.convert("RGB")
        image.thumbnail((max_size, max_size))
        file = io.BytesIO()
        image.save(file, "JPEG", quality=88, optimize=True)
        return file.getvalue()


def _atlas(world_dir, campaign, radius):
    from . import map_tiles
    from .pdf_atlas import atlas_plan, plate_caption, plate_sequence

    if campaign is None:
        plates = plate_sequence(world_dir)
        if plates and atlas_plan(world_dir)["ready"]:
            world = Path(world_dir).resolve()
            for plate in plates:
                path = Path(plate["path"]).resolve()
                if path.is_relative_to(world):
                    title, subtitle = plate_caption(plate)
                    yield " · ".join(part for part in (title, subtitle) if part), _picture(path)
            return
    layers = _layers(world_dir, campaign)
    # Use saved globe pixels with no labels when binding a fallback, or as
    # the only atlas source in a player copy. The player never gets an
    # author plate, depending on an overlay to hide its names or ink.
    if campaign is None:
        layers = {"relief": layers["relief"]}
    fog = campaign["fog"] if campaign is not None and campaign["fog"].get("enabled") else None
    size = map_tiles.TILE_SIZE
    for layer, revision in layers.items():
        picture = Image.new("RGB", (2 * size, size))
        for x in range(2):
            path = map_tiles.render_tile(world_dir, layer, 0, x, 0, expected_revision=revision)
            with Image.open(io.BytesIO(_raster(path, 0, x, 0, fog, radius))) as tile:
                picture.paste(tile, (x * size, 0))
        file = io.BytesIO()
        picture.save(file, "JPEG", quality=88, optimize=True)
        yield LAYERS[layer][0], file.getvalue()


def _lines(text, width):
    for line in str(text).splitlines():
        # Generated Compendium pages are text and wiki links. Keep the
        # text readable without embedding vault paths or live hyperlinks.
        line = line.strip()
        if line.startswith("#"):
            line = line.lstrip("#").strip()
        yield from textwrap.wrap(line, width) or [""]


def _text_pages(title, rows, first, index):
    sheets, page = [], []
    for name, text in rows:
        heading = list(_lines(name, 54))
        if len(page) + len(heading) + 2 > 42:
            sheets.append((title, page, None))
            page = []
        if name:
            index.append((name, first + len(sheets)))
            page.extend((True, line) for line in heading)
        for line in _lines(text, 78):
            if len(page) == 42:
                sheets.append((title, page, None))
                page = []
            page.append((False, line))
        if len(page) < 42:
            page.append((False, ""))
    if page:
        sheets.append((title, page, None))
    return sheets


def _pdf(path, title, atlas, sections, say):
    import matplotlib
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib.figure import Figure
    from .pdf_atlas import _font_properties

    faces = _font_properties()
    index = []
    contents = [(say("Atlas plates"), 3)]
    pages = [(say("Atlas plates"), [(True, line) for line in _lines(say(caption), 65)], picture)
             for caption, picture in atlas]
    for label, rows in sections:
        contents.append((say(label), len(pages) + 3))
        pages.extend(_text_pages(say(label), rows, len(pages) + 3, index))
    if index:
        label = say("Index")
        contents.append((label, len(pages) + 3))
        pairs = [("", f"{name}  ·  {number}") for name, number in sorted(index, key=lambda row: row[0].casefold())]
        pages.extend(_text_pages(label, pairs, len(pages) + 3, []))
    pages[:0] = [(say("World Bible"), [(True, line) for line in _lines(title, 44)], None),
                 (say("Contents"), [(False, f"{name}  ·  {number}") for name, number in contents], None)]
    with matplotlib.rc_context({"pdf.fonttype": 42}), PdfPages(path, metadata={"Title": title, "Author": "CartoVox"}) as pdf:
        for number, (heading, lines, picture) in enumerate(pages, 1):
            figure = Figure(figsize=(8.27, 11.69), facecolor="#fffdf8")
            figure.text(.10, .925, heading, size=23, fontproperties=faces["display"], color="#172932")
            figure.text(.10, .055, "CartoVox", size=9, fontproperties=faces["body"], color="#405560")
            figure.text(.90, .055, str(number), size=9, ha="right", fontproperties=faces["body"])
            y = .865
            for bold, line in lines:
                figure.text(.10, y, line, size=12 if bold else 10.5,
                            fontproperties=faces["display"] if bold else faces["body"], color="#172932", parse_math=False)
                y -= .018
            if picture:
                axis = figure.add_axes((.10, .13, .80, max(.15, y - .15)))
                with Image.open(io.BytesIO(picture)) as image:
                    axis.imshow(image)
                axis.set_axis_off()
            pdf.savefig(figure)

    from pypdf import PdfWriter
    from pypdf.annotations import Link

    writer = PdfWriter(clone_from=path)
    width, height = 8.27 * 72, 11.69 * 72
    for row, (label, number) in enumerate(contents):
        y = (.865 - .018 * row) * height
        writer.add_outline_item(label, number - 1)
        writer.add_annotation(1, Link(rect=(.10 * width, y - 4, .90 * width, y + 10),
                                      target_page_index=number - 1))
    temporary = path + ".linked"
    try:
        with open(temporary, "wb") as output:
            writer.write(output)
        replace_file(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _epub(path, title, atlas, sections, lang, say):
    from .manuscript.ebook import _Package, _ncx, _nav_body, _opf, _page

    book_id = "urn:uuid:" + str(uuid.uuid5(uuid.NAMESPACE_URL, "cartovox:world-bible:" + title))
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        archive.writestr("META-INF/container.xml",
            '<?xml version="1.0" encoding="UTF-8"?><container version="1.0" '
            'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
            '<rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
            '</rootfiles></container>')
        book = _Package(archive, lang)
        book.add("style.css", "body{line-height:1.5} figure{margin:1em 0} img{max-width:100%;height:auto}",
                 "text/css", "css")

        def chapter(slug, heading, body):
            name = f"{slug}.xhtml"
            book.page(name, html.escape(heading), f"<h1>{html.escape(heading)}</h1>" + body)
            book.toc.append({"label": heading, "href": name, "children": []})
            return name

        chapter("title", title, f"<p>{html.escape(say('World Bible'))}</p>")
        plates = []
        for i, (caption, bits) in enumerate(atlas):
            ref = book.add(f"plate-{i}.jpg", bits, "image/jpeg", f"image-{i}")
            label = html.escape(say(caption), quote=True)
            plates.append(f'<figure><img src="{ref}" alt="{label}"/><figcaption>{label}</figcaption></figure>')
        chapter("atlas", say("Atlas plates"), "".join(plates))
        index = []
        for section, (label, rows) in enumerate(sections):
            slug = f"section-{section}"
            body = []
            for ordinal, (name, text) in enumerate(rows):
                anchor = f"entry-{ordinal}"
                if name:
                    body.append(f'<h2 id="{anchor}">{html.escape(name)}</h2>')
                    index.append((name, f"{slug}.xhtml#{anchor}"))
                body.extend(f"<p>{html.escape(line)}</p>" for line in str(text).splitlines() if line.strip())
            chapter(slug, say(label), "".join(body))
        if index:
            chapter("index", say("Index"), "<ul>" + "".join(
                f'<li><a href="{href}">{html.escape(name)}</a></li>'
                for name, href in sorted(index, key=lambda row: row[0].casefold())) + "</ul>")
        contents = say("Contents")
        book.add("nav.xhtml", _page(lang, html.escape(contents), _nav_body(book, contents)),
                 "application/xhtml+xml", "nav", "nav")
        book.add("toc.ncx", _ncx(book, book_id, title), "application/x-dtbncx+xml", "ncx")
        archive.writestr("OEBPS/content.opf", _opf({"title": title}, {}, lang, book_id, book, False, bool(atlas)))


def build(world_dir, *, format="pdf", players=False, campaign_id=None, language="en"):
    from .map_furniture import world_title
    from types import SimpleNamespace

    if format not in {"pdf", "epub"}:
        raise ValueError(Text("Choose PDF or EPUB."))
    lang = language if language in {"de", "fr", "es", "pt", "pl"} else "en"
    words = json.loads(_asset(WebAssets.default(), f"locales/{lang}.json"))["messages"]
    campaign = _campaign(world_dir, campaign_id) if players else None
    if campaign is None:
        summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
        title = world_title(SimpleNamespace(summary=summary, world_dir=world_dir))
        sections, radius = _author_sections(world_dir), 6371.0
    else:
        title = campaign["player_title"]
        sections, radius = _player_sections(world_dir, campaign)
    sections = [(label, rows) for label, rows in sections if rows]
    atlas = list(_atlas(world_dir, campaign, radius))
    fd, path = tempfile.mkstemp(suffix=f".{format}")
    os.close(fd)
    try:
        if format == "pdf":
            _pdf(path, title, atlas, sections, lambda key: words.get(key, key))
        else:
            _epub(path, title, atlas, sections, lang, lambda key: words.get(key, key))
        if campaign is not None:
            current = _campaign(world_dir, campaign["id"])
            now = [(label, rows) for label, rows in _player_sections(world_dir, current)[0] if rows]
            if campaign != current or now != sections:
                raise ValueError(Text("Player visibility changed during export. Try again."))
        return path
    except BaseException:
        Path(path).unlink(missing_ok=True)
        raise
