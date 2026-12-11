"""Sharpen as I zoom: the windows the World map asks for, where their plates
lie, and the route that draws them (web/map-sharpen.js,
world/sharpen_window.py, GET …/downscale/sharpen)."""

import io
import json
from pathlib import Path
import shutil
import subprocess
import textwrap

import numpy as np
import pytest

from world import downscale as ds
from world import sharpen_window as sw

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


def _run(source: str):
    module = (ROOT / "web" / "map-sharpen.js").as_posix()
    result = subprocess.run(
        [NODE, "-e", textwrap.dedent(f"""
            const sharpen = require({json.dumps(module)});
            {source}
        """)],
        capture_output=True, text=True, timeout=60,
    )
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(NODE is None, reason="node is required for the map's policy")
def test_the_tiles_cover_every_view_and_meet_edge_to_edge():
    """A view is covered by its refinement's tiles, each a whole number of
    saved cells, meeting edge to edge, asking for two saved cells more on
    every side (faded in across the west and north ones), never wider than the server re-simulates whole; a small pan
    keeps most of them, and each refinement's tiles split into the next's."""
    result = _run("""
        const out = { uncovered: 0, apart: 0, wide: 0, grown: 0, whole: 0, kept: 0, total: 0, nested: 0 };
        let seed = 7;
        const random = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
        const near = (a, b) => Math.abs(a - b) < 1e-9;
        for (const size of [{ width: 360, height: 180 }, { width: 720, height: 360 }, { width: 1440, height: 720 }]) {
          const cell = 360 / size.width;
          for (let n = 0; n < 600; n++) {
            const scale = sharpen.SCALES[Math.floor(random() * sharpen.SCALES.length)];
            const width = 1 + random() * 70, height = 1 + random() * 50;
            const west = -180 + random() * (360 - width), north = 90 - random() * (180 - height);
            const seen = { north, south: north - height, west, east: west + width };
            const tiles = sharpen.tilesFor(seen, scale, size);
            // Every point of the view lies in some tile's own ground.
            for (let k = 0; k < 40; k++) {
              const lon = west + random() * width, lat = north - random() * height;
              if (!tiles.some(t => lon >= t.core.west && lon <= t.core.east
                && lat <= t.core.north && lat >= t.core.south)) out.uncovered += 1;
            }
            for (const t of tiles) {
              const b = t.bounds, c = t.core;
              if (b.east - b.west > 90 || b.north - b.south > 90) out.wide += 1;
              const grown = [b.north - c.north, c.south - b.south, c.west - b.west, b.east - c.east];
              const edge = [near(b.north, 90), near(b.south, -90), near(b.west, -180), near(b.east, 180)];
              if (grown.some((g, k) => !near(g, 2 * cell) && !edge[k])) out.grown += 1;
              // Faded in across its west and north reaches where it has them.
              if (t.feather[0] !== (edge[2] ? 0 : 4) || t.feather[1] !== (edge[0] ? 0 : 4)) out.grown += 1;
              for (const side of [c.west, c.east, c.north, c.south]) {
                if (!near(Math.round(side / cell), side / cell)) out.whole += 1;
              }
              // The tile to the east starts where this one stops.
              const east = tiles.find(o => o.j === t.j && o.i === t.i + 1);
              if (east && !near(east.core.west, c.east)) out.apart += 1;
              // A finer tile lies inside one coarser tile.
              if (scale > sharpen.SCALES[0]) {
                const mid = { north: (c.north + c.south) / 2, south: (c.north + c.south) / 2,
                  west: (c.west + c.east) / 2, east: (c.west + c.east) / 2 };
                const coarse = sharpen.tilesFor(mid, scale / 2, size)[0];
                out.nested += coarse && sharpen.contains(coarse.core, c) ? 0 : 1;
              }
            }
            const nudge = width * 0.03;
            const panned = sharpen.tilesFor({ ...seen, west: west + nudge, east: west + width + nudge }, scale, size);
            const ids = new Set(tiles.map(t => `${t.i},${t.j}`));
            out.kept += panned.filter(t => ids.has(`${t.i},${t.j}`)).length;
            out.total += panned.length;
          }
        }
        process.stdout.write(JSON.stringify(out));
    """)
    assert result["uncovered"] == 0 and result["apart"] == 0 and result["wide"] == 0, result
    assert result["grown"] == 0 and result["whole"] == 0 and result["nested"] == 0, result
    assert result["kept"] / result["total"] > 0.9, result


@pytest.mark.skipif(NODE is None, reason="node is required for the map's policy")
def test_a_tile_is_half_to_one_screen_wide_and_drawn_at_the_screens_pixels():
    """At the refinement the view wants, a tile is 640 to 1,280 pixels on
    screen (so a view needs a handful), and its plate is its width in
    device pixels to the nearest power of two, at most 2,048."""
    result = _run("""
        const size = { width: 1440, height: 720 };
        const widths = [];
        for (let cell = 5; cell < 40; cell += 0.37) {
          widths.push(sharpen.tileCells(sharpen.wantedScale(cell), size) * cell);
        }
        process.stdout.write(JSON.stringify({
          scales: [4, 5, 9.9, 10, 19, 20, 40, 79, 80].map(sharpen.wantedScale),
          low: Math.min(...widths), high: Math.max(...widths.filter((w, k) => k < 40)),
          pixels: [sharpen.tilePixels(700, 1), sharpen.tilePixels(1000, 1), sharpen.tilePixels(1000, 2),
                   sharpen.tilePixels(3000, 2), sharpen.tilePixels(90, 1)],
          // A Sketch world's 2x tile is held well inside the server's span.
          sketch: sharpen.tileCells(2, { width: 360, height: 180 }),
        }));
    """)
    assert result["scales"] == [2, 2, 2, 4, 4, 8, 16, 16, 32]
    assert 640 <= result["low"] and result["high"] < 1280, result
    assert result["pixels"] == [512, 1024, 2048, 2048, 256]
    assert result["sketch"] == 64


@pytest.mark.skipif(NODE is None, reason="node is required for the map's policy")
def test_the_browser_places_a_plate_where_the_server_drew_it():
    """A plate shown before its lines arrive is placed from the window's
    whole cells, which must be the raster the server re-simulated."""
    elevation = np.full((90, 180), -1500.0)
    elevation[30:60, 40:140] = 400.0
    fields = {"elevation": elevation}
    cases = [(40.0, 10.0, -30.0, 30.0), (37.3, 21.9, 12.4, 33.1), (90.0, 70.0, 100.0, 140.0)]
    served = []
    for bounds in cases:
        result = ds.downscale_window(fields, bounds=bounds, scale=2, seed=3)
        rows, columns = result["elevation"].shape
        north, south, west, east = result["extent"]
        # The raster is exactly the extent's cells, refined.
        assert round((north - south) / 2.0 * 2) == rows
        assert round((east - west) / 2.0 * 2) == columns
        served.append(result["extent"])
    shown = _run(f"""
        const cases = {json.dumps(cases)};
        process.stdout.write(JSON.stringify(cases.map(([north, south, west, east]) => {{
          const e = sharpen.cellExtent({{ north, south, west, east }}, {{ width: 180, height: 90 }});
          return [e.north, e.south, e.west, e.east];
        }})));
    """)
    assert np.allclose(shown, served)


class _Frame:
    """A frame holding a latitude and longitude box."""

    def __init__(self, north, south, west, east):
        self.box = (north, south, west, east)

    def fractions(self, lat, lon):
        north, south, west, east = self.box
        return (np.asarray(lon) - west) / (east - west), (north - np.asarray(lat)) / (north - south)


def test_a_built_map_draws_a_window_it_holds_nearly_all_of():
    lat, lon = sw._probe((50.0, 40.0, 0.0, 20.0))
    assert sw.held_share(_Frame(55, 35, -5, 25), lat, lon) == 1.0
    # Its sea margin a little short of the window's edge: still the map's.
    assert sw.held_share(_Frame(55, 35, 0.5, 25), lat, lon) >= sw.HOLD_SHARE
    assert sw.held_share(_Frame(55, 35, 10, 25), lat, lon) < sw.HOLD_SHARE
    assert sw.plate_size((50.0, 40.0, 0.0, 20.0), 1024) == (1024, 512)
    assert sw.plate_size((50.0, 40.0, 0.0, 20.0), 1 << 20)[0] == sw.MAX_PX


def test_a_world_without_built_maps_opens_none(tmp_path):
    assert sw.generated_maps(str(tmp_path)) == []
    assert sw.built_cover(str(tmp_path), (50.0, 40.0, 0.0, 20.0)) is None


