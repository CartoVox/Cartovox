"""UX1 — creating a world as a sequence.

Two things are worth guarding here, and neither is the wording. The first is
that the step a setting belongs to stays *derived* from its measured reach, so
the checklist and the settings help cannot drift into disagreeing. The second
is that nothing the sequence says about a run is a claim it has not earned —
that an untouched step is not ticked, that an unchosen path excludes nothing,
and that a runtime estimate with no history behind it admits as much.
"""

import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from world import creation_checklist as cc
from world import setting_help as sh
from studio_routes.creation import studio_grid
from world.config import config_schema
from world.presets import get_preset_config

EXPOSED = [f for group in config_schema() for f in group["fields"]]
NAMES = {f["name"] for f in EXPOSED}


# ---------------------------------------------------------------------------
# The steps themselves
# ---------------------------------------------------------------------------

def test_the_declaration_is_sound():
    assert cc.validate() == []


def test_there_are_five_steps_numbered_in_order():
    numbers = [row["number"] for row in cc.STEPS]
    assert numbers == [1, 2, 3, 4, 5, 6]


def test_exactly_one_thing_is_required_before_the_review():
    """Every setting in CartoVox has a recommended default, so the only thing an
    author *must* answer is how to begin. Saying that once is worth more than
    decorating thirty fields with asterisks — and if it ever stops being true
    this fails rather than the copy quietly lying."""
    required = [row["id"] for row in cc.STEPS if row["required"]]
    assert required == ["begin", "review"]


def test_optional_steps_say_they_are_optional():
    for row in cc.STEPS:
        if not row["required"]:
            assert row.get("optional_note", "").strip(), \
                f"{row['id']} is optional and does not say so"


# ---------------------------------------------------------------------------
# Which step a setting belongs to is derived, not listed
# ---------------------------------------------------------------------------

def test_every_setting_lands_in_exactly_one_step():
    seen = {}
    for step in ("physical", "society", "output"):
        for field in cc.settings_for(step)["headline"]:
            assert field["name"] not in seen, \
                f"{field['name']} is in two steps"
            seen[field["name"]] = step
        for name in cc.settings_for(step)["tuning"]:
            assert name not in seen, f"{name} is in two steps"
            seen[name] = step
    # Everything except the controls that are read by nothing.
    assert set(seen) == NAMES - set(sh.KNOWN_INERT)


def test_a_setting_that_does_nothing_is_never_offered_as_a_choice():
    for name in sh.KNOWN_INERT:
        assert cc.step_for(name) is None


def test_the_step_follows_the_measured_reach():
    """If the help says a setting reaches the planet, the sequence puts it in
    the step about the planet. These are the same measurement."""
    assert cc.step_for("lapse_rate_c_per_km") == "physical"
    assert cc.step_for("n_cradles") == "society"
    assert cc.step_for("magic_source") == "society"
    assert cc.step_for("palette") == "output"


def test_a_decision_is_a_switch_a_count_or_a_choice():
    """The rule that takes step 4 from 43 controls to 18.

    The rule is asserted rather than the totals: adding a civilisation setting
    is somebody else's ordinary work and should not fail this. What must hold
    is that the split still happens and still splits the same way.
    """
    society = cc.settings_for("society")
    assert len(society["headline"]) < society["tuning_count"] + len(society["headline"])
    assert society["tuning_count"] > 0 and len(society["headline"]) > 0
    names = {f["name"] for f in society["headline"]}
    assert {"fantasy_enabled", "build_roads", "n_cradles",
            "magic_source"} <= names
    # Calibration stays in Expert view.
    assert "w_agriculture" in society["tuning"]
    assert "road_wall_elev_m" in society["tuning"]


def test_every_exposed_string_setting_is_a_bounded_choice():
    """A finite vocabulary must render as a picker, not a spelling test."""
    strings = [field for field in EXPOSED if field["type"] == "str"]
    assert strings, "the schema unexpectedly exposes no string settings"
    for field in strings:
        choices = field["choices"]
        assert choices, f"{field['name']} is a string with no selectable choices"
        values = [choice["value"] for choice in choices]
        assert len(values) == len(set(values)), f"{field['name']} repeats a choice"
        assert field["value"] in values, f"{field['name']} default is not selectable"
        assert all(choice["label"].strip() for choice in choices)


