"""Unit and route tests for B18: Contagion map on continent and region maps."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from studio_routes import travel_sheets
from world import contagion


def _make_world(tmp_path: Path) -> Path:
    wdir = tmp_path / "w_contagion"
    wdir.mkdir()
    (wdir / "world.json").write_text(json.dumps({"id": "w_contagion", "name": "PlagueTest", "active_revision": "r1"}), encoding="utf-8")
    (wdir / "world_config.json").write_text(json.dumps({"seed": 9}), encoding="utf-8")
    return wdir


def test_clean_subject_variants():
    assert contagion.clean_subject("") == ""
    assert contagion.clean_subject("region") == "region"
    assert contagion.clean_subject("continent:2") == "continent:2"
    assert contagion.clean_subject("region:reg_01:standard") == "region:reg_01:standard"
    assert contagion.clean_subject("region:reg_01") == "region:reg_01:standard"
    assert contagion.clean_subject("../bad") == ""


def test_region_contagion_uses_region_towns_roads_and_harbours(tmp_path, monkeypatch):
    wdir = _make_world(tmp_path)
    fake_record = {
        "places": [
            {"id": "p_port", "name": "Saltport", "class": "town", "lat": 10.0, "lon": 10.0, "at": [0.2, 0.4], "port": True, "population": 1200, "division": {"name": "Northmarch"}},
            {"id": "p_vil", "name": "Millbrook", "class": "village", "lat": 10.3, "lon": 10.4, "at": [0.5, 0.5], "port": False, "population": 260, "division": {"name": "Northmarch"}},
            {"id": "p_isle", "name": "Gullhaven", "class": "village", "lat": 10.8, "lon": 11.2, "at": [0.8, 0.7], "port": True, "population": 340, "division": "rd-province-1",
             "realm": {"id": "C1", "index": 0, "name": "Isle Crown"}},
        ],
        "roads": [
            {"id": "r1", "rank": "road", "endpoints": ["p_port", "p_vil"], "length_km": 42.0},
        ],
    }

    from world import region_peoples, region_travel
    monkeypatch.setattr(region_peoples, "read", lambda _wd, _rid, _lvl, build_missing=False: fake_record)
    monkeypatch.setattr(region_travel, "world_sky", lambda _wd: (23.44, 24.0))
    monkeypatch.setattr(region_travel, "always_day", lambda _wd: False)
    contagion._KEPT.clear()

    places_out = contagion.closer_places(str(wdir), "region:reg1:standard")
    assert places_out["scope"] == "region"
    assert [p["id"] for p in places_out["places"]] == ["p_port", "p_vil", "p_isle"]
    # A saved place names its realm in a record: its name is said, not the record.
    assert [p["realm"] for p in places_out["places"]] == ["Northmarch", "Northmarch", "Isle Crown"]

    sim = contagion.simulate(str(wdir), {
        "kind": "plague", "origin": "p_port", "carrier": "caravan", "season": "midsummer",
        "horizon": 180, "subject": "region:reg1:standard",
    })
    assert sim["scope"] == "region"
    assert sim["subject"] == "region:reg1:standard"
    assert sim["links"]["land"] >= 1
    assert sim["links"]["sea"] >= 1
    by_id = {row["id"]: row for row in sim["towns"]}
    assert by_id["p_port"]["day"] == 0
    assert by_id["p_vil"]["day"] is not None and by_id["p_vil"]["by"] == "land"
    assert by_id["p_isle"]["day"] is not None
    assert by_id["p_vil"]["at"] == [0.5, 0.5]

    # Route tests
    r_places = travel_sheets.get_travel_contagion_places("w_contagion", str(wdir), {"subject": ["region:reg1:standard"]}, {})
    assert r_places.status == 200
    assert len(r_places.body["places"]) == 3

    r_sim = travel_sheets.get_travel_contagion(
        "w_contagion", str(wdir),
        {"kind": ["rumour"], "origin": ["p_port"], "subject": ["region:reg1:standard"]},
        {},
    )
    assert r_sim.status == 200
    assert r_sim.body["scope"] == "region"

    r_csv = travel_sheets.get_travel_contagion_file(
        "w_contagion", str(wdir),
        {"kind": ["rumour"], "origin": ["p_port"], "format": ["csv"], "subject": ["region:reg1:standard"]},
        {},
    )
    assert r_csv.status == 200
    assert b"Saltport" in r_csv.body and b"Millbrook" in r_csv.body


def test_continent_contagion_filters_to_continent_towns(tmp_path, monkeypatch):
    wdir = _make_world(tmp_path)
    fake_full = {
        "towns": [
            {"id": "t1", "name": "Eastport", "tier": "Capital", "realm": "Valoria", "lat": 10.0, "lon": 10.0, "port": True, "modes": ["ship"], "population": 10000.0},
            {"id": "t2", "name": "Highford", "tier": "Town", "realm": "Valoria", "lat": 11.0, "lon": 11.0, "port": False, "modes": [], "population": 1200.0},
            {"id": "t3", "name": "Faraway", "tier": "Town", "realm": "Antipode", "lat": -50.0, "lon": -140.0, "port": True, "modes": ["ship"], "population": 900.0},
        ],
        "links": [(0, 1, 2.0, "land"), (0, 2, 40.0, "sea")],
        "carrier": "caravan",
        "season": "annual",
        "scope": "planet",
        "subject": "",
        "frame": None,
    }

    class _FakeFrame:
        h = 100
        w = 100
        x_min_km = 0.0
        y_max_km = 1000.0
        cell_km = 10.0

        def forward_km(self, lat, lon):
            # Only lat in [0, 20], lon in [0, 20] fall inside [0..1000, 0..1000]
            if 0.0 <= lat <= 20.0 and 0.0 <= lon <= 20.0:
                return 500.0, 500.0
            return 5000.0, 5000.0

    from world import continents
    monkeypatch.setattr(continents, "analyse", lambda _wd: {"fake": True})
    monkeypatch.setattr(continents, "_find", lambda _a, _n: {"frames": {"standard": SimpleNamespace(frame=_FakeFrame())}})
    orig_net = contagion.network
    monkeypatch.setattr(contagion, "network", lambda wd, carrier="caravan", season="annual", subject="": (
        fake_full if not subject else orig_net(wd, carrier, season, subject)
    ))
    contagion._KEPT.clear()

    sim = contagion.simulate(str(wdir), {
        "kind": "rumour", "origin": "t1", "carrier": "courier", "season": "annual",
        "horizon": 60, "subject": "continent:1",
    })
    assert sim["scope"] == "continent"
    names = {row["name"] for row in sim["towns"]}
    assert names == {"Eastport", "Highford"}
    assert "Faraway" not in names
