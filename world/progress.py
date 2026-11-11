"""
A progress model for the long pipelines.

The studio used to infer a percentage by looking for words in the log line.
That read "measuring for names" as the final measuring pass and jumped the bar
to 96% three minutes into a fourteen-minute run, then dropped it back to 90%
and left it there for the ten minutes of plate rendering -- the phase that is
most of the wall clock and the one that grows when you raise the resolution.

The pipeline knows what it is doing. It should say so directly.

The weights below are shares of wall clock. The simulation phases were
re-measured on 2026-09-11 from a profiled Quick build on an Apple Silicon Mac
(climate 32%, naming 16%, styles 10%, data maps 9%, tectonics 8%, hydrology
7%, lore 5%, dossier 4%, the rest under 3% each) and scaled to the third of
a Full run that is not plate rendering; the plate share is the measured
two-thirds of a full 1440x720 atlas run. Naming used to be weighted at one
per cent against a measured sixteen, which is why the bar sat still and the
ETA stretched while the world was being named.

They only steer a bar, so being a few points out costs nothing; being in
the right order, monotonic, and honest about which phase is the long one is
what matters. Phases that are skipped for a given run (no atlas, no fantasy)
have their weight redistributed automatically.

A Studio build passes a `Prior` instead (world/build_estimate.py): what each
phase is expected to take for this tier and this kind of build, from this
machine's own finished builds or the reference ones. The bar is then weighted
by those seconds, and the time left is read from the phases behind it: each
finished phase says how this run's pace compares with the expected one, and
the phases still to come are scaled by it. The straight line through the
fraction it replaced quoted forty minutes for a ten-minute rebuild, because
the first third of a rebuild's bar is most of its wall clock.
"""

import contextlib
import inspect
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from .ui_text import Joined, Text


# ---------------------------------------------------------------------------
# Cancellation inside the long loops
# ---------------------------------------------------------------------------
#
# A cancel is honoured at the next progress tick or log line. Some stages
# have neither for minutes on a large world -- the road network, the realm
# flood, naming, lore, the city plans -- and a tester read that silence as
# "it often just ignores me when I am pressing the Cancel Run button".
#
# Those loops call `checkpoint()`. It reaches the run's own cancel probe
# through a thread-local, so the probe does not have to be threaded through
# every signature between the job and the inner loop, and it is throttled to
# a clock read so it can sit in a loop that turns a million times.

_ACTIVE = threading.local()
CHECKPOINT_INTERVAL_S = 0.25


@contextlib.contextmanager
def cancel_scope(check: Optional[Callable[[], None]]):
    """Make `check` the probe `checkpoint()` calls on this thread."""
    previous = getattr(_ACTIVE, "check", None)
    _ACTIVE.check = check
    _ACTIVE.last = 0.0
    try:
        yield
    finally:
        _ACTIVE.check = previous


def active_check() -> Optional[Callable[[], None]]:
    """This thread's probe, so a loop fanned out to worker threads can hand it
    on with `cancel_scope` -- a thread-local does not follow a thread pool."""
    return getattr(_ACTIVE, "check", None)


def checkpoint() -> None:
    """Stop here if the run has been cancelled.

    Raises whatever the probe raises (`GenerationCancelled` in Studio). A
    no-op outside a run, and at most one real probe per quarter second.
    """
    check = getattr(_ACTIVE, "check", None)
    if check is None:
        return
    now = time.monotonic()
    if now - _ACTIVE.last < CHECKPOINT_INTERVAL_S:
        return
    _ACTIVE.last = now
    check()


# (key, label shown to the author, share of wall clock)
FULL_PIPELINE: Sequence[Tuple[str, str, float]] = (
    ("tectonics",    "Tectonics — plates, cratons, orogeny",            2.5),
    ("climate",      "Climate — winds, currents, moisture transport",  10.5),
    ("glaciation",   "Glacial history — ice flow and terrain legacy",    0.2),
    ("hydrology",    "Hydrology — depressions, flow routing, rivers",   2.3),
    ("climate_final", "Final terrain — climate and water routing",      11.5),
    ("biomes",       "Biomes — Koeppen classification and canopy",      0.8),
    ("resources",    "Resources — geological prospectivity",            0.6),
    ("civilisation", "Civilisation — suitability and hearths",          0.3),
    ("fantasy",      "The impossible layer",                            0.7),
    ("settlement",   "Roads, realms and sea lanes",                     0.8),
    ("names",        "Naming the world",                                5.4),
    # A new world is built by the rebuild's own pipeline (world/override.py),
    # which writes the dossier and lore before it draws, so the phases are
    # listed in the order they run: the bar only moves forward.
    ("dossier",      "Measuring the world, writing the dossier",        1.2),
    ("lore",         "Forging lore, history and the Compendium vault",  1.7),
    ("maps",         "Rendering the data maps",                         2.9),
    ("handbooks",    "The Compendium vault and the novel handbooks",    0.1),
    ("plates",       "Rendering the atlas plates",                     67.0),
    ("styles",       "Visual styles and vector exports",                3.2),
)

