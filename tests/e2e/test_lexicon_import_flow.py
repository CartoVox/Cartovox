"""Lexicon dictionary import: CSV/TSV/JSON preview, duplicate handling and round-trip (UF36)."""
import json

from clipped_text import CANDIDATES, SCAN, format_rows
from compendium_helpers import open_compendium_section
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

WORLD_ID = "world_professionalization"


def _seed_vahlen_names(world):
    from world.manifest import atomic_write_json
    from world.naming import write_name_registry

    summary = json.loads((world / "world_summary.json").read_text())
    names = summary["names"]
    names["cities"] = {"C1": "Steinhav", "s1": "Varghav"}
    names["languages"] = {"C1": "vahlen"}
    names["etymology"] = {"cities": {
        "C1": {"name": "Steinhav", "stem": "Steinhav", "kind": "city", "lang": "vahlen",
               "gloss": "stone of the open sea",
               "roots": [{"form": "Stein", "meaning": "stone"}, {"form": "Hav", "meaning": "the open sea"}]},
        "s1": {"name": "Varghav", "stem": "Varghav", "kind": "city", "lang": "vahlen",
               "gloss": "wolf of the open sea",
               "roots": [{"form": "Varg", "meaning": "wolf"}, {"form": "Hav", "meaning": "the open sea"}]},
    }}
    summary["name_registry"] = write_name_registry(str(world), names, 20260830)
    atomic_write_json(str(world / "world_summary.json"), summary)


def test_lexicon_imports_previews_handles_duplicates_and_round_trips_exports(atlas_page, tmp_path):
    page = atlas_page.page
    world = atlas_page.server.data_root / "worlds" / WORLD_ID
    _seed_vahlen_names(world)
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "lexicon")

    lexicon = page.locator("[data-lexicon]")
    expect(lexicon.get_by_role("heading", name="Lexicon")).to_be_visible()
    expect(lexicon.locator('[data-lexicon-action="import-open"]')).to_be_visible()
    expect(lexicon.locator('[data-lexicon-export="tsv"]')).to_be_visible()
    expect(lexicon.locator('[data-lexicon-export="json"]')).to_be_visible()

    # Open the import drawer beside the export buttons and preview a mixed CSV list.
    lexicon.locator('[data-lexicon-action="import-open"]').click()
    panel = lexicon.locator("[data-lexicon-import]")
    expect(panel).to_be_visible()
    panel.locator("[data-lexicon-import-text]").fill(
        "headword,meaning,part_of_speech,notes\n"
        "vara,river crossing,noun,used near fords\n"
        "hav,the iron sea,noun,northern coast\n"
        "vara,broad ford,verb,coastal variant\n"
        "123,bad,,\n"
    )
    panel.locator('[data-lexicon-action="import-preview"]').click()
    preview = panel.locator("[data-lexicon-import-preview]")
    expect(preview).to_be_visible()
    expect(preview).to_contain_text("1 to add · 1 to update · 2 skipped")
    expect(preview.locator('[data-lexicon-import-row="3"]')).to_contain_text("Update")
    expect(preview.locator('[data-lexicon-import-row="4"]')).to_contain_text("Add")
    expect(preview.locator('[data-lexicon-import-row="2"]')).to_contain_text("replaced by a later row")
    expect(preview.locator('[data-lexicon-import-row="5"]')).to_contain_text("headword must be 2–24 letters")

    # Preview writes nothing to disk.
    assert not (world / "lexicon.json").exists()

    # No clipped text across the Lexicon toolbar and import preview.
    clipped = page.evaluate(
        SCAN,
        {"candidates": f"[data-lexicon] .lexicon-bar :is({CANDIDATES}), [data-lexicon-import] :is({CANDIDATES})",
         "userText": []},
    )
    assert not clipped, format_rows(clipped)

    # Switching duplicate mode updates the preview live before anything is applied.
    panel.locator("[data-lexicon-import-duplicates]").select_option("skip")
    expect(preview).to_contain_text("1 to add · 0 to update · 3 skipped")
    expect(preview.locator('[data-lexicon-import-row="3"]')).to_contain_text("already in this tongue")
    expect(preview.locator('[data-lexicon-import-row="4"]')).to_contain_text("duplicate headword in this file")
    expect(panel.locator('[data-lexicon-action="import-apply"]')).to_contain_text("Apply 1 change")

    # Switch back to Update existing and apply.
    panel.locator("[data-lexicon-import-duplicates]").select_option("update")
    expect(panel.locator('[data-lexicon-action="import-apply"]')).to_contain_text("Apply 2 changes")
    panel.locator('[data-lexicon-action="import-apply"]').click()

    expect(lexicon.locator(".lexicon-status")).to_contain_text(
        "Imported into Vahlen: 1 added, 1 updated, 2 skipped.")
    expect(lexicon.locator('[data-lexicon-row="vara"]')).to_contain_text("broad ford")
    expect(lexicon.locator('[data-lexicon-row="vara"]')).to_contain_text("verb")
    expect(lexicon.locator('[data-lexicon-row="vara"]')).to_contain_text("coastal variant")
    expect(lexicon.locator('[data-lexicon-row="hav"]')).to_contain_text("the iron sea")
    expect(lexicon.locator('[data-lexicon-row="hav"]')).to_contain_text("northern coast")

    # Selecting the imported root shows its notes in the detail pane.
    lexicon.locator('[data-lexicon-select="vara"]').click()
    expect(lexicon.locator(".lexicon-detail")).to_contain_text("coastal variant")

    # Round-trip Lexicon's own JSON export back into Import via file upload.
    with page.expect_download() as json_dl:
        lexicon.locator('[data-lexicon-export="json"]').click()
    assert json_dl.value.suggested_filename.endswith("_lexicon.json")
    json_copy = tmp_path / "vahlen_export.json"
    json_dl.value.save_as(str(json_copy))

    lexicon.locator('[data-lexicon-action="import-open"]').click()
    panel = lexicon.locator("[data-lexicon-import]")
    panel.locator("[data-lexicon-import-file]").set_input_files(str(json_copy))
    preview = panel.locator("[data-lexicon-import-preview]")
    expect(preview).to_be_visible()
    expect(preview).to_contain_text("0 to add · 0 to update")
    expect(panel.locator('[data-lexicon-action="import-apply"]')).to_be_disabled()

    # Round-trip Lexicon's own TSV export with one added word via file upload.
    with page.expect_download() as tsv_dl:
        lexicon.locator('[data-lexicon-export="tsv"]').click()
    assert tsv_dl.value.suggested_filename.endswith("_lexicon.tsv")
    tsv_copy = tmp_path / "vahlen_export.tsv"
    tsv_dl.value.save_as(str(tsv_copy))
    tsv_text = tsv_copy.read_text(encoding="utf-8")
    assert "vara\t" in tsv_text and "coastal variant" in tsv_text
    tsv_copy.write_text(
        tsv_text + "Vahlen\tkelu\t\t\tverb\tto wander\tstem\t\t0\t\tyes\t\t\t\tnomad root\n",
        encoding="utf-8",
    )

    panel.locator("[data-lexicon-import-file]").set_input_files(str(tsv_copy))
    expect(preview).to_contain_text("1 to add · 0 to update")
    panel.locator('[data-lexicon-action="import-apply"]').click()
    expect(lexicon.locator('[data-lexicon-row="kelu"]')).to_contain_text("to wander")
    expect(lexicon.locator('[data-lexicon-row="kelu"]')).to_contain_text("nomad root")
