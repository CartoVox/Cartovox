"""An Azgaar Fantasy Map Generator export brings its world, not only its heights.

The document below has the shape FMG's "Export to JSON (full)" writes today
(`src/services/io/export-json.ts`: `getFullDataJson`): `info.width/height`,
`grid.cells[i].h`, and `pack.cells` objects with their point `p`, the grid
cell `g` they refine, and their `state`; `pack.burgs`, `pack.states`,
`pack.rivers` and `pack.routes` with index 0 as FMG's placeholder.
"""
from __future__ import annotations

import base64
import json

import numpy as np

from studio_routes.jobs import _terrain_upload
from world import azgaar_geometry as ag
from world import terrain_interchange as ti

CELLS_X, CELLS_Y, SPACING = 40, 24, 10.0
WIDTH, HEIGHT = CELLS_X * SPACING, CELLS_Y * SPACING


def _centre(col, row):
    return [(col + 0.5) * SPACING, (row + 0.5) * SPACING]


def fmg_document():
    heights, grid_cells, pack_cells = [], [], []
    for row in range(CELLS_Y):
        for col in range(CELLS_X):
            index = row * CELLS_X + col
            land = 4 <= col < 36 and 3 <= row < 21
            height = 45 if land else 10
            # West of column 20 is Ardenne, east of it Brask; the sea is nobody's.
            state = (1 if col < 20 else 2) if land else 0
            heights.append(height)
            grid_cells.append({"i": index, "h": height, "t": 1, "f": 1})
            # Ardenne keeps the Tide; Brask the Old Ways, save a western tenth.
            religion = (0 if not state else 1 if state == 1 or col < 22 else 2)
            # Each realm is its own people, save Kotoshi settlers on Ardenne's
            # western shore (two of its sixteen columns).
            culture = (0 if not state else 2 if col < 6 else state)
            pack_cells.append({"i": index, "p": _centre(col, row), "g": index,
                               "h": height, "state": state, "burg": 0,
                               "religion": religion, "culture": culture, "province": 0})
    return {
        "info": {"version": "1.153.1", "mapName": "Ardenne", "width": WIDTH, "height": HEIGHT,
                 "description": "Azgaar's Fantasy Map Generator output"},
        "settings": {"mapName": "Ardenne", "heightExponent": 2, "stylePreset": "styleWatercolor"},
        "notes": [{"id": "marker2", "name": "Mount Ember",
                   "legend": "<p>Smokes every <i>spring</i>.</p><p>Nobody climbs it.</p>"},
                  {"id": "state2", "name": "Brask", "legend": "Hill clans under one &amp; banner."}],
        "mapCoordinates": {"latT": 90, "latN": 45, "latS": -45, "lonT": 180, "lonW": -90, "lonE": 90},
        "grid": {"cells": grid_cells, "cellsX": CELLS_X, "cellsY": CELLS_Y, "spacing": SPACING},
        "nameBases": [{"name": "German"}, {"name": "English"}] + [{"name": "Other"}] * 10
                     + [{"name": "Japanese"}],
        "pack": {
            "cells": pack_cells,
            "burgs": [{},  # FMG's placeholder
                      {"i": 1, "name": "Aurum", "x": 100, "y": 100, "cell": 0, "state": 1,
                       "capital": 1, "population": 12.5},
                      {"i": 2, "name": "Millbrook", "x": 150, "y": 160, "cell": 0, "state": 1,
                       "capital": 0, "population": 2.0},
                      {"i": 3, "name": "Brask Hold", "x": 300, "y": 120, "cell": 0, "state": 2,
                       "capital": 1, "population": 9.0},
                      {"i": 4, "name": "Gone", "x": 5, "y": 5, "removed": True}],
            "states": [{"i": 0, "name": "Neutrals"},
                       {"i": 1, "name": "Ardenne", "color": "#aa3322", "capital": 1, "area": 300,
                        "culture": 1, "neighbors": [2], "diplomacy": ["x", "x", "Rival"]},
                       {"i": 2, "name": "Brask", "color": "#2255aa", "capital": 3, "area": 200,
                        "culture": 2, "neighbors": [1], "diplomacy": ["x", "Rival", "x"]}],
            "cultures": [{"i": 0, "name": "Wildlands", "base": 1},
                         {"i": 1, "name": "Angshire", "base": 1, "type": "Naval",
                          "color": "#c49a55", "center": 6 * CELLS_X + 8},
                         {"i": 2, "name": "Kotoshi", "base": 12, "type": "Generic",
                          "color": "#5aa37a", "center": 10 * CELLS_X + 30}],
            "religions": [{"i": 0, "name": "No religion"},
                          {"i": 1, "name": "Church of the Tide", "type": "Organized", "color": "#7a6ad8",
                           "form": "Monotheism", "deity": "Maren", "culture": 1,
                           "center": 5 * CELLS_X + 10},
                          {"i": 2, "name": "Old Ways", "type": "Folk", "form": "Shamanism",
                           "deity": None, "culture": 2, "center": 8 * CELLS_X + 30}],
            "provinces": [0, {"i": 1, "name": "Aurmark", "fullName": "Duchy of Aurmark",
                              "state": 1, "burg": 1, "center": 9 * CELLS_X + 9},
                          {"i": 2, "name": "Brookhold", "fullName": "County of Brookhold",
                           "formName": "County", "state": 1, "burg": 2,
                           "center": 15 * CELLS_X + 14}],
            # Markers have no placeholder. Today's FMG names them and keeps
            # their note; an older export carries only the type and icon.
            "markers": [{"i": 0, "type": "hot-springs", "icon": "♨️", "x": 120, "y": 140,
                         "cell": 13 * CELLS_X + 12},
                        {"i": 1, "type": "ruins", "icon": "🏺", "x": 320, "y": 130,
                         "cell": 13 * CELLS_X + 32, "name": "Ruins of Kel",
                         "note": "A drowned temple."},
                        # FMG keeps a marker's name and legend in `notes`.
                        {"i": 2, "type": "volcanoes", "icon": "🌋", "x": 200, "y": 60,
                         "cell": 6 * CELLS_X + 20}],
            "rivers": [{"i": 0}, {"i": 1, "name": "Long", "type": "River", "length": 180,
                                  "cells": [row * CELLS_X + 12 for row in range(4, 20)]}],
            "routes": [{"i": 0},
                       {"i": 1, "group": "roads", "points": [[100, 100, 0], [200, 110, 0], [300, 120, 0]]},
                       {"i": 2, "group": "searoutes", "points": [[10, 10, 0], [390, 10, 0]],
                        "name": "Pearl Run"}],
        },
    }


