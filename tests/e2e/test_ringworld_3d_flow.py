"""Explore in 3D on a ringworld, the Arch, and the hand-off back to the map
(web/flat-world-3d.js, web/flythrough.js, web/flythrough-ring.js).

A Sketch ringworld opens on the map. The map is framed on a spot; Tools ›
Explore in 3D opens the floor bent into its cylinder over that spot, cut
into arcs and culled to the ones in view. Flying a long way spinward and
leaving the 3D view centres the map where the camera was. Tools › View the
Arch stands on the floor looking up along the ring, and its picture is
saved as a PNG. The Journey Lab's Rim transit speed shows while a leg rides
the rim transit and goes with the journey and its stops.

On a phone (390 x 844) the ring's card starts put away, so a tap on the
map opens the place inspector, and its View the Arch row opens the Arch.

A small habitat cylinder (4 km radius, rims reaching its axis) flies inside
its own radius: the view opens low over the spot, never climbs past the
axis, and stands a few tens of metres up for the Arch.
"""
import dataclasses
import re
import shutil
from pathlib import Path

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e

WORLD_ID = "e2e-ring-arch"
WORLD_NAME = "E2E Ring Arch"
HABITAT_ID = "e2e-ring-habitat"
HABITAT_NAME = "E2E Ring Habitat"
#: web/ringworld-create.js SCALES.habitat: 25.13 km round (radius 4 km).
HABITAT = {"flat_width_km": 25.1327412, "flat_height_km": 12, "ring_rim_height_m": 4000,
           "ring_light_source": "distributed", "max_orogeny_m": 500, "ring_transit_kmh": 120}


def _build_ring(world_id=WORLD_ID, name=WORLD_NAME, **scale):
    from e2e.prebuilt import build_world
    from world.generation_quality import enforce_studio_quality
    from world.manager import rebuild_index
    from world.manifest import ensure_manifest, read_json, record_revision
    from world.paths import worlds_root
    from world.presets import get_preset_config
    from world.ringworld import settings

    world_dir = Path(worlds_root()) / world_id
    if not (world_dir / "world_data.npz").exists():
        cfg, _ = enforce_studio_quality(get_preset_config("balanced"), tier="sketch")
        ring = settings({"ring_screens": 4, "ring_daylight": 0.6, "ring_landform": "archipelago", **scale})
        cfg = dataclasses.replace(cfg, **ring, seed=4242, out_dir=str(world_dir))
        build_world(cfg, atlas_enabled=False, prepare_deferred_atlas=False)
        ensure_manifest(str(world_dir), world_id=world_id, seed=4242,
                        name=name, project_status="completed")
        record_revision(str(world_dir), kind="generate", label="Sketch",
                        resolved_config=read_json(str(world_dir / "world_config.json"), {}))
    rebuild_index()
    return world_dir


def _state(page):
    return page.evaluate("() => AtlasFlythrough.current()?.state() || null")


def _ready(page):
    page.locator("#flythrough-dialog").wait_for(state="visible", timeout=60_000)
    page.wait_for_function("() => document.getElementById('flythrough-dialog').dataset.ready === 'true'",
                           timeout=180_000)


