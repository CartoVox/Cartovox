"""Seamless zoom on continent and region maps (web/continent-maps.js,
world/continent_views.py): ground past the cells drawn at the pixels and
agreeing across tiles and levels, class edges off the cells' sides, a level
for Retina screens at the deepest zoom, and the viewer's tile policy (what
stands in for a tile still coming, tiles meeting edge to edge, which built
continent the World map hands its zoom to)."""

import json
from pathlib import Path
import shutil
import subprocess
import textwrap
from types import SimpleNamespace

import numpy as np
import pytest

from world import continent_views as cv
from world import region_views as rv

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


def _ridge(n=48, seed=3):
    """Signed heights: a ridge across a plain, a sea in one corner."""
    rng = np.random.default_rng(seed)
    rows, cols = np.indices((n, n), dtype=float)
    z = 1800.0 * np.exp(-((rows - cols * 0.6 - 10) / 6.0) ** 2) + 40.0 * rng.standard_normal((n, n)) + 300.0
    z[(rows - n) ** 2 + cols ** 2 < (n * 0.4) ** 2] = -800.0
    return cv.signed_height(z, z > 0)


def test_ground_past_the_cells_is_shaded_at_the_pixels_and_agrees_across_tiles():
    signed = _ridge()
    scale = 16.0
    rows = 20 + (np.arange(128) + 0.5) / scale
    left = 10 + (np.arange(128) + 0.5) / scale
    right = left + 128 / scale
    whole = cv.refined_shade(signed, rows, np.concatenate([left, right]), scale, 6.65)
    a = cv.refined_shade(signed, rows, left, scale, 6.65)
    b = cv.refined_shade(signed, rows, right, scale, 6.65)
    # Two neighbouring tiles are the one picture cut in two: no seam.
    assert np.allclose(np.hstack([a, b]), whole, atol=1e-5)
    # Sampling the cells' own shading between their centres is a blur at
    # 16 pixels a cell; worked out at the pixels, the ground has slopes
    # finer than a cell.
    blur = cv.sample(cv.hill_shade(signed, 6.65), rows, left)
    fine = np.abs(np.diff(a, axis=1)).mean()
    soft = np.abs(np.diff(blur, axis=1)).mean()
    assert fine > 1.5 * soft
    # Near out, the cells' own shading is drawn as before.
    assert cv.refined_shade(signed, rows, left, cv.REFINE_FROM / 2, 6.65) is None


def _ridge_across_the_light(n=48, seed=3):
    """``_ridge`` turned to run across the map's north-west light
    (world/relief_light.py), so its flanks, not only the plain's
    roughness, carry the shading both levels draw."""
    rng = np.random.default_rng(seed)
    rows, cols = np.indices((n, n), dtype=float)
    z = 1800.0 * np.exp(-((rows + cols * 0.6 - 34) / 6.0) ** 2) + 40.0 * rng.standard_normal((n, n)) + 300.0
    z[(rows - n) ** 2 + cols ** 2 < (n * 0.4) ** 2] = -800.0
    return cv.signed_height(z, z > 0)


def test_a_deeper_level_keeps_the_ground_the_level_above_drew():
    signed = _ridge_across_the_light()
    coarse_scale, fine_scale = 8.0, 16.0
    coarse = cv.refined_shade(signed, 20 + (np.arange(64) + 0.5) / coarse_scale,
                              10 + (np.arange(64) + 0.5) / coarse_scale, coarse_scale, 6.65)
    fine = cv.refined_shade(signed, 20 + (np.arange(128) + 0.5) / fine_scale,
                            10 + (np.arange(128) + 0.5) / fine_scale, fine_scale, 6.65)
    # Averaged back to the coarser pixels, the finer level is the same
    # ground: the waves both draw are the same waves.
    down = fine.reshape(64, 2, 64, 2).mean(axis=(1, 3))
    assert np.corrcoef(down.ravel(), coarse.ravel())[0, 1] > 0.9


