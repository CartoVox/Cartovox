"""Real Earth's continent plates are the continents a reader knows."""
from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import numpy as np

from world.config import PlanetConfig
from world.plates import choose_plates
from world.real_earth import _reference, _sample
from world.sphere import Grid


def _continent_plates(real_earth):
    grid = Grid(360, 180, 6371.0)
    # Earth's land as the reference draws it: Africa joined to Asia at
    # Suez and Asia to Europe along the Urals, as on the simulated Earth.
    land = _sample(_reference()["masks"]["continents"], grid) > 0
    elev = np.where(land, 300.0, -3000.0)
    cfg = replace(PlanetConfig(), real_earth=real_earth)
    names = {"continents": {"L1": "Asia", "L2": "North America", "L3": "South America",
                            "L4": "Antarctica", "L5": "Australia"}}
    plates = choose_plates(grid, cfg, land, elev, SimpleNamespace(), None, None, None,
                           names)
    return {p["title"]: p for p in plates if p["kind"] == "continent"}


def test_real_earth_draws_africa_and_europe_not_one_plate_called_asia():
    # The simulated Earth's Old World is one landmass, so its continent
    # plates were Asia, the Americas, Antarctica and Australia: no Africa, no
    # Europe, and an "Asia" sheet from the Atlantic to the Pacific.
    plates = _continent_plates("named")
    assert {"Africa", "Europe", "Asia", "North America", "South America",
            "Australia", "Antarctica"} <= set(plates)
    assert len({p["file"][:2] for p in plates.values()}) == len(plates) <= 10
    south, north, west, east = plates["Africa"]["region"]
    assert -40 < south < -30 and 30 < north < 45 and -25 < west < -10 and 50 < east < 65
    _s, _n, west, _e = plates["Asia"]["region"]
    assert west > 10                    # the Asia sheet starts east of Europe
    # A continent the world's names carry keeps its link to that name, and
    # the number (file, label edits) its landmass plate had.
    assert plates["Asia"]["title_ref"] == "continents:L1"
    assert plates["Africa"]["title_ref"] is None
    assert [plates[n]["file"] for n in ("Asia", "North America", "South America",
                                        "Antarctica", "Australia", "Africa", "Europe")] == [
        "01-asia", "02-north-america", "03-south-america", "04-antarctica",
        "05-australia", "06-africa", "07-europe"]


def test_an_invented_world_keeps_one_plate_per_landmass():
    plates = _continent_plates("")
    assert "Africa" not in plates and "Asia" in plates
