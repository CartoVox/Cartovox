"""FK-3: finer detail for mountains and foothills, and seams that fade.

A Mountains and foothills build covers a continent's ranges, their
foothills and the piedmont below them, spines first, never the open sea;
at Finest it is ringed with Fine so the cells widen 2x at each seam. A
built level fades into the level below over ~120 km inside its edge, on a
wandering contour, and every reader (the viewer's views, the exports, the
rivers, the inspector) reads the same blend."""

from types import SimpleNamespace

import numpy as np
import pytest

from world import continent_detail as cd
from world import continent_views as cv

from test_continent_detail import standard, world  # noqa: F401  (fixtures)


# ---------------------------------------------------------------------------
# The fade's weights
# ---------------------------------------------------------------------------

def test_the_fade_rises_over_its_width_inside_the_built_tiles_and_only_there():
    shape = (60, 90)
    cores = [[0, 60, 0, 45]]          # the west half, to the frame's edge
    weight = cd.feather(shape, cores, cell_km=5.0, seed=3)
    assert weight.shape == shape and weight.dtype == np.float32
    # Nothing shows off the tiles; deep inside, all of it.
    assert np.all(weight[:, 45:] == 0.0)
    width = cd.FEATHER_KM / 5.0
    assert np.all(weight[:, :45 - int(width) - 2] == 1.0)
    # The frame's own edges are no seam: the west edge is whole.
    assert np.all(weight[:, 0] == 1.0)
    # The contour wanders, but only by its share of the ramp.
    distance = 45 - np.arange(45) - 0.5
    ramp = np.clip((distance - 0.5) / width, 0, 1)
    off = np.abs(weight[:, :45] - ramp[None, :])
    assert off.max() <= cd.FEATHER_WANDER + 1e-6 and off.max() > 0.02
    # No step anywhere: neighbouring cells differ by little more than the ramp's slope.
    assert np.abs(np.diff(weight, axis=1)).max() < 1.0 / width + 2 * cd.FEATHER_WANDER / width + 0.05
    # The same build fades the same way every time.
    assert np.array_equal(weight, cd.feather(shape, cores, cell_km=5.0, seed=3))


def test_a_level_built_everywhere_or_nowhere_has_no_fade():
    assert cd.feather((20, 30), [[0, 20, 0, 30]], cell_km=5.0) is None
    assert cd.feather((20, 30), [], cell_km=5.0) is None


def test_a_small_build_still_reaches_its_own_detail_in_its_middle():
    weight = cd.feather((80, 80), [[30, 50, 30, 50]], cell_km=2.0, seed=1)
    assert weight[40, 40] == 1.0 and weight[29, 40] == 0.0


# ---------------------------------------------------------------------------
# The blend every reader shares, on synthetic levels
# ---------------------------------------------------------------------------

STD = 40


def _levels(monkeypatch, *, fine_cols=STD, finest_cols=None, shore=False):
    """Standard 40 x 40 at 10 km; Fine (2x) built on the west ``fine_cols``
    Standard columns, Finest (4x) on the west ``finest_cols``. Standard's
    height rises east; Fine stands 100 m above it, Finest 300 m; the coast
    runs north to south at Standard column 30 on Standard, 28 on the finer
    levels."""
    _yy, xx = np.mgrid[0:STD, 0:STD].astype(np.float32)

    def ground(sx, lift, coast):
        # With ``shore``, ground sloping 10 m a Standard cell down to the
        # sea at column ``coast``; else a rise east, the coast at ``coast``.
        if shore:
            return ((coast - 0.5 - sx) * 10.0).astype(np.float32), sx < coast - 0.5
        return (sx * 10.0 - 50.0 + lift).astype(np.float32), sx < coast

    elevation, land = ground(xx, 0.0, 30)
    standard = {"elevation": elevation, "land": land,
                "biome_id": np.full((STD, STD), 3, np.int16)}

    def level(per, lift, cols):
        n = STD * per
        _r, c = np.mgrid[0:n, 0:n].astype(np.float32)
        sx = (c + 0.5) / per - 0.5
        elevation, land = ground(sx, lift, 28)
        return {"per": per, "cols": cols,
                "fields": {"elevation": elevation, "land": land,
                           "biome_id": np.full((n, n), 7, np.int16)}}

    built = {"fine": level(2, 100.0, fine_cols)}
    if finest_cols:
        built["finest"] = level(4, 300.0, finest_cols)
    rows = []
    for name, spec in built.items():
        cores = [[0, STD, 0, spec["cols"]]]
        rows.append({"level": name, "per": spec["per"],
                     "step": SimpleNamespace(frame=SimpleNamespace(h=STD * spec["per"],
                                                                   w=STD * spec["per"])),
                     "cores": cores, "spec": spec,
                     "feather": cd.feather((STD, STD), cores, cell_km=10.0, seed=5)})
    detail = {"levels": rows}

    def read(row, bounds, names):
        spec = row["spec"]
        r0, r1, c0, c1 = bounds
        known = np.zeros((r1 - r0, c1 - c0), bool)
        known[:, :max(0, min(c1, spec["cols"] * spec["per"]) - c0)] = True
        out = {name: spec["fields"][name][r0:r1, c0:c1] for name in names
               if name in spec["fields"]}
        return out, known

    monkeypatch.setattr(cd, "read", read)
    monkeypatch.setattr(cv, "arrays", lambda _w, _n, names, _rev=None: {
        name: standard[name] for name in names if name in standard})
    return detail, standard


