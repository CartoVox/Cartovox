"""Phase 5.2 — cost is visible before a committed build begins."""

import dataclasses
import os
import sys


sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from studio_routes.parsers import query_flag
from studio_routes.creation import studio_grid
from world.config import CONFIG
from world.generation_performance import worker_limit
from world.generation_preflight import (
    LONG_PUBLICATION_SECONDS,
    MIB,
    STORAGE_WARNING_BYTES,
    STORAGE_WARNING_FREE_SHARE,
    fit_budget_default_bytes,
    fit_grid,
    memory_estimate,
    preflight,
)


@pytest.fixture(autouse=True)
def _one_season_at_a_time():
    """These rows and quotes are about shape, sizes and plates. How many
    climate seasons this machine would solve at once is its own test
    (tests/test_generation_performance.py), so it is held at one here."""
    with worker_limit(1):
        yield


@pytest.fixture(autouse=True)
def _with_the_transport_kernel(monkeypatch):
    """The reference bands were measured with the compiled transport kernel;
    whether this checkout has one built must not move them. The quote
    without it is its own test below."""
    from world import transport_kernel
    monkeypatch.setattr(transport_kernel, "available", lambda: True)


ALL_SHEETS = {
    "quality": "publication",
    "include_world": True,
    "include_continents": True,
    "include_regions": True,
    "label_output": "both",
}


def test_city_map_choice_is_visible_with_or_without_atlas(tmp_path):
    for atlas in (False, True):
        result = preflight(cfg=CONFIG, tier='full', atlas=atlas,
                           atlas_options={**ALL_SHEETS, 'city_maps': False}, storage_path=tmp_path)
        assert result['city_maps'] is False
        assert (result['shape']['grid']['width'], result['shape']['grid']['height']) == (1440, 720)
    assert preflight(cfg=CONFIG, tier='full', atlas=False)['city_maps'] is True


@pytest.fixture
def roomy_machine(monkeypatch):
    """Compare publication costs with enough memory and disk for every tier."""
    from types import SimpleNamespace
    from world import generation_preflight, read_caches
    gib = 1024 ** 3
    monkeypatch.setattr(read_caches, "room_for_work", lambda: (32 * gib, 48 * gib))
    monkeypatch.setattr(generation_preflight.shutil, "disk_usage", lambda _: SimpleNamespace(
        total=512 * gib, used=64 * gib, free=448 * gib))


