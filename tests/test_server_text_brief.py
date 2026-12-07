"""The Create brief's reading and messages follow the interface language.

What the reading says back about a description -- each suggestion's
reading, an echo or a clash, what CartoVox does not model, the writing help
-- and what the brief itself asks the author to settle are written in
world/brief.py as ``Text`` (world/ui_text.py). The English is what it always
was; /api/brief/reading carries each sentence's message beside it, and the
Create panel says it in the reader's language. The words the author wrote
stay theirs: quoted, never translated.
"""
import ast
import csv
import json
from pathlib import Path

from studio_routes.create import post_brief_reading
from world import brief as B
from world.ui_text import Joined, Text, english, error_body, keys, say, sidecars

ROOT = Path(__file__).resolve().parents[1]
MODULES = ("world/brief.py", "world/thesis_ledger.py")


def catalog():
    with (ROOT / "tools/localisation/messages.tsv").open(encoding="utf-8", newline="") as source:
        return {row[0] for row in csv.reader(source, delimiter="\t") if row}


def literal_keys(path):
    found = set()
    for node in ast.walk(ast.parse((ROOT / path).read_text(encoding="utf-8"))):
        if (isinstance(node, ast.Call) and getattr(node.func, "id", None) == "Text"
                and node.args and isinstance(node.args[0], ast.Constant)):
            assert isinstance(node.args[0].value, str), (path, node.lineno)
            found.add(node.args[0].value)
    return found


def test_every_literal_message_is_in_the_catalog():
    known = catalog()
    for path in MODULES:
        missing = sorted(literal_keys(path) - known)
        assert not missing, (path, missing)
    # The reading's tables: every suggestion's reading is a message.
    labels = ([row[3] for row in B.THESIS_CUES] + [row[2] for row in B.THESIS_PLANET_CUES]
              + [row[2] for row in B.THESIS_SETTING_CUES]
              + [row[1] for row in B.THESIS_INVERSE.values()]
              + [row[1] for row in B.THESIS_UNSUPPORTED] + list(B.THESIS_ADVICE.values()))
    assert all(isinstance(label, Text) for label in labels)
    assert {label.key for label in labels} <= known


def test_the_words_messages_name_are_catalog_words():
    """Field names, sections and menu words are said through Text(word)."""
    known = catalog()
    words = set(B.BRIEF_SECTIONS.values()) | {"No oceans", "Inland seas only"}
    for field in B.BRIEF_SCHEMA:
        if field.kind in ("version", "dismissals"):
            continue
        words.add(field.label)
        if field.kind == "enum" and field.path != "topology.archetype":
            words |= {label for _value, label in field.options}
    assert not sorted(words - known)


def _walk(value, found):
    if isinstance(value, dict):
        said = value.get("i18n") if isinstance(value.get("i18n"), dict) else {}
        for name, message in said.items():
            if isinstance(message, list):
                for item, part in zip(value[name], message):
                    if part is not None:
                        assert english(part) == item, (name, item)
                        found.append(item)
            else:
                assert english(message) == value[name], (name, value[name])
                found.append(value[name])
        if isinstance(value.get("note_i18n"), dict):
            assert english(value["note_i18n"]) == value["note"]
        for name, item in value.items():
            if name != "i18n":
                _walk(item, found)
    elif isinstance(value, list):
        for item in value:
            _walk(item, found)


BODIES = [
    {"thesis": ""},
    {"thesis": "blorp zindle quaxx."},
    {"thesis": "A cold world of permafrost and tundra, few deserts, a warm world, two moons, "
               "a ringed planet and seven kingdoms. No inland sea, twin continents.",
     "brief": {"climate": {"temperature": "warm", "seasonality": "extreme"},
               "must_have": ["vast deserts"], "naming": {"max_syllables": 9},
               "civilisation": {"density": "none", "realms": "authored"}},
     "touched": ["brief-temperature"]},
    {"thesis": "An axial tilt of 120 degrees and a retrograde spin. Three zones of continents, "
               "two of them cold, one beyond reach, each with its own landscapes.",
     "settings": {"n_plates": 12}},
    {"thesis": "Ancient mountains rise on a volcanic arc. Few rivers, many river systems.",
     "brief": {"topology": {"land_fraction": [0.9, 0.1]}, "wild": 1}},
]


def test_the_reading_route_carries_a_message_for_every_sentence():
    known = catalog()
    for body in BODIES:
        response = post_brief_reading(body)
        assert response.status == 200
        sent = json.loads(json.dumps(response.body))
        found = []
        _walk(sent, found)
        assert keys(sent) <= known, sorted(keys(sent) - known)
        if body["thesis"]:
            assert found, body
            # The writing help and the channel note are said; so is every
            # reading of a phrase from the vocabulary tables.
            assert sent["i18n"]["note"]["key"] == "For exact counts, use Must have, Prefer or Avoid."
    clash = json.loads(json.dumps(post_brief_reading(BODIES[2]).body))
    warm = next(echo for echo in clash["echoes"] if echo["evidence"] == "warm")
    assert warm["i18n"]["note"]["values"]["said"] == "warm"
    assert warm["i18n"]["note"]["values"]["label"] == {"key": "a warm world", "values": {}}
    assert any(row.get("i18n", {}).get("message") for row in clash["messages"])
    assert clash["i18n"]["unsupported"][0]["key"].startswith("Create shapes one dominant moon")


