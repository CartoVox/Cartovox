"""City documents over HTTP (Delta V15): /api/cities and the city-site read.

A blank city is addressed by the id the server gave it (``city_<hex>``); a
world's city by its place id plus ``world_id`` (in the query for a GET, in the
body for a POST). Chunks and terrain travel gzipped: as base64 inside a save,
and as raw ``application/gzip`` bytes when read one at a time.
"""
from __future__ import annotations

from collections.abc import Mapping
import re
from pathlib import Path
from typing import Any

from .parsers import BinaryResponse, JsonResponse, QueryParams, RouteResponse, query_value
from .request import resolve_world_directory
from world import city_document as cities
from world.document_lock import DocumentBusy
from world.ui_text import Text, error_body

CITY_ROUTES = [
    ('GET', '/api/cities'), ('POST', '/api/cities'),
    ('GET', '/api/cities/{city_id}'), ('POST', '/api/cities/{city_id}'),
    ('GET', '/api/cities/{city_id}/terrain'),
    ('GET', '/api/cities/{city_id}/services'),
    ('GET', '/api/cities/{city_id}/buildings/{anchor}/occupants'),
    ('GET', '/api/cities/{city_id}/chunks/{district_id}'),
    ('POST', '/api/cities/{city_id}/trash'),
]
_SAVE = re.compile(r'/api/cities(?:/[^/]+)?')


def is_city_save(path: str) -> bool:
    """A POST that carries a whole city save, so takes the larger body limit."""
    return bool(_SAVE.fullmatch(path))


_CITY = re.compile(r'/api/cities/(?P<city>[^/]+)(?:/(?P<rest>terrain|services|trash|buildings/(?P<anchor>[0-9a-f]{8})/occupants|chunks/(?P<district>[^/]+)))?')


def _world(worlds_root: str, world_id: Any) -> tuple[str | None, JsonResponse | None]:
    """The world folder a request names, or None for a blank city."""
    if world_id in (None, ''):
        return None, None
    world_dir, error = resolve_world_directory(worlds_root, str(world_id))
    if error:
        return None, JsonResponse(error.body, error.status)
    return world_dir, None


def dispatch_city_route(method: str, path: str, *, body: Mapping[str, Any] | None = None,
                        query: QueryParams | None = None, worlds_root: str = '') -> RouteResponse | None:
    if path != '/api/cities' and not path.startswith('/api/cities/'):
        return None
    body, query = dict(body or {}), query or {}
    world_id = body.get('world_id') if method == 'POST' else query_value(query, 'world_id')
    world_dir, error = _world(worlds_root, world_id)
    if error:
        return error
    try:
        if path == '/api/cities':
            if method == 'GET':
                if world_dir is None and query_value(query, 'recent') == '1':
                    rows = cities.listing()
                    # Only read worlds with saved city documents. Opening
                    # Studios should not re-index the entire Library.
                    for directory in Path(worlds_root).glob('*/cities'):
                        world_id = directory.parent.name
                        if world_id.startswith('.') or directory.parent.is_symlink():
                            continue
                        folder, error = _world(worlds_root, world_id)
                        if folder and not error:
                            rows.extend(dict(row, world_id=world_id) for row in cities.listing(folder))
                    rows.sort(key=lambda row: -row['updated_at'])
                    return JsonResponse({'cities': rows[:4]})
                return JsonResponse({'cities': cities.listing(world_dir)})
            if method == 'POST':
                place_id = body.get('place_id') if world_dir is not None else None
                header = cities.create(body, world_dir=world_dir, place_id=place_id)
                return JsonResponse({'document': header}, 201)
            return JsonResponse(error_body(Text("Unknown city endpoint")), 404)
        match = _CITY.fullmatch(path)
        if not match:
            return JsonResponse(error_body(Text("Unknown city endpoint")), 404)
        city_id, rest = match['city'], match['rest']
        if method == 'GET' and rest is None:
            try:
                return JsonResponse(cities.read(cities.folder_for(city_id, world_dir)))
            except FileNotFoundError:
                # A world place's first open loads its site when it has no city yet.
                if world_dir is not None and query_value(query, 'missing') == 'empty':
                    return JsonResponse({'document': None})
                raise
        if method == 'GET' and match['anchor']:
            from world.city_occupants import handout, read
            language = query_value(query, 'lang') or 'en'
            mode = query_value(query, 'format')
            card = read(cities.folder_for(city_id, world_dir), match['anchor'],
                        district=query_value(query, 'district'), world_dir=world_dir,
                        names_only=mode == 'names', language=language)
            if mode == 'pdf':
                return BinaryResponse(handout(card, language), 'application/pdf', cache_control='no-store')
            return JsonResponse(card)
        if method == 'GET' and rest == 'services':
            from world.city_services import services
            return JsonResponse(services(cities.folder_for(city_id, world_dir)))
        if method == 'GET' and rest == 'terrain':
            return BinaryResponse(cities.read_terrain(cities.folder_for(city_id, world_dir), query_value(query, 'layer')),
                                  content_type='application/gzip')
        if method == 'GET' and match['district']:
            return BinaryResponse(cities.read_chunk(cities.folder_for(city_id, world_dir), match['district']),
                                  content_type='application/gzip')
        if method == 'POST' and rest is None:
            return JsonResponse({'document': cities.save(city_id, body, world_dir=world_dir)})
        if method == 'POST' and rest == 'trash':
            cities.trash(city_id, world_dir=world_dir)
            return JsonResponse({'ok': True})
        return JsonResponse(error_body(Text("Unknown city endpoint")), 404)
    except (cities.CityConflict, DocumentBusy) as error:
        return JsonResponse({'error': str(error)}, 409)
    except FileNotFoundError as error:
        return JsonResponse({'error': str(error)}, 404)
    except (OSError, ValueError, TypeError, KeyError) as error:
        return JsonResponse({'error': str(error)}, 400)