def test_the_coast_follows_the_ground_past_the_cells_and_every_centre_keeps_its_side():
    signed = _ridge()
    # A one-cell island and a one-cell inlet.
    signed[40, 6] = 3.0
    signed[30, 30] = -2.0
    scale = 8.0
    # Pixels on every cell's centre among them.
    at = np.arange(47 * 8 + 1) / scale
    shade, carried, coast, read = cv.refined_relief(signed, at, at, scale, 6.65)
    assert shade.shape == carried.shape == coast.shape == read[0].shape == (len(at), len(at))
    # Every cell's centre keeps its side, the one-cell island and inlet too.
    centres = np.searchsorted(at, np.arange(48))
    assert np.array_equal(coast[np.ix_(centres, centres)] > 0, signed > 0)
    # Between the centres the coast leaves the cells' own line: the land
    # drawn differs from the cells read between their centres along the
    # shore, by a fraction of a cell.
    linear = cv.sample(signed, at, at) > 0
    moved = (coast > 0) != linear
    assert 0.0005 < moved.mean() < 0.05
    # The heights a view colours by keep to the same coast.
    height = cv.sample(signed, at, at)
    assert np.array_equal(cv.carried_height(height, carried, coast > 0) > 0, coast > 0)
    # Two halves read apart are the one coast: no seam between tiles.
    half = len(at) // 2
    left = cv.refined_relief(signed, at, at[:half], scale, 6.65)[2]
    right = cv.refined_relief(signed, at, at[half:], scale, 6.65)[2]
    assert np.allclose(np.hstack([left, right]), coast, atol=1e-3)
    # A lake's shore wanders as the coast does and keeps its centres.
    lake = np.where(np.hypot(*np.indices((48, 48)) - 24.0) < 5, 0.6, -0.6).astype(np.float32)
    shore = cv.refined_lake(lake, read)
    assert np.array_equal(shore[np.ix_(centres, centres)] > 0, lake > 0)
    assert ((shore > 0) != (cv.sample(lake, at, at) > 0)).any()
    # Nearer out, the cells' own coast.
    assert cv.refined_relief(signed, at, at, cv.REFINE_FROM / 2, 6.65) is None


def test_continent_coast_keeps_drawn_ground_separate_from_relief(monkeypatch):
    rr, cc = np.indices((19, 23))
    land = cc > 8 + rr // 3
    land[0, -1] = False
    elevation = np.where(land, 2.0, -1200.0).astype(np.float32)
    saved = {"elevation": elevation, "land": land}

    def arrays(world, number, names, rev):
        return {name: saved[name] if name in saved else cv._derive(world, number, rev, name)
                for name in names}

    monkeypatch.setattr(cv, "arrays", arrays)
    monkeypatch.setattr(cv, "_frame", lambda *_: SimpleNamespace(cell_km=2.0))
    signed = cv._derive("synthetic", 1, "revision", "_signed")
    raw = cv._derive("synthetic", 1, "revision", "_relief_height")
    assert np.array_equal(signed > 0, land)
    assert np.array_equal(raw, elevation)
    assert np.array_equal(cv._derive("synthetic", 1, "revision", "_shade"),
                          cv.hill_shade(elevation, 2.0))
    assert np.array_equal(signed[:, 0], elevation[:, 0])
    assert np.array_equal(signed[-1, -3:], elevation[-1, -3:])

    samples = np.arange(4 * 17) / 4
    shown = cv.sample(signed, samples, samples) > 0
    raw_mask = cv.sample(raw, samples, samples) > 0
    assert (shown != raw_mask).any()


