"""Imhof relief, lettering along features, bundled plate faces, the travel
journal and the HD region's Horton ratio."""
from __future__ import annotations

import json
import os
import re
from types import SimpleNamespace

import numpy as np
from PIL import Image

from world import atlas
from world import downscale as ds
from world.export import _feature_name_paths, _river_polylines, export_svg
from world.map_catalog import STYLE_DESCRIPTIONS, STYLE_SOURCE_FIELDS, STYLE_TITLES
from world.sphere import Grid
from world.styles import (DERIVED_STYLE_VERSIONS, STYLE_RENDERERS, imhof_shade,
                          render_imhof_style, render_saved_derived_style,
                          saved_derived_style_needs_refresh)


def _ridge_world(scale=1):
    grid = Grid(96 * scale, 48 * scale, 6371.0)
    yy, xx = np.mgrid[0:grid.h, 0:grid.w]
    cx, cy = 48 * scale, 24 * scale
    land = ((xx - cx) ** 2 / (30 * scale) ** 2 + (yy - cy) ** 2 / (14 * scale) ** 2) < 1.0
    elevation = np.where(land, 300.0, -2500.0).astype(float)
    ridge = land & (np.abs(yy - cy) < 4 * scale)
    elevation[ridge] = (2800.0 + 2300.0 * (scale > 1)
                        - 60.0 / scale * np.abs(xx[ridge] - cx)
                        - (1200.0 if scale > 1 else 450.0) / scale * np.abs(yy[ridge] - cy))
    return grid, land, elevation


def test_imhof_relief_lights_from_several_sides_and_registers_everywhere():
    grid, land, elevation = _ridge_world()
    hydro = SimpleNamespace(is_river=np.zeros_like(land), lake=np.zeros_like(land), rivers=[])
    image = render_imhof_style(grid, elevation, land, hydro, width_px=384)
    assert image.size == (384, 192)
    # The colour logic itself: one base tint, lit and shadowed, high and low.
    base = np.full((4, 1, 3), (200.0, 190.0, 170.0), np.float32)
    mask = np.ones((4, 1), bool)
    height = np.array([[0.9], [0.9], [0.05], [0.05]], np.float32)
    light = np.array([[0.85], [0.15], [0.85], [0.15]], np.float32)
    shaded = imhof_shade(base, mask, height, light)
    lit_high, shadow_high, lit_low, shadow_low = shaded[:, 0, :]
    assert lit_high.sum() > shadow_high.sum() + 60, "a lit slope is brighter than a shadowed one"
    assert (lit_high[0] - lit_high[2]) > (shadow_high[0] - shadow_high[2]) + 20, \
        "the lit slope leans amber and the shadowed slope leans blue"
    assert abs(lit_high.sum() - shadow_high.sum()) > abs(lit_low.sum() - shadow_low.sum()), \
        "modelling is stronger on the high ground"
    haze = np.array([226, 231, 236], np.float32)
    assert np.abs(lit_low - haze).sum() < np.abs(lit_high - haze).sum() + 60
    plain = imhof_shade(base, mask, np.zeros((4, 1), np.float32), np.full((4, 1), 0.5, np.float32))
    assert np.abs(plain[0, 0] - base[0, 0]).max() < 40, "flat lowland keeps its tint, softened by haze"
    assert "imhof" in STYLE_RENDERERS and DERIVED_STYLE_VERSIONS["imhof"] >= 1
    assert "imhof" in STYLE_TITLES and "imhof" in STYLE_DESCRIPTIONS
    assert STYLE_SOURCE_FIELDS["imhof"] == ("elevation", "land", "is_river", "lake")


def test_imhof_is_derived_lazily_for_saved_worlds(tmp_path):
    grid, land, elevation = _ridge_world()
    np.savez_compressed(tmp_path / "world_data.npz", elevation=elevation, land=land,
                        is_river=np.zeros_like(land), lake=np.zeros_like(land))
    (tmp_path / "world_config.json").write_text(json.dumps({"radius_km": 6371.0}))
    (tmp_path / "world_summary.json").write_text(json.dumps({"names": {}}))
    output = render_saved_derived_style(str(tmp_path), "imhof", width_px=256)
    assert output.endswith(os.path.join("styles", "style_imhof.png"))
    with Image.open(output) as image:
        assert image.size == (256, 128)
    assert not saved_derived_style_needs_refresh(str(tmp_path), "imhof")


