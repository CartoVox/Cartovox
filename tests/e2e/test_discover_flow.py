"""Discover: open the shelf, filter it, open a world and build it."""
import json
from pathlib import Path

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

ROOT = Path(__file__).resolve().parents[2]
CATALOGUE = json.loads((ROOT / "web/assets/discover/catalogue.json").read_text(encoding="utf-8"))


def fits(page, selector):
    return page.locator(selector).evaluate("el => el.scrollWidth <= el.clientWidth + 1")


def test_discover_filters_opens_a_world_and_starts_its_build(atlas_page, tmp_path):
    page = atlas_page.page
    worlds = CATALOGUE["worlds"]
    page.locator("#discover-open").click()
    expect(page.locator("#tab-discover")).to_be_visible()
    expect(page.locator("#discover-open")).to_have_attribute("aria-current", "page")
    # Search and shelves come first; featured picks sit after the results.
    order = page.evaluate("""() => ['discover-search','discover-shelf','discover-tags','discover-grid','discover-featured']
      .map(id => document.getElementById(id).getBoundingClientRect().top)""")
    assert order == sorted(order)
    expect(page.locator("#discover-more-filters")).to_be_visible()
    expect(page.locator("#discover-reset")).to_be_visible()
    cards = page.locator("#discover-grid .discover-card")
    expect(cards).to_have_count(len(worlds))
    expect(cards.first).to_contain_text("Builds locally")
    expect(cards.first).to_contain_text("Creates a new project")
    assert fits(page, "#tab-discover")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    page.wait_for_function("[...document.querySelectorAll('#discover-grid img')].slice(0, 4)"
                           ".every(image => image.complete && image.naturalWidth > 0)")
    page.screenshot(path=str(tmp_path / "discover.png"))

    # Two tags narrow to worlds with both; a rarity narrows again.
    page.locator('[data-discover-tag="ice"]').click()
    expect(page.locator('[data-discover-tag="ice"]')).to_have_attribute("aria-pressed", "true")
    icy = [row for row in worlds if "ice" in row["tags"]]
    expect(cards).to_have_count(len(icy))
    rarity = icy[0]["rarity"]
    page.locator("#discover-rarity").select_option(rarity)
    chosen = [row for row in icy if row["rarity"] == rarity]
    expect(cards).to_have_count(len(chosen))

    # The card is a button: the keyboard opens it.
    first = cards.first
    first.focus()
    page.keyboard.press("Enter")
    dialog = page.locator("#discover-detail")
    expect(dialog).to_be_visible()
    expect(page.locator("#discover-detail-title")).to_have_text(chosen[0]["name"])
    expect(page.locator("#discover-detail-facts")).to_contain_text("Creates a new project")
    expect(page.locator("#discover-detail-facts")).to_contain_text("On this computer")
    page.wait_for_function("document.querySelector('#discover-detail-plate').complete"
                           " && document.querySelector('#discover-detail-plate').naturalWidth > 0")
    assert fits(page, "#discover-detail")
    page.screenshot(path=str(tmp_path / "discover-world.png"))
    page.keyboard.press("Escape")
    expect(dialog).not_to_be_visible()
    expect(first).to_be_focused()

    # Build: the server's job is stubbed, the generation window is real.
    started = []

    def build(route):
        started.append(json.loads(route.request.post_data))
        route.fulfill(json={"status": "started", "world_id": "discover-stub",
                            "seed": chosen[0]["recipe"]["seed"], "name": chosen[0]["name"]})

    page.route("**/api/discover/build", build)
    page.route("**/api/generate/status?world_id=discover-stub*", lambda route: route.fulfill(
        json={"status": "running", "world_id": "discover-stub", "progress": 4,
              "current_step": "Shaping the plates", "elapsed": 1, "kind": "generation"}))
    first.click()
    page.locator("#discover-build").click()
    expect(page.locator("#generation-modal")).to_be_visible(timeout=15000)
    assert started == [{"id": chosen[0]["id"]}]
    expect(dialog).not_to_be_visible()


