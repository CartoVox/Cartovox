"""Ring System View (K10b) browser journeys:
- Opening a 3-ring system lands on the 3D System view by default and draws
  (non-empty draw count), play advances time, hover reads ring facts, click
  a ring opens its map, Esc returns to System view, and switching off
  "Open on System view" persists per world across reloads.
- A single ringworld and a planet keep opening directly on their maps.
- Title screen shows all rings of a ring system (3D still under reduced motion
  / software GL, turning nested rings on GPU).
- Zero clipped text across desktop, laptop, compact and docked viewports,
  German translations, light/dark themes, Essentials on/off, and reduced motion.
"""
from __future__ import annotations

import shutil

import pytest
from playwright.sync_api import expect

from browser_helpers import show_flat_world_card, wait_until
from clipped_text import format_rows, scan

pytestmark = pytest.mark.e2e


def _build_fast_world(page, payload: dict, timeout: int = 300) -> str:
    """Kick off a fast minimal-lore flat/ring build and wait until ready."""
    started = page.evaluate(
        """async body => {
          const resp = await fetch('/api/flat-world/build', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify(body),
          });
          return [resp.status, await resp.json()];
        }""",
        payload,
    )
    assert started[0] == 200, started
    world_id = started[1]["world_id"]
    wait_until(
        lambda: page.evaluate(
            """async id => (await (await fetch('/api/worlds')).json())
              .worlds.some(w => w.id === id && w.ready)""",
            world_id,
        ),
        lambda: f"world {world_id} to finish building",
        timeout=timeout,
    )
    return world_id


def _find_ring_hit_point(page, target_ring_id: str | None = None) -> dict:
    """Scan a coarse grid over #ring-system-canvas using the app's own exact
    ray-cylinder picker so mouse hover/click lands reliably on a real ring."""
    return page.evaluate(
        """targetId => {
          const canvas = document.getElementById('ring-system-canvas');
          const M = window.CartoVoxRingSystemMath;
          const view = window.AtlasRingSystemView?.instance;
          const opened = window.AtlasFlatWorldMap?.instance?.opened?.();
          const sys = opened?.card?.ring_system || opened?.world?.ring_system;
          if (!canvas || !M || !view || !sys) return null;
          const rect = canvas.getBoundingClientRect();
          const stats = view.stats();
          const prep = M.prepareSystem(sys);
          const states = M.evaluateSystem(prep, stats.day, { includeSpin: true });
          const cam = window.AtlasRingSystemView.DEFAULT_CAMERA;
          const eye = window.AtlasRingSystemView.orbitEye(cam);
          const aspect = rect.width / Math.max(1, rect.height);
          const effFov = aspect >= 1 ? cam.fov : 2 * Math.atan(Math.tan(cam.fov * 0.5) / Math.max(aspect, 0.25));
          for (let gy = 0.22; gy <= 0.78; gy += 0.04) {
            for (let gx = 0.20; gx <= 0.80; gx += 0.04) {
              const ndcX = gx * 2 - 1;
              const ndcY = 1 - gy * 2;
              const ray = M.cameraRay(eye, [0, 0, 0], [0, 1, 0], effFov, aspect, ndcX, ndcY);
              const hit = M.pickRing(ray.origin, ray.direction, prep, states);
              if (hit && (!targetId || hit.id === targetId)) {
                return {
                  x: rect.left + gx * rect.width,
                  y: rect.top + gy * rect.height,
                  ringId: hit.id,
                  ringName: hit.ring.name,
                };
              }
            }
          }
          return null;
        }""",
        target_ring_id,
    )