def test_publication_preflight_resolves_every_cost_lever(tmp_path, roomy_machine):
    result = preflight(
        cfg=CONFIG, tier="full", atlas=True, atlas_options=ALL_SHEETS,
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
    assert timing['known'] is False and timing['range_text'] == 'Not measured'
    assert timing["reference_range_seconds"] == [12 * 60, 25 * 60]
    assert timing["reference_machine"] == (
        "Intel Core Ultra 9 275HX laptop (24 cores, 30 GB memory, Ubuntu 26.04)")
    # The plate stage was not timed again: the note names the machine it was.
    assert "Apple M5 Pro MacBook Pro" in timing["note"]
    assert timing["reference_range_seconds"][1] > LONG_PUBLICATION_SECONDS
    # No storage warning: the run is large in bytes but tiny against a
    # development disk, and "large" is a question about this disk. See
    # test_a_large_output_is_measured_against_the_disk_it_lands_on.
    assert {warning["id"] for warning in result["warnings"]} == {
        "long-publication"}
    assert result["storage"]["range_bytes"][1] > STORAGE_WARNING_BYTES


def test_draft_uses_the_same_effective_renderer_policy_as_generation(tmp_path):
    draft = preflight(
        cfg=CONFIG, tier="full", atlas=True,
        atlas_options={**ALL_SHEETS, "quality": "draft"},
        history=[], storage_path=tmp_path)
    publication = preflight(
        cfg=CONFIG, tier="full", atlas=True, atlas_options=ALL_SHEETS,
        history=[], storage_path=tmp_path)

    assert draft["shape"]["supersample"] == 1
    assert draft["time"]["reference_range_seconds"][1] < publication["time"]["reference_range_seconds"][0]
    assert draft["storage"]["range_bytes"][1] < publication["storage"]["range_bytes"][1]
    assert "long-publication" not in {row["id"] for row in draft["warnings"]}


def test_selected_sheets_change_plate_ceiling_and_reference_range(tmp_path):
    world_only = preflight(
        cfg=CONFIG, tier="full", atlas=True,
        atlas_options={
            "quality": "publication", "include_world": True,
            "include_continents": False, "include_regions": False,
        }, history=[], storage_path=tmp_path)
    all_sheets = preflight(
        cfg=CONFIG, tier="full", atlas=True, atlas_options=ALL_SHEETS,
        history=[], storage_path=tmp_path)

    assert world_only["shape"]["plate_count"]["maximum"] == 1
    assert world_only["time"]["reference_range_seconds"][1] < all_sheets["time"]["reference_range_seconds"][1]
    assert world_only["storage"]["range_bytes"][1] < all_sheets["storage"]["range_bytes"][1]


def test_only_detailed_same_shape_atlas_history_is_used(tmp_path):
    detailed = {
        "seconds": 1200, "tier": "full", "atlas": True,
        "width": 1440, "height": 720, "samples_per_year": 4,
        "atlas_quality": "publication", "atlas_supersample": 3,
        "label_output": "both",
        "sheet_types": ["world", "continents", "regions"],
        "requested_plate_count": 9, "completed_plate_count": 9,
        "render_bundles": ["maps", "vectors", "record", "writing", "atlas"],
        "output_bytes": 400 * 1024 ** 2,
        "atlas_source": True, "city_maps": True, "climate_workers": 1,
    }
    detailed['workload'] = preflight(cfg=CONFIG, tier='full', atlas=True,
        atlas_options=ALL_SHEETS, storage_path=tmp_path)['shape']['workload']
    result = preflight(
        cfg=CONFIG, tier="full", atlas=True, atlas_options=ALL_SHEETS,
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
        cfg=CONFIG, tier="full", atlas=True, atlas_options=ALL_SHEETS,
        history=[legacy], storage_path=tmp_path)
    assert fallback["time"]["source"] == "reference"

    partial = {**detailed, "completed_plate_count": 2}
    stopped = preflight(
        cfg=CONFIG, tier="full", atlas=True, atlas_options=ALL_SHEETS,
        history=[partial], storage_path=tmp_path)
    assert stopped["time"]["source"] == "reference"


def test_both_versions_count_and_estimate_more_output_than_one_variant(tmp_path):
    both = preflight(
        cfg=CONFIG, tier="full", atlas=True, atlas_options=ALL_SHEETS,
        history=[], storage_path=tmp_path)
    named = preflight(
        cfg=CONFIG, tier="full", atlas=True,
        atlas_options={**ALL_SHEETS, "label_output": "named"},
        history=[], storage_path=tmp_path)
    unlabelled = preflight(
        cfg=CONFIG, tier="full", atlas=True,
        atlas_options={**ALL_SHEETS, "label_output": "unlabelled"},
        history=[], storage_path=tmp_path)

    assert named["shape"]["output_count"]["maximum"] == 12
    assert unlabelled["shape"]["output_count"]["maximum"] == 12
    assert both["shape"]["output_count"]["maximum"] == 24
    assert both["storage"]["range_bytes"][1] > named["storage"]["range_bytes"][1]


def test_quick_preflight_has_no_plate_warning_and_reports_disk(tmp_path):
    cfg = dataclasses.replace(CONFIG, width=1440, height=720)
    result = preflight(
        cfg=cfg, tier="quick", atlas=False, history=[], storage_path=tmp_path)
    assert result["shape"]["grid"]["width"] == 720
    assert result["shape"]["plate_count"]["maximum"] == 0
    assert result["shape"]["bundle_count"] == 4
    assert result["storage"]["free"]["available"] is True
    assert result["storage"]["free"]["free_bytes"] > 0
    assert result["warnings"] == []


def test_two_world_formats_count_as_two_sheets_before_generation(tmp_path):
    options = {**ALL_SHEETS, "include_continents": False,
               "include_regions": False, "world_format": "both"}
    both = preflight(cfg=CONFIG, tier="full", atlas=True,
                     atlas_options=options, storage_path=tmp_path)
    single = preflight(cfg=CONFIG, tier="full", atlas=True,
                       atlas_options={**options, "world_format": "rectangular"},
                       storage_path=tmp_path)
    assert both["shape"]["plate_count"]["maximum"] == 2
    assert both["shape"]["output_count"]["maximum"] == 4
    assert "2 world formats" in both["shape"]["plate_count"]["text"]
    assert single["shape"]["plate_count"]["maximum"] == 1
    assert both["storage"]["range_bytes"][1] > single["storage"]["range_bytes"][1]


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
    studio = preflight(cfg=CONFIG, tier="quick", atlas=False,
                       history=cli, storage_path=tmp_path)
    assert studio["shape"]["atlas_source"] is True
    assert studio["storage"]["samples"] == 0

    # The same three rows do answer for a run of their own shape.
    command_line = preflight(cfg=CONFIG, tier="quick", atlas=False,
                             atlas_source=False, history=cli,
                             storage_path=tmp_path)
    assert command_line["shape"]["atlas_source"] is False
    assert command_line["storage"]["samples"] == 3
    assert command_line["storage"]["range_bytes"][1] < 86_472_160

    # Once a matching Studio row exists, the estimate covers what actually
    # happened rather than excluding it.
    learned = preflight(
        cfg=CONFIG, tier="quick", atlas=False,
        history=cli + [_row(61.5, 86_472_160, atlas_source=True)],
        storage_path=tmp_path)
    assert learned["storage"]["samples"] == 1
    assert learned["storage"]["range_bytes"][1] >= 86_472_160


def test_history_written_before_the_source_was_recorded_is_not_evidence(tmp_path):
    """A row with no `atlas_source` key cannot say which shape it was."""
    legacy = [{"seconds": 60.0, "output_bytes": 70_000_000,
               "width": 720, "height": 360, "atlas": False}]
    result = preflight(cfg=CONFIG, tier="quick", atlas=False,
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
    for spelling in ("true", "True", "TRUE", "1", "yes", "on", ""):
        assert query_flag({"quick": [spelling]}, "quick") is True, spelling
    for spelling in ("false", "False", "0", "no", "off"):
        assert query_flag({"quick": [spelling]}, "quick") is False, spelling

    # Absent and unparseable both fall back to the endpoint's own default
    # rather than silently reading as off.
    assert query_flag({}, "quick") is False
    assert query_flag({}, "quick", default=True) is True
    assert query_flag({"quick": ["banana"]}, "quick", default=True) is True


def test_checklist_preflight_resolves_the_run_the_caller_asked_for(roomy_machine):
    """The end-to-end symptom: three different shapes, three different costs."""

    def plan(tier="full", **query):
        query = {key: [value] for key, value in query.items()}
        cfg = CONFIG
        grid = studio_grid(cfg, tier)
        from world.creation_checklist import plan as checklist_plan
        return checklist_plan(
            preset_config=cfg, tier=tier,
            atlas=query_flag(query, "atlas"),
            history=[], width=grid[0], height=grid[1])["preflight"]

    publication = plan(atlas="1", tier="full")
    assert publication["shape"]["quality"] == "publication"
    assert publication["shape"]["plate_count"]["maximum"] == 12
    assert {w["id"] for w in publication["warnings"]} == {"long-publication"}

    quick = plan(atlas="0", tier="quick")
    assert quick["shape"]["grid"]["width"] == 720
    assert quick["shape"]["plate_count"]["maximum"] == 0
    assert quick["warnings"] == []

    # A Sketch is cheaper again, and says so.
    sketch = plan(atlas="0", tier="sketch")
    assert sketch["shape"]["grid"]["width"] == 360
    assert sketch["warnings"] == []

    # The four shapes are genuinely different, which is the whole point.
    full = plan(atlas="false", tier="full")
    assert full["shape"]["grid"]["width"] == 1440
    assert full["shape"]["quality"] == "none"
    assert all(row['time']['range_text'] == 'Not measured' for row in (publication, quick, sketch, full))
    assert len({row['time']['reference_range_text'] for row in (publication, quick, sketch, full)}) == 4


def test_the_visible_client_keeps_both_publication_escape_hatches():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "web", "creation-checklist.js"),
              encoding="utf-8") as handle:
        source = handle.read()
    with open(os.path.join(root, "web", "generation-runner.js"),
              encoding="utf-8") as handle:
        runner = handle.read()
    with open(os.path.join(root, "web", "index.html"), encoding="utf-8") as handle:
        markup = handle.read()
    assert 'id="create-generation-preflight"' in markup
    assert "Use Draft finish" in source
    assert "Stop after this plate" in runner
    assert "collectAtlasOptions?.()" in runner
    assert "atlas_options: atlasOptions" in runner


