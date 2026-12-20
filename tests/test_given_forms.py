"""Given-name forms: feminine, masculine and neutral given names per tongue.

world/given_forms.py derives each tongue's endings from its own sounds,
or reads the author's; the name forge asks for a form with ``gender``.
Asking for no form gives every name the forge gave before forms existed.
"""
import json

import pytest

from world import given_forms as gf
from world import name_forge
from world import tongues as tg
from world.names import family_specs

FORMS = ("feminine", "masculine", "neutral")


def small_world(tmp_path, brief_tongues=None, **names):
    summary = {"seed": 77, "names": {
        "languages": {"C1": "vahlen", "C2": "motu"},
        "tongues": {"vahlen": {"label": "Vahlen"}, "motu": {"label": "Motu"}},
        "cities": {"C1": "Nattoheimr"},
        "etymology": {"realms": {"C2": {"stem": "Maraariki", "lang": "motu"}}},
        **names}}
    lore = {"realms": [{"id": "realm_1", "name": "Hold of Mearhawald", "provenance": {"realm_owner_id": 0}},
                       {"id": "realm_2", "name": "Confederacy of Maraariki", "provenance": {"realm_owner_id": 1}}]}
    (tmp_path / "world_summary.json").write_text(json.dumps(summary))
    (tmp_path / "world_lore.json").write_text(json.dumps(lore))
    (tmp_path / "world_config.json").write_text(json.dumps({"seed": 77}))
    if brief_tongues:
        (tmp_path / "world_brief.json").write_text(json.dumps({"naming": {"tongues": brief_tongues}}))
    return str(tmp_path)


def names(result):
    return [row["name"] for row in result["names"]]


def test_any_form_gives_the_names_the_forge_always_gave(tmp_path):
    # Pinned before forms existed: a world's given names stay as they were
    # until the author asks for a form.
    world = small_world(tmp_path)
    assert names(name_forge.forge(world, tongue="vahlen", kind="person", count=6)) == [
        "Jarnawald", "Mearherik", "Garrik", "Mearheblod", "Bjornawald", "Vargosig"]
    assert names(name_forge.forge(world, tongue="motu", kind="person", count=6, gender="")) == [
        "Manarangatira", "Ratohunganui", "Whenuariki", "Whenuakupenui", "Tapumanariki", "Tapora"]
    # A form asked of a kind that is not a given name is ignored.
    assert names(name_forge.forge(world, tongue="vahlen", kind="family", count=6, gender="feminine")) == \
        names(name_forge.forge(world, tongue="vahlen", kind="family", count=6))


@pytest.mark.parametrize("key", sorted(family_specs()))
def test_every_family_derives_the_same_endings_each_time_and_its_forms_are_apart(key):
    spec = family_specs()[key]
    forms = gf.derive(key, spec)
    assert forms == gf.derive(key, spec)
    if not forms["marks"]:
        return
    endings = {form: forms[form] for form in FORMS}
    assert all(endings["feminine"]) and all(endings["masculine"])
    # No ending of one form is the end of another form's ending.
    for form, own in endings.items():
        for other, theirs in endings.items():
            if form != other:
                assert not any(a.endswith(b) or b.endswith(a) for a in own for b in theirs)


def test_a_form_gives_reproducible_names_that_say_their_form_and_never_share_one(tmp_path):
    world = small_world(tmp_path)
    pools = {}
    for form in FORMS:
        result = name_forge.forge(world, tongue="vahlen", kind="person", count=12, gender=form)
        assert result["gender"] == form and len(result["names"]) == 12
        assert result == name_forge.forge(world, tongue="vahlen", kind="person", count=12, gender=form)
        assert all(row["form"] == form for row in result["names"])
        forms = gf.forms_of("vahlen", family_specs()["vahlen"])
        assert all(gf.classify(name, forms) == form for name in names(result))
        pools[form] = set(names(result))
    assert not (pools["feminine"] & pools["masculine"]) and not (pools["feminine"] & pools["neutral"])
    assert not (pools["masculine"] & pools["neutral"])
    # The name keeps its roots, so it keeps its meaning.
    assert all(row["meaning"] for row in name_forge.forge(world, tongue="vahlen", kind="person", count=6,
                                                          gender="feminine")["names"])


