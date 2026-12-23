"""The time left is read from the phases behind it (world/progress.py).

A tester's rebuild quoted about forty minutes and finished in ten: the time
left was a straight line through a bar whose first third is most of a
rebuild. These drive the estimator with a clock, as the replay in
docs/scientific-evidence/estimates-memory-2026-10-18 does with recorded runs.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest

from world.progress import Prior, Progress


PIPELINE = (
    ("tectonics", "Tectonics", 1.0),
    ("climate", "Climate", 1.0),
    ("names", "Names", 1.0),
    ("maps", "Maps", 1.0),
)
# Expected: 10 s, 60 s, 20 s, 10 s.
PRIOR = Prior(seconds={"tectonics": 10.0, "climate": 60.0, "names": 20.0, "maps": 10.0},
              band=(80.0, 150.0), basis="reference")


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def _progress(prior=PRIOR, callback=None, skip=()):
    clock = Clock()
    progress = Progress(PIPELINE, callback, skip=skip, prior=prior)
    progress._clock = clock
    return progress, clock


def test_the_bar_counts_each_phase_by_its_expected_share():
    progress, _clock = _progress()
    progress.enter("climate")
    assert progress.fraction == pytest.approx(0.10)
    progress.sub(0.5)
    assert progress.fraction == pytest.approx(0.40)
    progress.enter("names")
    assert progress.fraction == pytest.approx(0.70)


def test_a_run_at_the_expected_pace_quotes_what_is_left():
    progress, clock = _progress()
    progress.enter("tectonics")
    clock.now = 10.0
    progress.enter("climate")
    clock.now = 40.0
    assert progress.estimate()["eta"] == pytest.approx(60, abs=2)


def test_a_slower_machine_is_read_from_its_first_phase():
    """Three times slower than expected: once tectonics has finished, the
    phases to come are quoted at that pace, not at the reference's."""
    progress, clock = _progress()
    progress.enter("tectonics")
    clock.now = 30.0
    progress.enter("climate")
    estimate = progress.estimate()
    # 90 s of expected work left, at a pace pulled most of the way to 3x.
    assert 200 <= estimate["eta"] <= 270
    assert estimate["range"] is None
    assert estimate["confidence"] == "low"


def test_the_preflight_band_is_shown_until_a_phase_has_finished():
    progress, clock = _progress()
    progress.enter("tectonics")
    clock.now = 5.0
    estimate = progress.estimate()
    low, high = estimate["range"]
    assert low < estimate["eta"] < high
    assert (low, high) == pytest.approx((76, 143), abs=2)


def test_a_phase_running_long_raises_the_quote_for_the_rest():
    progress, clock = _progress()
    progress.enter("tectonics")
    clock.now = 10.0
    progress.enter("climate")
    clock.now = 70.0
    on_time = progress.estimate()["eta"]
    clock.now = 190.0          # climate has now taken three times its share
    late = progress.estimate()["eta"]
    assert late > on_time
    # Tectonics ran on time, so names and maps are quoted slower, not at the
    # climate's own threefold pace.
    assert 45 <= late <= 90


def test_the_climate_passes_share_a_pace_of_their_own():
    """A machine without the compiled kernel slows the two climate passes far
    more than anything else: the second is quoted at the first's pace."""
    pipeline = (("tectonics", "T", 1.0), ("climate", "C", 1.0),
                ("climate_final", "F", 1.0), ("names", "N", 1.0))
    prior = Prior(seconds={"tectonics": 10.0, "climate": 30.0, "climate_final": 30.0,
                           "names": 30.0}, band=(80.0, 150.0))
    clock = Clock()
    progress = Progress(pipeline, prior=prior)
    progress._clock = clock
    progress.enter("tectonics")
    clock.now = 10.0
    progress.enter("climate")
    clock.now = 130.0          # four times its expected 30 s
    progress.enter("climate_final")
    eta = progress.estimate()["eta"]
    # climate_final at nearly 4x (~110 s), names well under it (~50 s).
    assert 140 <= eta <= 190


def test_sub_steps_move_the_bar_but_do_not_set_the_pace():
    """The climate reports half done within seconds of starting a phase that
    then runs for a minute and a half; reading its pace from that quoted a
    Full build at a quarter of its real time left."""
    progress, clock = _progress()
    progress.enter("tectonics")
    clock.now = 10.0
    progress.enter("climate")
    before = progress.estimate()["eta"]
    clock.now = 12.0
    progress.sub(0.5)
    assert progress.fraction == pytest.approx(0.40)
    assert progress.estimate()["eta"] == pytest.approx(before - 2, abs=1)


