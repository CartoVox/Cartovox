"""A treasure map handout drawn from the saved world (world/treasure_map.py)."""
import io
import json

import pytest
from PIL import Image

from test_weather_year import build_world
from world import treasure_map as tm


@pytest.fixture
def world(tmp_path, monkeypatch):
    folder = tmp_path / "w"
    folder.mkdir()
    build_world(str(folder))
    # Two named rivers meeting near the spot, and the overlay's places.
    rivers = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"type": "river", "name": "Ashwater"},
         "geometry": {"type": "LineString", "coordinates": [[10.0, 20.0], [12.0, 20.1], [14.0, 20.0]]}},
        {"type": "Feature", "properties": {"type": "river", "name": "Dun"},
         "geometry": {"type": "LineString", "coordinates": [[12.0, 22.0], [12.05, 20.1]]}},
    ]}
    (folder / "world_features.geojson").write_text(json.dumps(rivers))
    features = [
        {"id": "town_1", "name": "Ashford", "category": "settlements", "lat": 20.0, "lon": 9.0},
        {"id": "peak_1", "name": "Twin Teeth", "category": "peaks", "lat": 30.0, "lon": 12.0},
        {"id": "site_hoard_cave_x", "name": "The Grey Hoard", "category": "hoards", "site_kind": "hoard",
         "lat": 20.1, "lon": 12.05, "summary": "A cache buried by someone who never came back for it."},
    ]
    monkeypatch.setattr(tm, "_overlay", lambda _dir: [dict(row) for row in features])
    return str(folder)


def test_requests_are_checked():
    request = tm.clean_request({"site": "site_hoard_cave_x"})
    assert request["style"] == "paper" and request["edges"] == "torn" and not request["players"]
    assert tm.clean_request({"lat": "10", "lon": "20", "players": "1"})["players"] is True
    with pytest.raises(tm.TreasureMapError):
        tm.clean_request({})
    with pytest.raises(tm.TreasureMapError):
        tm.clean_request({"lat": "95", "lon": "0"})
    with pytest.raises(tm.TreasureMapError):
        tm.clean_request({"site": "x", "edges": "frayed"})


def test_hoards_come_first_and_clues_read_what_is_really_there(world):
    offered = tm.spots(world)
    assert [row["name"] for row in offered["hoards"]] == ["The Grey Hoard"]
    assert {row["name"] for row in offered["places"]} == {"Ashford", "Twin Teeth"}
    found = tm.clues(world, 20.1, 12.05, tm._overlay(world), exclude="site_hoard_cave_x")
    # Ashford is three degrees of longitude west, about 300 km.
    assert found["landmark"]["name"] == "Ashford"
    assert found["lines"][0].endswith("east of Ashford.") and "days' walk" in found["lines"][0]
    assert found["lines"][1] == "Where the Dun meets the Ashwater."


def test_the_map_is_seeded_and_the_players_copy_has_no_coordinates(world, monkeypatch):
    request = tm.clean_request({"site": "site_hoard_cave_x", "seed": "7"})
    first = tm.render(world, request)
    assert first == tm.render(world, request)
    image = Image.open(io.BytesIO(first))
    assert image.mode == "RGBA" and image.size == (2100, 1500)
    alpha = image.getchannel("A")
    # Torn: the corners are gone, the middle is paper.
    assert alpha.getpixel((2, 2)) == 0 and alpha.getpixel((1050, 750)) == 255
    written = []
    import matplotlib.axes
    original = matplotlib.axes.Axes.text

    def text(self, x, y, s, *args, **kwargs):
        written.append(str(s))
        return original(self, x, y, s, *args, **kwargs)
    monkeypatch.setattr(matplotlib.axes.Axes, "text", text)
    tm.render(world, tm.clean_request({"site": "site_hoard_cave_x", "players": "1", "edges": "clean"}))
    assert not any("° N" in line or "° S" in line for line in written), written
    assert "Where the Dun meets the Ashwater." in written
    written.clear()
    tm.render(world, request)
    assert any("20.10° N, 12.05° E" in line for line in written)
    pdf = tm.render(world, tm.clean_request({"lat": "20", "lon": "12", "format": "pdf", "style": "ink"}))
    assert pdf.startswith(b"%PDF")


def test_without_a_tongues_script_the_map_goes_without(world, monkeypatch):
    monkeypatch.setattr(tm, "_script_tongue", lambda _dir: None)
    assert tm._script_strokes(world, "The Grey Hoard") == []
    assert tm.spots(world)["script"] is False
    assert tm.render(world, tm.clean_request({"site": "site_hoard_cave_x", "edges": "burnt"})).startswith(b"\x89PNG")


def test_every_named_place_can_be_marked(world, monkeypatch):
    rows = [{"id": f"peak_{index}", "name": f"Peak {index:04d}", "category": "peaks", "lat": 1.0, "lon": 2.0}
            for index in range(900)]
    monkeypatch.setattr(tm, "_overlay", lambda _dir: rows)
    assert tm.spots(world)["places"][-1]["name"] == "Peak 0899"
