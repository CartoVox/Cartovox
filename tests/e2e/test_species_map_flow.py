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
    # The key sits beside the map, inside the viewport, not off its edge.
    box = legend.bounding_box()
    viewport = page.locator("#map-viewport").bounding_box()
    assert box["x"] >= viewport["x"] - 1
    assert box["x"] + box["width"] <= viewport["x"] + viewport["width"] + 1
    # Nothing about choosing a species writes to the saved world.
    assert (atlas_page.server.world_dir / "world_data.npz").read_bytes() == before


@pytest.mark.viewports("desktop", reason="native modal stacking is independent of the viewport")
def test_the_ecosystem_explanation_draws_above_its_modal(atlas_page):
    page = atlas_page.page
    legend = _open_species_map(atlas_page)
    legend.locator('[data-wildlife-action="rules"]').click()

    modal = page.locator("#wildlife-editor:modal")
    slider = modal.locator('[name="mode"]')
    expect(slider).to_be_enabled()
    page.evaluate("""() => {
      document.documentElement.setAttribute('data-explanations', 'folded');
      AtlasUiHints.instance.refresh();
    }""")
    mark = modal.locator(".wildlife-ecosystem .hint-mark")
    expect(mark).to_be_visible()
    slider.focus()
    page.keyboard.press("Shift+Tab")
    expect(mark).to_be_focused()
    tip = page.locator("#ui-tip.is-visible")
    expect(tip).to_contain_text("Applies to every species in this world.")
    assert tip.evaluate("""node => {
      const box = node.getBoundingClientRect();
      // The shared tip lets pointer input through. Give it hit testing
      // briefly to determine whether the modal is painted over it.
      node.style.pointerEvents = 'auto';
      try {
        return node.contains(document.elementFromPoint(
          box.left + box.width / 2, box.top + box.height / 2));
      } finally {
        node.style.removeProperty('pointer-events');
      }
    }""")
    page.keyboard.press("Escape")
    expect(tip).to_have_count(0)


@pytest.mark.viewports("desktop", reason="the instrument palette is shared across viewports")
def test_species_actions_have_readable_contrast_in_the_day_themes(atlas_page):
    page = atlas_page.page
    legend = _open_species_map(atlas_page)
    actions = legend.locator("[data-wildlife-action]")
    expect(actions).to_have_count(3)

    for theme in ("atlas-light", "parchment-light", "sage-observatory"):
        page.evaluate("theme => atlasAppSettings.set({appearance: {theme}})", theme)
        expect(page.locator("html")).to_have_attribute("data-app-theme", theme)
        ratios = actions.evaluate_all(r"""buttons => {
          const rgba = color => color.match(/[\d.]+/g).map(Number);
          const luminance = rgb => rgb.map(value => value / 255)
            .map(value => value <= .04045 ? value / 12.92 : ((value + .055) / 1.055) ** 2.4)
            .reduce((sum, value, index) => sum + value * [.2126, .7152, .0722][index], 0);
          const legend = buttons[0].closest('#map-layer-legend');
          const [red, green, blue, alpha = 1] = rgba(getComputedStyle(legend).backgroundColor);
          // A white map beneath the translucent instrument is the brightest case.
          const background = luminance([red, green, blue].map(value => value * alpha + 255 * (1 - alpha)));
          return buttons.map(button => {
            const foreground = luminance(rgba(getComputedStyle(button).color).slice(0, 3));
            return (Math.max(foreground, background) + .05) / (Math.min(foreground, background) + .05);
          });
        }""")
        assert min(ratios) >= 4.5, (theme, ratios)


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
    expect(modal.get_by_role("button", name="Close", exact=True)).to_be_enabled()
    modal.get_by_role("button", name="Close", exact=True).click()
    legend.locator('[data-wildlife-action="rules"]').click()
    modal = page.get_by_role("dialog", name="Ecosystem realism")
    expect(modal.get_by_role("button", name="Apply", exact=True)).to_be_enabled()


@pytest.mark.viewports("desktop", reason="exercise a desktop and a compact drawer in one journey")
def test_species_search_keeps_the_active_result_readable_alongside_the_key(atlas_page):
    page = atlas_page.page
    _give_the_fixture_its_habitat_fields(atlas_page.server.world_dir)
    atlas_page.open_fixture_world()
    atlas_page.set_theme("light")
    page.set_viewport_size({"width": 1440, "height": 900})
    drawer = atlas_page.open_map_library()
    search = drawer.get_by_role("searchbox", name="Search map layers")
    expect(search).to_be_enabled()
    page.wait_for_function("() => state.mapCatalog.some(row => row.id === 'species_ranges' && row.available)")
    search.fill("Species & varieties")
    expect(drawer.locator('[data-layer="species_ranges"]')).to_be_visible()
    search.press("Enter")
    _map_shows(page, "cattle")

    row = drawer.locator('[data-layer="species_ranges"].active')
    description = row.locator(".layer-line")
    expect(description).to_contain_text("creature would thrive")
    for width, height in ((1440, 900), (1024, 768)):
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_function("""() => {
          const drawer = document.getElementById('generated-map-library');
          const legend = document.getElementById('map-layer-legend');
          const row = drawer.querySelector('[data-layer="species_ranges"].active');
          if (!row || !drawer.getClientRects().length || !legend.getClientRects().length) return false;
          const drawerBox = drawer.getBoundingClientRect();
          const keyBox = legend.getBoundingClientRect();
          const separate = drawerBox.bottom <= keyBox.top || drawerBox.right <= keyBox.left
            || keyBox.right <= drawerBox.left || keyBox.bottom <= drawerBox.top;
          const line = row.querySelector('.layer-line');
          const range = document.createRange();
          range.selectNodeContents(line);
          return separate && [...range.getClientRects()].every(rect => row.contains(
            document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2)));
        }""", timeout=10_000)
