"""The Erosion Lab: show the model working, and show what it is not.

The item is explicit — *do not describe repeated erosion passes as a literal
time-integrated sediment model* — so the properties this suite defends are:

* the bench runs the *same* kernel the simulation runs, not a lookalike;
* the approximation is measured rather than admitted, and the measurement is
  right about its own direction; and
* nothing is written until an author accepts.
"""

import json
import math
import os

import numpy as np
import pytest

from world import erosion_lab as el


COLUMNS, ROWS = 256, 128


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """A world with real relief, real lowlands and a real coast."""
    directory = tmp_path_factory.mktemp("eroded")
    longitude = np.linspace(-np.pi, np.pi, COLUMNS, endpoint=False)
    latitude = np.linspace(np.pi / 2, -np.pi / 2, ROWS)
    lon2d, lat2d = np.meshgrid(longitude, latitude)
    elevation = (2600.0 * np.cos(lat2d * 1.7) * np.sin(lon2d * 2.3)
                 + 1100.0 * np.sin(lat2d * 4.0 + lon2d * 1.5)
                 + 340.0 * np.cos(lon2d * 9.0) * np.cos(lat2d * 7.0)
                 - 250.0)
    land = elevation > 0.0
    np.savez_compressed(
        str(directory / "world_data.npz"),
        elevation=elevation.astype(np.float32), land=land,
        glacial_erosion_m=np.where(
            np.abs(lat2d) > 1.0, 120.0, 0.0).astype(np.float32))
    with open(directory / "world_config.json", "w", encoding="utf-8") as handle:
        json.dump({"seed": 9, "radius_km": 6100.0, "erosion_passes": 2,
                   "erosion_strength": 1.0, "river_threshold_km2": 9000.0},
                  handle)
    return str(directory)


# ---------------------------------------------------------------------------
# The bench runs the model, not a lookalike of it
# ---------------------------------------------------------------------------

def test_the_bench_calls_the_simulations_own_erosion_kernel():
    """A lab that models the model is worse than no lab.

    `Hydrology.erode` and `erosion_lab.run_passes` must reach the same
    function, so this asserts the simulator delegates rather than keeping a
    second copy of the arithmetic.
    """
    import inspect

    from world import hydrology

    source = inspect.getsource(hydrology.Hydrology.erode)
    assert "erosion_increment" in source
    # And no second copy of the formula hiding in the method.
    assert "2.6e-2" not in source
    assert "erosion_increment" in inspect.getsource(el.run_passes)


def test_the_kernel_separates_the_three_terms_it_applies():
    from world.hydrology import erosion_increment
    from world.sphere import Grid
    from world.config import CONFIG

    grid = Grid(64, 32, 6100.0)
    elevation = np.linspace(3000.0, 10.0, 64)[None, :].repeat(32, axis=0)
    land = np.ones_like(elevation, dtype=bool)
    drainage = np.full(elevation.shape, 5.0e5)
    slope = np.full(elevation.shape, 0.02)
    step = erosion_increment(grid, elevation, land, drainage, slope, CONFIG)
    assert set(step) == {"elevation", "incision", "diffusion", "deposition"}
    assert (step["incision"] > 0).any(), "a steep, wet slope must incise"
    assert step["incision"].max() <= 260.0, "the per-pass cap must hold"


def test_the_two_new_scales_are_neutral_at_one_and_effective_off_it():
    """Both default to 1.0 and multiply existing terms, so a world that does
    not touch them is bit-identical to one built before they existed."""
    import dataclasses

    from world.config import CONFIG
    from world.hydrology import erosion_increment
    from world.sphere import Grid

    grid = Grid(64, 32, 6100.0)
    elevation = np.linspace(3000.0, 10.0, 64)[None, :].repeat(32, axis=0)
    land = np.ones_like(elevation, dtype=bool)
    drainage = np.full(elevation.shape, 5.0e5)
    slope = np.full(elevation.shape, 0.02)

    base = erosion_increment(grid, elevation, land, drainage, slope, CONFIG)
    same = erosion_increment(
        grid, elevation, land, drainage, slope,
        dataclasses.replace(CONFIG, fluvial_erosion_scale=1.0,
                            hillslope_diffusion_scale=1.0))
    for key in base:
        assert np.array_equal(base[key], same[key]), key

    quiet = erosion_increment(
        grid, elevation, land, drainage, slope,
        dataclasses.replace(CONFIG, fluvial_erosion_scale=0.0))
    assert not quiet["incision"].any(), "zero incision must mean zero"
    assert np.allclose(quiet["diffusion"], base["diffusion"]), (
        "the fluvial scale must not touch hillslope creep")

    still = erosion_increment(
        grid, elevation, land, drainage, slope,
        dataclasses.replace(CONFIG, hillslope_diffusion_scale=0.0))
    assert not still["diffusion"].any()
    assert np.allclose(still["incision"], base["incision"])


