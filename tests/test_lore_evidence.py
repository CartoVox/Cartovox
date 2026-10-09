"""A geographic claim must survive independent saved-source checks."""
import json
from types import SimpleNamespace

import numpy as np
import pytest

from world.export import export_geojson
from world.lore_evidence import check_saved_lore
from world.transport_facts import write_transport_source
from test_transport_facts import example


@pytest.fixture
def saved(tmp_path):
    forge, _ = example()
    forge.settle.realm = np.full((4, 8), -1, np.int16)
    forge.settle.realm[1, 0], forge.settle.realm[1, 7] = 0, 1
    forge.settle.roads = [np.array([[1, 0], [1, 7]])]
    forge.settle.road_ends = [["C1", "C2"]]
    realms = forge._generate_realms([])
    lore = {"geographic_evidence_version": 1, "realms": realms,
            "trade": forge._generate_trade_and_resources(realms)}
    docs = {"world_lore.json": lore, "world_summary.json": {"names": forge.names},
            "world_config.json": {"radius_km": forge.settle.g.radius_km}}
    write_transport_source(tmp_path, forge.settle, forge.settle.g, forge.names)
    for name, contents in docs.items():
        (tmp_path / name).write_text(json.dumps(contents))
    np.savez(tmp_path / "world_data.npz", realm=forge.settle.realm)
    export_geojson(str(tmp_path), forge.settle.g, forge.settle.realm >= 0,
                   SimpleNamespace(), forge.civ, None, forge.settle, forge.names)
    assert check_saved_lore(tmp_path).status == "pass", check_saved_lore(tmp_path)
    return tmp_path


def change(root, file, mutate):
    path = root / file
    value = json.loads(path.read_text())
    mutate(value)
    path.write_text(json.dumps(value))


@pytest.mark.parametrize("field,value", [("length_km", 1), ("endpoint_ids", ["C2", "C1"]),
                                         ("origin", "Invented Capital"), ("goods_traded", "gold")])
def test_stale_or_overstated_route_claim_is_rejected(saved, field, value):
    change(saved, "world_lore.json", lambda lore: lore["trade"]["routes"][0].update({field: value}))
    result = check_saved_lore(saved)
    assert result.status == "error"
    assert any(field in issue for issue in result.evidence["issues"])


def test_agreeing_descriptions_and_export_do_not_hide_a_changed_source_path(saved):
    change(saved, "transport_source.json", lambda source: source["settlement"]["roads"][0].insert(1, [2, 3]))
    assert check_saved_lore(saved).status == "error"


@pytest.mark.parametrize('geometry', [
    {'type': 'MultiLineString', 'coordinates': []},
    {'type': 'LineString', 'coordinates': [[-180, 45], [135, 45]]},
])
def test_correct_names_lengths_and_fingerprints_do_not_hide_wrong_map_geometry(saved, geometry):
    def move(geo):
        next(row for row in geo['features'] if row['properties'].get('id') == 'road_1')['geometry'] = geometry
    change(saved, 'world_features.geojson', move)
    result = check_saved_lore(saved)
    assert result.status == 'error' and 'road_1.geometry' in str(result.evidence)


def test_a_border_focus_at_the_capital_is_not_a_border_sample(saved):
    change(saved, "world_lore.json", lambda lore: lore["realms"][0]["border_evidence"][0].update(
        sample={"lat": 22.5, "lon": -157.5}))
    result = check_saved_lore(saved)
    assert result.status == "error"
    assert "border focus" in str(result.evidence)


def test_author_route_choice_can_extend_beyond_the_network_but_export_still_needs_evidence(saved):
    def author(lore):
        lore["trade"]["routes"] = [{"name": "Sky ferry", "goods_traded": "moon dust"}]
        lore["trade"]["field_status"]["routes"] = "author"
    change(saved, "world_lore.json", author)
    assert check_saved_lore(saved).status == "pass"
    change(saved, "world_features.geojson", lambda geo: geo.update(features=[]))
    assert check_saved_lore(saved).status == "error"


def test_old_worlds_are_unverified_without_inventing_evidence(tmp_path):
    (tmp_path / "world_lore.json").write_text(json.dumps({"realms": [], "trade": {"routes": []}}))
    assert check_saved_lore(tmp_path).status == "warning"


def test_deliberately_omitted_optional_summary_uses_recorded_route_names(saved):
    change(saved, "world_config.json", lambda config: config.update(save_json=False))
    (saved / "world_summary.json").unlink()
    assert check_saved_lore(saved).status == "pass"


def test_complete_generation_without_optional_summary_keeps_verifiable_route_evidence(tmp_path, monkeypatch):
    import dataclasses
    from generate import build_world
    from world.config import CONFIG
    from world.publication import verify
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "data"))
    world = tmp_path / "built"
    build_world(dataclasses.replace(CONFIG, seed=7, width=96, height=48, out_dir=str(world),
        moisture_iterations=20, current_iterations=40, erosion_passes=1,
        n_cradles=3, n_secondary=4, n_towns=16, save_json=False, generate_city_maps=False),
        atlas_enabled=False, prepare_deferred_atlas=False)
    assert not (world / "world_summary.json").exists()
    assert not (world / "atlas_source.json").exists()
    assert (world / "transport_source.json").exists()
    assert check_saved_lore(world).status == "pass", check_saved_lore(world)
    assert verify(world)["verified"]
