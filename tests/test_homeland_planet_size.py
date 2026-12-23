"""A drawn border's homeland is measured on the world's own globe.

It was always measured on an Earth, so on a world a quarter of Earth's
radius a border's homeland reached four times as far as the ground it covers.
"""
import json

import pytest

from world.drawn_rivers import homeland_radius_km, polygon_area_km2, roster_from_drawing
from world.nation_brief import (EARTH_RADIUS_KM, MAX_HOMELAND_KM, MIN_HOMELAND_KM, ROSTER_FILE,
                                fit_homelands, load_roster, normalise, save_roster)

BORDER = [[-12, -8], [12, -8], [12, 8], [-12, 8]]
DRAWN = {"realms": [{"name": "Vael", "border": BORDER}]}


def _homeland(roster):
    return roster["realms"][0]["homeland"]


@pytest.mark.parametrize("radius", [1600.0, 3400.0, 6100.0, 12000.0])
def test_a_border_covers_its_own_ground_on_its_own_planet(tmp_path, radius):
    want = homeland_radius_km(BORDER, radius)
    assert MIN_HOMELAND_KM < want <= MAX_HOMELAND_KM
    assert want == pytest.approx(homeland_radius_km(BORDER, EARTH_RADIUS_KM) * radius / EARTH_RADIUS_KM, abs=0.2)
    (tmp_path / "world_config.json").write_text(json.dumps({"radius_km": radius}))
    assert _homeland(save_roster(str(tmp_path), DRAWN))["radius_km"] == want
    assert _homeland(load_roster(str(tmp_path)))["radius_km"] == want
    # Drawn before the planet was chosen, it is fitted when the build knows it.
    new = fit_homelands(normalise(DRAWN), radius)
    assert _homeland(new)["radius_km"] == want
    # And a drawing's own rows, with a capital placed or not, the same.
    row, = roster_from_drawing([{"name": "Vael", "points": BORDER}],
                               [{"name": "Ost", "kind": "capital", "lat": 1, "lon": 2}])
    fitted = fit_homelands({"realms": [row]}, radius)
    assert _homeland(fitted) == {**row["homeland"], "radius_km": want}


def test_an_earth_reads_as_before_and_a_chosen_radius_stays(tmp_path):
    roster = normalise(DRAWN)
    assert fit_homelands(roster, EARTH_RADIUS_KM) == roster
    chosen = normalise({"realms": [{"name": "Vael", "border": BORDER,
                                    "homeland": {"lat": 0, "lon": 0, "radius_km": 555}}]})
    assert fit_homelands(chosen, 1600.0) == chosen
    # A saved world's homeland is not measured again.
    (tmp_path / "world_config.json").write_text(json.dumps({"radius_km": 1600.0}))
    (tmp_path / ROSTER_FILE).write_text(json.dumps(roster))
    assert _homeland(load_roster(str(tmp_path))) == _homeland(roster)
    assert polygon_area_km2(BORDER, 1600.0) < polygon_area_km2(BORDER, EARTH_RADIUS_KM)
