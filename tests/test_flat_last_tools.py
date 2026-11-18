"""The last tools a flat world opens (docs/design/flat-worlds.md section 15):
campaigns and the players' atlas measured on the sheet, the large map as
the plain km sheet, Render Studio's tilt, seas and terrain, Sharpen as I
zoom re-simulating on the sheet, the name forge's realm tongues and Living
History's food at a sheet's edges."""

import json
import math
import os
import shutil
import subprocess

import numpy as np
import pytest

from world import campaign_fog
from world.config import PlanetConfig
from world.planar_grid import Sheet, current_sheet, measuring, sheet_grid

SHEET = Sheet(6000.0, 4000.0)


@pytest.fixture(scope="module")
def flat_world(tmp_path_factory):
    from world.flat_world import build
    out = tmp_path_factory.mktemp("worlds") / "flat-last"
    cfg = PlanetConfig(width=180, height=120, world_shape="flat", seed=7, out_dir=str(out),
                       flat_width_km=6000.0, flat_height_km=4000.0)
    build(cfg)
    return str(out)


# -- campaigns ---------------------------------------------------------------

def test_the_fog_measures_straight_on_the_sheet_and_as_before_on_a_globe():
    # 36 frame degrees east are 600 km on a 6,000 km sheet; 18 north are 400.
    with measuring(SHEET):
        assert campaign_fog.distance_km([0, 0], [36, 0]) == pytest.approx(600.0)
        assert campaign_fog.distance_km([0, 0], [0, 18]) == pytest.approx(400.0)
        # A path step's corridor, straight: 300 km south of a segment along the middle.
        assert campaign_fog._segment_km((0.0, -13.5), (-30.0, 0.0), (30.0, 0.0), 1.0) \
            == pytest.approx(300.0)
    globe = campaign_fog.distance_km([0, 0], [36, 0], 6371.0)
    assert globe == pytest.approx(2 * math.pi * 6371.0 / 10, rel=1e-6)


def test_a_fog_circle_is_round_in_km_on_the_sheet():
    fog = {"enabled": True, "steps": [{"op": "reveal", "kind": "circle", "radius_km": 500.0,
                                      "points": [[0.0, 0.0]]}]}
    with measuring(SHEET):
        seen = campaign_fog.raster_visibility(fog, 360, 180)
        # 500 km is 30 frame degrees east-west and 22.5 north-south.
        row = seen[90]
        assert int(row.sum()) == pytest.approx(60, abs=2)
        assert int(seen[:, 180].sum()) == pytest.approx(45, abs=2)
        assert campaign_fog.visible(fog, 29.0, 0.0) and not campaign_fog.visible(fog, 31.0, 0.0)
        mask = campaign_fog.svg_mask_shapes(fog["steps"][0], 360.0, 180.0)
    assert 'rx="30.0"' in mask and 'ry="22.5"' in mask


def test_the_browser_reads_the_sheet_as_the_server_does():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    path = os.path.join(os.path.dirname(__file__), "..", "web", "campaign-fog.js")
    script = f"""
    const fog = require({json.dumps(os.path.abspath(path))});
    const sheet = fog.measureFor({{planet: {{sheet_km: [6000, 4000]}}, flat_world: {{edge: 'sea'}}}}, null);
    const globe = fog.measureFor({{planet: {{radius_km: 6371}}}}, {{radius_km: 5000}});
    const step = {{op: 'reveal', kind: 'circle', radius_km: 500, points: [[0, 0]]}};
    console.log(JSON.stringify({{
      east: fog.distanceKm([0, 0], [36, 0], sheet), north: fog.distanceKm([0, 0], [0, 18], sheet),
      inside: fog.visible({{enabled: true, steps: [step]}}, 29, 0, sheet),
      outside: fog.visible({{enabled: true, steps: [step]}}, 31, 0, sheet),
      ring: fog.circleRing([0, 0], 600, sheet, 4), globe}}));
    """
    out = json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True,
                                    check=True).stdout)
    assert out["east"] == pytest.approx(600.0) and out["north"] == pytest.approx(400.0)
    assert out["inside"] and not out["outside"]
    assert out["ring"][0] == pytest.approx([0.0, 27.0]) and out["ring"][1][0] == pytest.approx(36.0)
    # A globe keeps the lore map's radius, as before.
    assert out["globe"] == 5000