def test_use_discover_shelves_with_and_without_an_open_world(atlas_page):
    page = atlas_page.page
    page.locator("#discover-open").click()
    shelves = page.get_by_role("tablist", name="Discover shelves")

    def choose(kind):
        shelves.locator(f'[data-discover-shelf="{kind}"]').click()

    # Themes and map looks live in Settings and Map appearance, not on a
    # shelf of their own. Every shelf is a tab in sight.
    expect(shelves.get_by_role("tab")).to_have_count(10)
    offered = shelves.get_by_role("tab").evaluate_all("tabs => tabs.map(tab => tab.dataset.discoverShelf)")
    assert offered == ["world", "region", "disc", "flat", "city", "dungeon", "ship", "scene", "tabletop", "style"]
    # Each tab names its shelf with the count in its badge, read as one name.
    expect(shelves.get_by_role("tab", selected=True)).to_have_accessible_name(f"Worlds, {len(CATALOGUE['worlds'])}")
    for kind in offered[1:]:
        expect(shelves.locator(f'[data-discover-shelf="{kind}"] .discover-shelf-count')).to_have_text(
            str(sum(row["kind"] == kind for row in CATALOGUE["entries"])))
    # Kind and Rarity say what each group of filters below the shelves picks.
    expect(page.locator("#discover .discover-filter-label")).to_have_text("Kind")
    assert page.locator(".discover-filters").evaluate('''row => {
        const reset = row.querySelector('#discover-reset').getBoundingClientRect();
        const more = row.querySelector('#discover-more-filters').getBoundingClientRect();
        return reset.top < more.bottom && more.top < reset.bottom;
    }''')
    # The arrow keys move along the shelves and show each one.
    shelves.get_by_role("tab", selected=True).focus()
    page.keyboard.press("ArrowRight")
    expect(shelves.locator('[data-discover-shelf="region"]')).to_be_focused()
    expect(shelves.locator('[data-discover-shelf="region"]')).to_have_attribute("aria-selected", "true")
    page.keyboard.press("End")
    expect(shelves.locator('[data-discover-shelf="style"]')).to_be_focused()
    for kind in offered[1:]:
        choose(kind)
        expect(page.locator("#discover-grid .discover-card")).to_have_count(
            sum(row["kind"] == kind for row in CATALOGUE["entries"]))
        outcome = page.locator("#discover-grid .discover-card-outcome").first
        if kind in {"region", "disc", "flat"}:
            expect(outcome).to_contain_text("about" if kind != "flat" else "About")
        if kind == "city":
            expect(outcome).to_contain_text("Builds a local draft")
        if kind in {"scene", "tabletop"}:
            expect(outcome).to_contain_text("Adds a scene")
    choose("scene")
    page.get_by_role("button", name="Open the Library").first.click()
    atlas_page.open_fixture_world()
    page.locator("#discover-open").click()
    choose("style")
    original = page.locator('[data-discover-use="style-juniper-ledger"]')
    card = original.locator("xpath=ancestor::li[1]")
    with page.expect_download() as download:
        card.get_by_role("link", name="Download style pack").click()
    assert download.value.suggested_filename == "style-juniper-ledger.cvxstyle"
    original.click()
    expect(page.locator("#style-packs-preview")).to_contain_text("Juniper Ledger")
    page.keyboard.press("Escape")
    page.locator('[data-discover-use="style-portolan"]').click()
    expect(page.locator("#style-packs-preview")).to_be_visible()
    page.keyboard.press("Escape")
    choose("city")
    page.locator('[data-discover-use="willow-ford"]').click()
    frame = page.frame_locator('iframe[src*="city-builder.html"]')
    expect(frame.locator("#city-name")).to_have_value("Willow Ford")
    expect(frame.locator("#city-status")).to_contain_text("Planned", timeout=90_000)


