"""Constellations as lore (world/sky_lore.py): stories, names among the
peoples, seasons and risings, and the pages, almanac and handout that carry
them."""
import json
import os

import numpy as np
import pytest

from test_sky_constellations import _generated, _sky
from test_weather_year import build_world
from world import sky_constellations as sc
from world import sky_lore


@pytest.fixture
def world(tmp_path):
    return build_world(str(tmp_path))


def test_lore_is_cleaned_and_empty_lore_says_nothing():
    lore = sc.clean_lore({"story": "  The hunter climbs.\n\nHe falls.  ", "culture": "C2",
                          "names": {"C1": " Orvan ", "C3": ""}, "season": "winter",
                          "faiths": "religion_1,religion_2,religion_1", "events": []})
    assert lore == {"story": "The hunter climbs.\n\nHe falls.", "culture": "C2", "names": {"C1": "Orvan"},
                    "season": "winter", "faiths": ["religion_1", "religion_2"]}
    assert sc.clean_lore({"story": "", "names": {"C1": " "}}) == {}
    for bad in ({"culture": "culture_1"}, {"season": "monsoon"}, {"story": "x" * (sc.STORY_LIMIT + 1)},
                {"names": {"realm": "Orvan"}}, {"faiths": ["a b"]}):
        with pytest.raises(ValueError):
            sc.clean_lore(bad)


def test_lore_on_a_generated_figure_keeps_its_shape_and_follows_it():
    generated = _generated()
    sky = _sky(sc.merge(generated, None))
    sky["figures"][0]["lore"] = {"story": "Told at the fire.", "season": "summer"}
    edits = sc.edits_from_sky(generated, sky)
    # The figure is kept for its lore alone, made from the generated one.
    assert [f["from"]["index"] for f in edits["figures"]] == [0]
    assert edits["figures"][0]["lines"] == [[0, 1], [0, 2]]
    merged = sc.merge(generated, edits)
    assert merged["figures"][0]["lore"] == {"story": "Told at the fire.", "season": "summer"}
    assert "lore" not in merged["figures"][1]
    # The editor's rows carry it back, and the round trip is stable.
    rows = sc._figure_rows(merged["figures"])
    assert rows[0]["lore"]["story"] == "Told at the fire."
    back = {"stars": sc.sky_rows(merged), "figures": rows}
    assert sc.edits_from_sky(generated, back) == edits
    # Lore taken away again leaves the generated sky.
    back["figures"][0].pop("lore")
    assert sc.is_empty(sc.edits_from_sky(generated, back))


def test_seasons_centre_on_the_solstices_and_turn_over_in_the_south():
    tilt = np.radians(23.4)
    # A figure the sun stands opposite near the December solstice, as
    # Orion is, rides highest in the northern winter and the southern summer.
    longitude = sky_lore.highest_longitude(78.5, tilt)
    assert 250.0 < longitude < 270.0
    assert sky_lore.season_of(longitude) == "winter"
    assert sky_lore.season_of(longitude, southern=True) == "summer"
    assert sky_lore.season_of(0.0) == "spring" and sky_lore.season_of(95.0) == "summer"


def test_a_rising_is_found_only_for_a_figure_that_sets():
    tilt = np.radians(23.4)
    rising = sky_lore.rising_longitude(80.0, 5.0, 30.0, tilt)
    assert rising is not None
    # First seen at dawn some weeks after the sun passes it.
    assert 10.0 < (rising - 80.0) % 360.0 < 90.0
    # A star always above the horizon here, or never, has no rising.
    assert sky_lore.rising_longitude(80.0, 85.0, 60.0, tilt) is None
    assert sky_lore.rising_longitude(80.0, -85.0, 60.0, tilt) is None


