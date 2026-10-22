"""A world built from a chosen candidate keeps the card's promise, and says which held.

The build records the candidate's seed, the search that found it, the hash
of the inputs its card was drawn from and the card's contract; the saved
world is then measured the way the search measured the card, the whole
contract rather than only its continent count (world/candidate_promise.py).
"""
import dataclasses
import json
from unittest.mock import patch

import numpy as np

from world.brief import starter_brief
from world.candidate_promise import (PROMISE_FILE, card_contract, promise_record,
                                     saved_checks)
from world.generation_inputs import inputs_hash, structural_inputs
from world.presets import get_preset_config

CARD = {
    "passed": True, "status": "match", "score": 100.0, "unapplied_cue_count": 0,
    "secret": "dropped",
    # The card's checks in world/metrics.py's shape, with the ids the search
    # gives them for _brief() (describe_brief_contract), so the saved
    # world's re-check is matched to them by id.
    "checks": [
        {"id": "count-b2d3c7165e", "schema": 1, "kind": "count", "mode": "must",
         "label": "three continents", "metric": "major_continent_count", "value": 3,
         "target": "exactly 3 major continents", "low": 3, "high": 3, "aim": 3,
         "gap": 0, "unit": "", "passed": True, "hard": True, "scored": True,
         "html": "<b>dropped</b>"},
        {"id": "topology-9551633595", "schema": 1, "kind": "topology",
         "mode": "prefer", "label": "No overwhelming landmass",
         "metric": "largest_land_share", "value": 48.0, "unit": "%",
         "target": "≤ 82%", "high": 82, "passed": True, "hard": False,
         "scored": True},
        "not a check",
    ],
}


def _brief():
    brief = starter_brief("balanced")
    brief["must_have"] = [{"rule": "three continents"}]
    return brief


def test_the_record_keeps_only_the_cards_own_plain_account():
    record = promise_record({"seed": 222, "search_seed": "60613", "parent_seed": None,
                             "inputs_hash": "abc", "resolution": [240, 120],
                             "contract": CARD}, seed=222, build_inputs_hash="abc")
    assert record["inputs_match"] is True and record["search_seed"] == 60613
    assert record["resolution"] == [240, 120]
    assert "secret" not in record["contract"]
    assert [check["label"] for check in record["contract"]["checks"]] == [
        "three continents", "No overwhelming landmass"]
    assert "html" not in record["contract"]["checks"][0]
    assert promise_record({"seed": 7, "contract": CARD}, seed=222,
                          build_inputs_hash="abc") is None, "another seed's card"
    assert promise_record({"seed": 222, "inputs_hash": "old"}, seed=222,
                          build_inputs_hash="abc")["inputs_match"] is False
    assert card_contract({"checks": [{"label": "x", "value": float("nan")}]})[
        "checks"][0]["value"] is None


def test_the_generate_route_writes_the_promise_beside_the_world(tmp_path):
    from studio_routes import jobs
    body = {"brief": _brief(), "overrides": {"n_plates": 12}, "planet_profile": "earthlike",
            "tectonic_intent": None}
    stamp = inputs_hash(structural_inputs(body))
    worlds = []

    def launch(_context, job):
        with patch.object(jobs.job_runners, "run_generation"):
            job.runner(None)
        worlds.append(tmp_path / job.world_id)
        return jobs.JsonResponse({"world_id": job.world_id}, 200)

    with patch.object(jobs, "_launch", side_effect=launch):
        for candidate in ({"seed": 222, "search_seed": 60613, "inputs_hash": stamp,
                           "seed_plan": {"mode":"list","seeds":[222,42]},
                           "resolution": [240, 120], "contract": CARD},
                          {"seed": 9, "inputs_hash": stamp, "contract": CARD}, None):
            response = jobs.post_generate(
                {"seed": 222, "atlas": False, "tier": "quick", **body,
                 **({"candidate": candidate} if candidate else {})},
                {"worlds_root": lambda: str(tmp_path)})
            assert response.status == 200
    record = json.loads((worlds[0] / PROMISE_FILE).read_text())
    assert record["seed"] == 222 and record["search_seed"] == 60613
    # The card's own seed is the record; the search's seed list is not copied in.
    assert 'seed_plan' not in record
    assert record["inputs_hash"] == record["build_inputs_hash"] == stamp
    assert record["inputs_match"] is True
    assert record["contract"]["checks"][0]["id"] == "count-b2d3c7165e"
    assert record["contract"]["checks"][0]["value"] == 3
    # A card of another seed, or none, leaves no promise behind.
    assert not (worlds[1] / PROMISE_FILE).exists()
    assert not (worlds[2] / PROMISE_FILE).exists()


