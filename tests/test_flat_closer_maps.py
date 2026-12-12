"""Closer maps of a flat world: continent and region maps on the sheet
(world/flat_closer.py; docs/design/flat-worlds.md section 14)."""

import os

import numpy as np
import pytest

from world.config import PlanetConfig
from world.frames import LAEAFrame
from world.planar_grid import Sheet, current_sheet, measuring


@pytest.fixture(scope="module")
def flat_world(tmp_path_factory):
    from world.flat_world import build
    out = tmp_path_factory.mktemp("worlds") / "flat-closer"
    cfg = PlanetConfig(width=180, height=90, world_shape="flat", seed=11, out_dir=str(out),
                       flat_width_km=6000.0, flat_height_km=3000.0)
    build(cfg)
    return str(out)


def test_a_frame_on_a_sheet_is_a_straight_window_of_it():
    sheet = Sheet(6000.0, 4000.0)
    with measuring(sheet):
        frame = LAEAFrame(10.0, 20.0, 2.0, 50, 40, sheet.radius_km)
    assert frame.sheet == sheet
    x, y = frame.forward_km(np.array([10.0, 19.0]), np.array([20.0, 26.0]))
    # A degree of frame latitude is 4000/180 km, of longitude 6000/360 km.
    assert np.allclose(x, [0.0, 6.0 * 6000.0 / 360.0])
    assert np.allclose(y, [0.0, 9.0 * 4000.0 / 180.0])
    lat, lon = frame.inverse_km(x, y)
    assert np.allclose(lat, [10.0, 19.0]) and np.allclose(lon, [20.0, 26.0])
    # Every cell is the sheet's own size, and the frame scales on the sheet.
    assert np.allclose(frame.cell_width_km, 2.0) and np.allclose(frame.cell_height_km, 2.0)
    assert np.allclose(frame.cell_area_km2, 4.0)
    assert frame.scaled(2).sheet == sheet
    # Past the edge of a sheet that is not a torus a point reads the edge.
    lat, lon = frame.inverse_km(np.array([1.0e5]), np.array([1.0e5]))
    assert 89.99 < lat[0] < 90.0 and 179.99 < lon[0] < 180.0


def test_a_frame_on_a_torus_comes_round_the_other_side():
    sheet = Sheet(6000.0, 4000.0, wraps=True)
    frame = LAEAFrame(0.0, 179.0, 1.0, 10, 10, sheet.radius_km, sheet=sheet)
    lat, lon = frame.inverse_km(np.array([100.0]), np.array([0.0]))
    # 179 degrees and six more is 185: round the seam to -175.
    assert lon[0] == pytest.approx(-175.0)
    # The nearest way round: a point just across the seam is just east.
    x, _y = frame.forward_km(np.array([0.0]), np.array([-179.0]))
    assert x[0] == pytest.approx(2.0 / 360.0 * 6000.0)


def test_a_globe_frame_is_untouched():
    assert current_sheet() is None
    frame = LAEAFrame(45.0, 10.0, 5.0, 20, 20, 6371.0)
    assert frame.sheet is None
    x, y = frame.forward_km(np.array([46.0]), np.array([10.0]))
    assert x[0] == pytest.approx(0.0, abs=1e-9) and 110.0 < y[0] < 113.0


def test_a_region_is_framed_on_the_sheet_and_held_to_it(flat_world):
    from world import region_maps as rm
    from world.flat_closer import sheet_for
    sheet = sheet_for(flat_world)
    assert sheet == Sheet(6000.0, 3000.0)
    with measuring(sheet):
        spec = rm.build_spec(flat_world, {"kind": "centre", "lat": 0, "lon": 0, "width": 300,
                                          "height": 200, "unit": "km"})
        assert spec["frame"]["projection"] == "flat_sheet"
        assert spec["frame"]["sheet"] == {"width_km": 6000.0, "height_km": 3000.0, "wraps": False}
        assert spec["frame"]["bounds_km"] == [-150.0, 150.0, -100.0, 100.0]
        # A rectangle in frame degrees is centred on its box, straight km.
        rect = rm.shape_of(flat_world, rm.clean_extent(
            {"kind": "rectangle", "west": -10, "east": 10, "south": 20, "north": 30}))
        assert (rect.lat0, rect.lon0) == (25.0, 0.0)
        assert rect.bounds_km == pytest.approx((-6000 / 36, 6000 / 36, -3000 / 36, 3000 / 36))
        # Past the sheet's edge the outline is held to the sheet.
        edge = rm.shape_of(flat_world, rm.clean_extent(
            {"kind": "centre", "lat": 89, "lon": 0, "width": 400, "height": 400, "unit": "km"}))
        assert edge.bounds_km[3] == pytest.approx(1500.0 - 89 / 180 * 3000.0)
        # Its levels are the globe's nested steps.
        plan = rm.plan_level(flat_world, spec, "standard")
        assert plan["steps"][0].frame.sheet == sheet
        assert plan["steps"][0].frame.cell_km < rm.world_cell_km(plan["grid"])