def _preflight_with_free_bytes(monkeypatch, tmp_path, free_bytes, **kwargs):
    """Run a preflight against a disk of a chosen size."""
    import shutil
    from collections import namedtuple

    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(
        shutil, "disk_usage",
        lambda _path: usage(total=free_bytes * 2, used=free_bytes,
                            free=free_bytes))
    options = {"cfg": CONFIG, "tier": "full", "atlas": True,
               "atlas_options": ALL_SHEETS, "history": [],
               "storage_path": tmp_path}
    options.update(kwargs)
    return preflight(**options)


def test_a_large_output_is_measured_against_the_disk_it_lands_on(
        monkeypatch, tmp_path):
    """The flat 500 MiB line warned about a 100 MB run on a machine with
    506 GiB free, which teaches an author to ignore the warning that matters.

    CartoVox can read free space, so the question is what share of it the run
    takes.
    """
    roomy = _preflight_with_free_bytes(monkeypatch, tmp_path, 500 * 1024 ** 3)
    assert "large-output" not in {w["id"] for w in roomy["warnings"]}

    upper = roomy["storage"]["range_bytes"][1]
    # A disk with exactly twice the run in it is the boundary: half of free.
    boundary = _preflight_with_free_bytes(
        monkeypatch, tmp_path, int(upper / STORAGE_WARNING_FREE_SHARE))
    ids = {w["id"] for w in boundary["warnings"]}
    assert "large-output" in ids

    text = next(w["text"] for w in boundary["warnings"]
                if w["id"] == "large-output")
    assert "% of the" in text, "the warning must say what share it is taking"


