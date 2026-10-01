"""What an author wants from a map they import, chosen before anything is built.

The competitive plan asked for the import door to offer its outcomes plainly
instead of always doing one thing. There are four, and a file offers the ones
it can honour:

* **reconstruct** -- CartoVox rebuilds a simulated world from the map: a
  picture's tones are read onto a real planet's height curve, relief is
  raised where the map has none, and ice and rivers wear the surface. What
  every import did before the choice existed, and still the default.
* **as_supplied** -- the author's land and heights come through as they are.
  The tones are read straight onto the height range from the water line, and
  the imported ground is held against glacial and river wear; climate,
  rivers, biomes and settlements run on it without reshaping it. Offered when
  the map carries heights of its own.
* **picture** -- the world is still rebuilt from the map, and opens on the
  author's own picture as its map (``imported_map``), with the simulation
  beneath it for lore, travel and tracking. Offered for pictures.
* **project** -- a file that already carries a world's structure (an Azgaar
  full export, a GeoJSON with named features) is taken as that world: its
  states, towns, rivers and routes, and no settlements of CartoVox's own
  invention beside them. Azgaar heights come through as supplied.

Each outcome is a handful of ordinary settings, so a rebuild, a reseed or a
recipe carries it without knowing it was ever chosen: ``terrain_ground``,
``civilisation`` and ``n_minor_realms`` in the config, ``home_view`` in the
presentation.
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Mapping, Optional

OUTCOMES = ("reconstruct", "as_supplied", "picture", "project")
DEFAULT = "reconstruct"

#: Readings whose tones or values are the author's heights.
HEIGHT_KINDS = ("heightfield", "elevation-metres", "hypsometric-map")
#: Upload names a picture can be kept from (the imported-map sheet reads these).
PICTURE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp", ".gif")

LABELS = {
    "reconstruct": "Rebuild a world from my map",
    "as_supplied": "Keep my land and heights as they are",
    "picture": "Keep my picture as the map",
    "project": "Import the project's own places",
}


def _structure(geometry: Optional[Mapping[str, Any]]) -> Dict[str, int]:
    carried = (geometry or {}).get("carried") or {}
    return {key: int(carried.get(key) or 0)
            for key in ("realms", "cities", "rivers", "roads", "sea_lanes", "labels")}


def options(result: Mapping[str, Any], *, filename: str = "", drawn: bool = False
            ) -> List[Dict[str, Any]]:
    """Every outcome with whether this file can have it, and why not.

    ``result`` is an inspection (or the facts a prepared import recorded):
    ``using_kind``, ``guides`` and ``geojson_geometry`` are read.
    """
    kind = str(result.get("using_kind") or "")
    layers = ((result.get("guides") or {}).get("layers") or {})
    geometry = result.get("geojson_geometry") or {}
    structure = _structure(geometry)
    extension = os.path.splitext(str(filename or ""))[1].lower()
    has_heights = kind in HEIGHT_KINDS or "height" in layers
    is_picture = extension in PICTURE_EXTENSIONS and not drawn
    structured = any(structure.values())
    source = str(geometry.get("source") or "")
    rows = [
        {"id": "reconstruct", "label": LABELS["reconstruct"], "available": True,
         "note": ("CartoVox reads your coastline and rebuilds the ground from it: "
                  "heights are fitted to a real planet's, relief is raised where "
                  "the map has none, and ice and rivers wear the surface.")},
        {"id": "as_supplied", "label": LABELS["as_supplied"], "available": has_heights,
         "note": ("Your coastline and heights come through as they are. Climate, "
                  "rivers, biomes and settlements are simulated on them without "
                  "reshaping them; rivers drawn on your map are not cut in, the "
                  "water runs where your heights send it."),
         "reason": (None if has_heights else
                    "This map has no heights of its own to keep: read as a "
                    "coastline, its relief is CartoVox's either way. Add a "
                    "heightmap guide, or read it as a heightmap, to keep yours.")},
        {"id": "picture", "label": LABELS["picture"], "available": is_picture,
         "note": ("The world is built from your map as usual and opens on your own "
                  "picture, placed where the import put it, so pins, journeys and "
                  "lore sit over the map you made."),
         "reason": (None if is_picture else
                    "Only a picture can be kept as the map; this file is data.")},
        {"id": "project", "label": LABELS["project"], "available": structured,
         "note": ((("Your Azgaar world as it stands: its heights as supplied, its "
                    if source == "azgaar" else "The file's ")
                   + "states, towns, rivers and roads become this world's, and "
                     "CartoVox invents no settlements or realms of its own beside them.")),
         "reason": (None if structured else
                    "Only a project file that carries places -- an Azgaar full "
                    "export, or a GeoJSON with named towns, borders, rivers or "
                    "roads -- can be imported as its own world.")},
    ]
    if structured:
        rows[-1]["carries"] = structure
    return rows


def resolve(outcome: Any, result: Mapping[str, Any], *, filename: str = "",
            drawn: bool = False) -> Optional[Dict[str, Any]]:
    """The recorded outcome for a prepared import, or None for reconstruct.

    None keeps a reconstructed import's recipe exactly as it always was.
    Raises ValueError when the file cannot have the outcome asked for.
    """
    choice = str(outcome or DEFAULT)
    if choice not in OUTCOMES:
        raise ValueError("Import outcome must be reconstruct, as_supplied, "
                         "picture or project")
    if choice == DEFAULT:
        return None
    row = next(item for item in options(result, filename=filename, drawn=drawn)
               if item["id"] == choice)
    if not row["available"]:
        raise ValueError(row["reason"])
    record: Dict[str, Any] = {"choice": choice, "label": row["label"]}
    kind = str(result.get("using_kind") or "")
    if choice == "as_supplied" or (choice == "project" and kind in HEIGHT_KINDS):
        record["ground"] = "as_supplied"
    if choice == "project":
        record["civilisation"] = "authored"
        record["source"] = str((result.get("geojson_geometry") or {}).get("source") or "")
        if _structure(result.get("geojson_geometry")).get("realms"):
            # With the file's borders drawn, the minor-realm count is exact:
            # none of CartoVox's own beside the file's states.
            record["minor_realms"] = 0
    if choice == "picture":
        record["home_view"] = "imported_map"
    return record


def config_fields(report: Mapping[str, Any]) -> Dict[str, Any]:
    """The config an import's recorded outcome sets; empty for reconstruct."""
    record = report.get("outcome") if isinstance(report, Mapping) else None
    if not isinstance(record, Mapping):
        return {}
    fields: Dict[str, Any] = {}
    if record.get("ground") == "as_supplied":
        fields["terrain_ground"] = "as_supplied"
    if record.get("civilisation") == "authored":
        fields["civilisation"] = "authored"
    if record.get("minor_realms") == 0:
        fields["n_minor_realms"] = 0
    return fields