def _saved_world(folder, *, landmasses=2, imported=False, promise=None):
    cfg = dataclasses.replace(get_preset_config("balanced"), width=120, height=60)
    config = {field.name: getattr(cfg, field.name) for field in dataclasses.fields(cfg)}
    if imported:
        config["terrain_heightmap_path"] = "terrain.png"
    folder.mkdir()
    (folder / "world_config.json").write_text(json.dumps(config, default=list))
    land = np.zeros((60, 120), dtype=bool)
    land[15:30, 10:30] = True
    if landmasses > 1:
        land[32:47, 60:80] = True
    elevation = np.where(land, 1200.0, -3000.0).astype(np.float32)
    elevation[20, 20] = 6100.0
    np.savez_compressed(folder / "world_data.npz", elevation=elevation, land=land)
    (folder / "world.json").write_text(json.dumps({"name": folder.name}))
    (folder / "world_brief.json").write_text(json.dumps(_brief()))
    (folder / "world_summary.json").write_text(json.dumps({
        "landmasses": [{"area_km2": 9_000_000}] * landmasses}))
    if promise is not None:
        (folder / PROMISE_FILE).write_text(json.dumps(promise))


def test_a_saved_world_rechecks_the_whole_contract_and_says_which_promises_held(tmp_path):
    from world.manager import get_world
    record = promise_record({"seed": 222, "search_seed": 60613, "inputs_hash": "h",
                             "contract": CARD}, seed=222, build_inputs_hash="h")
    _saved_world(tmp_path / "world_promise", promise=record)
    with patch("world.paths.worlds_root", return_value=tmp_path):
        world = get_world("world_promise")
    checks = {check["label"]: check for check in world["story_checks"]}
    # The whole contract, measured on the saved land and heights.
    assert set(checks) == {"three continents", "No overwhelming landmass"}
    assert checks["three continents"]["actual"] == "2 major continents"
    assert checks["three continents"]["passed"] is False
    assert checks["No overwhelming landmass"]["passed"] is True
    # Two equal blocks at different latitudes: the nearer the equator is larger.
    assert checks["No overwhelming landmass"]["actual"] == "51.3%"
    promise = world["candidate_promise"]
    assert promise["search_seed"] == 60613 and promise["inputs_match"] is True
    assert (promise["promised"], promise["held"], promise["changed"]) == (2, 1, 1)
    row = next(row for row in promise["checks"] if row["label"] == "three continents")
    assert (row["on_card"], row["saved"], row["changed"]) == (
        "3 major continents", "2 major continents", True)


def test_a_saved_world_rechecks_the_planet_its_card_was_searched_under(tmp_path):
    """The card names its planet; the saved world asks that planet's own
    check of itself, by the same id, and a world without one is not asked."""
    from world.metrics import describe_brief_contract
    plan = describe_brief_contract(_brief(), "glaciated")["topology_checks"]
    ice = next(check for check in plan if check["label"] == "High-latitude land for ice sheets")
    card = {**CARD, "planet_profile": "glaciated",
            "checks": CARD["checks"][:2] + [{**ice, "value": 20.0, "passed": True}]}
    record = promise_record({"seed": 222, "contract": card}, seed=222, build_inputs_hash="h")
    assert record["contract"]["planet_profile"] == "glaciated"
    _saved_world(tmp_path / "ice", promise=record)
    _saved_world(tmp_path / "plain")
    saved = {check["id"]: check for check in saved_checks(str(tmp_path / "ice"), _brief(), 2)}
    # Both blocks sit between 50°S and 45°N: no ground for ice sheets.
    assert saved[ice["id"]]["passed"] is False and saved[ice["id"]]["actual"] == "0%"
    assert ice["id"] not in {check["id"] for check in
                             saved_checks(str(tmp_path / "plain"), _brief(), 2)}


