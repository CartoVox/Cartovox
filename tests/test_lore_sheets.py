"""Spreadsheets through the lore import's column mapper: a workbook's first sheet and a TSV."""
import base64
import io
import zipfile

import pytest

from world import lore_import as li
from world.lore_sheets import csv_text, xlsx_rows


def source(name, data):
    return dict(name=name, data=base64.b64encode(data if isinstance(data, bytes) else data.encode()).decode())


def workbook(rows, *, sheet_path="worksheets/data.xml", inline=False):
    """A minimal .xlsx as spreadsheet programs write one: shared strings, numbers, a gap."""
    shared, index = [], {}

    def ref(col, row):
        letters = ""
        col += 1
        while col:
            col, rest = divmod(col - 1, 26)
            letters = chr(65 + rest) + letters
        return f"{letters}{row}"

    xml_rows = []
    for r, row in enumerate(rows, 1):
        cells = []
        for c, value in enumerate(row):
            if value is None:
                continue
            if isinstance(value, bool):
                cells.append(f'<c r="{ref(c, r)}" t="b"><v>{int(value)}</v></c>')
            elif isinstance(value, (int, float)):
                cells.append(f'<c r="{ref(c, r)}"><v>{float(value) if isinstance(value, int) else value}</v></c>')
            elif inline:
                cells.append(f'<c r="{ref(c, r)}" t="inlineStr"><is><t>{value}</t></is></c>')
            else:
                if value not in index:
                    index[value] = len(shared)
                    shared.append(value)
                cells.append(f'<c r="{ref(c, r)}" t="s"><v>{index[value]}</v></c>')
        xml_rows.append(f'<row r="{r}">{"".join(cells)}</row>')
    main = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    rels = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        bundle.writestr("xl/workbook.xml", f'<workbook {main} {rels}><sheets>'
                        f'<sheet name="Lore" sheetId="1" r:id="rId7"/></sheets></workbook>')
        bundle.writestr("xl/_rels/workbook.xml.rels",
                        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                        f'<Relationship Id="rId7" Target="{sheet_path}"/></Relationships>')
        bundle.writestr("xl/sharedStrings.xml", f'<sst {main}>' + "".join(
            f"<si><r><t>{text[:2]}</t></r><r><t>{text[2:]}</t></r></si>" for text in shared) + "</sst>")
        part = sheet_path.lstrip("/") if sheet_path.startswith("/") else f"xl/{sheet_path}"
        bundle.writestr(part, f'<worksheet {main}><sheetData>{"".join(xml_rows)}</sheetData></worksheet>')
    return buffer.getvalue()


ROWS = [["Who", "Group", "Story", "Lat", "Lng", "Sworn"],
        ["Mara", "faction", "Keeps the ford.", 10.5, -20, True],
        ["Teo", "character", None, 3, 4, False]]


def test_the_first_sheet_is_read_as_the_csv_it_holds():
    rows = xlsx_rows(workbook(ROWS))
    assert rows == [["Who", "Group", "Story", "Lat", "Lng", "Sworn"],
                    ["Mara", "faction", "Keeps the ford.", "10.5", "-20", "true"],
                    ["Teo", "character", "", "3", "4", "false"]]
    assert csv_text(rows).splitlines()[2] == "Teo,character,,3,4,false"
    assert xlsx_rows(workbook(ROWS, inline=True, sheet_path="/xl/worksheets/sheet9.xml"))[1][0] == "Mara"


def test_a_workbook_goes_through_the_column_mapper_and_is_kept_as_it_came(tmp_path):
    raw = workbook(ROWS)
    files = [source("people.xlsx", raw)]
    report, _ = li.prepare(tmp_path, files)
    columns = report["columns"][0]
    assert columns["name"] == "people.xlsx" and columns["error"] == "Choose the column that holds each page’s title."
    assert columns["roles"] == {"Who": "field", "Group": "field", "Story": "field", "Lat": "latitude",
                                "Lng": "longitude", "Sworn": "field"}
    roles = {"0": {"Who": "title", "Group": "kind", "Story": "body", "Lat": "latitude", "Lng": "longitude",
                   "Sworn": "field"}}
    report, _ = li.prepare(tmp_path, files, columns=roles)
    mara = report["pages"][0]
    assert (mara["title"], mara["kind"], mara["fields"]) == ("Mara", "faction", {"Sworn": "true"})
    assert mara["source_coordinates"] == {"latitude": "10.5", "longitude": "-20"}
    conversion = {"1": {"type": "place", "coordinates": True}}
    report, _ = li.prepare(tmp_path, files, conversion, roles)
    result = li.commit(tmp_path, files, report["token"], ["1", "2"], conversion, roles)
    read = li.read(tmp_path, result["id"])
    assert read["entities"][0]["location"] == {"lat": 10.5, "lon": -20.0}
    assert "Keeps the ford." in read["report"]["pages"][0]["markdown"]
    assert li.originals(tmp_path, result["id"])["files"] == files
    assert read["report"]["files"][0]["sha256"] == li.digest(raw)


