"""Every World map view on a continent and a region map (docs/continent-maps.md,
C7): the classification covers the catalogue, every view and style draws
through the World map's painters, fine views stay fine, the projections
reproject, and nothing of the world's is written."""

import dataclasses
import hashlib
import io
import os

import numpy as np
import pytest
from PIL import Image

from world import continent_catalog as cc
from world import continent_projections as cp
from world import continent_views as cv


def _colours(body: bytes) -> int:
    pixels = np.asarray(Image.open(io.BytesIO(body)).convert("RGB")).reshape(-1, 3)
    return len(np.unique(pixels[::5], axis=0))


def _hashes(world: str):
    out = {}
    for base, dirs, files in os.walk(world):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("continents", "regions")]
        for name in files:
            path = os.path.join(base, name)
            with open(path, "rb") as handle:
                out[os.path.relpath(path, world)] = hashlib.sha256(handle.read()).hexdigest()
    return out


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """A Sketch world, its smallest continent generated and a small region
    map on that continent."""
    from generate import build_world
    from world import continent_generation as gen
    from world import continents as cn
    from world import region_generation as rg
    from world import region_maps as rm
    from world.generation_quality import enforce_studio_quality
    from world.presets import get_preset_config
    world = str(tmp_path_factory.mktemp("c7") / "world")
    cfg, _ = enforce_studio_quality(get_preset_config("balanced"), tier="sketch")
    build_world(dataclasses.replace(cfg, seed=11, out_dir=world), atlas_enabled=False,
                prepare_deferred_atlas=False)
    analysis = cn.analyse(world)
    continent = min(analysis["continents"], key=lambda c: c["frames"]["standard"].frame.w
                    * c["frames"]["standard"].frame.h)
    number = continent["number"]
    gen.generate(world, number, workers=1)
    patch = pytest.MonkeyPatch()
    patch.setattr(rm, "DETAIL_LEVELS", {"standard": 300, "high": 600, "ultra": 1200})
    # Anchor the inland probe to the mainland. The map frame also covers
    # nearby islands and its centre can lie offshore.
    mainland = analysis["labels"] == continent["label"]
    lat, lon = cn.frame_centre(analysis["grid"], mainland)
    rid = rm.create_region(world, {"kind": "centre", "lat": round(lat, 6), "lon": round(lon, 6),
                                   "width": 300, "height": 240}, "Probe")["id"]
    # The catalogue needs a fixed, small map; other tests exercise admission
    # against low RAM. The free memory of concurrent test workers varies.
    from test_region_maps import _room
    rg.generate(world, rid, "standard", workers=1, room=_room())
    yield {"world": world, "number": number, "rid": rid}
    patch.undo()
    cc.clear()
    cv._ARRAYS.clear()
    cv._TILES.clear()


def test_the_classification_covers_every_catalogue_view():
    from world.map_catalog import STATIC_MAP_VIEWS
    native = set(cv.CATALOG_VIEWS)
    for row in STATIC_MAP_VIEWS:
        view = row["id"]
        assert (view in native or view in cc.DETAIL or view in cc.REPLACED
                or view in cc.FIGURES), f"{view} is not classified"
    assert not set(cc.DETAIL) & native
    assert len(cc.STYLES) == 8


@pytest.mark.merge_on_demand
def test_every_view_and_style_draws_on_the_continent_where_the_world_does(built):
    from world.dynamic_map_types import DYNAMIC_VIEW_IDS
    from world.dynamic_maps import render_dynamic_map
    world, number = built["world"], built["number"]
    before = _hashes(world)
    info = cv.describe(world, number)
    drawn = {row["id"]: row for row in info["views"]}
    assert {style for style in drawn if style.startswith("style_")} == {
        cc.style_view(key) for key in cc.STYLES}
    # Grouped as on the World map.
    assert [group["id"] for group in info["groups"]][:4] == [
        "terrain", "climate", "water_air", "life_society"]
    assert {row["id"] for row in info["projections"]} == {
        "laea", "albers", "equirectangular", "orthographic"}
    assert info["catalog_views"]["globes"]["projection"] == "orthographic"
    for view, row in drawn.items():
        body = cv.render_tile(world, number, view, 0, 0, 0)
        image = Image.open(io.BytesIO(body))
        assert image.size == (cv.TILE_SIZE, cv.TILE_SIZE)
        world_draws = True
        if view in DYNAMIC_VIEW_IDS:
            world_draws = _colours(render_dynamic_map(world, view)) > 2
        if world_draws and view not in ("style_political", "style_realms", "waterways",
                                        "sea_level_scenario"):
            assert _colours(body) > 2, f"{view} drew a blank continent tile"
    # A fine view keeps to the continent's own fields on a world that has
    # them; the views at world detail say so.
    target = cc.continent_target(world, number)
    for view, detail in cc.DETAIL.items():
        if view not in drawn:
            continue
        made = cc.bundle(target, view)
        assert made["detail"] == detail, (view, made.get("fallback"))
        assert drawn[view]["detail"] == detail
    # A deep tile and a variant draw too.
    deep = info["max_level"]
    window = cv.tile_window(info["frame"]["width"], info["frame"]["height"], deep, 0, 0)
    assert _colours(cv.render_tile(world, number, "crust_history", deep,
                                   window["columns"] // 2, window["rows"] // 2,
                                   variant="igneous_provinces")) >= 1
    assert _hashes(world) == before


def test_a_fine_view_reads_the_continents_own_fields(built):
    world, number = built["world"], built["number"]
    target = cc.continent_target(world, number)
    own = target.source.fields(("drainage_km2", "land"))
    made = cc.bundle(target, "drainage")
    assert made["detail"] == cc.FINE
    # Catchment is drawn on land only: the sea is left to the base map.
    land = np.asarray(own["land"], dtype=bool)
    drawn = np.asarray(made["fields"]["drainage_km2"], dtype=float)
    assert np.array_equal(drawn[land], np.asarray(own["drainage_km2"], dtype=float)[land])
    assert np.isnan(drawn[~land]).all()
    # A field the tiles do not keep is offered at world detail.
    assert "sst_anomaly" in target.source.world_detail_fields
    assert "sst_anomaly" in target.source.available()