def test_land_the_brief_did_not_shape_is_checked_for_its_count_alone(tmp_path):
    from world.manager import get_world
    _saved_world(tmp_path / "imported", imported=True)
    with patch("world.paths.worlds_root", return_value=tmp_path):
        world = get_world("imported")
    assert [check["label"] for check in world["story_checks"]] == ["three continents"]
    assert world["candidate_promise"] is None
    assert saved_checks(str(tmp_path / "imported"), _brief(), 2) is None


def test_a_world_with_no_ocean_keeps_its_promise_without_impossible_checks(tmp_path):
    """Land coverage "No oceans": the land shape's continent and landmass
    checks are left out of the card, so the saved world is not asked them
    either; what is still checked holds, matched by the same id."""
    from world.brief import LAND_BANDS
    from world.candidate_promise import promise_report, saved_metrics
    from world.metrics import evaluate_brief_contract
    brief = starter_brief("balanced")
    brief["topology"]["land_fraction"] = list(LAND_BANDS["dry"])
    brief["prefer"] = ["high mountains"]
    folder = tmp_path / "dry"
    folder.mkdir()
    cfg = dataclasses.replace(get_preset_config("balanced"), width=120, height=60)
    config = {field.name: getattr(cfg, field.name) for field in dataclasses.fields(cfg)}
    (folder / "world_config.json").write_text(json.dumps(config, default=list))
    land = np.ones((60, 120), dtype=bool)
    elevation = np.full((60, 120), 800.0, dtype=np.float32)
    elevation[20, 20] = 6100.0
    np.savez_compressed(folder / "world_data.npz", elevation=elevation, land=land)
    card = evaluate_brief_contract(brief, saved_metrics(str(folder)))
    assert [check["label"] for check in card["checks"]] == ["high mountains"]
    assert card["left_out"]["labels"] == [
        "Major continent variety (≥ 3 and ≤ 7)", "No overwhelming landmass (≤ 82%)"]
    record = promise_record({"seed": 7, "contract": card}, seed=7, build_inputs_hash="h")
    report = promise_report(record, saved_checks(str(folder), brief, 1))
    assert [(row["label"], row["held"], row["changed"]) for row in report["checks"]] == [
        ("high mountains", True, False)]
    assert (report["promised"], report["held"], report["changed"]) == (1, 1, 0)


def test_a_review_check_survives_wire_saved_record_json_and_read_only_comparison(tmp_path):
    import hashlib
    from world.candidate_promise import promise_report, read
    from world.metrics import evaluate_brief_contract
    from world.search import wire_candidate
    from tests.test_create_shape_reports import geography
    brief = starter_brief('rifted')
    brief['thesis'] = 'The Old Empire calls its drowned heart the Rift.'
    # Words the search reads but cannot measure at a card's grid.
    brief['prefer'] = ['a smooth coast']
    contract = evaluate_brief_contract(brief, geography(largest_land_share=.95,
                                                       rift_valley_depth_m=420.))
    wire = wire_candidate({'seed': 222, 'contract': contract})
    record = promise_record(wire, seed=222, build_inputs_hash='h')
    review = next(row for row in record['contract']['checks'] if not row['scored'])
    assert review['unmeasured'] == next(row['unmeasured'] for row in contract['checks'] if not row['scored'])
    folder = tmp_path / 'rift'
    _saved_world(folder, promise=record)
    (folder / 'world_brief.json').write_text(json.dumps(brief))
    (folder / 'lore.json').write_text(json.dumps({'text': brief['thesis']}))
    fingerprints = lambda: {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                            for p in folder.iterdir() if p.is_file()}
    before = fingerprints()
    loaded = read(str(folder))
    checks = saved_checks(str(folder), brief, 2)
    answer = promise_report(loaded, checks)
    assert answer['review_required_count'] == 1
    assert 'fully_evaluated' not in answer
    assert answer['review_checks'] == [{key: review.get(key) for key in
                                      ('id', 'label', 'target', 'unmeasured')}]
    assert len(answer['checks']) == 2 and answer['promised'] == 2
    assert not any(row['id'] == review['id'] for row in answer['checks'])
    assert next(row for row in checks if row['metric'] == 'largest_land_share')['id'] == contract['checks'][0]['id']
    assert fingerprints() == before
    # The real portable project export carries the unchanged plain record.
    from world.manifest import ensure_manifest, update_manifest
    from world.project_backup import export_project_backup, import_project_backup
    import zipfile
    ensure_manifest(str(folder), world_id='rift', seed=222, name='Rift', project_status='completed')
    update_manifest(str(folder), {'active_revision': 'r0001'})
    archive_path = export_project_backup(str(folder))
    with zipfile.ZipFile(archive_path) as archive:
        assert archive.read('project/' + PROMISE_FILE) == (folder / PROMISE_FILE).read_bytes()
    restored = tmp_path / 'restored'
    restored.mkdir()
    result = import_project_backup(archive_path, str(restored))
    exported = read(str(restored / result['world_id']))
    assert exported['contract']['checks'][-1]['unmeasured'] == review['unmeasured']


