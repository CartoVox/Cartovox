"""E-books of a book: an EPUB 3 for every reading app, and a Kindle one.

Both are EPUB 3.3 publications: the ``mimetype`` first and stored, a
container naming one package document, the package's metadata (title,
author, language, series and number, ISBN, description, subjects, the
publication date and the accessibility a reader can rely on), a navigation
document with the contents and the landmarks, an NCX for older readers, one
XHTML file per page and a style sheet. The pages are the book's own: cover,
title page, copyright and dedication, contents, the book maps when asked
for, the Parts and chapters with their opening pictures, scene breaks and
emphasis, then the back pages and the Glossary. Comments and suggestions
never reach a reader (the text is the text as written, ``as_written``), and
footnotes only when the book asks for them, as pop-up notes.

The Kindle variant holds to Amazon KDP's ingestion rules: no CSS Kindle
drops (the openings are spans, never ``::first-letter``; no viewport units
or positioning), no variable fonts, every image under 5 MB, the cover at
KDP's 1:1.6 and not repeated as a page (Kindle puts its own cover first),
and the contents page always in the reading order. ``ebook_check.py``
checks a built file against the same rules before it is downloaded.
"""

from __future__ import annotations

import html
import io
import os
import re
import time
import uuid
import zipfile
from types import SimpleNamespace
from typing import Any

from .base import DOCX_FIGURE_MAX_PX, SCENE_BREAK_MARKS
from .book_language import book_language, chapter_heading, chapter_numbers, words
from .export import _art_html, _chapter_html, _matter, _matter_html, _part_html, _part_line
from .figures import figure_file, figure_label

EBOOK_FORMATS = ("epub", "kindle")
#: Amazon KDP's largest image inside a book.
KINDLE_IMAGE_BYTES = 5 * 1024 * 1024
#: KDP's ideal cover, 1:1.6; the EPUB's cover is drawn at the same size.
COVER_SIZE = (1600, 2560)
#: The finished cover art an author uploads is kept to this long edge.
COVER_MAX_PX = 2560

#: The faces CartoVox ships (web/vendor/fonts, all SIL OFL 1.1, which lets
#: them be embedded in a document; each carries its licence in its name
#: table, as THIRD-PARTY-NOTICES.md sets out), by the style's font choice:
#: the family, its files as (file, weight, style), and whether it is a
#: variable font, which Kindle cannot use. Georgia, Palatino, Baskerville,
#: Times and Charter are the reader's own system faces and are never embedded.
EMBEDDED_FACES: dict[str, tuple[str, tuple[tuple[str, str, str], ...], bool]] = {
    "atkinson": ("Atkinson Hyperlegible", (
        ("AtkinsonHyperlegible-Regular.ttf", "normal", "normal"), ("AtkinsonHyperlegible-Italic.ttf", "normal", "italic"),
        ("AtkinsonHyperlegible-Bold.ttf", "bold", "normal"), ("AtkinsonHyperlegible-BoldItalic.ttf", "bold", "italic"),
    ), False),
    "opendyslexic": ("OpenDyslexic", (
        ("OpenDyslexic-Regular.otf", "normal", "normal"), ("OpenDyslexic-Italic.otf", "normal", "italic"),
        ("OpenDyslexic-Bold.otf", "bold", "normal"), ("OpenDyslexic-BoldItalic.otf", "bold", "italic"),
    ), False),
    "inter": ("Archivo", (
        ("Archivo-Variable.ttf", "100 900", "normal"), ("Archivo-Italic-Variable.ttf", "100 900", "italic"),
    ), True),
    "display": ("Cinzel", (("Cinzel-Variable.ttf", "400 900", "normal"),), True),
}
FONT_STACKS = {
    "georgia": 'Georgia, "Times New Roman", serif',
    "palatino": '"Palatino Linotype", Palatino, "Book Antiqua", serif',
    "baskerville": 'Baskerville, "Baskerville Old Face", Georgia, serif',
    "times": '"Times New Roman", Times, serif',
    "charter": 'Charter, "Bitstream Charter", Georgia, serif',
    "inter": 'Archivo, "Helvetica Neue", Arial, sans-serif',
    "mono": '"Courier Prime", "Courier New", monospace',
    "atkinson": '"Atkinson Hyperlegible", Verdana, sans-serif',
    "opendyslexic": "OpenDyslexic, Verdana, sans-serif",
}
HEADING_STACKS = {"display": "Cinzel, Georgia, serif", "sans": 'Archivo, "Helvetica Neue", Arial, sans-serif'}
#: The faces a cover's lettering is drawn in, by the style's heading font.
COVER_FACES = {"display": "Cinzel-Variable.ttf", "serif": "Newsreader-Variable.ttf", "sans": "Archivo-Variable.ttf"}

