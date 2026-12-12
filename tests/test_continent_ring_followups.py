"""Ring continents after the frame hold and on the wrap's far side."""
from types import SimpleNamespace

import pytest

from world import continent_peoples as cp
from world import continents as cn


def _analysis(plane, frame):
    return {"grid": SimpleNamespace(plane=plane), "digest": "d",
            "continents": [{"number": 1, "frames": {"standard": frame}}]}


@pytest.fixture
def described(monkeypatch):
    monkeypatch.setattr(cn, "frame_description", lambda cf: dict(cf))


def _stored(frame):
    from world.continent_generation import TERRAIN_ALGORITHM
    return {"status": "generated", "algorithm": cn.ALGORITHM, "world": {"generation_digest": "d"},
            "generation": {"algorithm": TERRAIN_ALGORITHM}, "continent": {"number": 1},
            "frame": dict(frame)}


NOW = {"lat0": -6.0, "lon0": -72.0, "x_min_km": -2346.0, "y_max_km": 1057.7,
       "width_km": 4692.3, "height_km": 1990.4}


def test_a_flat_continent_framed_past_the_sheets_end_is_out_of_date(described):
    # Generated before the frame was held to the belt (ce574936e): taller.
    old = dict(NOW, y_max_km=1150.0, height_km=2173.1)
    assert cn.status_of(_stored(old), _analysis(True, NOW)) == "out_of_date"
    assert cn.status_of(_stored(NOW), _analysis(True, NOW)) == "generated"


def test_a_globes_continents_are_never_marked_by_their_frame(described):
    old = dict(NOW, height_km=2173.1)
    assert cn.status_of(_stored(old), _analysis(False, NOW)) == "generated"


def test_a_line_across_the_rings_far_side_stays_continuous():
    # 1,246 fine cells round the ring: the frame wraps points half a turn
    # either side of its centre, so neighbours across the far side jumped.
    frame = SimpleNamespace(cell_km=10.0, sheet=SimpleNamespace(width_km=12460.0, height_km=2000.0,
                                                                wraps=True, wraps_y=False))
    line = [(70.0, 867.0), (72.0, -379.0), (72.0, -377.0)]
    assert cp._unwrapped(line, frame) == [(70.0, 867.0), (72.0, 867.0), (72.0, 869.0)]
    # Clipped, the jump was a piece from the frame's right edge to its left.
    from world import regional_refinement_places as rp
    assert list(rp._clip_pieces(cp._unwrapped(line, frame), 207, 488)) == []
    assert any(piece for piece, *_ in rp._clip_pieces(line, 207, 488))
    # A globe's frame has no sheet: nothing moves.
    assert cp._unwrapped(line, SimpleNamespace(cell_km=10.0)) == line