def test_skipped_phases_are_not_waited_for():
    progress, clock = _progress(skip=("names",))
    progress.enter("tectonics")
    clock.now = 10.0
    progress.enter("climate")
    clock.now = 70.0
    progress.enter("maps")
    assert progress.estimate()["eta"] == pytest.approx(10, abs=2)
    progress.finish()
    assert progress.estimate()["eta"] == 0


def test_only_a_callback_that_takes_the_estimate_is_given_it():
    seen, plain = [], []

    def reporter(fraction, label, estimate=None):
        seen.append(estimate)

    progress, _clock = _progress(callback=reporter)
    progress.enter("tectonics")
    # The estimator itself, so the Studio can ask again between reports.
    assert seen and seen[-1]()["range"] is not None
    two, _clock = _progress(callback=lambda fraction, label: plain.append(label))
    two.enter("tectonics")
    assert plain == ["Tectonics"]


def test_without_a_prior_the_bar_keeps_its_weights():
    progress = Progress(PIPELINE)
    progress.enter("climate")
    assert progress.fraction == pytest.approx(0.25)
    assert progress.estimate() is None


def test_the_job_record_carries_the_estimate_and_asks_again_at_each_read():
    from world.jobs import JobRegistry, new_job
    registry = JobRegistry("estimate-test")
    registry.jobs["w"] = new_job("w", 1, "balanced", "start", "Preparing")
    _log, progress_cb, _cancel = registry.reporters("w")
    figures = iter([{"eta": 95, "range": [80, 140], "confidence": "low"},
                    {"eta": 120, "range": None, "confidence": "medium"}])
    progress_cb(0.1, "Climate", estimate=lambda: next(figures))
    job = registry.jobs["w"]
    assert (job["eta"], job["eta_range"], job["eta_confidence"]) == (95, [80, 140], "low")
    # A long phase reports nothing for minutes; the status read asks anyway.
    snapshot = registry.status_snapshot("w", "", 0)
    assert (snapshot["eta"], snapshot["eta_range"], snapshot["eta_confidence"]) == (
        120, None, "medium")
    # A job without a pipeline keeps the straight line, and is not asked.
    registry.jobs["w"]["started_at"] -= 100
    progress_cb(0.5, "Drawing")
    assert job["eta_range"] is None and job["eta"] == pytest.approx(100, abs=2)
    assert registry.status_snapshot("w", "", 0)["eta"] == pytest.approx(100, abs=2)


# -- the prior -----------------------------------------------------------------

def test_a_reference_prior_covers_every_phase_the_build_runs():
    from world import build_estimate
    from world.config import CONFIG
    cfg = dataclasses.replace(CONFIG, width=720, height=360)
    prior = build_estimate.prior("rebuild", cfg, skip=("plates", "sculpt"),
                                 atlas_request={"draw": False}, history=[])
    assert prior.basis == "reference"
    assert "plates" not in prior.seconds and "sculpt" not in prior.seconds
    assert {"tectonics", "climate", "names", "maps"} <= set(prior.seconds)
    low, high = prior.band
    assert low < sum(prior.seconds.values()) < high
    local = build_estimate.prior("local_rebuild", cfg, history=[],
                                 skip=("tectonics", "sculpt", "glaciation", "climate_final", "plates"))
    assert sum(local.seconds.values()) < sum(prior.seconds.values())


def test_a_new_world_quotes_the_preflight_band():
    from world import build_estimate
    from world.config import CONFIG
    from world.generation_preflight import BASE_DURATION_SECONDS, BASE_DURATION_SECONDS_WITHOUT_KERNEL
    from world.transport_kernel import available
    cfg = dataclasses.replace(CONFIG, width=1440, height=720)
    prior = build_estimate.prior("generation", cfg, skip=("plates",), history=[],
                                 atlas_request={"draw": False, "later": True})
    bands = BASE_DURATION_SECONDS if available() else BASE_DURATION_SECONDS_WITHOUT_KERNEL
    assert list(prior.band) == list(bands["full"])