def test_featured_collections_and_search_work_across_shelves(atlas_page):
    page = atlas_page.page
    page.locator("#discover-open").click()
    expect(page.locator("[data-discover-pick]")).to_have_count(3)
    # Featured picks say what they are; collections how much they hold,
    # each with a picture of its own.
    expect(page.locator("#discover-featured .discover-pick-meta")).to_have_count(3)
    pirate = page.locator('[data-discover-collection="pirate"]')
    expect(pirate.locator(".discover-pick-meta")).to_have_text("5 items")
    covers = page.locator("#discover-collections img").evaluate_all("images => images.map(image => image.src)")
    assert len(covers) == len(set(covers)) == 4
    shapes = page.locator('[data-discover-collection="new-worlds"]')
    expect(shapes.locator(".discover-pick-name")).to_have_text("World shapes and Deep Time")
    expect(shapes.locator("img")).to_have_attribute("src", "assets/discover/six-straits/globe.webp")
    shapes.click()
    expect(page.locator("#discover-selection-title")).to_have_text("World shapes and Deep Time")
    expect(page.locator("#discover-grid .discover-card")).to_have_count(8)
    expect(page.locator('[data-discover-open="after-the-rift"]')).to_be_visible()
    page.get_by_role("button", name="Back to shelf").click()
    pirate.focus()
    page.keyboard.press("Enter")
    expect(page.locator("#discover-selection-title")).to_be_focused()
    expect(page.locator("#discover-grid .discover-card")).to_have_count(5)
    expect(page.locator('#discover-grid [data-discover-use="the-harbour-watch"]')).to_be_visible()
    page.get_by_role("button", name="Back to shelf").click()
    expect(pirate).to_be_focused()
    search = page.get_by_role("searchbox", name="Search all shelves")
    search.fill("doughnut")
    expect(page.locator("#discover-featured")).to_be_hidden()
    expect(page.locator("#discover-collections")).to_be_hidden()
    expect(page.locator('#discover-grid [data-discover-use="inward-sea"]')).to_be_visible()
    expect(page.locator('#discover-grid [data-discover-use="the-hollow-crown"]')).to_be_visible()
    search.fill("BRASS dowry")
    expect(page.locator("#discover-grid .discover-card")).to_have_count(1)
    expect(page.locator('#discover-grid [data-discover-use="the-brass-dowry"]')).to_be_visible()
    search.fill("no such recipe xyz")
    expect(page.locator("#discover-status")).to_have_text("Matches (0)")
    search.fill("")
    expect(page.locator("#discover-featured")).to_be_visible()
    expect(page.locator("#discover-grid .discover-card")).to_have_count(len(CATALOGUE["worlds"]))
    shelves = page.get_by_role("tablist", name="Discover shelves")
    search.fill("brass")
    # A search reads across shelves, so no shelf is chosen while it shows.
    expect(shelves.get_by_role("tab", selected=True)).to_have_count(0)
    search.fill("")
    shelves.locator('[data-discover-shelf="style"]').click()
    portolan = page.locator('[data-discover-use="style-portolan"]').locator("xpath=ancestor::li[1]")
    page.evaluate("atlasAppSettings.set({appearance:{language:'de'}})")
    # The tablist's own name changes language too, so it is found by id.
    expect(page.locator("#discover-shelf")).to_have_attribute("aria-label", "Regale in Entdecken")
    styles = sum(row["kind"] == "style" for row in CATALOGUE["entries"])
    expect(page.locator('#discover-shelf [role="tab"][aria-selected="true"]')).to_have_accessible_name(f"Stilpakete, {styles}")
    expect(portolan.locator("strong")).to_have_text("Portolankarte")
    expect(pirate.locator(".discover-pick-name")).to_have_text("Eine Piratenkampagne")
    expect(pirate.locator(".discover-pick-meta")).to_have_text("5 Einträge")
    assert fits(page, "#tab-discover")


def test_export_world_submission_with_consent_and_credit(atlas_page, tmp_path):
    from world.discover_share import unpack
    page = atlas_page.page
    card = page.locator('#archive-grid .world-card').first
    card.locator('[data-card-more]').click()
    card.locator('[data-share-world]').click()
    dialog = page.locator('#discover-share')
    expect(dialog).to_be_visible()
    dialog.get_by_label("Title", exact=True).fill("The Test Sea")
    dialog.get_by_label("Pitch", exact=True).fill("Ports around an inland sea.")
    dialog.get_by_label("What makes it special?").fill("The sheltered northern coast.")
    dialog.get_by_label("Credit name (optional)").fill("Finch")
    dialog.get_by_text("Preview file contents").click()
    expect(dialog.locator("figure")).to_have_count(4)
    expect(dialog.get_by_role("button", name="Save .cvxshare file")).to_be_disabled()
    dialog.get_by_role("checkbox").check()
    with page.expect_download() as download:
        dialog.get_by_role("button", name="Save .cvxshare file").click()
    path = tmp_path / "test.cvxshare"
    download.value.save_as(path)
    submitted, pictures = unpack(path.read_bytes())
    assert submitted["title"] == "The Test Sea" and submitted["credit"] == "Finch"
    assert submitted["consent"] and len(pictures) == 4
    dialog.get_by_role("button", name="Close Share to Discover").click()
    def curated(route):
        response = route.fetch()
        catalogue = response.json()
        catalogue["worlds"][0]["credit"] = submitted["credit"]
        route.fulfill(response=response, json=catalogue)
    page.route("**/api/discover", curated)
    page.locator("#discover-open").click()
    expect(page.locator("#discover-grid .discover-card").first.get_by_text("Shared by Finch")).to_be_visible()


