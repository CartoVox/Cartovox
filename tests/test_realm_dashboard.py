"""A realm's dashboard read from the world: people, ages, classes, grain and
the army, the trade ledger and the dialects (world/realm_dashboard.py)."""
import json

import numpy as np
import pytest

from world import realm_dashboard
from world.ui_text import say

WEST = [(18, 40), (24, 44), (30, 40), (36, 46), (22, 50), (32, 52)]
EAST = [(18, 70), (24, 76), (30, 72), (36, 78), (22, 82), (32, 84)]


@pytest.fixture
def world(tmp_path):
    """One realm on a continent split north to south by a high ridge, six
    towns on either side; a second realm's town across the sea trades with
    it, and a campaign has fought one battle with its guard."""
    height, width = 60, 120
    lat = 90.0 - (np.arange(height) + 0.5) * 3.0
    lon = -180.0 + (np.arange(width) + 0.5) * 3.0
    rows, cols = np.meshgrid(np.arange(height), np.arange(width), indexing="ij")
    land = (rows >= 12) & (rows <= 42) & (cols >= 34) & (cols <= 90)
    land |= (rows >= 14) & (rows <= 20) & (cols >= 100) & (cols <= 108)
    elevation = np.where(land, 300.0, -3000.0)
    elevation[land & (np.abs(cols - 61) <= 2)] = 2800.0
    realm = np.full((height, width), -1, dtype=np.int16)
    realm[land & (cols <= 90)] = 0
    realm[land & (cols >= 100)] = 1
    temp = np.where(land, 14.0, 16.0).astype(np.float32)
    np.savez(tmp_path / "world_data.npz", elevation=elevation, land=land, lake=np.zeros_like(land),
             biome_id=np.where(land, 12, 0), realm=realm, temp_annual=temp, temp_warmest=temp + 8,
             temp_coldest=temp - 8, precip_annual=np.where(land, 900.0, 0.0),
             runoff_annual_mm=np.where(land, 300.0, 0.0), is_river=np.zeros_like(land),
             channel_width_m=np.zeros(land.shape, dtype=np.float32))
    (tmp_path / "world_config.json").write_text(json.dumps({"radius_km": 6371.0}))
    (tmp_path / "world.json").write_text(json.dumps({"id": "dash", "created_at": 1_700_000_000}))

    def place(row, col, population, **extra):
        return {"row": row, "col": col, "lat": float(lat[row]), "lon": float(lon[col]),
                "population": population, **extra}
    towns = [place(r, c, 9000 - 500 * i) for i, (r, c) in enumerate(WEST[1:] + EAST[1:])]
    towns.append(place(16, 104, 4000, port=True))
    cradles = [place(*WEST[0], 60000), place(*EAST[0], 40000)]
    ids = ["C1"] + [f"t{i}" for i in range(1, 6)] + ["C2"] + [f"t{i}" for i in range(6, 11)]
    city_names = {key: f"Town{key}" for key in ids + ["t11"]}
    (tmp_path / "world_summary.json").write_text(json.dumps({
        "planet": {"seed": 7},
        "names": {"realms": {"C1": "Ridgeland", "C2": "Isleholm"}, "cities": city_names,
                  "languages": {"C1": "motu", "C2": "motu"}, "tongues": {"motu": {"label": "Motu"}}},
        "cradles": cradles, "towns": towns}))
    # The east's capital stands for the realm's second seat: C2 is the
    # second realm's name, so Ridgeland's east-side leader is t6.
    members = ["C1"] + [f"t{i}" for i in range(1, 11)] + ["C2"]
    (tmp_path / "world_lore.json").write_text(json.dumps({
        "realms": [{"id": "realm_1", "name": "Ridgeland", "capital": "TownC1", "government_type": "Council",
                    "provenance": {"realm_owner_id": 0}},
                   {"id": "realm_2", "name": "Isleholm", "provenance": {"realm_owner_id": 1}}],
        "realm_settlements": {"realm_1": [{"id": key} for key in members], "realm_2": [{"id": "t11"}]},
        "military_reference": {"population": {"realms": {"realm_1": 2_000_000, "realm_2": 50_000}}},
        "regiments": [{"id": "regiment_realm_1_C1", "realm_id": "realm_1", "kind": "army", "name": "Ridge Guard",
                       "station": "C1", "station_name": "TownC1", "total": 20_000,
                       "units": {"infantry": 14_000, "archers": 2_000, "cavalry": 4_000, "siege": 0}}],
        "markets": [
            {"id": "market_C1", "realm_id": "realm_1", "settlement": "C1",
             "prices": {"pepper": {"price": 3.5}},
             "buys": [{"good": "pepper", "origin": "t11", "word": "dear"}]},
            {"id": "market_t11", "realm_id": "realm_2", "settlement": "t11",
             "prices": {"grain": {"price": 2.0}, "wool": {"price": 1.5}},
             "buys": [{"good": "grain", "origin": "t3", "word": "fair"},
                      {"good": "wool", "origin": "C1", "word": "fair"}]}]}))
    (tmp_path / "campaigns.json").write_text(json.dumps({"campaigns": [{
        "id": "camp1", "name": "The Long Winter", "tokens": [],
        "battles": [{"id": "b1", "day": 3, "applied": True, "created_at": 1,
                     "setup": {"sides": [{"contingents": [{"id": "k1", "source": "saved",
                                                            "source_id": "regiment_realm_1_C1"}]}]},
                     "result": {"sides": [{"routed": False,
                                           "contingents": [{"id": "k1", "lost": {"infantry": 5000,
                                                                                  "cavalry": 1000}}]}]}}]}]}))
    return tmp_path