def test_a_name_the_world_holds_is_never_offered_in_a_form(tmp_path):
    first = names(name_forge.forge(small_world(tmp_path), tongue="vahlen", kind="person", count=8,
                                   gender="masculine"))
    held = small_world(tmp_path, cities={"C1": "Nattoheimr", "C2": first[0]})
    again = names(name_forge.forge(held, tongue="vahlen", kind="person", count=8, gender="masculine"))
    assert first[0] not in again and first[1] in again


def test_a_tongue_with_no_distinction_gives_one_pool(tmp_path):
    tongue = {"name": "Valoric", "flavours": {"latin": 2, "french": 1}, "given_forms": {"marks": False}}
    key = tg.key_for("valoric")
    world = small_world(tmp_path, brief_tongues=[tongue], tongues={key: {"label": "Valoric"}})
    plain = names(name_forge.forge(world, tongue=key, kind="person", count=10))
    for form in FORMS:
        result = name_forge.forge(world, tongue=key, kind="person", count=10, gender=form)
        assert names(result) == plain and result["gender"] == "" and not result["marks_gender"]
    catalog = name_forge.catalog(world)
    assert [row["marks_gender"] for row in catalog["tongues"] if row["id"] == key] == [False]
    assert not catalog["cast_forms"]
    sample = tg.preview(tongue, seed=3)["family"]["given"]
    assert sample["forms"]["marks"] is False and list(sample["names"]) == [""]


def test_a_tongue_too_poor_in_sounds_to_tell_forms_apart_makes_no_distinction():
    spec = tg.build_family({"name": "Aa", "flavours": {"latin": 1},
                            "sounds": {"consonants": "k t", "vowels": "a", "syllables": "CV"}})
    assert gf.derive("tongue:aa", spec)["marks"] is False


def test_the_authors_endings_are_kept_and_used(tmp_path):
    tongue = {"name": "Valoric", "flavours": {"latin": 2},
              "given_forms": {"feminine": "-ella, ine", "masculine": ["or"], "neutral": "?!"}}
    normal = tg.normalise_tongue(tongue)
    assert normal["given_forms"] == {"marks": True, "feminine": ["ella", "ine"], "masculine": ["or"]}
    world = small_world(tmp_path, brief_tongues=[tongue])
    key = tg.key_for("valoric")
    feminine = names(name_forge.forge(world, tongue=key, kind="person", count=8, gender="feminine"))
    assert feminine and all(name.endswith(("ella", "ine")) for name in feminine)
    masculine = names(name_forge.forge(world, tongue=key, kind="person", count=8, gender="masculine"))
    assert masculine and all(name.endswith("or") for name in masculine)
    # The neutral form the author left empty takes the derived endings.
    spec = tg.build_family(normal)
    assert gf.forms_of(key, spec)["neutral"] == gf.derive(key, spec)["neutral"]
    # A tongue the author said nothing about stores nothing.
    assert "given_forms" not in tg.normalise_tongue({"name": "Plain", "flavours": {"latin": 1}})


def test_a_preview_and_samples_show_names_in_each_form():
    preview = tg.preview({"name": "Valoric", "flavours": {"latin": 2, "norse": 1}}, seed=2)
    given = preview["family"]["given"]
    assert given["forms"]["marks"] is True
    assert set(given["names"]) == set(FORMS) and all(given["names"][form] for form in FORMS)
    assert given == tg.preview({"name": "Valoric", "flavours": {"latin": 2, "norse": 1}}, seed=2)["family"]["given"]


