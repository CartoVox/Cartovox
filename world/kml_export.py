"""The world's named places, routes and modelled deposits as KML.

Current deposit-model points carry their prospect/status provenance separately.
Every gazetteer entry that has a position becomes a placemark: settlements,
realms at their seat, ranges, rivers, lakes, seas and the rest at the point
the gazetteer already uses for them. Every road and sea lane becomes a line,
in a Roads folder (the author's roads -- drawn in the Sculptor, on the blank
canvas or brought by an imported map -- apart from the generated ones) and a
Sea lanes folder (the author's drawn or imported lanes apart likewise), named
and ranked as the GeoJSON export names them, and cut
at the date line so a globe draws it the short way round. The file is for
globe and GIS tools (Google Earth, QGIS, Marble), which read longitude and
latitude on Earth's ellipsoid; the coordinates are this world's own degrees,
so positions are right and any distance such a tool measures is scaled by
Earth's radius over this world's. The document says so.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence
from xml.sax.saxutils import escape

from . import gazetteer as gz

KML_NAMESPACE = "http://www.opengis.net/kml/2.2"


def _text(value: Any) -> str:
    # XML 1.0 has no place for most control characters; a name never needs them.
    cleaned = "".join(ch for ch in str(value or "") if ch in "\t\n\r" or ord(ch) >= 32)
    return escape(cleaned)


#: Line styles, as KML colours (aabbggrr): the map's road brown, its sea blue.
ROUTE_STYLES = {
    "road-trunk": ("ff41628b", 3.0),
    "road-spur": ("ff41628b", 2.0),
    "road-track": ("cc41628b", 1.2),
    "sea-lane": ("ff9b7d54", 1.5),
}
RANKS = {"trunk": "Trunk road", "spur": "Road", "track": "Track"}
#: Roads of a kind beyond the ranks, and railways (world/route_kinds.py);
#: written into a document only when it has one.
KIND_STYLES = {
    "road-royal": ("ff1e3a5a", 3.4),
    "road-cart": ("ff4a6886", 1.6),
    "road-pass": ("ff2a3f8a", 2.0),
    "road-causeway": ("ff6b6559", 2.4),
    "road-footpath": ("ff364a5e", 1.0),
    "road-old": ("aa78858f", 1.4),
    "railway-mainline": ("ff1c2024", 2.6),
    "railway-branch": ("ff1c2024", 1.6),
    "river-service": ("ff6e5d13", 2.4),
    # The author's walls (world/walls.py), in each kind's own ink.
    "wall-great_wall": ("ff373f4a", 4.0),
    "wall-sea_wall": ("ff50432e", 3.6),
    "wall-earthwork": ("ff2c4d6b", 2.6),
}


def split_at_antimeridian(points: Sequence[Sequence[float]]) -> List[List[List[float]]]:
    """A line of [lon, lat] points, cut where it crosses the date line.

    Each piece ends exactly on the meridian (at +180 or -180, the latitude
    found along the step that crossed), so the pieces meet there and no
    globe joins them the long way round.
    """
    pieces: List[List[List[float]]] = [[]]
    previous = None
    for point in points:
        lon, lat = float(point[0]), float(point[1])
        if not (math.isfinite(lon) and math.isfinite(lat)):
            continue
        lon = ((lon + 180.0) % 360.0) - 180.0 if abs(lon) > 180.0 else lon
        if previous is not None and abs(lon - previous[0]) > 180.0:
            edge = 180.0 if previous[0] > 0 else -180.0
            across = lon + (360.0 if edge > 0 else -360.0)
            share = (edge - previous[0]) / (across - previous[0]) if across != previous[0] else 0.5
            middle = previous[1] + share * (lat - previous[1])
            pieces[-1].append([edge, middle])
            pieces.append([[-edge, middle]])
        pieces[-1].append([lon, lat])
        previous = (lon, lat)
    return [piece for piece in pieces if len(piece) >= 2]


def _route_points(geometry: Mapping[str, Any]) -> List[List[float]]:
    """A route's points in order: a seam-split MultiLineString joined again."""
    kind = geometry.get("type")
    coordinates = geometry.get("coordinates") or []
    lines = ([coordinates] if kind == "LineString"
             else list(coordinates) if kind == "MultiLineString" else [])
    points: List[List[float]] = []
    for line in lines:
        for point in line or []:
            try:
                points.append([float(point[0]), float(point[1])])
            except (TypeError, ValueError, IndexError):
                continue
    return points