def test_finer_continent_colour_and_coast_share_a_seam_free_four_pixel_ground(monkeypatch):
    from world import continent_detail

    rr, cc = np.indices((22, 26))
    land = cc > 8 + rr // 3
    lake = land & ((rr - 12) ** 2 + (cc - 17) ** 2 <= 5)
    elevation = np.where(land, 12.0, -1800.0).astype(np.float32)
    fields = {"elevation": elevation, "land": land, "lake": lake}
    grid = SimpleNamespace(h=22, w=26, cell_km=2.0, radius_km=6371.0)
    fine = {"per": 2, "step": SimpleNamespace(frame=grid)}

    def read(_row, box, names):
        r0, r1, c0, c1 = box
        return ({name: fields[name][r0:r1, c0:c1] for name in names if name in fields},
                np.ones((r1 - r0, c1 - c0), dtype=bool))

    monkeypatch.setattr(continent_detail, "read", read)
    monkeypatch.setattr(cv, "arrays", lambda _w, _n, names, _rev:
                        {name: fields[name][::2, ::2] for name in names if name in fields})

    scale = 8.0  # Eight pixels per base cell, four per fitted finer cell.
    fine_rows, fine_cols = np.arange(65) / 4, np.arange(89) / 4
    rows, cols = (fine_rows + 0.5) / 2 - 0.5, (fine_cols + 0.5) / 2 - 0.5

    def ground(columns):
        return cv.finer_ground("synthetic", 1, "revision", fine, rows, columns, scale)

    whole = ground(cols)
    left, right = ground(cols[:45]), ground(cols[45:])
    assert np.allclose(np.hstack([left["signed"], right["signed"]]), whole["signed"],
                       atol=1e-5)
    assert np.array_equal(np.hstack([left["lake"], right["lake"]]), whole["lake"])
    assert np.array_equal(whole["land"][::4, ::4], land[:17, :23])
    assert np.array_equal(whole["lake"][::4, ::4], lake[:17, :23])
    assert np.array_equal(whole["elevation"] > 0, whole["land"])
    traced = cv.traced_coast_height(elevation, land)
    assert (whole["land"] != (cv.sample(traced, fine_rows, fine_cols) > 0)).any()

    drawn = ("elevation", "_signed", "_shade", "_lake_sign")
    colour = cv.finer_sampled("synthetic", 1, "revision", fine, "relief",
                              None, False, drawn, rows, cols, scale)
    assert np.array_equal(colour["_signed"], whole["signed"])
    assert np.array_equal(colour["_shade"], whole["shade"])
    assert np.array_equal(colour["_lake_sign"] > 0, whole["lake"])


def test_a_spit_a_tenth_of_a_cell_wide_stays_one_piece_past_the_cells():
    import contourpy
    # Low land one cell wide between a shallow and a deep sea: the cells'
    # own line draws it a sliver; past the cells it bends but stays one
    # strip rather than a string of specks.
    signed = np.full((24, 24), -400.0, dtype=np.float32)
    signed[:, :8] = -2.0
    signed[3:21, 8] = 1.0
    scale = 32.0
    at = np.arange(23 * 32 + 1) / scale
    coast = cv.refined_relief(signed, at, at, scale, 6.65)[2]
    pieces = contourpy.contour_generator(z=coast).lines(0.0)
    assert (coast > 0).any() and len(pieces) == 1


def test_class_edges_leave_the_cells_sides_and_every_centre_keeps_its_class():
    rng = np.random.default_rng(5)
    field = rng.integers(0, 4, size=(12, 12)).astype(np.int16)
    px = 16.0
    at = (np.arange(int(12 * px)) + 0.5) / px - 0.5
    drawn = cv.sample_classes(field, at, at, px)
    centres = np.searchsorted(at, np.arange(12))
    assert np.array_equal(drawn[np.ix_(centres, centres)], field)
    # A straight run of class change along a cell side was the staircase;
    # the wander takes most of the edge off the cells' sides.
    across = drawn[:, 1:] != drawn[:, :-1]
    side = np.floor(at[1:] + 0.5) != np.floor(at[:-1] + 0.5)
    assert across[:, side].sum() < 0.5 * across.sum()
    # The same pixels read in two halves agree.
    half = len(at) // 2
    assert np.array_equal(np.hstack([cv.sample_classes(field, at, at[:half], px),
                                     cv.sample_classes(field, at, at[half:], px)]), drawn)
    # Read from a window of the field, told where the pixels are on the
    # whole of it, the edges wander as they do on the whole.
    inner = (at > 3.2) & (at < 10.5)
    window = cv.sample_classes(field[2:, 2:], at[inner] - 2, at[inner] - 2, px,
                               at=(at[inner], at[inner]))
    assert np.array_equal(window, drawn[np.ix_(inner, inner)])


