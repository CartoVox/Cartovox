"""The World panel's findings and the World facts tables speak the interface language.

"What this world means" (world/world_meaning.py) and the World facts panel
(world/world_facts.py) are written in Python: each sentence, heading,
column label, note and interface word in a row is a ``Text`` whose English
is what it always was, and the routes send its message beside it
(world/ui_text.py ``sidecars``) for the client's ``sayAll()``. Author names
and numbers stay values. A message the catalogue lacks would stay English,
so every key these modules can send must be a catalogue message.
"""
import ast
import csv
import json
from pathlib import Path

import pytest

from professionalization_world import build_professionalization_world
from studio_routes.world_read import dispatch_world_read_route
from test_world_facts import _hydrology
from test_world_meaning import _save, _world
from world import world_facts, world_meaning
from world.ui_text import Text, english, keys, sidecars

ROOT = Path(__file__).resolve().parents[1]
WORLD_ID = "world_professionalization"
MODULES = ("world/world_meaning.py", "world/world_facts.py")
#: world_meaning's tables of whole sentences, one per way the sentence goes.
SENTENCE_TABLES = ("_GROWING_SHORT", "_GROWING_LONG", "_BORDER_THROUGH")


def catalog():
    with (ROOT / "tools/localisation/messages.tsv").open(encoding="utf-8", newline="") as source:
        return {row[0] for row in csv.reader(source, delimiter="\t") if row}


def literal_keys(path):
    """Every ``Text("literal", ...)`` key in a module, the two keys of each
    ``_of(plain, with_the, ...)`` phrase, and its sentence tables."""
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) in ("Text", "_of"):
            literal = [arg.value for arg in node.args[:1 if node.func.id == "Text" else 2]
                       if isinstance(arg, ast.Constant) and isinstance(arg.value, str)]
            found.update(literal)
        if isinstance(node, ast.Assign) and any(getattr(target, "id", "") in SENTENCE_TABLES
                                                for target in node.targets):
            found |= {item.value for item in ast.walk(node.value)
                      if isinstance(item, ast.Constant) and isinstance(item.value, str) and "{" in item.value}
    return found


def checked(tree, known):
    """Assert every sidecar in a JSON tree says its field's English with
    catalogue messages; return how many fields carried one."""
    count = 0
    if isinstance(tree, dict):
        sidecar = tree.get("i18n") or {}
        for field, said in sidecar.items():
            value = tree[field]
            if isinstance(value, list):
                assert len(said) == len(value), field
                for part, message in zip(value, said):
                    if message is not None:
                        assert english(message) == part, (field, part)
                        count += 1
            else:
                assert english(said) == value, (field, value)
                count += 1
        assert keys(sidecar) <= known, sorted(keys(sidecar) - known)
        count += sum(checked(item, known) for name, item in tree.items() if name != "i18n")
    elif isinstance(tree, list):
        count += sum(checked(item, known) for item in tree)
    return count


def _route(root, name):
    return dispatch_world_read_route(f"/api/worlds/{WORLD_ID}/{name}", query={}, worlds_root=str(root))


def test_every_message_the_world_panel_writes_is_a_catalogue_message():
    known = catalog()
    for path in MODULES:
        found = literal_keys(path)
        assert len(found) > 20, path
        assert not found - known, sorted(found - known)


def test_the_facts_route_sends_every_heading_label_and_word_with_its_message(tmp_path):
    world = build_professionalization_world(tmp_path)
    _hydrology(world)
    response = _route(tmp_path, "facts")
    assert response.status == 200
    payload = json.loads(json.dumps(response.body))
    assert checked(payload, catalog()) > 150
    sections = {section["key"]: section for section in payload["sections"]}
    tables = {table["key"]: table for section in payload["sections"] for table in section["tables"]}
    assert sections["land"]["i18n"]["label"]["key"] == "Land"
    rivers = tables["rivers"]
    assert rivers["i18n"]["title"]["key"] == "Rivers" and rivers["i18n"]["note"]["key"].startswith("Each river")
    assert [column["i18n"]["label"]["key"] for column in rivers["columns"]][:2] == ["River", "Length"]
    river = rivers["rows"][0]
    # The author's name is not a message; the words around it are.
    assert river["name"] == "The Meridian" and "name" not in river.get("i18n", {})
    assert river["i18n"]["ends"] == {"key": "The sea", "values": {}}
    assert river["i18n"]["focus"] == {"key": "Mouth of the {river}", "values": {"river": "Meridian"}}
    basin = tables["basins"]["rows"][0]
    assert basin["i18n"]["name"] == {"key": "Basin of the {name}", "values": {"name": "Meridian"}}
    assert tables["lakes"]["rows"][0]["i18n"]["kind"]["key"] == "Open lake"
    # A note measured in the author's units keeps its measure token as a value.
    note = tables["ranges"]["i18n"]["note"]
    assert note["values"] == {"height": "{{length-m:1800}}"}
    # The Peoples notes are a list of sentences, each with its message.
    assert all(message["key"] for message in sections["peoples"]["i18n"]["notes"])
    # Python readers (exports, tests) still read plain English.
    raw = world_facts.world_facts(str(world))
    raw_rivers = next(table for section in raw["sections"] for table in section["tables"]
                      if table["key"] == "rivers")
    assert raw_rivers["rows"][0]["ends"] == "The sea" and "i18n" not in raw_rivers["rows"][0]