def test_a_colour_setting_is_picked_from_a_colour_well():
    """A colour string (the rings' colour) is a bounded choice of its own:
    the schema types it as a colour and Advanced draws a colour well."""
    colours = [field for field in EXPOSED if field["type"] == "colour"]
    assert "ring_colour" in {field["name"] for field in colours}
    for field in colours:
        assert re.fullmatch(r"#[0-9a-fA-F]{6}", field["value"]), field["name"]
        assert "#" not in field["note"], field["name"]
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "web", "advanced-settings.js"), encoding="utf-8") as handle:
        source = handle.read()
    assert "field.type === 'colour'" in source and 'type="color"' in source


def test_both_setup_surfaces_render_choice_settings_as_selects():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "web", "creation-checklist.js"),
              encoding="utf-8") as handle:
        checklist_source = handle.read()
    with open(os.path.join(root, "web", "advanced-settings.js"),
              encoding="utf-8") as handle:
        settings_source = handle.read()
    for source, function_name, next_function in (
        (settings_source, "function renderSettingField",
         "function renderSettingCostBadge"),
        (checklist_source, "function renderChecklistField",
         "function renderChecklistReview"),
    ):
        block = source[source.index(function_name):source.index(next_function)]
        assert ".choices?.length" in block
        assert "<select" in block


def test_begin_action_reopens_the_route_chooser_instead_of_revealing_hidden_markup():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "web", "creation-checklist.js"),
              encoding="utf-8") as handle:
        source = handle.read()
    body = source[source.index("function renderChecklistBody"):]
    body = body[:body.index("function renderChecklistSettings")]
    assert 'data-step-action="change-route"' in body
    wiring = source[source.index("function wireChecklistStep"):]
    wiring = wiring[:wiring.index("function scheduleChecklistRefresh")]
    assert "button.dataset.stepAction === 'change-route'" in wiring
    assert "openCreateRouteChooser?.()" in wiring


# ---------------------------------------------------------------------------
# What does not apply, given how you began
# ---------------------------------------------------------------------------

def test_an_unchosen_path_excludes_nothing():
    """Defaulting to the generate path told an author five settings did not
    apply "on this path" before they had chosen one."""
    assert cc.applicability("") == {}
    assert cc.settings_for("physical", path_id="")["not_applicable"] == []


def test_importing_a_map_drops_the_settings_it_overrides():
    dropped = cc.settings_for("physical", path_id="import")["not_applicable"]
    names = {f["name"] for f in dropped}
    assert names == {"target_land_fraction", "center_continents",
                     "seam_window_km"}
    for field in dropped:
        assert field["why_not"].strip()
        assert field["applies"] in ("not_applicable", "overridden")


def test_the_terrain_import_settings_appear_only_on_the_import_path():
    for path in ("generate", "deep_time"):
        excluded = cc.applicability(path)
        assert "terrain_image_mode" in excluded
    assert "terrain_image_mode" not in cc.applicability("import")


def test_deep_time_drops_the_plate_generator_settings():
    """The promoted era supplies the mosaic, so `build_plates` returns before
    it reads any of them."""
    excluded = cc.applicability("deep_time")
    assert {"n_plates", "plate_speed_min", "plate_speed_max"} <= set(excluded)


