"""The season loop says it is working, and can be stopped while it works.

A Full-resolution climate solve is minutes of transport with nothing between
the season starts to report: the bar, the log and Cancel all used to sit still
until a whole season landed, which reads as a hung build. These cases hold the
two things that fix it — a live fraction and a cancellation probe inside the
loop — while pinning the promise that neither changes a single number.
"""
from __future__ import annotations

import numpy as np
import pytest

from world.config import CONFIG
from world.moisture_transport import projected_sampler
from world.progress import Progress, cancel_scope
from world.sphere import Grid

PIPELINE = (("tectonics", "Tectonics", 2.5), ("climate", "Climate", 10.5),
            ("biomes", "Biomes", 0.8))


def test_the_sampler_reports_every_substep_it_takes():
    """The transport is the long pole, so it is where the fraction comes from."""
    grid = Grid(72, 36, CONFIG.radius_km)
    rng = np.random.default_rng(3)
    u = rng.normal(0.0, 40.0, (36, 72))
    v = rng.normal(0.0, 20.0, (36, 72))
    seen: list[float] = []
    apply = projected_sampler(grid, u, v, 30000.0, pace=seen.append)
    assert apply.diagnostics["cfl_substeps"] > 1
    apply(np.abs(rng.random((36, 72))) + 0.1)
    assert seen, "the transport reported nothing"
    assert seen[-1] == 1.0
    assert all(0.0 <= f <= 1.0 for f in seen)


def test_a_build_fraction_moves_inside_a_season(monkeypatch):
    """The number a build shows rises during the solve, not only at its end.

    The transport reports every substep, so this is observed directly rather
    than through a clock: the fraction is what the workers publish.
    """
    from world.climate import Climate
    from world.generation_performance import worker_limit

    # A grid big enough that the carrier is a real graph, with the shipped
    # transport budget, so the substep count is not one.
    grid = Grid(1440, 720, CONFIG.radius_km)
    rng = np.random.default_rng(11)
    elevation = rng.random((720, 1440)) * 3000.0 - 500.0
    land = elevation > 0.0
    from dataclasses import replace
    cfg = replace(CONFIG, width=1440, height=720, seed=60613,
                  moisture_iterations=6, current_iterations=20)
    climate = Climate(grid, cfg, elevation, land)

    fractions: list[float] = []
    original = Climate.precipitation

    def observed(self, *args, **kwargs):
        pace = kwargs.get("_pace")

        def watch(value):
            fractions.append(float(value))
            if pace is not None:
                pace(value)

        kwargs["_pace"] = watch if pace is not None else None
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Climate, "precipitation", observed)
    with worker_limit(1):
        climate.run(progress=lambda _f: None)

    assert fractions, "no season reported any progress"
    assert len(set(round(f, 6) for f in fractions)) > 1, "the fraction never moved"
    assert max(fractions) == 1.0
    assert all(0.0 <= f <= 1.0 for f in fractions)


def test_cancelling_inside_a_season_stops_the_solve():
    """Cancel is honoured between transport steps, not only between seasons."""
    grid = Grid(72, 36, CONFIG.radius_km)
    rng = np.random.default_rng(5)
    u = rng.normal(0.0, 30.0, (36, 72))
    v = rng.normal(0.0, 15.0, (36, 72))
    field = np.abs(rng.random((36, 72))) + 0.1

    class Stop(BaseException):
        pass

    calls = {"n": 0}

    def probe():
        calls["n"] += 1
        if calls["n"] > 2:
            raise Stop("cancelled")

    # The sampler takes the probe through the same guard the climate uses.
    apply = projected_sampler(grid, u, v, 30000.0,
                              pace=lambda _f: probe())
    with pytest.raises(Stop):
        apply(field)


def test_the_progress_bar_never_walks_backwards_while_a_season_runs():
    """The fraction the workers publish is clamped and made monotonic."""
    observed: list[float] = []
    progress = Progress(PIPELINE, lambda f, _label: observed.append(f))
    progress.enter("climate")
    for share in (0.0, 0.25, 0.5, 0.9, 0.9, 1.0):
        progress.sub(0.5 + 0.5 * share)
    assert observed == sorted(observed)
    # 1.0 of this phase, which is the end of the climate span and not the end
    # of the build: the bar never leaves the phase it is in.
    assert observed[-1] == pytest.approx(progress._span["climate"][0]
                                         + progress._span["climate"][1])
    assert observed[-1] < 1.0