def test_the_sharpen_route_draws_the_window_and_leaves_the_world_as_saved(tmp_path):
    """Without a built continent or region the window is the HD region's
    relief: a plate, and its lines with the rectangle the plate covers.
    Nothing is written beside the world's saved files."""
    from PIL import Image
    import io

    from studio_routes.parsers import FileResponse, JsonResponse
    from studio_routes.world_map_reads import get_downscale_sharpen
    from tests.professionalization_world import build_professionalization_world

    world = build_professionalization_world(tmp_path)
    before = {path.name for path in world.iterdir()}
    ds._RECENT.clear()
    query = {"north": ["24"], "south": ["0"], "west": ["-36"], "east": ["0"],
             "scale": ["2"], "px": ["600"]}
    picture = get_downscale_sharpen("w", str(world), query, {})
    assert isinstance(picture, FileResponse) and picture.content_type == "image/png"
    assert Path(picture.path).parent.name == ".map-tiles"
    lines = get_downscale_sharpen("w", str(world), {**query, "kind": ["geography"]}, {})
    assert isinstance(lines, JsonResponse) and lines.status == 200
    body = lines.body
    assert body["source"] == "downscale" and len(body["extent"]) == 4
    with Image.open(io.BytesIO(Path(picture.path).read_bytes())) as image:
        assert image.size == (body["width"], body["height"])
    north, south, west, east = body["extent"]
    assert north >= 24 and south <= 0 and west <= -36 and east >= 0
    assert {path.name for path in world.iterdir()} - before <= {".map-tiles"}
    bad = get_downscale_sharpen("w", str(world), {**query, "scale": ["3"]}, {})
    assert isinstance(bad, JsonResponse) and bad.status == 400
    # A tile fades in across the reach it lays over its west and north
    # neighbours: clear at those edges, whole past the reach and elsewhere.
    faded = get_downscale_sharpen("w", str(world), {**query, "feather": ["1,1"]}, {})
    assert isinstance(faded, FileResponse) and faded.path != picture.path
    with Image.open(faded.path) as image:
        alpha = np.asarray(image.convert("RGBA"))[..., 3].astype(float)
    # One of the world's cells (7.5 degrees) in from each of the two edges.
    reach = int(np.ceil(alpha.shape[1] / ((east - west) / 7.5)))
    assert int(np.ceil(alpha.shape[0] / ((north - south) / 7.5))) == reach
    assert alpha[0].max() < 40 and alpha[:, 0].max() < 40
    assert alpha[reach + 2:, reach + 2:].min() == 255 and alpha[-1, -1] == 255
    assert np.all(np.diff(alpha[-1, :reach + 2]) >= 0)
    for wrong in ("9,0", "1", "a,b"):
        refused = get_downscale_sharpen("w", str(world), {**query, "feather": [wrong]}, {})
        assert isinstance(refused, JsonResponse) and refused.status == 400, wrong
    assert {path.name for path in world.iterdir()} - before <= {".map-tiles"}