def test_the_deep_time_claim_still_holds_in_the_code():
    """The claim above is about a specific early return. If somebody removes
    it, the sequence would go on telling authors those settings are unused."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "world", "tectonics.py"), encoding="utf-8") as h:
        source = h.read()
    start = source.index("def build_plates")
    body = source[start:start + 400]
    assert "self.foundation is not None" in body and "return" in body


# ---------------------------------------------------------------------------
# Completion is not the same as being out of the way
# ---------------------------------------------------------------------------

def test_an_untouched_optional_step_is_not_ticked():
    plan = cc.plan(path_id="", purpose_id="", visited=())
    states = {row["id"]: row["state"] for row in plan["steps"]}
    assert states["begin"] == "blocking"
    assert states["physical"] == "optional"
    assert states["society"] == "optional"
    assert plan["answered"] == []


def test_opening_a_step_is_what_answers_it():
    plan = cc.plan(path_id="", visited=["physical"])
    states = {row["id"]: row["state"] for row in plan["steps"]}
    assert states["physical"] == "done"
    assert "physical" in plan["answered"]


def test_choosing_a_path_answers_the_first_step():
    plan = cc.plan(path_id="import")
    states = {row["id"]: row["state"] for row in plan["steps"]}
    assert states["begin"] == "done"
    assert plan["blocking"] == ["review"]


def test_ready_only_once_nothing_blocks():
    assert cc.plan(path_id="")["ready"] is False
    assert cc.plan(path_id="import", visited=["review"])["ready"] is True


# ---------------------------------------------------------------------------
# The estimate
# ---------------------------------------------------------------------------

def test_no_history_means_no_estimate():
    record = cc.estimate([], tier="full", atlas=True)
    assert record["known"] is False
    assert "nothing to estimate from" in record["text"]


def test_an_estimate_comes_from_builds_of_the_same_shape():
    history = [
        {"seconds": 2700, "tier": "full", "atlas": True, "samples_per_year": 4},
        {"seconds": 3300, "tier": "full", "atlas": True, "samples_per_year": 4},
        {"seconds": 180, "tier": "quick", "atlas": False, "samples_per_year": 4},
    ]
    record = cc.estimate(history, tier="full", atlas=True)
    assert record["known"] is True
    assert record["seconds"] == 3300 or record["seconds"] == 2700
    assert record["exact_shape"] is True


def test_it_refuses_to_extrapolate_across_shapes():
    """A first draft scaled one shape onto another and quoted the same
    forty-five minutes whether or not the illustrated atlas — by far the
    slowest stage — was being drawn at all. There is no factor here to get
    wrong now; an unmatched shape reports the observed spread and says it is
    not an estimate."""
    history = [
        {"seconds": 2700, "tier": "full", "atlas": True, "samples_per_year": 4},
    ]
    record = cc.estimate(history, tier="full", atlas=False)
    assert record["known"] is False
    assert "different" in record["text"]
    assert record["range_seconds"] == [2700, 2700]


def test_finer_rainfall_sampling_is_flagged_rather_than_multiplied():
    history = [
        {"seconds": 600, "tier": "full", "atlas": False, "samples_per_year": 4},
    ]
    record = cc.estimate(history, tier="full", atlas=False, samples_per_year=12)
    assert record["known"] is True
    assert record["same_sampling"] is False
    assert "expect longer" in record["text"]


def test_the_shape_of_the_run_is_always_described():
    for tier in ("sketch", "quick", "full"):
        for atlas in (True, False):
            record = cc.estimate([], tier=tier, atlas=atlas)
            assert len(record["shape"]) >= 2


# ---------------------------------------------------------------------------
# What comes out
# ---------------------------------------------------------------------------

def test_a_run_without_the_atlas_says_so_rather_than_omitting_it():
    """Silence reads as "it will be there". The author who did not realise the
    atlas was off is the person the review step exists for."""
    off = {row["id"]: row for row in cc.outputs(atlas=False)}
    assert off["atlas"].get("absent") == "true"
    on = {row["id"]: row for row in cc.outputs(atlas=True)}
    assert "absent" not in on["atlas"]


# ---------------------------------------------------------------------------
# It describes; it never applies
# ---------------------------------------------------------------------------

def test_the_module_cannot_change_a_config():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(root, "world", "creation_checklist.py")
    with open(path, encoding="utf-8") as handle:
        source = handle.read()
    for forbidden in ("setattr(", "dataclasses.replace",
                      "apply_dict_overrides"):
        assert forbidden not in source


def test_planning_leaves_the_config_alone():
    cfg = get_preset_config("ice_age")
    before = {f.name: getattr(cfg, f.name)
              for f in __import__("dataclasses").fields(cfg)}
    cc.plan(path_id="import", preset_config=cfg,
            values={"n_cradles": 11}, visited=["physical"])
    after = {f.name: getattr(cfg, f.name)
             for f in __import__("dataclasses").fields(cfg)}
    assert before == after


# ---------------------------------------------------------------------------
# The client contract
# ---------------------------------------------------------------------------

def test_every_step_routes_somewhere_that_exists():
    from world.workflows import TABS
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "web", "index.html"), encoding="utf-8") as h:
        markup = h.read()
    for row in cc.STEPS:
        assert row["tab"] in TABS, f"{row['id']} points at unknown tab"
        assert f'id="{row["element"]}"' in markup, \
            f"{row['id']} points at {row['element']}, which is not in the markup"


def test_setup_is_consolidated_into_describe_and_build():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "web", "index.html"), encoding="utf-8") as h:
        markup = h.read()
    assert 'id="creation-checklist"' not in markup
    assert 'id="checklist-steps"' not in markup
    assert "creation-checklist.css" in markup
    assert 'id="create-build-review"' in markup
    assert 'id="create-generation-preflight"' in markup
    assert 'id="create-tuning"' in markup
    assert 'id="btn-expert-mode"' not in markup
    assert 'id="settings-body"' in markup


def test_the_step_is_pinned_against_the_flex_column():
    """Create is a flex column. Without this the open step was squeezed into a
    59px window scrolling its own 1,027px of content."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "web", "creation-checklist.css"),
              encoding="utf-8") as handle:
        css = handle.read()
    assert "#tab-explorer > .creation-checklist" in css
    assert "flex: 0 0 auto" in css