def test_people_grain_and_trade_read_the_world(world):
    value = realm_dashboard.dashboard(str(world), "C1")
    people = value["people"]
    assert people["residents"] == 2_000_000 and people["urban"] > 60_000
    assert people["urban"] + people["rural"] == people["residents"]
    grain = value["grain"]
    # Labour of the regiments leaves the fields; every horse eats 2.5 rations.
    assert grain["soldiers"] == 20_000 and grain["horses"] == 4_000
    assert grain["upkeep"] == {"rations": 20_000, "fodder": 10_000, "total": 30_000}
    assert grain["harvest"] == round(1.15 * 1_980_000) and grain["home"] == 1_980_000
    assert grain["left"] == grain["surplus"] - 30_000
    campaign = grain["campaigns"][0]
    assert campaign["name"] == "The Long Winter" and campaign["lost"] == 6_000 and campaign["battles"] == 1
    assert campaign["soldiers"] == 14_000 and campaign["left"] > grain["left"]
    ledger = {row["good"]: row for row in value["trade"]["rows"]}
    assert ledger["pepper"]["imports"] == 1 and ledger["pepper"]["from"] == ["Isleholm"]
    assert ledger["grain"]["exports"] == 1 and ledger["wool"]["to"] == ["Isleholm"]
    assert value["trade"]["balance"] == pytest.approx(2.0 + 1.5 - 3.5)


def test_ages_and_classes_are_labelled_estimates_that_add_up(world):
    value = realm_dashboard.dashboard(str(world), "C1")
    ages, classes = value["ages"], value["classes"]
    assert ages["status"] == classes["status"] == "estimate"
    assert 20 <= ages["e0"] <= 45
    assert sum(row["male"] + row["female"] for row in ages["bands"]) == pytest.approx(1.0, abs=0.01)
    assert ages["bands"][0]["male"] > ages["bands"][-1]["male"]
    assert sum(row["share"] for row in classes["rows"]) == pytest.approx(1.0, abs=0.01)
    soldiers = next(row for row in classes["rows"] if row["id"] == "soldiers")
    assert soldiers["share"] == pytest.approx(0.01, abs=0.002)
    # A longer life where food is to spare than where it is short.
    rich = realm_dashboard._scale_for(40.0)
    poor = realm_dashboard._scale_for(25.0)
    assert realm_dashboard._e0(rich) == pytest.approx(40.0, abs=0.1) and rich < poor


def test_an_isogloss_follows_the_ridge(world):
    value = realm_dashboard.dashboard(str(world), "C1")
    speech = value["speech"]
    assert not speech.get("empty") and speech["towns"] == 12
    assert len(speech["dialects"]) >= 2 and speech["changes"]
    west = {"C1", "t1", "t2", "t3", "t4", "t5"}
    split = []
    for i, change in enumerate(speech["changes"]):
        adopted = {town for row in speech["dialects"] if i in row["changes"] for town in row["towns"]}
        if adopted in (west, set().union(*[row["towns"] for row in speech["dialects"]]) - west):
            split.append(change)
    assert split, "a change should stop at the ridge"
    assert max(change["along"]["high"] for change in split) > 0.5
    assert max(change["dearer"] for change in split) > 1.5
    # The words are the tongue's own roots, said as each dialect says them.
    assert speech["words"] and all(len(word["forms"]) == len(speech["dialects"]) for word in speech["words"])
    assert any(len(set(word["forms"].values())) > 1 for word in speech["words"])
    assert realm_dashboard.public(value)["speech"].get("_map") is None
    again = realm_dashboard.dashboard(str(world), "C1")
    assert realm_dashboard.public(again) == realm_dashboard.public(value)