#: The three-ring fixture the System view journey and the hover-explanation
#: audit both build: Inner/Middle/Outer bands round a central G star. Shared
#: so the audit's surfaces are exactly the world the feature journey proves.
SYSTEM_VIEW_WORLD = {
    "kind": "ring_system",
    "name": "Gimbal Tri-Ring",
    "preset": "crossed",
    "seed": 77,
    "detail": "sketch",
    "shared_story": False,
    "clock": {"syzygy_days": 360, "precession_enabled": True, "eclipses_enabled": True},
    "star": {"light_source": "central", "star_type": "g", "stellar_irradiance_wm2": 825},
    "rings": [
        {
            "id": "ring-1", "name": "Inner Band", "role": "inner", "seed": 77, "detail": "sketch",
            "plane": {"tilt_deg": 48, "node_deg": 0, "precession_k": 31},
            "settings": {"generated_lore": "none", "civilisation": "authored",
                         "realm_source": "authored", "generated_languages": False,
                         "flat_width_km": 14000, "flat_height_km": 1200, "ring_landform": "spine"},
        },
        {
            "id": "ring-2", "name": "Middle Band", "role": "primary", "seed": 178, "detail": "sketch",
            "plane": {"tilt_deg": 24, "node_deg": 90, "precession_k": 17},
            "settings": {"generated_lore": "none", "civilisation": "authored",
                         "realm_source": "authored", "generated_languages": False,
                         "flat_width_km": 22000, "flat_height_km": 1400, "ring_landform": "continental"},
        },
        {
            "id": "ring-3", "name": "Outer Band", "role": "outer", "seed": 279, "detail": "sketch",
            "plane": {"tilt_deg": 0, "node_deg": 0, "precession_k": 0},
            "settings": {"generated_lore": "none", "civilisation": "authored",
                         "realm_source": "authored", "generated_languages": False,
                         "flat_width_km": 32000, "flat_height_km": 1600, "ring_landform": "archipelago"},
        },
    ],
}