def test_an_author_cancellation_is_not_swallowed_by_the_transport_guard():
    """A display failure may be ignored; an author stopping the run may not."""
    from world.climate import _guarded_pace
    from world.jobs import GenerationCancelled

    seen: list[float] = []
    _guarded_pace(seen.append)(0.4)
    assert seen == [0.4]

    def broken(_fraction):
        raise ValueError("the browser went away")

    _guarded_pace(broken)(0.4)  # must not raise

    def cancelled(_fraction):
        raise GenerationCancelled("stop")

    with pytest.raises(GenerationCancelled):
        _guarded_pace(cancelled)(0.4)


def test_cancel_scope_reaches_the_season_probe():
    """`checkpoint` is what the season loop calls, and it is the run's probe."""
    from world.progress import checkpoint

    class Stop(BaseException):
        pass

    def probe():
        raise Stop("cancelled")

    with cancel_scope(probe):
        with pytest.raises(Stop):
            for _ in range(100):
                checkpoint()


def _small_climate(**changes):
    """A Climate on a grid small enough to solve in seconds."""
    from dataclasses import replace

    from world.climate import Climate

    w, h = 144, 72
    grid = Grid(w, h, CONFIG.radius_km)
    rng = np.random.default_rng(11)
    elevation = rng.random((h, w)) * 3000.0 - 500.0
    cfg = replace(CONFIG, width=w, height=h, seed=60613, moisture_iterations=8,
                  current_iterations=20, **changes)
    return Climate(grid, cfg, elevation, elevation > 0.0)


@pytest.fixture
def unthrottled(monkeypatch):
    """Every season report passes the clock throttle, so none is skipped."""
    import types

    import world.climate as climate_module
    ticks = iter(range(10 ** 9))
    monkeypatch.setattr(climate_module, "time",
                        types.SimpleNamespace(monotonic=lambda: float(next(ticks))))


@pytest.mark.parametrize("samples", [4, 8])
def test_the_run_progress_moves_inside_the_seasons(samples, unthrottled, monkeypatch):
    """What the bar is given moves between the season beats and never back.

    The earlier case watches the fraction a season hands its reporter; this one
    watches the run's own ``progress``, which is what a build shows. A season
    that solves several samples keeps rising through each of them instead of
    filling on its first and then sitting still.
    """
    from world.climate import Climate
    from world.generation_performance import worker_limit

    climate = _small_climate(climate_samples_per_year=samples)
    per_season = samples // len(climate.cfg.seasons)
    events: list = []
    original = Climate.precipitation

    def marked(self, *args, **kwargs):
        events.append("sample")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Climate, "precipitation", marked)
    with worker_limit(1):
        climate.run(progress=events.append)

    fractions = [e for e in events if e != "sample"]
    assert fractions == sorted(fractions), "the bar walked backwards"
    beats = {round(n / 10.0, 9) for n in range(11)}
    inside = [f for f in fractions if 0.5 < f < 0.9 and round(f, 9) not in beats]
    assert inside, "nothing reached the bar between the season beats"
    # The seasons span beats 5 to 9; the live fraction never runs past them.
    assert max(f for f in fractions if f < 1.0) <= 0.9 + 1e-12
    # Every sample of the first season moves the bar within that season's span.
    segments: list[list[float]] = []
    for event in events:
        if event == "sample":
            segments.append([])
        elif segments:
            segments[-1].append(event)
    width = 0.1 / per_season
    for offset in range(per_season):
        low, high = 0.5 + offset * width, 0.5 + (offset + 1) * width
        assert any(low < f <= high + 1e-12 for f in segments[offset]), (
            f"sample {offset + 1} of the first season never moved the bar")


def test_cancelling_reaches_seasons_solved_on_worker_threads(monkeypatch):
    """The run's probe is a thread-local; the season workers are handed it."""
    import world.generation_performance as performance

    class Stop(BaseException):
        pass

    probed: list[str] = []

    def probe():
        import threading
        probed.append(threading.current_thread().name)
        raise Stop("cancelled")

    monkeypatch.setattr(performance, "workers_for", lambda *_a, **_k: 2)
    climate = _small_climate()
    with cancel_scope(probe):
        with pytest.raises(Stop):
            climate.run()
    assert any(name.startswith("climate-season") for name in probed)


def test_seasons_solved_side_by_side_never_walk_the_bar_backwards(unthrottled, monkeypatch):
    """A finished season reports through the same average as the live fraction.

    Four workers each publish their own season's share; the parent's
    end-of-season report must not drop back to a beat the average has passed.
    """
    import world.generation_performance as performance

    monkeypatch.setattr(performance, "workers_for", lambda *_a, **_k: 4)
    climate = _small_climate()
    reported: list[float] = []
    climate.run(progress=reported.append)
    assert climate.execution_workers == 4
    assert reported == sorted(reported)
    assert any(0.5 < f < 0.9 for f in reported)
    assert reported[-2:] == [0.9, 1.0]