@pytest.mark.merge_on_demand
def test_every_view_and_style_draws_on_the_region(built):
    from world import region_views as rv
    world, rid = built["world"], built["rid"]
    info = rv.describe(world, rid, "standard")
    blank = []
    for row in info["views"]:
        body = rv.render_tile(world, rid, "standard", row["id"], 0, 0, 0)
        if _colours(body) <= 1:
            blank.append(row["id"])
    assert blank == []


@pytest.fixture(scope="module")
def divided(built):
    """A small region on the world's divided land: the probe region lies in
    a realm too small to be divided into states."""
    from world import divisions, provinces
    from world import region_generation as rg
    from world import region_maps as rm
    from test_region_maps import _room
    world = built["world"]
    states = provinces.read_raster(world)
    counties = divisions.read_rasters(world).get("level2")
    height, width = states.shape
    # The divided cell with the most divided cells around it.
    inside = ((states >= 0) & (counties >= 0)).astype(float)
    around = sum(np.roll(np.roll(inside, dy, 0), dx, 1)
                 for dy in range(-2, 3) for dx in range(-2, 3)) * inside
    row, col = np.unravel_index(int(np.argmax(around)), around.shape)
    lat = 90.0 - (row + 0.5) * 180.0 / height
    lon = -180.0 + (col + 0.5) * 360.0 / width
    rid = rm.create_region(world, {"kind": "centre", "lat": round(lat, 6), "lon": round(lon, 6),
                                   "width": 300, "height": 240}, "Divided")["id"]
    rg.generate(world, rid, "standard", workers=1, room=_room())
    return {"world": world, "rid": rid, "states": states, "counties": counties}


@pytest.mark.parametrize("view", ["states", "counties"])
def test_a_region_s_states_and_counties_are_the_world_s_divisions(divided, view):
    """A region's States and Counties fill each cell with the world's own
    division there, keyed as the World map keys it; a tester's region drew
    every cell as undivided land (the divisions were never read into it)."""
    from world import region_views as rv
    world, rid = divided["world"], divided["rid"]
    raster = divided[view]
    target = rv.catalogue_target(world, rid, "standard")
    made = cc.bundle(target, view)
    grid = np.asarray(made["fields"]["political_division"])
    land = np.asarray(made["fields"]["land"], dtype=bool)
    # The world cell under each region cell's centre.
    frame = target.compute
    lat = np.asarray(frame.lat_deg, dtype=float)
    lon = np.asarray(frame.lon_deg, dtype=float)
    height, width = raster.shape
    rows = np.clip(((90.0 - lat) / 180.0 * height).astype(int), 0, height - 1)
    cols = (((lon + 180.0) / 360.0 * width).astype(int)) % width
    expected = np.where(land, raster[rows, cols], -1)
    divided_land = land & (expected >= 0)
    assert divided_land.mean() > 0.3
    # Centres on a world cell's edge may round either way.
    assert np.mean(grid[divided_land] == expected[divided_land]) > 0.98
    keyed = {row["value"] for row in made["spec"]["categories"]}
    assert set(np.unique(grid[divided_land]).tolist()) <= keyed


def test_projections_and_large_maps_draw_any_view(built):
    from world.large_maps import ContinentSubject, Layout, raster_block
    world, number = built["world"], built["number"]
    subject = ContinentSubject(world, number)
    for projection in cp.PROJECTIONS:
        image = Image.open(io.BytesIO(cp.render(subject, "koppen", projection, long_px=300)))
        assert max(image.size) == 300 and image.mode == "RGBA"
        alpha = np.asarray(image)[..., 3]
        if projection == "orthographic":
            # Space past the globe's edge is clear; the globe is not.
            assert alpha[0, 0] == 0 and alpha[150, 150] == 255
        else:
            assert alpha.min() == 255
    with pytest.raises(ValueError):
        cp.render(subject, "relief", "mercator")
    layout = Layout(subject.frame, 1024, 1.0)
    block = raster_block(subject, layout, "style_imhof", None, 0, 0, 300, 200)
    assert block.shape == (200, 300, 3) and block.dtype == np.uint8
    assert len(np.unique(block.reshape(-1, 3), axis=0)) > 2


def test_plane_distance_is_the_exact_distance_between_cell_centres():
    from world.measurements import plane_distance_km
    rng = np.random.default_rng(5)
    mask = rng.random((23, 31)) < 0.03
    mask[4, 7] = True
    rows, cols = np.nonzero(mask)
    yy, xx = np.mgrid[0:23, 0:31]
    brute = np.sqrt(((yy[..., None] - rows) ** 2 + (xx[..., None] - cols) ** 2).min(-1)) * 2.5
    assert np.allclose(plane_distance_km(mask, 2.5), brute, atol=1e-3)
    assert np.isinf(plane_distance_km(np.zeros((3, 4), bool), 1.0)).all()


def _land_median(values, land):
    values = np.asarray(values, dtype=float)
    return float(np.nanmedian(np.where(land, values, np.nan)))