def test_the_heights_fmg_writes_today_are_read():
    document = fmg_document()
    assert ti.looks_like_azgaar(document)
    field, meta = ti.azgaar_field(json.dumps(document).encode())
    assert field.shape == (CELLS_Y, CELLS_X)
    assert meta["land_share"] == np.mean([cell["h"] >= 20 for cell in document["grid"]["cells"]])


def test_towns_realms_rivers_and_roads_come_through():
    geometry = ag.read(fmg_document())
    cities = {row["name"]: row for row in geometry["cities"]}
    assert set(cities) == {"Aurum", "Millbrook", "Brask Hold"}   # the removed one stays out
    assert cities["Aurum"]["kind"] == "capital" and cities["Millbrook"]["kind"] == "town"
    assert cities["Aurum"]["realm"] == "Ardenne" and cities["Brask Hold"]["realm"] == "Brask"
    # Canvas pixels read as the whole sheet: x 100 of 400 is a quarter across.
    assert cities["Aurum"]["lon"] == -90.0 and cities["Aurum"]["lat"] == 15.0
    # Capitals come first.
    assert [row["kind"] for row in geometry["cities"]][:2] == ["capital", "capital"]
    assert len(geometry["rivers"]) == 1 and len(geometry["rivers"][0]["points"]) == 16
    assert {row["text"] for row in geometry["labels"]} == {"Long River"}
    assert len(geometry["roads"]) == 1                             # the sea route is not a road
    # It is the author's own sea lane, under FMG's name for it.
    assert [(row.get("name"), len(row["points"])) for row in geometry["sea_lanes"]] == [
        ("Pearl Run", 2)]
    realms = {row["name"]: row for row in geometry["realms"]}
    assert set(realms) == {"Ardenne", "Brask"} and realms["Ardenne"]["colour"] == "#aa3322"
    # Each border lies over its own half of the land.
    west = [lon for lon, _lat in realms["Ardenne"]["points"]]
    east = [lon for lon, _lat in realms["Brask"]["points"]]
    assert max(west) < min(east) + 20 and np.mean(west) < 0 < np.mean(east)
    assert geometry["skipped"] == {"burgs": 0, "rivers": 0, "routes": 0, "states": 0,
                                   "provinces": 0, "markers": 0,
                                   "religions": 0, "cultures": 0}