def test_the_bench_scales_the_kernels_absolute_area_thresholds():
    """Coarsening broke the floodplain test, and the bench built four million
    cubic kilometres of floodplain the real run never would.

    The threshold is an absolute catchment area, so on cells sixteen times
    larger it fires almost everywhere. A scale model has to scale it.
    """
    from world.config import CONFIG
    from world.hydrology import (FLOODPLAIN_MIN_DRAINAGE_KM2,
                                 erosion_increment)
    from world.sphere import Grid

    grid = Grid(64, 32, 6100.0)
    elevation = np.full((32, 64), 500.0)
    land = np.ones_like(elevation, dtype=bool)
    slope = np.zeros_like(elevation)
    drainage = np.full(elevation.shape, FLOODPLAIN_MIN_DRAINAGE_KM2 * 4.0)

    plain = erosion_increment(grid, elevation, land, drainage, slope, CONFIG)
    assert plain["deposition"].any(), "this catchment clears the threshold"

    scaled = erosion_increment(grid, elevation, land, drainage, slope, CONFIG,
                               area_scale=16.0)
    assert not scaled["deposition"].any(), (
        "a bench cell covering sixteen simulation cells must clear the "
        "threshold sixteen times less easily")


# ---------------------------------------------------------------------------
# The approximation, measured
# ---------------------------------------------------------------------------

def test_the_mass_balance_is_right_about_its_own_direction(world):
    """An earlier draft said "lighter" regardless.

    CartoVox's floodplain term adds far more than stream power removes, so a
    surface that finishes *heavier* is the normal case and a hardcoded word
    would have been wrong on essentially every world.
    """
    report = el.preview(world, {"passes": 2})["mass_balance"]
    net = report["net_km3"]
    assert report["direction"] == ("heavier" if net > 0 else "lighter")
    assert f"{abs(net):,.0f} km³ {report['direction']}" in report["statement"]


def test_the_mass_balance_reports_all_three_terms(world):
    report = el.preview(world, {"passes": 2})["mass_balance"]
    for key in ("incised_km3", "deposited_km3", "hillslope_shifted_km3",
                "net_km3"):
        assert key in report
    assert "not a result about sediment" in report["statement"]
    assert "order of magnitude" in report["caveat"], (
        "the volumes move with bench resolution and the report must say so")


def test_the_ratio_is_not_called_a_fraction_when_it_exceeds_one(world):
    """Above one it is not a fraction of anything."""
    report = el.preview(world, {"passes": 2})["mass_balance"]
    assert "conserved_fraction" not in report
    assert report["deposited_over_incised"] is not None


def test_nothing_moved_is_reported_as_nothing_moved(world):
    report = el.preview(world, {"passes": 0})["mass_balance"]
    assert report["incised_km3"] == 0.0
    assert report["deposited_km3"] == 0.0
    assert report["statement"] == "Nothing moved at these settings."


def test_the_approximation_says_a_round_is_not_a_unit_of_time(world):
    note = el.preview(world, {"passes": 3})["approximation"]
    assert note["headline"] == "3 rounds of erosion — not 3 units of time."
    joined = " ".join(note["reasons"])
    # Said in an author's words: no "time integration" or "sediment yield".
    assert "It is not a step of time" in joined
    assert "not followed to where it settles" in joined
    assert "removes no rock at all" in joined, (
        "landscape age must be named as the control that moves no rock")
    assert "how much sediment reaches the sea" in note["fair_use"]


def _catalog_keys():
    import csv
    path = os.path.join(os.path.dirname(__file__), "..", "tools", "localisation", "messages.tsv")
    with open(path, encoding="utf-8", newline="") as source:
        return {row[0] for row in csv.reader(source, delimiter="\t")}


@pytest.mark.parametrize("passes", (0, 1, 3))
def test_the_preview_says_its_sentences_from_catalog_messages(world, passes):
    from world.ui_text import keys, sidecars
    answer = sidecars(el.preview(world, {"passes": passes}))
    said = set()
    for record in (answer["mass_balance"], answer["approximation"], answer["resolution"]):
        said |= keys(record["i18n"])
    assert "These are the preview's own volumes on its coarser grid. What holds at any detail is the direction and the order of magnitude, not the figures." in said
    assert said - _catalog_keys() == set()


def test_one_round_is_singular():
    assert el.approximation({"passes": 1})["headline"].startswith(
        "1 round of erosion — not 1 unit of time")


# ---------------------------------------------------------------------------
# Controls
# ---------------------------------------------------------------------------

