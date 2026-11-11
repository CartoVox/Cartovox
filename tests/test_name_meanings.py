"""A name's meaning follows the name the author chose (Delta V1 tester ask).

Renaming a town kept the generated name's gloss in the codex, gazetteer and
handbooks. A suggested alternative now brings its own meaning, a name the
author writes can carry one, any meaning can be edited without renaming, and
a new name nobody has glossed says so instead of borrowing the old one."""
from __future__ import annotations

import copy
from pathlib import Path

import pytest

from studio_routes.world_mutations import dispatch_world_mutation_route
from world.lore_override import save_generated_lore, save_generated_names
from world.manifest import atomic_write_json, read_json
from world.naming import (
    MAX_MEANING_CHARS, apply_name_choices, apply_name_meanings,
    build_name_registry, choose_name, choose_names, clean_meaning,
    effective_meaning, load_name_choices, names_revision,
)

WORLD_ID = "world_meanings"


def _names():
    return {
        "world": "Test",
        "cities": {"C1": "Copper", "s1": "Birchrest"},
        "etymology": {
            "world": {"world": {"name": "Test", "gloss": "the land"}},
            "cities": {
                "C1": {"name": "Copper", "gloss": "red + hill", "exonym": "Copper",
                       "roots": [{"form": "cop", "meaning": "red"},
                                 {"form": "per", "meaning": "hill"}]},
                "s1": {"name": "Birchrest", "gloss": "birch + rest",
                       "roots": [{"form": "birch", "meaning": "birch"},
                                 {"form": "rest", "meaning": "rest"}]},
            },
        },
    }


def _registry():
    return {"records": [{
        "id": "cities:C1", "canonical": "Copper", "gloss": "red + hill",
        "alternatives": [{"name": "Emberfall", "gloss": "ember + fall"},
                         {"name": "Coldharbour", "gloss": "cold + harbour"}],
    }]}


def _world(root: Path) -> Path:
    world = root / WORLD_ID
    world.mkdir()
    atomic_write_json(str(world / "name_registry.json"), _registry())
    return world


def _city(names, key="C1"):
    return names["etymology"]["cities"][key]


# --- choosing a name --------------------------------------------------------

def test_a_chosen_alternative_brings_its_own_meaning(tmp_path):
    world = _world(tmp_path)
    entry = choose_name(str(world), "cities:C1", "Emberfall")
    assert entry["meaning"] == "ember + fall"
    names = apply_name_meanings(
        apply_name_choices(_names(), load_name_choices(str(world))),
        load_name_choices(str(world)))
    assert _city(names)["gloss"] == "ember + fall"
    # The suggestion's own meaning, not one the author wrote.
    assert _city(names)["meaning_source"] == "suggested"
    assert _city(names)["generated_gloss"] == "red + hill"
    # Writing a meaning over it makes it the author's.
    choose_name(str(world), "cities:C1", "Emberfall", meaning="where embers fall")
    entry = load_name_choices(str(world))["entities"]["cities:C1"]
    # The name it replaced is kept as the "from" of a dated rename.
    assert entry == {"selected": "Emberfall", "locked": True, "meaning": "where embers fall",
                     "replaced": "Copper"}


def test_an_own_name_without_a_meaning_is_unrecorded_not_stale(tmp_path):
    world = _world(tmp_path)
    entry = choose_name(str(world), "cities:C1", "My Haven")
    assert "meaning" not in entry
    choices = load_name_choices(str(world))
    names = apply_name_meanings(apply_name_choices(_names(), choices), choices)
    assert _city(names)["gloss"] == ""
    assert _city(names)["meaning_source"] == "unrecorded"
    # The untouched town keeps its generated meaning and gains no new keys.
    assert _city(names, "s1") == _names()["etymology"]["cities"]["s1"]


def test_an_own_name_can_carry_the_authors_meaning(tmp_path):
    world = _world(tmp_path)
    choose_name(str(world), "cities:C1", "My Haven", meaning="  a  safe\nplace ")
    choices = load_name_choices(str(world))
    assert choices["entities"]["cities:C1"]["meaning"] == "a safe place"
    names = apply_name_meanings(apply_name_choices(_names(), choices), choices)
    assert _city(names)["gloss"] == "a safe place"
    assert _city(names)["meaning_source"] == "author"


