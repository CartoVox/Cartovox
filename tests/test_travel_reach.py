"""The reach map and news table, which search the same ground one journey
is costed on."""
import pytest

from tests.test_travel_flying_river import _world
from world import travel_reach
from world.travel import solve_travel_route


def test_a_following_wind_shortens_a_flight_and_the_reach_map_agrees(tmp_path):
    calm = _world(tmp_path / 'calm', [(10, 4), (10, 16)])
    windy = _world(tmp_path / 'windy', [(10, 4), (10, 16)], wind=12.0)
    still = solve_travel_route(calm, 'C1', 'C2', mode='airship', profile='fastest')
    helped = solve_travel_route(windy, 'C1', 'C2', mode='airship', profile='fastest')
    assert helped['travel_days'] < still['travel_days']
    assert helped['wind_advantage']['applied_to_time'] is True
    reached = {row['id']: row for row in travel_reach.reach(windy, 'C1', 'airship', max_days=30)['places']}
    assert reached['C2']['days'] == pytest.approx(helped['travel_days'], abs=0.15)


def test_reach_bands_and_towns_match_single_journeys(tmp_path):
    root = _world(tmp_path, [(10, 3), (10, 12), (14, 16), (10, 36)])
    result = travel_reach.reach(root, 'C1', 'horse', max_days=30)
    by_id = {row['id']: row for row in result['places']}
    assert 'C4' not in by_id  # across the sea
    journey = solve_travel_route(root, 'C1', 'C2', mode='horse', profile='fastest')
    assert by_id['C2']['days'] == pytest.approx(journey['travel_days'], abs=0.15)
    assert [band['days'] for band in result['bands']] == [1, 3, 7, 14, 30]
    assert sum(band['towns'] for band in result['bands']) == len(result['places'])
    assert result['places'] == sorted(result['places'], key=lambda row: (row['days'], row['name']))
    png = travel_reach.overlay_png(root, 'C1', 'horse', max_days=7, width=256)
    assert png[:8] == b'\x89PNG\r\n\x1a\n'


def test_news_crosses_the_sea_while_an_army_marches_the_long_way_round(tmp_path):
    root = _world(tmp_path, [(10, 19), (10, 12), (10, 28)])
    result = travel_reach.news_spread(root, 'C1', start_day=10)
    rows = {row['id']: row for row in result['places']}
    assert rows['C3']['arrivals']['news']['by'] == 'sea'
    army = rows['C3']['arrivals']['army']
    assert army['by'] == 'land' and army['days'] > 5 * rows['C3']['arrivals']['news']['days']
    assert rows['C2']['arrivals']['army']['day'] >= 10
    plague, word = rows['C2']['arrivals']['plague'], rows['C2']['arrivals']['news']
    assert plague['days'] > word['days']
    lines = travel_reach.news_csv(result).splitlines()
    assert lines[0].startswith('town,realm,port') and len(lines) == 3


def test_the_routes_answer_json_a_map_layer_and_csv(tmp_path):
    from studio_routes.travel_sheets import get_travel_news, get_travel_reach, get_travel_reach_file
    root = _world(tmp_path, [(10, 3), (10, 12), (10, 19), (10, 28)])
    reached = get_travel_reach('w', root, {'origin': ['C1'], 'mode': ['foot'], 'days': ['14']}, {})
    assert reached.status == 200 and reached.body['max_days'] == 14
    layer = get_travel_reach_file('w', root, {'origin': ['C1'], 'format': ['layer']}, {})
    assert layer.status == 200 and layer.body[:4] == b'\x89PNG'
    picture = get_travel_reach_file('w', root, {'origin': ['C1'], 'days': ['14']}, {})
    assert picture.status == 200 and picture.body[:4] == b'\x89PNG'
    # The key shows each band's own colour (over the pale card), so the map can be read.
    from io import BytesIO
    import numpy as np
    from PIL import Image
    from world.travel_reach import BAND_COLOURS
    pixels = np.asarray(Image.open(BytesIO(picture.body)).convert('RGB')).astype(int)
    corner = pixels[int(pixels.shape[0] * .9):, :pixels.shape[1] // 2]
    assert len(set(BAND_COLOURS)) >= 6  # one for every band a journey can have
    for colour in BAND_COLOURS[:3]:
        shown = np.array(colour) * (135 / 255) + np.array((0xfb, 0xf8, 0xf0)) * (1 - 135 / 255)
        assert (np.abs(corner - shown).max(axis=-1) <= 3).sum() > 50, colour
    table = get_travel_reach_file('w', root, {'origin': ['C1'], 'format': ['csv']}, {})
    assert table.body.decode().startswith('town,tier,realm,days,km')
    news = get_travel_news('w', root, {'origin': ['C3'], 'format': ['csv']}, {})
    assert news.status == 200 and b'news days' in news.body
    assert get_travel_reach('w', root, {'origin': ['nowhere']}, {}).status == 409
    assert get_travel_reach('w', root, {}, {}).status == 400
