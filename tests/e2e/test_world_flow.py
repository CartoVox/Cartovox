"""Release-blocking saved-world journeys in desktop and compact layouts."""

from __future__ import annotations

from tests.e2e.map_shell import open_world_export_formats
from e2e.map_shell import show_tasks
import pytest
from playwright.sync_api import expect

from test_sculptor_keeps_view_flow import MIDDLE


pytestmark = pytest.mark.e2e


def test_library_world_and_primary_workspace_routing(atlas_page):
    page = atlas_page.page
    assert page.locator("#workspace-context-label").inner_text() == "Library"
    page.get_by_role(
        "button", name="Open Meridian Test World", exact=True).wait_for(
            state="visible")
    assert "r0001" not in page.locator("#archive-grid").inner_text().casefold()

    atlas_page.open_fixture_world()
    assert page.locator("#active-world-title").inner_text() == "Meridian Test World"
    assert page.locator("#active-world-badge").is_hidden()
    # The version open now is said as a day; its revision id is the
    # eyebrow's data, never words on the page.
    eyebrow = page.locator("#world-dashboard .eyebrow")
    assert eyebrow.get_attribute("data-active-revision") == "r0001"
    assert eyebrow.text_content().strip().startswith("Current version")
    assert "r0001" not in page.locator("body").text_content().casefold()
    page.locator("#active-map-img").wait_for(state="visible")
    page.wait_for_function(
        "document.querySelector('#active-map-img').naturalWidth > 0")
    page.locator("#active-map-img").scroll_into_view_if_needed()
    map_box = page.locator("#active-map-img").bounding_box()
    page.mouse.move(
        map_box["x"] + map_box["width"] * 0.52,
        map_box["y"] + map_box["height"] * 0.45,
    )
    page.wait_for_function("""() => {
      const reading = document.getElementById('map-hover-reading');
      return reading && !reading.hidden && reading.textContent
        && reading.textContent !== '…';
    }""")
    page.wait_for_function("""() => {
      const panel = document.getElementById('world-context-panel')
        .getBoundingClientRect();
      const readout = document.getElementById('map-dock-readout')
        .getBoundingClientRect();
      return panel.right <= readout.left || readout.right <= panel.left
        || panel.bottom <= readout.top || readout.bottom <= panel.top;
    }""")

    atlas_page.open_workspace("write", "dossier")
    page.locator("#dossier-content h1").filter(
        has_text="Meridian Test World").wait_for(state="visible")
    atlas_page.open_tab("chronicle")
    assert page.locator("#chronicle-heading").inner_text() == "Founding Era"

    atlas_page.open_workspace("create", "explorer")
    page.locator("#create-start").wait_for(state="visible")
    assert page.locator("#create-start-choices button").count() >= 1
    atlas_page.open_workspace("home", "archive")
    page.get_by_role(
        "button", name="Open Meridian Test World", exact=True).wait_for(
            state="visible")
    atlas_page.open_workspace("world", "studio")
    assert page.locator("#active-world-title").inner_text() == "Meridian Test World"