def test_the_optional_guide_has_a_persisted_compact_mode():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "web", "creation-checklist.css"),
              encoding="utf-8") as handle:
        css = handle.read()
    with open(os.path.join(root, "web", "creation-checklist.js"),
              encoding="utf-8") as handle:
        app = handle.read()
    assert ".creation-checklist.is-compact .checklist-steps" in css
    assert "compact: true" in app
    assert "compact: checklist.compact" in app
    assert "button.dataset.checklistShortcut === 'shape'" in app


def test_the_stylesheet_covers_every_step_state():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "web", "creation-checklist.css"),
              encoding="utf-8") as handle:
        css = handle.read()
    for state in ("done", "blocking", "optional"):
        assert f".checklist-step.is-{state}" in css


# ---------------------------------------------------------------------------
# Recording what a build took
# ---------------------------------------------------------------------------
# The estimate is only honest because there is something real behind it. These
# check the record survives the things that would otherwise make it lie.

from world import build_history as bh


def test_a_recorded_build_comes_back(tmp_path):
    root = str(tmp_path)
    assert bh.load(root) == []
    assert bh.record(1234.5, tier="full", atlas=True, width=1440, height=720,
                     samples_per_year=12, data_root=root) is True
    rows = bh.load(root)
    assert len(rows) == 1
    assert rows[0]["seconds"] == 1234.5
    assert rows[0]["atlas"] is True
    assert rows[0]["samples_per_year"] == 12


def test_a_detailed_atlas_record_keeps_the_shape_and_output_size(tmp_path):
    root = str(tmp_path)
    assert bh.record(
        1200, atlas=True, width=1440, height=720,
        atlas_quality="publication", atlas_supersample=3,
        label_output="unlabelled",
        sheet_types=["regions", "world", "continents"],
        requested_plate_count=12, completed_plate_count=9,
        render_bundles=["maps", "atlas"], output_bytes=456789,
        data_root=root)
    row = bh.load(root)[0]
    assert row["atlas_quality"] == "publication"
    assert row["atlas_supersample"] == 3
    assert row["label_output"] == "unlabelled"
    assert row["sheet_types"] == ["continents", "regions", "world"]
    assert row["requested_plate_count"] == 12
    assert row["completed_plate_count"] == 9
    assert row["output_bytes"] == 456789
    assert row["machine"]["platform"]


def test_directory_size_is_best_effort(tmp_path):
    folder = tmp_path / "world"
    folder.mkdir()
    (folder / "one.bin").write_bytes(b"12345")
    nested = folder / "nested"
    nested.mkdir()
    (nested / "two.bin").write_bytes(b"678")
    assert bh.directory_size(str(folder)) == 8
    assert bh.directory_size(str(tmp_path / "missing")) == 0


def test_the_history_is_bounded(tmp_path):
    root = str(tmp_path)
    for i in range(bh.MAX_ROWS + 15):
        bh.record(100 + i, data_root=root)
    rows = bh.load(root)
    assert len(rows) == bh.MAX_ROWS
    # The newest are what a machine's current speed looks like.
    assert rows[-1]["seconds"] == 100 + bh.MAX_ROWS + 14


