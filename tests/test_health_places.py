"""Every health warning knows its place, and whose ground it is on.

Author-experience audit, 22 October 2026: "link each science warning to the
affected boundary or basin, say whether it applies to imported relief, and
offer a reversible repair preview." These hold the first two: the catalogue
of places (world/health_places.PLACE_KINDS) covers every check that can warn
or err, a located finding saves a bounded set of cells, and a finding in
ground the author supplied says so in plain words.
"""
from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from world.config import CONFIG
from world.health import _ISSUE_TITLES, build_simulation_health
from world.health_places import (GROUND_ASPECT, PLACE_KINDS, PLACE_MAX_CELLS, author_ground,
                                 boundary_place, ground_reading, mask_place, place_cells)
from world.sphere import Grid
from world.tectonics import COLLIDE

ROOT = Path(__file__).resolve().parents[1]
KINDS = {"world", "cells", "region", "basin", "boundary", "reach", "lakes"}
#: Checks the report only ever writes as information or as not applicable.
INFORMATION_ONLY = {
    "climate.earth_extremes", "climate.local_solves", "climate.precipitation_checks",
    "climate.temperature_checks", "hydrology.hack_exponent", "hydrology.river_geometry",
}


def _grid():
    return Grid(40, 20, CONFIG.radius_km)


def _cfg(**changes):
    return replace(CONFIG, width=40, height=20, global_mean_precip_mm=1000.0,
                   target_ice_fraction=-1.0, **changes)


def _fields(land):
    return {
        "temp_annual": np.full(land.shape, 14.0), "temp_warmest": np.full(land.shape, 24.0),
        "temp_coldest": np.full(land.shape, 4.0), "precip_annual": np.full(land.shape, 1000.0),
        "drainage_km2": np.where(land, 1000.0, 0.0), "is_river": np.zeros(land.shape, bool),
        "lake": np.zeros(land.shape, bool), "salt_pan": np.zeros(land.shape, bool),
        "ice_fraction": np.zeros(land.shape), "biome_id": np.where(land, 4, 0).astype(np.int16),
        "suitability": np.where(land, 0.6, 0.0),
    }


def _sea_world():
    """A coarse world with a large round inland sea: two warnings to place."""
    yy, xx = np.mgrid[:20, :40]
    land = xx >= 8
    land[(yy - 10) ** 2 + (xx - 24) ** 2 <= 16] = False
    return land, np.where(land, 300.0, -2500.0)


def test_every_check_that_can_warn_names_its_kind_of_place():
    source = (ROOT / "world" / "health.py").read_text(encoding="utf-8")
    ids = set(re.findall(
        r'"((?:data|terrain|climate|ecology|hydrology|civilization|tectonics)\.[a-z_]+)"', source))
    ids |= set(_ISSUE_TITLES) | {"hydrology.dry_channel_heights"}
    warning_capable = ids - INFORMATION_ONLY
    missing = sorted(warning_capable - set(PLACE_KINDS))
    assert not missing, f"checks with no place kind: {missing}"
    assert set(PLACE_KINDS.values()) <= KINDS
    assert set(GROUND_ASPECT) <= set(PLACE_KINDS)
    # A whole-world finding is never said to be in the author's ground.
    assert not {key for key, kind in PLACE_KINDS.items() if kind == "world"} & set(GROUND_ASPECT)


def test_every_finding_in_a_built_report_has_a_place_or_says_it_is_the_whole_world():
    land, elevation = _sea_world()
    report = build_simulation_health(_grid(), _cfg(), elevation=elevation, land=land,
                                     arrays=_fields(land))
    findings = [check for check in report["checks"] if check["status"] in {"warning", "error"}]
    assert {check["id"] for check in findings} >= {
        "data.production_resolution", "terrain.compact_inland_seas"}
    for check in findings:
        place = check.get("place")
        assert place, check["id"]
        if place["kind"] == "world":
            assert PLACE_KINDS[check["id"]] == "world"
            continue
        cells = place_cells(place)
        assert cells is not None and cells.any(), check["id"]
        assert place["cell_count"] >= place["shown_count"] >= 1
    sea = next(check for check in findings if check["id"] == "terrain.compact_inland_seas")
    # The basin itself, whole: the sea's 49 cells, and nothing on land.
    assert sea["place"]["kind"] == "region"
    assert sea["place"]["cell_count"] == int((~land[:, 8:]).sum())
    assert not land[place_cells(sea["place"])].any()
    # A passing check pays nothing and keeps nothing.
    assert all("place" not in check for check in report["checks"] if check["status"] == "pass")


