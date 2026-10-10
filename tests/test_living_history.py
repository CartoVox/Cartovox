"""Living History: pins first, then a deterministic, plausible engine, then the Chronicle it feeds."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import living_history_world as fixture  # noqa: E402

from world import living_history as lh  # noqa: E402
from world.history_eras import build_timeline, owners_at  # noqa: E402
from world.history_engine import RunParams, Stopped  # noqa: E402
from world.history_ground import _block_mode, build_ground, read_world  # noqa: E402
from world.history_pins import load_pins, normalise_pin, save_pins  # noqa: E402


@pytest.fixture(scope="module")
def base_world(tmp_path_factory):
    return fixture.build(tmp_path_factory.mktemp("lh") / "world")


@pytest.fixture
def world(base_world, tmp_path):
    import shutil
    target = tmp_path / "world"
    shutil.copytree(base_world, target)
    return str(target)


def _log(world):
    return json.loads(Path(world, lh.RUN_FILE).read_text())


def _digest(run):
    payload = json.dumps({"events": run["events"], "realms": run["realms"]}, sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()


def _eras(world):
    return json.loads(Path(world, lh.ERAS_FILE).read_text())


# ---------------------------------------------------------------------------
# The ground
# ---------------------------------------------------------------------------

def test_parcels_never_straddle_the_border_the_simulation_drew(world):
    data = read_world(world)
    ground = build_ground(data, fixture.SEED)
    land = np.asarray(data["arrays"]["land"], bool)
    labels_at_start = _block_mode(np.asarray(data["arrays"]["realm"], np.int32), land, ground.step)
    for parcel in range(ground.count):
        owners = set(np.unique(labels_at_start[ground.labels == parcel]).tolist())
        assert len(owners) == 1, f"parcel {parcel} straddles {owners}"
    # So the first year of a run is exactly the present political map.
    lh.run_history(world, {"span": 100}, write_chronicle=False)
    eras = _eras(world)
    value_of = {row["value"]: index for index, row in enumerate(ground.realms)}
    first = np.asarray(eras["owners"]["initial"])
    expected = np.asarray([value_of.get(int(v), -1) for v in ground.initial_owner])
    assert np.array_equal(first, expected)


# ---------------------------------------------------------------------------
# Determinism
# ---------------------------------------------------------------------------

def test_the_same_world_pins_and_settings_give_the_same_log(world):
    lh.run_history(world, {"span": 200, "tempo": "turbulent"}, write_chronicle=False)
    first = _log(world)
    lh.run_history(world, {"span": 200, "tempo": "turbulent"}, write_chronicle=False)
    second = _log(world)
    assert first["key"] == second["key"]
    assert _digest(first) == _digest(second)
    assert first["events"], "a turbulent two centuries should make history"
    lh.run_history(world, {"span": 200, "tempo": "turbulent", "variant": 1}, write_chronicle=False)
    assert _digest(_log(world)) != _digest(first), "another variant is another history"


def test_lengthening_a_run_keeps_the_years_it_already_had(world):
    lh.run_history(world, {"span": 120, "tempo": "turbulent"}, write_chronicle=False)
    short = _eras(world)["owners"]["changes"]
    lh.run_history(world, {"span": 240, "tempo": "turbulent"}, write_chronicle=False)
    long = _eras(world)["owners"]["changes"]
    assert short and [row for row in long if row[0] < 120] == short


def test_a_run_resumed_from_its_checkpoint_matches_one_that_never_stopped(world):
    lh.run_history(world, {"span": 200, "tempo": "turbulent"}, write_chronicle=False)
    whole = _digest(_log(world))
    years = []

    def stop():
        years.append(1)
        return len(years) > 130
    with pytest.raises(Stopped):
        lh.run_history(world, {"span": 200, "tempo": "turbulent"}, stop=stop, write_chronicle=False)
    saved = json.loads(Path(world, lh.CHECKPOINT_FILE).read_text())
    assert saved["year"] == 124
    lh.run_history(world, {"span": 200, "tempo": "turbulent"}, write_chronicle=False)
    resumed = _log(world)
    assert resumed["resumed_from"] == 124
    assert _digest(resumed) == whole
    assert not Path(world, lh.CHECKPOINT_FILE).exists()


def test_a_checkpoint_from_other_pins_is_not_resumed(world):
    years = []
    with pytest.raises(Stopped):
        lh.run_history(world, {"span": 200}, stop=lambda: years.append(1) or len(years) > 60,
                       write_chronicle=False)
    save_pins(world, [{"kind": "realm_endures", "realm": "realm_1"}])
    lh.run_history(world, {"span": 200}, write_chronicle=False)
    assert _log(world)["resumed_from"] is None


# ---------------------------------------------------------------------------
# Pins: hard constraints, reported when they forced an outcome
# ---------------------------------------------------------------------------

def _first(world, kinds, variants=range(8), **body):
    """The first run (by variant) whose log holds an event of one of ``kinds``."""
    for variant in variants:
        lh.run_history(world, {"span": 300, "tempo": "turbulent", "variant": variant, **body},
                       write_chronicle=False)
        run = _log(world)
        found = [row for row in run["events"] if row["kind"] in kinds]
        if found:
            return variant, run, found[0]
    pytest.fail(f"no run of the fixture produced {kinds}")


def test_a_realm_pinned_to_endure_survives_the_run_where_it_fell(world):
    variant, run, fall = _first(world, {"annexation"})
    victim = fall["loser"]
    ended = next(row for row in run["realms"] if row["id"] == victim)
    assert ended["ended"] is not None
    save_pins(world, [{"kind": "realm_endures", "realm": victim}])
    lh.run_history(world, {"span": 300, "tempo": "turbulent", "variant": variant}, write_chronicle=False)
    pinned = _log(world)
    realm = next(row for row in pinned["realms"] if row["id"] == victim)
    assert realm["ended"] is None
    outcome = pinned["pins"][0]
    assert outcome["status"] == "held_by_pin" and outcome["forced"] >= 1
    assert any(row.get("pins") for row in pinned["events"]), "the bent event says so"
    assert "held by your pin" in json.dumps(pinned["events"])
    assert next(row for row in pinned["health"]["checks"] if row["id"] == "history.pins")["status"] == "pass"


def test_never_annexed_by_holds_against_that_realm(world):
    variant, run, fall = _first(world, {"annexation"})
    victim, winner = fall["loser"], fall["winner"]
    save_pins(world, [{"kind": "never_annexed_by", "realm": victim, "other": winner}])
    lh.run_history(world, {"span": 300, "tempo": "turbulent", "variant": variant}, write_chronicle=False)
    pinned = _log(world)
    assert not [row for row in pinned["events"] if row["kind"] == "annexation"
                and row.get("loser") == victim and row.get("winner") == winner]


def test_a_pinned_border_holds_through_its_years(world):
    variant, run, war = _first(world, {"conquest"})
    a, b = war["winner"], war["loser"]
    lo, hi = max(0, war["year"] - 20), war["year"] + 40
    save_pins(world, [{"kind": "border_holds", "realm": a, "other": b, "from_year": lo, "to_year": hi}])
    lh.run_history(world, {"span": 300, "tempo": "turbulent", "variant": variant}, write_chronicle=False)
    pinned = _log(world)
    for row in pinned["events"]:
        if lo <= row["year"] <= hi:
            moved = {(old, new) for _p, old, new in row.get("parcels") or []}
            assert (a, b) not in moved and (b, a) not in moved, row["title"]
    assert pinned["pins"][0]["status"] in {"held", "held_by_pin"}


def test_a_realm_pinned_to_end_ends_that_year_and_not_before(world):
    save_pins(world, [{"kind": "realm_ends", "realm": "realm_3", "year": 77}])
    lh.run_history(world, {"span": 200, "tempo": "turbulent"}, write_chronicle=False)
    run = _log(world)
    realm = next(row for row in run["realms"] if row["id"] == "realm_3")
    assert realm["ended"] == 77
    end = [row for row in run["events"] if row["year"] == 77 and "realm_3" in row["realms"] and row.get("pins")]
    assert end and run["pins"][0]["status"] == "held_by_pin"


def test_a_realm_pinned_into_being_is_founded_at_its_settlement(world):
    save_pins(world, [{"kind": "realm_founded", "name": "Kesh", "settlement": "t5", "year": 40}])
    lh.run_history(world, {"span": 120}, write_chronicle=False)
    run = _log(world)
    kesh = next(row for row in run["realms"] if row["name"] == "Kesh")
    assert kesh["founded"] == 40 and kesh["origin"] == "pin"
    eras = _eras(world)
    index = kesh["index"]
    held_40 = owners_at(eras["owners"], 40)
    held_39 = owners_at(eras["owners"], 39)
    assert (held_40 == index).sum() >= 1 and (held_39 == index).sum() == 0


def test_a_settlement_pinned_to_endure_is_never_ended(world):
    from types import SimpleNamespace
    from world.history_engine import Engine
    ground = build_ground(read_world(world), fixture.SEED)
    baseline = Engine(ground, fixture.SEED, RunParams(span=100))
    target = next(t for t in baseline.towns if t['tier'] == 2 and t['parcel'] >= 0
                  and baseline.owner[t['parcel']] >= 0
                  and t['parcel'] != baseline.realms[baseline.owner[t['parcel']]]['capital'])
    town_id, parcel = target['id'], target['parcel']
    baseline.pop[parcel] = .1 * baseline.peak[parcel]
    baseline._towns(0, SimpleNamespace(random=lambda: 0.))
    assert not target['alive'] and any(town_id in row.get('settlements', []) for row in baseline.events)
    save_pins(world, [{"kind": "settlement_endures", "settlement": town_id}])
    pinned = Engine(ground, fixture.SEED, RunParams(span=100), pins=load_pins(world)['pins'])
    pinned.pop[parcel] = .1 * pinned.peak[parcel]
    stock = pinned.food_store.copy()
    pinned._towns(0, SimpleNamespace(random=lambda: 0.))
    assert next(t for t in pinned.towns if t['id'] == town_id)['alive']
    assert pinned.finish_pins()[0]['status'] == 'held_by_pin'
    np.testing.assert_array_equal(pinned.food_store, stock)
    lh.run_history(world, {"span": 100, "tempo": "turbulent"}, write_chronicle=False)
    town = next((row for row in _eras(world)["towns"] if row["id"] == town_id), None)
    assert town is None or town["ended"] is None


def test_pins_are_validated_against_the_world():
    with pytest.raises(ValueError):
        normalise_pin({"kind": "realm_endures"})
    with pytest.raises(ValueError):
        normalise_pin({"kind": "nonsense", "realm": "realm_1"})
    with pytest.raises(ValueError):
        normalise_pin({"kind": "border_holds", "realm": "realm_1", "other": "realm_1"})
    with pytest.raises(ValueError):
        normalise_pin({"kind": "realm_endures", "realm": "realm_99"}, realms=["realm_1"])
    with pytest.raises(ValueError):
        normalise_pin({"kind": "border_holds", "realm": "a", "other": "b", "from_year": 50, "to_year": 10})
    pin = normalise_pin({"kind": "realm_ends", "realm": "realm_1", "year": "120"})
    assert pin["year"] == 120 and pin["id"].startswith("pin_")


def test_pins_are_author_data_kept_beside_the_world(world):
    from world.manifest import AUTHORITATIVE_FILES
    assert "history_pins.json" in AUTHORITATIVE_FILES
    status = lh.save_pins_request(world, {"pins": [{"kind": "realm_endures", "realm": "realm_2"}]})
    assert [row["text"] for row in status["pins"]] == ["Realm B never falls"]
    with pytest.raises(ValueError):
        lh.save_pins_request(world, {"pins": [{"kind": "realm_endures", "realm": "nowhere"}]})
    assert len(load_pins(world)["pins"]) == 1


# ---------------------------------------------------------------------------
# Events with causes; eras; the tracer
# ---------------------------------------------------------------------------

def test_every_event_carries_its_year_type_causes_and_geometry(world):
    from world.historical_maps import EVENT_TYPES
    lh.run_history(world, {"span": 200, "tempo": "turbulent"}, write_chronicle=False)
    run = _log(world)
    assert run["events"]
    for row in run["events"]:
        assert row["type"] in EVENT_TYPES and isinstance(row["year"], int)
        assert row["causes"], row["title"]
        assert all(cause["value"] and cause["source"] for cause in row["causes"])
        assert row["geometry"]["type"] in {"point", "line", "area"}
    conquest = next(row for row in run["events"] if row["kind"] in {"conquest", "annexation"})
    assert conquest["parcels"] and conquest["geometry"]["type"] == "area"
    labels = {cause["label"] for cause in conquest["causes"]}
    assert {"Treasuries", "Strength", "Geography"} <= labels


def test_the_political_map_at_a_year_matches_replaying_the_log(world):
    lh.run_history(world, {"span": 200, "tempo": "turbulent"}, write_chronicle=False)
    eras = _eras(world)
    timeline = eras["owners"]
    for year in (0, 49, 50, 51, 133, 199):
        owner = np.asarray(timeline["initial"]).copy()
        for y, p, r in timeline["changes"]:
            if y <= year:
                owner[p] = r
        assert np.array_equal(owners_at(timeline, year), owner)
    rebuilt = build_timeline(timeline["initial"], timeline["changes"], 0, 199)
    assert rebuilt["keyframes"][-1] == timeline["keyframes"][-1]
    year = lh.political_map(world, 150)
    assert year["realms"] and sum(row["share"] for row in year["realms"]) <= 1.0001


def test_the_border_tracer_walks_back_to_geography(world):
    lh.run_history(world, {"span": 200, "tempo": "turbulent"}, write_chronicle=False)
    run = _log(world)
    conquest = next(row for row in run["events"] if row["kind"] in {"conquest", "annexation"} and row["year"] > 0)
    parcel = conquest["parcels"][0][0]
    centre = run["parcels"][parcel]
    answer = lh.why_border(world, centre["lon"], centre["lat"], conquest["year"])
    if not answer["found"]:
        # The click landed inside a realm; the tracer says so instead of guessing.
        assert "No border here" in answer["message"]
        return
    assert answer["border"]["a"]["name"] != answer["border"]["b"]["name"]
    assert answer["geography"]["text"].startswith("The line itself")
    assert answer["origin"].startswith("At the start of the run")
    assert any(step["id"] == conquest["id"] for step in answer["steps"]) or answer["steps"] == [] \
        or all(step["year"] <= conquest["year"] for step in answer["steps"])


def test_the_health_report_measures_a_plausible_history(world):
    lh.run_history(world, {"span": 300, "tempo": "steady"}, write_chronicle=False)
    health = _log(world)["health"]
    ids = {row["id"] for row in health["checks"]}
    assert {"history.early_empire", "history.largest_realm", "history.turnover", "history.border_churn",
            "history.realm_count", "history.population", "history.famine", "history.plague",
            "history.war", "history.pins"} <= ids
    early = next(row for row in health["checks"] if row["id"] == "history.early_empire")
    assert early["status"] == "pass", early["message"]
    assert all(row["evidence"] and row["expectation"] for row in health["checks"])


def test_travel_and_scene_history_share_the_existing_political_timeline(world):
    from world.historical_state import HistoricalState, PREVIEW
    lh.run_history(world, {'span':100, 'tempo':'turbulent'}, write_chronicle=False)
    with np.load(Path(world, 'history_parcels.npz'), allow_pickle=False) as data:
        labels = data['labels']
    expected = {}
    for year in (0,25,99):
        values = np.asarray(lh.political_map(world,year)['owners'],np.int32)
        owners, known = HistoricalState(world,year,PREVIEW).realm_grid(*labels.shape)
        valid = labels >= 0
        assert np.array_equal(known,valid)
        assert np.array_equal(owners[valid],values[labels[valid]])
        expected[year] = owners.copy()
    lh.apply_to_chronicle(world)
    for year, owners in expected.items():
        accepted = HistoricalState(world,year)
        assert accepted.metadata['basis'] == 'canon' and accepted.metadata['status'] == 'known'
        assert np.array_equal(accepted.realm_grid(*labels.shape)[0],owners)


# ---------------------------------------------------------------------------
# The Chronicle as consequence
# ---------------------------------------------------------------------------

def test_the_run_is_filed_in_the_chronicle_marked_and_read_by_the_continuity_check(world):
    from world.historical_maps import load_historical_map
    from world.manuscript.links import _endings, _renamings
    lh.run_history(world, {"span": 300, "tempo": "turbulent"})
    data = load_historical_map(world, branch="canon")
    living = [era for era in data["eras"] if era["id"].startswith(lh.LIVING_ERA_PREFIX)]
    assert [era["start_year"] for era in living] == [0, 100, 200]
    events = [event for era in living for event in era["events"]]
    assert events and all(event["canon_status"] == lh.LIVING_STATUS for event in events)
    assert all(event["measured_evidence"] for event in events)
    run = _log(world)
    ends = {name.casefold() for row in run["events"] for name in row.get("ends") or []}
    assert ends <= set(_endings(world))
    renamed = {row["to"] for event in run["events"] for row in event.get("renames") or []}
    assert renamed <= {row["to"] for row in _renamings(world)}


def test_an_author_edit_survives_a_rerun_and_a_deleted_event_stays_deleted(world):
    from world.historical_maps import load_historical_map, update_historical_map
    lh.run_history(world, {"span": 200, "tempo": "turbulent"})
    data = load_historical_map(world, branch="canon")
    era = next(era for era in data["eras"] if era["id"].startswith(lh.LIVING_ERA_PREFIX) and len(era["events"]) >= 2)
    edited, deleted = era["events"][0], era["events"][1]
    update_historical_map(world, {"action": "save_event", "era_id": era["id"], "event": {
        **edited, "title": "The author's own telling", "canon_status": "author_canon"}})
    update_historical_map(world, {"action": "delete_event", "era_id": era["id"], "event_id": deleted["id"]})
    # An authored era of the author's own is never touched by a run.
    update_historical_map(world, {"action": "add_era", "era": {"title": "Before memory", "year_label": "-500"}})
    lh.run_history(world, {"span": 200, "tempo": "turbulent"})
    again = load_historical_map(world, branch="canon")
    events = {event["id"]: event for era in again["eras"] for event in era["events"]}
    assert events[edited["id"]]["title"] == "The author's own telling"
    assert deleted["id"] not in events
    assert any(era["title"] == "Before memory" for era in again["eras"])
    assert deleted["id"] in load_pins(world)["dismissed"]


def test_a_run_reads_as_stale_when_the_pins_or_the_world_change(world):
    lh.run_history(world, {"span": 100}, write_chronicle=False)
    assert lh.history_status(world)["stale"] == []
    save_pins(world, [{"kind": "realm_endures", "realm": "realm_1"}])
    assert lh.history_status(world)["stale"] == ["pins"]
    with np.load(Path(world, "world_data.npz")) as data:
        arrays = {key: data[key] for key in data.files}
    arrays["realm"] = np.where(arrays["realm"] == 1, 2, arrays["realm"]).astype(np.int16)
    np.savez_compressed(Path(world, "world_data.npz"), **arrays)
    assert "world" in lh.history_status(world)["stale"]


def test_run_params_are_bounded():
    with pytest.raises(ValueError):
        RunParams.read({"span": 50})
    with pytest.raises(ValueError):
        RunParams.read({"span": 700})
    with pytest.raises(ValueError):
        RunParams.read({"tempo": "frantic"})
    assert RunParams.read({"span": "300", "tempo": "calm"}).span == 300


# ---------------------------------------------------------------------------
# Routes and the job
# ---------------------------------------------------------------------------

def _routed_world(tmp_path):
    world = fixture.build(tmp_path / "world_lh")
    (world / "world_config.json").write_text(json.dumps({"seed": fixture.SEED}))
    return world


class _Handle:
    """What a job runner reports to, recorded instead of shown."""

    def __init__(self, stop_after=None):
        self.done, self.cancel, self.steps, self.asked = None, None, [], 0
        self.stop_after = stop_after

    def progress(self, fraction, label):
        self.steps.append((fraction, label))

    def stop_requested(self):
        self.asked += 1
        return self.stop_after is not None and self.asked > self.stop_after

    def log(self, _line):
        pass

    def complete(self, step, outputs=None, **_kwargs):
        self.done = (step, outputs)

    def fail(self, error, *_args, **_kwargs):
        raise error

    def cancelled(self, error, step, _line, **_kwargs):
        self.cancel = (str(error), step)


def test_the_history_routes_read_save_and_launch(tmp_path):
    from studio_routes.jobs import dispatch_job_route
    from studio_routes.world_mutations import dispatch_world_mutation_route
    from studio_routes.world_read import dispatch_world_read_route

    world = _routed_world(tmp_path)

    def read(path, **query):
        return dispatch_world_read_route(f"/api/worlds/world_lh/{path}",
                                         query={k: [str(v)] for k, v in query.items()}, worlds_root=str(tmp_path))
    status = read("history")
    assert status.status == 200 and status.body["has_run"] is False
    assert [row["id"] for row in status.body["tempos"]] == ["calm", "steady", "turbulent"]
    assert read("history/eras").status == 404
    assert read("history/why", lon=0, lat=0, year=5).body["reason"] == "no_history_run"

    def pins(rows):
        return dispatch_world_mutation_route("PATCH", "/api/worlds/world_lh/history/pins",
                                             worlds_root=str(tmp_path), body={"pins": rows})
    saved = pins([{"kind": "realm_endures", "realm": "realm_4"}])
    assert saved.status == 200 and saved.body["pins"][0]["text"] == "Realm D never falls"
    assert pins([{"kind": "realm_endures", "realm": "realm_99"}]).status == 400

    launches = []

    def launch(spec):
        launches.append(spec)
        return {"status": "started", "world_id": spec.world_id}, 200
    context = {"launch": launch}
    bad = dispatch_job_route("/api/worlds/world_lh/history/run", body={"span": 20}, worlds_root=str(tmp_path),
                             context=context)
    assert bad.status == 400 and not launches
    good = dispatch_job_route("/api/worlds/world_lh/history/run", body={"span": 150, "tempo": "calm"},
                              worlds_root=str(tmp_path), context=context)
    assert good.status == 200
    spec = launches[0]
    assert spec.kind == "living_history" and spec.cancellable is True and spec.memory_class == "light"

    handle = _Handle()
    spec.runner(handle)
    assert handle.done and handle.done[0].startswith("150 years of history")
    assert handle.steps[-1][0] > handle.steps[0][0]
    assert read("history").body["has_run"] is True
    eras = read("history/eras")
    assert eras.status == 200 and eras.body["start_year"] == 0 and eras.body["end_year"] == 149
    centre = _log(str(world))["parcels"][0]
    assert read("history/why", lon=centre["lon"], lat=centre["lat"], year=100).status == 200


def test_a_stopped_job_is_reported_cancelled_and_resumable(tmp_path):
    from world.atlas_job_runners import LivingHistorySpec, run_living_history
    from world.jobs import _resume_action

    world = _routed_world(tmp_path)
    handle = _Handle(stop_after=40)
    run_living_history(handle, LivingHistorySpec(str(world), {"span": 200}))
    assert handle.done is None
    assert "Stopped at year" in handle.cancel[0] and "checkpoint" in handle.cancel[1]
    assert Path(world, lh.CHECKPOINT_FILE).exists()
    resume = _resume_action("living_history", "world_lh", {})
    assert resume["resumable"] and resume["route"] == "/api/worlds/world_lh/history/run"


def test_no_realm_comes_to_the_aid_of_its_own_rival(tmp_path):
    # Every realm in this world is everyone's rival: the balance of power
    # can still make wars, but no defender is ever rescued by a rival.
    import json as _json
    from tests import living_history_world
    from world import living_history as lh
    root = living_history_world.build(tmp_path / "world")
    lore = _json.loads((root / "world_lore.json").read_text())
    names = [realm["name"] for realm in lore["realms"]]
    for realm in lore["realms"]:
        realm["rivals"] = [name for name in names if name != realm["name"]]
    (root / "world_lore.json").write_text(_json.dumps(lore))
    rescues = 0
    for variant in range(3):
        lh.run_history(str(root), {"span": 300, "variant": variant}, write_chronicle=False)
        run = _json.loads((root / lh.RUN_FILE).read_text())
        for event in run["events"]:
            for cause in event.get("causes") or []:
                if cause.get("label") != "Allies":
                    continue
                rescues += 1
                text = str(cause.get("value") or "")
                helpers, defender = text.split(" came to ", 1)
                defender = defender.split("'s aid", 1)[0]
                # Realms founded during the run are nobody's lore rival; the
                # world's own realms are all each other's.
                if defender in names:
                    assert not any(name in helpers for name in names), text
    assert rescues  # the balance of power still sends help where it may
