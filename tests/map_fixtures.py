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
