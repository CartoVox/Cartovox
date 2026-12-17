"""World calendar eras (FK-12): how the history's years are written.

The reckoning is author data in ``calendar_eras.json``. Unset, every label is
the number as it was and no file appears; set, history year 0 can be written
"1204 TA" and a later era counts again from its own first year. The browser
formatter (web/world-calendar.js) writes the same text as the Python one, and
a save from an older copy is refused.
"""
import hashlib
import json
from pathlib import Path

import pytest

from tests.node_helpers import run_node
from world import calendar_eras as ce

WEB = Path(__file__).resolve().parents[1] / "web"
AGES = {"eras": [{"name": "the Third Age", "short": "TA", "start": 0, "first": 1204},
                 {"name": "the Fourth Age", "short": "FoA", "start": 96, "first": 1}]}


def _hashes(folder: Path):
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}


def test_unset_every_year_and_label_is_written_as_it_is():
    for year in (-12, 0, 5, 96, 1204):
        assert ce.label(None, year) == str(year)
    assert ce.span_label(None, 0, 99) == "0–99"
    assert ce.span_label(None, 7, 7) == "7"
    for text in ("0–99", "12", "Earlier run", "", "The Long Winter"):
        assert ce.era_label(None, text) == text
    assert ce.normalise({"eras": []}) is None


def test_eras_write_the_years_in_the_worlds_calendar():
    held = ce.normalise(AGES)
    assert [ce.label(held, y) for y in (-4, 0, 95, 96, 120)] == ["1200 TA", "1204 TA", "1299 TA", "1 FoA", "25 FoA"]
    assert ce.span_label(held, 0, 99) == "1204 TA–4 FoA"
    assert ce.span_label(held, 100, 199) == "5–104 FoA"
    assert ce.era_label(held, "0–99") == "1204 TA–4 FoA"
    assert ce.era_label(held, "12") == "1216 TA"
    assert ce.era_label(held, "Kept from an earlier history run") == "Kept from an earlier history run"
    # A nameless era moves the numbers alone.
    shifted = ce.normalise({"eras": [{"name": "", "short": "", "start": 0, "first": 500}]})
    assert ce.label(shifted, 3) == "503" and ce.span_label(shifted, 0, 9) == "500–509"
    # Out of order in, in order kept; a name is used where no short form is.
    named = ce.normalise({"eras": [{"name": "Late", "start": 50}, {"name": "Early", "start": 0, "first": 1}]})
    assert [era["name"] for era in named["eras"]] == ["Early", "Late"]
    assert ce.label(named, 51) == "2 Late"


@pytest.mark.parametrize("bad", [
    {"eras": "x"}, {"eras": [1]}, {"eras": [{"start": 1.5}]}, {"eras": [{"start": True}]},
    {"eras": [{"start": 2_000_000}]}, {"eras": [{"start": 0}, {"start": 0}]},
    {"eras": [{"start": i} for i in range(ce.MAX_ERAS + 1)]}, [],
])
def test_a_reckoning_that_does_not_read_is_refused(bad):
    with pytest.raises(ValueError):
        ce.normalise(bad)


def test_names_are_cut_to_size_and_stripped_of_control_characters():
    held = ce.normalise({"eras": [{"name": "A\x00ge\n of " + "x" * 200, "short": "T" * 40, "start": 0}]})
    era = held["eras"][0]
    assert len(era["name"]) <= ce.MAX_NAME and "\x00" not in era["name"] and "\n" not in era["name"]
    assert era["short"] == "T" * ce.MAX_SHORT and era["first"] == 1


def test_saving_writes_one_file_clearing_removes_it_and_old_copies_are_refused(tmp_path):
    world = tmp_path / "world"
    world.mkdir()
    (world / "historical_map.json").write_text(json.dumps({"eras": []}))
    before = _hashes(world)
    # Reading writes nothing.
    assert ce.read(str(world)) == {"schema_version": 1, "eras": [], "updated_at": None, "set": False}
    assert _hashes(world) == before
    saved = ce.save(str(world), {**AGES, "base_updated_at": None})
    assert saved["set"] and saved["eras"][0]["first"] == 1204
    assert set(_hashes(world)) == set(before) | {ce.FILE}
    with pytest.raises(ce.CalendarErasConflict):
        ce.save(str(world), {**AGES, "base_updated_at": (saved["updated_at"] or 0) - 1})
    again = ce.save(str(world), {**AGES, "base_updated_at": saved["updated_at"]})
    assert again["updated_at"] > saved["updated_at"]
    cleared = ce.save(str(world), {"eras": [], "base_updated_at": again["updated_at"]})
    assert cleared == {"schema_version": 1, "eras": [], "updated_at": None, "set": False}
    assert _hashes(world) == before


def test_a_damaged_file_reads_as_unset(tmp_path):
    (tmp_path / ce.FILE).write_text("{not json")
    assert ce.load(str(tmp_path)) is None
    (tmp_path / ce.FILE).write_text(json.dumps({"eras": [{"start": "soon"}]}))
    assert ce.load(str(tmp_path)) is None


