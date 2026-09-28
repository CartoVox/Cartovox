"""A spreadsheet through the column mapper, a record edited after import, and two records merged."""
import json

import pytest
from playwright.sync_api import expect

from test_lore_import_flow import open_import
from test_typed_lore_import_flow import convert, download
from tests.test_lore_sheets import workbook

pytestmark = pytest.mark.e2e


def test_a_workbook_is_mapped_edited_and_its_duplicates_merged(atlas_page, tmp_path):
    page = open_import(atlas_page)
    sheet = tmp_path / "people.xlsx"
    sheet.write_bytes(workbook([["Who", "Group", "Story"], ["Ada", "character", "Flies the mail."],
                                ["Ada Voss", "character", "A pilot."], ["Watch", "faction", "Guards."]]))
    page.get_by_label("Choose lore files").set_input_files(sheet)
    status = page.locator("#lore-import-status")
    expect(status).to_contain_text("Choose the column that holds each page’s title in people.xlsx")
    page.get_by_label("Role of column Who in people.xlsx").select_option("title")
    page.get_by_label("Role of column Group in people.xlsx").select_option("kind")
    page.get_by_label("Role of column Story in people.xlsx").select_option("body")
    for row, kind in ((1, "character"), (2, "character"), (3, "faction")):
        convert(page, row, kind)
    page.get_by_role("button", name="Import selected lore pages", exact=True).click()
    expect(status).to_contain_text("Lore imported.")

    page.get_by_role("button", name="Read Ada", exact=True).click()
    page.get_by_label("Aliases of Ada, separated by ;").fill("Pilot; the Courier")
    page.get_by_label("Custom fields of Ada, one per line as Name: value").fill("Rank: Captain")
    page.get_by_role("button", name="Save record", exact=True).click()
    expect(status).to_contain_text("Record saved.")
    expect(page.get_by_role("button", name="Undo record edit", exact=True)).to_be_enabled()

    page.get_by_role("button", name="Find duplicates", exact=True).click()
    expect(status).to_contain_text("share a name")
    expect(page.get_by_role("button", name="Merge into Watch · faction", exact=True)).to_be_disabled()
    page.locator(".lore-record-edit").screenshot(path=str(tmp_path / "record-duplicates.png"))
    page.get_by_role("button", name="Merge into Ada Voss · character", exact=True).click()
    expect(status).to_contain_text("Merged into Ada Voss.")
    expect(page.locator("#lore-import-page")).to_contain_text("Merged into Ada Voss.")
    records = download(page, "Export typed lore records (JSON)", tmp_path / "records.json")["records"]
    assert [row["name"] for row in records] == ["Ada Voss", "Watch"]
    assert records[0]["aliases"] == ["Ada", "Pilot", "the Courier"]
    assert records[0]["fields"] == {"Rank": "Captain"}

    page.get_by_role("button", name="Unmerge", exact=True).click()
    expect(status).to_contain_text("Unmerged.")
    records = download(page, "Export typed lore records (JSON)", tmp_path / "apart.json")["records"]
    assert [row["name"] for row in records] == ["Ada", "Ada Voss", "Watch"]
    page.get_by_role("button", name="Undo record edit", exact=True).click()
    expect(status).to_contain_text("Record edit undone.")
    records = download(page, "Export typed lore records (JSON)", tmp_path / "undone.json")["records"]
    assert records[0]["aliases"] == [] and records[0]["fields"] == {}


PDF = b"%PDF-1.4\n1 0 obj << >> endobj\ntrailer << >>\n%%EOF\n"