def test_the_world_grid_of_a_flat_world_is_its_sheet(flat_world):
    from world.field_source import WorldFieldSource
    grid = WorldFieldSource(flat_world).frame.grid
    assert getattr(grid, "plane", False)
    assert grid.width_km == pytest.approx(6000.0)


def test_continents_are_framed_on_the_sheet(flat_world):
    from world import continents as cn
    listing = cn.list_continents(flat_world)
    assert listing["continents"], "the sheet's large landmasses are continents"
    row = listing["continents"][0]
    assert row["frame"]["projection"] == "flat_sheet"
    assert row["frame"]["sheet"]["width_km"] == pytest.approx(6000.0)
    cf = cn.frame_continent(flat_world, row["number"])
    assert cf.frame.sheet is not None and cf.tiles


def test_a_continent_is_built_finer_and_keeps_the_worlds_ground(flat_world):
    from world import continent_generation as cg
    from world import continents as cn
    from world.flat_closer import sheet_for
    number = cn.list_continents(flat_world)["continents"][0]["number"]
    with measuring(sheet_for(flat_world)):
        record = cg.generate(flat_world, number, workers=1)
        assert record["status"] == "generated"
        frame = cn.frame_continent(flat_world, number).frame
        got = cg.generated_fields(flat_world, number, ["elevation", "temp_annual"])
    with np.load(os.path.join(flat_world, "world_data.npz")) as data:
        height, width = data["elevation"].shape
        rows = np.clip(((90 - frame.lat_deg) / 180 * height).astype(int), 0, height - 1)
        cols = np.clip(((frame.lon_deg + 180) / 360 * width).astype(int), 0, width - 1)
        for name in ("elevation", "temp_annual"):
            ours = np.asarray(got[name], dtype=float).ravel()
            world = np.asarray(data[name], dtype=float)[rows, cols].ravel()
            assert np.corrcoef(ours, world)[0, 1] > 0.9, name


def test_the_flat_figures_leave_out_what_the_sheet_does_not_save(flat_world, tmp_path):
    from world.flat_closer import missing_figures
    assert {"currents", "tides"} <= set(missing_figures(flat_world))
    assert missing_figures(str(tmp_path)) == frozenset()


def test_the_route_guard_measures_closer_maps_on_the_sheet(flat_world, tmp_path):
    from studio_routes.flat_worlds import Measured, intercept
    from studio_routes.world_read import WORLD_READ_ROUTES
    root = os.path.dirname(flat_world)
    name = os.path.basename(flat_world)
    answer = intercept("world_read", WORLD_READ_ROUTES, f"/api/worlds/{name}/region-maps",
                       None, root)
    assert isinstance(answer, Measured) and answer.sheet == Sheet(6000.0, 3000.0)
    from studio_routes.world_actions import WORLD_ACTION_ROUTES
    for family, routes, tail in (("world_read", WORLD_READ_ROUTES, "region-world/sheet"),
                                 ("world_read", WORLD_READ_ROUTES, "region-world/sheet-info"),
                                 ("world_actions", WORLD_ACTION_ROUTES, "campaigns/region-table")):
        table = intercept(family, routes, f"/api/worlds/{name}/{tail}", None, root)
        assert isinstance(table, Measured) and table.sheet == answer.sheet
    seen = []
    assert answer.run(lambda *a, **k: seen.append(current_sheet()) or "ran", (), {}) == "ran"
    assert seen == [answer.sheet] and current_sheet() is None
    # A job's runner is measured on its own thread too.
    launched = []
    context = {"launch": lambda spec: launched.append(spec) or ({}, 202)}

    def route(*_args, context=None, **_kwargs):
        from world.jobs import JobLaunch
        return context["launch"](JobLaunch(world_id=name, seed=1, preset="balanced",
                                           first_line="", first_step="",
                                           runner=lambda handle: current_sheet()))
    answer.run(route, (), {"context": context})
    assert launched[0].runner(None) == answer.sheet
    # A globe passes as it always did.
    os.makedirs(tmp_path / "globe-one", exist_ok=True)
    assert intercept("world_read", WORLD_READ_ROUTES, "/api/worlds/globe-one/region-maps",
                     None, str(tmp_path)) is None


