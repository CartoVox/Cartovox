"""Planet + ring worlds (K12a + K12b + K12c): Create across all three modes,
presets, hover tooltips, German locale, stage overview SVG, full round-trip per
mode, coupled almanacs, cross-body Gazetteer/search/dossier, exports, system
sheet, Library card, and K12d+e home recovery."""
import json

import pytest
from playwright.sync_api import expect

from browser_helpers import open_library_shape, open_world_shape, ring_step
from clipped_text import format_rows, scan

pytestmark = pytest.mark.e2e


def _hover_tip(locator) -> str:
    """Return the control's hover tip (ui-hints.js promotes native title to data-tip)."""
    return ((locator.get_attribute("data-tip") or locator.get_attribute("title")) or "").strip()


@pytest.mark.viewports("desktop")
def test_planet_ring_create_modes_tooltips_presets_and_german(atlas_page):
    """Open Planet + ring from Library and Create shapes menus; verify all three
    modes, K12 presets, hover tooltips on every new control, stage planet +
    tethers SVG, zero clipped text, and German UI localization."""
    page = atlas_page.page

    # Direct Library entry opens the Ringworld workshop straight into planet_ring.
    open_library_shape(page, "planet_ring")
    dialog = page.locator("#ringworld-dialog")
    expect(dialog).to_be_visible()
    expect(dialog.locator("[name=ring_arrangement]")).to_have_value("planet_ring")
    expect(dialog.locator(".ring-system-overview")).to_be_visible()

    # Every new Planet + ring control (plus arrangement and shared story) exposes a hover title.
    dialog.locator("[name=controls]").select_option("advanced")
    new_controls = [
        "ring_arrangement", "shared_story", "habitat_mode", "home_fate",
        "home_name", "ring_pair_name", "home_thesis", "home_land",
        "home_climate", "orbit_radius", "orbit_tilt",
        "home_radius_km", "home_axial_tilt_deg",
    ]
    missing_tips = [
        name for name in new_controls
        if not _hover_tip(dialog.locator(f"[name={name}]"))
    ]
    assert not missing_tips, f"Controls missing hover tip: {missing_tips}"
    for name in new_controls:
        field = dialog.locator(f"[name={name}]")
        description = field.get_attribute("aria-description")
        assert description, name
        expect(field.locator("..").locator(".planar-hint")).to_have_text(description)


    # Cycling all 3 modes updates default radii, live reading copy, and stage SVG.
    dialog.locator("[name=habitat_mode]").select_option("inside")
    expect(dialog.locator("[name=orbit_radius]")).to_have_value("10000")
    expect(dialog.locator(".ring-system-overview circle")).not_to_have_count(0)
    expect(dialog.locator(".ring-system-overview line")).to_have_count(0)

    dialog.locator("[name=habitat_mode]").select_option("orbit")
    expect(dialog.locator("[name=orbit_radius]")).to_have_value("18000")

    dialog.locator("[name=habitat_mode]").select_option("outside")
    expect(dialog.locator("[name=orbit_radius]")).to_have_value("6671")
    # Outside orbital ring draws radial tether spokes in the stage schematic.
    expect(dialog.locator(".ring-system-overview line")).to_have_count(4)

    # K12 presets prefill mode, ring name, shared story, and home fate.
    dialog.locator("[name=home_fate]").select_option("ruined")
    expect(dialog.locator("[name=habitat_mode]")).to_have_value("orbit")
    expect(dialog.locator("[name=shared_story]")).to_have_value("yes")
    expect(dialog.locator("[name=ring_pair_name]")).to_have_value("Hubris ring")

    dialog.locator("[name=ring_pair_name]").fill("")
    dialog.locator("[name=home_fate]").select_option("recovering")
    expect(dialog.locator("[name=habitat_mode]")).to_have_value("inside")
    expect(dialog.locator("[name=shared_story]")).to_have_value("yes")
    expect(dialog.locator("[name=ring_pair_name]")).to_have_value("Backup colony ring")

    # Zero clipped text inside the Planet + ring Create dialog.
    clipped = scan(page)
    assert not clipped, format_rows(clipped)

    # Closing and opening Ringworld resets arrangement cleanly back to single.
    dialog.get_by_role("button", name="Close Ringworld workshop").click()
    expect(dialog).to_be_hidden()
    open_world_shape(page, "ringworld")
    expect(dialog.locator("[name=ring_arrangement]")).to_have_value("single")
    dialog.get_by_role("button", name="Close Ringworld workshop").click()

    # German interface check: Planet + ring labels translate cleanly.
    page.evaluate("atlasAppSettings.set({appearance:{language:'de'}})")
    page.wait_for_function("() => document.documentElement.lang === 'de'")
    open_world_shape(page, "planet_ring")
    expect(dialog).to_be_visible()
    expect(dialog.locator("[name=ring_arrangement]")).to_have_value("planet_ring")
    assert "Planet + Ring" in dialog.inner_text()
    dialog.locator("[data-panel-close]").click()
    page.evaluate("atlasAppSettings.set({appearance:{language:'en'}})")
    page.wait_for_function("() => document.documentElement.lang === 'en'")


