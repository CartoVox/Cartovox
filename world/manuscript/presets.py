"""Named export presets: one choice that sets the book for a purpose.

A preset is a format and the typesetting it is exported with, the way
Vellum's and Atticus's themes or Scrivener's compile formats are: a
submission manuscript in Word, a paperback PDF, an EPUB, a Kindle e-book.
The book's own style is never changed by one; the export reads the book's
style with the preset laid over it. Four come built in, and an author can keep the book's
current setting as a preset of their own (``export_presets`` in the
manifest, ids ``p1``, ``p2``...).
"""

from __future__ import annotations

import re
from typing import Any, Mapping

from .base import ManuscriptError

#: What a preset may export to; "pdf" is the Read view's Print / PDF and
#: "kindle" the EPUB held to Amazon KDP's rules (ebook.py).
PRESET_FORMATS = ("docx", "pdf", "epub", "kindle", "html", "markdown")
#: The style fields a saved preset keeps: how the book is set, never its
#: words (author, matter pages, cover text and picture stay the book's).
PRESET_STYLE_KEYS = (
    "font", "heading_font", "font_size", "line_height", "paragraphs", "page_margin", "page_size",
    "page_gutter", "print_bleed", "crop_marks", "keep_lines", "header", "footer", "header_text", "footer_text", "header_align",
    "footer_align", "text_align", "heading_align", "page_layout", "page_theme", "chapter_numbers",
    "opening", "scene_break", "cover_enabled", "contents_page", "page_start",
)
MAX_PRESETS = 12
MAX_PRESET_NAME = 60
_PRESET_ID_RE = re.compile(r"^p[0-9]{1,4}$")

#: The built-in presets. A submission follows the standard manuscript
#: format agents and editors ask for: Times 12 pt, double spaced, indented
#: paragraphs, one-inch margins, "Author / Title / page" at the top right,
#: a plain title page and no front matter, drop cap or cover picture.
BUILT_IN_PRESETS: dict[str, dict[str, Any]] = {
    "submission": {
        "name": "Submission manuscript", "format": "docx",
        "style": {
            "font": "times", "heading_font": "serif", "font_size": 16, "line_height": "2",
            "paragraphs": "indent", "page_size": "letter", "page_margin": "wide", "page_gutter": "none",
            "text_align": "left", "heading_align": "center", "header": "custom",
            "header_text": "{author} / {title} / {page}", "header_align": "right", "footer": "none",
            "opening": "plain", "scene_break": "stars", "chapter_numbers": True, "page_layout": "prose",
            "cover_enabled": True, "cover_image": "", "contents_page": False, "page_start": 1,
            "copyright": "", "dedication": "", "acknowledgements": "", "about_author": "", "also_by": "",
        },
    },
    "paperback": {
        "name": "Paperback", "format": "pdf",
        "style": {
            "page_size": "5.5x8.5", "page_margin": "normal", "page_gutter": "normal", "keep_lines": "2",
            "paragraphs": "indent", "text_align": "justify", "line_height": "1.5", "font_size": 15,
            "opening": "both", "header": "paperback-chapter", "header_align": "center", "footer": "page",
            "footer_align": "center", "page_layout": "prose",
        },
    },
    "ebook": {
        "name": "Ebook (EPUB)", "format": "epub",
        "style": {"opening": "drop-cap", "contents_page": True, "paragraphs": "indent", "page_layout": "prose"},
    },
    # Kindle sets its own type, so the preset asks only for what survives it:
    # indented paragraphs, a contents page (KDP wants one in the book) and a
    # drop cap, which Kindle draws from a floated letter.
    "kindle": {
        "name": "Kindle", "format": "kindle",
        "style": {"opening": "drop-cap", "contents_page": True, "paragraphs": "indent", "page_layout": "prose",
                  "text_align": "justify"},
    },
}


def _name(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:MAX_PRESET_NAME]


def normalise_presets(value: Any) -> list[dict[str, Any]]:
    """The author's saved presets, bounded; unusable rows are dropped."""
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in value if isinstance(value, list) else []:
        if not isinstance(row, Mapping):
            continue
        ident, name, form = str(row.get("id") or ""), _name(row.get("name")), str(row.get("format") or "")
        if not _PRESET_ID_RE.match(ident) or ident in seen or not name or form not in PRESET_FORMATS:
            continue
        style = row.get("style") if isinstance(row.get("style"), Mapping) else {}
        seen.add(ident)
        rows.append({"id": ident, "name": name, "format": form,
                     "style": {key: style[key] for key in PRESET_STYLE_KEYS if key in style}})
    return rows[:MAX_PRESETS]


def preset_rows(manifest: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Every preset the book offers, built-in first, as the client lists them."""
    built = [{"id": ident, "name": row["name"], "format": row["format"], "style": dict(row["style"]),
              "built_in": True} for ident, row in BUILT_IN_PRESETS.items()]
    return built + [{**row, "built_in": False} for row in manifest.get("export_presets") or []]


def find_preset(manifest: Mapping[str, Any], preset: Any) -> dict[str, Any]:
    ident = str(preset or "").strip()
    row = next((row for row in preset_rows(manifest) if row["id"] == ident), None)
    if row is None:
        raise ManuscriptError("That export preset does not exist")
    return row


def save_preset(manifest: dict[str, Any], name: Any, form: Any) -> dict[str, Any]:
    """Keep the book's current setting as a preset for `form`; a preset of
    the same name is replaced."""
    name = _name(name)
    form = str(form or "").strip().lower()
    if not name:
        raise ManuscriptError("Name the preset")
    if form not in PRESET_FORMATS:
        raise ManuscriptError("A preset exports to one of " + ", ".join(PRESET_FORMATS))
    rows = [row for row in manifest.get("export_presets") or [] if row["name"].casefold() != name.casefold()]
    if len(rows) >= MAX_PRESETS:
        raise ManuscriptError(f"A book keeps at most {MAX_PRESETS} presets; delete one first")
    taken = [int(row["id"][1:]) for row in manifest.get("export_presets") or []]
    style = manifest["style"]
    row = {"id": f"p{max(taken + [0]) + 1}", "name": name, "format": form,
           "style": {key: style[key] for key in PRESET_STYLE_KEYS if key in style}}
    manifest["export_presets"] = rows + [row]
    return row


def delete_preset(manifest: dict[str, Any], preset: Any) -> None:
    ident = str(preset or "")
    rows = manifest.get("export_presets") or []
    if not any(row["id"] == ident for row in rows):
        raise ManuscriptError("Only a saved preset can be deleted")
    manifest["export_presets"] = [row for row in rows if row["id"] != ident]


def slug(name: str) -> str:
    """A preset's name as part of a file name."""
    return re.sub(r"[^a-z0-9]+", "-", name.casefold()).strip("-") or "preset"
