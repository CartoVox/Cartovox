"""The compiled flood sweeps give exactly the Python sweeps' answers."""
import numpy as np
import pytest

from world import depression_hierarchy as hierarchy
from world import flood_kernel
from world.hydrography import _priority_flood_core
from world.sphere import Grid

pytestmark = pytest.mark.skipif(not flood_kernel.available(),
                                reason="the compiled flood sweeps are not built here")


def _terrain(seed, w=64, h=32, step=25.0):
    rng = np.random.default_rng(seed)
    grid = Grid(w, h, 3000.0)
    # Smooth hills and hollows, in height steps so plateaus, rims and saddles
    # tie often; a wide flat crosses NumPy's 128-value pairwise block.
    z = grid._smooth_cpu(rng.normal(0.0, 1.0, (h, w)), 6) * 3000.0 + 200.0
    z = np.round(z / step) * step
    flat = slice(h // 4, max(h // 4 + 1, 3 * h // 4)), slice(w // 6, w // 6 + 30)
    z[flat] = np.where(z[flat] > 0, 150.0, z[flat])
    z[0, 3] = -0.0
    return grid, z


def _same(a, b):
    return a.dtype == b.dtype and a.shape == b.shape and a.tobytes() == b.tobytes()


@pytest.mark.parametrize("seed,w,h", [(1, 64, 32), (2, 63, 31), (3, 40, 1), (4, 48, 24)])
def test_the_priority_flood_is_the_python_one(seed, w, h):
    grid, z = _terrain(seed, w, h)
    for land in (z > 0.0, z > -300.0, np.ones(z.shape, dtype=bool)):
        compiled = _priority_flood_core(grid, z, land)
        with flood_kernel.python_only():
            python = _priority_flood_core(grid, z, land)
        assert all(_same(a, b) for a, b in zip(compiled, python))


def test_the_priority_flood_runs_compiled():
    grid, z = _terrain(5)
    land = (z > 0.0).ravel()
    neighbours = np.arange(z.size).reshape(grid.h, grid.w)
    neighbours = grid.neighbors8(neighbours).reshape(8, -1)
    swept = flood_kernel.priority_flood(neighbours, z.ravel(), ~land, np.full(z.size, -1),
                                        np.zeros(z.size, dtype=np.int64), np.flatnonzero(~land)[:1])
    assert swept is not None



@pytest.mark.parametrize("seed,w,h,wraps", [(31, 64, 32, True), (32, 63, 31, False),
                                            (33, 40, 1, True), (34, 12, 9, True), (35, 96, 48, True)])
def test_the_realms_flood_is_the_python_one(seed, w, h, wraps):
    from types import SimpleNamespace
    from world.biogeography import _flood
    grid, z = _terrain(seed, w, h)
    rng = np.random.default_rng(seed)
    seeds = np.where(rng.random(z.shape) > 0.97, rng.integers(0, 9, z.shape), -1)
    work = SimpleNamespace(dx=40.0 + np.arange(h) % 7, dy=37.5, wraps=wraps)
    cost = np.where(rng.random(z.shape) > 0.7, 8.0, 1.0)
    for passable in (z > 0.0, np.ones(z.shape, bool), np.zeros(z.shape, bool)):
        compiled = _flood(work, passable, cost, seeds)
        with flood_kernel.python_only():
            assert _same(compiled, _flood(work, passable, cost, seeds))


@pytest.mark.parametrize("seed", [41, 42, 43])
def test_the_parcels_flood_is_the_python_one(seed):
    """Within one realm's border, dearer into a river; equal costs tie often,
    and two towns may stand on one cell (the first keeps it)."""
    from world.history_ground import _flood
    grid, z = _terrain(seed)
    rng = np.random.default_rng(seed)
    owner = (np.arange(z.shape[1]) // 9)[None, :].repeat(z.shape[0], axis=0) - 1
    seeds = [tuple(cell) for cell in rng.integers(0, z.shape, (60, 2)).tolist()]
    seeds.append(seeds[0])
    args = (z > -200.0, owner, seeds, np.round(1.0 + rng.random(z.shape), 1),
            rng.random(z.shape) > 0.9, 50.0, np.full(z.shape[0], 50.0))
    compiled = _flood(*args)
    with flood_kernel.python_only():
        assert _same(compiled, _flood(*args))


@pytest.mark.parametrize("seed", [51, 52, 53])
def test_the_provinces_flood_is_the_python_one(seed):
    from world.provinces import _flood
    grid, z = _terrain(seed)
    rng = np.random.default_rng(seed)
    land = z > -100.0
    seats = [{"row": int(r), "col": int(c), "tier": int(t), "lat": 0.0, "lon": 0.0}
             for r, c, t in zip(*np.nonzero(land), rng.integers(0, 4, z.size)) if rng.random() > 0.97]
    drainage = 10.0 ** rng.uniform(2, 6, z.shape)
    for k in (1, 2):
        compiled = _flood(land, seats, z, drainage, k, 3000.0)
        with flood_kernel.python_only():
            assert _same(compiled, _flood(land, seats, z, drainage, k, 3000.0))


def test_the_nearest_seed_search_runs_compiled_or_declines():
    around = ((0, 1), (0, -1))
    row = dict(dy=1.0, dx=[1.0], moves=around, wraps=False)
    open_cells = np.ones((1, 5), bool)
    found = flood_kernel.nearest_seed(open_cells, np.ones((1, 5)), [0, 4], [7, 8], **row)
    assert found.tolist() == [[7, 7, 7, 8, 8]]
    bad = np.ones((1, 5))
    bad[0, 2] = np.nan
    assert flood_kernel.nearest_seed(open_cells, bad, [0], [7], **row) is None
    assert flood_kernel.nearest_seed(open_cells, np.ones((1, 5)), [9], [7], **row) is None


@pytest.mark.parametrize("seed,w,h", [(21, 64, 32), (22, 63, 31), (23, 40, 1), (24, 96, 48)])
def test_the_patch_flood_is_the_python_one(seed, w, h):
    """A region or continent tile's flood (regional_refinement_hydrology):
    seeds on the rim and the coast, closed hollows no seed reaches, flats
    taken in the order they were reached and a signed zero."""
    from world.regional_refinement_hydrology import priority_flood
    _grid, z = _terrain(seed, w, h)
    rim = np.zeros(z.shape, dtype=bool)
    rim[0, :] = rim[-1, :] = True
    rim[:, 0] = True
    for land, seeds in ((z > 0.0, rim), (z > -300.0, rim & (z > 400.0)),
                        (np.ones(z.shape, dtype=bool), np.zeros(z.shape, dtype=bool))):
        compiled = priority_flood(z, land, seeds)
        with flood_kernel.python_only():
            python = priority_flood(z, land, seeds)
        assert all(_same(np.asarray(a), np.asarray(b)) for a, b in zip(compiled, python))
        assert np.array_equal(np.signbit(compiled[0]), np.signbit(python[0]))


@pytest.mark.parametrize("seed,w,h", [(31, 64, 32), (32, 63, 31), (33, 40, 1), (34, 96, 48)])
def test_the_rising_fill_is_the_settled_planchon_darboux(seed, w, h):
    """A sharpened window's fill (downscale.fill_depressions ``settled``):
    one flood gives, bit for bit, the surface the vectorised passes settle
    to, with a single rise or a rise varying cell by cell, and a hollow no
    drain reaches keeps its ground."""
    import cv2
    _grid, z = _terrain(seed, w, h)
    rim = np.zeros(z.shape, dtype=bool)
    rim[0, :] = rim[-1, :] = True
    rim[:, 0] = rim[:, -1] = True
    rng = np.random.default_rng(seed)
    cross = np.array([[0, 1, 0], [1, 0, 1], [0, 1, 0]], dtype=np.uint8)
    for drains, rise in ((rim | (z <= 0.0), 1e-3),
                         (rim | (z <= 0.0), rng.uniform(0.0, 0.05, z.shape)),
                         (z <= -400.0, 0.5)):
        compiled = flood_kernel.fill_rise(z, drains, rise)
        assert compiled is not None
        # The passes, until nothing moves at all.
        filled = np.where(drains, z, np.inf)
        while True:
            neighbours = cv2.erode(filled, cross, borderType=cv2.BORDER_CONSTANT,
                                   borderValue=float("inf"))
            moved = np.where(drains, z, np.maximum(z, np.minimum(filled, neighbours + rise)))
            if np.array_equal(moved, filled):
                break
            filled = moved
        assert _same(compiled, np.where(np.isfinite(filled), filled, z))


@pytest.mark.parametrize("seed,w,h", [(41, 64, 32), (42, 63, 31), (43, 96, 48)])
def test_the_accumulation_sweep_is_the_python_one(seed, w, h):
    """downscale.accumulate_flow's sweep, compiled and in Python, bit for bit
    (the import readers' saved drainage runs through it too)."""
    from world.downscale import accumulate_flow
    _grid, z = _terrain(seed, w, h)
    weight = np.random.default_rng(seed).uniform(0.1, 3.0, z.shape)
    compiled = accumulate_flow(z, z > 0.0, weight)
    with flood_kernel.python_only():
        python = accumulate_flow(z, z > 0.0, weight)
    assert _same(compiled["accumulation"], python["accumulation"])
    assert _same(compiled["receiver"], python["receiver"])
    assert flood_kernel.accumulate(np.arange(4), np.array([1, 2, -1, -1]), np.ones(4))


def test_the_patch_flood_runs_compiled():
    _grid, z = _terrain(25)
    padded = np.pad(z, 1, constant_values=np.inf).ravel()
    closed = np.pad(z > 0.0, 1, constant_values=False).ravel() == 0
    stride = z.shape[1] + 2
    offsets = [dy * stride + dx for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx]
    assert flood_kernel.patch_flood(padded, closed, offsets,
                                    np.flatnonzero(~closed)[:1]) is not None

def _hierarchy_state(result):
    rows = [(node.id, node.children, node.parent, node.pit, node.birth_m, node.spill_m,
             node.spill_from, node.spill_to, node.area_m2, node.capacity_m3, node.junction)
            for node in result.nodes]
    return (rows, result.junctions, result.owner.tobytes(), result._cell_order.tobytes(),
            result._start.tobytes(), result._stop.tobytes())


@pytest.mark.parametrize("seed,w,h", [(11, 64, 32), (12, 63, 31), (13, 48, 24), (14, 96, 48)])
def test_the_depression_hierarchy_is_the_python_one(seed, w, h):
    grid, z = _terrain(seed, w, h)
    hollows = 0
    for land in (z > 0.0, np.ones(z.shape, dtype=bool)):
        compiled = hierarchy.build_hierarchy(grid, z, land)
        with flood_kernel.python_only():
            python = hierarchy.build_hierarchy(grid, z, land)
        hollows += len(compiled.nodes)
        assert _hierarchy_state(compiled) == _hierarchy_state(python)
        # Floats compared by their bits, signed zeros included.
        for a, b in zip(compiled.nodes, python.nodes):
            assert repr((a.birth_m, a.spill_m, a.area_m2, a.capacity_m3)) == repr(
                (b.birth_m, b.spill_m, b.area_m2, b.capacity_m3))
    assert hollows


def test_the_hierarchy_sweep_runs_compiled():
    grid, z = _terrain(15)
    land = (z > 0.0).ravel()
    union = np.arange(z.size)
    union[~land] = np.flatnonzero(~land)[0]
    order = np.flatnonzero(land)
    order = order[np.argsort(z.ravel()[order], kind='stable')]
    neighbours = hierarchy.surface_neighbours(grid)
    swept = flood_kernel.hierarchy_sweep(neighbours, z.ravel(), grid.cell_area_km2.ravel() * 1e6,
                                         land, order, union, ~land)
    assert swept is not None and swept[0] and swept[1]


def test_a_declined_sweep_runs_in_python_from_untouched_state(monkeypatch):
    """A sweep the kernel declines runs in Python from untouched state."""
    grid, z = _terrain(16)
    land = z > 0.0
    calls = []
    original = flood_kernel.hierarchy_sweep

    def declined(*args):
        calls.append(original(*args))
        return None
    monkeypatch.setattr(flood_kernel, "hierarchy_sweep", declined)
    declined_result = hierarchy.build_hierarchy(grid, z, land)
    monkeypatch.setattr(flood_kernel, "hierarchy_sweep", original)
    assert calls and calls[0] is not None
    assert _hierarchy_state(declined_result) == _hierarchy_state(hierarchy.build_hierarchy(grid, z, land))


def test_the_library_check_passes():
    assert flood_kernel.self_check() is None


@pytest.mark.parametrize("seed", [1, 8])
@pytest.mark.parametrize("min_area", [0.0, 2.0e5])
def test_component_labels_are_the_pythons(seed, min_area):
    from world.analysis import _label_components
    from world.flood_kernel import _same_components
    from world.sphere import Grid
    grid = Grid(72, 36, 6371.0)
    rng = np.random.default_rng(seed)
    mask = rng.random((grid.h, grid.w)) > 0.5
    # A landmass across the seam and the top row filled.
    mask[10:20, :3] = mask[10:20, -3:] = True
    mask[0, :] = True
    kernel = _label_components(grid, mask, min_area)
    with flood_kernel.python_only():
        python = _label_components(grid, mask, min_area)
    assert _same_components(kernel, python)
    assert len(kernel[1]) > 3


def test_an_empty_mask_has_no_components():
    from world.analysis import _label_components
    from world.sphere import Grid
    grid = Grid(24, 12, 6371.0)
    labels, comps = _label_components(grid, np.zeros((12, 24), dtype=bool))
    assert comps == [] and (labels == -1).all() and labels.dtype == np.int32
