"""A flat world as a Library world (docs/design/flat-worlds.md P2):
grid_for, the flat world's readers, Sculpt and the route guard."""

import json
import os

import numpy as np
import pytest

from world.config import PlanetConfig
from world.grid_for import grid_for, is_flat
from world.planar_grid import PlanarGrid, saved_planar_grid
from world.sphere import Grid


@pytest.fixture(scope="module")
def flat_world(tmp_path_factory):
    from world.flat_world import build
    out = tmp_path_factory.mktemp("worlds") / "flat-one"
    cfg = PlanetConfig(width=120, height=60, world_shape="flat", seed=11, out_dir=str(out),
                       flat_width_km=6000.0, flat_height_km=3000.0)
    build(cfg)
    return str(out)


def test_grid_for_is_the_globe_grid_on_a_globe():
    for source in (None, {"world_shape": "globe"}, {"world_shape": "disc"},
                   PlanetConfig(world_shape="globe")):
        grid = grid_for(source, 48, 24, 6100.0)
        reference = Grid(48, 24, 6100.0)
        assert type(grid) is Grid
        for name in ("w", "h", "radius_km", "dlat_km"):
            assert getattr(grid, name) == getattr(reference, name)
        assert np.array_equal(grid.cell_area_km2, reference.cell_area_km2)
        assert np.array_equal(grid.xyz, reference.xyz)
    # The globe grid's own options are passed on.
    assert type(grid_for(None, 48, 24, 6100.0, drawing=True)) is Grid


def test_grid_for_is_the_sheet_on_a_flat_world(tmp_path):
    config = {"world_shape": "flat", "flat_width_km": 6000.0, "flat_height_km": 3000.0,
              "flat_edge": "wrap", "width": 360, "height": 180}
    (tmp_path / "world_config.json").write_text(json.dumps(config))
    for source in (config, str(tmp_path), PlanetConfig(**{k: v for k, v in config.items()})):
        assert is_flat(source)
        grid = grid_for(source, 200, 100, 6100.0)
        assert isinstance(grid, PlanarGrid)
        assert (grid.w, grid.h) == (200, 100)
        assert grid.cell_km == pytest.approx(30.0) and grid.edge == "wrap"
    # The build's own sampling when no size is given.
    built = saved_planar_grid(config)
    assert built.w * built.h == pytest.approx(360 * 180, rel=0.02)


def test_frame_degrees_cover_the_sheet_and_come_back():
    grid = PlanarGrid(40, 20, 50.0)
    assert grid.lat_deg[0] == pytest.approx(90.0 - 4.5) and grid.lat_deg[-1] == pytest.approx(-90.0 + 4.5)
    assert grid.lon_deg[0] == pytest.approx(-180.0 + 4.5)
    x, y = grid.frame_point(grid.lat_deg[3], grid.lon_deg[7])
    assert (float(x), float(y)) == pytest.approx((grid.x_km[7], grid.y_km[3]))
    lat, lon = grid.frame_degrees(grid.x_km[7], grid.y_km[3])
    assert (float(lat), float(lon)) == pytest.approx((grid.lat_deg[3], grid.lon_deg[7]))
    from world.flat_library import frame_cell
    assert frame_cell(grid.lat_deg[3], grid.lon_deg[7], grid.w, grid.h) == (3, 7)


def test_sculpt_marks_raise_lower_and_paint():
    from world.flat_world import apply_sculpt, clean_mark
    grid = PlanarGrid(60, 40, 10.0)
    ground = np.full((40, 60), -500.0)
    marks = [clean_mark({"mode": "land", "x_km": -150.0, "y_km": 0.0, "radius_km": 80.0}),
             clean_mark({"mode": "raise", "x_km": 150.0, "y_km": 0.0, "radius_km": 80.0,
                         "amount_m": 1000.0})]
    out = apply_sculpt(grid, ground, marks)
    left = grid.cell_at(-150.0, 0.0)
    right = grid.cell_at(150.0, 0.0)
    assert out[left] > 0.0 and out[right] == pytest.approx(500.0, abs=60.0)
    assert out[0, 0] == -500.0
    sea = apply_sculpt(grid, out, [clean_mark({"mode": "sea", "x_km": -150.0, "y_km": 0.0,
                                               "radius_km": 80.0})])
    assert sea[left] < 0.0
    with pytest.raises(ValueError):
        clean_mark({"mode": "dig", "x_km": 0, "y_km": 0})
    # Sizes are held in range.
    assert clean_mark({"mode": "raise", "x_km": 0, "y_km": 0, "radius_km": 1e9})["radius_km"] == 5000.0


