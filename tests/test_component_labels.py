"""Local label work must preserve world coordinates, depths and tie order."""
import numpy as np
import pytest

from world.labels import component_interior_points, interior_points


@pytest.mark.parametrize('shape', [(1, 1), (2, 2), (40, 80), (120, 240)])
def test_component_anchors_match_full_frame_on_edges_holes_and_empty_regions(shape):
    h, w = shape
    y, x = np.mgrid[:h, :w]
    masks = [np.zeros(shape, bool), np.ones(shape, bool),
             ((x-w*.4)**2 + (y-h*.5)**2 < max(2, h*.3)**2),
             (x < w*.2) | (x > w*.9),
             (y < h*.25) & (x < w*.5)]
    masks.append(masks[2] & ~((x-w*.3)**2 + (y-h*.45)**2 < max(1, h*.15)**2))
    for mask in masks:
        for n in (1, 3):
            assert component_interior_points(np.argwhere(mask), shape, n=n) == interior_points(mask, n=n)


def test_irregular_component_anchors_preserve_the_full_frame_result():
    from world.labels import dilate
    rng = np.random.default_rng(2718)
    for _ in range(30):
        mask = np.zeros((48, 96), bool)
        r0, c0 = rng.integers(2, 30), rng.integers(2, 75)
        mask[r0:r0+12, c0:c0+14] = rng.random((12,14)) > .7
        mask = dilate(mask, 3)
        assert component_interior_points(np.argwhere(mask), mask.shape, n=3) == interior_points(mask, n=3)


def test_a_small_lake_uses_a_local_working_grid(monkeypatch):
    import world.labels as labels
    original = labels.interior_points
    shapes = []
    def observed(mask, **kwargs):
        shapes.append(mask.shape)
        return original(mask, **kwargs)
    monkeypatch.setattr(labels, 'interior_points', observed)
    cells = np.array([(y, x) for y in range(500, 505) for x in range(800, 809)])
    result = component_interior_points(cells, (720, 1440))
    assert result and 500 <= result[0][0] < 505 and 800 <= result[0][1] < 809
    assert shapes == [(7, 11)]  # Work scales with this lake's bounds, not the planet.
