"""A map the players can keep: one campaign's player view as an offline page.

The interactive map lists everything the gazetteer lists, and says so; a game
master handing a map to players wants the opposite -- only what the party
knows. A handout is built from one campaign's player view, by the rules the
app's player mode already applies:

* the sheet is the campaign's base map, when it is a whole-world relief or
  biome sheet the campaign shows players;
* a place appears when the campaign shows its category, and a secret (an
  author landmark or a place of power) only once the campaign has revealed it;
* journeys and campaign regions appear only when marked for players, and so
  do the table's tokens (where each stands now, not where it has been),
  operation arrows and quests (by the words written for players);
* the news the game master has told the players is said, and nothing else
  the living world reads (world/living_world.py);
* the campaign board's cards marked as shown to players are listed (title,
  kind, date and notes; never their links, never a card kept for the GM);
* battles shown to players are listed by their player summary (who met where
  and when, who held the field, how costly; never numbers, modifiers or dice);
* with the campaign's fog on, the map is fogged where the party has not
  been, and a place under the fog is not in the page at all;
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

from . import campaign_battles, campaign_board, campaign_fog
from .campaign import (campaign_calendar, clock_label, load_campaigns, territory_in_force,
                       world_calendar, world_realms)
from .interactive_map import SOURCES, _sheet, render_page
from .lore_map import build_lore_overlay
from .planar_grid import current_sheet

#: What player mode keeps secret until a campaign reveals it: a wreck or
#: a hoard (world/route_sites.py) is a find, not a landmark.
SECRET_CATEGORIES = ("story_pins", "wonders", "wrecks", "hoards")
#: Battles: a campaign's own, shown to players only once that campaign
#: shows them (its battle log's Show players); the Chronicle's wars are
#: the world's history and always shown.
BATTLE_CATEGORY = "battlefields"
#: Never in a handout.
EXCLUDED_CATEGORIES = ("hotspots",)


def _campaign(world_dir: str, campaign_id: Optional[str]) -> Mapping[str, Any]:
    data = load_campaigns(world_dir)
    wanted = campaign_id or data.get("active_id")
    campaign = next((row for row in data.get("campaigns") or [] if row.get("id") == wanted), None)
    if campaign is None:
        raise KeyError("That campaign is not in this world")
    return campaign


def campaign_features(overlay: Mapping[str, Any], campaign: Mapping[str, Any]) -> list:
    """Include the starting settlement when the ordinary overlay omits it."""
    features = overlay.get("features") or []
    start = campaign.get("starting_place")
    if start and not any(row.get("id") == start["id"] for row in features):
        return [*features, start]
    return features


def visible(feature: Mapping[str, Any], campaign: Mapping[str, Any]) -> bool:
    """Player mode's rule for a mapped place."""
    category = feature.get("category")
    start = campaign.get("starting_place") or {}
    is_start = bool(start) and feature.get("id") == start["id"]
    if category in EXCLUDED_CATEGORIES or (
            not is_start and category not in (campaign.get("visible_lore_categories") or [])):
        return False
    if category == BATTLE_CATEGORY:
        # Never another campaign's battle, and never one not yet shown.
        owner = feature.get("campaign_id")
        return bool(feature.get("show_players")) and (not owner or owner == campaign.get("id"))
    if feature.get("secret"):
        # A place its author hid from the players (a hidden deposit's
        # mine) is shown only once the campaign has revealed it.
        if feature.get("id") not in (campaign.get("revealed_feature_ids") or []):
            return False
    if category in SECRET_CATEGORIES:
        # A story pin ticked for players needs no reveal (``show_players``).
        return bool(feature.get("show_players")) \
            or feature.get("id") in (campaign.get("revealed_feature_ids") or [])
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


def _world_point(lon: float, lat: float, width: int, height: int) -> str:
    return f"{(lon + 180.0) / 360.0 * width:.1f},{(90.0 - lat) / 180.0 * height:.1f}"


