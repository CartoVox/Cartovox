"""Life, culture and resources maps (tester round 2026-10-02, requests 11, 16, 18).

Vegetation types over the biomes, biodiversity (habitat richness and island
endemism), midday UV exposure as an environmental map, and the language and
faith maps by realm. Every one is a rule over saved fields, computed on
request, so a saved world has them without a rebuild.
"""
from __future__ import annotations

import json

import numpy as np
import pytest

from professionalization_world import build_professionalization_world
from world import biodiversity, culture_maps, uv_exposure, vegetation_types as vt
from world.biomes import BIOME_INDEX
from world.dynamic_map_controls import dynamic_map_spec
from world.dynamic_maps import render_dynamic_map
from world.map_catalog import (MAP_EVIDENCE_CLASS_BY_ID, MAP_SPECIFIC_LIMITATIONS,
                               STATIC_MAP_VIEWS, VIEW_INVALIDATION_STAGES)
from world.upsample import SCALED_VIEW_REGISTRY

NEW_VIEWS = {"vegetation_types": "life_society", "biodiversity": "life_society",
             "languages": "life_society", "faiths": "life_society",
             "uv_exposure": "climate"}


# ------------------------------------------------------------ the catalogue

def test_each_view_is_in_the_library_as_a_rule_based_reading():
    views = {row["id"]: row for row in STATIC_MAP_VIEWS}
    for view_id, group in NEW_VIEWS.items():
        assert views[view_id]["group"] == group
        assert MAP_EVIDENCE_CLASS_BY_ID[view_id] == "heuristic"
        assert view_id in MAP_SPECIFIC_LIMITATIONS and view_id in VIEW_INVALIDATION_STAGES
        assert SCALED_VIEW_REGISTRY[view_id]["dynamic_filter"] is True
        # A hover line, not an essay.
        assert len(views[view_id]["description"].split()) <= 15, view_id
    assert "Sun-like spectrum" in MAP_SPECIFIC_LIMITATIONS["uv_exposure"]


# ------------------------------------------------------------ vegetation

def _cells(*rows):
    """One cell per row: (biome, coldest, warmest, rain, height, canopy)."""
    biome, cold, warm, rain, height, canopy = (np.array([[row[k] for row in rows]], dtype=float)
                                               for k in range(6))
    return {"land": np.ones(biome.shape, bool), "elevation": height,
            "biome_id": biome.astype(int), "temp_coldest": cold, "temp_warmest": warm,
            "precip_annual": rain, "canopy": canopy}


def test_forests_split_by_winter_summer_and_height():
    b = BIOME_INDEX
    fields = _cells((b["taiga"], -32, 15, 400, 300, 0.7),            # larch
                    (b["taiga"], -20, 15, 500, 300, 0.7),            # spruce
                    (b["taiga"], -12, 19, 600, 300, 0.7),            # mixed ecotone
                    (b["temperate_forest"], -6, 22, 800, 200, 0.8),  # mixed
                    (b["temperate_forest"], 1, 22, 900, 200, 0.8),   # deciduous
                    (b["temperate_forest"], 8, 24, 1600, 200, 0.9),  # laurel
                    (b["temperate_forest"], 1, 18, 900, 2100, 0.8),  # montane conifer
                    (b["temperate_rain"], 3, 15, 2500, 100, 0.9),    # coastal conifer
                    (b["tropical_rain"], 24, 28, 2600, 100, 0.95),
                    (b["monsoon_forest"], 20, 30, 1500, 100, 0.7),
                    (b["mediterranean"], 8, 26, 550, 100, 0.4))
    got = [vt.class_row(v)[0] for v in vt.classify_arrays(**fields)[0]]
    assert got == ["needleleaf_deciduous", "needleleaf_evergreen", "mixed", "mixed",
                   "broadleaf_deciduous", "broadleaf_evergreen_temperate", "needleleaf_evergreen",
                   "needleleaf_evergreen", "broadleaf_evergreen_tropical", "tropical_seasonal",
                   "sclerophyll"]


