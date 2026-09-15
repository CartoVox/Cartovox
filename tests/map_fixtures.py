"""Painted map input shared by classification and terrain-intent tests."""

import io

import numpy as np
from PIL import Image, ImageDraw


def _png(array) -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(np.asarray(array).astype(np.uint8)).save(buffer, format="PNG")
    return buffer.getvalue()



def biome_map(height=160, width=320):
    """Sea around a continent painted in the usual natural-map colours."""
    image = Image.new("RGB", (width, height), (52, 104, 176))
    draw = ImageDraw.Draw(image)
    draw.ellipse([30, 20, 290, 140], fill=(150, 186, 88))        # grassland
    draw.rectangle([50, 50, 120, 120], fill=(44, 110, 60))        # forest
    draw.rectangle([190, 60, 270, 120], fill=(224, 190, 112))     # desert
    draw.rectangle([130, 90, 180, 130], fill=(118, 96, 80))       # mountains
    draw.rectangle([110, 32, 210, 44], fill=(238, 244, 250))      # ice cap, on land
    return np.asarray(image)


def polar_world_sheet(height=512, width=1024):
    """A whole-world sheet: a dark ocean in the middle, polar ice on the rows.

    The colours crowding the border of such a sheet are the ice caps, not the
    sea, and the sea itself is the one thing that never reaches the top or
    bottom edge.
    """
    image = Image.new("RGB", (width, height), (9, 22, 44))
    draw = ImageDraw.Draw(image)
    draw.ellipse([140, 150, 560, 380], fill=(74, 104, 56))        # continent
    draw.ellipse([640, 170, 980, 330], fill=(108, 96, 74))        # continent
    draw.ellipse([40, 210, 96, 266], fill=(74, 104, 56))          # island
    draw.rectangle([0, 0, width, 48], fill=(196, 214, 244))       # north ice
    draw.rectangle([0, height - 48, width, height], fill=(196, 214, 244))
    return np.asarray(image)


def framed_painted_map():
    """Original test artwork: edge continents, islands and shaded blue water."""
    import cv2

    height, width = 256, 512
    land = np.zeros((height, width), np.uint8)
    land[:32] = land[-32:] = 1
    cv2.ellipse(land, (190, 90), (75, 90), 0, 0, 360, 1, -1)
    cv2.ellipse(land, (345, 140), (40, 55), 0, 0, 360, 1, -1)
    cv2.circle(land, (190, 85), 20, 0, -1)
    for x, y in [(440, 80), (460, 140), (440, 190)]:
        cv2.circle(land, (x, y), 9, 1, -1)
    hsv = np.zeros((height, width, 3), np.uint8)
    hsv[..., 0] = np.linspace(98, 110, width).astype(np.uint8)
    hsv[..., 1] = 195
    hsv[..., 2] = np.random.default_rng(83).integers(115, 155, (height, width))
    rgb = cv2.cvtColor(hsv, cv2.COLOR_HSV2RGB)
    rgb[land != 0] = (190, 174, 115)
    framed = np.full((304, 576, 3), 20, np.uint8)
    framed[24:280, 32:544] = rgb
    # Sparse UI lettering must not become either map bounds or islands.
    cv2.putText(framed, "MAP", (8, 17), cv2.FONT_HERSHEY_SIMPLEX, .4, (210,) * 3)
    return framed, land.astype(bool), (32, 24, 544, 280)