def test_pronouns_say_a_form_and_the_world_switch_is_kept(tmp_path):
    assert gf.form_from_pronouns("she/her") == "feminine"
    assert gf.form_from_pronouns("He/Him") == "masculine"
    assert gf.form_from_pronouns("they/them") == "neutral"
    assert gf.form_from_pronouns("she/they") == "" and gf.form_from_pronouns("") == ""
    assert not gf.cast_on(str(tmp_path))
    gf.set_cast(str(tmp_path), True)
    assert gf.cast_on(str(tmp_path))
    with pytest.raises(ValueError):
        gf.set_cast(str(tmp_path), "yes")
    assert gf.cast_forms("town:C1", 6) == gf.cast_forms("town:C1", 6)
    assert set(gf.cast_forms("town:C1", 60)) <= set(FORMS)


def test_town_people_take_forms_only_once_the_world_gives_them(tmp_path):
    from world import town_services
    world = small_world(tmp_path)
    taken = name_forge.taken_names(world)
    plain = town_services._given_names(world, None, None, set(taken), "vahlen", 6, "town:C1", 0)
    assert plain == town_services._forge_batch(world, None, None, set(taken), "vahlen", "person", 6, "town:C1", 0)
    assert all("form" not in row for row in plain)
    gf.set_cast(world, True)
    formed = town_services._given_names(world, None, None, set(taken), "vahlen", 6, "town:C1", 0)
    assert [row["form"] for row in formed] == gf.cast_forms("town:C1:0", 6)
    assert len({row["name"] for row in formed}) == 6


def test_a_new_world_starts_with_the_switch_on_and_an_older_one_stays_off(tmp_path):
    # A world made before the switch has no file: off, its people's names
    # stay as they were.
    (tmp_path / "old").mkdir()
    old = small_world(tmp_path / "old")
    assert not gf.cast_on(old)
    plain = name_forge.forge(old, tongue="vahlen", kind="person", count=6)
    assert names(plain) == ["Jarnawald", "Mearherik", "Garrik", "Mearheblod", "Bjornawald", "Vargosig"]
    # A world being made is turned on, once; an author's later choice holds.
    new = str(tmp_path / "new")
    gf.begin_world(new)
    assert gf.cast_on(new)
    gf.set_cast(new, False)
    gf.begin_world(new)
    assert not gf.cast_on(new)


def test_run_generation_turns_the_switch_on_before_the_build():
    import inspect
    from world import job_runners
    # run_generation hands every build to _build_generation (after a Discover
    # era, when there is one), so the switch is checked where the build runs.
    assert "_build_generation(handle, spec)" in inspect.getsource(job_runners.run_generation)
    assert "_build_generation_steps(handle, spec)" in inspect.getsource(job_runners._build_generation)
    source = inspect.getsource(job_runners._build_generation_steps)
    assert source.index("begin_world(out_dir)") < source.index("build_world(cfg")


def test_a_built_in_tongues_endings_can_be_written_over_in_the_lexicon(tmp_path):
    from world import lexicon
    world = small_world(tmp_path)
    own = gf.forms_of("vahlen", family_specs()["vahlen"])
    plain = names(name_forge.forge(world, tongue="vahlen", kind="person", count=8, gender="feminine"))
    lexicon.edit(world, {"action": "forms", "family": "vahlen", "forms": {"feminine": "-hild, ra"}})
    assert gf.family_forms(world) == {"vahlen": {"marks": True, "feminine": ["hild", "ra"]}}
    feminine = names(name_forge.forge(world, tongue="vahlen", kind="person", count=8, gender="feminine"))
    assert feminine and feminine != plain and all(name.endswith(("hild", "ra")) for name in feminine)
    view = {row["id"]: row for row in lexicon.lexicon_view(world)["families"]}["vahlen"]["given_forms"]
    assert view["editable"] and view["forms"]["authored"] and view["forms"]["feminine"] == ["hild", "ra"]
    # A form left empty keeps the tongue's own, and the placeholders say them.
    assert view["forms"]["masculine"] == own["masculine"] and view["own"]["feminine"] == own["feminine"]
    # The switch and the endings share the file without losing each other.
    gf.set_cast(world, True)
    assert gf.family_forms(world)["vahlen"]["feminine"] == ["hild", "ra"]
    # No distinction: one pool, and the forge and the catalogue say so.
    lexicon.edit(world, {"action": "forms", "family": "vahlen", "forms": {"marks": False}})
    assert not name_forge.forge(world, tongue="vahlen", kind="person", count=4, gender="masculine")["marks_gender"]
    assert [row["marks_gender"] for row in name_forge.catalog(world)["tongues"] if row["id"] == "vahlen"] == [False]
    # Null gives the tongue its own endings back.
    lexicon.edit(world, {"action": "forms", "family": "vahlen", "forms": None})
    assert gf.family_forms(world) == {} and gf.cast_on(world)
    assert names(name_forge.forge(world, tongue="vahlen", kind="person", count=8, gender="feminine")) == plain
    with pytest.raises(ValueError):
        lexicon.edit(world, {"action": "forms", "family": "tongue:valoric", "forms": {"marks": False}})
    with pytest.raises(KeyError):
        lexicon.edit(world, {"action": "forms", "family": "klingon", "forms": {"marks": False}})