#: A matter page's EPUB structural type.
EPUB_TYPES = {"copyright": "copyright-page", "dedication": "dedication", "acknowledgements": "acknowledgments",
              "about_author": "appendix", "also_by": "appendix", "dramatis": "appendix", "glossary": "glossary"}

#: The style sheet both e-books share. Kindle's rules shape it: lengths in
#: ems and per cent, no viewport units, positioning, negative margins or
#: text colour (a reader's night mode inverts the page), and the chapter
#: openings as floated spans.
EBOOK_CSS = """body { margin: 0; padding: 0; font-family: %(body)s; line-height: %(line)s; }
h1, h2, h3, h4, h5, h6 { font-family: %(heading)s; font-weight: 600; line-height: 1.25; page-break-after: avoid; }
p { margin: 0 0 %(gap)s; text-indent: %(indent)s; text-align: %(align)s; widows: 2; orphans: 2; }
p.first, p.opening, p.scene-break, p.ms-style-epigraph, p.ms-style-verse, p.ms-style-letter, blockquote p { text-indent: 0; }
p.scene-break { text-align: center; letter-spacing: 0.3em; margin: 1.2em 0; }
p.scene-space { margin: 0.75em 0; }
p.ms-style-epigraph { text-align: center; font-style: italic; margin: 1.5em 2em; }
p.ms-style-letter { font-style: italic; margin: 1em 2em; }
p.ms-style-verse { margin: 0 0 0.4em 2em; text-align: left; }
blockquote { margin: 1em 2em; }
code { font-family: monospace; }
section.chapter > h2 { text-align: %(heading_align)s; margin: 2em 0 1.5em; }
section.chapter h3, section.chapter h4 { text-align: %(heading_align)s; }
span.drop { float: left; font-size: 3.2em; line-height: 0.9; margin: 0.04em 0.08em 0 0; }
section.opening-small-caps span.lead, section.opening-both span.lead { font-variant: small-caps; letter-spacing: 0.04em; }
figure { margin: 1.5em 0; text-align: center; page-break-inside: avoid; }
figure img { max-width: 100%%; height: auto; }
figure.align-left { text-align: left; } figure.align-right { text-align: right; }
figcaption { font-size: 0.85em; font-style: italic; text-align: center; margin-top: 0.4em; }
figure.heading-art { margin: 0 0 1.5em; } figure.heading-art img { max-width: 60%%; }
section.part { text-align: center; margin-top: 30%%; page-break-before: always; }
section.part h1 { font-size: 1.6em; letter-spacing: 0.08em; }
section.part p.part-title { text-indent: 0; text-align: center; font-size: 1.3em; font-style: italic; }
section.cover { text-align: center; margin: 0; padding: 0; } section.cover img { max-width: 100%%; height: auto; }
section.titlepage { text-align: center; margin-top: 25%%; }
h1.book { font-size: 2em; text-align: center; margin: 0 0 0.5em; }
section.titlepage p { text-indent: 0; text-align: center; }
p.subtitle { font-style: italic; font-size: 1.2em; } p.author { margin-top: 2em; font-size: 1.1em; }
section.matter, nav.contents, section.maps { margin-top: 3em; }
section.matter p { text-indent: 0; margin-bottom: 0.6em; text-align: left; }
section.matter-copyright p { font-size: 0.85em; }
section.matter-dedication { margin-top: 30%%; } section.matter-dedication p { text-align: center; font-style: italic; }
section.matter h2, nav.contents h1, section.maps h1 { text-align: center; margin-bottom: 1.5em; }
nav.contents ol { list-style-type: none; padding-left: 0; margin-left: 0; }
nav.contents ol ol { margin-left: 1.5em; } nav.contents li { margin: 0 0 0.5em; }
nav.contents li.part > a { font-weight: 600; } nav a { text-decoration: none; }
section.maps figure { page-break-before: always; }
sup.fn { font-size: 0.75em; line-height: 0; } sup.fn a, a.fn-back { text-decoration: none; }
section.footnotes, aside.footnotes { margin-top: 2em; font-size: 0.88em; }
section.footnotes hr, aside.footnotes hr { width: 30%%; margin: 0 0 1em; }
section.footnotes p, aside.footnotes li { text-indent: 0; margin-bottom: 0.5em; }
.page-break { page-break-after: always; }
"""


