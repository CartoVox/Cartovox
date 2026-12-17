"""New inspirations are selectable, fictional, and do not rename old defaults."""
from dataclasses import asdict, replace
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import numpy as np
import pytest

from world import names, tongues
from world.brief import FAMILY_COUNT_OPTIONS, brief_overrides, normalize_brief, validate_brief
from world.config import CONFIG, load_saved_config
from world.naming import build_name_registry, _culture_alternative_records
from world.naming_styles import STYLES
from world.nation_brief import normalise as normalise_nations
from world.sphere import Grid

ROOT = Path(__file__).resolve().parents[1]
KINDS = ("world", "continent", "city", "realm", "range", "river", "sea", "gulf",
         "bay", "strait", "forest", "desert", "lake", "bog", "marsh", "swamp")


def forge(cfg=CONFIG, seed=1741, realms=()):
    grid = Grid(24, 12, 6100)
    civ = SimpleNamespace(cradles=[{"row": 5, "col": col, "nation_realm_id": f"r{i+1}"}
                                  for i, col in enumerate((0, 4, 8, 12, 16, 20))], secondary=[], towns=[])
    return names.NameForge(grid, cfg, civ, seed, nation_brief={"realms": list(realms)})


LEGACY = json.loads((ROOT / "tests/fixtures/naming-style-legacy-parity.json").read_text())


# Re-taken 2026-12-12 at 4dc5b8f33 (compound meanings read naturally): across
# the eight cases only etymology text moved (10 city, 8 realm, 1 world gloss,
# e.g. "cold north of the high-throned" -> "high-throned cold north"); every
# name and family is byte-identical to the snapshot before it.
@pytest.mark.parametrize("case", LEGACY["cases"], ids=lambda row: f"{row['seed']}-custom{row['custom']}")
def test_full_default_name_world_matches_prechange_snapshot_exactly(case):
    specs = tongues.family_specs_for([{"id": "legacy-custom", "name": "Legacy Custom",
                "flavours": {"japanese": 1, "latin": 1}}]) if case["custom"] else {}
    with names.installed_tongues(specs):
        generated = forge(seed=case["seed"])
        result = generated.name_world({}, SimpleNamespace(rivers=[]))
        # Epoch 187 adds representation metadata even with no measured lakes.
        # Check it explicitly; the original snapshot still pins every name,
        # family and meaning byte for byte.
        assert result.pop("lake_id_scheme") == "native-cell-anchors-1"
        assert hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest() == case["sha256"]
        assert [language.key for language in generated.hearth_lang] == case["families"]


def test_catalogue_expands_but_default_pool_does_not():
    assert names.LEGACY_FAMILY_ORDER == ("vahlen", "aeloria", "qadir", "shen", "motu", "khorash")
    assert names.default_family_order() == list(names.LEGACY_FAMILY_ORDER)
    assert names.family_order() == list(names.LEGACY_FAMILY_ORDER) + list(STYLES)
    assert [value for value, _label in FAMILY_COUNT_OPTIONS] == list(range(1, 12))
    assert normalize_brief({"naming": {"family_count": [11, 11]}})["naming"]["family_count"] == [6, 6]
    for row in names.family_catalog()[-5:]:
        assert row["optional"] and row["meaning_scope"] == "invented" and not row["custom"]
        assert "not genuine translations" in row["description"]
        assert row["sound_description"]


def test_explicit_eleven_family_pool_preserves_range_and_introduces_every_family():
    allowed = list(names.FAMILY_ORDER)
    brief = normalize_brief({"naming": {"allowed_families": allowed,
                 "family_count": [11, 11], "family_relation": "varied_world"}})
    assert brief["naming"]["family_count"] == [11, 11]
    _archetype, overrides = brief_overrides(brief)
    assert overrides["name_family_min"] == overrides["name_family_max"] == 11
    cfg, _migration = load_saved_config(asdict(replace(CONFIG, **overrides)))
    assert cfg.name_family_min == cfg.name_family_max == 11
    grid = Grid(24, 12, 6100)
    civ = SimpleNamespace(cradles=[{"row": 5, "col": col} for col in range(0, 22, 2)],
                          secondary=[], towns=[])
    generated = names.NameForge(grid, replace(CONFIG, **overrides), civ, 1741)
    assert {language.key for language in generated.hearth_lang} == set(allowed)
    assert len(generated.hearth_lang) == 11


