"""The world tour: saved views in order with captions, saved with revision
checks and exported as one offline page."""

import json

import pytest
from PIL import Image

from world import map_views, world_tour
from world.map_documents import DocumentConflict


def _view(name, x=0.5, y=0.5, zoom=1.0):
    return {"name": name, "layer": "relief", "layer_title": "Relief",
            "camera": {"x": x, "y": y, "zoom": zoom}, "turn": 90, "filters": None,
            "presentation": {"projection": "equirectangular", "map_style": "atlas", "shallows": "on"},
            "landmarks": {"enabled": False, "categories": [], "realm": ""},
            "grid": {"mode": "off", "size": {"square": "5", "hex": "500"}}}


@pytest.fixture
def world(tmp_path):
    for name, x in (("The north", 0.3), ("The capital", 0.6)):
        revision = map_views.read(str(tmp_path))["revision"]
        map_views.change(str(tmp_path), {"action": "create", "revision": revision, "view": _view(name, x=x)})
    (tmp_path / "projection_sources").mkdir()
    Image.new("RGB", (64, 32), (40, 90, 60)).save(tmp_path / "projection_sources" / "01_relief.png")
    (tmp_path / "world.json").write_text(json.dumps({"name": "Thessaly"}))
    return str(tmp_path)


def _ids(world):
    return [row["id"] for row in map_views.read(world)["views"]]


def test_a_tour_saves_its_stops_in_order(world):
    north, capital = _ids(world)
    saved = world_tour.save(world, {"revision": 0, "title": "Session zero", "stops": [
        {"view_id": capital, "caption": "Where it begins", "seconds": 999},
        {"view_id": north, "caption": "", "notes": "The pass is held", "gm_only": True},
    ]})
    assert saved["revision"] == 1 and saved["title"] == "Session zero"
    assert [stop["view_id"] for stop in saved["stops"]] == [capital, north]
    assert saved["stops"][0]["seconds"] == world_tour.MAX_SECONDS
    assert saved["stops"][1]["gm_only"] is True and not saved["stops"][1]["missing"]
    with pytest.raises(DocumentConflict):
        world_tour.save(world, {"revision": 0, "stops": []})


def test_a_deleted_view_is_reported_not_dropped(world):
    north, capital = _ids(world)
    world_tour.save(world, {"revision": 0, "stops": [{"view_id": north}, {"view_id": capital}]})
    revision = map_views.read(world)["revision"]
    map_views.change(world, {"action": "delete", "revision": revision, "id": north})
    stops = world_tour.read(world)["stops"]
    assert [stop["missing"] for stop in stops] == [True, False]


def test_the_page_plays_the_stops_and_the_players_copy_keeps_secrets(world):
    north, capital = _ids(world)
    world_tour.save(world, {"revision": 0, "stops": [
        {"view_id": north, "caption": "The north", "notes": "Secret door"},
        {"view_id": capital, "caption": "</script><b>Capital</b>", "gm_only": True},
    ]})
    page = world_tour.build(world)
    assert page["stops"] == 2 and "Secret door" in page["html"]
    assert "</script><b>" not in page["html"] and "data:image/jpeg;base64," in page["html"]
    assert "http://" not in page["html"] and "https://" not in page["html"]
    players = world_tour.build(world, players=True)
    assert players["stops"] == 1 and "Secret door" not in players["html"]
    assert "Capital" not in players["html"]


def test_each_stop_is_shown_in_its_views_projection(world):
    north, capital = _ids(world)
    revision = map_views.read(world)["revision"]
    robinson = _view("Robinson", x=0.4)
    robinson["presentation"]["projection"] = "robinson"
    map_views.change(world, {"action": "create", "revision": revision, "view": robinson})
    third = _ids(world)[2]
    world_tour.save(world, {"revision": 0, "stops": [
        {"view_id": north}, {"view_id": third}, {"view_id": capital}]})
    stops = world_tour.stops_for_page(world, players=False)
    assert [stop["projection"] for stop in stops] == ["equirectangular", "robinson", "equirectangular"]
    # The plain grid's turn moves its camera; Robinson does not turn.
    assert stops[0]["camera"]["x"] == pytest.approx(0.3 + 90 / 360)
    assert stops[1]["camera"]["x"] == pytest.approx(0.4)
    page = world_tour.build(world)["html"]
    data = json.loads(page.split('<script id="tour" type="application/json">')[1].split("</script>")[0])
    assert [row["projection"] for row in data["sheets"]] == ["equirectangular", "robinson"]
    assert [stop["sheet"] for stop in data["stops"]] == [0, 1, 0]
    assert data["sheets"][1]["width"] == 64
    # Each picture is in the page once: the first as the <img>, the other as data.
    assert page.count("data:image/jpeg;base64,") == 2


def test_an_empty_tour_has_no_page(world):
    with pytest.raises(ValueError):
        world_tour.build(world)
