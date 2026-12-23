"""Read-only connections from a saved historical event to places and scenes."""
from __future__ import annotations

import math

from .gazetteer import build_gazetteer_index
from .historical_maps import load_historical_map


def find_event(world_dir, event_id, branch='canon'):
    """Resolve the exact line and id; never fall back to another history."""
    data = load_historical_map(world_dir, branch, draft=True)
    if data['branch_id'] != branch:
        raise KeyError('This history branch is unavailable. The scene reference is kept.')
    for era in data['eras']:
        for event in era['events']:
            if event['id'] == event_id:
                return data, era, event
    raise KeyError('This Chronicle event is unavailable. The scene reference is kept.')


def event_connections(world_dir, event_id, branch='canon'):
    from .historical_cache import state_at
    from .manuscript.books import list_manuscript
    from .manuscript.handoff import PLACE_KINDS

    data, era, event = find_event(world_dir, event_id, branch)
    year = event.get('year')
    if year is None:
        year = era.get('start_year')
    # Copy cached entries before adding local labels or historical identities.
    places = {row['id']: {key: row.get(key) for key in ('id', 'kind', 'name', 'lat', 'lon')}
              for row in build_gazetteer_index(world_dir)['entries'] if row['kind'] in PLACE_KINDS}
    history = state_at(world_dir, year, branch)
    if year is not None and history.metadata['status'] != 'unavailable':
        for row in history.places.values():
            pid = f"cities:{row['id']}"
            places[pid] = {'id': pid, 'kind': 'cities', 'name': row['name'],
                           'lat': row['lat'], 'lon': row['lon'],
                           'presence': row.get('presence', 'unknown')}
    names = {str(name).casefold() for name in event.get('participants', []) + event.get('ends', [])}
    for rename in event.get('renames', []):
        names.update(str(rename[key]).casefold() for key in ('from', 'to'))
    # A place renamed since the event was written is still the place it names.
    from .naming import load_name_choices
    renamed = {key for key, choice in load_name_choices(world_dir)['entities'].items()
               if str(choice.get('replaced') or '').casefold() in names}
    targets = set()
    for change in event.get('state_changes', []):
        for key in ('target_id', 'from_id', 'to_id'):
            if change.get(key):
                targets.add(str(change[key]))
                targets.add(f"cities:{change[key]}")
        if change.get('realm_id'):
            realm_id = str(change['realm_id'])
            targets.add(f"realms:{realm_id}")
            # Lore names realm n "realm_n"; the gazetteer and name registry
            # call the same realm "C<n>".
            if realm_id.startswith('realm_') and realm_id[6:].isdigit():
                targets.add(f"realms:C{realm_id[6:]}")
    geometry = event.get('geometry') or {}
    point = geometry.get('coordinates') if geometry.get('type') == 'point' else None
    for place in places.values():
        place['relation'] = 'Map change target' if place['id'] in targets else (
            'Named in this event' if place['name'].casefold() in names or place['id'] in renamed else '')
        if not place['relation'] and point and len(point) == 2:
            lat, lon = place.get('lat'), place.get('lon')
            if all(isinstance(n, (int, float)) and math.isfinite(n) for n in (lat, lon)):
                if abs(lat - point[1]) < 1e-6 and abs((lon - point[0] + 180) % 360 - 180) < 1e-6:
                    place['relation'] = 'At the mapped event point'
        place['can_start'] = place.get('presence') != 'absent' and history.metadata['status'] != 'unavailable'
    linked = []
    for book in list_manuscript(world_dir)['books']:
        for chapter in book['chapters']:
            for scene in chapter.get('scenes', []):
                if (scene.get('chronicle_event_id') == event_id
                        and scene.get('chronicle_event_branch', scene.get('history_branch', 'canon')) == branch):
                    linked.append({'book': book['id'], 'book_title': book['title'],
                                   'chapter': chapter['file'], 'chapter_title': chapter['title'],
                                   'scene': scene['id'], 'title': scene.get('title') or f"Scene {scene['index'] + 1}",
                                   'year': scene.get('year'), 'location': scene.get('location')})
    line = next(row for row in data['branches'] if row['id'] == branch)
    because, followed = causal_links(data, event)
    return {'event': event, 'era': {'id': era['id'], 'title': era['title']},
            'branch': {'id': branch, 'title': line['title']}, 'year': year,
            'history': dict(history.metadata),
            'places': sorted(places.values(), key=lambda row: (not bool(row['relation']), row['name'].casefold(), row['id'])),
            'scenes': linked, 'because': because, 'followed': followed}


#: Events listed at most under "What it led to".
MAX_FOLLOWED = 12


def causal_links(data, event):
    """The events of this line that led to ``event`` and the ones it led to.

    A run's events name the earlier events their causes cite
    (``led_from``, world/living_history.py). An event the author deleted
    since is left out rather than guessed at.
    """
    rows = {}
    for era in data['eras']:
        for item in era['events']:
            rows[item['id']] = ({'id': item['id'], 'title': item['title'], **({'dated': item['dated']} if item.get('dated') else {}),
                                 'type': item['type'],
                                 'year': item['year'] if item.get('year') is not None else era.get('start_year'),
                                 'era': era['title']}, item)
    because = [rows[cid][0] for cid in event.get('led_from') or [] if cid in rows and cid != event['id']]
    followed = [row for row, item in rows.values()
                if event['id'] in (item.get('led_from') or []) and item['id'] != event['id']]
    followed.sort(key=lambda row: (row['year'] is None, row['year'] or 0, row['title']))
    return because, followed[:MAX_FOLLOWED]
