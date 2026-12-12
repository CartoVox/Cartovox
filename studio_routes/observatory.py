"""Saved-world sky reads and explicit authored-scenario saves."""
from collections.abc import Mapping
from typing import Any

from studio_routes.parsers import BinaryResponse, JsonResponse, QueryParams, RouteResponse, query_value
from world.ui_text import Text


def get_observatory(_world_id: str, world_dir: str, query: QueryParams,
                    _params: Mapping[str, str]) -> JsonResponse:
    from world.sky_observatory import StaleSky, view
    try:
        if query_value(query, 'study') == '1':
            from world.moon_study import read
            return JsonResponse(read(world_dir))
        from world.home_fate import observed_home
        options = {key: query_value(query, key, default) for key, default in
                   [('day', '0'), ('hour', '0'), ('lat', '0'), ('lon', '0'), ('layer', 'daylight')]}
        options['neighbours'] = query_value(query, 'neighbours') == '1'
        try:
            result = view(world_dir, **options)
        except StaleSky:
            # Saving setup can overlap a layer change. Discard the mixed
            # reading and try once with the new inputs. Never retry a save.
            result = view(world_dir, **options)
        return JsonResponse({**result, **observed_home(_world_id, world_dir)})
    except FileNotFoundError as exc:
        return JsonResponse({'error':str(exc)},404)
    except (OSError,ValueError,KeyError,TypeError) as exc:
        return JsonResponse({'error':str(exc)},400)


def get_eclipse_calendar(_world_id: str, world_dir: str, _query: QueryParams,
                         _params: Mapping[str, str]) -> JsonResponse:
    """The year's eclipses with where each is seen best (world/sky_observatory.py)."""
    from world.sky_observatory import eclipse_calendar
    try:
        return JsonResponse(eclipse_calendar(world_dir))
    except FileNotFoundError as exc:
        return JsonResponse({'error': str(exc)}, 404)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return JsonResponse({'error': str(exc)}, 400)


def get_orrery(_world_id: str, world_dir: str, query: QueryParams,
               _params: Mapping[str, str]) -> RouteResponse:
    """The system from above, the sibling planets' paths through this
    world's sky and the year's conjunctions (world/planetary_system.py)."""
    from world.orrery_editor import editor_data, proposed_setup
    from world.planetary_system import orrery
    from world.sky_observatory import _saved_sky
    from world.orrery_chart import FORMATS, draw, paper_choices
    from world.ui_text import error_body, language, sidecars
    try:
        cfg, setup = _saved_sky(world_dir)
        if cfg.world_shape != 'globe':
            return JsonResponse(error_body(Text('Only a globe has an orrery: its sun does not circle a plane or a disc.')), 404)
        generated = "system" not in setup and not setup["planets"]
        setup = proposed_setup(cfg, setup)
        fmt = query_value(query, 'format', '')
        if fmt:
            chart = draw(world_dir, cfg, setup, fmt=fmt, size=query_value(query, 'size', 'a3'),
                         day=query_value(query, 'day', '0'),
                         language=language(query_value(query, 'lang', 'en')))
            return BinaryResponse(chart, FORMATS[fmt], download_name=f'orrery.{fmt}')
        from world.tides import added_moon_month_local_days
        model = orrery(cfg, setup)
        moons = [dict(m, period_local_days=added_moon_month_local_days(cfg, m)) for m in setup["moons"]]
        if cfg.moon_mass_lunar > 0:
            moons.append(dict(distance_km=cfg.moon_distance_km, radius_km=setup["primary_radius_km"],
                              phase_deg=setup["primary_phase_deg"], inclination_deg=cfg.moon_inclination_deg,
                              period_local_days=cfg.moon_orbital_period_days))
        model["home"]["satellites"] = moons
        return JsonResponse(sidecars(dict(model, paper_sizes=paper_choices(),
                                          editor=editor_data(world_dir, cfg, setup, generated))))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_impact_history(_world_id: str, world_dir: str, _query: QueryParams,
                       _params: Mapping[str, str]) -> JsonResponse:
    """The world's impact history (world/impact_history.py): its craters,
    largest first, and their numbers by size and age."""
    from world.impact_history import impact_history
    try:
        return JsonResponse(impact_history(world_dir))
    except (FileNotFoundError, LookupError) as exc:
        return JsonResponse({'error': str(exc)}, 404)
    except (OSError, ValueError) as exc:
        return JsonResponse({'error': str(exc)}, 400)