def test_grasslands_have_depth():
    b = BIOME_INDEX
    fields = _cells((b["temperate_grass"], 6, 24, 620, 100, 0.1),    # pampas
                    (b["temperate_grass"], -8, 24, 520, 100, 0.1),   # tall-grass
                    (b["temperate_grass"], -8, 24, 330, 100, 0.1),   # short-grass
                    (b["cold_steppe"], -14, 20, 90, 900, 0.05),      # shrub steppe
                    (b["cold_steppe"], -14, 20, 220, 900, 0.05),     # short-grass
                    (b["savanna"], 20, 30, 1400, 100, 0.8),          # tree savanna
                    (b["savanna"], 20, 30, 800, 100, 0.8),           # grass savanna
                    (b["semi_arid"], 10, 32, 300, 100, 0.1),         # thorn scrub
                    (b["semi_arid"], -4, 28, 250, 100, 0.1))         # shrub steppe
    got = [vt.class_row(v)[0] for v in vt.classify_arrays(**fields)[0]]
    assert got == ["humid_grassland", "tall_grass", "short_grass", "shrub_steppe", "short_grass",
                   "tree_savanna", "grass_savanna", "thorn_scrub", "shrub_steppe"]


def test_every_land_biome_reads_as_some_vegetation_and_the_sea_as_none():
    land_biomes = [index for key, index in BIOME_INDEX.items()
                   if key not in ("ocean", "shelf", "reef", "lake")]
    fields = _cells(*[(index, 0, 20, 800, 100, 0.5) for index in land_biomes])
    values = vt.classify_arrays(**fields)[0]
    assert (values > 0).all()
    fields["land"][:] = False
    assert (vt.classify_arrays(**fields) == 0).all()
    assert len({row[3] for row in vt.VEGETATION_CLASSES}) == len(vt.VEGETATION_CLASSES)


# ------------------------------------------------------------ UV

def _uv(**overrides):
    rows, cols = 90, 4
    args = {"land": np.ones((rows, cols), bool), "elevation": np.zeros((rows, cols)),
            "precip_annual": np.full((rows, cols), 600.0), "obliquity_deg": 23.44}
    args.update(overrides)
    return uv_exposure.uv_index_arrays(**args)


def test_uv_falls_from_the_equator_to_the_poles():
    open_sky = _uv()["uv_index_open"][:, 0]
    equator, mid, polar = open_sky[45], open_sky[22], open_sky[3]
    assert 9.0 < equator < 13.5, equator
    assert equator > mid > polar >= 0.0
    assert np.allclose(open_sky, open_sky[::-1], atol=0.05), "a circular orbit is symmetric"


def test_height_star_cloud_and_canopy_move_it_the_right_way():
    base = _uv()["uv_index_open"][45, 0]
    high = _uv(elevation=np.full((90, 4), 4000.0))["uv_index_open"][45, 0]
    bright = _uv(mean_flux_wm2=2 * uv_exposure.REFERENCE_FLUX_WM2)["uv_index_open"][45, 0]
    cloudy = _uv(precip_annual=np.full((90, 4), 3000.0))["uv_index_open"][45, 0]
    shaded = _uv(canopy=np.full((90, 4), 1.0))["uv_index_canopy"][45, 0]
    assert high == pytest.approx(base * 1.28, rel=0.01)
    assert bright == pytest.approx(2 * base, rel=0.01)
    assert cloudy < base and shaded == pytest.approx(base * 0.15, rel=0.02)


def test_a_steeper_tilt_lifts_the_high_latitudes():
    gentle = _uv(obliquity_deg=10.0)["uv_index_open"][10, 0]
    steep = _uv(obliquity_deg=45.0)["uv_index_open"][10, 0]
    assert steep > gentle


# ------------------------------------------------------------ biodiversity