def test_a_file_that_is_not_an_fmg_export_carries_nothing():
    assert ag.read_bytes(b"not json") is None
    assert ag.read_bytes(json.dumps({"type": "FeatureCollection", "features": []}).encode()) is None


def test_an_upload_files_the_world_where_a_drawing_goes(tmp_path):
    upload = {"name": "Ardenne Full 2026-09-25.json",
              "data_url": "data:application/json;base64,"
                          + base64.b64encode(json.dumps(fmg_document()).encode()).decode(),
              "interpretation": {"confirmed": True}}
    prepared = _terrain_upload(upload, str(tmp_path))
    report = prepared["preparation"]["report"]
    drawn = report["drawn_canvas"]
    assert drawn["source"] == "azgaar" and drawn["rivers_mode"] == "author"
    assert (drawn["city_count"], drawn["realm_count"], drawn["river_count"],
            drawn["road_count"]) == (3, 2, 1, 1)
    whats = [row["what"] for row in report["import_report"]["preserved"]]
    assert "Features in the file" in whats


def test_each_realm_carries_its_culture_language_and_relations():
    details = ag.read(fmg_document())["realm_details"]
    ardenne, brask = details["Ardenne"], details["Brask"]
    # English names read as the northern family, Japanese as the eastern one.
    assert ardenne["language_family"] == "vahlen" and brask["language_family"] == "shen"
    assert ardenne["culture_theme"] == "Angshire culture (naval) in the Azgaar map"
    assert ardenne["identity"] == "maritime" and "identity" not in brask
    assert ardenne["neighbours"] == ["Brask"] and ardenne["rivals"] == ["Brask"]
    assert brask["language_theme"] == "Japanese names in the Azgaar map"


def test_the_brief_built_from_an_upload_keeps_them(tmp_path):
    from world.drawn_rivers import roster_realms_from_drawing
    from world.nation_brief import normalise
    upload = {"name": "Ardenne Full.json",
              "data_url": "data:application/json;base64,"
                          + base64.b64encode(json.dumps(fmg_document()).encode()).decode(),
              "interpretation": {"confirmed": True}}
    drawn = _terrain_upload(upload, str(tmp_path))["preparation"]["report"]["drawn_canvas"]
    brief = normalise({"realms": roster_realms_from_drawing(drawn)})
    realms = {row["name"]: row for row in brief["realms"]}
    assert realms["Ardenne"]["language_family"] == "vahlen"
    assert realms["Ardenne"]["identity"] == "maritime"
    assert realms["Brask"]["rivals"] == ["Ardenne"]


def test_states_cultures_religions_and_provinces_become_lore():
    records = {row["title"]: row for row in ag.lore_records(fmg_document())}
    assert records["Ardenne"]["kind"] == "faction" and "Capital**: Aurum" in records["Ardenne"]["body"]
    assert "Rival**: Brask" in records["Ardenne"]["body"]
    assert records["Angshire culture"]["kind"] == "note"
    assert "Naming language**: English" in records["Angshire culture"]["body"]
    tide = records["Church of the Tide"]
    assert tide["kind"] == "faction" and "Deity**: Maren" in tide["body"] and tide["point"]
    duchy = records["Duchy of Aurmark"]
    # A province is pinned at its seat, Aurum.
    assert duchy["kind"] == "place" and duchy["point"] == [-90.0, 15.0]


