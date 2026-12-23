"""Family trees out to GEDCOM and back, and the web of relations as files."""
import json
import xml.etree.ElementTree as ET

from world import gedcom, relations_graph
from world.manuscript.characters import create_character, list_characters


def family(tmp_path):
    folder = str(tmp_path)
    create_character(folder, "Aldric Vane", {"house": "Vane", "pronouns": "he/him", "born": "312 of the Crown",
                                             "spouses": "Mira Vane"})
    create_character(folder, "Mira Vane", {"house": "Vane", "pronouns": "she/her", "born": "315",
                                           "birthplace": "Harrowgate"})
    create_character(folder, "Tamsin Vane", {"parents": "Aldric Vane, Mira Vane", "died": "360"})
    create_character(folder, "Odo", {"parents": "Tamsin Vane, Garrow the Smith"})
    return folder


def test_a_family_exports_as_gedcom_with_houses_dates_and_families(tmp_path):
    text = gedcom.export(family(tmp_path), "Gardroy")
    assert text.startswith("0 HEAD") and text.rstrip().endswith("0 TRLR")
    assert "2 VERS 5.5.1" in text and "1 CHAR UTF-8" in text
    assert "1 NAME Aldric /Vane/" in text and "1 SEX M" in text and "1 SEX F" in text
    assert "2 DATE (312 of the Crown)" in text and "2 DATE 315" in text
    # Garrow has no page, but is in the tree as a name.
    assert "1 NAME Garrow the Smith //" in text and "no page of their own" in text
    assert text.count(" FAM\n") == 2
    people, fams = gedcom.parse(text)
    assert len(people) == 5 and len(fams) == 2
    parents_of_tamsin = next(f for f in fams.values() if len(f["children"]) == 1
                             and people[f["children"][0]]["given"] == "Tamsin")
    assert {people[p]["given"] for p in parents_of_tamsin["partners"]} == {"Aldric", "Mira"}
    # A birthplace travels as the birth's place.
    assert "2 PLAC Harrowgate" in text
    assert next(p for p in people.values() if p["given"] == "Mira")["birthplace"] == "Harrowgate"


def test_a_worlds_own_family_file_finds_every_page_again(tmp_path):
    """Odo's page is called Odo; his house comes from his mother. Reading the
    file back into the same world used to make a second page, Odo Vane."""
    folder = family(tmp_path)
    create_character(folder, "Mary", {"house": "Vane", "parents": "Aldric Vane", "died": "12 MAR 1099"})
    text = gedcom.export(folder)
    assert "1 NAME Odo /Vane/" in text and "2 _CVX_NAME Odo" in text
    assert "_CVX_NAME Aldric" not in text
    # A date a genealogy program reads stays a date, not a phrase in brackets.
    assert "2 DATE 12 MAR 1099" in text
    assert [row["name"] for row in gedcom.plan(folder, text)["create"]] == ["Garrow the Smith"]


def test_import_makes_missing_pages_and_fills_only_empty_fields(tmp_path):
    source = gedcom.export(family(tmp_path))
    other = tmp_path / "other"
    other.mkdir()
    create_character(str(other), "Mira Vane", {"born": "the year of the comet"})
    steps = gedcom.plan(str(other), source)
    assert {row["name"] for row in steps["create"]} == {"Aldric Vane", "Tamsin Vane", "Odo", "Garrow the Smith"}
    mira = next(row for row in steps["update"] if row["name"] == "Mira Vane")
    assert "born" not in mira["fill"] and mira["fill"]["house"] == "Vane"
    assert mira["fill"]["spouses"] == "Aldric Vane"
    done = gedcom.apply(str(other), source)
    assert len(done["made"]) == 4 and done["filled"] == ["Mira Vane"]
    pages = {row["name"]: row["fields"] for row in list_characters(str(other))}
    assert pages["Mira Vane"]["born"] == "the year of the comet"
    assert pages["Mira Vane"]["pronouns"] == "she/her"
    assert pages["Tamsin Vane"]["parents"] == "Aldric Vane, Mira Vane"
    assert pages["Aldric Vane"]["born"] == "312 of the Crown"
    assert pages["Mira Vane"]["birthplace"] == "Harrowgate"
    # A second import has nothing left to do.
    again = gedcom.plan(str(other), source)
    assert not again["create"] and not again["update"]


def test_a_file_that_is_not_gedcom_is_refused(tmp_path):
    import pytest
    with pytest.raises(ValueError):
        gedcom.plan(str(tmp_path), "hello, world")


def test_the_web_exports_as_canvas_graphml_and_svg():
    g = {"nodes": [{"id": "realms:a", "name": "Westmark", "group": "realm", "kind_label": "Realm", "entry": True},
                   {"id": "named:Odo", "name": "Odo & Co", "group": "character", "kind_label": "Named, no page",
                    "entry": False}],
         "edges": [{"from": "realms:a", "to": "named:Odo", "kind": "family", "label": "parent of",
                    "colour": "", "directed": True}]}
    canvas = relations_graph.json_canvas(g)
    assert [card["text"].split("\n")[0] for card in canvas["nodes"]] == ["[[Westmark]]", "**Odo & Co**"]
    assert canvas["edges"][0]["toEnd"] == "arrow"
    assert {canvas["edges"][0]["fromNode"], canvas["edges"][0]["toNode"]} == {card["id"] for card in canvas["nodes"]}
    json.dumps(canvas)
    root = ET.fromstring(relations_graph.graphml(g))
    ns = {"g": "http://graphml.graphdrawing.org/xmlns"}
    assert len(root.findall(".//g:node", ns)) == 2 and len(root.findall(".//g:edge", ns)) == 1
    drawing = ET.fromstring(relations_graph.svg(g))
    assert drawing.tag.endswith("svg")
    assert relations_graph.layout(g) == relations_graph.layout(g)


def test_standard_events_and_family_specific_pedigrees_round_trip(tmp_path, monkeypatch):
    from world import family as model
    world = family(tmp_path)
    graph = model.world_graph(world)
    for parent in ("Aldric Vane", "Mira Vane"):
        graph["relations"][model.edge_key("parent", parent, "Tamsin Vane")] = {"status": "fostered"}
    pair = model.edge_key("spouse", "Mira Vane", "Aldric Vane")
    graph["relations"][pair] = {"status": "divorced"}
    monkeypatch.setattr(model, "world_graph", lambda *args: graph)
    people, families = gedcom.parse(gedcom.export(world))
    child = next(p for p in people.values() if p["given"] == "Tamsin")
    assert child["pedigrees"] == {child["famc"][0]: "foster"}
    assert families[child["famc"][0]]["events"] == ["MARR", "DIV"]
    graph["relations"][pair]["status"] = "betrothed"
    assert "1 ENGA Y" in gedcom.export(world)
    # A child's link to its second family does not change its first family's pedigree.
    adopted, _ = gedcom.parse("0 @I1@ INDI\n1 FAMC @F1@\n2 PEDI birth\n1 FAMC @F2@\n2 PEDI adopted")
    assert adopted["@I1@"]["pedigrees"] == {"@F1@": "birth", "@F2@": "adopted"}
