"""A journey of several legs (world/travel.py solve_itinerary): each leg its
own way of travel and rest days, summed and journalled as one journey."""
import pytest

from professionalization_world import build_professionalization_world
from world.travel import itinerary_markdown, solve_itinerary, solve_travel_route


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    return str(build_professionalization_world(tmp_path_factory.mktemp("itinerary")))


def test_the_legs_sum_to_the_journey_and_rest_where_they_end(world):
    out = solve_itinerary(world, ["C1", "s1", "C1"], [{"mode": "horse", "rest_days": 2}, {"mode": "foot"}])
    there = solve_travel_route(world, "C1", "s1", mode="horse", alternatives=False)
    back = solve_travel_route(world, "s1", "C1", mode="foot", alternatives=False)
    assert [leg["mode"] for leg in out["legs"]] == ["horse", "foot"]
    assert out["legs"][0]["travel_days"] == there["travel_days"]
    assert out["legs"][1]["travel_days"] == back["travel_days"]
    assert out["moving_days"] == pytest.approx(there["travel_days"] + back["travel_days"], abs=0.11)
    assert out["rest_days"] == 2 and out["travel_days"] == pytest.approx(out["moving_days"] + 2, abs=0.11)
    assert out["distance_km"] == pytest.approx(there["distance_km"] + back["distance_km"], abs=0.11)
    assert [stop["name"] for stop in out["stops"]] == ["Westhaven", "Eastmere", "Westhaven"]
    assert out["legs"][0]["colour"] != out["legs"][1]["colour"]
    # One journal across the legs, its days in order, the rest among them.
    days = [(row["day"], row["until"]) for row in out["journal"]]
    assert all(b[0] == a[1] + 1 for a, b in zip(days, days[1:]))
    rest = next(row for row in out["journal"] if row.get("rest"))
    assert rest["until"] - rest["day"] + 1 == 2 and str(rest["text"]) == "Resting at Eastmere."
    assert rest["leg"] == 0 and rest["encounter_chance"] == 5
    assert {row["leg"] for row in out["journal"]} == {0, 1}
    assert len(out["route"]["coordinates"]) == (len(there["route"]["coordinates"])
                                               + len(back["route"]["coordinates"]) - 1)


def test_a_dated_itinerary_sets_each_leg_out_the_day_the_rest_ends(world):
    out = solve_itinerary(world, ["C1", "s1", "C1"], [{"mode": "foot", "rest_days": 3}, {"mode": "foot"}],
                          departure_day=10)
    from world.travel import departure_day_of_year
    _day, year_days = departure_day_of_year(world, 10)
    first, second = out["legs"]
    assert first["departure_day"] == 10
    # The year turns under a long first leg: the second sets out next year.
    assert second["departure_day"] == int((9 + first["travel_days"] + 3) % year_days) + 1


def test_a_bad_itinerary_is_refused_in_plain_words(world):
    with pytest.raises(ValueError, match="from 2 to"):
        solve_itinerary(world, ["C1"], [])
    with pytest.raises(ValueError, match="same place"):
        solve_itinerary(world, ["C1", "C1"], [{"mode": "foot"}])
    with pytest.raises(ValueError, match="Rest days"):
        solve_itinerary(world, ["C1", "s1", "C1"], [{"mode": "foot", "rest_days": 99}, {"mode": "foot"}])
    with pytest.raises(ValueError, match="Leg 1"):
        solve_itinerary(world, ["C1", "nowhere"], [{"mode": "foot"}])


def test_the_itinerary_downloads_as_markdown(world):
    out = solve_itinerary(world, ["C1", "s1", "C1"], [{"mode": "horse", "rest_days": 1}, {"mode": "foot"}])
    page = itinerary_markdown(out)
    assert page.startswith("# Westhaven → Eastmere → Westhaven")
    assert "| 1 | Westhaven | Eastmere | Horseback |" in page and "Resting at Eastmere." in page