def test_map_travel_and_fullscreen_controls(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()

    map_stage = page.locator("#map-container")
    initial_transform = map_stage.evaluate("element => element.style.transform")
    page.get_by_role("button", name="Zoom in", exact=True).click()
    assert map_stage.evaluate("element => element.style.transform") != initial_transform
    # The button resets the turn as well as the zoom now that a world map can
    # be turned on its axis, and its accessible name says both.
    page.get_by_role(
        "button", name="Fit and recentre the world", exact=True).click()
    assert "scale(1)" in map_stage.evaluate(
        "element => element.style.transform")

    show_tasks(page)
    maps_task = page.locator(
        '#world-task-rail button[data-world-task="maps"]')
    maps_task.click()
    assert page.locator("#generated-map-library").is_visible()
    assert maps_task.get_attribute("aria-pressed") == "true"
    maps_task.click()
    assert not page.locator("#generated-map-library").is_visible()
    assert maps_task.get_attribute("aria-pressed") == "false"

    # On the World map Focus is the fullscreen: one dock button, the shell's
    # own toggle kept hidden as the mechanism it clicks.
    assert not page.locator(
        "#map-viewport > .map-hud .map-fullscreen-toggle").is_visible()
    focus = page.locator("#btn-focus-map")
    # Headless Chromium exposes the native API but cannot reliably create a
    # display fullscreen. CartoVox desktop shells use the app's supported
    # fallback path, which is the deterministic contract to exercise here.
    page.evaluate("""
        Object.defineProperty(document, 'fullscreenEnabled', {
          configurable: true, value: false
        })
    """)
    focus.click()
    page.wait_for_function("""
        document.getElementById('map-viewport')
          .classList.contains('map-surface-fallback')
        && document.body.classList.contains('world-map-focused')
    """)
    assert focus.get_attribute("aria-pressed") == "true"
    page.keyboard.press("Escape")
    page.wait_for_function("""
        !document.getElementById('map-viewport')
          .classList.contains('map-surface-fallback')
        && !document.body.classList.contains('world-map-focused')
    """)
    assert focus.get_attribute("aria-pressed") == "false"

    atlas_page.open_fixture_journey_setup()
    start = page.locator("#travel-start")
    start.wait_for(state="visible")
    page.wait_for_function(
        "!document.querySelector('#travel-start').disabled")
    start.select_option("C1")
    page.locator("#travel-end").select_option("s1")
    page.locator("#travel-mode").select_option("foot")
    # Season, objective and party size are folded under Route assumptions,
    # their values written in its summary.
    assumptions = page.locator("#travel-assumptions")
    assert assumptions.get_attribute("open") is None
    assert "party of 4" in page.locator("#travel-assumptions-summary").inner_text()
    assumptions.locator("summary").click()
    page.locator("#travel-season").select_option("annual")
    page.locator("#travel-profile").select_option("balanced")
    # The solver walks the whole saved grid: while it works the button says so
    # and the results it will fill are marked busy; both come back after.
    held = []
    page.route("**/api/worlds/*/travel/route", lambda route: held.append(route))
    solve = page.locator("#travel-solve")
    page.get_by_role("button", name="Calculate journey", exact=True).click()
    page.wait_for_function(
        "() => document.getElementById('travel-solve').getAttribute('aria-busy') === 'true'")
    assert solve.is_disabled()
    assert solve.locator(".busy-spinner").count() == 1
    assert solve.inner_text().strip() == "Calculating…"
    assert page.locator("#travel-results").get_attribute("aria-busy") == "true"
    held[0].fulfill(response=held[0].fetch())
    page.unroute("**/api/worlds/*/travel/route")
    page.locator("#travel-results").get_by_text(
        "Estimated time", exact=True).wait_for(state="visible")
    assert solve.get_attribute("aria-busy") is None
    assert solve.inner_text().strip() == "Calculate journey"
    assert solve.locator(".busy-spinner").count() == 0
    assert page.locator("#travel-results").get_attribute("aria-busy") is None
    assert "Westhaven" in page.locator("#travel-title").inner_text()
    assert "Eastmere" in page.locator("#travel-title").inner_text()
    # The journal travels as a spreadsheet, one row per entry, in degrees.
    # The files wait folded under Export journey (239b2c3a4).
    export = page.locator("#travel-export")
    export.locator("summary").scroll_into_view_if_needed()
    export.locator("summary").click()
    expect(export).to_have_attribute("open", "")
    csv_button = page.get_by_role("button", name="Download the journey (CSV)", exact=True)
    csv_button.scroll_into_view_if_needed()
    with page.expect_download() as pending:
        csv_button.click()
    download = pending.value
    assert download.suggested_filename == "journey-Westhaven-to-Eastmere.csv"
    rows = open(download.path(), encoding="utf-8", newline="").read().split("\r\n")
    assert rows[0].startswith("From,To,Mode") and rows[1].startswith("Westhaven,Eastmere,On foot")
    entries = [row for row in rows[4:] if row]
    assert entries and all(-90 <= float(row.split(",")[4]) <= 90 for row in entries)
    # The route itself travels as GPX: a track and the journal as waypoints.
    import xml.etree.ElementTree as ET
    with page.expect_download() as pending:
        page.get_by_role("button", name="Download the route (GPX)", exact=True).click()
    gpx = pending.value
    assert gpx.suggested_filename == "journey-Westhaven-to-Eastmere.gpx"
    root = ET.parse(gpx.path()).getroot()
    ns = {"g": "http://www.topografix.com/GPX/1/1"}
    track = root.findall("g:trk/g:trkseg/g:trkpt", ns)
    assert len(track) >= 2 and all(-90 <= float(point.get("lat")) <= 90 for point in track)
    names = [waypoint.find("g:name", ns).text for waypoint in root.findall("g:wpt", ns)]
    assert names[0] == "Westhaven" and names[-1] == "Eastmere" and len(names) == len(entries) + 2


def test_export_menu_opens_closes_and_preserves_every_format(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()

    menu = page.locator("#export-dropdown-menu")
    assert not menu.is_visible()
    open_world_export_formats(page)
    menu.wait_for(state="visible")
    assert page.locator("#btn-export-dropdown").get_attribute(
        "aria-expanded") == "true"
    # Since Delta V4 the formats are grouped in labelled sections, each row
    # a title and a format badge; the projections, the three terrain files
    # and the three provenance records are choices on one row each. Every
    # control kept its id; each is named for what it downloads.
    # UI audit 1.4/2.1 (1.0.2): the websites, web maps, the World Bible and
    # the Spinning globe have a group of their own, each with a line saying
    # what sets it apart; 3D and printing became 3D and terrain.
    sections = ("Pictures", "Vector and print", "Web, books and sharing", "Games and tabletop",
                "3D and terrain", "GIS and data", "Provenance and backup")
    for section in sections:
        assert menu.get_by_role("group", name=section, exact=True).count() == 1
    assert menu.locator(".export-group").count() == len(sections)
    sharing = menu.get_by_role("group", name="Web, books and sharing", exact=True)
    assert sharing.locator("[role=menuitem]").evaluate_all("rows => rows.map(row => row.id)") == [
        "btn-dl-world-website", "btn-dl-offline-web-map", "btn-dl-player-web-map",
        "btn-dl-interactive", "btn-dl-world-bible", "btn-dl-planet-turntable"]
    assert all(sharing.locator(".export-item-note").all_inner_texts())
    table = menu.get_by_role("group", name="Games and tabletop", exact=True)
    assert table.locator("#btn-dl-world-bible, #btn-dl-world-website, #btn-dl-interactive").count() == 0
    assert menu.get_by_role("group", name="GIS and data", exact=True).locator("#btn-dl-map-pack").count() == 1
    features = menu.get_by_role("group", name="GeoJSON features")
    assert features.get_by_role("menuitem").all_text_contents() == ["All", "Just rivers", "Just outline"]
    for control, name in (
        # Delta V9: the Mercator chip says it is the square Web Mercator
        # sheet, not the 3:2 Mercator on screen; Stretched joined the chips.
        ("btn-dl-mercator", "Current map as a Web Mercator PNG, a square sheet to 85 degrees"),
        ("btn-dl-stretched", "Current map as a Stretched PNG (the simulation’s own sheet)"),
        ("btn-dl-tectonics", "Tectonic provenance (JSON)"),
        ("btn-dl-orbit", "Orbit & tides provenance (JSON)"),
        ("btn-dl-health", "Simulation health & repair outcomes (JSON)"),
        ("btn-dl-stl", "Terrain surface (STL)"),
        ("btn-dl-obj", "Terrain surface (OBJ)"),
    ):
        if control in ("btn-dl-mercator", "btn-dl-stretched"):
            assert menu.locator(f'#export-projection option[value="{control}"]').count() == 1
            assert menu.locator(f"#{control}").get_attribute('aria-label') == name
        else:
            assert menu.get_by_role("menuitem", name=name, exact=True).get_attribute("id") == control
    for control, title, badge in (
        ("btn-dl-vector-map", "Vector map", "SVG · PDF"),
        ("btn-dl-svg", "Vector map, quick", "SVG"),
        # Renamed with the export itself: its polygons now enclose land rather
        # than tracing the line between land and sea.
        ("geojson-features", "Coastlines and GIS features", "GeoJSON"),
        ("btn-dl-kml", "Places, roads and deposits", "KML"),
        ("btn-dl-print-stl", "Printable terrain or globe", "STL"),
        ("btn-dl-vector-zip", "Vector bundle", "ZIP"),
        ("btn-dl-scientific-zip", "Scientific rasters and metadata", "ZIP"),
        ("btn-dl-project-backup", "Complete project backup", "CARTOVOX"),
        ("btn-dl-terrain-kit", "Terrain kit", "ZIP"),
        ("btn-dl-print-tiles", "Interlocking map tiles", "STL · 3MF"),
        ("btn-dl-rebuild-map", "Rebuild map", "NPZ"),
        ("btn-dl-world-bible", "World Bible", "PDF · EPUB"),
        ("btn-dl-offline-web-map", "Share as a web map", "ZIP"),
        ("btn-dl-player-web-map", "Web map for players", "ZIP"),
    ):
        row = menu.locator(f"#{control}")
        assert row.locator(".export-item-title").inner_text() == title
        assert row.locator(".export-badge").inner_text() == badge
    # 30 with the two heightmaps and Universal VTT bundle, 32 since Save this
    # view and the Stretched chip (Delta V9), 31 since Save this view moved to
    # the View menu only, 32 with the heightmap's Under the ice chip
    # (1d21e33d), 33 with Rebuild map (02f5763e) and Terrain kit (952d2476)
    # in Delta V11; the greyscale toggle is a checkbox item, the SVG chip
    # shows only on a view that has a vector layer and Under the ice only
    # on a world with ice sheets, which the fixture's summary does not record.
    # 36 in Delta V14 with the Icosahedron chip and Polyhedral map (c6ab114b)
    # and the whole-world Large map (9762b048); 38 in Delta V16 with the map
    # pack (4d00d7b9) and {z}/{x}/{y} map tiles (2384cef3); 40 with the
    # Planet picture (3168227b) and the treasure map handout (21ea30c2); 41
    # with the game engine terrain pack (23907a92), and 44 with World Bible
    # and the two offline web maps; 46 with Paper globe gores and the
    # Spinning globe; 50 in 1.0.2 with the World website (d5d901e4a) and the
    # Fantasy Grounds Unity, Owlbear Rodeo and Roll20 packs (e9934035a); 54
    # with the schematic network map and the props, GM screen and standees;
    # 55 with the interlocking map tiles beside the terrain kit, and 56 with
    # the style pack (7593bb692); 59 in 1.1.5 with the Sea chart poster
    # (e1c2d2250). Four projections, seasonal plates and layer ZIP in 1.2.
    items = menu.locator("#export-all-formats .export-menu-columns").get_by_role("menuitem")
    projections = menu.locator("#export-projection option")
    assert items.count() + projections.count() == 65
    for suffix in ("orthographic", "winkel-tripel", "sinusoidal", "goode-homolosine"):
        expect(menu.locator(f'#export-projection option[value="btn-dl-{suffix}"]')).to_have_count(1)
    for suffix in ("seasonal-plates", "layer-zip"):
        expect(menu.locator(f"#btn-dl-{suffix}")).to_be_visible()
    assert menu.locator("#btn-dl-style-pack").count() == 1
    assert menu.get_by_role("checkbox", name="Greyscale").get_attribute(
        "aria-checked") == "false"
    assert not page.locator("#btn-dl-view-svg").is_visible()
    assert not page.locator("#btn-dl-heightmap-bed").is_visible()

    page.locator("#world-task-rail").click(position={"x": 3, "y": 3})
    menu.wait_for(state="hidden")
    assert page.locator("#btn-export-dropdown").get_attribute(
        "aria-expanded") == "false"


def test_world_panel_dock_and_focus_restore_workspace(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()

    page.get_by_role("button", name="Zoom in", exact=True).click()
    zoomed = page.evaluate(MIDDLE)

    def assert_camera_held():
        # A dock changes the fitted scale and translation. Compare the
        # ground under the centre and its on-screen scale after layout.
        page.wait_for_function("""before => {
            const after = (""" + MIDDLE + """)();
            return Math.abs(after.sheet - before.sheet) <= 0.02 * before.sheet
                && Math.abs(after.point?.lon - before.point.lon) <= 0.5
                && Math.abs(after.point?.lat - before.point.lat) <= 0.5;
        }""", arg=zoomed)

    # The library and tools all own the same workbench slot. Opening a new
    # task makes the previous surface leave without destroying either tool.
    library = page.locator("#generated-map-library")
    show_tasks(page)
    maps_task = page.locator(
        '#world-task-rail button[data-world-task="maps"]')
    maps_task.click()
    assert library.is_visible()

    # Labs are owned by app.js but discovered by the dashboard shell. Their
    # cancelable panel-claim event must cross that boundary without adding a
    # new window global.
    atlas_page.open_world_tool("#btn-climate-lab")
    page.locator("#climate-lab-panel").wait_for(state="visible")
    assert not library.is_visible()
    page.locator("#btn-close-climate-lab").click()
    maps_task.click()
    assert library.is_visible()

    atlas_page.open_world_tool("#btn-open-render")
    assert not library.is_visible()
    assert page.locator("#render-studio").evaluate("element => element.open")
    maps_task.click()
    assert library.is_visible()
    assert not page.locator("#render-studio").evaluate("element => element.open")

    # Measurement is deliberately active so the test proves Focus is a
    # presentation mode, not a destructive reset of map-tool state.
    measure = atlas_page.open_world_tool("#btn-map-measure")
    assert measure.get_attribute("aria-pressed") == "true"
    page.locator("#map-measure-panel").wait_for(state="visible")
    assert not library.is_visible()

    focus = atlas_page.open_world_tool("#btn-focus-map")
    assert focus.get_attribute("aria-pressed") == "true"
    assert focus.text_content().strip() == "Exit fullscreen"
    assert not page.locator("#world-context-panel").is_visible()
    assert not page.locator("#world-planet").is_visible()
    assert not library.is_visible()
    assert not page.locator("#map-measure-panel").is_visible()
    assert measure.get_attribute("aria-pressed") == "true"
    # Focus widens the stage, and a zoomed-in map keeps the place in its
    # middle at the same size on screen (e3d320d6f), so its zoom eases.
    assert_camera_held()

    atlas_page.open_world_tool("#btn-focus-map")
    assert focus.get_attribute("aria-pressed") == "false"
    assert focus.text_content().strip() == "Fullscreen"
    assert not page.locator("#world-context-panel").is_visible()
    # The planet is its own card again once the workspace is restored.
    assert page.locator("#world-planet").is_visible()
    assert not library.is_visible()
    assert page.locator("#map-measure-panel").is_visible()
    assert measure.get_attribute("aria-pressed") == "true"
    assert_camera_held()

    # Tab navigation keeps map state without inventing a drawer that was not
    # open before leaving the map.
    atlas_page.open_tab("travel")
    atlas_page.open_tab("studio")
    assert_camera_held()
    assert not library.is_visible()

    # The panel's own way off the map. Its handler is delegated from the
    # document rather than bound to the button, because the HUD is rehomed by
    # layout rediscovery and a listener bound once at load does not survive
    # that -- which is exactly what Focus did to it a few lines above.
    page.locator("#btn-measure-done").click()
    assert measure.get_attribute("aria-pressed") == "false"
    assert not page.locator("#map-measure-panel").is_visible()


def test_focus_is_not_remembered_and_tools_do_not_reopen(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()

    # Focus is fullscreen now, and a browser grants fullscreen only to a
    # click, so a reload returns to the workspace rather than half-focused.
    focus = atlas_page.open_world_tool("#btn-focus-map")
    assert focus.text_content().strip() == "Exit fullscreen"
    atlas_page.reload()
    page.wait_for_function("""() =>
      document.getElementById('active-world-title')?.textContent
        ?.includes('Meridian Test World')
    """, timeout=30_000)
    atlas_page.open_workspace("world", "studio")
    focus = page.locator("#btn-focus-map")
    assert focus.get_attribute("aria-pressed") == "false"
    assert focus.text_content().strip() == "Fullscreen"
    assert page.locator("#world-planet").is_visible()
    assert page.evaluate(
        "localStorage.getItem('cartovox.worldMapFocused')") is None

    # A tool panel is not an arrangement. It used to survive a reload through
    # this same preferences record, and testers met the Sculptor (with its
    # settlement markers) on every world they opened afterwards. Delta V5: a
    # world opens with no tool open.
    atlas_page.open_world_tool("#btn-open-render")
    assert page.locator("#render-studio").evaluate("element => element.open")
    atlas_page.reload()
    atlas_page.open_workspace("world", "studio")
    atlas_page.wait_for_map_ready()
    assert not page.locator("#render-studio").evaluate("element => element.open")
    assert not page.locator("#generated-map-library").is_visible()


def test_campaign_and_chronicle_persist_across_reload(atlas_page):
    page = atlas_page.page
    atlas_page.open_fixture_world()
    atlas_page.open_tab("campaign")

    summary = page.locator("#campaign-player-summary")
    summary.wait_for(state="visible")
    original_summary = summary.input_value()
    saved_summary = (
        f"Browser persistence check ({atlas_page.viewport['name']}).")
    summary.fill(saved_summary)
    page.get_by_role(
        "button", name="Save campaign profile", exact=True).click()
    page.locator("#campaign-status").filter(
        has_text="Campaign profile saved.").wait_for(state="visible")

    # A handout carries the player view out of the app, and only that.
    with page.expect_download() as download:
        atlas_page.open_campaign_exports()
        page.locator("#campaign-handout").click()
    handout = download.value.path().read_text(encoding="utf-8")
    assert handout.startswith("<!doctype html>") and saved_summary in handout
    page.locator("#campaign-status").filter(
        has_text="Player handout downloaded").wait_for(state="visible")

    # So does the player vault: the world's geography as Obsidian pages,
    # headed by the campaign's player summary.
    with page.expect_download() as download:
        atlas_page.open_campaign_exports()
        page.locator("#campaign-vault").click()
    assert download.value.suggested_filename.endswith("player vault.zip")
    import zipfile
    with zipfile.ZipFile(download.value.path()) as archive:
        names = archive.namelist()
        index = next(name for name in names if name.endswith("/Index.md"))
        assert saved_summary in archive.read(index).decode("utf-8")
        assert any("/Realms/" in name for name in names)
    page.locator("#campaign-status").filter(
        has_text="Player vault downloaded").wait_for(state="visible")

    page.locator("#campaign-present").click()
    page.wait_for_function(
        "document.body.classList.contains('campaign-player-presenting')")
    page.locator("#campaign-exit-present").wait_for(state="visible")

    # Player presentation is deliberate state, not a transient CSS effect. It
    # survives a reload and can always be exited back to the author workspace.
    atlas_page.reload()
    page.wait_for_function(
        "document.body.classList.contains('campaign-player-presenting')")
    page.locator("#campaign-player-unavailable").wait_for(state="hidden")
    expect(page.locator("#campaign-exit-present")).to_be_in_viewport()
    expect(page.locator("#campaign-workspace .campaign-author-tools")).to_be_hidden()
    page.locator("#campaign-exit-present").click()
    page.wait_for_function(
        "!document.body.classList.contains('campaign-player-presenting')")

    # The remembered active project is restored without forcibly changing the
    # author's current lifecycle surface.
    page.locator("#active-world-badge").wait_for(state="hidden")
    atlas_page.open_workspace("world", "studio")
    atlas_page.open_tab("campaign")
    summary.wait_for(state="visible")
    assert summary.input_value() == saved_summary

    # Restore the baseline so viewport parametrization and reruns remain
    # independent even if CI changes their execution order.
    summary.fill(original_summary)
    page.get_by_role(
        "button", name="Save campaign profile", exact=True).click()
    page.locator("#campaign-status").filter(
        has_text="Campaign profile saved.").wait_for(state="visible")

    atlas_page.open_workspace("write", "dossier")
    atlas_page.open_tab("chronicle")
    # Read is where the era's events are; its editor opens on selecting it.
    page.locator("#chronicle-events").get_by_text(
        "Meridian Road opened", exact=True).wait_for(state="visible")
    atlas_page.open_chronicle_era_editor()
    assert page.locator("#chronicle-era-title").input_value() == "Founding Era"

    era_summary = page.locator("#chronicle-era-summary")
    original_era_summary = era_summary.input_value()
    saved_era_summary = (
        f"Browser-authored Chronicle summary ({atlas_page.viewport['name']}).")
    era_summary.fill(saved_era_summary)
    page.get_by_role("button", name="Save era", exact=True).click()
    page.locator("#chronicle-status").filter(
        has_text="Historical era saved.").wait_for(state="visible")
    page.locator("#chronicle-sync").click()
    page.locator("#chronicle-status").filter(
        has_text="Lore timeline events synchronised").wait_for(state="visible")

    atlas_page.reload()
    atlas_page.open_workspace("world", "studio")
    atlas_page.open_workspace("write", "dossier")
    atlas_page.open_tab("chronicle")
    atlas_page.open_chronicle_era_editor()
    assert era_summary.input_value() == saved_era_summary

    # Adding an era uses both steps of the accessible modal, then permanent
    # deletion is confirmed through the same deliberate flow.
    new_era = f"Browser Era {atlas_page.viewport['name']}"
    page.locator("#chronicle-add-era").click()
    page.locator("#text-input-title").filter(
        has_text="Add historical era").wait_for(state="visible")
    page.locator("#text-input-value").fill(new_era)
    page.get_by_role("button", name="Add era", exact=True).click()
    page.locator("#text-input-title").filter(
        has_text=new_era).wait_for(state="visible")
    page.locator("#text-input-value").fill("Year 2")
    page.get_by_role("button", name="Create era", exact=True).click()
    page.wait_for_function(
        "title => document.querySelector('#chronicle-era-title').value === title",
        arg=new_era,
    )
    page.locator("#chronicle-delete-era").click()
    page.locator("#text-input-title").filter(
        has_text=f"Delete the “{new_era}” historical era?").wait_for(
            state="visible")
    page.locator("#text-input-submit").click()
    page.wait_for_function(
        "title => document.querySelector('#chronicle-era-title').value !== title",
        arg=new_era,
    )

    era_summary.fill(original_era_summary)
    page.get_by_role("button", name="Save era", exact=True).click()
    page.locator("#chronicle-status").filter(
        has_text="Historical era saved.").wait_for(state="visible")


@pytest.mark.viewports("desktop", reason="the print sheet is independent of viewport width")
def test_print_character_letter_in_german(atlas_page):
    from world.manuscript.characters import create_character
    create_character(str(atlas_page.server.world_dir), "Nerea", {"home": "Harbour"}, "“I remember the crossing.”")
    page = atlas_page.page
    atlas_page.open_fixture_world()
    page.evaluate("atlasAppSettings.set({appearance:{language:'de'}})")
    expect(page.locator("html")).to_have_attribute("lang", "de")
    open_world_export_formats(page)
    page.locator("#btn-dl-props").click()
    page.locator("#props-studio-kind").select_option("letter")
    page.locator("#props-studio-subject").select_option(label="Nerea")
    with page.expect_response(lambda response: "/props?" in response.url
                              and "kind=letter" in response.url and "lang=de" in response.url) as result:
        page.locator("#props-studio-show").click()
    assert result.value.ok
    page.wait_for_function("document.querySelector('#props-studio-preview')?.naturalWidth > 0")


@pytest.mark.viewports("desktop", reason="measure the same workspace handoff at a fixed display size")
def test_first_workspace_mounts_and_map_print_controls(atlas_page, request):
    """Library → map → Write → map, including the first specialist print sheet."""
    import time
    page = atlas_page.page
    def record_property(key, value):
        request.node.user_properties.append((key, value))
    assert page.locator("#tab-manuscript > template").count() == 1
    assert page.locator("#vector-map-modal > template").count() == 1
    record_property("library_nodes", page.evaluate("""() => {
      const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_ALL);
      let count = 1;
      while (walker.nextNode()) count++;
      return count;
    }"""))
    start = time.monotonic()
    atlas_page.open_fixture_world()
    record_property("world_open_ms", round(1000 * (time.monotonic() - start)))
    durations = []
    for group, tab in (("write", "manuscript"), ("world", "studio")) * 2:
        start = time.monotonic()
        atlas_page.open_workspace(group, tab)
        durations.append(round(1000 * (time.monotonic() - start)))
    record_property("workspace_switch_ms", str(durations))
    open_world_export_formats(page)
    page.locator("#btn-dl-vector-map").click()
    expect(page.locator("#vector-map-modal")).to_be_visible()
    assert page.locator("#vector-map-modal > template").count() == 0
    page.locator("#vector-map-format").select_option(index=1)
    expect(page.locator("#btn-vector-map-export")).to_be_enabled()
    page.locator("#btn-vector-map-close").click()
    expect(page.locator("#vector-map-modal")).to_be_hidden()