def test_a_place_is_bounded_and_round_trips_through_its_cells():
    mask = np.zeros((90, 180), dtype=bool)
    mask[40:46, 100:110] = True
    place = mask_place(mask, "region", whole=True)
    assert np.array_equal(place_cells(place), mask)
    assert place["step"] == 1 and place["bounds"]["north"] == 10.0 and place["bounds"]["south"] == -2.0
    assert place["bounds"]["west"] == 20.0 and place["bounds"]["east"] == 40.0
    # Across the date line the run of columns wraps: west is east of east.
    seam = np.zeros((90, 180), dtype=bool)
    seam[10:12, :3] = seam[10:12, -3:] = True
    bounds = mask_place(seam, "cells", whole=True)["bounds"]
    assert bounds["west"] == 174.0 and bounds["east"] == -174.0
    # A large set is kept on a coarser grid and still covers every cell.
    big = np.zeros((180, 360), dtype=bool)
    big[20:120, 40:300] = True
    coarse = mask_place(big, "basin", whole=True)
    assert len(coarse["cells"]) <= PLACE_MAX_CELLS and coarse["step"] > 1
    assert place_cells(coarse)[big].all()
    # A scattered set is shown where it is densest, and counted in full.
    scattered = np.zeros((180, 360), dtype=bool)
    scattered[::17, ::23] = True
    scattered[60:70, 200:212] = True
    shown = mask_place(scattered, "cells")
    assert shown["cell_count"] == int(scattered.sum()) > shown["shown_count"]
    assert 60 <= shown["center"]["row"] < 70 and 200 <= shown["center"]["column"] < 212


def test_a_boundary_place_is_the_stretch_around_its_strongest_cell_and_names_its_plates():
    btype = np.zeros((20, 40), dtype=np.int8)
    btype[4:16, 10] = COLLIDE
    btype[2, 30:34] = COLLIDE
    intensity = np.where(btype == COLLIDE, 0.4, 0.0)
    intensity[9, 10] = 1.0
    plates = np.where(np.arange(40)[None, :] < 10, 3, 7) * np.ones((20, 1), dtype=int)
    place = boundary_place(btype, intensity, (COLLIDE,), plates)
    assert place["kind"] == "boundary" and place["cell_count"] == 12
    assert place["plates"] == [3, 7]
    assert place_cells(place)[4:16, 10].all() and not place_cells(place)[2, 30:34].any()


def test_a_warning_on_generated_ground_carries_no_ground_note():
    land, elevation = _sea_world()
    report = build_simulation_health(_grid(), _cfg(), elevation=elevation, land=land,
                                     arrays=_fields(land))
    assert all("ground" not in check for check in report["checks"])


def _imported(tmp_path, mapping, *, recipe=None):
    (tmp_path / "terrain_import.json").write_text(json.dumps({"mapping": mapping}))
    if recipe is not None:
        (tmp_path / "terrain_import_recipe.json").write_text(json.dumps(recipe))
    return str(tmp_path)