def test_open_a_friends_scene_from_library_and_discover(atlas_page, tmp_path):
    from world import discover_share
    from test_discover_share import pictures, record
    path = tmp_path / "salt-road.cvxshare"
    path.write_bytes(discover_share.pack(record("scene"), pictures()))
    page = atlas_page.page
    opener = page.get_by_role("button", name="Open a shared file")
    opener.click()
    dialog = page.get_by_role("dialog", name="Open a shared file")
    dialog.locator('input[type=file]').set_input_files(path)
    expect(dialog.get_by_text("Shared by Rook. This file is not from CartoVox.")).to_be_visible()
    expect(dialog.locator("img")).to_have_count(4)
    expect(dialog.locator("select")).not_to_be_visible()
    page.keyboard.press("Escape")
    expect(opener).to_be_focused()
    page.locator("#discover-open").click()
    opener.click()
    dialog.locator('input[type=file]').set_input_files(path)
    expect(dialog.get_by_role("heading", name="The Salt Road")).to_be_visible()
    dialog.get_by_role("button", name="Open locally").click()
    expect(page.locator('iframe[src*="scene-studio.html?scene=scene_"]')).to_be_visible(timeout=15000)


@pytest.mark.viewports("desktop", "minimum", reason="The downloaded card and the compact action row")
def test_discover_remembers_the_download_and_tracks_the_applied_style(atlas_page, tmp_path):
    page = atlas_page.page

    def styles():
        atlas_page.open_fixture_world()
        page.locator("#discover-open").click()
        page.locator('[data-discover-shelf="style"]').click()

    styles()
    use = page.locator('[data-discover-use="style-juniper-ledger"]')
    card = use.locator("xpath=ancestor::li[1]")
    other = page.locator('[data-discover-use="style-sounding-bell"]').locator("xpath=ancestor::li[1]")
    link = card.get_by_role("link", name="Download style pack")
    link.scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path / "before.png"))
    with page.expect_download() as download:
        link.click()
    filename = "style-juniper-ledger.cvxstyle"
    assert download.value.suggested_filename == filename
    assert download.value.path().read_bytes() == (ROOT / "web/assets/discover/style-juniper-ledger" / filename).read_bytes()
    expect(card).to_contain_text("Downloaded ·")
    expect(card.get_by_role("button", name="Show file")).to_have_count(0)
    expect(card.get_by_role("link", name="Download again")).to_be_visible()
    expect(other).not_to_contain_text("Downloaded")
    atlas_page.reload()
    styles()
    expect(card).to_contain_text("Downloaded")
    with page.expect_download() as repeat:
        card.get_by_role("link", name="Download again").click()
    assert repeat.value.suggested_filename == filename
    use.click()
    expect(page.locator("#style-packs-preview")).to_contain_text("Juniper Ledger")
    expect(card).not_to_contain_text("In use on this world")
    page.locator('[data-style-action="apply"]').click()
    expect(card).to_contain_text("In use on this world")
    page.keyboard.press("Escape")
    use.scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path / "after.png"))

    # The browser cannot know a path. Exercise the desktop-only control
    # with the same id-only notification the native file check sends.
    page.evaluate("""() => {
      window.pywebview = {api: {reveal_discover_download(id) {
        window.shownPack = id;
        return {ok: true};
      }}};
      window.dispatchEvent(new CustomEvent('cartovox:discover-downloaded', {
        detail: {id: 'style-juniper-ledger', at: Date.now() / 1000, saved: true}
      }));
    }""")
    card.get_by_role("button", name="Show file").click()
    assert page.evaluate("window.shownPack") == "style-juniper-ledger"
    _check_style_controls(atlas_page)
    page.screenshot(path=str(tmp_path / "native.png"))
    for language in ("de", "fr", "es", "pt", "pl", "en"):
        page.evaluate("language => atlasAppSettings.set({appearance:{language}})", language)
        translations = json.loads((ROOT / f"web/locales/{language}.json").read_text(encoding="utf-8"))["messages"]
        expect(card).to_contain_text(translations["Download again"])
        expect(card).to_contain_text(translations["In use on this world"])
        if language != "en":
            _check_style_controls(atlas_page)
    atlas_page.reload()
    styles()
    expect(card).to_contain_text("In use on this world")
    use.click()
    page.locator("#style-packs-undo").click()
    expect(card).not_to_contain_text("In use on this world")
    expect(card).to_contain_text("Downloaded")


def _check_style_controls(atlas_page):
    from test_every_control_explains_itself import TipSweep
    from test_no_clipped_text import Sweep

    tips = TipSweep(atlas_page, "discover")
    tips.scan("discover")
    assert not (tips.controls or tips.flagged or tips.unreached), (tips.controls, tips.flagged, tips.unreached)
    words = Sweep(atlas_page, "discover")
    words.scan("discover", ".discover-style-status span")
    assert not words.rows, words.rows