def test_every_control_states_a_plain_meaning_and_an_honest_limit():
    assert len(CONTROL_LABELS := {c["id"] for c in el.CONTROLS}) == 5
    assert CONTROL_LABELS == {"passes", "fluvial", "hillslope", "glacial", "age"}
    for control in el.CONTROLS:
        assert control["plain"], control["id"]
        assert control["honest_limit"], control["id"]
        assert control["min"] <= control["default"] <= control["max"]


def test_the_landscape_age_control_says_it_removes_no_rock():
    """The single most misleading label available on this bench."""
    age = next(c for c in el.CONTROLS if c["id"] == "age")
    assert "does not deepen a valley" in age["honest_limit"]
    assert age["preview"] is False


def test_glacial_scour_says_this_bench_cannot_show_it():
    glacial = next(c for c in el.CONTROLS if c["id"] == "glacial")
    assert "this preview cannot show it" in glacial["honest_limit"]
    assert glacial["preview"] is False


def test_settings_are_bounded_rather_than_trusted():
    cleaned = el.clean_settings({"passes": 9999, "fluvial": -4.0,
                                 "hillslope": float("nan"), "age": "banana"})
    assert cleaned["passes"] == el.MAX_PASSES
    assert cleaned["fluvial"] == 0.0
    assert cleaned["hillslope"] == 1.0
    assert cleaned["age"] == 18.0
    assert set(cleaned) == set(el.CONTROL_IDS)


def test_an_unknown_control_is_ignored_rather_than_carried():
    cleaned = el.clean_settings({"passes": 1, "meteor_strikes": 40})
    assert "meteor_strikes" not in cleaned


def test_overrides_name_config_fields_that_exist():
    import dataclasses

    from world.config import CONFIG

    known = {field.name for field in dataclasses.fields(CONFIG)}
    for field in el.overrides_for({}):
        assert field in known, f"{field} is not a configuration field"


# ---------------------------------------------------------------------------
# Before and after
# ---------------------------------------------------------------------------

def test_erosion_lowers_the_land_and_softens_the_relief(world):
    report = el.preview(world, {"passes": 3, "fluvial": 1.0, "hillslope": 1.0})
    assert report["change"]["local_relief_m"] < 0, (
        "creep and incision together must not sharpen the ground")
    assert report["before"]["local_relief_m"] > 0


def test_running_no_rounds_changes_nothing(world):
    report = el.preview(world, {"passes": 0})
    assert report["change"] == {"mean_elevation_m": 0.0, "local_relief_m": 0.0,
                                "channel_share": 0.0}
    for term in report["moved"].values():
        assert term["max_m"] == 0.0


def test_more_incision_removes_more_rock(world):
    gentle = el.preview(world, {"passes": 2, "fluvial": 0.5})
    fierce = el.preview(world, {"passes": 2, "fluvial": 3.0})
    assert (fierce["mass_balance"]["incised_km3"]
            > gentle["mass_balance"]["incised_km3"])


def test_more_creep_softens_more(world):
    sharp = el.preview(world, {"passes": 2, "hillslope": 0.0})
    soft = el.preview(world, {"passes": 2, "hillslope": 3.0})
    assert soft["after"]["local_relief_m"] < sharp["after"]["local_relief_m"]


def test_the_channel_metric_can_actually_discriminate(world):
    """It read 99.7% of land at every resolution before it counted cells.

    An absolute river threshold is meaningless on a coarsened grid, where one
    cell already carries more catchment than the threshold. The share is now
    cells of catchment, which is what C4 had to learn the same way.
    """
    shares = [el.preview(world, {"passes": 0}, divisor=divisor)
              ["before"]["channel_share"]
              for divisor in el.PREVIEW_DIVISORS]
    for share in shares:
        assert 0.0 <= share < 0.5, shares
    # Actual-ground routes may end at pits before reaching the threshold.
    # Do not require a virtual ocean escape merely to draw a channel.
    assert max(shares)>0 and len(set(shares))>1, shares
    bench=el._Bench(world,4)
    own_area=np.asarray(bench.grid.cell_area_km2)
    synthetic=own_area*(el.CHANNEL_MIN_CATCHMENT_CELLS-1)
    assert el._channel_share(bench.grid,synthetic,bench.land)==0.
    synthetic=own_area*(el.CHANNEL_MIN_CATCHMENT_CELLS+1)
    assert el._channel_share(bench.grid,synthetic,bench.land)==1.


def test_the_preview_states_that_it_is_coarser_than_the_simulation(world):
    report = el.preview(world, {"passes": 1}, divisor=8)
    note = report["resolution"]
    assert note["columns"] < note["simulation_columns"]
    assert "coarser" in note["note"]
    assert "not" in note["note"], "the note must bound what to trust"
    assert report["not_previewed"] == ["glacial", "age"]


def test_an_unknown_divisor_falls_back_rather_than_failing(world):
    report = el.preview(world, {"passes": 1}, divisor=7)
    assert report["resolution"]["columns"] == COLUMNS // el.DEFAULT_DIVISOR


