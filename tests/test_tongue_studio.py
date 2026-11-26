"""A tongue's studio: its script as an installable font, signs the author
redraws, a grammar declined over its own roots, and roots traced through
the family's sound changes (world/tongue_font.py, world/tongue_studio.py)."""
from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from world import names
from world import tongue_font as tf
from world import tongue_script as ts
from world import tongue_studio as st
from world import tongues as tg


def _world(tmp_path: Path, tongues=None, brief=None) -> str:
    spoken = tongues or {"khorash": {"label": "Khorash", "hearth_names": ["Karak"], "loans": []}}
    (tmp_path / "world_summary.json").write_text(json.dumps({"names": {"tongues": spoken}}))
    if brief is not None:
        (tmp_path / "world_brief.json").write_text(json.dumps(brief))
    return str(tmp_path)


def test_the_font_answers_every_letter_and_types_each_digraph_as_one_sign():
    from fontTools.ttLib import TTFont
    spec = names.FAMILIES["khorash"]
    raw = tf.build_font(spec, "khorash", "Khorash")
    info = tf.check_font(raw)
    consonants, vowels = ts.sounds_of(spec)
    units = consonants + vowels
    single = [u for u in units if len(u) == 1]
    digraphs = [u for u in units if len(u) > 1]
    # Every one-letter sound and every Latin letter, in both cases.
    for letter in set(single) | set(tf.LATIN):
        assert letter in info["characters"] and letter.upper() in info["characters"]
    assert all(ch in info["characters"] for ch in " .,;:!?'-0123456789")
    # Every sound of two letters is a ligature of its letters.
    assert digraphs and set(digraphs) <= set(info["ligatures"])
    assert info["ligatures"]["kh"] == "k_h"
    font = TTFont(io.BytesIO(raw))
    features = {row.FeatureTag for row in font["GSUB"].table.FeatureList.FeatureRecord}
    assert {"liga", "ccmp"} <= features
    # Metrics: 1000 units, 800 up and 200 down, installable, no kerning.
    assert font["head"].unitsPerEm == 1000
    assert (font["hhea"].ascent, font["hhea"].descent) == (800, -200)
    assert font["OS/2"].fsType == 0 and font["OS/2"].usWeightClass == 400
    assert "kern" not in font and "GPOS" not in font
    assert all(font["hmtx"][name][0] > 0 for name in font.getGlyphOrder())
    assert font["OS/2"].usWinAscent >= max(font["glyf"][n].yMax for n in font.getGlyphOrder()
                                           if font["glyf"][n].numberOfContours)
    name = font["name"]
    assert name.getDebugName(1) == "Khorash Script" and name.getDebugName(2) == "Regular"
    assert "owns this font" in name.getDebugName(13)
    assert name.getDebugName(6) == "KhorashScript-Regular"


def test_the_weights_name_themselves_and_the_sample_has_ink():
    from fontTools.ttLib import TTFont
    spec = names.FAMILIES["aeloria"]
    light, bold = (TTFont(io.BytesIO(tf.build_font(spec, "aeloria", "Aeloria", w))) for w in ("light", "bold"))
    assert light["OS/2"].usWeightClass == 300 and bold["OS/2"].usWeightClass == 700
    assert light["name"].getDebugName(16) == "Aeloria Script" and light["name"].getDebugName(17) == "Light"
    assert bold["head"].macStyle & 1
    # A heavier pen leaves a wider sign.
    assert bold["hmtx"]["l"][0] > light["hmtx"]["l"][0]
    image = tf.sample_png(tf.build_font(spec, "aeloria", "Aeloria"), "Lirenellen 42")
    assert image.convert("L").getextrema()[0] < 100
    with pytest.raises(ValueError):
        tf.build_font(spec, "aeloria", "Aeloria", "heavy")


def test_a_redrawn_sign_round_trips_into_the_sheet_the_lettering_and_the_font(tmp_path: Path):
    world = _world(tmp_path)
    strokes = [{"points": [[0, 0], [12, 16]]}, {"points": [[2, 14], [6, 2], [10, 14]], "curve": True},
               {"points": [[6, 8]]}, {"points": "junk"}]
    before = tf.world_font(world, "khorash")[0]
    saved = st.set_glyph(world, "khorash", "k", strokes)
    assert saved == {"unit": "k", "script": "khorash", "edited": True}
    kept = st.load(world)["scripts"]["khorash"]["glyphs"]["k"]
    assert kept == [{"points": [[0.0, 0.0], [12.0, 16.0]], "curve": False, "closed": False},
                    {"points": [[2.0, 14.0], [6.0, 2.0], [10.0, 14.0]], "curve": True, "closed": False},
                    {"points": [[6.0, 8.0]], "curve": False, "closed": False}]
    # The studio, the sheet and the map's lettering draw the author's sign.
    view = st.studio(world, "khorash")
    sign = next(row for row in view["signs"] if row["unit"] == "k")
    assert sign["edited"] and sign["strokes"] == kept
    assert sign["d"] == "M0 0L12 16M2 14Q6 2 10 14M6 8L6 8"
    assert "M0 0L12 16M2 14Q6 2 10 14" in ts.figure(world, "khorash", "script")
    _names, specs, _meta = ts._world_tongue(world, "khorash")
    hand, _written = ts.map_writing(specs["khorash"], "khorash", ["Karak"])
    assert hand["signs"]["k"]["d"] == sign["d"]
    # The font's k is the new drawing; the other signs are as they were.
    from fontTools.ttLib import TTFont
    old, new = TTFont(io.BytesIO(before)), TTFont(io.BytesIO(tf.world_font(world, "khorash")[0]))
    assert list(old["glyf"]["k"].coordinates) != list(new["glyf"]["k"].coordinates)
    assert list(old["glyf"]["r"].coordinates) == list(new["glyf"]["r"].coordinates)
    # Forgetting it brings the generated sign back.
    assert st.set_glyph(world, "khorash", "k", [])["edited"] is False
    assert "khorash" not in st.load(world)["scripts"]
    with pytest.raises(ValueError):
        st.set_glyph(world, "khorash", "ʘ", strokes)
    with pytest.raises(KeyError):
        st.set_glyph(world, "nobody", "k", strokes)


