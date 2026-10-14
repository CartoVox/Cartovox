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
"""

import contextlib
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple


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


class Progress:
    """
    Turns "I am in phase X, part i of n" into a fraction that only ever goes up.

    Callers name a phase by key. Unknown keys are ignored rather than raised:
    a mistyped key should not take down a fourteen-minute render.
    """

    def __init__(self, pipeline: Sequence[Tuple[str, str, float]],
                 callback: Optional[Callable[[float, str], None]] = None,
                 skip: Sequence[str] = (),
                 cancel_check: Optional[Callable[[], None]] = None):
        skip = set(skip)
        kept = [(k, lbl, w) for k, lbl, w in pipeline if k not in skip]
        total = sum(w for _, _, w in kept) or 1.0

        self._labels = {}
        self._span = {}     # key -> (start_fraction, width_fraction)
        self._order: List[str] = []
        acc = 0.0
        for key, label, weight in kept:
            self._labels[key] = label
            self._span[key] = (acc / total, weight / total)
            self._order.append(key)
            acc += weight

        self._callback = callback
        self._cancel_check = cancel_check
        self._current: Optional[str] = None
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
        self._emit(1.0, detail)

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
        label = self._labels.get(self._current, "Working")
        if detail:
            label = f"{label} — {detail}"
        try:
            self._callback(self._fraction, label)
        except Exception:
            # Progress reporting must never be able to fail a render.
            pass


def build_reporters(prog, t_start, log_callback=None):
    """Share build logging and timing records across generation and resimulation."""
    step_log = []

    def step(msg, phase=None):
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
