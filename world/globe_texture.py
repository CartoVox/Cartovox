"""Presentation samples at the closed edges of a spherical texture.

Flat imported sheets need not have matching ocean shading at their two
meridians. Reconcile only ocean pixels there. At a pole all longitudes meet
at one point: a short latitude-dependent circular filter avoids painting
the last rectangular row as a fan of wedges. The saved maps and geography
are never changed.
"""
from __future__ import annotations

import io
import os

import numpy as np
from PIL import Image


def spherical_pixels(image: Image.Image, land: np.ndarray | None) -> Image.Image:
    pixels = np.array(image.convert('RGBA'))
    height, width = pixels.shape[:2]
    if min(width, height) < 2:
        return Image.fromarray(pixels)
    # Three degrees of ocean shading, with a smooth transition into the sheet.
    band = max(1, min(width // 4, int(round(width * 3 / 360))))
    if land is not None:
        land = np.asarray(Image.fromarray(np.asarray(land, dtype=np.uint8)).resize(
            (width, height), Image.Resampling.NEAREST), dtype=bool)
        ocean_rows = ~(land[:, :band].any(axis=1) | land[:, -band:].any(axis=1))
        edge = (pixels[:, 0].astype(np.float32) + pixels[:, -1]) / 2
        for offset in range(band):
            t = offset / band
            weight = 1 - t * t * (3 - 2 * t)
            for column in (offset, width - offset - 1):
                original = pixels[ocean_rows, column].astype(np.float32)
                pixels[ocean_rows, column] = np.rint(
                    original * (1 - weight) + edge[ocean_rows] * weight).astype(np.uint8)
    # Within the last three degrees the sample footprint widens around the
    # latitude circle, reaching its mean at the unique pole. Use a circular
    # box filter rather than clamping longitude at the texture seam.
    rows = max(1, min(height // 4, int(round(height * 3 / 180))))
    for distance in range(rows):
        strength = 1 - distance / rows
        radius = min(width // 2, max(1, int(width * strength ** 3 / 2)))
        for row in (distance, height - distance - 1):
            source = pixels[row].astype(np.float32)
            if distance == 0:
                filtered = np.broadcast_to(source.mean(axis=0), source.shape)
            else:
                wrapped = np.pad(source, ((radius, radius), (0, 0)), mode='wrap')
                sums = np.vstack((np.zeros((1, 4)), np.cumsum(wrapped, axis=0)))
                filtered = (sums[2 * radius + 1:] - sums[:-2 * radius - 1]) / (2 * radius + 1)
            pixels[row] = np.rint(filtered).astype(np.uint8)
    return Image.fromarray(pixels)


def texture_png(world_dir: str, data: bytes, *, source_path: str | None = None) -> bytes:
    """A clean equirectangular plate, with spherical boundary sampling."""
    from .map_frame import plate_frame
    frame = (plate_frame(world_dir, os.path.relpath(source_path, world_dir))
             if source_path else None)
    with Image.open(io.BytesIO(data)) as original:
        image = original.convert('RGBA')
    if frame:
        image = image.crop((round(frame['x0'] * image.width), round(frame['y0'] * image.height),
                            round(frame['x1'] * image.width), round(frame['y1'] * image.height)))
    land = None
    archive = os.path.join(world_dir, 'world_data.npz')
    if os.path.isfile(archive):
        with np.load(archive, allow_pickle=False) as saved:
            if 'land' in saved.files:
                land = np.asarray(saved['land'], dtype=bool).copy()
                # Solved inland water is not an ocean seam to reconcile.
                for name in ('lake', 'salt_pan'):
                    if name in saved.files:
                        land |= np.asarray(saved[name], dtype=bool)
    output = io.BytesIO()
    spherical_pixels(image, land).save(output, format='PNG')
    return output.getvalue()