def test_the_build_presses_the_saved_marks_into_the_ground(tmp_path):
    from world.flat_world import build
    cfg = PlanetConfig(width=80, height=40, world_shape="flat", seed=3, out_dir=str(tmp_path / "w"))
    plain = build(cfg)
    before = np.load(tmp_path / "w" / "world_data.npz")["elevation"].copy()
    (tmp_path / "w" / "overrides.json").write_text(json.dumps({"flat_sculpt": [
        {"mode": "raise", "x_km": 0.0, "y_km": 0.0, "radius_km": 600.0, "amount_m": 3000.0}]}))
    marked = build(cfg)
    after = np.load(tmp_path / "w" / "world_data.npz")["elevation"]
    assert marked["flat_world"]["sculpt_marks"] == 1 and plain["flat_world"]["sculpt_marks"] == 0
    middle = (after.shape[0] // 2, after.shape[1] // 2)
    assert after[middle] > before[middle] + 1000.0


@pytest.mark.parametrize("edge", ["sea", "ring"])
def test_flat_catalog_keeps_saved_name_style_on_its_own_sheet(tmp_path, edge):
    from studio_routes.flat_worlds import intercept
    from studio_routes.world_mutations import patch_presentation
    from studio_routes.world_read import WORLD_READ_ROUTES
    from world.flat_library import FLAT_FILE
    from world.map_name_style import DEFAULT

    folder = tmp_path / "sheet"
    folder.mkdir()
    (folder / FLAT_FILE).write_text(json.dumps({"edge": edge, "grid": {"width": 180, "height": 90}}))

    def presentation():
        response = intercept("world_read", WORLD_READ_ROUTES, "/api/worlds/sheet/maps", None, str(tmp_path))
        assert response.status == 200
        return response.body["presentation"]

    assert "map_names" not in presentation()
    for background in ("on", "off"):
        names = {**DEFAULT, "background": background, "opacity": 65, "font": "sans", "scale": 125}
        saved = patch_presentation("sheet", str(folder), {"map_names": names}, {})
        assert saved.status == 200 and saved.body["map_names"] == names
        catalog = presentation()
        assert catalog["map_names"] == names
        assert catalog["projection"] == "flat_sheet" and catalog["home_view"] == "flat_relief"
    patch_presentation("sheet", str(folder), {"map_names": DEFAULT}, {})
    assert "map_names" not in presentation()


@pytest.mark.parametrize("edge", ["sea", "ring"])
def test_closer_tiles_follow_the_saved_shallows(tmp_path, edge):
    """The browser keeps both ground and coast by appearance."""
    from world.flat_library import FLAT_FILE, map_catalog
    from world.presentation import appearance_revision, save_presentation

    world = str(tmp_path)
    (tmp_path / FLAT_FILE).write_text(json.dumps({"edge": edge, "grid": {"width": 180, "height": 90}}))
    tokens = []
    for water in ("glow", "ripples", "glow"):
        save_presentation(world, {"shallows": water})
        look = map_catalog("sheet", world)["presentation"]
        assert look["shallows"] == water
        assert look["appearance_revision"] == appearance_revision(world)
        tokens.append(look["appearance_revision"])
    assert tokens[0] == tokens[2] != tokens[1]


def test_the_flat_world_answers_the_world_map(flat_world):
    from world.flat_library import cell, geojson, is_flat_world, map_catalog, places, record
    assert is_flat_world(flat_world)
    catalog = map_catalog("flat-one", flat_world)
    ids = [view["id"] for view in catalog["views"]]
    assert ids[0] == "flat_relief" and catalog["presentation"]["home_view"] == "flat_relief"
    from world.flat_library import VIEWS
    from world.sharpen_views import VIEWS as LAND_VIEWS
    native = {row[0] for row in VIEWS}
    assert set(ids) == native | (set(LAND_VIEWS) - {"koppen"}) | {"civilization"}
    for view in catalog["views"]:
        assert view["available"]
        assert ("/file/maps/" if view["id"] in native else "/dynamic-map?view=") in view["url"]
    assert {group["id"] for group in catalog["groups"]} >= {"terrain", "climate"}
    card = record(flat_world)
    assert card["sheet_km"] == [6000.0, 3000.0] and card["sculpt"]["marks"] == []
    fields = np.load(os.path.join(flat_world, "world_data.npz"))
    land = fields["land"]
    row, col = np.argwhere(land)[0]
    h, w = land.shape
    lat = 90.0 - (row + 0.5) * 180.0 / h
    lon = -180.0 + (col + 0.5) * 360.0 / w
    reading = cell(flat_world, lat, lon)
    assert reading["coordinates"]["row"] == row and reading["coordinates"]["column"] == col
    assert reading["surface"]["kind"] == "land" and reading["ecology"]["biome"]
    assert reading["climate"]["temperature_annual_c"] is not None
    found = places(flat_world)
    kinds = {entry["kind"] for entry in found["entries"]}
    assert kinds & {"continents", "lands"} and "extremes" in kinds
    assert all(-90 <= entry["lat"] <= 90 for entry in found["entries"])
    document = geojson(flat_world)
    assert document["coordinate_system"]["units"] == "km"
    lands = [f for f in document["features"] if f["properties"]["kind"] == "landmass"]
    assert lands
    ring = lands[0]["geometry"]["coordinates"][0][0]
    assert ring[0] == ring[-1] and len(ring) >= 4
    assert all(abs(x) <= 3000.0 and abs(y) <= 1500.0 for x, y in ring)
    json.dumps(document, allow_nan=False)


def test_outline_rings_trace_a_square_with_a_hole():
    from world.flat_library import _ring_area, outline_rings
    mask = np.ones((5, 5), dtype=bool)
    mask[2, 2] = False
    rings = outline_rings(mask)
    areas = sorted(_ring_area(ring) for ring in rings)
    assert areas == [-1.0, 25.0]


def test_the_route_guard_answers_a_flat_world_and_passes_a_globe(flat_world, tmp_path):
    from studio_routes.flat_worlds import intercept
    from studio_routes.world_exports import WORLD_EXPORT_ROUTES
    from studio_routes.world_read import WORLD_READ_ROUTES
    root = os.path.dirname(flat_world)
    globe = os.path.join(root, "globe-one")
    os.makedirs(globe, exist_ok=True)
    # A globe passes, whatever the route.
    assert intercept("world_read", WORLD_READ_ROUTES, "/api/worlds/globe-one/cell", None, root,
                     query={"lat": ["0"], "lon": ["0"]}) is None
    answered = intercept("world_read", WORLD_READ_ROUTES, "/api/worlds/flat-one/cell", None, root,
                         query={"lat": ["0"], "lon": ["0"]})
    assert answered.status == 200 and answered.body["flat_world"]
    maps = intercept("world_read", WORLD_READ_ROUTES, "/api/worlds/flat-one/maps", None, root)
    assert maps.body["views"]
    # The author's own files pass; a globe reader is refused plainly.
    assert intercept("world_read", WORLD_READ_ROUTES, "/api/worlds/flat-one/presentation",
                     None, root) is None
    refused = intercept("world_read", WORLD_READ_ROUTES, "/api/worlds/flat-one/climate-why",
                        None, root)
    assert refused.status == 200
    assert refused.body["available"] is False and refused.body["flat_world"] is True
    assert refused.body["reason"] == "Not on flat worlds yet"
    assert refused.body["i18n"]["reason"]["key"] == "Not on flat worlds yet"
    exported = intercept("world_exports", WORLD_EXPORT_ROUTES,
                         "/api/worlds/flat-one/export/geojson", None, root)
    assert exported.content_type == "application/geo+json"
    assert intercept("world_exports", WORLD_EXPORT_ROUTES,
                     "/api/worlds/flat-one/export/heightmap", None, root) is None
    # A path the family does not own is left to the family that does.
    assert intercept("world_read", WORLD_READ_ROUTES, "/api/worlds/flat-one/export/geojson",
                     None, root) is None


def test_studios_read_the_saved_records_on_a_sheet(flat_world, tmp_path):
    import shutil
    from studio_routes.registry import dispatch_world_action_route, dispatch_world_read_route
    from tests.test_structured_lore_editors import _save_structured
    from world.token_composer import save_token

    sheet = tmp_path / "sheet"
    shutil.copytree(flat_world, sheet)
    _save_structured(str(sheet), "twelve", "The Twelve", {"kind": "pantheon", "deities": []})
    save_token(str(sheet), {"name": "Royal seal", "subject_kind": "realm", "subject_key": "realm_0"})
    held = {f: (sheet / f).read_bytes() for f in ("lore_overrides.json", "tokens.json")}
    base = "/api/worlds/sheet/"
    catalogue = dispatch_world_action_route(base + "lore-import", body={"action": "catalog"}, worlds_root=str(tmp_path))
    assert catalogue.status == 200
    assert any(row["id"] == "lore:note:twelve" for row in catalogue.body["entries"])
    tokens = dispatch_world_read_route(base + "tokens", query={}, worlds_root=str(tmp_path))
    assert tokens.body["tokens"][0]["name"] == "Royal seal"
    for tail in ("lineages", "dynasty", "arms/more", "props"):
        reply = dispatch_world_read_route(base + tail, query={"options": ["1"]}, worlds_root=str(tmp_path))
        assert reply.status == 200 and reply.body.get("available") is not False, tail
    assert held == {f: (sheet / f).read_bytes() for f in held}


def test_a_flat_world_answers_a_read_it_lacks_quietly_and_still_refuses_a_write(flat_world):
    """A read a flat world has no reader for yet is one quiet 200 answer the
    client recognises (web/shared-helpers.js notOnFlatWorld); a write stays a
    409, so nothing reads as saved."""
    from studio_routes.flat_worlds import intercept
    from studio_routes.jobs import WORLD_JOB_ROUTES
    from studio_routes.world_mutations import WORLD_MUTATION_ROUTES
    from studio_routes.world_read import WORLD_READ_ROUTES
    root = os.path.dirname(flat_world)
    for tail in ("impact-history", "meaning"):
        answer = intercept("world_read", WORLD_READ_ROUTES, f"/api/worlds/flat-one/{tail}",
                           None, root)
        assert answer.status == 200, tail
        assert answer.body == {"available": False, "reason": "Not on flat worlds yet",
                               "i18n": {"reason": {"key": "Not on flat worlds yet", "values": {}}},
                               "flat_world": True}, tail
    from studio_routes.flat_worlds import Measured
    drafts_path = "/api/worlds/flat-one/rebuild-drafts"
    assert intercept("world_read", WORLD_READ_ROUTES, drafts_path, None, root) is None
    assert isinstance(intercept("jobs", WORLD_JOB_ROUTES, drafts_path, None,
                                root, body={"action": "start"}), Measured)
    written = intercept("world_mutations", WORLD_MUTATION_ROUTES,
                        "/api/worlds/flat-one/observatory", "PATCH", root, body={})
    assert written is None  # Saved sky setup is now editable on the sheet.


def test_the_climate_readers_open_on_a_flat_world(flat_world):
    from studio_routes.flat_worlds import intercept
    from studio_routes.world_actions import WORLD_ACTION_ROUTES
    from studio_routes.world_read import WORLD_READ_ROUTES
    from world.climate_lab import plausibility, seasonal_frames
    from world.climograph import climograph
    from world.field_schema import SEASONAL_FIELDS
    from world.grid_sampling import compact_shape
    from world.koppen import classify_saved_world
    from world.weather_year import load_year, vectors, year_index
    archive = np.load(os.path.join(flat_world, "world_data.npz"))
    frame = compact_shape(archive["land"].shape)
    for name in SEASONAL_FIELDS:
        assert archive[name].shape == frame and np.isfinite(archive[name]).all(), name
    assert archive["flat_temp_monthly"].shape[0] == 12
    assert np.array_equal(classify_saved_world(flat_world), archive["flat_koppen"])
    # The climograph reads the flat world's own twelve months at a land cell.
    row, col = np.argwhere(archive["land"])[0]
    h, w = archive["land"].shape
    lat = 90.0 - (row + 0.5) * 180.0 / h
    lon = -180.0 + (col + 0.5) * 360.0 / w
    chart = climograph(flat_world, lat, lon)
    assert chart["available"] and len(chart["months"]) >= 6
    assert "of the middle" in chart["place"]["name"]
    assert chart["koppen"]["code"]
    rain = sum(month["rain_mm"] for month in chart["months"])
    assert rain == pytest.approx(float(archive["precip_annual"][row, col]), rel=0.02)
    assert seasonal_frames(flat_world, "temperature")["available"]
    assert plausibility(flat_world)["checks"]
    # The Weather year: no latitude belts, a still sheet's storms cannot spin.
    year = load_year(flat_world)
    assert year.flat_world and np.allclose(year.latitude_deg, 0.0)
    layers = {layer["id"] for layer in year_index(flat_world, 12)["layers"]}
    assert {"rain", "temperature", "wind"} <= layers and "itcz" not in layers
    assert vectors(flat_world, "current", 0, 12, 72)["u"]
    # Through the route guard: the climate reads and the almanac pass, and
    # since P4 so does the Lab's comparison (world/flat_lab.py); its review
    # bundle does not.
    root = os.path.dirname(flat_world)
    for tail in ("climograph", "climate-seasons", "weather-year", "weather-year/frame",
                 "almanac"):
        assert intercept("world_read", WORLD_READ_ROUTES, f"/api/worlds/flat-one/{tail}",
                         None, root) is None, tail
    assert intercept("world_actions", WORLD_ACTION_ROUTES,
                     "/api/worlds/flat-one/climate-compare", "POST", root) is None
    refused = intercept("world_actions", WORLD_ACTION_ROUTES,
                        "/api/worlds/flat-one/climate-review", "POST", root)
    assert refused.status == 409


def test_flat_observatory_follows_the_sheet_and_keeps_the_authors_stars(flat_world, tmp_path):
    import base64
    import io
    import shutil
    from PIL import Image
    from studio_routes.world_read import dispatch_world_read_route
    from studio_routes.world_mutations import dispatch_world_mutation_route
    from world.star_chart import catalogue

    folder = shutil.copytree(flat_world, tmp_path / "flat-sky")
    base = "/api/worlds/flat-sky/observatory"

    def read(suffix="", **query):
        answer = dispatch_world_read_route(base + suffix, query={k: [str(v)] for k, v in query.items()},
                                           worlds_root=str(tmp_path))
        assert answer.status == 200, answer.body
        return answer.body

    config_file = folder / "world_config.json"
    config = json.loads(config_file.read_text())
    config.update(flat_sun="fixed", flat_sun_reach=.3)
    config_file.write_text(json.dumps(config))
    middle = read(hour=12, lat=0, lon=0)
    west = read(layer="stars", lat=0, lon=-165, hour=0)
    assert middle["local_sun_altitude_deg"] == 90 and middle["flat_sheet"]["suns"][0]["visible"]
    assert west["local_daylight_hours"] == 0 and not west["flat_sheet"]["suns"][0]["visible"]
    assert middle["stars"] == west["stars"] and middle["stars"]
    assert not west["moons"] and not read("/eclipses")["events"]
    roots = catalogue(str(folder))
    assert roots["ecliptic"] is None and roots["moon_path"] is None
    with Image.open(io.BytesIO(base64.b64decode(middle["image"].split(",")[1]))) as image:
        assert image.width == 2 * image.height
    changed = dispatch_world_mutation_route("PATCH", base, worlds_root=str(tmp_path), body={
        "revision": middle["revision"], "setup": {**middle["setup"], "constellation_names": ["West Gate"]}})
    assert changed.status == 200
    assert read()["constellations"][0]["name"] == "West Gate"
    assert read("/constellations/lore")["figures"][0]["name"] == "West Gate"
    assert read("/constellations/lore", risings="1")["risings"] == []
    chart = dispatch_world_read_route("/api/worlds/flat-sky/star-chart",
        query={"kind": ["north"], "format": ["svg"]}, worlds_root=str(tmp_path))
    assert chart.status == 200 and b"West Gate" in chart.body
    assert b"the numbered ticks are the months" not in chart.body
    config_file.write_text(json.dumps({**config, "flat_sun": "twin"}))
    assert len(read()["flat_sheet"]["suns"]) == 2


def test_flat_rebuild_draft_keeps_original_and_uses_saved_outline(tmp_path, monkeypatch):
    import hashlib
    from pathlib import Path
    from PIL import Image
    from studio_routes.registry import dispatch_job_route, dispatch_world_read_route
    from world.planar_grid import current_sheet
    from tests.test_rebuild_drafts import Handle
    from world.flat_world import build
    from world.manifest import record_revision
    from world.search_index import INDEX_FILENAME
    default_data = tmp_path / "default"
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(default_data))
    active = tmp_path / "active" / "worlds"
    active.mkdir(parents=True)
    search_cache = active / INDEX_FILENAME
    search_cache.write_text("{}")
    source = active / "cut-sheet"
    outline = tmp_path / "outline.png"
    mask = np.full((60, 120), 255, dtype=np.uint8)
    mask[:20, :25] = 0
    Image.fromarray(mask).save(outline)
    build(PlanetConfig(width=120, height=60, flat_width_km=6000, flat_height_km=3000,
                       seed=11, world_shape="flat", flat_outline="mask", flat_mask_path=str(outline),
                       out_dir=str(source)))
    revision = record_revision(str(source), kind="generation")["id"]
    outline.unlink()
    (source / "author-note.md").write_text("Keep this map")
    def fingerprint():
        return {path.relative_to(source): hashlib.sha256(path.read_bytes()).digest()
                for path in source.rglob("*") if path.is_file()}
    before = fingerprint()
    mark = {"mode": "raise", "lat": 0, "lon": 0, "radius_km": 300, "amount_m": 1500}
    identifier = "f" * 32
    body = {"action": "start", "id": identifier, "active_revision": revision,
            "override_strategy": "append", "overrides": {"flat_sculpt": [mark]}}
    def launch(job):
        assert current_sheet().width_km == 6000
        handle = Handle()
        job.runner(handle)
        assert handle.done, str(handle.error)
        return {"status": "started"}, 200
    def request(**kwargs):
        return dispatch_job_route(f"/api/worlds/{source.name}/rebuild-drafts", worlds_root=str(source.parent),
                                  body={**body, **kwargs}, context={"launch": launch})
    listed = dispatch_world_read_route(f"/api/worlds/{source.name}/rebuild-drafts",
                                       query={}, worlds_root=str(source.parent))
    assert listed.status == 200 and listed.body["drafts"] == []
    assert request(active_revision="obsolete").status == 409
    assert request(overrides={"elevation_nudges": []}).status == 400
    assert request().status == 200
    report = request(action="status").body["report"]
    assert len(report["images"]) == 3
    field = report["fields"][0]
    change = report["change_maps"][0]
    assert field["changed_cells"] > 0
    assert field["changed_cells"] == change["changed_cells"]
    assert field["percent"] == pytest.approx(100 * field["changed_cells"] / np.count_nonzero(mask))
    assert request(action="cell", row=0, col=0).status == 400
    cell = request(action="cell", row=30, col=60).body
    assert cell["x_km"] == 25 and cell["y_km"] == -25
    assert "Elevation" in cell["changed"]
    accepted = request(action="accept")
    assert accepted.status == 200, accepted.body
    copy = source.parent / accepted.body["target_id"]
    assert (copy / "author-note.md").read_text() == "Keep this map"
    saved_mask = Path(json.loads((copy / "world_config.json").read_text())["flat_mask_path"])
    assert saved_mask.is_relative_to(copy) and saved_mask.exists()
    assert fingerprint() == before
    entries = json.loads((active / "index.json").read_text())["worlds"]
    assert {entry["id"] for entry in entries} == {source.name, copy.name}
    assert all(entry["flat_world"] for entry in entries)
    assert not search_cache.exists()
    assert not (default_data / "worlds" / "index.json").exists()