def test_a_retina_level_is_offered_past_the_deepest_zoom():
    for module in (cv, rv):
        levels = module.pyramid(1000, 800)
        assert levels["screen_levels"] == 1
        deepest = levels["max_level"] + levels["screen_levels"]
        window = module.tile_window(1000, 800, deepest, 0, 0)
        assert window["scale"] == pytest.approx(levels["base_pixels_per_cell"] * 2 ** deepest)
        with pytest.raises(ValueError):
            module.tile_window(1000, 800, deepest + 1, 0, 0)


def _run(source: str):
    module = (ROOT / "web" / "continent-maps.js").as_posix()
    laea = (ROOT / "web" / "map-projection-laea.js").as_posix()
    result = subprocess.run(
        [NODE, "-e", textwrap.dedent(f"""
            const viewer = require({json.dumps(module)});
            const laea = require({json.dumps(laea)});
            {source}
        """)],
        capture_output=True, text=True, timeout=60,
    )
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(NODE is None, reason="node is required for the viewer's policy")
def test_the_viewer_asks_for_screen_pixels_and_draws_a_stand_in_from_the_nearest_coarser_tile():
    result = _run("""
        const info = { tile_size: 512, base_pixels_per_cell: 0.5, max_level: 5, screen_levels: 1 };
        const deepest = info.base_pixels_per_cell * 2 ** info.max_level;
        const out = {
          // At the deepest zoom, one CSS pixel to a device pixel: the deepest
          // level; two: the Retina level past it; never past that.
          dpr1: viewer.levelFor(info, deepest, 1),
          dpr2: viewer.levelFor(info, deepest, 2),
          dpr3: viewer.levelFor(info, deepest, 3),
        };
        // Tile (level 4, 13, 6) under a held level-2 tile: its part is a
        // quarter of that tile's side, the second column and third row.
        const held = new Set(['2|3|1']);
        out.part = viewer.coarserPart(512, { level: 4, x: 13, y: 6 }, (l, x, y) => held.has(`${l}|${x}|${y}`));
        out.none = viewer.coarserPart(512, { level: 4, x: 13, y: 6 }, () => false);
        // Neighbouring tiles share their edges in whole device pixels.
        const camera = { cx: 103.37, cy: 77.11, scale: 3.731 };
        const span = 512 / (0.5 * 2 ** 4);
        let gaps = 0;
        for (let x = 0; x < 8; x++) {
          const a = viewer.tileRect({ cellX: x * span, cellY: 0, span }, camera, 1440, 900, 2);
          const b = viewer.tileRect({ cellX: (x + 1) * span, cellY: 0, span }, camera, 1440, 900, 2);
          if (a.x + a.w !== b.x || !Number.isInteger(a.x)) gaps += 1;
        }
        out.gaps = gaps;
        const order = viewer.byCentre([{ cellX: 0, cellY: 0, span: 10 }, { cellX: 50, cellY: 50, span: 10 }], 52, 52);
        out.first = order[0].cellX;
        console.log(JSON.stringify(out));
    """)
    assert (result["dpr1"], result["dpr2"], result["dpr3"]) == (5, 6, 6)
    assert result["part"] == {"level": 2, "x": 3, "y": 1, "sx": 128, "sy": 256, "size": 128}
    assert result["none"] is None
    assert result["gaps"] == 0
    assert result["first"] == 50