def test_the_living_world_and_the_battles_measure_on_the_sheet():
    from world import battle_sim, living_world
    with measuring(SHEET):
        km = living_world._km(0.0, 0.0, np.array([0.0, 18.0]), np.array([36.0, 0.0]), 9999.0)
        assert km == pytest.approx([600.0, 400.0])
        assert battle_sim._distance_km(0.0, 0.0, 0.0, 36.0, 9999.0) == pytest.approx(600.0)
    assert living_world._km(0.0, 0.0, np.array([0.0]), np.array([36.0]), 6371.0)[0] \
        == pytest.approx(2 * math.pi * 6371.0 / 10, rel=1e-6)


def test_the_flat_build_keeps_a_clean_sheet_for_the_players_pages(flat_world):
    for name in ("01_relief.png", "02_biomes.png"):
        assert os.path.isfile(os.path.join(flat_world, "projection_sources", name))


# -- the route guard ---------------------------------------------------------

@pytest.mark.parametrize("family,tail", [
    ("world_read", "campaigns"), ("world_read", "campaigns/today"),
    ("world_mutations", "campaigns"), ("world_actions", "campaign-battle"),
    ("world_exports", "export/player-handout"), ("world_exports", "export/player-atlas"),
    ("jobs", "player-atlas/render"), ("world_read", "large-map/plan"),
    ("world_read", "continent-atlas"), ("world_read", "region-atlas/plate"),
    ("world_actions", "large-map/preview"), ("jobs", "large-map/export"),
    ("world_read", "large-map/oblique"),
])
def test_campaigns_and_large_maps_run_measured_on_the_sheet(family, tail):
    from studio_routes.flat_worlds import MEASURED
    assert tail in MEASURED[family]


def test_render_studio_tilt_seas_and_terrain_pass_and_the_tongues_rebuild():
    from studio_routes.flat_worlds import FLAT_JOBS, PASS_THROUGH
    for tail in ("render-studio/oblique", "render-studio/decorate-seas",
                 "render-studio/editable-terrain"):
        assert tail in PASS_THROUGH["world_actions"]
    assert "render-studio/oblique" in PASS_THROUGH["world_tools"]
    assert "render-studio/feature-labels" in PASS_THROUGH["world_read"]
    assert ("jobs", "nation-tongues") in FLAT_JOBS


def test_the_campaign_routes_answer_a_flat_world(flat_world):
    from studio_routes.registry import dispatch_world_mutation_route, dispatch_world_read_route
    root, name = os.path.dirname(flat_world), os.path.basename(flat_world)
    made = dispatch_world_mutation_route("PATCH", f"/api/worlds/{name}/campaigns",
                                         body={"action": "create", "name": "Table"},
                                         worlds_root=root)
    assert made.status == 200 and made.body["campaigns"]
    listing = dispatch_world_read_route(f"/api/worlds/{name}/campaigns", query={},
                                        worlds_root=root)
    assert listing.status == 200 and listing.body.get("available") is not False


# -- the large map -----------------------------------------------------------

def test_the_whole_world_large_map_is_the_plain_km_sheet(flat_world):
    from world.world_large_map import WorldSubject
    subject = WorldSubject(flat_world, "mollweide")
    assert subject.projection == "equirectangular"
    assert subject.projection_name == "Flat sheet (no projection)"
    frame = subject.frame
    assert frame.sheet == SHEET
    assert frame.w / frame.h == pytest.approx(1.5)
    assert frame.cell_km == pytest.approx(6000.0 / 180)
    # A km grid, not a graticule; no tropics to mark; the build's rivers.
    assert subject.graticule() and subject.marked_lines() == []
    with open(os.path.join(flat_world, "atlas_source.json"), encoding="utf-8") as handle:
        reaches = json.load(handle)["hydrology"]["river_reaches"]
    if reaches:
        assert subject.rivers(0.0)


