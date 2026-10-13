"""A saved Insights report as a workbook, and as an appendix to the Word export.

Insights measures the prose in the browser and saves its tables under
``renders/manuscript/<book>/insights-<scope>-<stamp>/`` (``save_report``).
This module only reads those saved tables back: it writes them as one
``.xlsx`` sheet per table, and hands the latest one for a book to the Word
export as an appendix. Neither measures anything, so the numbers are always
the ones the author saw on screen.

The workbook is plain SpreadsheetML written with ``zipfile``: text cells are
inline strings, numbers are numbers, and there is no styling beyond a bold
header row. No spreadsheet library is needed.
"""

from __future__ import annotations

import html
import io
import json
import os
import re
import zipfile
from typing import Any, Iterable, Mapping, Sequence

from .base import NOVELS_DIR

REPORT_DIR = os.path.join("renders", "manuscript")
_FOLDER_RE = re.compile(r"^insights-(chapter|book|series)-(\d{8}T\d{6})(?:-(\d+))?$")
_SHEET_BAD = re.compile(r"[\[\]:*?/\\]")
_NUMBER_RE = re.compile(r"^-?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?$")
_ILLEGAL_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def _world_dir_of(book_dir: str) -> str:
    world = os.path.realpath(book_dir)
    for _ in range(len(os.path.normpath(NOVELS_DIR).split(os.sep)) + 1):
        world = os.path.dirname(world)
    return world


def latest_report(book_dir: str) -> dict[str, Any] | None:
    """The newest saved Insights report for a book, preferring book scope.

    A book-scope report describes exactly the book being exported; a
    chapter or series report is used only when there is no book one.
    """
    folder = os.path.join(_world_dir_of(book_dir), REPORT_DIR, os.path.basename(book_dir))
    try:
        names = os.listdir(folder)
    except OSError:
        return None
    found = []
    for name in names:
        match = _FOLDER_RE.match(name)
        if match and os.path.isfile(os.path.join(folder, name, "report.json")):
            found.append((match.group(1) == "book", match.group(2), int(match.group(3) or 1), match.group(1), name))
    if not found:
        return None
    _book, stamp, _sequence, scope, name = max(found)
    return {"path": "/".join([REPORT_DIR.replace(os.sep, "/"), os.path.basename(book_dir), name]),
            "scope": scope, "stamp": stamp, "folder": os.path.join(folder, name)}


def read_report(report: Mapping[str, Any]) -> dict[str, Any]:
    """The saved report.json of ``latest_report``: title, scope and tables."""
    with open(os.path.join(report["folder"], "report.json"), encoding="utf-8") as handle:
        data = json.load(handle)
    tables = data.get("tables") if isinstance(data, Mapping) else None
    if not isinstance(tables, Mapping):
        raise ValueError("The saved Insights report has no tables")
    rows = {str(name): [list(row) for row in table if isinstance(row, (list, tuple))]
            for name, table in tables.items() if isinstance(table, (list, tuple))}
    return {"title": str(data.get("title") or ""), "scope": str(data.get("scope") or report["scope"]),
            "generated_at": data.get("generated_at"), "tables": rows}


def _cell_text(value: Any) -> str:
    return _ILLEGAL_XML.sub("", "" if value is None else str(value))


def _column(index: int) -> str:
    letters = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


def sheet_name(name: str, used: set[str]) -> str:
    """An Excel sheet name: at most 31 characters, none of []:*?/\\, unique."""
    base = _SHEET_BAD.sub(" ", _cell_text(name)).strip().strip("'")[:31].strip("'") or "Sheet"
    candidate, number = base, 2
    while candidate.casefold() in used:
        suffix = f" ({number})"
        candidate = base[:31 - len(suffix)] + suffix
        number += 1
    used.add(candidate.casefold())
    return candidate


def _sheet_xml(rows: Sequence[Sequence[Any]], *, literal_text: bool = False) -> str:
    out = []
    for r, row in enumerate(rows, 1):
        cells = []
        for c, value in enumerate(row):
            ref = f"{_column(c)}{r}"
            style = ' s="1"' if r == 1 else ""
            if isinstance(value, bool) or value is None:
                value = _cell_text(value)
            if isinstance(value, (int, float)) or (not literal_text and isinstance(value, str) and _NUMBER_RE.match(value.strip())):
                number = float(value) if isinstance(value, str) else value
                if number == number and abs(number) != float("inf"):
                    cells.append(f'<c r="{ref}"{style}><v>{repr(number) if isinstance(number, float) else number}</v></c>')
                    continue
            text = html.escape(_cell_text(value), quote=False)
            cells.append(f'<c r="{ref}"{style} t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>')
        out.append(f'<row r="{r}">{"".join(cells)}</row>')
    # Each column as wide as its longest entry, within reason.
    widths: dict[int, int] = {}
    for row in rows:
        for c, value in enumerate(row):
            widths[c] = max(widths.get(c, 0), len(_cell_text(value)))
    cols = "".join(f'<col min="{c + 1}" max="{c + 1}" width="{min(60, max(8, width + 2))}" customWidth="1"/>'
                   for c, width in sorted(widths.items()))
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            + '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
            + (f'<cols>{cols}</cols>' if cols else '')
            + f'<sheetData>{"".join(out)}</sheetData></worksheet>')


