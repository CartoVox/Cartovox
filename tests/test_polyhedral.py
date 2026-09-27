"""Butterfly maps (world/polyhedral.py): the globe unfolded from a polyhedron."""
import numpy as np
import pytest

from world.polyhedral import _in_polygon, butterfly


@pytest.mark.parametrize("name,faces,aspect", [("cahill", 8, 1.73205), ("waterman", 32, 1.61642)])
def test_every_point_of_the_globe_lands_once_and_comes_back(name, faces, aspect):
    shape = butterfly(name)
    assert len(shape.faces) == faces and abs(shape.aspect - aspect) < 1e-4
    rng = np.random.default_rng(7)
    lon = rng.uniform(-180, 180, 5000)
    lat = np.degrees(np.arcsin(rng.uniform(-1, 1, 5000)))
    fx, fy = shape.forward(lon, lat)
    assert np.all((fx >= -1e-9) & (fx <= 1 + 1e-9) & (fy >= -1e-9) & (fy <= 1 + 1e-9))
    back_lon, back_lat, valid = shape.inverse(fx, fy)
    assert valid.all()
    assert np.abs(((back_lon - lon + 180) % 360) - 180).max() < 1e-9
    assert np.abs(back_lat - lat).max() < 1e-9
    # The faces tile the sheet without overlapping, with sky between the wings.
    gx, gy = np.meshgrid(np.linspace(0, 1, 300), np.linspace(0, 1, 150))
    x = shape.x_min + gx.ravel() * (shape.x_max - shape.x_min)
    y = shape.y_max - gy.ravel() * (shape.y_max - shape.y_min)
    counts = sum(_in_polygon(x, y, face.outline).astype(int) for face in shape.faces)
    assert counts.max() == 1 or (counts > 1).mean() < 0.002  # shared edges only
    assert 0.3 < (counts > 0).mean() < 0.7


def test_the_north_pole_is_above_the_prime_meridian_and_the_middle_wings_hang_below():
    for name in ("cahill", "waterman"):
        shape = butterfly(name)
        (px,), (py,) = shape.forward([0.0], [90.0])
        (fx,), (fy,) = shape.forward([0.0], [45.0])
        (_mx,), (my,) = shape.forward([0.0], [0.0])
        assert abs(px - fx) < 1e-9 and fy > py and my > py
        # The two middle wings (the half of the world round the prime
        # meridian) hang below the pole; the outer two open above it.
        _x, sy = shape.forward(np.linspace(-80, 80, 17), np.full(17, -60.0))
        assert np.all(sy > py)