def test_imported_heights_are_the_authors_relief_and_say_whether_they_are_kept(tmp_path):
    land, _elevation = _sea_world()
    world = _imported(tmp_path, {"relief_basis": "author image luminance",
                                 "height_sources": {"land": {"source": "picture"},
                                                    "sea": {"source": "picture"}}})
    rebuilt = author_ground(_cfg(terrain_heightmap_path="relief.png"), world, land)
    kept = author_ground(_cfg(terrain_heightmap_path="relief.png", terrain_ground="as_supplied"),
                         world, land)
    mask = np.zeros(land.shape, dtype=bool)
    mask[5:8, 20:24] = True
    place = mask_place(mask, "cells", whole=True)
    reading = ground_reading("hydrology.hairpin_turns", place, kept)
    assert reading["source"] == "imported" and reading["kept"] is True
    assert reading["message"] == "This is in the relief you imported; CartoVox keeps it as drawn."
    assert reading["i18n"]["message"]["key"] == reading["message"]
    assert ground_reading("hydrology.hairpin_turns", place, rebuilt)["message"] == (
        "This is in the relief you imported; CartoVox rebuilt its heights from your picture.")
    # Climate and biomes are what CartoVox simulated on the author's ground,
    # wherever they are; a data finding is about no ground at all.
    biome = ground_reading("ecology.biome_speckle", place, kept)
    assert biome["source"] == "simulated" and biome["kept"] is False
    assert biome["message"] == ("This is about what CartoVox simulated on your ground, "
                                "not about the relief you imported.")
    assert ground_reading("climate.water_budget", {"kind": "world"}, kept)["source"] == "simulated"
    assert ground_reading("data.production_resolution", {"kind": "world"}, kept) is None


def test_a_coastline_import_keeps_the_coast_but_not_the_relief(tmp_path):
    land, _elevation = _sea_world()
    world = _imported(tmp_path, {"relief_basis": "author coastline mask with generated tectonic "
                                                 "relief rescaled inside land and water"},
                      recipe={"drawn_canvas": {"width": 40}})
    author = author_ground(_cfg(terrain_heightmap_path="mask.png"), world, land)
    sea = mask_place(~land & (np.arange(40)[None, :] >= 8), "region", whole=True)
    # The author drew the coastline only, so every height is CartoVox's.
    heights = ground_reading("hydrology.hairpin_turns", sea, author)
    assert heights["source"] == "simulated" and heights["kept"] is False
    assert heights["message"] == (
        "This is in heights CartoVox simulated; you drew the coastline, not the relief.")
    coast = ground_reading("terrain.compact_inland_seas", sea, author)
    assert coast["source"] == "drawn" and coast["aspect"] == "coast"
    assert coast["message"] == "This is in the coastline you drew; CartoVox keeps it as drawn."


def test_a_sheet_placed_as_a_region_is_the_authors_only_inside_its_placement(tmp_path):
    land = np.ones((20, 40), dtype=bool)
    world = _imported(tmp_path, {"relief_basis": "author image luminance"}, recipe={
        "world_completion": {"enabled": True, "placed_bounds_pixels": [0, 0, 10, 20],
                             "canvas_shape": [20, 40]}})
    author = author_ground(_cfg(terrain_heightmap_path="relief.png"), world, land)
    inside = np.zeros(land.shape, dtype=bool)
    inside[2:4, 2:4] = True
    outside = np.zeros(land.shape, dtype=bool)
    outside[15:17, 30:32] = True
    assert ground_reading("terrain.elevation_range", mask_place(inside, "cells", whole=True),
                          author)["source"] == "imported"
    # Outside it the ground is CartoVox's, and across its edge it is both.
    simulated = ground_reading("terrain.elevation_range", mask_place(outside, "cells", whole=True),
                               author)
    assert simulated["source"] == "simulated" and simulated["message"] == (
        "This is in ground CartoVox simulated, outside the relief you imported.")
    across = np.zeros(land.shape, dtype=bool)
    across[8:12, 18:22] = True
    partly = ground_reading("terrain.elevation_range", mask_place(across, "cells", whole=True),
                            author)
    assert partly["source"] == "partly" and partly["message"] == (
        "This is partly in the relief you imported and partly in ground CartoVox simulated.")


def test_preserved_ground_is_the_authors_on_any_world_and_drops_a_breach_repair(tmp_path):
    grid = _grid()
    land, elevation = _sea_world()
    preserved = np.zeros(land.shape, dtype=bool)
    preserved[:, 8:] = True
    np.savez_compressed(tmp_path / "terrain_preservation.npz", version=np.array(1),
                        mask=preserved, values=np.zeros(int(preserved.sum())),
                        radius_km=np.array(grid.radius_km))
    author = author_ground(_cfg(), str(tmp_path), land)
    assert author is not None and author.relief is None
    report = build_simulation_health(grid, _cfg(), elevation=elevation, land=land,
                                     arrays=_fields(land), author=author)
    sea = next(check for check in report["checks"] if check["id"] == "terrain.compact_inland_seas")
    assert sea["ground"]["source"] == "preserved"
    assert sea["ground"]["message"] == (
        "This is in ground you preserved or built; CartoVox keeps it as it stands.")
    # The sculpt repair stays: a stroke still reshapes the author's ground.
    assert sea["repair"]["kind"] == "prepared_sculpt"


