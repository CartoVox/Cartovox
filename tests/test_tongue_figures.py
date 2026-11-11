"""A tongue's pictures and explanations: a script for flavour, the family
tree of tongues, how one name was built, and a daughter's cognate phrasebook."""
from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

from world import names
from world import name_explainer as nx
from world import phrasebook as pb
from world import sound_changes as sc
from world import tongue_script as ts
from world import tongue_tree as tt
from world import tongues as tg

OLD_VARIC = {"id": "old-varic", "name": "Old Varic", "flavours": {"latin": 2, "greek": 1}}
LOW_VARIC = {"id": "low-varic", "name": "Low Varic", "parent": "old-varic",
             "changes": "p > f; a > e / _#; s > z / V_V"}
STRAKISH = {"id": "strakish", "name": "Strakish", "flavours": {"norse": 2},
            "sounds": {"consonants": "k t str sh r l v n", "vowels": "a e i o ei",
                       "syllables": "CV CVC"}}


def test_each_sound_has_one_sign_and_a_word_reads_back():
    spec = tg.build_family(tg.normalise_tongue(STRAKISH))
    signs = ts.alphabet(spec, "tongue:strakish")
    units = [row["unit"] for row in signs]
    assert units[:8] == ["k", "t", "str", "sh", "r", "l", "v", "n"] and "ei" in units
    shapes = [frozenset(row["strokes"]) if not row["vowel"] else frozenset(row["marks"]) for row in signs]
    assert len(set(shapes)) == len(shapes)
    # The same tongue draws the same script every time.
    assert ts.alphabet(spec, "tongue:strakish") == signs
    written = ts.spell_out("Strakeish tal", signs)
    assert [row["unit"] if row else " " for row in written] == ["str", "a", "k", "ei", "sh", " ", "t", "a", "l"]


def test_the_sheet_is_svg_in_the_readers_language_and_writes_letters_it_lacks():
    svg = ts.sheet_svg(names.FAMILIES["vahlen"], "vahlen", "Vahlen", ["Vahlen", "Qoph"], "de")
    root = ET.fromstring(svg)
    assert root.tag.endswith("svg")
    text = " ".join(node.text or "" for node in root.iter() if node.tag.endswith("text"))
    assert "Die Schrift des Vahlen" in text and "Darin geschrieben" in text
    # A q the family's roots never use still gets a sign, so the name is whole.
    assert "q" in [row["unit"] for row in ts.alphabet(names.FAMILIES["vahlen"], "vahlen", ["Qoph"])]


def test_a_daughter_writes_in_its_parents_hand():
    specs = tg.family_specs_for([OLD_VARIC, LOW_VARIC])
    assert ts.script_key("tongue:low-varic", specs) == "tongue:old-varic"
    assert ts.script_key("vahlen", specs) == "vahlen"


def test_the_tree_holds_parents_daughters_and_contact():
    named = {"tongues": {"vahlen": {"label": "Vahlen", "loans": ["tongue:low-varic"]},
                         "tongue:low-varic": {"label": "Low Varic", "loans": []}}}
    specs = tg.family_specs_for([OLD_VARIC, LOW_VARIC])
    data = tt.tree(named, specs)
    nodes = {row["id"]: row for row in data["nodes"]}
    assert nodes["tongue:old-varic"]["spoken"] is False and nodes["tongue:old-varic"]["label"] == "Old Varic"
    assert nodes["tongue:low-varic"]["depth"] == 1
    assert {"from": "tongue:old-varic", "to": "tongue:low-varic", "kind": "descent"} in data["edges"]
    assert {"from": "tongue:low-varic", "to": "vahlen", "kind": "contact"} in data["edges"]
    svg = tt.tree_svg(data, focus="tongue:low-varic", code="fr")
    root = ET.fromstring(svg)
    text = [node.text for node in root.iter() if node.tag.endswith("text")]
    assert "La famille des langues" in text and "pas parlée ici" in text and "Low Varic" in text


