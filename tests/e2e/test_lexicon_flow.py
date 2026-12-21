"""Tongues you steer: the families a world names in, and its Lexicon.

A tester: "figure out why the 'Allowed' and 'Forbidden' language boxes don't
work", and "a lexicon in the Writing section ... so we can see what roots
mean what and change them there". The boxes are one row per family now,
each saying Allowed, Any or Never; the Lexicon lists a tongue's roots with
every name built on them, changes a meaning at once, and respells a root by
renaming its names after showing each one.
"""
import json

from clipped_text import format_rows, scan
from compendium_helpers import open_compendium_section
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

WORLD_ID = "world_professionalization"


def test_the_family_rows_write_the_brief_and_say_what_the_world_will_do(atlas_page):
    page = atlas_page.page
    # Create opens on its start chooser; the brief (and its Tongues tab) is
    # what Generate a world leads to, as an author reaches it.
    atlas_page.open_workspace("create", "explorer")
    if page.get_by_role("button", name="Generate a world").is_visible():
        page.get_by_role("button", name="Generate a world").click()
        page.get_by_role("button", name="Writing and world building").click()
    page.locator("#brief-tab-tongues").click()
    page.evaluate("""() => {
      const group = document.getElementById('brief-group-languages');
      for (let node = group; node; node = node.parentElement) {
        if (node.tagName === 'DETAILS') node.open = true;
      }
    }""")
    rows = page.locator("#brief-family-rules")
    rows.scroll_into_view_if_needed()
    expect(rows.locator(".family-rules-summary")).to_contain_text("Classic families (automatic).")
    # The old boxes are the brief's fields still, and nobody's to click.
    expect(page.locator("#brief-family-allowed")).to_be_hidden()
    rows.get_by_role("button", name="Motu: Allowed").click()
    rows.get_by_role("button", name="Shen: Allowed").click()
    rows.get_by_role("button", name="Qadir: Never").click()
    expect(rows.get_by_role("button", name="Motu: Allowed")).to_have_attribute("aria-pressed", "true")
    expect(rows.locator(".family-rules-summary")).to_contain_text("Names only in Shen and Motu.")
    naming = page.evaluate("collectBrief().naming")
    assert naming["allowed_families"] == ["shen", "motu"]
    assert naming["forbidden_families"] == ["qadir"]
    # Back to Any: one click, not a Cmd-click in a three-row box.
    rows.get_by_role("button", name="Shen: Any").click()
    assert page.evaluate("collectBrief().naming.allowed_families") == ["motu"]
    atlas_page.reload()
    page.evaluate("switchTab('explorer')")
    stored = page.evaluate("JSON.parse(localStorage.getItem('fantasymap.worldBrief')).naming")
    assert stored["allowed_families"] == ["motu"] and stored["forbidden_families"] == ["qadir"]
    expect(page.locator('#brief-family-rules [aria-label="Qadir: Never"]')).to_have_attribute(
        "aria-pressed", "true")


def _seed_vahlen_names(world):
    """The fixture's names carry no tongue; build two in Vahlen from real
    roots, the way a generated world does."""
    from world.manifest import atomic_write_json
    from world.naming import write_name_registry

    summary = json.loads((world / "world_summary.json").read_text())
    names = summary["names"]
    names["cities"] = {"C1": "Steinhav", "s1": "Varghav"}
    names["languages"] = {"C1": "vahlen"}
    names["etymology"] = {"cities": {
        "C1": {"name": "Steinhav", "stem": "Steinhav", "kind": "city", "lang": "vahlen",
               "gloss": "open sea of the stone",
               "roots": [{"form": "Stein", "meaning": "stone"}, {"form": "Hav", "meaning": "the open sea"}]},
        "s1": {"name": "Varghav", "stem": "Varghav", "kind": "city", "lang": "vahlen",
               "gloss": "open sea of the wolf",
               "roots": [{"form": "Varg", "meaning": "wolf"}, {"form": "Hav", "meaning": "the open sea"}]},
    }}
    summary["name_registry"] = write_name_registry(str(world), names, 20260830)
    atomic_write_json(str(world / "world_summary.json"), summary)


def _seed_author_choice(world, entity_id="cities:s1", name="Eastmere"):
    from world.manifest import atomic_write_json
    from world.naming import choose_name, write_name_registry

    choose_name(str(world), entity_id, name, locked=True)
    summary = json.loads((world / "world_summary.json").read_text())
    summary["names"]["cities"]["s1"] = name
    summary["name_registry"] = write_name_registry(str(world), summary["names"], 20260830)
    atomic_write_json(str(world / "world_summary.json"), summary)