def test_the_world_grid_views_are_fine_on_the_continent_and_the_region(built):
    """The seven views whose rules the world states on its own grid run on
    the map's plane: fine with no fallback, drawn, and in the large what the
    world says (the same sun, drought, life, towns and drylands, finer)."""
    from world import region_views as rv
    from world.dynamic_map_controls import _variant_spec, dynamic_map_spec
    from world.upsample import SCALED_VIEW_REGISTRY
    world, number, rid = built["world"], built["number"], built["rid"]
    before = _hashes(world)
    continent = cc.continent_target(world, number)
    region = rv.catalogue_target(world, rid, "standard")
    for view in sorted(cc.PLANE_VIEWS):
        assert cc.DETAIL[view] == cc.FINE
        for target in (continent, region):
            made = cc.bundle(target, view)
            assert made["detail"] == cc.FINE and made["fallback"] is None, (view, made["fallback"])
        assert _colours(cv.render_tile(world, number, view, 0, 0, 0)) > 1, view
        assert _colours(rv.render_tile(world, rid, "standard", view, 0, 0, 0)) > 1, view
    # In the large the fine reading is the world's, resampled.
    land = np.asarray(continent.source.fields(("land",))["land"], dtype=bool)
    for view, variant, tolerance in (("uv_exposure", "open", 0.3),
                                     ("water_security", "drought_exposure", 0.05),
                                     ("biodiversity", "richness", 0.6),
                                     ("settlement_distribution", None, 0.1)):
        spec = dynamic_map_spec(world, view)
        row = _variant_spec(view, variant)
        name = str(row["field"]) if row else SCALED_VIEW_REGISTRY[view]["primary_field"]
        fine = cc._fine_bundle(continent, view, variant, spec)[name]
        coarse = cc._world_bundle(continent, view, variant, spec)[name]
        assert abs(_land_median(fine, land) - _land_median(coarse, land)) <= tolerance, view
    spec = dynamic_map_spec(world, "dryland_landforms")
    fine = cc._fine_bundle(continent, "dryland_landforms", None, spec)["dryland_landforms_class"]
    coarse = cc._world_bundle(continent, "dryland_landforms", None, spec)["dryland_landforms_class"]
    assert np.mean(fine[land] == coarse[land]) >= 0.7
    assert _hashes(world) == before


def test_the_land_bound_views_are_drawn_at_the_maps_own_detail(built):
    """Coastal landforms, landmarks, settlement suitability, the agricultural
    calendar and border friction are fine on continents and regions; the
    trade readings that follow goods across the world fall back and say so."""
    from world import region_views as rv
    from world.dynamic_map_controls import dynamic_map_spec
    world, number, rid = built["world"], built["number"], built["rid"]
    before = _hashes(world)
    continent = cc.continent_target(world, number)
    region = rv.catalogue_target(world, rid, "standard")
    for view in ("coastal_landforms", "landmark_sites", "agricultural_calendar", "border_trade"):
        assert cc.DETAIL[view] == cc.FINE
        for target in (continent, region):
            made = cc.bundle(target, view)
            assert made["detail"] == cc.FINE and made["fallback"] is None, (view, made["fallback"])
        assert _colours(cv.render_tile(world, number, view, 0, 0, 0)) > 1, view
    made = cc.bundle(continent, "civilization")
    assert made["detail"] == cc.FINE and made["fallback"] is None
    assert {row["id"]: row["detail"] for row in cc.views(world)}["civilization"] == cc.FINE
    trade = cc.bundle(continent, "border_trade", variant="trade_dependence")
    assert trade["detail"] == cc.WORLD and "network" in trade["fallback"]
    # The calendar in the large is the world's.
    land = np.asarray(continent.source.fields(("land",))["land"], dtype=bool)
    spec = dynamic_map_spec(world, "agricultural_calendar")
    fine = cc._fine_bundle(continent, "agricultural_calendar", None, spec)["growing_window_count"]
    coarse = cc._world_bundle(continent, "agricultural_calendar", None, spec)["growing_window_count"]
    assert abs(_land_median(fine, land) - _land_median(coarse, land)) <= 1.0
    # The world's sites stand on the map's own ground.
    frame = continent.compute
    for view in ("coastal_landforms", "landmark_sites"):
        placed = cc.placed_sites(continent, view)
        assert placed, view
        for row in placed:
            fx, fy = frame.fractions(row["lat"], row["lon"])
            r, c = int(fy * frame.h), int(fx * frame.w)
            if not (0 <= r < frame.h and 0 <= c < frame.w):
                continue
            if row["kind"] == "peak":
                assert land[r, c]
            if view == "coastal_landforms" and row["kind"] not in ("atoll", "island_arc"):
                window = land[max(r - 1, 0):r + 2, max(c - 1, 0):c + 2]
                assert window.any() and not window.all(), row["kind"]
    assert _hashes(world) == before


def test_sites_go_to_the_ground_that_makes_them():
    from world.frames import LAEAFrame
    frame = LAEAFrame(0.0, 0.0, 10.0, 40, 40, 6371.0, x_min_km=-200.0, y_max_km=200.0)
    land = np.zeros((40, 40), dtype=bool)
    land[:, :20] = True
    elevation = np.where(land, 100.0, -50.0)
    elevation[18, 8] = 900.0
    data = {"land": land, "elevation": elevation, "lake": np.zeros_like(land),
            "is_river": np.zeros_like(land), "coast_kind": np.zeros((40, 40), dtype=np.int8)}

    class Fields(dict):
        @property
        def files(self):
            return list(self)

    # A peak a cell or two from the highest ground, a headland out at sea
    # two cells from the shore.
    lat, lon = frame.lonlat_at(np.array([9.5 / 40, 22.5 / 40]), np.array([17.5 / 40, 10.5 / 40]))
    rows = [{"id": "L1", "kind": "peak", "lat": float(lat[0]), "lon": float(lon[0])},
            {"id": "F1", "kind": "headland", "lat": float(lat[1]), "lon": float(lon[1])}]
    # A world of 40 rows: one world cell is about 50 of these cells.
    placed = cc.place_sites(rows, frame, Fields(data), (400, 800))
    fx, fy = frame.fractions(placed[0]["lat"], placed[0]["lon"])
    assert (int(fy * 40), int(fx * 40)) == (18, 8)
    fx, fy = frame.fractions(placed[1]["lat"], placed[1]["lon"])
    assert int(fx * 40) in (19, 20)
    classes = cc._coast_classes(Fields({"land": land, "coast_kind": np.array([[0, 1, 4, 11]])}))
    from world.geosite_specs import COAST_KINDS
    assert [COAST_KINDS[v - 1] if v else None for v in classes[0]] == [
        None, "fjord", "barrier", "barrier_reef"]


def test_a_town_is_marked_where_it_stands_on_the_plane(tmp_path):
    import json
    from world.decision_maps import _asset_mask
    from world.frames import LAEAFrame
    from world.measurements import plane_of
    frame = LAEAFrame(40.0, 10.0, 10.0, 60, 50, 6371.0)
    (tmp_path / "world_summary.json").write_text(json.dumps(
        {"towns": [{"lat": 40.0, "lon": 10.0, "row": 0, "col": 0}]}))
    mask = _asset_mask(str(tmp_path), frame.shape, plane_of(frame, (180, 360)))
    assert np.argwhere(mask).tolist() == [[25, 30]]


