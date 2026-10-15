"""The actual spreadsheet package and source trust boundary for Insights."""
from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from world.manuscript import (ManuscriptError, create_book, create_chapter,
                              list_book_text, read_chapter, save_chapter, save_report)
from world.manuscript.insights_xlsx import export_report, report_workbook

NS = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def hashes(world):
    return {path.relative_to(world).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in world.rglob("*") if path.is_file() and "renders" not in path.parts}


def report(world, scope="book", book="Book"):
    sources = [{"book": book, "chapter": row["file"], "version": row["version"]}
               for row in list_book_text(str(world), book)["chapters"]]
    return {"scope": scope, "title": "雪 ✨", "context": {
        "schema_version": 1, "book": book, "scope": scope,
        "chapter": "One" if scope == "chapter" else None,
        "books": [book], "sources": sources,
        "book_versions": [{"book": book, "version": list_book_text(str(world), book)["metadata_version"]}],
    }, "tables": {"00 context": [["Field", "Value"], ["Title", "雪 ✨"]],
                   "01 words": [["Name", "Count"], ["001", 7], ["=SUM(A1:A2)", 2.5],
                                ["+cmd", "-1"], ["@link", "Unavailable"], [None, True]]}}


def setup(world):
    world.mkdir()
    (world / "world_lore.json").write_text('{"realms": []}')
    create_book(str(world), "Book")
    create_chapter(str(world), "Book", "One", markdown="雪 watches the sea.\n")


def test_real_saved_workbook_readback_and_source_hashes(tmp_path):
    world = tmp_path / "world"
    setup(world)
    before = hashes(world)
    data = report(world)
    saved = save_report(str(world), "Book", {"scope": "book", "data": data,
                                              "files": {"report.md": "# Snapshot\n"}})
    exported = export_report(str(world), "Book", saved["path"])
    assert exported["download_name"] == "Book-insights-book.xlsx"
    assert hashes(world) == before
    with zipfile.ZipFile(exported["path"]) as archive:
        assert archive.testzip() is None
        for name in archive.namelist():
            ET.fromstring(archive.read(name))
        sheet = ET.fromstring(archive.read("xl/worksheets/sheet2.xml"))
        cells = {node.get("r"): node for node in sheet.findall(".//s:c", NS)}
        assert cells["A2"].get("t") == "inlineStr"
        assert cells["A2"].find("s:is/s:t", NS).text == "001"
        assert cells["B2"].find("s:v", NS).text == "7"
        assert cells["B3"].find("s:v", NS).text == "2.5"
        assert cells["A3"].find("s:is/s:t", NS).text == "=SUM(A1:A2)"
        assert cells["B4"].get("t") == "inlineStr"
        assert not sheet.findall(".//s:f", NS)
        assert b'TargetMode="External"' not in archive.read("xl/_rels/workbook.xml.rels")
    # Independent optional reader is a validation dependency, never runtime.
    openpyxl = pytest.importorskip("openpyxl")
    workbook = openpyxl.load_workbook(exported["path"], data_only=False)
    assert workbook["00 context"]["B2"].value == "雪 ✨"
    assert workbook["01 words"]["A3"].data_type == "s"
    assert workbook["01 words"]["B3"].value == 2.5
    assert workbook["01 words"].freeze_panes == "A2"
    assert workbook["01 words"]["A1"].font.bold
    assert workbook["01 words"]["A3"].alignment.wrap_text
    workbook.close()