def _coordinates(piece: Sequence[Sequence[float]]) -> str:
    return " ".join(f"{lon:.5f},{lat:.5f},0" for lon, lat in piece)


def _route_placemark(properties: Mapping[str, Any], pieces: List[List[List[float]]],
                     *, sea: bool, author: bool, rail: bool = False, wall: bool = False,
                     river_service: bool = False) -> str:
    from .route_kinds import RAIL_KIND_LABELS, ROAD_KIND_LABELS, WALL_KIND_LABELS, rail_kind, wall_kind
    rank = str(properties.get("route_class") or ("sea_lane" if sea else "spur"))
    kind = str(properties.get("road_kind") or "")
    if wall:
        rank = wall_kind(properties.get("wall_kind"))
        style, words = f"wall-{rank}", [WALL_KIND_LABELS[rank]]
    elif river_service:
        rank = "river_service"
        style, words = "river-service", ["River service"]
        direction = str(properties.get("direction") or "both")
        if direction != "both":
            words.append(direction)
    elif rail:
        rank = rail_kind(rank)
        style, words = f"railway-{rank}", [RAIL_KIND_LABELS[rank]]
    elif kind in ROAD_KIND_LABELS and f"road-{kind}" in KIND_STYLES:
        style, words = f"road-{kind}", [ROAD_KIND_LABELS[kind]]
    else:
        style = "sea-lane" if sea else f"road-{rank if rank in RANKS else 'spur'}"
        words = ["Sea lane" if sea else RANKS.get(rank, "Road")]
    if author:
        words.append("yours")
    length = properties.get("length_km")
    if isinstance(length, (int, float)) and math.isfinite(length):
        words.append(f"{length:,.0f} km")
    data = {"cartovox_id": properties.get("id"), "rank": rank,
            "kind": kind or None,
            "source": "author" if author else "generated",
            "origin": properties.get("origin")}
    if river_service:
        data["direction"] = str(properties.get("direction") or "both")
        reaches = properties.get("reaches")
        if isinstance(reaches, list) and reaches:
            data["reaches"] = ",".join(str(int(r)) for r in reaches)
    if isinstance(length, (int, float)):
        data["length_km"] = length
    extended = "".join(f'<Data name="{key}"><value>{_text(value)}</value></Data>'
                       for key, value in data.items() if value is not None)
    lines = "".join(
        "<LineString><tessellate>1</tessellate>"
        f"<coordinates>{_coordinates(piece)}</coordinates></LineString>"
        for piece in pieces)
    geometry = lines if len(pieces) == 1 else f"<MultiGeometry>{lines}</MultiGeometry>"
    return ("        <Placemark>\n"
            f"          <name>{_text(properties.get('name') or properties.get('id'))}</name>\n"
            f"          <description>{_text(' · '.join(words))}</description>\n"
            f"          <styleUrl>#{style}</styleUrl>\n"
            f"          <ExtendedData>{extended}</ExtendedData>\n"
            f"          {geometry}\n"
            "        </Placemark>\n")