def test_the_closer_maps_routes_answer_a_flat_world(flat_world):
    from studio_routes.registry import dispatch_world_read_route
    root = os.path.dirname(flat_world)
    name = os.path.basename(flat_world)
    listing = dispatch_world_read_route(f"/api/worlds/{name}/continents", query={},
                                        worlds_root=root)
    assert listing.status == 200 and listing.body["continents"]
    regions = dispatch_world_read_route(f"/api/worlds/{name}/region-maps", query={},
                                        worlds_root=root)
    assert regions.status == 200


def test_a_region_world_is_searched_for_on_a_flat_host(flat_world):
    from world import region_worlds as rw
    size = rw.clean_size({"width": 300, "height": 300, "unit": "km"})
    found = rw.search(flat_world, size, "a coast", "polar", count=4)
    assert found["sheet"]["width_km"] == pytest.approx(6000.0)
    assert found["candidates"]
    for row in found["candidates"]:
        # Every window lies on the sheet, a half window inside its edge.
        assert abs(row["lon"]) <= 180.0 - 150.0 / 6000.0 * 360.0 + 1e-6
        assert abs(row["lat"]) <= 90.0 - 150.0 / 3000.0 * 180.0 + 1e-6
        assert row["preview"].startswith("data:image/")
        # A sheet has no latitude band to meet.
        assert "latitude" not in row["meets"]


def test_a_flat_hosts_sheet_holds_its_region():
    from studio_routes.flat_worlds import region_host_settings
    from world import region_worlds as rw
    size = rw.clean_size({"width": 3000, "height": 3000, "unit": "km"})
    settings = region_host_settings({"settings": {"flat_edge": "wrap"}}, size)
    assert settings["world_shape"] == "flat" and settings["flat_edge"] == "wrap"
    assert settings["flat_width_km"] == pytest.approx(9000.0)
    assert settings["flat_height_km"] == pytest.approx(9000.0)
    small = rw.clean_size({"width": 50, "height": 50, "unit": "mi"})
    assert region_host_settings({}, small)["flat_width_km"] == pytest.approx(6000.0)