def test_the_world_maps_key_choices_draw_on_the_continent(built):
    """A tile carries the World map key's choices: a class turned off is
    drawn as plain ground (on a view of its own rules and on one the World
    map's painters draw), a switch and a palette change the picture, the
    defaults draw what no choices draw, and a class the key does not know
    is refused."""
    world, number = built["world"], built["number"]
    target = cc.continent_target(world, number)
    # drainage_basins and stream_order: ones the World map's painters draw,
    # the basins classed by the continent's own.
    for view in ("biomes", "drainage_basins", "stream_order"):
        plain = cv.render_tile(world, number, view, 0, 0, 0)
        assert cv.render_tile(world, number, view, 0, 0, 0, choices=cc.Choices()) == plain
        none = cv.render_tile(world, number, view, 0, 0, 0, choices=cc.Choices(include=()))
        assert none != plain and _colours(none) < _colours(plain), view
    switches = cc.Choices(overlays=(("ice_cover", False), ("land_deposits", False),
                                    ("marine_sediments", False)))
    assert (cv.render_tile(world, number, "rock_families", 0, 0, 0, choices=switches)
            != cv.render_tile(world, number, "rock_families", 0, 0, 0))
    viridis = cc.Choices(parameters=(("palette", "viridis"),))
    assert (cv.render_tile(world, number, "rugosity", 0, 0, 0, choices=viridis)
            != cv.render_tile(world, number, "rugosity", 0, 0, 0))
    with pytest.raises(ValueError):
        cc.paint_block(target, "drainage_basins", np.arange(4.0), np.arange(4.0), 1.0,
                       choices=cc.Choices(include=("no_such_class",)))
    with pytest.raises(ValueError):
        cc.paint_block(target, "rugosity", np.arange(4.0), np.arange(4.0), 1.0,
                       choices=cc.Choices(parameters=(("palette", "no_such_palette"),)))
    # A request's choices, read and kept as an export keeps them.
    query = {"include": ["a,b"], "p_palette": ["viridis"], "o_ice_cover": ["0"],
             "p_nonsense": ["x"]}
    read = cc.choices_from_query(lambda name: (query.get(name) or [None])[0], list(query))
    assert read == cc.Choices(("a", "b"), (("palette", "viridis"),), (("ice_cover", False),))
    kept = cc.clean_choices({"include": ["b", "a"], "parameters": {"palette": "viridis"},
                             "overlays": {"ice_cover": False, "rivers": True}})
    assert cc.choices_from_record(kept) == read
    # The viewer says which choices each view's tiles honour.
    rows = {row["id"]: row for row in cv.describe(world, number)["views"]}
    assert rows["biomes"]["filters"]["classes"] and not rows["biomes"]["filters"]["variants"]
    assert rows["rock_families"]["filters"]["overlays"] == list(cc.TILE_OVERLAYS)
    assert "filters" not in rows["relief"]


def test_a_large_map_says_when_its_view_is_drawn_at_world_detail(built):
    from world import large_maps as lm
    world, number = built["world"], built["number"]
    subject = lm.ContinentSubject(world, number)
    layout = lm.Layout(subject.frame, 1200, 1.0)

    def words(view):
        request = lm.clean_request({"subject": {"kind": "continent", "number": number},
                                    "view": view, "size": 1200})
        row = next(row for row in subject.views() if row["id"] == view)
        _shapes, texts, _boxes = lm.furniture(
            layout, subject, "T", "S", world="W",
            world_detail=lm._world_detail(subject, request, row))
        return " | ".join("".join(g[0] for g in text.glyphs) for text in texts)

    assert "Drawn at world detail" in words("currents")
    assert "Drawn at world detail" not in words("relief")
    assert "Drawn at world detail" not in words("drainage")
    request = lm.clean_request({"subject": {"kind": "continent", "number": number},
                                "view": "biomes", "variant": "x",
                                "choices": {"include": ["desert"], "overlays": {"rivers": True}}})
    assert request["choices"] == {"include": ["desert"], "parameters": {}, "overlays": {}}
    assert "choices" not in lm.clean_request({"subject": {"kind": "continent", "number": number}})


def test_a_projection_sheet_is_lettered_and_read_on_the_map(built):
    from world.large_maps import ContinentSubject
    world, number = built["world"], built["number"]
    subject = ContinentSubject(world, number)
    # The middle of a sheet is the middle of the map; past the globe there
    # is nothing to read.
    for projection in cp.PROJECTIONS:
        fx, fy = cp.sheet_point(subject, projection, 0.5, 0.5)
        assert abs(fx - 0.5) < 0.05 and abs(fy - 0.5) < 0.05, projection
    assert cp.sheet_point(subject, "orthographic", 0.005, 0.005) is None
    names = cp.whole_map_names(subject)
    assert names and all(np.isfinite(row["lat"]) for row in names)
    lettered = cp.render(subject, "biomes", "albers", long_px=600)
    bare = cp.render(subject, "biomes", "albers", long_px=600, labels=False)
    assert lettered != bare
    proj = cp.Projection("albers", subject.frame.lat0, subject.frame.lon0, (0.0, 40.0))
    assert cp.caption(subject, proj, "relief").startswith("Albers equal-area conic, centred")
    assert cp.caption(subject, proj, "currents").endswith("Drawn at world detail")
    assert "zentriert" in cp.caption(subject, proj, "relief", "de")


