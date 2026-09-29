"""The world map as one offline page whose places can be clicked."""

from __future__ import annotations

import json
import re

import pytest
from PIL import Image

from world import interactive_map


def _world(tmp_path, monkeypatch, entries, *, scaled=False):
    folder = tmp_path / "projection_sources"
    folder.mkdir()
    Image.new("RGB", (360, 180), "tan").save(folder / "01_relief.png")
    if scaled:
        Image.new("RGB", (720, 360), "tan").save(folder / "01_relief@2x.png")
    monkeypatch.setattr(interactive_map.gz, "build_gazetteer_index",
                        lambda _dir: {"world": "Dulbar", "entries": entries})
    return tmp_path


def _entry(ident, kind, name, lat=10.0, lon=20.0, **extra):
    return dict(id=ident, kind=kind, kind_label=kind.title(), name=name,
                subtitle="a place", lat=lat, lon=lon, **extra)


def _data(page):
    raw = re.search(r'<script id="places" type="application/json">(.*?)</script>',
                    page, re.S).group(1)
    return json.loads(raw.replace("<\\/", "</"))


def test_places_are_grouped_and_areas_without_a_position_are_left_out(tmp_path, monkeypatch):
    world = _world(tmp_path, monkeypatch, [
        _entry("cities:C1", "cities", "Anchor"), _entry("cities:s2", "cities", "Brine"),
        _entry("cities:t9", "cities", "Cove"), _entry("ranges:R1", "ranges", "The Spine"),
        _entry("lands:N1", "lands", "A natural region"),
        _entry("realms:C1", "realms", "Nowhere", lat=None, lon=None)])
    result = interactive_map.build(str(world))
    data = _data(result["html"])
    assert [(row["name"], row["group"]) for row in data["places"]] == [
        ("Anchor", "capital"), ("Brine", "seat"), ("Cove", "town"), ("The Spine", "ranges")]
    groups = {row["id"]: row for row in data["groups"]}
    assert groups["capital"]["open"] and not groups["town"]["open"]
    assert result["places"] == 4


def test_a_name_cannot_become_markup(tmp_path, monkeypatch):
    world = _world(tmp_path, monkeypatch, [
        _entry("cities:C1", "cities", "</script><script>alert(1)</script>")])
    page = interactive_map.build(str(world))["html"]
    assert page.count("</script>") == 2
    assert _data(page)["places"][0]["name"] == "</script><script>alert(1)</script>"
    assert "innerHTML" not in page


def test_the_page_makes_no_request_of_its_own(tmp_path, monkeypatch):
    page = interactive_map.build(str(_world(tmp_path, monkeypatch, [])))["html"]
    assert not re.search(r'(src|href)="(https?:)?//', page)
    assert "fetch(" not in page and "XMLHttpRequest" not in page
    assert 'src="data:image/jpeg;base64,' in page


def test_the_sharpest_saved_copy_is_embedded(tmp_path, monkeypatch):
    world = _world(tmp_path, monkeypatch, [], scaled=True)
    result = interactive_map.build(str(world))
    assert result["source"] == "projection_sources/01_relief@2x.png"
    assert result["size"] == [720, 360]


def test_an_unknown_map_or_a_missing_sheet_is_refused(tmp_path, monkeypatch):
    world = _world(tmp_path, monkeypatch, [])
    with pytest.raises(ValueError):
        interactive_map.build(str(world), "political")
    with pytest.raises(FileNotFoundError):
        interactive_map.build(str(world), "biomes")