@pytest.mark.viewports("desktop")
@pytest.mark.parametrize("mode,radius,tilt,fate,shared", [
    ("inside", "10000", "12", "", "no"),
    ("orbit", "18000", "6", "", "no"),
    ("outside", "6671", "0", "recovering", "yes"),
])
def test_planet_and_ring_round_trip(atlas_page, atlas_server, mode, radius, tilt, fate, shared):
    """Build each Planet + ring mode in Create and verify both physical bodies,
    coupled almanacs, mode facts, cross-body search/gazetteer/dossier, exports,
    system sheet, Library breakdown, and K12d+e recovery."""
    page = atlas_page.page
    open_library_shape(page, "planet_ring")
    dialog = page.locator("#ringworld-dialog")
    expect(dialog.locator("[name=ring_arrangement]")).to_have_value("planet_ring")

    if fate:
        dialog.locator("[name=home_fate]").select_option(fate)
    dialog.locator("[name=habitat_mode]").select_option(mode)
    dialog.locator("[name=home_name]").fill("Meridian")
    dialog.locator("[name=ring_pair_name]").fill("Halo " + mode)
    dialog.locator("[name=home_thesis]").fill("A home beneath the ring.")
    dialog.locator("[name=home_land]").select_option("archipelago")
    dialog.locator("[name=home_climate]").select_option("warm")
    dialog.locator("[name=orbit_radius]").fill(radius)
    dialog.locator("[name=orbit_tilt]").fill(tilt)
    dialog.locator("[name=shared_story]").select_option(shared)

    ring_step(dialog, "candidates")
    dialog.locator("[name=detail]").select_option("sketch")
    dialog.locator("[name=seed]").fill("72")
    ring_step(dialog, "build")
    dialog.locator("[name=name]").fill("Meridian " + mode)

    invalid = dialog.locator("input:invalid,select:invalid,textarea:invalid").evaluate_all(
        "(items) => items.map(i => [i.name, i.value, i.validationMessage])"
    )
    assert not invalid, invalid

    with page.expect_response(
        lambda r: r.url.endswith("/api/flat-world/build")
        and not (r.request.post_data_json or {}).get("estimate_only")
    ) as response:
        dialog.get_by_role("button", name="Build planet + ring").click()
    assert response.value.ok, response.value.text()
    world_id = response.value.json()["world_id"]
    folder = atlas_server.world_dir.parent / world_id

    page.locator("#generation-modal.is-revealed #btn-view-generated-world").click(timeout=300_000)
    # Planet + ring opens into K10b's 3D System view with the central planet and picker visible.
    sys_view = page.locator("#ring-system-view")
    expect(sys_view).to_be_visible(timeout=20_000)
    picker = page.locator("#ring-system-picker")
    planet_btn = picker.locator('[data-ring-id="planet"]')
    ring_btn = picker.locator('[data-ring-id="ring-1"]')
    expect(planet_btn).to_have_text("Meridian")
    assert _hover_tip(planet_btn)
    assert _hover_tip(ring_btn)

    # Switch to the planet body: closes System view and loads the globe with its own brief & almanac.
    planet_btn.click()
    expect(planet_btn).to_have_attribute("aria-pressed", "true", timeout=60_000)
    expect(sys_view).to_be_hidden(timeout=20_000)
    p_rec = page.request.get(atlas_server.url + f"/api/worlds/{world_id}").json()
    assert p_rec["planet_radius_km"] == 6371 and not p_rec.get("flat_world")
    assert p_rec["brief"]["topology"]["archetype"] == "archipelago"
    assert p_rec["brief"]["climate"]["temperature"] == "warm"

    p_almanac = page.request.get(
        atlas_server.url + f"/api/worlds/{world_id}/almanac?lat=0&lon=0"
    ).json()
    assert p_almanac["planet_ring"]["body"] == "planet"
    assert p_almanac["planet_ring"]["habitat_mode"] == mode
    assert any(d.get("ring_shadow") for d in p_almanac["rows"])

    # Switch back to the ring body: check almanac & stored system files.
    ring_btn.click()
    expect(ring_btn).to_have_attribute("aria-pressed", "true", timeout=60_000)
    r_almanac = page.request.get(
        atlas_server.url + f"/api/worlds/{world_id}/almanac?lat=0.5&lon=0.5"
    ).json()
    assert r_almanac["planet_ring"]["body"] == "ring"
    assert r_almanac["planet_ring"]["habitat_mode"] == mode
    if mode == "outside":
        assert not any(d.get("ring_shadow") for d in r_almanac["rows"])
        assert r_almanac["planet_ring"]["tether_count"] == 4
    else:
        assert any(d.get("ring_shadow") for d in r_almanac["rows"])

    sys_json = json.loads((folder / "ring_system.json").read_bytes())
    assert sys_json["system_mode"] == "planet_ring"
    assert sys_json["habitat_mode"] == mode
    assert (folder / "rings/planet/world_data.npz").is_file()
    assert (folder / "rings/ring-1/world_data.npz").is_file()

    # Deep K12c + K12d+e checks on the tethered shared-story outside mode.
    if mode == "outside":
        # Cross-body omni-search finds Elevator 1 and the Planet + ring world.
        search = page.request.get(
            atlas_server.url + f"/api/worlds/{world_id}/omni-search?q=Elevator"
        ).json()
        assert any("Elevator" in (r.get("title") or "") for r in search.get("results", []))
        sys_search = page.request.get(
            atlas_server.url + f"/api/worlds/{world_id}/omni-search?q=Meridian"
        ).json()
        assert any(r.get("kind_label") == "Planet + ring" for r in sys_search.get("results", []))

        # System sheet SVG contains both planet and ring names.
        sheet_resp = page.request.get(
            atlas_server.url + f"/api/worlds/{world_id}/export/ring-system-sheet?format=svg"
        )
        assert sheet_resp.ok
        svg_text = sheet_resp.text()
        assert "Meridian" in svg_text and "Halo outside" in svg_text

        # Import & export dialog offers Body to export with tooltip and system sheet.
        page.locator("#btn-export-dropdown").click()
        page.locator("#export-all-formats > summary").click()
        expect(page.locator("#btn-dl-ring-system-sheet")).to_be_visible()
        page.locator("#btn-dl-layer-zip").click()
        ie_dialog = page.locator("#import-export-page")
        expect(ie_dialog).to_be_visible(timeout=20_000)
        expect(ie_dialog.locator("#import-export-ring-row legend")).to_have_text("Body to export")
        ring_sel = ie_dialog.locator("#import-export-ring-select")
        expect(ring_sel).to_be_visible()
        assert _hover_tip(ring_sel)
        expect(ring_sel.locator("option")).to_have_count(2)
        assert "Meridian" in ring_sel.inner_text()
        assert "Halo outside" in ring_sel.inner_text()
        ie_dialog.locator("#export-layers-close").click()

        # Library card shows Planet + ring badge and both body names.
        page.locator('[data-open-workspace="home"], .workspace-btn[data-workspace="home"]').first.click()
        card = page.locator(f'.world-card:has([data-world-id="{world_id}"])').first
        expect(card).to_be_visible(timeout=20_000)
        # Picture cards show only the name and saved state (1d0ddfe0f); the
        # list layout carries the details line with the kind and bodies.
        page.locator('[data-library-layout=list]').click()
        expect(card.locator('.card-details')).to_be_visible()
        card_text = card.inner_text()
        assert "Planet + ring" in card_text
        assert "Meridian" in card_text and "Halo outside" in card_text

        # K12d+e home_fate endpoint advances recovery epoch cleanly on the planet.
        fate_data = page.evaluate(
            """async (wid) => {
                const res = await fetch(`/api/worlds/${encodeURIComponent(wid)}/home-fate`, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ action: 'epoch', ring: 'planet', epoch: 'grass' }),
                });
                return { ok: res.ok, status: res.status, body: await res.json() };
            }""",
            world_id,
        )
        assert fate_data["ok"], fate_data
        assert fate_data["body"].get("epoch") == "grass"