def test_a_continents_atlas_is_the_whole_continent_then_each_realm(built):
    from world import continent_atlas as ca
    from world.continent_gazetteer import catalogue
    world, number = built["world"], built["number"]
    before = _hashes(world)
    rows = ca.plates(world, number)["plates"]
    assert rows[0]["kind"] == "continent" and rows[0]["id"] == "continent"
    realms = [row for row in rows if row["kind"] == "realm"]
    assert realms, "a settled continent has realms"
    found = catalogue(world, number)
    features = {f["id"]: f for f in found["features"] if f["kind"] == "realm"}
    for row in realms:
        # Framed on the whole realm: every one of its cells is on the plate.
        r, c = np.divmod(np.asarray(features[row["id"]]["cells"]), found["shape"][1])
        r0, r1, c0, c1 = row["window"]
        assert r.min() >= r0 and r.max() < r1 and c.min() >= c0 and c.max() < c1
        assert ca.realm_outline(world, number, row["realm"])
    path = ca.plate_png(world, number, realms[0]["id"])
    assert max(Image.open(path).size) == ca.PLATE_PX
    assert ca.plate_png(world, number, realms[0]["id"]) == path
    assert os.path.isfile(ca.plate_png(world, number, "continent", thumb=True))
    with pytest.raises(ca.PlateNotFound):
        ca.plate_png(world, number, "realm-nowhere")
    # Only the atlas's own cache is written.
    assert _hashes(world) == before


# ---------------------------------------------------------------------------
# View quality: keys, region surfaces and the sea floor
# ---------------------------------------------------------------------------

def _world_cells(world: str, lat, lon) -> np.ndarray:
    """The world cell under each point, as one number."""
    from world.continent_tiles import WorldCrop
    with np.load(os.path.join(world, "world_data.npz")) as data:
        height, width = data["elevation"].shape
    crop = WorldCrop(height, width, 6371.0, 0, height, 0, width, {})
    row, col = crop.cell_of(np.nan_to_num(lat), np.nan_to_num(lon))
    return np.asarray(row) * width + np.asarray(col)


def _edge_means(changes, cells, mask) -> tuple[float, float]:
    """Mean changes across and within World cells, counting only masked pairs."""
    across, within = [], []
    for a, b in (((slice(None), slice(1, None)), (slice(None), slice(None, -1))),
                 ((slice(1, None), slice(None)), (slice(None, -1), slice(None)))):
        both = mask[a] & mask[b]
        value = changes(a, b)
        across.append(value[both & (cells[a] != cells[b])])
        within.append(value[both & (cells[a] == cells[b])])
    across, within = np.concatenate(across), np.concatenate(within)
    assert across.size > 50 and within.size > 50
    return float(across.mean()), float(within.mean())


def _edge_ratio(changes, cells, mask) -> float:
    """One when nothing marks the World's cells, far above it for blocks."""
    across, within = _edge_means(changes, cells, mask)
    return across / max(within, 1e-9)


def test_every_continent_and_region_view_has_a_key_that_is_what_it_draws(built):
    """Every view on both maps has a key (a ramp and its range, swatches or
    the rainfall bands), and a stretched view's tiles are drawn over the
    range its key gives: the map's own, not the world's -45..35 °C."""
    from world import region_views as rv
    world, number, rid = built["world"], built["number"], built["rid"]

    def check(key, view):
        scale = key.get("value_scale")
        if scale:
            assert scale["maximum"] > scale["minimum"] and scale["gradient"], view
        else:
            assert key.get("entries") or key.get("legend") == "precipitation", view
            for entry in key.get("entries") or []:
                assert entry[0].startswith("#") and entry[1], view

    for row in cv.describe(world, number)["views"]:
        check(cv.continent_key(world, number, row["id"]), row["id"])
    for row in rv.describe(world, rid, "standard")["views"]:
        check(rv.region_key(world, rid, "standard", row["id"]), row["id"])
    # The region's temperature spans its own range, a few degrees, and its
    # tiles are coloured across that whole ramp.
    key = rv.region_key(world, rid, "standard", "temperature")["value_scale"]
    assert key["maximum"] - key["minimum"] < 40.0
    pixels = np.asarray(Image.open(io.BytesIO(
        rv.render_tile(world, rid, "standard", "temperature", 0, 0, 0))).convert("RGB"))
    assert len(np.unique(pixels.reshape(-1, 3)[::7], axis=0)) > 40
    # A seasonal key is the season's.
    winter = cv.continent_key(world, number, "temperature", season="midwinter")["value_scale"]
    year = cv.continent_key(world, number, "temperature")["value_scale"]
    assert winter["minimum"] < year["minimum"]


def test_drainage_basins_are_the_maps_own(built):
    """A continent and a region holding none of the basins the world lists
    are classed by their own: each basin they route is a class with a
    colour of its own, those the world lists keep its key and colour, the
    key lists them by name or size, and a tile draws them where the
    world's list drew plain ground."""
    from world import region_views as rv
    from world.dynamic_map_controls import dynamic_map_spec
    world, number, rid = built["world"], built["number"], built["rid"]
    listed = {row["key"]: row for row in dynamic_map_spec(world, "drainage_basins")["categories"]}
    for target in (cc.continent_target(world, number), rv.catalogue_target(world, rid, "standard")):
        made = cc.bundle(target, "drainage_basins")
        rows = made["spec"]["categories"]
        basin = np.asarray(made["fields"]["drainage_basin_id"])
        land = np.asarray(made["fields"]["land"], dtype=bool)
        assert 0 < len(rows) <= cc.BASIN_CLASSES
        held = set(np.unique(basin[land]).tolist())
        assert all(int(row["value"]) in held for row in rows)
        assert len({row["color"] for row in rows}) == len(rows)
        for row in rows:
            if row["key"] in listed:
                assert row["color"] == listed[row["key"]]["color"]
            assert row["label"].endswith(" basin") or row["label"].endswith(" km²"), row
        # The largest first, and they cover most of the map's land.
        assert np.isin(basin[land], [row["value"] for row in rows]).mean() > 0.5
        key = cc.key(target, "drainage_basins")
        assert [row["key"] for row in key["categories"]] == [row["key"] for row in rows]
        assert len(key["entries"]) == len(rows)
        # A World map key choice of a basin the map does not hold is taken.
        world_only = sorted(set(listed) - {row["key"] for row in rows})[:1]
        assert cc.resolve(made["spec"], cc.Choices(include=tuple(world_only)))["selected"] \
            == set(world_only)
    # The continent's rivers name some of its basins.
    rows = cc.bundle(cc.continent_target(world, number), "drainage_basins")["spec"]["categories"]
    assert any(row["label"].endswith(" basin") for row in rows)
    tile = cv.render_tile(world, number, "drainage_basins", 0, 0, 0)
    one = cv.render_tile(world, number, "drainage_basins", 0, 0, 0,
                         choices=cc.Choices(include=(rows[0]["key"],)))
    none = cv.render_tile(world, number, "drainage_basins", 0, 0, 0, choices=cc.Choices(include=()))
    assert _colours(tile) > _colours(one) > _colours(none)