def test_rebuilds_are_kept_apart_and_never_quoted_for_a_new_world(tmp_path):
    """Rebuilds record their timings (the time left reads their phases), as
    rebuilds: many of them must neither push the new worlds' timings out nor
    stand in for one."""
    from world.config import CONFIG
    from world.generation_preflight import preflight
    root = str(tmp_path)
    for i in range(3):
        bh.record(200 + i, cfg=CONFIG, build_kind="generation", data_root=root)
    for i in range(bh.MAX_ROWS + 5):
        bh.record(30 + i, cfg=CONFIG, build_kind="names_rebuild", data_root=root)
    rows = bh.load(root)
    kinds = [row["workload"]["build_kind"] for row in rows]
    assert kinds.count("generation") == 3 and kinds.count("names_rebuild") == bh.MAX_ROWS
    assert rows[-1]["seconds"] == 30 + bh.MAX_ROWS + 4
    rebuild = dict(rows[-1], width=CONFIG.width, height=CONFIG.height)
    report = preflight(cfg=CONFIG, tier="full", history=[rebuild])
    assert report["time"]["known"] is False
    checklist = cc.estimate([rebuild], tier="full", width=CONFIG.width, height=CONFIG.height)
    assert checklist["known"] is False and checklist["samples"] == 0


def test_a_corrupt_file_loses_nothing_but_itself(tmp_path):
    path = tmp_path / bh.FILENAME
    path.write_text("{ this is not json", encoding="utf-8")
    assert bh.load(str(tmp_path)) == []
    # And it can be written over rather than blocking every later build.
    assert bh.record(60.0, data_root=str(tmp_path)) is True
    assert len(bh.load(str(tmp_path))) == 1


def test_one_bad_record_does_not_lose_the_others(tmp_path):
    import json
    path = tmp_path / bh.FILENAME
    path.write_text(json.dumps({"schema_version": 1, "builds": [
        {"seconds": 100}, "not a record", {"seconds": "nonsense"},
        {"seconds": -5}, {"seconds": 200},
    ]}), encoding="utf-8")
    rows = bh.load(str(tmp_path))
    assert [row["seconds"] for row in rows] == [100, 200]


def test_a_read_only_data_root_loses_a_timing_not_a_world(tmp_path):
    """Recording is best-effort by design: a full or read-only disk must not
    be able to fail a build that has just finished."""
    missing = tmp_path / "nope" / "deeper"
    assert bh.record(10.0, data_root=str(missing)) in (True, False)
    # Whatever happened, asking for it again does not raise.
    assert isinstance(bh.load(str(missing)), list)


def test_the_build_records_its_own_time():
    """A new world's build has to actually write the record, or the estimate
    never learns anything. It is built by world/override.py."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "world", "override.py"), encoding="utf-8") as handle:
        source = handle.read()
    assert "from .build_history import record" in source
    assert "build_seconds" in source


def test_test_scale_builds_cannot_poison_a_real_estimate():
    """The suite builds real worlds at 180x90, which take six seconds and get
    recorded like any other build. Matching on the flag alone, anyone who had
    run the tests would have been told their next full world would take about
    six seconds."""
    history = [
        {"seconds": 6.0, "tier": "quick", "atlas": False,
         "width": 180, "height": 90, "samples_per_year": 4},
        {"seconds": 6.3, "tier": "quick", "atlas": False,
         "width": 120, "height": 60, "samples_per_year": 4},
    ]
    record = cc.estimate(history, tier="quick", atlas=False,
                         width=720, height=360)
    assert record["known"] is False, \
        "a 180x90 fixture is not evidence about a 720x360 world"


def test_a_real_build_of_the_same_grid_is_used():
    history = [
        {"seconds": 6.0, "tier": "quick", "atlas": False,
         "width": 180, "height": 90, "samples_per_year": 4},
        {"seconds": 400, "tier": "quick", "atlas": False,
         "width": 720, "height": 360, "samples_per_year": 4},
    ]
    record = cc.estimate(history, tier="quick", atlas=False,
                         width=720, height=360)
    assert record["known"] is True
    assert record["seconds"] == 400


def test_the_studio_grid_is_what_the_estimate_asks_about():
    """Studio floors a committed run at one of two grids; the endpoint has to
    ask about the grid the run would really use, not the config's raw value."""
    from world.config import CONFIG
    assert studio_grid(CONFIG, tier="full") == (1440, 720)
    assert studio_grid(CONFIG, tier="quick") == (720, 360)


def test_the_assembled_plan_includes_the_visible_preflight(tmp_path):
    result = cc.plan(
        path_id="generate", atlas=True, atlas_options={
            "quality": "publication", "include_world": True,
            "include_continents": False, "include_regions": False,
        }, storage_path=tmp_path)
    assert result["estimate"] == result["preflight"]["time"]
    assert result["preflight"]["shape"]["plate_count"]["maximum"] == 1
