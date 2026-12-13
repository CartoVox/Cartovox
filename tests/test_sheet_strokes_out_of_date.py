"""A flat world's continent or region map that laid closer-map strokes on
a sphere reads Out of date (1.2).

Until eca734527 a stroke painted on a flat sheet's continent or region map
was weighed in a globe's latitude and longitude, and the tiles built then
keep it stretched into an ellipse. Such a build (one that laid strokes and
does not carry ``continent_sculpt.SHEET_STROKES``) reads Out of date, so
its Update lays the same strokes round; a build that laid none, one made
since, and every globe's, are left as they are. Proven on a world built
and stroked by the code before the fix: Out of date, then generated after
Update, the dab 575 x 275 km before and 275 x 275 km after, the author's
overrides byte for byte.
"""
from types import SimpleNamespace

import pytest

from world import continents as cn
from world import region_generation as rg
from world.continent_sculpt import SHEET_STROKES, sheet_strokes_held

PLANE = {"grid": SimpleNamespace(plane=True)}
GLOBE = {"grid": SimpleNamespace(plane=False)}


def _continent(edits, marker=None):
    return {"levels": {"standard": {"tiles": [{"id": "0-0", "edits": 0}, {"id": "0-1", "edits": edits}]}},
            "generation": {**({"sheet_strokes": marker} if marker else {})}}


@pytest.mark.parametrize("edits,marker,analysis,stale", [
    (1, None, PLANE, True),            # laid a stroke on a sphere: Out of date
    (0, None, PLANE, False),           # laid none: nothing to lay round
    (1, SHEET_STROKES, PLANE, False),  # built since the fix
    (1, None, GLOBE, False),           # a globe's strokes were always on its sphere
])
def test_a_continent_is_out_of_date_only_for_strokes_laid_on_a_sphere(edits, marker, analysis, stale):
    assert cn._round_strokes(_continent(edits, marker), analysis) is stale


@pytest.mark.parametrize("flat,edits,marker,stale", [
    (True, 2, None, True), (True, 0, None, False), (True, 2, SHEET_STROKES, False),
    (False, 2, None, False)])
def test_a_region_is_out_of_date_only_for_strokes_laid_on_a_sphere(monkeypatch, flat, edits, marker, stale):
    monkeypatch.setattr(rg, "sheet_for", lambda _world_dir: object() if flat else None)
    stored = {"steps": [{"tiles": [{"id": "a", "edits": 0}]}, {"tiles": [{"id": "b", "edits": edits}]}],
              **({"sheet_strokes": marker} if marker else {})}
    assert rg._round_strokes("/nowhere", stored) is stale


def test_the_marker_is_read_off_any_tile_that_laid_strokes():
    assert sheet_strokes_held(None, [{"edits": 0}, {"edits": "3"}])
    assert not sheet_strokes_held(None, [{}, {"edits": None}])
    assert not sheet_strokes_held(SHEET_STROKES, [{"edits": 5}])