def test_a_region_biomes_view_has_no_world_cell_blocks(built):
    """Inland biome boundaries follow finer ground across the World grid."""
    from world import region_views as rv

    world, rid = built["world"], built["rid"]
    with np.load(os.path.join(world, "world_data.npz"), allow_pickle=False) as data:
        world_biomes = data["biome_id"].ravel()
    plan, _record = rv._plan(world, rid, "standard")
    finest = plan["steps"][-1].frame
    pyramid = rv.pyramid(finest.w, finest.h)
    level = min(2, pyramid["max_level"])
    names = rv._view_names("biomes", None)
    maximum_excess = 0.025

    def edges(rgb, cells, land):
        rgb = rgb.astype(int)
        return _edge_means(lambda a, b: np.abs(rgb[a] - rgb[b]).sum(axis=-1) > 24,
                           cells, land)

    transitions = []
    for x in range(2):
        window = rv.tile_window(finest.w, finest.h, level, x, 0)
        rows, cols = cv._pixel_cells(window)
        lat, lon = finest.lonlat_at(((cols + 0.5) / finest.w)[None, :],
                                    ((rows + 0.5) / finest.h)[:, None])
        cells = _world_cells(world, lat, lon)
        sampled = rv._sampled(world, rid, "standard", plan, rows, cols, window["scale"],
                              names, names)
        rgba = np.asarray(Image.open(io.BytesIO(
            rv.render_tile(world, rid, "standard", "biomes", level, x, 0))).convert("RGBA"))
        land = (rgba[..., 3] > 0) & (sampled["_signed"] > 0)
        across, within = edges(rgba[..., :3], cells, land)
        # Low within-cell jump rates can make a few natural crossings look
        # large as a ratio. Measure the excess on World edges here, and
        # require real biome transitions within cells over both tiles: since
        # epoch 241 (G1) tile 1 is all bog (its 1% of salt marsh went with
        # the coast's change), so it has no edges to measure, nor any blocks.
        assert across - within < maximum_excess, (x, across, within)
        transitions.append(within)

        # Paint the same ground with nearest World-cell classes. The same
        # detector must reject these coarse blocks even without a coast.
        blocked = cv.colour("biomes", {**sampled, "biome_id": world_biomes[cells]},
                            land, sampled["_shade"])
        blocked_across, blocked_within = edges(
            np.clip(blocked, 0, 255).astype(np.uint8), cells, land)
        assert blocked_across - blocked_within >= maximum_excess, (x, blocked_across, blocked_within)
    assert max(transitions) > 0.001, transitions



def test_a_region_settlement_view_reads_its_own_places(built):
    """A region's Settlement distribution is its own towns and villages:
    most of its land is lit, not dark ground with a square or two."""
    from world import region_views as rv
    world, rid = built["world"], built["rid"]
    target = rv.catalogue_target(world, rid, "standard")
    made = cc.bundle(target, "settlement_distribution")
    assert made["detail"] == cc.FINE and made["fallback"] is None
    value = np.asarray(made["fields"]["settlement_concentration"], dtype=float)
    land = np.asarray(made["fields"]["land"], dtype=bool)
    assert np.mean(value[land] > 0.2) > 0.5
    assert np.nanmax(value[land]) == pytest.approx(1.0)


def test_the_continent_sea_floor_has_no_world_cell_steps(built):
    """The sea floor changes as much across the world's cell boundaries as
    within them, on the shelf and the deep floor alike, and each world cell
    keeps the world's mean, but in the open sea, where it is eased by at
    most the cap (docs/scientific-evidence/seabed-2026-10-30), on a low
    plain or a shoal, whose mean is lifted or sunk towards the ground round
    it (continent_terrain.low_plain_lift, shoal_sink), and on land the
    coast took sea into (continent_terrain.moved_world_means)."""
    from world import continent_generation as gen
    from world import continent_terrain as terrain
    from world.continent_tiles import WorldCrop
    world, number = built["world"], built["number"]
    frame = cv._frame(world, number)
    fields = cv.arrays(world, number, ("elevation", "land"))
    z = np.asarray(fields["elevation"], dtype=float)
    owner = gen.tile_owner(world, number)
    cells = _world_cells(world, frame.lat_deg, frame.lon_deg)
    sea = (owner >= 0) & ~np.asarray(fields["land"], dtype=bool) & (z < -20.0)

    def step(a, b):
        return np.abs(z[a] - z[b])

    assert _edge_ratio(step, cells, sea) < 1.2
    assert _edge_ratio(step, cells, sea & (z > -400.0)) < 1.05
    with np.load(os.path.join(world, "world_data.npz")) as data:
        world_z = data["elevation"].astype(float)
        ease = terrain.sea_floor_ease(world_z, data["land"]).astype(float).ravel()
        height, width = world_z.shape
        crop = WorldCrop(height, width, 1.0, 0, height, 0, width,
                         {"elevation": world_z, "land": data["land"], "lake": data["lake"]})
        lift = (terrain.low_plain_lift(crop) + terrain.shoal_sink(crop)).ravel()
        world_z = world_z.ravel()
        world_land = np.asarray(data["land"], dtype=bool).ravel()
    # World cells wholly on the frame: none its edge cuts.
    edge = np.zeros(z.shape, dtype=bool)
    edge[:2] = edge[-2:] = edge[:, :2] = edge[:, -2:] = True
    cut = np.isin(np.arange(world_z.size), cells[edge])
    whole = np.bincount(cells.ravel(), minlength=world_z.size)
    count = np.bincount(cells[owner >= 0], minlength=world_z.size)
    total = np.bincount(cells[owner >= 0], weights=z[owner >= 0], minlength=world_z.size)
    fine_sea = np.bincount(cells[owner >= 0], weights=(~np.asarray(fields["land"], dtype=bool))[owner >= 0],
                           minlength=world_z.size)
    moved = world_land & (fine_sea > 0)
    kept = (count == whole) & (count > 0) & ~cut & ~moved
    assert kept.sum() > 50
    # Land the coast took sea into keeps less than its land's mean, never more.
    held = (count == whole) & (count > 0) & ~cut & moved
    assert (total[held] / count[held] <= (world_z + lift)[held] + 0.5).all()
    assert np.abs(total[kept] / count[kept] - (world_z + ease + lift)[kept]).max() < 0.5
    eased = kept & (ease != 0.0)
    assert eased.sum() > 20 and (kept & (ease == 0.0)).sum() > 50
    assert np.abs(ease).max() <= terrain.SEA_FLOOR_EASE_CAP_M + 1e-3


