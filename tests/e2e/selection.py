"""Declarative layout exclusions, applied before any browser or disk setup."""
import pytest

NAMES = frozenset(('desktop', 'laptop', 'minimum', 'compact', 'wide'))
#: The layouts a journey runs at when it declares none: desktop, laptop and
#: the 960 x 640 minimum window. The 2560 x 1440 screen ("wide") is
#: photographed only by the journeys that name it (the visual baselines); the
#: 390 x 844 phone layout ("compact") is opt-in with CVX_PHONE=1.
DEFAULT_NAMES = frozenset(('desktop', 'laptop', 'minimum'))


def _viewport_name(item):
    callspec = getattr(item, 'callspec', None)
    viewport = callspec.params.get('viewport') if callspec else None
    return viewport.get('name') if isinstance(viewport, dict) else None


#: The phone layout is opt-in: CVX_PHONE=1 runs the 390 x 844 compact
#: viewport, both for undeclared journeys and for journeys that name compact.
PHONE_ENV = 'CVX_PHONE'


def phone_enabled(environ=None):
    import os
    value = (os.environ if environ is None else environ).get(PHONE_ENV, '').strip()
    return value == '1'


def select_viewports(items):
    phone = phone_enabled()
    for item in items:
        marker = item.get_closest_marker('viewports')
        name = _viewport_name(item)
        if marker is not None:
            names = set(marker.args)
            if not names or not names <= NAMES:
                raise pytest.UsageError(f'{item.nodeid}: viewports must name layouts from {sorted(NAMES)}')
            viewport = getattr(item, 'callspec', None)
            viewport = viewport.params.get('viewport') if viewport else None
            if not isinstance(viewport, dict) or viewport.get('name') not in NAMES:
                raise pytest.UsageError(f'{item.nodeid}: viewports requires the parametrized viewport fixture')
        if name == 'compact' and not phone:
            item.add_marker(pytest.mark.skip(
                reason='the 390 x 844 phone layout runs only with CVX_PHONE=1'))
            continue
        if marker is None:
            if name not in (None, *DEFAULT_NAMES, *(() if not phone else ('compact',))):
                item.add_marker(pytest.mark.skip(
                    reason='the 2560 layout runs only in the journeys that declare it'))
            continue
        if name not in names:
            item.add_marker(pytest.mark.skip(reason=marker.kwargs.get(
                'reason', 'layout-independent workflow runs at its declared viewport')))


#: The layout rotation a run uses for logic journeys (tests/e2e/viewport_
#: classes.py). Unset, or "all", runs every layout, which is what a plain
#: `pytest` run and `run_local_ci.py --all-viewports` do; a whole number
#: runs each logic journey at one of its layouts, the one that number
#: picks. Consecutive numbers pick each layout in turn.
ROTATION_ENV = 'ATLAS_E2E_VIEWPORT_ROTATION'
#: The order the rotation counts layouts in.
ORDER = ('desktop', 'laptop', 'minimum', 'wide', 'compact')


def rotation_seed(environ=None):
    """The rotation number this run uses, or None for every layout."""
    import os
    value = (os.environ if environ is None else environ).get(ROTATION_ENV, '').strip()
    if not value or value == 'all':
        return None
    try:
        return int(value)
    except ValueError as error:
        raise pytest.UsageError(f'{ROTATION_ENV} must be a whole number or "all", not {value!r}') from error


def journey_family(item):
    """The journey an item is one layout of: its id without the layout."""
    name = _viewport_name(item)
    if name is None:
        return item.nodeid
    head, bracket, rest = item.nodeid.partition('[')
    parts = rest[:-1].split('-') if bracket else []
    if name in parts:
        parts.remove(name)
    return head + (f"[{'-'.join(parts)}]" if parts else '')


def _skipped(item):
    return any(True for _ in item.iter_markers('skip'))


def rotate_viewports(items, seed, is_layout):
    """Keep one layout of each logic journey; return the items dropped.

    `is_layout(nodeid)` says which journeys keep every layout. Of a logic
    journey's layouts that would run (not skipped by a `viewports`
    declaration), the one kept is `(crc32(journey) + seed) % count`: the
    journey's own offset spreads one run's logic journeys over all three
    layouts, and the seed turns every journey to its next layout on the
    next run, so `count` consecutive runs cover every layout of every
    journey. Deterministic, so every shard of a run agrees.
    """
    import zlib
    if seed is None:
        return []
    families = {}
    for item in items:
        if _viewport_name(item) is None or _skipped(item) or is_layout(item.nodeid):
            continue
        families.setdefault(journey_family(item), []).append(item)
    dropped = []
    for family, members in families.items():
        if len(members) < 2:
            continue
        members.sort(key=lambda item: ORDER.index(_viewport_name(item)))
        keep = members[(zlib.crc32(family.encode('utf-8')) + seed) % len(members)]
        dropped.extend(item for item in members if item is not keep)
    return dropped
