"""Spreadsheets for the lore import's column mapper: each sheet read as CSV rows.

An author's lore often lives in a spreadsheet rather than a CSV. A tab-separated
file, an Excel workbook (``.xlsx``) and an OpenDocument spreadsheet (``.ods``,
LibreOffice and Numbers' export) are read here into the same rows a CSV gives,
so the review's column mapper, custom fields and coordinates work on them
unchanged; the original file is kept as it came. Every sheet of a workbook is
read, and the review chooses which of them become pages.

Workbooks are read with the standard library (both are zips of XML): cell
values as the sheet stores them -- text, numbers, true/false -- with no
formulas evaluated. The one number format applied is the date: Excel keeps a
date as a count of days since 1900 and says so only in the cell's format, so a
cell formatted as a date, a time or both arrives as ``2024-03-01``, ``13:30``
or ``2024-03-01 13:30`` rather than as ``45352``.
"""
from __future__ import annotations

import csv
import datetime
import io
import re
import zipfile
from typing import List, Optional, Tuple
from xml.etree import ElementTree

MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
RELS = "{http://schemas.openxmlformats.org/package/2006/relationships}"
DOC_RELS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
OFFICE = "{urn:oasis:names:tc:opendocument:xmlns:office:1.0}"
TABLE = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}"
TEXT = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
#: A workbook part larger than this is not a lore list; refusing it keeps a
#: small zip from unpacking into something huge.
MAX_PART_BYTES = 16 * 1024 * 1024
MAX_ROWS = 2000
MAX_COLUMNS = 200
MAX_SHEETS = 20

#: Excel's built-in number formats that show a date, a time, or both.
DATE_FORMATS = {14, 15, 16, 17, 27, 28, 29, 30, 31, 34, 35, 36, 50, 51, 52, 53, 54, 57, 58}
TIME_FORMATS = {18, 19, 20, 21, 32, 33, 45, 46, 47, 55, 56}
DATETIME_FORMATS = {22}

Sheet = Tuple[str, List[List[str]]]


def _part(bundle: zipfile.ZipFile, name: str) -> Optional[bytes]:
    try:
        info = bundle.getinfo(name)
    except KeyError:
        return None
    if info.file_size > MAX_PART_BYTES:
        raise ValueError("the workbook is too large to read")
    return bundle.read(info)


def _column(reference: str) -> int:
    letters = re.match(r"[A-Z]+", reference or "")
    index = 0
    for letter in letters.group(0) if letters else "":
        index = index * 26 + ord(letter) - 64
    return index - 1


def _text(node) -> str:
    return "".join(part.text or "" for part in node.iter(f"{MAIN}t"))


def _trimmed(rows: List[List[str]]) -> List[List[str]]:
    while rows and not any(rows[-1]):
        rows.pop()
    return rows


# ---------------------------------------------------------------------------
# Excel's dates
# ---------------------------------------------------------------------------

def format_kind(code: str) -> Optional[str]:
    """``date``, ``time`` or ``datetime`` for a custom number format, or None.

    Quoted text, escaped characters and colour or locale brackets are not
    format letters; ``[h]`` (elapsed hours) is.
    """
    code = re.sub(r'"[^"]*"|\\.|_.|\*.', "", str(code or ""))
    code = re.sub(r"\[(?![hms]+\])[^\]]*\]", "", code, flags=re.I).lower()
    code = code.split(";", 1)[0]
    if not code or code == "general":
        return None
    # "m" alone is minutes beside an hour and a month beside a day or year;
    # only a day, a year or a month's name makes it a date.
    has_date = bool(re.search(r"[yd]", code)) or "mmm" in code
    has_time = bool(re.search(r"[hs]", code))
    if has_date and has_time:
        return "datetime"
    return "date" if has_date else "time" if has_time else None


