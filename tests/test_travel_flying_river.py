"""Flying and river-boat journeys over the saved world."""
import json
from pathlib import Path

import numpy as np
import pytest

from world.travel import solve_travel_route
from world.travel_inputs import travel_places


def _world(root, places, *, river_row=None, peak=None, wind=0.0):
    """Land with a sea from column 20 to 27; a river running east along
    ``river_row`` to the sea, and a peak column if asked."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    land = np.ones((24, 48), bool)
    land[:, 20:28] = False
    h, w = land.shape
    elevation = np.where(land, 100., -100.).astype(np.float32)
    width = np.zeros(land.shape, np.float32)
    receiver = np.full(land.shape, -1, np.int32)
    if river_row is not None:
        width[river_row, 2:20] = 40.
        for col in range(2, 20):
            receiver[river_row, col] = river_row * w + col + 1
    if peak is not None:
        elevation[4:20, peak] = 6000.
    np.savez_compressed(
        root / 'world_data.npz', land=land, lake=np.zeros_like(land), elevation=elevation,
        biome_id=np.where(land, 6, 0).astype(np.int16),
        temp_annual=np.full(land.shape, 18., np.float32),
        temp_warmest=np.full(land.shape, 25., np.float32),
        temp_coldest=np.full(land.shape, 5., np.float32),
        precip_annual=np.full(land.shape, 1000., np.float32),
        channel_width_m=width, channel_receiver=receiver,
        wind_u=np.full(land.shape, wind, np.float32), wind_v=np.zeros(land.shape, np.float32))
    rows = [{'row': r, 'col': c, 'lat': 90 - (r + .5) * 180 / h, 'lon': -180 + (c + .5) * 360 / w,
             'port': not land[r, c - 1] or not land[r, (c + 1) % w], 'coast_distance_km': 500.}
            for r, c in places]
    (root / 'world_summary.json').write_text(json.dumps({
        'cradles': rows, 'secondary_centres': [], 'towns': [],
        'names': {'cities': {f'C{i + 1}': f'Town {i + 1}' for i in range(len(rows))}}}))
    (root / 'world_config.json').write_text(json.dumps({'radius_km': 1000., 'port_max_coast_km': 300.}))
    return str(root)


def test_a_river_boat_runs_faster_down_the_current_than_up_it(tmp_path):
    root = _world(tmp_path, [(10, 3), (10, 18)], river_row=10)
    down = solve_travel_route(root, 'C1', 'C2', mode='riverboat')
    up = solve_travel_route(root, 'C2', 'C1', mode='riverboat')
    assert down['water_way']['downstream_km'] > 0 and up['water_way']['upstream_km'] > 0
    assert down['water_way']['portage_km'] == 0
    assert up['travel_days'] > 2 * down['travel_days']
    assert down['road_share'] is None and down['river_crossings'] == 0


def test_a_river_boat_needs_water_beside_both_towns(tmp_path):
    root = _world(tmp_path, [(10, 3), (2, 10)], river_row=10)
    modes = {place['id']: place['modes'] for place in travel_places(root)['places']}
    assert 'riverboat' in modes['C1'] and 'riverboat' not in modes['C2']
    with pytest.raises(ValueError, match='river boat'):
        solve_travel_route(root, 'C1', 'C2', mode='riverboat')


def test_a_flyer_crosses_the_sea_and_turns_aside_from_peaks_above_its_ceiling(tmp_path):
    root = _world(tmp_path, [(10, 10), (10, 30)], peak=17)
    result = solve_travel_route(root, 'C1', 'C2', mode='griffon')
    assert result['flight']['ceiling_m'] == 4500.
    cells = {(int((90 - lat) / 7.5), int((lon + 180) / 7.5) % 48) for lon, lat in result['route']['coordinates']}
    assert not any(col == 17 and 4 <= row < 20 for row, col in cells)
    # The dragon flies higher than the peaks and straight over them.
    dragon = solve_travel_route(root, 'C1', 'C2', mode='dragon')
    assert dragon['distance_km'] <= result['distance_km']
    assert any(hazard['label'] == 'long flights over open water' for hazard in result['hazards'])
    assert result['tolls'] is None and result['route_kinds'] == []