def test_a_level_built_everywhere_reads_its_own_cells_to_the_bit(monkeypatch):
    detail, _standard = _levels(monkeypatch, fine_cols=STD)
    row = detail["levels"][0]
    assert row["feather"] is None
    got = cd.feathered("w", 1, detail, row, (0, 80, 0, 80), ("elevation", "land", "biome_id"))
    spec = row["spec"]["fields"]
    for name in ("elevation", "land", "biome_id"):
        assert np.array_equal(got[name], spec[name]) and got[name].dtype == spec[name].dtype


def test_the_seam_fades_and_the_coast_follows_the_blended_height(monkeypatch):
    detail, standard = _levels(monkeypatch, fine_cols=20)
    row = detail["levels"][0]
    got = cd.feathered("w", 1, detail, row, (0, 80, 0, 80), ("elevation", "land", "biome_id"))
    spec = row["spec"]["fields"]
    sx = (np.arange(80) + 0.5) / 2 - 0.5
    lift = got["elevation"] - (sx * 10.0 - 50.0)[None, :]
    # Deep in the built tiles Fine's own 100 m; off them Standard's; between,
    # no step a Fine cell wide worth more than a share of it.
    assert np.allclose(lift[:, :8], 100.0, atol=1e-3)
    assert np.allclose(lift[:, 40:-1], 0.0, atol=1e-3)   # (the last column: the edge clamp)
    assert np.abs(np.diff(lift, axis=1)).max() < 25.0
    # Classes take the side that shows more.
    weight = cv.sample(row["feather"], (np.arange(80) + 0.5) / 2 - 0.5,
                       (np.arange(80) + 0.5) / 2 - 0.5)
    assert np.array_equal(got["biome_id"] == 7, weight >= 0.5)
    assert got["elevation"].dtype == spec["elevation"].dtype


def test_the_coast_curves_between_the_two_shores(monkeypatch):
    # Fine's coast (Standard column 28) inside a fade that reaches Standard's (30).
    detail, _standard = _levels(monkeypatch, fine_cols=36, shore=True)
    row = detail["levels"][0]
    got = cd.feathered("w", 1, detail, row, (0, 80, 0, 80), ("elevation", "land"))
    shore = got["land"].sum(axis=1) / 2.0           # Standard columns of land per row
    assert np.all(shore >= 27.5 - 1e-6) and np.all(shore <= 29.5 + 1e-6)
    assert np.ptp(shore) > 0.0                       # it wanders with the fade
    # Land is where the blended signed height stands above the datum.
    assert np.array_equal(got["land"], got["elevation"] > 0.0)


def test_finest_fades_into_fine_where_fine_is_built(monkeypatch):
    detail, standard = _levels(monkeypatch, fine_cols=STD, finest_cols=10)
    finest = detail["levels"][1]
    got = cd.feathered("w", 1, detail, finest, (0, 160, 0, 160), ("elevation",))
    sx = (np.arange(160) + 0.5) / 4 - 0.5
    lift = got["elevation"] - (sx * 10.0 - 50.0)[None, :]
    assert np.allclose(lift[:, :8], 300.0, atol=1e-3)
    # Past Finest's tiles the cells are Fine's (100 m), never Standard's.
    assert np.allclose(lift[:, 60:-2], 100.0, atol=1e-3)


# ---------------------------------------------------------------------------
# Which tiles a Mountains and foothills build takes
# ---------------------------------------------------------------------------

def _tiles(size, per=1):
    out = []
    for r in range(0, 4 * size, size):
        for c in range(0, 4 * size, size):
            out.append({"id": f"t{r // size}{c // size}",
                        "core": [r * per, (r + size) * per, c * per, (c + size) * per]})
    return SimpleNamespace(tiles=out)


