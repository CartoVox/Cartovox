"""The Species & varieties map: filters, search and a key beside the map.

Delta V2 tester: "Not sure if the species map is working correctly - theres
no filters and not to sure what each color corresponds to." In the map-first
shell the key was folded into a 28px scale line, which cut off the species
picker and every word about the colours. This opens the map, narrows it to
one group, searches "saffron", shows it with Enter, and reads the key.
"""

import numpy as np
import pytest
from e2e.browser_helpers import open_species_details
from playwright.sync_api import expect


pytestmark = pytest.mark.e2e

LIVESTOCK = {"cattle", "sheep", "goat", "pig", "chicken", "duck", "horse", "donkey",
             "camel", "yak", "llama", "alpaca", "reindeer", "water_buffalo"}


def _give_the_fixture_its_habitat_fields(world_dir):
    """The browser fixture saves no canopy or soil, so the Species map is
    unavailable on it; a generated world always has them."""
    archive = world_dir / "world_data.npz"
    with np.load(archive) as data:
        fields = {name: np.asarray(data[name]) for name in data.files}
    shape = fields["elevation"].shape
    fields.setdefault("canopy", np.full(shape, 0.4, np.float32))
    fields.setdefault("soil_fertility", np.full(shape, 0.6, np.float32))
    fields.setdefault("soil_drainage", np.full(shape, 0.6, np.float32))
    np.savez_compressed(archive, **fields)
    return archive.read_bytes()


def _map_shows(page, species):
    page.wait_for_function("""(species) => {
      const img = document.querySelector('#active-map-img');
      return img.src.includes('view=species_ranges')
        && new URL(img.src).searchParams.get('species') === species
        && img.complete && img.naturalWidth > 0;
    }""", arg=species)


def _open_species_map(atlas_page):
    page = atlas_page.page
    _give_the_fixture_its_habitat_fields(atlas_page.server.world_dir)
    atlas_page.open_fixture_world()
    atlas_page.open_map_library()
    atlas_page.select_map_group("life_society")
    page.locator('[data-layer="species_ranges"]').click()
    _map_shows(page, "cattle")
    legend = page.locator("#map-layer-legend")
    open_species_details(legend)
    return legend


def test_species_map_filters_by_group_finds_saffron_and_explains_its_colours(atlas_page):
    page = atlas_page.page
    before = _give_the_fixture_its_habitat_fields(atlas_page.server.world_dir)
    atlas_page.open_fixture_world()
    button = page.locator('[data-layer="species_ranges"]')
    if not button.is_visible():
        atlas_page.open_map_library()
        atlas_page.select_map_group('life_society')
    button.click()
    _map_shows(page, "cattle")

    legend = page.locator("#map-layer-legend")
    search = legend.locator('[data-map-parameter-search="species"]')
    picker = legend.locator('select[data-map-parameter="species"]')
    search.wait_for(state="visible")
    assert picker.is_visible()
    # The key is beside the map, not only burned into a download.
    key = legend.locator(".map-species-key")
    assert key.is_visible()
    open_species_details(legend)
    key_text = key.inner_text()
    for words in ("Cannot live", "Marginal", "Thrives", "Ideal", "Plain relief"):
        assert words in key_text, words
    assert "Grazers of open grassland" in legend.locator(".map-species-card").inner_text()

    # One group: the picker lists livestock only, and the map keeps cattle.
    legend.locator('[data-map-parameter-group="species"][value="livestock"]').check()
    values = set(picker.locator("option").evaluate_all("nodes => nodes.map(node => node.value)"))
    assert values and values <= LIVESTOCK, values - LIVESTOCK
    assert "cattle" in values and "saffron" not in values

    # Searching reaches past the group only once the group is All again.
    legend.locator('[data-map-parameter-group="species"][value=""]').check()
    search.click()
    page.keyboard.type("saffron")
    count = legend.locator(".map-browse-count")
    assert "1 of" in count.inner_text() and "Enter shows Saffron" in count.inner_text()
    # Typing kept the keyboard in the search while the key redrew itself.
    assert page.evaluate("document.activeElement?.dataset?.mapParameterSearch") == "species"
    assert page.evaluate("document.activeElement.value") == "saffron"
    page.keyboard.press("Enter")
    _map_shows(page, "saffron")
    card = legend.locator(".map-species-card")
    card.get_by_text("Saffron", exact=True).wait_for()
    open_species_details(legend)
    card_text = card.inner_text()
    assert "Crops" in card_text and "dry-summer uplands" in card_text
    assert "altitude" in card_text.lower() and "spice" in card_text
    assert key.is_visible() and "Ideal" in key.inner_text()
    # Docking the library narrows the map, while the readout stays at the
    # foot of the full workspace. Keep the key inside both of its hosts.
    box = legend.bounding_box()
    for selector in ("#map-dock-readout", "#tab-studio .map-panel"):
        host = page.locator(selector).bounding_box()
        assert box["x"] >= host["x"] - 1
        assert box["x"] + box["width"] <= host["x"] + host["width"] + 1
        assert box["y"] >= host["y"] - 1
        assert box["y"] + box["height"] <= host["y"] + host["height"] + 1
    # Nothing about choosing a species writes to the saved world.
    assert (atlas_page.server.world_dir / "world_data.npz").read_bytes() == before


