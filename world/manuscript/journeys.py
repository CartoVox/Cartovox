"""Scene journeys use Travel's saved-ground solver and viewpoint timelines."""
from __future__ import annotations

import math
import os
from typing import Any

from .. import gazetteer as gz
from world.travel_settings import MODES
from world.travel import RoutingContext, solve_travel_route
from .check_coverage import error_message
from .continuity_checks import finding, route_between
from .scenes import drawn_way, journey_settings
from ..freshness import input_stamp
from ..read_cache import ReadCache

TIMELINES = ReadCache(16 * 1024 * 1024, max_entries=32)


def predecessors(chapters):
    """Presentation order is a separate chain for each named viewpoint.

    Flashbacks and parallel scenes do not move the current character chain.
    An unreadable chapter interrupts it, since its missing scenes may matter.
    """
    previous, result = {}, {}
    for chapter, scenes in chapters:
        if scenes is None:
            previous.clear()
            continue
        rows = {}
        for scene in scenes:
            pov = str(scene.get('pov') or '').strip().casefold()
            timeline = pov, scene.get('history_branch', 'canon')
            if scene.get('chronology') in ('flashback', 'parallel'):
                rows[scene['id']] = None
                continue
            rows[scene['id']] = previous.get(timeline) if pov else None
            if pov and (scene.get('location_id') or scene.get('day') is not None):
                previous[timeline] = {**scene, 'chapter': chapter}
        result[chapter] = rows
    return result


def elapsed_days(before, after, year_days, day_hours):
    if before.get('day') is None or after.get('day') is None:
        return None
    a, b = before.get('year'), after.get('year')
    if (a is None) != (b is None):
        return None
    hours = ((float(after['hour']) - float(before['hour'])) / day_hours
             if before.get('hour') is not None and after.get('hour') is not None else 0)
    return float(after['day']) - float(before['day']) + ((b or 0) - (a or 0)) * year_days + hours


#: The most years one journey is read across, one leg a year.
MAX_YEAR_LEGS = 4


def year_turns(departure_day, departure_year, arrival_year, year_days):
    """When each later year begins for a journey that sets out on day
    ``departure_day`` (the first day of the year is day 1) of
    ``departure_year`` and arrives in ``arrival_year``: pairs of travel days
    from departure and the year that begins then, for
    world/travel.solve_travel_route's ``year_turns``. None when the journey
    stays in one year or its departure day or years are not set."""
    try:
        from ..historical_state import scene_year
        a, b = scene_year(departure_year), scene_year(arrival_year)
        day = float(departure_day)
    except (TypeError, ValueError):
        return None
    if a is None or b is None or b <= a or not math.isfinite(day):
        return None
    first = float(year_days) - day + 1.0
    return [(round(first + k * float(year_days), 3), a + 1 + k)
            for k in range(min(b - a, MAX_YEAR_LEGS - 1))]


def year_legs_note(route):
    """What a journey across years says of its legs."""
    legs = (route or {}).get('year_legs') or []
    if len(legs) < 2:
        return ''
    return ('Each year of this journey is travelled on its own roads and borders: '
            + '; '.join(f"{leg['year']} for {leg['travel_days']} days" for leg in legs) + '.')


#: Solved journeys kept between runs of Checks, by the world files a
#: journey is solved from: an author re-runs Checks after each edit, and
#: every claim's route was solved again though nothing it is solved from
#: had changed. Each report gets its own copy of a kept answer.
ROUTES = ReadCache(32 * 1024 * 1024, max_entries=2048)


def route_inputs(world_dir):
    """The world as journeys are solved from it: every file the solver, its
    places, its ground and a dated year's state read, by stamp."""
    from pathlib import Path
    from ..freshness import CANONICAL_INPUTS
    from ..historical_cache import INPUTS as HISTORY_INPUTS
    from ..historical_state import STATE_DIR
    from ..transport_facts import FEATURE_INPUTS
    from ..travel import GROUND_INPUTS
    from ..travel_inputs import PLACE_INPUTS
    from .check_coverage import INPUT_FILES
    root = os.path.realpath(world_dir)
    snapshots = tuple(sorted(f'{STATE_DIR}/{path.name}' for path in (Path(root) / STATE_DIR).glob('*.json')))
    names = sorted({*INPUT_FILES, *HISTORY_INPUTS, *GROUND_INPUTS, *PLACE_INPUTS, *FEATURE_INPUTS,
                    *CANONICAL_INPUTS, "orbital_forcing.json", "world.json"})
    return root, input_stamp(root, (*names, *snapshots))


