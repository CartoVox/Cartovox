"""A saved force's quality is read from its type and its realm's Living
History, with its reasons, and never written into the military lore."""
import json

import pytest

from world import campaign, campaign_battles, campaign_military, force_quality
from world.manifest import atomic_write_json, ensure_manifest

LORE = {
    "realms": [{"id": "realm_0", "name": "Aster"}, {"id": "realm_1", "name": "Varn"}],
    "military_reference": {"realms": {"realm_0": {"personnel_budget": 10_000}}},
    "regiments": [
        {"id": "guard", "realm_id": "realm_0", "kind": "army", "name": "Aster Guard", "template": "{} Guard",
         "units": {"infantry": 2000, "archers": 500, "cavalry": 500}},
        {"id": "foot", "realm_id": "realm_0", "kind": "army", "name": "Ely Foot", "template": "{} Foot",
         "units": {"infantry": 5000, "archers": 1000}},
        {"id": "fleet", "realm_id": "realm_0", "kind": "fleet", "name": "Aster Fleet",
         "units": {"warships": 2, "transports": 1, "crew": 230, "marines": 170}},
    ],
}


def force(lore, ident):
    return next(row for row in lore["regiments"] if row["id"] == ident)


def run(*events, technology=None, ended=None):
    return {"params": {"start_year": 1000, "span": 300},
            "realms": [{"id": "realm_0", "name": "Aster", "ended": ended},
                       {"id": "realm_1", "name": "Varn", "ended": None},
                       {"id": "realm_2", "name": "Ost", "ended": None}],
            "events": list(events),
            "stats": {"technology": [[1199, [0, 0, 0]], [1299, technology or [1, 1, 1]]]}}


def war(year, end, winner="realm_0", loser="realm_1", kind="conquest"):
    return {"year": year, "end_year": end, "kind": kind, "realms": ["realm_0", "realm_1"],
            "winner": winner, "loser": loser}


@pytest.mark.parametrize("ident, name, units, quality, reason", [
    ("foot", None, None, "regular", "a standing regiment"),
    ("fleet", None, None, "regular", "a standing fleet"),
    ("guard", None, None, "elite", "its realm's guard"),
    ("foot", "Ely Levy", None, "raw", "a levy"),
    ("foot", "Ely Militia", None, "raw", "a levy"),
    ("foot", None, {"infantry": 12_000}, "raw",
     "a levy: 12,000 men, more than its realm's whole standing budget of 10,000"),
    ("guard", None, {"infantry": 9_000}, "regular",
     "its realm's main army: 60% of its soldiers, not a picked guard"),
])
def test_the_type_sets_where_a_force_starts(ident, name, units, quality, reason):
    lore = json.loads(json.dumps(LORE))
    row = force(lore, ident)
    if name:
        row["name"], row["template"] = name, ""
    if units:
        row["units"] = units
    got = force_quality.derive(row, lore, None, "No Living History run: read from its type alone.")
    assert (got["quality"], got["reasons"], got["basis"]) == (quality, [reason], "type")
    assert got["text"] == f"{force_quality.LABELS[quality]} ({reason})"
    assert got["note"].startswith("No Living History run")


def test_a_recent_war_won_makes_veterans_and_names_the_war():
    got = force_quality.derive(force(LORE, "foot"), LORE, run(war(1280, 1284)))
    assert got["quality"] == "veteran" and got["basis"] == "living_history"
    assert got["text"] == "Veterans (fought in the Varn war, 1280–1284)"
    longer = run(war(1280, 1280))
    longer["realms"][1]["name"] = "Empire of Varn"
    assert force_quality.derive(force(LORE, "foot"), LORE, longer)["reasons"] == [
        "fought in the war with the Empire of Varn, 1280"]


def test_a_lost_war_gives_no_step_and_says_so():
    got = force_quality.derive(force(LORE, "foot"), LORE, run(war(1280, 1284, "realm_1", "realm_0")))
    assert got["quality"] == "regular"
    assert got["reasons"] == ["lost the Varn war, 1280–1284"]


def test_only_the_latest_war_counts_and_an_old_one_none():
    old = force_quality.derive(force(LORE, "foot"), LORE, run(war(1240, 1250)))
    assert old["quality"] == "regular" and old["note"].startswith("Living History: no recent war")
    latest = force_quality.derive(force(LORE, "foot"), LORE,
                                  run(war(1290, 1292, "realm_1", "realm_0"), war(1280, 1284)))
    assert latest["quality"] == "regular" and latest["reasons"][0].startswith("lost the Varn war, 1290–1292")