def test_a_roomy_disk_still_warns_when_the_run_would_not_fit(
        monkeypatch, tmp_path):
    """The two storage warnings answer different questions and both stay:
    `large-output` is about proportion, `low-disk` about fitting at all."""
    tight = _preflight_with_free_bytes(monkeypatch, tmp_path, 64 * 1024 ** 2)
    ids = {w["id"] for w in tight["warnings"]}
    assert "low-disk" in ids
    assert "large-output" in ids


def test_the_flat_threshold_is_only_a_fallback_for_an_unreadable_disk(
        monkeypatch, tmp_path):
    """A warning that can never fire is no better than one that always does."""
    import world.generation_preflight as module

    monkeypatch.setattr(module, "disk_space", lambda _path=None: {
        "path": str(tmp_path), "available": False, "free_bytes": None,
        "total_bytes": None, "free_text": "Unavailable"})
    result = preflight(cfg=CONFIG, tier="full", atlas=True,
                       atlas_options=ALL_SHEETS, history=[],
                       storage_path=tmp_path)
    warning = next((w for w in result["warnings"]
                    if w["id"] == "large-output"), None)
    assert warning is not None
    assert "fallback" in warning["text"]


def test_memory_is_estimated_from_the_measured_tiers_and_warns_when_tight(monkeypatch):
    from dataclasses import replace
    from world import generation_preflight as gp
    from world import plate_memory
    monkeypatch.setattr(plate_memory, "machine_memory", lambda: (16 * 1024 ** 3, 32 * 1024 ** 3))
    estimates = {tier: preflight(cfg=CONFIG, tier=tier)["memory"]["estimate_bytes"]
                 for tier in ("sketch", "quick", "full")}
    for (_cells, serial, _together), tier in zip(gp.MEASURED_PEAK_BYTES, ("sketch", "quick", "full")):
        # One season at a time (the fixture), with the transport kernel,
        # whose grouped flows are in the measured figure already.
        assert estimates[tier] == int(serial * gp.PEAK_MEMORY_MARGIN)
    bigger = gp.memory_estimate(replace(CONFIG, width=2880, height=1440), workers=1)["estimate_bytes"]
    assert bigger > estimates["full"], "a grid past Full follows the last measured slope"
    assert not any(w["id"] == "low-memory" for w in preflight(cfg=CONFIG, tier="full")["warnings"])

    monkeypatch.setattr(plate_memory, "machine_memory", lambda: (2 * 1024 ** 3, 8 * 1024 ** 3))
    tight = preflight(cfg=CONFIG, tier="full")
    assert tight["memory"]["fits"] is False
    warning = next(w for w in tight["warnings"] if w["id"] == "low-memory")
    assert tight["memory"]["estimate_text"] in warning["text"]
    assert "or choose Quick" in warning["text"]
    assert not any(w["id"] == "low-memory" for w in preflight(cfg=CONFIG, tier="sketch")["warnings"])

    monkeypatch.setattr(plate_memory, "machine_memory", lambda: (0, 0))
    unknown = preflight(cfg=CONFIG, tier="full")["memory"]
    assert unknown["fits"] is None and unknown["available_text"] == "Unavailable"