def test_the_large_map_legend_says_where_on_the_sheet_a_window_lies():
    from world import large_maps as lm
    from world.frames import LAEAFrame
    from world.ui_text import Text

    class Subject:
        kind = "continent"
        disc = None

    with measuring(SHEET):
        frame = LAEAFrame(9.0, 36.0, 10.0, 100, 80, SHEET.radius_km)
    layout = lm.Layout(frame, 1000, 1.0)
    shapes, letters, boxes = lm.furniture(layout, Subject(), "Title", "Sub", world="World")
    words = " | ".join("".join(glyph[0] for glyph in item.glyphs) for item in letters)
    assert "Lambert" not in words
    assert "600 km east" in words and "200 km north" in words
    # The line is a catalogued message (tools/localisation/messages.tsv).
    assert Text("A window of the flat sheet, drawn as it lies, its middle {east} km east and "
                "{north} km north of the sheet's middle · {cell} km cells · 1 : {ratio} at "
                "300 dpi", east=1, north=2, cell=3, ratio=4).message()


# -- Sharpen as I zoom -------------------------------------------------------

def test_a_window_is_re_simulated_on_the_sheet(flat_world):
    from world import downscale
    from world.planar_grid import sheet_of
    sheet = sheet_of(flat_world)
    fields, cfg, _stamp = downscale._saved_fields(flat_world)
    height, width = fields["elevation"].shape
    result = downscale.downscale_window(fields, bounds=(30.0, 10.0, -40.0, -10.0), scale=4,
                                        seed=7, planet_radius_km=sheet.radius_km, cfg=cfg,
                                        biomes=False, sheet=sheet)
    # Cells of one size at every row: the sheet's own over the refinement.
    assert result["km_per_cell"] == pytest.approx(sheet.dy_km(height) / 4, abs=1e-3)
    assert result["elevation"].shape[0] > 0
    assert abs(result["conservation"]["max_block_mean_error_m"]) < 1.0


def test_sharpen_falls_back_to_the_sheets_re_simulation(flat_world):
    from studio_routes.registry import dispatch_world_read_route
    from studio_routes.parsers import FileResponse
    root, name = os.path.dirname(flat_world), os.path.basename(flat_world)
    query = {"view": ["relief"], "north": ["30"], "south": ["10"], "west": ["-40"],
             "east": ["-10"], "scale": ["4"], "px": ["512"]}
    plate = dispatch_world_read_route(f"/api/worlds/{name}/downscale/sharpen", query=query,
                                      worlds_root=root)
    assert isinstance(plate, FileResponse)
    climates = dispatch_world_read_route(f"/api/worlds/{name}/downscale/sharpen",
                                         query={**query, "view": ["koppen"]}, worlds_root=root)
    assert isinstance(climates, FileResponse), getattr(climates, "body", None)
    from PIL import Image
    with Image.open(plate.path) as relief, Image.open(climates.path) as classified:
        assert classified.size == relief.size
        assert classified.convert("RGB").tobytes() != relief.convert("RGB").tobytes()
    soils = dispatch_world_read_route(f"/api/worlds/{name}/downscale/sharpen",
                                      query={**query, "view": ["soils"]}, worlds_root=root)
    assert isinstance(soils, FileResponse), getattr(soils, "body", None)