def _ranges(spine_box, sea_cols=None, size=40):
    land = np.ones((size, size), bool)
    if sea_cols is not None:
        land[:, sea_cols:] = False
    spine = np.zeros_like(land)
    r0, r1, c0, c1 = spine_box
    spine[r0:r1, c0:c1] = True
    spine &= land
    import cv2
    distance = (cv2.distanceTransform((~spine).astype(np.uint8), cv2.DIST_L2, 5) * 10.0
                if spine.any() else np.full(spine.shape, np.inf, np.float32))
    height = np.where(spine, 2500.0, 200.0).astype(np.float32)
    return {"spine": spine, "foothill": spine.copy(), "land": land, "height": height,
            "distance_km": distance}


def test_the_ranges_come_first_then_the_piedmont_then_the_ring_and_never_the_sea():
    sf = _tiles(10)
    ranges = _ranges((10, 20, 10, 20), sea_cols=30)
    picked = cd.mountain_tiles("w", 1, sf, 1, ranges=ranges)
    assert picked[0] == "t11"                         # the spine's own tile
    assert "t33" not in picked and "t03" not in picked  # open sea
    # Within 120 km (12 cells) of the spine: the piedmont round it.
    assert {"t01", "t10", "t12", "t21"} <= set(picked)
    # Far plain beyond the apron and the ring is left at Standard.
    far = _ranges((0, 4, 0, 4), sea_cols=None)
    assert "t33" not in cd.mountain_tiles("w", 1, sf, 1, ranges=far)


def test_a_continent_without_ranges_has_nothing_to_build():
    sf = _tiles(10)
    flat = _ranges((0, 0, 0, 0))
    assert cd.mountain_tiles("w", 1, sf, 1, ranges=flat) == []


def test_finest_ranges_are_ringed_by_a_fine_collar(monkeypatch):
    fine, finest = _tiles(10, per=2), _tiles(10, per=4)
    steps = [SimpleNamespace(units=4), SimpleNamespace(units=2, tiles=fine.tiles),
             SimpleNamespace(units=1, tiles=finest.tiles)]
    monkeypatch.setattr(cd, "read_record", lambda _w, _n: {"budget_bytes": 10 ** 12})
    monkeypatch.setattr(cd, "steps_of", lambda _w, _n: steps)
    monkeypatch.setattr(cd, "range_cells", lambda _w, _n: _ranges((15, 18, 15, 18)))
    monkeypatch.setattr(cd, "parents_needed", lambda _sf, _above, ids: [
        tile_id for tile_id in ids])                 # Fine's tile of the same name
    planned = cd.plan("w", 1, "finest", mountains=True)
    assert planned["mountains"] and planned["new"]["finest"]
    # The collar reaches further than the Finest piedmont does.
    assert planned["collar"] > 0
    assert set(planned["new"]["fine"]) > set(planned["new"]["finest"])


# ---------------------------------------------------------------------------
# On a real continent: one blend for every reader
# ---------------------------------------------------------------------------

def test_the_viewer_the_rivers_and_the_inspector_read_one_blend(world):  # noqa: F811
    from world.field_source import ContinentDetailFieldSource, WorldFieldSource
    frame = cd.cn.frame_continent(str(world), 1).frame
    h, w = frame.h, frame.w
    window = [h * 0.40, h * 0.60, w * 0.40, w * 0.60]
    cd.generate(str(world), 1, "fine", window, workers=1)
    detail = cd.state(str(world), 1)
    row = detail["levels"][0]
    assert row["feather"] is not None
    f = row["step"].frame
    bounds = (0, f.h, 0, f.w)
    rows = (np.arange(f.h) + 0.5) / row["per"] - 0.5
    cols = (np.arange(f.w) + 0.5) / row["per"] - 0.5
    viewer, _wr, _wc, _per = cv._finer_window(str(world), 1, None, row, rows, cols,
                                              ("elevation", "land"))
    source = ContinentDetailFieldSource(WorldFieldSource(str(world)), 1, row, bounds)
    rivers = source._load(["elevation", "land"])
    for name in ("elevation", "land"):
        assert viewer[name].shape == rivers[name].shape
        assert np.array_equal(viewer[name], rivers[name])
    # Off the built tiles, Standard read between its cells, as before.
    own, known = cd.read(row, bounds, ("elevation",))
    assert not known.all() and known.any()
    standard = cv.arrays(str(world), 1, ("elevation",))["elevation"]
    outside = ~known
    assert np.allclose(rivers["elevation"][outside],
                       cv.sample(standard, rows, cols)[outside], atol=1e-3)