def test_the_browser_writes_the_same_years_as_the_server():
    held = ce.normalise(AGES)
    years = [-4, 0, 95, 96, 120]
    spans = [[0, 99], [100, 199], [7, 7]]
    labels = ["0–99", "12", "Earlier run", "The Long Winter"]
    titles = ["Years 0–99: The Wasting of SeatC", "Years 100–199", "Kept from an earlier history run"]
    out = run_node(f"""
      globalThis.window = globalThis;
      globalThis.addEventListener = () => {{}};
      const api = require({json.dumps(str(WEB / 'world-calendar.js'))});
      const eras = {json.dumps(held['eras'])};
      process.stdout.write(JSON.stringify({{
        years: {json.dumps(years)}.map(y => api.year(y, eras)),
        spans: {json.dumps(spans)}.map(([a, b]) => api.span(a, b, eras)),
        labels: {json.dumps(labels)}.map(l => api.eraLabel(l, eras)),
        titles: {json.dumps(titles)}.map(l => api.eraTitle(l, eras)),
        unsetTitles: {json.dumps(titles)}.map(l => api.eraTitle(l, [])),
        unsetYears: {json.dumps(years)}.map(y => api.year(y, [])),
        unsetSpans: {json.dumps(spans)}.map(([a, b]) => api.span(a, b, [])),
        unsetLabels: {json.dumps(labels)}.map(l => api.eraLabel(l, [])),
      }}));
    """)
    assert out["years"] == [ce.label(held, y) for y in years]
    assert out["spans"] == [ce.span_label(held, a, b) for a, b in spans]
    assert out["labels"] == [ce.era_label(held, text) for text in labels]
    assert out["titles"] == [ce.era_title(held, text) for text in titles]
    assert out["titles"][0] == "Years 1204 TA–4 FoA: The Wasting of SeatC"
    assert out["unsetTitles"] == titles == [ce.era_title(None, text) for text in titles]
    # Unset, the browser hands back the very value it was given.
    assert out["unsetYears"] == years
    assert out["unsetSpans"] == ["0–99", "100–199", "7"]
    assert out["unsetLabels"] == labels


def test_the_reckoning_travels_with_the_world():
    from world import manifest, precommit_hold, storage
    assert ce.FILE in manifest.AUTHORITATIVE_FILES
    assert ce.FILE in precommit_hold.NOT_RESTORED
    assert ce.FILE in storage.AUTHORED_FILES


def test_the_player_chronicle_writes_era_years_in_the_calendar_and_is_unchanged_unset(tmp_path):
    from world import player_chronicle
    world = tmp_path / "world"
    world.mkdir()
    (world / "historical_map.json").write_text(json.dumps({"schema_version": 1, "branch_id": "canon", "eras": [
        {"id": "lh_0", "title": "Years 0–99: The Rise", "year_label": "0–99", "start_year": 0, "end_year": 100,
         "summary": "Realms rose.", "events": [{"id": "e1", "title": "A founding", "year": 3, "type": "other"}]},
        {"id": "mine", "title": "The Long Winter", "year_label": "Before the thaw", "summary": "Cold.", "events": []}]}))
    plain = player_chronicle.markdown(player_chronicle.contents(str(world)))
    assert "## Years 0–99: The Rise · 0–99" in plain and "## The Long Winter · Before the thaw" in plain
    ce.save(str(world), AGES)
    reckoned = player_chronicle.markdown(player_chronicle.contents(str(world)))
    assert "## Years 1204 TA–4 FoA: The Rise · 1204 TA–4 FoA" in reckoned and "## The Long Winter · Before the thaw" in reckoned
    ce.save(str(world), {"eras": []})
    assert player_chronicle.markdown(player_chronicle.contents(str(world))) == plain


def test_the_reader_companion_timeline_writes_years_in_the_calendar_and_is_unchanged_unset(tmp_path):
    from world import reader_packet
    world = tmp_path / "world"
    world.mkdir()
    (world / "historical_map.json").write_text(json.dumps({"schema_version": 1, "branch_id": "canon", "eras": [
        {"id": "lh_0", "title": "Years 0–99: The Rise", "year_label": "0–99", "start_year": 0, "end_year": 100,
         "summary": "Realms rose.", "events": [
             {"id": "e1", "title": "A founding", "year": 3, "type": "other"},
             {"id": "e2", "title": "A long war", "year": 95, "end_year": 99, "type": "war"}]}]}))
    plain = reader_packet._timeline(str(world))
    assert "## Years 0–99: The Rise (0–99)" in plain
    assert any(line.startswith("- Year 3 — ") for line in plain)
    assert any(line.startswith("- Year 95–98 — ") for line in plain)
    ce.save(str(world), AGES)
    reckoned = reader_packet._timeline(str(world))
    assert "## Years 1204 TA–4 FoA: The Rise (1204 TA–4 FoA)" in reckoned
    assert any(line.startswith("- Year 1207 TA — ") for line in reckoned)
    assert any(line.startswith("- Year 1299 TA–3 FoA — ") for line in reckoned)
    ce.save(str(world), {"eras": []})
    assert reader_packet._timeline(str(world)) == plain


