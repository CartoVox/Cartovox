"""The Props Studio's printables, set from what the world holds (world/props_studio.py)."""
import io
from types import SimpleNamespace

import pytest
from PIL import Image

from world import props_studio as ps

ARMS = {"shape": "heater", "field": {"division": "plain", "tinctures": ["gules"]},
        "charge": {"kind": "annulet", "arrangement": "two", "tincture": "or"}}


def coins(realm):
    name = "Crown" if realm["id"] == "realm_1" else "Shell"
    return {"realm": {"id": realm["id"], "name": realm["name"]}, "smallest": "Penny",
            "coins": [{"name": name, "metal": "silver", "worth": 24, "of_next": 12},
                      {"name": "Penny", "metal": "copper", "worth": 1, "of_next": None}]}


def prices(_place):
    return {"market": {"name": "Ashford"},
            "goods": [{"id": "grain", "label": "grain", "category": "staples", "price": "3 Crown", "word": "cheap"}],
            "costs": [{"id": "meal", "what": "a hot meal at an inn", "price": "2 Penny", "amount": 2},
                      {"id": "wage", "what": "a labourer's day wage", "price": "8 Penny", "amount": 8}]}


@pytest.fixture
def world(tmp_path):
    """A world read from memory: two realms, three towns, a character."""
    folder = tmp_path / "w"
    (folder / "codex" / "characters").mkdir(parents=True)
    (folder / "codex" / "characters" / "Eira.md").write_text(
        "---\nname: Eira\nrole: smuggler\nhome: Ashford\n---\nRuns salt past the Warden's ships. Bold.\n")
    w = ps._World.__new__(ps._World)
    w.dir, w.campaign_id, w.seed, w.name, w._script_fonts = str(folder), "", 7, "Testland", {}
    w.summary = {}
    w.lore = {
        "realms": [{"id": "realm_1", "name": "Hold of Ash", "capital": "Ashford",
                    "ruler": {"name": "High Warden Ljos", "title": "High Warden"}, "government_type": "Hold"},
                   {"id": "realm_2", "name": "Oneriki", "capital": "Taiwa",
                    "ruler": {"name": "First Elder Manu", "title": "First Elder"}}],
        "diplomacy": {"pairs": [{"a": "realm_1", "b": "realm_2", "stance": "war"}]},
        "story_hooks": [{"title": "The claim on Ashford", "key_location": "Ashford",
                         "synopsis": "Ashford holds the ford. Nobody agrees who keeps it."}],
        "markets": [{"id": "market_1", "name": "Ashford", "settlement": "C1", "port": True,
                     "specialties": [{"settlement": "C1", "name": "Ashford salt"}],
                     "prices": {"spices": {"from_name": "Taiwa", "distance_km": 900, "path_ids": ["sea_lane_1"]}}}],
    }
    w.places = [{"id": "C1", "name": "Ashford", "tier": "Capital", "realm": "Hold of Ash", "lat": 10.0, "lon": 5.0},
                {"id": "t2", "name": "Brook", "tier": "Town", "realm": "Hold of Ash", "lat": 11.0, "lon": 6.0},
                {"id": "C2", "name": "Taiwa", "tier": "Capital", "realm": "Oneriki", "lat": -5.0, "lon": 40.0},
                {"id": "t9", "name": "Nowhere", "tier": "Town", "realm": None, "lat": 12.0, "lon": 7.0}]
    w.place_by_id = {row["id"]: row for row in w.places}
    w.facts = SimpleNamespace(market_of={"C1": "market_1", "t2": "market_1"})
    w.arms = {"realm_1": ARMS, "realm_2": {**ARMS, "field": {"division": "plain", "tinctures": ["azure"]}}}
    w.house_arms, w.realm_tongues, w.campaign, w.calendar, w.calendars = {}, {}, None, None, []
    from world.manuscript.characters import list_characters
    w.characters = list_characters(str(folder))
    w.creatures = [{"id": "griffin00001", "name": "Ash Griffin", "danger": 4, "description": "A grey griffin."}]
    w.coinage = coins
    w.prices = prices
    w.weather = lambda lat, lon, ahead=3: [
        {"sky": "clear", "water": "dry", "wind": "a fresh wind", "wind_from": "N", "temperature_c": 21.6}] * (ahead + 1)
    return w


def request(**values):
    return ps.clean_request({"preview": "1", **values})


