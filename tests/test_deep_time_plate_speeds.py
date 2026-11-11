"""Author supplied starting speeds map to painted identity, not model order."""
import base64
from dataclasses import replace
import hashlib
import io
import json

import numpy as np
from PIL import Image
import pytest

from studio_routes.geologic_history import dispatch_history_route
from world import geologic_history as gh, geologic_history_jobs as jobs
from world.jobs import JobRegistry, MemoryGate
from tests.test_geologic_history_jobs import wait_for_history


def painting():
    ids = np.full((48, 96), 9, dtype=np.int16)
    ids[:, 24:72] = 3
    return ids


def png(ids):
    rgba = np.zeros((*ids.shape, 4), np.uint8)
    rgba[..., 0] = ids
    rgba[..., 3] = 255
    out = io.BytesIO()
    Image.fromarray(rgba).save(out, format="PNG")
    return out.getvalue()


def config(speeds=(), **values):
    return replace(gh.CycleConfig(), width=96, height=48, n_plates=2,
                   plate_mask="initial_plates.png", plate_initial_speeds=speeds,
                   **values).validate()


def test_speeds_follow_original_noncontiguous_ids_after_continental_renumbering():
    crust = np.zeros((48, 96), bool)
    crust[8:40, 2:22] = True  # only swatch9 is continental: model index0
    base = gh.GeologicCycle(config(), crust, painting())
    cycle = gh.GeologicCycle(config(((3, 1.4), (9, 0.0))), crust, painting())
    assert cycle.painted_numbers == [9, 3]
    np.testing.assert_array_equal(cycle.plate_speed_deg_myr, [0, 1.4])
    np.testing.assert_array_equal(cycle.plate_euler_xyz, base.plate_euler_xyz)
    np.testing.assert_array_equal(cycle.plate_seed_xyz, base.plate_seed_xyz)
    assert cycle.rng.bit_generator.state == base.rng.bit_generator.state
    for name in vars(cycle.state):
        actual, expected = getattr(cycle.state, name), getattr(base.state, name)
        if isinstance(actual, np.ndarray):
            np.testing.assert_array_equal(actual, expected)
        else:
            assert actual == expected


def test_real_step_moves_faster_plate_and_keeps_zero_starting_speed():
    hints = ((0., 0., 90.), (0., -120., 90.))
    slow = gh.GeologicCycle(config(((3, .2), (9, 0)), plate_hints=hints), None, painting())
    fast = gh.GeologicCycle(config(((3, 1.2), (9, 0)), plate_hints=hints), None, painting())
    before = slow.plate_seed_xyz.copy()
    np.testing.assert_array_equal(before, fast.plate_seed_xyz)
    slow.step(5)
    fast.step(5)
    index = slow.painted_numbers.index(3)
    angle_slow = np.degrees(np.arccos(np.clip(before[index] @ slow.plate_seed_xyz[index], -1, 1)))
    angle_fast = np.degrees(np.arccos(np.clip(before[index] @ fast.plate_seed_xyz[index], -1, 1)))
    assert angle_slow == pytest.approx(1, abs=1e-9)
    assert angle_fast == pytest.approx(6, abs=1e-9)
    zero = slow.painted_numbers.index(9)
    np.testing.assert_array_equal(slow.plate_seed_xyz[zero], before[zero])
    np.testing.assert_array_equal(fast.plate_seed_xyz[zero], before[zero])
    assert not np.array_equal(slow.state.plate_id, fast.state.plate_id)
    assert not np.array_equal(slow.state.elevation_m, fast.state.elevation_m)


@pytest.mark.parametrize("rows", [((3, float('nan')),), ((3, float('inf')),),
                                  ((3, -1),), ((3, 2.01),), ((3, True),),
                                  ((True, .5),), ((3.5, .5),), ((0, .5),),
                                  ((256, .5),), ((3, .5), (3, .7)),
                                  ((3,),), ((3, '0.5'),)])
def test_invalid_speed_metadata_is_refused(rows):
    with pytest.raises(ValueError):
        config(rows)


