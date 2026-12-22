"""Small synthetic maps with a known coast and known heights, for import tests."""
import io

import numpy as np
from PIL import Image

HEIGHT, WIDTH = 180, 360


def heights():
    """Two continents, one with a mountain chain, over a deep sea: metres."""
    row, column = np.mgrid[:HEIGHT, :WIDTH].astype(float)
    west = 1.0 - np.hypot((column - 95) / 62, (row - 85) / 55)
    east = 1.0 - np.hypot((column - 260) / 58, (row - 100) / 48)
    wobble = 0.06 * np.sin(column / 9.0) * np.cos(row / 7.0)
    shape = np.maximum(west, east) + wobble
    chain = 2600.0 * np.exp(-((column - 80 - 0.4 * (row - 85)) / 9.0) ** 2) * np.clip(shape, 0, 1)
    return np.where(shape > 0, 30.0 + 900.0 * np.clip(shape, 0, 1) + chain,
                    -40.0 - 4000.0 * np.clip(-shape, 0, 1))


def greys(metres):
    """Land heights as tones, from a dark coast to a bright summit; sea 0."""
    land = metres > 0
    return np.where(land, 0.12 + 0.88 * np.sqrt(np.clip(metres, 0, None) / metres.max()), 0.0)


def png(array, mode=None):
    buffer = io.BytesIO()
    Image.fromarray(np.asarray(array), mode).save(buffer, "PNG")
    return buffer.getvalue()


def eight_bit(tones):
    return np.uint8(np.clip(np.rint(np.asarray(tones) * 255), 0, 255))


def painted(land, fills, sea):
    """A map filled with a paint bucket: ``fills`` is ``[(mask, colour)]``."""
    rgb = np.zeros((*land.shape, 3), np.uint8)
    rgb[:] = sea
    for mask, colour in fills:
        rgb[land & mask] = colour
    return rgb


def overlap(found, truth):
    """Intersection over union of two land masks."""
    found, truth = np.asarray(found, bool), np.asarray(truth, bool)
    return float((found & truth).sum() / (found | truth).sum())