def test_strokes_are_bounded_and_the_generated_sign_opens_as_strokes():
    cleaned = ts.clean_strokes([{"points": [[99, -99], [float("nan"), 1], [3, 4]], "curve": True}] * 20)
    assert len(cleaned) == ts.MAX_STROKES
    assert cleaned[0] == {"points": [[14.0, -2.0], [3.0, 4.0]], "curve": False, "closed": False}
    spec = names.FAMILIES["aeloria"]
    style = ts.hand("aeloria")
    for row in ts.alphabet(spec, "aeloria"):
        strokes = ts.editable(row, style)
        assert strokes and all(stroke["points"] for stroke in strokes)


def test_affix_rules_choose_by_the_word_and_join_with_sound_changes():
    boundary, _notes = tg.sound_changes.parse("a > e / _i")
    assert st.inflect("tala", "-n / V#, -en")["form"] == "talan"
    assert st.inflect("karak", "-n / V#, -en")["form"] == "karaken"
    assert st.inflect("sulat", "<um>")["form"] == "sumulat"
    assert st.inflect("arak", "<um>")["form"] == "umarak"
    assert st.inflect("tala", "ka- -an")["form"] == "katalaan"
    assert st.inflect("tala", "=mena")["form"] == "mena"
    assert st.inflect("tala", "0")["form"] == "tala"
    assert st.inflect("tala", "")["form"] == "tala"
    joined = st.inflect("tala", "-i", boundary=boundary)
    assert joined["form"] == "talei" and joined["steps"] == ["tala + -i → talai", "talai → talei (a > e / _i)"]
    assert st.inflect("tala", "-n / #k, -s")["form"] == "talas"
    assert st.inflect("tala", "~bad")["readable"] is False


def test_tables_decline_and_conjugate_the_tongue_s_own_roots():
    spec = names.FAMILIES["khorash"]
    grammar = {
        "nouns": {"cases": ["Nom", "Acc"], "numbers": ["Sg", "Pl"], "classes": [
            {"name": "Vowel", "when": "V#", "cells": [["0", "-r"], ["-m", "-rem"]]},
            {"name": "Rest", "when": "", "cells": [["0", "-ar"], ["-um", "-arum"]]}]},
        "verbs": {"tenses": ["Now", "Then"], "persons": ["I", "You"], "numbers": ["Sg", "Pl"],
                  "classes": [{"name": "All", "when": "", "cells": [[["-o", "-om"], ["-a", "-at"]],
                                                                    [["e- -o", "e- -om"], ["e- -a", "e- -at"]]]}]},
        "affixes": [{"name": "Plural", "rule": "-r / V#, -ar"}, {"name": "Broken", "rule": "%%"}],
        "boundary": "",
    }
    made = st.tables(spec, grammar, "karak", "tolo")
    assert made["noun_class"] == 1
    assert [[cell["form"] for cell in row] for row in made["declension"]] == [["karak", "karakar"],
                                                                             ["karakum", "karakarum"]]
    assert made["conjugation"][1][1][1]["form"] == "etoloat"
    assert st.tables(spec, grammar, "tala")["declension"][1][1]["form"] == "talarem"
    assert [row["form"] for row in made["affixes"]] == ["karakar", "karak"]
    assert made["unread"] == ["Broken: %%"]
    roots = {row["form"] for row in st.roots(spec)}
    assert set(made["class_members"][0]) | set(made["class_members"][1]) <= roots
    # A grammar is kept in the shape its labels give it.
    clean = st.clean_grammar({**grammar, "nouns": {**grammar["nouns"], "cases": ["Nom", "Acc", "Gen"]}})
    assert len(clean["nouns"]["classes"][0]["cells"]) == 3 and clean["nouns"]["classes"][0]["cells"][2] == ["", ""]