@pytest.mark.viewports("desktop", reason="authoring and saving one real species is enough")
def test_a_new_species_keeps_its_preset_and_saves_the_changed_habitat(atlas_page):
    page = atlas_page.page
    legend = _open_species_map(atlas_page)
    legend.get_by_role("button", name="Add species", exact=True).click()
    modal = page.get_by_role("dialog", name="New species")
    preset = modal.get_by_label("Habitat preset")
    submit = modal.get_by_role("button", name="Add species", exact=True)
    expect(preset).to_be_focused()
    expect(submit).to_be_disabled()
    preset.select_option("wetland")
    expect(preset).to_have_value("wetland")
    expect(submit).to_be_enabled()
    modal.get_by_label("Name", exact=True).fill("Dusk egret")
    kind = modal.locator('select[name="kind"]')
    kind.select_option("animal")

    modal.get_by_text("Relationships", exact=True).click()
    modal.get_by_role("button", name="Add relationship").click()
    target = modal.locator('[name="target-0"]')
    assert target.evaluate("""node => {
      const labels = [...node.options].slice(1).map(option => option.text);
      const collator = new Intl.Collator(document.documentElement.lang || undefined);
      return labels.length > 100 && labels.slice(1).every((label, i) => collator.compare(labels[i], label) <= 0);
    }""")
    target.select_option("cattle")
    remove = modal.get_by_role("button", name="Remove relationship")
    field_box, remove_box = target.bounding_box(), remove.bounding_box()
    assert abs(field_box["y"] + field_box["height"] - remove_box["y"] - remove_box["height"]) <= 2
    remove.click()
    expect(target).to_have_count(0)

    preset.select_option("forest")
    expect(preset).to_have_value("forest")
    expect(modal.get_by_label("Name", exact=True)).to_have_value("Dusk egret")
    expect(kind).to_have_value("animal")
    with page.expect_response(lambda reply: reply.url.endswith("/wildlife")
                              and reply.request.method == "PATCH") as save:
        submit.click()
    assert save.value.ok
    species = next(row for row in save.value.json()["species"] if row["name"] == "Dusk egret")
    assert species["envelope"] == {"canopy": [0.55, None]}
    _map_shows(page, species["id"])
    legend.get_by_role("button", name="Edit species", exact=True).click()
    modal = page.get_by_role("dialog", name="Edit species")
    expect(modal.get_by_role("button", name="Save species", exact=True)).to_be_enabled()
    close = modal.get_by_role("button", name="Close species editor", exact=True)
    expect(close).to_be_enabled()
    close.click()
    legend.locator('[data-wildlife-action="rules"]').click()
    modal = page.get_by_role("dialog", name="Ecosystem realism")
    expect(modal.get_by_role("button", name="Apply", exact=True)).to_be_enabled()