@pytest.mark.skipif(NODE is None, reason="node is required for the viewer's policy")
def test_the_world_map_hands_its_zoom_to_the_built_continent_under_its_middle():
    result = _run("""
        const frame = (lat0, lon0, km) => ({ lat0, lon0, radius_km: 6371, x_min_km: -km / 2, y_max_km: km / 2,
          width_km: km, height_km: km });
        const rows = [
          { number: 1, status: 'generated', frame: frame(10, 20, 6000) },
          { number: 2, status: 'generated', frame: frame(12, 22, 1500) },
          { number: 3, status: 'not_generated', frame: frame(10, 20, 500) },
        ];
        console.log(JSON.stringify({
          inner: viewer.continentAt(rows, 12, 22, laea)?.number ?? null,
          outer: viewer.continentAt(rows, 0, 10, laea)?.number ?? null,
          none: viewer.continentAt(rows, -60, 150, laea)?.number ?? null,
        }));
    """)
    # The smallest built frame holding the point; an unbuilt one never.
    assert result == {"inner": 2, "outer": 1, "none": None}


def test_the_hand_off_lays_the_map_into_the_world_maps_projection():
    """The continent's view taken to the World map's equirectangular sheet
    far from the equator: a mesh of cells about 120 px wide, exact at its
    grid points, leaves no point of a full-screen view (checked on a grid
    four times as fine) more than 3 px from its place there, where the map
    laid unwarped shifted by over 100 px (and a fitted projective map left
    25-34 px); each triangle's affine map takes its corners exactly."""
    result = _run("""
        // A continent at 55 S seen at 40 px a World cell (0.5 degree cells):
        // equal-area about its middle to the sheet's degrees.
        const width = 1440, height = 900;
        const lat0 = -55 * Math.PI / 180;
        const px = 80;  // screen pixels a degree on the sheet
        const toSheet = (x, y) => {
          const e = (x - width / 2) / px * 111.2 * Math.cos(lat0), n = -(y - height / 2) / px * 111.2;
          const rho = Math.hypot(e, n) / 6371, c = 2 * Math.asin(rho / 2);
          const lat = rho ? Math.asin(Math.cos(c) * Math.sin(lat0) + n / 6371 / rho * Math.sin(c) * Math.cos(lat0)) : lat0;
          const lon = rho ? Math.atan2(e / 6371 * Math.sin(c), rho * Math.cos(lat0) * Math.cos(c) - n / 6371 * Math.sin(lat0) * Math.sin(c)) : 0;
          return [width / 2 + lon * 180 / Math.PI * px, height / 2 - (lat - lat0) * 180 / Math.PI * px];
        };
        const mesh = viewer.warpMesh(width, height, Math.ceil(width / 120), Math.ceil(height / 120), toSheet);
        let left = 0, shift = 0;
        for (let j = 0; j <= mesh.rows * 4; j += 1) for (let i = 0; i <= mesh.cols * 4; i += 1) {
          const x = width * i / (mesh.cols * 4), y = height * j / (mesh.rows * 4);
          const [X, Y] = viewer.meshAt(mesh, x, y);
          const [tx, ty] = toSheet(x, y);
          left = Math.max(left, Math.hypot(X - tx, Y - ty));
          shift = Math.max(shift, Math.hypot(x - tx, y - ty));
        }
        // Each triangle's affine map, at half strength, takes its corners
        // to theirs; and none of the mesh is lost.
        let corner = 0;
        const triangles = viewer.meshTriangles(mesh, 0.5);
        for (const [s0, s1, s2, d0, d1, d2] of triangles) {
          const m = viewer.meshAffine(s0, s1, s2, d0, d1, d2);
          [[s0, d0], [s1, d1], [s2, d2]].forEach(([s, d]) => {
            corner = Math.max(corner, Math.hypot(m[0] * s[0] + m[2] * s[1] + m[4] - d[0], m[1] * s[0] + m[3] * s[1] + m[5] - d[1]));
          });
        }
        const none = viewer.warpMesh(width, height, 4, 4, (x, y) => (x > 1000 ? null : [x, y]));
        console.log(JSON.stringify({ left, shift, corner, triangles: triangles.length, cells: mesh.cols * mesh.rows,
          none }));
    """)
    assert result["shift"] > 100
    assert result["left"] <= 3
    assert result["corner"] < 1e-6
    assert result["triangles"] == 2 * result["cells"]
    assert result["none"] is None


