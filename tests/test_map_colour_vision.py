"""Small class keys stay readable to red-green colour-blind readers.

Each palette below is simulated for deuteranopia and protanopia (Machado,
Oliveira and Fernandes 2009, full severity, in linear RGB) and every pair
of its classes must stay at least MIN_DELTA_E apart in CIELAB. Large keys
(biomes, Köppen's published colours, realms) cannot all be told apart this
way and lean on their names, labels and the hover reading instead.
"""

import numpy as np
import pytest

MIN_DELTA_E = 8.0
MACHADO = {
    "deuteranopia": np.array([[0.367322, 0.860646, -0.227968],
                              [0.280085, 0.672501, 0.047413],
                              [-0.011820, 0.042940, 0.968881]]),
    "protanopia": np.array([[0.152286, 1.052583, -0.204868],
                            [0.114503, 0.786281, 0.099216],
                            [-0.003882, -0.048116, 1.051998]]),
}


def _rgb(colour):
    if isinstance(colour, str):
        text = colour.lstrip("#")
        return np.array([int(text[i:i + 2], 16) for i in (0, 2, 4)]) / 255.0
    return np.asarray(colour[:3], dtype=float) / 255.0


def _linear(c):
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _lab(linear):
    xyz = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722],
                    [0.0193, 0.1192, 0.9505]]) @ linear
    x, y, z = xyz / np.array([0.95047, 1.0, 1.08883])
    f = lambda t: np.cbrt(t) if t > 0.008856 else 7.787 * t + 16 / 116
    return np.array([116 * f(y) - 16, 500 * (f(x) - f(y)), 200 * (f(y) - f(z))])


def _seen(colour, matrix):
    return _lab(np.clip(matrix @ _linear(_rgb(colour)), 0, 1))


def _palettes():
    from world.dune_fields import DUNE_TYPES
    from world.environment_maps import REALM_COLOURS, SEAFLOOR_CLASSES
    from world.geosite_specs import KINDS
    from world.lithology import FAMILIES
    from world.marine import MARINE_CLASSES
    return {
        "volcanoes": [row[3] for row in KINDS if row[1] in {"volcano", "spring", "vent"}],
        "landmark sites": [row[3] for row in KINDS if row[1] == "landmark"],
        "seafloor": [row[2] for row in SEAFLOOR_CLASSES],
        "marine zones": [row[2] for row in MARINE_CLASSES],
        "biogeographic realms": list(REALM_COLOURS[:8]),
        "dunes": [row[2] for row in DUNE_TYPES[1:]],
        "rock families": [row[3] for row in FAMILIES],
    }


@pytest.mark.parametrize("name", sorted(_palettes()))
@pytest.mark.parametrize("vision", sorted(MACHADO))
def test_no_two_classes_fall_together(name, vision):
    colours = _palettes()[name]
    seen = [_seen(colour, MACHADO[vision]) for colour in colours]
    worst = min(
        (float(np.linalg.norm(seen[i] - seen[j])), colours[i], colours[j])
        for i in range(len(seen)) for j in range(i + 1, len(seen)))
    assert worst[0] >= MIN_DELTA_E, worst
