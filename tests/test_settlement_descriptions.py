"""A city or a town is the one thing the world measures and never describes.

It knows where Kamimachi is, why anyone settled there, what the river does in
flood, what the ground gives and what the sky does over it -- and it writes
not one word of what the place is like, because that is the author's. An
author told us so plainly: "I want to hand place my own towns and cities and
my names I already have from my own codex but want to keep the map."

So a settlement description is not a field merged into a generated entry the
way a realm's motto is. It IS the entry. These tests hold what that means:
that only what was written survives, that it is filed under an id a rename
cannot move, that it reaches the dossier and the vault page where the author
reads, and that a town nobody wrote about stays out of both.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from world.codex import _authored_settlement_block, _write_city_files
from world.gazetteer import build_gazetteer_entry
from world.lore_override import (
    SETTLEMENT_FIELDS, SETTLEMENT_PROSE_LABELS, apply_lore_overrides,
)

from test_gazetteer import build_world

NAMES = {"cities": {"C1": "Morimiya", "s3": "Ormebrenn", "t42": "Kamimachi",
                    "t9": "Nushitor"}}


def _apply(bucket, names=NAMES):
    lore = {"realms": [], "cultures": [], "religions": [], "places_of_power": []}
    return apply_lore_overrides(lore, {"settlements": bucket}, names=names)


def test_a_settlement_is_found_by_any_name_the_app_has_for_it():
    """The name registry calls it `cities:C1`, the map and the vault call it
    `C1`, and the author calls it Morimiya. All three have to arrive."""
    applied = _apply({
        "cities:t42": {"summary": "A mill town on the bend."},
        "C1": {"summary": "The delta capital."},
        "Ormebrenn": {"summary": "The upriver market."},
    })
    found = {entry["id"]: entry["name"] for entry in applied["settlements"]}
    assert found == {"t42": "Kamimachi", "C1": "Morimiya", "s3": "Ormebrenn"}


def test_only_what_was_written_survives():
    """An empty box is not a description. An entry of empty strings would put
    a heading with nothing under it on the page and in the export, and a town
    with nothing said about it would claim a page it has not earned."""
    applied = _apply({
        "t42": {"summary": "A mill town.", "trouble": "   ", "history": ""},
        "t9": {"summary": "   "},
        "C1": {},
        "s3": "not a mapping at all",
    })
    assert [entry["id"] for entry in applied["settlements"]] == ["t42"]
    assert set(applied["settlements"][0]) == {"id", "name", "summary",
                                              "field_status"}


def test_clearing_every_box_takes_the_description_back():
    """Undescribing has to be possible, and has to leave no trace -- not an
    empty entry that still earns a page."""
    applied = _apply({"t42": {"summary": "", "trouble": ""}})
    assert "settlements" not in applied


def test_a_field_nobody_offered_is_not_written():
    """The sheet offers seven fields. A payload naming anything else -- by
    accident or otherwise -- must not become part of the world's canon."""
    applied = _apply({"t42": {"summary": "A mill town.",
                              "population": "40,000",
                              "field_status": {"summary": "measured"},
                              "<script>": "no"}})
    entry = applied["settlements"][0]
    assert "population" not in entry and "<script>" not in entry
    # The author's own words are marked as theirs, whatever the payload said.
    assert entry["field_status"] == {"summary": "author"}


def test_capitals_come_before_towns_and_nine_before_ten():
    """Ids are `C1`, `s3`, `t42`, so plain string order would sort every town
    above every capital and put t10 before t9. Neither is what a reader of
    the list expects."""
    applied = _apply({key: {"summary": "x"} for key in
                      ("t42", "C1", "t9", "s3")})
    assert [entry["id"] for entry in applied["settlements"]] == [
        "C1", "s3", "t9", "t42"]


def test_the_fields_the_sheet_offers_are_the_fields_the_page_renders():
    """Two lists in two modules, one of names and one of labels. If they
    drift, a field saves and is never seen again."""
    assert [field for field, _ in SETTLEMENT_PROSE_LABELS] == list(SETTLEMENT_FIELDS)


# --------------------------------------------------------------------------
# Where the author reads it back
# --------------------------------------------------------------------------

@pytest.fixture
def world(tmp_path: Path) -> Path:
    return build_world(tmp_path)


def _describe(world: Path, settlements: list) -> None:
    path = world / "world_lore.json"
    lore = json.loads(path.read_text(encoding="utf-8"))
    lore["settlements"] = settlements
    path.write_text(json.dumps(lore), encoding="utf-8")


def test_the_dossier_leads_with_what_the_author_wrote(world: Path):
    """Nine sections of measurements is the world explaining itself. The one
    part that is the author's should not be below all of it."""
    _describe(world, [{"id": "C1", "name": "Morimiya",
                       "summary": "The delta capital.",
                       "trouble": "The weir is failing."}])
    dossier = build_gazetteer_entry(str(world), "cities:C1")
    first = dossier["sections"][0]
    assert first["id"] == "written"
    assert [row["label"] for row in first["facts"]] == ["In a phrase", "Trouble"]
    assert all(row["status"] == "authored" for row in first["facts"])

    # A settlement nobody wrote about has no such section at all, rather than
    # an empty one inviting the reader to wonder what is missing.
    other = build_gazetteer_entry(str(world), "cities:s1")
    assert [section["id"] for section in other["sections"]][0] == "place"
    assert not any(section["id"] == "written" for section in other["sections"])