def _route_folders(features: Sequence[Mapping[str, Any]]) -> tuple[List[str], Dict[str, int]]:
    """The Roads and Sea lanes folders, and how many lines each holds."""
    groups: Dict[str, List[str]] = {"author": [], "generated": [],
                                    "sea_author": [], "sea": [], "rail": [], "river_service": []}
    for feature in features:
        properties = feature.get("properties") or {}
        kind = properties.get("type")
        if kind not in ("Road", "Sea Lane", "Railway", "River Service", "Wall"):
            continue
        pieces = split_at_antimeridian(_route_points(feature.get("geometry") or {}))
        if not pieces:
            continue
        if kind == "Wall":
            groups.setdefault("wall", []).append(_route_placemark(
                properties, pieces, sea=False, author=True, wall=True))
            continue
        if kind == "Railway":
            groups["rail"].append(_route_placemark(properties, pieces, sea=False,
                                                   author=True, rail=True))
            continue
        if kind == "River Service":
            groups["river_service"].append(_route_placemark(properties, pieces, sea=False,
                                                            author=True, river_service=True))
            continue
        sea = kind == "Sea Lane"
        author = properties.get("source") == "author"
        group = ("sea_author" if author else "sea") if sea else (
            "author" if author else "generated")
        groups[group].append(_route_placemark(properties, pieces, sea=sea, author=author))
    parts: List[str] = []
    for title, kinds in (("Roads", (("author", "Your roads"), ("generated", "Generated roads"))),
                         ("Sea lanes", (("sea_author", "Your sea lanes"),
                                        ("sea", "Generated sea lanes"))),
                         ("Railways", (("rail", "Your railways"),)),
                         ("River Services", (("river_service", "Your river services"),)),
                         ("Walls", (("wall", "Your walls"),))):
        if not any(groups.get(key) for key, _label in kinds):
            continue
        parts.append(f"    <Folder>\n      <name>{title}</name>\n")
        for key, label in kinds:
            if groups[key]:
                parts.append(f"      <Folder>\n        <name>{label}</name>\n")
                parts.extend(groups[key])
                parts.append("      </Folder>\n")
        parts.append("    </Folder>\n")
    counts = {"roads": len(groups["author"]) + len(groups["generated"]),
              "your_roads": len(groups["author"]),
              "sea_lanes": len(groups["sea_author"]) + len(groups["sea"]),
              "your_sea_lanes": len(groups["sea_author"])}
    if groups["rail"]:
        counts["railways"] = len(groups["rail"])
    if groups["river_service"]:
        counts["river_services"] = len(groups["river_service"])
    if groups.get("wall"):
        counts["walls"] = len(groups["wall"])
    return parts, counts


def _deposit_model(world_dir: str) -> Dict[str, Any] | None:
    """The current deposit model, or None for a world with no numerical archive."""
    from . import deposits

    if not (Path(world_dir) / "world_data.npz").exists():
        return None
    return deposits.world_deposits(world_dir, write_cache=False)