def test_a_region_view_is_worked_out_on_a_finer_simulated_step_once_zoomed_in(built):
    """Zoomed in past a region's first step, the views it works out on its
    own ground (river hierarchy, roughness) are computed tile by tile on its
    finer simulated step, as a continent's are on its finer tiles; at the
    whole region's zoom nothing changes."""
    from world import region_views as rv
    world, rid = built["world"], built["rid"]
    plan, record = rv._plan(world, rid, "standard")
    steps = plan["steps"]
    if not any(sf.kind == "simulated" for sf in steps[1:]):
        pytest.skip("this region simulates its first step only")
    first, finest = steps[0], steps[-1]
    target = rv.catalogue_target(world, rid, "standard")
    rows = np.arange(finest.frame.h // 2 - 32, finest.frame.h // 2 + 32, dtype=float)
    cols = np.arange(finest.frame.w // 2 - 32, finest.frame.w // 2 + 32, dtype=float)
    # The whole region on screen: the first step's own cells draw it.
    assert target.finer(rows, cols, 0.5 / first.units) == []
    deep = 1.0
    sf = rv.finer_step(plan, record, deep)
    assert sf is not None and sf.kind == "simulated" and sf.step >= 1
    parts = target.finer(rows, cols, deep)
    assert parts
    held = np.zeros((rows.size, cols.size), dtype=bool)
    for prow, pcol, part in parts:
        assert part.compute.cell_km == pytest.approx(sf.frame.cell_km)
        made = cc.bundle(part, "rugosity")
        assert made["detail"] == cc.FINE and made["fallback"] is None
        held[prow, pcol] = True
    assert held.all()
    finer = cc.paint_block(target, "rugosity", rows, cols, deep)
    target.finer = None
    coarse = cc.paint_block(target, "rugosity", rows, cols, deep)
    assert np.abs(finer - coarse).mean() > 0.5


def test_a_region_s_heightmap_is_its_finest_ground_in_16_bit_grey(built):
    """Export › Heightmap on a region map: its finest step's ground as a
    16-bit PNG on the region's own plane, the greys read back as metres by
    the scale in its text."""
    import io
    import json

    from PIL import Image

    from studio_routes.region_world_reads import get_region_heightmap
    from world import region_generation as rg
    from world import region_views as rv
    world, rid = built["world"], built["rid"]
    body, scale = rv.region_heightmap(world, rid, "standard")
    plan, _record = rv._plan(world, rid, "standard")
    finest = plan["steps"][-1]
    image = Image.open(io.BytesIO(body))
    assert image.mode.startswith("I;16") or image.mode == "I"
    assert image.size == (finest.frame.w, finest.frame.h)
    told = json.loads(image.text["cartovox:heightmap"])
    assert told["projection"] == "laea" and "Lambert azimuthal" in image.text["Description"]
    assert told["cell_m"] == pytest.approx(finest.frame.cell_km * 1000.0, abs=1e-3)
    ground = rg.level_fields(world, rid, "standard", ["elevation"], plan=plan)["elevation"]
    grey = np.asarray(image, dtype=float)
    metres = scale["low_m"] + grey * scale["metres_per_step"]
    assert np.abs(metres - ground).max() <= scale["metres_per_step"]
    answer = get_region_heightmap("w", world, {"region": [rid], "level": ["standard"], "bits": ["8"]}, {})
    assert answer.content_type == "image/png" and Image.open(io.BytesIO(answer.body)).mode == "L"
    refused = get_region_heightmap("w", world, {"region": [rid], "bits": ["12"]}, {})
    assert refused.status == 400


def test_a_continent_s_heightmap_is_its_standard_ground_in_16_bit_grey(built):
    """Export › Heightmap on a continent map: its Standard ground as a 16-bit
    PNG on the continent's own plane, the greys read back as metres by the
    scale in its text."""
    import io
    import json

    from PIL import Image

    from studio_routes.continent_reads import get_continent_heightmap
    world, number = built["world"], built["number"]
    body, scale = cv.continent_heightmap(world, number)
    frame = cv._frame(world, number)
    image = Image.open(io.BytesIO(body))
    assert image.mode.startswith("I;16") or image.mode == "I"
    assert image.size == (frame.w, frame.h)
    told = json.loads(image.text["cartovox:heightmap"])
    assert told["projection"] == "laea" and "Lambert azimuthal" in image.text["Description"]
    assert told["cell_m"] == pytest.approx(frame.cell_km * 1000.0, abs=1e-3)
    assert told["lat0"] == pytest.approx(frame.lat0, abs=1e-5)
    ground = cv.arrays(world, number, ["elevation"])["elevation"]
    grey = np.asarray(image, dtype=float)
    metres = scale["low_m"] + grey * scale["metres_per_step"]
    assert np.abs(metres - ground).max() <= scale["metres_per_step"]
    query = {"number": [str(number)], "bits": ["8"]}
    answer = get_continent_heightmap("w", world, query, {})
    assert answer.content_type == "image/png" and Image.open(io.BytesIO(answer.body)).mode == "L"
    refused = get_continent_heightmap("w", world, {"number": [str(number)], "bits": ["12"]}, {})
    assert refused.status == 400


def test_a_region_says_which_continent_it_lies_on(built):
    """The region map's breadcrumb (World › continent › region) reads the
    continent the region was drawn on."""
    from world import continents as cn
    from world import region_views as rv
    world, number, rid = built["world"], built["number"], built["rid"]
    continent = rv.describe(world, rid, "standard")["continent"]
    assert continent["number"] == number
    assert continent["status"] == "generated"
    # Every land cell of the continent reads it, with no reach.
    analysis = cn.analyse(world)
    label = next(row["label"] for row in analysis["continents"] if row["number"] == number)
    rows, cols = np.nonzero(np.asarray(analysis["labels"]) == label)
    grid = analysis["grid"]
    middle = len(rows) // 2
    found = cn.continent_at(world, float(grid.lat_deg[rows[middle]]),
                            float(grid.lon_deg[cols[middle]]))
    assert found["number"] == number


def test_a_region_view_reads_a_finer_level_where_it_simulates_finer_cells(built, monkeypatch):
    """Where High is built over a region's Standard (here under a window)
    and simulates finer cells than Standard does, zoomed in the views are
    worked out tile by tile on High's finer simulated step there, on
    Standard's key, and on Standard's own steps elsewhere."""
    import os

    from world import region_generation as rg
    from world import region_maps as rm
    from world import region_views as rv
    world, rid = built["world"], built["rid"]
    plan, _record = rv._plan(world, rid, "standard")
    before = [sf.frame.cell_km for sf in plan["steps"]]
    # High's physics reaching below Standard's, as on a continent-sized
    # region, without changing Standard's own chain.
    monkeypatch.setattr(rm, "PHYSICS_FLOOR_KM", 0.3)
    side = rm.read_spec(world, rid)
    high_plan = rm.plan_level(world, side, "high")

    def sim(steps):
        return min(sf.frame.cell_km for sf in steps if sf.kind == "simulated")

    if ([sf.frame.cell_km for sf in rm.plan_level(world, side, "standard")["steps"]] != before
            or not sim(high_plan["steps"]) < sim(plan["steps"]) - 1e-9):
        pytest.skip("this region's High simulates no finer cells")
    finest = plan["steps"][-1]
    middle_x = finest.frame.x_min_km + finest.frame.w * finest.frame.cell_km / 2
    middle_y = finest.frame.y_max_km - finest.frame.h * finest.frame.cell_km / 2
    rg.generate(world, rid, "high", workers=1,
                window=[middle_x - 10, middle_x + 10, middle_y - 10, middle_y + 10])
    try:
        target = rv.catalogue_target(world, rid, "standard")
        rows = np.arange(finest.frame.h // 2 - 16, finest.frame.h // 2 + 16, dtype=float)
        cols = np.arange(finest.frame.w // 2 - 16, finest.frame.w // 2 + 16, dtype=float)
        deep = 4.0
        parts = target.finer(rows, cols, deep)
        own = [part for _r, _c, part in parts if part.key[3] == "standard"]
        high = [(prow, pcol, part) for prow, pcol, part in parts if part.key[3] == "high"]
        assert own and high
        for prow, pcol, part in high:
            assert part.compute.cell_km == pytest.approx(sim(high_plan["steps"]))
            made = cc.bundle(part, "rugosity")
            assert made["detail"] == cc.FINE and made["fallback"] is None
        finer = cc.paint_block(target, "rugosity", rows, cols, deep)
        target.finer = lambda r, c, s: [p for p in parts if p[2].key[3] == "standard"]
        standard = cc.paint_block(target, "rugosity", rows, cols, deep)
        # Read where the ground has relief at either level. Ground flat at
        # both sits on the ramp's floor colour, which no finer level can
        # change: since GR3's isotropic smoothing (446ba93bd) this seed's
        # region centre is flatter, and 606 of the 707 unchanged pixels
        # were that one floor colour, so a whole-block mean measured how
        # rugged the seeded ground is rather than whether High is read.
        colours, counts = np.unique(standard.reshape(-1, 3), axis=0, return_counts=True)
        floor = colours[counts.argmax()]
        relief = (standard != floor).any(-1) | (finer != floor).any(-1)
        changed = (finer != standard).any(-1)
        assert relief.sum() > 0.2 * relief.size
        assert changed[relief].mean() > 0.6
        assert np.abs(finer - standard)[relief].mean() > 0.5
    finally:
        os.remove(rg.build_path(world, rid, "high"))
        cc.clear()


def test_saving_the_same_named_ramp_invalidates_saved_closer_paint(tmp_path):
    from world import colour_ramps
    world = str(tmp_path)
    ramp = {"id": "ink", "name": "Ink", "kind": "relative", "stops": [[0, "#cccccc"], [100, "#000000"]]}
    colour_ramps.save(world, [ramp])
    old = cc.view_source_stamp(world, "rugosity")
    colour_ramps.save(world, [{**ramp, "stops": [[0, "#cccccc"], [100, "#880000"]]}])
    assert cc.view_source_stamp(world, "rugosity") != old


def test_listing_views_reads_the_kept_world_catalogue_not_every_spec(tmp_path, monkeypatch):
    from world import continent_catalog as cc, dynamic_map_controls, flat_closer, kept_answers
    world = tmp_path / "w1"
    world.mkdir()
    offered = sorted(cc.DETAIL)[:3]
    rows = [{"id": view, "dynamic": {"mode": "scalar"} if view in offered else None}
            for view in cc.DETAIL]
    monkeypatch.setattr(kept_answers, "read_kept",
                        lambda folder, name, parts=None, roots=(): {"views": rows}
                        if name == "maps" and parts == "w1" else None)
    monkeypatch.setattr(flat_closer, "missing_figures", lambda folder: set())

    def refused(*_args, **_kwargs):
        raise AssertionError("a kept catalogue says which views exist")
    monkeypatch.setattr(dynamic_map_controls, "dynamic_map_spec", refused)
    listed = [row["id"] for row in cc.views(str(world)) if row["id"] in cc.DETAIL]
    assert listed == [view for view in cc.DETAIL if view in offered]