@pytest.mark.viewports("desktop", "minimum", reason="the planet's export menu and failure message at both sizes")
def test_planet_foundry_recovers_from_a_conflict_and_downloads(atlas_page, atlas_server):
    from zipfile import ZipFile

    from test_ring_system_view_flow import _build_fast_world
    from tests.test_planet_ring import request

    page = atlas_page.page
    key = _build_fast_world(page, request(civilisation="none", generated_languages="no",
                                          settings={"generated_lore": "none"}))
    folder = atlas_server.world_dir.parent / key
    # isolated_library drains handlers after the browser context closes.
    # Draining here would wait on the browser's own keep-alive connection.
    atlas_page.reload()
    page.locator(f'#archive-grid button.card-media-open[data-world-id="{key}"]').click(timeout=30000)
    picker = page.locator('#ring-system-picker [data-ring-id="planet"]')
    picker.click(timeout=30000)
    expect(picker).to_have_attribute("aria-pressed", "true", timeout=60000)
    expect(page.locator("#ring-system-view")).to_be_hidden()
    expect(picker).to_be_enabled(timeout=60000)
    atlas_page.wait_for_map_ready()

    def export_module():
        page.locator("#btn-export-dropdown").click()
        page.locator("#export-intent-table").click()
        page.select_option('#export-table-audience', 'author')
        page.locator('[data-export-format="btn-dl-foundry-module"]').click()

    message = "The saved world changed during export. Try again."
    page.route("**/export/foundry-module?ring=planet",
               lambda route: route.fulfill(status=409, json={"error": message}), times=1)
    export_module()
    expect(page.get_by_text(message, exact=True).first).to_be_visible(timeout=15000)
    atlas_page.failures.console_errors.remove(
        "Failed to load resource: the server responded with a status of 409 (Conflict)")

    with page.expect_download(timeout=180000) as download:
        export_module()
    with ZipFile(download.value.path()) as archive:
        content = json.loads(archive.read(next(n for n in archive.namelist() if n.endswith("/content.json"))))
        assert content["name"] == "Meridian" and content["scenes"] and content["journals"]
        assert content["source_revision"] == json.loads((folder / "world.json").read_text())["active_revision"]