@pytest.mark.viewports("desktop")
def test_three_ring_system_default_view_play_click_esc_and_setting_holds(atlas_page, atlas_server):
    """Core K10b journey: open a 3-ring system -> System view is default and
    draws -> play advances time -> hover reads facts -> click opens ring map
    -> Esc returns -> switch-off setting holds across reload -> title shows all rings."""
    page = atlas_page.page
    world_id = _build_fast_world(page, SYSTEM_VIEW_WORLD)
    world_dir = atlas_server.world_dir.parent / world_id
    try:
        # Reload Library and verify the 3-ring system card + 3D card-picture.
        atlas_page.reload()
        card = page.locator("#archive-grid .world-card", has_text="Gimbal Tri-Ring")
        expect(card).to_be_visible(timeout=30_000)
        expect(card).to_contain_text("Ring system · 3 rings")
        card_resp = page.request.get(atlas_server.url.rstrip("/") + f"/api/worlds/{world_id}/card-picture?size=720")
        assert card_resp.status == 200
        assert card_resp.headers.get("content-type", "").startswith("image/webp")

        # 1. Open from Library -> System view is the DEFAULT view and draws!
        card.locator(".card-media-open").click()
        sys_view = page.locator("#ring-system-view")
        expect(sys_view).to_be_visible(timeout=30_000)
        expect(page.locator("#ring-system-picker")).to_be_visible()
        expect(page.locator("#btn-ring-system-view")).to_have_attribute("aria-pressed", "true")
        expect(page.locator("#ring-system-picker .ring-system-picker-btn")).to_have_count(3)

        page.wait_for_function(
            "() => Number(document.getElementById('ring-system-canvas')?.dataset.drawCount || 0) >= 1",
            timeout=20_000,
        )
        stats_initial = page.evaluate("() => window.AtlasRingSystemView.instance.stats()")
        assert stats_initial["visible"] is True
        assert stats_initial["ringCount"] == 3
        assert stats_initial["renderer"]["drawCount"] >= 1

        # Every interactive control in the System view explains itself on hover
        # (ui-hints promotes native title attributes into data-tip at runtime).
        missing_titles = page.evaluate("""() => {
          const tip = el => ((el?.getAttribute('title') || el?.getAttribute('data-tip') || '').trim());
          const ids = ['btn-ring-system-view', 'rsv-play', 'rsv-speed', 'rsv-scrubber',
                       'rsv-date', 'rsv-explore3d', 'rsv-reset'];
          const missing = ids.filter(id => !tip(document.getElementById(id)));
          for (const id of ['rsv-eclipses', 'rsv-default-open']) {
            const input = document.getElementById(id);
            const label = input?.closest('label');
            if (!tip(label) && !tip(input)) missing.push(id);
          }
          const cardRow = document.getElementById('flat-card-system-default-row');
          if (!tip(cardRow)) missing.push('flat-card-system-default-row');
          return missing;
        }""")
        assert missing_titles == [], f"Controls missing hover tip: {missing_titles}"

        # 2. Play advances time and updates the world's calendar date readout.
        play_btn = page.locator("#rsv-play")
        if play_btn.get_attribute("aria-pressed") != "true":
            play_btn.click()
        expect(play_btn).to_have_attribute("aria-pressed", "true")
        day_before = page.evaluate("() => window.AtlasRingSystemView.instance.stats().day")
        page.wait_for_function(
            "prev => window.AtlasRingSystemView.instance.stats().day > prev + 0.05",
            arg=day_before,
            timeout=10_000,
        )
        day_after = page.evaluate("() => window.AtlasRingSystemView.instance.stats().day")
        assert day_after > day_before

        # Pause, switch speed, scrub across the realignment period.
        play_btn.click()
        expect(play_btn).to_have_attribute("aria-pressed", "false")
        page.locator("#rsv-speed").select_option("year")
        page.locator("#rsv-speed").select_option("real")
        page.locator("#rsv-speed").select_option("day")
        page.locator("#rsv-scrubber").fill("500")
        page.locator("#rsv-scrubber").dispatch_event("input")
        assert abs(page.evaluate("() => window.AtlasRingSystemView.instance.stats().day") - 180.0) < 2.0
        expect(page.locator("#rsv-date")).not_to_be_empty()

        # Keyboard orbit / zoom / play-pause and reset keep controls responsive.
        page.locator("#ring-system-canvas").focus()
        yaw_before = page.evaluate("() => window.AtlasRingSystemView.instance.stats().camera.yaw")
        page.keyboard.press("ArrowRight")
        yaw_after = page.evaluate("() => window.AtlasRingSystemView.instance.stats().camera.yaw")
        assert abs(yaw_after - yaw_before) > 0.01

        # 3. Hover a ring on the 3D canvas -> tooltip names the ring, radius, width, tilt & day length.
        page.locator("#rsv-reset").click()
        hit = _find_ring_hit_point(page)
        assert hit is not None, "Expected to find a visible ring pixel on the 3D canvas"
        page.mouse.move(hit["x"], hit["y"])
        tooltip = page.locator("#ring-system-tooltip")
        expect(tooltip).to_be_visible(timeout=5_000)
        expect(tooltip).to_contain_text(hit["ringName"])
        expect(tooltip).to_contain_text("°")

        # 4. Click that ring -> descends and opens its 2D ring map.
        page.mouse.click(hit["x"], hit["y"])
        expect(sys_view).to_be_hidden(timeout=15_000)
        expect(page.locator("#active-map-img")).to_be_visible(timeout=15_000)
        expect(page.locator("#btn-ring-system-view")).to_have_attribute("aria-pressed", "false")

        # 5. Esc from the ring map returns to the System view.
        page.locator("#map-viewport").focus()
        page.keyboard.press("Escape")
        expect(sys_view).to_be_visible(timeout=10_000)
        expect(page.locator("#btn-ring-system-view")).to_have_attribute("aria-pressed", "true")

        # Flying down the centre of a narrow belt must fetch detail from its
        # own tile grid. A globe-sized grid asks for rows beyond the belt.
        tiles = []
        page.on("response", lambda r: tiles.append(r) if "/map-tile?view=flat_relief" in r.url else None)
        page.locator("#rsv-explore3d").click()
        flight = page.locator("#flythrough-dialog")
        expect(flight).to_have_attribute("data-ready", "true", timeout=30_000)
        if stats_initial["renderer"]["backend"] == "webgl2":
            assert tiles and all(r.ok or r.status == 304 for r in tiles), [(r.status, r.url) for r in tiles]
        page.keyboard.press("Escape")
        expect(flight).to_be_hidden()
        if not sys_view.is_visible():
            page.locator("#btn-ring-system-view").click()
        expect(sys_view).to_be_visible()

        # 5b. Scroll-out from the ring map at minimum zoom also returns to the System view.
        page.locator("#btn-ring-system-view").click()
        expect(sys_view).to_be_hidden(timeout=10_000)
        # Step 4 framed the clicked ring at zoom 1.4; reset/scroll to minimum zoom first.
        page.locator("#btn-zoom-reset").click()
        page.wait_for_function("() => (window.AtlasEditorBridge?.state?.mapZoom ?? 1) <= 1.02", timeout=5_000)
        vp_box = page.locator("#map-viewport").bounding_box()
        assert vp_box is not None
        page.mouse.move(vp_box["x"] + vp_box["width"] * 0.5, vp_box["y"] + vp_box["height"] * 0.5)
        page.mouse.wheel(0, 240)
        expect(sys_view).to_be_visible(timeout=10_000)

        # 6. Switch off "Open on System view" -> setting persists per world across reload!
        default_box = page.locator("#rsv-default-open")
        expect(default_box).to_be_checked()
        default_box.uncheck()
        expect(default_box).not_to_be_checked()

        atlas_page.reload()
        card2 = page.locator("#archive-grid .world-card", has_text="Gimbal Tri-Ring")
        expect(card2).to_be_visible(timeout=30_000)
        card2.locator(".card-media-open").click()
        expect(page.locator("#ring-system-picker")).to_be_visible(timeout=30_000)
        expect(page.locator("#active-map-img")).to_be_visible(timeout=20_000)
        expect(page.locator("#ring-system-view")).to_be_hidden()

        # The ring card keeps the switch-off toggle reachable so the author can turn it back on.
        show_flat_world_card(page)
        card_default = page.locator("#flat-card-system-default")
        expect(card_default).to_be_visible()
        expect(card_default).not_to_be_checked()
        card_default.check()
        expect(card_default).to_be_checked()

        # 7. Title screen carries all 3 rings for the multi-ring system!
        page.evaluate("id => localStorage.setItem('fantasymap.activeWorldId', id)", world_id)
        page.evaluate("() => sessionStorage.removeItem('cartovox.titleScreenSeen')")
        atlas_page.reload()
        page.locator("#title-screen").wait_for(state="visible", timeout=20_000)
        page.locator("#title-screen[data-title-ring]").wait_for(state="attached", timeout=30_000)
        title_info = page.evaluate("""() => {
          const sheet = getComputedStyle(document.documentElement).getPropertyValue('--title-sheet');
          const screen = document.getElementById('title-screen');
          return {
            shape: document.documentElement.dataset.titleShape,
            ringState: screen.dataset.titleRing,
            ringCount: screen.dataset.titleRingCount || '',
            sheet,
          };
        }""")
        assert title_info["shape"] == "plate", title_info
        assert title_info["ringState"] in ("sheet", "band"), title_info
        if title_info["ringState"] == "band":
            assert title_info["ringCount"] == "3", title_info
        else:
            # Software GL / reduced motion still uses the all-rings 3D picture!
            assert "card-picture" in title_info["sheet"] or "title-picture" in title_info["sheet"], title_info
    finally:
        page.evaluate("() => { localStorage.removeItem('fantasymap.activeWorldId'); localStorage.removeItem('cartovox.ringSystemDefaultView.v1'); }")
        atlas_page.leave()
        if world_dir.exists():
            shutil.rmtree(world_dir, ignore_errors=True)


