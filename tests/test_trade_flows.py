"""Trade flows: one good's makers, buyers and routes, read from the markets model."""
import json

import pytest

from tests.test_markets import marketed
from world import markets, trade_flows


@pytest.fixture
def world(tmp_path):
    summary, lore = marketed()
    markets.apply(lore, {})
    (tmp_path / "world_summary.json").write_text(json.dumps(summary))
    (tmp_path / "world_lore.json").write_text(json.dumps(lore))
    return str(tmp_path), lore


def _carried(lore):
    """A good some market buys from a town that is not its own seat."""
    for market in lore["markets"]:
        for good, price in market["prices"].items():
            if price.get("price") is not None and price.get("origin") not in (None, market["settlement"]):
                return good, market
    raise AssertionError("the fixture carries nothing")


def test_a_carried_good_runs_from_its_maker_to_the_market_that_buys_it(world):
    folder, lore = world
    good, market = _carried(lore)
    result = trade_flows.flows(folder, good)
    flow = next(row for row in result["flows"] if row["to"] == market["id"])
    assert flow["from"] == market["prices"][good]["origin"]
    first, last = flow["points"][0], flow["points"][-1]
    assert [market["lat"], market["lon"]] == pytest.approx(last, abs=1e-6)
    assert first != last and 0 < flow["weight"] <= 1
    assert result["makers"] and all(row["weight"] > 0 for row in result["makers"])
    words = [trade_flows.WORD_ORDER.get(row["word"], 9) for row in result["markets"]]
    assert words == sorted(words)


def test_routes_follow_the_recorded_courses_and_turn_to_join(tmp_path):
    (tmp_path / "transport_source.json").write_text(json.dumps({
        "grid": {"width": 360, "height": 180},
        "settlement": {"roads": [[[10, 10], [10, 11], [10, 12]], [[12, 12], [11, 12], [10, 12]]],
                       "sea_lanes": [], "railways": []}}))
    courses = trade_flows._Courses(str(tmp_path))
    assert courses.latlon((10, 10)) == (79.5, -169.5)
    line = trade_flows._join([courses.course("road_1"), courses.course("road_2")], courses.latlon((10, 10)))
    assert line[0] == line[1] == courses.latlon((10, 10))
    assert line[-1] == courses.latlon((12, 12))
    assert courses.course("road_9") == [] and courses.course("canal_1") == []


def test_the_commodity_sheet_lists_every_traded_good_and_unknown_goods_are_refused(world):
    folder, lore = world
    sheet = trade_flows.commodity_sheet(folder)
    assert {row["id"] for row in sheet["goods"]} == set(trade_flows.goods_traded(lore))
    assert all(row["markets"] >= 1 and row["cheapest"]["market"] for row in sheet["goods"])
    assert trade_flows.sheet_csv(sheet).splitlines()[0].startswith("good,group")
    with pytest.raises(LookupError):
        trade_flows.flows(folder, "unobtainium")
