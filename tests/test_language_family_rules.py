"""Allowed and Forbidden language families do what they say, in a new world and a saved one.

A tester: "figure out why the 'Allowed' and 'Forbidden' language boxes don't
work". Measured on a Sketch world: a new world built from a brief obeyed them
(every name in the one allowed family), but a saved world never could --
changing the families and rebuilding gave every hearth the new tongue and
carried every old name across (620 of 620 still Motu), after simulating the
whole planet again, because the names' settings and the brief's naming were
in the simulation's key. The boxes themselves were three-row multiple
selects that needed Cmd-click and hid their state (web/family-rules.js).
"""

from __future__ import annotations

import collections
import dataclasses
import json
import os
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from world import name_continuity as continuity
from world import stage_checkpoint as checkpoint
from world.config import CONFIG


FAMILIES = ("vahlen", "aeloria", "qadir", "shen", "motu", "khorash")


def _families(world: Path) -> collections.Counter:
    names = json.loads((world / "world_names.generated.json").read_text())
    counts = collections.Counter()
    for records in (names.get("etymology") or {}).values():
        for record in (records or {}).values():
            if isinstance(record, dict) and record.get("lang"):
                counts[record["lang"]] += 1
    return counts


# ---------------------------------------------------------------------------
# The key: naming is the publishing half's
# ---------------------------------------------------------------------------

def _ctx(tmp_path, cfg=CONFIG):
    return SimpleNamespace(
        cfg=cfg, seed=7, out_dir=str(tmp_path), overrides_data={},
        terrain_protection=None, previous_summary={}, names_before=None,
        name_continuity=False, story_seed=7)


def test_the_naming_settings_and_the_briefs_naming_are_not_in_the_simulations_key(tmp_path):
    brief = {"topology": {"archetype": "balanced"}, "naming": {"allowed_families": []}}
    (tmp_path / "world_brief.json").write_text(json.dumps(brief))
    before = checkpoint.head_inputs(_ctx(tmp_path))
    ground = checkpoint.terrain_inputs(_ctx(tmp_path))
    brief["naming"] = {"allowed_families": ["motu"], "forbidden_families": ["shen"],
                       "tongues": [{"id": "valric", "name": "Valric"}]}
    (tmp_path / "world_brief.json").write_text(json.dumps(brief))
    changed = dataclasses.replace(CONFIG, name_allowed_families=("motu",),
                                  name_forbidden_families=("shen",), name_family_max=2,
                                  name_max_syllables=3)
    assert checkpoint._key(checkpoint.head_inputs(_ctx(tmp_path, changed))) == checkpoint._key(before)
    assert checkpoint._key(checkpoint.terrain_inputs(_ctx(tmp_path, changed))) == checkpoint._key(ground)
    # Of the rest of the brief, only its climate zones are the simulation's:
    # the climate section was compiled into the settings when the world was made.
    brief["climate"] = {"temperature": "cold"}
    (tmp_path / "world_brief.json").write_text(json.dumps(brief))
    assert checkpoint._key(checkpoint.head_inputs(_ctx(tmp_path, changed))) == checkpoint._key(before)
    brief["climate_zones"] = [{"climate": "cold", "where": "north", "size": "small"}]
    (tmp_path / "world_brief.json").write_text(json.dumps(brief))
    assert checkpoint._key(checkpoint.head_inputs(_ctx(tmp_path, changed))) != checkpoint._key(before)


def test_a_families_change_lands_in_the_one_saved_brief(tmp_path):
    from world.manifest import ensure_manifest, load_manifest, load_world_brief, save_world_brief
    from world.world_update_job_runners import _update_brief
    ensure_manifest(str(tmp_path), world_id="w", seed=1)
    save_world_brief(str(tmp_path), {"thesis": "Salt.", "naming": {"max_syllables": 3}})
    _update_brief(str(tmp_path), {"naming": {"allowed_families": ["motu"]}})
    assert load_world_brief(str(tmp_path))["naming"] == {
        "max_syllables": 3, "allowed_families": ["motu"]}
    assert "brief" not in load_manifest(str(tmp_path))