def test_a_meaning_can_change_without_renaming(tmp_path):
    world = _world(tmp_path)
    choose_name(str(world), "cities:C1", "Copper", meaning="the red hill")
    choices = load_name_choices(str(world))
    names = apply_name_meanings(apply_name_choices(_names(), choices), choices)
    assert names["cities"]["C1"] == "Copper"
    assert _city(names)["gloss"] == "the red hill"
    # Choosing the same name again keeps the meaning the author wrote.
    choose_name(str(world), "cities:C1", "Copper")
    assert load_name_choices(str(world))["entities"]["cities:C1"]["meaning"] == "the red hill"


def test_an_empty_meaning_says_none_is_recorded(tmp_path):
    world = _world(tmp_path)
    choose_name(str(world), "cities:C1", "Emberfall", meaning="")
    choices = load_name_choices(str(world))
    assert choices["entities"]["cities:C1"]["meaning"] == ""
    names = apply_name_meanings(apply_name_choices(_names(), choices), choices)
    assert _city(names)["gloss"] == ""
    assert _city(names)["meaning_source"] == "author"


def test_renaming_again_drops_the_previous_names_meaning(tmp_path):
    world = _world(tmp_path)
    choose_name(str(world), "cities:C1", "Emberfall")
    choose_name(str(world), "cities:C1", "My Haven")
    assert "meaning" not in load_name_choices(str(world))["entities"]["cities:C1"]


def test_batch_choices_follow_the_same_rules(tmp_path):
    world = _world(tmp_path)
    choose_names(str(world), [
        {"entity_id": "cities:C1", "selected": "Coldharbour"},
        {"entity_id": "cities:s1", "selected": "Birchrest", "meaning": "where birches rest"},
    ])
    entities = load_name_choices(str(world))["entities"]
    assert entities["cities:C1"]["meaning"] == "cold + harbour"
    assert entities["cities:s1"]["meaning"] == "where birches rest"


def test_meanings_are_one_line_and_bounded():
    assert clean_meaning(None) == ""
    assert clean_meaning("a\n\tb") == "a b"
    assert len(clean_meaning("x" * 500)) == MAX_MEANING_CHARS


# --- applying meanings -------------------------------------------------------

def test_apply_is_idempotent_and_reverting_restores_the_generated_gloss():
    choices = {"entities": {"cities:C1": {"selected": "Emberfall", "meaning": "ember + fall"}}}
    once = apply_name_meanings(apply_name_choices(_names(), choices), choices)
    twice = apply_name_meanings(copy.deepcopy(once), choices)
    assert twice == once
    reverted = {"entities": {"cities:C1": {"selected": "Copper"}}}
    back = apply_name_meanings(apply_name_choices(once, reverted), reverted)
    assert back["etymology"] == _names()["etymology"]


def test_a_rename_without_a_choice_record_is_unrecorded():
    # Lore-override renames change the label without a name choice.
    names = _names()
    names["cities"]["s1"] = "Birchhold"
    names["world"] = "Elsewhere"
    apply_name_meanings(names, {"entities": {}})
    assert _city(names, "s1")["meaning_source"] == "unrecorded"
    assert names["etymology"]["world"]["world"]["gloss"] == ""


def test_no_choices_leaves_names_untouched():
    names = _names()
    assert apply_name_meanings(names, None) == _names()


def test_effective_meaning_sources():
    etymology = {"name": "Copper"}
    assert effective_meaning({}, etymology, "Copper", "red") == ("red", "generated")
    assert effective_meaning({"selected": "X"}, etymology, "X", "red") == ("", "unrecorded")
    assert effective_meaning({"selected": "X", "meaning": "m"}, etymology, "X", "red") == ("m", "author")


def test_registry_records_say_whose_meaning_it_is():
    choices = {"entities": {
        "cities:C1": {"selected": "My Haven", "locked": True},
        "cities:s1": {"selected": "Birchrest", "meaning": "a resting grove"},
    }}
    named = apply_name_choices(_names(), choices)
    records = {r["id"]: r for r in build_name_registry(named, 7, choices)["records"]}
    assert records["cities:C1"]["gloss"] == ""
    assert records["cities:C1"]["meaning_source"] == "unrecorded"
    assert records["cities:C1"]["generated_gloss"] == "red + hill"
    assert records["cities:s1"]["gloss"] == "a resting grove"
    assert records["cities:s1"]["meaning_source"] == "author"
    untouched = {r["id"]: r for r in build_name_registry(_names(), 7)["records"]}
    assert untouched["cities:C1"]["gloss"] == "red + hill"
    assert untouched["cities:C1"]["meaning_source"] == "generated"


