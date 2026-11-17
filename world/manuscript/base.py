"""Constants, bounds and the errors the manuscript raises."""

from __future__ import annotations

import os
import re
from typing import Any


SCHEMA_VERSION = 3
NOVELS_DIR = os.path.join("codex", "novels")
MANIFEST_NAME = "manuscript.json"
HISTORY_DIR = ".history"
TRASH_DIR = ".trash"
TRASH_META = "trash.json"
HISTORY_KEEP = 50
MAX_TITLE_CHARS = 120
MAX_SYNOPSIS_CHARS = 4_000
MAX_NOTES_CHARS = 8_000
MAX_DETAIL_CHARS = 160
MAX_LABELS = 12
MAX_LABEL_CHARS = 40
# A chapter is normally a few thousand words. These ceilings are here so a
# runaway paste cannot fill a disk, not to have an opinion about length: the
# four-megabyte one used to refuse a whole book arriving as a single chapter,
# which is exactly what an import does when it cannot find the chapter breaks
# -- the author met two failures at once and only the second one spoke.
MAX_CHAPTER_BYTES = 48 * 1024 * 1024
MAX_CHAPTER_BATCH = 5_000
MAX_TARGET_WORDS = 10_000_000
#: A heading picture in Word: this share of the text width, at most this
#: share of the text height, so the title and the first lines share its page.
HEADING_ART_PERCENT = 60
HEADING_ART_TALL = 0.3
STATUSES = ("outline", "draft", "revising", "done")
DEFAULT_STATUS = "draft"