class RouteReader:
    """Reuse one solved journey within a report, and between reports while
    the world it is solved on stays as it was; keep every Travel assumption."""
    def __init__(self, world_dir, world=None):
        self.world_dir = world_dir
        self.world = world or gz._World(world_dir)
        self.cache = {}
        # One routing context for every journey the report measures.
        self.context = RoutingContext(world_dir)
        self.inputs = route_inputs(world_dir)

    def _solved(self, key, solve):
        """A journey's answer: this report's, a kept one, or solved now.
        Only answers are kept between reports; a failure is tried again."""
        if key not in self.cache:
            kept = ROUTES.get((self.inputs, key))
            if kept is None:
                kept = solve()
                if kept['status'] == 'available':
                    ROUTES.put((self.inputs, key), kept)
            self.cache[key] = kept
        return self.cache[key]

    def season(self, day):
        from ..calendar import date_for_day
        if day is None:
            return 'annual'
        season = date_for_day(self.world.calendar, float(day) - 1).get('season')
        return {'summer': 'midsummer', 'winter': 'midwinter'}.get(season, season) or 'annual'

    def read(self, a, b, mode, day=None, *, profile='balanced', party_size=4, season='', year=None, history_branch='canon',
             year_turns=None, drawn=None):
        """The journey from ``a`` to ``b``; along ``drawn``, the author's own
        line between them, in place of a found route."""
        if not mode:
            return {'status': 'needs_mode', 'reason': 'Choose a travel mode to measure this journey.'}
        if a.get('kind') == 'regionplaces' and b.get('kind') == 'regionplaces':
            return self.read_region(a, b, mode, day, profile=profile, party_size=party_size, season=season,
                                    drawn=drawn)
        params = route_between(a, b, mode, drawn=drawn)
        if params is None:
            return {'status': 'unavailable', 'reason': 'Travel currently routes between settlements; these places are not both route endpoints.'}
        settings = journey_settings({'travel_profile': profile, 'travel_party_size': party_size,
                                     'travel_season': season}, strict=True)
        params.update(**settings)
        params['season'] = settings['season'] or self.season(day)
        from ..historical_state import scene_year, branch_id
        try:
            historical_year, branch = scene_year(year), branch_id(history_branch)
        except ValueError as error:
            return {'status':'unavailable', 'reason':str(error)}
        if historical_year is not None:
            params.update(year=historical_year, history_branch=branch)
            if year_turns:
                # A journey into a later year reads each year's roads and
                # borders on its own leg.
                params['year_turns'] = [list(turn) for turn in year_turns]
                # The Travel tab's "Sets out on day" when the route is shown there.
                params['departure_day'] = day
        elif branch != 'canon':
            params['history_branch'] = branch
        key = tuple(params.get(key) for key in ('from', 'to', 'mode', 'season', 'profile', 'party_size', 'year', 'history_branch'))
        key += (tuple(tuple(turn) for turn in params.get('year_turns') or ()), tuple(map(tuple, drawn or ())))

        def solve():
            try:
                result = solve_travel_route(self.world_dir, params['from'], params['to'], mode=mode,
                    season=params['season'], profile=params['profile'], party_size=params['party_size'],
                    brief=True, context=self.context, drawn=drawn, **({'year': historical_year, 'history_branch': branch,
                        'year_turns': params.get('year_turns')} if historical_year is not None else
                       {'history_branch': branch} if branch != 'canon' else {}))
                return {'status': 'available', 'params': params, 'result': result}
            except (OSError, ValueError, KeyError) as error:
                return {'status': 'unavailable', 'params': params, 'reason': error_message(error)}
            except Exception as error:  # noqa: BLE001 - isolate a failed journey without losing other findings
                return {'status': 'failed', 'params': params, 'reason': error_message(error)}
        return self._solved(key, solve)


    def read_region(self, a, b, mode, day=None, *, profile='balanced', party_size=4, season='', drawn=None):
        """A journey between two of a region world's places, on its own
        ground and roads (world/region_travel.py), by the region's nearest
        way to the scene's mode."""
        from world.region_travel import SEASONS, solve as solve_region
        travel = REGION_MODES.get(mode)
        if travel is None:
            return {'status': 'unavailable', 'reason': 'This way of travelling has no journey across a region.'}
        settings = journey_settings({'travel_profile': profile, 'travel_party_size': party_size,
                                     'travel_season': season}, strict=True)
        params = {'from': str(a['id']).split(':', 1)[-1], 'to': str(b['id']).split(':', 1)[-1],
                  'from_name': a.get('name'), 'to_name': b.get('name'), 'mode': travel, 'scope': 'region',
                  **settings, 'season': settings['season'] or self.season(day)}
        if params['season'] not in SEASONS:
            params['season'] = 'annual'
        key = ('region',) + tuple(params.get(key) for key in ('from', 'to', 'mode', 'season', 'profile', 'party_size'))
        if drawn:
            params['drawn'] = drawn
            # A line drawn on the back of a two-sided disc lies between two places there.
            if params['from'].startswith('back:') and params['to'].startswith('back:'):
                params['face'] = 'back'
            key += (tuple(map(tuple, drawn)),)
        if key not in self.cache:
            try:
                if drawn:
                    from world.region_travel_drawn import solve_drawn
                    result = solve_drawn(self.world_dir, drawn, mode=travel, season=params['season'],
                                         party_size=params['party_size'], face=params.get('face', 'front'))
                else:
                    result = solve_region(self.world_dir, params['from'], params['to'], mode=travel,
                                          season=params['season'], profile=params['profile'],
                                          party_size=params['party_size'])
                self.cache[key] = {'status': 'available', 'params': params, 'result': result}
            except (OSError, ValueError, KeyError) as error:
                self.cache[key] = {'status': 'unavailable', 'params': params, 'reason': error_message(error)}
        return self.cache[key]