def _rifted_world(folder):
    """A saved world whose plates pull apart through its continent: a graben
    1,600 m below its flanks along one row, and the boundary types saved."""
    from world.tectonics import RIFT
    folder.mkdir()
    cfg = dataclasses.replace(get_preset_config("rifted"), width=360, height=180)
    config = {field.name: getattr(cfg, field.name) for field in dataclasses.fields(cfg)}
    (folder / "world_config.json").write_text(json.dumps(config, default=list))
    land = np.zeros((180, 360), dtype=bool)
    land[40:80, 60:200] = True
    elevation = np.where(land, 1200.0, -3000.0).astype(np.float32)
    elevation[60, 80:180] = -400.0
    boundary = np.zeros((180, 360), dtype=np.int16)
    boundary[60, 80:180] = RIFT
    np.savez_compressed(folder / "world_data.npz", elevation=elevation, land=land,
                        boundary_type=boundary)


def test_a_saved_rifted_world_measures_its_rifts_from_its_own_plate_boundaries(tmp_path):
    """Pangaeas passed the Rifted checks 85% of the time: a dominant continent
    and enclosed seas were all they asked. The rifts are measured now, on the
    card from the plates and on the saved world from its saved boundaries,
    and only for a land shape that asks about them."""
    from world.candidate_promise import saved_metrics
    folder = tmp_path / "rifted"
    _rifted_world(folder)
    assert "rift_valley_depth_m" not in saved_metrics(str(folder))
    assert saved_metrics(str(folder), True)["rift_valley_depth_m"] == 1600.0
    rift = next(check for check in saved_checks(str(folder), starter_brief("rifted"), 1)
                if check["metric"] == "rift_valley_depth_m")
    assert (rift["kind"], rift["value"], rift["passed"]) == ("topology", 1600.0, True)
    assert rift["actual"] == "1600 m"
    # A world saved without its plate boundaries leaves the rifts to its author.
    with np.load(folder / "world_data.npz") as fields:
        kept = {key: fields[key] for key in ("elevation", "land")}
    np.savez_compressed(folder / "world_data.npz", **kept)
    assert not [check for check in saved_checks(str(folder), starter_brief("rifted"), 1)
                if check["metric"] == "rift_valley_depth_m"]


def test_old_saved_cards_keep_numeric_pairing_without_a_fabricated_review_record(tmp_path):
    from world.candidate_promise import promise_report
    from world.metrics import evaluate_brief_contract
    from tests.test_create_shape_reports import geography
    brief = starter_brief('rifted')
    contract = evaluate_brief_contract(brief, geography(largest_land_share=.95,
                                                       inland_sea_area_mkm2=8.))
    old = {**contract, 'checks': [row for row in contract['checks'] if row['scored']]}
    old['checks'][0] = {**old['checks'][0], 'label': 'The continent the rift tears through'}
    record = promise_record({'seed': 222, 'contract': old}, seed=222, build_inputs_hash='h')
    folder = tmp_path / 'old'
    _saved_world(folder, promise=record)
    checks = saved_checks(str(folder), brief, 2)
    answer = promise_report(record, checks)
    assert answer['checks'][0]['saved'] is not None
    assert answer['review_checks'] == []
