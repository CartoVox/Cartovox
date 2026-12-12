"""Phase 5.3 — atlas stage decomposition must not move a single pixel.

A rich synthetic plate exercises every render stage (painted base, terrain
wash, coast and sea, realms, rivers, deltas, lakes, salt pans, roads, sea
lanes, forests, mountains, volcanoes, fantasy ground, settlements, forts,
leylines, labels, legend, cartouche, and the no-label companion).  The
decoded pixels -- mode, size and every byte of the image -- are hashed against
a fixture recorded before the stages were split out of ``render_atlas``.  Set
``ATLAS_WRITE_PARITY=1`` to re-record after a *deliberate* cartographic
change; never to make a structural refactor pass.

Plates are recorded per imaging environment (Pillow, NumPy and FreeType
versions). The same code draws measurably different pixels under different
versions -- 4% of the labelled world plate between Pillow 12.2/NumPy 2.4 and
Pillow 12.3/NumPy 2.5 -- so one recording can only ever be right on one
machine. The test used to hash PNG file bytes against a single recording and
failed from the commit that made it. Re-recorded 2026-09-23 for the gate's
interpreter and the 3.12 release interpreter; the only pixel change since the
old recording was the world plate setting "Far Isle" on two lines instead of
dropping it (0b39af2, long labels line-break). Re-recorded 2026-09-26 for
both when each stamp took its own random stream (``brushes.BrushLibrary``):
stamps no longer depend on which plate drew first, so plates can be drawn side
by side; nothing but the stamps moved (the old brushes still matched).
Matplotlib joined the key 2026-09-28: 3.11.1 -> 3.11.2 moved label glyphs
by up to a pixel (1.5-4% of a labelled plate, only the scale bar's text on
an unlabelled one) with every symbol, coast and colour unchanged.

Re-recorded 2026-10-07 for the illustrated atlas redesign: thin frames,
compact apparatus without compass or scale, restrained coasts and smaller
continent symbols, and a clearer label hierarchy. Projected world lettering
is now set after projecting the shared geography.

Re-recorded 2026-10-08 for the scale-aware paper wash, quieter terrain
texture and relief, smaller realm lettering, and solid water lettering.
Geography, symbol placement and the available density profiles are retained.

Recorded 2026-10-15 for the CPython 3.13 release environment (NumPy 2.5.4):
every plate hashes the same as the NumPy 2.5.3 recording.

Re-recorded 2026-10-29 for the NumPy 2.5.4 environment only: world and
continent plates draw the rivers their scale calls for
(world/river_display.py); region plates are unchanged.

Re-recorded 2026-11-18 for all three environments. The named world plate
now letters both capitals beside their symbols (3c795f91a). The two older
environments also pick up the October river drawing. The six inspected
plates agree across environments and between serial and parallel rendering.

Re-recorded 2026-12-12 for Linux only: the sea is coloured per pixel from a
sea floor smoothed below a cell (world/atlas_stages.py ``sea_floor``), so
banks and shelf lines no longer draw the grid. Land is unchanged. The Mac
environment needs the same re-record there. Re-recorded again the same day:
the graticule's degrees are set after the names and left off where a name
stands (the continent plate's river name had covered five of them). And
again: the locator inset draws lakes as water, so its lake shows there.
"""

from __future__ import annotations

from dataclasses import replace
import tempfile
import hashlib
import json
import os
import platform
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from world import atlas
from world.biomes import BIOME_INDEX
from world.config import CONFIG
from world.fantasy import FANTASY_INDEX
from world.sphere import Grid
from world.tectonics import ARC, COLLIDE, SUBDUCT


FIXTURE = (Path(__file__).resolve().parent / "fixtures" / "professionalization"
           / "atlas-stage-parity.json")
HEIGHT, WIDTH = 36, 72