def test_speeds_without_painting_or_for_missing_painted_number_are_refused():
    with pytest.raises(ValueError, match="need painted plates"):
        replace(gh.CycleConfig(), plate_initial_speeds=((3, .5),)).validate()
    with pytest.raises(ValueError, match="not painted"):
        gh.GeologicCycle(config(((7, .5),)), None, painting())
    with pytest.raises(ValueError, match="painted plate map"):
        gh.GeologicCycle(config(((3, .5),)))


def test_empty_field_and_legacy_saved_config_keep_existing_contract():
    old = gh._config_dict(config())
    assert "plate_initial_speeds" not in old
    restored = gh.CycleConfig(**json.loads(json.dumps(old))).validate()
    assert restored.plate_initial_speeds == ()
    a = gh.GeologicCycle(restored, None, painting())
    b = gh.GeologicCycle(config(), None, painting())
    for _ in range(3):
        a.step()
        b.step()
    np.testing.assert_array_equal(a.plate_speed_deg_myr, b.plate_speed_deg_myr)
    np.testing.assert_array_equal(a.state.elevation_m, b.state.elevation_m)
    assert a._snapshot().painted_plate_motion is None


@pytest.mark.parametrize("bad", [[{"plate": 7, "speed_deg_myr": .5}],
                                 [{"plate": 3, "speed_deg_myr": 3}],
                                 [{"plate": 3, "speed_deg_myr": .5, "scale": 2}],
                                 [{"plate": 3, "speed_deg_myr": .5}, {"plate": 3, "speed_deg_myr": .5}],
                                 {"3": .5}, [{"plate": 3, "speed_deg_myr": None}]])
def test_preview_and_run_routes_refuse_bad_rates_before_launch(tmp_path, monkeypatch, bad):
    calls = []
    monkeypatch.setattr(jobs, "launch_history", lambda *_: calls.append(1))
    for endpoint in ("initial-plates", "run"):
        response = dispatch_history_route("POST", "/api/geologic-history/" + endpoint,
            worlds_root=str(tmp_path), body={"height": 48, "plate_mask": "data:image/png;base64," + base64.b64encode(png(painting())).decode(),
                                           "plate_initial_speeds": bad})
        assert response.status == 400, response.body
    assert calls == []
    assert not list(tmp_path.glob(".geologic-history/*"))


def test_production_route_archives_rates_identity_and_selected_foundations(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "REGISTRY", JobRegistry("painted-speed-tests", MemoryGate()))
    original = png(painting())
    payload = {"seed": 5, "height": 48, "duration_myr": 100,
               "step_myr": 10, "snapshot_interval_myr": 20,
               "plate_mask": "data:image/png;base64," + base64.b64encode(original).decode(),
               "plate_initial_speeds": [{"plate": 3, "speed_deg_myr": .2},
                                        {"plate": 9, "speed_deg_myr": 1.4}]}
    preview = dispatch_history_route("POST", "/api/geologic-history/initial-plates", worlds_root=str(tmp_path), body=payload)
    assert preview.status == 200
    response = dispatch_history_route("POST", "/api/geologic-history/run", worlds_root=str(tmp_path), body=payload)
    manifest = wait_for_history(tmp_path, response)
    assert manifest["config"]["plate_initial_speeds"] == [[3, .2], [9, 1.4]]
    motion = manifest["painted_plate_motion"]
    assert motion["method"] == "painted-angular-speeds-v2"
    assert "reassembly" in motion["scope"]
    root = tmp_path / ".geologic-history" / manifest["id"]
    assert hashlib.sha256((root / "initial_plates.png").read_bytes()).hexdigest() == hashlib.sha256(original).hexdigest()
    with np.load(root / "history_data.npz") as arrays:
        first_ids = arrays["s000_plate_id"]
        speeds = arrays["s000_plate_speed_deg_myr"]
        assert speeds[first_ids[24, 40]] == .2
        assert speeds[first_ids[24, 10]] == 1.4
        assert motion["model_to_painted_plate"][first_ids[24, 40]] == 3
        assert motion["model_to_painted_plate"][first_ids[24, 10]] == 9
        selected_before = arrays["s001_plate_speed_deg_myr"].copy()
    before_hash = hashlib.sha256((root / "history_data.npz").read_bytes()).hexdigest()
    foundation = gh.select_saved_foundation(str(root), 20)
    assert foundation["painted_plate_motion"] == motion
    loaded = gh.load_foundation(str(root / "selected_foundation.json"))
    np.testing.assert_array_equal(loaded.plate_speed_deg_myr, selected_before)
    assert hashlib.sha256((root / "history_data.npz").read_bytes()).hexdigest() == before_hash
    assert hashlib.sha256((root / "initial_plates.png").read_bytes()).hexdigest() == hashlib.sha256(original).hexdigest()