def test_a_real_earth_opens_on_the_time_its_card_quoted():
    """Create's card said eleven minutes and the build window thirty seconds."""
    from world.build_estimate import prior
    from world.config import CONFIG
    from world.real_earth import build_cost
    invented = prior("generation", dataclasses.replace(CONFIG, width=720, height=360), history=[]).band
    for mode, saved in (("simulated", "named"), ("observed", "observed")):
        cfg = dataclasses.replace(CONFIG, width=720, height=360, real_earth=saved)
        low, high = prior("generation", cfg, history=[]).band
        assert low <= build_cost("quick", "standard", mode)["seconds"] <= high
    assert high > invented[1]


def test_this_machines_phases_replace_the_reference(monkeypatch):
    from world import build_estimate, build_history
    from world.config import CONFIG
    cfg = dataclasses.replace(CONFIG, width=720, height=360)
    reference = build_estimate.reference_seconds("rebuild", "quick")
    machine = build_history.timing_machine()
    row = {"seconds": 300.0, "width": 720, "height": 360,
           "workload": {"build_kind": "rebuild", "machine": machine},
           "phases": [{"key": key, "seconds": value * 2.0} for key, value in reference.items()
                      if key != "climate"]}
    other = dict(row, workload={"build_kind": "rebuild", "machine": {**machine, "host": "elsewhere"}},
                 phases=[{"key": "climate", "seconds": 9999.0}])
    prior = build_estimate.prior("names_rebuild", cfg, history=[row, other],
                                 atlas_request={"draw": False})
    assert prior.basis == "history"
    assert prior.seconds["names"] == pytest.approx(reference["names"] * 2.0)
    # A phase it has not timed is the reference's at this machine's pace.
    assert prior.seconds["climate"] == pytest.approx(reference["climate"] * 2.0)


# -- the replay ----------------------------------------------------------------

FIXTURE = Path(__file__).parent / "fixtures" / "progress-full-rebuild-sculpt.jsonl"


def _replay(scale):
    """Error of the old straight line and of the new reading against the true
    time left, sampled every second of a recorded Full rebuild with nine
    mountain edits (its timeline stretched ``scale`` times: a slower machine)."""
    from world import build_estimate
    from world.config import CONFIG
    from world.override import rebuild_skips
    from world.progress import RESIM_PIPELINE
    rows = [json.loads(line) for line in FIXTURE.read_text().splitlines() if line.strip()]
    rows = [dict(row, t=row["t"] * scale) for row in rows]
    cfg = dataclasses.replace(CONFIG, width=1440, height=720)
    seen = {row["key"] for row in rows if row["key"]}
    skip = rebuild_skips([k for k, _l, _w in RESIM_PIPELINE if k not in seen], {"draw": False}, cfg)
    prior = build_estimate.prior("rebuild", cfg, skip=skip, atlas_request={"draw": False},
                                 history=[])
    clock = Clock()
    progress = Progress(RESIM_PIPELINE, skip=skip, prior=prior)
    progress._clock = clock
    end = rows[-1]["t"]
    # Each second as the window shows it: the old figure from the last report
    # counted down; the new one asked of the estimator, as each status read is.
    errors = {"old": [], "new": []}
    cursor, old_pct, last, t = 0, 0.0, None, 1.0
    while t < end:
        while cursor < len(rows) and rows[cursor]["t"] <= t:
            row = rows[cursor]
            clock.now = row["t"]
            old_pct = max(old_pct, row["old_fraction"] * 100.0)
            if row["key"] is None:
                progress.finish()
            elif row["key"] != progress._current:
                progress.enter(row["key"])
            else:
                progress.sub(row["sub"])
            if old_pct >= 3.0 and row["t"] > 5.0:
                last = (row["t"], row["t"] / (old_pct / 100.0) - row["t"])
            cursor += 1
        clock.now = t
        truth = end - t
        if last is not None:
            errors["old"].append(abs(max(0.0, last[1] - (t - last[0])) - truth))
        errors["new"].append(abs(progress.estimate()["eta"] - truth))
        t += 1.0
    return {name: sum(values) / len(values) for name, values in errors.items()}, end


@pytest.mark.parametrize("scale", [1.0, 3.0])
def test_a_recorded_full_rebuild_is_quoted_far_closer(scale, monkeypatch):
    # The fixture was recorded with the compiled moisture kernel; a checkout
    # whose library is missing or stale would expect slower climate phases.
    monkeypatch.setattr("world.transport_kernel.available", lambda: True)
    errors, seconds = _replay(scale)
    assert errors["new"] < errors["old"] / 3
    # Within a fifth of the run on average, at either machine speed. The
    # recording is an 18 October Full rebuild, half of it climate; since
    # 17 November the reference shares follow today's pipeline, where the
    # compiled kernels made the climate about a third of a Full rebuild, so
    # the prior no longer matches this run's phases exactly (16-18% against
    # under 12% when the shares were fitted to it). The reading from the
    # phases behind it still keeps the error about a tenth of the old line's.
    assert errors["new"] < 0.2 * seconds


