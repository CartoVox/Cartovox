"""The world sheet as an MBTiles tile pyramid.

MBTiles is one SQLite file of 256-pixel tiles in Web Mercator, zoom level by
zoom level, that QGIS, tile servers and offline map apps open directly. The
pyramid is cut from the sharpest clean copy of a saved whole-world sheet
(the same one the interactive map embeds), reprojected with the app's own
Mercator (`world.projection`), and stops at the zoom whose width the sheet
can actually fill: no tile is upscaled.

Tile coordinates are this world's own degrees laid on the Web Mercator
square, so a tool that measures distance assumes Earth's radius; the file's
description says so, as the KML export does. Poleward of 85.05° is not in
Mercator at all.
"""

from __future__ import annotations

import io
import math
import os
import sqlite3
import tempfile
from typing import Any, Dict

from PIL import Image

from .interactive_map import SOURCES, _sheet
from .projection import WEB_MERCATOR_MAX_LAT, reproject_equirectangular_image
from .windows_safe import replace_file

TILE = 256
#: The deepest zoom offered. Level 6 is 4,096 tiles; beyond it the file grows
#: past what a saved sheet can fill at any tier CartoVox draws.
MAX_ZOOM = 6
JPEG_QUALITY = 88


def plan(width: int) -> Dict[str, int]:
    """Zoom levels and tile count for a Mercator square ``width`` pixels wide."""
    zoom = 0
    while zoom < MAX_ZOOM and TILE * 2 ** (zoom + 1) <= width:
        zoom += 1
    return {"min_zoom": 0, "max_zoom": zoom,
            "tiles": sum(4 ** level for level in range(zoom + 1))}


def build(world_dir: str, target: str, source: str = "relief",
          world_name: str = "World", radius_km: float | None = None) -> Dict[str, Any]:
    """Write the pyramid to ``target`` and say what went into it."""
    sheet, relative = _sheet(world_dir, source, max_width=TILE * 2 ** MAX_ZOOM)
    mercator = reproject_equirectangular_image(sheet, width=sheet.width)
    layout = plan(mercator.width)
    note = (f"{SOURCES[source][0]} of {world_name}, exported by CartoVox. Tiles lay "
            "this world's own degrees of latitude and longitude on the Web Mercator "
            "square" + (f"; its radius is {radius_km:,.0f} km, so a distance measured "
                        "by a tool that assumes Earth is off by the ratio of the two radii"
                        if radius_km else "") + ". Latitudes beyond 85.05° are not shown.")
    limit = round(WEB_MERCATOR_MAX_LAT, 6)
    metadata = {
        "name": f"{world_name} — {SOURCES[source][0]}",
        "format": "jpg", "type": "baselayer", "version": "1",
        "description": note, "attribution": "CartoVox",
        "bounds": f"-180,{-limit},180,{limit}", "center": "0,0,1",
        "minzoom": str(layout["min_zoom"]), "maxzoom": str(layout["max_zoom"]),
    }
    fd, temporary = tempfile.mkstemp(dir=os.path.dirname(target) or ".", suffix=".tmp")
    os.close(fd)
    try:
        connection = sqlite3.connect(temporary)
        try:
            connection.execute("CREATE TABLE metadata (name TEXT, value TEXT)")
            connection.execute("CREATE TABLE tiles (zoom_level INTEGER, tile_column INTEGER, "
                               "tile_row INTEGER, tile_data BLOB)")
            connection.execute("CREATE UNIQUE INDEX tile_index ON tiles "
                               "(zoom_level, tile_column, tile_row)")
            connection.executemany("INSERT INTO metadata VALUES (?, ?)", metadata.items())
            for zoom in range(layout["max_zoom"] + 1):
                count = 2 ** zoom
                level = mercator.resize((TILE * count, TILE * count), Image.Resampling.LANCZOS)
                rows = []
                for x in range(count):
                    for y in range(count):
                        stream = io.BytesIO()
                        level.crop((x * TILE, y * TILE, (x + 1) * TILE, (y + 1) * TILE)).save(
                            stream, format="JPEG", quality=JPEG_QUALITY)
                        # MBTiles numbers rows from the south (TMS), XYZ from the north.
                        rows.append((zoom, x, count - 1 - y, stream.getvalue()))
                connection.executemany("INSERT INTO tiles VALUES (?, ?, ?, ?)", rows)
            connection.commit()
        finally:
            connection.close()
        replace_file(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return {"source": relative, "mercator_width": mercator.width, **layout,
            "bytes": os.path.getsize(target)}