def test_the_preflight_says_where_the_world_will_be_saved(tmp_path, monkeypatch):
    """Create's build step names the folder; home reads as ~ there."""
    from world.generation_preflight import library_location
    monkeypatch.setenv("HOME", str(tmp_path))
    library = tmp_path / "CartoVox" / "worlds"
    assert library_location(library) == os.path.join("~", "CartoVox", "worlds")
    assert library_location(None) == ""
    elsewhere = tmp_path.parent / "elsewhere"
    assert library_location(elsewhere) == str(elsewhere.resolve()) or \
        library_location(elsewhere) == os.path.abspath(elsewhere)
    result = preflight(cfg=CONFIG, tier="sketch", storage_path=library)
    assert result["storage"]["location"] == os.path.join("~", "CartoVox", "worlds")


def test_an_installation_without_the_transport_kernel_quotes_the_run_without_it(monkeypatch):
    """The reference machine took about twice as long at Full without the
    kernel; an app that could not build it must not quote the faster run."""
    from world import transport_kernel
    from world.generation_preflight import (
        BASE_DURATION_SECONDS, BASE_DURATION_SECONDS_WITHOUT_KERNEL,
        REFERENCE_NOTE, REFERENCE_NOTE_WITHOUT_KERNEL)
    def quotes():
        world = preflight(cfg=CONFIG, tier="full")
        atlas = preflight(cfg=CONFIG, tier="full", atlas=True, atlas_options=ALL_SHEETS)
        return world, atlas["time"]["reference_range_seconds"]
    with_kernel, publication_with = quotes()
    assert with_kernel["time"]["reference_range_seconds"] == list(BASE_DURATION_SECONDS["full"])
    assert with_kernel["reference_note"] == REFERENCE_NOTE
    monkeypatch.setattr(transport_kernel, "available", lambda: False)
    without, publication_without = quotes()
    assert without["time"]["reference_range_seconds"] == list(BASE_DURATION_SECONDS_WITHOUT_KERNEL["full"])
    assert without["reference_note"] == REFERENCE_NOTE_WITHOUT_KERNEL
    assert REFERENCE_NOTE_WITHOUT_KERNEL in without["time"]["text"]
    # The 320.3 s fallback trial is inside its own band. It was timed on the
    # earlier reference machine, which the fallback note names; the compiled
    # bands come from a different machine, so the two are not compared.
    low, high = BASE_DURATION_SECONDS_WITHOUT_KERNEL["full"]
    assert low < 320.3 < high
    assert "Apple M5 Pro MacBook Pro" in REFERENCE_NOTE_WITHOUT_KERNEL
    assert "Apple M5 Pro MacBook Pro" in without["time"]["note"]
    # Only the simulation part of a publication quote moves. The two large
    # total ranges are independently rounded to minute boundaries.
    shift = [b - a for a, b in zip(BASE_DURATION_SECONDS["full"], BASE_DURATION_SECONDS_WITHOUT_KERNEL["full"])]
    for with_seconds, without_seconds, simulation_shift in zip(publication_with, publication_without, shift):
        assert abs(without_seconds - with_seconds - simulation_shift) < 60


