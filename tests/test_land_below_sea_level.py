"""Dry land below the sea's level is drawn as land, in a band of its own.

A hollow the world ocean does not reach is land (world/sea_basins.py), and a
dry one -- Death Valley, the Qattara -- or the shore of a lake evaporation
holds below the datum stands below 0 m. Every land ramp started at 0 m, so
such ground took the colour of a beach, the vector map left it as a hole to
the sea, the live map inked a coastline round it, and the refined child map
lifted it to a metre above the datum. What is pinned: the ground keeps its
band on every surface that draws relief, and nowhere becomes sea.
"""

from __future__ import annotations

import json
import os
from types import SimpleNamespace

import numpy as np
import pytest

from world import map_appearance as ma


@pytest.fixture(autouse=True)
def _exact_tile_pixels(monkeypatch):
    """Tiles compared pixel for pixel are kept losslessly here (the app
    keeps lossy WebP, world/map_tiles.py WEBP_QUALITY)."""
    from world import map_tiles as tiles
    monkeypatch.setattr(tiles, "WEBP_QUALITY", None)


def test_land_below_the_datum_has_its_own_band_in_every_style():
    for style in ma.MAP_STYLES:
        land, _sea = ma.ramp_stops(style)
        lowest = np.asarray(land[0][1], dtype=float)
        below = ma.below_sea_land_colour(land)
        # Darker than the lowest land, so the hollow reads lower than a coast.
        assert below.sum() < lowest.sum(), style
        heights = np.array([-430.0, -1.0, 0.0, 200.0])
        rgb = ma.land_ramp(heights, land)
        assert np.allclose(rgb[0], below) and np.allclose(rgb[1], below)
        assert np.allclose(rgb[2], ma.ramp(np.array([0.0]), land)[0])
        assert np.allclose(rgb[3], ma.ramp(np.array([200.0]), land)[0])
        bands = ma.land_band_fill(heights, land)
        assert np.allclose(bands[0], below)
        assert np.allclose(bands[3], ma.band_fill(np.array([200.0]), land)[0])


def test_ground_above_the_datum_is_coloured_exactly_as_before():
    land, _sea = ma.ramp_stops("natural")
    heights = np.linspace(0.0, 6000.0, 50)
    assert np.array_equal(ma.land_ramp(heights, land), ma.ramp(heights, land))
    assert np.array_equal(ma.land_band_fill(heights, land), ma.band_fill(heights, land))


COLUMNS, ROWS = 144, 72


def _hollow_world(directory, depth_m):
    """A continent with a closed hollow in its middle at ``depth_m``."""
    longitude = np.linspace(-np.pi, np.pi, COLUMNS, endpoint=False) + np.pi / COLUMNS
    latitude = np.linspace(np.pi / 2, -np.pi / 2, ROWS)
    lon2d, lat2d = np.meshgrid(longitude, latitude)
    elevation = (2600.0 * np.cos(lat2d * 1.6) * np.cos(lon2d) - 700.0).astype(np.float32)
    land = elevation > 0.0
    hollow = np.hypot(lon2d - 0.3, lat2d - 0.1) < 0.12
    assert land[hollow].all()
    elevation = np.where(hollow, np.float32(depth_m), elevation)
    fields = {"elevation": elevation, "land": land,
              "biome_id": np.where(land, 4, 0).astype(np.int16),
              "realm": np.where(land, 0, -1).astype(np.int16),
              "lake": np.zeros_like(land), "salt_pan": np.zeros_like(land),
              "drainage_km2": np.zeros_like(elevation), "is_river": np.zeros_like(land)}
    os.makedirs(directory, exist_ok=True)
    np.savez_compressed(os.path.join(directory, "world_data.npz"), **fields)
    with open(os.path.join(directory, "world_config.json"), "w") as stream:
        json.dump({"seed": 5, "radius_km": 6100.0}, stream)
    with open(os.path.join(directory, "presentation.json"), "w") as stream:
        json.dump({"schema_version": 2, "projection": "equirectangular",
                   "map_style": "natural"}, stream)
    return str(directory), hollow


def test_the_vector_map_draws_the_hollow_as_land_and_inks_no_coast_round_it(tmp_path):
    from world import vector_map as vm
    deep, _hollow = _hollow_world(tmp_path / "deep", -150.0)
    raised, _hollow = _hollow_world(tmp_path / "raised", 150.0)

    def layer(world, name):
        document = vm.build_vector_map(world, land="bands", layers=["land", "coastline"])
        return next(item for item in document.layers if item.label.startswith(name))

    labels = [item.label for item in layer(deep, "Land").items]
    assert labels[:2] == ["Land", "Land below sea level"]
    assert "Land below sea level" not in [item.label for item in layer(raised, "Land").items]
    coast = lambda world: sum(len(line) for item in layer(world, "Coastline").items
                              for line in item.lines)
    assert coast(deep) == coast(raised)


