"""Phase 8.1 — optional moisture provenance maps built from saved tracers."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from professionalization_world import build_professionalization_world
from world.decision_maps import derived_map_recipe, moisture_provenance_fields
from world.map_catalog import STATIC_MAP_VIEWS
from world.upsample import SCALED_VIEW_REGISTRY, scaled_view_required_fields
from world.workflows import MAP_VIEW_ROUTES


def _fields(shape=(4, 6)):
    precip = np.full(shape, 800.0)
    precip[0, 0] = 0.0
    return {
        "precip_annual": precip,
        "precip_ocean_source_mm": precip * 0.7,
        "precip_recycled_source_mm": precip * 0.25,
        "precip_unresolved_source_mm": precip * 0.05,
    }


def test_shares_are_bounded_sum_to_one_and_stay_unknown_where_dry():
    shares = moisture_provenance_fields(_fields())
    assert set(shares) == {"moisture_ocean_share", "moisture_recycled_share",
                           "moisture_unresolved_share"}
    total = sum(np.nan_to_num(shares[name]) for name in shares)
    assert np.allclose(total[1:], 1.0)
    assert np.isnan(shares["moisture_ocean_share"][0, 0])
    assert np.nanmax(shares["moisture_unresolved_share"]) <= 0.05 + 1e-6
    again = moisture_provenance_fields(_fields())
    for name in shares:
        np.testing.assert_array_equal(shares[name], again[name])


def test_recipe_registry_and_catalog_are_additive_and_honest():
    recipe = derived_map_recipe("moisture_provenance")
    assert recipe["classification"].startswith("deterministic derivative")
    assert "not atmospheric CFD" in recipe["limitations"][0]
    assert recipe["provenance"]["invalidation_stages"] == ["climate", "render"]
    spec = SCALED_VIEW_REGISTRY["moisture_provenance"]
    assert spec["dynamic_mode"] == "variants"
    assert [row["key"] for row in spec["variants"]] == [
        "ocean", "recycled", "unresolved"]
    assert set(scaled_view_required_fields("moisture_provenance")) >= {
        "precip_ocean_source_mm", "precip_recycled_source_mm",
        "precip_unresolved_source_mm", "precip_annual"}
    entry = next(row for row in STATIC_MAP_VIEWS
                 if row["id"] == "moisture_provenance")
    assert entry["group"] == "water_air" and entry["inspectable"] is True
    assert "re-simulation" in entry["description"]
    assert MAP_VIEW_ROUTES["moisture_provenance"] == "capability_tour:decision_maps"


def test_legacy_world_reports_the_map_unavailable_with_a_reason(tmp_path):
    from world.map_catalog import build_map_catalog

    world = build_professionalization_world(tmp_path)
    catalog = build_map_catalog(world.name, str(world))
    view = next(row for row in catalog["views"]
                if row["id"] == "moisture_provenance")
    assert view["available"] is False
    assert "precip_ocean_source_mm" in json.dumps(view)


def test_world_with_tracers_renders_every_variant(tmp_path):
    from world.dynamic_map_controls import dynamic_map_spec
    from world.dynamic_maps import render_dynamic_map

    world = build_professionalization_world(tmp_path)
    archive = world / "world_data.npz"
    with np.load(archive) as saved:
        fields = {name: saved[name] for name in saved.files}
    precip = np.asarray(fields["precip_annual"], dtype=np.float32)
    fields["precip_ocean_source_mm"] = precip * 0.6
    fields["precip_recycled_source_mm"] = precip * 0.3
    fields["precip_unresolved_source_mm"] = precip * 0.1
    fields["moisture_unresolved_fraction"] = np.full(
        precip.shape, 0.1, dtype=np.float32)
    fields["moisture_provenance_schema"] = np.asarray([1], dtype=np.int16)
    np.savez_compressed(archive, **fields)
    spec = dynamic_map_spec(str(world), "moisture_provenance")
    assert spec["mode"] == "variants"
    assert spec["derived_recipe"]["id"] == "moisture_provenance"
    rendered = {}
    for variant in ("ocean", "recycled", "unresolved"):
        rendered[variant] = render_dynamic_map(
            str(world), "moisture_provenance", variant=variant, scale=1)
        assert rendered[variant]
    assert rendered["ocean"] != rendered["recycled"]