def serial_text(value: str, kind: str, date1904: bool = False) -> str:
    """An Excel serial day number as the date, time or both it stands for."""
    try:
        serial = float(value)
    except ValueError:
        return value
    if serial < 0 or serial > 2958465:          # 9999-12-31
        return value
    days = int(serial)
    seconds = int(round((serial - days) * 86400))
    if seconds >= 86400:
        days, seconds = days + 1, seconds - 86400
    if date1904:
        day = datetime.date(1904, 1, 1) + datetime.timedelta(days=days)
    elif days == 60:
        day_text = "1900-02-29"                 # the leap day Lotus invented, kept as written
        day = None
    else:
        # Serial 1 is 1 January 1900; after the invented 29 February every
        # day is one later than a true count.
        day = datetime.date(1899, 12, 31 if days < 60 else 30) + datetime.timedelta(days=days)
    if day is not None:
        day_text = day.isoformat()
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    clock = f"{hours:02d}:{minutes:02d}" + (f":{secs:02d}" if secs else "")
    if kind == "time":
        return clock
    if kind == "datetime" or seconds:
        return f"{day_text} {clock}"
    return day_text


def _styles(bundle: zipfile.ZipFile) -> List[Optional[str]]:
    """The date kind of each cell style (``s="n"``), by its index."""
    part = _part(bundle, "xl/styles.xml")
    if part is None:
        return []
    root = ElementTree.fromstring(part)
    custom = {}
    formats = root.find(f"{MAIN}numFmts")
    for node in formats if formats is not None else ():
        try:
            custom[int(node.get("numFmtId") or -1)] = format_kind(node.get("formatCode") or "")
        except ValueError:
            continue
    kinds = []
    xfs = root.find(f"{MAIN}cellXfs")
    for xf in xfs if xfs is not None else ():
        try:
            number = int(xf.get("numFmtId") or 0)
        except ValueError:
            number = 0
        kinds.append(custom.get(number) if number in custom else
                     "date" if number in DATE_FORMATS else "time" if number in TIME_FORMATS
                     else "datetime" if number in DATETIME_FORMATS else None)
    return kinds


# ---------------------------------------------------------------------------
# Excel workbooks
# ---------------------------------------------------------------------------

def xlsx_sheets(raw: bytes) -> List[Sheet]:
    """Every sheet's name and rows, as text, blank cells kept in their columns."""
    try:
        bundle = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile as error:
        raise ValueError("not an Excel workbook") from error
    with bundle:
        workbook = _part(bundle, "xl/workbook.xml")
        if workbook is None:
            raise ValueError("not an Excel workbook")
        book = ElementTree.fromstring(workbook)
        properties = book.find(f"{MAIN}workbookPr")
        date1904 = properties is not None and str(properties.get("date1904") or "").lower() in ("1", "true")
        sheets = book.find(f"{MAIN}sheets")
        listed = list(sheets) if sheets is not None else []
        if not listed:
            raise ValueError("the workbook has no sheets")
        if len(listed) > MAX_SHEETS:
            raise ValueError(f"the workbook has more than {MAX_SHEETS} sheets")
        targets = {}
        relations = _part(bundle, "xl/_rels/workbook.xml.rels")
        if relations is not None:
            for relation in ElementTree.fromstring(relations).iter(f"{RELS}Relationship"):
                targets[relation.get("Id")] = relation.get("Target")
        shared_part = _part(bundle, "xl/sharedStrings.xml")
        shared = ([_text(item) for item in ElementTree.fromstring(shared_part).iter(f"{MAIN}si")]
                  if shared_part is not None else [])
        styles = _styles(bundle)
        out = []
        for position, entry in enumerate(listed, 1):
            target = targets.get(entry.get(f"{DOC_RELS}id")) or f"worksheets/sheet{position}.xml"
            target = target.lstrip("/")
            path = target if target.startswith("xl/") else "xl/" + target
            sheet = _part(bundle, path)
            if sheet is None:
                raise ValueError(f"the workbook's sheet {entry.get('name') or position} is missing")
            out.append((str(entry.get("name") or f"Sheet{position}"),
                        _xlsx_rows(sheet, shared, styles, date1904)))
    return out