def _line(changes, **daughter):
    from world.names import installed_tongues
    brief = [{"name": "Valoric", "flavours": {"latin": 2, "norse": 1}},
             {"name": "Low Valoric", "parent": "valoric", "changes": changes, **daughter}]
    specs = tg.family_specs_for(brief)
    with installed_tongues(specs):
        parent = gf.forms_of("tongue:valoric", specs["tongue:valoric"])
        child = gf.forms_of("tongue:low-valoric", specs["tongue:low-valoric"])
    return brief, parent, child


def test_a_daughter_tongue_inherits_its_parents_endings_worn_by_its_sound_changes():
    brief, parent, child = _line("")
    assert {form: child[form] for form in FORMS} == {form: parent[form] for form in FORMS}
    assert child["inherited"] == "tongue:valoric" and not child["authored"]
    # A change at the end of a root reaches the endings; one at the start does not.
    _brief, parent, worn = _line("a > o / _#")
    assert parent["feminine"][0] == "a" and worn["feminine"][0] == "o"
    assert worn["masculine"] == parent["masculine"] and worn["neutral"] == parent["neutral"]
    _brief, parent, start = _line("u > o / #_")
    assert {form: start[form] for form in FORMS} == {form: parent[form] for form in FORMS}
    # A change that would make two forms sound alike leaves those endings be.
    _brief, parent, merged = _line("e > a / _#")
    assert parent["neutral"][0] == "e" and merged["neutral"] == parent["neutral"]
    # The daughter's names in a form end as the worn endings say, in its card's preview.
    preview = tg.preview(_line("a > o / _#")[0][1], seed=2, kin=_line("a > o / _#")[0])["family"]["given"]
    assert preview["forms"]["feminine"] == worn["feminine"]
    assert all(gf.classify(row["name"], worn) == "feminine" for row in preview["names"]["feminine"])


def test_the_name_forge_csv_says_each_names_form(tmp_path):
    import csv
    import io
    world = small_world(tmp_path)
    rows = list(csv.DictReader(io.StringIO(name_forge.names_csv(
        name_forge.forge(world, tongue="vahlen", kind="person", count=4, gender="neutral")))))
    assert len(rows) == 4 and {row["form"] for row in rows} == {"neutral"}
    rows = list(csv.DictReader(io.StringIO(name_forge.names_csv(
        name_forge.forge(world, tongue="vahlen", kind="person", count=4)))))
    assert {row["form"] for row in rows} == {""}


def test_a_daughters_own_endings_and_a_parent_without_forms_hold():
    _brief, _parent, own = _line("a > o / _#", given_forms={"feminine": "ise"})
    assert own["authored"] and own["feminine"] == ["ise"]
    # The forms it left empty still come down its line.
    assert own["masculine"] == _line("a > o / _#")[2]["masculine"]
    from world.names import installed_tongues
    brief = [{"name": "Valoric", "flavours": {"latin": 2}, "given_forms": {"marks": False}},
             {"name": "Low Valoric", "parent": "valoric", "changes": "a > o / _#"}]
    specs = tg.family_specs_for(brief)
    with installed_tongues(specs):
        assert gf.forms_of("tongue:low-valoric", specs["tongue:low-valoric"])["marks"] is False