def test_the_relief_key_names_land_below_sea_level_only_when_there_is_some(tmp_path):
    from world.map_catalog import _relief_scale
    deep, _hollow = _hollow_world(tmp_path / "deep", -150.0)
    raised, _hollow = _hollow_world(tmp_path / "raised", 150.0)
    swatches = _relief_scale(deep)["swatches"]
    assert [row["label"] for row in swatches] == ["Land below sea level"]
    land, _sea = ma.ramp_stops("natural")
    assert swatches[0]["colour"] == "#%02x%02x%02x" % tuple(
        int(round(float(v))) for v in ma.below_sea_land_colour(land))
    assert "swatches" not in _relief_scale(raised)


def test_the_world_tile_and_reading_agree_with_the_dry_hollow_legend(tmp_path, monkeypatch):
    from PIL import Image, ImageColor
    from world import map_tiles
    from world.cell_inspector import inspect_world_cell
    from world.map_catalog import _relief_scale

    world, _ = _hollow_world(tmp_path / "deep", -150.0)
    uncoloured, _ = _hollow_world(tmp_path / "base", -150.0)

    def render(directory):
        with Image.open(map_tiles.render_tile(directory, "relief", 0, 1, 0)) as picture:
            return np.asarray(picture.convert("RGB"), dtype=float)

    def sample(rgb, longitude):
        x = int(longitude / 180 * map_tiles.TILE_SIZE) + map_tiles.BLEED
        y = int((90 - 5.7) / 180 * map_tiles.TILE_SIZE) + map_tiles.BLEED
        return np.median(rgb[y - 2:y + 3, x - 2:x + 3], axis=(0, 1))

    swatch, = _relief_scale(world)["swatches"]
    wanted = ma._to_oklab(ImageColor.getrgb(swatch["colour"]))
    rgb = render(world)
    with monkeypatch.context() as untinted:
        untinted.setattr(map_tiles, "_tint_hollow_coverage", lambda image, coverage, style: image)
        base = render(uncoloured)
    dry = np.linalg.norm(ma._to_oklab(sample(rgb, 17.2)) - wanted)
    original = np.linalg.norm(ma._to_oklab(sample(base, 17.2)) - wanted)
    assert swatch["label"] == "Land below sea level"
    # Native relief blends the legend's tint with the ground and terrain light.
    assert dry < original - 0.02
    for longitude in (105.0, 26.0):
        ground = sample(rgb, longitude)
        np.testing.assert_array_equal(ground, sample(base, longitude))
        assert np.linalg.norm(ma._to_oklab(ground) - wanted) > dry
    read = inspect_world_cell(world, 5.7, 17.2)["surface"]
    assert read["kind"] == "land" and read["water_body"] is None
    assert read["elevation_m"] == -150.0


def test_the_surface_card_says_below_sea_level():
    from world.cell_inspector import _surface_detail
    assert _surface_detail(-86.0, True) == "86 m below sea level"
    assert _surface_detail(-86.0, False) == "-86 m elevation"
    assert _surface_detail(420.0, True) == "420 m elevation"


@pytest.fixture(scope="module")
def refined():
    from tests.test_regional_refinement import _parent_fields
    from world import regional_refinement_simulation as simulation
    fields = _parent_fields()
    hollow = np.zeros(fields["land"].shape, dtype=bool)
    hollow[86:91, 176:183] = True
    assert fields["land"][hollow].all() and fields["land"][80:97, 170:189].all()
    fields["elevation"] = np.where(hollow, np.float32(-120.0), fields["elevation"])
    cfg = SimpleNamespace(seed=991, radius_km=6100.0, sea_level_m=0.0, lapse_rate_c_per_km=6.2,
                          river_threshold_km2=34000.0, river_min_mean_discharge_m3s=6.0,
                          river_min_peak_discharge_m3s=18.0, year_length_days=365.25,
                          day_length_hours=24.0)
    bounds = [-6.0, 6.0, -8.0, 8.0]
    return simulation.simulate(fields, cfg, bounds, 4, 991), hollow


def test_the_refined_child_map_keeps_the_hollow_below_the_datum_and_on_land(refined):
    result, _hollow = refined
    below = result["land"] & (result["elevation"] < 0.0)
    # The hollow's own cells stay land at their depth, not lifted to +1 m.
    assert below.sum() > 100
    assert float(result["elevation"][below].min()) < -60.0


def test_the_refined_sheet_draws_the_hollow_as_land(refined):
    import io
    from PIL import Image
    from world.regional_refinement_render import render_sheet
    result, _hollow = refined
    bounds = [-6.0, 6.0, -8.0, 8.0]
    sheet = np.asarray(Image.open(io.BytesIO(render_sheet(result, bounds, "relief", 320)))
                       .convert("RGB"), dtype=float)
    # The hollow's middle (1.5 N, 0.5 W): land green, not the sea's blue.
    row = int((6.0 - 1.5) / 12.0 * sheet.shape[0])
    col = int((8.0 - 0.5) / 16.0 * sheet.shape[1])
    red, green, blue = sheet[row, col]
    assert green > blue