@pytest.mark.skipif(NODE is None, reason="node is required for the viewer's policy")
def test_a_held_name_keeps_its_screen_pixels_and_its_place_while_the_map_zooms():
    """While the map moves its names are lettered once and set down each
    frame: unmoved, a name covers the device pixels it was lettered on;
    zoomed, it follows the ground under its anchor at its own size, and
    shrinks only below the zoom it was set at, as at rest."""
    result = _run("""
        const ratio = 2, width = 1440, height = 900;
        const laid = { cx: 500, cy: 400, scale: 8 };
        const box = [700.3, 410.6, 812.9, 431.2];
        const anchor = [702.1, 420.4];
        const packed = viewer.packStamps([box, [0, 0, 1500, 20], [10, 10, 30, 30]], ratio, 2048);
        const item = { ...packed.items[0], ax: anchor[0] * ratio, ay: anchor[1] * ratio, ppc: 4, shrink: 1,
          fx: laid.cx + (anchor[0] - width / 2) / laid.scale, fy: laid.cy + (anchor[1] - height / 2) / laid.scale };
        const still = viewer.stampRect(item, laid, width, height, ratio);
        // Zoomed in 1.3x about the view's middle: the anchor's ground point
        // is now 1.3x as far from the middle.
        const zoomed = { cx: laid.cx, cy: laid.cy, scale: laid.scale * 1.3 };
        const moved = viewer.stampRect(item, zoomed, width, height, ratio);
        const ax = ((item.fx - zoomed.cx) * zoomed.scale + width / 2) * ratio;
        const ay = ((item.fy - zoomed.cy) * zoomed.scale + height / 2) * ratio;
        // Zoomed out below the zoom the name was set at (4 px a cell): it
        // shrinks with the map, as the names are drawn at rest.
        const below = viewer.stampRect(item, { ...laid, scale: 2 }, width, height, ratio);
        console.log(JSON.stringify({ item: packed.items[0], second: packed.items[1], third: packed.items[2],
          still, moved, offset: [moved.x - ax, moved.y - ay], laidOffset: [item.ox - item.ax, item.oy - item.ay],
          below }));
    """)
    item = result["item"]
    assert (item["ox"], item["oy"]) == (1400, 821)
    assert (item["w"], item["h"]) == (226, 42)
    # Packed in rows: one too wide for what is left of a row starts the next.
    assert (result["second"]["sx"], result["second"]["sy"]) == (0, 42)
    assert (result["third"]["sx"], result["third"]["sy"]) == (0, 82)
    assert result["still"] == {"x": 1400, "y": 821, "w": 226, "h": 42, "s": 1}
    moved = result["moved"]
    assert (moved["w"], moved["h"], moved["s"]) == (226, 42, 1)
    assert all(abs(a - b) <= 0.5 for a, b in zip(result["offset"], result["laidOffset"]))
    assert result["below"]["s"] == pytest.approx(0.5)
    assert result["below"]["w"] == pytest.approx(113)


def test_a_map_opened_from_another_keeps_the_view_open_on_it():
    # Opening a continent from another continent or region map (its
    # breadcrumb, a card, a saved view) kept the World map's view, not the
    # one open: from Soils on one continent the next opened on Relief. The
    # open map's view is kept where the new map draws it; the World map's
    # hand-off zoom still takes the World map's.
    source = (ROOT / "web" / "continent-maps.js").read_text(encoding="utf-8")
    body = source[source.index("async function openSubject("):]
    body = body[:body.index("open = {")]
    assert "const kept = open && !subject.handoff && body.views?.some(row => row.id === open.view)" in body
    assert "const catalogue = kept || continentViewFor(subject.view || appState().activeLayer, body);" in body
