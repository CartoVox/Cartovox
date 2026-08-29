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
    "label_output": "both",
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
    assert shape["label_output"] == "both"
    assert shape["output_count"] == {
        "maximum": 24, "variants_per_plate": 2,
        "text": "up to 24 illustrated PNGs",
    }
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
        "label_output": "both",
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
              if key not in ("atlas_quality", "atlas_supersample", "sheet_types",
                             "label_output")}
    fallback = preflight(
        cfg=CONFIG, quick=False, atlas=True, atlas_options=ALL_SHEETS,
        history=[legacy], storage_path=tmp_path)
    assert fallback["time"]["source"] == "reference"

    partial = {**detailed, "completed_plate_count": 2}
    stopped = preflight(
        cfg=CONFIG, quick=False, atlas=True, atlas_options=ALL_SHEETS,
        history=[partial], storage_path=tmp_path)
    assert stopped["time"]["source"] == "reference"


def test_both_versions_count_and_estimate_more_output_than_one_variant(tmp_path):
    both = preflight(
        cfg=CONFIG, quick=False, atlas=True, atlas_options=ALL_SHEETS,
        history=[], storage_path=tmp_path)
    named = preflight(
        cfg=CONFIG, quick=False, atlas=True,
        atlas_options={**ALL_SHEETS, "label_output": "named"},
        history=[], storage_path=tmp_path)
    unlabelled = preflight(
        cfg=CONFIG, quick=False, atlas=True,
        atlas_options={**ALL_SHEETS, "label_output": "unlabelled"},
        history=[], storage_path=tmp_path)

    assert named["shape"]["output_count"]["maximum"] == 12
    assert unlabelled["shape"]["output_count"]["maximum"] == 12
    assert both["shape"]["output_count"]["maximum"] == 24
    assert both["storage"]["range_bytes"][1] > named["storage"]["range_bytes"][1]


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


def _row(seconds, output_bytes, *, atlas_source):
    return {"seconds": seconds, "output_bytes": output_bytes,
            "width": 720, "height": 360, "atlas": False,
            "atlas_source": atlas_source}


def test_runs_that_save_an_atlas_source_are_a_different_size(tmp_path):
    """Measured live: three command-line builds predicted 63–79 MiB, and the
    Studio build that followed landed at 86.5 MB — above the upper bound.

    `atlas_source.json` was the whole difference at 16.3 MB, and nothing in
    the recorded shape distinguished a run that writes one. 86.5 − 16.3 = 70.2,
    squarely inside the command-line band.
    """
    cli = [_row(60.0, 70_035_992, atlas_source=False),
           _row(60.4, 69_286_785, atlas_source=False),
           _row(62.9, 78_768_117, atlas_source=False)]

    # Studio prepares the deferred source on a non-atlas run, so those three
    # rows are not evidence about the size of the run it is about to start.
    studio = preflight(cfg=CONFIG, quick=True, atlas=False,
                       history=cli, storage_path=tmp_path)
    assert studio["shape"]["atlas_source"] is True
    assert studio["storage"]["samples"] == 0

    # The same three rows do answer for a run of their own shape.
    command_line = preflight(cfg=CONFIG, quick=True, atlas=False,
                             atlas_source=False, history=cli,
                             storage_path=tmp_path)
    assert command_line["shape"]["atlas_source"] is False
    assert command_line["storage"]["samples"] == 3
    assert command_line["storage"]["range_bytes"][1] < 86_472_160

    # Once a matching Studio row exists, the estimate covers what actually
    # happened rather than excluding it.
    learned = preflight(
        cfg=CONFIG, quick=True, atlas=False,
        history=cli + [_row(61.5, 86_472_160, atlas_source=True)],
        storage_path=tmp_path)
    assert learned["storage"]["samples"] == 1
    assert learned["storage"]["range_bytes"][1] >= 86_472_160


def test_history_written_before_the_source_was_recorded_is_not_evidence(tmp_path):
    """A row with no `atlas_source` key cannot say which shape it was."""
    legacy = [{"seconds": 60.0, "output_bytes": 70_000_000,
               "width": 720, "height": 360, "atlas": False}]
    result = preflight(cfg=CONFIG, quick=True, atlas=False,
                       history=legacy, storage_path=tmp_path)
    assert result["storage"]["samples"] == 0
    assert result["time"]["source"] == "reference"


def test_a_flag_is_read_the_same_way_however_the_caller_spells_it():
    """`?quick=1` used to mean *not* quick, and answer 200 anyway.

    The checklist compared the raw string against `"true"` while the search
    index compared against `"1"`, so a caller who guessed the other spelling
    got a confidently wrong preflight — full grid, no plates, no warnings —
    with no indication anything had been misread.
    """
    import studio

    for spelling in ("true", "True", "TRUE", "1", "yes", "on", ""):
        assert studio._query_flag({"quick": [spelling]}, "quick") is True, spelling
    for spelling in ("false", "False", "0", "no", "off"):
        assert studio._query_flag({"quick": [spelling]}, "quick") is False, spelling

    # Absent and unparseable both fall back to the endpoint's own default
    # rather than silently reading as off.
    assert studio._query_flag({}, "quick") is False
    assert studio._query_flag({}, "quick", default=True) is True
    assert studio._query_flag({"quick": ["banana"]}, "quick", default=True) is True


def test_the_checklist_endpoint_resolves_the_run_the_caller_asked_for():
    """The end-to-end symptom: three different shapes, three different costs."""
    import studio

    def plan(**query):
        captured = {}
        handler = studio.StudioHandler.__new__(studio.StudioHandler)
        handler._send_json = lambda body, status=200: captured.update(body=body)
        query = {key: [value] for key, value in query.items()}
        cfg = CONFIG
        quick = studio._query_flag(query, "quick")
        grid = studio._studio_grid(cfg, quick)
        from world.creation_checklist import plan as checklist_plan
        return checklist_plan(
            preset_config=cfg, quick=quick,
            atlas=studio._query_flag(query, "atlas"),
            history=[], width=grid[0], height=grid[1])["preflight"]

    publication = plan(atlas="1", quick="0")
    assert publication["shape"]["quality"] == "publication"
    assert publication["shape"]["plate_count"]["maximum"] == 12
    assert {w["id"] for w in publication["warnings"]} == {
        "long-publication", "large-output"}

    quick = plan(atlas="0", quick="1")
    assert quick["shape"]["grid"]["width"] == 720
    assert quick["shape"]["plate_count"]["maximum"] == 0
    assert quick["warnings"] == []

    # The three shapes are genuinely different, which is the whole point.
    full = plan(atlas="false", quick="false")
    assert full["shape"]["grid"]["width"] == 1440
    assert full["shape"]["quality"] == "none"
    assert len({publication["time"]["range_text"], quick["time"]["range_text"],
                full["time"]["range_text"]}) == 3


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