def test_the_resimulated_window_keeps_the_hollow_on_land():
    from tests.test_regional_refinement import _parent_fields
    from world import downscale as ds
    fields = _parent_fields()
    hollow = np.zeros(fields["land"].shape, dtype=bool)
    hollow[86:91, 176:183] = True
    fields["elevation"] = np.where(hollow, np.float32(-120.0), fields["elevation"])
    # Like world/downscale.py's own reader, take the source fields the
    # world saved: the routing ones (channel_receiver, lake_id) are optional.
    result = ds.downscale_window({name: fields[name] for name in ds.SOURCE_FIELDS if name in fields},
                                 bounds=(6.0, -6.0, -8.0, 8.0), scale=4, seed=11)
    below = result["elevation"] < 0.0
    assert below.any() and result["land"][below].sum() > 100


def test_the_create_preview_draws_the_hollow_in_the_same_band():
    from world.preview import BELOW_SEA_LAND, LAND_STOPS, render_fast_relief
    from world.sphere import Grid
    assert np.allclose(BELOW_SEA_LAND, ma.below_sea_land_colour(LAND_STOPS))
    assert np.allclose(ma.below_sea_land_colour(LAND_STOPS),
                       ma.below_sea_land_colour(ma.ramp_stops("natural")[0]))
    grid = Grid(96, 48, 6100.0)
    elevation = np.full((48, 96), 300.0)
    elevation[20:24, 40:46] = -150.0
    flat = np.where(elevation < 0, 300.0, elevation)
    everywhere = np.ones(elevation.shape, dtype=bool)
    hollow = np.asarray(render_fast_relief(grid, elevation, everywhere), dtype=float)
    plain = np.asarray(render_fast_relief(grid, flat, everywhere), dtype=float)
    # The hollow's middle is the band's colour, shaded, and darker than plain land.
    assert hollow[21:23, 42:44].sum() < plain[21:23, 42:44].sum()
    middle = hollow[21, 42]
    assert np.allclose(middle / middle.sum(), BELOW_SEA_LAND / BELOW_SEA_LAND.sum(), atol=0.02)


def _sculpt_world(tmp_path):
    from world.manifest import ensure_manifest
    world = tmp_path / "world_hollow"
    world.mkdir()
    elevation = np.full((48, 96), -3000.0, dtype=np.float32)
    elevation[10:38, 20:76] = 300.0
    elevation[20:24, 40:46] = -150.0
    land = elevation > 0
    land[20:24, 40:46] = True
    np.savez_compressed(world / "world_data.npz", elevation=elevation, land=land)
    (world / "world_config.json").write_text('{"radius_km":6100}')
    ensure_manifest(str(world), world_id=world.name)
    return world


def test_the_sculpt_field_names_the_saved_hollows(tmp_path):
    import struct
    from world.sculpt_preview import field_payload
    payload = field_payload(str(_sculpt_world(tmp_path)))
    length = struct.unpack("<I", payload[4:8])[0]
    header = json.loads(payload[8:8 + length])
    cells = [start + k for start, count in header["below_sea_land"] for k in range(count)]
    assert sorted(cells) == sorted(r * 96 + c for r in range(20, 24) for c in range(40, 46))


LIVE_COLOURS = """
  const {BELOW_SEA_LAND} = require('./web/sculpt-live.js');
  const bytes = Buffer.from(data.field, 'base64');
  const decoded = decodeField(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength));
  const live = new LiveSculpt({engine});
  live.adopt(decoded.header, decoded.elevation);
  live.colourRows(0, live.grid.h - 1);
  const at = (r, c) => Array.from(live.colour.slice((r * 96 + c) * 4, (r * 96 + c) * 4 + 3));
  console.log(JSON.stringify({band: BELOW_SEA_LAND, middle: at(21, 42), rim: at(19, 42),
                             land: at(15, 30), sea: at(2, 2)}));
"""


def test_the_live_sculpt_map_draws_the_hollow_as_land_in_its_band(tmp_path):
    import base64
    from tests.test_sculpt_sea_level import _browser
    from world.sculpt_preview import field_payload
    field = base64.b64encode(field_payload(str(_sculpt_world(tmp_path)))).decode()
    out = _browser({"field": field}, LIVE_COLOURS)
    land, _sea = ma.ramp_stops("natural")
    assert np.allclose(out["band"], np.round(ma.below_sea_land_colour(land)))
    middle = np.asarray(out["middle"], dtype=float)
    band = np.asarray(out["band"], dtype=float)
    assert np.allclose(middle / middle.sum(), band / band.sum(), atol=0.02)
    # No coast ink round the hollow: its rim is shaded as the open land is.
    assert np.allclose(out["rim"], out["land"], atol=3)
    assert out["sea"][2] > out["sea"][1]