def _dossier_world(tmp_path):
    """The gazetteer's test world with a Chronicle that names its realm."""
    from tests.test_gazetteer import WORLD_ID, build_world
    world = build_world(tmp_path)
    (world / "historical_map.json").write_text(json.dumps({"schema_version": 1, "branch_id": "canon", "eras": [
        {"id": "mine", "title": "Years 0–99: The Rise", "year_label": "0–99", "start_year": 0, "end_year": 100,
         "events": [
             {"id": "e1", "title": "The Vale is crowned", "year": 3, "participants": ["Kingdom of the Vale"],
              "canon_status": "author_canon"},
             {"id": "e2", "title": "The Vale's long war", "year": 95, "end_year": 99,
              "participants": ["Kingdom of the Vale"], "canon_status": "author_canon"},
             {"id": "e3", "title": "The Vale remembers", "participants": ["Kingdom of the Vale"],
              "canon_status": "author_canon"}]}]}))
    return world, WORLD_ID


def _chronicle_titles(body):
    section = next(row for row in body["sections"] if row["id"] == "chronicle")
    return [str(item["title"]) for item in section["items"]]


def test_a_dossier_timeline_writes_its_years_in_the_calendar_and_is_unchanged_unset(tmp_path):
    from world import gazetteer as gz
    from world.ui_text import say
    world, _ = _dossier_world(tmp_path)
    plain = gz.build_gazetteer_entry(str(world), "realms:C1")
    assert _chronicle_titles(plain) == ["Year 3: The Vale is crowned", "Year 95–98: The Vale's long war",
                                        "0–99: The Vale remembers"]
    def lore(entry):
        return [say(item["title"], "en") for row in entry["sections"] for item in row.get("items") or []
                if isinstance(item, dict) and item.get("kind") == "event" and not item.get("chronicle_event")]

    town = gz.build_gazetteer_entry(str(world), "cities:C1")
    assert lore(town) == ["Year 1: Highport is founded."]
    ce.save(str(world), AGES)
    reckoned = gz.build_gazetteer_entry(str(world), "realms:C1")
    assert _chronicle_titles(reckoned) == ["Year 1207 TA: The Vale is crowned",
                                           "Year 1299 TA–3 FoA: The Vale's long war",
                                           "1204 TA–4 FoA: The Vale remembers"]
    # The lore's own "Year 1" is a history year as well.
    assert lore(gz.build_gazetteer_entry(str(world), "cities:C1")) == ["Year 1205 TA: Highport is founded."]
    ce.save(str(world), {"eras": []})
    assert json.dumps(gz.build_gazetteer_entry(str(world), "cities:C1"), sort_keys=True, default=str) \
        == json.dumps(town, sort_keys=True, default=str)
    assert json.dumps(gz.build_gazetteer_entry(str(world), "realms:C1"), sort_keys=True, default=str) \
        == json.dumps(plain, sort_keys=True, default=str)


def test_the_kept_dossier_follows_the_calendar_and_clearing_gives_back_the_same_bytes(tmp_path):
    from tests.test_gazetteer import _hashes
    from studio_routes.world_read import dispatch_world_read_route
    world, world_id = _dossier_world(tmp_path)

    def entry():
        answer = dispatch_world_read_route(f"/api/worlds/{world_id}/gazetteer/entry",
                                           query={"id": ["realms:C1"]}, worlds_root=str(tmp_path))
        assert answer.status == 200
        return json.dumps(answer.body, sort_keys=True)

    first = entry()
    saved = _hashes(world)
    assert entry() == first
    assert "Year 3: The Vale is crowned" in first and " TA" not in first
    ce.save(str(world), AGES)
    reckoned = entry()
    assert "Year 1207 TA: The Vale is crowned" in reckoned and "Year 3: The Vale" not in reckoned
    # A changed calendar is a new answer at once, with nothing rebuilt by hand.
    ce.save(str(world), {"eras": [{"name": "the Long Count", "short": "LC", "start": 0, "first": 1}],
                         "base_updated_at": ce.read(str(world))["updated_at"]})
    assert "Year 4 LC: The Vale is crowned" in entry()
    ce.save(str(world), {"eras": []})
    assert entry() == first
    assert _hashes(world) == saved


def test_search_results_write_chronicle_years_in_the_calendar_and_are_unchanged_unset(tmp_path):
    from world import omni_search
    world, _ = _dossier_world(tmp_path)
    omni_search._CACHE.clear()

    def rows():
        return {row["title"]: row["subtitle"] for row in omni_search.search(str(world), "vale", limit="40",
                                                                           per_group="40")["results"]
                if row["group"] == "chronicle"}

    plain = rows()
    assert plain["The Vale is crowned"] == "Years 0–99: The Rise · 3"
    ce.save(str(world), AGES)
    reckoned = rows()
    assert reckoned["The Vale is crowned"] == "Years 1204 TA–4 FoA: The Rise · 1207 TA"
    assert reckoned["The Vale remembers"] == "Years 1204 TA–4 FoA: The Rise · 1204 TA"
    ce.save(str(world), {"eras": []})
    assert rows() == plain
    omni_search._CACHE.clear()
