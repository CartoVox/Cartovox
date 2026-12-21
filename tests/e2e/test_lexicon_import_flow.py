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
    expect(preview.locator('[data-lexicon-import-row="5"]')).to_contain_text("headword must be 1–48 letters")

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


def _seed_big_vahlen_lexicon(world, count=10000):
    """``count`` added Vahlen roots, the most a tongue takes, written as an
    import would write them."""
    from world import lexicon as lexicon_module

    letters, vowels = "bdfgklmnprstvz", "aeiou"
    words = [a + b + c + d + e for a in letters for b in vowels for c in letters
             for d in vowels for e in "nlr"][:count]
    roots = {word: {"added": True, "form": word, "meaning": f"meaning of {word}",
                    "role": "stem", "tags": ["land"]} for word in words}
    lexicon_module.save(str(world), {"families": {"vahlen": {"roots": roots}}, "names": {}})
    return words


def test_a_ten_thousand_root_lexicon_stays_quick_and_reads_whole_in_german(atlas_page):
    """A contributor's fork raised a tongue to 10,000 added roots and imports to
    10,000 rows; the table and the import preview page through them with
    Show more, and the new words (Merge meanings, Word = meaning) are German."""
    page = atlas_page.page
    world = atlas_page.server.data_root / "worlds" / WORLD_ID
    _seed_vahlen_names(world)
    _seed_big_vahlen_lexicon(world)
    page.evaluate("atlasAppSettings.set({appearance: {language: 'de'}})")
    atlas_page.reload()
    page.wait_for_function("document.documentElement.lang === 'de'")
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "lexicon")
    lexicon = page.locator("[data-lexicon]")
    lexicon.locator("[data-lexicon-used]").uncheck()
    expect(lexicon.locator(".lexicon-table tbody tr")).to_have_count(300)
    more = lexicon.locator('[data-lexicon-action="show-more"]')
    expect(more).to_have_text("Mehr anzeigen")

    # Selecting a root and showing 500 more re-render the table at once.
    took = page.evaluate("""async () => {
      const lex = document.querySelector('[data-lexicon]');
      const t0 = performance.now();
      lex.querySelector('[data-lexicon-select]').click();
      document.body.offsetHeight;
      await new Promise(r => setTimeout(r));
      const select = performance.now() - t0;
      const t1 = performance.now();
      document.querySelector('[data-lexicon-action="show-more"]').click();
      document.body.offsetHeight;
      await new Promise(r => setTimeout(r));
      return {select, more: performance.now() - t1};
    }""")
    assert took["select"] < 1500 and took["more"] < 1500, took
    expect(lexicon.locator(".lexicon-table tbody tr")).to_have_count(800)
    lexicon.locator("[data-lexicon-search]").fill("babal")
    expect(lexicon.locator(".lexicon-table tbody tr")).to_have_count(1)

    # A word = meaning list, merged, previewed 200 rows at a time.
    lexicon.locator('[data-lexicon-action="import-open"]').click()
    panel = lexicon.locator("[data-lexicon-import]")
    expect(panel.locator('[data-lexicon-import-format] option[value="kv"]')).to_have_text("Wort = Bedeutung (.txt)")
    panel.locator("[data-lexicon-import-duplicates]").select_option("merge")
    expect(panel.locator("[data-lexicon-import-duplicates]")).to_contain_text("Bedeutungen zusammenführen")
    rows = [f"wort{chr(97 + i % 26)}{chr(97 + i // 26 % 26)} = sinn {i}" for i in range(260)]
    panel.locator("[data-lexicon-import-text]").fill(
        "hav = the open sea\nhav = salt road\ngreat river = the long water\n" + "\n".join(rows))
    panel.locator('[data-lexicon-action="import-preview"]').click()
    preview = panel.locator("[data-lexicon-import-preview]")
    expect(preview.locator('[data-lexicon-import-row="1"]')).to_contain_text(
        "mit einer späteren Zeile zusammengeführt (Zeile 2)")
    expect(preview.locator("tbody tr")).to_have_count(200)
    preview.locator('[data-lexicon-action="import-show-more"]').click()
    expect(preview.locator("tbody tr")).to_have_count(263)
    expect(preview.locator('[data-lexicon-action="import-show-more"]')).to_have_count(0)

    clipped = page.evaluate(
        SCAN,
        {"candidates": f"[data-lexicon] .lexicon-bar :is({CANDIDATES}), [data-lexicon-import] :is({CANDIDATES})",
         "userText": []},
    )
    assert not clipped, format_rows(clipped)
    expect(panel.locator(".side-note").first).to_contain_text("Wort = Bedeutung")