def test_richness_is_counted_on_land_and_endemism_on_far_small_islands():
    rows, cols = 90, 180
    land = np.zeros((rows, cols), bool)
    land[30:60, 20:80] = True            # a continent
    land[44:46, 150:152] = True          # a small island far out
    land[44:46, 84:86] = True            # a small island just offshore
    richness = np.where(land, 5.0, np.nan)
    endemism = biodiversity.endemism_arrays(land, richness)
    assert np.isnan(endemism[~land]).all()
    assert (endemism[30:60, 20:80] == 0).all(), "a continent shares its life"
    far, near = endemism[44, 150], endemism[44, 84]
    assert far > near >= 0.0 and far > 0.3


def test_the_landmasses_join_across_the_date_line():
    land = np.zeros((10, 20), bool)
    land[4:6, :2] = True
    land[4:6, -2:] = True
    labels, _count = biodiversity._landmasses(land)
    assert labels[4, 0] == labels[4, -1]


# ------------------------------------------------------------ language and faith

def _culture_world(tmp_path, *, languages=None, religions=None):
    world = build_professionalization_world(tmp_path)
    summary = json.loads((world / "world_summary.json").read_text())
    summary.setdefault("names", {})["languages"] = languages if languages is not None \
        else {"C1": "vahlen", "C2": "motu"}
    (world / "world_summary.json").write_text(json.dumps(summary))
    lore = json.loads((world / "world_lore.json").read_text())
    lore["religions"] = religions if religions is not None else [
        {"id": "religion_1", "name": "Faith question for Westreach",
         "author_question": "Does Westreach recognise any public faith around X?"}]
    (world / "world_lore.json").write_text(json.dumps(lore))
    return world


def test_each_realm_speaks_its_family_and_frontiers_blend(tmp_path):
    world = _culture_world(tmp_path)
    regions = culture_maps.language_regions(str(world))
    labels = [row["label"] for row in regions["categories"]]
    assert labels == ["Vahlen · northern", "Motu · island south"]
    assert regions["blended"] is True, "the fixture saved realm_growth_km"
    weights = regions["weights"]
    grid = regions["family_grid"]
    held = grid > 0
    assert np.allclose(weights.sum(axis=0)[held], 1.0, atol=1e-4)
    # The far edge of the western realm, beside the eastern one, is mixed;
    # its seat is not.
    assert weights[1, 12, 18] > 0.05 and weights[1, 12, 8] == pytest.approx(0.0, abs=1e-6)


def test_a_world_without_families_has_no_language_map(tmp_path):
    world = _culture_world(tmp_path, languages={})
    assert culture_maps.language_regions(str(world)) is None
    assert dynamic_map_spec(str(world), "languages") is None


def test_faiths_are_painted_only_where_the_lore_records_one(tmp_path):
    world = _culture_world(tmp_path)
    regions = culture_maps.faith_regions(str(world))
    rows = {row["key"]: row for row in regions["categories"]}
    assert rows["faith_1"]["label"] == "Westreach · unwritten"
    assert rows["no_faith"]["label"] == "No faith in the lore yet"
    grid = regions["grid"]
    assert grid[12, 8] == rows["faith_1"]["value"] and grid[12, 28] == rows["no_faith"]["value"]


def test_an_imported_faith_covers_every_realm_that_follows_it(tmp_path):
    world = _culture_world(tmp_path, religions=[
        {"id": "religion_imported_1", "name": "Church of the Tide", "colour": "#7a6ad8",
         "follower_realm_ids": ["realm_1", "realm_2"]}])
    regions = culture_maps.faith_regions(str(world))
    assert [row["label"] for row in regions["categories"]] == ["Church of the Tide"]
    assert regions["categories"][0]["color"] == "#7a6ad8"