def test_durations_round_half_up(monkeypatch):
    """round() goes to the even neighbour: the Full band 150-270 s read
    "2 min-4 min" around a quoted 3 minutes."""
    from world import transport_kernel
    from world.generation_preflight import _duration
    assert [_duration(s) for s in (44.5, 89.4, 150, 210, 270, 5670)] == [
        "45 sec", "89 sec", "3 min", "4 min", "5 min", "1.6 hr"]
    assert preflight(cfg=CONFIG, tier="full")["time"]["reference_range_text"] == "2 min–6 min"
    assert preflight(cfg=CONFIG, tier="quick")["time"]["reference_range_text"] == "45 sec–3 min"
    assert preflight(cfg=CONFIG, tier="sketch")["time"]["reference_range_text"] == "15 sec–45 sec"
    monkeypatch.setattr(transport_kernel, "available", lambda: False)
    assert preflight(cfg=CONFIG, tier="full")["time"]["reference_range_text"] == "4 min–8 min"


@pytest.mark.parametrize("cores, kernel, said", [(4, True, True), (8, True, False), (4, False, False)])
def test_a_computer_with_few_cores_is_told_the_four_core_times(monkeypatch, cores, kernel, said):
    """The reference was timed on 24 cores; four take about twice as long.
    The four-core run used the compiled kernel, so a build without it is
    not quoted that run."""
    from world import generation_performance, transport_kernel
    from world.generation_preflight import REFERENCE_FEW_CORES
    monkeypatch.setattr(generation_performance, "physical_cores", lambda: cores)
    monkeypatch.setattr(transport_kernel, "available", lambda: kernel)
    time = preflight(cfg=CONFIG, tier="quick")["time"]
    assert (REFERENCE_FEW_CORES in time["text"]) is said
    assert (REFERENCE_FEW_CORES in time["note"]) is said


def test_the_reference_says_which_python_it_was_measured_under():
    from world.generation_preflight import REFERENCE_NOTE, REFERENCE_NOTE_WITHOUT_KERNEL
    for note in (REFERENCE_NOTE, REFERENCE_NOTE_WITHOUT_KERNEL):
        assert "Python 3.14" in note and "packaged app has not been timed" in note


def _fit_estimate(width, height):
    return int(memory_estimate(
        dataclasses.replace(CONFIG, width=width, height=height),
        workers=1)["estimate_bytes"])


@pytest.fixture
def roomy_machine(monkeypatch):
    """The budget is clamped to the machine, which may be a small one."""
    from world import read_caches
    monkeypatch.setattr(read_caches, "room_for_work", lambda: (48 * 1024**3, 64 * 1024**3))


def test_fit_grid_walks_the_tiers_step_and_keeps_the_coarsest(roomy_machine):
    for too_small in (0, 1):
        assert fit_grid(CONFIG, budget_bytes=too_small)["width"] == 360
        assert fit_grid(CONFIG, budget_bytes=too_small)["too_small"] is True

    for width, height in ((360, 180), (720, 360), (1440, 720), (2880, 1440)):
        chosen = fit_grid(CONFIG, budget_bytes=_fit_estimate(width, height))
        assert (chosen["width"], chosen["height"]) == (width, height)
        assert chosen["cells"] == width * height
        assert chosen["cell_km"] == pytest.approx(
            2 * 3.141592653589793 * CONFIG.radius_km / width)
        assert chosen["too_small"] is False
    assert fit_grid(
        CONFIG, budget_bytes=_fit_estimate(360, 180) - 1)["width"] == 360
    assert fit_grid(
        CONFIG, budget_bytes=_fit_estimate(360, 180) - 1)["too_small"] is True


def test_fit_budget_defaults_to_free_memory_and_is_clamped_to_the_machine(monkeypatch):
    from types import SimpleNamespace
    from world import read_caches
    gib = 1024 ** 3
    monkeypatch.setattr(read_caches, "room_for_work", lambda: (4 * gib, 8 * gib))
    assert fit_budget_default_bytes() == 4 * gib
    chosen = fit_grid(CONFIG, budget_bytes=64 * gib)
    assert chosen["budget_bytes"] == 8 * gib
    assert chosen["total_bytes"] == 8 * gib