def test_technology_and_famine_move_a_step_each():
    ahead = force_quality.derive(force(LORE, "foot"), LORE, run(technology=[4, 1, 2]))
    assert ahead["quality"] == "veteran"
    assert ahead["reasons"] == ["its realm's technology (step 4) is ahead of most realms' (step 2)"]
    behind = force_quality.derive(force(LORE, "foot"), LORE, run(technology=[0, 3, 2]))
    assert behind["quality"] == "raw" and "behind" in behind["reasons"][0]
    hungry = force_quality.derive(force(LORE, "guard"), LORE,
                                  run({"year": 1295, "kind": "famine", "realms": ["realm_0"]}))
    assert hungry["quality"] == "veteran"
    assert hungry["text"] == "Veterans (its realm's guard; famine in 1295)"


def test_steps_stop_at_elite_and_raw():
    guard = force_quality.derive(force(LORE, "guard"), LORE, run(war(1280, 1284), technology=[4, 1, 2]))
    assert guard["quality"] == "elite" and len(guard["reasons"]) == 3
    lore = json.loads(json.dumps(LORE))
    force(lore, "foot")["name"] = "Ely Levy"
    levy = force_quality.derive(force(lore, "foot"), lore,
                                run({"year": 1295, "kind": "famine", "realms": ["realm_0"]}, technology=[0, 3, 2]))
    assert levy["quality"] == "raw"


def test_an_ended_realm_is_read_from_its_last_years():
    got = force_quality.derive(force(LORE, "foot"), LORE, run(war(1180, 1182), ended=1190))
    assert got["text"] == "Veterans (fought in the Varn war, 1180–1182)"


def test_a_realm_the_run_never_knew_reads_from_its_type():
    lore = json.loads(json.dumps(LORE))
    force(lore, "foot")["realm_id"] = "realm_9"
    got = force_quality.derive(force(lore, "foot"), lore, run(war(1280, 1284)))
    assert got["basis"] == "type" and got["note"].startswith("Living History does not know this realm")


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "data"))
    folder = tmp_path / "world_q"
    folder.mkdir()
    ensure_manifest(str(folder), world_id="world_q", seed=1, project_status="completed")
    atomic_write_json(str(folder / "world_summary.json"), {"cradles": [{"lat": 10, "lon": 20}]})
    atomic_write_json(str(folder / "world_lore.json"), LORE)
    campaign.update_campaigns(str(folder), {"action": "create", "name": "Quality"})
    campaign_military._CATALOGS.clear()
    return folder


def quality_of(world, ident):
    campaign_military._CATALOGS.clear()
    rows = campaign.load_campaigns(str(world))["military_sources"]
    return next(row for row in rows if row["id"] == ident)["quality"]


def test_the_catalog_reads_quality_on_read_and_never_writes_the_lore(world, monkeypatch):
    lore_bytes = (world / "world_lore.json").read_bytes()
    assert quality_of(world, "foot")["note"] == "No Living History run: read from its type alone."
    atomic_write_json(str(world / "history_run.json"), {**run(war(1280, 1284)), "fingerprint": "old"})
    stale = quality_of(world, "foot")
    assert stale["quality"] == "regular" and stale["note"].startswith("Living History was run before")
    from world import history_ground
    monkeypatch.setattr(history_ground, "saved_fingerprint", lambda _world: "old")
    assert quality_of(world, "foot")["text"] == "Veterans (fought in the Varn war, 1280–1284)"
    assert (world / "world_lore.json").read_bytes() == lore_bytes
    assert "quality" not in json.dumps(json.loads(lore_bytes))


def test_a_saved_force_fights_at_its_read_quality_unless_the_gm_chose_one(world, monkeypatch):
    from world import history_ground
    monkeypatch.setattr(history_ground, "saved_fingerprint", lambda _world: "now")
    atomic_write_json(str(world / "history_run.json"), {**run(war(1280, 1284)), "fingerprint": "now"})
    sources = campaign_military.catalog(str(world))["sources"]
    setup = {"sides": [{"contingents": [{"source": "saved", "source_id": "foot"}]},
                       {"contingents": [{"source": "saved", "source_id": "guard", "quality": "raw"}]}]}
    sides = campaign_battles.setup_sides(setup, sources, {})
    assert [side["contingents"][0]["quality"] for side in sides] == ["veteran", "raw"]