def test_the_figures_carry_their_lore_names_and_seasons(world, monkeypatch):
    from world import calendar_designer
    monkeypatch.setattr(calendar_designer, "cultures", lambda _d: [
        {"id": "C1", "name": "Orenen", "language": None, "lat": 40.0, "lon": 0.0, "hearth": ""},
        {"id": "C2", "name": "Celmen", "language": None, "lat": -30.0, "lon": 10.0, "hearth": ""}])
    figures = sky_lore.constellations(world)
    assert len(figures) == 12
    first = figures[0]
    assert first["season"] in sky_lore.SEASONS and first["brightest"]["magnitude"] < 3
    assert [row["culture"] for row in first["names"]] == ["C1", "C2"]
    assert all(row["name"] and not row["authored"] for row in first["names"])
    sc.update_lore(world, {first["id"]: {"story": "The hunter climbs.", "culture": "C2",
                                         "names.C1": "Orvan"}})
    again = sky_lore.find(world, first["id"])
    assert again["lore"]["story"] == "The hunter climbs."
    assert again["names"][0] == {**again["names"][0], "name": "Orvan", "authored": True}
    assert again["teller"] == {"id": "C2", "name": "Celmen"}
    # Told by a southern people, its season is said as they say it.
    assert again["season_made"] == sky_lore.OPPOSITE[first["season_made"]]
    # Describe everything changes one field and leaves the rest.
    sc.update_lore(world, {first["id"]: {"season": "spring"}})
    assert sky_lore.find(world, first["id"])["lore"] == {
        "story": "The hunter climbs.", "culture": "C2", "names": {"C1": "Orvan"}, "season": "spring"}
    with pytest.raises(ValueError):
        sc.update_lore(world, {"nope": {"story": "x"}})


def test_tonight_and_risings_read_the_same_sky(world):
    seasons = sky_lore.tonight(world, 45.0)
    assert [row["season"] for row in seasons] == list(sky_lore.SEASONS)
    assert any(row["constellations"] for row in seasons)
    south = sky_lore.tonight(world, -45.0)
    assert [row["season"] for row in south] == ["autumn", "winter", "spring", "summer"]
    risings = sky_lore.risings(world, 45.0)
    assert len(risings) == 12
    year = sky_lore._state(world)["year_days"]
    assert all(row["day_of_year"] is None or 0 <= row["day_of_year"] < year for row in risings)


def test_the_compendium_has_a_sky_page_and_a_page_a_constellation(world):
    from world import gazetteer
    figure = sky_lore.constellations(world)[2]
    sc.update_lore(world, {figure["id"]: {"story": "Sailors steer by it.\n\nIt never sinks."}})
    index = gazetteer.build_gazetteer_index(world)
    sky = [row for row in index["entries"] if row["kind"] == "sky"]
    assert sky[0]["id"] == "sky:overview" and len(sky) == 13
    assert gazetteer.search_gazetteer(index, figure["name"])["entries"][0]["id"] == f"sky:{figure['id']}"
    page = gazetteer.build_gazetteer_entry(world, f"sky:{figure['id']}")
    story = next(row for row in page["sections"] if row["id"] == "story")
    assert story["paragraphs"] == ["Sailors steer by it.", "It never sinks."]
    assert page["edit"] == {"bucket": "constellations", "id": figure["id"]}
    assert page["figures"][0]["path"].startswith("star-chart:") and page["figures"][0]["path"].endswith(figure["id"])
    overview = gazetteer.build_gazetteer_entry(world, "sky:overview")
    assert {row["id"] for row in overview["sections"]} >= {"constellations", "stars", "stories"}


def test_the_vault_gets_a_page_a_constellation_and_the_night_sky(world):
    os.makedirs(os.path.join(world, "codex", "_generated"))
    figure = sky_lore.constellations(world)[0]
    sc.update_lore(world, {figure["id"]: {"story": "Told at the fire."}})
    folder = os.path.join(world, "codex", "_generated", sky_lore.VAULT_DIR)
    names = set(os.listdir(folder))
    assert f"{sky_lore.OVERVIEW_PAGE}.md" in names and len([n for n in names if n.endswith(".md")]) == 13
    page = open(os.path.join(folder, f"{figure['name']}.md"), encoding="utf-8").read()
    assert "## Its story" in page and "Told at the fire." in page
    overview = open(os.path.join(folder, f"{sky_lore.OVERVIEW_PAGE}.md"), encoding="utf-8").read()
    assert f"![[{sky_lore.CHART_FILE}]]" in overview and f"[[{figure['name']}]]" in overview
    sky_lore.write_vault_pages(world)
    assert os.path.isfile(os.path.join(folder, sky_lore.CHART_FILE))


