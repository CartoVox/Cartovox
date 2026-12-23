"""Age my world: a Deep Time history whose first era is a built globe.

One small real world is built once; every check copies it. The source world
must come out of every flow byte for byte as it went in.
"""
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import shutil

import numpy as np
import pytest

from studio_routes.geologic_history import dispatch_history_route
from world import geologic_history_jobs as jobs
from world.geologic_checkpoint import load_checkpoint
from world.geologic_from_world import (
    coarse_world, history_config, land_iou, planet_settings, require_globe,
    seed_cycle, world_source)
from world.geologic_history import OCEANIC, CONTINENTAL
from world.jobs import JobRegistry, MemoryGate

from test_geologic_history_jobs import wait_for_history


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    root = tmp_path_factory.mktemp("age-world")
    previous = os.environ.get("CARTOVOX_DATA_DIR")
    os.environ["CARTOVOX_DATA_DIR"] = str(root / "data")
    try:
        from generate import build_world
        from world.config import CONFIG
        from world.manifest import ensure_manifest
        world = root / "pristine"
        ensure_manifest(str(world), world_id="pristine", seed=7, project_status="generating")
        build_world(replace(CONFIG, seed=7, width=192, height=96, out_dir=str(world),
                            moisture_iterations=20, current_iterations=40, erosion_passes=1,
                            n_cradles=4, n_secondary=6, n_towns=40), atlas_enabled=False)
        yield world
    finally:
        if previous is None:
            os.environ.pop("CARTOVOX_DATA_DIR", None)
        else:
            os.environ["CARTOVOX_DATA_DIR"] = previous


def _copy(built, root: Path, name="source") -> Path:
    target = root / name
    shutil.copytree(built, target)
    return target


def _digest(folder: Path) -> dict:
    return {str(path.relative_to(folder)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(folder.rglob("*")) if path.is_file()}


def _edit_config(world: Path, **values):
    path = world / "world_config.json"
    config = json.loads(path.read_text(encoding="utf-8"))
    config.update(values)
    path.write_text(json.dumps(config), encoding="utf-8")


def test_era_zero_is_the_world_its_plates_crust_and_motions(built):
    cfg = history_config(str(built), extra_myr=100, height=120)
    cycle, fidelity = seed_cycle(str(built), cfg)
    state = cycle.state
    coarse = coarse_world(str(built), 120)
    # The coast on the history grid is the world's, cell for cell, and read
    # back at the world's own cells it is the world's coast.
    assert fidelity["era0_land_iou"] == 1.0
    assert land_iou(state.relative_elevation_m > 0.0, coarse["land"]) == 1.0
    assert fidelity["era0_land_iou_world_grid"] >= 0.9
    # Every plate survives, each one piece, nearly every cell on its plate.
    assert fidelity["plates_history"] == fidelity["plates_world"] >= 2
    assert fidelity["plate_agreement"] >= 0.95
    assert fidelity["plates_with_saved_motion"] == fidelity["plates_history"]
    # The world's continental crust is the history's.
    assert np.array_equal(state.crust_kind == CONTINENTAL, coarse["continental"])
    # Each plate turns about the world's own pole, at a history speed.
    with open(built / "tectonic_provenance.json", encoding="utf-8") as stream:
        saved = {row["id"]: row for row in json.load(stream)["plates"]}
    for index, number in enumerate(cycle.painted_numbers):
        pole = saved[number - 1]["euler_pole"]
        lat, lon = np.radians(pole["latitude_deg"]), np.radians(pole["longitude_deg"])
        expected = [np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)]
        assert np.allclose(cycle.plate_euler_xyz[index], expected, atol=1e-6)
    assert np.all((cycle.plate_speed_deg_myr >= cfg.plate_speed_min_deg_myr - 1e-9)
                  & (cycle.plate_speed_deg_myr <= cfg.plate_speed_max_deg_myr + 1e-9))
    # The sea floor holds its depth: each oceanic cell's age and thickness
    # put its isostatic level where the world had it.
    ocean = (state.crust_kind == OCEANIC) & (state.elevation_m > -6000.0)
    age, thick = state.crust_age_myr[ocean], state.crust_thickness_km[ocean]
    base = -2500.0 - 155.0 * np.sqrt(age) + np.maximum(thick - 7.0, 0.0) * 185.0
    assert np.median(np.abs(base - state.elevation_m[ocean])) < 5.0


def test_a_coarser_grid_keeps_the_coast_recognisable(built):
    """Downsampling a finer world: each coarse cell is land where most of
    the world under it is, and the coast read back at the world's cells
    still agrees with the world's."""
    cfg = history_config(str(built), extra_myr=100, height=120)
    cfg = replace(cfg, height=48, width=96)
    _cycle, fidelity = seed_cycle(str(built), cfg)
    assert fidelity["era0_land_iou"] == 1.0
    assert fidelity["era0_land_iou_world_grid"] >= 0.8


def test_the_run_starts_where_the_world_is(built):
    """The first eras move the coast only as far as the plates carry it:
    with the plates held still, the ground and the sea stay put."""
    cfg = history_config(str(built), extra_myr=100, height=120)
    cycle, _fidelity = seed_cycle(str(built), cfg)
    start = cycle.state.relative_elevation_m > 0.0
    cycle.plate_speed_deg_myr[:] = 0.0
    cycle.plate_base_speed[:] = 0.0
    cycle.step(5.0)
    assert land_iou(cycle.state.relative_elevation_m > 0.0, start) >= 0.95


