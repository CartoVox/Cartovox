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


# -- a ring's strip beyond its field on continent and region maps ---------------

import numpy as np

from world import continent_views as cv
from world import ringworld
from world.biomes import BIOME_COLORS, BIOME_INDEX


def _strip_rows(h=8, w=6, strip=2):
    space = np.zeros((h, w), dtype=bool)
    space[:strip] = True
    return space


def test_the_strip_leaves_the_temperature_scale_to_the_air():
    space = _strip_rows()
    land = np.ones(space.shape, dtype=bool)
    t = np.where(space, -45.0, np.linspace(10.0, 30.0, space.size).reshape(space.shape))
    assert cv.stretched_range("temperature", t, land)[0] <= -45.0
    low, high = cv.stretched_range("temperature", t, land, space)
    assert low >= 10.0 - 1.0 and high <= 31.0
    # A map all strip keeps a range of its own.
    assert cv.stretched_range("temperature", t, land, np.ones_like(space)) == \
        cv.stretched_range("temperature", t, land)


def test_relief_and_temperature_draw_the_strip_off_the_air():
    space = _strip_rows()
    land = np.ones(space.shape, dtype=bool)
    land[0, :3] = False
    shade = np.full(space.shape, 0.5)
    values = {"elevation": np.where(land, 200.0, -300.0), "temp_annual": np.full(space.shape, -45.0),
              "_airless": space}
    lit = 0.62 + 0.5 * 0.5
    relief = cv.colour("relief", values, land, shade)
    assert np.allclose(relief[1, 0], np.asarray(BIOME_COLORS[BIOME_INDEX["polar_desert"]]) * lit)
    assert np.allclose(relief[0, 0], np.asarray(BIOME_COLORS[BIOME_INDEX["ice_cap"]]) * lit)
    plain = cv.colour("relief", {k: v for k, v in values.items() if k != "_airless"}, land, shade)
    assert np.allclose(relief[~space], plain[~space])
    temperature = cv.colour("temperature", values, land, shade, scale=(10.0, 30.0))
    assert np.allclose(temperature[space], cv.STRIP_RGB * (0.78 + 0.3 * 0.5))
    assert not np.allclose(temperature[~space][0], cv.STRIP_RGB * (0.78 + 0.3 * 0.5))


def test_the_key_names_the_strip_only_where_there_is_one():
    space = _strip_rows()
    land = np.ones(space.shape, dtype=bool)
    land[:, :2] = False
    values = {"temp_annual": np.zeros(space.shape), "land": land,
              "elevation": np.where(land, np.linspace(10.0, 2400.0, space.size).reshape(space.shape),
                                    -800.0)}
    for view in ("temperature", "relief"):
        bare = cv.native_key(view, None, values, scale=(0.0, 10.0))
        assert not (bare.get("value_scale") or {}).get("swatches"), view
    temperature = cv.native_key("temperature", None, {**values, "_airless": space}, scale=(0.0, 10.0))
    assert [s["label"] for s in temperature["value_scale"]["swatches"]] == [cv.STRIP_LABEL]
    relief = cv.native_key("relief", None, {**values, "_airless": space})
    labels = [s["label"] for s in relief["value_scale"]["swatches"]]
    assert labels[-2:] == ["Bare rock", "Sea ice"]


class _Frame:
    """A frame on a sheet whose latitude is its north-south km (as a flat
    world's: 90 degrees at the top of a belt 180 km across)."""
    h, w, cell_km, x_min_km, y_max_km = 12, 5, 15.0, 0.0, 90.0

    def inverse_km(self, x, y):
        return np.asarray(y, dtype=float) + 0.0 * np.asarray(x), np.asarray(x, dtype=float)


def test_a_frames_strip_is_the_worlds_whole_rows(monkeypatch):
    world = np.zeros((6, 4), dtype=bool)
    world[0] = True               # the world's first row: latitude 90 to 60
    world[-1, 1] = True           # a row with any strip cell is a strip row
    monkeypatch.setattr(ringworld, "saved_world_airless", lambda _w: world)
    frame = _Frame()
    whole = ringworld.frame_airless("w", frame)
    # Rows of 15 km from latitude 90: the first two lie in the world's first row.
    assert whole[:, 0].tolist() == [True, True] + [False] * 8 + [True, True]
    assert whole.all(axis=1).tolist() == whole.any(axis=1).tolist()
    some = ringworld.frame_airless("w", frame, np.arange(1, 4), np.arange(2, 5))
    assert np.array_equal(some, whole[1:4, 2:5])
    assert ringworld.frame_airless("w", frame, np.arange(3, 9), np.arange(5)) is None
    monkeypatch.setattr(ringworld, "saved_world_airless", lambda _w: None)
    assert ringworld.frame_airless("w", frame) is None


def test_each_side_of_the_field_reads_its_own_side_on_a_finer_step(monkeypatch):
    from world import region_generation as rg
    space = _strip_rows(h=6, w=4, strip=2)
    monkeypatch.setattr(ringworld, "frame_airless", lambda _w, _f, *a: space)
    fine, air_rows, strip_from = rg._strip_sides("w", SimpleNamespace(frame=None), (0, 6, 0, 4), 3)
    assert fine.shape == (18, 12) and fine[:6].all() and not fine[6:].any()
    assert air_rows.tolist() == [2, 2, 2, 3, 4, 5]
    assert strip_from.tolist() == [0, 1, 1, 1, 1, 1]
    # Rain read between the cells stays off the strip, and the air keeps its own.
    rain = np.where(space, 0.0, 1500.0)
    from world import downscale as ds
    read = np.where(fine, ds._bilinear(rain[strip_from], 3), ds._bilinear(rain[air_rows], 3))
    assert read[fine].max() == 0.0 and read[~fine].min() == pytest.approx(1500.0)
    assert rg._strip_sides("w", SimpleNamespace(frame=None), (2, 6, 0, 4), 3) is None