def test_every_naming_field_is_a_real_setting():
    fields = {field.name for field in dataclasses.fields(CONFIG)}
    naming = {name for name in fields if name.startswith("name_")}
    assert naming <= checkpoint.PUBLISH_ONLY_FIELDS
    assert not checkpoint.PUBLISH_ONLY_FIELDS & checkpoint.CIVILISATION_FIELDS


# ---------------------------------------------------------------------------
# Carrying names: a tongue the world no longer speaks is not carried
# ---------------------------------------------------------------------------

def _before(lang="motu"):
    return {"names": {
        "world": "Taputa", "cities": {"C1": "Manupara", "t1": "Kohone"},
        "realms": {"C1": "Manu"}, "cultures": {"C1": "The Manupari"},
        "etymology": {"world": {"world": {"name": "Taputa", "lang": lang}},
                      "cities": {"C1": {"name": "Manupara", "lang": lang},
                                 "t1": {"name": "Kohone", "lang": lang}},
                      "realms": {"C1": {"name": "Manu", "lang": lang}}}},
        "sites": {"cities": {"C1": [0.0, 0.0], "t1": [10.0, 10.0]}}}


def _named(lang="shen"):
    return {"world": "Kazeyama", "cities": {"C1": "Kurahara", "t1": "Yamato"},
            "realms": {"C1": "Kura"}, "cultures": {"C1": "The Kurahari"},
            "etymology": {"world": {"world": {"name": "Kazeyama", "lang": lang}},
                          "cities": {"C1": {"name": "Kurahara", "lang": lang},
                                     "t1": {"name": "Yamato", "lang": lang}},
                          "realms": {"C1": {"name": "Kura", "lang": lang}}}}


def _carry(before, named, **kwargs):
    return continuity.carry(before, named, {"cities": {"C1": [0.0, 0.0], "t1": [10.0, 10.0]}},
                            settlement_pairs={"C1": "C1", "t1": "t1"}, feature_pairs={}, **kwargs)


def test_without_a_tongue_rule_every_name_is_carried_as_before():
    named = _named()
    _carry(_before(), named)
    assert named["cities"] == {"C1": "Manupara", "t1": "Kohone"}
    assert named["world"] == "Taputa"


def test_a_name_in_a_tongue_the_world_no_longer_speaks_is_drawn_again():
    named = _named()
    kept = _carry(_before(), named, spoken={"shen"})
    assert named["cities"] == {"C1": "Kurahara", "t1": "Yamato"}
    assert named["realms"] == {"C1": "Kura"} and named["cultures"] == {"C1": "The Kurahari"}
    assert named["world"] == "Kazeyama"
    assert sum(kept["carried"].values()) == 0
    # The pairing still stands, so the author's notes follow their places.
    assert kept["pairs"]["cities"] == {"C1": "C1", "t1": "t1"}


def test_a_place_that_speaks_another_tongue_is_renamed_only_when_the_families_changed():
    before = _before("motu")
    named = _named()
    named["etymology"]["cities"]["t1"]["lang"] = "motu"
    # Both tongues are still spoken; a sculpt tipped C1 into Shen.
    _carry(before, named, spoken={"motu", "shen"})
    assert named["cities"] == {"C1": "Manupara", "t1": "Kohone"}
    named = _named()
    named["etymology"]["cities"]["t1"]["lang"] = "motu"
    _carry(before, named, spoken={"motu", "shen"}, retongued=True)
    assert named["cities"] == {"C1": "Kurahara", "t1": "Kohone"}


def test_families_changed_reads_the_available_pools():
    before = {"names": {"language_intent": {"available_families": ["motu"]}}}
    forge = SimpleNamespace(language_intent={"available_families": ["motu", "shen"]})
    assert continuity.families_changed(before, forge)
    forge.language_intent["available_families"] = ["motu"]
    assert not continuity.families_changed(before, forge)
    assert not continuity.families_changed({"names": {}}, forge)


def _intent(**changes):
    intent = {"relation": "related_cluster", "requested_range": [2, 6],
              "available_families": list(FAMILIES),
              "selected_families": ["motu", "shen", "aeloria"],
              "assignments": [{"hearth_id": "C1", "family": "motu", "requested_family": None}]}
    intent.update(changes)
    return intent