# Re-simulation skips nothing but spends its time differently: it always
# re-renders the whole stack, and sculpt edits sit in front of the climate.
RESIM_PIPELINE: Sequence[Tuple[str, str, float]] = (
    ("tectonics",    "Tectonics — rebuilding the plate mosaic",         2.5),
    ("sculpt",       "Applying your terrain sculpt edits",              0.2),
    ("climate",      "Climate — winds, currents, precipitation",       10.5),
    ("glaciation",   "Glacial history — ice flow and terrain legacy",    0.2),
    ("hydrology",    "Hydrology — rivers and erosion channels",         2.3),
    ("climate_final", "Final terrain — climate and water routing",      11.5),
    ("biomes",       "Biomes — vegetation and canopy",                  0.8),
    ("resources",    "Resources — geological prospectivity",            0.6),
    ("civilisation", "Civilisation — cradles and road networks",        1.1),
    ("fantasy",      "Fantasy — anomalies and your story pins",         0.7),
    # Naming, lore, dossier and handbooks share one phase here.
    ("names",        "Naming, lore and the Compendium vault",           8.4),
    ("maps",         "Rendering the data maps",                         2.9),
    ("plates",       "Rendering the atlas plates",                     67.0),
    ("styles",       "Visual styles and vector exports",                3.2),
)


@dataclass(frozen=True)
class Prior:
    """What a run is expected to take before it has taken anything.

    ``seconds`` holds each phase's expected wall clock; ``band`` is the whole
    run's range as the preflight would quote it, shown until a phase has
    finished and the run can be measured against it; ``basis`` says where the
    figures came from ("history": this machine's builds, "reference": the
    reference machine's).
    """

    seconds: Mapping[str, float]
    band: Tuple[float, float]
    basis: str = "reference"
    #: One plate's expected seconds, when a rebuild knew how many it had:
    #: the plate stage is revised by it once the plates kept are known.
    plate_seconds: Optional[float] = None


# How much the prior counts against what the run has measured, as a share of
# the expected run at the expected pace: a two-second tectonics phase that ran
# at half speed must not, alone, double the quote for the next ten minutes.
PACE_PRIOR_SHARE = 0.05
# Phases whose pace is read together, apart from the rest: the two climate
# passes run the same solver, which a machine without the compiled kernel,
# or with fewer cores, slows far more than it slows anything else.
PACE_GROUPS = {"climate": "climate", "climate_final": "climate"}


def _accepts_estimate(callback: Optional[Callable[..., Any]]) -> bool:
    """Whether ``callback`` takes the ``estimate`` keyword, a callable that
    returns `Progress.estimate()` (the Studio's job reporter does; the
    benchmark's and the tests' two-argument ones do not)."""
    if callback is None:
        return False
    try:
        parameters = inspect.signature(callback).parameters.values()
    except (TypeError, ValueError):
        return False
    return any(row.name == "estimate" or row.kind is inspect.Parameter.VAR_KEYWORD
               for row in parameters)


