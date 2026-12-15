"""An accepted private Shape revision reaches the native generation stages."""
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest

from tests.test_candidate_ground import _spec
from tests.test_candidate_selection import _call, _open
from tests.test_studio_job_routes import _dispatch
from world import candidate_build as build, job_runners, override
from world.candidate_ground import prepare_ground, ground_frame
from world.candidate_replay import replay
from world.candidate_selection import selection
from world.candidate_transforms import Conflict
from world.thesis_places import read_places


def cut():
    return dict(id="cut", kind="erase", radius_m=5000, height_m=-100,
                points=[[0, 78000000], [0, -78000000]])


def test_acceptance_binds_source_and_operations_before_queueing(tmp_path):
    first = _open(choice_id=999)
    page = _call(first).body
    history = dict(source=page["source"], frame=page["frame"], version=1, operations=[cut()])
    accepted = _call(dict(first, revision=2, history=history)).body["candidate_shape"]
    assert accepted["revision"] == 2
    assert "candidate_shape" not in _call(dict(first, revision=3, history=dict(history, operations=[]))).body
    _call(dict(action="close", session=first["session"], revision=4))
    body = dict(seed=636, tier="sketch", preset="balanced", atlas=False, candidate_shape=accepted,
                candidate=dict(seed=636, choice_id=999))
    response, launcher = _dispatch(tmp_path, "/api/generate", body)
    assert response.status == 200
    with patch.object(job_runners, "run_generation") as run:
        launcher.launches[0].runner("handle")
    assert run.call_args.args[1].candidate_shape == accepted
    for changes in [dict(seed=7), dict(candidate=None), dict(overrides={"gravity": 4}),
                    dict(candidate_shape=dict(accepted, digest="bad")),
                    dict(candidate_shape=dict(accepted, revision=True)),
                    dict(candidate_shape=dict(accepted, operations=[])),
                    dict(candidate_shape=dict(accepted, operations=[dict(cut(), height_m=-2)]))]:
        response, launcher = _dispatch(tmp_path, "/api/generate", body | changes)
        assert response.status == 400 and not launcher.launches