def test_a_family_that_falls_silent_on_its_own_keeps_its_names():
    # An island raised in the open sea moved one capital; the land now asks
    # for one family fewer and Motu is spoken nowhere. The author asked for
    # nothing new, so every Motu name stays.
    before = _before("motu")
    before["names"]["language_intent"] = _intent()
    forge = SimpleNamespace(language_intent=_intent(selected_families=["shen", "aeloria"]),
                            hearth_lang=[SimpleNamespace(key="shen")], ancient=None)
    assert not continuity.language_request_changed(before, forge)
    assert continuity.carried_tongues(before, forge) is None
    named = _named()
    kept = _carry(before, named, spoken=continuity.carried_tongues(before, forge))
    assert named["cities"] == {"C1": "Manupara", "t1": "Kohone"}
    assert named["world"] == "Taputa"
    assert sum(kept["carried"].values()) == 4


@pytest.mark.parametrize("asked", [
    {"available_families": ["shen", "aeloria"]},
    {"relation": "one_family"},
    {"requested_range": [1, 1]},
    {"assignments": [{"hearth_id": "C1", "family": "shen", "requested_family": "shen",
                      "request_mode": "lock"}]},
])
def test_a_family_the_author_turned_away_is_drawn_again(asked):
    before = _before("motu")
    before["names"]["language_intent"] = _intent()
    forge = SimpleNamespace(language_intent=_intent(**asked),
                            hearth_lang=[SimpleNamespace(key="shen")], ancient=None)
    assert continuity.language_request_changed(before, forge)
    assert continuity.carried_tongues(before, forge) == {"shen"}
    named = _named()
    _carry(before, named, spoken=continuity.carried_tongues(before, forge))
    assert named["cities"] == {"C1": "Kurahara", "t1": "Yamato"}


def test_a_region_in_a_silent_tongue_keeps_its_name_unless_the_author_asked():
    from world.names import NameForge
    from world.sphere import Grid
    civ = SimpleNamespace(cradles=[{"row": 8, "col": 4}, {"row": 12, "col": 20}],
                          secondary=[], towns=[])
    forge = NameForge(Grid(48, 24, 6100.0), CONFIG, civ, 4040)
    silent = next(key for key in FAMILIES if key not in continuity.spoken_by(forge))
    record = {"name": "Old Wold", "kind": "range", "lang": silent}

    def carried(intent):
        regions = [{"id": "phys_0000", "name": "Fresh Draw"}]
        before = {"names": {"language_intent": intent,
                            "etymology": {"physiography": {"phys_0000": dict(record)}}}}
        continuity.carry_region_names(before, regions, {"phys_0000": "phys_0000"}, forge)
        return regions[0]["name"]

    assert carried(dict(forge.language_intent)) == "Old Wold"
    assert carried(dict(forge.language_intent, relation="one_family")) != "Old Wold"


# ---------------------------------------------------------------------------
# Real worlds: a new one from a brief, then the saved one changed
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def library(tmp_path_factory):
    root = tmp_path_factory.mktemp("family-rules")
    previous = os.environ.get("CARTOVOX_DATA_DIR")
    os.environ["CARTOVOX_DATA_DIR"] = str(root / "data")
    try:
        from generate import build_world
        from world.brief import compile_brief, starter_brief

        def build(name, allowed, forbidden, tongues=None):
            brief = starter_brief("balanced")
            brief["naming"].update(allowed_families=allowed, forbidden_families=forbidden)
            if tongues:
                brief["naming"]["tongues"] = tongues
            cfg, resolved, _messages = compile_brief(brief, seed=11, width=96, height=48)
            out = root / name
            out.mkdir()
            (out / "world_brief.json").write_text(json.dumps(resolved))
            build_world(dataclasses.replace(
                cfg, out_dir=str(out), moisture_iterations=20, current_iterations=40,
                erosion_passes=1, n_cradles=5, n_secondary=6, n_towns=40), atlas_enabled=False)
            return out

        def rebuild(source, name, allowed, forbidden):
            from world.override import resimulate_with_overrides
            live = root / "live"
            shutil.rmtree(live, ignore_errors=True)
            shutil.copytree(source, live)
            config = json.loads((live / "world_config.json").read_text())
            if allowed is not None:
                config.update(name_allowed_families=allowed, name_forbidden_families=forbidden)
            (live / "world_config.json").write_text(json.dumps(config))
            log = []
            resimulate_with_overrides("probe", int(config["seed"]), "balanced", {},
                                      output_dir=str(live), register=False,
                                      name_continuity=True, log_callback=log.append)
            target = root / name
            os.rename(live, target)
            return target, "\n".join(log)

        built = build("motu-built", ["motu"], [f for f in FAMILIES if f != "motu"])
        # Every rebuild runs at one folder (the path is in the simulation's
        # key); the first one there keeps the simulation for the rest.
        motu, _log = rebuild(built, "motu", None, None)
        yield SimpleNamespace(root=root, build=build, rebuild=rebuild, built=built, motu=motu)
    finally:
        if previous is None:
            os.environ.pop("CARTOVOX_DATA_DIR", None)
        else:
            os.environ["CARTOVOX_DATA_DIR"] = previous