def _css(style: dict[str, Any], faces: list[tuple[str, str, str, str]]) -> str:
    """The style sheet set for the book: its faces, measure and paragraphs."""
    from .. import author_fonts
    paragraphs = style.get("paragraphs", "indent")
    font_choice = style.get("font")
    heading = style.get("heading_font", "display")
    if author_fonts.is_author_font(font_choice) and author_fonts.css_family_name(font_choice):
        body_stack = f'"{author_fonts.css_family_name(font_choice)}", Georgia, serif'
    else:
        body_stack = FONT_STACKS.get(font_choice, FONT_STACKS["georgia"])
    if author_fonts.is_author_font(heading) and author_fonts.css_family_name(heading):
        heading_stack = f'"{author_fonts.css_family_name(heading)}", Georgia, serif'
    else:
        heading_stack = HEADING_STACKS.get(heading, body_stack)
    rules = EBOOK_CSS % {
        "body": body_stack,
        "heading": heading_stack,
        "line": style.get("line_height", "1.65"),
        "gap": "0.9em" if paragraphs in ("spaced", "both") else "0",
        "indent": "1.5em" if paragraphs in ("indent", "both") else "0",
        "align": style.get("text_align", "left") if style.get("text_align") in ("left", "justify") else "left",
        "heading_align": style.get("heading_align", "center"),
    }
    declared = "".join(
        f'@font-face {{ font-family: "{family}"; src: url("{href}"); font-weight: {weight}; font-style: {slant}; }}\n'
        for family, href, weight, slant in faces)
    return declared + rules


def _page(code: str, title: str, body: str) -> str:
    """One XHTML content document of the book."""
    return ('<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
            '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" '
            f'lang="{code}" xml:lang="{code}"><head><meta charset="utf-8"/><title>{title}</title>'
            '<link rel="stylesheet" type="text/css" href="style.css"/></head>'
            f'<body>{body}</body></html>\n')


def _escape(text: Any) -> str:
    return html.escape(str(text or ""), quote=False)


def _attr(text: Any) -> str:
    return html.escape(str(text or ""), quote=True)


def _fonts_dir() -> str:
    from ..paths import resource_path
    return str(resource_path("web", "vendor", "fonts"))


def _picture(path: str, kindle: bool, max_px: int = DOCX_FIGURE_MAX_PX) -> tuple[bytes, str, tuple[int, int]]:
    """A picture as it goes into the book: PNG at most ``max_px`` on its
    long edge (an 8K plate would only bloat the file), and for Kindle a
    JPEG instead when the PNG would pass KDP's 5 MB."""
    from PIL import Image
    with Image.open(path) as image:
        image.load()
        clear = image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info)
        picture = image.convert("RGBA" if clear else "RGB")
    if max(picture.size) > max_px:
        ratio = max_px / max(picture.size)
        picture = picture.resize((max(1, round(picture.width * ratio)), max(1, round(picture.height * ratio))),
                                 Image.Resampling.LANCZOS)
    out = io.BytesIO()
    picture.save(out, "PNG", optimize=True)
    if not kindle or out.tell() <= KINDLE_IMAGE_BYTES:
        return out.getvalue(), "png", picture.size
    return _jpeg(picture, KINDLE_IMAGE_BYTES), "jpg", picture.size