# --- the route and the saved world -----------------------------------------

def _saved_world(root: Path) -> Path:
    world = _world(root)
    raw = _names()
    lore = {"world_name": "Test",
            "story_hooks": [{"title": "Visit", "synopsis": "Visit Copper."}]}
    save_generated_names(str(world), raw)
    save_generated_lore(str(world), lore, generated_names=raw, names_used=raw)
    atomic_write_json(str(world / "world_summary.json"), {"names": raw, "lore": lore})
    atomic_write_json(str(world / "manifest.json"), {"seed": 7})
    return world


def _patch(root: Path, body):
    return dispatch_world_mutation_route(
        "PATCH", f"/api/worlds/{WORLD_ID}/names",
        body={"revision": names_revision(str(root / WORLD_ID)), **body}, worlds_root=str(root))


@pytest.fixture
def quiet_exports(monkeypatch):
    monkeypatch.setattr("world.codex.build_codex_vault", lambda *args: None)
    monkeypatch.setattr("world.handbook.build_handbooks", lambda *args: None)


def test_renaming_through_the_route_rewrites_the_saved_meaning(tmp_path, quiet_exports):
    world = _saved_world(tmp_path)
    response = _patch(tmp_path, {"entity_id": "cities:C1", "selected": "My Haven",
                                 "meaning": "a safe place"})
    assert response.status == 200, response.body
    summary = read_json(str(world / "world_summary.json"))
    assert summary["names"]["cities"]["C1"] == "My Haven"
    assert _city(summary["names"])["gloss"] == "a safe place"
    record = next(r for r in read_json(str(world / "name_registry.json"))["records"]
                  if r["id"] == "cities:C1")
    assert record["canonical"] == "My Haven"
    assert record["gloss"] == "a safe place"
    assert record["meaning_source"] == "author"

    # Renaming again without a meaning does not keep "a safe place".
    response = _patch(tmp_path, {"entity_id": "cities:C1", "selected": "Haven Two"})
    assert response.status == 200, response.body
    summary = read_json(str(world / "world_summary.json"))
    assert _city(summary["names"])["gloss"] == ""
    assert _city(summary["names"])["meaning_source"] == "unrecorded"


@pytest.mark.parametrize('suffix,change', [
    ('names', {'entity_id':'cities:C1', 'selected':'Stale name', 'meaning':'old draft'}),
    ('names', {'entity_id':'cities:C1', 'selected':'Copper', 'meaning':'stale meaning'}),
    ('names/batch', {'selections':[
        {'entity_id':'cities:s1', 'selected':'Stale town'},
        {'entity_id':'cities:C1', 'selected':'Stale capital'}]}),
])
def test_stale_name_and_batch_saves_write_nothing(tmp_path, quiet_exports, suffix, change):
    world = _saved_world(tmp_path)
    old = names_revision(str(world))
    assert _patch(tmp_path, {'entity_id':'cities:C1', 'selected':'Newer Haven',
                             'meaning':'newer meaning'}).status == 200
    before = {p.relative_to(world):p.read_bytes() for p in world.rglob('*') if p.is_file()}
    response = dispatch_world_mutation_route('PATCH', f'/api/worlds/{WORLD_ID}/{suffix}',
        body={**change, 'revision':old}, worlds_root=str(tmp_path))
    assert response.status == 409
    assert response.body['conflict']['revision'] == names_revision(str(world)) != old
    assert {p.relative_to(world):p.read_bytes() for p in world.rglob('*') if p.is_file()} == before


def test_names_require_a_read_revision_and_legacy_reads_need_no_migration(tmp_path, quiet_exports):
    from studio_routes.world_reference_reads import get_names
    world = _saved_world(tmp_path)
    before = {p.name:p.read_bytes() for p in world.iterdir() if p.is_file()}
    read = get_names(WORLD_ID, str(world), {}, {})
    assert read.body['revision'] == names_revision(str(world))
    for revision in (None, '', 7):
        response = _patch(tmp_path, {'entity_id':'cities:C1','selected':'Refused','revision':revision})
        assert response.status == 400
    assert {p.name:p.read_bytes() for p in world.iterdir() if p.is_file()} == before
    saved = _patch(tmp_path, {'entity_id':'cities:C1','selected':'Legacy Haven',
                              'revision':read.body['revision']})
    assert saved.status == 200
    assert saved.body['revision'] == names_revision(str(world)) != read.body['revision']