def test_vault_chart_reuses_verified_bytes_and_redraws_only_inputs(tmp_path, monkeypatch):
    from world import star_chart

    world = build_world(str(tmp_path))
    folder = tmp_path / "codex" / "_generated" / sky_lore.VAULT_DIR
    folder.parent.mkdir(parents=True)
    chart = folder / sky_lore.CHART_FILE
    expected = star_chart.draw(world, "both", "png", style="night", dpi=150.0)
    render = star_chart._draw_catalogue
    draws = []

    def counted(*args):
        draws.append(args[2])
        return render(*args)

    monkeypatch.setattr(star_chart, "_draw_catalogue", counted)
    sky_lore.write_vault_pages(world)
    assert len(draws) == 1
    initial = chart.read_bytes()
    assert initial == expected
    first_stamp = chart.stat().st_mtime_ns
    # Replacing the archive without changing its orbit or light does not
    # dirty the chart. A prose change still requires the Markdown page.
    archive = tmp_path / "world_data.npz"
    with np.load(archive, allow_pickle=False) as source:
        fields = {name: source[name] for name in source.files}
    fields["elevation"][0, 0] += 90
    np.savez_compressed(archive, **fields)
    figure = sky_lore.constellations(world)[0]
    sc.update_lore(world, {figure["id"]: {"story": "A changed story."}})
    sky_lore.write_vault_pages(world)
    assert len(draws) == 1 and chart.stat().st_mtime_ns == first_stamp
    assert "A changed story." in (folder / f"{figure['name']}.md").read_text()

    chart.write_bytes(b"damaged")
    sky_lore.write_vault_pages(world)
    assert len(draws) == 2 and chart.read_bytes() == initial
    chart.unlink()
    sky_lore.write_vault_pages(world)
    assert len(draws) == 3 and chart.read_bytes() == initial

    (tmp_path / "world.json").write_text('{"name": "A different title"}')
    sky_lore.write_vault_pages(world)
    assert draws[-1] == "A different title"
    assert len(draws) == 4 and chart.read_bytes() != initial


def test_page_titles_tell_two_figures_of_one_name_apart():
    titles = sky_lore.page_titles([{"id": "a", "name": "Lamp"}, {"id": "b", "name": "Lamp"},
                                   {"id": "c", "name": "Night sky"}])
    assert titles == {"a": "Lamp", "b": "Lamp (2)", "c": "Night sky (2)"}


def test_the_almanac_lists_what_is_up_at_midnight_by_season(world):
    from world import place_almanac
    book = place_almanac.almanac(world, 45.0, 10.0)
    assert [row["season"] for row in book["sky"]] == list(sky_lore.SEASONS)
    table = place_almanac.table_csv(book).decode("utf-8")
    assert "constellations up at midnight" in table


def test_the_handout_carries_the_stories_on_its_back(world):
    from world import star_chart
    figure = sky_lore.constellations(world)[0]
    sc.update_lore(world, {figure["id"]: {"story": "A long tale. " * 30}})
    plain = star_chart.draw(world, "handout", "pdf")
    told = star_chart.draw(world, "handout", "pdf", stories=True)
    assert plain.startswith(b"%PDF") and told.count(b"/Type /Page\n") + told.count(b"/Type /Page ") >= \
        plain.count(b"/Type /Page\n") + plain.count(b"/Type /Page ")
    assert len(told) > len(plain)
    assert star_chart.draw(world, "north", "svg", figure=figure["id"]).startswith(b"<?xml")


def test_library_search_finds_the_authors_constellations(world):
    from world.search_index import build_world_records
    figure = sky_lore.constellations(world)[0]
    sc.update_lore(world, {figure["id"]: {"story": "Told at the fire.", "names": {"C1": "Orvan"}}})
    records = [row for row in build_world_records(world, "w") if row["kind"] == "constellation"]
    assert records and records[0]["title"] == figure["name"]
    assert "Orvan" in records[0]["body"] and records[0]["reference"] == f"sky:{figure['id']}"


