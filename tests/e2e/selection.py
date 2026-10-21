"""Declarative layout exclusions, applied before any browser or disk setup."""
import pytest

NAMES = frozenset(('desktop', 'laptop', 'compact'))


def select_viewports(items):
    for item in items:
        marker = item.get_closest_marker('viewports')
        if marker is None:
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