def brought_roads(report: Mapping[str, Any], kind: str = "road") -> int:
    """How many roads (or, with ``kind="sea_lane"``, sea lanes) a drawing or
    a map file brought to the world."""
    drawn = report.get("drawn_canvas") if isinstance(report, Mapping) else None
    if not isinstance(drawn, Mapping):
        return 0
    key = "sea_lanes" if kind == "sea_lane" else "roads"
    return int(drawn.get(f"{kind}_count") or len(drawn.get(key) or []))


def road_fields(report: Mapping[str, Any], cfg: Any) -> Dict[str, Any]:
    """Which roads a world built from this import gets, when nobody said.

    The roads the drawing or the file brought are always the world's: they
    become its applied edits on the first build (world/recipe_roads.py) and
    are laid as drawn. Generated roads follow who invents the places. Where
    CartoVox invents towns (the full peoples), they need roads between them,
    and the generated network runs beside the author's own. Where only the
    author's places are settled -- the project's own places, or "Only the
    realms and places I make" -- an author who drew their roads has drawn
    the network, so it is "Only the roads I draw". Sea lanes the file
    brought (an Azgaar map's sea routes) are decided the same way: "Only my
    sea lanes". Either is one switch under Realms & settlements afterwards.
    """
    if str(cfg.civilisation) != "authored":
        return {}
    fields: Dict[str, Any] = {}
    if brought_roads(report):
        fields["build_roads"] = False
    if brought_roads(report, "sea_lane"):
        fields["build_sea_lanes"] = False
    return fields


def presentation_fields(report: Mapping[str, Any]) -> Dict[str, Any]:
    """The presentation an import's recorded outcome sets; empty unless chosen."""
    record = report.get("outcome") if isinstance(report, Mapping) else None
    if isinstance(record, Mapping) and record.get("home_view") == "imported_map":
        return {"home_view": "imported_map"}
    return {}


def report_rows(record: Optional[Mapping[str, Any]]) -> List[Dict[str, str]]:
    """The import report's preserved rows for a chosen outcome."""
    if not isinstance(record, Mapping):
        return []
    rows: List[Dict[str, str]] = []
    if record.get("ground") == "as_supplied":
        rows.append({"what": "Ground as supplied", "detail": (
            "Your land and heights are kept as they came in: read straight from "
            "the water line, with no planet height curve, generated valleys, "
            "glacial and river wear, or channels cut for your map's rivers inside "
            "your map.")})
    if record.get("home_view"):
        rows.append({"what": "Your picture as the map", "detail": (
            "The world opens on your own picture, placed where the import put it.")})
    if record.get("civilisation") == "authored":
        rows.append({"what": "The project's own places", "detail": (
            "Only the towns, capitals and realms in the file are settled; CartoVox "
            "invents none beside them. If the file has roads, they are the world's "
            "roads and CartoVox routes none of its own.")})
    return rows