@pytest.mark.parametrize("wraps", [False, True])
def test_close_up_counts_and_draws_the_same_corner_cells(tmp_path, monkeypatch, wraps):
    import io
    import json
    from PIL import Image
    from world import regions

    rows, cols = 20, 40
    config = {"world_shape": "flat", "flat_width_km": 4000, "flat_height_km": 2000,
              "width": cols, "height": rows, "flat_edge": "wrap" if wraps else "sea"}
    (tmp_path / "world_config.json").write_text(json.dumps(config))
    (tmp_path / "flat_world.json").write_text(json.dumps({"grid": {"cell_km": 100}}))
    land = np.ones((rows, cols), dtype=bool)
    inside = land.copy()
    inside[0, 0] = False
    np.savez(tmp_path / "world_data.npz", land=land, elevation=land.astype(float), flat_inside=inside)
    monkeypatch.setattr(regions, "build_lore_overlay", lambda _: {"features": [
        {"name": "Opposite corner", "lat": -85.5, "lon": 175.5}]})
    path = tmp_path / "maps"
    path.mkdir()
    colour = np.zeros((rows, cols, 3), dtype=np.uint8)
    colour[rows // 2:, cols // 2:] = [255, 0, 0]
    Image.fromarray(colour).save(path / "relief.png")
    reading = regions.lens_summary(str(tmp_path), 85.5, -175.5, 250)
    assert bool(reading["nearby_features"]) == wraps
    assert reading["resolution"]["km_per_cell"] == 100
    # At 100 km a cell, a 250 km circle centred on the NW cell
    # contains 21 centres on the torus or 8 at an open corner, less the void.
    assert reading["stats"]["sampled_cells"] == (20 if wraps else 7)
    image = Image.open(io.BytesIO(regions.render_regional_image(str(tmp_path), 85.5, -175.5, 250)))
    red, green, blue = image.getpixel((0, 0))
    # Lanczos enlargement blends the four source pixels near the corner.
    assert green == blue == 0
    assert red > 200 if wraps else red == 0


def test_campaign_opens_a_flat_region_sheet_with_its_party_in_sheet_km(
        flat_world, tmp_path, monkeypatch):
    import shutil
    from studio_routes.registry import dispatch_world_action_route, dispatch_world_read_route
    from world import region_generation, region_maps, region_worlds, scene_links, scene_projects, tabletop
    from world.campaign import load_campaigns, update_campaigns
    from tests.test_region_maps import _room

    # Use small actual region cells to exercise the normal sheet, token and
    # scene routes without building a production-size region in this test.
    monkeypatch.setattr(region_maps, "DETAIL_LEVELS", {"standard": 200, "high": 400, "ultra": 800})
    world = shutil.copytree(flat_world, tmp_path / "flat-region")
    library = tmp_path / "scene-library"
    library.mkdir()
    monkeypatch.setattr(scene_projects, "data_root", lambda: str(library))
    monkeypatch.setattr(scene_links, "choose", lambda _command: None)
    size = region_worlds.clean_size({"width": 200, "height": 200, "unit": "km"})
    lat, lon = 55.0, 12.0
    with measuring(Sheet(6000, 3000)):
        made = region_maps.create_region(str(world), {"kind": "centre", "lat": lat, "lon": lon,
            "width": 200, "height": 200, "unit": "km"}, "North Reach", room=_room())
        built = region_generation.generate(str(world), made["id"], "standard", workers=1, room=_room())
        region_worlds.record_choice(str(world), made["id"], lat, lon, size, "standard")
    update_campaigns(str(world), {"action": "create", "name": "Travellers"})
    campaign_id = load_campaigns(str(world))["campaigns"][-1]["id"]
    update_campaigns(str(world), {"action": "save_token", "campaign_id": campaign_id, "token": {
        "id": "party1", "name": "Travellers", "kind": "party", "lat": lat, "lon": lon + 3}})
    base = f"/api/worlds/{world.name}"
    info = dispatch_world_read_route(base + "/region-world/sheet-info", query={}, worlds_root=str(tmp_path))
    step = built["steps"][-1]
    assert info.status == 200 and info.body["width_km"] == step["width"] * step["cell_km"]
    opened = dispatch_world_action_route(base + "/campaigns/region-table", worlds_root=str(tmp_path),
        body={"campaign_id": campaign_id, "view": "relief", "grid": "square", "cell_miles": 3, "unit": "km"})
    assert opened.status == 200, opened.body
    scene = tabletop.read(opened.body["scene"])
    token = next(t for t in scene["state"]["tokens"] if t["source"] == "campaign:party1")
    # The built step includes its border. Measure the token from that border,
    # using the known distance of three frame degrees even this far north.
    width, height = opened.body["table"]["sheet_units"]
    columns = opened.body["table"]["columns"]
    expected_col = int((50 - step["x_min_km"]) / width * columns)
    expected_row = int(step["y_max_km"] / height * columns)
    # A newly seated token snaps to the middle of its table square.
    assert token["x"] == pytest.approx(100 * (expected_col + .5) / columns, abs=.0001)
    assert token["y"] == pytest.approx(100 * (expected_row + .5) / columns, abs=.0001)


def test_flat_hexcrawl_and_foundry_grid_share_the_sheet_scale(flat_world, tmp_path):
    import csv
    import io
    import json
    import shutil
    from zipfile import ZipFile
    from studio_routes.world_exports import dispatch_world_export_route
    from world.manifest import record_revision

    world = shutil.copytree(flat_world, tmp_path / "flat-hex")
    record_revision(str(world), kind="generate", label="Flat game maps", resolved_config={})
    query = {"north": ["84"], "south": ["60"], "west": ["0"], "east": ["36"],
             "size_km": ["100"], "grid": ["square"], "px": ["2048"]}
    def export(tail, **extra):
        answer = dispatch_world_export_route(f"/api/worlds/{world.name}/export/" + tail,
            query={**query, **extra}, worlds_root=str(tmp_path))
        assert getattr(answer, "path", None), getattr(answer, "body", None)
        return ZipFile(answer.path)

    with export("hexcrawl") as archive:
        rows = list(csv.DictReader(io.StringIO(archive.read("hexes.csv").decode())))
        assert "everywhere on the flat sheet" in archive.read("README.txt").decode()
    # Six hundred km across, four hundred down, including both boundary centres.
    assert len(rows) == 7 * 5
    assert float(rows[0]["latitude"]) == 84 and float(rows[0]["longitude"]) == 0
    assert float(rows[-1]["latitude"]) == 60 and float(rows[-1]["longitude"]) == 36

    with export("vtt-map", format=["foundry"]) as archive:
        sheet = json.loads(archive.read(next(n for n in archive.namelist() if n.endswith("/hexes.json"))))
        content = json.loads(archive.read(next(n for n in archive.namelist() if n.endswith("/content.json"))))
    assert sheet["sheet_km"] == [6000, 3000] and len(sheet["hexes"]) == len(rows)
    scene = content["scenes"][0]["document"]
    assert scene["grid"]["units"] == "km" and scene["grid"]["distance"] == 100
    assert any("flat sheet" in warning for warning in content["warnings"])

    with export("foundry-module") as archive:
        content = json.loads(archive.read(next(n for n in archive.namelist() if n.endswith("/content.json"))))
        scene = next(row["document"] for row in content["scenes"] if row["key"] == "world")
        asset = scene["background"]["src"].removeprefix("modules/")
        assert archive.read(asset) == (world / "maps" / "relief.png").read_bytes()


def _ring_continent(open_edges):
    """A field-held ring's belt (wrapping east-west, open at its two ends)
    with a continent across its whole width, framed as continents.analyse
    frames it: the frame rows' sheet y and the belt's half width."""
    from world import continents as cn
    from world.planar_grid import PlanarGrid
    grid = PlanarGrid(240, 40, 50.0, edge="ring")
    labels = np.zeros((grid.h, grid.w), dtype=np.int32)
    labels[:, 40:120] = 1                     # land from end to end of the belt
    with measuring(Sheet(grid.width_km, grid.height_km, wraps=True, wraps_y=False)):
        cf = cn.frame_landmass_levels(grid, labels, 1, ("standard",), continents=[1],
                                      open_edges=open_edges)["standard"]
    f = cf.frame
    centre = f.lat0 / 180.0 * grid.height_km
    y = f.y_max_km - (np.arange(f.h) + 0.5) * f.cell_km + centre
    return f, y, grid.height_km / 2.0


def _stretched_rows(y, half):
    """Frame rows past the belt's end: each reads the edge row back, so it
    holds the edge's values straight down (the tester's streaks)."""
    return int(np.sum(np.abs(y) > half))


def test_a_field_held_rings_continent_frame_stops_at_the_belts_ends():
    # Before: the sea margin took the frame ~300 km past each end, where
    # every frame row read the edge row back (frames.sheet_degrees), so the
    # map's top and bottom were the edge's cells stretched into columns.
    f, y, half = _ring_continent(open_edges=False)
    assert _stretched_rows(y, half) > 0
    f, y, half = _ring_continent(open_edges=True)
    assert _stretched_rows(y, half) == 0
    # Up to the edge: the belt's last Standard cell is in the frame.
    assert y.max() > half - 2 * f.cell_km and y.min() < -half + 2 * f.cell_km
    # The long way round is untouched: the frame still wraps the seam.
    assert f.w * f.cell_km > 80 * 50.0


def test_every_flat_sheet_holds_its_continent_frames_to_its_ends(tmp_path):
    import json
    from world.continents import _open_sheet_edges

    def world(name, **config):
        folder = tmp_path / name
        folder.mkdir()
        (folder / "world_config.json").write_text(json.dumps(config))
        return str(folder)

    ring = {"world_shape": "flat", "flat_edge": "ring"}
    assert _open_sheet_edges(world("field", **ring, ring_air_holder="field"))
    assert _open_sheet_edges(world("rimless", **ring, ring_air_holder="walls", ring_rim_height_m=0))
    # Built rims stop at the ends too: the wall is drawn at its own width.
    for holder in ("walls", "terraces", "dome"):
        assert _open_sheet_edges(world(holder, **ring, ring_air_holder=holder,
                                       ring_rim_height_m=1500))
    assert _open_sheet_edges(world("sea", world_shape="flat", flat_edge="sea"))
    assert not _open_sheet_edges(world("globe", world_shape="globe"))
