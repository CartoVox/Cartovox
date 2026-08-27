"""Phase 5.2 — cost is visible before a committed build begins."""

import dataclasses
import os
import sys


sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from world.config import CONFIG
from world.generation_preflight import (
    LONG_PUBLICATION_SECONDS,
    STORAGE_WARNING_BYTES,
    preflight,
)


ALL_SHEETS = {
    "quality": "publication",
    "include_world": True,
    "include_continents": True,
    "include_regions": True,
}


def test_publication_preflight_resolves_every_cost_lever(tmp_path):
    result = preflight(
        cfg=CONFIG, quick=False, atlas=True, atlas_options=ALL_SHEETS,
        history=[], storage_path=tmp_path)

    shape = result["shape"]
    assert shape["grid"] == {
        "width": 1440, "height": 720, "text": "1440×720 grid"}
    assert shape["quality"] == "publication"
    assert shape["supersample"] == 3
    assert shape["sheet_types"] == ["world", "continents", "regions"]
    assert shape["plate_count"]["maximum"] == 12
    assert shape["bundle_count"] == 5

    timing = result["time"]
    assert timing["range_seconds"] == [20 * 60, 25 * 60]
    assert timing["reference_machine"] == "fast Apple Silicon development Mac"
    assert timing["range_seconds"][1] > LONG_PUBLICATION_SECONDS
    assert {warning["id"] for warning in result["warnings"]} == {
        "long-publication", "large-output"}
    assert result["storage"]["range_bytes"][1] > STORAGE_WARNING_BYTES


def test_draft_uses_the_same_effective_renderer_policy_as_generation(tmp_path):
    draft = preflight(
        cfg=CONFIG, quick=False, atlas=True,
        atlas_options={**ALL_SHEETS, "quality": "draft"},
        history=[], storage_path=tmp_path)
    publication = preflight(
        cfg=CONFIG, quick=False, atlas=True, atlas_options=ALL_SHEETS,
        history=[], storage_path=tmp_path)

    assert draft["shape"]["supersample"] == 1
    assert draft["time"]["range_seconds"][1] < publication["time"]["range_seconds"][0]
    assert draft["storage"]["range_bytes"][1] < publication["storage"]["range_bytes"][1]
    assert "long-publication" not in {row["id"] for row in draft["warnings"]}


def test_selected_sheets_change_plate_ceiling_and_reference_range(tmp_path):
    world_only = preflight(
        cfg=CONFIG, quick=False, atlas=True,
        atlas_options={
            "quality": "publication", "include_world": True,
            "include_continents": False, "include_regions": False,
        }, history=[], storage_path=tmp_path)
    all_sheets = preflight(
        cfg=CONFIG, quick=False, atlas=True, atlas_options=ALL_SHEETS,
        history=[], storage_path=tmp_path)

    assert world_only["shape"]["plate_count"]["maximum"] == 1
    assert world_only["time"]["range_seconds"][1] < all_sheets["time"]["range_seconds"][1]
    assert world_only["storage"]["range_bytes"][1] < all_sheets["storage"]["range_bytes"][1]


def test_only_detailed_same_shape_atlas_history_is_used(tmp_path):
    detailed = {
        "seconds": 1200, "quick": False, "atlas": True,
        "width": 1440, "height": 720, "samples_per_year": 4,
        "atlas_quality": "publication", "atlas_supersample": 3,
        "sheet_types": ["world", "continents", "regions"],
        "requested_plate_count": 9, "completed_plate_count": 9,
        "render_bundles": ["maps", "vectors", "record", "writing", "atlas"],
        "output_bytes": 400 * 1024 ** 2,
    }
    result = preflight(
        cfg=CONFIG, quick=False, atlas=True, atlas_options=ALL_SHEETS,
        history=[detailed], storage_path=tmp_path)
    assert result["time"]["source"] == "local_history"
    assert result["time"]["range_seconds"][0] < 1200 < result["time"]["range_seconds"][1]
    assert "this machine" in result["time"]["text"]
    assert result["storage"]["samples"] == 1

    # This is how schema-1 atlas rows looked.  It might be a tiny test plate,
    # so it must not support a real publication estimate.
    legacy = {key: value for key, value in detailed.items()
              if key not in ("atlas_quality", "atlas_supersample", "sheet_types")}
    fallback = preflight(
        cfg=CONFIG, quick=False, atlas=True, atlas_options=ALL_SHEETS,
        history=[legacy], storage_path=tmp_path)
    assert fallback["time"]["source"] == "reference"

    partial = {**detailed, "completed_plate_count": 2}
    stopped = preflight(
        cfg=CONFIG, quick=False, atlas=True, atlas_options=ALL_SHEETS,
        history=[partial], storage_path=tmp_path)
    assert stopped["time"]["source"] == "reference"


def test_quick_preflight_has_no_plate_warning_and_reports_disk(tmp_path):
    cfg = dataclasses.replace(CONFIG, width=1440, height=720)
    result = preflight(
        cfg=cfg, quick=True, atlas=False, history=[], storage_path=tmp_path)
    assert result["shape"]["grid"]["width"] == 720
    assert result["shape"]["plate_count"]["maximum"] == 0
    assert result["shape"]["bundle_count"] == 4
    assert result["storage"]["free"]["available"] is True
    assert result["storage"]["free"]["free_bytes"] > 0
    assert result["warnings"] == []


def test_the_visible_client_keeps_both_publication_escape_hatches():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "web", "app.js"), encoding="utf-8") as handle:
        source = handle.read()
    with open(os.path.join(root, "web", "index.html"), encoding="utf-8") as handle:
        markup = handle.read()
    assert 'id="create-generation-preflight"' in markup
    assert "Use Draft finish" in source
    assert "Stop after this plate" in source
    assert "atlas_options: collectAtlasOptions()" in source