def test_a_real_build_reports_its_time_left_from_its_phases(tmp_path, monkeypatch):
    """The pipeline hands its estimator to a reporter that takes it, from the
    band before the first phase finishes to nothing left at the end."""
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "data"))
    from generate import build_world
    from world.config import CONFIG
    seen = []

    def reporter(fraction, label, estimate=None):
        seen.append((fraction, estimate() if estimate else None))

    build_world(dataclasses.replace(
        CONFIG, seed=7, width=96, height=48, out_dir=str(tmp_path / "w"),
        moisture_iterations=20, current_iterations=40, erosion_passes=1,
        n_cradles=4, n_secondary=6, n_towns=40), progress_callback=reporter)
    estimates = [row for _fraction, row in seen if row]
    assert len(estimates) == len(seen) > 10
    assert estimates[0]["range"] is not None
    assert any(row["range"] is None and row["eta"] > 0 for row in estimates)
    assert estimates[-1]["eta"] == 0
    fractions = [fraction for fraction, _row in seen]
    assert fractions == sorted(fractions) and fractions[-1] == 1.0


def test_the_rebuild_review_quotes_the_band_the_rebuild_opens_with():
    """Before a rebuild starts, the review says the same band its window will
    open with: this machine's pace when its new worlds have been timed."""
    from world import build_estimate, build_history
    from world.edit_plan import plan
    edits = {"elevation_nudges": [{"id": "a", "lat": 0, "lon": 0, "radius_km": 100,
                                   "mode": "delta", "delta_m": 500}]}
    reviewed = plan(edits, width=1440, height=720, history=[])
    band = build_estimate.quote("rebuild", width=1440, height=720, history=[])
    assert reviewed["estimate"]["band"] == band and band["basis"] == "reference"
    assert band["text"] in reviewed["estimate"]["text"]
    resumed = plan(edits, width=1440, height=720, history=[], resumes=True)
    assert resumed["estimate"]["band"]["range_seconds"][1] < band["range_seconds"][1]
    # A machine that has timed new worlds of this grid is quoted at its pace.
    reference = build_estimate.reference_seconds("generation", "full")
    row = {"seconds": 900.0, "width": 1440, "height": 720,
           "workload": {"build_kind": "generation", "machine": build_history.timing_machine()},
           "phases": [{"key": key, "seconds": value * 3.0} for key, value in reference.items()]}
    slow = build_estimate.quote("rebuild", width=1440, height=720, history=[row])
    assert slow["basis"] == "history"
    assert slow["range_seconds"][0] >= 2.5 * band["range_seconds"][0]


def test_a_local_rebuild_quote_holds_the_measured_rebuilds():
    """A Quick local rebuild took 34-45 s on the reference machine (10
    November 2026) while its review quoted "15-30 sec"; the reference band
    now holds what was measured, and a Sketch one no longer reads "1 sec"."""
    from world import build_estimate
    quick = build_estimate.quote("local_rebuild", width=720, height=360, history=[])
    low, high = quick["range_seconds"]
    assert low <= 34 and high >= 45, quick
    sketch = build_estimate.quote("rebuild", width=360, height=180, history=[])
    assert sketch["range_seconds"][0] >= 5, sketch


def test_a_quote_from_this_machine_adds_the_time_spent_outside_phases():
    """A local rebuild reads its saved ground back before its first phase
    opens; its record's wall clock holds that time and its phases do not, so
    a quote from them adds the difference back."""
    from world import build_estimate, build_history
    from world.config import CONFIG
    cfg = dataclasses.replace(CONFIG, width=720, height=360)
    machine = build_history.timing_machine()
    reference = build_estimate.reference_seconds("local_rebuild", "quick")
    phases = [{"key": key, "seconds": round(value * 0.6, 1)} for key, value in reference.items()]
    timed = sum(phase["seconds"] for phase in phases)
    # Keep the extra work large enough to distinguish the displayed bands
    # when the timing priors change and the bounds are rounded.
    overhead = 30.0
    wall = timed + overhead
    row = {"seconds": wall, "width": 720, "height": 360, "phases": phases,
           "workload": {"build_kind": "local_rebuild", "machine": machine}}
    prior = build_estimate.prior("local_rebuild", cfg, history=[row], atlas_request={"draw": False})
    assert prior.basis == "history"
    assert sum(prior.seconds.values()) == pytest.approx(timed, abs=0.5)
    # Quote both the recorded phases and the work before the first phase.
    expected = build_estimate._band(wall, True)
    assert list(prior.band) == [float(value) for value in expected]
    assert expected != build_estimate._band(timed, True)