def test_the_meaning_route_sends_each_finding_with_its_messages(tmp_path):
    # The findings' own small world, saved in a Library world's folder.
    world = build_professionalization_world(tmp_path)
    _save(str(world), *_world())
    response = _route(tmp_path, "meaning")
    assert response.status == 200
    payload = json.loads(json.dumps(response.body))
    findings = payload["findings"]
    assert findings
    assert checked(payload, catalog()) >= 3 * len(findings)
    for finding in findings:
        assert {"title", "sentence"} <= set(finding["i18n"])
        assert finding["map"]["i18n"]["label"]["key"]


@pytest.mark.parametrize("options", [{}, {"dry_west": False}, {"cold": True},
                                     {"mountain_border": False}, {"cold": True, "dry_west": False}])
def test_every_finding_says_itself_whatever_the_world(options):
    fields, summary, regions = _world(**options)
    result = json.loads(json.dumps(sidecars(world_meaning.measure_world(fields, summary, regions))))
    assert result["findings"]
    assert checked(result, catalog()) >= 3 * len(result["findings"])


def _old_join(words):
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " or " + words[-1]


def test_one_message_per_way_a_sentence_goes_says_the_old_english():
    """Each variant reads exactly as the sentence the finders spliced."""
    for present, (whole, part) in world_meaning._BORDER_THROUGH.items():
        values = {"first": "Ardh", "second": "Belt", "length": "1,250"}
        assert Text(whole, **values) == (
            f"The border between Ardh and Belt runs about 1,250 km, all of it through {_old_join(present)}.")
        assert Text(part, percent=40, **values) == (
            f"The border between Ardh and Belt runs about 1,250 km, 40% of it through {_old_join(present)}.")
    for shortest, variants in world_meaning._GROWING_SHORT.items():
        lead = ("Ash has no viable growing season" if shortest == 0
                else "Ash has only one viable growing season of the four")
        for rest in (0, 1, 2, 5):
            old = lead + (f"; {rest} other {'settlement' if rest == 1 else 'settlements'} "
                          f"{'has' if rest == 1 else 'have'} one or none." if rest > 0 else ".")
            assert Text(variants[min(rest, 2)], name="Ash", count=rest) == old
    for shortest, sentence in world_meaning._GROWING_LONG.items():
        word = ("no", "one", "two", "three", "four")[shortest]
        assert Text(sentence, count=3, total=9, name="Ash") == (
            f"3 of 9 settlements can grow in all four seasons; the shortest window, {word} seasons of "
            "four, is at Ash.")


def test_a_world_without_cell_data_says_so_in_the_readers_language(tmp_path):
    world = build_professionalization_world(tmp_path)
    (world / "world_data.npz").unlink()
    for name in ("meaning", "facts"):
        response = _route(tmp_path, name)
        assert response.status == 404
        assert response.body["error"] == "This world has no saved cell data"
        assert response.body["i18n"]["error"]["key"] == "This world has no saved cell data"


def test_an_unnamed_realm_is_named_in_the_readers_language():
    stand_in = type("World", (), {"names": {"realms": {"C1": "Westreach"}}})()
    assert world_facts._World.realm_name(stand_in, 0) == "Westreach"
    unnamed = world_facts._World.realm_name(stand_in, 2)
    assert unnamed == "Realm 3" and isinstance(unnamed, Text) and unnamed.key == "Realm {number}"
    assert world_meaning._realm_name({}, 4).message() == {"key": "Realm {number}", "values": {"number": 5}}


#: The modules that name a revision with a name or a number in it.
REVISION_WRITERS = ("world/atlas_job_runners.py", "world/manager.py", "world/world_update_job_runners.py",
                    "studio_routes/world_mutations.py", "studio_routes/jobs.py")


def test_a_revision_named_with_a_number_is_said_from_its_message(tmp_path):
    from world import manifest

    world = build_professionalization_world(tmp_path)
    manifest.record_revision(str(world), kind="version_update", label=Text("Updated to {version}", version="0.9.17"))
    manifest.record_revision(str(world), kind="checkpoint", label="Before the duel")
    named, authored = manifest.load_manifest(str(world))["revisions"][-2:]
    assert named["label"] == "Updated to 0.9.17"
    assert named["i18n"]["label"] == {"key": "Updated to {version}", "values": {"version": "0.9.17"}}
    assert authored["label"] == "Before the duel" and "i18n" not in authored
    known = catalog()
    for path in REVISION_WRITERS:
        assert not literal_keys(path) - known, (path, sorted(literal_keys(path) - known))