def test_fit_grid_says_when_a_real_earth_source_is_resampled(roomy_machine):
    finer = fit_grid(CONFIG, budget_bytes=_fit_estimate(2880, 1440),
                     source_kind="real_earth")
    assert finer["width"] == 2880
    assert finer["resampled"] is True
    source = fit_grid(CONFIG, budget_bytes=_fit_estimate(1440, 720),
                      source_kind="real_earth")
    assert source["width"] == 1440
    assert source["resampled"] is False


def test_the_preflight_and_make_choices_quote_the_fit_grid(tmp_path):
    from world.creation_checklist import plan
    budget = _fit_estimate(720, 360)
    result = preflight(cfg=CONFIG, tier="full", history=[],
                       storage_path=tmp_path, fit_budget_bytes=budget)
    chosen = result["fit"]
    assert (chosen["width"], chosen["height"]) == (720, 360)
    assert result["shape"]["grid"]["width"] == 720
    assert result["shape"]["grid"]["height"] == 360
    assert result["memory"]["estimate_bytes"] == chosen["estimate_bytes"]
    assert chosen["base_tier"] == "quick"

    resolved = plan(preset_config=CONFIG, tier="full", history=[],
                    storage_path=tmp_path, fit_budget_bytes=budget)
    assert resolved["preflight"]["fit"]["width"] == 720
    assert resolved["choices"]["fit"]["width"] == 720
    assert resolved["choices"]["fit"]["tier"] == "quick"
    assert resolved["choices"]["fit"]["too_small"] is False


def test_a_grid_finer_than_full_quotes_more_time_and_space_than_full(tmp_path):
    """"Fit to my memory" at 2880 x 1440 quoted a Full world's 2-6 min and
    360-1000 MiB beside 3.4 times its memory."""
    full = preflight(cfg=CONFIG, tier="full", history=[], storage_path=tmp_path)
    fit = preflight(cfg=CONFIG, tier="full", history=[], storage_path=tmp_path,
                    width=2880, height=1440)
    for ask in (lambda report: report["time"]["reference_range_seconds"],
                lambda report: report["storage"]["range_bytes"]):
        assert ask(fit)[0] >= 2 * ask(full)[0]
        assert ask(fit)[1] >= 2 * ask(full)[1]
    # The one 2880 x 1440 build timed on the reference machine: about 500 s.
    low, high = fit["time"]["reference_range_seconds"]
    assert low <= 500 <= high
    coarser = preflight(cfg=CONFIG, tier="full", history=[], storage_path=tmp_path,
                        width=1200, height=600)
    assert coarser["storage"]["range_bytes"] == full["storage"]["range_bytes"]


def test_sizes_are_said_with_the_readers_decimal_mark(tmp_path):
    """German read "14.1 GiB" in Create and Real Earth: the size was English
    text the client could not write again (QA116S turn 2)."""
    from world.creation_checklist import plan
    from world.generation_preflight import GIB, MIB, _format_bytes
    from world.job_costs import cost
    from world.ui_text import Text, say, sidecars

    assert str(_format_bytes(14.1 * GIB)) == "14.1 GiB"
    assert say(_format_bytes(14.1 * GIB), "de") == "14,1 GiB"
    assert say(Text("about {size}", size=_format_bytes(14.1 * GIB)), "de").endswith("14,1 GiB")
    assert say(_format_bytes(300 * MIB), "de") == "300 MiB"
    quote = cost(int(14.1 * GIB), 60, room=(int(20.5 * GIB), int(32 * GIB)), fallback=Text("Smaller"))
    assert "14,1 GiB" in say(quote["text"], "de") and "20,5 GiB" in say(quote["text"], "de")

    resolved = sidecars(plan(preset_config=CONFIG, tier="full", history=[], storage_path=tmp_path))
    memory = resolved["preflight"]["memory"]
    assert memory["i18n"]["estimate_text"]["values"]["size"]["join"][0]["digits"] == 1
    storage = resolved["preflight"]["storage"]
    assert "join" in storage["i18n"]["range_text"]["values"]["low"]
    assert "join" in storage["free"]["i18n"]["free_text"]