def test_hotspots_open_what_they_name(tmp_path, monkeypatch):
    from world import world_hotspots as wh
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "data"))
    world = _world(tmp_path, monkeypatch, [_entry("cities:C1", "cities", "Anchor")])
    (world / "codex").mkdir()
    (world / "codex" / "The Stacks.md").write_text(
        "---\ntags: [x]\n---\n# The Stacks\n\nShelves of **salt** under [[Anchor|the harbour]].\n\n"
        "- Kept by the </script> guild\n")
    (world / "codex" / "Gone.md").write_text("# Gone\n")
    (world / "world_summary.json").write_text(json.dumps({"names": {"world": "Dulbar"}}))
    article = {"kind": "article", "title": "The Stacks", "path": "codex/The Stacks.md"}
    gone = {"kind": "article", "title": "Gone", "path": "codex/Gone.md"}
    wh.save(str(world), {"revision": 0, "pins": [
        {"id": "a", "label": "The stacks", "lat": 10, "lon": 20, "target": article, "note": "Mind the tide"},
        {"id": "b", "label": "Salt marsh", "lat": 5, "lon": 5, "target": gone,
         "area": [[4, 4], [6, 4], [6, 6], [4, 6]]}]})
    (world / "codex" / "Gone.md").unlink()
    result = interactive_map.build(str(world))
    data = _data(result["html"])
    spots = [row for row in data["places"] if row["group"] == "hotspots"]
    assert result["hotspots"] == 2 and data["groups"][0] == {"id": "hotspots", "title": "Hotspots",
                                                             "count": 2, "open": True}
    stacks, marsh = spots
    assert stacks["summary"] == "Mind the tide"
    assert stacks["opens"] == {"kind": "article", "label": "Compendium article", "title": "The Stacks",
                               "text": ["The Stacks", "Shelves of salt under the harbour.",
                                        "Kept by the </script> guild"]}
    assert marsh["label"] == "Hotspot area" and marsh["area"][0] == [4.0, 4.0]
    assert marsh["opens"]["gone"] and "text" not in marsh["opens"]
    # The article's words stay words: one script element of data, one of code.
    assert result["html"].count("</script>") == 2


def test_a_scene_or_chapter_is_named_not_carried(tmp_path, monkeypatch):
    from world import world_hotspots as wh
    world = _world(tmp_path, monkeypatch, [])
    pins = [{"id": "c", "label": "Landfall", "lat": 1.0, "lon": 1.0, "available": True,
             "target": {"kind": "chapter", "book": "b", "chapter": "c.md", "name": "The Long Tide — Landfall"}}]
    monkeypatch.setattr(wh, "read_file", lambda _w: {"version": 1, "revision": 1, "pins": pins})
    monkeypatch.setattr(wh, "describe", lambda _w, value, choices=False: value)
    row = interactive_map.hotspots(str(world))[0]
    assert row["opens"]["reference"] == "Read “The Long Tide — Landfall” in the Write workspace."


# --- whole dossiers (E-8) ---------------------------------------------------

def _dossier(entry_id, *, name="Anchor", sections=None):
    return {
        "id": entry_id, "name": name,
        "pronunciation": {"say": "AN-kor", "gloss": "the held line"},
        "sections": sections if sections is not None else [
            {"id": "place", "title": "The place", "facts": [
                {"label": "Harbour", "value": "deep water under [[The Spine|the ridge]]", "status": "measured"}],
             "paragraphs": [], "items": []},
            {"id": "story", "title": "Story material", "facts": [], "paragraphs": ["A tide of salt."],
             "items": [{"kind": "faith", "title": "The Drowned", "text": "worship the tide"}, "a bare line"]}],
        "related": [{"id": "ranges:R1", "relation": "lies under"},
                    {"id": "lands:N1", "relation": "lies in"}],
        "neighbours": [{"id": "cities:t9", "distance_km": 1234.4, "bearing": "E"},
                       {"id": "lands:N1", "distance_km": 40, "bearing": "N"}],
    }


def _with_dossiers(tmp_path, monkeypatch, entries, build=None):
    world = _world(tmp_path, monkeypatch, entries)
    monkeypatch.setattr(interactive_map.gz, "build_gazetteer_entry",
                        build or (lambda _w, entry_id, world=None: _dossier(entry_id)))
    return world


def test_a_clicked_place_carries_its_whole_dossier(tmp_path, monkeypatch):
    world = _with_dossiers(tmp_path, monkeypatch, [
        _entry("cities:C1", "cities", "Anchor"), _entry("cities:t9", "cities", "Cove"),
        _entry("ranges:R1", "ranges", "The Spine"), _entry("lands:N1", "lands", "Not a pin")])
    result = interactive_map.build(str(world))
    anchor = _data(result["html"])["places"][0]
    assert anchor["dossier"] == {
        "say": "AN-kor", "means": "the held line",
        "s": [{"t": "The place", "f": [["Harbour", "deep water under the ridge"]]},
              {"t": "Story material", "p": ["A tide of salt."],
               "i": [["The Drowned", "worship the tide"], ["a bare line", ""]]}],
        # Links go only to pins on the page: a natural region has none.
        "r": [["ranges:R1", "lies under"]], "n": [["cities:t9", "1,234 km E"]]}
    assert (result["dossiers"], result["dossiers_left_out"]) == (3, 0)
    assert _data(result["html"])["dossiers_left_out"] == 0