def test_authored_tongues_do_not_raise_the_supported_count_above_eleven():
    brief = normalize_brief({"naming": {"allowed_families": list(names.FAMILY_ORDER) + ["tongue:extra"],
        "tongues": [{"id": "extra", "name": "Extra", "flavours": {"malay": 1}}], "family_count": [12, 12]}})
    assert brief["naming"]["family_count"] == [11, 11]


def test_explicit_pool_does_not_overwrite_requested_range_when_it_later_expands():
    brief = normalize_brief({"naming": {"allowed_families": ["motu"], "family_count": [2, 4]}})
    assert brief["naming"]["family_count"] == [2, 4]
    brief["naming"]["allowed_families"] = ["motu", "shen"]
    revised = normalize_brief(json.loads(json.dumps(brief)))
    assert revised["naming"]["family_count"] == [2, 4]
    _archetype, overrides = brief_overrides(revised)
    generated = forge(replace(CONFIG, **overrides))
    assert generated.language_intent["effective_range"] == [2, 2]
    assert {language.key for language in generated.hearth_lang} == {"motu", "shen"}


@pytest.mark.parametrize("key", STYLES)
def test_new_lexicon_has_coherent_unique_roots_and_names_every_feature_kind(key):
    spec = names.FAMILIES[key]
    roots = [root for bank in ("prefixes", "stems", "suffixes") for root in spec[bank]]
    assert len({root["form"] for root in roots}) == len(roots)
    assert all(root["meaning_scope"] == "invented" and root["meaning"] and root["tags"] for root in roots)
    language = names.Language(key, 123)
    for kind in KINDS:
        record = language.compose(np.random.default_rng(names._stable_hash((key, kind))), kind)
        assert record["lang"] == key and record["meaning_scope"] == "invented"
        assert record["say"] and record["ipa"] and record["roots"]
        assert not names._is_ugly(record["stem"], spec), record
        primary = names.PRIMARY_DOMAINS[kind]
        root_forms = {root["form"].lower() for root in record["roots"]}
        assert any(root["form"] in root_forms and set(root["tags"]) & set(primary) for root in roots), record


@pytest.mark.parametrize("key", STYLES)
def test_explicit_brief_choice_survives_json_and_drives_whole_world_names_and_alternatives(key, tmp_path):
    raw = {"naming": {"allowed_families": [key], "family_relation": "one_family"}}
    brief = normalize_brief(raw)
    assert not any(row["level"] == "error" for row in validate_brief(brief))
    assert normalize_brief(json.loads(json.dumps(brief))) == brief
    _archetype, overrides = brief_overrides(brief)
    generated = forge(replace(CONFIG, **overrides))
    result = generated.name_world({}, SimpleNamespace(rivers=[]))
    assert set(result["languages"].values()) == {key}
    assert result["tongues"][key]["meaning_scope"] == "invented"
    assert result["tongues"][key]["sound_description"]
    registry = build_name_registry(result, 1741)
    cities = [row for row in registry["records"] if row["type"] == "cities"]
    assert cities and all(row["language"] == key and row["meaning_scope"] == "invented" for row in cities)
    assert all(row["alternatives"] for row in cities)
    assert all(alt["language"] == key and alt["meaning_scope"] == "invented"
               for row in cities for alt in row["alternatives"])
    culture_alternatives = _culture_alternative_records("cultures:C1", key, 1741, [])
    assert culture_alternatives and all(row["language"] == key and row["meaning_scope"] == "invented"
                                        for row in culture_alternatives)
    (tmp_path / "world_summary.json").write_text(json.dumps({"names": result}))
    assert json.loads((tmp_path / "world_summary.json").read_text())["names"] == result