def test_a_tab_separated_file_is_a_spreadsheet_too(tmp_path):
    files = [source("places.tsv", "name\tcategory\tnotes, with a comma\nAshford\tplace\tA ford, old.\n")]
    report, _ = li.prepare(tmp_path, files)
    page = report["pages"][0]
    assert (page["title"], page["kind"], page["fields"]) == ("Ashford", "place", {"notes, with a comma": "A ford, old."})


# The workbooks carry the moment they were zipped, so their bytes are no
# stable test id: parallel workers collecting a second apart would disagree.
@pytest.mark.parametrize("data", [b"not a zip", workbook([]), workbook([["", ""]])],
                         ids=["not-a-zip", "no-rows", "blank-row"])
def test_unreadable_or_empty_sheets_are_refused_by_name(tmp_path, data):
    with pytest.raises(ValueError, match="people.xlsx"):
        li.prepare(tmp_path, [source("people.xlsx", data)])


MAIN_NS = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
REL_NS = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'


def book(sheets, *, date1904=False):
    """A workbook of several sheets whose cells may carry a style: ``(value, style)``.

    Style 1 is Excel's built-in date (14), 2 a custom ``d mmm yyyy h:mm``,
    3 the built-in time (20), 4 a number format with quoted words in it.
    """
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        names = "".join(f'<sheet name="{name}" sheetId="{i}" r:id="rId{i}"/>' for i, name in enumerate(sheets, 1))
        bundle.writestr("xl/workbook.xml", f'<workbook {MAIN_NS} {REL_NS}>'
                        f'<workbookPr date1904="{int(date1904)}"/><sheets>{names}</sheets></workbook>')
        bundle.writestr("xl/_rels/workbook.xml.rels",
                        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                        + "".join(f'<Relationship Id="rId{i}" Target="worksheets/s{i}.xml"/>'
                                  for i in range(1, len(sheets) + 1)) + "</Relationships>")
        bundle.writestr("xl/styles.xml", f'<styleSheet {MAIN_NS}><numFmts count="2">'
                        '<numFmt numFmtId="164" formatCode="d mmm yyyy h:mm"/>'
                        '<numFmt numFmtId="165" formatCode="0 &quot;days&quot;"/></numFmts>'
                        '<cellXfs count="5"><xf numFmtId="0"/><xf numFmtId="14"/><xf numFmtId="164"/>'
                        '<xf numFmtId="20"/><xf numFmtId="165"/></cellXfs></styleSheet>')
        for i, rows in enumerate(sheets.values(), 1):
            xml = []
            for r, row in enumerate(rows, 1):
                cells = []
                for c, value in enumerate(row):
                    style = ""
                    if isinstance(value, tuple):
                        value, style = value[0], f' s="{value[1]}"'
                    ref = f"{chr(65 + c)}{r}"
                    if isinstance(value, (int, float)):
                        cells.append(f'<c r="{ref}"{style}><v>{value}</v></c>')
                    elif value is not None:
                        cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{value}</t></is></c>')
                xml.append(f'<row r="{r}">{"".join(cells)}</row>')
            bundle.writestr(f"xl/worksheets/s{i}.xml",
                            f'<worksheet {MAIN_NS}><sheetData>{"".join(xml)}</sheetData></worksheet>')
    return buffer.getvalue()


def ods(sheets):
    """An OpenDocument spreadsheet the way LibreOffice writes one: typed cells,
    repeated blank columns and a blank row repeated to the end of the sheet."""
    office = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
    table = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
    text = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
    tables = []
    for name, rows in sheets.items():
        xml = []
        for row in rows:
            cells = []
            for value in row:
                if value is None:
                    cells.append('<table:table-cell table:number-columns-repeated="2"/>')
                elif isinstance(value, bool):
                    cells.append(f'<table:table-cell office:value-type="boolean" office:boolean-value="{str(value).lower()}">'
                                 f'<text:p>{"TRUE" if value else "FALSE"}</text:p></table:table-cell>')
                elif isinstance(value, (int, float)):
                    cells.append(f'<table:table-cell office:value-type="float" office:value="{value}">'
                                 f'<text:p>{value}</text:p></table:table-cell>')
                elif isinstance(value, tuple):
                    kind, stored, shown = value
                    attribute = {"date": "date-value", "time": "time-value"}[kind]
                    cells.append(f'<table:table-cell office:value-type="{kind}" office:{attribute}="{stored}">'
                                 f'<text:p>{shown}</text:p></table:table-cell>')
                else:
                    first, _, rest = value.partition("  ")
                    body = f'{first}<text:s text:c="2"/>{rest}' if rest else first
                    cells.append(f'<table:table-cell office:value-type="string"><text:p>{body}</text:p></table:table-cell>')
            cells.append('<table:table-cell table:number-columns-repeated="1016"/>')
            xml.append(f'<table:table-row>{"".join(cells)}</table:table-row>')
        xml.append('<table:table-row table:number-rows-repeated="1048570">'
                   '<table:table-cell table:number-columns-repeated="1024"/></table:table-row>')
        tables.append(f'<table:table table:name="{name}">{"".join(xml)}</table:table>')
    content = (f'<office:document-content xmlns:office="{office}" xmlns:table="{table}" xmlns:text="{text}">'
               f'<office:body><office:spreadsheet>{"".join(tables)}</office:spreadsheet></office:body>'
               '</office:document-content>')
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        bundle.writestr("mimetype", "application/vnd.oasis.opendocument.spreadsheet")
        bundle.writestr("content.xml", content)
    return buffer.getvalue()