def test_both_maps_draw_and_their_areas_reach_the_borders_and_places_layers(tmp_path):
    from world.lore_map import build_lore_overlay
    world = _culture_world(tmp_path)
    for view in ("languages", "faiths"):
        spec = dynamic_map_spec(str(world), view)
        assert spec and spec["categories"], view
        assert render_dynamic_map(str(world), view).startswith(b"\x89PNG")
    overlay = build_lore_overlay(str(world))
    areas = {area["category"] for area in overlay.get("areas") or []}
    assert {"languages", "religions"} <= areas
    labels = {row["name"] for row in overlay["features"] if row["category"] == "languages"}
    assert labels == {"Vahlen", "Motu"}


def test_vegetation_and_uv_draw_on_a_saved_world(tmp_path):
    world = build_professionalization_world(tmp_path)
    spec = dynamic_map_spec(str(world), "vegetation_types")
    # The fixture is one temperate grassland: the key lists only what is there.
    keys = {row["key"] for row in spec["categories"]}
    assert keys and keys <= {"tall_grass", "humid_grassland", "short_grass"}, keys
    assert render_dynamic_map(str(world), "vegetation_types").startswith(b"\x89PNG")
    for variant in ("open", "canopy"):
        assert render_dynamic_map(str(world), "uv_exposure", variant=variant).startswith(b"\x89PNG")


def test_a_saved_world_grows_its_seasonal_rain_as_the_calendar_does(tmp_path):
    """The four rainfall samples are saved at half resolution. Grown with a
    bicubic, a step from a dry box to a wet one overshot below the dry box's
    own rain (into negative rain beside a wet cell on real worlds): a season
    drier than any saved sample, which put an evergreen laurel forest on the
    deciduous side of the rain-evenness line. They are grown as the
    Agricultural calendar, Köppen and the storm map grow them (linear_grid,
    convex). No season's temperature is read: the classes read the coldest
    and warmest month, saved on the land grid."""
    from world.grid_sampling import linear_grid
    from world.koppen import _resize_continuous
    shape, frames = (12, 24), (6, 12)
    fields = {"land": np.ones(shape, bool), "elevation": np.full(shape, 100.0, np.float32),
              "biome_id": np.full(shape, BIOME_INDEX["temperate_forest"], np.int16),
              "temp_coldest": np.full(shape, 8.0, np.float32),
              "temp_warmest": np.full(shape, 24.0, np.float32),
              "precip_annual": np.full(shape, 1600.0, np.float32),
              "canopy": np.full(shape, 0.8, np.float32)}
    for name in vt.SEASONAL_FIELDS:
        fields[name] = np.full(frames, 2.0, np.float32)
    summer = fields["season_midsummer_precip_raw"]
    summer[:, :6], summer[:, 6:] = 1.0, 8.0     # a dry half and a wet half
    np.savez_compressed(tmp_path / "world_data.npz", **fields)
    # Read between the saved samples, the driest season is everywhere at
    # least 0.57 of the mean: rain all year, evergreen leaves.
    grown = np.stack([linear_grid(fields[name], shape) for name in vt.SEASONAL_FIELDS])
    assert vt.rain_evenness(grown, shape).min() >= vt.EVENNESS_EVERGREEN
    values = vt.classify_saved_world(str(tmp_path))
    assert {vt.class_row(v)[0] for v in values.ravel()} == {"broadleaf_evergreen_temperate"}
    # The bicubic it replaces read a summer drier than any saved sample, and
    # called part of the same forest deciduous.
    bicubic = np.stack([_resize_continuous(fields[name], shape) for name in vt.SEASONAL_FIELDS])
    assert bicubic[2].min() < 0.9
    common = {key: fields[key] for key in ("land", "elevation", "biome_id", "temp_coldest",
                                           "temp_warmest", "precip_annual", "canopy")}
    deciduous = vt.VEGETATION_BY_KEY["broadleaf_deciduous"][3]
    assert (vt.classify_arrays(**common, seasonal_precip=bicubic) == deciduous).any()
