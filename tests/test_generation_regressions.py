"""Small real-pipeline regressions for failures unit fixtures cannot expose."""

import json
from dataclasses import replace
import pytest

from generate import build_world
from world.config import CONFIG
from world.scientific_validation import validate_saved_archive, validate_saved_world


def test_new_world_publishes_states_and_counties_without_a_manual_lore_save(tmp_path, monkeypatch):
    import numpy as np
    from world import divisions, political_maps, provinces
    from world.map_catalog import build_map_catalog
    from world.publication import verify
    cfg = replace(CONFIG, seed=24681357, width=180, height=90, out_dir=str(tmp_path),
                  moisture_iterations=12, current_iterations=20, erosion_passes=1,
                  n_cradles=4, n_secondary=6, n_towns=40,
                  generate_city_maps=False, fantasy_enabled=False)
    build_world(cfg, atlas_enabled=False, prepare_deferred_atlas=False)
    first = provinces.read(str(tmp_path))
    deeper = divisions.read(str(tmp_path))
    assert first["provinces"] and deeper["depth"] == 2
    counties = next(entry["divisions"] for entry in deeper["levels"] if entry["level"] == 2)
    assert counties
    parents = {row["id"]: index for index, row in enumerate(first["provinces"])}
    with np.load(tmp_path / provinces.RASTER) as states, np.load(tmp_path / divisions.RASTER) as saved:
        for index, county in enumerate(counties):
            cells = saved["level2"] == index
            assert cells.any() and np.all(states["province"][cells] == parents[county["parent_id"]])
    record = json.loads((tmp_path / "publication_state.json").read_text())
    assert divisions.FILE in record["files"] and divisions.RASTER in record["files"]
    assert verify(tmp_path)["verified"]
    before = {name: (tmp_path / name).read_bytes() for name in
              (provinces.FILE, provinces.RASTER, divisions.FILE, divisions.RASTER)}

    def unexpected(*args, **kwargs):
        pytest.fail("Opening a new world must reuse its generated hierarchy")

    monkeypatch.setattr(provinces, "divide", unexpected)
    monkeypatch.setattr(divisions, "divide", unexpected)
    political_maps.ensure_saved(str(tmp_path))
    views = {row["id"]: row for row in build_map_catalog("test", str(tmp_path))["views"]}
    assert views["states"]["available"] and views["counties"]["available"]
    assert all((tmp_path / name).read_bytes() == data for name, data in before.items())
    assert verify(tmp_path)["verified"]
    assert (tmp_path / "codex/_generated/Divisions.md").is_file()


@pytest.mark.parametrize('numerical,summary', [(False, False), (False, True), (True, False)])
def test_replacing_a_world_cannot_publish_disabled_files_from_its_previous_build(tmp_path, numerical, summary):
    from world.publication import verify
    from world.upsample import scaled_source_cache_key
    cfg = replace(CONFIG, seed=60613, width=180, height=90, out_dir=str(tmp_path),
                  moisture_iterations=12, current_iterations=20, erosion_passes=1,
                  n_cradles=3, n_secondary=4, n_towns=12, generate_city_maps=False)
    build_world(cfg, atlas_enabled=False, prepare_deferred_atlas=False)
    before = {name: (tmp_path/name).read_bytes() for name in ('world_data.npz', 'world_summary.json')}
    notes = tmp_path / 'my-world-notes.md'
    notes.write_text('My own mythology stays here.')
    if not numerical and not summary:
        from world.override import resimulate_with_overrides
        config_path = tmp_path/'world_config.json'
        settings = json.loads(config_path.read_text())
        settings.update(seed=104729, save_npz=False, save_json=False)
        config_path.write_text(json.dumps(settings))
        resimulate_with_overrides('optional-outputs', 104729, 'balanced', {},
            output_dir=str(tmp_path), register=False, reuse_checkpoint=False)
    else:
        build_world(replace(cfg, seed=104729, save_npz=numerical, save_json=summary),
                    atlas_enabled=False, prepare_deferred_atlas=False)
    assert verify(tmp_path)['verified']
    record = json.loads((tmp_path/'publication_state.json').read_text())
    for name, enabled in (('world_data.npz', numerical), ('world_summary.json', summary)):
        assert (tmp_path/name).exists() == enabled
        if enabled:
            assert (tmp_path/name).read_bytes() != before[name]
        else:
            assert (tmp_path/record['retired_outputs'][name]).read_bytes() == before[name]
            assert name not in record['files']
    if not numerical:
        with pytest.raises(FileNotFoundError, match='required to re-render'):
            scaled_source_cache_key(str(tmp_path), 'relief', 2)
    assert notes.read_text() == 'My own mythology stays here.'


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
    from world.publication import verify
    assert verify(tmp_path)["verified"], verify(tmp_path)

    validation = validate_saved_archive(tmp_path / "world_data.npz")
    assert validation["passed"], validation
    assert validation["archive_schema_version"] == 2
    assert not validation["counts"]["warning"]
    import numpy as np
    from world.scientific_validation import validate_archive_fields
    with np.load(tmp_path / "world_data.npz") as data:
        archive_fields = {name: data[name] for name in data.files}
    archive_fields.pop("climate_coupling_schema")
    assert not validate_archive_fields(archive_fields)["passed"]
    # The same missing group is legitimate in an actual older v1 archive.
    archive_fields["archive_schema_version"] = np.array(1, dtype=np.int16)
    assert validate_archive_fields(archive_fields)["passed"]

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

    saved_validation = validate_saved_world(tmp_path)
    assert saved_validation["passed"], saved_validation
    saved_checks = {row["id"]: row for row in saved_validation["checks"]}
    assert saved_checks['lore.military_evidence']['status'] == 'pass', saved_checks['lore.military_evidence']
    for identifier in ("hydrology.downstream_graph",
                       "hydrology.downhill_flow_filled_elevation",
                       "hydrology.downhill_flow_routing_elevation"):
        assert saved_checks[identifier]["status"] == "pass", saved_checks[identifier]
    assert saved_checks["hydrology.downhill_flow_filled_elevation"]["evidence"][
        "exception_count"] == 0

    # Rename and edit once, without requiring a second lore save to repair
    # resource names/fingerprints. Every written view follows the same goods.
    from world.lore_override import save_lore_overrides, reapply_to_world
    from world.economic_validation import check_saved_economy
    save_lore_overrides(str(tmp_path), {"renames": {"cities": {"C1": "Proofhaven"}},
        "markets": {"edits": {"market_C1": {"added": ["gold"], "notes": "Retained author note"}}}})
    lore = reapply_to_world(str(tmp_path))
    economic = check_saved_economy(tmp_path)
    assert economic.status == "pass", economic
    market = next(row for row in lore["markets"] if row["id"] == "market_C1")
    resource = next(row for row in lore["trade"]["resources"] if row["market_id"] == market["id"])
    assert market["name"] == resource["location"] == "Proofhaven"
    assert market["notes"] == "Retained author note" and "gold" in market["supply"]
    assert resource["name"] in (tmp_path / "codex/_generated/Trade_and_Economy.md").read_text()
    assert any(resource["name"] in path.read_text() for path in (tmp_path / "handbooks").glob("*.md"))

    # A new world may not lose its provenance and then claim legacy status.
    (tmp_path / "moisture_provenance.json").unlink()
    missing_evidence = validate_saved_world(tmp_path)
    assert not missing_evidence["passed"]
    assert any(row["id"] == "companion.moisture_provenance" and row["status"] == "error"
               for row in missing_evidence["checks"])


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