def _jpeg(picture: Any, limit: int) -> bytes:
    """``picture`` as a JPEG under ``limit`` bytes: the quality steps down,
    then the picture shrinks, until it fits."""
    from PIL import Image
    if picture.mode != "RGB":
        flat = Image.new("RGB", picture.size, "white")
        flat.paste(picture, mask=picture.getchannel("A") if "A" in picture.getbands() else None)
        picture = flat
    while True:
        for quality in (90, 80, 70, 60):
            out = io.BytesIO()
            picture.save(out, "JPEG", quality=quality, optimize=True)
            if out.tell() <= limit:
                return out.getvalue()
        picture = picture.resize((max(1, picture.width * 3 // 4), max(1, picture.height * 3 // 4)),
                                 Image.Resampling.LANCZOS)


def _cover_lines(draw: Any, text: str, font: Any, width: int) -> list[str]:
    """``text`` broken into lines no wider than ``width``."""
    lines: list[str] = []
    for word in text.split():
        trial = f"{lines[-1]} {word}" if lines else word
        if lines and draw.textlength(trial, font=font) <= width:
            lines[-1] = trial
        else:
            lines.append(word)
    return lines


def cover_picture(style: dict[str, Any], world_dir: str, title: str, kindle: bool) -> tuple[bytes, str] | None:
    """The e-book's cover as (bytes, extension), or None for a book without one.

    An uploaded picture (on the research shelf) is finished cover art: it is
    kept as it is, set on the cover's background at 1:1.6 for Kindle. A map
    or plate, or no picture at all, is drawn into a cover the way the book's
    cover design sets it: the picture filling or fitting the page, darkened
    for contrast, with the title, subtitle and author lettered over it.
    """
    from PIL import Image, ImageDraw, ImageFont
    own = str(style.get("_ebook_cover") or "")
    picture = own or (str(style.get("cover_image") or "") if style.get("cover_enabled", True) else "")
    if not own and not style.get("cover_enabled", True):
        return None
    source = os.path.realpath(figure_file(world_dir, picture)) if picture else ""
    if source and not os.path.isfile(source):
        source = ""
    background = style.get("cover_background") or "#183544"
    width, height = COVER_SIZE
    if source and own.startswith("codex/"):
        with Image.open(source) as image:
            art = image.convert("RGB")
        if max(art.size) > COVER_MAX_PX:
            art.thumbnail((COVER_MAX_PX, COVER_MAX_PX), Image.Resampling.LANCZOS)
        if kindle and abs(art.height / art.width - height / width) > 0.05:
            # Kept whole on the cover's background rather than cropped: the
            # art may carry its own lettering at its edges.
            scale = min(width / art.width, height / art.height)
            fitted = art.resize((max(1, round(art.width * scale)), max(1, round(art.height * scale))),
                                Image.Resampling.LANCZOS)
            art = Image.new("RGB", COVER_SIZE, background)
            art.paste(fitted, ((width - fitted.width) // 2, (height - fitted.height) // 2))
        return _jpeg(art, KINDLE_IMAGE_BYTES), "jpg"
    canvas = Image.new("RGB", COVER_SIZE, background)
    if source:
        with Image.open(source) as image:
            art = image.convert("RGB")
        fill = style.get("cover_fit", "cover") == "cover"
        scale = (max if fill else min)(width / art.width, height / art.height)
        art = art.resize((max(1, round(art.width * scale)), max(1, round(art.height * scale))),
                         Image.Resampling.LANCZOS)
        canvas.paste(art, ((width - art.width) // 2, (height - art.height) // 2))
        shade = int(style.get("cover_shade", 40) or 0)
        if shade:
            canvas = Image.blend(canvas, Image.new("RGB", COVER_SIZE, "black"), shade / 100)
    draw = ImageDraw.Draw(canvas)
    fonts = _fonts_dir()

    from .. import author_fonts

    def face(name: str, size: int) -> Any:
        if author_fonts.is_author_font(name):
            custom_path = author_fonts.font_path(name)
            if custom_path:
                try:
                    return ImageFont.truetype(custom_path, size)
                except OSError:
                    pass
            name = COVER_FACES["display"]
        try:
            return ImageFont.truetype(os.path.join(fonts, name), size)
        except OSError:
            return ImageFont.load_default(size)

    margin = round(width * 0.08)
    measure = width - 2 * margin
    size = round(int(style.get("cover_title_size", 44) or 44) * 3.6)
    heading_choice = style.get("heading_font")
    title_font_name = heading_choice if author_fonts.is_author_font(heading_choice) else COVER_FACES.get(heading_choice, COVER_FACES["display"])
    title_face = face(title_font_name, size)
    lines = _cover_lines(draw, title, title_face, measure)
    while size > 48 and (len(lines) > 4 or any(draw.textlength(line, font=title_face) > measure for line in lines)):
        size = round(size * 0.9)
        title_face = face(title_font_name, size)
        lines = _cover_lines(draw, title, title_face, measure)
    block = [(line, title_face, round(size * 1.15)) for line in lines]
    small = face("Newsreader-Variable.ttf", max(40, size // 2))
    if style.get("subtitle"):
        block += [(line, small, round(small.size * 1.3)) for line in _cover_lines(draw, style["subtitle"], small, measure)]
    if style.get("author"):
        block += [("", small, round(small.size * 0.8)), (style["author"], small, round(small.size * 1.3))]
    total = sum(step for _line, _font, step in block)
    top = {"top": round(height * 0.1), "bottom": round(height * 0.9) - total}.get(
        style.get("cover_position", "center"), (height - total) // 2)
    align = style.get("cover_align", "center")
    colour = style.get("cover_color") or "#fff7e6"
    for line, font, step in block:
        if line:
            length = draw.textlength(line, font=font)
            left = {"left": margin, "right": width - margin - length}.get(align, (width - length) / 2)
            draw.text((left, top), line, font=font, fill=colour)
        top += step
    return _jpeg(canvas, KINDLE_IMAGE_BYTES), "jpg"


def _book_maps(world_dir: str, used: set[str]) -> list[str]:
    """The book maps saved for the manuscript (world/book_map.py
    ``save_figure``) that no chapter already shows, world-relative."""
    from .scene_map import FIGURES_DIR
    folder = os.path.join(world_dir, FIGURES_DIR)
    if not os.path.isdir(folder):
        return []
    prefix = FIGURES_DIR.replace(os.sep, "/")
    return [f"{prefix}/{name}" for name in sorted(os.listdir(folder))
            if re.fullmatch(r"book-map-[A-Za-z0-9_.-]+\.png", name) and f"{prefix}/{name}" not in used]


def _world_name(world_dir: str) -> str:
    from ..manifest import read_json
    from ..map_furniture import world_title
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    return world_title(SimpleNamespace(summary=summary, world_dir=world_dir))


class _Package:
    """The files of one EPUB as they are written: its manifest, spine,
    contents and landmarks, kept in step with the archive."""

    def __init__(self, archive: zipfile.ZipFile, code: str):
        self.archive = archive
        self.code = code
        self.items: list[tuple[str, str, str, str]] = []
        self.spine: list[str] = []
        self.toc: list[dict[str, Any]] = []
        self.landmarks: list[tuple[str, str, str]] = []

    def add(self, href: str, data: bytes | str, media_type: str, ident: str, properties: str = "") -> str:
        self.archive.writestr(f"OEBPS/{href}", data, compress_type=zipfile.ZIP_DEFLATED)
        self.items.append((ident, href, media_type, properties))
        return href

    def page(self, name: str, title: str, body: str, ident: str = "") -> str:
        """An XHTML page in the reading order, under ``ident`` (its name by default)."""
        ident = ident or name.rsplit(".", 1)[0]
        self.add(name, _page(self.code, title, body), "application/xhtml+xml", ident)
        self.spine.append(ident)
        return name

    def landmark(self, kind: str, href: str, label: str) -> None:
        if not any(row[0] == kind for row in self.landmarks):
            self.landmarks.append((kind, href, label))


def book_epub(manifest: dict[str, Any], pages: list[dict[str, Any]], world_dir: str, kindle: bool = False) -> bytes:
    """The book as an EPUB 3; with ``kindle``, held to Amazon KDP's rules."""
    style = manifest["style"]
    code = book_language(style)
    title = _escape(manifest["title"])
    author = str(style.get("author") or "").strip()
    isbn = str(style.get("isbn") or "")
    book_id = (f"urn:isbn:{isbn}" if isbn
               else "urn:uuid:" + str(uuid.uuid5(uuid.NAMESPACE_URL, "atlas:" + manifest["title"])))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        archive.writestr("META-INF/container.xml", (
            '<?xml version="1.0" encoding="utf-8"?>\n<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
            '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>\n'),
            compress_type=zipfile.ZIP_DEFLATED)
        book = _Package(archive, code)

        # The faces: the body's and the headings', when CartoVox ships them
        # or the author imported them (and their licence permits embedding).
        from .. import author_fonts
        faces: list[tuple[str, str, str, str]] = []
        if style.get("ebook_fonts", True):
            heading_choice = style.get("heading_font", "display")
            wanted = [
                style.get("font"),
                heading_choice if author_fonts.is_author_font(heading_choice)
                else {"display": "display", "sans": "inter"}.get(heading_choice),
            ]
            for key in dict.fromkeys(wanted):
                if author_fonts.is_author_font(key):
                    entry = author_fonts.get(key)
                    if not entry or not entry.get("embeddable_pdf"):
                        continue
                    custom_path = author_fonts.font_path(key)
                    if not custom_path:
                        continue
                    with open(custom_path, "rb") as handle:
                        data = handle.read()
                    kind = author_fonts.MIME_TYPES[entry["format"]]
                    href = book.add(f"fonts/{entry['filename']}", data, kind, f"font-{entry['id']}")
                    faces.append((entry["css_family"], href, "normal", "normal"))
                    continue
                if key not in EMBEDDED_FACES:
                    continue
                family, files, variable = EMBEDDED_FACES[key]
                if variable and kindle:
                    continue
                for index, (name, weight, slant) in enumerate(files, 1):
                    path = os.path.join(_fonts_dir(), name)
                    if not os.path.isfile(path):
                        continue
                    with open(path, "rb") as handle:
                        data = handle.read()
                    kind = "font/otf" if name.endswith(".otf") else "font/ttf"
                    href = book.add(f"fonts/{name}", data, kind, f"font-{key}-{index}")
                    faces.append((family, href, weight, slant))
        book.add("style.css", _css(style, faces), "text/css", "css")

        art_count = [0]

        def heading_art(path: str, stem: str) -> str:
            """A heading picture put in the book; its src, or "" when gone."""
            source = os.path.realpath(os.path.join(world_dir, path)) if path else ""
            root = os.path.realpath(world_dir)
            if not source or not source.startswith(root + os.sep) or not os.path.isfile(source):
                return ""
            data, ext, _size = _picture(source, kindle)
            art_count[0] += 1
            return book.add(f"images/art-{stem}.{ext}", data, f"image/{'jpeg' if ext == 'jpg' else 'png'}", f"art-{stem}")

        figure_hrefs: dict[str, str] = {}

        def figure(path: str) -> str:
            """A chapter's figure (or a book map) put in the book once; its src."""
            if path in figure_hrefs:
                return figure_hrefs[path]
            source = figure_file(world_dir, path)
            href = ""
            if os.path.isfile(source):
                data, ext, _size = _picture(source, kindle)
                stem = re.sub(r"\.png$", "", _png_name(path))
                href = book.add(f"images/{stem}.{ext}", data, f"image/{'jpeg' if ext == 'jpg' else 'png'}",
                                f"img{len(figure_hrefs) + 1}")
            figure_hrefs[path] = href
            return href

        # The cover: the picture a store and the shelf show. Kindle draws
        # its own cover page from it, so only the EPUB has one as a page.
        cover = cover_picture(style, world_dir, style.get("cover_title") or manifest["title"], kindle)
        if cover:
            data, ext = cover
            book.add(f"images/cover.{ext}", data, "image/jpeg" if ext == "jpg" else "image/png",
                     "cover-image", "cover-image")
            if not kindle:
                alt = words("Cover of {title}", code, title=manifest["title"])
                book.page("cover.xhtml", title, f'<section epub:type="cover" class="cover">'
                          f'<img src="images/cover.{ext}" alt="{_attr(alt)}"/></section>')
                book.landmark("cover", "cover.xhtml", words("Cover", code))

        title_page = [f'<h1 class="book">{title}</h1>']
        if style.get("subtitle"):
            title_page.append(f'<p class="subtitle">{_escape(style["subtitle"])}</p>')
        if author:
            title_page.append(f'<p class="author">{_escape(author)}</p>')
        if style.get("series"):
            series = (words("{series}, book {number}", code, series=style["series"], number=style["series_number"])
                      if style.get("series_number") else style["series"])
            title_page.append(f'<p class="series">{_escape(series)}</p>')
        book.page("title.xhtml", title, '<section epub:type="titlepage" class="titlepage">' + "".join(title_page) + "</section>")
        book.landmark("titlepage", "title.xhtml", words("Title page", code))
        for key, heading, text in _matter(style, "front"):
            book.page(f"{key.replace('_', '-')}.xhtml", _escape(heading or key.capitalize()),
                      _matter_html(key, heading, text).replace("<section ", f'<section epub:type="{EPUB_TYPES[key]}" ', 1))
        # Kindle asks for a contents page in the reading order; the EPUB has
        # one there when the book prints one, and in the reading app's menu always.
        if (style.get("contents_page") or kindle) and pages:
            book.spine.append("nav")
            book.landmark("toc", "nav.xhtml#toc", words("Contents", code))

        mark = SCENE_BREAK_MARKS.get(style.get("scene_break"), "* * *")
        opening = style.get("opening", "plain")
        notes_as = "epub" if style.get("ebook_footnotes") else "omit"
        world_name = None

        def alt(path: str) -> str:
            nonlocal world_name
            if re.search(r"/book-map-[^/]+$", path):
                world_name = world_name or _world_name(world_dir)
                return words("Map of {world}", code, world=world_name)
            return figure_label(path)

        chapters: list[tuple[int, dict[str, Any], str, list[str]]] = []
        used: set[str] = set()
        for index, page in enumerate(pages, 1):
            body, paths = _chapter_html(page["markdown"], "images/", f"c{index}", mark,
                                        notes_as=notes_as, opening=opening, alt=alt)
            used.update(paths)
            chapters.append((index, page, body, paths))

        if style.get("ebook_maps"):
            maps = [(path, figure(path)) for path in _book_maps(world_dir, used)]
            maps = [(path, href) for path, href in maps if href]
            if maps:
                heading = words("Maps", code)
                body = "".join(f'<figure><img src="{_attr(href)}" alt="{_attr(alt(path))}"/>'
                               f'<figcaption>{_escape(alt(path))}</figcaption></figure>' for path, href in maps)
                book.page("maps.xhtml", _escape(heading), f'<section class="maps"><h1>{_escape(heading)}</h1>{body}</section>')
                book.toc.append({"label": heading, "href": "maps.xhtml", "children": []})

        parent: list[dict[str, Any]] = book.toc
        numbers = chapter_numbers([page["title"] for _index, page, _body, _paths in chapters])
        for index, page, body, paths in chapters:
            for path in sorted(set(paths)):
                href = figure(path)
                src = f'src="images/{html.escape(path, quote=True)}"'
                if href:
                    body = body.replace(src, f'src="{_attr(href)}"')
                else:
                    # A figure whose picture is gone is left out, not shown broken.
                    body = re.sub(r'<figure[^>]*><img ' + re.escape(src) + r'[^>]*/>(?:<figcaption>.*?</figcaption>)?</figure>',
                                  "", body)
            chapter_title = page["title"]
            if style.get("chapter_numbers", True):
                chapter_title = chapter_heading(chapter_title, numbers[index - 1], code)
            name = f"chapter-{index:03d}.xhtml"
            if page.get("part"):
                part_name = f"part-{index:03d}.xhtml"
                line = _part_line(page["part"])
                art = heading_art(page["part"].get("image"), f"part-{index:03d}")
                book.page(part_name, _escape(line), _part_html(page["part"], epub=True, art=art,
                                                                alt=figure_label(page["part"].get("image") or "")))
                entry = {"label": line, "href": part_name, "children": [], "part": True}
                book.toc.append(entry)
                parent = entry["children"]
                book.landmark("bodymatter", part_name, words("Beginning", code))
            art = heading_art(page.get("image"), f"chapter-{index:03d}")
            book.page(name, _escape(chapter_title),
                      f'<section class="chapter opening-{_attr(opening)}" epub:type="chapter">'
                      f'{_art_html(art, figure_label(page.get("image") or ""))}<h2>{_escape(chapter_title)}</h2>\n{body}\n</section>',
                      ident=f"c{index}")
            parent.append({"label": chapter_title, "href": name, "children": []})
            book.landmark("bodymatter", name, words("Beginning", code))
        for key, heading, text in _matter(style, "back"):
            name = f"{key.replace('_', '-')}.xhtml"
            book.page(name, _escape(heading),
                      _matter_html(key, heading, text).replace("<section ", f'<section epub:type="{EPUB_TYPES[key]}" ', 1))
            book.toc.append({"label": heading, "href": name, "children": []})

        contents = words("Contents", code)
        book.add("nav.xhtml", _page(code, _escape(contents), _nav_body(book, contents)),
                 "application/xhtml+xml", "nav", "nav")
        book.add("toc.ncx", _ncx(book, book_id, manifest["title"]), "application/x-dtbncx+xml", "ncx")
        pictures = bool(cover or figure_hrefs or art_count[0])
        archive.writestr("OEBPS/content.opf", _opf(manifest, style, code, book_id, book, bool(cover), pictures),
                         compress_type=zipfile.ZIP_DEFLATED)
    return buffer.getvalue()


def _png_name(path: str) -> str:
    from ..sheet_files import png_name
    return png_name(path)


def _toc_html(rows: list[dict[str, Any]]) -> str:
    items = []
    for row in rows:
        kind = ' class="part"' if row.get("part") else ""
        inner = f'<ol>{_toc_html(row["children"])}</ol>' if row["children"] else ""
        items.append(f'<li{kind}><a href="{_attr(row["href"])}">{_escape(row["label"])}</a>{inner}</li>')
    return "".join(items)


def _nav_body(book: _Package, contents: str) -> str:
    """The navigation document: the contents, Parts holding their chapters,
    and the landmarks a reading app's "go to" menu offers."""
    landmarks = "".join(f'<li><a epub:type="{kind}" href="{_attr(href)}">{_escape(label)}</a></li>'
                        for kind, href, label in book.landmarks)
    return (f'<nav epub:type="toc" id="toc" class="contents"><h1>{_escape(contents)}</h1><ol>{_toc_html(book.toc)}</ol></nav>'
            + (f'<nav epub:type="landmarks" id="landmarks" hidden="hidden"><ol>{landmarks}</ol></nav>' if landmarks else ""))


def _ncx(book: _Package, book_id: str, title: str) -> str:
    """The NCX contents an EPUB 2 reader (and older Kindles) read."""
    order = [0]

    def points(rows: list[dict[str, Any]]) -> str:
        out = []
        for row in rows:
            order[0] += 1
            out.append(f'<navPoint id="np{order[0]}" playOrder="{order[0]}"><navLabel><text>{_escape(row["label"])}</text>'
                       f'</navLabel><content src="{_attr(row["href"])}"/>{points(row["children"])}</navPoint>')
        return "".join(out)

    depth = 2 if any(row["children"] for row in book.toc) else 1
    return ('<?xml version="1.0" encoding="utf-8"?>\n<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
            f'<head><meta name="dtb:uid" content="{_attr(book_id)}"/><meta name="dtb:depth" content="{depth}"/>'
            '<meta name="dtb:totalPageCount" content="0"/><meta name="dtb:maxPageNumber" content="0"/></head>'
            f'<docTitle><text>{_escape(title)}</text></docTitle><navMap>{points(book.toc)}</navMap></ncx>\n')


def _opf(manifest: dict[str, Any], style: dict[str, Any], code: str, book_id: str, book: _Package,
         cover: bool, pictures: bool) -> str:
    """The package document: the book's metadata, its files and their order."""
    isbn = str(style.get("isbn") or "")
    meta = [f'<dc:identifier id="bookid">{_escape(book_id)}</dc:identifier>']
    if isbn:
        meta.append(f'<meta refines="#bookid" property="identifier-type" scheme="onix:codelist5">'
                    f'{"15" if len(isbn) == 13 else "02"}</meta>')
    meta.append(f'<dc:title id="title">{_escape(manifest["title"])}</dc:title>'
                '<meta refines="#title" property="title-type">main</meta>')
    if style.get("subtitle"):
        meta.append(f'<dc:title id="subtitle">{_escape(style["subtitle"])}</dc:title>'
                    '<meta refines="#subtitle" property="title-type">subtitle</meta>')
    if style.get("author"):
        meta.append(f'<dc:creator id="creator">{_escape(style["author"])}</dc:creator>'
                    '<meta refines="#creator" property="role" scheme="marc:relators">aut</meta>')
    meta.append(f"<dc:language>{code}</dc:language>")
    if style.get("description"):
        meta.append(f'<dc:description>{_escape(style["description"])}</dc:description>')
    for subject in [row.strip() for row in str(style.get("subjects") or "").split(",") if row.strip()]:
        meta.append(f"<dc:subject>{_escape(subject)}</dc:subject>")
    if style.get("publication_date"):
        meta.append(f'<dc:date>{_escape(style["publication_date"])}</dc:date>')
    if style.get("series"):
        meta.append(f'<meta property="belongs-to-collection" id="series">{_escape(style["series"])}</meta>'
                    '<meta refines="#series" property="collection-type">series</meta>')
        if style.get("series_number"):
            meta.append(f'<meta refines="#series" property="group-position">{_escape(style["series_number"])}</meta>')
    meta.append(f'<meta property="dcterms:modified">{time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}</meta>')
    # What a reader using assistive technology can count on (EPUB
    # Accessibility 1.1): text throughout, pictures described, a contents
    # list and the reading order kept.
    meta.append('<meta property="schema:accessMode">textual</meta>')
    if pictures:
        meta.append('<meta property="schema:accessMode">visual</meta>'
                    '<meta property="schema:accessibilityFeature">alternativeText</meta>')
    meta.append('<meta property="schema:accessModeSufficient">textual</meta>'
                '<meta property="schema:accessibilityFeature">tableOfContents</meta>'
                '<meta property="schema:accessibilityFeature">readingOrder</meta>'
                '<meta property="schema:accessibilityHazard">none</meta>')
    if cover:
        # The EPUB 2 cover pointer older readers and Kindle still look for.
        meta.append('<meta name="cover" content="cover-image"/>')
    items = "".join(f'<item id="{_attr(ident)}" href="{_attr(href)}" media-type="{media_type}"'
                    + (f' properties="{properties}"' if properties else "") + "/>"
                    for ident, href, media_type, properties in book.items)
    spine = "".join(f'<itemref idref="{_attr(ident)}"/>' for ident in book.spine)
    return ('<?xml version="1.0" encoding="utf-8"?>\n'
            f'<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid" xml:lang="{code}">'
            '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">' + "".join(meta) + "</metadata>"
            f"<manifest>{items}</manifest>"
            f'<spine toc="ncx">{spine}</spine></package>\n')