def test_the_budget_keeps_capitals_and_realms_before_towns(tmp_path, monkeypatch):
    world = _with_dossiers(tmp_path, monkeypatch, [
        _entry("cities:t9", "cities", "Cove"), _entry("cities:t8", "cities", "Weir"),
        _entry("realms:C1", "realms", "Coastreach"), _entry("cities:C1", "cities", "Anchor")])
    _name, rows = interactive_map.places(str(world))
    one = interactive_map._bytes(interactive_map._dossier(_dossier("x"), {row["id"] for row in rows}))
    carried = interactive_map.dossiers(str(world), rows, budget=2 * one + 10)
    assert carried == {"dossiers": 2, "left_out": 2, "bytes": 2 * one}
    assert sorted(row["id"] for row in rows if "dossier" in row) == ["cities:C1", "realms:C1"]


def test_an_overlong_dossier_keeps_its_first_sections_and_says_so(tmp_path, monkeypatch):
    long = [{"id": f"s{n}", "title": f"Part {n}", "facts": [], "items": [],
             "paragraphs": ["word " * 2000]} for n in range(6)]
    world = _with_dossiers(tmp_path, monkeypatch, [_entry("cities:C1", "cities", "Anchor")],
                           build=lambda _w, entry_id, world=None: _dossier(entry_id, sections=long))
    entry = _data(interactive_map.build(str(world))["html"])["places"][0]["dossier"]
    assert entry["cut"] and 1 <= len(entry["s"]) < 6
    assert interactive_map._bytes(entry) <= interactive_map.MAX_DOSSIER_BYTES


def test_a_dossier_that_cannot_be_built_leaves_the_summary(tmp_path, monkeypatch):
    def build(_w, entry_id, world=None):
        if entry_id == "cities:C1":
            raise KeyError(entry_id)
        return _dossier(entry_id)
    world = _with_dossiers(tmp_path, monkeypatch, [
        _entry("cities:C1", "cities", "Anchor"), _entry("ranges:R1", "ranges", "The Spine")], build)
    rows = _data(interactive_map.build(str(world))["html"])["places"]
    assert "dossier" not in rows[0] and rows[0]["summary"] == "a place"
    assert "dossier" in rows[1]


def test_dossier_words_stay_words(tmp_path, monkeypatch):
    evil = "</script><img src=x onerror=alert(1)>"
    world = _with_dossiers(tmp_path, monkeypatch, [_entry("cities:C1", "cities", "Anchor")],
                           build=lambda _w, entry_id, world=None: _dossier(entry_id, sections=[
                               {"id": "place", "title": evil, "facts": [{"label": evil, "value": evil}],
                                "paragraphs": [evil], "items": []}]))
    page = interactive_map.build(str(world))["html"]
    assert page.count("</script>") == 2 and "innerHTML" not in page
    assert _data(page)["places"][0]["dossier"]["s"][0]["f"] == [[evil, evil]]


def test_every_fixture_dossier_travels_and_the_handout_carries_none(tmp_path, monkeypatch):
    """Against a saved world: one reading serves every dossier, and a
    campaign's player handout, built on the same page, stays names only."""
    from tests.professionalization_world import build_professionalization_world
    from world import gazetteer, player_handout
    world = build_professionalization_world(tmp_path)
    (world / "projection_sources").mkdir(exist_ok=True)
    Image.new("RGB", (192, 96), "tan").save(world / "projection_sources" / "01_relief.png")
    result = interactive_map.build(str(world))
    rows = [row for row in _data(result["html"])["places"] if row["group"] != "hotspots"]
    assert rows and result["dossiers"] == len(rows) and result["dossiers_left_out"] == 0
    for row in rows:
        single = gazetteer.build_gazetteer_entry(str(world), row["id"])
        assert row["dossier"] == interactive_map._dossier(single, {r["id"] for r in rows}), row["id"]
    handout = player_handout.build(str(world))["html"]
    assert '"dossier"' not in handout and "Story material" not in handout