@pytest.mark.viewports("desktop")
def test_single_ring_and_planet_still_open_on_their_maps(atlas_page, atlas_server):
    """Planets and single-ring habitats keep their home-map default and never
    open the System view."""
    page = atlas_page.page

    # 1. Planet opens directly on its map, System view stays hidden.
    atlas_page.open_fixture_world()
    expect(page.locator("#active-map-img")).to_be_visible(timeout=20_000)
    expect(page.locator("#ring-system-view")).to_be_hidden()
    expect(page.locator("#ring-system-picker")).to_be_hidden()

    # 2. Single ringworld opens directly on its flat map, System view stays hidden.
    ring_id = _build_fast_world(
        page,
        {
            "kind": "ringworld",
            "name": "Solo Ringworld",
            "seed": 41,
            "detail": "sketch",
            "settings": {
                "generated_lore": "none",
                "civilisation": "authored",
                "realm_source": "authored",
                "generated_languages": False,
            },
        },
    )
    ring_dir = atlas_server.world_dir.parent / ring_id
    try:
        atlas_page.reload()
        card = page.locator("#archive-grid .world-card", has_text="Solo Ringworld")
        expect(card).to_be_visible(timeout=30_000)
        card.locator(".card-media-open").click()
        expect(page.locator("#active-map-img")).to_be_visible(timeout=20_000)
        expect(page.locator("#ring-system-view")).to_be_hidden()
        expect(page.locator("#ring-system-picker")).to_be_hidden()
        expect(page.locator("#btn-ring-system-view")).to_be_hidden()
    finally:
        atlas_page.leave()
        if ring_dir.exists():
            shutil.rmtree(ring_dir, ignore_errors=True)


