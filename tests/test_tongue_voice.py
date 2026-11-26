"""Hearing a name: a tongue's pronunciation planned as sounds
(world/tongue_voice.py) and synthesised on the device (web/tongue-voice.js)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from node_helpers import run_commonjs
from world import names
from world import tongue_voice as tv
from world import tongues as tg

MODULE = Path(__file__).resolve().parents[1] / "web" / "tongue-voice.js"
STRAKISH = {"id": "strakish", "name": "Strakish", "flavours": {"norse": 2},
            "sounds": {"consonants": "k t str sh r l v n", "vowels": "a e i o ei ö", "syllables": "CV CVC",
                       "stress": "final"}}


def test_a_name_is_said_as_the_gazetteer_writes_it_and_the_same_every_time():
    spec = names.FAMILIES["vahlen"]
    said = tv.plan("Thingewald", spec, "vahlen")
    assert said == tv.plan("Thingewald", spec, "vahlen")
    # The IPA is the dossier's own reading of the name.
    assert said["ipa"] == names.pronounce("Thingewald", spec["stress"])[1]
    assert [s["p"] for s in said["segments"]] == ["θ", "ɪ", "ŋ", "ɛ", "w", "ɑ", "l", "d"]
    # The stressed syllable is longer, louder and higher than the others.
    vowels = [s for s in said["segments"] if s["kind"] == "vowel"]
    first, second = vowels[0], vowels[1]
    assert first["stress"] and not second["stress"]
    assert first["ms"] > second["ms"] and first["gain"] > second["gain"] and first["f0"] > second["f0"]
    assert said["duration_ms"] == round(sum(s["ms"] for s in said["segments"]))


def test_the_tongue_s_own_letters_and_stress_rule_lead():
    spec = tg.build_family(tg.normalise_tongue(STRAKISH))
    said = tv.plan("Strökeilan", spec, "tongue:strakish")
    assert said["stress"] == "final" and said["words"][0]["stressed"] == 2
    phones = [s["p"] for s in said["segments"]]
    # str is three sounds; ö is a front rounded vowel; ei glides.
    assert phones == ["s", "t", "r", "ø", "k", "eɪ", "l", "ɑ", "n"]
    glide = next(s for s in said["segments"] if s["p"] == "eɪ")
    assert glide["f"] == list(tv.VOWELS["e"]) and glide["to"] == list(tv.VOWELS["ɪ"])
    # Every tongue has its own voice, seeded by its key.
    assert tv.voice_of("tongue:strakish") == tv.voice_of("tongue:strakish")
    assert tv.voice_of("tongue:strakish") != tv.voice_of("vahlen")


def test_a_line_pauses_between_words_and_at_its_marks_and_a_question_rises():
    spec = names.FAMILIES["vahlen"]
    line = tv.plan("Fosel lebi, ostara dun?", spec, "vahlen")
    pauses = [s for s in line["segments"] if s["kind"] == "pause"]
    assert [p["ms"] for p in pauses] == [tv.PAUSE_WORD_MS, tv.PAUSE_COMMA_MS, tv.PAUSE_WORD_MS]
    assert len(line["words"]) == 4 and line["segments"][-1]["kind"] != "pause"
    last = [s for s in line["segments"] if s["kind"] == "vowel"][-1]
    statement = [s for s in tv.plan("Fosel lebi, ostara dun.", spec, "vahlen")["segments"]
                 if s["kind"] == "vowel"][-1]
    assert last["f0"] > statement["f0"]


def test_a_written_pronunciation_is_said_as_written():
    said = tv.plan("Kingdom of Vahl", None, None, ipa="/ˈvɑ.lɛn/")
    assert said["ipa"] == "/ˈvɑ.lɛn/" and said["words"][0]["stressed"] == 0
    assert [s["p"] for s in said["segments"]] == ["v", "ɑ", "l", "ɛ", "n"]


def test_empty_and_overlong_lines_are_refused():
    with pytest.raises(ValueError):
        tv.plan("   ")
    with pytest.raises(ValueError):
        tv.plan("123 !!")
    with pytest.raises(ValueError):
        tv.plan("a" * (tv.MAX_CHARS + 1))


def test_the_route_finds_the_tongue_by_key_label_or_realm(tmp_path: Path):
    from studio_routes.world_manuscript_reads import get_tongue_voice
    (tmp_path / "world_summary.json").write_text(json.dumps({"names": {
        "tongues": {"vahlen": {"label": "Vahlen"}}, "realms": {"R1": "Ostmark"},
        "languages": {"R1": "vahlen"}}}))
    by_label = get_tongue_voice("w", str(tmp_path), {"text": ["Ostara"], "tongue": ["vahlen"]}, {})
    assert by_label.status == 200 and by_label.body["tongue"] == "vahlen" and by_label.body["label"] == "Vahlen"
    by_realm = get_tongue_voice("w", str(tmp_path), {"text": ["Ostara"], "realm": ["Ostmark"]}, {})
    assert by_realm.body["tongue"] == "vahlen" and by_realm.body["segments"] == by_label.body["segments"]
    plain = get_tongue_voice("w", str(tmp_path), {"text": ["Ostara"], "tongue": ["Nowhere"]}, {})
    assert plain.status == 200 and plain.body["tongue"] is None and plain.body["stress"] == "penultimate"
    empty = get_tongue_voice("w", str(tmp_path), {"text": [""]}, {})
    assert empty.status == 400 and empty.body["error"]


def test_the_synthesiser_says_the_plan_with_vowels_louder_than_hisses():
    plan = tv.plan("asa afa", names.FAMILIES["vahlen"], "vahlen")
    out = run_commonjs(MODULE, f'''
      const plan = {json.dumps(plan)};
      const a = api.render(plan), b = api.render(plan);
      const rms = (from, to) => {{ let s = 0; for (let i = from; i < to; i++) s += a[i] * a[i]; return Math.sqrt(s / (to - from)); }};
      const rate = api.SAMPLE_RATE, frames = plan.segments.map(s => Math.max(1, Math.round(s.ms / api.FRAME_MS)) * api.FRAME_MS);
      const at = []; let t = 0; for (const ms of frames) {{ at.push([t, t + ms]); t += ms; }}
      const level = i => rms(Math.round(at[i][0] * rate / 1000), Math.round(at[i][1] * rate / 1000));
      let peak = 0; for (const x of a) peak = Math.max(peak, Math.abs(x));
      return {{ length: a.length, same: a.every((x, i) => x === b[i]), peak,
               vowel: level(0), s: level(1), f: level(5), finite: a.every(Number.isFinite),
               button: api.buttonHtml({{ text: 'Ostara', tongue: 'vahlen', ipa: '/ɔs/' }}),
               none: api.buttonHtml({{ text: '' }}) }};
    ''')
    assert out["finite"] and out["same"] and 0.8 < out["peak"] <= 0.86
    assert out["length"] >= round(plan["duration_ms"] * 22.05) - 200
    assert out["vowel"] > out["s"] > out["f"] > 0
    assert 'data-tongue-voice="Ostara"' in out["button"] and 'data-tongue-voice-tongue="vahlen"' in out["button"]
    assert 'data-tongue-voice-ipa="/ɔs/"' in out["button"] and out["none"] == ""