def test_sharpened_flat_climates_distinguish_the_wet_half_of_the_year(tmp_path):
    from world.koppen import KOPPEN_INDEX
    from world.sharpen_views import _flat_koppen

    h, w = 8, 12
    inside = np.ones((h, w), bool)
    inside[0, 0] = False
    temperatures = np.full((12, h, w), 8.0)
    temperatures[6:] = 26.0
    rain = np.full_like(temperatures, 150.0)
    rain[:6, :, :6] = 4.0
    rain[6:, :, 6:] = 4.0
    np.savez(tmp_path / "world_data.npz", flat_koppen=np.zeros((h, w), int),
             flat_inside=inside, flat_temp_monthly=temperatures, flat_precip_monthly=rain)
    result = {"bounds": (90, -90, -180, 180), "scale": 2,
              "land": np.ones((2*h, 2*w), bool), "elevation": np.zeros((2*h, 2*w)),
              "temperature_c": np.full((2*h, 2*w), 17.0),
              "precip_mm": np.full((2*h, 2*w), 924.0)}
    for wraps in (False, True):
        fields = _flat_koppen(result, str(tmp_path), Sheet(6000, 4000, wraps))
        assert fields["koppen_class"].shape == result["land"].shape
        assert np.all(fields["koppen_class"][:, 4] == KOPPEN_INDEX["Cwa"])
        assert np.all(fields["koppen_class"][:, -5] == KOPPEN_INDEX["Csa"])
        assert np.array_equal(fields["flat_inside"], inside.repeat(2, axis=0).repeat(2, axis=1))


# -- Living History at the sheet's edges -------------------------------------

def test_the_fisheries_reach_wraps_only_where_the_edges_meet():
    from world.history_wild import _waters
    labels = np.full((3, 6), -1, np.int32)
    labels[1, 0] = 4
    water = labels < 0
    on_globe = _waters(labels, water, 1)
    assert on_globe[1, 5] == 4
    with measuring(SHEET):
        assert _waters(labels, water, 1)[1, 5] == -1
        assert _waters(labels, water, 1)[1, 1] == 4
    with measuring(Sheet(6000.0, 4000.0, wraps=True)):
        assert _waters(labels, water, 1)[1, 5] == 4


def test_a_sheet_grid_is_the_sheets_cells():
    grid = sheet_grid(SHEET, 40, 60)
    assert (grid.w, grid.h) == (60, 40) and grid.cell_km == pytest.approx(100.0)
    assert not grid.wraps and sheet_grid(Sheet(6000.0, 4000.0, True), 40, 60).wraps
    assert current_sheet() is None


def test_the_herds_habitat_reads_the_sheets_own_plane():
    from world.species_ranges import Habitat
    shape = (20, 30)
    land = np.zeros(shape, bool)
    land[5:15, 5:25] = True
    fields = {"elevation": np.where(land, 300.0, -500.0), "land": land,
              "temp_annual": np.full(shape, 12.0), "temp_warmest": np.full(shape, 20.0),
              "temp_coldest": np.full(shape, 2.0), "precip_annual": np.full(shape, 700.0)}
    habitat = Habitat(fields, radius_km=SHEET.radius_km, plane=sheet_grid(SHEET, *shape))
    # Every cell of the sheet weighs the same.
    assert np.all(habitat.area == 1.0)


# -- the name forge ----------------------------------------------------------

def test_the_flat_name_forge_reads_the_nations_chosen_tongues(flat_world, tmp_path):
    import dataclasses
    from world.config import load_saved_config
    from world.flat_world import build
    from world.manifest import read_json
    from world.names import family_order
    copy = tmp_path / "tongued"
    shutil.copytree(flat_world, copy)
    names = read_json(str(copy / "world_summary.json"), {})["names"]
    if not names.get("realms"):
        pytest.skip("this seed founded no realm")
    key = sorted(names["realms"])[0]
    with open(copy / "lore_overrides.json", "w", encoding="utf-8") as handle:
        json.dump({"realm_tongues": {key: {"family": family_order()[0]}}}, handle)
    cfg, _report = load_saved_config(read_json(str(copy / "world_config.json"), {}))
    build(dataclasses.replace(cfg, out_dir=str(copy)))
    rebuilt = read_json(str(copy / "world_summary.json"), {})["names"]
    intent = (rebuilt.get("language_intent") or {}).get("realm_tongues") or {}
    assert intent.get(key, {}).get("family") == family_order()[0]