def test_sheet_appearance_reloads_and_repaints_saved_fields(flat_world, tmp_path):
    import io
    import shutil
    from PIL import Image
    from studio_routes.flat_worlds import intercept
    from studio_routes.world_read import WORLD_READ_ROUTES
    from world.colour_ramps import save
    from world.flat_library import map_catalog
    from world.presentation import save_presentation

    folder = tmp_path / "sheet"
    shutil.copytree(flat_world, folder)
    world = str(folder)
    ramp = {"kind": "realms", "name": "Orchard", "id": "orchard", "colours": ["#e30046", "#1ee995"]}
    save(world, [ramp])

    def urls(catalog):
        return {row["id"]: row["url"] for row in catalog["views"] if row["available"]}

    def render(view):
        response = intercept("world_read", WORLD_READ_ROUTES, "/api/worlds/sheet/dynamic-map",
                             None, str(tmp_path), query={"view": [view]})
        assert response.status == 200 and response.content_type == "image/png"
        return np.asarray(Image.open(io.BytesIO(response.body)))

    original = urls(map_catalog("sheet", world))
    changes = dict(map_style="dusk", planet_palette="red_leaf", shallows="ripples",
                   rivers=False, realm_palette="orchard")
    save_presentation(world, changes)
    catalog = map_catalog("sheet", world, ring_id="outer")
    look = catalog["presentation"]
    assert changes.items() <= look.items()
    for key, value in (("style", "dusk"), ("planet_palette", "red_leaf"), ("realm_palette", "orchard")):
        assert value in {row["id"] for row in look[key + "_options"]}
    selected = urls(catalog)
    painted = {}
    for view in ("flat_relief", "flat_biomes", "flat_realms"):
        assert "dynamic-map?" in selected[view] and "&ring=outer" in selected[view]
        native = np.asarray(Image.open(folder / "maps" / (view.removeprefix("flat_") + ".png")))
        painted[view] = render(view)
        assert painted[view].shape == native.shape and not np.array_equal(painted[view], native)
    save(world, [{**ramp, "colours": ["#181136", "#92c71b"]}])
    assert urls(map_catalog("sheet", world, ring_id="outer"))["flat_realms"] != selected["flat_realms"]
    assert not np.array_equal(render("flat_realms"), painted["flat_realms"])
    save_presentation(world, dict(map_style="natural", planet_palette="earth", shallows="glow",
                                  rivers=True, realm_palette=""))
    assert urls(map_catalog("sheet", world)) == original


