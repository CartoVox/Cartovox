"""Oriented scatter must retain the frozen conservative update over many steps."""
import importlib.util
from pathlib import Path
import numpy as np
import pytest
from world.moisture_transport import projected_sampler
from world.sphere import Grid

_REFERENCE = Path(__file__).resolve().parents[1]/'docs/scientific-evidence/moisture-conservation-2026-10-11/two_scatter_reference.py'
_spec = importlib.util.spec_from_file_location('moisture_two_scatter_reference', _REFERENCE)
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)


@pytest.mark.parametrize('shape', [(1,1), (7,11), (18,36)])
def test_multistep_scatter_equivalence_conservation_bounds_and_sources(shape):
    h, w = shape
    grid = Grid(w, h, 6100)
    rng = np.random.default_rng(8821)
    u, v = rng.normal(0, 80, (2,h,w))
    actual = projected_sampler(grid,u,v,30000)
    reference = _module.two_scatter_sampler(grid,u,v,30000)
    assert actual.diagnostics['cfl_substeps'] == reference.diagnostics['cfl_substeps']
    sources = [rng.random(shape), rng.random(shape)]
    old_sources = [field.copy() for field in sources]
    original = [field.copy() for field in sources]
    total = sum(sources)
    constant = np.ones(shape)
    for _ in range(30):
        sources = [actual(field) for field in sources]
        old_sources = [reference(field) for field in old_sources]
        total = actual(total)
        constant = actual(constant)
        for field, old, initial in zip(sources,old_sources,original):
            np.testing.assert_allclose(field,old,rtol=3e-14,atol=3e-14)
            assert field.min() >= 0
            assert field.min() >= initial.min()-3e-14
            assert field.max() <= initial.max()+3e-14
            assert np.sum(field*grid.cell_area_km2) == pytest.approx(
                np.sum(initial*grid.cell_area_km2),rel=3e-14)
        np.testing.assert_allclose(total,sum(sources),rtol=3e-14,atol=3e-14)
        np.testing.assert_allclose(constant,1,rtol=3e-14,atol=3e-14)