def _xlsx_rows(sheet: bytes, shared: List[str], styles: List[Optional[str]], date1904: bool) -> List[List[str]]:
    rows = []
    for row in ElementTree.fromstring(sheet).iter(f"{MAIN}row"):
        if len(rows) >= MAX_ROWS:
            raise ValueError(f"the sheet has more than {MAX_ROWS:,} rows")
        cells: dict[int, str] = {}
        for position, cell in enumerate(row.iter(f"{MAIN}c")):
            index = _column(cell.get("r")) if cell.get("r") else position
            if index >= MAX_COLUMNS:
                raise ValueError(f"the sheet has more than {MAX_COLUMNS} columns")
            kind = cell.get("t")
            value = cell.find(f"{MAIN}v")
            if kind == "inlineStr":
                text = _text(cell.find(f"{MAIN}is") if cell.find(f"{MAIN}is") is not None else cell)
            elif value is None:
                text = ""
            elif kind == "s":
                try:
                    text = shared[int(value.text or "")]
                except (ValueError, IndexError) as error:
                    raise ValueError("a cell names a missing shared string") from error
            elif kind == "b":
                text = "true" if (value.text or "").strip() == "1" else "false"
            elif kind == "d":
                # An ISO date written as such; midnight is no part of a date.
                text = re.sub(r"T00:00(:00(\.0+)?)?Z?$", "", value.text or "").replace("T", " ")
            else:
                text = value.text or ""
                style = cell.get("s")
                shown = styles[int(style)] if style and style.isdigit() and int(style) < len(styles) else None
                if kind in (None, "n") and shown:
                    text = serial_text(text, shown, date1904)
                # Whole numbers are stored as floats by some writers.
                elif kind in (None, "n") and re.fullmatch(r"-?\d+\.0+", text):
                    text = text.split(".", 1)[0]
            cells[index] = text
        rows.append([cells.get(index, "") for index in range(max(cells) + 1)] if cells else [])
    return _trimmed(rows)


def xlsx_rows(raw: bytes) -> List[List[str]]:
    """The first sheet's rows, as text, blank cells kept in their columns."""
    return xlsx_sheets(raw)[0][1]


# ---------------------------------------------------------------------------
# OpenDocument spreadsheets
# ---------------------------------------------------------------------------

def _ods_text(node) -> str:
    """A cell's text: its paragraphs one to a line, spaces and tabs as written."""
    lines = []
    for paragraph in node:
        if paragraph.tag not in (f"{TEXT}p", f"{TEXT}h"):
            continue
        parts = []

        def walk(element):
            if element.text:
                parts.append(element.text)
            for child in element:
                if child.tag == f"{TEXT}s":
                    parts.append(" " * max(1, min(int(child.get(f"{TEXT}c") or 1), 200)))
                elif child.tag == f"{TEXT}tab":
                    parts.append("\t")
                elif child.tag == f"{TEXT}line-break":
                    parts.append("\n")
                else:
                    walk(child)
                if child.tail:
                    parts.append(child.tail)
        walk(paragraph)
        lines.append("".join(parts))
    return "\n".join(lines)


def _ods_value(cell) -> str:
    kind = cell.get(f"{OFFICE}value-type")
    if kind in ("float", "percentage", "currency"):
        value = cell.get(f"{OFFICE}value") or ""
        return value[:-2] if re.fullmatch(r"-?\d+\.0", value) else value
    if kind == "date":
        value = cell.get(f"{OFFICE}date-value") or ""
        value = re.sub(r"T00:00(:00(\.0+)?)?$", "", value)
        return re.sub(r"T(\d\d:\d\d)(:00(\.0+)?)?$", r" \1", value).replace("T", " ")
    if kind == "time":
        match = re.fullmatch(r"-?PT(\d+)H(\d+)M(\d+)(?:\.\d+)?S", cell.get(f"{OFFICE}time-value") or "")
        if match:
            hours, minutes, seconds = (int(part) for part in match.groups())
            return f"{hours:02d}:{minutes:02d}" + (f":{seconds:02d}" if seconds else "")
    if kind == "boolean":
        return "true" if (cell.get(f"{OFFICE}boolean-value") or "").lower() == "true" else "false"
    return _ods_text(cell)