def get_planet_comparison(_world_id: str, world_dir: str, _query: QueryParams,
                          _params: Mapping[str, str]) -> JsonResponse:
    """The world beside Earth, figure by figure (world/planet_comparison.py)."""
    from world.planet_comparison import compare
    try:
        return JsonResponse(compare(world_dir))
    except FileNotFoundError as exc:
        return JsonResponse({'error': str(exc)}, 404)
    except (OSError, ValueError, KeyError) as exc:
        return JsonResponse({'error': str(exc)}, 400)


def get_star_chart(_world_id: str, world_dir: str, query: QueryParams,
                   _params: Mapping[str, str]) -> RouteResponse:
    """A printable star chart: a hemisphere, both, or tonight's sky over a place."""
    from world.star_chart import FORMATS, draw
    from world.ui_text import language
    try:
        fmt = (query_value(query, 'format', 'svg') or 'svg').lower()
        kind = query_value(query, 'kind', 'north') or 'north'
        place = None
        if kind == 'tonight':
            place = {key: float(query_value(query, key, '0') or 0) for key in ('lat', 'lon', 'day', 'hour')}
            place['name'] = (query_value(query, 'name', '') or '').strip()[:80]
        # One constellation picked out, the figures named as one culture
        # names them, and a handout's stories on its back (world/sky_lore.py).
        chosen = (query_value(query, 'figure', '') or '').strip()[:24] or None
        culture = (query_value(query, 'culture', '') or '').strip()[:12] or None
        stories = (query_value(query, 'stories', '') or '') in ('1', 'true', 'yes')
        body = draw(world_dir, kind, fmt, style=query_value(query, 'style', 'print') or 'print',
                    language=language(query_value(query, 'lang', 'en')), place=place,
                    figure=chosen, culture=culture, stories=stories)
        if fmt not in FORMATS:
            raise ValueError('A star chart downloads as SVG, PNG or PDF')
        return BinaryResponse(body, FORMATS[fmt], cache_control='no-store')
    except FileNotFoundError as exc:
        return JsonResponse({'error': str(exc)}, 404)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return JsonResponse({'error': str(exc)}, 400)


def patch_observatory(_world_id: str, world_dir: str, body: Mapping[str, Any],
                      _params: Mapping[str, str]) -> JsonResponse:
    from world.sky_observatory import StaleSky, save
    try:
        return JsonResponse(save(world_dir,body))
    except StaleSky as exc:
        return JsonResponse({'error':str(exc)},409)
    except (OSError,ValueError,KeyError,TypeError) as exc:
        return JsonResponse({'error':str(exc)},400)


def get_constellations(_world_id: str, world_dir: str, _query: QueryParams,
                       _params: Mapping[str, str]) -> JsonResponse:
    """The constellation editor's sky: the author's and the generated one
    (world/sky_constellations.py)."""
    from world.sky_constellations import ConstellationConflict, editor
    from world.ui_text import error_body
    try:
        return JsonResponse(editor(world_dir))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except ConstellationConflict as exc:
        return JsonResponse(error_body(exc), 409)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return JsonResponse(error_body(exc), 400)