def test_range_and_river_names_are_set_along_their_paths(tmp_path):
    grid, land, elevation = _ridge_world()
    reaches = []
    # A river from the interior to the west coast, in three reaches.
    for index, (x0, x1) in enumerate(((28, 20), (34, 28), (40, 34))):
        reaches.append({
            "id": index, "stream_order": 3 - index,
            "geometry_xy": [[x0, 30.0], [x1, 30.0]],
            "upstream_reaches": [index + 1] if index < 2 else [],
            "downstream_reach": index - 1, "length_km": 200.0,
            "mean_discharge_m3s": 300.0 - 100.0 * index,
        })
    hydro = SimpleNamespace(river_reaches=reaches, lake=np.zeros_like(land))
    names = {"ranges": {"M1": "The Spine"}, "rivers": {"R1": "Long Water"}}
    lines = _feature_name_paths(grid, land, elevation, hydro, names, 20.0, 20.0, 1920)
    markup = "\n".join(lines)
    assert markup.count("<textPath") == 2
    assert 'class="range-label"' in markup and "The Spine" in markup
    assert 'class="river-label"' in markup and "Long Water" in markup
    range_d = re.search(r'id="name-range-1" class="name-path" d="([^"]+)"', markup).group(1)
    xs = [float(v) for v in re.findall(r"[ML] ([\d.]+) ", range_d)]
    assert xs[0] < xs[-1], "the name reads left to right"
    assert xs[-1] - xs[0] > 400, "the range name runs along the crest, not across it"
    polylines = _river_polylines(hydro, 1.0, 1.0)
    assert polylines[0][0] == "saved" and len(polylines[0][1]) == 4
    assert polylines[0][1][0] == (40.0, 30.0) and polylines[0][1][-1] == (20.0, 30.0)
    # The whole sheet still writes, with the names layer between rivers and cities.
    path = export_svg(str(tmp_path), grid, land, hydro, SimpleNamespace(cradles=[]),
                      None, SimpleNamespace(roads=[]), names, elevation=elevation)
    text = open(path, encoding="utf-8").read()
    assert text.index('id="layer-rivers"') < text.index('id="layer-feature-names"') < text.index('id="layer-settlements"')
    assert ".range-label" in text and ".river-label" in text


def test_plates_letter_with_the_bundled_faces_before_host_fonts():
    for style, filename in (("display", "Cinzel-Variable.ttf"),
                            ("body", "Newsreader-Variable.ttf"),
                            ("italic", "Newsreader-Italic-Variable.ttf")):
        candidates = atlas._face_candidates(style)
        bundled = [c for c in candidates if c.endswith(filename)]
        assert bundled and os.path.isfile(bundled[0]), style
        host = [i for i, c in enumerate(candidates) if c.startswith("/System") or c.startswith("/usr")]
        assert candidates.index(bundled[0]) < (host[0] if host else len(candidates))
        assets = [i for i, c in enumerate(candidates) if "assets" in c]
        if assets:
            assert assets[0] < candidates.index(bundled[0]), "an author's own assets still win"
    atlas._FACE_CACHE.clear()
    chosen = atlas._face_path("display")
    assert chosen and os.path.basename(chosen) in {"Cinzel-Variable.ttf", "EBGaramond-SemiBold.ttf",
                                                   "Cinzel-Regular.ttf", "IMFellEnglish-Regular.ttf",
                                                   "EBGaramond-Regular.ttf"}
    issues = json.load(open(os.path.join(os.path.dirname(atlas.__file__), "..", "KNOWN-ISSUES.json")))
    entry = next(row for row in issues["issues"] if row["id"] == "AS-003")
    assert any("web/vendor/fonts" in line for line in entry["evidence"]), \
        "the ledger records that plates now search the bundled faces"