@pytest.mark.parametrize("key", STYLES)
@pytest.mark.parametrize("mode", ("prefer", "lock"))
def test_realm_request_opts_into_style_without_false_exclusion_warning(key, mode):
    roster = normalise_nations({"realms": [{"id": "r1", "name": "Requested Realm",
                    "language_family": key, "language_family_mode": mode}]})
    assert roster["realms"][0]["language_family"] == key
    generated = forge(replace(CONFIG, name_family_relation="one_family"), realms=roster["realms"])
    assert generated.hearth_lang[0].key == key
    assert not any(row["code"] == "realm_lock_overrides_world_brief"
                   for row in generated.language_intent["warnings"])


@pytest.mark.parametrize("mode", ("prefer", "lock"))
def test_range_accounts_for_explicit_realm_expansion_before_clamping(mode):
    grid = Grid(24, 12, 6100)
    civ = SimpleNamespace(cradles=[{"row": 5, "col": col, "nation_realm_id": f"r{i+1}"}
                                  for i, col in enumerate(range(0, 21, 3))], secondary=[], towns=[])
    cfg = replace(CONFIG, name_family_min=7, name_family_max=7, name_family_relation="varied_world")
    generated = names.NameForge(grid, cfg, civ, 1741, nation_brief={"realms": [
        {"id": "r1", "language_family": "thai", "language_family_mode": mode}]})
    assert {language.key for language in generated.hearth_lang} == set(names.LEGACY_FAMILY_ORDER) | {"thai"}
    assert generated.language_intent["effective_range"] == [7, 7]


def test_forbidden_optional_styles_and_empty_legacy_pool_are_honest():
    brief = {"naming": {"forbidden_families": list(names.LEGACY_FAMILY_ORDER)}}
    assert any(row["level"] == "error" for row in validate_brief(brief))
    generated = forge(replace(CONFIG, name_forbidden_families=names.LEGACY_FAMILY_ORDER))
    assert all(language.key in names.LEGACY_FAMILY_ORDER for language in generated.hearth_lang)
    assert any(row["code"] == "empty_family_pool" for row in generated.language_intent["warnings"])
    excluded = forge(replace(CONFIG, name_allowed_families=("shen",), name_family_relation="one_family"),
                     realms=[{"id": "r1", "language_family": "thai", "language_family_mode": "prefer"}])
    assert excluded.hearth_lang[0].key == "shen"


@pytest.mark.parametrize("key", STYLES)
def test_tongue_flavour_roundtrip_blend_and_custom_sound_override(key, tmp_path):
    raw = {"id": "author-tongue", "name": "Author Tongue", "flavours": {key: 2, "japanese": 1},
           "sounds": {"consonants": "p l m n", "vowels": "a o", "syllables": "CV", "roots": [1, 2]}}
    normal = tongues.normalise_tongue(raw)
    brief = normalize_brief({"naming": {"tongues": [normal]}})
    (tmp_path / "world_brief.json").write_text(json.dumps(brief))
    specs = tongues.specs_from_world_dir(str(tmp_path))
    expected = tongues.build_family(normal)
    assert specs["tongue:author-tongue"] == expected
    first = tongues.preview(normal, seed=7, count=16)
    assert first == tongues.preview(json.loads(json.dumps(normal)), seed=7, count=16)
    assert len(first["names"]) == 16
    assert any("not genuine translations" in note for note in first["warnings"])
    with names.installed_tongues(specs):
        language = names.Language("tongue:author-tongue", 7)
        record = language.compose(np.random.default_rng(41), "continent")
        from world.tongue_sounds import split_syllables
        syllables = split_syllables(record["stem"], expected["sounds"])
        assert "".join(syllables) == record["stem"].lower()
        assert all(len(syllable) == 2 and syllable[0] in "plmn" and syllable[1] in "ao" for syllable in syllables)