class Progress:
    """
    Turns "I am in phase X, part i of n" into a fraction that only ever goes up.

    Callers name a phase by key. Unknown keys are ignored rather than raised:
    a mistyped key should not take down a fourteen-minute render.
    """

    def __init__(self, pipeline: Sequence[Tuple[str, str, float]],
                 callback: Optional[Callable[[float, str], None]] = None,
                 skip: Sequence[str] = (),
                 cancel_check: Optional[Callable[[], None]] = None,
                 prior: Optional[Prior] = None):
        skip = set(skip)
        kept = [(k, lbl, w) for k, lbl, w in pipeline if k not in skip]
        self._prior = None
        self._expected: Dict[str, float] = {}
        if prior is not None:
            expected = {k: max(0.0, float(prior.seconds.get(k, 0.0))) for k, _, _ in kept}
            if sum(expected.values()) > 0:
                # The bar counts each phase by its expected share of this run.
                kept = [(k, lbl, expected[k]) for k, lbl, _ in kept]
                self._prior = prior
                self._expected = expected
        total = sum(w for _, _, w in kept) or 1.0

        self._labels = {}
        self._span = {}     # key -> (start_fraction, width_fraction)
        self._order: List[str] = []
        acc = 0.0
        for key, label, weight in kept:
            # Each phase's name is a message, so the reader's own language
            # can say it beside the English the job record keeps.
            self._labels[key] = label if isinstance(label, Text) else Text(label)
            self._span[key] = (acc / total, weight / total)
            self._order.append(key)
            acc += weight

        self._callback = callback
        self._estimates = self._prior is not None and _accepts_estimate(callback)
        self._cancel_check = cancel_check
        self._current: Optional[str] = None
        self._finished = False
        self._fraction = 0.0
        # What each phase actually cost, so a finished build can say so and
        # the next estimate is read from this machine rather than guessed.
        self._started_at: Dict[str, float] = {}
        self._seconds: Dict[str, float] = {}
        self._clock = time.monotonic

    # -- reporting ------------------------------------------------------
    @property
    def fraction(self) -> float:
        return self._fraction

    @property
    def phase_index(self) -> int:
        if self._current is None:
            return 0
        return self._order.index(self._current) + 1

    @property
    def phase_count(self) -> int:
        return len(self._order)

    # -- driving --------------------------------------------------------
    def enter(self, key: str, detail: str = "") -> None:
        """Start a phase. The bar jumps to that phase's starting fraction."""
        self._check_cancelled()
        if key not in self._span:
            return
        self._close_phase()
        self._current = key
        self._started_at[key] = self._clock()
        self._emit(self._span[key][0], detail)

    def _close_phase(self) -> None:
        current = self._current
        if current is None or current not in self._started_at:
            return
        elapsed = max(0.0, self._clock() - self._started_at.pop(current))
        self._seconds[current] = self._seconds.get(current, 0.0) + elapsed

    def timings(self) -> List[Dict[str, Any]]:
        """Seconds spent in each phase entered so far, in pipeline order.

        A phase still open is measured up to now, so the record is useful
        even when it is asked for before the pipeline has finished.
        """
        now = self._clock()
        rows = []
        for key in self._order:
            seconds = self._seconds.get(key, 0.0)
            if key == self._current and key in self._started_at:
                seconds += max(0.0, now - self._started_at[key])
            if key not in self._seconds and key != self._current:
                continue
            rows.append({"key": key, "label": self._labels[key],
                         "seconds": round(seconds, 1)})
        return rows

    def expected(self, key: str) -> Optional[float]:
        """The seconds a phase is expected to take, or None without a prior."""
        if self._prior is None or key not in self._expected:
            return None
        return self._expected[key]

    def revise(self, key: str, seconds: float) -> None:
        """Expect ``seconds`` of a phase that has not finished, once the run
        knows better than the prior (the plates a rebuild keeps are known
        when the plate stage opens). The time left reads it; the bar keeps
        the spans it opened with, so it never walks backwards."""
        if self._prior is None or key not in self._expected or key in self._seconds:
            return
        self._expected[key] = max(0.0, float(seconds))

    def sub(self, done: float, total: float = 1.0, detail: str = "") -> None:
        """Report progress *within* the current phase; done/total in [0, 1]."""
        self._check_cancelled()
        if self._current is None or total <= 0:
            return
        start, width = self._span[self._current]
        f = max(0.0, min(1.0, done / total))
        self._emit(start + width * f, detail)

    def finish(self, detail: str = "") -> None:
        self._check_cancelled()
        self._close_phase()
        self._current = None
        self._finished = True
        self._emit(1.0, detail)

    def estimate(self) -> Optional[Dict[str, Any]]:
        """The time this run has left, read from the phases already behind it.

        ``eta`` is seconds; ``range`` is the preflight's band for what is left,
        given until the first phase has finished (before that the run has
        measured nothing of this machine's pace); ``confidence`` grows with the
        share of the expected run that has been measured. None without a prior.
        """
        if self._prior is None:
            return None
        if self._finished:
            return {"eta": 0, "range": None, "confidence": "high",
                    "basis": self._prior.basis}
        expected = self._expected
        total = sum(expected.values())
        now = self._clock()
        current = self._current
        position = self._order.index(current) if current in self._order else -1
        evidence = PACE_PRIOR_SHARE * total
        # Seconds taken and expected so far, overall and per pace group.
        actual = {None: 0.0}
        planned = {None: 0.0}

        def count(key: str, seconds: float) -> None:
            for group in (None, PACE_GROUPS.get(key, "rest")):
                actual[group] = actual.get(group, 0.0) + seconds
                planned[group] = planned.get(group, 0.0) + expected[key]

        def pace(key: str) -> float:
            overall = (actual[None] + evidence) / (planned[None] + evidence)
            group = PACE_GROUPS.get(key, "rest")
            return ((actual.get(group, 0.0) + evidence * overall)
                    / (planned.get(group, 0.0) + evidence))

        for key in self._order:
            if key != current and key in self._seconds:
                count(key, self._seconds[key])
        done_expected = planned[None]
        remaining_now = 0.0
        if current is not None:
            spent = self._seconds.get(current, 0.0) + max(
                0.0, now - self._started_at.get(current, now))
            # The phase's own sub-steps are not read for its pace: the
            # climate's first report says half done within seconds of a phase
            # that then runs for a minute and a half. A phase that has run
            # past its expected length has taken at least what it has taken;
            # what is left of it is unknown, so a little.
            duration = expected[current] * pace(current)
            remaining_now = max(duration - spent, 0.05 * max(duration, spent))
            count(current, spent + remaining_now)
        # The phases to come, each at the pace its group has run at so far.
        # A phase before the current one that never started was skipped.
        eta = remaining_now + sum(
            expected[key] * pace(key) for index, key in enumerate(self._order)
            if index > position and key not in self._seconds)
        band = None
        if done_expected <= 0:
            low, high = self._prior.band
            share = eta / total
            band = [int(round(low * share)), int(round(high * share))]
        measured = done_expected / total
        return {
            "eta": int(round(eta)),
            "range": band,
            "confidence": ("low" if measured < 0.15 else "medium" if measured < 0.5
                           else "high"),
            "basis": self._prior.basis,
        }

    def subfn(self) -> Callable[[float], None]:
        """A closure a sub-system can call with a plain 0..1 float."""
        return lambda f: self.sub(f)

    # -- internals ------------------------------------------------------
    def _check_cancelled(self) -> None:
        """Run the cooperative cancellation hook outside the report shield.

        Progress display failures must never take down a render, but a user
        cancellation is control flow rather than a display failure. Keeping
        the hook separate ensures it cannot be swallowed by ``_emit``.
        """
        if self._cancel_check is not None:
            self._cancel_check()

    def _emit(self, fraction: float, detail: str) -> None:
        # Monotonic: a bar that walks backwards reads as a bug even when the
        # underlying number is defensible.
        self._fraction = max(self._fraction, max(0.0, min(1.0, fraction)))
        if self._callback is None:
            return
        label = self._labels.get(self._current) or Text("Working")
        if detail:
            label = Joined((label, detail), " — ")
        try:
            if self._estimates:
                # The estimator itself, which the Studio asks again at every
                # status read: a long phase can go minutes between reports.
                self._callback(self._fraction, label, estimate=self.estimate)
            else:
                self._callback(self._fraction, label)
        except Exception:
            # Progress reporting must never be able to fail a render.
            pass


def build_reporters(prog, t_start, log_callback=None):
    """Share build logging and timing records across generation and resimulation."""
    step_log = []

    def step(msg, phase=None):
        if phase and phase != getattr(prog, "_current", None):
            # Between phases, hand the system back what the last one freed:
            # macOS keeps a process's recently freed large blocks resident and
            # glibc keeps freed heap, and a phase's planes rarely fit the
            # next one's (world/allocator.py). Under a millisecond a phase.
            from .allocator import release_freed_blocks, trim_heap
            release_freed_blocks()
            trim_heap()
        if phase:
            prog.enter(phase)
        elapsed = time.time() - t_start
        if not msg.startswith("  ") and not msg.startswith("["):
            step_log.append({"label": msg.strip(), "at": round(elapsed, 1)})
        formatted = f"[{elapsed:6.1f}s] {msg}"
        print(formatted, flush=True)
        if log_callback:
            log_callback(formatted)

    def build_timings(width, height):
        from world.build_history import step_durations
        return {
            "schema_version": 1,
            "total_seconds": round(time.time() - t_start, 1),
            "grid": {"width": int(width), "height": int(height)},
            "phases": prog.timings(),
            "steps": step_durations(step_log, time.time() - t_start),
        }

    return step, build_timings
