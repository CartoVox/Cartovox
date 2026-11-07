"""The planet's rainfall and temperature changed on a built world keep its terrain.

A Delta V14 tester asked for a way "to adjust climate post-build, like add in
rainfall onto the entire globe". The Climate panel asks for a change of the
planet's water budget in per cent and of its temperature in degrees
(world/climate_lab.py); applying them rebuilds the world from the climate on
the terrain it has (world/climate_rebuild.py), so the heights stay to the byte
while the rain, rivers, lakes, biomes and peoples follow.
"""

from __future__ import annotations

import dataclasses
import json
import os
import shutil
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from world import climate_lab as lab
from world import stage_checkpoint as checkpoint
from world.config import CONFIG

from tests.test_stage_checkpoint_terrain import _Reads, _ctx, _recording

#: The saved fields that are the terrain: none may move when only the
#: climate changes.
TERRAIN = ("elevation", "land", "coastal_form_m", "outlet_incision_m", "delta_built_ground",
           "drainage_terrain_before_m", "drainage_terrain_delta_m", "glacial_erosion_m",
           "glacial_deposition_m", "coastal_wear_m", "plate_id", "landmass_id")


# ---------------------------------------------------------------------------
# The settings and their key
# ---------------------------------------------------------------------------

def test_rainfall_and_temperature_are_their_own_key_component(tmp_path):
    base = checkpoint.terrain_inputs(_ctx(tmp_path))
    for field, value in {"global_mean_precip_mm": 1650.0, "atmospheric_greenhouse_c": 3.0}.items():
        moved = checkpoint.terrain_inputs(_ctx(tmp_path, dataclasses.replace(CONFIG, **{field: value})))
        assert moved["config"] == base["config"], field
        assert moved["climate"] != base["climate"], field
    tilted = checkpoint.terrain_inputs(_ctx(tmp_path, dataclasses.replace(CONFIG, axial_tilt_deg=31.0)))
    assert tilted["config"] != base["config"] and tilted["climate"] == base["climate"]
    assert checkpoint.CLIMATE_ONWARD_FIELDS <= {f.name for f in dataclasses.fields(CONFIG)}


#: A disc whose warmest ring is moved (world/disc_shape.py): its rings are
#: read from the climate on as well.
DISC = {"world_shape": "disc", "disc_rim_deg": 70.0, "disc_warm_ring_deg": 35.0,
        "disc_climate_scale": 2.5714}


@pytest.mark.parametrize("shape", [{}, DISC], ids=["globe", "disc"])
def test_nothing_before_the_first_climate_solve_reads_them(tmp_path, monkeypatch, shape):
    """The proof behind keeping the terrain: record every setting read from
    tectonics to the moment the first climate is solved."""
    from world import override
    from world.generation_policy import story_config
    from world.progress import FULL_PIPELINE, Progress
    from world.sphere import Grid

    class Reached(BaseException):
        pass

    def stop(*_args, **_kwargs):
        raise Reached()

    monkeypatch.setattr(override, "Climate", stop)
    cfg = dataclasses.replace(CONFIG, seed=5, width=64, height=32, out_dir=str(tmp_path),
                              moisture_iterations=10, current_iterations=20, erosion_passes=1,
                              **shape)
    ctx = SimpleNamespace(
        generation=False, seed=5, out_dir=str(tmp_path), cfg=_recording(cfg),
        grid=Grid(cfg.width, cfg.height, cfg.radius_km), overrides_data={},
        terrain_protection=None, previous_summary={}, names_before=None,
        step=lambda *_a, **_k: None, prog=Progress(FULL_PIPELINE, None), local_paths={},
        emit_preview=None)
    ctx.story_cfg = story_config(cfg)
    ctx.story_seed = int(ctx.story_cfg.seed)
    _Reads.names = set()
    _Reads.on = True
    try:
        with pytest.raises(Reached):
            override._simulate_terrain(ctx)
    finally:
        _Reads.on = False
    assert "seed" in _Reads.names and "erosion_passes" not in checkpoint.CLIMATE_ONWARD_FIELDS
    onward = checkpoint.CLIMATE_ONWARD_FIELDS | set(checkpoint.DISC_RING_FIELDS)
    assert not _Reads.names & onward, sorted(_Reads.names & onward)
    if shape:
        assert "disc_rim_deg" in _Reads.names


def test_a_rainfall_change_is_a_share_of_the_planets_water_budget():
    cfg = dataclasses.replace(CONFIG, global_mean_precip_mm=1100.0)
    fields, changed, rejected = lab.requested_changes(cfg, {lab.RAINFALL_CHANGE: 50})
    assert not rejected and fields == {"global_mean_precip_mm": 1650.0}
    assert changed[lab.RAINFALL_CHANGE]["change"] == 50.0
    assert lab.change_label(changed) == "Climate: global rainfall +50%"
    fields, changed, _ = lab.requested_changes(cfg, {lab.RAINFALL_CHANGE: -25,
                                                     lab.TEMPERATURE_CHANGE: 2})
    assert fields == {"global_mean_precip_mm": 825.0, "atmospheric_greenhouse_c": 2.0}
    assert lab.change_label(changed) == "Climate: global rainfall −25%, global temperature +2 °C"
    for asked in (-60, 101, "wet", True, float("nan")):
        _, _, rejected = lab.requested_changes(cfg, {lab.RAINFALL_CHANGE: asked})
        assert lab.RAINFALL_CHANGE in rejected, asked
    _, _, rejected = lab.requested_changes(
        cfg, {lab.RAINFALL_CHANGE: 10, "global_mean_precip_mm": 900})
    assert "global_mean_precip_mm" in rejected
    _, _, rejected = lab.requested_changes(
        dataclasses.replace(cfg, global_mean_precip_mm=0.0), {lab.RAINFALL_CHANGE: 10})
    assert lab.RAINFALL_CHANGE in rejected


