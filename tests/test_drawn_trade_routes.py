import pytest

from world.lore_override import apply_lore_overrides, get_lore_overrides, save_lore_overrides
from world.trade_routes import clean_routes


def test_drawn_trade_routes_persist_in_canon_without_replacing_generated_trade(tmp_path):
    route = {"id": "trade_123", "title": "  Spice passage  ", "coordinates": [[174, 7], [186, 8]],
             "notes": "Seasonal"}
    save_lore_overrides(str(tmp_path), {"trade": {"drawn_routes": [route]}})
    generated = {"trade": {"routes": [{"name": "Simulated route"}], "resources": []}}
    trade = apply_lore_overrides(generated, get_lore_overrides(str(tmp_path)))["trade"]
    assert trade["routes"] == generated["trade"]["routes"]
    assert trade["drawn_routes"] == [{**route, "title": "Spice passage", "coordinates": [[174, 7], [-174, 8]]}]
    save_lore_overrides(str(tmp_path), {"trade": {"drawn_routes": [], "currency_system": "Crowns"}})
    assert get_lore_overrides(str(tmp_path))["trade"] == {"currency_system": "Crowns"}


@pytest.mark.parametrize("points", [[], [[0, 0]], [[0, 0], [360, 0]], [[0, 0], [None, 1]]])
def test_a_route_requires_distinct_drawable_points(points):
    with pytest.raises(ValueError, match="trade route|map points"):
        clean_routes([{"id": "trade_a", "title": "Route", "coordinates": points}])


def test_duplicate_route_ids_are_refused():
    route = {"id": "trade_a", "title": "Route", "coordinates": [[0, 0], [3, 1]]}
    with pytest.raises(ValueError, match="unique identifier"):
        clean_routes([route, route])