def test_system_view_has_no_clipped_text_across_viewports_german_themes_and_reduced_motion(atlas_page):
    """5-ring crossed-gimbal system in System view must show zero clipped text at
    desktop, laptop, compact and docked widths, in German and English, in dark
    and light themes, with Essentials on/off, and respect reduced motion."""
    page = atlas_page.page
    atlas_page.open_fixture_world()
    tiny_png = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
        b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    page.route(
        "**/api/worlds/rsv-layout-check/**",
        lambda route: route.fulfill(
            status=200,
            content_type="image/png" if ".png" in route.request.url or "title-picture" in route.request.url else "application/json",
            body=tiny_png if (".png" in route.request.url or "title-picture" in route.request.url) else "{}",
        ),
    )

    page.evaluate("""() => {
      const rings = [
        {id: 'ring-1', name: 'First Band', role: 'inner', radius_km: 2546, width_km: 1000, mapped_length_km: 16000, plane: {tilt_deg: 54, node_deg: 0, precession_k: 31}, spin: {hours: 1.0, direction: 'prograde'}},
        {id: 'ring-2', name: 'Second Band', role: 'middle', radius_km: 3342, width_km: 1000, mapped_length_km: 21000, plane: {tilt_deg: 40, node_deg: 72, precession_k: 23}, spin: {hours: 1.15, direction: 'prograde'}},
        {id: 'ring-3', name: 'Third Band', role: 'primary', radius_km: 4218, width_km: 1000, mapped_length_km: 26500, plane: {tilt_deg: 26, node_deg: 144, precession_k: 17}, spin: {hours: 1.3, direction: 'prograde'}},
        {id: 'ring-4', name: 'Fourth Band', role: 'middle', radius_km: 5105, width_km: 1000, mapped_length_km: 32075, plane: {tilt_deg: 14, node_deg: -144, precession_k: 11}, spin: {hours: 1.43, direction: 'prograde'}},
        {id: 'ring-5', name: 'Fifth Band', role: 'outer', radius_km: 6048, width_km: 1000, mapped_length_km: 38000, plane: {tilt_deg: 0, node_deg: 0, precession_k: 0}, spin: {hours: 1.56, direction: 'prograde'}},
      ];
      const sys = {
        name: 'Gimbal Five-Ring Array', active_ring_id: 'ring-3', primary_ring_id: 'ring-3', ring_count: 5,
        star: {light_source: 'central', star_type: 'g', stellar_irradiance_wm2: 825},
        clock: {syzygy_days: 360, precession_enabled: true, eclipses_enabled: true},
        active_ring: rings[2], rings,
      };
      window.AtlasFlatWorldMap?.instance?.worldOpened({
        id: 'rsv-layout-check', ring_system: sys,
        flat_world: {
          sheet_km: [26500, 1000], edge: 'ring', grid: {width: 360, height: 180, cell_km: 15},
          ringworld: {
            circumference_km: 26500, mapped_length_km: 26500, physical_circumference_km: 26500,
            width_km: 1000, radius_km: 4218, gravity_ms2: 9.81, rotation_hours: 1.3,
            rotation_direction: 'prograde', screens: 1, rim_height_m: 50000, lamp_wm2: 825,
            cycle_hours: 24, daylight_fraction: 0.5,
          },
          ring_system: sys,
        },
      }, { fresh: true, changedWorld: true });
    }""")

    expect(page.locator("#ring-system-view")).to_be_visible()
    page.wait_for_function(
        "() => Number(document.getElementById('ring-system-canvas')?.dataset.drawCount || 0) >= 1",
        timeout=15_000,
    )

    orig = page.viewport_size
    try:
        # Check English + Dark theme at current viewport (desktop, laptop, or compact).
        rows_en = scan(page)
        assert not rows_en, f"Clipped text in System view (EN dark):\n{format_rows(rows_en)}"

        # Switch to German (longest interface strings), Light theme, Reduced motion,
        # and Essentials surface via the live app-settings store.
        page.evaluate("""() => {
          window.atlasAppSettings.set({
            appearance: { language: 'de', theme: 'atlas-light', motion: 'reduced' },
            workspace: { surface: 'essentials' },
          });
        }""")
        expect(page.locator("#btn-ring-system-view")).to_have_text("Systemansicht", timeout=10_000)
        # Reduced motion pauses automatic playback while keeping the drawn frame visible.
        assert page.evaluate("() => window.AtlasRingSystemView.instance.stats().playing") is False
        rows_de = scan(page)
        assert not rows_de, f"Clipped text in System view (DE light essentials):\n{format_rows(rows_de)}"

        # Docked narrow desktop width (900x720) in German must also have zero clipped text.
        page.set_viewport_size({"width": 900, "height": 720})
        rows_docked = scan(page)
        assert not rows_docked, f"Clipped text in System view (DE docked 900x720):\n{format_rows(rows_docked)}"
    finally:
        if orig:
            page.set_viewport_size(orig)
        page.evaluate("""() => {
          window.atlasAppSettings?.set?.({
            appearance: { language: 'en', theme: 'atlas-dark', motion: 'system' },
            workspace: { surface: 'everything' },
          });
        }""")