def test_the_vault_page_carries_the_prose_instead_of_the_blank_invitation(
        tmp_path: Path):
    """The page has always ended "Unwritten -- this page is yours." Once it
    is written, that line is the wrong thing to say."""
    cities = tmp_path / "cities"
    cities.mkdir()
    lore = {"realms": [{"name": "Miyakoku", "capital": "Morimiya",
                        "culture_name": "The Morimi", "culture_id": "culture_1"}],
            "settlements": [{"id": "C1", "name": "Morimiya",
                             "summary": "The delta capital.",
                             "history": "Founded on the tide."}]}
    stats = {"names": {"cities": {"C1": "Morimiya", "s1": "Ormebrenn",
                                  "t1": "Kamimachi"}},
             "cradles": [{"lat": 1.0, "lon": 2.0, "kind": "delta"}],
             "secondary_centres": [{"lat": 3.0, "lon": 4.0, "kind": "market"}],
             "towns": [{"lat": 5.0, "lon": 6.0, "kind": "mill"}]}
    _write_city_files(str(cities), lore, stats, {"by_id": {}})

    capital = (cities / "Morimiya.md").read_text(encoding="utf-8")
    assert "## In a phrase\n\nThe delta capital." in capital
    assert "## History\n\nFounded on the tide." in capital
    assert "Unwritten" not in capital
    # The page still ends where it always did, so its links keep working.
    assert capital.rstrip().endswith("[[Overview]] | [[Miyakoku]] | [[Timeline]]")

    # A settlement with nothing written keeps the invitation.
    assert "Unwritten" in (cities / "Ormebrenn.md").read_text(encoding="utf-8")


def test_only_a_town_somebody_wrote_about_earns_a_page(tmp_path: Path):
    """Four hundred town stubs nobody asked for would drown the vault. A
    [[link]] to a town is made by writing about it."""
    def pages(settlements):
        cities = tmp_path / f"cities{len(settlements)}"
        cities.mkdir()
        stats = {"names": {"cities": {"t1": "Kamimachi", "t2": "Nushitor"}},
                 "cradles": [], "secondary_centres": [],
                 "towns": [{"lat": 5.0, "lon": 6.0, "kind": "mill"},
                           {"lat": 7.0, "lon": 8.0, "kind": "ford"}]}
        _write_city_files(str(cities), {"settlements": settlements}, stats,
                          {"by_id": {}})
        return sorted(path.name for path in cities.iterdir())

    assert pages([]) == []
    assert pages([{"id": "t2", "name": "Nushitor",
                   "known_for": "Its ford."}]) == ["Nushitor.md"]


def test_a_capital_seated_in_a_centre_or_a_town_has_a_capital_page(tmp_path: Path):
    """Most realms sit in a regional centre or a town. Their capitals' pages
    said "Secondary centre" or did not exist, while the realm table linked
    them as capitals."""
    cities = tmp_path / "cities"
    cities.mkdir()
    point = {"row": 1, "col": 1, "lat": 1.0, "lon": 2.0, "kind": "market"}
    stats = {"names": {"cities": {"C1": "Morimiya", "s1": "Ormebrenn", "t1": "Kamimachi", "t2": "Nushitor"}},
             "cradles": [dict(point)], "secondary_centres": [dict(point, row=2)],
             "towns": [dict(point, row=3), dict(point, row=4)]}
    lore = {"realms": [{"id": "realm_1", "name": "Miyakoku", "capital": "Morimiya"},
                       {"id": "realm_2", "name": "Ormerik", "capital": "Ormebrenn"},
                       {"id": "realm_3", "name": "Kamirik", "capital": "Kamimachi"}],
            "realm_settlements": {"realm_1": ["C1"], "realm_2": ["s1"], "realm_3": ["t1", "t2"]}}
    _write_city_files(str(cities), lore, stats, {"by_id": {}}, detailed_realm_ids={"realm_1", "realm_2"})
    assert sorted(path.name for path in cities.iterdir()) == ["Kamimachi.md", "Morimiya.md", "Ormebrenn.md"]
    centre = (cities / "Ormebrenn.md").read_text(encoding="utf-8")
    assert "**Role**: Capital of [[Ormerik]] · secondary centre" in centre
    assert centre.rstrip().endswith("[[Overview]] | [[Ormerik]] | [[Timeline]]")
    # A realm without its own page is a row of Other_Polities.
    town = (cities / "Kamimachi.md").read_text(encoding="utf-8")
    assert "**Role**: Capital of [[Other_Polities|Kamirik]] · town" in town


def test_the_library_finds_a_town_by_what_the_author_said_about_it(world: Path):
    """Indexing only what the simulation knows would mean an author who wrote
    "the weir is failing" could search their own library for "weir" and be
    told their world does not mention one."""
    from world.search_index import build_index, search

    lore = json.loads((world / "world_lore.json").read_text(encoding="utf-8"))
    capital = lore["realms"][0]["capital"]
    _describe(world, [{"id": "C1", "name": capital,
                       "known_for": "Paper. Six mills and a guild.",
                       "trouble": "The weir is failing."}])
    index = build_index(str(world.parent))

    def titles(query):
        found = search(index, query, limit=5)
        return [row["title"] for row in (found.get("results") or [])]

    assert capital in titles("weir")
    assert capital in titles("six mills")
    # Still found by its name, and not duplicated into two records by being
    # both a mapped feature and a described settlement.
    assert titles(capital).count(capital) == 1


def test_a_block_is_empty_when_there_is_nothing_to_say():
    assert _authored_settlement_block({}, "t1") == []
    assert _authored_settlement_block({"settlements": [{"id": "t2"}]}, "t1") == []
    assert _authored_settlement_block(
        {"settlements": [{"id": "t1", "summary": "   "}]}, "t1") == []
