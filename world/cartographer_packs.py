"""Curated map-reading workspaces assembled from existing world views."""

from __future__ import annotations

from typing import Any, Dict, Iterable, Mapping


CARTOGRAPHER_PACK_SCHEMA_VERSION = 1

#: Each desk keeps its imaginative name; ``subtitle`` says plainly what kind
#: of work it is for, and is what the Atlas prints under the name.
PACKS = (
    {
        "id": "royal_surveyor", "name": "Royal Surveyor",
        "subtitle": "Physical geography",
        "motto": "Measure first; name second.", "accent": "#d7b15e",
        "description": "A physical and geological reference desk for borders, engineering, mining, and disputed terrain.",
        "primary_view": "style_modern",
        "views": ["relief", "tectonics", "bedrock", "resources", "drainage_basins", "stream_order"],
        "lore_categories": ["capitals", "passes"],
    },
    {
        "id": "bluewater_navigator", "name": "Bluewater Navigator",
        "subtitle": "Maritime routes",
        "motto": "Every coast is a decision.", "accent": "#61b4c4",
        "description": "Sea routes, harbours, winds, tides, currents, islands, and the powers that command them.",
        "primary_view": "style_nautical",
        "views": ["currents", "tides", "wind_midsummer", "wind_midwinter", "lake_regimes", "relief"],
        "lore_categories": ["ports", "capitals", "wonders"],
    },
    {
        "id": "field_naturalist", "name": "Field Naturalist",
        "subtitle": "Climate and ecology",
        "motto": "Climate leaves a handwriting.", "accent": "#83ae72",
        "description": "Ecology, rainfall, ice inheritance, soil, and the environmental limits of settlement.",
        "primary_view": "biomes",
        "views": ["precipitation", "seasonal_temperature", "seasonal_precipitation", "soils", "glacial", "aridity"],
        "lore_categories": ["settlements", "passes"],
    },
    {
        "id": "court_chronicler", "name": "Court Chronicler",
        "subtitle": "Realms and history",
        "motto": "A frontier is a story told by power.", "accent": "#c47e78",
        "description": "Realms, capitals, roads, sacred anomalies, and the story hooks that turn geography into history.",
        "primary_view": "style_realms",
        "views": ["civilization", "relief", "style_tolkien", "style_political"],
        "lore_categories": ["capitals", "ports", "wonders", "story_pins"],
    },
    {
        "id": "monastery_copyist", "name": "Monastery Copyist",
        "subtitle": "Printable bases",
        "motto": "Leave room for the author's hand.", "accent": "#d8d1bf",
        "description": "Quiet printable bases for annotation, painting, hand lettering, and table use.",
        "primary_view": "style_ink",
        "views": ["style_political", "relief", "biomes"],
        "lore_categories": ["capitals", "story_pins"],
    },
    {
        "id": "forbidden_archivist", "name": "Forbidden Archivist",
        "subtitle": "Dark and supernatural",
        "motto": "Record what the daylight refuses.", "accent": "#bd6382",
        "description": "A grim interpretation centred on supernatural pressure, isolation, resources, and dangerous journeys.",
        "primary_view": "style_grimdark",
        "views": ["resources", "glacial", "river_regimes", "civilization", "relief"],
        "lore_categories": ["wonders", "story_pins", "capitals"],
    },
)


def build_cartographer_packs(map_catalog: Mapping[str, Any] | Iterable[dict]) -> Dict[str, Any]:
    """Resolve curated packs against one world's available map catalogue."""
    rows = (map_catalog.get("views") or []) if isinstance(map_catalog, Mapping) else map_catalog
    by_id = {str(row.get("id")): row for row in rows or []}
    packs = []
    for definition in PACKS:
        wanted = [definition["primary_view"], *definition["views"]]
        seen = set()
        views = []
        for view_id in wanted:
            if view_id in seen:
                continue
            seen.add(view_id)
            view = by_id.get(view_id)
            views.append({
                "id": view_id,
                "title": (view or {}).get("title") or view_id.replace("_", " ").capitalize(),
                "available": bool((view or {}).get("available")),
                "url": (view or {}).get("url"),
                "description": (view or {}).get("description"),
            })
        available = sum(1 for row in views if row["available"])
        primary = next((row for row in views if row["id"] == definition["primary_view"]
                        and row["available"]), None)
        primary = primary or next((row for row in views if row["available"]), None)
        packs.append({
            **definition,
            "views": views,
            "available_count": available,
            "view_count": len(views),
            "ready": available > 0,
            "resolved_primary_view": primary["id"] if primary else None,
        })
    return {
        "schema_version": CARTOGRAPHER_PACK_SCHEMA_VERSION,
        "packs": packs,
        "note": "Packs are curated reading desks over one simulation, not alternate generated worlds.",
    }