def test_bulk_rename_preview_applies_to_map_and_keeps_an_author_chosen_name(atlas_page):
    page = atlas_page.page
    world = atlas_page.server.data_root / "worlds" / WORLD_ID
    _seed_vahlen_names(world)
    _seed_author_choice(world)
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "lexicon")

    lexicon = page.locator("[data-lexicon]")
    lexicon.get_by_role("button", name="Add a root").click()
    detail = lexicon.locator(".lexicon-detail")
    detail.locator('[data-lexicon-new="form"]').fill("vora")
    detail.locator('[data-lexicon-new="meaning"]').fill("bright river")
    detail.get_by_role("button", name="Add root", exact=True).click()
    expect(lexicon.locator(".lexicon-status")).to_contain_text("Vora added to Vahlen")

    rename = lexicon.locator('[data-lexicon-action="rename-preview"]')
    expect(rename).to_be_enabled()
    rename.focus()
    with page.expect_response(lambda r: r.url.endswith("/lexicon/rename/preview")
                              and r.request.method == "POST") as previewed:
        page.keyboard.press("Enter")
    assert previewed.value.status == 200
    panel = lexicon.locator("[data-lexicon-rename-panel]")
    expect(panel).to_be_visible()
    group = panel.locator('[data-lexicon-rename-group="city"]')
    expect(group.locator("h4")).to_contain_text("City (2)")
    changed = panel.locator('[data-lexicon-rename-row="cities:C1"]')
    kept = panel.locator('[data-lexicon-rename-row="cities:s1"]')
    expect(changed).to_contain_text("Steinhav")
    expect(changed).to_contain_text("will be renamed")
    expect(kept).to_contain_text("Eastmere")
    expect(kept).to_contain_text("skipped because you chose the name")
    new_name = changed.locator(".lexicon-rename-new").inner_text().strip()
    assert new_name and new_name not in ("Steinhav", "Eastmere")

    apply = panel.locator('[data-lexicon-action="rename-apply"]')
    expect(apply).to_be_enabled()
    apply.focus()
    with page.expect_response(lambda r: r.url.endswith("/lexicon/rename/apply")
                              and r.request.method == "POST") as applied:
        page.keyboard.press("Enter")
    assert applied.value.status == 200
    expect(lexicon.locator(".lexicon-status")).to_contain_text("Renamed 1 name")
    expect(lexicon.locator('[data-lexicon-row="vora"]')).to_be_visible()
    summary = json.loads((world / "world_summary.json").read_text())
    assert summary["names"]["cities"]["C1"] == new_name
    assert summary["names"]["cities"]["s1"] == "Eastmere"
    atlas_page.finish_label_refresh()

    atlas_page.open_workspace("world", "studio")
    atlas_page.wait_for_map_ready()
    for _ in range(14):
        if page.evaluate("""() => {
          const layer = document.getElementById('map-name-layer');
          return Boolean(layer && !layer.classList.contains('hidden')
            && Number(layer.dataset.zoom) >= 2
            && layer.querySelector('g.map-name[data-name="place:C1"]'));
        }"""):
            break
        page.locator("#btn-zoom-in").click()
        page.wait_for_timeout(250)
    page.wait_for_function("""() => {
      const layer = document.getElementById('map-name-layer');
      return Boolean(layer && !layer.classList.contains('hidden')
        && Number(layer.dataset.zoom) >= 2
        && layer.querySelector('g.map-name[data-name="place:C1"]'));
    }""", timeout=30_000)
    expect(page.locator('#map-name-layer g.map-name[data-name="place:C1"]')).to_contain_text(new_name)
    expect(page.locator('#map-name-layer g.map-name[data-name="place:s1"]')).to_contain_text("Eastmere")


@pytest.mark.viewports("minimum", reason="the German rename preview must fit 960x640")
def test_bulk_rename_preview_reads_whole_in_german_at_960(atlas_page):
    page = atlas_page.page
    world = atlas_page.server.data_root / "worlds" / WORLD_ID
    _seed_vahlen_names(world)
    _seed_author_choice(world)
    page.evaluate("atlasAppSettings.set({appearance: {language: 'de'}})")
    atlas_page.reload()
    page.wait_for_function("document.documentElement.lang === 'de'")
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "lexicon")
    lexicon = page.locator("[data-lexicon]")
    button = lexicon.locator('[data-lexicon-action="rename-preview"]')
    expect(button).to_contain_text("Erzeugte Namen mit dieser Sprache umbenennen")
    button.click()
    panel = lexicon.locator("[data-lexicon-rename-panel]")
    expect(panel).to_be_visible()
    expect(panel).to_contain_text("übersprungen, weil du den Namen gewählt hast")
    assert page.locator("#dossier-content").evaluate(
        "el => el.scrollWidth <= el.clientWidth + 1")
    clipped = [row for row in scan(page) if "lexicon-rename" in row["selector"]]
    assert not clipped, format_rows(clipped)