def _render_health(report):
    from node_helpers import run_commonjs

    return run_commonjs(ROOT / "web" / "world-dashboard.js", f"""
      const escapeHtml = value => String(value ?? '').replaceAll('&', '&amp;')
        .replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;');
      const dashboard = api.create({{escapeHtml, value: value => String(value),
                                     state: {{activeWorldId: 'w'}}}});
      return dashboard.renderHealth({json.dumps(report)}, true, []);
    """)


def test_the_map_outlines_a_place_cell_by_cell_and_frames_its_bounds():
    from node_helpers import run_commonjs

    mask = np.zeros((20, 40), dtype=bool)
    mask[4:7, 10:14] = True
    mask[5, 14] = True
    place = mask_place(mask, "region", whole=True)
    drawn = run_commonjs(ROOT / "web" / "health-repairs.js", f"""
      const geometry = {{
        latLonToFraction: (lat, lon) => ({{x: (lon + 180) / 360, y: (90 - lat) / 180}}),
        latLonToPoint: (plate, lat, lon) => ({{x: plate.left + (lon + 180) / 360 * plate.width,
                                              y: plate.top + (90 - lat) / 180 * plate.height}}),
      }};
      const plate = {{left: 0, top: 0, width: 400, height: 200}};
      const markup = api.areaMarkup({json.dumps(place)}, plate, geometry);
      const aim = api.frame({json.dumps(place)}, plate, {{clientWidth: 400, clientHeight: 200}}, geometry);
      return {{fill: (markup.match(/Z/g) || []).length,
               edges: (markup.match(/class="map-focus-area-edge" d="([^"]*)"/)[1].match(/M/g) || []).length,
               aim}};
    """)
    assert drawn["fill"] == int(mask.sum()) == 13
    # The outline runs round the set and nowhere inside it: 4 cell edges
    # along the block's top and bottom, 3 down its west side, 2 on its east
    # side beside the extra cell, and that cell's own 3.
    assert drawn["edges"] == 16
    assert drawn["aim"]["middle"] == {"lat": 40.5, "lon": -67.5}
    assert 1 < drawn["aim"]["zoom"] <= 6


def test_the_panel_ranks_the_authors_ground_last_and_reads_old_unlocated_findings():
    location = {"latitude": 10.0, "longitude": 20.0, "row": 5, "column": 9, "layer": "relief"}
    place = mask_place(np.eye(20, 40, dtype=bool), "cells", whole=True)
    report = {"status": "review", "score": 85, "counts": {"warnings": 4}, "checks": [
        {"id": "hydrology.hairpin_turns", "status": "warning", "title": "Authored hairpins",
         "message": "", "location": location, "place": place,
         "ground": {"source": "imported", "message": "This is in the relief you imported; "
                                                    "CartoVox keeps it as drawn."}},
        {"id": "data.production_resolution", "status": "warning", "title": "Whole world",
         "message": "", "place": {"kind": "world"}},
        # Saved before places were recorded: a cell to show, nothing more.
        {"id": "terrain.elevation_range", "status": "warning", "title": "Old record",
         "message": "", "location": location},
        {"id": "climate.water_budget", "status": "warning", "title": "Old and unlocated",
         "message": ""},
        # Said to be CartoVox's ground, so it reads with the generated ground.
        {"id": "hydrology.orthogonal_turns", "status": "warning", "title": "Simulated corners",
         "message": "", "location": location, "place": place,
         "ground": {"source": "simulated", "message": "This is in ground CartoVox simulated, "
                                                     "outside the relief you imported."}},
    ]}
    html = _render_health(report)
    order = [html.index(title) for title in
             ("Whole world", "Old record", "Old and unlocated", "Simulated corners",
              "Authored hairpins")]
    assert order == sorted(order), "the author's ground reads after generated ground"
    assert "This is in ground CartoVox simulated, outside the relief you imported." in html
    assert html.count("is-authored") == 1
    assert "This is in the relief you imported; CartoVox keeps it as drawn." in html
    assert "This is about the whole world, so there is no one place to show." in html
    assert html.count('data-ui-action="health-focus"') == 3
    old = html[html.index("Old record"):html.index("Old and unlocated")]
    assert 'data-latitude="10"' in old and "Show on map" in old


