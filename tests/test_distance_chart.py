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


def test_the_drawn_chart_and_the_routes_errors_speak_the_readers_language(root, monkeypatch):
    from matplotlib.axes import Axes
    from studio_routes.travel_sheets import get_travel_distances, get_travel_distances_file
    said = []
    original = Axes.text

    def text(self, x, y, words, *args, **kwargs):
        said.append(words)
        return original(self, x, y, words, *args, **kwargs)

    monkeypatch.setattr(Axes, "text", text)
    drawn = get_travel_distances_file("w", root, {"ids": ["C1,C2"], "modes": ["foot"], "format": ["svg"],
                                                 "lang": ["de"]}, {})
    assert drawn.status == 200
    assert "Entfernungen und Tage zwischen 2 Städten" in said and "km · Zu Fuß (Tage)" in said
    refused = get_travel_distances("w", root, {"ids": ["C1,nowhere"]}, {})
    assert refused.status == 409
    assert refused.body["i18n"]["error"]["key"] == "Choose at least two known towns"


def test_the_reader_companion_charts_its_realms_or_the_capitals(root):
    from world.reader_packet import _distances
    [(name, result)] = _distances(root, [])
    assert name == "Distances between the capitals" and len(result["towns"]) == 5
    # A realm with fewer than two towns has no chart.
    assert _distances(root, [{"kind": "realms", "name": "Nowhere"}]) == []


def test_the_handbooks_gain_the_capitals_chart_as_they_are_downloaded(root, tmp_path):
    import io
    import zipfile
    from world.handbook import TRAVEL_CHECK, with_distances
    saved = tmp_path / "realm_handbooks.zip"
    with zipfile.ZipFile(saved, "w") as archive:
        archive.writestr("handbooks/README.md", "# Realm handbooks")
        archive.writestr("handbooks/Westreach.md", f"## Writing checklist\n{TRAVEL_CHECK}\n")
    archive = zipfile.ZipFile(io.BytesIO(with_distances(root, str(saved))))
    assert {"handbooks/Distances.md", "handbooks/Distances.svg"} <= set(archive.namelist())
    assert "[[Distances]]" in archive.read("handbooks/README.md").decode()
    assert f"{TRAVEL_CHECK} ([[Distances]])" in archive.read("handbooks/Westreach.md").decode()
    assert "| **Town 2** |" in archive.read("handbooks/Distances.md").decode()
    # Without the saved ground to travel there is no chart to add.
    (tmp_path / "bare").mkdir()
    assert with_distances(str(tmp_path / "bare"), str(saved)) is None