@pytest.mark.parametrize('changed_file,content', [
    ('lore_overrides.json', {'renames':{'cities':{'C1':'Lore name'}}}),
    ('name_choices.json', {'entities':{'cities:C1':{'selected':'Vault name','locked':True}}}),
    ('world_names.generated.json', {'cities':{'C1':'Rebuilt name'}}),
    ('name_registry.json', {'records':[]}),
    ('world_data.npz', {'simulation':'regenerated-world'}),
])
def test_every_naming_writer_invalidates_an_older_editor(tmp_path, changed_file, content):
    world = _saved_world(tmp_path)
    old = names_revision(str(world))
    atomic_write_json(str(world / changed_file), content)
    assert names_revision(str(world)) != old


def test_derived_atlas_revisions_do_not_stale_a_name_editor(tmp_path):
    world = _saved_world(tmp_path)
    old = names_revision(str(world))
    atomic_write_json(str(world / 'world.json'), {'active_revision':'atlas-redraw'})
    assert names_revision(str(world)) == old


def test_a_meaning_only_edit_through_the_route(tmp_path, quiet_exports):
    world = _saved_world(tmp_path)
    response = _patch(tmp_path, {"entity_id": "cities:s1", "selected": "Birchrest",
                                 "meaning": "where the birches rest"})
    assert response.status == 200, response.body
    summary = read_json(str(world / "world_summary.json"))
    assert summary["names"]["cities"]["s1"] == "Birchrest"
    assert _city(summary["names"], "s1")["gloss"] == "where the birches rest"
    assert _city(summary["names"], "s1")["generated_gloss"] == "birch + rest"


# --- what the codex and gazetteer print -------------------------------------

def _applied(choices):
    return apply_name_meanings(apply_name_choices(_names(), choices), choices)


def test_the_codex_does_not_print_the_old_words_roots_or_sound():
    from world.codex import _etymology_block
    names = _applied({"entities": {"cities:C1": {"selected": "My Haven"}}})
    record = dict(_city(names), say="KOP-per")
    block = _etymology_block(record)
    assert block == ["**The name means**: not recorded"]
    authored = _applied({"entities": {"cities:C1": {"selected": "My Haven",
                                                    "meaning": "a safe place"}}})
    assert _etymology_block(_city(authored)) == ["**The name means**: a safe place"]
    # A meaning-only edit keeps the roots: the word is still the generated one.
    kept = _applied({"entities": {"cities:C1": {"selected": "Copper", "meaning": "the red hill"}}})
    assert _etymology_block(_city(kept))[:2] == [
        "**Etymology**: *cop* (“red”) + *per* (“hill”)",
        "**The name means**: the red hill"]


def test_the_gazetteer_reads_meanings_even_before_the_summary_is_rewritten(tmp_path):
    from world.gazetteer import AUTHORED, _name_section, _World
    world = tmp_path / "w"
    world.mkdir()
    stale = _names()
    stale["cities"]["C1"] = "My Haven"          # renamed by an older build
    atomic_write_json(str(world / "world_summary.json"), {"names": stale})
    reader = _World(str(world))
    section, said = _name_section(reader, "cities", "C1", "My Haven")
    facts = {row["label"]: row for row in section["facts"]}
    assert facts["The name means"]["value"] == "not recorded"
    assert "Roots" not in facts and "Said" not in facts
    # The old name is what it was generated as, not an outsiders' name.
    assert facts["Generated as"]["value"] == "Copper"
    assert "red + hill" in facts["Generated as"]["note"]
    assert "Outsiders call it" not in facts
    assert not said["gloss"] and said["say"] is None
    # The file itself is not rewritten by reading it.
    assert read_json(str(world / "world_summary.json"))["names"] == stale

    atomic_write_json(str(world / "name_choices.json"), {"entities": {
        "cities:C1": {"selected": "My Haven", "meaning": "a safe place"}}})
    section, _ = _name_section(_World(str(world)), "cities", "C1", "My Haven")
    facts = {row["label"]: row for row in section["facts"]}
    assert facts["The name means"]["value"] == "a safe place"
    assert facts["The name means"]["status"] == AUTHORED