def test_a_pit_finding_offers_the_breach_setting_where_the_drainage_is_generated():
    grid = _grid()
    land = np.ones((20, 40), dtype=bool)
    elevation = np.full(land.shape, 500.0)

    def basin(identity, cells, depth):
        flat = [row * 40 + column for row, column in cells]
        return SimpleNamespace(id=identity, cells=np.array(cells), pit=flat[0],
                               maximum_depth_m=depth)

    basins = [basin(1, [(5, 5)], 300.0), basin(2, [(10, 30), (10, 31)], 420.0),
              basin(3, [(15, 12)], 380.0),
              basin(4, [(row, column) for row in range(2, 6) for column in range(20, 24)], 900.0)]
    budget = dict.fromkeys(("inflow_m3yr", "precipitation_m3yr", "evaporation_m3yr",
                            "seepage_m3yr", "outflow_m3yr", "storage_change_m3yr"), 0.0)
    lakes = [SimpleNamespace(basin_id=item.id, hydrologically_open=False, regime="closed_fresh",
                             outlet_cell=-1, pit=item.pit, cells=item.cells, **budget)
             for item in basins]
    hydrology = SimpleNamespace(conditioning=SimpleNamespace(basins=basins), lake_nodes=lakes)
    report = build_simulation_health(grid, _cfg(), elevation=elevation, land=land,
                                     arrays=_fields(land), hydrology=hydrology)
    pits = next(check for check in report["checks"] if check["id"] == "hydrology.closed_basins")
    assert pits["status"] == "info"
    assert pits["place"]["cell_count"] == 4
    repair = pits["repair"]
    assert repair["kind"] == "generation_setting" and repair["setting"] == "hydro_breach_max_depth_m"
    assert repair["value"] > repair["current"]
    assert repair["reach"]["pits"] == 3 and 1 <= repair["reach"]["drained_pits"] <= 3


def test_a_plausibility_finding_outlines_its_place_and_offers_explain_this_cell():
    from node_helpers import run_commonjs

    place = mask_place(np.eye(20, 40, dtype=bool), "cells", whole=True)
    findings = [{
        "title": "Rain with unresolved moisture source", "detail": "d",
        "category": "plausibility_warning", "plausibilityId": "climate.rain_without_source",
        "place": place, "explain": True,
        "ground": {"source": "simulated", "message": "This is about what CartoVox simulated "
                                                    "on your ground, not about the relief you imported."},
        "location": {"latitude": 1, "longitude": 2, "layer": "precipitation"},
    }, {
        # A finding with only its worst cell is still shown there.
        "title": "Older", "detail": "d", "plausibilityId": "climate.warm_ice",
        "location": {"latitude": 3, "longitude": 4, "layer": "temperature"},
    }]
    html = run_commonjs(ROOT / "web" / "world-dashboard.js", f"""
      const escapeHtml = value => String(value ?? '').replaceAll('&', '&amp;')
        .replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;');
      const dashboard = api.create({{escapeHtml, value: value => String(value), state: {{}}}});
      return dashboard.renderFindings({json.dumps(findings)});
    """)
    first = html[:html.index("Older")]
    assert 'data-ui-action="plausibility-focus" data-check-id="climate.rain_without_source"' in first
    assert 'data-ui-action="plausibility-explain"' in first and "Explain this cell" in first
    assert "not about the relief you imported." in first
    older = html[html.index("Older"):]
    assert 'data-ui-action="health-focus" data-latitude="3"' in older
    assert "plausibility-explain" not in older
