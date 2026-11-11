"""The triangular distance chart: one search per town and mode, read for every pair."""
import pytest

from tests.test_travel_flying_river import _world
from world import distance_chart
from world.travel import solve_travel_route


@pytest.fixture
def root(tmp_path):
    return _world(tmp_path, [(10, 3), (10, 12), (14, 16), (10, 19), (10, 28)])


def test_every_pair_once_with_the_journey_labs_days(root):
    result = distance_chart.chart(root, ids=['C1', 'C2', 'C4', 'C5'])
    assert [town['id'] for town in result['towns']] == ['C1', 'C2', 'C4', 'C5']
    assert len(result['pairs']) == 6
    pair = next(row for row in result['pairs'] if {row['a'], row['b']} == {'C1', 'C2'})
    journey = solve_travel_route(root, 'C1', 'C2', mode='horse', profile='fastest')
    assert pair['days']['horse'] == pytest.approx(journey['travel_days'], abs=0.15)
    assert pair['km'] == pytest.approx(journey['distance_km'], rel=0.05)
    # Across the sea only a ship joins the two shores; inland towns take none.
    across = next(row for row in result['pairs'] if {row['a'], row['b']} == {'C4', 'C5'})
    assert across['days']['ship'] is not None
    assert pair['days']['ship'] is None


def test_the_capitals_are_the_default_and_unknown_towns_are_refused(root):
    result = distance_chart.chart(root, count=3)
    assert [town['id'] for town in result['towns']] == ['C1', 'C2', 'C3']
    with pytest.raises(LookupError):
        distance_chart.chart(root, ids=['C1', 'nowhere'])


def test_the_downloads(root):
    result = distance_chart.chart(root, ids=['C1', 'C2', 'C3'], modes=['foot'])
    assert distance_chart.chart_csv(result).splitlines()[0] == 'from,to,km,foot days'
    markdown = distance_chart.chart_markdown(result)
    assert '## Distance (km)' in markdown and '## On foot (days)' in markdown
    assert distance_chart.draw(result, 'pdf')[:4] == b'%PDF'
    assert b'<svg' in distance_chart.draw(result, 'svg')[:400]