def test_new_style_names_are_identical_in_fresh_interpreters_and_aliases_match_js():
    script = """import json,numpy as np; from world.names import Language; from world.naming_styles import STYLES
print(json.dumps({key: Language(key, 123).compose(np.random.default_rng(7), 'city') for key in STYLES},sort_keys=True))"""
    def run(): return subprocess.check_output([sys.executable, "-c", script], cwd=ROOT, text=True)
    assert run() == run()
    text = "Malay, Filipino/Tagalog, Thai, Simlish-like and Cthulhu-like"
    node = "const t=require('./web/tongues.js'); process.stdout.write(JSON.stringify(t.flavoursFromText(%s,%s)));" % (
        json.dumps(text), json.dumps(tongues.FLAVOUR_ALIASES))
    actual = json.loads(subprocess.check_output(["node", "-e", node], cwd=ROOT, text=True))
    assert actual == tongues.flavours_from_text(text) == {"malay": 2, "tagalog": 1, "thai": 1, "playful": 1, "eldritch": 1}


def test_new_style_words_in_a_saved_tongues_notes_keep_its_names():
    """A tongue saved without flavours reads them from its notes on every
    rebuild; the new style words must not change what it already was."""
    for notes in ("An eldritch, guttural tongue of the drowned priests", "Thai-inspired, playful and Malay"):
        raw = {"id": "deep", "name": "Deep Speech", "notes": notes}
        assert tongues.normalise_tongue(raw)["flavours"] == {}
    mixed = {"id": "mixed", "name": "Mixed", "notes": "Eldritch, Norse and Latin"}
    assert tongues.normalise_tongue(mixed)["flavours"] == {"norse": 2.0, "latin": 1.0}
    chosen = {"id": "chosen", "name": "Chosen", "notes": "Eldritch", "flavours": {"eldritch": 2}}
    assert tongues.normalise_tongue(chosen)["flavours"] == {"eldritch": 2.0}


def test_actual_tongue_controller_shows_new_choices_and_invented_preview_provenance():
    tongue = {"id": "new-style", "name": "New style", "flavours": {"malay": 2}}
    payload = {"flavours": tongues.flavour_catalog(), "aliases": tongues.FLAVOUR_ALIASES}
    preview = tongues.preview(tongue, seed=1, count=12)
    script = r"""
const api=require('./web/tongues.js'); globalThis.CSS={escape:s=>s};
const tongue=TONGUE, catalogue=CATALOGUE, preview=PREVIEW;
const host={innerHTML:''}, list={innerHTML:''}, warnings={innerHTML:''}, head={textContent:''};
const card={querySelector:s=>s==='.tongue-names'?list:s==='.tongue-warnings'?warnings:head};
const document={getElementById:id=>id==='brief-tongues'?host:null,
  querySelector:s=>s.endsWith('.tongue-names')?list:card};
const errors=[]; let requested=null;
const controller=api.create({document,state:{activeBrief:{naming:{tongues:[tongue]}}},
  escapeHtml:v=>String(v).replace(/&/g,'&amp;').replace(/"/g,'&quot;').replace(/</g,'&lt;'),
  logError:(...args)=>errors.push(args),fetch:async(url,options)=>{
    if(url.endsWith('/preview')){requested=JSON.parse(options.body);return {ok:true,json:async()=>preview};}
    return {ok:true,json:async()=>catalogue};
  }});
(async()=>{await controller.load(); await new Promise(resolve=>setTimeout(resolve,550));
  const output={html:host.innerHTML,names:list.innerHTML,warnings:warnings.innerHTML,requested,errors};
  controller.destroy();process.stdout.write(JSON.stringify(output));})();
""".replace("TONGUE", json.dumps(tongue)).replace("CATALOGUE", json.dumps(payload)).replace("PREVIEW", json.dumps(preview))
    result = json.loads(subprocess.check_output(["node", "-e", script], cwd=ROOT, text=True))
    assert result["errors"] == []
    for key in STYLES:
        assert f'data-tongue-flavour="{key}"' in result["html"]
    assert "Invented meaning:" in result["names"]
    assert "not genuine translations" in result["warnings"]
    assert result["requested"]["tongue"]["flavours"] == {"malay": 2}