def test_stale_versions_incomplete_series_and_cross_book_paths_are_refused(tmp_path):
    world = tmp_path / "world"
    setup(world)
    data = report(world)
    saved = save_report(str(world), "Book", {"scope": "book", "data": data, "files": {"a.md": "x"}})
    chapter = read_chapter(str(world), "Book", "One")
    save_chapter(str(world), "Book", "One", "Changed prose.", base_version=chapter["version"])
    for call in (lambda: export_report(str(world), "Book", saved["path"]),
                 lambda: save_report(str(world), "Book", {"scope": "book", "data": data, "files": {"a.md": "x"}})):
        with pytest.raises(ManuscriptError, match="prose changed"):
            call()
    for path in ("../outside", "codex/novels/Book", saved["path"] + "/../.."):
        with pytest.raises(ManuscriptError, match="Choose a saved"):
            export_report(str(world), "Book", path)
    create_book(str(world), "Second")
    with pytest.raises(ManuscriptError, match="series changed"):
        data = report(world, "series")
        save_report(str(world), "Book", {"scope": "series", "data": data, "files": {"a.md": "x"}})


def test_same_second_reports_keep_separate_workbooks_and_invalid_cells_do_not_write(tmp_path):
    world = tmp_path / "world"
    setup(world)
    data = report(world)
    bundle = {"scope": "book", "data": data, "files": {"a.md": "x"}}
    saved = [save_report(str(world), "Book", bundle) for _ in range(3)]
    assert len({row["path"] for row in saved}) == 3
    for value in (float("inf"), {"nested": "object"}, "x" * 32768):
        data["tables"]["01 words"][1][1] = value
        with pytest.raises(ManuscriptError):
            save_report(str(world), "Book", bundle)
    assert len(list((world / "renders/manuscript/Book").iterdir())) == 3


def test_boolean_context_version_cannot_create_a_report(tmp_path):
    world = tmp_path / 'world'
    setup(world)
    before = hashes(world)
    data = report(world)
    data['context']['schema_version'] = True
    with pytest.raises(ManuscriptError, match='Measure a new Insights report'):
        save_report(str(world), 'Book', {'scope': 'book', 'data': data, 'files': {'report.md': '# Invalid'}})
    assert hashes(world) == before
    assert not list(world.rglob('report.xlsx'))


def test_metadata_only_changes_and_missing_chapter_sources_refuse_stale_snapshots(tmp_path):
    from world.manuscript import update_manuscript
    world = tmp_path / "world"
    setup(world)
    data = report(world)
    bundle = {"scope": "book", "data": data, "files": {"a.md": "x"}}
    update_manuscript(str(world), {"action": "set_scene", "book": "Book", "chapter": "One",
                                  "scene": "open", "details": {"pov": "Mara"}})
    with pytest.raises(ManuscriptError, match="metadata changed"):
        save_report(str(world), "Book", bundle)
    (world / "codex/novels/Book/One.md").unlink()
    listing = list_book_text(str(world), "Book")
    assert listing["chapters"] == [] and listing["skipped"] == [{"file": "One", "title": "One"}]
    with pytest.raises(ManuscriptError, match="prose changed"):
        save_report(str(world), "Book", bundle)


def test_sheet_names_unicode_columns_and_xml_controls_survive_package_readback():
    data = {"tables": {"a/b:c" * 10: [["Head"] * 28, ["雪\x00 & < ✨"] * 28],
                       "A B C" * 10: [["Head"], [1]], "''": [["Value"], [None]]}}
    with zipfile.ZipFile(io.BytesIO(report_workbook(data))) as archive:
        names = [node.get("name") for node in ET.fromstring(archive.read("xl/workbook.xml")).findall("s:sheets/s:sheet", NS)]
        assert len(set(name.casefold() for name in names)) == 3
        assert all(len(name) <= 31 for name in names)
        first = ET.fromstring(archive.read("xl/worksheets/sheet3.xml"))
        assert first.find('.//s:c[@r="AB2"]/s:is/s:t', NS).text == "雪 & < ✨"