def test_a_review_says_whether_the_terrain_stood_still():
    before = {"land_rain_mm": 990.0, "desert_share": 0.09, "terrain": "a"}
    after = {"land_rain_mm": 1370.0, "desert_share": 0.06, "terrain": "a"}
    review = lab.climate_review(before, after, label="Climate: global rainfall +50%")
    assert review["terrain_kept"]
    assert [row["key"] for row in review["rows"]] == ["land_rain_mm", "desert_share"]
    assert not lab.climate_review(before, dict(after, terrain="b"))["terrain_kept"]


# ---------------------------------------------------------------------------
# A real world: the climate solved again on its terrain
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def library(tmp_path_factory):
    root = tmp_path_factory.mktemp("climate-rebuild")
    previous = os.environ.get("CARTOVOX_DATA_DIR")
    os.environ["CARTOVOX_DATA_DIR"] = str(root / "data")
    try:
        from generate import build_world
        built = root / "built"
        build_world(dataclasses.replace(
            CONFIG, seed=7, width=180, height=90, out_dir=str(built), moisture_iterations=20,
            current_iterations=40, erosion_passes=1, n_cradles=4, n_secondary=6, n_towns=40),
            atlas_enabled=False)
        live = root / "live"

        def rebuild(source: Path, name: str, settings=None):
            from world.override import resimulate_with_overrides
            shutil.rmtree(live, ignore_errors=True)
            shutil.copytree(source, live)
            config_path = live / "world_config.json"
            config = json.loads(config_path.read_text())
            config.update(settings or {})
            config_path.write_text(json.dumps(config))
            log = []
            stats = resimulate_with_overrides("probe", int(config["seed"]), "balanced", {},
                                              output_dir=str(live), register=False,
                                              name_continuity=True, log_callback=log.append)
            target = root / name
            shutil.rmtree(target, ignore_errors=True)
            os.rename(live, target)
            return target, "\n".join(log), stats

        yield SimpleNamespace(root=root, built=built, rebuild=rebuild)
    finally:
        if previous is None:
            os.environ.pop("CARTOVOX_DATA_DIR", None)
        else:
            os.environ["CARTOVOX_DATA_DIR"] = previous


def _fields(world: Path, names):
    with np.load(world / "world_data.npz") as data:
        return {name: np.array(data[name]) for name in names if name in data.files}


def test_more_rain_keeps_the_terrain_and_wets_the_world(library):
    config = json.loads((library.built / "world_config.json").read_text())
    budget = float(config["global_mean_precip_mm"])
    assert checkpoint.would_resume_climate(str(library.built),
                                           {"global_mean_precip_mm": budget * 1.5})[0]
    wet, log, stats = library.rebuild(library.built, "wet",
                                      {"global_mean_precip_mm": budget * 1.5})
    assert stats.get("rebuilt") == "climate", log
    assert "keeps the terrain and starts at the climate" in log
    assert "simulating the whole world" not in log
    before, after = _fields(library.built, TERRAIN), _fields(wet, TERRAIN)
    assert set(before) == set(after) and "elevation" in before
    for name in before:
        assert before[name].tobytes() == after[name].tobytes(), name
    first, second = lab.climate_measures(str(library.built)), lab.climate_measures(str(wet))
    assert second["terrain"] == first["terrain"]
    assert second["planet_rain_mm"] == pytest.approx(first["planet_rain_mm"] * 1.5, rel=0.01)
    assert second["land_rain_mm"] > first["land_rain_mm"] * 1.2
    assert second["desert_share"] <= first["desert_share"]
    assert second["forest_share"] >= first["forest_share"]
    summary = json.loads((wet / "world_summary.json").read_text())
    assert summary["climate_rebuild"]["settings"]["global_mean_precip_mm"] == budget * 1.5
    from world.publication import verify
    assert verify(wet)["verified"]
    # The ground stays for the next change of mind, which keeps it too.
    assert (wet / checkpoint.CACHE_DIR / checkpoint.TERRAIN_DATA_NAME).is_file()
    warm, log, stats = library.rebuild(wet, "warm", {"atmospheric_greenhouse_c": 2.0})
    assert stats.get("rebuilt") == "climate", log
    assert _fields(warm, ("elevation",))["elevation"].tobytes() == before["elevation"].tobytes()
    assert lab.climate_measures(str(warm))["land_temperature_c"] > second["land_temperature_c"]


def test_any_other_setting_still_simulates_the_whole_world(library):
    assert not checkpoint.would_resume_climate(str(library.built), {"axial_tilt_deg": 30.0})[0]
    _world, log, stats = library.rebuild(library.built, "tilted", {"axial_tilt_deg": 30.0})
    assert stats.get("rebuilt") != "climate"
    assert "starts at the climate" not in log
