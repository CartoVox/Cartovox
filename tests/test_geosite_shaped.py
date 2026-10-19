"""Coastal landforms read from the ground the coastal steps shaped
(world/geosite_shaped.py).

A tester asked for fjords that are real carvings, firths and inlets, headlands,
isthmuses and island arcs. The waves (``coastal_wear_m``), the outlet glaciers
(``fjord_density``) and the sea's rise (``coastal_form_m`` and its report) now
save what they did, so the geosites read those instead of guessing from the
shore's shape. These tests build a small world with one of each -- a carved
fjord and a fjord coast narrower than the grid, a drowned river valley, a
tidal estuary, a worn cape and a cliffed coast, a neck between two
continents, a chain of arc islands -- and check each is found from its saved
field, named (a drowned mouth after its river), thinned, and kept apart.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from world import geosite_naming, geosite_shaped, geosite_specs, geosites
from world.tectonics import ARC

ROWS, COLS = 180, 360
RADIUS = 6100.0


def _flat(r, c):
    return r * COLS + c


def _fields() -> dict:
    elevation = np.full((ROWS, COLS), -3000.0)
    # Two continents joined by a neck two cells wide (rows 58-59).
    elevation[40:81, 20:120] = 300.0
    elevation[40:81, 124:220] = 300.0
    elevation[58:60, 120:124] = 120.0
    # A cape standing out from the eastern continent.
    elevation[60, 220:226] = 200.0
    # A chain of arc islands over an ocean-ocean subduction zone.
    for col in (250, 252, 254, 256):
        elevation[122, col] = 600.0
    boundary = np.zeros((ROWS, COLS), dtype=np.int8)
    boundary[125, 244:262] = ARC
    wear = np.zeros((ROWS, COLS))
    form = np.zeros((ROWS, COLS))
    density = np.zeros((ROWS, COLS))
    tide = np.full((ROWS, COLS), 1.5)

    # 1. A fjord the ice cut whole (sea, density 1) and, further east, a fjord
    # coast whose troughs stayed narrower than a cell.
    elevation[40:42, 50] = -320.0
    density[40:42, 50] = 1.0
    density[40, 60:67] = 0.7
    # 2. A drowned river valley, a tidal estuary, and a drowned mouth the
    # report does not list, on the south coast.
    for col, depth in ((40, 45.0), (80, 20.0), (100, 15.0)):
        elevation[79:81, col] = -depth
        form[79:81, col] = -(depth + 40.0)
    tide[78:83, 80] = 6.5
    tide[78:83, 100] = 5.0
    # 3. The waves: a platform cut beside the cape, a cliff raised on it, and
    # a run of cliffs down the eastern continent's east coast.
    elevation[58:60, 221:224] = -25.0
    wear[58:60, 221:224] = -280.0
    wear[60, 222:226] = 45.0
    wear[42:53, 219] = 30.0
    land = elevation > 0.0
    realm = np.where(land, 0, -1).astype(np.int32)
    return {
        "land": land,
        "elevation": elevation.astype(np.float32),
        "boundary_type": boundary,
        "boundary_intensity": np.where(boundary > 0, 0.8, 0.0).astype(np.float32),
        "temp_annual": np.full((ROWS, COLS), 8.0, dtype=np.float32),
        "coastal_wear_m": wear.astype(np.float32),
        "coastal_form_m": form,
        "fjord_density": density.astype(np.float32),
        "coastal_tidal_range_m": tide.astype(np.float32),
        "realm": realm,
    }


FORMS = {
    "rias": 1, "estuaries": 1,
    "ria_mouths": [{"mouth": _flat(81, 40), "last_land": _flat(80, 40), "drainage_km2": 52000.0}],
    "estuary_mouths": [{"mouth": _flat(81, 80), "last_land": _flat(80, 80), "tidal_range_m": 6.5,
                        "mouth_width_km": 26.0, "length_km": 80.0}],
}
RIVERS = {_flat(78, 40): "R1", _flat(77, 40): "R1", _flat(78, 80): "R2"}


def _placed(fields=None, **kwargs):
    kwargs.setdefault("coastal_forms", FORMS)
    kwargs.setdefault("river_cells", RIVERS)
    records, _ground = geosites.place(fields or _fields(), seed=77, radius_km=RADIUS, **kwargs)
    return records


def _of(records, kind):
    return [row for row in records if row["kind"] == kind]


def test_fjords_are_read_from_the_saved_troughs():
    fjords = _of(_placed(), "fjord")
    assert len(fjords) == 2, fjords
    carved = next(row for row in fjords if row["fjords"])
    assert carved["fjords"] == 1 and carved["col"] == 50 and carved["depth_m"] == 320
    coast = next(row for row in fjords if not row["fjords"])
    assert 60 <= coast["col"] <= 66 and coast["depth_m"] == pytest.approx(0.7 * 250, abs=1)
    assert coast["length_km"] >= 7 * 100


def test_an_authors_map_and_a_world_without_troughs_keep_the_shape_rule():
    fields = _fields()
    # No inlet the shape rule would take: the saved troughs alone made them.
    assert not _of(_placed(fields, authored=True), "fjord")
    del fields["fjord_density"]
    assert not _of(_placed(fields), "fjord")


def test_drowned_mouths_are_rias_or_estuaries_by_the_report_and_the_tide():
    records = _placed()
    rias, estuaries = _of(records, "ria"), _of(records, "estuary")
    assert [row["col"] for row in rias] == [40]
    assert rias[0]["river_id"] == "R1" and rias[0]["drainage_km2"] == 52000
    assert rias[0]["depth_m"] == 45
    assert sorted(row["col"] for row in estuaries) == [80, 100]
    listed = next(row for row in estuaries if row["col"] == 80)
    assert listed["tidal_range_m"] == 6.5 and listed["mouth_width_km"] == 26
    assert listed["length_km"] == 80 and listed["river_id"] == "R2"
    # Unlisted, a 5 m tide makes the third a funnel; a small one a valley.
    fields = _fields()
    fields["coastal_tidal_range_m"][78:83, 100] = 1.0
    assert sorted(row["col"] for row in _of(_placed(fields), "ria")) == [40, 100]


def test_a_drowned_valley_is_named_for_the_river_the_report_says_cut_it():
    # The final water left the named river's channel far up the valley, out
    # of reach of the drowned water: the report's trunk still finds it.
    forms = dict(FORMS, ria_mouths=[dict(FORMS["ria_mouths"][0],
                                         trunk=[_flat(r, 40) for r in range(80, 55, -1)])])
    upstream = {_flat(62, 41): "R7", _flat(77, 40): "R9", _flat(78, 40): "R9"}
    ria = _of(_placed(coastal_forms=forms, river_cells=upstream), "ria")[0]
    assert ria["river_id"] == "R9"          # the nearest named cell up its own channel
    ria = _of(_placed(coastal_forms=forms, river_cells={_flat(62, 41): "R7"}), "ria")[0]
    assert ria["river_id"] == "R7"          # beside the trunk, far upstream
    # Without a trunk the drowned water's own neighbours decide, as before.
    assert "river_id" not in _of(_placed(river_cells={_flat(62, 41): "R7"}), "ria")[0]


def test_a_cut_report_trusts_the_tide_over_a_listed_valley():
    forms = dict(FORMS, estuaries=40)
    forms["ria_mouths"] = FORMS["ria_mouths"] + [
        {"mouth": _flat(81, 100), "last_land": _flat(80, 100), "drainage_km2": 9000.0}]
    estuaries = _of(_placed(coastal_forms=forms), "estuary")
    assert 100 in [row["col"] for row in estuaries]


def test_the_waves_leave_a_headland_and_a_run_of_sea_cliffs():
    records = _placed()
    capes = _of(records, "headland")
    assert capes and all(219 <= row["col"] <= 225 and 59 <= row["row"] <= 62 for row in capes)
    assert capes[0]["cliff_m"] == 45
    cliffs = _of(records, "sea_cliffs")
    assert len(cliffs) == 1 and cliffs[0]["col"] == 219 and 42 <= cliffs[0]["row"] <= 52
    assert cliffs[0]["cliff_m"] == 30 and cliffs[0]["length_km"] == pytest.approx(11 * 106.5, abs=5)
    fields = _fields()
    fields["coastal_wear_m"][:] = 0.0
    assert not _of(_placed(fields), "headland") and not _of(_placed(fields), "sea_cliffs")


def test_a_neck_between_two_continents_is_an_isthmus():
    isthmuses = _of(_placed(), "isthmus")
    assert len(isthmuses) == 1
    site = isthmuses[0]
    assert 58 <= site["row"] <= 59 and 120 <= site["col"] <= 123
    assert min(site["sides_km2"]) > 1e6 and site["width_km"] <= 2 * 107
    # A neck joining a continent to a speck is not an isthmus.
    fields = _fields()
    fields["elevation"][40:81, 124:220] = -3000.0
    fields["elevation"][58:61, 124:126] = 200.0
    fields["land"] = fields["elevation"] > 0.0
    assert not _of(_placed(fields), "isthmus")


def test_arc_islands_are_one_named_chain():
    arcs = _of(_placed(), "island_arc")
    assert len(arcs) == 1
    assert arcs[0]["islands"] == 4 and arcs[0]["row"] == 122 and 250 <= arcs[0]["col"] <= 256
    assert arcs[0]["highest_m"] == 600 and arcs[0]["length_km"] > 500
    fields = _fields()
    fields["boundary_type"][:] = 0
    assert not _of(_placed(fields), "island_arc")


def test_no_two_coastal_sites_stand_on_one_place_and_each_kind_is_capped():
    records = [row for row in _placed() if row["family"] == "coast"]
    cells = [(row["row"], row["col"]) for row in records]
    for i, (r0, c0) in enumerate(cells):
        for r1, c1 in cells[i + 1:]:
            assert max(abs(r0 - r1), min(abs(c0 - c1), COLS - abs(c0 - c1))) > 1
    # Thinned by spacing, then capped, most prominent first.
    g = geosites._Ground(_fields(), radius_km=RADIUS)
    rows = [geosite_shaped._record(g, "headland", 60, 222)] + [
        geosite_shaped._record(g, "headland", 10 + 4 * k, 200) for k in range(20)]
    kept = geosite_shaped.clear_of(g, rows, [geosite_shaped._record(g, "atoll", 60, 223)])
    assert (60, 222) not in [(row["row"], row["col"]) for row in kept]
    assert len(kept) == geosite_shaped.HEADLAND_LIMIT


# ------------------------------------------------------------ names, saved world

def _world(root: Path, fields=None) -> Path:
    world = root / "shaped_world"
    world.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(world / "world_data.npz", **(fields or _fields()))
    (world / "world_config.json").write_text(json.dumps({"seed": 77, "radius_km": RADIUS}))
    summary = {
        "coastal_forms": FORMS,
        "rivers": [{"rank": 1, "mouth": "x"}, {"rank": 2, "mouth": "y"}],
        "names": {
            "languages": {"C1": "vahlen"}, "language_intent": {"ancient_family": "vahlen"},
            "rivers": {"R1": "The Varn", "R2": "Osk Water"},
            "etymology": {"rivers": {"R1": {"name": "The Varn", "stem": "Varn", "lang": "vahlen",
                                            "gloss": "the cold one", "say": "VARN"}}},
        },
    }
    (world / "world_summary.json").write_text(json.dumps(summary))
    graph = {"river_reaches": [
        {"river_course": 1, "cells": [_flat(76, 40), _flat(77, 40), _flat(78, 40)], "downstream_reach": -1},
        {"river_course": 2, "cells": [_flat(77, 80), _flat(78, 80)], "downstream_reach": -1}]}
    (world / "hydrology_graph.json").write_text(json.dumps(graph))
    geosites._MEMORY.clear()
    return world


def test_drowned_mouths_take_their_rivers_names_in_the_rivers_tongue(tmp_path):
    result = geosites.build(str(_world(tmp_path)))
    sites = {row["kind"]: row for row in result["sites"] if row["kind"] in ("ria", "estuary")
             and row.get("river")}
    ria, estuary = sites["ria"], sites["estuary"]
    assert ria["river"] == "The Varn" and ria["named_for"] == "The Varn"
    assert ria["name"] in {p.format(s="Varn") for p in geosite_naming._FAMILY_GENERICS["vahlen"]["ria"]}
    assert ria["name_language"] == "vahlen" and ria["name_meaning"] == "the cold one"
    # A river with no saved roots gives its name's own word.
    assert estuary["river"] == "Osk Water"
    assert estuary["name"] in {p.format(s="Osk")
                               for p in geosite_naming._FAMILY_GENERICS["vahlen"]["estuary"]}
    names = [row["name"] for row in result["sites"] if row.get("name")]
    assert len(names) == len(set(names))
    assert result["rules_version"] == geosite_specs.RULES_VERSION
    counts = {row["id"]: row["count"] for row in result["kinds"]}
    assert all(counts[kind] for kind in ("ria", "estuary", "headland", "sea_cliffs",
                                         "isthmus", "island_arc"))


def test_one_more_fjord_renames_no_other_coastal_landform(tmp_path):
    world = _world(tmp_path)
    before = {(row["kind"], row["row"], row["col"]): row["name"]
              for row in geosites.build(str(world))["sites"] if row["family"] == "coast"}
    fields = _fields()
    fields["elevation"][40:42, 30] = -300.0
    fields["fjord_density"][40:42, 30] = 1.0
    fields["land"] = fields["elevation"] > 0.0
    np.savez_compressed(world / "world_data.npz", **fields)
    geosites._MEMORY.clear()
    after = {(row["kind"], row["row"], row["col"]): row["name"]
             for row in geosites.build(str(world))["sites"] if row["family"] == "coast"}
    assert len(after) == len(before) + 1
    assert all(after[key] == name for key, name in before.items())


# ------------------------------------------------------------ what the sea built

def _deposit_fields() -> dict:
    """The fixture with what world/coastal_deposits.py saves: one built
    barrier system (barrier, lagoon and an inlet), a coast of sub-grid
    barriers, a corner the drift runs off, a cay bank, a barrier reef and a
    fringing reef coast."""
    fields = _fields()
    shape = fields["land"].shape
    kind = np.zeros(shape, dtype=np.int8)
    elevation = fields["elevation"]
    elevation[81, 60:66] = -3.0
    kind[81, 60:66] = 2
    elevation[82, 60:66] = 2.0
    kind[82, 60:66] = 1
    elevation[82, 63] = -5.0
    kind[82, 63] = 3
    barrier = np.zeros(shape, dtype=np.float32)
    barrier[39, 80:89] = 0.8
    spit = np.zeros(shape, dtype=np.float32)
    spit[39, 19] = 0.9
    cay = np.zeros(shape, dtype=np.float32)
    cay[140:142, 300:302] = 0.5
    reef = np.zeros(shape, dtype=np.int8)
    reef_density = np.zeros(shape, dtype=np.float32)
    reef[100, 150:157] = 2
    reef[81, 150:161] = 1
    reef_density[reef > 0] = 0.8
    fields.update(elevation=elevation, land=elevation > 0.0, coastal_deposit_kind=kind,
                  barrier_density=barrier, spit_density=spit, cay_density=cay,
                  reef_kind=reef, reef_density=reef_density)
    return fields


def test_lagoons_barriers_spits_cays_and_reefs_are_read_from_what_the_sea_built():
    records = _placed(_deposit_fields())
    lagoons = _of(records, "lagoon")
    assert len(lagoons) == 1 and lagoons[0]["row"] == 81 and 60 <= lagoons[0]["col"] < 66
    assert lagoons[0]["inlets"] == 1 and lagoons[0]["barrier_km"] == pytest.approx(5 * 106.5, abs=3)
    barriers = _of(records, "barrier")
    assert len(barriers) == 1 and barriers[0]["row"] == 39 and 80 <= barriers[0]["col"] < 89
    spits = _of(records, "spit")
    assert [(row["row"], row["col"]) for row in spits] == [(39, 19)]
    cays = _of(records, "cay")
    assert len(cays) == 1 and 140 <= cays[0]["row"] <= 141 and cays[0]["bank_km2"] > 0
    reefs = {row["kind"]: row for row in records if row["kind"] in ("barrier_reef", "fringing_reef")}
    assert reefs["barrier_reef"]["row"] == 100 and reefs["barrier_reef"]["length_km"] > 700
    assert reefs["fringing_reef"]["row"] == 81 and reefs["fringing_reef"]["reef_km2"] > 0


def test_the_gazetteer_tells_what_the_sea_built(tmp_path):
    from world.gazetteer import build_gazetteer_entry
    world = _world(tmp_path, _deposit_fields())
    sites = geosites.world_geosites(str(world))["sites"]
    expect = {"lagoon": {"Tidal inlets", "Barrier islands", "Water at map scale"},
              "cay": {"Shallow reef bank"}, "barrier_reef": {"Living reef", "Length"},
              "spit": {"Why here"}}
    for kind, labels in expect.items():
        site = next(row for row in sites if row["kind"] == kind)
        section = next(row for row in build_gazetteer_entry(str(world), f"coasts:{site['id']}")["sections"]
                       if row["id"] == "geosite")
        assert labels <= {fact["label"] for fact in section["facts"]}, kind


def test_a_world_without_saved_deposits_keeps_the_shore_rules():
    fields = _deposit_fields()
    for name in ("coastal_deposit_kind", "barrier_density", "spit_density", "cay_density",
                 "reef_kind", "reef_density"):
        del fields[name]
    records = _placed(fields)
    assert not _of(records, "spit") and not _of(records, "barrier_reef")
    assert all("bank_km2" not in row for row in _of(records, "cay"))
    # An author's map keeps them too, whatever it saved.
    assert not _of(_placed(_deposit_fields(), authored=True), "barrier_reef")


def test_a_sunken_summit_is_an_atoll_where_the_reef_made_one():
    from world.geosite_volcanic import _atoll
    fields = _fields()
    g = geosites._Ground(fields, radius_km=RADIUS)
    assert _atoll(g, 120, 300, True, -100.0) and not _atoll(g, 120, 300, False, -100.0)
    fields["reef_kind"] = np.zeros(fields["land"].shape, dtype=np.int8)
    fields["reef_kind"][121, 301] = 4
    g = geosites._Ground(fields, radius_km=RADIUS)
    assert _atoll(g, 120, 300, False, -180.0)
    assert not _atoll(g, 110, 300, True, -100.0)


def test_river_stems():
    assert geosite_naming.river_stem("The Varn") == "Varn"
    assert geosite_naming.river_stem("Ormamere Race") == "Ormamere"
    assert geosite_naming.river_stem("The Water of Havfordedal") == "Havfordedal"
    assert geosite_naming.river_stem("Kupewaka Running Water") == "Kupewaka"
    assert geosite_naming.river_stem("Kumoshima River") == "Kumoshima"
    # A composed stem that already says the generic is passed over.
    assert geosite_naming._doubles("{s} Fjords", "Skirafjord")
    assert geosite_naming._doubles("The Cliffs of {s}", "Cliffholm")
    assert not geosite_naming._doubles("{s} Ness", "Havoy")


def test_the_gazetteer_tells_each_new_kind_and_finds_it_by_its_words(tmp_path):
    from world.gazetteer import build_gazetteer_entry, build_gazetteer_index, search_gazetteer
    world = _world(tmp_path)
    index = build_gazetteer_index(str(world))
    sites = geosites.world_geosites(str(world))["sites"]
    expect = {"estuary": {"River", "Tidal range", "Width at the mouth", "Length"},
              "ria": {"River", "River basin", "Greatest depth"},
              "fjord": {"Fjords cut below the sea", "Fjorded coast", "Greatest depth"},
              "headland": {"Cliffs the waves raised"},
              "sea_cliffs": {"Cliffs the waves raised", "Cliff tops", "Length"},
              "isthmus": {"Narrowest", "Joins"},
              "island_arc": {"Islands seen at map scale", "Highest point", "Length"}}
    for kind, labels in expect.items():
        site = next(row for row in sites if row["kind"] == kind and row.get("name")
                    and (kind not in ("ria", "estuary") or row.get("river")))
        dossier = build_gazetteer_entry(str(world), f"coasts:{site['id']}")
        section = next(row for row in dossier["sections"] if row["id"] == "geosite")
        assert labels <= {fact["label"] for fact in section["facts"]}, kind
        if kind == "ria":
            assert {"id": "rivers:R1", "name": "The Varn", "kind": "rivers",
                    "relation": "its river"} in dossier["related"]
    found = search_gazetteer(index, "firth")
    assert any(row["kind"] == "coasts" for row in found["entries"])


def test_the_coastal_view_draws_every_new_kind_and_names_small_ones_only_up_close(tmp_path, monkeypatch):
    from world import geosite_maps
    from world.dynamic_maps import render_dynamic_map
    world = str(_world(tmp_path))
    body = render_dynamic_map(world, "coastal_landforms")
    assert body[:8] == b"\x89PNG\r\n\x1a\n"
    drawn = []
    monkeypatch.setattr(geosite_maps.ImageDraw.ImageDraw, "text",
                        lambda self, xy, text, **kw: drawn.append(text))
    from PIL import Image
    for scale in (1, 2):
        drawn.clear()
        geosite_maps.draw_sites(Image.new("RGB", (COLS * scale, ROWS * scale)), world,
                                "coastal_landforms", geosite_shaped.LIMITS, scale)
        kinds = {row["kind"] for row in geosites.world_geosites(world)["sites"]
                 if row.get("name") in drawn}
        assert ("headland" in kinds) == (scale >= geosite_maps.CLOSE_SCALE)
        assert "island_arc" in kinds