def test_drawings_and_words_in_every_format(world):
    value = realm_dashboard.dashboard(str(world), "C1")
    svg = realm_dashboard.draw(value, "svg", lang="de")
    assert svg.startswith(b"<?xml") and "Übersicht des Reichs".encode() in svg
    pdf = realm_dashboard.draw(value, "pdf")
    from world.print_text import page_count
    assert page_count(pdf) == 2
    for part in realm_dashboard.PARTS:
        assert realm_dashboard.draw(value, "svg", part=part).startswith(b"<?xml")
    with pytest.raises(ValueError):
        realm_dashboard.draw(value, "svg", part="weather")
    text = realm_dashboard.markdown(value)
    assert text.startswith("# Ridgeland: realm dashboard") and "Left after The Long Winter's battles" in text
    assert "| Meaning |" in text
    rows = realm_dashboard.bible_rows(str(world))
    assert [name for name, _text in rows] == ["Ridgeland", "Isleholm"] and "*" not in rows[0][1]


def test_unknown_realm_and_a_realm_too_small_for_dialects(world):
    with pytest.raises(KeyError):
        realm_dashboard.dashboard(str(world), "C9")
    small = realm_dashboard.dashboard(str(world), "C2")
    assert "Too few towns" in say(small["speech"]["empty"], "en")
    assert small["trade"]["rows"]


def test_routes_answer_json_and_files(world):
    from studio_routes import realm_dashboard as routes
    answer = routes.get_realm_dashboard("dash", str(world), {"realm": ["C1"]}, {})
    assert answer.status == 200 and answer.body["realm"]["name"] == "Ridgeland" and "i18n" in answer.body["people"]
    missing = routes.get_realm_dashboard("dash", str(world), {}, {})
    assert missing.status == 400
    unknown = routes.get_realm_dashboard("dash", str(world), {"realm": ["C9"]}, {})
    assert unknown.status == 404
    md = routes.get_realm_dashboard_file("dash", str(world), {"realm": ["C1"], "format": ["md"]}, {})
    assert md.status == 200 and md.body.startswith(b"# Ridgeland")
    bad = routes.get_realm_dashboard_file("dash", str(world), {"realm": ["C1"], "format": ["gif"]}, {})
    assert bad.status == 400


def test_a_part_drawn_in_the_readers_theme_for_the_dialog(world):
    # The dialog used to show cream paper sheets in a generic face inside a
    # dark (or parchment) dialog; it now asks for each part in its own
    # surface and inks, set in the app's interface face.
    from studio_routes import realm_dashboard as routes
    value = realm_dashboard.dashboard(str(world), "C1")
    paper = realm_dashboard.draw(value, "svg", part="grain").decode()
    assert realm_dashboard.PAPER in paper and "Archivo" not in paper
    look = realm_dashboard.screen_look("#171c26", "#e9ecf1", "#b6bdc9")
    assert look["lift"] > 0 and realm_dashboard.screen_look("#efe6d2", "#2b2418", "#5f5849")["lift"] == 0
    themed = realm_dashboard.draw(value, "svg", part="grain", look=look).decode()
    assert "'Archivo'" in themed and realm_dashboard.PAPER not in themed
    assert realm_dashboard.INK not in themed and "#e9ecf1" in themed
    answer = routes.get_realm_dashboard_file("dash", str(world), {
        "realm": ["C1"], "format": ["svg"], "part": ["ages"],
        "paper": ["#171c26"], "ink": ["#e9ecf1"], "muted": ["#b6bdc9"]}, {})
    assert answer.status == 200 and b"'Archivo'" in answer.body
    bad = routes.get_realm_dashboard_file("dash", str(world), {
        "realm": ["C1"], "format": ["svg"], "part": ["ages"], "paper": ["red"], "ink": ["#fff"], "muted": [""]}, {})
    assert bad.status == 400


def test_speech_sheet_keeps_realm_estimates_and_filters_towns_by_location(world):
    from types import SimpleNamespace
    from world.frames import LAEAFrame
    value = realm_dashboard.dashboard(str(world), "C1")
    town = value["speech"]["_map"]["towns"][0]
    frame = LAEAFrame(town["lat"], town["lon"], 1, 85, 62, 6371)
    local = SimpleNamespace(frame=frame, name="Western shore")
    fig = realm_dashboard._figure(7, 4)
    realm_dashboard.draw_speech(fig, (0, 0, 1, 1), {**value, "_speech_sheet": local}, "en")
    axis = fig.axes[0]
    assert axis.get_title() == "Western shore"
    assert [label.get_text() for label in axis.texts] == [town["name"]]
    assert "_speech_sheet" not in realm_dashboard.dashboard(str(world), "C1")
