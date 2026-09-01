"""Small real-pipeline regressions for failures unit fixtures cannot expose."""

import json
from dataclasses import replace

from generate import build_world
from world.config import CONFIG
from world.scientific_validation import validate_saved_archive


def test_generated_world_lake_topology_matches_health_report(tmp_path):
    cfg = replace(
        CONFIG,
        seed=24681357,
        width=180,
        height=90,
        out_dir=str(tmp_path),
        moisture_iterations=20,
        current_iterations=40,
        erosion_passes=1,
        n_cradles=4,
        n_secondary=6,
        n_towns=40,
        fantasy_enabled=False,
    )
    build_world(cfg, atlas_enabled=False)

    validation = validate_saved_archive(tmp_path / "world_data.npz")
    assert validation["passed"], validation

    health = json.loads(
        (tmp_path / "simulation_health.json").read_text(encoding="utf-8"))
    lake_check = next(
        check for check in health["checks"]
        if check["id"] == "hydrology.lake_outlets")
    graph = json.loads(
        (tmp_path / "hydrology_graph.json").read_text(encoding="utf-8"))

    assert graph["lakes"]
    assert lake_check["status"] == "pass"
    assert lake_check["evidence"]["invalid_outlets"] == 0
    for lake in graph["lakes"]:
        assert bool(lake["hydrologically_open"]) == (lake["outlet"] is not None)