def test_a_rebuilds_plates_are_the_ones_it_draws_at_this_machines_pace():
    """A Quick local rebuild with its atlas quoted about 14 minutes during its
    plates and finished in under 4: every plate was priced at the reference
    stage although most were kept. The plates drawn are priced at the pace
    this machine drew its own, counting none it kept."""
    from world import build_estimate, build_history
    from world.config import CONFIG
    cfg = dataclasses.replace(CONFIG, width=720, height=360)
    machine = build_history.timing_machine()
    built = {"seconds": 470.0, "width": 720, "height": 360, "atlas": True,
             "completed_plate_count": 12,
             "workload": {"build_kind": "generation", "machine": machine},
             "phases": [{"key": "plates", "seconds": 240.0}]}
    # A rebuild that kept 8 of its 12 and drew 4 in 100 s.
    rebuilt = dict(built, completed_plate_count=12, drawn_plate_count=4,
                   workload={"build_kind": "local_rebuild", "machine": machine},
                   phases=[{"key": "plates", "seconds": 100.0}])
    assert build_estimate.plate_pace([built, rebuilt], 720, 360) == pytest.approx(22.5)
    request = {"draw": True, "selection": {}}
    whole = build_estimate.prior("local_rebuild", cfg, history=[], atlas_request=request)
    reference = build_estimate.prior("local_rebuild", cfg, history=[], atlas_request=request,
                                     plates=(12, 3))
    assert reference.seconds["plates"] == pytest.approx(whole.seconds["plates"] * 3 / 12)
    assert reference.plate_seconds == pytest.approx(whole.seconds["plates"] / 12)
    own = build_estimate.prior("local_rebuild", cfg, history=[built], atlas_request=request,
                               plates=(12, 3))
    assert own.seconds["plates"] == pytest.approx(60.0)
    assert own.plate_seconds == pytest.approx(20.0)


def test_a_local_rebuild_expects_to_draw_the_plates_its_area_reaches():
    from types import SimpleNamespace
    import numpy as np
    from world.override import _plates_planned
    from world.sphere import Grid
    grid = Grid(144, 72, 6371.0)
    ground = np.zeros((72, 144), dtype=bool)
    ground[30:33, 20:23] = True  # about 15-25 N, 130-125 W
    plates = [{"file": "world", "region": None},
              {"file": "west", "region": [0.0, 40.0, -140.0, -100.0]},
              {"file": "east", "region": [0.0, 40.0, 60.0, 100.0]},
              {"file": "east-unlabelled", "source_file": "east", "variant": "unlabelled",
               "region": [0.0, 40.0, 60.0, 100.0]}]
    ctx = SimpleNamespace(generation=False, atlas_request={"draw": True}, grid=grid,
                          previous_summary={"atlas_plates": plates},
                          planned_influence=SimpleNamespace(masks={"ground": ground}))
    assert _plates_planned(ctx) == (3, 2)
    ctx.planned_influence = None
    assert _plates_planned(ctx) == (3, 3)
    ctx.atlas_request = {"draw": False}
    assert _plates_planned(ctx) is None


