"""The world's named places as KML, one folder per kind.

Every gazetteer entry that has a position becomes a placemark: settlements,
realms at their seat, ranges, rivers, lakes, seas and the rest at the point
the gazetteer already uses for them. The file is for globe and GIS tools
(Google Earth, QGIS, Marble), which read longitude and latitude on Earth's
ellipsoid; the coordinates are this world's own degrees, so positions are
right and any distance such a tool measures is scaled by Earth's radius over
this world's. The document says so.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List
from xml.sax.saxutils import escape

from . import gazetteer as gz

KML_NAMESPACE = "http://www.opengis.net/kml/2.2"


def _text(value: Any) -> str:
    # XML 1.0 has no place for most control characters; a name never needs them.
    cleaned = "".join(ch for ch in str(value or "") if ch in "\t\n\r" or ord(ch) >= 32)
    return escape(cleaned)


def places_kml(world_dir: str) -> Dict[str, Any]:
    """The KML document and how many placemarks it holds, per kind."""
    index = gz.build_gazetteer_index(world_dir)
    world = gz._World(world_dir)
    title = str(index.get("world") or "World")
    labels = {row["id"]: row["label"] for row in index.get("kinds") or []}
    order = [row["id"] for row in index.get("kinds") or []]
    folders: Dict[str, List[str]] = {}
    for entry in index["entries"]:
        lat, lon = entry.get("lat"), entry.get("lon")
        if lat is None or lon is None:
            continue
        lat, lon = float(lat), float(lon)
        if not (math.isfinite(lat) and math.isfinite(lon)):
            continue
        description = " · ".join(part for part in (entry.get("kind_label"), entry.get("subtitle")) if part)
        folders.setdefault(entry["kind"], []).append(
            "      <Placemark>\n"
            f"        <name>{_text(entry['name'])}</name>\n"
            f"        <description>{_text(description)}</description>\n"
            f"        <ExtendedData><Data name=\"cartovox_id\"><value>{_text(entry['id'])}</value></Data></ExtendedData>\n"
            f"        <Point><coordinates>{lon:.5f},{lat:.5f},0</coordinates></Point>\n"
            "      </Placemark>\n")
    radius = float(world.radius_km or 6371.0)
    note = (f"Named places of {title}, exported by CartoVox. Coordinates are this world's own "
            f"degrees of latitude and longitude; its radius is {radius:,.0f} km, so a distance "
            "measured by a tool that assumes Earth is off by the ratio of the two radii.")
    parts = ['<?xml version="1.0" encoding="UTF-8"?>\n',
             f'<kml xmlns="{KML_NAMESPACE}">\n',
             "  <Document>\n",
             f"    <name>{_text(title)}</name>\n",
             f"    <description>{_text(note)}</description>\n"]
    counts: Dict[str, int] = {}
    for kind in sorted(folders, key=lambda value: (order.index(value) if value in order else len(order), value)):
        label = labels.get(kind, kind.title())
        counts[kind] = len(folders[kind])
        parts.append(f"    <Folder>\n      <name>{_text(label)}</name>\n")
        parts.extend(folders[kind])
        parts.append("    </Folder>\n")
    parts.append("  </Document>\n</kml>\n")
    return {"kml": "".join(parts), "counts": counts, "world": title}