#: Whole saved world folders, in MiB, as the Library and build history count
#: them (QA116S turn 5): the 50 Discover catalogue worlds, eleven builds on a
#: second machine and, for flat Sketch, the Discover flat shelf. Each is a
#: draft world plate only, as the catalogue recipes ask.
MEASURED_MIB = {
    ('full', 'globe'): [428.6, 834.1],
    ('quick', 'flat'): [50.0, 55.2, 55.3, 58.3, 73.2],
    ('quick', 'globe'): [174.6, 191.9, 204.0, 205.4, 219.7, 221.9, 222.3, 224.1, 224.3, 225.4, 225.9, 232.3, 233.2, 235.1, 235.7, 239.0, 239.6, 241.9, 242.2, 242.3, 242.7, 242.7, 242.9, 243.5, 244.2, 245.1, 245.4, 249.2, 251.4, 253.0, 254.4, 255.4, 255.7, 256.5, 257.5, 259.2, 259.3, 260.0, 260.2, 264.5, 265.0, 265.9, 273.0, 285.5, 310.2, 321.8, 333.5],
    ('sketch', 'flat'): [19.2, 19.7, 22.0, 29.5, 30.1, 32.2, 32.5, 36.8, 39.4, 40.4, 40.9, 44.8, 47.0, 50.3, 52.8, 55.3, 62.2, 63.3],
    ('sketch', 'globe'): [102.2, 141.5, 148.5, 155.2, 161.5, 163.6, 173.3],
}


@pytest.mark.parametrize("tier,shape", sorted(MEASURED_MIB))
def test_the_quoted_disk_band_holds_every_measured_world(tier, shape, tmp_path):
    """Create quoted 70-140 MiB for a Sketch world and 120-240 MiB for a
    Quick one; four of seven Sketch and 24 of 47 Quick worlds saved more, and
    a flat world a quarter of either (QA116S turn 5). The band now holds
    every measured world with a little room, and is no wider than the
    measured spread with that room."""
    from dataclasses import replace
    options = {"projection": "equal-earth", "quality": "draft", "include_world": True,
               "include_continents": False, "include_regions": False, "label_output": "named",
               "label_profile": "balanced", "lake_profile": "balanced", "edition": "none"}
    cfg = replace(CONFIG, world_shape=shape)
    low, high = preflight(cfg=cfg, tier=tier, atlas=True, atlas_options=options,
                          history=[], storage_path=tmp_path)["storage"]["range_bytes"]
    measured = [value * MIB for value in MEASURED_MIB[(tier, shape)]]
    assert low <= min(measured) and max(measured) <= high, (low / MIB, high / MIB)
    assert min(measured) - low >= 0.04 * min(measured) and high - max(measured) >= 0.04 * max(measured)
    assert high / low <= 1.5 * max(measured) / min(measured)


@pytest.mark.parametrize("free,total,tier,offer,possible", [
    (4.5, 7.6, "full", "quick", True),      # an 8 GB laptop with a browser open
    (2.0, 7.6, "full", "sketch", True),
    (1.0, 7.6, "full", None, True),
    (2.0, 7.6, "quick", "sketch", True),
    (3.0, 4.0, "full", "quick", False),     # a 4 GB computer never finishes Full
    (7.5, 7.6, "full", "fits", True),
    (0, 0, "full", "fits", True),           # memory that cannot be read is not guessed at
])
def test_a_world_that_does_not_fit_is_offered_the_size_that_does(
        monkeypatch, free, total, tier, offer, possible):
    from world.generation_preflight import GIB, new_world_shortfall, tier_estimate_bytes
    monkeypatch.setattr("world.read_caches.room_for_work",
                        lambda: (int(free * GIB), int(total * GIB)))
    short = new_world_shortfall(tier_estimate_bytes(tier), tier=tier)
    if offer == "fits":
        assert short is None
        return
    assert short["offer"] == offer and short["possible"] is possible
    assert (short["anyway_label"] is not None) is possible
    if offer:
        assert tier_estimate_bytes(offer) <= short["available_bytes"]
        assert short["offer_label"] == f"Build {offer.capitalize()} instead"
    assert new_world_shortfall(tier_estimate_bytes(tier), tier=tier, resizable=False)["offer"] is None