def test_requests_are_checked():
    assert ps.clean_request({})["kind"] == "broadsheet" and ps.clean_request({})["format"] == "png"
    assert ps.clean_request({"kind": "gm_screen"})["format"] == "pdf"
    assert ps.clean_request({"kind": "decree", "decree": "treaty"})["decree"] == "treaty"
    assert len(ps.clean_request({"note": "x " * 400})["note"]) <= ps.MAX_NOTE
    for bad in ({"kind": "poster"}, {"look": "neon"}, {"paper": "a3"}, {"kind": "standees", "format": "png"},
                {"panels": "5"}, {"place": "<script>"}, {"font": "Comic Sans"}, {"seed": "x"}):
        with pytest.raises(ps.PropsError):
            ps.clean_request(bad)


def test_download_names_say_what_and_which_paper():
    assert ps.download_name(ps.clean_request({"kind": "decree", "decree": "warrant", "paper": "letter"})) \
        == "warrant-letter.png"
    assert ps.download_name(ps.clean_request({"kind": "gm_screen", "panels": "3"})) == "gm-screen-3-panel-a4.pdf"


def test_a_dice_table_gives_every_row_a_face_in_proportion():
    die, faces = ps.dice_table([{"text": "Rain", "weight": 3}, {"text": "Sun", "weight": 1}, {"text": "Fog", "weight": 2}])
    assert die == 6 and [row[1] for row in faces] == ["Rain", "Sun", "Fog"]
    assert faces[0][0] == "1–3" and faces[-1][0].endswith("6")
    die, faces = ps.dice_table([{"text": str(n), "weight": 1} for n in range(15)])
    # Twelve rows kept, each of weight one: a d12, a face each.
    assert die == 12 and len(faces) == 12 and faces[-1][0] == "12"
    die, faces = ps.dice_table([{"text": "Rain", "weight": 9}, {"text": "Sun", "weight": 30}])
    assert die == 4 and faces == [("1", "Rain"), ("2–4", "Sun")]
    assert ps.dice_table([]) == (0, [])


def test_the_broadsheet_prints_the_towns_news_prices_and_arrivals(world):
    sheet = ps._broadsheet(world, request(place="C1"), 40)[0]
    words = " ".join(sheet.labels)
    assert "Ashford" in sheet.labels[0] and "WAR WITH THE ONERIKI" in words
    assert "3 Crown" in words and "2 Penny" in words
    assert "Spices from Taiwa by sea" in words
    assert "Price: one Penny" in words and "22 °C" in words
    # Seeded: the same request prints the same paper.
    again = ps._broadsheet(world, request(place="C1"), 40)[0]
    assert again.image.tobytes() == sheet.image.tobytes()


def test_a_charter_is_the_rulers_and_a_treaty_names_both_realms_coins(world):
    words = " ".join(ps._decree(world, request(kind="decree", place="C1"), 40)[0].labels)
    assert "Royal Charter" in words and "High Warden Ljos" in words and "town of Ashford" in words
    assert "Ashford salt" in words and "Crown" in words and "Given at Ashford" in words
    treaty = " ".join(ps._decree(world, request(kind="decree", decree="treaty", realm="realm_1"), 40)[0].labels)
    assert "Oneriki" in treaty and "First Elder Manu" in treaty
    assert "one Crown of the Hold of Ash for" in treaty and "Shell of the Oneriki" in treaty


def test_a_warrant_names_the_character(world):
    words = " ".join(ps._decree(world, request(kind="decree", decree="warrant", realm="realm_1",
                                               subject="character:Eira", note="for smuggling salt"), 40)[0].labels)
    assert "take and hold Eira" in words and "of Ashford" in words and "for smuggling salt" in words


def test_a_wanted_poster_prices_the_bounty_in_the_realms_coins(world):
    words = " ".join(ps._wanted(world, request(kind="wanted", subject="character:Eira"), 40)[0].labels)
    assert "WANTED" in words and "EIRA" in words and "Last seen near Ashford" in words
    # Sixty day wages of eight pennies, give or take a quarter, in crowns and pennies.
    assert "Crown" in words and "By order of High Warden Ljos" in words
    with pytest.raises(ps.PropsError):
        ps._wanted(world, request(kind="wanted", subject="character:Nobody"), 40)


