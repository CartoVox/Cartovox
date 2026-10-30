"""A moved island through a real rebuild (world/island_moves.py).

The Sculptor traces the island (web/sculpt-engine.js traceLandmass) and
writes one record; the rebuild sinks the old site, sets the island's ground
down at the new one before the climate runs, and carries its towns' names
with it.
"""
from __future__ import annotations

import dataclasses
import json
import math
import os
import shutil
import subprocess
import textwrap
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from world import island_moves
from world.config import CONFIG
from world.sphere import Grid

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(not NODE, reason="node traces the island as the Sculptor does")


def _trace(elevation, lat, lon, radius):
    source = textwrap.dedent(f"""
        const engine = require({json.dumps((ROOT / 'web' / 'sculpt-engine.js').as_posix())});
        const preview = require({json.dumps((ROOT / 'web' / 'sculpt-preview.js').as_posix())});
        let raw = '';
        process.stdin.on('data', chunk => raw += chunk);
        process.stdin.on('end', () => {{
          const data = JSON.parse(raw);
          const grid = engine.createGrid(data.w, data.h, data.radius);
          const trace = engine.traceLandmass(grid, Float64Array.from(data.z), data.lat, data.lon);
          process.stdout.write(JSON.stringify(preview.islandMoveRecord(trace)));
        }});
    """)
    h, w = elevation.shape
    payload = json.dumps({"w": w, "h": h, "radius": radius, "lat": lat, "lon": lon,
                          "z": elevation.ravel().tolist()})
    done = subprocess.run([NODE, "-e", source], input=payload, capture_output=True,
                          text=True, timeout=120, check=True)
    return json.loads(done.stdout)


@pytest.fixture(scope="module")
def moved(tmp_path_factory):
    root = tmp_path_factory.mktemp("island-move")
    previous = os.environ.get("CARTOVOX_DATA_DIR")
    os.environ["CARTOVOX_DATA_DIR"] = str(root / "data")
    try:
        from generate import build_world
        from world.override import resimulate_with_overrides
        base = root / "base"
        build_world(dataclasses.replace(
            CONFIG, seed=7, width=192, height=96, out_dir=str(base), moisture_iterations=40,
            current_iterations=60, erosion_passes=1, n_cradles=4, n_secondary=6, n_towns=40),
            atlas_enabled=False)
        radius = float(json.loads((base / "world_config.json").read_text())["radius_km"])
        with np.load(base / "world_data.npz") as saved:
            elevation = np.asarray(saved["elevation"], dtype=np.float64)
            labels = np.asarray(saved["landmass_id"])
        h, w = elevation.shape
        grid = Grid(w, h, radius)
        sites = json.loads((base / "name_sites.json").read_text())["sites"]["cities"]
        names = json.loads((base / "world_names.generated.json").read_text())["cities"]
        # The smallest landmass with a town on it, away from the poles.
        land_cells = int((labels > 0).sum())
        best = None
        for key, (lat, lon) in sites.items():
            row = int((90.0 - lat) / 180.0 * h)
            col = int((lon + 180.0) / 360.0 * w) % w
            label = int(labels[row, col])
            size = int((labels == label).sum()) if label else 0
            if label and abs(lat) < 50 and 6 <= size < 0.1 * land_cells and key in names:
                if best is None or size < best[0]:
                    best = (size, label, key, lat, lon)
        assert best, "the probe world has no small inhabited island"
        _size, label, town, lat, lon = best
        record = _trace(elevation, lat, lon, radius)
        # Open sea, far from any land, in the other hemisphere.
        land = labels > 0
        grow, far = land.copy(), np.zeros(land.shape)
        for step in range(1, 40):
            wider = grow | np.roll(grow, 1, 1) | np.roll(grow, -1, 1)
            wider[1:] |= grow[:-1]
            wider[:-1] |= grow[1:]
            far[~wider] = step
            grow = wider
        rows_lat = grid.lat_deg[:, None] * np.ones((1, w))
        score = np.where((np.abs(rows_lat) < 55) & (np.sign(rows_lat) != np.sign(lat)), far, -1)
        row, col = np.unravel_index(int(np.argmax(score)), score.shape)
        target = {"lat": round(float(grid.lat_deg[row]), 4), "lon": round(float(grid.lon_deg[col]), 4)}
        record.update(id="edit_islandmoverebuild1", target=target, rotation_deg=30.0,
                      lat=target["lat"], lon=target["lon"])
        world = root / "moved"
        shutil.copytree(base, world)
        seed = int(json.loads((world / "world_config.json").read_text())["seed"])
        resimulate_with_overrides("probe", seed, "balanced", {"elevation_nudges": [record]},
                                  output_dir=str(world), register=False, name_continuity=True,
                                  log_callback=lambda *_: None, local=False)
        yield SimpleNamespace(base=base, world=world, grid=grid, record=record, label=label,
                              town=town, town_site=(lat, lon), town_name=names[town],
                              before=elevation, labels=labels)
    finally:
        if previous is None:
            os.environ.pop("CARTOVOX_DATA_DIR", None)
        else:
            os.environ["CARTOVOX_DATA_DIR"] = previous


def test_the_old_site_is_sea_and_the_new_one_has_the_island(moved):
    with np.load(moved.world / "world_data.npz") as saved:
        after = np.asarray(saved["elevation"], dtype=np.float64)
        land = np.asarray(saved["land"], dtype=bool)
    grid = moved.grid
    island = moved.labels == moved.label
    assert land[island].mean() < 0.1
    record = moved.record
    t = island_moves.unit(record["target"]["lat"], record["target"]["lon"])
    s = island_moves.unit(record["source"]["lat"], record["source"]["lon"])
    reach = float(np.arccos(np.clip(grid.xyz[island] @ s, -1, 1)).max()) + 3.0 * math.pi / grid.h
    there = (grid.xyz @ t) >= math.cos(reach)
    area_before = float(grid.cell_area_km2[island].sum())
    area_after = float(grid.cell_area_km2[land & there].sum())
    assert 0.6 * area_before <= area_after <= 1.6 * area_before
    # Its relief came with it.
    assert after[there].max() >= 0.5 * moved.before[island].max()
    applied = json.loads((moved.world / island_moves.APPLIED_FILE).read_text())["moves"]
    assert [row["id"] for row in applied] == ["edit_islandmoverebuild1"]


def test_its_town_keeps_its_name_on_the_island_at_its_new_place(moved):
    # The new climate places the island's towns again, so the town may rise
    # elsewhere on it; its name stays on the island all the same.
    matrix = island_moves.rotation(
        (moved.record["source"]["lat"], moved.record["source"]["lon"]),
        (moved.record["target"]["lat"], moved.record["target"]["lon"]), 30.0)
    corners = island_moves.validate(moved.record)["corners"]
    names = json.loads((moved.world / "world_names.generated.json").read_text())["cities"]
    sites = json.loads((moved.world / "name_sites.json").read_text())["sites"]["cities"]
    holders = [key for key, name in names.items() if name == moved.town_name]
    assert holders, f"{moved.town_name} is gone"
    homes = [island_moves.move_point(matrix, *sites[key], inverse=True) for key in holders]
    assert any(island_moves.inside(corners, *home) for home in homes)