# How a book is set: the author's typesetting choices, saved with the book so
# the editor, the read view and the exports agree. Every field is an
# enumeration or a bounded number; nothing here is free-form except names.
STYLE_CHOICES: dict[str, tuple[str, ...]] = {
    "font": ("georgia", "palatino", "baskerville", "times", "charter", "inter", "mono",
             "atkinson", "opendyslexic"),
    "heading_font": ("display", "serif", "sans"),
    "line_height": ("1.5", "1.65", "1.8", "2"),
    "measure": ("narrow", "normal", "wide", "full"),
    "paragraphs": ("spaced", "indent", "both"),
    "page_margin": ("narrow", "normal", "wide"),
    # "paperback-…": the author on left-hand pages, the title or chapter on right-hand ones.
    "header": ("author-title", "author", "title", "chapter", "paperback-title", "paperback-chapter", "custom", "none"),
    "footer": ("page", "page-title", "custom", "none"),
    # "trade" is 6 x 9 in; the rest are the trims world/book_map.py TRIMS names.
    "page_size": ("letter", "a4", "trade", "5x8", "5.25x8", "5.5x8.5", "6.14x9.21", "a5", "b-format"),
    # Extra room on the bound edge of a printed page, alternating left and right.
    "page_gutter": ("none", "narrow", "normal", "wide"),
    # Print / PDF only: the picture area beyond the trim a printer cuts off,
    # the two sizes print-on-demand services ask for.
    "print_bleed": ("none", "3mm", "0.125in"),
    # Fewest lines of a paragraph left alone at the foot or head of a page.
    "keep_lines": ("off", "2", "3"),
    "page_layout": ("prose", "rulebook"),
    "page_theme": ("paper", "parchment", "ink"),
    "text_align": ("left", "center", "right", "justify"),
    "heading_align": ("left", "center", "right"),
    "header_align": ("left", "center", "right"),
    "footer_align": ("left", "center", "right"),
    "cover_position": ("top", "center", "bottom"),
    "cover_align": ("left", "center", "right"),
    "cover_fit": ("cover", "contain"),
    "opening": ("plain", "drop-cap", "small-caps", "both"),
    "scene_break": ("stars", "asterism", "fleuron", "dots", "space"),
    # The language of the words a book adds around its text (book_language.py);
    # "auto" follows the interface language the book is exported from.
    "language": ("auto", "en", "de", "fr", "es", "pt", "pl"),
}
# What a scene break prints as, per `scene_break`; "space" is a blank line.
# web/manuscript-text.js SCENE_BREAK_MARKS is the same table.
SCENE_BREAK_MARKS: dict[str, str] = {
    "stars": "* * *", "asterism": "\u2042", "fleuron": "\u2766", "dots": "\u00b7 \u00b7 \u00b7", "space": "",
}
STYLE_DEFAULTS: dict[str, Any] = {
    "author": "",
    "subtitle": "",
    "font": "georgia",
    "heading_font": "display",
    "font_size": 17,
    "line_height": "1.65",
    "measure": "normal",
    "paragraphs": "spaced",
    "page_margin": "normal",
    "header": "author-title",
    "footer": "page",
    # A4, as the atlas prints; a reader in the US is given Letter when the
    # book is made (books.create_book's page_size).
    "page_size": "a4", "page_gutter": "none", "keep_lines": "2",
    # Print / PDF: a bleed beyond the trim, and crop marks at its corners.
    "print_bleed": "none", "crop_marks": False,
    "page_layout": "prose", "page_theme": "paper",
    "chapter_numbers": True,
    "text_align": "left", "heading_align": "center",
    "header_align": "center", "footer_align": "center",
    "header_text": "", "footer_text": "", "page_start": 1,
    "cover_enabled": True, "cover_title": "", "cover_image": "",
    "cover_position": "center", "cover_align": "center", "cover_fit": "cover",
    "cover_background": "#183544", "cover_color": "#fff7e6", "cover_shade": 40,
    "cover_title_size": 44,
    "opening": "plain", "scene_break": "stars",
    # Front and back matter: pages around the chapters, written in Style.
    "copyright": "", "dedication": "", "acknowledgements": "", "about_author": "", "also_by": "",
    "contents_page": False, "copyright_notice": False,
    # The edition's fixed publication date (YYYY-MM-DD) for the copyright
    # notice; "" prints the day of the export.
    "publication_date": "",
    # A Dramatis personae page after the chapters: the character facts at the end.
    "dramatis_personae": False,
    # A Glossary page after it: the world pages the chapters link (glossary.py).
    "glossary": False,
    "language": "auto",
    # The campaign whose years the scenes' weather follows (scene_context.py
    # ``book_storms``); "" for the Weather Year panel's year.
    "campaign": "",
    # E-book (ebook.py): what a store and a reading app list the book under,
    # and what an EPUB carries. ``ebook_cover`` is "" for the cover design's
    # own picture, else a map, plate or a picture on the research shelf.
    "series": "", "series_number": "", "isbn": "", "description": "", "subjects": "",
    "ebook_cover": "", "ebook_maps": False, "ebook_footnotes": False, "ebook_fonts": True,
}
#: The matter fields, in the order their pages print, with each page's
#: heading ("" for the front pages that carry none) and where it goes.
MATTER_PAGES: tuple[tuple[str, str, str], ...] = (
    ("copyright", "", "front"),
    ("dedication", "", "front"),
    ("acknowledgements", "Acknowledgements", "back"),
    ("about_author", "About the author", "back"),
    # The author's other books, as Vellum's and Atticus's Also By page; its
    # heading names the book's author when it has one (export._matter).
    ("also_by", "Also by the author", "back"),
)
#: The Also by page's heading when the book names its author.
ALSO_BY_HEADING = "Also by {author}"
MAX_MATTER_CHARS = 4_000
MIN_FONT_SIZE, MAX_FONT_SIZE = 13, 26
DOCX_FIGURE_MAX_PX = 2400
PAGE_SIZES_TWIPS = {
    "letter": (12240, 15840), "a4": (11906, 16838), "trade": (8640, 12960),
    "5x8": (7200, 11520), "5.25x8": (7560, 11520), "5.5x8.5": (7920, 12240),
    "6.14x9.21": (8842, 13262), "a5": (8391, 11906), "b-format": (7286, 11246),
}
PAGE_GUTTERS_TWIPS = {"none": 0, "narrow": 180, "normal": 360, "wide": 540}
#: A printer's bleed in Word's twentieths of a point (3 mm is 170).
PRINT_BLEED_TWIPS = {"none": 0, "3mm": 170, "0.125in": 180}
PAGE_MARGINS_TWIPS = {"narrow": 720, "normal": 1080, "wide": 1440}
DOCX_FONTS = {
    "georgia": "Georgia", "palatino": "Palatino Linotype",
    "baskerville": "Baskerville", "times": "Times New Roman",
    "charter": "Charter", "inter": "Archivo", "mono": "Courier Prime",
    "atkinson": "Atkinson Hyperlegible", "opendyslexic": "OpenDyslexic",
}
#: "kindle" is an EPUB held to Amazon KDP's ingestion rules (ebook.py).
EXPORT_FORMATS = ("docx", "docx-insights", "markdown", "scrivener", "html", "epub", "kindle")
EXPORT_DIR = os.path.join("renders", "manuscript")
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
# A realm's arms are a figure as their PNG (world/heraldry_png.py), never their SVG.
# Plates and city plans are kept as WebP; a PNG name an older chapter holds
# still finds the sheet (figures.figure_file).
FIGURE_RE = re.compile(r"^(?:(?:[0-9]{2}_[a-z0-9_]+|renders/manuscript/figures/[A-Za-z0-9_.-]+|arms/[A-Za-z0-9_-]+)\.png|(?:plates|city_plans)/[A-Za-z0-9_.-]+\.(?:png|webp))$")

_WORD_RE = re.compile(r"[^\W_]+(?:['’\-][^\W_]+)*", re.UNICODE)
_UNSAFE_RE = re.compile(r"[\\/:*?\"<>|\x00-\x1f\x7f]+")


class ManuscriptError(ValueError):
    """A request the manuscript cannot honour; the message is for the author."""


class ManuscriptNotFound(KeyError):
    """A book or chapter that does not exist."""

    def __str__(self) -> str:  # KeyError quotes its argument otherwise.
        return str(self.args[0]) if self.args else "Not found"


class ManuscriptConflict(ManuscriptError):
    """The chapter changed since the client loaded it."""

    def __init__(self, message: str, current: dict[str, Any]):
        super().__init__(message)
        self.current = current
