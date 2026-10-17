"""Download the visible Insights scope as a real workbook in every viewport."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from e2e.test_write_flow import open_book_menu

pytestmark = pytest.mark.e2e
NS = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def source_hashes(world):
    return {path.relative_to(world).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in world.rglob("*") if path.is_file() and "renders" not in path.parts
            and path.name not in (".cartovox-edit-session.json", ".cartovox-documents.lock")}


def workbook_rows(path):
    """Every sheet's rows as text, by sheet name (cells are inline strings
    or numbers, as world/manuscript/report_files.py writes them)."""
    rel = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
    with zipfile.ZipFile(path) as archive:
        links = {node.get("Id"): node.get("Target") for node in
                 ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))}
        sheets = {}
        for sheet in ET.fromstring(archive.read("xl/workbook.xml")).findall("s:sheets/s:sheet", NS):
            target = links[sheet.get(rel)].lstrip("/")
            part = ET.fromstring(archive.read(target if target.startswith("xl/") else "xl/" + target))
            rows = []
            for row in part.findall("s:sheetData/s:row", NS):
                cells = {}
                for cell in row.findall("s:c", NS):
                    letters = "".join(char for char in cell.get("r") if char.isalpha())
                    column = 0
                    for char in letters:
                        column = column * 26 + ord(char) - 64
                    text = cell.find("s:is/s:t", NS) if cell.get("t") == "inlineStr" else cell.find("s:v", NS)
                    cells[column - 1] = text.text if text is not None and text.text else ""
                rows.append([cells.get(index, "") for index in range(max(cells, default=-1) + 1)])
            sheets[sheet.get("name")] = rows
    return sheets


def test_insights_xlsx_downloads_current_chapter_book_and_series(atlas_page, tmp_path):
    from playwright.sync_api import expect
    page = atlas_page.page
    base = f"/api/worlds/{atlas_page.server.world_dir.name}/manuscript"
    book = "XLSX 雪 Snapshot"
    other = "Other XLSX Book"

    def command(body):
        return page.evaluate("""async ({url,body}) => {
          const response = await fetch(url, {method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
          const value = await response.json(); if (!response.ok) throw new Error(value.error); return value;
        }""", {"url": base, "body": body})

    command({"action": "create_book", "title": book})
    command({"action": "create_chapter", "book": book, "title": "Arrival 雪",
             "markdown": 'Mara saw the sea. "The bell was lifted by the tide," she said softly.\n\n'})
    command({"action": "create_chapter", "book": book, "title": "Empty", "markdown": ""})
    command({"action": "set_scene", "book": book, "chapter": "Arrival 雪", "scene": "open",
             "details": {"pov": "Mara"}})
    command({"action": "create_book", "title": other})
    command({"action": "create_chapter", "book": other, "title": "Second book", "markdown": "Two words."})
    try:
        atlas_page.open_fixture_world()
        atlas_page.open_workspace("write", "manuscript")
        page.locator("#manuscript-book-select").select_option(book)
        editor = page.locator(".manuscript-prose")
        editor.wait_for(state="visible")
        # Opening Insights immediately after typing must flush the new prose.
        with page.expect_response(lambda response: response.request.method == "PATCH"
                                  and response.request.post_data_json.get("action") == "log_words"):
            editor.fill('Mara saw the newest tide. "The bell was lifted by the tide," she said softly.\n\n')
            open_book_menu(page)
            page.locator("#manuscript-insights-toggle").click()
        button = page.locator("#manuscript-insights-xlsx")
        expect(button).to_be_enabled(timeout=30_000)
        # ATLAS_INSIGHTS_XLSX_EVIDENCE names a folder to keep the evidence in.
        packet = Path(os.environ.get("ATLAS_INSIGHTS_XLSX_EVIDENCE") or tmp_path / "packet")
        packet.mkdir(parents=True, exist_ok=True)
        before = source_hashes(atlas_page.server.world_dir)
        evidence = {"viewport": atlas_page.viewport, "before": before, "downloads": []}
        for scope in ("chapter", "book", "series"):
            page.locator(f'#manuscript-insights-scope-view [data-insights-scope="{scope}"]').click()
            expect(button).to_be_enabled(timeout=30_000)
            with page.expect_download(timeout=30_000) as event:
                button.click()
            target = tmp_path / f"{scope}.xlsx"
            event.value.save_as(target)
            assert event.value.failure() is None
            assert event.value.suggested_filename == f"{book}-insights-{scope}.xlsx"
            with zipfile.ZipFile(target) as archive:
                assert archive.testzip() is None
                for entry in archive.namelist():
                    ET.fromstring(archive.read(entry))
                names = [node.get("name") for node in ET.fromstring(archive.read("xl/workbook.xml")).findall("s:sheets/s:sheet", NS)]
                assert "00 report context" in names and "20 source versions" in names
                assert "16 chapters" in names and "17 tag adverbs" in names
                assert all(not ET.fromstring(archive.read(entry)).findall(".//s:f", NS)
                           for entry in archive.namelist() if entry.startswith("xl/worksheets/"))
            # Cells read back as text: openpyxl is not a dependency of the suite.
            workbook = workbook_rows(target)
            context = {row[0]: row[1] for row in workbook["00 report context"][1:]}
            assert context["Scope"] == scope
            chapters = workbook["16 chapters"][1:]
            arrival = next(row for row in chapters if row[0] == book and row[1] == "Arrival 雪")
            assert arrival[2] == "15", arrival
            assert workbook["20 source versions"][1:]
            if scope != "chapter":
                assert "14 points of view" in names
            if scope == "series":
                heads = workbook["01 corpus metrics"][0]
                assert book in heads and other in heads
                assert next(row for row in workbook["01 corpus metrics"][1:]
                            if row[0] == "words")[1] == "17"
            evidence["downloads"].append({"scope": scope, "filename": event.value.suggested_filename,
                                           "sha256": hashlib.sha256(target.read_bytes()).hexdigest(), "sheets": names})
            if atlas_page.viewport["name"] == "desktop":
                shutil.copyfile(target, packet / f"sample-{scope}.xlsx")
        evidence["after"] = source_hashes(atlas_page.server.world_dir)
        assert evidence["after"] == before
        (packet / f"browser-{atlas_page.viewport['name']}.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n")
        page.get_by_role("button", name="Dismiss status message", exact=True).evaluate_all(
            "buttons => buttons.forEach(button => button.click())")
        button.scroll_into_view_if_needed()
        page.screenshot(path=str(packet / f"browser-{atlas_page.viewport['name']}.png"))
    finally:
        shutil.rmtree(atlas_page.server.world_dir / "codex/novels" / book, ignore_errors=True)
        shutil.rmtree(atlas_page.server.world_dir / "renders/manuscript" / book, ignore_errors=True)
        shutil.rmtree(atlas_page.server.world_dir / "codex/novels" / other, ignore_errors=True)