def _contrast(first, second):
    def luminance(colour):
        channels = [float(value) / 255 for value in re.findall(r'[\d.]+', colour)[:3]]
        return sum(weight * (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
                   for weight, c in zip((0.2126, 0.7152, 0.0722), channels))
    low, high = sorted((luminance(first), luminance(second)))
    return (high + 0.05) / (low + 0.05)


def _tool(page, button):
    page.locator('#map-tools-menu > summary').click()
    page.locator(button).click()


@pytest.mark.viewports('desktop', reason='one ring build and a WebGL view; the layout is not the point')
def test_a_ringworld_is_explored_in_3d_and_hands_back_to_the_map(atlas_page, tmp_path):
    world_dir = _build_ring()
    try:
        _journey(atlas_page, tmp_path)
    finally:
        atlas_page.leave()
        shutil.rmtree(world_dir, ignore_errors=True)


def _open(atlas_page, name):
    page = atlas_page.page
    atlas_page.reload()
    page.get_by_role("button", name=f"Open {name}", exact=True).click()
    page.wait_for_function("() => document.body.classList.contains('flat-world-open')"
                           " && AtlasFlatWorld3d.instance.state().ring", timeout=240_000)
    atlas_page.wait_for_map_ready()
    return page


def _journey(atlas_page, tmp_path):
    page = _open(atlas_page, WORLD_NAME)
    if page.viewport_size["height"] <= 720:
        assert page.locator("#flat-world-card").is_hidden()
        page.locator("#ring-preview").click()
    page.locator("#btn-close-flat-world").click()
    page.locator("#ring-preview-undo").click()
    assert page.locator("#flat-world-card").is_visible()
    page.locator("#btn-close-flat-world").click()
    page.locator("#ring-fit").click()

    # Frame a spot west of the middle; 3D opens over it.
    spot = page.evaluate("""() => {
      const rect = AtlasMapGeometry.geoRectInLayout(document.getElementById('active-map-img'), null);
      const turn = AtlasMapProjection?.centreLongitude?.() || 0;
      AtlasEditorBridge.frameMapPoint(AtlasFlatWorld3d.layoutFromShare({fx: 0.3, fy: 0.6}, rect, turn, true), 3);
      return AtlasFlatWorld3d.instance.viewCentre();
    }""")
    assert spot["fx"] == pytest.approx(0.3, abs=0.01) and spot["fy"] == pytest.approx(0.6, abs=0.01)
    _tool(page, '#btn-flat-explore3d')
    _ready(page)
    state = _state(page)
    assert state["ring"] and state["mode"] == "free" and not state["contextLost"]
    # The floor is cut into 12 to 24 arcs round the ring, and only some are in view.
    assert 12 <= state["chunks"] <= 24 * 4 and 0 < state["drawn"] <= state["chunks"]
    assert state["where"]["fx"] == pytest.approx(0.3, abs=0.01)
    assert state["where"]["fy"] == pytest.approx(0.6, abs=0.01)

    # A tenth of the way round, spinward, then back to the map.
    page.evaluate("""() => {
      const fly = AtlasFlythrough.current();
      fly.look({x: fly.state().camera.x + 1200000});
    }""")
    moved = _state(page)["where"]
    assert moved["fx"] == pytest.approx(0.4, abs=0.01)
    page.locator('[data-fly=mode]').select_option("arch")
    assert _state(page)["where"]["fx"] == pytest.approx(moved["fx"], abs=0.01)
    page.locator('[data-fly=keep]').click()
    page.locator('[data-fly-name="0"]').fill("West wall")
    page.locator('[data-fly=mode]').select_option("free")
    page.locator('[data-fly=keep]').click()
    assert page.locator('[data-fly-name="0"]').input_value() == "West wall"
    assert page.locator('[data-fly=views] img').first.evaluate("i => i.naturalWidth") > 0
    page.locator('[data-fly=back-map]').click()
    page.locator("#flythrough-dialog").wait_for(state="hidden")
    back = page.evaluate("() => AtlasFlatWorld3d.instance.viewCentre()")
    assert back["fx"] == pytest.approx(moved["fx"], abs=0.01)
    assert back["fy"] == pytest.approx(moved["fy"], abs=0.01)

    # The Arch: on the floor, looking up along the ring, saved as a PNG.
    _tool(page, '#btn-ringworld-arch')
    _ready(page)
    state = _state(page)
    assert state["mode"] == "arch" and state["camera"]["pitch"] > 0.5
    assert page.locator('#flythrough-dialog [data-fly="fov"]').input_value() == "100"
    with page.expect_download(timeout=120_000) as download:
        page.locator('#flythrough-dialog [data-fly="still"]').click()
    assert download.value.suggested_filename.endswith("-arch.png")
    saved = tmp_path / download.value.suggested_filename
    download.value.save_as(saved)
    assert saved.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    page.locator('#flythrough-dialog [data-fly="close"]').click()
    page.locator("#flythrough-dialog").wait_for(state="hidden")

    _rim_transit(atlas_page)


def _setup(page):
    if not page.locator('#travel-solve').is_visible():
        page.locator('#travel-setup-toggle').click()
    page.locator('#travel-solve').wait_for(state="visible")


def _solve(page, path):
    _setup(page)
    with page.expect_response(lambda response: response.request.method == "POST"
                              and response.url.split("?")[0].endswith(path)) as answer:
        page.locator('#travel-solve').click()
    return answer.value.request.post_data_json, answer.value.json()


def _rim_reach(rim):
    """The last listed place the rim transit reaches from the first. A town on
    an islet between the spokes, out in the open sea, has no rim route (the
    ring's 1.1.5 model put the archipelago's last-listed town on one)."""
    from world.paths import worlds_root
    from world.travel import solve_travel_route
    from world.travel_ground import TravelRouteUnavailable

    world_dir = str(Path(worlds_root()) / WORLD_ID)
    for end in reversed(rim[1:]):
        try:
            solve_travel_route(world_dir, rim[0], end, mode="rim")
        except TravelRouteUnavailable:
            continue
        return end
    raise AssertionError("no place on the ring is reached by its rim transit")


def _rim_transit(atlas_page):
    """Journey Lab's Rim transit speed: shown only while a leg rides the rim
    transit (the Mode, or a stop's Getting there), starting at the world's
    pace, and sent with the journey or the itinerary."""
    page = atlas_page.page
    atlas_page.open_workspace("world", "travel")
    # The Lab opens on a suggested journey's result; the setup is a click away.
    page.locator('#travel-route-overlay .travel-route-line').first.wait_for(state="attached")
    _setup(page)
    rim = page.evaluate("() => state.travelCatalog.places.filter(p => p.modes.includes('rim')).map(p => p.id)")
    page.locator('#travel-start').select_option(rim[0])
    page.locator('#travel-end').select_option(_rim_reach(rim))
    field = page.locator('#travel-rim-speed-field')
    page.locator('#travel-mode').select_option('foot')
    expect(field).to_be_hidden()
    page.locator('#travel-mode').select_option('rim')
    expect(field).to_be_visible()
    expect(page.locator('#travel-rim-speed')).to_have_value("600")
    sent, first = _solve(page, "/travel/route")
    assert sent["rim_kmh"] == 600
    _setup(page)
    page.locator('#travel-rim-speed').fill("1200")
    sent, second = _solve(page, "/travel/route")
    assert sent["rim_kmh"] == 1200 and second["travel_days"] < first["travel_days"]

    # Stops on the way: a round trip out by the rim to the nearest place and
    # home on foot, so only a stop's leg rides the rim transit.
    _setup(page)
    near = page.evaluate("""(start) => {
      const places = state.travelCatalog.places, home = places.find(p => p.id === start);
      return places.filter(p => p.id !== start && p.modes.includes('rim') && p.modes.includes('foot'))
        .sort((a, b) => Math.hypot(a.row - home.row, a.col - home.col) - Math.hypot(b.row - home.row, b.col - home.col))[0].id;
    }""", rim[0])
    page.locator('#travel-end').select_option(rim[0])
    page.locator('#travel-mode').select_option('foot')
    expect(field).to_be_hidden()
    page.locator('#travel-itinerary > summary').click()
    page.locator('#travel-add-stop').click()
    page.locator('[data-travel-stop-place]').last.select_option(near)
    stop = page.locator('[data-travel-stop-mode]').last
    stop.select_option('rim')
    expect(field).to_be_visible()
    sent, _ = _solve(page, "/travel/itinerary")
    assert sent["rim_kmh"] == 1200
    _setup(page)
    page.locator('[data-travel-stop-remove]').last.click()
    expect(field).to_be_hidden()


@pytest.mark.viewports('desktop', reason='one habitat build and a WebGL view; the layout is not the point')
def test_a_small_habitat_cylinder_is_flown_inside_its_radius(atlas_page):
    world_dir = _build_ring(HABITAT_ID, HABITAT_NAME, **HABITAT)
    try:
        _habitat(atlas_page)
    finally:
        atlas_page.leave()
        shutil.rmtree(world_dir, ignore_errors=True)


def _habitat(atlas_page):
    page = _open(atlas_page, HABITAT_NAME)
    page.evaluate("""() => {
      window.webglEvents = [];
      window.pywebview = { api: {
        record_webgl: (event, view, info) => {
          window.webglEvents.push({event, view, info});
          return Promise.resolve({ok: true});
        },
        graphics_settings: () => Promise.resolve({supported: true, next: false}),
        set_safe_graphics: on => Promise.resolve({ok: true, next: on}),
      } };
    }""")
    # Framed over land on the far side of the sheet's middle; 3D opens there.
    page.evaluate("""() => {
      const rect = AtlasMapGeometry.geoRectInLayout(document.getElementById('active-map-img'), null);
      const turn = AtlasMapProjection?.centreLongitude?.() || 0;
      AtlasEditorBridge.frameMapPoint(AtlasFlatWorld3d.layoutFromShare({fx: 0.85, fy: 0.5}, rect, turn, true), 3);
    }""")
    _tool(page, '#btn-flat-explore3d')
    _ready(page)
    state = _state(page)
    limits = state["limits"]
    # Scaled from its 4 km radius: never past the axis, a 40 m Arch eye, and
    # the relief true to scale (its rims reach the axis).
    assert limits["ceiling"] == pytest.approx(3880, abs=1)
    assert limits["eye"] == pytest.approx(40, abs=0.01)
    assert page.locator('#flythrough-dialog [data-fly="exaggeration"]').input_value() == "1"
    assert state["where"]["fx"] == pytest.approx(0.85, abs=0.01)
    assert state["camera"]["y"] < 1000 and 0 < state["drawn"] <= state["chunks"]

    # Holding E climbs to the ceiling and no further; Home's overview, out
    # past the end wall, stays on this side of the axis too.
    canvas = page.locator('#flythrough-dialog [data-fly="canvas"]')
    canvas.focus()
    page.keyboard.down("KeyE")
    try:
        page.wait_for_function("() => AtlasFlythrough.current().state().camera.y >= 3000", timeout=30_000)
    finally:
        page.keyboard.up("KeyE")
    page.evaluate("() => AtlasFlythrough.current().look({y: 1e6})")
    assert _state(page)["camera"]["y"] == pytest.approx(limits["ceiling"])
    page.keyboard.press("Home")
    page.wait_for_function("() => AtlasFlythrough.current().state().camera.yaw === 0")
    assert _state(page)["camera"]["y"] <= limits["ceiling"]

    # A tenth of the way round and back to the map there.
    page.evaluate("() => AtlasFlythrough.current().look({x: 8796 + 2513, z: 0, y: 300})")
    moved = _state(page)["where"]
    assert moved["fx"] == pytest.approx(0.95, abs=0.01)
    page.locator('#flythrough-dialog [data-fly="close"]').click()
    page.locator("#flythrough-dialog").wait_for(state="hidden")
    back = page.evaluate("() => AtlasFlatWorld3d.instance.viewCentre()")
    assert back["fx"] == pytest.approx(moved["fx"], abs=0.01)

    # The Arch from the map's middle: standing 40 m over the floor.
    _tool(page, '#btn-ringworld-arch')
    _ready(page)
    state = _state(page)
    assert state["mode"] == "arch" and state["camera"]["pitch"] > 0.5
    assert state["camera"]["y"] < limits["ceiling"]
    opened = page.evaluate("window.webglEvents[0]")
    assert opened["event"] == "opened" and opened["view"] == "ring"
    assert "WebGL 2" in opened["info"]["version"]
    software = page.locator('#flythrough-dialog [data-fly="software-graphics"]')
    assert software.is_visible() == opened["info"]["software"]
    safe = page.locator('#flythrough-dialog [data-fly="safe-graphics"]')
    expect(safe).to_be_hidden()
    canvas.dispatch_event("webglcontextlost")
    expect(safe).to_be_visible()
    assert page.evaluate("window.webglEvents.at(-1).event") == "lost"
    safe.click()
    expect(page.locator('[data-fly="message-text"]')).to_contain_text("Safe graphics is on")
    page.locator('#flythrough-dialog [data-fly="close"]').click()
    page.locator("#flythrough-dialog").wait_for(state="hidden")


@pytest.mark.viewports('compact', reason='the phone layout, where the ring card covered the map')
def test_a_tap_on_a_ring_map_opens_the_inspector_and_the_arch_on_a_phone(atlas_page):
    world_dir = _build_ring()
    try:
        _phone(atlas_page)
    finally:
        atlas_page.leave()
        shutil.rmtree(world_dir, ignore_errors=True)


def _phone(atlas_page):
    page = _open(atlas_page, WORLD_NAME)
    # The card is put away (its toggle brings it back), and the Planet pill
    # a ring has no use for no longer sits over the map.
    expect(page.locator('#flat-world-card')).to_be_hidden()
    expect(page.locator('#world-planet')).to_be_hidden()
    # A tap in the middle of the map, where the card stood.
    image = page.locator('#active-map-img')
    box = image.bounding_box()
    centre = page.locator('#map-container').bounding_box()
    y = min(max(centre["y"] + centre["height"] / 2, box["y"] + 4), box["y"] + box["height"] - 4)
    image.dblclick(position={"x": box["width"] / 2, "y": y - box["y"]})
    expect(page.locator('#cell-inspector')).to_be_visible()
    arch = page.locator('#btn-cell-arch')
    expect(arch).to_be_visible()
    arch.click()
    _ready(page)
    state = _state(page)
    assert state["ring"] and state["mode"] == "arch"
    page.locator('#flythrough-dialog [data-fly="close"]').click()
    page.locator("#flythrough-dialog").wait_for(state="hidden")


@pytest.mark.viewports('desktop', reason='one ring build and a WebGL export; the layout is not the point')
def test_a_ringworld_shows_its_terrain_in_3d_terrain(atlas_page, tmp_path):
    """World › 3D terrain draws the ring's own strip, rather than the globe
    view or an empty canvas (OWNER REPORT 9 Dec)."""
    world_dir = _build_ring()
    try:
        page = _open(atlas_page, WORLD_NAME)
        atlas_page.open_world_tool('#btn-open-voxels')
        dialog = page.locator('#voxel-dialog')
        expect(dialog).to_have_attribute('data-ready', 'true', timeout=120_000)
        expect(page.locator('#voxel-export')).to_be_enabled()
        expect(page.locator('#voxel-stats')).to_contain_text('Whole world')
        stats = page.locator('#voxel-stats').inner_text()
        assert int(re.search(r'([\d,]+) triangles', stats)[1].replace(',', '')) > 1000
        # The camera's buttons are read on their own ground in the light theme.
        for theme in ('parchment-light', 'cartovox-dark'):
            before = page.evaluate('() => document.documentElement.dataset.theme || ""')
            page.evaluate('theme => { document.documentElement.dataset.theme = theme; }', theme)
            page.wait_for_timeout(400)
            ink, ground = page.locator('.voxel-stage-actions .btn').first.evaluate(
                'el => [getComputedStyle(el).color, getComputedStyle(el).backgroundColor]')
            assert _contrast(ink, ground) >= 4.5, (theme, ink, ground)
            page.evaluate('theme => { document.documentElement.dataset.theme = theme; }', before)
        # A sheet has no globe: the planet view is not offered, and the note
        # beside the view style says why.
        assert page.evaluate(
            'document.querySelector("#voxel-surface option[value=planet]").hidden')
        expect(page.locator('#voxel-surface-note')).to_contain_text(
            'Planet view needs a globe world')
        # The strip draws real relief: the exported picture is not blank.
        with page.expect_download(timeout=120_000) as download:
            page.locator('#voxel-export').click()
        output = tmp_path / 'ring-terrain.png'
        download.value.save_as(output)
        from PIL import Image, ImageStat
        image = Image.open(output).convert('RGB')
        assert image.width > 250 and image.height > 200
        assert max(ImageStat.Stat(image).stddev) > 10
        # The voxel model of the same strip builds too; the rim walls are
        # columns at its long edges.
        page.locator('#voxel-surface').select_option('voxel')
        expect(dialog).to_have_attribute('data-ready', 'true', timeout=120_000)
        expect(page.locator('#voxel-stats')).to_contain_text('exposed faces')
        page.locator('#voxel-close').click()
        expect(dialog).not_to_be_visible()
    finally:
        atlas_page.leave()
        shutil.rmtree(world_dir, ignore_errors=True)


@pytest.mark.viewports('desktop', reason='one ring build; the words are the point, not the layout')
def test_a_ringworlds_panels_say_what_they_cannot_read_yet(atlas_page):
    """World facts and Tectonics stood empty on a ring, Deposits blamed its
    rock, the Advisor reported checks nobody ran, and Measure gave the belt
    a planet's radius."""
    world_dir = _build_ring()
    try:
        page = _open(atlas_page, WORLD_NAME)
        for button, said in (('#btn-world-facts', '#world-facts-panel'),
                             ('#btn-director-audit', '#director-audit-summary'),
                             ('#btn-deposits', '#deposits-summary'),
                             ('#btn-planet-advisor', '#planet-advisor-panel .advisor-verdict')):
            atlas_page.open_world_tool(button)
            expect(page.locator(said)).to_contain_text('Not on flat worlds yet')
            if button == '#btn-deposits':
                expect(page.locator('#deposits-search')).to_be_hidden()
        expect(page.locator('#planet-advisor-panel')).not_to_contain_text('No flagged issues')
        atlas_page.open_world_tool('#btn-map-measure')
        panel = page.locator('#map-measure-panel')
        expect(panel).to_contain_text(re.compile(r'World [\d\s,]+km × [\d\s,]+km'))
        expect(panel).not_to_contain_text('radius')
    finally:
        atlas_page.leave()
        shutil.rmtree(world_dir, ignore_errors=True)