def test_a_suggested_grammar_is_spelled_in_the_tongue_s_sounds_and_the_same_every_time():
    spec = names.FAMILIES["aeloria"]
    first = st.suggest(spec, "aeloria")
    assert first == st.suggest(spec, "aeloria")
    assert first["nouns"]["classes"][0]["when"] == "V#"
    made = st.tables(spec, first)
    assert all(cell["readable"] for row in made["declension"] for cell in row)
    assert not made["unread"]


def test_a_root_is_derived_down_the_family_rule_by_rule(tmp_path: Path):
    rules, _notes = tg.sound_changes.parse("k > ch / _i\na > o / _#")
    word, steps = st.derive("kina", rules)
    assert word == "chino" and steps == [{"rule": "k > ch / _i", "from": "kina", "to": "china"},
                                         {"rule": "a > o / _#", "from": "china", "to": "chino"}]
    brief = {"naming": {"tongues": [
        {"id": "old", "name": "Old Speech", "flavours": {"latin": 1}},
        {"id": "young", "name": "Young Speech", "parent": "old", "changes": "a > o\nr > l"}]}}
    world = _world(tmp_path, {"tongue:young": {"label": "Young Speech"}, "tongue:old": {"label": "Old Speech"}},
                   brief)
    specs = tg.specs_from_brief(brief)
    changed = next(m for m in specs["tongue:young"]["stems"] if m.get("was"))
    family = st.etymology(specs, {}, "tongue:young", changed["form"])
    assert family["proto"] == changed["was"]
    old, young = family["nodes"]
    assert (old["id"], old["form"]) == ("tongue:old", changed["was"])
    assert young["form"] == changed["form"] and young["steps"] and young["focus"]
    # An imagined daughter derives from the tongue the author is looking at.
    st.change(world, "tongue:young", {"action": "daughters", "daughters": [{"name": "Late Young", "rules": "o > u"}]})
    view = st.studio(world, "tongue:young", noun=changed["form"])
    imagined = [node for node in view["etymology"]["nodes"] if node["imagined"]]
    assert imagined[0]["label"] == "Late Young"
    assert imagined[0]["form"] == changed["form"].replace("o", "u")


def test_the_studio_saves_a_grammar_and_the_world_bible_reads_it(tmp_path: Path):
    world = _world(tmp_path)
    view = st.studio(world, "khorash")
    assert view["grammar_saved"] is False and view["tables"]["declension"]
    grammar = view["grammar"]
    grammar["affixes"].append({"name": "Many", "rule": "-ash"})
    preview = st.change(world, "khorash", {"action": "preview", "grammar": grammar})
    assert preview["tables"]["affixes"][-1]["form"].endswith("ash")
    assert st.bible_text(world, "khorash") == ""
    saved = st.change(world, "khorash", {"action": "grammar", "grammar": grammar})
    assert saved["grammar_saved"] is True and saved["grammar"]["affixes"][-1]["name"] == "Many"
    text = st.bible_text(world, "khorash")
    assert "Grammar" in text and "Many (-ash)" in text
    forgot = st.change(world, "khorash", {"action": "grammar", "grammar": None})
    assert forgot["grammar_saved"] is False
    with pytest.raises(ValueError):
        st.change(world, "khorash", {"action": "explode"})


def test_the_routes_answer_the_studio_the_font_and_a_change(tmp_path: Path):
    from studio_routes.world_manuscript_reads import get_tongue_font, get_tongue_studio
    from studio_routes.world_mutations import patch_tongue_studio
    world = _world(tmp_path)
    studio = get_tongue_studio("w", world, {"tongue": ["khorash"], "lang": ["en"]}, {})
    assert studio.status == 200 and studio.body["script"] == "khorash"
    assert get_tongue_studio("w", world, {"tongue": ["nobody"]}, {}).status == 404
    font = get_tongue_font("w", world, {"tongue": ["khorash"], "weight": ["bold"]}, {})
    assert font.content_type == "font/ttf" and font.body[:4] == b"\x00\x01\x00\x00"
    assert get_tongue_font("w", world, {"tongue": ["khorash"], "weight": ["heavy"]}, {}).status == 400
    changed = patch_tongue_studio("w", world, {"tongue": "khorash", "action": "glyph", "unit": "r",
                                               "strokes": [{"points": [[0, 0], [12, 0]]}]}, {})
    assert changed.status == 200 and changed.body["glyph"]["edited"] is True


def test_add_to_your_fonts_keeps_one_font_per_name(tmp_path: Path):
    from world import author_fonts
    (tmp_path / "w").mkdir()
    world = _world(tmp_path / "w")
    store = str(tmp_path / "store")
    first = tf.add_to_your_fonts(world, "khorash", base=store)
    assert first["font"]["name"] == "Khorash Script" and first["font"]["embeddable_pdf"] is True
    again = tf.add_to_your_fonts(world, "khorash", base=store)
    assert [row["name"] for row in again["fonts"]] == ["Khorash Script"]
    assert author_fonts.font_bytes(again["font"]["spec"], base=store)[1] == "font/ttf"