def test_a_file_travels_with_its_record_and_downloads(atlas_page, tmp_path):
    page = open_import(atlas_page)
    notes = tmp_path / "watch.md"
    notes.write_text("# Harbor Watch\n\nOur charter: [[charter.pdf]].\n", encoding="utf-8")
    charter = tmp_path / "charter.pdf"
    charter.write_bytes(PDF)
    page.get_by_label("Choose lore files").set_input_files([notes, charter])
    status = page.locator("#lore-import-status")
    expect(status).to_contain_text("Review ready")
    expect(page.locator(".lore-import-view")).to_contain_text(
        "1 file to keep beside the pages: charter.pdf (carried by 1 page).")
    page.get_by_role("button", name="Import selected lore pages", exact=True).click()
    expect(status).to_contain_text("Lore imported.")

    page.get_by_role("button", name="Read Harbor Watch", exact=True).click()
    files = page.locator(".lore-attachments")
    expect(files).to_contain_text("came with the import")
    with page.expect_download() as pending:
        files.get_by_role("link", name="Download charter.pdf").click()
    saved = tmp_path / "saved.pdf"
    pending.value.save_as(saved)
    assert saved.read_bytes() == PDF

    # A file attached after the import, downloaded, and taken off again.
    letter = tmp_path / "letter.txt"
    letter.write_text("To the Watch: the tide is late.\n", encoding="utf-8")
    page.get_by_label("Attach a file to Harbor Watch").set_input_files(letter)
    expect(status).to_contain_text("letter.txt attached.")
    with page.expect_download() as pending:
        files.get_by_role("link", name="Download letter.txt").click()
    pending.value.save_as(tmp_path / "saved.txt")
    assert (tmp_path / "saved.txt").read_bytes() == letter.read_bytes()
    files.screenshot(path=str(tmp_path / "record-attachments.png"))
    files.get_by_role("button", name="Take letter.txt off this page").click()
    expect(status).to_contain_text("letter.txt taken off this page.")
    expect(files.get_by_role("link", name="Download letter.txt")).to_have_count(0)


def test_a_workbooks_sheets_are_chosen_and_exact_matches_merged(atlas_page, tmp_path):
    from tests.test_lore_sheets import book
    page = open_import(atlas_page)
    sheet = tmp_path / "realm.xlsx"
    sheet.write_bytes(book({"Realms": [["Name", "Type", "Founded"], ["Westreach", "faction", (45352, 1)],
                                       ["Eastmark", "faction", (45353, 1)]],
                            "Scratch": [["Sum"], [2]]}))
    page.get_by_label("Choose lore files").set_input_files(sheet)
    status = page.locator("#lore-import-status")
    expect(status).to_contain_text("Review ready")
    scratch = page.locator("fieldset", has_text="Columns in realm.xlsx › Scratch")
    expect(scratch).to_contain_text("This sheet is left out.")
    realms = page.locator("fieldset", has_text="Columns in realm.xlsx › Realms")
    realms.get_by_role("button", name="Leave Realms out", exact=True).click()
    expect(status).to_contain_text("Columns updated")
    expect(page.get_by_role("checkbox", name="Import row 1: Westreach")).to_have_count(0)
    page.get_by_role("button", name="Read Realms", exact=True).click()
    expect(page.get_by_role("checkbox", name="Import row 1: Westreach")).to_be_checked()
    expect(page.locator(".lore-import-rows")).to_contain_text("realm.xlsx › Realms, record 2")
    for row in (1, 2):
        convert(page, row, "faction")
    page.get_by_role("button", name="Import selected lore pages", exact=True).click()
    expect(status).to_contain_text("Lore imported.")
    records = download(page, "Export typed lore records (JSON)", tmp_path / "records.json")["records"]
    assert records[0]["fields"] == {"Founded": "2024-03-01"}

    page.get_by_role("button", name="Merge every exact match…", exact=True).click()
    review = page.locator("#lore-merge-all-review")
    expect(review).to_contain_text("Westreach is Westreach")
    expect(review).to_contain_text("Eastmark is Eastmark")
    review.get_by_role("checkbox", name="Merge Eastmark with Eastmark").uncheck()
    review.screenshot(path=str(tmp_path / "merge-all-review.png"))
    page.get_by_role("button", name="Merge 1 page", exact=True).click()
    expect(status).to_contain_text("Merged 1 page with the world’s own entries")
    page.get_by_role("button", name="Undo these 1 merge", exact=True).click()
    expect(status).to_contain_text("1 merge undone.")
