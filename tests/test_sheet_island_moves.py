"""An island moved on a closer map of a flat sheet keeps its shape (1.2).

A ring's, a flat world's or a torus's continent and region maps are flat
sheets in km, so moving or turning an island there is a rigid move in the
sheet's own km (world/region_island_moves.py ``_sheet_carry``): its outline
keeps its exact shape and area near the sheet's middle and by its ends,
across a ring's seam, where a turn of the sphere in frame degrees smeared
it. On a globe the move is the sphere's rotation, as before.
"""
import numpy as np
import pytest

from world import region_island_moves as rim
from world.frames import LAEAFrame, sheet_degrees
from world.planar_grid import Sheet, measuring

#: A ringworld's belt and a walled flat sheet.
RING = Sheet(12000.0, 2000.0, True, False)
FLAT = Sheet(8000.0, 5000.0, False)
CELL_KM = 5.0
N = 80


def _island():
    """An L of land with a notch, nothing symmetric about it."""
    mask = np.zeros((N, N), dtype=bool)
    mask[30:52, 28:36] = True
    mask[44:52, 36:50] = True
    mask[36:40, 31:33] = False
    return mask


def _moved(sheet, lat0, lon0, east_km, north_km, turn):
    with measuring(sheet):
        frame = LAEAFrame(lat0, lon0, CELL_KM, N, N, 6371.0, sheet=sheet)
        island = _island()
        z = np.where(island, 120.0, -300.0)
        known = np.ones(z.shape, dtype=bool)
        lat, lon = np.nan_to_num(frame.lat_deg), np.nan_to_num(frame.lon_deg)
        source = rim._plane_centre(frame, island)
        tlat, tlon = sheet_degrees(sheet, source["lat"], source["lon"], east_km, north_km)
        params = rim.validate_move({"move": rim._stamp(frame, z, known, island), "source": source,
                                    "target": {"lat": float(tlat), "lon": float(tlon)},
                                    "rotation_deg": turn})
        _after, set_down = rim.lay(params, z, lat, lon, frame.cell_km, known)
        # Each set-down cell's centre carried back through the move, as the
        # stamp cell it came from.
        rows, cols = np.nonzero(set_down)
        bx, by = rim._came_from(params, lat[rows, cols], lon[rows, cols])
        back = np.zeros_like(island)
        r = np.floor((frame.y_max_km - by) / CELL_KM).astype(int)
        c = np.floor((bx - frame.x_min_km) / CELL_KM).astype(int)
        back[r, c] = True
        sx, sy = frame.forward_km(source["lat"], source["lon"])
        landed = frame.forward_km(lat[rows, cols], lon[rows, cols])
    return island, set_down, back, (sx, sy), landed


@pytest.mark.parametrize("sheet,lat0,lon0", [(RING, 0.0, 0.0), (RING, 60.0, 179.0),
                                            (RING, -55.0, -179.5), (FLAT, 70.0, 165.0)],
                         ids=["ring-middle", "ring-seam-north", "ring-seam-south", "flat-corner"])
def test_a_quarter_turn_and_a_shift_set_the_island_down_whole(sheet, lat0, lon0):
    island, set_down, back, _source, _landed = _moved(sheet, lat0, lon0, 60.0, -35.0, 90.0)
    assert set_down.sum() == island.sum()
    # Undoing the move gives the very same cells: shape and area exact.
    assert np.array_equal(back, island)


@pytest.mark.parametrize("lat0,lon0", [(0.0, 0.0), (65.0, 179.6)])
def test_an_odd_turn_keeps_the_island_s_area_and_outline(lat0, lon0):
    """Turned a third of a right angle, the island cannot sit on the same
    cells, but every cell set down is within a cell of where the island's
    own ground went, and every bit of it went within a cell of land."""
    island, set_down, back, _source, _landed = _moved(RING, lat0, lon0, -40.0, 25.0, 33.0)
    assert set_down.sum() == pytest.approx(island.sum(), rel=0.05)
    rows, cols = np.nonzero(island)
    near = np.zeros_like(island)
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            near[np.clip(rows + dr, 0, N - 1), np.clip(cols + dc, 0, N - 1)] = True
    # Hausdorff one cell, both ways: what came back is on or beside the
    # island, and (to the cell the move can resolve) covers it.
    assert (back & ~near).sum() == 0
    assert (back & island).sum() / island.sum() > 0.8


def test_the_moved_island_lands_where_it_was_sent():
    """Its middle 60 km east and 35 km south of where it stood, across the
    ring's seam, not a great circle's worth of frame degrees away."""
    island, set_down, _back, (sx, sy), (x, y) = _moved(RING, 10.0, 179.7, 60.0, -35.0, 0.0)
    assert set_down.sum() == island.sum()
    assert float(np.mean(x)) - sx == pytest.approx(60.0, abs=CELL_KM)
    assert float(np.mean(y)) - sy == pytest.approx(-35.0, abs=CELL_KM)
