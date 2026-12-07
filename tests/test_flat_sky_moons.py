"""A flat world's Sky & planet setup takes moons and companion planets
(web/sky-observatory.js shows those two sections on a sheet), saves them
through the same cleaning as a globe's, and maps them (world/body_maps.py)."""

import pytest

from world import body_maps as bm
from world import sky_observatory as sky
from world.config import PlanetConfig


@pytest.fixture(scope="module")
def flat_world(tmp_path_factory):
    from world.flat_world import build
    out = tmp_path_factory.mktemp("worlds") / "flat-sky"
    build(PlanetConfig(width=120, height=60, world_shape="flat", seed=5, out_dir=str(out),
                       flat_width_km=4000.0, flat_height_km=2000.0))
    return str(out)


def test_a_flat_world_saves_a_moon_and_a_planet_and_maps_them(flat_world):
    from world import flat_almanac, flat_library, sky_dates
    assert "moon_count" not in flat_library.record(flat_world)
    first = sky.view(flat_world)
    assert first["flat_sheet"] and first["setup"]["moons"] == [] and first["setup"]["planets"] == []
    # What the setup form sends after Add in Moons and in Companion planets.
    setup = dict(first["setup"], moons=[{"name": "Lantern"}], planets=[{"name": "Ember"}])
    saved = sky.save(flat_world, {"revision": first["revision"], "setup": setup})
    assert [row["name"] for row in saved["setup"]["moons"]] == ["Lantern"]
    assert [row["name"] for row in saved["setup"]["planets"]] == ["Ember"]
    again = sky.view(flat_world)
    assert again["revision"] == saved["revision"]
    assert [row["name"] for row in again["setup"]["moons"]] == ["Lantern"]
    # No moon of its own (a sheet has no orbit), only the author's.
    bodies = bm.body_list(flat_world)["bodies"]
    assert [(row["id"], row["name"]) for row in bodies] == [("moon-1", "Lantern"), ("planet-1", "Ember")]
    assert bm.build(flat_world, "moon-1")["type"]
    assert flat_library.record(flat_world)["moon_count"] == 1
    almanac = flat_almanac.almanac(flat_world, 0, 0)
    assert almanac["moon"] == [] and almanac["tides"] is None
    assert "Sky setup lists" in str(almanac["note"])
    assert "Sky setup lists" in str(sky_dates.convert(flat_world, "world", 1, None, 10)["note"])
    sky.save(flat_world, {"revision": saved["revision"], "setup": dict(saved["setup"], moons=[])})
    assert "moon_count" not in flat_library.record(flat_world)