def _deposit_folders(result: Dict[str, Any] | None) -> tuple[List[str], Dict[str, Any]]:
    """Export the current deposit model's points, never stale map annotations."""
    from . import deposits

    if result is None:
        return [], {"status": "unavailable", "count": None,
                    "reason": "Deposit locations are unavailable: no numerical world archive was saved."}
    if (type(result.get("schema_version")) is not int or result["schema_version"] != deposits.SCHEMA_VERSION
            or type(result.get("rules_version")) is not int or result["rules_version"] != deposits.RULES_VERSION
            or not isinstance(result.get("deposits"), list)):
        raise ValueError("Deposit export has unsupported source schema or rules")
    groups: Dict[str, List[str]] = {"worked": [], "known": [], "undiscovered": []}
    kinds = {row["id"]: row for row in result.get("kinds") or [] if isinstance(row, Mapping)}
    identities = set()
    for record in result.get("deposits") or []:
        if not isinstance(record, Mapping):
            raise ValueError("Deposit export has an invalid source record")
        identity, mineral, status = record.get("id"), record.get("mineral"), record.get("status")
        if (not isinstance(identity, str) or not identity or identity in identities
                or (mineral not in deposits.MINERALS_BY_ID and mineral not in kinds) or status not in groups
                or type(record.get("worked")) is not bool
                or record["worked"] != (status == "worked")
                or record.get("grade") not in deposits.GRADES or record.get("size") not in deposits.SIZES
                or ("offshore" in record and type(record["offshore"]) is not bool)):
            raise ValueError("Deposit export has invalid or repeated source identity/status")
        identities.add(identity)
        lat, lon = record.get("lat"), record.get("lon")
        if (type(lat) not in (int, float) or type(lon) not in (int, float)
                or not math.isfinite(lat) or not math.isfinite(lon)
                or not -90 <= lat <= 90 or not -180 <= lon <= 180):
            raise ValueError(f"Deposit {identity} has invalid geographic coordinates")
        spec = deposits.spec_of(mineral, kinds)
        label = record.get("label") or record.get("name") or f"Undiscovered {spec['name'].lower()}"
        words = [record.get("mineral_name") or spec["name"], "Worked site" + ("" if record.get("author_status") else " (modelled reach)")
                 if status == "worked" else "Known, not worked" if status == "known"
                 else "Undiscovered prospect", record.get("reason")]
        if record.get("secret"):
            words.append("Hidden from players")
        if record.get("notes"):
            words.append(record["notes"])
        if record.get("offshore"):
            words.append("Offshore")
        data = {"cartovox_id": identity, "kind": "Deposit", "mineral": mineral,
                "group": spec["group"], "status": status,
                "grade": record.get("grade"), "size": record.get("size"),
                "reason": record.get("reason"), "offshore": bool(record.get("offshore")),
                "provenance": "author edit" if record.get("edit_id") else "modelled potential",
                "secret": True if record.get("secret") else None, "deposit_rules_version": result.get("rules_version"),
                "limits": "Geology-based prospect; not measured reserves, output or extraction."}
        if record.get("offshore") and record.get("depth_m") is not None:
            depth = record["depth_m"]
            if type(depth) not in (int, float) or not math.isfinite(depth) or depth < 0:
                raise ValueError(f"Deposit {identity} has invalid sea-floor depth")
            data["sea_floor_depth_m"] = depth
        extended = "".join(f'<Data name="{key}"><value>{_text(value)}</value></Data>'
                           for key, value in data.items() if value is not None)
        groups[status].append(
            "      <Placemark>\n"
            f"        <name>{_text(label)}</name>\n"
            f"        <description>{_text(' · '.join(str(word) for word in words if word))}</description>\n"
            f"        <styleUrl>#deposit-{'undiscovered' if status == 'known' else status}</styleUrl>\n"
            f"        <ExtendedData>{extended}</ExtendedData>\n"
            f"        <Point><altitudeMode>clampToGround</altitudeMode><coordinates>{lon:.8f},{lat:.8f},0</coordinates></Point>\n"
            "      </Placemark>\n")
    parts = []
    if identities:
        parts.extend([
            "    <Folder>\n      <name>Deposits</name>\n",
            "      <description>Modelled mineral and fuel prospects. Worked means within modelled settlement or road reach; reserves and production are not measured.</description>\n",
        ])
        for status, title in (("worked", "Worked sites"), ("known", "Known, not worked"),
                              ("undiscovered", "Undiscovered prospects")):
            if groups[status]:
                parts.append(f"      <Folder><name>{title}</name>\n")
                parts.extend(groups[status])
                parts.append("      </Folder>\n")
        parts.append("    </Folder>\n")
    return parts, {"status": "available", "count": len(identities),
                   "worked": len(groups["worked"]), "undiscovered": len(groups["undiscovered"]),
                   **({"known": len(groups["known"])} if groups["known"] else {})}


def places_kml(world_dir: str) -> Dict[str, Any]:
    """Read names, routes and deposits from one consistent document snapshot.

    The document lock is app-wide, and placing a world's deposits takes
    seconds the first time: held through that, a save in any other world
    failed as busy. So the deposits are placed unlocked, and kept only if
    none of the files they read changed by the time the lock is held.
    """
    from .deposits import fingerprint
    from .document_lock import document_lock
    for _attempt in range(3):
        key = fingerprint(world_dir)
        model = _deposit_model(world_dir)
        _warm_underworld(world_dir)
        with document_lock(world_dir, timeout=None):
            if fingerprint(world_dir) == key:
                return _places_kml(world_dir, model)
    # Saved over three times while placing: place them under the lock.
    with document_lock(world_dir, timeout=None):
        return _places_kml(world_dir, _deposit_model(world_dir))