def test_the_lexicon_shows_a_roots_names_changes_its_meaning_and_respells_it(atlas_page, tmp_path):
    page = atlas_page.page
    world = atlas_page.server.data_root / "worlds" / WORLD_ID
    _seed_vahlen_names(world)
    atlas_page.open_fixture_world()
    atlas_page.open_workspace("write", "dossier")
    open_compendium_section(page, "lexicon")

    lexicon = page.locator("[data-lexicon]")
    expect(lexicon.get_by_role("heading", name="Lexicon")).to_be_visible()
    expect(lexicon.locator("[data-lexicon-family]")).to_contain_text("Vahlen")
    hav = lexicon.locator('[data-lexicon-row="hav"]')
    expect(hav).to_contain_text("the open sea")
    expect(hav).to_contain_text("2 names: Steinhav, Varghav")
    # Search reads roots, meanings and names.
    lexicon.locator("[data-lexicon-search]").fill("varghav")
    expect(lexicon.locator(".lexicon-row")).to_have_count(2)   # Varg and Hav
    lexicon.locator("[data-lexicon-search]").fill("")

    lexicon.get_by_role("button", name="Hav, the open sea").click()
    detail = lexicon.locator(".lexicon-detail")
    expect(detail.get_by_role("heading", name="Hav")).to_be_visible()
    expect(detail.get_by_role("button", name="Varghav")).to_be_visible()

    # A meaning is metadata: saved at once, no name changes.
    detail.locator('[data-lexicon-field="meaning"]').fill("the grey sea")
    detail.get_by_role("button", name="Save", exact=True).click()
    expect(lexicon.locator('[data-lexicon-row="hav"]')).to_contain_text("the grey sea")
    expect(lexicon.locator('[data-lexicon-row="hav"]')).to_contain_text("meaning changed")
    # The names built on it follow (naming.follow_root_meanings).
    expect(lexicon.locator(".lexicon-status")).to_contain_text(
        "Hav means “the grey sea” now, and so do the 2 names built on it.")

    # A respelling is previewed name by name, then applied.
    detail = lexicon.locator(".lexicon-detail")
    detail.locator('[data-lexicon-field="form"]').fill("haf")
    detail.get_by_role("button", name="Preview renames").click()
    preview = lexicon.locator(".lexicon-preview")
    expect(preview).to_contain_text("Steinhaf")
    expect(preview).to_contain_text("Varghaf")
    lexicon.screenshot(path=str(tmp_path / "lexicon.png"))
    lexicon.get_by_role("button", name="Respell and rename 2 names").click()
    expect(lexicon.locator(".lexicon-status")).to_contain_text("Hav is spelled Haf now; 2 names renamed.")
    expect(lexicon.locator('[data-lexicon-row="hav"]')).to_contain_text("was hav")
    expect(lexicon.locator('[data-lexicon-row="hav"]')).to_contain_text("2 names: Steinhaf, Varghaf")

    choices = json.loads((world / "name_choices.json").read_text())["entities"]
    assert choices["cities:C1"]["selected"] == "Steinhaf"
    # A respelled generated name keeps following its roots (fc1f25f9f): the
    # choice locks the spelling, not a meaning; the registry reads the
    # meaning from the roots, so it says "the grey sea" now.
    assert choices["cities:C1"].get("respelled_generated") is True
    assert "meaning" not in choices["cities:C1"]
    stored = json.loads((world / "lexicon.json").read_text())["families"]["vahlen"]["roots"]["hav"]
    assert stored["form"] == "haf" and stored["meaning"] == "the grey sea"

    # The saved respelling starts an atlas lettering redraw and reloads
    # the open world when it finishes. Follow the new name after that reload.
    atlas_page.finish_label_refresh()
    record = next(row for row in json.loads((world / "name_registry.json").read_text())["records"]
                  if row["id"] == "cities:C1")
    assert record["gloss"] == "grey sea of the stone"
    assert record["meaning_source"] == "generated"

    # A name opens its place.
    detail = lexicon.locator(".lexicon-detail")
    detail.get_by_role("button", name="Steinhaf").click()
    expect(page.locator("#dossier-content")).to_contain_text("Steinhaf")

    # The export is a file the panel links to.
    open_compendium_section(page, "lexicon")
    with page.expect_download() as download:
        page.locator('[data-lexicon-export="csv"]').click()
    assert download.value.suggested_filename.endswith("_lexicon.csv")
    text = open(download.value.path(), encoding="utf-8").read()
    assert "haf" in text and "the grey sea" in text
