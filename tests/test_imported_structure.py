"""An imported project's provinces and religions become the world's own (D-1).

Provinces are seated at the author's own towns and keep their names; religions
replace the faith questions with the faiths the file records, marked as the
author's. Both come from the import recipe, so a world without one is untouched.
"""
import json

from tests.test_provinces import divide, world
from world import imported_structure, provinces


BROOK = {"name": "Barony of Brackwater", "seat": "Brack", "realm": "Westmark", "source": "azgaar"}
COLE = {"name": "Colemarch", "seat": "Cole", "realm": "Westmark", "source": "azgaar"}


def test_a_realm_holding_the_authors_seats_is_divided_among_exactly_them():
    geometry, raster = divide(imported=[BROOK, COLE])
    rows = geometry["provinces"]
    # The capital always seats a province; the author's two towns seat the rest.
    assert [row["seat_id"] for row in rows] == ["C1", "t1", "t2"]
    names = {row["seat"]: row for row in rows}
    assert names["Brack"]["name"] == names["Brack"]["imported_name"] == "Barony of Brackwater"
    assert names["Cole"]["name"] == "Colemarch" and names["Cole"]["source"] == "azgaar"
    # The capital's province was not named in the file, so it keeps its generated name.
    assert "imported_name" not in names["Aldhaven"]
    realm = world()[0]
    assert (raster[realm == 0] >= 0).all() and set(raster[realm == 0].ravel()) == {0, 1, 2}


def test_without_an_import_the_division_is_the_one_it_always_was():
    plain, plain_raster = divide()
    empty, empty_raster = divide(imported=[])
    assert json.dumps(plain, sort_keys=True) == json.dumps(empty, sort_keys=True)
    assert (plain_raster == empty_raster).all()


def test_a_seat_the_world_does_not_have_is_not_guessed():
    geometry, _raster = divide(imported=[{"name": "Nowhere Shire", "seat": "Atlantis"}])
    assert all("imported_name" not in row for row in geometry["provinces"])


def test_an_authors_rename_still_wins_over_the_imported_name():
    geometry, _raster = divide(imported=[BROOK])
    lore = {"realms": world()[3]["realms"], "provinces": geometry["provinces"]}
    brook = next(row for row in geometry["provinces"] if row["seat"] == "Brack")
    rows = {row["id"]: row for row in provinces.apply(lore, {"edits": {}})}
    assert rows[brook["id"]]["name"] == "Barony of Brackwater" and rows[brook["id"]]["authored"]
    rows = {row["id"]: row for row in provinces.apply(
        lore, {"edits": {brook["id"]: {"name": "The Wetlands"}}})}
    assert rows[brook["id"]]["name"] == "The Wetlands"


def _recipe(tmp_path, **drawn):
    (tmp_path / "terrain_import_recipe.json").write_text(json.dumps(
        {"drawn_canvas": {"source": "azgaar", **drawn}}))


def test_religions_replace_the_faith_questions_with_the_authors_faiths(tmp_path):
    _recipe(tmp_path, religions=[
        {"name": "Church of the Tide", "type": "Organized", "form": "Monotheism",
         "deity": "Maren", "culture": "Angshire", "realms": ["Westmark", "Lost Realm"],
         "held": {"Westmark": 1.0}, "lon": -60.0, "lat": 10.0},
        {"name": "Old Ways", "type": "Folk", "form": "Shamanism", "deity": None,
         "realms": [], "held": {}}])
    lore = {"realms": world()[3]["realms"],
            "religions": [{"id": "religion_1", "name": "Faith question for Westmark"}]}
    assert imported_structure.apply_religions(lore, str(tmp_path)) == 2
    tide, old = lore["religions"]
    assert tide["followers"] == ["Westmark"]              # an unknown realm is left out
    assert tide["follower_realm_ids"] == ["realm_a"]
    assert tide["canon_status"] == "author_canon" and tide["source"] == "azgaar"
    assert tide["field_status"]["name"] == "author" and tide["centre"] == {"lat": 10.0, "lon": -60.0}
    assert tide["deity"] == "Maren" and old["deity"] is None and old["followers"] == []


def test_a_world_without_an_imported_project_keeps_its_lore(tmp_path):
    lore = {"religions": [{"name": "Faith question"}]}
    assert imported_structure.apply_religions(lore, str(tmp_path)) == 0
    assert lore == {"religions": [{"name": "Faith question"}]}
    assert imported_structure.provinces(str(tmp_path)) == []


def test_the_codex_presents_imported_faiths_as_the_authors(tmp_path):
    from world.codex import _write_religions
    _write_religions(str(tmp_path), "Ardenne", [
        {"name": "Church of the Tide", "kind": "Organized", "deity": "Maren",
         "followers": ["Westmark"], "canon_status": "author_canon"}])
    page = (tmp_path / "Religions.md").read_text()
    assert page.startswith("# Religions\n")
    assert "Nothing on this page asserts" not in page
    assert "- **Deity**: Maren" in page and "- **Followed in**: Westmark" in page