def _rich_plate_inputs():
    grid = Grid(WIDTH, HEIGHT, 6371.0)
    yy, xx = np.mgrid[:HEIGHT, :WIDTH]
    land = ((yy >= 6) & (yy < 30) & (xx >= 10) & (xx < 60))
    land[8:12, 12:16] = False                      # an inland sea
    land[16:20, 62:68] = True                      # an island
    elevation = np.where(land, 320.0, -2600.0)
    ridge = land & (np.abs(yy - 18) <= 1) & (xx >= 20) & (xx <= 50)
    elevation = np.where(ridge, 2900.0 - 400.0 * np.abs(yy - 18), elevation)
    elevation = np.where(land & (xx >= 40) & (xx < 48) & (yy >= 22),
                         1300.0, elevation)
    elevation = np.where(~land & (xx >= 60) & (xx < 70), -900.0, elevation)
    elevation = np.where(~land & (yy >= 31) & (yy < 34) & (xx >= 20) & (xx < 40),
                         -4800.0, elevation)

    biome = np.full((HEIGHT, WIDTH), BIOME_INDEX["ocean"], dtype=np.int16)
    biome[land] = BIOME_INDEX["temperate_grass"]
    biome[land & (yy < 12)] = BIOME_INDEX["taiga"]
    biome[land & (yy >= 12) & (yy < 16) & (xx >= 30)] = BIOME_INDEX["temperate_forest"]
    biome[land & (yy >= 22) & (xx < 30)] = BIOME_INDEX["hot_desert"]
    biome[land & (yy >= 24) & (xx >= 48)] = BIOME_INDEX["tropical_rain"]
    biome[land & (yy < 8)] = BIOME_INDEX["tundra"]
    biome[land & (yy < 7) & (xx > 50)] = BIOME_INDEX["ice_cap"]
    biome[land & (yy >= 26) & (yy < 28) & (xx >= 32) & (xx < 38)] = BIOME_INDEX["marsh"]
    canopy = np.where(np.isin(biome, [BIOME_INDEX["taiga"],
                                      BIOME_INDEX["temperate_forest"],
                                      BIOME_INDEX["tropical_rain"]]),
                      0.8, 0.15).astype(np.float32)

    is_river = np.zeros_like(land)
    is_river[19:30, 34] = True
    is_river[24, 34:44] = True
    drainage = np.where(is_river, 40000.0, np.where(land, 600.0, 0.0))
    drainage[24, 44] = 260000.0
    lake = np.zeros_like(land)
    lake[14:16, 44:47] = True
    salt_pan = np.zeros_like(land)
    salt_pan[25:27, 20:23] = True
    river_path = [int(r * WIDTH + 34) for r in range(19, 30)] + [
        int(24 * WIDTH + c) for c in range(35, 45)]
    hydrology = SimpleNamespace(
        is_river=is_river, drainage_km2=drainage, lake=lake, salt_pan=salt_pan,
        rivers=[{"path": river_path, "drainage_km2": 260000.0, "rank": 1,
                 "length_km": 900.0}],
        river_reaches=[], lake_nodes=[],
        deltas=[{"row": 29, "col": 34, "dy": 1.0, "dx": 0.0,
                 "drainage_km2": 260000.0, "reach_km": 90.0}],
    )
    civilization = SimpleNamespace(
        cradles=[{"row": 20, "col": 30, "port": False},
                 {"row": 28, "col": 52, "port": True}],
        secondary=[{"row": 12, "col": 40, "port": False}],
        towns=[{"row": 26, "col": 24, "port": False},
               {"row": 17, "col": 64, "port": True}])
    realm = np.full(land.shape, -1, dtype=np.int16)
    realm[land & (xx < 38)] = 0
    realm[land & (xx >= 38)] = 1
    roads = [np.array([[20, 30], [20, 34], [16, 38], [12, 40]]),
             np.array([[20, 30], [24, 26], [26, 24]]),
             np.array([[12, 40], [18, 48], [28, 52]])]
    settlement = SimpleNamespace(
        realm=realm, roads=roads, road_class=["trunk", "spur", "track"],
        sea_lanes=[np.array([[28, 52], [24, 58], [17, 64]])],
        sea_lane_ends=[], sea_lane_roles=[],
        forts=[{"row": 20, "col": 38}])
    fantasy_id = np.zeros(land.shape, dtype=np.int16)
    fantasy_id[land & (yy >= 8) & (yy < 12) & (xx >= 50) & (xx < 58)] = FANTASY_INDEX["feywood"]
    fantasy_id[~land & (yy >= 30) & (yy < 34) & (xx >= 24) & (xx < 30)] = FANTASY_INDEX["maelstrom"]
    fantasy = SimpleNamespace(
        id_map=fantasy_id,
        intensity=np.where(fantasy_id > 0, 0.9, 0.0).astype(np.float32),
        regions=[{"kind": "feywood", "fantasy_id": FANTASY_INDEX["feywood"],
                  "row": 10, "col": 54, "lat": 37.5, "lon": 92.5,
                  "area_km2": 50000.0, "name": "Glimmerwood"},
                 {"kind": "maelstrom", "fantasy_id": FANTASY_INDEX["maelstrom"],
                  "row": 32, "col": 27, "lat": -72.5, "lon": -42.5,
                  "area_km2": 30000.0, "name": "The Gyre"}],
        leylines=[[(60.0 - 5 * k, -80.0 + 6 * k) for k in range(6)]])
    boundary = np.zeros(land.shape, dtype=np.int8)
    boundary[ridge] = COLLIDE
    boundary[land & (xx >= 40) & (xx < 48) & (yy >= 22)] = SUBDUCT
    boundary[16:20, 62:68] = ARC
    tectonics = SimpleNamespace(btype=boundary, hotspot_mask=None)
    names = {
        "world": "Parity", "continents": {"L1": "Mainland", "L2": "Far Isle"},
        "realms": {"C1": "Westmark", "C2": "Eastreach"},
        "cities": {"C1": "Anchor", "C2": "Harbourhold"},
        "ocean_sites": [], "water_sites": [], "lake_sites": [],
        "ranges": {"M1": "The Spine"}, "rivers": {"R1": "Long River"},
        "powers": {},
    }
    # The recorded plates are the simulation's own sheet: the parity guard
    # pins the presentation to it, since a world without a saved choice is
    # otherwise shown in Equal Earth.
    from world.presentation import save_presentation
    presentation_dir = tempfile.mkdtemp(prefix="atlas-parity-")
    save_presentation(presentation_dir, {"projection": "equirectangular"})
    cfg = replace(
        CONFIG, atlas_supersample=1, atlas_memory_guard=False,
        atlas_margin=True, atlas_label_profile="balanced", draw_leylines=True,
        out_dir=presentation_dir)
    return (grid, cfg, elevation, land, hydrology, biome, canopy,
            civilization, settlement, fantasy, tectonics, names)


