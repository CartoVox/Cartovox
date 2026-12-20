"""Guide layers: a heightmap and a biome map beside the main import.

Delta V1 tester: "the ability to set up a simple land/water mask layer for
terrain, a heightmap and biome or colour map as extra inputs for CartoVox to
guide itself off of". The main map keeps the coastline; a height guide sets
the heights inside it, a biome guide the classes (and, followed, the biomes).
"""
from __future__ import annotations

import base64
import io
import os
import tempfile
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from tests.map_fixtures import _png, biome_map
from tests.test_map_intent import FakeClimate
from world import import_workshop as iw
from world import map_intent as mi
from world.biomes import BIOME_INDEX, follow_painted, painted_woodland
from world.config import CONFIG
from world.import_guides import decode_guides
from world.sphere import Grid
from world.terrain_import import import_heightfield
from world.world_recipe import _normalise_guides

H, W = 128, 256
YY, XX = np.mgrid[0:H, 0:W]
LAND = ((XX - 128) / 90) ** 2 + ((YY - 64) / 40) ** 2 < 1


def _image(array, mode=None) -> bytes:
    stream = io.BytesIO()
    Image.fromarray(np.asarray(array, dtype=np.uint8), mode).save(stream, format="PNG")
    return stream.getvalue()


def _mask() -> bytes:
    return _image(np.where(LAND[..., None], [245, 245, 245], [25, 65, 150]))


def _height() -> np.ndarray:
    # A peak west of centre, falling away east.
    return (np.clip(1 - ((XX - 90) / 70) ** 2 - ((YY - 64) / 35) ** 2, 0, 1) * 255
            ).astype(np.uint8)


def _biome() -> np.ndarray:
    picture = np.zeros((H, W, 3), np.uint8)
    picture[:] = (25, 65, 150)
    picture[LAND & (XX < 128)] = (40, 110, 58)       # forest west
    picture[LAND & (XX >= 128)] = (222, 186, 110)    # desert east
    return picture


def _guides(**layers):
    return {kind: {"data": data, "filename": f"{kind}.png"} for kind, data in layers.items()}


def test_no_guides_changes_nothing():
    plain = iw.prepare_generation(_mask(), "mask.png", kind="land-water")
    empty = iw.prepare_generation(_mask(), "mask.png", kind="land-water", guides={})
    assert plain["data"] == empty["data"]
    assert plain["terrain_image_mode"] == "land-water"
    assert plain["class_flags"] == {"keep_heights": False, "follow_biomes": False}
    assert plain["guide_files"] == [] and plain["report"]["guides"] is None


def test_a_height_guide_sets_the_heights_inside_the_main_coastline():
    guide = _height()
    prepared = iw.prepare_generation(_mask(), "mask.png", kind="land-water",
                                     guides=_guides(height=_image(guide, "L")))
    assert prepared["terrain_image_mode"] == "heightfield"
    assert prepared["class_flags"]["keep_heights"] is True
    field = np.asarray(Image.open(io.BytesIO(prepared["data"])), dtype=float) / 255.0
    sea = prepared["terrain_sea_level_fraction"]
    # The coastline is the main map's, exactly.
    assert np.array_equal(field > sea, LAND)
    # The heights keep the guide's order: its peak is the foundation's peak.
    peak = np.unravel_index(np.argmax(np.where(LAND, field, 0)), field.shape)
    assert abs(peak[1] - 90) <= 3 and abs(peak[0] - 64) <= 3
    ranks = lambda v: np.argsort(np.argsort(v))
    rho = np.corrcoef(ranks(field[LAND]), ranks(guide[LAND].astype(float)))[0, 1]
    assert rho > 0.98
    assert [name for name, _ in prepared["guide_files"]] == ["source_guide_height.png"]


def test_numeric_guide_has_a_browser_comparison_only_during_review():
    out = io.BytesIO()
    np.save(out, _height().astype(float))
    guides = {'height': {'data': out.getvalue(), 'filename': 'ridge.npy'}}
    preview = iw.inspect(_mask(), 'mask.png', kind='land-water', guides=guides)
    report = preview['guides']['layers']['height']
    assert report['comparison_data_url'].startswith('data:image/png;base64,')
    assert report['comparison_data_url'] != report['preview_data_url']
    prepared = iw.prepare_generation(_mask(), 'mask.png', kind='land-water', guides=guides)
    assert 'comparison_data_url' not in prepared['report']['guides']['layers']['height']


def test_a_guide_follows_the_main_maps_turns_and_flips():
    flipped = iw.prepare_generation(
        _mask(), "mask.png", [{"op": "flip", "axis": "horizontal"}], kind="land-water",
        guides=_guides(height=_image(_height(), "L")))
    field = np.asarray(Image.open(io.BytesIO(flipped["data"])), dtype=float)
    peak = np.unravel_index(np.argmax(field), field.shape)
    assert abs(peak[1] - (W - 1 - 90)) <= 3, "the guide was flipped with the map"


def test_a_flat_or_unreadable_height_guide_is_refused_by_name():
    with pytest.raises(ValueError, match="flat tone"):
        iw.prepare_generation(_mask(), "mask.png", kind="land-water",
                              guides=_guides(height=_image(np.full((H, W), 90), "L")))
    preview = iw.inspect(_mask(), "mask.png", kind="land-water",
                         guides=_guides(height=b"not a picture"))
    assert "heightmap guide" in preview["guides"]["errors"]["height"]
    assert preview["preview_data_url"], "the main map still previews"


