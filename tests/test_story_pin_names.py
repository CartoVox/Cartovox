"""A story pin keeps the author's name through every rebuild, so search finds it.

Rebuilding the world of the hands-on report (24 October 2026) a second time
named its pin "Lantern Observatory" "Sekhaskellgoth": the pin kept its
number, was not paired (pins are not generated sites) and so read as a new
place that had drawn a vanished one's name, and was drawn again. Neither the
Gazetteer nor Find places could then find "Lantern Observatory".
"""

from __future__ import annotations

import copy
from types import SimpleNamespace

from world import name_continuity as nc


def _pin():
    return {"name": "Lantern Observatory", "kind": "Observatory", "lat": 30.0, "lon": 40.0,
            "area_km2": 150000.0, "area_set": False, "magical": False,
            "why": "an author-placed story pin", "custom_lore": "A stone observatory."}


def test_a_pin_is_listed_as_the_authors_not_as_a_generated_site():
    regions = [{"name": "Firelands", "lat": 10.0, "lon": 20.0}, _pin()]
    sites = nc.current_sites(SimpleNamespace(h=24, w=48), {}, SimpleNamespace(),
                             {"powers": {"P1": "Gunduskarn", "P2": "Lantern Observatory"}},
                             fantasy=SimpleNamespace(regions=regions))
    assert sites["authored"]["powers"] == ["P2"]
    assert set(sites["powers"]) == {"P1"}


def test_a_rebuild_keeps_the_pins_name_where_its_number_stays():
    sites = {"powers": {"P1": [10.0, 20.0]}, "authored": {"powers": ["P2"]}}
    named = {"powers": {"P1": "Gunduskarn", "P2": "Lantern Observatory"}}
    before = {"names": copy.deepcopy(named), "sites": {"powers": {"P1": [10.0, 20.0]}}}
    report = nc.carry(before, named, sites, redraw=lambda bucket, key: ("Sekhaskellgoth", {}))
    assert named["powers"] == {"P1": "Gunduskarn", "P2": "Lantern Observatory"}
    assert report["redrawn"] == 0


def test_a_generated_place_that_took_a_vanished_ones_number_is_still_named_again():
    sites = {"powers": {"P2": [-40.0, -100.0]}}
    named = {"powers": {"P2": "Gunduskarn"}}
    before = {"names": {"powers": {"P2": "Gunduskarn"}}, "sites": {"powers": {"P2": [10.0, 20.0]}}}
    nc.carry(before, named, sites, redraw=lambda bucket, key: ("Vorbar", {}))
    assert named["powers"] == {"P2": "Vorbar"}