def test_a_new_world_names_only_in_the_allowed_family(library):
    counts = _families(library.built)
    assert set(counts) == {"motu"} and counts["motu"] > 100
    intent = json.loads((library.built / "world_names.generated.json").read_text())["language_intent"]
    assert intent["available_families"] == ["motu"] and intent["ancient_family"] == "motu"


def test_a_new_world_names_only_in_an_allowed_tongue_of_the_authors(library):
    world = library.build("tongue", ["tongue:valric"], list(FAMILIES), tongues=[
        {"id": "valric", "name": "Valric", "flavours": {"french": 2, "latin": 1}, "samples": []}])
    assert set(_families(world)) == {"tongue:valric"}


def test_forbidding_a_saved_worlds_family_renames_it_from_the_names_on(library):
    world, log = library.rebuild(library.motu, "to-shen", ["shen"], [])
    assert "starts at the names" in log, log
    counts = _families(world)
    # Before: every hearth spoke Shen and every name was still Motu.
    assert set(counts) == {"shen"}, counts
    summary = json.loads((world / "world_summary.json").read_text())
    assert set(summary["names"]["languages"].values()) == {"shen"}


def test_allowing_a_second_family_renames_only_the_places_that_now_speak_it(library):
    world, log = library.rebuild(library.motu, "motu-shen", ["motu", "shen"], [])
    assert "starts at the names" in log, log
    names = json.loads((world / "world_names.generated.json").read_text())
    before = json.loads((library.motu / "world_names.generated.json").read_text())
    spoken = set(names["languages"].values())
    assert spoken == {"motu", "shen"}, spoken
    # Every town is named in its own hearth's tongue ...
    for key, record in names["etymology"]["cities"].items():
        assert record["lang"] in spoken
    # ... and the towns still speaking Motu kept their names.
    kept = [key for key, record in names["etymology"]["cities"].items()
            if record["lang"] == "motu" and key in before["cities"]
            and names["cities"][key] == before["cities"][key]]
    assert len(kept) > 10


def test_the_naming_families_route_validates_prices_and_refuses_no_change(library):
    from studio_routes.jobs import post_naming_families
    # Priced at the folder the simulation was kept for.
    world = library.root / "live"
    shutil.rmtree(world, ignore_errors=True)
    shutil.copytree(library.motu, world)
    call = lambda body: post_naming_families("w", str(world), body, None)  # noqa: E731
    assert call({"allowed": ["klingon"]}).status == 400
    assert call({"allowed": ["shen"], "forbidden": ["shen"]}).status == 400
    assert call({"allowed": [], "forbidden": list(FAMILIES)}).status == 400
    same = call({"allowed": ["motu"], "forbidden": [f for f in FAMILIES if f != "motu"]})
    assert same.status == 409 and same.body["reason"] == "unchanged"
    preview = call({"preview": True, "allowed": ["shen"], "forbidden": []})
    assert preview.status == 200
    assert preview.body["price"]["starts_at"] == "names", preview.body["price"]
    assert preview.body["wanted"] == {"allowed": ["shen"], "forbidden": []}


def test_storms_are_named_in_the_worlds_own_tongues(library):
    from world.weather_events import StormNamer
    namer = StormNamer(str(library.motu), 3)
    try:
        assert {language.key for language in namer._languages} == {"motu"}
    finally:
        namer.close()