def _overlay(campaign: Mapping[str, Any], width: int, height: int, radius_km: float,
             realms: Optional[Mapping[str, Mapping[str, str]]] = None, home: Any = None) -> str:
    """The fog, today's known borders, then player-visible journeys, regions and the table.
    ``home`` is a region world's own sheet (world/region_share.py)."""
    parts: List[str] = []

    def _point(lon: float, lat: float, width: int, height: int) -> str:
        if home is None:
            return _world_point(lon, lat, width, height)
        across, down = home.at(lon, lat)
        return f"{across * width:.1f},{down * height:.1f}"

    # A region's sheet is already black wherever the fog lies (HomeMap.concealed).
    fog = campaign_fog.svg_fog(campaign.get("fog"), width, height, radius_km) if home is None else ""
    if fog:
        parts.append(fog)
    for change in territory_in_force(campaign):
        if not change.get("player_visible"):
            continue
        realm = (realms or {}).get(change.get("realm")) or {}
        colour = html.escape(str(realm.get("colour") or "#8a8478"))
        title = html.escape(str(change.get("title") or "Border change"))
        first = change["points"][0][0]
        points = " ".join(_point(first + ((lon - first + 180.0) % 360.0 - 180.0), lat, width, height)
                          for lon, lat in change["points"])
        parts.append(f'<polygon class="territory" points="{points}" fill="{colour}" fill-opacity=".38" '
                     f'stroke="{colour}" stroke-dasharray="6 4"><title>{title}</title></polygon>')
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
        sheet = current_sheet()
        if sheet is not None:
            # A flat world's lens is a circle in the sheet's km.
            rx = float(region["radius_km"]) / sheet.width_km * width
            ry = float(region["radius_km"]) / sheet.height_km * height
        if home is not None:
            rx = float(region["radius_km"]) / home.width_km * width
            ry = float(region["radius_km"]) / home.height_km * height
        centre = _point(lon, lat, width, height).split(",")
        title = html.escape(str(region.get("title") or "Region"))
        parts.append(f'<ellipse class="region" cx="{centre[0]}" cy="{centre[1]}" rx="{rx:.1f}" ry="{ry:.1f}">'
                     f'<title>{title}</title></ellipse>')
    arrows: Dict[str, str] = {}
    for operation in campaign.get("operations") or []:
        if not operation.get("player_visible", False):
            continue
        coordinates = [pair for pair in operation.get("coordinates") or [] if len(pair) >= 2]
        if len(coordinates) < 2:
            continue
        colour = html.escape(str(operation.get("colour") or "#b3352b"))
        title = html.escape(str(operation.get("title") or "Operation"))
        points = " ".join(_point(lon, lat, width, height) for lon, lat, *_ in coordinates)
        # A marker takes the colours of where it is defined: one per colour.
        marker = "handout-arrow-" + "".join(ch for ch in colour if ch.isalnum())
        arrows[marker] = colour
        parts.append(f'<g class="operation" stroke="{colour}"><title>{title}</title>'
                     f'<polyline points="{points}" marker-end="url(#{marker})"/></g>')
    for token in campaign.get("tokens") or []:
        if not token.get("player_visible", True):
            continue
        x, y = _point(float(token["lon"]), float(token["lat"]), width, height).split(",")
        colour = html.escape(str(token.get("colour") or "#d8a13a"))
        name = html.escape(str(token.get("name") or "The party"))
        size = max(6.0, width / 300.0)
        parts.append(f'<g class="token" transform="translate({x} {y})"><title>{name}</title>'
                     f'<circle r="{size:.1f}" fill="{colour}"/>'
                     # A region's sheet writes the town's own name beside it.
                     + (f'<text x="{size * 1.5:.1f}" y="{size * 0.5:.1f}" font-size="{size * 2.2:.1f}">{name}'
                        if home is None else
                        f'<text x="0" y="{size * -1.5:.1f}" font-size="{size * 2.2:.1f}" text-anchor="middle" '
                        f'paint-order="stroke" stroke="#fff" stroke-width="{size * 0.5:.1f}">{name}')
                     + '</text></g>')
    for note in campaign.get("player_notes") or []:
        # A note a player pinned from their own device: every player sees it,
        # unless the game master has since put fog over where it stands.
        if not campaign_fog.visible(campaign.get("fog"), float(note["lon"]), float(note["lat"]), radius_km):
            continue
        x, y = _point(float(note["lon"]), float(note["lat"]), width, height).split(",")
        colour = html.escape(str(note.get("colour") or "#4f8fd6"))
        title = html.escape(str(note.get("title") or ""))
        by = html.escape(str(note.get("by") or ""))
        text = html.escape(str(note.get("text") or ""))
        size = max(5.0, width / 360.0)
        parts.append(f'<g class="player-note" transform="translate({x} {y})"><title>{title}'
                     f'{" · " + by if by else ""}{chr(10) + text if text else ""}</title>'
                     f'<path d="M0,0 L{-size:.1f},{-size * 2:.1f} L{size:.1f},{-size * 2:.1f} Z" fill="{colour}" stroke="#10141d"/>'
                     f'<text x="{size * 1.4:.1f}" y="{-size:.1f}" font-size="{size * 2:.1f}">{title}</text></g>')
    if not parts:
        return ""
    arrow = "<defs>" + "".join(
        f'<marker id="{marker}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" '
        f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{colour}"/></marker>'
        for marker, colour in arrows.items()) + "</defs>"
    return (f'<svg class="campaign-overlay" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
            f'aria-hidden="true">{arrow}{"".join(parts)}</svg>')


def border_lines(campaign: Mapping[str, Any], realms: Mapping[str, Mapping[str, str]]) -> List[str]:
    """Who holds what today, of the border changes the players know of."""
    lines = []
    for change in territory_in_force(campaign):
        if not change.get("player_visible"):
            continue
        holder = (realms.get(change.get("realm")) or {}).get("name") or "no one"
        lines.append(f"{change.get('title')}: held by {holder} since day {int(change['from_day']) + 1}")
    return lines


