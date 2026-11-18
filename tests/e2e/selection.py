"""Declarative layout exclusions, applied before any browser or disk setup."""
import pytest

NAMES = frozenset(('desktop', 'laptop', 'compact', 'wide'))
#: The layouts a journey runs at when it declares none. The 2560 x 1440
#: screen ("wide") is photographed only by the journeys that name it (the
#: visual baselines): every journey at four sizes would add a third to the
#: browser suite for layouts that do not change between 1440 and 2560.
DEFAULT_NAMES = frozenset(('desktop', 'laptop', 'compact'))


def _viewport_name(item):
    callspec = getattr(item, 'callspec', None)
    viewport = callspec.params.get('viewport') if callspec else None
    return viewport.get('name') if isinstance(viewport, dict) else None


def select_viewports(items):
    for item in items:
        marker = item.get_closest_marker('viewports')
        if marker is None:
            if _viewport_name(item) not in (None, *DEFAULT_NAMES):
                item.add_marker(pytest.mark.skip(
                    reason='the 2560 layout runs only in the journeys that declare it'))
            continue
        names = set(marker.args)
        if not names or not names <= NAMES:
            raise pytest.UsageError(f'{item.nodeid}: viewports must name layouts from {sorted(NAMES)}')
        viewport = getattr(item, 'callspec', None)
        viewport = viewport.params.get('viewport') if viewport else None
        if not isinstance(viewport, dict) or viewport.get('name') not in NAMES:
            raise pytest.UsageError(f'{item.nodeid}: viewports requires the parametrized viewport fixture')
        if viewport['name'] not in names:
            item.add_marker(pytest.mark.skip(reason=marker.kwargs.get(
                'reason', 'layout-independent workflow runs at its declared viewport')))