def test_the_lore_import_reads_an_fmg_export_and_its_minimal_form(tmp_path):
    from world import lore_import as li
    document = fmg_document()
    minimal = {key: value for key, value in document.items() if key not in ("grid",)}
    minimal["pack"] = {key: value for key, value in document["pack"].items() if key != "cells"}
    for payload in (document, minimal):
        files = [{"name": "Ardenne.json",
                  "data": base64.b64encode(json.dumps(payload).encode()).decode()}]
        if len(files[0]["data"]) > 4 * ((li.MAX_BYTES + 2) // 3):
            continue   # the full synthetic export is small, but keep the test honest
        report, _ = li.prepare(tmp_path, files)
        pages = {page["title"]: page for page in report["pages"]}
        assert {"Ardenne", "Brask", "Angshire culture", "Church of the Tide",
                "Duchy of Aurmark"} <= set(pages)
        duchy = pages["Duchy of Aurmark"]
        assert duchy["suggested"] == {"type": "place", "coordinates": True}
        assert float(duchy["source_coordinates"]["longitude"]) == -90.0


def test_the_map_opens_in_the_look_nearest_its_fmg_style():
    assert ag.read(fmg_document())["map_look"] == "illustrated"
    plain = fmg_document()
    plain["settings"]["stylePreset"] = "somethingNew"
    assert ag.read(plain)["map_look"] is None


def test_provinces_come_through_on_their_seat_towns():
    provinces = ag.read(fmg_document())["provinces"]
    assert [(row["name"], row["seat"], row["realm"]) for row in provinces] == [
        ("Duchy of Aurmark", "Aurum", "Ardenne"), ("County of Brookhold", "Millbrook", "Ardenne")]
    assert (provinces[0]["lon"], provinces[0]["lat"]) == (-90.0, 15.0)


def test_a_province_whose_seat_did_not_come_through_is_counted_not_guessed():
    document = fmg_document()
    document["pack"]["burgs"][2]["removed"] = True       # Millbrook is gone
    geometry = ag.read(document)
    assert [row["name"] for row in geometry["provinces"]] == ["Duchy of Aurmark"]
    assert geometry["skipped"]["provinces"] == 1


def test_a_province_seat_is_kept_before_a_bigger_town():
    from world import drawn_rivers
    document = fmg_document()
    burgs = document["pack"]["burgs"]
    # More towns than a world pins, every one bigger than the seat Millbrook.
    for number in range(drawn_rivers.MAX_CITIES + 5):
        burgs.append({"i": len(burgs), "name": f"Big {number}", "x": 200, "y": 100,
                      "state": 1, "capital": 0, "population": 50.0 + number})
    names = {row["name"] for row in ag.read(document)["cities"]}
    assert "Millbrook" in names


def test_religions_carry_the_realms_that_follow_them():
    religions = {row["name"]: row for row in ag.read(fmg_document())["religions"]}
    tide, old = religions["Church of the Tide"], religions["Old Ways"]
    assert tide["realms"] == ["Ardenne"] and old["realms"] == ["Brask"]
    # The Tide also holds a tenth of Brask (two of its sixteen columns).
    assert set(tide["held"]) == {"Ardenne", "Brask"} and tide["held"]["Ardenne"] == 1.0
    assert tide["deity"] == "Maren" and tide["culture"] == "Angshire"
    assert old["deity"] is None and old["type"] == "Folk"


def test_markers_are_lore_places_with_what_fmg_recorded():
    records = {row["title"]: row for row in ag.lore_records(fmg_document())}
    springs, ruins = records["Hot springs"], records["Ruins of Kel"]
    assert springs["kind"] == ruins["kind"] == "place"
    assert springs["point"] == [-72.0, -15.0]
    assert "Marker**: ♨️ hot springs" in springs["body"]
    assert ruins["body"].startswith("A drowned temple.")
    # A marker named in FMG's notes takes that name and its legend, as text.
    assert records["Mount Ember"]["body"].startswith("Smokes every spring.\n\nNobody climbs it.")
    assert "Hill clans under one & banner." in records["Brask"]["body"]
    markers = ag.read(fmg_document())["markers"]
    assert [row["name"] for row in markers] == ["Hot springs", "Ruins of Kel", "Mount Ember"]
    assert markers[2]["note"].startswith("Smokes every spring.")


def test_the_upload_carries_provinces_and_religions_and_reports_them(tmp_path):
    upload = {"name": "Ardenne Full.json",
              "data_url": "data:application/json;base64,"
                          + base64.b64encode(json.dumps(fmg_document()).encode()).decode(),
              "interpretation": {"confirmed": True}}
    report = _terrain_upload(upload, str(tmp_path))["preparation"]["report"]
    drawn = report["drawn_canvas"]
    assert [row["seat"] for row in drawn["provinces"]] == ["Aurum", "Millbrook"]
    assert [row["name"] for row in drawn["religions"]] == ["Church of the Tide", "Old Ways"]
    lists = report["import_report"]
    preserved = [row["what"] for row in lists["preserved"]]
    assert "Provinces, religions and cultures" in preserved
    assert "Markers" in preserved and "World name" in preserved


def test_fmgs_lowest_land_stays_land():
    """h = 20 is FMG's lowest land; its curve puts it at the waterline, which
    read as sea and cut every coastal plain out of the author's coastline."""
    document = fmg_document()
    for cell in document["grid"]["cells"]:
        if cell["h"] == 45:
            cell["h"] = 20
    field, meta = ti.azgaar_field(json.dumps(document).encode())
    assert np.mean(field > 0) == meta["land_share"] > 0.5