@pytest.mark.parametrize("mode", ["ring_system", "planet_ring"])
def test_band_appearance_is_saved_and_drawn_on_the_selected_sheet(flat_world, tmp_path, mode):
    import shutil
    from studio_routes.registry import dispatch_world_mutation_route, dispatch_world_read_route
    from world.ring_system import save_system

    system = tmp_path / "system"
    system.mkdir()
    (system / "flat_world.json").write_text("{}")
    shutil.copytree(flat_world, system / "rings" / "band")
    save_system(str(system), {
        "system_mode": mode, "active_ring_id": "band", "rings": [{"id": "band", "role": "habitat"}],
        "planet": {"id": "planet", "role": "planet"},
    })
    saved = dispatch_world_mutation_route("PATCH", "/api/worlds/system/presentation",
                                          worlds_root=str(tmp_path), body={"map_style": "dusk", "rivers": False})
    assert saved.status == 200 and not (system / "presentation.json").exists()
    maps = dispatch_world_read_route("/api/worlds/system/maps", query={}, worlds_root=str(tmp_path))
    assert maps.body["presentation"]["map_style"] == "dusk"
    assert maps.body["presentation"]["rivers"] is False
    relief = next(row for row in maps.body["views"] if row["id"] == "flat_relief")
    assert "dynamic-map?" in relief["url"] and "&ring=band" in relief["url"]
    picture = dispatch_world_read_route("/api/worlds/system/dynamic-map", worlds_root=str(tmp_path),
                                         query={"view": ["flat_relief"], "ring": ["band"]})
    assert picture.status == 200 and picture.body.startswith(b"\x89PNG")