def test_a_festival_keeps_a_constellations_rising():
    from world import calendar_designer as cd
    world_cal = {"year": {"days": 360.0}, "month": None, "marks": []}
    design = {"months": [], "intercalation": {"rule": "outside_days"}}
    row = cd._festival({"name": "Hunter's Return", "day_of_year": 40, "kind": "rising",
                        "constellation": "g3"}, design, world_cal)
    assert row["kind"] == "rising" and row["constellation"] == "g3"
    assert "constellation" not in cd._festival({"name": "x", "day_of_year": 1, "constellation": "../x"},
                                               design, world_cal)


def test_library_search_finds_untouched_generated_constellations(world, monkeypatch):
    """Every figure's name, and the names the peoples give it, reach the
    library's search from a small index written when the world is built or
    opened; the search itself never draws a sky, and a stale index is not
    read."""
    from world.search_index import build_world_records
    figures = sky_lore.constellations(world)
    first = figures[0]
    assert sky_lore.write_names_index(world) is True
    assert sky_lore.write_names_index(world) is False
    # Searching draws nothing.
    monkeypatch.setattr(sky_lore, "constellations", lambda *_: pytest.fail("the search drew the sky"))
    records = [row for row in build_world_records(world, "w") if row["kind"] == "constellation"]
    assert {row["title"] for row in records} == {row["name"] for row in figures}
    said = {item["name"] for item in first["names"]} - {first["name"]}
    row = next(row for row in records if row["reference"] == f"sky:{first['id']}")
    assert all(name in row["body"] for name in said)
    monkeypatch.undo()
    # An authored figure is found once, by its own record.
    sc.update_lore(world, {first["id"]: {"story": "Told at the fire."}})
    sky_lore.write_names_index(world)
    records = [row for row in build_world_records(world, "w") if row["kind"] == "constellation"]
    assert [row["title"] for row in records].count(first["name"]) == 1
    # A sky changed since the index was written: the index is not read.
    sc.update_lore(world, {first["id"]: {"story": "Told again."}})
    assert sky_lore.names_index(world) == []
    from world.storage import classify_path
    assert classify_path(sky_lore.NAMES_INDEX) == "derived_cache"


def test_sky_pages_date_chronicle_events_in_the_world_calendar_and_follow_a_calendar_save(world, monkeypatch):
    """FK-12: a constellation page lists its Chronicle events by the world's
    calendar ("Year 1304 TA"), unset as before ("Year 100"); saving the
    calendar rewrites a built vault's pages and leaves the chart alone."""
    from studio_routes.world_mutations import patch_history_calendar
    os.makedirs(os.path.join(world, "codex", "_generated"))
    monkeypatch.setattr(sky_lore, "_links", lambda _root: {
        "faiths": [], "events": [{"id": "ev_comet", "title": "The comet over Kesh", "year": 100, "era": ""}]})
    figure = sky_lore.constellations(world)[0]
    sc.update_lore(world, {figure["id"]: {"events": ["ev_comet"]}})
    folder = os.path.join(world, "codex", "_generated", sky_lore.VAULT_DIR)
    page = os.path.join(folder, f"{figure['name']}.md")
    assert "- Year 100: The comet over Kesh" in open(page, encoding="utf-8").read()
    chart = os.path.join(folder, sky_lore.CHART_FILE)
    chart_stamp = os.stat(chart).st_mtime_ns if os.path.isfile(chart) else None
    answer = patch_history_calendar("w", world, {"eras": [{"name": "the Third Age", "short": "TA",
                                                           "start": 0, "first": 1204}],
                                                 "base_updated_at": None}, {})
    assert answer.status == 200 and answer.body["set"]
    assert "- Year 1304 TA: The comet over Kesh" in open(page, encoding="utf-8").read()
    assert (os.stat(chart).st_mtime_ns if os.path.isfile(chart) else None) == chart_stamp
    cleared = patch_history_calendar("w", world, {"eras": [], "base_updated_at": answer.body["updated_at"]}, {})
    assert cleared.status == 200
    assert "- Year 100: The comet over Kesh" in open(page, encoding="utf-8").read()