def _render(path: Path, *, mode: str, companion: Path | None, region=None):
    (grid, cfg, elevation, land, hydrology, biome, canopy, civilization,
     settlement, fantasy, tectonics, names) = _rich_plate_inputs()
    atlas.render_atlas(
        grid, cfg, elevation, land, hydrology, biome, canopy, str(path),
        civ=civilization, fantasy=fantasy, settle=settlement, tec=tectonics,
        names=names, region=region, width_px=480, title="Parity plate",
        seed=23, mode=mode, label_mode="full",
        companion_path=str(companion) if companion else None)
    digests = {"named": _pixels(path)}
    if companion:
        digests["companion"] = _pixels(companion)
    return digests


def _pixels(path: Path) -> str:
    """What the plate shows, independent of how the PNG was encoded."""
    from PIL import Image
    with Image.open(path) as image:
        image.load()
        digest = hashlib.sha256(f"{image.mode} {image.size}".encode("ascii"))
        digest.update(image.tobytes())
    return digest.hexdigest()


CASES = {
    "world": {"mode": "world", "region": None},
    "continent": {"mode": "continent", "region": (-40.0, 70.0, -120.0, 60.0)},
    "region": {"mode": "region", "region": (-10.0, 40.0, -60.0, 20.0)},
}


def test_every_stage_renders_pixel_identical_to_the_recorded_plates(tmp_path):
    results = {}
    for name, case in CASES.items():
        results[name] = _render(
            tmp_path / f"{name}.png", mode=case["mode"],
            companion=tmp_path / f"{name}-unlabelled.png",
            region=case["region"])
    key = _platform_environment()
    if os.environ.get("ATLAS_WRITE_PARITY") == "1":
        environments = json.loads(FIXTURE.read_text(encoding="utf-8")).get("environments", {})
        environments[key] = results
        FIXTURE.write_text(json.dumps({"environments": environments}, indent=2,
                                      sort_keys=True) + "\n", encoding="utf-8")
    expected = recorded_plates()
    assert expected is not None, (
        f"No parity plates are recorded for {key}. Imaging libraries draw "
        "different pixels from version to version; record this environment "
        "with ATLAS_WRITE_PARITY=1 at a commit whose plates you trust.")
    assert results == expected, (
        "atlas plates changed; a structural refactor must be pixel-identical")


def test_banded_arithmetic_draws_the_same_pixels_at_any_band_height(
        tmp_path, monkeypatch):
    """Per-pixel stages work a band of rows at a time to bound their memory
    (``atlas_stages.row_bands``). Seven-row bands put dozens of band edges,
    and the one-row halo of every gradient, inside each recorded plate."""
    from world import atlas_stages
    monkeypatch.setattr(atlas_stages, "BAND_ROWS", 7)
    expected = recorded_plates()
    if expected is None:
        pytest.skip("no parity plates are recorded for this imaging environment")
    for name, case in CASES.items():
        assert _render(
            tmp_path / f"{name}.png", mode=case["mode"],
            companion=tmp_path / f"{name}-unlabelled.png",
            region=case["region"]) == expected[name], name


def _environment() -> str:
    import PIL
    import matplotlib
    from PIL import features
    return (f"Pillow {PIL.__version__}, NumPy {np.__version__}, "
            f"FreeType {features.version('freetype2')}, "
            f"Matplotlib {matplotlib.__version__}")


def recorded_plates():
    environments = json.loads(FIXTURE.read_text(encoding="utf-8"))["environments"]
    return environments.get(_platform_environment(), environments.get(_environment()))


def _platform_environment() -> str:
    # Some Pillow wheels include a different shaping engine at the same
    # FreeType version. Older generic recordings remain exact-pixel fallbacks.
    from PIL import features
    shaping = features.version("raqm") or "basic"
    return f"{platform.system()} {platform.machine()}, layout {shaping}, {_environment()}"


def test_stage_diagnostics_are_recorded_beside_the_label_audit(tmp_path):
    path = tmp_path / "world.png"
    _render(path, mode="world", companion=None)
    audit = atlas.PLATE_AUDITS[str(path)]
    stages = audit.get("stages")
    assert stages, "per-stage timing and memory estimates are missing"
    names = [row["stage"] for row in stages]
    assert names[:3] == ["preflight", "fields", "base_paint"]
    assert "hydrography" in names and "symbols" in names and "finalize" in names
    for row in stages:
        assert row["seconds"] >= 0.0
        assert row["peak_rss_mb"] >= 0.0
    assert audit["stage_total_seconds"] == pytest.approx(
        sum(row["seconds"] for row in stages), rel=1e-6)
