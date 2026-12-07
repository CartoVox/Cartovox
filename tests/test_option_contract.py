"""Phase 4.1 — every author-facing PlanetConfig option has one contract."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
import subprocess
import sys

from world import setting_help as sh
from world.config import (CONFIG, CONFIG_SCHEMA_VERSION, LIMITS,
                          SCHEMA_VERSION_FIELD, _HIDDEN_IN_STUDIO,
                          config_schema, load_saved_config)


ROOT = Path(__file__).resolve().parent.parent
SCHEMA = config_schema()
SCHEMA_FIELDS = {
    field["name"]: field
    for group in SCHEMA
    for field in group["fields"]
}
CONTRACTS = sh.option_contract_index()


def test_every_exposed_option_has_exactly_one_complete_contract():
    assert set(CONTRACTS) == set(SCHEMA_FIELDS)
    assert len(sh.option_contracts()) == len(CONTRACTS)
    required = {
        "id", "contract_schema_version", "config_schema_version", "group",
        "label", "help", "unit", "type", "bounds", "step", "default",
        "default_rationale", "choices", "runtime_consumers",
        "affected_stages", "classification", "resource_effect",
        "invalidation", "migration", "test_reference",
    }
    for field, contract in CONTRACTS.items():
        assert required <= set(contract), field
        assert contract["id"] == field
        assert contract["contract_schema_version"] == \
            sh.OPTION_CONTRACT_SCHEMA_VERSION
        assert contract["config_schema_version"] == CONFIG_SCHEMA_VERSION
        assert contract["label"].strip() and contract["help"].strip()
        assert contract["unit"]["id"] and contract["unit"]["label"]
        assert contract["default_rationale"]["text"].strip()
        assert contract["test_reference"] == "tests/test_option_contract.py"


def test_contract_value_shape_is_derived_from_the_existing_config_schema():
    for field, schema in SCHEMA_FIELDS.items():
        contract = CONTRACTS[field]
        assert contract["type"] == schema["type"]
        assert contract["bounds"] == {
            "bounded": field in LIMITS,
            "min": schema["min"],
            "max": schema["max"],
            "rationale": (
                "Prevents broken or computationally unsafe values."
                if field in LIMITS else
                "Unbounded by design; the developer report keeps this decision visible."
            ),
        }
        default = getattr(CONFIG, field)
        if isinstance(default, tuple):
            default = ",".join(str(value) for value in default)
        assert contract["default"] == default
        assert contract["choices"] == schema["choices"]


def test_every_visible_option_has_a_measured_runtime_reader():
    report = sh.option_contract_report()
    assert report["findings"]["zero_reader"] == []
    for field, contract in CONTRACTS.items():
        readers = contract["runtime_consumers"]
        measured = sh.measure_reads()[field]
        assert readers["modules"] == list(measured["modules"])
        assert readers["drivers"] == list(measured["drivers"])
        assert readers["modules"] or readers["drivers"], field


def test_affected_stages_are_the_measured_pipeline_dependency_graph():
    declared_systems = {system["id"] for system in sh.SYSTEMS}
    assert set(sh.SYSTEM_ARTIFACTS) == declared_systems
    for field, contract in CONTRACTS.items():
        expected = list(sh.systems_for(field))
        actual = [stage["id"] for stage in contract["affected_stages"]]
        assert actual == expected, field
        for stage in contract["affected_stages"]:
            assert stage["artifacts"] == list(sh.SYSTEM_ARTIFACTS[stage["id"]])
        expected_artifacts = sorted({
            artifact for system in expected
            for artifact in sh.SYSTEM_ARTIFACTS[system]
        })
        assert contract["invalidation"]["artifacts"] == expected_artifacts


def test_field_specific_module_routes_are_real_and_fix_mixed_ownership():
    for (module, field), system in sh.MODULE_FIELD_SYSTEM.items():
        assert module in sh.MODULE_SYSTEM
        assert field in sh.measure_reads()
        assert module in sh.measure_reads()[field]["modules"]
        assert system in {item["id"] for item in sh.SYSTEMS}
    for field in ("plate_width_world", "plate_width_continent",
                  "plate_width_region"):
        assert "tectonics" not in sh.systems_for(field)
        assert CONTRACTS[field]["classification"] == "render-only"


def test_classification_and_invalidation_are_consistent():
    allowed = {"simulation", "render-only", "author-state", "compatibility"}
    for field, contract in CONTRACTS.items():
        classification = contract["classification"]
        assert classification in allowed
        assert classification != "compatibility", field
        build_stages = [stage for stage in contract["affected_stages"]
                        if stage["stage"] is not None]
        if not build_stages:
            assert classification == "author-state"
            assert contract["invalidation"]["mode"] == "none"
        elif all(stage["kind"] == "presentation" for stage in build_stages):
            assert classification == "render-only"
            assert contract["invalidation"]["mode"] == "render"
        else:
            assert classification == "simulation"
            assert contract["invalidation"]["mode"] == "from-stage"
        if build_stages:
            earliest = min(build_stages, key=lambda stage: stage["stage"])
            assert contract["invalidation"]["from_stage"] == {
                "id": earliest["id"], "name": earliest["name"],
                "stage": earliest["stage"],
            }


def test_contract_units_labels_and_resource_effects_are_author_facing():
    expected = {
        "radius_km": ("Radius", "km"),
        "gravity": ("Gravity", "m/s²"),
        "plate_speed_min": ("Minimum plate speed", "°/Myr"),
        "lapse_rate_c_per_km": ("Lapse rate", "°C/km"),
        "star_mass_solar": ("Star mass", "solar masses"),
        "plate_width_world": ("World plate width", "px"),
        "w_water": ("Water weight", "dimensionless"),
        "n_plates": ("Number of plates", "count"),
    }
    for field, (label, unit) in expected.items():
        assert CONTRACTS[field]["label"] == label
        assert CONTRACTS[field]["unit"]["label"] == unit
    assert "equilibrium tide" in CONTRACTS["gravity"]["help"]
    assert "slowest a plate" in CONTRACTS["plate_speed_min"]["help"]
    gravity_cost = sh.cost_for("gravity")
    assert gravity_cost["label"] == "Physical simulation"
    assert "terrain" not in gravity_cost["detail"].lower()
    effect = CONTRACTS["atlas_supersample"]["resource_effect"]
    assert effect["memory"]["class"] == "quadratic"
    assert effect["disk"]["class"] == "output-size"
    assert CONTRACTS["atlas_supersample"]["classification"] == "render-only"


def test_legacy_compatibility_fields_are_readable_but_never_exposed():
    known = {field.name for field in dataclasses.fields(CONFIG)}
    exposed = set(SCHEMA_FIELDS)
    assert sh.COMPATIBILITY_ONLY_FIELDS <= known
    assert sh.COMPATIBILITY_ONLY_FIELDS <= _HIDDEN_IN_STUDIO
    assert not (sh.COMPATIBILITY_ONLY_FIELDS & exposed)
    assert set(sh.COMPATIBILITY_FIELD_MIGRATIONS) == \
        sh.COMPATIBILITY_ONLY_FIELDS
    for field, metadata in sh.COMPATIBILITY_FIELD_MIGRATIONS.items():
        cfg, report = load_saved_config({
            SCHEMA_VERSION_FIELD: 1,
            field: getattr(CONFIG, field),
        })
        assert field not in report["unknown_fields"]
        assert getattr(cfg, field) == getattr(CONFIG, field)
        assert metadata["status"] == "compatibility"
        assert metadata["readable_through"] == CONFIG_SCHEMA_VERSION
        assert metadata["studio_visibility"] == "hidden"
        assert metadata["reason"].strip()


def test_retired_fields_have_versioned_metadata_and_safe_load_reporting():
    known = {field.name for field in dataclasses.fields(CONFIG)}
    for field, metadata in sh.RETIRED_FIELD_MIGRATIONS.items():
        assert field not in known
        assert metadata["status"] == "retired"
        assert 1 <= metadata["retired_in"] <= CONFIG_SCHEMA_VERSION
        assert metadata["reason"].strip()
        _cfg, report = load_saved_config({
            SCHEMA_VERSION_FIELD: metadata["retired_in"] - 1,
            field: 1,
        })
        assert field in report["unknown_fields"]


def test_migration_and_resource_metadata_is_complete():
    for field, contract in CONTRACTS.items():
        migration = contract["migration"]
        assert migration["status"] == "current"
        assert 1 <= migration["introduced_in"] <= CONFIG_SCHEMA_VERSION
        assert migration["deprecated_in"] is None
        assert set(contract["resource_effect"]) == {"time", "memory", "disk"}
        for effect in contract["resource_effect"].values():
            assert effect["class"] and effect["estimate"].strip(), field


def test_help_endpoint_schema_is_extended_with_the_contract():
    described = {
        field["field"]: field
        for group in sh.describe()["groups"]
        for field in group["fields"]
    }
    assert set(described) == set(CONTRACTS)
    for field in ("radius_km", "atlas_supersample", "magic_source"):
        assert described[field]["id"] == field
        assert described[field]["label"] == CONTRACTS[field]["label"]
        assert described[field]["affected_stages"] == \
            CONTRACTS[field]["affected_stages"]


def test_developer_report_is_deterministic_and_names_all_findings():
    first = sh.option_contract_report()
    second = sh.option_contract_report()
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
    assert first["summary"]["exposed"] == len(CONTRACTS)
    assert first["findings"]["zero_reader"] == []
    assert first["findings"]["duplicate_label"] == []
    assert first["findings"]["compatibility_only_exposed"] == []
    assert first["summary"]["multi_owner"] == \
        len(first["findings"]["multi_owner"])
    assert first["summary"]["unbounded_numeric"] == \
        len(first["findings"]["unbounded_numeric"])


def test_developer_report_cli_supports_reviewable_json_and_markdown():
    command = [sys.executable, "scripts/report_option_contracts.py"]
    json_run = subprocess.run(
        command + ["--format", "json"], cwd=ROOT, check=True,
        capture_output=True, text=True)
    assert json.loads(json_run.stdout) == sh.option_contract_report()
    markdown_run = subprocess.run(
        command + ["--format", "markdown"], cwd=ROOT, check=True,
        capture_output=True, text=True)
    assert "# Atlas option contract report" in markdown_run.stdout
    assert "| Zero Reader | 0 |" in markdown_run.stdout
    assert "### Unbounded Numeric" in markdown_run.stdout


def test_settings_ui_uses_contract_labels_units_and_steps():
    source = (ROOT / "web" / "advanced-settings.js").read_text(
        encoding="utf-8")
    styles = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
    assert "help?.label || fallbackSettingLabel(field.name)" in source
    assert "help?.unit?.label" in source
    # Continuous fields step by thousandths (RD3), whole-number ones by one.
    assert "AtlasFormatting?.decimalStep(value, field.min)" in source
    assert "escapeHtml(field.name)" in source
    assert "Setting ID:" in source
    assert ".setting-unit" in styles