def test_a_biome_guide_supplies_the_classes_and_can_be_followed():
    followed = iw.prepare_generation(_mask(), "mask.png", kind="land-water",
                                     guides=_guides(biome=_image(_biome())))
    leaning = iw.prepare_generation(_mask(), "mask.png", kind="land-water",
                                    guides=_guides(biome=_image(_biome())),
                                    follow_biomes=False)
    assert followed["class_flags"] == {"keep_heights": False, "follow_biomes": True}
    assert leaning["class_flags"]["follow_biomes"] is False
    classes = followed["report"]["reading"]["classes"]
    assert classes.get("forest", 0) > 0.1 and classes.get("desert", 0) > 0.1
    assert followed["report"]["guides"]["follow_biomes"] is True
    assert followed["report"]["guides"]["summary"] == "Biomes follow biome.png."


def test_sidecar_flags_round_trip():
    raster = np.zeros((8, 16), np.uint8)
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "x.classes.npz")
        mi.write_sidecar(path, raster)
        assert mi.load_sidecar(path)["flags"] == {"keep_heights": False, "follow_biomes": False}
        mi.write_sidecar(path, raster, flags={"keep_heights": True, "follow_biomes": True})
        assert mi.load_sidecar(path)["flags"] == {"keep_heights": True, "follow_biomes": True}


def test_kept_heights_raise_no_range_from_the_colours():
    prepared = iw.prepare_generation(_png(biome_map()), "biomes.png", kind="colour-map")
    reference = np.full((64, 128), -1200.0, dtype=float)
    reference[10:50, 10:100] = 300.0
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "source_heightfield.png")
        Path(path).write_bytes(prepared["data"])
        cfg = replace(CONFIG, width=128, height=64, out_dir=folder,
                      terrain_heightmap_path=path,
                      terrain_image_mode=prepared["terrain_image_mode"],
                      terrain_sea_level_fraction=prepared["terrain_sea_level_fraction"])
        grid = Grid(128, 64, cfg.radius_km)
        mi.write_sidecar(mi.sidecar_path(path), prepared["class_index"])
        raised = import_heightfield(cfg, grid, reference_elevation=reference)
        mi.write_sidecar(mi.sidecar_path(path), prepared["class_index"],
                         flags={"keep_heights": True, "follow_biomes": True})
        kept = import_heightfield(cfg, grid, reference_elevation=reference)
    assert raised.report["map_reading"]["relief"]["ridge_cells"] > 0
    assert kept.report["map_reading"]["relief"]["ridge_cells"] == 0
    assert kept.report["map_reading"]["heights_kept"] is True
    assert kept.elevation.max() < raised.elevation.max()
    assert kept.intent["follow_biomes"] is True
    assert kept.intent["classes"].shape == (64, 128)


def test_followed_classes_become_biomes_by_climate_band():
    shape = (4, 6)
    classes = np.zeros(shape, np.uint8)
    ids = ["water", "forest", "desert", "grassland", "ice", "mountains"]
    classes[:, 0] = 1
    classes[:, 1] = 2
    classes[:, 2] = 3
    classes[:, 3] = 4
    classes[:, 4] = 5
    out = np.full(shape, BIOME_INDEX["temperate_grass"], dtype=np.int16)
    mutable = np.ones(shape, dtype=bool)

    def run(temp, precip=1200.0):
        climate = FakeClimate(shape, precip=precip, temp=temp)
        return follow_painted(
            out.copy(), mutable, classes, ids, t_ann=climate.temp_annual,
            t_hot=climate.temp_warmest, t_cold=climate.temp_coldest,
            p_ann=climate.precip_annual, p_dry=climate.precip_driest,
            summer_dry=np.zeros(shape, dtype=bool), cfg=CONFIG)

    cold, mild, hot = run(-12.0), run(12.0), run(27.0, precip=3000.0)
    name = {v: k for k, v in BIOME_INDEX.items()}
    assert name[cold[0, 0]] == "taiga" and name[hot[0, 0]] in ("tropical_rain", "monsoon_forest")
    assert name[mild[0, 0]] in ("temperate_forest", "temperate_rain")
    assert name[cold[0, 1]] == "cold_desert" and name[hot[0, 1]] == "hot_desert"
    assert name[hot[0, 2]] == "savanna" and name[mild[0, 2]] == "temperate_grass"
    assert name[mild[0, 3]] == "ice_cap"
    assert name[mild[0, 4]] == "temperate_grass", "painted mountains are left to the simulation"
    wood = painted_woodland(classes, ids)
    assert wood[0, 0] > 1 > wood[0, 1]


def test_guides_decode_bounded_and_recipes_keep_them():
    url = "data:image/png;base64," + base64.b64encode(_image(_biome())).decode()
    guides, follow = decode_guides({"biome": {"name": "b.png", "data_url": url},
                                    "follow_biomes": False}, 10_000_000)
    assert list(guides) == ["biome"] and follow is False
    assert decode_guides(None, 10)[0] == {}
    with pytest.raises(ValueError, match="larger than"):
        decode_guides({"height": {"data_url": url}}, 10)
    with pytest.raises(ValueError, match="base64"):
        decode_guides({"height": {"data_url": "file:///etc/passwd"}}, 10_000_000)
    problems: list = []
    kept = _normalise_guides({"biome": {"name": "b.png", "data_url": url},
                              "height": {"data_url": "nope"}}, problems, 10_000_000)
    assert set(kept) == {"biome", "follow_biomes"} and kept["follow_biomes"] is True
    assert problems and "heightmap" in problems[0]
