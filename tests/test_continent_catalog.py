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
    rows = cn.analyse(world)["continents"]
    number = min(rows, key=lambda c: c["frames"]["standard"].frame.w
                 * c["frames"]["standard"].frame.h)["number"]
    gen.generate(world, number, workers=1)
    patch = pytest.MonkeyPatch()
    patch.setattr(rm, "DETAIL_LEVELS", {"standard": 300, "high": 600, "ultra": 1200})
    frame = cv._frame(world, number)
    rid = rm.create_region(world, {"kind": "centre", "lat": frame.lat0, "lon": frame.lon0,
                                   "width": 300, "height": 240}, "Probe")["id"]
    rg.generate(world, rid, "standard", workers=1)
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
    own = target.source.fields(("drainage_km2",))
    made = cc.bundle(target, "drainage")
    assert made["detail"] == cc.FINE
    assert np.array_equal(np.asarray(made["fields"]["drainage_km2"], dtype=float),
                          np.asarray(own["drainage_km2"], dtype=float))
    # A field the tiles do not keep is offered at world detail.
    assert "sst_anomaly" in target.source.world_detail_fields
    assert "sst_anomaly" in target.source.available()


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
    for view in ("biomes", "drainage_basins"):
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