def test_a_name_says_its_roots_its_dialect_and_the_changes_that_made_it():
    specs = tg.family_specs_for([OLD_VARIC, LOW_VARIC])
    daughter = specs["tongue:low-varic"]
    changed = next(m for m in daughter["stems"] if m.get("was"))
    other = next(m for m in daughter["stems"] if not m.get("was"))
    record = {"lang": "tongue:low-varic", "name": "Port " + changed["form"].title() + other["form"],
              "stem": changed["form"].title() + other["form"],
              "roots": [{"form": changed["form"].title(), "meaning": "first"},
                        {"form": other["form"].title(), "meaning": "second"}]}
    steps = [str(step) for step in nx.explain(record, daughter, specs,
                                              {"hearth": "Ostara", "loan_from": "vahlen"})]
    assert steps[0] == "In Low Varic, as it is spoken around Ostara."
    assert steps[1] == "That dialect borrows words from Vahlen."
    made = nx.changes_made(changed["was"], daughter["changes"], list(sc.DEFAULT_VOWELS))
    assert made and steps[2] == (f"{changed['form'].title()} “first” is Old Varic’s {changed['was']}, "
                                 f"changed by {'; '.join(made)}.")
    assert steps[3] == f"{other['form'].title()} “second” is a root of Low Varic."
    assert steps[4].startswith("Put together: ") and steps[-1] == f"On the map: {record['name']}."
    # A name the author chose is theirs; nothing is explained.
    assert nx.explain(dict(record, renamed=True), daughter, specs) == []


def test_the_nearest_hearth_of_the_tongue_is_the_dialect():
    rows = [{"hearth_id": "C1", "family": "vahlen", "loan_from": None},
            {"hearth_id": "C2", "family": "vahlen", "loan_from": "shen"},
            {"hearth_id": "C3", "family": "shen", "loan_from": None}]
    spots = {"C1": (0.0, 0.0), "C2": (10.0, 10.0), "C3": (9.0, 9.0)}
    near = nx.dialect_near(rows, spots, "vahlen", 9.5, 9.5, lambda a, b, c, d: abs(a - c) + abs(b - d))
    assert near == {"hearth_id": "C2", "loan_from": "shen"}


def test_a_daughters_phrasebook_is_cognate_with_its_parents():
    specs = tg.family_specs_for([OLD_VARIC, LOW_VARIC])
    parent = pb.words(specs["tongue:old-varic"], "tongue:old-varic", specs)
    child = pb.words(specs["tongue:low-varic"], "tongue:low-varic", specs)
    rules = specs["tongue:low-varic"]["changes"]
    cognate = [idea for idea, row in child.items() if not row["root"] and not parent[idea]["root"]
               and row["word"] == sc.apply(parent[idea]["word"], rules)]
    assert len(cognate) >= 10
    spelled = [row["word"] for row in child.values()]
    assert len(spelled) == len(set(spelled))


def test_the_figure_route_draws_a_spoken_tongue_and_refuses_others(tmp_path: Path):
    from studio_routes.world_manuscript_reads import get_tongue_figure
    (tmp_path / "world_summary.json").write_text(json.dumps({"names": {"tongues": {
        "vahlen": {"label": "Vahlen", "hearth_names": ["Ostara"], "loans": []}}}}))
    script = get_tongue_figure("w", str(tmp_path), {"tongue": ["vahlen"], "kind": ["script"],
                                                     "lang": ["pl"]}, {})
    assert script.content_type.startswith("image/svg+xml")
    assert "Pismo języka Vahlen" in script.body.decode("utf-8")
    tree = get_tongue_figure("w", str(tmp_path), {"tongue": ["vahlen"], "kind": ["tree"]}, {})
    assert b"The family of tongues" in tree.body
    missing = get_tongue_figure("w", str(tmp_path), {"tongue": ["shen"], "kind": ["script"]}, {})
    assert missing.status == 404
    wrong = get_tongue_figure("w", str(tmp_path), {"tongue": ["vahlen"], "kind": ["map"]}, {})
    assert wrong.status == 400
