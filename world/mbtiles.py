"""The world sheet as an MBTiles tile pyramid, or the same tiles in folders.

MBTiles is one SQLite file of 256-pixel tiles in Web Mercator, zoom level by
zoom level, that QGIS, tile servers and offline map apps open directly. The
same pyramid also comes as a zip of ``{z}/{x}/{y}.jpg`` folders (the "XYZ"
or slippy-map layout), which a web map (Leaflet, OpenLayers, MapLibre) or a
static file host serves as it is, with a TileJSON file and a note. The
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
import json
import math
import os
import sqlite3
import tempfile
import zipfile
from typing import Any, Dict, Iterator, Tuple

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


def _mercator(world_dir: str, source: str) -> Tuple[Image.Image, str]:
    """The saved sheet laid on the Web Mercator square, and where it came from."""
    sheet, relative = _sheet(world_dir, source, max_width=TILE * 2 ** MAX_ZOOM)
    return reproject_equirectangular_image(sheet, width=sheet.width), relative


def _note(source: str, world_name: str, radius_km: float | None) -> str:
    return (f"{SOURCES[source][0]} of {world_name}, exported by CartoVox. Tiles lay "
            "this world's own degrees of latitude and longitude on the Web Mercator "
            "square" + (f"; its radius is {radius_km:,.0f} km, so a distance measured "
                        "by a tool that assumes Earth is off by the ratio of the two radii"
                        if radius_km else "") + ". Latitudes beyond 85.05° are not shown.")


def _tiles(mercator: Image.Image, max_zoom: int) -> Iterator[Tuple[int, int, int, bytes]]:
    """Every tile as (zoom, column, row from the north, JPEG bytes)."""
    for zoom in range(max_zoom + 1):
        count = 2 ** zoom
        level = mercator.resize((TILE * count, TILE * count), Image.Resampling.LANCZOS)
        for x in range(count):
            for y in range(count):
                stream = io.BytesIO()
                level.crop((x * TILE, y * TILE, (x + 1) * TILE, (y + 1) * TILE)).save(
                    stream, format="JPEG", quality=JPEG_QUALITY)
                yield zoom, x, y, stream.getvalue()


def build(world_dir: str, target: str, source: str = "relief",
          world_name: str = "World", radius_km: float | None = None) -> Dict[str, Any]:
    """Write the pyramid to ``target`` and say what went into it."""
    mercator, relative = _mercator(world_dir, source)
    layout = plan(mercator.width)
    note = _note(source, world_name, radius_km)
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
            # MBTiles numbers rows from the south (TMS), XYZ from the north.
            connection.executemany("INSERT INTO tiles VALUES (?, ?, ?, ?)", (
                (zoom, x, 2 ** zoom - 1 - y, data)
                for zoom, x, y, data in _tiles(mercator, layout["max_zoom"])))
            connection.commit()
        finally:
            connection.close()
        replace_file(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return {"source": relative, "mercator_width": mercator.width, **layout,
            "bytes": os.path.getsize(target)}


#: What the tile folder's own note says, beside its TileJSON.
XYZ_README = """{name}

Map tiles in the XYZ (slippy map) layout: {{z}}/{{x}}/{{y}}.jpg, 256 pixels,
Web Mercator, rows counted from the north. Zoom levels {min_zoom} to {max_zoom}.

Serve the folder from any web host and point a web map at it, for example
Leaflet: L.tileLayer('tiles/{{z}}/{{x}}/{{y}}.jpg', {{maxNativeZoom: {max_zoom}}})
QGIS: Layer > Add XYZ Layer, with file:///path/to/tiles/{{z}}/{{x}}/{{y}}.jpg

{note}
"""


def build_xyz(world_dir: str, target: str, source: str = "relief",
              world_name: str = "World", radius_km: float | None = None) -> Dict[str, Any]:
    """The same pyramid as a zip of ``tiles/{z}/{x}/{y}.jpg``, with a TileJSON
    file and a note, written to ``target``."""
    mercator, relative = _mercator(world_dir, source)
    layout = plan(mercator.width)
    note = _note(source, world_name, radius_km)
    name = f"{world_name} — {SOURCES[source][0]}"
    limit = round(WEB_MERCATOR_MAX_LAT, 6)
    tilejson = {"tilejson": "3.0.0", "name": name, "description": note,
                "attribution": "CartoVox", "scheme": "xyz", "format": "jpg",
                "tiles": ["tiles/{z}/{x}/{y}.jpg"],
                "minzoom": layout["min_zoom"], "maxzoom": layout["max_zoom"],
                "bounds": [-180, -limit, 180, limit], "center": [0, 0, layout["min_zoom"]]}
    fd, temporary = tempfile.mkstemp(dir=os.path.dirname(target) or ".", suffix=".tmp")
    os.close(fd)
    try:
        # The tiles are JPEGs already; storing them saves the time a second
        # compression would not.
        with zipfile.ZipFile(temporary, "w", zipfile.ZIP_STORED) as archive:
            for zoom, x, y, data in _tiles(mercator, layout["max_zoom"]):
                archive.writestr(f"tiles/{zoom}/{x}/{y}.jpg", data)
            archive.writestr("tiles.json", json.dumps(tilejson, ensure_ascii=False, indent=2) + "\n",
                             compress_type=zipfile.ZIP_DEFLATED)
            archive.writestr("README.txt", XYZ_README.format(name=name, note=note, **layout),
                             compress_type=zipfile.ZIP_DEFLATED)
        replace_file(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return {"source": relative, "mercator_width": mercator.width, **layout,
            "bytes": os.path.getsize(target)}
