"""Bounded searches answered from an earlier build (transport_routing.SolveMemo)."""
import numpy as np

from world.transport_routing import NativeRouter, SolveMemo


def _sea(seed=3, shape=(60, 120)):
    rng = np.random.default_rng(seed)
    water = np.ones(shape, dtype=bool)
    water[20:40, 50:58] = False
    cost = 1.0 + 2.2 * rng.random(shape)
    return water, cost


def _km(router, a, b):
    lat = router.lat
    dlon = (b[1] - a[1]) * 2 * np.pi / router.w
    angle = np.arccos(np.clip(np.sin(lat[a[0]]) * np.sin(lat[b[0]])
                              + np.cos(lat[a[0]]) * np.cos(lat[b[0]]) * np.cos(dlon), -1, 1))
    return float(angle * router.radius)


def _searches(router, cost):
    # Bounded as the sea lanes are: twice the straight line at the dearest
    # cost; the last is bounded too tight to find a path.
    pairs = [((10, 10), (50, 100), 2.0), ((30, 5), (30, 40), 2.0),
             ((5, 60), (55, 62), 2.0), ((45, 80), (50, 90), 0.5)]
    return {(a, b, f): router.solve(cost, a, b, max_cost=f * _km(router, a, b) * 3.2)
            for a, b, f in pairs}


def test_a_memo_answers_exactly_what_the_search_finds(tmp_path):
    water, cost = _sea()
    first = NativeRouter(water, 6371.0)
    first.memo = SolveMemo(first, cost)
    expected = _searches(first, cost)
    path = str(tmp_path / "memo.npz")
    first.memo.save(path)

    # The same field: every search is answered, and as searched.
    again = NativeRouter(water, 6371.0)
    again.memo = SolveMemo(again, cost, SolveMemo.read(path))
    assert _searches(again, cost) == expected
    assert again.memo.recalled == len(expected)

    # A change far from a search leaves it answered; one inside its reach
    # makes it search again, and the answer is still the search's own.
    changed = cost.copy()
    changed[33:36, 20:24] = 3.1
    moved = NativeRouter(water, 6371.0)
    moved.memo = SolveMemo(moved, changed, SolveMemo.read(path))
    fresh = NativeRouter(water, 6371.0)
    assert _searches(moved, changed) == _searches(fresh, changed)
    assert 0 < moved.memo.recalled < len(expected)


def test_a_memo_is_not_read_on_another_grid_or_after_a_cheaper_cell(tmp_path):
    water, cost = _sea()
    router = NativeRouter(water, 6371.0)
    router.memo = SolveMemo(router, cost)
    _searches(router, cost)
    path = str(tmp_path / "memo.npz")
    router.memo.save(path)
    cheaper = cost.copy()
    cheaper[0, 0] = 0.5
    other = NativeRouter(water, 6371.0)
    other.memo = SolveMemo(other, cheaper, SolveMemo.read(path))
    assert other.memo.paths == {}
    wider = NativeRouter(np.ones((60, 121), dtype=bool), 6371.0)
    assert SolveMemo(wider, np.ones((60, 121)), SolveMemo.read(path)).paths == {}


def test_a_saved_path_that_does_not_join_its_ends_is_left_out(tmp_path):
    water, cost = _sea()
    router = NativeRouter(water, 6371.0)
    router.memo = SolveMemo(router, cost)
    _searches(router, cost)
    key = next(key for key, cells in router.memo.found.items() if cells)
    router.memo.found[key] = router.memo.found[key][::2]
    path = str(tmp_path / "memo.npz")
    router.memo.save(path)
    assert key not in SolveMemo.read(path)["paths"]
    (tmp_path / "broken.npz").write_bytes(b"not a memo")
    assert SolveMemo.read(str(tmp_path / "broken.npz")) is None