def test_a_world_with_no_archive_says_what_it_needs(tmp_path):
    with pytest.raises(FileNotFoundError, match="world_data.npz"):
        el.preview(str(tmp_path))


# ---------------------------------------------------------------------------
# Overlays
# ---------------------------------------------------------------------------

def test_every_overlay_renders_a_transparent_sheet(world, tmp_path):
    from PIL import Image

    for key in el.OVERLAY_IDS:
        overlay = el.overlay_field(world, key, {"passes": 2})
        path = el.render_overlay(overlay, str(tmp_path / f"{key}.png"))
        with Image.open(path) as image:
            assert image.mode == "RGBA"
            pixels = np.asarray(image)
        assert (pixels[..., 3] == 0).any(), f"{key} must be transparent somewhere"


def test_the_glacial_overlay_comes_from_the_world_not_the_bench(world):
    overlay = el.overlay_field(world, "glacial")
    assert "finished world" in overlay["source"]
    bench = el.overlay_field(world, "incision", {"passes": 1})
    assert "bench" in bench["source"]


def test_a_world_without_a_glacial_field_says_so(tmp_path):
    directory = tmp_path / "noglacier"
    directory.mkdir()
    elevation = np.full((32, 64), 400.0, dtype=np.float32)
    np.savez_compressed(str(directory / "world_data.npz"), elevation=elevation)
    with open(directory / "world_config.json", "w", encoding="utf-8") as handle:
        json.dump({"seed": 1, "radius_km": 6100.0}, handle)
    with pytest.raises(ValueError, match="no glacial erosion field"):
        el.overlay_field(str(directory), "glacial")


def test_an_unknown_overlay_is_refused(world):
    with pytest.raises(ValueError, match="no overlay named"):
        el.overlay_field(world, "volcanism")


def test_the_hillslope_overlay_is_two_tone_and_the_others_are_not(world):
    assert el.overlay_field(world, "hillslope", {"passes": 1})["signed"] is True
    assert el.overlay_field(world, "incision", {"passes": 1})["signed"] is False


def test_the_overlay_scale_says_where_full_colour_lands(world):
    overlay = el.overlay_field(world, "incision", {"passes": 2})
    scale = el.overlay_scale(overlay)
    assert scale["ceiling_m"] <= scale["max_m"]
    assert "99th percentile" in scale["note"]


# ---------------------------------------------------------------------------
# Accepting
# ---------------------------------------------------------------------------

def test_a_revision_label_says_what_changed():
    assert el.revision_label({}) == "Erosion re-run at the world's own settings"
    label = el.revision_label({"passes": 4, "fluvial": 1.6})
    assert "rounds of erosion 4" in label
    assert "river incision x1.6" in label
    assert "slope creep" not in label, "an untouched control must not be named"


def test_the_catalog_offers_only_declared_controls():
    catalog = el.catalog()
    assert [c["id"] for c in catalog["controls"]] == list(el.CONTROL_IDS)
    assert [o["id"] for o in catalog["overlays"]] == list(el.OVERLAY_IDS)
    assert catalog["default_divisor"] in catalog["divisors"]
    assert "until you accept it" in catalog["note"]


def test_the_preview_draws_the_ground_before_and_after_every_round(world):
    report = el.preview(world, {"passes": 3}, divisor=8)
    pictures = report["pictures"]
    # The ground before, then after each of the three rounds.
    assert len(pictures["frames"]) == 4
    assert all(frame.startswith("data:image/png;base64,") for frame in pictures["frames"])
    assert pictures["change"].startswith("data:image/png;base64,")
    assert pictures["change_ceiling_m"] > 0
    assert pictures["width"] == report["resolution"]["columns"]
    assert pictures["frames"][0] != pictures["frames"][-1]
    assert el.preview(world, {"passes": 0}, divisor=8)["pictures"]["frames"].__len__() == 1


def test_world_settings_read_the_world_and_label_from_them(world, tmp_path):
    import json
    import shutil
    copy = tmp_path / "copy"
    shutil.copytree(world, copy)
    config = json.loads((copy / "world_config.json").read_text(encoding="utf-8"))
    config["erosion_passes"] = 4
    (copy / "world_config.json").write_text(json.dumps(config), encoding="utf-8")
    current = el.world_settings(str(copy))
    assert current["passes"] == 4
    assert el.revision_label({**current, "passes": 6}, current) == "Erosion: rounds of erosion 4 → 6"
    assert el.revision_label(current, current) == "Erosion re-run at the world's own settings"


def test_previewing_writes_nothing(world):
    before = sorted(os.listdir(world))
    el.preview(world, {"passes": 4, "fluvial": 2.0})
    assert sorted(os.listdir(world)) == before, (
        "the bench is non-destructive; only accepting may write")
