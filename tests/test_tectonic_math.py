"""Ground ABI 2 and the array fallback share a binary64 result on each host."""
import hashlib

import numpy as np
import pytest

from world import ground_kernel, tectonic_math


@pytest.mark.parametrize("reference", [False, True])
def test_portable_math_signature(reference):
    from contextlib import nullcontext

    x = np.arange(-2048, 2049, dtype=np.float64) / 128
    points = np.zeros((1, len(x), 3))
    points[0, :, 0] = x / 16
    with ground_kernel.numpy_only() if reference else nullcontext():
        exponential = tectonic_math.exp(x)
        tangent = tectonic_math.tanh(x)
        distance = tectonic_math.craton_distance(points, [1, 0, 0], 1)
    for actual, target in [(exponential, np.exp(x)), (tangent, np.tanh(x)),
                           (distance[0], np.arccos(x / 16))]:
        np.testing.assert_array_max_ulp(actual, target, maxulp=4)
    digest = hashlib.sha256()
    for plane in (exponential, tangent, distance):
        digest.update(plane.astype("<f8").tobytes())
    assert digest.hexdigest() == "335fe467719170899a52562c6f54c148064a47b58cb8d57d4d7a022694acbd3c"


def test_strided_distance_and_unary_edges():
    points = np.arange(90, dtype=float).reshape(5, 6, 3) / 64
    centre = np.array([.25, -.75, .5])
    source = points[::-2, ::-2]
    full = tectonic_math.craton_distance(points, centre, 6371)
    actual = tectonic_math.craton_distance(source, centre, 6371)
    np.testing.assert_array_equal(actual, full[::-2, ::-2])
    assert tectonic_math.craton_distance(points[:0], centre, 6371).shape == (0, 6)
    with pytest.raises(ValueError):
        tectonic_math.craton_distance(points[0], centre, 6371)
    limits = np.array([-np.inf, -800, -745, -0., np.nextafter(0., 1.), .25,
                       20., 709., 800., np.inf, np.nan])
    for fn in (tectonic_math.exp, tectonic_math.tanh):
        native = fn(limits)
        with ground_kernel.numpy_only():
            expected = fn(limits)
        np.testing.assert_array_equal(native, expected)
        assert fn(np.float32(.25)).dtype == np.float32
        assert fn(np.ones((2, 0))).shape == (2, 0)
    assert np.signbit(tectonic_math.tanh(-0.))
    assert tectonic_math.exp(-745.) == np.nextafter(0., 1.)
