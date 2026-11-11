"""A place's climate chart and almanac (world/climograph.py, world/place_almanac.py),
read from a small saved world."""
import csv
import io

import pytest

from test_weather_year import build_world
from world import climograph as cg
from world import place_almanac as pa


@pytest.fixture
def world(tmp_path):
    return build_world(str(tmp_path))


def test_months_follow_the_moon_or_fall_back_to_twelve():
    lunar = cg.month_spans(402.0, {"month": {"whole_months_in_a_year": 14}})
    assert lunar["count"] == 14 and lunar["lunar"]
    assert abs(lunar["days"] * 14 - 402.0) < 1e-9
    moonless = cg.month_spans(402.0, {"month": None})
    assert moonless["count"] == 12 and not moonless["lunar"]
    too_many = cg.month_spans(402.0, {"month": {"whole_months_in_a_year": 80}})
    assert too_many["count"] == 12


def test_a_place_keeps_its_annual_figures_through_its_months(world):
    chart = cg.climograph(world, 40.0, 0.0, "Harbourtown")
    assert chart["available"]
    months = chart["months"]
    assert len(months) == chart["month_count"]
    # The months add up to the place's own annual rain and average its temperature.
    assert abs(sum(m["rain_mm"] for m in months) - 700.0) < 2.0
    from world.hover_reading import read_point
    assert abs(chart["year"]["temperature_c"] - read_point(world, 40.0, 0.0)["temperature_c"]) < 0.3
    for month in months:
        assert month["low_c"] < month["temperature_c"] < month["high_c"]
        assert month["coldest_night_c"] < month["low_c"] and month["warmest_day_c"] > month["high_c"]
        assert month["dry"] == (month["rain_mm"] < 2.0 * month["temperature_c"])
    # A northern place is coldest near midwinter and warmest near midsummer.
    assert chart["year"]["warmest_month"]["value"] - chart["year"]["coldest_month"]["value"] > 8.0


def test_the_chart_and_table_download(world):
    chart = cg.climograph(world, 40.0, 0.0, "Cost $5 town")
    svg = cg.draw(chart, "svg", units="imperial")
    assert svg.startswith(b"<?xml") and b"\xc2\xb0F" in svg
    assert cg.draw(chart, "png")[:8] == b"\x89PNG\r\n\x1a\n"
    rows = list(csv.reader(io.StringIO(cg.table_csv(chart).decode())))
    assert rows[0][0] == "month" and rows[-1][0] == "year"
    assert len(rows) == len(chart["months"]) + 2


def test_a_world_without_seasons_says_so(tmp_path):
    world = build_world(str(tmp_path), seasonal=False)
    chart = cg.climograph(world, 40.0, 0.0)
    assert chart["available"] is False and chart["note"]
    with pytest.raises(LookupError):
        cg.draw(chart, "svg")


def test_the_almanac_matches_the_scene_cards_sun(world):
    from world.gazetteer import _World
    from world.manuscript.scene_context import daylight_hours

    book = pa.almanac(world, 60.0, 10.0)
    assert book["available"] and book["rows"]
    calendar = _World(world).calendar
    row = book["rows"][3]
    expected = daylight_hours(calendar, 402.0, 23.4, 24.0, 60.0, row["day"])
    assert abs(row["daylight_hours"] - round(expected, 2)) < 0.02
    hours = [r["daylight_hours"] for r in book["rows"]]
    assert book["daylight"]["longest_hours"] == max(hours) > 16
    assert book["daylight"]["shortest_hours"] == min(hours) < 8
    assert [m["id"] for m in book["seasons"]][0] == "spring_equinox"
    southern = pa.almanac(world, -60.0, 10.0)
    assert southern["seasons"][0]["id"] == "autumn_equinox"


def test_moon_quarters_tides_and_eclipses(world):
    book = pa.almanac(world, 0.0, 0.0, step="week")
    phases = [m["phase"] for m in book["moon"][:4]]
    assert phases == ["new", "first_quarter", "full", "last_quarter"]
    tides = book["tides"]
    assert tides["high_water_every_hours"] > 12.0
    assert [t["kind"] for t in tides["dates"][:2]] == ["spring", "neap"]
    assert book["eclipses"]["available"]
    for event in book["eclipses"]["events"]:
        assert 1 <= event["day"] <= 403 and event["kind"] in pa.ECLIPSE_WORDS
    rows = list(csv.reader(io.StringIO(pa.table_csv(book).decode())))
    assert rows[0][0] == "row"
    assert pa.draw(book, "png")[:4] == b"\x89PNG"


def test_the_almanac_reads_the_nearest_coasts_tide(world):
    # build_world saves a 9 m spring range along row 45.
    book = pa.almanac(world, 90.0 - 45.5 * 3.0, 0.0)
    assert book["tides"]["spring_range_m"] == 9.0
    inland = pa.almanac(world, 90.0 - 32 * 3.0, 0.0)
    assert inland["tides"]["spring_range_m"] is None


def test_routes_answer_json_and_files(world):
    from studio_routes import almanac as routes
    query = {"lat": ["40"], "lon": ["0"], "name": ["Harbourtown"]}
    answer = routes.get_climograph("w1", world, query, {})
    assert answer.status == 200 and answer.body["place"]["name"] == "Harbourtown"
    picture = routes.get_climograph_file("w1", world, {**query, "format": ["svg"], "lang": ["de"]}, {})
    assert picture.status == 200 and picture.content_type == "image/svg+xml"
    table = routes.get_almanac_file("w1", world, {**query, "format": ["csv"]}, {})
    assert table.status == 200 and table.body.startswith(b"row,")
    assert routes.get_almanac("w1", world, {"lat": ["x"]}, {}).status == 400
    assert routes.get_climograph_file("w1", world, {**query, "format": ["gif"]}, {}).status == 400


def test_the_years_eclipses_are_seen_where_the_explorer_is_sent(world):
    from world import sky_observatory as sky
    calendar = sky.eclipse_calendar(world)
    cfg, _setup = sky._saved_sky(world)
    for event in calendar["events"]:
        assert 0 <= event["day"] < cfg.year_length_days
        assert 0 <= event["hour"] < cfg.day_length_hours
        seen = sky.view(world, day=event["day"], hour=event["hour"], lat=event["at"]["lat"],
                        lon=event["at"]["lon"], layer="eclipse")
        moon = seen["moons"][0]
        if event["kind"].startswith("solar"):
            assert event["track"] and moon["local_solar_eclipse"] != "none"
        else:
            assert moon["lunar_eclipse"] != "none"