def test_strahler_orders_and_horton_ratio_on_a_binary_tree():
    # Four first-order streams join in pairs, then the pair joins: 4, 2, 1.
    #    r0 r1  r2 r3   (row 0, columns 0..3 flow down into row 1)
    #    j0     j1      (row 1: cols 0 and 2) flow to row 2 col 1
    #    m               (row 2, col 1) flows to the sea at row 3
    width, height = 4, 4
    receiver = np.full((height, width), -1, dtype=np.int64)
    channel = np.zeros((height, width), dtype=bool)
    accumulation = np.zeros((height, width), dtype=float)
    for col, target in ((0, 0), (1, 0), (2, 2), (3, 2)):
        receiver[0, col] = 1 * width + target
        channel[0, col] = True
        accumulation[0, col] = 1
    receiver[1, 0] = receiver[1, 2] = 2 * width + 1
    channel[1, 0] = channel[1, 2] = True
    accumulation[1, 0] = accumulation[1, 2] = 3
    receiver[2, 1] = 3 * width + 1
    channel[2, 1] = True
    accumulation[2, 1] = 7
    network = ds.strahler_orders(receiver, channel, accumulation)
    assert network["max_order"] == 3
    assert network["stream_counts"] == [4, 2, 1]
    assert network["bifurcation_ratio"] == 2.0
    assert network["orders"][2, 1] == 3 and network["orders"][1, 0] == 2


def test_a_resimulated_window_reports_its_drainage_network():
    from tests.test_downscale import fields_for, ramp_world

    result = ds.downscale_window(fields_for(ramp_world()),
                                 bounds=(40.0, 10.0, -60.0, -20.0), scale=4, seed=3)
    summary = ds.summarise(result)
    assert summary["strahler_max_order"] >= 2
    assert summary["stream_counts"][0] > summary["stream_counts"][-1]
    assert summary["bifurcation_ratio"] is None or summary["bifurcation_ratio"] > 1.5
    assert result["strahler_order"].shape == tuple(result["shape"])


def test_the_travel_journal_is_written_from_the_cells_crossed():
    from world.travel_reading import _journal

    grid = Grid(64, 32, 6371.0)
    land = np.ones((32, 64), dtype=bool)
    land[:, :4] = False
    biome = np.full((32, 64), 14, dtype=np.int16)      # temperate grassland
    biome[:, 30:] = 12                                   # cold desert-ish id
    elevation = np.full((32, 64), 200.0)
    elevation[:, 20:24] = 2400.0
    rivers = np.zeros((32, 64), dtype=bool)
    rivers[:, 12] = True
    realm = np.tile(np.where(np.arange(64) < 26, 0, 1), (32, 1)).astype(np.int16)
    roads = np.zeros((32, 64), dtype=bool)
    roads[:, 5:10] = True
    runoff = np.full((32, 64), 400.0)
    runoff[:, 30:] = 5.0
    path = [(16, col) for col in range(5, 40)]
    entries = _journal(path, grid, mode="foot", days=12.0, biome=biome,
                       elevation=elevation, rivers=rivers, realm=realm,
                       roads=roads, runoff=runoff, land=land,
                       places=[{"name": "Halfway", "row": 16 * 1, "col": 22}],
                       factor=1, realm_name=lambda value: f"Realm {value + 1}")
    assert len(entries) == 12
    assert entries[0]["title"] == "Day 1" and entries[-1]["text"].endswith("journey's end.")
    text = " ".join(entry["text"] for entry in entries)
    assert "on a made road" in text
    assert "a river to ford" in text
    assert "hard climb" in text and "long descent" in text
    assert "crossed into Realm 2" in text
    assert "water scarce" in text
    assert "passed Halfway" in text
    assert all(entry["lat"] is not None for entry in entries)


def test_journal_entries_are_placed_in_degrees_and_cover_the_route():
    import pytest
    from world.travel_reading import _journal
    from world.travel_ground import _route_distance

    grid = Grid(64, 32, 6371.0)
    shape = (32, 64)
    path = [(8, col) for col in range(5, 40)]
    entries = _journal(path, grid, mode="foot", days=6.0,
                       biome=np.full(shape, 14, dtype=np.int16), elevation=np.full(shape, 200.0),
                       rivers=np.zeros(shape, bool), realm=np.zeros(shape, np.int16),
                       roads=np.zeros(shape, bool), runoff=np.full(shape, 400.0),
                       land=np.ones(shape, bool), places=[], factor=1,
                       realm_name=lambda value: "Realm")
    assert all(entry["lat"] == pytest.approx(float(grid.lat2d_deg[8, 0]), abs=1e-3) for entry in entries)
    assert all(-180.0 <= entry["lon"] <= 180.0 for entry in entries)
    assert sum(entry["distance_km"] for entry in entries) == pytest.approx(_route_distance(grid, path), rel=0.02)