def get_city_site(world_id: str, world_dir: str, query: QueryParams,
                  params: Mapping[str, str]) -> JsonResponse:
    """GET /api/worlds/{world_id}/places/{place_id}/city-site (world/city_site.py)."""
    from world.city_site import city_site

    def number(name: str) -> float | None:
        raw = query_value(query, name)
        if raw in (None, ''):
            return None
        try:
            return float(raw)
        except ValueError as exc:
            raise ValueError(f'{name} must be a number') from exc
    from world.kept_answers import kept
    from world.manifest import shared_reads
    try:
        asked = {'place_id': params['place_id'], 'extent_m': number('extent_m'),
                 'cell_m': number('cell_m'), 'region': query_value(query, 'region') or None,
                 'season': query_value(query, 'season', 'annual') or 'annual'}

        def build() -> dict:
            # The site and the place's recipe read the world summary and its
            # neighbours some fourteen times; every reader only reads them (the
            # sites and recipes of 60 places of a Quick world drawn both ways
            # are the same, and no shared file's object had changed).
            with shared_reads():
                return city_site(world_dir, world_id, asked['place_id'],
                                 extent_m=asked['extent_m'], cell_m=asked['cell_m'],
                                 region=asked['region'], season=asked['season'])
        # Kept by the saved files it is drawn from (world/kept_answers.py):
        # the city builder waited 0.4-0.7 s for it each time a place opened.
        site = kept(world_dir, 'city-site', build, parts=[world_id, asked])
        _stamp_reading(site)
        return JsonResponse(site)
    except FileNotFoundError as error:
        return JsonResponse({'error': str(error)}, 404)
    except (ValueError, OSError, KeyError) as error:
        return JsonResponse({'error': str(error)}, 400)


def _stamp_reading(site: Mapping[str, Any]) -> None:
    """When the site's world reading was taken: now, as a site read afresh
    says (world/settlement_context.py ``captured_at``), kept or not."""
    from datetime import datetime, timezone
    source = ((site.get('recipe') or {}).get('worldContext') or {}).get('source')
    if isinstance(source, dict) and 'captured_at' in source:
        source['captured_at'] = datetime.now(timezone.utc).isoformat()