@pytest.mark.viewports("desktop", "minimum")
def test_system_view_parks_the_band_toolbar_and_active_grid(atlas_page, atlas_server):
    page = atlas_page.page
    key = _build_fast_world(page, SYSTEM_VIEW_WORLD)
    try:
        atlas_page.reload()
        page.locator(f'#archive-grid button.card-media-open[data-world-id="{key}"]').click(timeout=20000)
        system = page.locator("#ring-system-view")
        toggle = page.locator("#btn-ring-system-view")
        expect(system).to_be_visible(timeout=30_000)
        page.wait_for_function("Number(document.querySelector('#ring-system-canvas')?.dataset.drawCount) > 0")
        expect(toggle).to_have_attribute("data-tip", "Open a band to use the map tools and change the map’s appearance.")
        expect(page.locator("#map-dock")).to_be_hidden()
        toggle.click()
        expect(system).to_be_hidden()
        atlas_page.wait_for_map_ready()
        if page.locator("#btn-close-flat-world").is_visible():
            page.locator("#btn-close-flat-world").click()
        from test_map_tool_audit_flow import _appearance
        for control, overlay in (("#btn-map-grid", ".map-grid-card"), ("#btn-map-split", ".map-split-labels")):
            _appearance(page, control)
            aid = page.locator("#map-viewport > " + overlay)
            expect(aid).to_be_visible()
            toggle.click()
            expect(system).to_be_visible()
            for selector in ("#map-dock", "#map-dock-corner", "#map-dock-readout",
                             "#map-tile-progress", ".map-grid-labels", ".map-split-divider"):
                expect(page.locator(selector)).to_be_hidden()
            expect(aid).to_be_hidden()
            toggle.click()
            expect(aid).to_be_visible()
            expect(page.locator("#map-dock")).to_be_visible()
            _appearance(page, control)
    finally:
        atlas_page.leave()
        shutil.rmtree(atlas_server.world_dir.parent / key)


@pytest.mark.viewports("desktop", "minimum")
def test_a_bands_continent_map_opened_over_the_system_view_keeps_its_dock(atlas_page, atlas_server):
    # Menu audit (1.2): a band's continent map opened over the System view
    # (World overview, Find places) left the System view open beneath it,
    # whose parked dock took the closer map's Map appearance, Export, Tools,
    # zoom and scale with it.
    from world import continent_generation, continents
    from world.ring_system import ring_dir

    page = atlas_page.page
    key = _build_fast_world(page, SYSTEM_VIEW_WORLD)
    try:
        world_dir = str(atlas_server.world_dir.parent / key)
        band = ring_dir(world_dir)  # the active band
        number = continents.list_continents(band)["continents"][0]["number"]
        continent_generation.generate(band, number, workers=2)
        atlas_page.reload()
        page.locator(f'#archive-grid button.card-media-open[data-world-id="{key}"]').click(timeout=20000)
        system = page.locator("#ring-system-view")
        expect(system).to_be_visible()
        expect(page.locator("#map-dock")).to_be_hidden()
        page.evaluate("n => AtlasContinentMaps.instance.openContinent(n)", number)
        page.wait_for_function(
            "() => { const s = document.getElementById('continent-stage');"
            " return s && !s.hidden && s.getAttribute('aria-busy') === 'false'; }", timeout=120_000)
        for selector in ("#map-dock", "#map-dock-corner", "#map-dock-readout"):
            expect(page.locator(selector)).to_be_visible()
        appearance = page.locator("#map-view-menu > summary")
        expect(appearance).to_be_visible()
        appearance.click()
        expect(page.locator("#map-view-menu")).to_have_attribute("open", "")
        appearance.click()
        page.evaluate("() => AtlasContinentMaps.instance.close()")
        expect(system).to_be_visible()
        expect(page.locator("#map-dock")).to_be_hidden()
    finally:
        atlas_page.leave()
        shutil.rmtree(atlas_server.world_dir.parent / key)