@pytest.mark.parametrize('rows', [None, {'3': .5}])
def test_config_requires_bounded_sequence_metadata(rows):
    with pytest.raises(ValueError, match='list of at most 80'):
        config(rows)


def test_numpy_scalar_ids_and_rates_round_trip_saved_config():
    cfg = config(((np.int64(3), np.float64(.125)),))
    saved = json.loads(json.dumps(gh._config_dict(cfg)))
    assert saved['plate_initial_speeds'] == [[3, .125]]
    restored = gh.CycleConfig(**saved).validate()
    assert restored.plate_initial_speeds == [[3, .125]]


def _stripes():
    ids = np.zeros((48, 96), dtype=np.int16)
    for k in range(8):
        ids[:, k * 12:(k + 1) * 12] = k + 1
    return ids


def _stripe_crust():
    crust = np.zeros((48, 96), bool)
    crust[12:36, 14:34] = True
    return crust


def test_a_painted_plate_keeps_the_heading_it_was_given_until_it_welds():
    def run(hints):
        cfg = replace(gh.CycleConfig(), width=96, height=48, n_plates=8, seed=5,
                      duration_myr=150, step_myr=10, snapshot_interval_myr=10,
                      plate_mask="initial_plates.png", plate_hints=hints).validate()
        cycle = gh.GeologicCycle(cfg, _stripe_crust(), _stripes())
        index = cycle.painted_numbers.index(7)
        history = cycle.run()
        first = history.snapshots[0].plate_euler_xyz[index]
        turns = []
        for snap in history.snapshots:
            alone = int(np.sum(snap.plate_group_id == snap.plate_group_id[index])) == 1
            turn = float(np.degrees(np.arccos(np.clip(snap.plate_euler_xyz[index] @ first, -1, 1))))
            turns.append((alone, turn))
        return turns

    # Stripe 7, open sea from 90 to 135 degrees east: the author sends it north.
    held = run(((0.0, 110.0, 0.0),))
    free = run(())
    # Until its first weld; a block that welds and rifts again sets off on
    # the rift's course.
    alone = []
    for single, turn in held:
        if not single:
            break
        alone.append(turn)
    assert len(alone) >= 8
    assert max(alone) < 1e-6, "a plate on its own keeps the author's course"
    assert max(turn for _single, turn in free[:len(alone)]) > 5.0, \
        "without a heading the mantle turns the same plate"


def test_the_reassembly_cruises_at_the_speed_the_author_gave_a_plate():
    def steered(speeds):
        cfg = replace(gh.CycleConfig(), width=96, height=48, n_plates=8, seed=5,
                      plate_mask="initial_plates.png", plate_initial_speeds=speeds,
                      mantle_model="scripted").validate()
        cycle = gh.GeologicCycle(cfg, _stripe_crust(), _stripes())
        index = cycle.painted_numbers.index(2)
        cycle.plate_speed_deg_myr[index] = 0.5
        cycle._steer_motions(cfg.convergence_start_myr)
        return cycle.plate_speed_deg_myr[index]

    # The summons used to cruise every block at 0.72 deg/Myr or more.
    assert steered(((2, 0.1),)) < 0.5 < steered(())
