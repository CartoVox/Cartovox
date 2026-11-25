"""Class keys stay readable to red-green colour-blind readers.

Each palette below is simulated for deuteranopia and protanopia (Machado,
Oliveira and Fernandes 2009, full severity, in linear RGB) and every pair
of its classes must stay at least MIN_DELTA_E apart in CIELAB. Köppen keeps
its published colours and UV the WHO's; biomes and vegetation keep each
class's natural hue, so they are held only to having no near-twins for
normal vision, and lean on names, labels and the hover reading otherwise.
"""

import numpy as np
import pytest

MIN_DELTA_E = 9.0
#: Biomes and vegetation types: no near-twin swatches for normal vision.
MIN_NORMAL_DELTA_E = 9.5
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


def _tinted(colour, share):
    """A key colour as the plate view paints it, mixed toward white."""
    rgb = _rgb(colour) * share + (1.0 - share)
    return tuple(int(round(value * 255)) for value in rgb)


def _palettes():
    from world.dune_fields import DUNE_TYPES
    from world.environment_maps import REALM_COLOURS, SEAFLOOR_CLASSES
    from world.geological_survey import STRUCTURES, UNIT_STYLES
    from world.geosite_specs import KINDS
    from world.lithology import FAMILIES
    from world.marine import MARINE_CLASSES
    from world.render import PLATE_COLOURS
    from world.resources import RESOURCES
    return {
        "tectonic plates": list(PLATE_COLOURS),
        # world/tectonic_map.paint: 70% colour over white on the map.
        "tectonic plates on the map": [_tinted(colour, 0.7) for colour in PLATE_COLOURS],
        "resources": [row[2] for row in RESOURCES[1:]],
        "geological survey": ([style[1] for style in UNIT_STYLES.values()]
                              + [row[2] for row in STRUCTURES]),
        "volcanoes": [row[3] for row in KINDS if row[1] in {"volcano", "spring", "vent"}],
        "landmark sites": [row[3] for row in KINDS if row[1] in {"landmark", "glacial"}],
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


def _normal_palettes():
    from world.biomes import BIOMES
    from world.vegetation_types import VEGETATION_CLASSES
    return {
        # An author's own biomes take the colour they choose.
        "biomes": [row[2] for row in BIOMES if not row[0].startswith("custom_")],
        "vegetation types": [row[2] for row in VEGETATION_CLASSES],
    }


def _closest(colours, matrix):
    seen = [_seen(colour, matrix) for colour in colours]
    return min(
        (float(np.linalg.norm(seen[i] - seen[j])), colours[i], colours[j])
        for i in range(len(seen)) for j in range(i + 1, len(seen)))


@pytest.mark.parametrize("name", sorted(_normal_palettes()))
def test_no_near_twin_swatches(name):
    worst = _closest(_normal_palettes()[name], np.eye(3))
    assert worst[0] >= MIN_NORMAL_DELTA_E, worst


def test_the_plate_key_and_every_plate_picture_share_one_palette(tmp_path):
    from world.continent_views import _plate_rgb
    from world.dynamic_map_controls import _view_categories
    from world.render import PLATE_COLOURS, plate_colour

    class Data:
        files = ("plate_id",)

        def __getitem__(self, name):
            return np.arange(23)

    rows = _view_categories(str(tmp_path), "tectonics", Data())
    assert [row["color"] for row in rows] == [plate_colour(value) for value in range(23)]
    assert rows[21]["color"] == PLATE_COLOURS[1]
    picture = _plate_rgb(np.array([0, 5, 20]))
    assert ["#%02x%02x%02x" % tuple(int(round(v)) for v in rgb) for rgb in picture] == [
        PLATE_COLOURS[0], PLATE_COLOURS[5], PLATE_COLOURS[0]]