def _repeat(node, name: str) -> int:
    try:
        return max(1, int(node.get(f"{TABLE}{name}") or 1))
    except ValueError:
        return 1


def ods_sheets(raw: bytes) -> List[Sheet]:
    """Every table's name and rows, as text, blank cells kept in their columns.

    A spreadsheet program pads a sheet with a single row repeated a million
    times; blank rows and cells are only written out when something follows.
    """
    try:
        bundle = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile as error:
        raise ValueError("not an OpenDocument spreadsheet") from error
    with bundle:
        kind = _part(bundle, "mimetype")
        if kind is not None and kind.strip() != b"application/vnd.oasis.opendocument.spreadsheet":
            raise ValueError("not an OpenDocument spreadsheet")
        content = _part(bundle, "content.xml")
        if content is None:
            raise ValueError("not an OpenDocument spreadsheet")
    tables = list(ElementTree.fromstring(content).iter(f"{TABLE}table"))
    if not tables:
        raise ValueError("the spreadsheet has no sheets")
    if len(tables) > MAX_SHEETS:
        raise ValueError(f"the spreadsheet has more than {MAX_SHEETS} sheets")
    out = []
    for position, table in enumerate(tables, 1):
        rows: List[List[str]] = []
        blank_rows = 0
        for row in table.iter(f"{TABLE}table-row"):
            cells: List[str] = []
            blank_cells = 0
            for cell in row:
                if cell.tag not in (f"{TABLE}table-cell", f"{TABLE}covered-table-cell"):
                    continue
                value = _ods_value(cell)
                count = _repeat(cell, "number-columns-repeated")
                if not value:
                    blank_cells += count
                    continue
                if len(cells) + blank_cells + count > MAX_COLUMNS:
                    raise ValueError(f"the sheet has more than {MAX_COLUMNS} columns")
                cells.extend([""] * blank_cells + [value] * count)
                blank_cells = 0
            count = _repeat(row, "number-rows-repeated")
            if not cells:
                blank_rows += count
                continue
            if len(rows) + blank_rows + count > MAX_ROWS:
                raise ValueError(f"the sheet has more than {MAX_ROWS:,} rows")
            rows.extend([[] for _ in range(blank_rows)] + [list(cells) for _ in range(count)])
            blank_rows = 0
        out.append((str(table.get(f"{TABLE}name") or f"Sheet{position}"), rows))
    return out


def workbook_sheets(raw: bytes, extension: str) -> List[Sheet]:
    return ods_sheets(raw) if extension == ".ods" else xlsx_sheets(raw)


def tsv_rows(text: str) -> List[List[str]]:
    return list(csv.reader(io.StringIO(text, newline=""), delimiter="\t", strict=True))


def csv_text(rows: List[List[str]]) -> str:
    """Rows as the CSV the column mapper reads: every row as wide as the header."""
    rows = [row for row in rows]
    while rows and not any(cell.strip() for cell in rows[0]):
        rows.pop(0)
    if not rows:
        raise ValueError("the sheet is empty")
    width = len(rows[0])
    while width and not rows[0][width - 1].strip():
        width -= 1
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    for row in rows:
        if not any(cell.strip() for cell in row):
            continue
        writer.writerow((row + [""] * width)[:width] if len(row) <= width
                        or not any(cell.strip() for cell in row[width:]) else row)
    return out.getvalue()