def test_family_rules_uses_legacy_and_authored_automatic_pool_and_explicit_optional_choices():
    rows = names.family_catalog() + [{"id": "tongue:author", "label": "Author", "custom": True}]
    script = """const R=require('./web/family-rules.js');const rows=ROWS,old=OLD;
const fake={options:rows.map(r=>({value:r.id,textContent:r.label,dataset:{optional:r.optional?'true':undefined,tongue:r.custom?'1':undefined}})),selectedOptions:[]};
console.log(JSON.stringify({automatic:R.summary(rows,[],[]),empty:R.summary(rows,[],old.concat(['tongue:author'])),
 all:R.summary(rows,rows.map(r=>r.id),[]),conflict:R.summary(rows,['thai'],['thai']),
 read:R.selectFields({getElementById:()=>fake},'a','f').read(),html:R.markup(rows,[],[])}));""".replace("ROWS", json.dumps(rows)).replace("OLD", json.dumps(list(names.LEGACY_FAMILY_ORDER)))
    result = json.loads(subprocess.check_output(["node", "-e", script], cwd=ROOT, text=True))
    assert result["automatic"]["pool"] == list(names.LEGACY_FAMILY_ORDER) + ["tongue:author"]
    assert "Classic families and your tongues" in result["automatic"]["text"]
    assert not result["empty"]["ok"] and result["empty"]["pool"] == []
    assert not result["conflict"]["ok"] and result["conflict"]["pool"] == []
    assert result["all"]["pool"] == [row["id"] for row in rows]
    assert [row["id"] for row in result["read"]["families"] if row.get("optional")] == list(STYLES)
    assert result["html"].count(">choose Allowed to use<") == 5


def test_saved_lexicon_controller_preserves_optional_catalogue_flags():
    script = """const L=require('./web/lexicon.js'),R=require('./web/family-rules.js');
const slot={innerHTML:'',handlers:{},addEventListener:(event,fn)=>slot.handlers[event]=fn};
const target={innerHTML:'',querySelector:s=>s==='[data-lexicon-family-rules]'?slot:null};
const controller=L.create({state:{activeWorldId:'saved'},host:()=>target,FamilyRules:R});
controller.adopt({families:[],rules:{available:true,catalog:ROWS,allowed:[],forbidden:[]}});
controller.render();const before=slot.innerHTML;
slot.handlers.click({preventDefault(){},target:{closest:()=>({dataset:{familyRule:'thai',rule:'allowed'}})}});
console.log(JSON.stringify({before,after:slot.innerHTML,chosen:controller.state().rules.allowed}));
""".replace("ROWS", json.dumps(names.family_catalog()))
    result = json.loads(subprocess.check_output(["node", "-e", script], cwd=ROOT, text=True))
    assert "Classic families (automatic)." in result["before"]
    assert result["before"].count(">choose Allowed to use<") == 5
    assert "Names only in Thai-inspired." in result["after"]
    assert result["chosen"] == ["thai"]


def test_storm_naming_default_stays_classic_and_saved_optional_language_is_respected(tmp_path):
    from world.weather_events import StormNamer
    default = StormNamer(str(tmp_path), 7)
    try:
        assert [language.key for language in default._languages] == list(names.LEGACY_FAMILY_ORDER)
    finally:
        default.close()
    (tmp_path / "world_summary.json").write_text(json.dumps({"names": {"languages": {"C1": "thai"}}}))
    selected = StormNamer(str(tmp_path), 7)
    try:
        assert [language.key for language in selected._languages] == ["thai"]
    finally:
        selected.close()


def test_saved_naming_route_rejects_empty_implicit_pool_and_accepts_explicit_new_style(tmp_path, monkeypatch):
    from studio_routes.jobs import post_naming_families
    monkeypatch.setattr("world.stage_checkpoint.names_price", lambda *args, **kwargs: {"label": "names"})
    (tmp_path / "world_config.json").write_text(json.dumps(asdict(CONFIG)))
    refused = post_naming_families("saved", str(tmp_path), {
        "allowed": [], "forbidden": list(names.LEGACY_FAMILY_ORDER), "preview": True}, None)
    assert refused.status == 400
    accepted = post_naming_families("saved", str(tmp_path), {
        "allowed": ["thai"], "forbidden": list(names.LEGACY_FAMILY_ORDER), "preview": True}, None)
    assert accepted.status == 200
    assert accepted.body["wanted"]["allowed"] == ["thai"]