def test_excel_dates_arrive_as_dates_not_serial_numbers():
    from world.lore_sheets import xlsx_sheets
    rows = xlsx_sheets(book({"Events": [
        ["Event", "Day", "Moment", "At", "Count", "Lasted"],
        ["Flood", (45352, 1), (45352.5625, 2), (0.75, 3), 45352, (12, 4)],
        ["Leap", (60, 1), (61, 1), (1, 1), 3.0, None]]}))[0][1]
    assert rows[1] == ["Flood", "2024-03-01", "2024-03-01 13:30", "18:00", "45352", "12"]
    assert rows[2][:5] == ["Leap", "1900-02-29", "1900-03-01", "1900-01-01", "3"]
    assert xlsx_sheets(book({"A": [["Day"], [(0, 1)]]}, date1904=True))[0][1][1] == ["1904-01-01"]


def test_every_sheet_of_a_workbook_is_read_and_the_mapper_chooses(tmp_path):
    raw = book({"People": [["Name", "Type", "Born"], ["Mara", "character", (45352, 1)]],
                "Places": [["Title", "Notes"], ["Ashford", "A ford."], ["Brill", "A hill."]],
                "Totals": [["Sum", "Of"], [3, "rows"]],
                "Blank": []})
    files = [source("world.xlsx", raw)]
    report, _ = li.prepare(tmp_path, files)
    rows = {row["key"]: row for row in report["columns"]}
    assert [(row["key"], row["name"], row["sheet"]) for row in report["columns"]] == [
        ("0", "world.xlsx › People", "People"), ("0#2", "world.xlsx › Places", "Places"),
        ("0#3", "world.xlsx › Totals", "Totals")]
    # A later sheet with no title column is left out until given one.
    assert rows["0#3"]["roles"] == {"Sum": "skip", "Of": "skip"} and rows["0#3"]["note"]
    assert rows["0#3"]["suggested"] == {"Sum": "field", "Of": "field"} and not rows["0#3"]["error"]
    assert [(page["title"], page["sheet"], page["row"]) for page in report["pages"]] == [
        ("Mara", "People", 2), ("Ashford", "Places", 2), ("Brill", "Places", 3)]
    assert report["pages"][0]["fields"] == {"Born": "2024-03-01"}
    # The author leaves Places out and reads Totals by its first column.
    columns = {"0#2": {"Title": "skip", "Notes": "skip"}, "0#3": {"Sum": "field", "Of": "title"}}
    report, _ = li.prepare(tmp_path, files, columns=columns)
    assert [page["title"] for page in report["pages"]] == ["Mara", "rows"]
    result = li.commit(tmp_path, files, report["token"], ["1", "2"], None, columns)
    read = li.read(tmp_path, result["id"])
    assert [page["title"] for page in read["report"]["pages"]] == ["Mara", "rows"]
    assert li.originals(tmp_path, result["id"])["files"] == files
    with pytest.raises(ValueError, match="Column roles must refer"):
        li.prepare(tmp_path, files, columns={"0#9": {}})


def test_an_opendocument_spreadsheet_is_read_like_a_workbook(tmp_path):
    from world.lore_sheets import ods_sheets
    raw = ods({"Folk": [["Name", None, "Sworn", "Since", "Watch", "Story"],
                        ["Mara", None, True, ("date", "2024-03-01", "01/03/24"), ("time", "PT13H30M00S", "13:30"),
                         "Keeps  the ford."],
                        ["Teo", None, False, ("date", "2024-03-01T09:15:00", "x"), 7.0, "Rows."]],
               "Empty": []})
    sheets = ods_sheets(raw)
    assert [name for name, _ in sheets] == ["Folk", "Empty"]
    assert sheets[0][1] == [["Name", "", "", "Sworn", "Since", "Watch", "Story"],
                            ["Mara", "", "", "true", "2024-03-01", "13:30", "Keeps  the ford."],
                            ["Teo", "", "", "false", "2024-03-01 09:15", "7", "Rows."]]
    assert sheets[1][1] == []
    raw = ods({"Folk": [["Name", "Story"], ["Mara", "Keeps the ford."]], "Empty": []})
    report, _ = li.prepare(tmp_path, [source("folk.ods", raw)])
    # An empty sheet is no source; one left is named as the file.
    assert [row["name"] for row in report["columns"]] == ["folk.ods"]
    assert report["columns"][0]["error"] == ""
    with pytest.raises(ValueError, match="people.ods"):
        li.prepare(tmp_path, [source("people.ods", workbook(ROWS))])
