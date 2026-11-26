"""What a tabletop scene sounds like: the reading its ambience is chosen from.

The tabletop's Ambience (web/tabletop-ambience.js) is synthesised in the
browser; this module only reads what decides it. From the scene's linked
place: its biome and tree cover, whether it lies on a coast, a river, a lake
or a marsh, and whether a settlement stands there. From the map itself: a
campfire, fireplace or brazier, a door (an inside), a cave scene, and how
dark the scene's lighting is (night). From the world's weather year: the
wind, the rain and any storm on the day the linked campaign's clock stands
at, as the battle simulator reads a battlefield's day (world/battle_sim.py).

Nothing is written. A scene linked to no place, or a world with no weather
year, still answers: the fields it cannot read are None and the browser
falls back on the map alone.
"""
from __future__ import annotations

from typing import Any, Dict

from . import scene_projects as scenes

#: Map objects that put a fire on the table.
FIRE_KINDS = ('campfire', 'fireplace', 'brazier')
#: Map objects that say people live and trade here.
TOWN_KINDS = ('house_roof', 'market_stall', 'well', 'house')
#: Map objects and textures of standing water.
WATER_KINDS = ('pond',)
WATER_TEXTURES = ('water', 'deep_water')
#: A lit scene this dark reads as night.
NIGHT_DARKNESS = 0.6


def _map_reading(appearance: Dict[str, Any]) -> Dict[str, Any]:
    """What the shown floor of a scene map holds that can be heard."""
    from .map_objects import effective
    kinds, textures = {}, set()
    for raw in appearance.get('objects') or []:
        row = effective(raw, appearance)
        if not row.get('visible', True):
            continue
        kinds[row['kind']] = kinds.get(row['kind'], 0) + 1
        texture = str(row.get('texture') or '')
        for word in WATER_TEXTURES:
            if word in texture:
                textures.add(word)
    lighting = appearance.get('lighting') or {}
    dark = bool(lighting.get('enabled')) and float(lighting.get('darkness') or 0) >= NIGHT_DARKNESS
    return {
        'fire': sum(kinds.get(kind, 0) for kind in FIRE_KINDS),
        'town': sum(kinds.get(kind, 0) for kind in TOWN_KINDS),
        'doors': kinds.get('door', 0),
        'water': bool(textures) or any(kinds.get(kind) for kind in WATER_KINDS),
        'night': dark,
    }


def _place_reading(identifier: str) -> Dict[str, Any] | None:
    """The linked place's ground, with whether it lies on a coast; None when
    the scene is linked to no place or the place has gone."""
    from . import battle_ground
    from .cell_inspector import inspect_world_cell
    try:
        _link, folder, feature = battle_ground._linked(identifier)
        cell = inspect_world_cell(str(folder), feature['lat'], feature['lon'])
    except (ValueError, OSError, LookupError, KeyError):
        return None
    ground = battle_ground.summary(cell, feature)
    # A lake's own cell is water too, but it has no surf.
    coastal = (cell.get('hydrology') or {}).get('tidal_scope') in ('coastal', 'ocean')
    return {
        'world_dir': str(folder), 'lat': float(feature['lat']), 'lon': float(feature['lon']),
        'place': ground['place'], 'biome': ground['biome'], 'family': ground['family'],
        'canopy': round(ground['canopy'], 3), 'coastal': bool(coastal),
        'river': ground['river'], 'lake': ground['lake'], 'wetland': ground['wetland'],
        'settlement': ground['settlement'],
    }


def _campaign_day(world_dir: str, campaign_id: str) -> Dict[str, Any]:
    """The day of the year the table's campaign stands at, or the year's
    first day when the table follows no campaign."""
    from .campaign import find_campaign
    campaign = find_campaign(world_dir, campaign_id) if campaign_id else None
    if not campaign:
        return {'day_of_year': 0.0, 'campaign': None}
    clock = campaign.get('clock') or {}
    day = float(clock.get('start_day_of_year') or 0.0) + int(clock.get('day') or 0)
    return {'day_of_year': day, 'campaign': campaign.get('name') or ''}


def _weather(world_dir: str, lat: float, lon: float, day: float, at_sea: bool) -> Dict[str, Any] | None:
    from .battle_sim import read_weather
    reading = read_weather(world_dir, lat, lon, day, at_sea=at_sea)
    if reading.get('source') == 'none':
        return None
    return {key: reading.get(key) for key in ('condition', 'temperature_c', 'rain', 'wind_ms', 'storms', 'date')}


def read(identifier: str, document: str = 'composition', floor=None) -> Dict[str, Any]:
    """The ambience reading of one table: the map, the place and the day's
    weather. ``scene.cave``, ``scene.city`` and ``scene.below`` say what kind
    of scene it is."""
    from . import tabletop
    folder = scenes.resolve(identifier)
    item = scenes.metadata(folder)
    saved, key, state = tabletop._map(folder, tabletop.read_folder(folder), document, floor)
    shown = _map_reading(saved['settings']['appearance'])
    place = _place_reading(identifier)
    result = {
        'scene': {'cave': bool(item.get('cave_source')),
                  'city': bool(item.get('settlement_source') or item.get('city')),
                  # A floor below the ground: a cellar, a crypt, a mine.
                  'below': int(key.rsplit('@', 1)[1]) < 0,
                  **shown},
        'place': None, 'weather': None, 'day': None,
    }
    if place is None:
        return result
    world_dir = place.pop('world_dir')
    lat, lon = place.pop('lat'), place.pop('lon')
    result['place'] = place
    day = _campaign_day(world_dir, state.get('campaign') or '')
    result['day'] = {'day_of_year': round(day['day_of_year'], 1), 'campaign': day['campaign']}
    try:
        result['weather'] = _weather(world_dir, lat, lon, day['day_of_year'], at_sea=False)
    except (OSError, ValueError, LookupError, KeyError):
        result['weather'] = None
    return result