def test_abandoned_sharpen_request_stops_without_caching_partial_ground(tmp_path, monkeypatch):
    from socket import socketpair

    from studio import StudioHandler
    from studio_routes.parsers import FileResponse
    from studio_routes.world_map_reads import get_downscale_sharpen
    from tests.professionalization_world import build_professionalization_world

    world = build_professionalization_world(tmp_path)
    saved_archive = (world / "world_data.npz").read_bytes()
    query = {"north": ["24"], "south": ["0"], "west": ["-36"], "east": ["0"],
             "scale": ["2"], "px": ["600"], "view": ["natural_colour"]}
    cache = world / ".map-tiles"
    before = set(cache.glob("*"))
    local, browser = socketpair()
    with local, browser:
        request = object.__new__(StudioHandler)
        request.path = "/api/worlds/w/downscale/sharpen"
        request.connection = local
        request.close_connection = False
        request._trusted_host = request._window_allowed = lambda: True
        request._cross_site_read = lambda: False
        request._with_world_read = lambda world_id, dispatch: dispatch()
        request._dispatch_get = lambda: get_downscale_sharpen("w", str(world), query, {})
        assert request._map_reader_connected()
        fill = ds.fill_depressions

        def close_during_refinement(*args, **kwargs):
            browser.close()
            return fill(*args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(ds, "fill_depressions", close_during_refinement)
            assert request._read_get() is None
        assert request.close_connection and not request._map_reader_connected()
    assert set(cache.glob("*")) == before
    assert all(key[1] != str(world) for key in ds._RECENT)

    retry = request._dispatch_get()
    assert isinstance(retry, FileResponse) and Path(retry.path).is_file()
    assert (world / "world_data.npz").read_bytes() == saved_archive


# ---------------------------------------------------------------------------
# Fewer seams: a window's generated ground is the world's, not the window's
# ---------------------------------------------------------------------------

def _hilly_fields(seed=4):
    """A continent of hills and a range on a 2-degree world, with the
    climate and biomes a saved world carries."""
    from world.biomes import BIOME_INDEX

    rng = np.random.default_rng(seed)
    height, width = 90, 180
    elevation = np.full((height, width), -2500.0)
    elevation[25:65, 40:140] = 300.0 + rng.uniform(0.0, 900.0, (40, 100))
    elevation[40:46, 60:120] += 2200.0
    latitude = np.linspace(89.0, -89.0, height)[:, None] + np.zeros((1, width))
    temperature = 28.0 - 0.5 * np.abs(latitude) - 0.0065 * np.maximum(elevation, 0.0)
    biome = np.where(elevation > 0.0, BIOME_INDEX["temperate_forest"], BIOME_INDEX["ocean"])
    biome = np.where((elevation > 0.0) & (np.arange(width)[None, :] > 90),
                     BIOME_INDEX["temperate_grass"], biome)
    biome = np.where(elevation > 2000.0, BIOME_INDEX["alpine"], biome)
    biome = np.where((elevation <= 0.0) & (elevation > -200.0), BIOME_INDEX["shelf"], biome)
    return {
        "elevation": elevation, "land": (elevation > 0.0).astype(float),
        "temp_annual": temperature, "temp_warmest": temperature + 8.0,
        "temp_coldest": temperature - 8.0,
        "precip_annual": np.full((height, width), 900.0),
        "wind_u": np.full((height, width), 8.0), "wind_v": np.zeros((height, width)),
        "biome_id": biome.astype(float),
    }


def _overlap(a, b, scale, step=2.0):
    """Each window's slices of the fine cells both hold."""
    ea, eb = a["extent"], b["extent"]
    dr = int(round((eb[0] - ea[0]) / step * scale))
    dc = int(round((eb[2] - ea[2]) / step * scale))
    ha, wa = a["elevation"].shape
    hb, wb = b["elevation"].shape
    r0, r1 = max(0, -dr), min(ha, hb - dr)
    c0, c1 = max(0, dc), min(wa, wb + dc)
    return ((slice(r0, r1), slice(c0, c1)),
            (slice(r0 + dr, r1 + dr), slice(c0 - dc, c1 - dc)))


def test_the_lattice_noise_is_the_same_wherever_a_window_lies():
    whole = ds.lattice_noise(9, ds.RELIEF_SALT, 10, 20, (64, 96), 4, 4)
    part = ds.lattice_noise(9, ds.RELIEF_SALT, 13, 25, (32, 40), 4, 4)
    assert np.allclose(part, whole[12:44, 20:60], atol=1e-12)
    # Another field of the window draws other numbers.
    assert not np.allclose(ds.lattice_noise(9, ds.WEAR_SALT, 10, 20, (64, 96), 4, 4), whole)


def test_overlapping_windows_draw_the_same_ground_where_they_overlap():
    """A pan to a neighbouring window kept the land but moved every hill:
    the generated relief was drawn on the window. Drawn on the world's
    lattice, two windows agree in their overlap within a few metres
    (erosion and drainage are still gathered window by window)."""
    fields = _hilly_fields()
    scale = 4
    first = ds.downscale_window(fields, bounds=(30.0, 2.0, -60.0, -20.0), scale=scale, seed=5)
    second = ds.downscale_window(fields, bounds=(26.0, -2.0, -50.0, -10.0), scale=scale, seed=5)
    a, b = _overlap(first, second, scale)
    land = first["land"][a] & second["land"][b]
    assert land.sum() > 2000
    dz = np.abs(first["elevation"][a] - second["elevation"][b])[land]
    assert float(np.median(dz)) < 10.0
    assert float(np.mean(first["land"][a] != second["land"][b])) < 0.005
    assert float(np.mean(first["biome_id"][a] == second["biome_id"][b])) > 0.95


def test_a_plates_edges_are_not_drawn_as_coast(tmp_path):
    """Tiles lie side by side: a relief plate whose first row and column
    are land inland draws them as the land they are. Rolled round to the
    far edge's sea they were darkened as coast, a dark seam between two
    windows."""
    from PIL import Image

    fields = _hilly_fields()
    # Land along the top row, sea along the bottom; land down the left
    # column, sea down the right.
    for bounds, axis in (((30.0, -50.0, -90.0, -70.0), 0), ((30.0, 2.0, 90.0, 110.0), 1)):
        result = ds.downscale_window(fields, bounds=bounds, scale=2, seed=5)
        land = result["land"] if axis == 0 else result["land"].T
        assert land[0].all() and not land[-1].any()
        target = tmp_path / "plate.png"
        ds.render_window(result, str(target), pixels=256)
        with Image.open(target) as image:
            grey = np.asarray(image.convert("L"), dtype=float)
        grey = grey if axis == 0 else grey.T
        assert grey[0, 2:-2].mean() > 0.85 * grey[1:4, 2:-2].mean()


def test_the_natural_colour_is_not_drawn_as_squares(monkeypatch, tmp_path):
    """Forest and grass step from fine cell to fine cell. Drawn eight
    pixels to a cell, deep in, each cell was a square with hard sides; the
    plate softens them, so its colour changes as much inside a cell as
    across a cell's edge."""
    from PIL import Image

    from world import sharpen_views as sv

    result = ds.downscale_window(_hilly_fields(), bounds=(30.0, 2.0, -90.0, -70.0), scale=2, seed=5)
    rows, columns = result["elevation"].shape
    speckle = np.random.default_rng(1).random((rows, columns)) > 0.5
    rgb = np.where(speckle[..., None], [40.0, 110.0, 50.0], [150.0, 150.0, 80.0])
    monkeypatch.setattr(sv, "read_view", lambda view, window, world_dir, season, palette="earth": {
        "land": window["land"], "natural_colour_rgb": rgb})
    monkeypatch.setattr(sv, "_world_shape", lambda world_dir: (90, 180))
    body = sv.draw(result, str(tmp_path), "natural_colour", {"season": "annual"}, pixels=columns * 8)
    with Image.open(io.BytesIO(body)) as image:
        grey = np.asarray(image.convert("L"), dtype=float)
    factor = grey.shape[1] // columns
    assert factor >= 4
    # The change from pixel to pixel at each place across a cell: squares
    # change most at their edges (1.85 times as much as mid-cell, softened
    # 1.26).
    step = np.abs(np.diff(grey[:, :columns * factor], axis=1))
    across = [step[:, k::factor].mean() for k in range(factor)]
    assert max(across) < 1.5 * min(across), across


def test_a_window_carries_the_biomes_of_its_refined_ground():
    """Each fine cell takes a biome its saved cell or a neighbour has, the
    tree line read off the fine relief; the sea is shelf or ocean by depth."""
    from world.biomes import BIOME_INDEX

    fields = _hilly_fields()
    result = ds.downscale_window(fields, bounds=(20.0, -4.0, -110.0, -50.0), scale=4, seed=5)
    biome = result["biome_id"]
    land = result["land"]
    assert biome.shape == land.shape
    # Or, on a ridge whose warmest month the fine relief holds under 10 C,
    # the polar side's class (biomes.on_polar_side).
    parents = {BIOME_INDEX[key] for key in ("temperate_forest", "temperate_grass", "alpine",
                                            "ice_cap", "tundra")}
    assert set(np.unique(biome[land]).tolist()) <= parents
    assert len(np.unique(biome[land])) >= 2 and (~land).any()
    assert set(np.unique(biome[~land]).tolist()) <= {
        BIOME_INDEX["ocean"], BIOME_INDEX["shelf"], BIOME_INDEX["reef"]}
    assert "biomes" in result["provenance"]["solved_on_generated_terrain"]
    assert ds.downscale_window(fields, bounds=(20.0, -4.0, -110.0, -50.0), scale=2, seed=5,
                               biomes=False)["biome_id"] is None


def test_sharpen_river_filter_uses_the_saved_cell_area_across_refinement(monkeypatch):
    limits = []

    def lines(_result, threshold):
        limits.append(threshold)
        return []

    monkeypatch.setattr(ds, "river_lines", lines)
    native_cell_km2 = 900
    for scale in (8, 32):
        result = {
            "land": np.ones((16, 16), dtype=bool),
            "scale": scale,
            "km_per_cell": 30 / scale,
            "channel_threshold_km2": native_cell_km2 * ds.RIVER_MIN_CATCHMENT_CELLS / scale**2,
        }
        ds.window_geography(result, 2048, sharpen=True)
    assert limits == [native_cell_km2, native_cell_km2]


def test_a_window_is_drawn_as_the_world_maps_views(tmp_path):
    from PIL import Image

    from world.render import PRECIPITATION_OCEAN_COLOR

    result = ds.downscale_window(_hilly_fields(), bounds=(20.0, -4.0, -110.0, -50.0), scale=4, seed=5)
    sizes = set()
    for view, style in ds.MAP_STYLES.items():
        path = tmp_path / f"{view}.png"
        ds.render_window(result, str(path), style=style, pixels=1024)
        with Image.open(path) as image:
            sizes.add(image.size)
            pixels = np.asarray(image.convert("RGB"))
        if view == "precipitation":
            # The rainfall sheet's own sea colour.
            sea = tuple(int(PRECIPITATION_OCEAN_COLOR[k:k + 2], 16) for k in (1, 3, 5))
            assert tuple(int(value) for value in pixels[2, 2]) == sea
        assert len(np.unique(pixels.reshape(-1, 3), axis=0)) > 4
    assert len(sizes) == 1


def test_the_sharpen_route_draws_the_world_maps_other_views(tmp_path):
    from studio_routes.parsers import FileResponse, JsonResponse
    from studio_routes.world_map_reads import get_downscale_sharpen
    from tests.professionalization_world import build_professionalization_world

    world = build_professionalization_world(tmp_path)
    ds._RECENT.clear()
    query = {"north": ["24"], "south": ["0"], "west": ["-36"], "east": ["0"],
             "scale": ["2"], "px": ["600"]}
    names = set()
    for view in ("biomes", "temperature", "precipitation"):
        picture = get_downscale_sharpen("w", str(world), {**query, "view": [view]}, {})
        assert isinstance(picture, FileResponse), view
        names.add(Path(picture.path).name)
        lines = get_downscale_sharpen("w", str(world), {**query, "view": [view],
                                                        "kind": ["geography"]}, {})
        if view != "biomes":
            assert all(path["kind"] != "rivers" for path in lines.body["paths"]), view
    assert len(names) == 3
    # The biome map's chosen classes are the plate's.
    some = get_downscale_sharpen("w", str(world), {**query, "view": ["biomes"],
                                                   "include": ["taiga"]}, {})
    assert Path(some.path).name not in names
    # The planet's currents stay at the world's detail.
    bad = get_downscale_sharpen("w", str(world), {**query, "view": ["currents"]}, {})
    assert isinstance(bad, JsonResponse) and bad.status == 400


# ---------------------------------------------------------------------------
# A built map's coast and rivers as lines
# ---------------------------------------------------------------------------

class _PlaneFrame(_Frame):
    """A built map's frame: a latitude and longitude box of square cells,
    its plane 100 km a degree."""

    def __init__(self, north, south, west, east, cells_per_degree):
        super().__init__(north, south, west, east)
        self.w = int((east - west) * cells_per_degree)
        self.h = int((north - south) * cells_per_degree)
        self.cell_km = 100.0 / cells_per_degree

    def forward_km(self, lat, lon):
        return np.asarray(lon, dtype=float) * 100.0, np.asarray(lat, dtype=float) * 100.0

    def inverse_km(self, x, y):
        return np.asarray(y, dtype=float) / 100.0, np.asarray(x, dtype=float) / 100.0


class _Built:
    """A built continent: a round island in its frame."""

    kind = "continent"
    name = "Test continent"

    def __init__(self):
        self.frame = _PlaneFrame(50.0, 30.0, 0.0, 20.0, 8)
        rows, cols = np.mgrid[0:self.frame.h, 0:self.frame.w]
        lat = 50.0 - (rows + 0.5) / 8.0
        lon = (cols + 0.5) / 8.0
        self.signed = (6.0 - np.hypot(lat - 40.0, lon - 10.0)) * 100.0

    def cells(self, names, window):
        r0, r1, c0, c1 = window
        return {"_signed": self.signed[r0:r1, c0:c1]}


def test_a_built_maps_coast_and_rivers_are_lines_on_its_plate(tmp_path, monkeypatch):
    built = _Built()
    reaches = tmp_path / "reaches.npz"
    points = np.array([[1000.0, 4000.0], [1100.0, 4050.0], [1300.0, 4100.0], [1500.0, 4050.0]])
    np.savez(reaches, points_km=points, reach_start=np.array([0]), reach_count=np.array([4]),
             reach_order=np.array([3]), reach_discharge_m3s=np.array([400.0]),
             reach_drainage_km2=np.array([50000.0]), reach_downstream=np.array([-1]))
    monkeypatch.setattr(sw, "_reach_file", lambda subject: str(reaches))
    bounds = (46.0, 34.0, 4.0, 16.0)
    body = sw.built_geography(built, bounds, 512, "relief")
    coast = [path for path in body["paths"] if path["kind"] == "coastline"]
    rivers = [path for path in body["paths"] if path["kind"] == "rivers"]
    assert coast and len(rivers) == 1
    # The coast runs where the island's edge is, 6 degrees round its centre.
    width, height = body["width"], body["height"]
    numbers = [float(value) for path in coast for value in
               path["d"].replace("M", " ").replace("L", " ").replace(",", " ").split()]
    xy = np.array(numbers).reshape(-1, 2)
    lon = 4.0 + xy[:, 0] / width * 12.0
    lat = 46.0 - xy[:, 1] / height * 12.0
    assert np.allclose(np.hypot(lat - 40.0, lon - 10.0), 6.0, atol=0.1)
    # The river starts where its first point lies on the plate.
    first = [float(value) for value in rivers[0]["d"][1:].split(" ")[0].split(",")]
    assert first == pytest.approx([(10.0 - 4.0) / 12.0 * width, (46.0 - 40.0) / 12.0 * height],
                                  abs=0.5)
    # The temperature and rainfall sheets draw no rivers.
    assert all(path["kind"] != "rivers"
               for path in sw.built_geography(built, bounds, 512, "temperature")["paths"])
    # Seen from far enough that its cells are finer than the plate's pixels,
    # the picture draws the coast.
    assert sw.built_coast(built, bounds, 64, 64) == []


# ---------------------------------------------------------------------------
# The World map's land views, read on the window's finer ground
# ---------------------------------------------------------------------------

def _land_world(tmp_path):
    """The professionalisation world with the soils, aridity, groundwater
    and farming fields the land views read."""
    from tests.professionalization_world import build_professionalization_world
    from world.surface import BEDROCK_INDEX, SOIL_INDEX

    world = build_professionalization_world(tmp_path)
    with np.load(world / "world_data.npz") as data:
        fields = {name: np.asarray(data[name]) for name in data.files}
    land = fields["land"].astype(bool)
    soil = np.where(land, SOIL_INDEX["brown_earth"], SOIL_INDEX["water"]).astype(np.int16)
    soil[land & (fields["elevation"] > 1000.0)] = SOIL_INDEX["rocky"]
    on_land = lambda value: np.where(land, value, 0.0).astype(np.float32)  # noqa: E731
    fields.update(
        soil_id=soil, soil_depth_m=on_land(1.4), soil_drainage=on_land(0.5),
        soil_fertility=on_land(0.55), soil_organic_carbon=on_land(0.3),
        bedrock_id=np.where(land, BEDROCK_INDEX["continental"], 0).astype(np.int16),
        aridity=on_land(fields["precip_annual"] / 700.0),
        # Rock as the world's rule makes it: a profile rocky past 0.72.
        soil_rockiness=np.where(soil == SOIL_INDEX["rocky"], 0.85, on_land(0.16)).astype(np.float32),
        groundwater_storage_mm=on_land(400.0), farming_potential=on_land(0.6),
        wild_crop_count=np.where(land, 3, 0).astype(np.int16))
    np.savez_compressed(world / "world_data.npz", **fields)
    return world


def test_the_maps_land_views_are_listed_alike_by_server_and_map():
    from world.sharpen_views import SETTLEMENT, VIEWS
    result = _run("console.log(JSON.stringify(sharpen.VIEWS))")
    assert set(VIEWS) | set(ds.MAP_STYLES) | {SETTLEMENT} == set(result)
    assert not {"currents", "sea_ice", "tropical_cyclones", "wind_spring"} & set(result)


def test_every_land_view_is_drawn_on_a_window_as_its_map_draws_it(tmp_path):
    """Each land view's plate is its picture over the window's own coast,
    the size its lines are drawn at; a field plate shows no rivers, and the
    picture's choices (classes, property) name another plate."""
    from PIL import Image

    from studio_routes.parsers import FileResponse, JsonResponse
    from studio_routes.world_map_reads import get_downscale_sharpen
    from world.sharpen_views import VIEWS

    world = _land_world(tmp_path)
    before = {path.name for path in world.iterdir()}
    ds._RECENT.clear()
    # Across the continent's western coast and onto its ridge-free plain.
    query = {"north": ["24"], "south": ["0"], "west": ["-170"], "east": ["-126"],
             "scale": ["2"], "px": ["400"]}
    names = set()
    for view in VIEWS:
        picture = get_downscale_sharpen("w", str(world), {**query, "view": [view]}, {})
        assert isinstance(picture, FileResponse), (view, getattr(picture, "body", None))
        lines = get_downscale_sharpen("w", str(world), {**query, "view": [view],
                                                        "kind": ["geography"]}, {})
        assert isinstance(lines, JsonResponse) and lines.status == 200, view
        with Image.open(picture.path) as image:
            assert image.size == (lines.body["width"], lines.body["height"]), view
            assert len(np.unique(np.asarray(image.convert("RGB")).reshape(-1, 3), axis=0)) > 4
        kinds = {path["kind"] for path in lines.body["paths"]}
        assert "coastline" in kinds, view
        if view in ("soil_properties", "aridity", "rugosity", "agricultural_calendar", "koppen"):
            assert "rivers" not in kinds, view
        names.add(Path(picture.path).name)
    assert len(names) == len(VIEWS)
    other = get_downscale_sharpen("w", str(world), {**query, "view": ["soil_properties"],
                                                    "variant": ["rockiness"]}, {})
    assert Path(other.path).name not in names
    some = get_downscale_sharpen("w", str(world), {**query, "view": ["soils"],
                                                   "include": ["rocky"]}, {})
    assert Path(some.path).name not in names
    assert {path.name for path in world.iterdir()} - before <= {".map-tiles"}


def test_a_windows_seasons_move_with_the_lapse_its_annual_mean_took(tmp_path):
    """A season's temperature on the fine cells is the world's moved by the
    same lapse the window put on its annual mean, so a ridge is as much
    colder in every season; its rain follows the window's own."""
    from world import sharpen_views as sv

    world = _land_world(tmp_path)
    ds._RECENT.clear()
    result = ds.resimulate_bounds(str(world), 24, 0, -170, -126, 2, biomes=True)
    fields = sv.window_fields(result, str(world), sv.WORLD_INPUTS["koppen"])
    cells = sv.WindowCells(result, sv._world_shape(str(world)))
    with np.load(world / "world_data.npz") as data:
        annual = cells.smooth(np.asarray(data["temp_annual"], dtype=float))
    lapse = fields["temp_annual"] - annual
    assert np.ptp(lapse[fields["land"]]) > 0.5
    for name in ("temp_warmest", *sv.SEASON_TEMPERATURES):
        assert fields[name].shape == fields["land"].shape
    warmest = cells.smooth(np.load(world / "world_data.npz")["temp_warmest"].astype(float))
    assert np.allclose(fields["temp_warmest"] - warmest, lapse)
    assert all(fields[name].shape == fields["land"].shape for name in sv.SEASON_RAIN)
    assert np.isfinite(fields["aridity"]).all()


def test_a_window_reaching_a_pole_reads_the_worlds_fields_on_its_own_cells(tmp_path):
    """Beside a pole a window has no margin rows to trim there: the world's
    fields carried onto it are cut as its own are, so a land view drawn
    over a polar tile (a phone's view zoomed in near the top) is drawn,
    not refused."""
    from world import sharpen_views as sv

    world = _land_world(tmp_path)
    ds._RECENT.clear()
    for north, south in ((90, 60), (-60, -90)):
        result = ds.resimulate_bounds(str(world), north, south, -36, 0, 2, biomes=True)
        fields = sv.window_fields(result, str(world), sv.WORLD_INPUTS["vegetation_types"])
        assert all(np.shape(fields[name]) == np.shape(result["land"])
                   for name in fields if np.ndim(fields[name]) == 2), (north, south)
        lat = sv.WindowCells(result, sv._world_shape(str(world))).fine_lat()
        assert abs(max(abs(lat[0]), abs(lat[-1])) - 90) < 2.0, (north, south)


def test_a_windows_soil_follows_its_finer_ground(tmp_path):
    """The world's soil is read again where the window's ground differs:
    the classes are the world's own, rock where the fine ground is steep
    and the world's cell held rock, never a class on the sea."""
    from world import sharpen_views as sv
    from world.surface import SOIL_INDEX

    world = _land_world(tmp_path)
    ds._RECENT.clear()
    result = ds.resimulate_bounds(str(world), 24, 0, -36, 0, 2, biomes=True)
    soil = sv.read_view("soils", result, str(world))
    land = soil["land"] & ~soil["lake"]
    classes = set(np.unique(soil["soil_id"][land]).tolist())
    assert classes <= set(SOIL_INDEX.values()) - {SOIL_INDEX["water"]}
    assert SOIL_INDEX["brown_earth"] in classes and SOIL_INDEX["rocky"] in classes
    assert (soil["soil_id"][~soil["land"]] == SOIL_INDEX["water"]).all()


# ---------------------------------------------------------------------------
# Curved World maps
# ---------------------------------------------------------------------------

def test_a_window_across_a_cut_lies_on_the_sheet_in_two_pieces():
    from world import sharpen_projection as sp
    from world.presentation import forward_fraction

    # The two disks meet only at the equator's rim: a window across it.
    across = sp.pieces("gott", 0.0, (10.0, -10.0, 20.0, 40.0))
    assert len(across) == 2
    # Each piece holds its hemisphere's corner of the window.
    north = forward_fraction("gott", 30.0, 9.0)
    south = forward_fraction("gott", 30.0, -9.0)
    boxes = [box for point in (north, south) for box in across
             if box[0] <= point[0] <= box[2] and box[1] <= point[1] <= box[3]]
    assert len(boxes) == 2 and boxes[0] != boxes[1]
    assert len(sp.pieces("equal-earth", 0.0, (10.0, -10.0, 20.0, 40.0))) == 1


def test_a_plate_is_warped_onto_a_curved_sheet_where_its_ground_is():
    """A pixel of the warped piece shows the plate's colour at the latitude
    and longitude the projection puts there, on a turned sheet too; a line
    is carried onto the same spot."""
    import io

    from PIL import Image

    from world import sharpen_projection as sp
    from world.presentation import forward_fraction

    extent = (40.0, 20.0, 0.0, 30.0)
    plate = np.zeros((200, 300, 4), dtype=np.uint8)
    plate[..., 3] = 255
    plate[:100, :150, :3] = (250, 0, 0)       # north-west quarter
    plate[100:, 150:, :3] = (0, 0, 250)       # south-east quarter
    buffer = io.BytesIO()
    Image.fromarray(plate, "RGBA").save(buffer, format="PNG")
    for projection, centre in (("robinson", 0.0), ("icosahedron", 0.0), ("equirectangular", 60.0)):
        (box,) = sp.pieces(projection, centre, extent)
        size = sp.piece_size(projection, box, 4096)
        warped = Image.open(io.BytesIO(sp.warp(buffer.getvalue(), extent, projection, centre,
                                               box, size)))
        pixels = np.asarray(warped.convert("RGBA"))

        def at(lat, lon):
            fx, fy = forward_fraction(projection, (lon - centre + 180.0) % 360.0 - 180.0, lat)
            x = int((float(fx) - box[0]) / (box[2] - box[0]) * size[0])
            y = int((float(fy) - box[1]) / (box[3] - box[1]) * size[1])
            return pixels[y, x]

        assert tuple(at(35.0, 5.0)[:3]) == (250, 0, 0), projection
        assert tuple(at(25.0, 25.0)[:3]) == (0, 0, 250), projection
        # Outside the window the piece is clear.
        assert pixels[..., 3].min() == 0 or projection == "equirectangular"
        line = sp.warp_paths([{"d": "M150.00,100.00 L300.00,100.00", "kind": "coastline"}],
                             (300, 200), extent, projection, centre, box, size)
        start = [float(v) for v in line[0]["d"][1:].split(" ")[0].split(",")]
        fx, fy = forward_fraction(projection, (15.0 - centre + 180.0) % 360.0 - 180.0, 30.0)
        expected = [(float(fx) - box[0]) / (box[2] - box[0]) * size[0],
                    (float(fy) - box[1]) / (box[3] - box[1]) * size[1]]
        assert start == pytest.approx(expected, abs=0.6), projection


def test_the_sharpen_route_warps_the_window_onto_a_curved_map(tmp_path):
    from PIL import Image

    from studio_routes.parsers import FileResponse, JsonResponse
    from studio_routes.world_map_reads import get_downscale_sharpen
    from tests.professionalization_world import build_professionalization_world

    world = build_professionalization_world(tmp_path)
    ds._RECENT.clear()
    query = {"north": ["24"], "south": ["0"], "west": ["-170"], "east": ["-126"], "scale": ["2"],
             "px": ["600"], "projection": ["mollweide"], "sheet": ["3000"]}
    lines = get_downscale_sharpen("w", str(world), {**query, "kind": ["geography"]}, {})
    assert isinstance(lines, JsonResponse) and lines.status == 200
    body = lines.body
    assert body["projection"] == "mollweide" and body["sheet"] == 4096
    assert len(body["pieces"]) == 1
    piece = body["pieces"][0]
    assert any(path["kind"] == "coastline" for path in piece["paths"])
    picture = get_downscale_sharpen("w", str(world), {**query, "piece": ["0"]}, {})
    assert isinstance(picture, FileResponse)
    with Image.open(picture.path) as image:
        assert image.size == (piece["width"], piece["height"]) and image.mode == "RGBA"
    bad = get_downscale_sharpen("w", str(world), {**query, "piece": ["3"]}, {})
    assert isinstance(bad, JsonResponse) and bad.status == 400


def test_the_settlement_view_is_sharpened_as_suitability_under_its_routes_and_towns(tmp_path):
    """The Settlement sheet on a window: its suitability a plate over the
    window's fine coast (the sheet's ramp on land and its depth-coloured sea), and with its
    lines the window's coast and rivers, the sheet's roads and its towns,
    named, where they stand on the plate."""
    from PIL import Image

    from studio_routes.parsers import FileResponse, JsonResponse
    from studio_routes.world_map_reads import get_downscale_sharpen
    from tests.professionalization_world import build_professionalization_world
    from world.sharpen_views import SETTLEMENT

    world = build_professionalization_world(tmp_path)
    summary = json.loads((world / "world_summary.json").read_text(encoding="utf-8"))
    west = summary["cradles"][0]
    before = {path.name for path in world.iterdir()}
    ds._RECENT.clear()
    # Round the western port: its harbour channel, its road heading east.
    query = {"north": [f"{west['lat'] + 12:.0f}"], "south": [f"{west['lat'] - 12:.0f}"],
             "west": [f"{west['lon'] - 15:.0f}"], "east": [f"{west['lon'] + 15:.0f}"],
             "scale": ["2"], "px": ["512"], "view": [SETTLEMENT]}
    picture = get_downscale_sharpen("w", str(world), query, {})
    assert isinstance(picture, FileResponse), getattr(picture, "body", None)
    lines = get_downscale_sharpen("w", str(world), {**query, "kind": ["geography"]}, {})
    assert isinstance(lines, JsonResponse) and lines.status == 200, lines.body
    body = lines.body
    with Image.open(picture.path) as image:
        assert image.size == (body["width"], body["height"])
        pixels = np.asarray(image.convert("RGB")).reshape(-1, 3).astype(int)
    # The depth-graded sea is cooler than the entire warm suitability ramp.
    sea = pixels[:, 1] > pixels[:, 0]
    assert np.unique(pixels[sea], axis=0).shape[0] > 1
    assert 0.05 < sea.mean() < 0.95
    land = pixels[~sea]
    assert (land[:, 0] >= land[:, 1]).all() and (land[:, 1] >= land[:, 2]).all()
    kinds = {path["kind"] for path in body["paths"]}
    assert {"coastline", "roads"} <= kinds
    named = {place["name"]: place for place in body["places"]}
    # The eastern centre lies far outside the window.
    assert set(named) == {"Westhaven"} and named["Westhaven"]["mark"] == "capital"
    for place in named.values():
        assert 0 <= place["x"] <= body["width"] and 0 <= place["y"] <= body["height"]
    # The road runs from one town to the other on the plate.
    road = next(path for path in body["paths"] if path["kind"] == "roads")
    start = [float(value) for value in road["d"][1:].split(" L")[0].split()]
    assert abs(start[0] - named["Westhaven"]["x"]) < 0.05 * body["width"]
    assert abs(start[1] - named["Westhaven"]["y"]) < 0.05 * body["height"]
    assert {path.name for path in world.iterdir()} - before <= {".map-tiles"}


def test_a_wall_crossing_the_settlement_window_keeps_its_line_and_teeth(tmp_path):
    from world import sharpen_views, walls

    wall = {"kind": "sea_wall", "points": [[-5, 0], [5, 0]]}
    (tmp_path / walls.SAVED_FILE).write_text(json.dumps({"schema_version": walls.SCHEMA_VERSION,
                                                       "walls": [wall]}))
    frame = {"extent": [1, -1, -1, 1], "width": 128, "height": 128}
    ink = sharpen_views.settlement_lines(str(tmp_path), frame)["paths"]
    assert any(row.get("wall") == "sea_wall" for row in ink)
    teeth = [row for row in ink if row["kind"] == "walls" and "wall" not in row]
    assert 40 < len(teeth) < 60


@pytest.mark.skipif(NODE is None, reason="node is required for the map's policy")
def test_a_plate_wider_than_one_is_drawn_is_asked_for_in_its_parts_on_screen():
    """Past 2,048 pixels a plate is asked for in 2 x 2 parts (a 32x tile on
    large cells at Retina density had half a pixel for each of the
    screen's): each part a share of the window the server's split of its
    fine cells puts it at, its own ground the tile's there, and only the
    parts that reach the view."""
    result = _run("""
        const size = { width: 720, height: 360 };
        const seen = { north: 14, south: 10, west: -50, east: -44 };
        const whole = sharpen.tilesFor(seen, 32, size);
        const parts = sharpen.tilesFor(seen, 32, size, { split: 2 });
        const corner = sharpen.tilesFor({ north: 13.9, south: 13.5, west: -47.9, east: -47.5 }, 32, size,
          { split: 2 });
        process.stdout.write(JSON.stringify({
          whole: whole.length, parts: parts.length,
          first: parts.find(p => p.i === whole[0].i && p.part[0] === 0 && p.part[1] === 0),
          tile: whole[0], corner: corner.map(p => p.part),
          pixels: [sharpen.tilePixels(1700, 2, sharpen.MAX_PIXELS * sharpen.MAX_PARTS),
                   sharpen.tilePixels(1700, 2)],
          cells: [sharpen.partCells(384, 0, 2), sharpen.partCells(385, 1, 2)],
        }));
    """)
    assert result["parts"] == 4 * result["whole"]
    first, tile = result["first"], result["tile"]
    assert first["bounds"] == tile["bounds"] and first["scale"] == 32
    # The plate covers the tile and its two cells of reach (1 degree here):
    # its north-west part runs from that corner to the plate's middle.
    assert first["rect"]["west"] == tile["core"]["west"] - 1
    assert first["rect"]["east"] == (tile["core"]["west"] + tile["core"]["east"]) / 2
    assert first["core"]["west"] == tile["core"]["west"]
    # A view inside one part asks for that part alone.
    assert result["corner"] == [[0, 0, 2]]
    assert result["pixels"] == [4096, 2048]
    assert result["cells"] == [[0, 192], [192, 385]]


def test_sharpen_marine_coverage_keeps_land_and_the_disabled_key_neutral():
    from world.biomes import BIOME_INDEX

    yy, xx = np.indices((18, 24))
    land = xx < 5
    marine = np.where(xx <= 6 + yy // 2, BIOME_INDEX["reef"],
                      np.where(xx <= 10 + yy // 2, BIOME_INDEX["shelf"], BIOME_INDEX["ocean"]))
    fields = {"elevation": np.where(land, 500.0, -1300.0), "land": land,
              "biome_id": np.where(land, BIOME_INDEX["temperate_forest"], marine)}
    archive_bytes = fields["biome_id"].tobytes()
    drawn = ds._drawn(fields, 6, marine_biomes=True)
    at, votes = drawn["marine_coverage"]
    assert not drawn["land"][at].any()
    assert np.any(np.ptp(votes, axis=0))
    assert set(np.unique(votes)) <= set(np.unique(marine))
    shade = np.full(drawn["land"].shape, .8)

    def colour(drawn, include=None):
        return ds._map_colours("biomes", drawn, drawn["land"], drawn["elevation"], shade,
                               include=include)

    centre = {**drawn, "marine_coverage": None}
    assert np.array_equal(colour(drawn)[drawn["land"]], colour(centre)[drawn["land"]])
    assert np.any(colour(drawn)[at] != colour(centre)[at])
    assert np.array_equal(colour(drawn, []), colour(centre, []))
    assert fields["biome_id"].tobytes() == archive_bytes


def test_a_plate_drawn_in_parts_is_the_plate_drawn_whole(tmp_path):
    """Each part, drawn from its own fine cells and a few beyond, is the
    whole plate's pixels there: its light, coast and class edges meet the
    next part's."""
    from PIL import Image

    elevation = np.full((60, 120), -2000.0)
    elevation[18:44, 30:90] = 300.0
    elevation[24:38, 45:75] = 1800.0 + np.random.default_rng(4).normal(0.0, 500.0, (14, 30))
    latitude = np.linspace(90, -90, 60)[:, None]
    fields = {"elevation": elevation,
              "temp_annual": 28.0 - 0.55 * np.abs(latitude) + np.zeros((1, 120)),
              "precip_annual": np.full(elevation.shape, 900.0),
              "biome_id": np.where(elevation > 1000.0, 7, np.where(elevation > 0.0, 4, 0))}
    result = ds.downscale_window(fields, bounds=(30.0, 3.0, -75.0, -42.0), scale=4, seed=3)
    height, width = np.shape(result["land"])
    y, x = np.indices((height, width))
    depth = x + y - (height + width) // 2
    shelf = np.where(depth > 2, 1, np.where(depth > 0, 2, 0))
    result["biome_id"] = np.where(result["land"], result["biome_id"], shelf)
    pixels = 6 * int(width)
    factor = ds.drawing_factor(result, pixels)
    for style in ("relief", "biomes"):
        whole = tmp_path / f"whole-{style}.png"
        ds.render_window(result, str(whole), style=style, pixels=pixels, max_width=pixels)
        with Image.open(whole) as image:
            drawn = np.asarray(image.convert("RGB"), dtype=int)
        for row in range(2):
            for column in range(2):
                part = tmp_path / f"part-{style}-{column}{row}.png"
                ds.render_part(result, str(part), (column, row, 2), pixels, style=style)
                with Image.open(part) as image:
                    piece = np.asarray(image.convert("RGB"), dtype=int)
                x0, x1 = ds.part_cells(width, column, 2)
                y0, y1 = ds.part_cells(height, row, 2)
                want = drawn[y0 * factor:y1 * factor, x0 * factor:x1 * factor]
                assert piece.shape == want.shape
                assert np.abs(piece - want).max() <= 3, (style, column, row)
    with pytest.raises(ValueError):
        ds.render_part(result, str(tmp_path / "bad.png"), (2, 0, 2), pixels)


def test_the_sharpen_route_draws_a_part_of_a_plate_and_only_of_its_own_fields(tmp_path):
    from PIL import Image

    from studio_routes.parsers import FileResponse, JsonResponse
    from studio_routes.world_map_reads import get_downscale_sharpen
    from tests.professionalization_world import build_professionalization_world

    world = build_professionalization_world(tmp_path)
    ds._RECENT.clear()
    query = {"north": ["24"], "south": ["0"], "west": ["-36"], "east": ["0"],
             "scale": ["2"], "px": ["256"], "view": ["relief"]}
    lines = get_downscale_sharpen("w", str(world), {**query, "px": ["512"], "kind": ["geography"],
                                                    "parts": ["1"]}, {})
    assert isinstance(lines, JsonResponse) and lines.status == 200
    body = lines.body
    picture = get_downscale_sharpen("w", str(world), {**query, "part": ["1,0,2"],
                                                       "feather": ["1,1"]}, {})
    assert isinstance(picture, FileResponse)
    factor = body["factor"]
    x0, x1 = ds.part_cells(body["width"] // factor, 1, 2)
    y0, y1 = ds.part_cells(body["height"] // factor, 0, 2)
    with Image.open(picture.path) as image:
        assert image.size == ((x1 - x0) * factor, (y1 - y0) * factor)
        alpha = np.asarray(image.convert("RGBA"))[..., 3]
    # The east part fades along the plate's north edge, not its own west.
    assert alpha[0, -1] < 255 and alpha[-1, 0] == 255
    for bad in ({"part": ["2,0,2"]}, {"part": ["0,0,5"]}, {"part": ["0,0,2"], "view": ["soils"],
                                                            "px": ["40"]}):
        refused = get_downscale_sharpen("w", str(world), {**query, **bad}, {})
        assert isinstance(refused, JsonResponse) and refused.status == 400, bad


def test_a_land_view_and_the_settlement_plate_drawn_in_parts_are_the_plate_drawn_whole(tmp_path):
    """The land views and the Settlement sheet come in parts as the relief
    does: each read on the whole window and painted on its part and a few
    fine cells beyond, so its pixels are the whole plate's there, and the
    route keeps each part apart and lays it on the lines' whole plate."""
    from PIL import Image

    from studio_routes.parsers import FileResponse, JsonResponse
    from studio_routes.world_map_reads import get_downscale_sharpen
    from world import sharpen_views as sv

    world = _land_world(tmp_path)
    ds._RECENT.clear()
    bounds = (24.0, 0.0, -170.0, -126.0)
    result = ds.resimulate_bounds(str(world), *bounds, 2, biomes=True)
    height, width = np.shape(result["land"])
    pixels = 3 * int(width)
    factor = ds.drawing_factor(result, pixels)

    def picture(body):
        return np.asarray(Image.open(io.BytesIO(body)).convert("RGB"), dtype=int)

    def drawn(view, part=None):
        if view == sv.SETTLEMENT:
            return picture(sv.draw_settlement(result, str(world), pixels, part))
        return picture(sv.draw(result, str(world), view, sv.choices(str(world), view, {}),
                               pixels, part))

    for view in (*sv.VIEWS, sv.SETTLEMENT):
        whole = drawn(view)
        for row, column in ((0, 0), (1, 1), (0, 1)):
            piece = drawn(view, (column, row, 2))
            x0, x1 = ds.part_cells(width, column, 2)
            y0, y1 = ds.part_cells(height, row, 2)
            want = whole[y0 * factor:y1 * factor, x0 * factor:x1 * factor]
            assert piece.shape == want.shape, view
            assert np.abs(piece - want).max() <= 3, (view, column, row)
    # The route: a part's plate is its share of the whole plate the lines
    # asked for with ``parts`` are laid on.
    query = {"north": ["24"], "south": ["0"], "west": ["-170"], "east": ["-126"],
             "scale": ["2"], "px": ["256"]}
    for view in ("koppen", sv.SETTLEMENT):
        lines = get_downscale_sharpen("w", str(world), {**query, "view": [view], "px": ["512"],
                                                        "kind": ["geography"], "parts": ["1"]}, {})
        assert isinstance(lines, JsonResponse) and lines.status == 200, view
        factor = lines.body["factor"]
        x0, x1 = ds.part_cells(lines.body["width"] // factor, 1, 2)
        y0, y1 = ds.part_cells(lines.body["height"] // factor, 1, 2)
        named = set()
        for part in ("1,1,2", "0,1,2"):
            plate = get_downscale_sharpen("w", str(world), {**query, "view": [view],
                                                            "part": [part]}, {})
            assert isinstance(plate, FileResponse), (view, getattr(plate, "body", None))
            named.add(Path(plate.path).name)
            if part == "1,1,2":
                with Image.open(plate.path) as image:
                    assert image.size == ((x1 - x0) * factor, (y1 - y0) * factor), view
        assert len(named) == 2, view


def test_a_style_sheet_is_drawn_again_over_a_window_at_the_asked_width(tmp_path):
    """A cartographer's style over a window (world/styles.py
    ``draw_style_window``): the plate is as wide as asked or a little
    wider, lies where its lines say and has no lines of its own."""
    from PIL import Image

    from studio_routes.parsers import FileResponse, JsonResponse
    from studio_routes.world_map_reads import get_downscale_sharpen
    from tests.professionalization_world import build_professionalization_world
    from world import styles

    world = build_professionalization_world(tmp_path)
    before = {path.name for path in world.iterdir()}
    query = {"north": ["24"], "south": ["0"], "west": ["-36"], "east": ["0"],
             "scale": ["2"], "px": ["600"], "view": ["style_ink"]}
    lines = get_downscale_sharpen("w", str(world), {**query, "kind": ["geography"]}, {})
    assert isinstance(lines, JsonResponse) and lines.status == 200
    body = lines.body
    assert body["source"] == "style" and body["paths"] == [] and body["width"] >= 512
    picture = get_downscale_sharpen("w", str(world), query, {})
    assert isinstance(picture, FileResponse)
    with Image.open(picture.path) as image:
        assert image.size == (body["width"], body["height"])
    # Drawn at the asked width rounded up to a step, never a power of two
    # (styles.style_window_pixels): 600 asked is 768, not 1,024.
    assert styles.style_window_pixels(600) == 768
    plate, extent = styles.draw_style_window(str(world), "tolkien", (24.0, 0.0, -36.0, 0.0), 768)
    assert extent == body["extent"] and plate.size == (body["width"], body["height"])
    refused = get_downscale_sharpen("w", str(world), {**query, "view": ["style_nope"]}, {})
    assert isinstance(refused, JsonResponse) and refused.status == 400
    assert {path.name for path in world.iterdir()} - before <= {".map-tiles"}


def test_neighbouring_style_windows_draw_the_same_marks_where_they_overlap(tmp_path):
    """A style window's relief marks, tree tufts, soundings, roses, grain
    and vignette are placed by their place on the world, not the window,
    so two windows over the same ground draw it alike there; the sheet the
    world keeps is drawn as it was. Modern's graticule is the world's
    too, and a window draws no key of its own: each window's twelve
    meridians and pale key box were seams across the map at 4x."""
    from types import SimpleNamespace

    from tests.professionalization_world import build_professionalization_world
    from world import styles

    world = build_professionalization_world(tmp_path)
    for style in ("tolkien", "nautical", "ink", "modern"):
        # Five of the fixture's 7.5-degree cells each, three shared: drawn
        # alike, a cell the same pixels in both.
        west, west_extent = styles.draw_style_window(str(world), style, (22.5, 0.0, -37.5, 0.0), 1024)
        east, east_extent = styles.draw_style_window(str(world), style, (22.5, 0.0, -22.5, 15.0), 1024)
        a = np.asarray(west.convert("RGB"), dtype=float)
        b = np.asarray(east.convert("RGB"), dtype=float)
        per_degree = a.shape[1] / (west_extent[3] - west_extent[2])
        shift = int(round((east_extent[2] - west_extent[2]) * per_degree))
        across = int(round((west_extent[3] - east_extent[2]) * per_degree))
        rows = min(a.shape[0], b.shape[0])
        apart = np.abs(a[:rows, shift:shift + across] - b[:rows, :across]).max(axis=-1)
        assert apart.mean() < 0.5 and (apart > 24).mean() < 0.002, (style, apart.mean())
    # The lattice's points are the world's: two windows a few pixels apart
    # find the same ones where both reach.
    mask = np.ones((300, 400), dtype=bool)
    found = []
    for x0, y0 in ((0, 0), (37, 11)):
        sheet = SimpleNamespace(W=400, H=300, anchor=SimpleNamespace(x0=x0, y0=y0, world_w=4000))
        points = styles._Sheet.lattice_points(sheet, mask, 20.0, salt=1)
        found.append({(int(y) + y0, int(x) + x0) for y, x in points})
    shared = {(y, x) for y, x in found[0] if 11 <= y < 300 and 37 <= x < 400}
    assert shared and shared <= found[1]


def test_a_sheets_rivers_drawn_large_have_their_corners_cut():
    from world.styles import _cut_corners

    points, widths = _cut_corners([(0, 0), (10, 0), (10, 10)], [1.0, 2.0, 3.0])
    assert points[0] == (0.0, 0.0) and points[-1] == (10.0, 10.0)
    assert len(points) == len(widths) > 3 and (10.0, 0.0) not in points


# A World map for map-sharpen.js's create(): a tiny DOM, a host on a 360 x
# 180 world (one-degree cells) and a server whose answers the test steers.
# `look(cellPixels)` sets how large a saved cell is on screen and settles the
# map; `plates()` lists the plates on screen as [scale, row, column].
_HARNESS = r"""
const wait = ms => new Promise(done => setTimeout(done, ms));
class Element {
  constructor(tag) {
    this.tag = tag; this.children = []; this.parentNode = null; this.attributes = {};
    this.dataset = {}; this.style = {}; const names = new Set();
    this.classList = { add: n => names.add(n), remove: n => names.delete(n), contains: n => names.has(n),
      reset: text => { names.clear(); for (const n of String(text).split(/\s+/)) if (n) names.add(n); } };
  }
  get isConnected() { return Boolean(this.parentNode); }
  set className(text) { this.setAttribute('class', text); }
  setAttribute(name, value) { this.attributes[name] = String(value); if (name === 'class') this.classList.reset(value); }
  getAttribute(name) { return this.attributes[name] ?? null; }
  appendChild(child) { child.remove(); child.parentNode = this; this.children.push(child); return child; }
  insertBefore(child, before) {
    if (!before) return this.appendChild(child);
    child.remove(); child.parentNode = this; this.children.splice(this.children.indexOf(before), 0, child); return child;
  }
  after(node) { const parent = this.parentNode; const next = parent.children[parent.children.indexOf(this) + 1]; parent.insertBefore(node, next || null); }
  prepend(node) { this.insertBefore(node, this.children[0] || null); }
  remove() { if (this.parentNode) { const list = this.parentNode.children; list.splice(list.indexOf(this), 1); this.parentNode = null; } }
  querySelectorAll() { return []; }
}
const events = {};
const detail = { value: 'original' };
const doc = { createElement: tag => new Element(tag), createElementNS: (_ns, tag) => new Element(tag),
  getElementById: id => id === 'map-detail-select' ? detail : null, dispatchEvent: () => true,
  addEventListener: (event, listener) => { events[event] = listener; },
  removeEventListener: event => { delete events[event]; } };
const stage = new Element('div'); const picture = new Element('img'); stage.appendChild(picture);
const app = { mapCatalog: [{ id: 'relief', resolution: { tiles: { revision: 'r1' } } }], activeLayer: 'relief',
  mapZoom: 1, mapPresentation: {} };
let cellPixels = 0;
const server = { requests: [], fail: () => false, width: 9000 };
const win = {
  devicePixelRatio: 1, localStorage: { getItem: () => null, setItem() {} },
  setTimeout, clearTimeout, performance, AbortController, URL: { createObjectURL: () => 'blob:x', revokeObjectURL() {} },
  URLSearchParams, CustomEvent: class { constructor(type) { this.type = type; } },
  async fetch(url) {
    server.requests.push(url);
    await wait(5);
    if (server.fail(url)) return { ok: false, status: 500 };
    if (url.includes('kind=geography')) {
      // Wide plates, so a few hold the plates' budget over.
      return { ok: true, json: async () => ({ width: server.width, height: server.width, paths: [], source: 'downscale' }) };
    }
    return { ok: true, blob: async () => ({ size: 100 }) };
  },
};
const host = {
  appState: () => app, worldId: () => 'w', stage: () => stage, image: () => picture,
  currentPlate: () => ({ left: 0, top: 0, width: 360 * cellPixels, height: 180 * cellPixels }),
  plateRectOnScreen: () => ({ left: 0, top: 0, width: 360 * cellPixels, height: 180 * cellPixels }),
  // The view: 40 by 24 screen-sized degrees about (10 E, 20 N) at 30 px a cell.
  visibleBounds: () => ({ west: 10 - 600 / cellPixels, east: 10 + 600 / cellPixels,
    north: 20 + 360 / cellPixels, south: 20 - 360 / cellPixels }),
  cellPixels: () => cellPixels, simulationSize: () => ({ width: 360, height: 180 }),
  viewportRect: () => ({ left: 0, top: 0, right: 1200, bottom: 720, width: 1200, height: 720 }),
  flatMap: () => true, fits: () => true, hdBusy: () => false, syncRealDetail() {},
};
const instance = sharpen.create(doc, win, host);
const layer = () => stage.children.find(child => child.classList.contains('map-sharpen-layer'));
const plates = () => (layer()?.children || []).filter(node => !('leaving' in node.dataset))
  .map(node => [Number(node.dataset.scale), Number(node.dataset.row), Number(node.dataset.column)]);
async function look(pixels, ms = 6000) {
  cellPixels = pixels;
  app.mapZoom = pixels / 4;
  instance.sync();
  const start = Date.now();
  await wait(400);
  while (Date.now() - start < ms && !(instance.settled() && instance.status().state !== 'loading')) await wait(20);
  await wait(300);
}
"""


def _drive(script: str):
    return _run(_HARNESS + "(async () => {\n" + script + "\n})().catch(error => { console.error(error); process.exit(1); });")


@pytest.mark.skipif(NODE is None, reason="node is required for the map's policy")
def test_sharpen_parts_share_the_same_fractional_edge_at_deep_zoom():
    out = _drive("""
      instance.init();
      server.width = 1024;
      await look(176.125);
      const parts = (layer()?.children || []).filter(node => node.dataset.part && !('leaving' in node.dataset));
      const position = node => (node.style.translate || '0px 0px').split(' ').map(parseFloat);
      const tile = node => [node.dataset.scale, node.dataset.column, node.dataset.row].join(':');
      const gaps = [];
      for (const left of parts) {
        const [column, row, count] = left.dataset.part.split(',').map(Number);
        const right = parts.find(node => tile(node) === tile(left)
          && node.dataset.part === [column + 1, row, count].join(','));
        if (!right) continue;
        const width = parseFloat(left.style.width);
        const scale = parseFloat(left.style.transform.slice('scale('.length));
        gaps.push((position(right)[0] - position(left)[0] - width * scale) * app.mapZoom);
      }
      const gutter = parts.map(node => {
        const frame = node.getAttribute('viewBox').split(' ').map(Number);
        const [x, y, width, height] = frame;
        const primary = node.children.find(child => child.tag === 'image');
        const [column, row, count] = node.dataset.part.split(',').map(Number);
        const actual = (node.sharpenRasterEdges || []).map(({strip, right, bottom}) => ({
          right, bottom,
          x: (Number(strip.getAttribute('x')) + Number(strip.getAttribute('width')) - x) / width,
          y: (Number(strip.getAttribute('y')) + Number(strip.getAttribute('height')) - y) / height,
        }));
        return {primary: ['x', 'y', 'width', 'height'].map(name => Number(primary.getAttribute(name))),
          frame, east: column + 1 < count, south: row + 1 < count, actual};
      });
      process.stdout.write(JSON.stringify({ gaps, gutter,
        origins: parts.map(node => [node.style.left, node.style.top, ...position(node)]) }));
    """)
    assert out["origins"] and all(row[:2] == ["0px", "0px"] for row in out["origins"])
    assert out["gaps"] and max(map(abs, out["gaps"])) < 1e-7, out["gaps"]
    assert any(row["east"] and row["south"] for row in out["gutter"])
    for row in out["gutter"]:
        assert row["primary"] == row["frame"]
        assert len(row["actual"]) == int(row["east"]) + int(row["south"]) + int(row["east"] and row["south"])
        for strip in row["actual"]:
            assert (strip["x"] > 1 if strip["right"] else strip["x"] == pytest.approx(1))
            assert (strip["y"] > 1 if strip["bottom"] else strip["y"] == pytest.approx(1))


@pytest.mark.skipif(NODE is None, reason="node is required for the map's policy")
def test_a_view_at_rest_never_trades_its_finer_ground_for_coarser():
    """Delta V16 tester: "It almost puts the high res then defaults back to
    blurry." Zoomed a little out from a sharpened view, the finer plates on
    screen stayed until the view's own coarser ones came, then went at once
    whenever the plates held were over their budget (a Retina view and its
    ring fill it): a still view turned blurrier. They stay while in view."""
    out = _drive("""
      instance.init();
      await look(24);                       // 8x: a fine cell 3 px
      const fine = plates();
      await look(12);                       // 4x wanted; 8x on screen
      const after = plates();
      process.stdout.write(JSON.stringify({ fine, after, stats: instance.stats(),
        state: instance.status().state }));
    """)
    assert out["fine"] and {plate[0] for plate in out["fine"]} == {8}
    assert out["stats"]["cachedBytes"] > 160 * 1024 * 1024, "the budget is over, as on the tester's Retina Mac"
    # The 4x tiles came, and every 8x plate still in view is still there.
    assert any(plate[0] == 4 for plate in out["after"])
    kept = [plate for plate in out["fine"] if plate in out["after"]]
    assert kept == out["fine"], (out["fine"], out["after"])
    assert out["state"] == "sharp"


@pytest.mark.skipif(NODE is None, reason="node is required for the map's policy")
def test_a_failed_tile_is_asked_for_again_and_the_line_hears_when_it_cannot_come():
    """A tile the server could not draw was never asked for again, and the
    status said the view was sharp: the busy indicator stopped and the view
    stayed coarse with nothing said. It is asked for once more after a wait;
    a tile that fails both tries is reported as lost (the resolution line
    says part of the view could not be sharpened) and the ground already on
    screen stays."""
    out = _drive("""
      instance.init();
      server.width = 1024;
      // The first 8x tile asked for (the view's middle) fails its first try.
      const tries = new Map();
      let middle = '';
      // Every 16x tile fails, from the first fetched ahead.
      server.fail = url => {
        if (url.includes('kind=geography')) return false;
        if (url.includes('scale=16')) return true;
        if (!url.includes('scale=8')) return false;
        middle ||= url;
        if (url !== middle) return false;
        tries.set('m', (tries.get('m') || 0) + 1);
        return tries.get('m') === 1;
      };
      await look(24, 9000);
      const once = { state: instance.status(), lost: app.mapSharpenLost, tries: tries.get('m') || 0,
        failed: instance.stats().failed };
      await look(48, 12000);
      const never = { state: instance.status(), lost: app.mapSharpenLost, failed: instance.stats().failed,
        plates: plates().length };
      process.stdout.write(JSON.stringify({ once, never }));
    """)
    once, never = out["once"], out["never"]
    assert once["failed"] >= 1 and once["tries"] >= 2, once
    assert once["state"]["state"] == "sharp" and once["lost"] == 0, once
    assert never["lost"] > 0 and never["state"]["reason"] == "failed", never
    # The 8x ground stayed under the tiles that could not come.
    assert never["plates"] > 0 and never["state"]["state"] == "sharp", never


@pytest.mark.skipif(NODE is None, reason="node is required for the map's policy")
def test_native_handoff_requires_auto_and_waits_for_the_matching_camera():
    out = _drive("""
      instance.init();
      await look(24);
      const held = plates().length;
      detail.value = 'auto';
      cellPixels = 2800;
      app.mapZoom = 700;
      instance.sync();
      await wait(350);
      const pending = {status: instance.status(), plates: plates().length};
      app.mapViewportDrawing = {view: 'relief', width: 1500000};
      events['cartovox:map-native-tiles-drawn']({detail: {view: 'relief', zoom: 699}});
      const stale = plates().length;
      events['cartovox:map-native-tiles-drawn']({detail: {view: 'relief', zoom: 700}});
      const completed = {status: instance.status(), plates: plates().length};
      detail.value = 'original';
      instance.sync();
      await wait(650);
      const original = instance.status();
      instance.dispose();
      process.stdout.write(JSON.stringify({held,pending,stale,completed,original}));
    """)
    assert out["held"] > 0
    assert out["pending"]["status"]["reason"] == "native"
    assert out["pending"]["status"]["state"] == "loading"
    assert 0 < out["pending"]["plates"] == out["stale"]
    assert out["completed"]["status"]["reason"] == "native"
    assert out["completed"]["plates"] == 0
    assert out["original"]["reason"] != "native"


@pytest.mark.skipif(NODE is None, reason="node is required for the map's policy")
def test_auto_relief_uses_native_ground_before_the_regional_density_cap():
    out = _drive("""
      app.mapCatalog[0].layout = 'world-map';
      detail.value = 'auto';
      instance.init();
      cellPixels = 24;
      app.mapZoom = 6;
      instance.sync();
      await wait(360);
      const waiting = instance.status();
      const requestsWhileNative = server.requests.length;
      app.mapViewportDrawing = {view: 'relief', width: 16384};
      events['cartovox:map-native-tiles-drawn']({detail: {view: 'relief', zoom: 6}});
      const completed = instance.status();
      app.mapTilesLost = true;
      await look(24);
      const fallback = instance.status();
      instance.dispose();
      process.stdout.write(JSON.stringify({waiting, completed, fallback, requestsWhileNative}));
    """)
    assert out["waiting"]["reason"] == "native"
    assert out["waiting"]["state"] == "loading"
    assert out["requestsWhileNative"] == 0
    assert out["completed"]["state"] != "loading"
    assert out["fallback"]["state"] == "sharp"
    assert out["fallback"]["source"] == "downscale"


def test_natural_colour_sharpens_registered_coast_without_replacing_its_path(tmp_path, monkeypatch):
    from studio_routes import world_map_reads
    from studio_routes.parsers import JsonResponse
    from world import dynamic_map_controls, natural_colour, sharpen_views

    coast = {"kind": "coastline", "d": "M5,6 L19,22", "colour": "#364a39", "width": .7}
    river = {"kind": "rivers", "d": "M12,8 L19,22"}
    body = {"paths": [coast, river], "width": 400, "height": 200, "extent": [1, -1, -2, 2]}

    def read_relief(_world_id, _world_dir, query, _params, *, sharpen):
        assert sharpen and query["style"] == ["relief"]
        return JsonResponse(body)

    monkeypatch.setattr(world_map_reads, "get_downscale_image", read_relief)
    monkeypatch.setattr(dynamic_map_controls, "dynamic_map_spec", lambda *args: {})
    monkeypatch.setattr(sharpen_views, "choices", lambda *args: {"rivers": False})

    reply = world_map_reads._sharpened_land_view(
        "world", str(tmp_path), {"kind": ["geography"]}, {}, "natural_colour")
    assert reply.status == 200
    assert reply.body == {**body, "paths": [
        dict(coast, colour=natural_colour.COAST_INK, width=natural_colour.COAST_WIDTH)]}
    assert body["paths"] == [coast, river] and coast["width"] == .7


def test_a_planar_mountain_face_gets_one_light_at_every_subcell(tmp_path):
    from unittest.mock import patch
    from PIL import Image
    from world.config import PlanetConfig

    y, x = np.mgrid[:32, :32]
    z = 1000. + 30*x + 17*y
    result = dict(elevation=z, land=z>0, extent=[48, 47, 0, 1], km_per_cell=2.)
    slopes = []
    def read_light(grid, cfg, elevation, land, hydro, path, **options):
        from world.render import hillshade
        slopes.append(hillshade(grid, elevation))
        return Image.new("RGB", elevation.shape[::-1])
    with patch("world.render.render_relief", read_light):
        ds.render_window(result, str(tmp_path/"face.png"), pixels=128, relief_config=PlanetConfig())
    # Latitude changes the physical east-west slope smoothly down a column.
    # There must be no lighting ripple along a row of this mountain face.
    assert np.ptp(slopes[0][12:-12, 12:-12], axis=1).max() < 1e-5


def test_graphical_mountain_curvature_leaves_a_contiguous_footprint():
    from world.render import _curvature
    from world.sphere import Grid

    height = np.zeros((17, 17), dtype=np.float32)
    height[8, 8] = 100
    grid = Grid(17, 17, 6371, drawing=True)
    grid.terrain_slopes = (height * 0, height * 0)
    for reach in (1, 3):
        ink = _curvature(grid, height, reach)
        assert ink[8, 8] > 0
        assert ink[7, 7] < 0
        assert ink[8, 7] < 0
        np.testing.assert_allclose(ink.sum(), 0, atol=1e-4)


def test_four_pixel_ridges_have_even_curvature_at_each_bearing():
    from world.render import _curvature
    from world.sphere import Grid

    y, x = np.mgrid[:96, :96]
    grid = Grid(96, 96, 6371, drawing=True)
    grid.terrain_slopes = (np.zeros_like(x), np.zeros_like(y))
    inside = np.s_[8:-8, 8:-8]
    for reach in (1, 3):
        powers = []
        for angle in np.deg2rad([0, 45, 90, 135]):
            phase = (x * np.cos(angle) + y * np.sin(angle)) * np.pi / 2
            ridge = np.cos(phase)
            ink = _curvature(grid, ridge, reach)
            powers.append(np.mean(ink[inside]**2) / np.mean(ridge[inside]**2))
        assert max(powers) / min(powers) < 1.05


def test_the_sharpen_switch_says_it_waits_for_a_chosen_map_detail_level():
    """Under Map detail Auto, Physical relief draws its own tiles and the
    switch did nothing at deep zoom while its hint promised finer ground
    (QA116S turn 2). Its hint names the condition, in every language."""
    import json
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    html = (root / "web" / "index.html").read_text(encoding="utf-8")
    label = re.search(r'<label class="[^"]*map-sharpen-control"[^>]*title="([^"]+)"', html)
    assert label, "the Sharpen as I zoom label carries its hint"
    hint = label.group(1)
    assert "chosen level" in hint and "on Auto" in hint
    for code in ("de", "fr", "es", "pt", "pl"):
        said = json.loads((root / "web" / "locales" / f"{code}.json").read_text(encoding="utf-8"))
        said = said.get("messages", said)
        assert hint in said and "Auto" in said[hint] and "2x" in said[hint], code


@pytest.mark.skipif(NODE is None, reason="node is required for the map's policy")
def test_a_towns_name_is_never_set_through_another_towns_mark():
    """World sweep 2026-12-11: "Rhosamro h", "Mara●ta's Rest" -- a town's
    name drawn across another town's dot reads as a broken, doubled word.
    The name gives way to every mark but its own; marks always stand."""
    out = _run("""
        const marks = [[100, 100, 106, 106], [140, 98, 148, 106]];
        const entries = [
          { id: 'crossing', boxes: [[110, 96, 190, 108]], own: 0 },
          { id: 'clear', boxes: [[152, 96, 210, 108]], own: 1 },
          { id: 'by its own', boxes: [[96, 96, 112, 108]], own: 0 },
        ];
        process.stdout.write(JSON.stringify(sharpen.clearOfMarks(entries, marks).map(e => e.id)));
    """)
    assert out == ["clear", "by its own"]