def test_a_town_outside_every_realm_is_issued_by_its_nearest_realm(world):
    assert world.realm_near(world.place("t9"))["id"] == "realm_1"


def test_standees_fold_front_and_back_for_people_creatures_and_banners(world):
    sheets = ps._standees(world, request(kind="standees", format="pdf"), 40)
    labels = [word for sheet in sheets for word in sheet.labels]
    # Every piece is drawn twice: its front and its back.
    assert labels.count("Eira") == 2 and labels.count("Ash Griffin") == 2 and labels.count("Oneriki") == 2
    none = ps.clean_request({"kind": "standees", "characters": "0", "creatures": "0", "banners": "0"})
    with pytest.raises(ps.PropsError):
        ps._standees(world, none, 40)


def test_the_gm_screen_has_a_gm_face_and_a_players_face(world):
    pages = ps._gm_screen(world, request(kind="gm_screen", place="C1", panels="3"), 40)
    assert len(pages) == 2 and pages[0].size[0] > pages[0].size[1]
    words = " ".join(pages[0].labels)
    assert "COIN AND PRICES" in words and "Crown (silver)" in words and "ENCOUNTERS" in words
    assert "Testland" in pages[1].labels


def test_a_seal_is_wax_with_the_arms_pressed_in():
    seal = ps._seal(ARMS, 120, 3)
    assert seal.mode == "RGBA" and seal.getpixel((seal.width // 2, seal.height // 2))[3] == 255
    assert seal.getpixel((0, 0))[3] == 0
    assert ps._seal(ARMS, 120, 3).tobytes() == seal.tobytes()


def test_the_route_answers_options_and_refuses_a_bad_kind(tmp_path):
    from studio_routes.props_studio import get_props
    answer = get_props("w", str(tmp_path), {"options": ["1"]}, {})
    assert answer.status == 200 and answer.body["kinds"] == list(ps.KINDS)
    assert get_props("w", str(tmp_path), {"kind": ["nonsense"]}, {}).status == 400
    assert get_props("w", str(tmp_path), {"kind": ["broadsheet"]}, {}).status == 404


def test_render_writes_a_png_or_a_pdf(world, monkeypatch):
    monkeypatch.setattr(ps, "_World", lambda *_args: world)
    (world_dir := world.dir)
    open(f"{world_dir}/world_lore.json", "w").write("{}")
    png = ps.render(world_dir, request(kind="wanted", subject="creature:griffin00001"))
    assert Image.open(io.BytesIO(png)).format == "PNG"
    pdf = ps.render(world_dir, ps.clean_request({"kind": "standees"}))
    assert pdf.startswith(b"%PDF")


@pytest.mark.parametrize(("kind", "title"), [("letter", "Ein Brief von Eira"), ("diary", "Tagebuch von Eira")])
def test_personal_props_preserve_the_characters_own_speech(world, kind, title):
    from pathlib import Path
    path = Path(world.dir) / world.characters[0]["path"]
    path.write_text(path.read_text() + '“The tide keeps no oath.”')
    world.language = "de"
    sheet, = ps._personal_page(world, request(kind=kind, place="C1", subject="character:Eira", script="0"), 60)
    words = " ".join(sheet.labels)
    assert title in words and "The tide keeps no oath." in words and "Ashford" in words


def test_manifest_prints_all_cargo_in_the_selected_language(world):
    world.language = "de"
    market = world.lore["markets"][0]
    for i in range(60):
        market["prices"][f"lot-{i}"] = {"from_name": f"Port-{i:02}", "path_ids": []}
    pages = ps._cargo_manifest(world, request(kind="manifest", place="C1"), 48)
    words = " ".join(word for page in pages for word in page.labels)
    assert len(pages) > 1
    assert all(f"Port-{i:02}" in words for i in range(60))
    assert all(term in words for term in ("Schiffsmanifest", "Ashford", "Taiwa", "Gewürze"))
    with pytest.raises(ps.PropsError):
        ps._cargo_manifest(world, request(kind="manifest", place="t2"), 48)


def test_fragment_prints_the_place_from_the_saved_map(world):
    from pathlib import Path
    Image.new("RGB", (360, 180), "navy").save(Path(world.dir) / "01_relief.png")
    world.language = "de"
    sheet, = ps._map_fragment(world, request(kind="fragment", place="C1"), 48)
    assert "Kartenausschnitt" in sheet.labels and "Ashford" in sheet.labels


@pytest.mark.parametrize("lang", ("en", "de", "fr", "es", "pt", "pl"))
def test_existing_charters_use_the_language_but_keep_the_rulers_name(world, lang):
    world.language = lang
    words = " ".join(ps._decree(world, request(kind="decree", place="C1"), 40)[0].labels)
    assert world.tr("Royal Charter") in words and "High Warden Ljos" in words
    assert (world.tr("Royal Charter") == "Royal Charter") == (lang == "en")


def test_bounded_map_fragment_does_not_show_the_opposite_edge():
    source = Image.new("RGB", (100, 50), "black")
    source.paste("red", (90, 0, 100, 50))
    bounded, xmark, _ = ps._strip(source, 0, -180, 2, "clean", span=0.25, wraps=False)
    assert xmark == 0 and bounded.getbbox() is None
    wrapped, xmark, _ = ps._strip(source, 0, -180, 2, "clean", span=0.25)
    assert 0.4 < xmark < 0.6 and wrapped.getbbox() is not None


def test_range_on_a_local_sheet_crosses_the_date_line_without_splicing_the_page():
    import numpy as np
    from world.closer_sheets import pixels
    from world.frames import LAEAFrame
    frame = LAEAFrame(0, 180, 100, 10, 6, 6371)
    sheet = SimpleNamespace(frame=frame)
    rows, cols, inside = pixels(sheet, (180, 360), long_side=10)
    assert inside.all() and rows.shape == (6, 10)
    assert (cols[:, 0] > 350).all() and (cols[:, -1] < 10).all()
    assert (rows[0] < rows[-1]).all()
    world = SimpleNamespace(range_world=SimpleNamespace(habitat=SimpleNamespace(land=np.ones((180, 360), bool))))
    fit = np.zeros((180, 360))
    fit[:, :10] = 1
    picture = np.asarray(ps._range_crop(world, fit, "clean", sheet))
    assert picture.shape == (432, 720, 3)
    assert not np.array_equal(picture[:, 1], picture[:, -1])


def test_a_range_is_shown_the_shortest_way_round_and_a_flat_sheet_is_never_turned():
    import numpy as np
    # Both sides of the date line: one piece, with its margin, not the whole world.
    start, wide = ps._span(np.array([350, 355, 2, 10]), 360, 20, True)
    assert (start, wide) == (330, 61)
    # Scattered along one continent: the widest empty stretch is left out.
    start, wide = ps._span(np.array([100, 101, 102, 130, 180]), 360, 20, True)
    assert (start, wide) == (80, 121)
    # All round the world: the map as it is.
    assert ps._span(np.arange(0, 360, 10), 360, 20, True) == (0, 360)
    # A flat sheet has edges: nothing is joined across them.
    assert ps._span(np.array([2, 350]), 360, 20, False) == (0, 360)
    assert ps._span(np.array([200, 210]), 360, 20, False) == (180, 51)


def test_a_field_plate_leaves_none_of_its_facts_off(world, monkeypatch):
    import numpy as np
    printed = []
    text = ps._Sheet.text
    monkeypatch.setattr(ps._Sheet, "text", lambda self, x, y, words, *a, **k: (printed.append(words),
                                                                               text(self, x, y, words, *a, **k))[1])
    open(f"{world.dir}/world_data.npz", "wb").close()
    rows = [(f"Fact {index}", f"value {index}") for index in range(8)]
    monkeypatch.setattr(ps, "_species_fit", lambda *_: ({"id": "wheat", "name": "Wheat", "group": "crop"}, np.zeros((90, 180))))
    monkeypatch.setattr(ps, "_climate_rows", lambda *_: rows)
    monkeypatch.setattr(ps, "_range_crop", lambda *_: Image.new("RGB", (900, 450)))
    monkeypatch.setattr("world.species_ranges.habits", lambda row: ["Near a river " * 8, "On level ground", "The last habit"])
    ps._field_plate(world, request(kind="field_plate", subject="species:wheat"), 60)
    assert "value 7" in printed and "The last habit" in printed


def test_every_town_can_be_chosen(world):
    rows = [{"id": f"t{index}", "name": f"Town {index}", "tier": "Town", "realm": ""} for index in range(700)]
    import unittest.mock
    with unittest.mock.patch.object(ps._World, "places", rows, create=True):
        assert len(ps.options(world.dir)["places"]) == 700