def _client(script):
    from test_manuscript_module import HARNESS, _run
    harness = HARNESS.replace("const controller", "let confirmAnswer = true; const announcements = []; const state = { activeWorldId: 'w1' }; const controller")
    harness = harness.replace("if (url.includes('/manuscript/search'))", """
      if (url.includes('/manuscript/text')) return json({ chapters: (server.books.find(book => book.id === new URL(url,'http://atlas').searchParams.get('book')) || server.books[0]).chapters.map(row => ({
        ...row, markdown: server.bookTexts?.[new URL(url,'http://atlas').searchParams.get('book')] ?? (row.file === 'One' ? server.chapter.markdown : ''), version: server.chapter.version,
      })) });
      if (url.includes('/manuscript/search'))""")
    harness = harness.replace("if (body.action === 'move_scene')", """
        if (body.action === 'save_report') return json({report: {path:'renders/manuscript/Book/insights-' + body.report.scope + '-20261013T120000',
          files:['report.xlsx'], scope:body.report.scope}, manuscript:{books:server.books}});
        if (body.action === 'move_scene')""")
    return _run(harness + """
      server.books = [{id:'Book',title:'Book',chapters:[{file:'One',title:'One',status:'draft'},{file:'Empty',title:'Empty',status:'draft'}]}];
      server.chapter = {markdown:'Only one line.',version:'v1'};
      controller.init(); await controller.load(); await controller.setInsightsOpen(true);
    """ + script)


def test_client_export_flushes_immediate_typing_and_carries_context():
    result = _client("""
      controller.onInput({target:{value:'Newest prose has five words.'}});
      await controller.saveInsightsReport({download:true});
      const saves = calls.filter(call => call.body?.action === 'save_chapter');
      const report = calls.find(call => call.body?.action === 'save_report');
      return {saves:saves.length, data:report?.body.report.data, exports:exportEvents};
    """)
    assert result["saves"] == 1
    assert result["data"]["overview"]["words"] == 5
    assert result["data"]["context"]["sources"][0]["version"] != "v1"
    assert "report=renders%2Fmanuscript%2FBook%2Finsights-chapter" in result["exports"][0]["url"]
    assert result["exports"][0]["text"] == "Newest prose has five words."


def test_client_export_stops_on_save_conflict_and_edits_during_flush():
    conflicted = _client("""
      server.saveStatus = 409;
      controller.onInput({target:{value:'Mine new prose.'}});
      await controller.saveInsightsReport({download:true});
      return {reports:calls.filter(call=>call.body?.action==='save_report').length,exports:exportEvents};
    """)
    assert conflicted == {"reports": 0, "exports": []}
    changed = _client("""
      beforePatch = async body => { if (body.action === 'save_chapter') controller.onInput({target:{value:'Still typing.'}}); };
      controller.onInput({target:{value:'First change.'}});
      await controller.saveInsightsReport({download:true});
      return {reports:calls.filter(call=>call.body?.action==='save_report').length,exports:exportEvents};
    """)
    assert changed == {"reports": 0, "exports": []}


def test_series_export_counts_lower_ranked_book_words_from_measured_maps():
    result = _client("""
      const fillers = Array.from({length:50},(_,i)=>'lex'+String.fromCharCode(97+Math.floor(i/26))+String.fromCharCode(97+i%26));
      const prose = fillers.map(word=>Array(3).fill(word).join(' ')).join(' ')+' anchor.';
      controller.view.text = prose; controller.view.savedText = prose; server.chapter.markdown = prose;
      server.books.push({id:'Second',title:'Second',chapters:[{file:'Other',title:'Other',status:'draft'}]});
      server.bookTexts = {Second:Array(100).fill('anchor').join(' ')+'.'};
      await controller.load();
      controller.setInsightsScope('series');
      await controller.saveInsightsReport({download:true});
      const tables = calls.find(call=>call.body?.action==='save_report')?.body.report.data.tables;
      return {rows:tables?.['03 reused words'], chapters:tables?.['16 chapters'], tiers:tables?.['21 chapter sentence length']};
    """)
    anchor = next(row for row in result["rows"] if row[1] == "anchor")
    assert anchor[5:] == [1, 100]
    assert "Reading ease" in result["chapters"][0]
    assert len(result["tiers"]) > 3