def workbook(tables: Iterable[tuple[str, Sequence[Sequence[Any]]]], *, literal_text: bool = False) -> bytes:
    """One sheet per table, header row bold."""
    sheets = []
    used: set[str] = set()
    for name, rows in tables:
        sheets.append((sheet_name(name, used), rows))
    if not sheets:
        sheets.append(("Report", [["No tables"]]))
    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    ctype = "application/vnd.openxmlformats-officedocument.spreadsheetml"
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        f'<Override PartName="/xl/workbook.xml" ContentType="{ctype}.sheet.main+xml"/>'
        f'<Override PartName="/xl/styles.xml" ContentType="{ctype}.styles+xml"/>'
        + "".join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="{ctype}.worksheet+xml"/>'
                  for i in range(1, len(sheets) + 1))
        + '</Types>')
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rId1" Type="{rel}/officeDocument" Target="xl/workbook.xml"/>'
        '</Relationships>')
    book_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<workbook xmlns="{main}" xmlns:r="{rel}"><sheets>'
        + "".join(f'<sheet name="{html.escape(name, quote=True)}" sheetId="{i}" r:id="rId{i}"/>'
                  for i, (name, _rows) in enumerate(sheets, 1))
        + '</sheets></workbook>')
    book_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(f'<Relationship Id="rId{i}" Type="{rel}/worksheet" Target="worksheets/sheet{i}.xml"/>'
                  for i in range(1, len(sheets) + 1))
        + f'<Relationship Id="rId{len(sheets) + 1}" Type="{rel}/styles" Target="styles.xml"/>'
        '</Relationships>')
    styles = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<styleSheet xmlns="{main}">'
        '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
        '<font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
        '<fills count="2"><fill><patternFill patternType="none"/></fill>'
        '<fill><patternFill patternType="gray125"/></fill></fills>'
        '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>'
        '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf></cellXfs>'
        '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
        '</styleSheet>')
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", root_rels)
        archive.writestr("xl/workbook.xml", book_xml)
        archive.writestr("xl/_rels/workbook.xml.rels", book_rels)
        archive.writestr("xl/styles.xml", styles)
        for i, (_name, rows) in enumerate(sheets, 1):
            archive.writestr(f"xl/worksheets/sheet{i}.xml", _sheet_xml(rows, literal_text=literal_text))
    return output.getvalue()


def export_report(world_dir: str, book: Any, report: Any) -> dict[str, str]:
    """Download the explicitly selected saved XLSX snapshot, never a latest report."""
    from .insights_xlsx import export_report as selected_report
    from ..document_lock import document_lock
    with document_lock(world_dir, timeout=None):
        return selected_report(world_dir, book, report)


def docx_appendix(report: Mapping[str, Any], heading, para) -> str:
    """The report's tables as the last pages of a Word document.

    ``heading(text, level)`` and ``para(text)`` are the export's own
    paragraph writers, so the appendix is set in the book's typography.
    """
    import time
    stamp = report.get("generated_at")
    when = (time.strftime("%d %B %Y", time.localtime(int(stamp))).lstrip("0")
            if isinstance(stamp, (int, float)) and stamp > 0 else "")
    parts = ['<w:p><w:r><w:br w:type="page"/></w:r></w:p>', heading("Appendix: prose insights", 1),
             para(f"Measured by CartoVox Insights for the {report.get('scope') or 'book'}"
                  + (f" on {when}" if when else "") + ". Counts follow the rules in the Insights guide.")]
    for name, rows in report.get("tables", {}).items():
        title = re.sub(r"^\d+\s+", "", str(name)).strip() or str(name)
        parts.append(heading(title[:1].upper() + title[1:], 2))
        parts.append(docx_table(rows))
        parts.append(para(""))
    return "".join(parts)


def docx_table(rows: Sequence[Sequence[Any]]) -> str:
    """A bordered Word table with a bold, repeating header row."""
    if not rows:
        return ""
    border = ''.join(f'<w:{side} w:val="single" w:sz="4" w:space="0" w:color="999999"/>'
                     for side in ("top", "left", "bottom", "right", "insideH", "insideV"))
    out = [f'<w:tbl><w:tblPr><w:tblW w:w="0" w:type="auto"/><w:tblBorders>{border}</w:tblBorders></w:tblPr>']
    for index, row in enumerate(rows):
        header = index == 0
        cells = []
        for value in row:
            text = html.escape(_cell_text(value), quote=False)
            props = "<w:rPr><w:b/></w:rPr>" if header else ""
            cells.append(f'<w:tc><w:p><w:pPr><w:spacing w:before="0" w:after="0" w:line="240" w:lineRule="auto"/></w:pPr>'
                         f'<w:r>{props}<w:t xml:space="preserve">{text}</w:t></w:r></w:p></w:tc>')
        out.append("<w:tr>" + ("<w:trPr><w:tblHeader/></w:trPr>" if header else "") + "".join(cells) + "</w:tr>")
    out.append("</w:tbl>")
    return "".join(out)