def test_author_words_stay_as_written():
    reading = B.read_thesis("A cold world of permafrost.")
    cue = next(cue for cue in reading["cues"] if cue["field"] == "climate.temperature")
    assert isinstance(cue["label"], Text) and cue["label"] == "a cold world"
    assert type(cue["evidence"]) is str and cue["evidence"] == "cold"
    echo = next(echo for echo in reading["echoes"] if echo["evidence"] == "permafrost")
    german = say(echo["note"], "de")
    assert german != echo["note"] and "„permafrost“" in german and "„cold“" in german


def test_brief_messages_and_the_refusal_say_themselves():
    known = catalog()
    raws = [None, "x", {"climate": {"temperature": "boiling"}}, {"must_have": [5, {"x": 1}]},
            {"wild": 1, "x": 2}, {"topology": {"land_fraction": [0.9, 0.1]}},
            {"geology": {"mountains": "flat"}, "must_have": ["high mountains"]},
            {"civilisation": {"density": "none", "realms": "authored"}}]
    for raw in raws:
        sent = json.loads(json.dumps(sidecars(B.validate_brief(raw))))
        for row in sent:
            assert english(row["i18n"]["message"]) == row["message"], row
        assert keys(sent) <= known
    refusal = B.build_refusal({"topology": {"land_fraction": [0.9, 0.1]}})
    assert isinstance(refusal, Text) and isinstance(refusal.values["errors"], Joined)
    body = error_body(refusal)
    assert english(body["i18n"]["error"]) == body["error"] == refusal
    assert keys(body) <= known
    assert say(refusal, "de").startswith("Korrigiere die Weltvorgaben vor dem Bauen: Landanteil")


def test_the_create_panel_says_the_reading_in_the_readers_language(tmp_path):
    """world-brief.js and brief-ledger.js say the sidecars; Apply keeps the English."""
    import pytest
    from tests.test_world_brief_module import NODE, _run
    if not NODE:
        pytest.skip("node is required to exercise browser modules")
    reading = tmp_path / "reading.json"
    reading.write_text(json.dumps(post_brief_reading(BODIES[2]).body), encoding="utf-8")
    language = (ROOT / "web/interface-language.js").as_posix()
    ledger = (ROOT / "web/brief-ledger.js").as_posix()
    catalogue = (ROOT / "web/locales/de.json").as_posix()
    result = _run(f"""
      const api=require({json.dumps(language)});
      const read=path=>JSON.parse(require('fs').readFileSync(path,'utf8'));
      const de=read({json.dumps(catalogue)}).messages;
      globalThis.__atlasInterfaceLanguage={{t:(key,values)=>api.message(de,key,values),language:()=>'de'}};
      const Ledger=require({json.dumps(ledger)});
      controls['brief-thesis-reading']=node('brief-thesis-reading');
      controls['brief-messages']=node('brief-messages');
      const reading=read({json.dumps(reading.as_posix())});
      const state={{activePreset:'balanced',activeBrief:{{thesis:'x'}} }};
      const controller=worldBrief.create({{document,state,
        escapeHtml:value=>String(value).replace(/</g,'&lt;').replace(/>/g,'&gt;'),
        fetch:async()=>({{ok:true,json:async()=>JSON.parse(JSON.stringify(reading))}})}});
      controller.init();
      (async()=>{{
        await controller.readThesis();
        const panel=controls['brief-thesis-reading'].innerHTML;
        const messages=controls['brief-messages'].innerHTML;
        const ledger=Ledger.markup(reading.ledger,{{open:true}});
        controller.dispose();
        process.stdout.write(JSON.stringify({{panel,messages,ledger}}));
      }})();
    """)
    panel = result["panel"]
    assert "eine kalte Welt" in panel, "a suggestion's reading is said"
    assert "„warm“ verlangt: eine warme Welt" in panel, "an echo is said, the quoted words stay"
    assert "Create formt einen vorherrschenden Mond." in panel
    assert "Für genaue Zahlen nutze Muss vorhanden sein, Bevorzugen oder Vermeiden." in panel
    assert "Create shapes one dominant moon" not in panel
    assert "Reiche und Siedlungen: Keine Völker baut überhaupt keine Reiche" in result["messages"]
    assert 'data-message="Realms & settlements: No peoples' in result["messages"]
    assert "eine kalte Welt" in result["ledger"] and "Create formt einen vorherrschenden Mond" in result["ledger"]