#: A scene's way of travelling as a region journey goes (world/region_travel.py MODES).
REGION_MODES = {'foot': 'foot', 'march': 'foot', 'horse': 'horse', 'courier': 'horse',
                'wagon': 'cart', 'caravan': 'cart', 'ship': 'ship'}


def evaluate(scenes, previous, entries, reader, *, year_days, day_hours):
    """Independent chronology findings and measured incoming journeys."""
    by_id = {entry['id']: entry for entry in entries}
    out = {'chronology': [], 'travel': [], 'results': []}
    for scene in scenes:
        before = previous.get(scene['id'])
        label = f"Scene {scene.get('index', 0) + 1}" + (f" · {scene['title']}" if scene.get('title') else '')
        if scene.get('chronology') in ('flashback', 'parallel'):
            out['results'].append({'scene': scene['id'], 'status': 'not_applicable',
                                  'reason': f"Declared {scene['chronology']}; no journey from presentation order is inferred."})
            continue
        elapsed = elapsed_days(before, scene, year_days, day_hours) if before else None
        if elapsed is not None and elapsed < 0 and scene.get('journey_exception') != 'time_jump':
            out['chronology'].append(finding(scene['id'], label, 'order',
                'comes before this viewpoint’s preceding scene in the calendar.',
                world=f"The previous {scene.get('pov')} scene is {before.get('chapter', '')}, day {before['day']}.",
                confidence='high' if scene.get('chronology') == 'continuous' else 'low'))
        origin = scene.get('journey_from_id') or (before or {}).get('location_id')
        target = scene.get('location_id')
        if target and target not in by_id:
            out['results'].append({'scene': scene['id'], 'status': 'unavailable',
                                  'reason': 'The scene’s linked place no longer exists in the world.'})
            continue
        drawn = drawn_way(scene, origin, target)
        if not target or (origin == target and not drawn):
            continue
        if not origin:
            if not scene.get('pov'):
                out['results'].append({'scene': scene['id'], 'status': 'uncertain',
                                      'reason': 'No viewpoint or explicit journey origin; no movement between viewpoints is inferred.'})
            continue
        a, b = by_id.get(origin), by_id.get(target)
        if a is None or b is None:
            measured = {'status': 'unavailable', 'reason': 'A linked journey place no longer exists in the world.'}
        else:
            departure_day = (before or {}).get('day') if origin == (before or {}).get('location_id') else None
            departure_year = ((before or {}).get('year') if origin == (before or {}).get('location_id')
                              and (before or {}).get('year') is not None else scene.get('year'))
            measured = reader.read(a, b, scene.get('travel_mode'),
                                   departure_day if departure_day is not None else scene.get('day'),
                                   year=departure_year,
                                   history_branch=scene.get('history_branch', 'canon'),
                                   year_turns=year_turns(departure_day, departure_year, scene.get('year'),
                                                         year_days),
                                   drawn=drawn, **journey_settings(scene))
        # An explicit origin may have no dated departure in the manuscript.
        if origin != (before or {}).get('location_id'):
            elapsed = None
        result = {**measured, 'scene': scene['id'], 'from_id': origin, 'to_id': target,
                  'elapsed_days': elapsed, 'previous_chapter': (before or {}).get('chapter')}
        if measured['status'] == 'available':
            route = measured['result']
            result['history'] = route.get('history')
            if before and before.get('year') != scene.get('year'):
                result['year_legs'] = route.get('year_legs')
                result['history_note'] = (year_legs_note(route) or (
                    'The departure day is not set, so the whole journey is read in its departure year.'
                    if departure_day is None else
                    'The journey arrives before the year turns, so it is read in its departure year.'))
            needed = route['travel_days']
            allowance = .05 if scene.get('hour') is not None and before and before.get('hour') is not None else 1.0
            result['time_precision'] = 'hour' if allowance == .05 else 'day'
            result['too_far'] = (not scene.get('journey_exception') and elapsed is not None
                                 and elapsed >= 0 and needed > elapsed + allowance)
            if result['too_far']:
                world_says = f"{a['name']} to {b['name']} is {route['distance_km']:,} km along the route, {needed} days {route['mode_label'].lower()}."
                issue = finding(scene['id'], label, 'travel',
                    f"{world_says} Only {round(elapsed, 2)} days pass for {scene.get('pov') or 'this journey'}.",
                    world=world_says, subjects=[a['name'], b['name']], route=measured['params'],
                    add_days=math.ceil(needed - elapsed))
                out['travel'].append(issue)
        if elapsed is None:
            result['chronology_note'] = 'A departure or arrival date is missing; elapsed time cannot be checked.'
        out['results'].append(result)
    return out


