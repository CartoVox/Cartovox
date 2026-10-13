"""Validated Insights snapshots, using the existing dependency-free OOXML writer.

The browser owns prose analysis. These checks verify its source versions and
table bounds; they never measure prose or change the manuscript.
"""
from __future__ import annotations

import json
import math
import os
import re
from collections.abc import Mapping
from typing import Any

from .base import ManuscriptError
from .report_files import REPORT_DIR, workbook
from .storage import _book_dir, _inside

MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_REPORT = re.compile(r"insights-(chapter|book|series)-\d{8}T\d{6}(?:-\d+)?$")


def validate_sources(world_dir: str, book: Any, data: Mapping[str, Any]) -> None:
    """Refuse a stale or incomplete source list before writing/downloading."""
    from .books import list_book_text, list_manuscript
    context = data.get("context")
    if (not isinstance(context, Mapping) or type(context.get("schema_version")) is not int
            or context["schema_version"] != 1):
        raise ManuscriptError("Measure a new Insights report before exporting a spreadsheet")
    owner = os.path.basename(_book_dir(world_dir, book))
    if context.get("book") != owner or context.get("scope") != data.get("scope"):
        raise ManuscriptError("The Insights report does not match this book or scope")
    scope = context.get("scope")
    if scope not in ("chapter", "book", "series"):
        raise ManuscriptError("Report scope must be chapter, book or series")
    sources = context.get("sources")
    if not isinstance(sources, list):
        raise ManuscriptError("The Insights report has no source versions")
    listing = list_manuscript(world_dir) if scope == "series" else None
    if listing and listing.get("unavailable_books"):
        raise ManuscriptError("Some books in this series cannot be read. Resolve them before exporting a series report.")
    books = [owner] if listing is None else [row["id"] for row in listing["books"]]
    current = {}
    metadata_versions = {}
    for identifier in books:
        contents = list_book_text(world_dir, identifier)
        metadata_versions[identifier] = contents["metadata_version"]
        for chapter in contents["chapters"]:
            if scope != "chapter" or chapter["file"] == context.get("chapter"):
                current[(identifier, chapter["file"])] = chapter["version"]
    supplied = {}
    for source in sources:
        if not isinstance(source, Mapping):
            raise ManuscriptError("Invalid Insights source version")
        key = (source.get("book"), source.get("chapter"))
        if not all(isinstance(item, str) for item in key) or key in supplied:
            raise ManuscriptError("Invalid or duplicate Insights source version")
        supplied[key] = source.get("version")
    if supplied != current or (scope == "chapter" and not current):
        raise ManuscriptError("The prose changed since these Insights were measured. Measure and export again.")
    if scope == "series" and context.get("books") != sorted(books):
        raise ManuscriptError("The series changed since these Insights were measured. Measure and export again.")
    if scope != "chapter":
        supplied_metadata = context.get("book_versions")
        if not isinstance(supplied_metadata, list) or len(supplied_metadata) != len(metadata_versions):
            raise ManuscriptError("The Insights report has no book metadata versions")
        versions = {row.get("book"): row.get("version") for row in supplied_metadata if isinstance(row, Mapping)}
        if versions != metadata_versions:
            raise ManuscriptError("Book metadata changed since these Insights were measured. Measure and export again.")


def report_workbook(data: Mapping[str, Any]) -> bytes:
    tables = data.get("tables")
    if not isinstance(tables, Mapping) or not tables or len(tables) > 64:
        raise ManuscriptError("The Insights report has no valid tables")
    for name, rows in tables.items():
        if not isinstance(name, str) or not isinstance(rows, list) or len(rows) > 1_048_576:
            raise ManuscriptError("Invalid Insights table")
        for row in rows:
            if not isinstance(row, list) or len(row) > 16_384:
                raise ManuscriptError("Invalid Insights table row")
            for value in row:
                if not isinstance(value, (str, int, float, bool, type(None))):
                    raise ManuscriptError("Insights cells must contain text or numbers")
                if isinstance(value, str) and len(value) > 32_767:
                    raise ManuscriptError("An Insights cell exceeds the spreadsheet text limit")
                if isinstance(value, float) and not math.isfinite(value):
                    raise ManuscriptError("Insights numbers must be finite")
    # Authored numeric-looking words/names remain literal strings. No formula
    # element, hyperlink or external relationship is ever emitted.
    return workbook(((name, [["Unavailable" if value is None else value for value in row] for row in rows])
                     for name, rows in sorted(tables.items())), literal_text=True)


def export_report(world_dir: str, book: Any, report: Any) -> dict[str, str]:
    owner = os.path.basename(_book_dir(world_dir, book))
    root = os.path.realpath(os.path.join(world_dir, REPORT_DIR, owner))
    relative = str(report or "")
    folder = os.path.realpath(os.path.join(world_dir, relative))
    if not _inside(root, folder) or os.path.dirname(folder) != root or not _REPORT.fullmatch(os.path.basename(folder)):
        raise ManuscriptError("Choose a saved Insights report for this book")
    metadata = os.path.realpath(os.path.join(folder, "report.json"))
    if not _inside(folder, metadata):
        raise ManuscriptError("The saved Insights metadata is outside its report folder")
    with open(metadata, encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, Mapping):
        raise ManuscriptError("Invalid saved Insights report")
    validate_sources(world_dir, book, data)
    target = os.path.realpath(os.path.join(folder, "report.xlsx"))
    if not _inside(folder, target) or not os.path.isfile(target):
        raise ManuscriptError("The saved Insights workbook is unavailable")
    return {"path": target, "download_name": f"{owner}-insights-{data['scope']}.xlsx", "content_type": MIME}
