"""Phase 4.2 — every generated-map entry carries one governed contract.

The catalog's inventory -- its schema versions, every static view with its
group and evidence class, the evidence labels, the styles -- is pinned in the
generated tests/contracts/map_catalog.json rather than typed here. After a
catalog change run ``python3 scripts/update_contracts.py``, review
``git diff tests/contracts/`` and commit it. The rest of this file builds a
catalog and checks what comes out, which is behaviour, not inventory.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import numpy as np
from PIL import Image

from world import setting_help
from world.map_catalog import (MAP_CATALOG_SCHEMA_VERSION,
                               MAP_CONTRACT_SCHEMA_VERSION,
                               MAP_EVIDENCE_CLASSES,
                               MAP_EVIDENCE_CLASS_BY_ID,
                               STATIC_MAP_VIEWS,
                               STATIC_VIEW_SOURCE_FIELDS,
                               VIEW_INVALIDATION_STAGES,
                               build_map_catalog, map_contract_report)
from world.upsample import SCALED_VIEW_REGISTRY
from scripts.update_contracts import (COMMAND, check_manifest,
                                      committed_manifest)


ROOT = Path(__file__).resolve().parent.parent


def _png(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (8, 4), (30, 60, 90)).save(path)


def _catalog(tmp_path: Path) -> dict:
    shape = (4, 8)
    np.savez_compressed(
        tmp_path / "world_data.npz",
        elevation=np.zeros(shape, dtype=np.float32),
        land=np.ones(shape, dtype=bool),
        temp_annual=np.full(shape, 15.0, dtype=np.float32),
    )
    (tmp_path / "world_config.json").write_text(json.dumps({
        "width": 8, "height": 4, "radius_km": 6100.0,
    }), encoding="utf-8")
    _png(tmp_path / "01_relief.png")
    _png(tmp_path / "03_globes.png")
    _png(tmp_path / "projections" / "mercator" / "01_relief.png")
    (tmp_path / "domestication.json").write_text(json.dumps({
        "crops": [{"id": "ember_wheat", "name": "Ember wheat"}],
        "centres": [{
            "id": "cradle_00", "latitude_deg": 12.5,
            "longitude_deg": -24.0, "founder_crops": ["ember_wheat"],
        }],
    }), encoding="utf-8")
    return build_map_catalog("world_contract", str(tmp_path))


def test_the_catalog_manifest_is_what_the_catalog_generates():
    """Schema versions, static views (group and evidence class), evidence
    labels and styles, pinned in tests/contracts/map_catalog.json. A bump or
    a new view is a regeneration and a reviewed diff; a view that goes needs
    a recorded reason (tests/contracts/decisions.py) first."""
    check_manifest("maps")


def test_catalog_schema_is_extended_without_removing_any_map(tmp_path):
    catalog = _catalog(tmp_path)
    pinned = committed_manifest("maps")["schema_versions"]
    assert MAP_CATALOG_SCHEMA_VERSION == pinned["catalog"], (
        f"the catalog schema moved; run `{COMMAND}`, review "
        "`git diff tests/contracts/`, and commit")
    assert MAP_CONTRACT_SCHEMA_VERSION == pinned["contract"]
    assert catalog["schema_version"] == MAP_CATALOG_SCHEMA_VERSION
    assert catalog["contract_schema_version"] == MAP_CONTRACT_SCHEMA_VERSION
    static_ids = {row["id"] for row in STATIC_MAP_VIEWS}
    catalog_ids = {row["id"] for row in catalog["views"]}
    assert static_ids <= catalog_ids
    assert {"vector_sheet", "atlas_world_named",
            "atlas_world_unlabelled"} <= catalog_ids
    assert any(view_id.startswith("style_") for view_id in catalog_ids)
    assert any(view_id.startswith("projection_") for view_id in catalog_ids)


def test_numbered_domestication_cradles_publish_inspectable_hit_targets(tmp_path):
    catalog = _catalog(tmp_path)
    by_id = {view["id"]: view for view in catalog["views"]}
    assert by_id["domestication"]["interaction_points"] == [{
        "id": "cradle_00",
        "kind": "agricultural_cradle",
        "number": 1,
        "label": "Agricultural cradle #1",
        "detail": "Founder crops: Ember wheat",
        "latitude": 12.5,
        "longitude": -24.0,
        "overlay_key": "cradles",
        "inspector_section": "cell-section-story",
    }]
    assert "interaction_points" not in by_id["relief"]


def test_every_map_entry_has_one_complete_contract(tmp_path):
    catalog = _catalog(tmp_path)
    required = {
        "schema_version", "id", "label", "group", "description", "source",
        "delivery", "resolution", "availability", "visual_encoding",
        "evidence", "cache", "projection",
        "export", "test_reference",
    }
    for view in catalog["views"]:
        contract = view["contract"]
        assert required <= set(contract), view["id"]
        assert contract["schema_version"] == MAP_CONTRACT_SCHEMA_VERSION
        assert contract["id"] == view["id"]
        assert contract["label"] == view["title"]
        assert contract["group"]["id"] == view["group"]
        assert contract["group"]["label"].strip()
        assert contract["description"].strip()
        assert contract["projection"]["label"].strip()
        assert contract["projection"]["distortion"].strip()
        assert contract["test_reference"] == "tests/test_map_contract.py"
        assert contract["availability"]["prerequisites"]["any_of"]


def test_evidence_classes_use_plain_language_without_changing_stable_ids():
    # The ids are stable (one leaving needs a recorded reason); the labels
    # are copy, pinned in the manifest so a change is a reviewed line.
    assert {row["id"]: row["label"] for row in MAP_EVIDENCE_CLASSES} == \
        committed_manifest("maps")["evidence_classes"]
    for label in committed_manifest("maps")["evidence_classes"].values():
        assert "_" not in label and label[:1].isupper(), (
            f"{label!r} is not plain language")


def test_static_products_missing_from_the_scaled_registry_declare_sources():
    static_ids = {row["id"] for row in STATIC_MAP_VIEWS}
    expected = static_ids - set(SCALED_VIEW_REGISTRY)
    assert set(STATIC_VIEW_SOURCE_FIELDS) == expected
    assert all(STATIC_VIEW_SOURCE_FIELDS[view_id] for view_id in expected)


def test_every_static_map_has_one_deliberate_primary_evidence_class():
    static_ids = {row["id"] for row in STATIC_MAP_VIEWS}
    assert set(MAP_EVIDENCE_CLASS_BY_ID) == static_ids
    class_ids = {row["id"] for row in MAP_EVIDENCE_CLASSES}
    assert class_ids == set(committed_manifest("maps")["evidence_classes"])
    assert set(MAP_EVIDENCE_CLASS_BY_ID.values()) <= class_ids


def test_every_map_exposes_class_scale_limitations_and_exportable_provenance(tmp_path):
    catalog = _catalog(tmp_path)
    assert catalog["evidence_classes"] == [
        dict(row) for row in MAP_EVIDENCE_CLASSES]
    for view in catalog["views"]:
        evidence = view["contract"]["evidence"]
        assert evidence["primary_class"] in {
            row["id"] for row in MAP_EVIDENCE_CLASSES}
        assert evidence["primary_class"] in evidence["included_classes"]
        assert evidence["primary_label"].strip()
        assert evidence["classification_summary"].strip()
        assert evidence["i18n"]["classification_summary"]["key"] == evidence["classification_summary"]
        assert len(evidence["i18n"]["known_limitations"]) == len(evidence["known_limitations"])
        assert all(evidence["i18n"]["known_limitations"])
        assert evidence["scale"]["i18n"]["statement"]
        assert evidence["known_limitations"]
        assert evidence["scale"]["statement"].strip()
        assert evidence["provenance"]["source_kind"] in {
            "saved_numeric_fields", "durable_rendered_artifact"}
        assert view["contract"]["export"]["provenance_sidecar"] is True
    by_id = {view["id"]: view for view in catalog["views"]}
    assert by_id["relief"]["contract"]["evidence"]["primary_class"] \
        == "simulated_field"
    assert by_id["resources"]["contract"]["evidence"]["primary_class"] \
        == "proxy"
    assert "proven or economic reserve" in " ".join(
        by_id["resources"]["contract"]["evidence"]["known_limitations"])
    assert by_id["vector_sheet"]["contract"]["evidence"]["primary_class"] \
        == "render_only_detail"


def test_every_declared_source_field_has_an_explicit_unit(tmp_path):
    catalog = _catalog(tmp_path)
    for view in catalog["views"]:
        source = view["contract"]["source"]
        for field in source["fields"]:
            assert field["id"] and field["unit"], (view["id"], field)
            assert field["unit"] != "unknown"
        if not source["fields"]:
            assert view["contract"]["delivery"]["map_type"] == "projection"
            assert source["field_provenance"] == "durable_rendered_artifact"
            assert source["artifacts"]


def test_map_types_cover_static_dynamic_vector_globe_atlas_and_projection(tmp_path):
    views = {view["id"]: view for view in _catalog(tmp_path)["views"]}
    assert views["relief"]["contract"]["delivery"]["map_type"] == "static"
    assert views["temperature"]["contract"]["delivery"]["map_type"] == "dynamic"
    assert views["vector_sheet"]["contract"]["delivery"]["map_type"] == "vector"
    assert views["globes"]["contract"]["delivery"]["map_type"] == "globe"
    assert views["atlas_world_named"]["contract"]["delivery"]["map_type"] == "atlas"
    projection = next(view for view in views.values()
                      if view["id"].startswith("projection_"))
    assert projection["contract"]["delivery"]["map_type"] == "projection"
    assert views["relief"]["projection"]["id"] == "equal-earth"
    assert views["globes"]["projection"]["id"] == "orthographic"
    # The export bundle's Mercator is the Web Mercator square, not the 3:2
    # world sheet a presented map is drawn on.
    assert projection["projection"]["id"] == "web-mercator"


def test_simulation_and_render_resolution_are_separate(tmp_path):
    views = {view["id"]: view for view in _catalog(tmp_path)["views"]}
    relief = views["relief"]["contract"]["resolution"]
    assert relief["simulation"] == {"width": 8, "height": 4}
    assert relief["render"] == {"width": 8, "height": 4}
    assert relief["km_per_simulation_cell"] > 0
    assert relief["drawing_density_selectable"] is True
    assert relief["simulation_resolution_unchanged"] is True
    vector = views["vector_sheet"]["contract"]["resolution"]
    assert vector["drawing_density_mode"] == "vector"
    assert vector["drawing_density_selectable"] is False


def test_unavailable_maps_always_explain_why_and_how_they_could_exist(tmp_path):
    catalog = _catalog(tmp_path)
    unavailable = [view for view in catalog["views"] if not view["available"]]
    assert unavailable
    for view in unavailable:
        state = view["contract"]["availability"]
        assert state["status"] == "unavailable"
        assert state["reason"] and state["message"].strip(), view["id"]
        assert state["prerequisites"]["any_of"]
    named = next(view for view in unavailable
                 if view["id"] == "atlas_world_named")
    assert named["contract"]["availability"]["reason"] == "not_generated"
    assert "Full atlas option" in named["contract"]["availability"]["message"]


def test_visual_and_accessibility_metadata_is_deliberate(tmp_path):
    views = {view["id"]: view for view in _catalog(tmp_path)["views"]}
    temperature = views["temperature"]["contract"]["visual_encoding"]
    assert temperature["palette"]["id"] == "RdYlBu_r"
    assert temperature["legend"] == {
        "mode": "continuous", "available": True,
        "source": "value_scale",
    }
    for view in views.values():
        encoding = view["contract"]["visual_encoding"]
        assert encoding["palette"]["id"]
        assert encoding["legend"]["mode"]
        accessibility = encoding["accessibility"]
        assert accessibility["alt_text"].endswith("map for the active world")
        assert accessibility["long_description"] == view["description"]
        assert accessibility["colour_dependency"] in {
            "legend-supported", "description-only",
        }


def test_cache_keys_and_invalidation_match_the_existing_registries(tmp_path):
    catalog = _catalog(tmp_path)
    system_ids = {system["id"] for system in setting_help.SYSTEMS}
    assert set(VIEW_INVALIDATION_STAGES) == {
        row["id"] for row in STATIC_MAP_VIEWS
    }
    for view in catalog["views"]:
        cache = view["contract"]["cache"]
        assert cache["key"]["algorithm"]
        assert cache["key"]["inputs"]
        assert cache["invalidation_stages"]
        assert set(cache["invalidation_stages"]) <= system_ids
    temperature = next(view for view in catalog["views"]
                       if view["id"] == "temperature")
    cache = temperature["contract"]["cache"]
    assert cache["mode"] == "content-addressed+parameterized"
    assert cache["key"]["function"] == \
        "world.upsample.scaled_source_cache_key"
    assert "world_data.npz" in cache["key"]["inputs"]
    assert "dynamic_filters" in cache["key"]["inputs"]


def test_export_contract_matches_the_delivered_product(tmp_path):
    views = {view["id"]: view for view in _catalog(tmp_path)["views"]}
    for view in views.values():
        export = view["contract"]["export"]
        assert export["formats"]
        assert export["direct_download"] == bool(
            view["available"] and view.get("url"))
    assert views["vector_sheet"]["contract"]["export"] == {
        "direct_download": True,
        "formats": ["svg"],
        "high_density_png": False,
        "vector": True,
        "provenance_sidecar": True,
    }
    assert views["relief"]["contract"]["export"]["high_density_png"] is True


def test_map_contract_report_is_deterministic_and_clean(tmp_path):
    catalog = _catalog(tmp_path)
    report = catalog["contract_report"]
    assert report == map_contract_report(catalog)
    assert json.dumps(report, sort_keys=True) == json.dumps(
        map_contract_report(catalog["views"]), sort_keys=True)
    assert report["summary"]["views"] == catalog["total_count"]
    for finding in report["findings"].values():
        assert finding == []


def test_map_contract_report_cli_is_reviewable(tmp_path):
    catalog = _catalog(tmp_path)
    command = [sys.executable, "scripts/report_map_contracts.py", str(tmp_path)]
    json_run = subprocess.run(
        command + ["--format", "json"], cwd=ROOT, check=True,
        capture_output=True, text=True,
        env={**os.environ, "MPLCONFIGDIR": str(tmp_path / "mpl")})
    assert json.loads(json_run.stdout) == catalog["contract_report"]
    markdown_run = subprocess.run(
        command + ["--format", "markdown"], cwd=ROOT, check=True,
        capture_output=True, text=True,
        env={**os.environ, "MPLCONFIGDIR": str(tmp_path / "mpl")})
    assert "# CartoVox map contract report" in markdown_run.stdout
    assert "| Missing Source Unit | 0 |" in markdown_run.stdout
    assert "### Unavailable Without Reason (0)" in markdown_run.stdout
    assert "### Missing Evidence (0)" in markdown_run.stdout


def test_map_image_uses_the_contract_alt_text():
    source = (ROOT / "web" / "map-catalog.js").read_text(encoding="utf-8")
    assert "view.contract?.visual_encoding?.accessibility?.alt_text" in source
    assert "view.contract?.availability?.message" in source


def test_every_scaled_map_required_and_optional_source_has_a_declared_unit():
    from world.map_catalog import _field_unit
    for view_id, spec in SCALED_VIEW_REGISTRY.items():
        for field in (*spec.get('required_fields',()), *spec.get('optional_fields',())):
            assert _field_unit(field).strip(), (view_id, field)
