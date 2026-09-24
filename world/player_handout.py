"""A map the players can keep: one campaign's player view as an offline page.

The interactive map lists everything the gazetteer lists, and says so; a game
master handing a map to players wants the opposite -- only what the party
knows. A handout is built from one campaign's player view, by the rules the
app's player mode already applies:

* the sheet is the campaign's base map, when it is a whole-world relief or
  biome sheet the campaign shows players;
* a place appears when the campaign shows its category, and a secret (an
  author landmark or a place of power) only once the campaign has revealed it;
* journeys and campaign regions appear only when marked for players;
* the page is titled with the campaign's player title and says its player
  summary.

No place carries its lore summary, notes or anything else written for the
game master: a handout names places, it does not describe them. Hotspots are
left out -- they open the author's scenes and pages, which a handout cannot.
"""

from __future__ import annotations

import html
import math
from typing import Any, Dict, List, Mapping, Optional

from .campaign import load_campaigns
from .interactive_map import SOURCES, _sheet, render_page
from .lore_map import build_lore_overlay

#: What player mode keeps secret until a campaign reveals it.
SECRET_CATEGORIES = ("story_pins", "wonders")
#: Never in a handout.
EXCLUDED_CATEGORIES = ("hotspots",)


def _campaign(world_dir: str, campaign_id: Optional[str]) -> Mapping[str, Any]:
    data = load_campaigns(world_dir)
    wanted = campaign_id or data.get("active_id")
    campaign = next((row for row in data.get("campaigns") or [] if row.get("id") == wanted), None)
    if campaign is None:
        raise KeyError("That campaign is not in this world")
    return campaign


def visible(feature: Mapping[str, Any], campaign: Mapping[str, Any]) -> bool:
    """Player mode's rule for a mapped place."""
    category = feature.get("category")
    if category in EXCLUDED_CATEGORIES or category not in (campaign.get("visible_lore_categories") or []):
        return False
    if category in SECRET_CATEGORIES:
        return feature.get("id") in (campaign.get("revealed_feature_ids") or [])
    return True


def _base(campaign: Mapping[str, Any]) -> str:
    views = list(campaign.get("visible_map_views") or [])
    base = campaign.get("base_map_view")
    if base in SOURCES and base in views:
        return base
    choice = next((view for view in SOURCES if view in views), None)
    if choice is None:
        raise ValueError("This campaign shows players no whole-world relief or biome map, "
                         "which a handout is drawn on. Show one of them to players first.")
    return choice


def _point(lon: float, lat: float, width: int, height: int) -> str:
    return f"{(lon + 180.0) / 360.0 * width:.1f},{(90.0 - lat) / 180.0 * height:.1f}"


def _overlay(campaign: Mapping[str, Any], width: int, height: int, radius_km: float) -> str:
    """Player-visible journeys and regions, drawn over the sheet."""
    parts: List[str] = []
    for track in campaign.get("tracks") or []:
        if not track.get("player_visible", True):
            continue
        coordinates = [pair for pair in track.get("coordinates") or [] if len(pair) >= 2]
        if len(coordinates) < 2:
            continue
        # Split where a journey crosses the date line, as the app draws it.
        runs, run = [], [coordinates[0]]
        for previous, current in zip(coordinates, coordinates[1:]):
            if abs(current[0] - previous[0]) > 180:
                runs.append(run)
                run = []
            run.append(current)
        runs.append(run)
        title = html.escape(str(track.get("title") or "Journey"))
        colour = html.escape(str(track.get("colour") or "#a4412e"))
        paths = "".join(f'<polyline points="{" ".join(_point(lon, lat, width, height) for lon, lat, *_ in run)}"/>'
                        for run in runs if len(run) >= 2)
        parts.append(f'<g class="track" stroke="{colour}"><title>{title}</title>{paths}</g>')
    for region in campaign.get("regions") or []:
        if not region.get("player_visible", True):
            continue
        lat, lon = float(region["lat"]), float(region["lon"])
        degrees = float(region["radius_km"]) / (math.pi * radius_km / 180.0)
        rx = degrees / max(0.05, math.cos(math.radians(lat))) / 360.0 * width
        ry = degrees / 180.0 * height
        centre = _point(lon, lat, width, height).split(",")
        title = html.escape(str(region.get("title") or "Region"))
        parts.append(f'<ellipse class="region" cx="{centre[0]}" cy="{centre[1]}" rx="{rx:.1f}" ry="{ry:.1f}">'
                     f'<title>{title}</title></ellipse>')
    if not parts:
        return ""
    return (f'<svg class="campaign-overlay" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
            f'aria-hidden="true">{"".join(parts)}</svg>')


def build(world_dir: str, campaign_id: Optional[str] = None) -> Dict[str, Any]:
    """The page, and what went into it."""
    campaign = _campaign(world_dir, campaign_id)
    source = _base(campaign)
    sheet, relative = _sheet(world_dir, source)
    overlay = build_lore_overlay(world_dir)
    labels = {row["id"]: row["label"] for row in overlay.get("categories") or []}
    rows = []
    for feature in overlay.get("features") or []:
        if not visible(feature, campaign):
            continue
        rows.append({"id": str(feature["id"]), "name": str(feature.get("name") or ""),
                     "group": str(feature["category"]),
                     "label": labels.get(feature["category"], str(feature["category"])),
                     "summary": "", "lat": round(float(feature["lat"]), 4),
                     "lon": round(float(feature["lon"]), 4)})
    counts: Dict[str, int] = {}
    for row in rows:
        counts[row["group"]] = counts.get(row["group"], 0) + 1
    order = [row["id"] for row in overlay.get("categories") or []]
    groups = [{"id": key, "title": labels.get(key, key), "count": counts[key], "open": True}
              for key in order if counts.get(key)]
    title = str(campaign.get("player_title") or "The known world")
    summary = str(campaign.get("player_summary") or "")
    radius = float((overlay.get("planet") or {}).get("radius_km") or 6371.0)
    data = {"world": title, "map": SOURCES[source][0], "places": rows, "groups": groups,
            "width": sheet.width, "height": sheet.height,
            "subtitle": f"{SOURCES[source][0]} · {len(rows)} known places",
            "intro": summary or "Every pin on the map is a place the party knows. Pick one, or search below."}
    page = render_page(title, sheet, data, _overlay(campaign, sheet.width, sheet.height, radius))
    return {"html": page, "places": len(rows), "source": relative, "campaign": campaign.get("id"),
            "size": [sheet.width, sheet.height], "bytes": len(page.encode("utf-8"))}