def test_the_planet_settings_come_from_the_world(built, tmp_path):
    world = _copy(built, tmp_path)
    _edit_config(world, star_luminosity_solar=0.8, orbital_distance_au=0.9,
                 day_length_hours=30.0, radius_km=5200.0, axial_tilt_deg=31.0, seed=4242)
    cfg = history_config(str(world), extra_myr=300, height=180)
    assert (cfg.star_luminosity_solar, cfg.orbital_distance_au) == (0.8, 0.9)
    assert (cfg.day_length_hours, cfg.radius_km, cfg.seed) == (30.0, 5200.0, 4242)
    assert cfg.obliquity_mean_deg == 31.0
    assert (cfg.duration_myr, cfg.lookahead_myr, cfg.height, cfg.width) == (300.0, 0.0, 180, 360)
    settings = planet_settings(str(world))
    assert settings["star_luminosity_solar"] == 0.8 and settings["radius_km"] == 5200.0
    assert "seed" not in settings and "target_land_fraction" not in settings
    with pytest.raises(ValueError, match="100, 200, 300 or 400"):
        history_config(str(world), extra_myr=150)


def test_only_globes_can_be_aged_and_say_why(built, tmp_path):
    world = _copy(built, tmp_path, "disc")
    _edit_config(world, world_shape="disc")
    row = world_source(str(world), "disc")
    assert not row["supported"] and "aren't supported yet" in row["reason"]
    with pytest.raises(ValueError, match="Only globe worlds"):
        require_globe(str(world), "disc")
    listing = dispatch_history_route("GET", "/api/geologic-history/world-sources",
                                     worlds_root=str(tmp_path)).body
    assert [(row["id"], row["supported"]) for row in listing["worlds"]] == [("disc", False)]
    refused = dispatch_history_route("POST", "/api/geologic-history/from-world",
                                     worlds_root=str(tmp_path),
                                     body={"world_id": "disc", "extra_myr": 100})
    assert refused.status == 400 and "Only globe worlds" in refused.body["error"]
    assert not (tmp_path / ".geologic-history").exists()


def test_a_disc_kept_as_a_region_world_is_refused_as_a_disc(built, tmp_path, monkeypatch):
    import world.geologic_from_world as source
    world = _copy(built, tmp_path, "plate")
    manifest = json.loads((world / "world.json").read_text()) if (world / "world.json").is_file() else {}
    (world / "world.json").write_text(json.dumps({**manifest, "region_world": {"name": "Plate"}}))
    monkeypatch.setattr(source, "disc_of", lambda _dir: {"radius_km": 4000})
    row = world_source(str(world), "plate")
    assert (row["shape"], row["supported"]) == ("disc", False) and "disc" in row["reason"]
    monkeypatch.setattr(source, "disc_of", lambda _dir: None)
    assert world_source(str(world), "plate")["reason"].startswith("Region worlds")


def test_aging_publishes_a_history_and_leaves_the_world_untouched(built, tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "REGISTRY", JobRegistry("test_age_world", MemoryGate()))
    world = _copy(built, tmp_path)
    before = _digest(world)
    response = dispatch_history_route("POST", "/api/geologic-history/from-world",
                                      worlds_root=str(tmp_path),
                                      body={"world_id": "source", "extra_myr": 100, "height": 120})
    history = wait_for_history(tmp_path, response, timeout=180)
    assert [row["age_myr"] for row in history["snapshots"]] == [float(age) for age in range(0, 101, 10)]
    # An aged world starts wherever it was, not as a supercontinent.
    assert history["snapshots"][0]["phase"] != "assembled supercontinent" or \
        history["snapshots"][0]["metrics"]["largest_continental_component_share"] >= 0.75
    aged = history["aged_from"]
    assert aged["world_id"] == "source" and aged["extra_myr"] == 100.0
    assert aged["fidelity"]["era0_land_iou"] == 1.0
    assert aged["fidelity"]["era0_land_iou_world_grid"] >= 0.9
    assert history["selected_foundation"]["selected_age_myr"] == 100.0
    assert history["continuation"]["available"] is True
    folder = tmp_path / ".geologic-history" / history["id"]
    assert (folder / "initial_plates.png").is_file() and (folder / "initial_continent.png").is_file()
    load_checkpoint(str(folder))
    # Era 0 of the saved history is the world's coast on the history grid.
    coarse = coarse_world(str(world), 120)
    with np.load(folder / "history_data.npz") as saved:
        era0 = saved["s000_elevation_m"] > 0.0
    assert land_iou(era0, coarse["land"]) == 1.0
    # Keeping another era repackages it as a foundation; the world is the
    # same file for file.
    kept = dispatch_history_route("POST", f"/api/geologic-history/{history['id']}/select",
                                  worlds_root=str(tmp_path), body={"age_myr": 40})
    assert kept.status == 200 and kept.body["foundation"]["selected_age_myr"] == 40.0
    listing = dispatch_history_route("GET", "/api/geologic-histories", worlds_root=str(tmp_path)).body
    assert listing["histories"][0]["aged_from"] == aged["world_name"]
    assert not listing["histories"][0]["painted_plates"]
    assert _digest(world) == before