def test_the_review_quotes_the_plates_the_rebuild_draws_as_its_bar_counts_them():
    """The rebuild review's quote priced every atlas plate while the
    rebuild's own bar counted only those it draws again: the two now read
    the same plates (build_estimate.plates_to_draw)."""
    import numpy as np
    from world import build_estimate
    from world.config import CONFIG
    from world.edit_plan import plan
    ground = np.zeros((72, 144), dtype=bool)
    ground[30:33, 20:23] = True
    summary = {"atlas_plates": [{"file": "world", "region": None},
                                {"file": "west", "region": [0.0, 40.0, -140.0, -100.0]},
                                {"file": "east", "region": [0.0, 40.0, 60.0, 100.0]}]}
    assert build_estimate.plates_to_draw(summary) == (3, 3)
    assert build_estimate.plates_to_draw(summary, ground) == (3, 2)
    assert build_estimate.plates_to_draw({}) is None
    every = build_estimate.quote("local_rebuild", width=720, height=360, atlas=True, history=[],
                                 plates=(12, 12))
    some = build_estimate.quote("local_rebuild", width=720, height=360, atlas=True, history=[],
                                plates=(12, 2))
    assert sum(some["range_seconds"]) < sum(every["range_seconds"])
    expected = build_estimate.prior(
        "local_rebuild", dataclasses.replace(CONFIG, width=720, height=360),
        skip=build_estimate._rebuild_skips("local_rebuild"),
        atlas_request={"draw": True, "selection": {}}, history=[], plates=(12, 2))
    assert some["range_seconds"] == [int(expected.band[0]), int(expected.band[1])]
    edits = {"elevation_nudges": [{"id": "edit_a", "mode": "stroke", "tool": "raise",
                                   "path": [{"lat": 0, "lon": 0}]}]}
    reviewed = plan(edits, history=[], width=720, height=360, tier="quick", atlas=True,
                    local_share=0.01, plates=(12, 2), whole_plates=(12, 12))
    assert reviewed["estimate"]["band"]["range_seconds"] == some["range_seconds"]


def test_the_review_prices_plates_at_the_worlds_own_finish():
    """The example world (Quick, draft plates) on a machine that had timed no
    plate yet was quoted "About 8-13 min" for an 84-second valley: the quote
    priced its plates at publication size and supersampling. It reads the
    world's last atlas finish now, as the rebuild draws to it."""
    from world import build_estimate
    from world.edit_plan import plan
    draft = {"quality": "draft", "selection": {"label_output": "both"}}
    publication = build_estimate.quote("local_rebuild", width=720, height=360, atlas=True,
                                       history=[], plates=(12, 3))
    drafted = build_estimate.quote("local_rebuild", width=720, height=360, atlas=True,
                                   history=[], plates=(12, 3), finish=draft)
    assert drafted["range_seconds"][1] <= 120 < publication["range_seconds"][1]
    edits = {"elevation_nudges": [{"id": "edit_a", "mode": "stroke", "tool": "raise",
                                   "path": [{"lat": 0, "lon": 0}]}]}
    reviewed = plan(edits, history=[], width=720, height=360, tier="quick", atlas=True,
                    local_share=0.03, plates=(12, 3), whole_plates=(12, 12), atlas_finish=draft)
    assert reviewed["estimate"]["band"]["range_seconds"] == drafted["range_seconds"]


def test_the_plate_stage_is_revised_once_the_plates_kept_are_known():
    prior = Prior(seconds={"tectonics": 10.0, "climate": 60.0, "names": 20.0, "maps": 600.0},
                  band=(600.0, 900.0), basis="history")
    progress, clock = _progress(prior=prior)
    progress.enter("tectonics")
    clock.now = 10.0
    progress.enter("climate")
    clock.now = 70.0
    progress.enter("names")
    clock.now = 90.0
    progress.enter("maps")
    assert progress.estimate()["eta"] == pytest.approx(600, abs=1)
    progress.revise("maps", 100.0)
    assert progress.expected("maps") == 100.0
    assert progress.estimate()["eta"] == pytest.approx(100, abs=1)
    clock.now = 190.0
    progress.finish()
    # A finished phase keeps what it took.
    progress.revise("maps", 5.0)
    assert progress.expected("maps") == 100.0


def test_the_reference_shares_follow_todays_pipeline():
    """Re-derived 17 November 2026: every tier's shares are the whole build,
    and the compiled kernels' climate is no longer half of a Full one while
    the data maps and styles are the long tail of a small world."""
    from world import build_estimate
    for family, tiers in build_estimate.PHASE_SHARES.items():
        for tier, shares in tiers.items():
            assert sum(shares.values()) == pytest.approx(1.0, abs=0.003), (family, tier)
            assert all(value > 0 for value in shares.values()), (family, tier)
    full = build_estimate.PHASE_SHARES["generation"]["full"]
    assert 0.3 < full["climate"] + full["climate_final"] < 0.45
    sketch = build_estimate.PHASE_SHARES["generation"]["sketch"]
    assert sketch["maps"] == max(sketch.values())
    # Without the kernel the climate is several times slower at Full than Sketch.
    factors = build_estimate.CLIMATE_WITHOUT_KERNEL
    assert factors["sketch"] < factors["quick"] < factors["full"]