def calendar_rows(scenes, previous, entries, journeys, *, year_days, day_hours, blocked=False):
    """Saved dated scenes in manuscript order, with the incoming timing verdict."""
    places = {entry['id']: entry['name'] for entry in entries}
    results = {item['scene']: item for item in journeys}
    rows = []
    for scene in scenes:
        if scene.get('day') is None:
            continue
        scene_id = scene['id']
        before = previous.get(scene_id)
        origin = scene.get('journey_from_id') or (before or {}).get('location_id')
        target = scene.get('location_id')
        exception = scene.get('journey_exception') or ''
        checked = results.get(scene_id, {})
        elapsed = (elapsed_days(before, scene, year_days, day_hours)
                   if before and origin == before.get('location_id') else None)
        chronology = scene.get('chronology') or ''
        if exception:
            status = 'exception'
        elif chronology in ('flashback', 'parallel'):
            status = chronology
        elif blocked:
            status = 'unavailable'
        elif not target or target not in places or (origin and origin not in places):
            status = 'missing_place'
        elif elapsed is not None and elapsed < 0:
            status = 'out_of_order'
        elif not origin:
            status = 'no_departure'
        elif origin == target and not drawn_way(scene, origin, target):
            status = 'same_place'
        elif checked.get('status') == 'needs_mode':
            status = 'needs_mode'
        elif checked.get('status') != 'available':
            status = 'unavailable'
        elif elapsed is None:
            status = 'missing_date'
        else:
            status = 'impossible' if checked.get('too_far') else 'fits'
        rows.append({
            'scene': scene_id, 'index': scene['index'], 'title': scene.get('title'),
            'pov': scene.get('pov'), 'day': scene['day'], 'hour': scene.get('hour'),
            'year': scene.get('year'), 'place': places.get(target) or scene.get('location'),
            'origin': places.get(origin) or ((before or {}).get('location')
                                             if origin == (before or {}).get('location_id') else ''),
            'elapsed_days': elapsed, 'travel_days': checked.get('travel_days'),
            'season': (checked.get('params') or {}).get('season'),
            'exception': exception, 'status': status,
        })
    return rows


def book_predecessor(world_dir, book, chapter, scene, details=None):
    from .storage import _book_dir, _load_manifest, _read_text
    from .scenes import scene_rows
    folder = _book_dir(world_dir, book)
    names = ('manuscript.json', *sorted(name for name in os.listdir(folder) if name.lower().endswith('.md')))
    key = (os.path.realpath(folder), input_stamp(folder, names))
    chapters = TIMELINES.get(key)
    if chapters is None:
        manifest = _load_manifest(folder, include_missing=True)
        chapters = [(row['file'], scene_rows(_read_text(os.path.join(folder, row['file'] + '.md')), row.get('scenes')))
                    for row in manifest['chapters']]
        TIMELINES.put(key, chapters)
    rows = next((rows for file, rows in chapters if file == chapter), [])
    current = next((row for row in rows if row['id'] == scene), None)
    if current is None:
        raise KeyError('Scene no longer exists in this book')
    if details:
        current.update(details)
    return current, predecessors(chapters).get(chapter, {}).get(scene)
