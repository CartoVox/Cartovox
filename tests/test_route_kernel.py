"""The compiled decision-map searches are the Python's, bit for bit."""
import numpy as np
import pytest

from world import decision_routing, route_kernel

pytestmark = pytest.mark.skipif(not route_kernel.available(),
                                reason="the compiled route searches are not built here")


def _sea(seed, shape=(40, 72)):
    rng = np.random.default_rng(seed)
    passable = rng.random(shape) > 0.3
    # Open water across the seam and along the poles' rows.
    passable[:, :2] = passable[:, -2:] = True
    passable[0, :] = True
    planes = [rng.uniform(0.6, 3.0, shape)] + [rng.normal(0.0, 10.0, shape) for _ in range(4)]
    return rng, passable, planes


def _bits(a, b):
    return a.dtype == b.dtype and a.shape == b.shape and a.tobytes() == b.tobytes()


@pytest.mark.parametrize("seed", [3, 11])
@pytest.mark.parametrize("direction", ["outbound", "inbound"])
def test_the_sailing_search_is_the_pythons(seed, direction, monkeypatch):
    rng, passable, planes = _sea(seed)
    starts = [tuple(int(v) for v in cell) for cell in np.argwhere(passable)[[0, 5, 5, 40]]]
    used = []
    original = route_kernel.sailing
    monkeypatch.setattr(route_kernel, "sailing",
                        lambda *a, **k: used.append(1) or original(*a, **k))
    compiled = decision_routing.sailing_cost_surface(passable, *planes, starts, direction, 6100.0)
    assert used
    with route_kernel.python_only():
        reference = decision_routing.sailing_cost_surface(passable, *planes, starts, direction,
                                                          6100.0)
    assert all(_bits(a, b) for a, b in zip(compiled, reference))
    assert np.isfinite(compiled[0][passable]).mean() > 0.5


@pytest.mark.parametrize("seed", [4, 9])
def test_the_spread_search_is_the_pythons(seed):
    rng, passable, _planes = _sea(seed)
    values = np.where(rng.random(passable.shape) > 0.95, rng.random(passable.shape), 0.0)
    compiled = decision_routing.spread_proxy(values, passable, 6100.0, decay_km=500.0)
    with route_kernel.python_only():
        reference = decision_routing.spread_proxy(values, passable, 6100.0, decay_km=500.0)
    assert _bits(compiled, reference)


def test_fields_the_kernel_would_read_otherwise_take_the_python():
    # The Python reads float32 fields in float32; the kernel does not try.
    rng, passable, planes = _sea(5)
    planes = [plane.astype(np.float32) for plane in planes]
    router = decision_routing.NativeRouter(passable, 6100.0)
    grid = decision_routing.TravelGrid(passable.shape[1], passable.shape[0], 6100.0)
    assert route_kernel.sailing(router, grid, planes, [0], "outbound", 1.0) is None
    starts = [tuple(int(v) for v in np.argwhere(passable)[0])]
    compiled = decision_routing.sailing_cost_surface(passable, *planes, starts, "outbound", 6100.0)
    with route_kernel.python_only():
        reference = decision_routing.sailing_cost_surface(passable, *planes, starts, "outbound",
                                                          6100.0)
    assert all(_bits(a, b) for a, b in zip(compiled, reference))


def test_the_library_passes_its_self_check():
    assert route_kernel.self_check() is None