def test_saved_views_reach_both_sheet_handlers(flat_world):
    from studio_routes.flat_worlds import intercept
    from studio_routes.world_actions import WORLD_ACTION_ROUTES
    from studio_routes.world_read import WORLD_READ_ROUTES

    path = "/api/worlds/flat-one/map-views"
    root = os.path.dirname(flat_world)
    assert intercept("world_read", WORLD_READ_ROUTES, path, None, root) is None
    assert intercept("world_actions", WORLD_ACTION_ROUTES, path, None, root, body={}) is None


@pytest.mark.parametrize("kind", ["gpkg", "fgu-module", "owlbear-pack", "roll20-pack", "kml",
                                   "world-website", "world-bible", "engine-pack"])
def test_unsupported_sheet_downloads_are_never_successful_files(flat_world, kind):
    from studio_routes.flat_worlds import intercept
    from studio_routes.world_exports import WORLD_EXPORT_ROUTES

    path = f"/api/worlds/flat-one/export/{kind}"
    response = intercept("world_exports", WORLD_EXPORT_ROUTES, path, None, os.path.dirname(flat_world))
    assert 400 <= response.status < 500
    assert response.body["available"] is False and response.body["error"]


def test_sheet_treasure_map_refuses_only_the_download(flat_world):
    from studio_routes.flat_worlds import intercept
    from studio_routes.world_read import WORLD_READ_ROUTES

    path = "/api/worlds/flat-one/treasure-map"
    root = os.path.dirname(flat_world)
    places = intercept("world_read", WORLD_READ_ROUTES, path, None, root, query={"spots": ["1"]})
    assert places.status == 200 and places.body["available"] is False
    image = intercept("world_read", WORLD_READ_ROUTES, path, None, root, query={"format": ["png"]})
    assert image.status == 409 and image.body["available"] is False


def test_a_thousand_cells_of_one_flat_world_decode_its_fields_once(tmp_path, monkeypatch):
    """A Foundry module of a flat world took over a minute, most of it here."""
    import numpy as np
    from world import flat_library
    reads = []
    real = flat_library._fields
    monkeypatch.setattr(flat_library, "_fields", lambda *a: reads.append(a) or real(*a))
    monkeypatch.setattr(flat_library, "_KEPT", {})
    path = tmp_path / "world_data.npz"
    np.savez_compressed(path, elevation=np.ones((4, 8), np.float32))
    first = flat_library._cell_fields(str(tmp_path))
    assert flat_library._cell_fields(str(tmp_path)) is first and len(reads) == 1
    np.savez_compressed(path, elevation=np.full((4, 8), 2.0, np.float32), land=np.ones((4, 8), bool))
    assert flat_library._cell_fields(str(tmp_path))["elevation"][0, 0] == 2.0
    monkeypatch.setattr(flat_library, "KEEP_FIELD_BYTES", 0)
    monkeypatch.setattr(flat_library, "_KEPT", {})
    assert flat_library._cell_fields(str(tmp_path)) is not flat_library._cell_fields(str(tmp_path))
