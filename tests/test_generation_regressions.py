"""Small real-pipeline regressions for failures unit fixtures cannot expose."""

import json
from dataclasses import replace

from generate import build_world
from world.config import CONFIG
from world.scientific_validation import validate_saved_archive, validate_saved_world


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

    saved_checks = {row["id"]: row for row in validate_saved_world(tmp_path)["checks"]}
    for identifier in ("hydrology.downstream_graph",
                       "hydrology.downhill_flow_filled_elevation",
                       "hydrology.downhill_flow_routing_elevation"):
        assert saved_checks[identifier]["status"] == "pass", saved_checks[identifier]
    assert saved_checks["hydrology.downhill_flow_filled_elevation"]["evidence"][
        "exception_count"] == 0


def test_city_maps_can_be_deferred_without_removing_settlements(tmp_path, monkeypatch):
    def must_not_draw(*args, **kwargs):
        raise AssertionError('Automatic city map drawing was disabled')
    monkeypatch.setattr('world.city_plans.build_city_plans', must_not_draw)
    cfg = replace(CONFIG, seed=24681357, width=180, height=90, out_dir=str(tmp_path),
                  moisture_iterations=20, current_iterations=40, erosion_passes=1,
                  n_cradles=4, n_secondary=6, n_towns=40, fantasy_enabled=False,
                  generate_city_maps=False)
    stats = build_world(cfg, atlas_enabled=False)
    assert stats['city_maps_deferred'] and stats['city_plans'] == []
    assert stats['cradles'] and stats['names']['cities'] and stats['lore']['realms']
    saved = json.loads((tmp_path / 'world_config.json').read_text())
    assert saved['generate_city_maps'] is False
    assert not (tmp_path / 'city_plans').exists()