def example(root, seed=636, *, regions=False, layer=None, width=96):
    changes = dict(seed=seed)
    if regions:
        changes["brief"] = dict(region_briefs=[
            p["region"] for p in read_places("a strait in the east")["proposals"]])
    spec = replace(_spec(root, **changes), fit_grid=(width, width // 2))
    point = prepare_ground(spec)
    source = "a" * 64
    history = dict(version=1, source=source, frame=ground_frame(point), operations=[cut()])
    record = build.accept(history, 1, layer)
    folder = Path(spec.out_dir)
    folder.mkdir()
    cfg, brief, *_ = job_runners.compose_config(spec, spec.out_dir)
    cfg, _ = job_runners.effective_grid(spec, cfg)
    job_runners.materialise_brief_ground(spec, brief, spec.out_dir)
    return cfg, point, record


def simulate(cfg):
    native = {}

    def capture(ctx, stage, point):
        if stage == "tec":
            native.update(elevation=point.elev.copy(), frame=ground_frame(point))

    with patch("world.stage_points.capture", side_effect=capture), \
            patch.object(override, "_finish_ground", return_value=None) as finished, \
            patch.object(override, "_simulate_world", side_effect=override._simulate_terrain), \
            patch.object(override, "_publish_world", return_value={}):
        override.generate_world(cfg, log_callback=lambda line: None)
    ground = finished.call_args.args[1]
    ground.native = native
    return ground


@pytest.mark.parametrize("seed,regions", [(636, True), (1543, False)])
def test_native_cut_survives_region_terrain_ice_and_delta_passes(tmp_path, seed, regions):
    from world import coastal_forms
    cfg, point, record = example(tmp_path / "worlds", seed, regions=regions)
    assert bool(point.nudges) == regions
    plain = simulate(cfg)
    assert not getattr(plain, "candidate_report", None)
    build.install(cfg.out_dir, record)
    expected = replay(point.tec.grid, point.elev, selection(point.tec.grid, point.land, record["source"]),
                      record["source"], record["operations"])
    channel = expected.elevation == -100
    assert np.any(plain.land & channel)
    with patch.object(coastal_forms, "form_coast", wraps=coastal_forms.form_coast) as coast, \
            patch.object(override, "apply_elevation_nudges", wraps=override.apply_elevation_nudges) as sculpt:
        edited = simulate(cfg)
    assert sculpt.call_count == int(regions)
    assert not edited.land[channel].any()
    assert coast.call_args.kwargs["blocked"][channel].all()
    assert not edited.glacial.fjord_sea[channel].any()
    report = edited.candidate_report
    assert report["protected_cells"] >= int(channel.sum()) and report["lost_cells"] == 0
    assert report["digest"] == record["digest"]
    np.testing.assert_array_equal(edited.tec.land, expected.land)
    np.testing.assert_array_equal(edited.native["elevation"], expected.elevation)
    assert edited.native["frame"]["ground_hash"] == report["ground_hash"]


def test_changed_native_frame_is_rejected_before_climate(tmp_path):
    cfg, _, record = example(tmp_path / "worlds")
    build.install(cfg.out_dir, record)
    with pytest.raises(Conflict, match="frame"):
        simulate(replace(cfg, seed=17))


def test_broken_coast_names_the_cell_and_later_edits_can_replace_it():
    from types import SimpleNamespace
    land = np.array([[False, True]])
    shape = SimpleNamespace(mask=np.ones_like(land), land=land, report={})
    with pytest.raises(Conflict, match="topology:1,0"):
        build.verify(shape, np.zeros_like(land))
    build.protect(SimpleNamespace(shape=shape), np.array([[-1., 1.]]), np.array([[-1., -2.]]), None)
    assert build.verify(shape, np.zeros_like(land))["protected_cells"] == 1


def test_rv2a_post_shape_layer_reaches_river_grading_and_hydrology(tmp_path):
    layer = dict(schema_version=1, revision=2, rivers=[
        dict(id="first", name="Vale", nodes=[dict(lon=8., lat=4.), dict(lon=0., lat=4.)])])
    cfg, _, record = example(tmp_path / "worlds", layer=layer)
    build.install(cfg.out_dir, record)
    from world import river_guide
    with patch.object(river_guide, "shape_ground", wraps=river_guide.shape_ground) as grade:
        ground = simulate(cfg)
    assert ground.candidate_report["rivers"] == 1
    line, = ground.feature_removals
    assert line["source_revision"] == 2 and line["spline_nodes"] == [[8., 4.], [0., 4.]]
    assert grade.call_args_list[0].args[3] == [line]


def test_shallow_delta_fan_cannot_close_cut():
    from types import SimpleNamespace
    from tests.test_delta_building import _coast, _flat, APEX, MOUTH
    from world.delta_building import build_deltas
    grid, z, land = _coast(20.)
    volume = 14 * grid.cell_area_km2[MOUTH] * 1e6 * 24
    hydro = SimpleNamespace(deltas=[dict(row=MOUTH[0], col=MOUTH[1], apex=_flat(APEX),
                                        volume_m3=volume, drainage_km2=2e6,
                                        reach_km=190., sediment_mt_yr=500.)])
    assert build_deltas(grid, hydro, z, land)["land"][MOUTH]
    lon = round(grid.lon_deg[MOUTH[1]] * 1e6)
    stroke = dict(cut(), points=[[lon, -500000], [lon, -5500000]], height_m=-21)
    result = replay(grid, z, selection(grid, land, "test"), "test", [stroke])
    mask = result.elevation != z
    held = build.protect(SimpleNamespace(shape=SimpleNamespace(mask=mask)), result.elevation,
                         result.elevation, None)
    final = build_deltas(grid, hydro, result.elevation, result.land, blocked=held.mask)
    assert not final["land"][MOUTH] and not final["land"][mask].any()