def _warm_underworld(world_dir: str) -> None:
    """Place the underworld the gazetteer lists, unlocked: it reads the
    deposits and the geosites, and placing it the first time under the
    app-wide lock would block saves in every other world as the deposits
    once did. Under the lock it is then read from memory."""
    if not (Path(world_dir) / "world_data.npz").exists():
        return
    try:
        from .underworld import world_underworld
        world_underworld(world_dir, write_cache=False)
    except (OSError, ValueError, KeyError, TypeError):
        pass  # the gazetteer leaves an unreadable underworld out on its own


def _places_kml(world_dir: str, model: Dict[str, Any] | None) -> Dict[str, Any]:
    """The KML document and its named-place, route and deposit counts."""
    index = gz.build_gazetteer_index(world_dir, write_cache=False)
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
    deposit_parts, deposit_counts = _deposit_folders(model)
    note = (f"Named places, routes and modelled deposits of {title}, exported by CartoVox. "
            "Coordinates are this world's own "
            f"degrees of latitude and longitude; its radius is {radius:,.0f} km, so a distance "
            "measured by a tool that assumes Earth is off by the ratio of the two radii.")
    if deposit_counts["status"] == "unavailable":
        note += " " + deposit_counts["reason"]
    parts = ['<?xml version="1.0" encoding="UTF-8"?>\n',
             f'<kml xmlns="{KML_NAMESPACE}">\n',
             "  <Document>\n",
             f"    <name>{_text(title)}</name>\n",
             f"    <description>{_text(note)}</description>\n"]
    route_parts, route_counts = _route_folders(world.features)
    used = "".join(route_parts)
    styles = {**ROUTE_STYLES, **{key: value for key, value in KIND_STYLES.items()
                                 if f"<styleUrl>#{key}</styleUrl>" in used}}
    for style, (colour, width) in styles.items():
        parts.append(f'    <Style id="{style}"><LineStyle><color>{colour}</color>'
                     f"<width>{width}</width></LineStyle></Style>\n")
    if deposit_counts.get("count"):
        parts.extend([
            '    <Style id="deposit-worked"><IconStyle><color>ff70a388</color><scale>0.8</scale></IconStyle></Style>\n',
            '    <Style id="deposit-undiscovered"><IconStyle><color>ffaaa6a1</color><scale>0.8</scale></IconStyle></Style>\n',
        ])
    counts: Dict[str, int] = {}
    for kind in sorted(folders, key=lambda value: (order.index(value) if value in order else len(order), value)):
        label = labels.get(kind, kind.title())
        counts[kind] = len(folders[kind])
        parts.append(f"    <Folder>\n      <name>{_text(label)}</name>\n")
        parts.extend(folders[kind])
        parts.append("    </Folder>\n")
    # The author's own words and pins, which are no entry of the gazetteer.
    from .gis_places import label_features, story_pin_features
    for title_of, rows in (("Your labels", label_features(world_dir)),
                           ("Story pins", story_pin_features(world_dir))):
        if not rows:
            continue
        counts[title_of.lower().replace(" ", "_")] = len(rows)
        parts.append(f"    <Folder>\n      <name>{title_of}</name>\n")
        for row in rows:
            about, (lon, lat) = row["properties"], row["geometry"]["coordinates"]
            words = about.get("description") or about.get("kind_label") or ""
            parts.append(
                "      <Placemark>\n"
                f"        <name>{_text(about['name'])}</name>\n"
                f"        <description>{_text(words)}</description>\n"
                f"        <ExtendedData><Data name=\"cartovox_id\"><value>{_text(about['id'])}</value></Data></ExtendedData>\n"
                f"        <Point><coordinates>{lon:.5f},{lat:.5f},0</coordinates></Point>\n"
                "      </Placemark>\n")
        parts.append("    </Folder>\n")
    routes = route_counts
    parts.extend(deposit_parts)
    parts.extend(route_parts)
    parts.append("  </Document>\n</kml>\n")
    return {"kml": "".join(parts), "counts": counts, "routes": routes,
            "deposits": deposit_counts, "world": title}