def quest_lines(campaign: Mapping[str, Any]) -> List[str]:
    """The quests the party knows of, in the words written for them."""
    lines = []
    for quest in campaign.get("quests") or []:
        if not quest.get("player_visible", False):
            continue
        state = {"done": " (done)", "failed": " (failed)"}.get(quest.get("status"), "")
        text = str(quest.get("player_text") or "").strip().rstrip(".;")
        lines.append(f"{quest.get('title')}{state}" + (f": {text}" if text else ""))
    return lines


def _conceal_sheet(sheet, fog, radius_km, max_width):
    import numpy as np
    from PIL import Image
    source_width, source_height = sheet.size
    width = min(source_width, max_width)
    height = max(1, round(source_height * width / source_width))
    # Nearest sampling has no contribution from adjacent covered pixels.
    # Check the sampled source centres as well as the outgoing centres.
    x = np.minimum(source_width - 1, np.floor((np.arange(width) + .5) * source_width / width))
    y = np.minimum(source_height - 1, np.floor((np.arange(height) + .5) * source_height / height))
    seen = campaign_fog.raster_visibility(fog, width, height, radius_km,
        longitudes=-180 + (x + .5) * 360 / source_width,
        latitudes=90 - (y + .5) * 180 / source_height)
    seen &= campaign_fog.raster_visibility(fog, width, height, radius_km)
    picture = sheet.resize((width, height), Image.Resampling.NEAREST)
    pixels = np.asarray(picture.convert('RGB')).copy()
    pixels[~seen] = (11, 12, 15)
    return Image.fromarray(pixels)


def build(world_dir: str, campaign_id: Optional[str] = None, *, max_width=4096) -> Dict[str, Any]:
    """The page, and what went into it."""
    campaign = _campaign(world_dir, campaign_id)
    source = _base(campaign)
    overlay = build_lore_overlay(world_dir)
    labels = {row["id"]: row["label"] for row in overlay.get("categories") or []}
    rows = []
    radius_km = float((overlay.get("planet") or {}).get("radius_km") or 6371.0)
    transform = (lambda image: _conceal_sheet(image, campaign['fog'], radius_km, max_width)
                 ) if (campaign.get('fog') or {}).get('enabled') else None
    from .region_share import features as region_features, home_map
    home = home_map(world_dir)
    start = None
    if home is not None:
        # A region world's players see its region, never the planet round it.
        overlay = {**overlay, "features": region_features(world_dir, overlay, home)}
        sheet = home.picture(source, min(max_width, 4096), home.marks(campaign))
        if transform is not None:
            sheet = home.concealed(sheet, campaign["fog"], radius_km)
            start = home.seen_box(sheet)
        relative = f"regions/{home.rid}"
    else:
        sheet, relative = _sheet(world_dir, source, max_width=max_width, transform=transform)
    for feature in campaign_features(overlay, campaign):
        if not visible(feature, campaign):
            continue
        if not campaign_fog.visible(campaign.get("fog"), float(feature["lon"]), float(feature["lat"]), radius_km):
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
    subtitle = f"{SOURCES[source][0]} · {len(rows)} known places"
    if campaign.get("clock_label"):
        subtitle += f" · {campaign['clock_label']}"
    intro = summary or "Every pin on the map is a place the party knows. Pick one, or search below."
    realms = {row["key"]: row for row in world_realms(world_dir)}
    borders = border_lines(campaign, realms)
    if borders:
        intro += " Borders: " + "; ".join(borders) + "."
    quests = quest_lines(campaign)
    if quests:
        intro += " Quests: " + "; ".join(quests) + "."
    # The day's weather where the party stands, when the players are shown it.
    from .campaign_today import player_today
    weather = player_today(world_dir, campaign)
    if weather:
        intro += " Today: " + weather
    # The news the game master has told the players, never the rest of what
    # the world knows (world/living_world.py).
    from .living_world import player_news
    news = player_news(campaign)
    if news:
        intro += " News: " + " ".join(news)
    data = {"world": title, "map": SOURCES[source][0], "places": rows, "groups": groups,
            "width": sheet.width, "height": sheet.height, "subtitle": subtitle, "intro": intro,
            **({"frame": home.record()} if home is not None else {}), **({"start": start} if start else {})}
    # The campaign board's cards shown to players, never a GM-only one.
    calendar = world_calendar(world_dir)
    design = campaign_calendar(world_dir, campaign, calendar)
    first_day = (campaign.get("clock") or {}).get("start_day_of_year") or 0.0
    board = campaign_board.player_cards(
        campaign.get("board"), lambda day: clock_label(calendar, {"day": day, "start_day_of_year": first_day}, design))
    if board:
        data["board"] = board
    battles = campaign_battles.player_battles(campaign)
    if battles:
        data["battles"] = battles
    page = render_page(title, sheet, data, _overlay(campaign, sheet.width, sheet.height, radius, realms, home))
    return {"html": page, "places": len(rows), "known": rows, "source": relative, "campaign": campaign.get("id"),
            "board_cards": len(board), "battles": len(battles),
            "size": [sheet.width, sheet.height], "bytes": len(page.encode("utf-8"))}