def patch_constellations(_world_id: str, world_dir: str, body: Mapping[str, Any],
                         _params: Mapping[str, str]) -> JsonResponse:
    """Keep the author's stars and constellations, or say why not."""
    from world.sky_constellations import ConstellationConflict, save
    from world.ui_text import error_body
    try:
        return JsonResponse(save(world_dir, body))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except ConstellationConflict as exc:
        return JsonResponse(error_body(exc), 409)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_constellation_lore(_world_id: str, world_dir: str, query: QueryParams,
                           _params: Mapping[str, str]) -> JsonResponse:
    """Every constellation with its lore and names among the peoples, and
    what a lore may name (world/sky_lore.py); with ``risings``, each figure's
    first dawn of the year at ``lat`` or the hearth of ``culture``, by that
    culture's name for it, as the calendar designer offers it."""
    from world.sky_lore import editor_lore, overview, risings
    from world.sky_observatory import revision
    from world.ui_text import error_body, sidecars
    try:
        if query_value(query, 'risings', ''):
            # At the latitude asked for, else at the culture's hearth.
            culture = (query_value(query, 'culture', '') or '').strip()[:12] or None
            lat = query_value(query, 'lat', '')
            if lat in (None, ''):
                from world.calendar_designer import cultures
                lat = next((row.get('lat') for row in cultures(world_dir) if row['id'] == culture), None)
            return JsonResponse({'risings': risings(world_dir, float(lat or 0.0), culture),
                                 'latitude': round(float(lat or 0.0), 3)})
        sky = overview(world_dir)
        return JsonResponse(sidecars({'revision': revision(world_dir), 'figures': sky['figures'],
                                      'options': editor_lore(world_dir)}))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return JsonResponse(error_body(exc), 400)


def patch_constellation_lore(_world_id: str, world_dir: str, body: Mapping[str, Any],
                             _params: Mapping[str, str]) -> JsonResponse:
    """Change some constellations' lore (``{figures: {id: {field: value}}}``),
    as Describe everything saves it."""
    from world.sky_constellations import ConstellationConflict, update_lore
    from world.ui_text import error_body
    try:
        return JsonResponse(update_lore(world_dir, (body or {}).get('figures')))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except ConstellationConflict as exc:
        return JsonResponse(error_body(exc), 409)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_body_maps(_world_id: str, world_dir: str, query: QueryParams,
                  _params: Mapping[str, str]) -> JsonResponse:
    """The moons and planets that can be mapped (world/body_maps.py); with
    ``body``, that body's map, drawn now when its cache is stale."""
    from world.body_maps import body_list, build
    from world.ui_text import error_body, sidecars
    try:
        body = (query_value(query, 'body', '') or '').strip()[:40]
        return JsonResponse(sidecars(build(world_dir, body) if body else body_list(world_dir)))
    except (FileNotFoundError, LookupError) as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_body_map_file(_world_id: str, world_dir: str, query: QueryParams,
                      _params: Mapping[str, str]) -> RouteResponse:
    """One file of a body's map: its picture, disc, height field, radar
    view, or its named features as SVG or GeoJSON."""
    from world.body_maps import body_file
    from world.ui_text import error_body
    try:
        body = (query_value(query, 'body', '') or '').strip()[:40]
        what = (query_value(query, 'what', 'map') or 'map').strip()
        data, media, name = body_file(world_dir, body, what)
        download = name if query_value(query, 'download', '') == '1' else None
        return BinaryResponse(data, media, cache_control='no-store', download_name=download)
    except (FileNotFoundError, LookupError) as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return JsonResponse(error_body(exc), 400)


def patch_body_maps(_world_id: str, world_dir: str, body: Mapping[str, Any],
                    _params: Mapping[str, str]) -> JsonResponse:
    """Keep the author's choices for one body's map (``{body, choices}``) and
    answer with the map drawn from them."""
    from world.body_maps import build, save_choices
    from world.ui_text import error_body, sidecars
    try:
        name = str((body or {}).get('body') or '')[:40]
        save_choices(world_dir, name, (body or {}).get('choices'))
        return JsonResponse(sidecars(build(world_dir, name)))
    except (FileNotFoundError, LookupError) as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_neighbourhood(_world_id: str, world_dir: str, _query: QueryParams,
                      _params: Mapping[str, str]) -> JsonResponse:
    from world.stellar_neighbourhood import read
    from world.sky_observatory import StaleSky
    try:
        return JsonResponse(read(world_dir))
    except StaleSky as exc:
        return JsonResponse({'error':str(exc)}, 409)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return JsonResponse({'error':str(exc)}, 400)


def patch_neighbourhood(_world_id: str, world_dir: str, body: Mapping[str, Any],
                        _params: Mapping[str, str]) -> JsonResponse:
    from world.stellar_neighbourhood import save
    from world.sky_observatory import StaleSky
    try:
        return JsonResponse(save(world_dir, body))
    except StaleSky as exc:
        return JsonResponse({'error':str(exc)}, 409)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return JsonResponse({'error':str(exc)}, 400)
