"""Background job registry, resilience metadata, and memory-aware queueing.

Studio supervises each build and rebuild in its own spawned interpreter.
Lighter jobs such as later atlas plates still run on local threads. This
module owns the records, cancellation decisions and memory gate for both.

Resilience additions (Phase 6.4) are additive to the existing job record:

* ``checkpoint`` metadata is persisted beside the world so an interrupted run
  can explain where it stopped and whether a saved-world action can resume it;
* failures are classified as simulation, render, memory, storage, or cancelled
  so a retryable plate/render problem is never mistaken for a broken model;
* terminal jobs record the actual output state of the world directory;
* high-memory jobs declare a memory class and estimate, and conflicting
  high-memory work is queued behind the running job instead of competing.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
import errno
import json
import logging
import os
import re
import sys
import threading
import time
import traceback
from typing import Any

from .manifest import atomic_write_json, read_json
from .sheet_files import is_sheet
from .ui_text import Figure, Joined, Text, kept, message, revive, sidecars


JOB_SCHEMA_VERSION = 1
CHECKPOINT_DIRNAME = ".atlas-jobs"
CHECKPOINT_FILENAME = "checkpoint.json"
CHECKPOINT_WRITE_INTERVAL_SECONDS = 1.5
FINISHED_JOBS_TO_KEEP = 12
HIGH_MEMORY = "high"
LIGHT_MEMORY = "light"
RENDER_KINDS = frozenset({
    "animation_export",
    "atlas_variants", "atlas_unlabelled", "atlas_deferred", "render_studio",
    "player_atlas", "atlas_pdf",
})
PLATE_BATCH_KINDS = frozenset({"atlas_variants", "atlas_deferred"})
#: Background plate drawing gives way to whatever the author asks for next.
#: It starts on its own when a world opens or a build ends and draws for a
#: minute or more; a candidate search pressed meanwhile used to queue behind
#: it at the memory gate and start only when the last plate was drawn. Work
#: of any other kind that finds only these at the gate starts at once, and
#: the plates pause at their next drawing stage until it has finished
#: (``MemoryGate.wait_while_preempted``, ``JobHandle.give_way``).
YIELDING_KINDS = PLATE_BATCH_KINDS


#: Jobs that run beside a world build rather than taking its turn. A Deep
#: Time history is a small grid in a folder of its own; it never blocked a
#: build before it became a background job, and it does not now. Background
#: plate drawing pauses for the build instead (YIELDING_KINDS).
BESIDE_BUILDS = frozenset({"geologic_history"}) | YIELDING_KINDS


class GenerationCancelled(RuntimeError):
    """Raised cooperatively at the next reported pipeline boundary."""


# ---------------------------------------------------------------------------
# Job records
# ---------------------------------------------------------------------------

def new_job(world_id: str, seed: Any, preset: Any, first_line: str,
            first_step: str, *, cancellable: bool = False,
            kind: str = "generation",
            memory_class: str = HIGH_MEMORY) -> dict[str, Any]:
    """Return one job record with the fields every Studio client polls."""

    return {
        "status": "running",
        "world_id": world_id,
        "seed": seed,
        "preset": preset,
        "logs": [first_line],
        "progress": 0.0,
        "current_step": first_step,
        "started_at": time.time(),
        "last_activity_at": time.time(),
        "elapsed": 0.0,
        "eta": None,
        # The preflight's band for the time left, until the run has a pace of
        # its own; then how sure the single figure is (world/progress.py).
        "eta_range": None,
        "eta_confidence": None,
        "cancellable": bool(cancellable),
        "atlas_phase": kind in PLATE_BATCH_KINDS,
        "atlas_completed": 0,
        "atlas_total": 0,
        "atlas_plate_times": [],
        "skip_remaining_atlas": False,
        "kind": kind,
        "memory_class": memory_class,
    }


def said_error(error: BaseException) -> str:
    """A failed job's error: the message it was raised with, when it was
    raised with a ``Text``, so the reader's language can say it."""
    first = error.args[0] if len(error.args) == 1 else None
    return first if isinstance(first, (Text, Joined)) else str(error)


def job_card(world_id: str, job: Mapping[str, Any]) -> dict[str, Any]:
    """One job as the progress dock needs it, never its transcript."""

    card = {
        # Where the world is now: a new world's folder takes its name when
        # its first build ends (world/world_move.py).
        "world_id": job.get("world_id") or world_id,
        "status": job.get("status"),
        "current_step": job.get("current_step"),
        "progress": job.get("progress"),
        "cancellable": bool(job.get("cancellable")),
        "atlas_phase": bool(job.get("atlas_phase")),
        "seed": job.get("seed"),
        "preset": job.get("preset"),
        "elapsed": job.get("elapsed"),
        "eta": job.get("eta"),
        "eta_range": job.get("eta_range"),
        "eta_confidence": job.get("eta_confidence"),
        "started_at": job.get("started_at"),
        "error": job.get("error") or "",
    }
    if job.get("kind"):
        card["kind"] = job["kind"]
    if job.get("world_name"):
        card["world_name"] = job["world_name"]
    # A disc world's map build says "Disc map ready", not "Region map", and
    # sends no one to the Tools' closer maps a disc does not have
    # (web/job-presentation.js reads it).
    if job.get("subject"):
        card["subject"] = job["subject"]
    atlas_render = (job.get("outputs") or {}).get("atlas_render") or {}
    if "deferred" in atlas_render:
        card["atlas_deferred_count"] = len(atlas_render["deferred"] or [])
    # A finished large map's file, so the dock still offers its download
    # after a reload (web/job-presentation.js). The name review a finer
    # rebuild left waiting is kept the same way, so the finish screen still
    # offers Review after a reload.
    outputs = {}
    large_map = (job.get("outputs") or {}).get("large_map")
    if isinstance(large_map, Mapping):
        outputs["large_map"] = dict(large_map)
    name_review = (job.get("outputs") or {}).get("name_review")
    if isinstance(name_review, Mapping):
        outputs["name_review"] = {
            "waiting": int(name_review.get("waiting") or 0),
            "capitals": int(name_review.get("capitals") or 0),
        }
    # A finished version update's report, so a reload still offers Review
    # (web/generation-runner.js nameReview).
    version_update = (job.get("outputs") or {}).get("version_update")
    report = version_update.get("report") if isinstance(version_update, Mapping) else None
    if isinstance(report, Mapping):
        names = report.get("names") if isinstance(report.get("names"), Mapping) else {}
        outputs["version_update"] = {"report": {
            "names": {"waiting": int(names.get("waiting") or 0)},
            "entries_waiting": int(report.get("entries_waiting") or 0),
            "capitals_waiting": int(report.get("capitals_waiting") or 0),
        }}
    if outputs:
        card["outputs"] = outputs
    if job.get("queued_behind"):
        card["queued_behind"] = job["queued_behind"]
    if job.get("queued_at"):
        card["queued_at"] = job["queued_at"]
    if job.get("failure"):
        card["failure"] = dict(job["failure"])
    # The step and the error beside the messages they were written in, so
    # the dock says them in the reader's language (world/ui_text.py).
    return sidecars(card)


# ---------------------------------------------------------------------------
# Failure classification and output state
# ---------------------------------------------------------------------------

#: A rebuild that failed and put its world back: nothing is lost, and the
#: same request can be made again.
UNCHANGED_FAILURE = {
    "kind": "world_unchanged", "retryable": True,
    "advice": Text("The world is as it was before this rebuild, and nothing was "
                   "lost. Try again, or rebuild the whole world instead."),
}


def classify_failure(error: BaseException, *, kind: str = "generation",
                     atlas_phase: bool = False) -> dict[str, Any]:
    """Explain a failed job in terms of what an author can do next.

    A plate or render problem is retryable from the saved world; a simulation
    failure is not, and saying so keeps a memory-starved plate from reading
    as a broken model.
    """

    if isinstance(error, GenerationCancelled):
        return {"kind": "cancelled", "retryable": True,
                "advice": Text("The run stopped at a safe boundary.")}
    render_context = kind in RENDER_KINDS or atlas_phase
    if isinstance(error, MemoryError):
        return {
            "kind": "memory", "retryable": True,
            "advice": (Text("Not enough memory for this drawing. Retry the "
                            "deferred plates at Draft quality, or close other "
                            "large applications first.")
                       if render_context else
                       Text("Not enough memory for this simulation. Try Quick "
                            "quality or a smaller grid.")),
        }
    if isinstance(error, OSError) and getattr(error, "errno", None) in (
            errno.ENOSPC, errno.EDQUOT):
        return {"kind": "storage", "retryable": True,
                "advice": Text("The save folder is full. Free space and retry.")}
    if render_context:
        return {
            "kind": "render", "retryable": True,
            "advice": Text("The simulation is intact. Retry the plates from the "
                           "saved world; Draft quality uses less memory."),
        }
    return {
        "kind": "simulation", "retryable": False,
        "advice": Text("The simulation itself failed. Review the transcript; "
                       "your remembered recipe remains available in Create."),
    }


_MAP_FILE_RE = re.compile(r"^\d{2}_.+\.png$")


def output_state(world_dir: str | None) -> dict[str, Any]:
    """Report what actually exists on disk for a world after a job ends."""

    state: dict[str, Any] = {
        "world_dir_exists": bool(world_dir and os.path.isdir(world_dir)),
        "numerical_archive": False,
        "manifest_status": None,
        "active_revision": None,
        "map_count": 0,
        "plate_count": 0,
        "deferred_plate_count": 0,
        "summary": Text("No project folder was written."),
    }
    if not state["world_dir_exists"]:
        return state
    assert world_dir is not None
    try:
        names = os.listdir(world_dir)
    except OSError:
        names = []
    state["numerical_archive"] = "world_data.npz" in names
    state["map_count"] = sum(1 for name in names if _MAP_FILE_RE.match(name))
    plates_dir = os.path.join(world_dir, "plates")
    if os.path.isdir(plates_dir):
        try:
            state["plate_count"] = sum(
                1 for name in os.listdir(plates_dir) if is_sheet(name))
        except OSError:
            state["plate_count"] = 0
    manifest = read_json(os.path.join(world_dir, "world.json"), {}) or {}
    state["manifest_status"] = manifest.get("project_status")
    state["active_revision"] = manifest.get("active_revision")
    summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
    render = summary.get("atlas_render") or {}
    state["deferred_plate_count"] = len(render.get("deferred") or [])
    parts = []
    parts.append(Text("numerical archive saved") if state["numerical_archive"]
                 else Text("no numerical archive"))
    maps = state["map_count"]
    parts.append(Text("{count} saved map", count=maps) if maps == 1
                 else Text("{count} saved maps", count=maps))
    plates, deferred = state["plate_count"], state["deferred_plate_count"]
    if plates or deferred:
        if deferred:
            parts.append(Text("{count} atlas plate, {deferred} deferred", count=plates, deferred=deferred)
                         if plates == 1 else
                         Text("{count} atlas plates, {deferred} deferred", count=plates, deferred=deferred))
        else:
            parts.append(Text("{count} atlas plate", count=plates) if plates == 1
                         else Text("{count} atlas plates", count=plates))
    if state["manifest_status"]:
        parts.append(Text("project status {status}", status=state["manifest_status"]))
    state["summary"] = Text("{parts}.", parts=Joined(parts, "; "))
    return state


# ---------------------------------------------------------------------------
# Checkpoints
# ---------------------------------------------------------------------------

def checkpoint_path(world_dir: str) -> str:
    return os.path.join(world_dir, CHECKPOINT_DIRNAME, CHECKPOINT_FILENAME)


def read_checkpoint(world_dir: str) -> dict[str, Any] | None:
    payload = read_json(checkpoint_path(world_dir), None)
    return payload if isinstance(payload, dict) else None


def _resume_action(kind: str, world_id: str,
                   state: Mapping[str, Any]) -> dict[str, Any]:
    """Name the saved-world action that safely continues interrupted work."""

    if kind == 'atlas_pdf':
        return {'resumable': True, 'route': f'/api/worlds/{world_id}/export/atlas_pdf',
                'note': Text('Review atlas freshness and retry the export. The previous PDF was kept.')}
    if kind == "version_update":
        return {
            "resumable": False, "route": None,
            "note": Text("Review the saved world and the previous-version copy in "
                         "the Library before starting the update again."),
        }
    if kind in {"atlas_variants", "atlas_unlabelled", "atlas_deferred"} or (
            kind == "generation" and state.get("numerical_archive")):
        if state.get("deferred_plate_count") or kind != "generation":
            return {
                "resumable": True,
                "route": f"/api/worlds/{world_id}/atlas/render-deferred",
                "note": Text("Completed plates were kept; deferred plates can be "
                             "rendered from the saved world."),
            }
    if kind == "living_history":
        return {
            "resumable": True,
            "route": f"/api/worlds/{world_id}/history/run",
            "note": Text("Run history again with the same settings and pins; it "
                         "carries on from the last checkpoint."),
        }
    if kind == "render_studio":
        return {
            "resumable": True,
            "route": f"/api/worlds/{world_id}/render-studio/render",
            "note": Text("Start the render again; finished sheets are not reused."),
        }
    return {
        "resumable": False,
        "route": None,
        "note": Text("This run cannot be resumed from partway; start it again "
                     "from the saved recipe."),
    }


class Checkpoint:
    """Throttled stage/checkpoint persistence for one job."""

    def __init__(self, world_id: str, kind: str,
                 world_dir: str | None) -> None:
        self.world_id = world_id
        self.kind = kind
        self.world_dir = world_dir
        self._last_write = 0.0
        self._last_stage = None
        self._write_lock = threading.Lock()

    def write(self, job: Mapping[str, Any], *, force: bool = False) -> None:
        if not self.world_dir or not os.path.isdir(self.world_dir):
            return
        with self._write_lock:
            now = time.time()
            stage = job.get("current_step")
            if (not force and stage == self._last_stage
                    and now - self._last_write < CHECKPOINT_WRITE_INTERVAL_SECONDS):
                return
            self._last_write = now
            self._last_stage = stage
            state = (output_state(self.world_dir)
                     if job.get("status") != "running" else None)
            payload = {
                "schema_version": JOB_SCHEMA_VERSION,
                "kind": self.kind,
                "world_id": self.world_id,
                "status": job.get("status"),
                "stage": stage,
                "progress": job.get("progress"),
                "started_at": job.get("started_at"),
                "updated_at": now,
                "atlas": {
                    "phase": bool(job.get("atlas_phase")),
                    "completed": job.get("atlas_completed"),
                    "total": job.get("atlas_total"),
                    "active_plate": job.get("atlas_active_plate"),
                },
                "cancellable": bool(job.get("cancellable")),
                "failure": job.get("failure"),
                # The error itself, so a failed run can still say what went wrong
                # after CartoVox restarts and the in-memory job is gone.
                "error": (_bounded_error(job.get("error")) if job.get("status") == "failed"
                          and job.get("error") else None),
                "output_state": state,
                "resume": _resume_action(
                    self.kind, self.world_id, state or {}),
            }
            try:
                # Beside the English, the messages it was written in, so a run
                # explained after a restart is said in the reader's language.
                atomic_write_json(checkpoint_path(self.world_dir), sidecars(payload))
            except OSError:
                # A checkpoint is explanatory metadata; never let it fail a run.
                pass


def _bounded_error(error: Any) -> str:
    """A job's error as its checkpoint keeps it: at most 2,000 characters,
    and the message it was written in when it fits whole."""
    if isinstance(error, (Text, Joined)) and len(error) <= 2000:
        return error
    return str(error)[:2000]


def explain_failed_job(world_dir: str) -> dict[str, Any] | None:
    """The last failed run of this world, from its checkpoint, if it failed."""
    checkpoint = read_checkpoint(world_dir)
    if not checkpoint or checkpoint.get("status") != "failed":
        return None
    failure = checkpoint.get("failure") if isinstance(checkpoint.get("failure"), Mapping) else {}
    explained = {
        "kind": checkpoint.get("kind"),
        "stage": checkpoint.get("stage"),
        "failed_at": checkpoint.get("updated_at"),
        "error": checkpoint.get("error"),
        "failure_kind": failure.get("kind"),
        "advice": failure.get("advice"),
        "retryable": failure.get("retryable"),
    }
    # The messages the checkpoint kept, while its English still says them.
    said = {**(kept(checkpoint, ("stage", "error")) or {}), **(kept(failure, ("advice",)) or {})}
    if said:
        explained["i18n"] = said
    return explained


def explain_interrupted_job(world_dir: str) -> dict[str, Any] | None:
    """Summarize a checkpoint left by a process that never finished."""

    checkpoint = read_checkpoint(world_dir)
    if not checkpoint or checkpoint.get("status") not in ("running", "queued"):
        return None
    state = output_state(world_dir)
    resume = _resume_action(
        str(checkpoint.get("kind") or "generation"),
        str(checkpoint.get("world_id") or os.path.basename(world_dir)), state)
    progress = checkpoint.get("progress")
    stage = (revive((kept(checkpoint, ("stage",)) or {}).get("stage"), checkpoint.get("stage"))
             or Text("an unknown stage"))
    explanation = (Text("The local CartoVox process stopped during {stage} at {percent}%. {summary}",
                        stage=stage, percent=Figure(float(progress), ".0f"), summary=state["summary"])
                   if isinstance(progress, (int, float)) else
                   Text("The local CartoVox process stopped during {stage}. {summary}",
                        stage=stage, summary=state["summary"]))
    return sidecars({
        "kind": checkpoint.get("kind"),
        "stage": stage,
        "progress": progress,
        "interrupted_at": checkpoint.get("updated_at"),
        "explanation": explanation,
        "output_state": state,
        "resume": resume,
    })


# ---------------------------------------------------------------------------
# Memory budgets
# ---------------------------------------------------------------------------

def memory_budget(estimate_bytes: int | None) -> dict[str, Any]:
    """Compare a job's declared peak estimate with the machine right now,
    counting what the server's read caches hold as free: the job clears
    them before it starts."""

    from .read_caches import room_for_work

    try:
        available, total = room_for_work()
    except Exception:  # platform readers are best-effort by design
        available, total = 0, 0
    estimate = int(estimate_bytes or 0)
    fits: bool | None
    if not estimate or not total:
        fits = None
    else:
        fits = estimate <= available
    return {
        "estimate_bytes": estimate,
        "available_bytes": int(available),
        "total_bytes": int(total),
        "fits": fits,
        "note": (
            "peak memory could not be estimated" if not estimate else
            "free memory could not be read on this platform" if not total
            else f"needs about {estimate / 1e9:.1f} GB; "
                 f"{available / 1e9:.1f} GB free of {total / 1e9:.1f} GB"),
    }


_MACHINE_MEMORY_CACHE: tuple[float, tuple[int, int]] = (0.0, (0, 0))
_MACHINE_MEMORY_LOCK = threading.Lock()
_MACHINE_MEMORY_REFRESHING = False
_MACHINE_MEMORY_TTL_SECONDS = 2.0


def _read_machine_memory() -> tuple[int, int]:
    from .plate_memory import machine_memory
    try:
        return tuple(int(v) for v in machine_memory())  # type: ignore[return-value]
    except Exception:  # platform readers are best-effort by design
        return (0, 0)


def _refresh_machine_memory_bg() -> None:
    global _MACHINE_MEMORY_CACHE, _MACHINE_MEMORY_REFRESHING
    try:
        reading = _read_machine_memory()
        with _MACHINE_MEMORY_LOCK:
            _MACHINE_MEMORY_CACHE = (time.time(), reading)
    finally:
        with _MACHINE_MEMORY_LOCK:
            _MACHINE_MEMORY_REFRESHING = False


def _machine_memory_cached() -> tuple[int, int]:
    """``(available, total)`` bytes, re-read at most every couple of seconds.

    Reading free memory on macOS runs ``vm_stat``; once a first reading exists,
    refreshes run on a background thread so status polls and progress callbacks
    never stall waiting on a subprocess.
    """
    global _MACHINE_MEMORY_CACHE, _MACHINE_MEMORY_REFRESHING
    now = time.time()
    with _MACHINE_MEMORY_LOCK:
        stamp, reading = _MACHINE_MEMORY_CACHE
        if now - stamp < _MACHINE_MEMORY_TTL_SECONDS:
            return reading
        if reading != (0, 0):
            if not _MACHINE_MEMORY_REFRESHING:
                _MACHINE_MEMORY_REFRESHING = True
                threading.Thread(target=_refresh_machine_memory_bg,
                                 name="cartovox-machine-memory", daemon=True).start()
            return reading
    reading = _read_machine_memory()
    with _MACHINE_MEMORY_LOCK:
        _MACHINE_MEMORY_CACHE = (time.time(), reading)
    return reading


_SWITCH_LOCK = threading.Lock()
_ACTIVE_JOBS = 0
_SAVED_SWITCH_INTERVAL: float | None = None
_ACTIVE_JOB_SWITCH_INTERVAL = 0.001


def _enter_background_job() -> None:
    """Shorten the GIL switch interval while a heavy job runs beside the HTTP
    server so /api/* requests never sit behind long pure-Python stretches."""
    global _ACTIVE_JOBS, _SAVED_SWITCH_INTERVAL
    with _SWITCH_LOCK:
        if _ACTIVE_JOBS == 0:
            _SAVED_SWITCH_INTERVAL = sys.getswitchinterval()
            try:
                sys.setswitchinterval(_ACTIVE_JOB_SWITCH_INTERVAL)
            except (ValueError, RuntimeError):
                pass
        _ACTIVE_JOBS += 1


def _leave_background_job() -> None:
    global _ACTIVE_JOBS, _SAVED_SWITCH_INTERVAL
    with _SWITCH_LOCK:
        _ACTIVE_JOBS = max(0, _ACTIVE_JOBS - 1)
        if _ACTIVE_JOBS == 0 and _SAVED_SWITCH_INTERVAL is not None:
            try:
                sys.setswitchinterval(_SAVED_SWITCH_INTERVAL)
            except (ValueError, RuntimeError):
                pass
            _SAVED_SWITCH_INTERVAL = None


def worker_health(job: Mapping[str, Any]) -> dict[str, Any]:
    """What the process running this job looks like right now.

    A bar that has not moved for a while cannot say whether the machine is
    working, paging, or stalled.  The worker's resident memory, the machine's
    free memory, and the seconds since the job last reported anything let the
    author, and the report they send, tell those apart.
    """
    from .allocator import parked_bytes
    from .app_memory import measure_cached
    from .process_memory import current_rss_bytes

    available, total = _machine_memory_cached()
    last = float(job.get("last_activity_at") or job.get("started_at") or time.time())
    # On a tester's Windows machine this dialog said 11 GB while Task Manager
    # said 23.9: the worker's working set leaves out the window host and its
    # web view's processes (world/app_memory.py).
    app = measure_cached()
    return {
        "rss_bytes": int(current_rss_bytes() or 0),
        "app_bytes": int(app.get("app_bytes") or 0),
        "worker_bytes": int(app.get("worker_bytes") or 0),
        "window_bytes": (None if app.get("window_bytes") is None
                         else int(app["window_bytes"])),
        "helper_count": int(app.get("helper_count") or 0),
        "memory_measure": app.get("measure") or "",
        # Freed blocks the Windows buffer cache keeps for reuse: part of the
        # build's figure, handed back when the machine runs short.
        "parked_bytes": parked_bytes(),
        "available_bytes": int(available),
        "total_bytes": int(total),
        "idle_seconds": round(max(0.0, time.time() - last), 1),
    }


def _release_read_caches() -> None:
    """What the server read for open worlds is not needed while a build
    simulates beside it (world/read_caches.py), nor are the World map's
    tile workers (world/map_tile_pool.py), which the next tile starts
    again. Never fails a build."""
    try:
        from .map_tile_pool import stop
        stop()
        from .read_caches import release
        release()
    except Exception:  # noqa: BLE001 - a memory courtesy, not a step
        pass


def _hand_back_memory(caches: bool) -> None:
    """After a job: the read caches too when ``caches``, and what the
    allocators keep freed either way. Never fails the job."""
    try:
        if caches:
            from .read_caches import release
            release()
        else:
            from .allocator import trim
            trim()
    except Exception:  # noqa: BLE001 - a memory courtesy, not a step
        pass


def _apply_estimate(job: dict[str, Any],
                    estimator: Callable[[], Mapping[str, Any] | None]) -> bool:
    """Write a build's own estimate of its time left into its record."""
    try:
        estimate = estimator()
    except Exception:  # noqa: BLE001 - a reading never fails a status poll
        return False
    if not estimate:
        return False
    job["eta"] = estimate.get("eta")
    job["eta_range"] = estimate.get("range")
    job["eta_confidence"] = estimate.get("confidence")
    return True


# ---------------------------------------------------------------------------
# Launch specification and handle
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class JobLaunch:
    """Everything a validated route needs to start one background job."""

    world_id: str
    seed: Any
    preset: Any
    first_line: str
    first_step: str
    runner: Callable[["JobHandle"], None]
    kind: str = "generation"
    cancellable: bool = False
    memory_class: str = HIGH_MEMORY
    memory_estimate_bytes: int | None = None
    world_dir: str | None = None
    exclusive: bool = False
    exclusive_conflict: Callable[[str, Mapping[str, Any]], dict[str, Any]] | None = None
    world_conflict: dict[str, Any] = field(default_factory=lambda: {
        "error": "This world already has an active job"})
    started_response: dict[str, Any] = field(default_factory=dict)
    #: What the job makes, where its kind alone does not say: a disc world's
    #: map build is "disc", so its card names the disc from the moment it is
    #: queued (web/job-presentation.js).
    subject: str | None = None
    world_name: str | None = None
    # Optional target of a Sketch-first Studio generation.
    refinement: Any = None


class JobHandle:
    """What a runner may do to its own job record, under the registry lock."""

    def __init__(self, registry: "JobRegistry", world_id: str,
                 checkpoint: Checkpoint) -> None:
        self.registry = registry
        self.world_id = world_id
        self.checkpoint = checkpoint
        self.started = time.time()
        self.log, self.progress, self.cancel = registry.reporters(world_id)

    @property
    def lock(self) -> threading.Lock:
        return self.registry.lock

    def job(self) -> dict[str, Any] | None:
        """The live record; callers must hold ``lock``."""
        return self.registry.jobs.get(self.world_id)

    def stop_requested(self) -> bool:
        with self.lock:
            job = self.job()
            return bool(job and (job.get("skip_remaining_atlas")
                                 or job.get("cancel_requested")))

    def skip_atlas_requested(self) -> bool:
        with self.lock:
            job = self.job()
            return bool(job and job.get("skip_remaining_atlas"))

    def give_way(self) -> float:
        """Pause background plate drawing while work the author asked for
        runs beside it (YIELDING_KINDS); the seconds it paused.

        Called on the job's own thread between drawing stages, where it holds
        no lock. A stop asked for while paused ends the pause, so the job
        stops at its next plate as it would have."""
        gate = self.registry.gate
        if not gate.preempted(self.registry.name, self.world_id):
            return 0.0
        work = gate.occupant_kind()
        with self.lock:
            job = self.job()
            if job is None:
                return 0.0
            step = job.get("current_step")
            job["paused_for"] = work
            job["current_step"] = (
                Text("Atlas plates paused for your candidate search; they carry on after it")
                if work == OCCUPANT_WORDS["candidate_search"] else
                Text("Atlas plates paused for your other work; they carry on after it"))
            job["logs"].append(f"[yield] plates paused for {work}")
        waited = gate.wait_while_preempted(
            self.registry.name, self.world_id, stop=self.stop_requested)
        with self.lock:
            job = self.job()
            if job is not None:
                job.pop("paused_for", None)
                job["current_step"] = step
                job["paused_seconds"] = round(
                    float(job.get("paused_seconds") or 0) + waited, 1)
                job["logs"].append(f"[yield] plates resumed after {waited:.1f} s")
        return waited

    def yielding_progress(self, fraction: float, message: str) -> None:
        """``progress`` for background plate drawing: each report, at a plate
        or a drawing stage's start, is also where it gives way."""
        self.progress(fraction, message)
        self.give_way()

    def protect(self, note: str) -> None:
        """Withdraw cancellation for the rest of this job.

        A rebuild that edits a world in place can stop cleanly only while it
        is still computing.  Once it begins rewriting maps and the archive, a
        stop would leave new drawings beside an old archive, so the worker
        calls this at that boundary: the status the browser polls turns
        ``cancellable`` off, the reporters stop raising, and a cancel request
        that arrives afterwards is answered with the usual 409.
        """
        with self.lock:
            job = self.job()
            if job is None or not job.get("cancellable"):
                return
            job["cancellable"] = False
            job["logs"].append(f"[commit] {note}")

    def update(self, **fields: Any) -> None:
        with self.lock:
            job = self.job()
            if job is not None:
                job.update(fields)

    def append_logs(self, lines: list[str]) -> None:
        with self.lock:
            job = self.job()
            if job is not None:
                job["logs"].extend(lines)

    def complete(self, current_step: str, *, outputs: Mapping[str, Any] | None = None,
                 progress: float = 100, eta: int | None = 0,
                 clear_atlas_phase: bool = True, _publishing: bool = False) -> None:
        cp_snapshot: dict[str, Any] | None = None
        from .publication_work import launch
        launch(self.checkpoint.world_dir)
        state = output_state(self.checkpoint.world_dir)
        with self.lock:
            job = self.job()
            if job is None:
                return
            job["progress"] = progress
            job["elapsed"] = round(time.time() - self.started, 1)
            job["eta"] = eta
            job["eta_range"] = None
            if clear_atlas_phase:
                job["atlas_phase"] = False
            job["current_step"] = current_step
            job["outputs"] = dict(outputs or {})
            job["outputs"]["state"] = state
            if _publishing:
                self.registry._publishing.add(self.world_id)
            # Status last: a poller reading without the lock must never see a
            # terminal status before its outputs exist.
            job["status"] = "completed"
            cp_snapshot = dict(job)
        if cp_snapshot is not None:
            self.checkpoint.write(cp_snapshot, force=True)
        # The map is usable while the spawned child still holds the
        # simulation. The runner releases its slot after join in that case.
        if not _publishing:
            self.registry.release(self.world_id)

    def cancelled(self, error: BaseException, current_step: str,
                  log_line: str, *, eta: int | None = None) -> None:
        cp_snapshot: dict[str, Any] | None = None
        state = output_state(self.checkpoint.world_dir)
        with self.lock:
            job = self.job()
            if job is None:
                return
            job["error"] = said_error(error)
            job["elapsed"] = round(time.time() - self.started, 1)
            job["eta"] = eta
            job["eta_range"] = None
            job["current_step"] = current_step
            job["logs"].append(log_line)
            job["failure"] = classify_failure(error, kind=job.get("kind", ""))
            job["outputs"] = dict(job.get("outputs") or {})
            job["outputs"]["state"] = state
            job["status"] = "cancelled"
            cp_snapshot = dict(job)
        if cp_snapshot is not None:
            self.checkpoint.write(cp_snapshot, force=True)
        self.registry.release(self.world_id)

    def fail(self, error: BaseException, current_step: str | None = None, *,
             log_traceback: bool = True, eta: int | None = None,
             clear_atlas_phase: bool = False, world_unchanged: bool = False) -> None:
        """``world_unchanged``: the rebuild failed after it began writing, and
        its world's files were put back as they were (world/publication.py)."""
        cp_snapshot: dict[str, Any] | None = None
        state = output_state(self.checkpoint.world_dir)
        with self.lock:
            job = self.job()
            if job is None:
                return
            job["error"] = said_error(error)
            job["eta"] = eta
            job["eta_range"] = None
            if current_step is not None:
                job["current_step"] = current_step
            if log_traceback:
                job["logs"].append(f"[ERROR] {traceback.format_exc()}")
            job["failure"] = (dict(UNCHANGED_FAILURE) if world_unchanged else classify_failure(
                error, kind=str(job.get("kind") or ""),
                atlas_phase=bool(job.get("atlas_phase"))))
            if clear_atlas_phase:
                job["atlas_phase"] = False
            job["outputs"] = dict(job.get("outputs") or {})
            job["outputs"]["state"] = state
            job["status"] = "failed"
            cp_snapshot = dict(job)
        if cp_snapshot is not None:
            # The job record above lives in the app; the server log is what a
            # diagnostics bundle carries (desktop/api.py redacts its paths).
            # Without this line a failed rebuild read there as a run that
            # simply stopped after its last step.
            logging.getLogger("cartovox.jobs").error(
                "job failed (%s%s): %s", cp_snapshot.get("kind") or "job",
                ", world put back as it was" if world_unchanged else "",
                str(error) or type(error).__name__,
                exc_info=(type(error), error, error.__traceback__) if log_traceback else None)
            self.checkpoint.write(cp_snapshot, force=True)
        self.registry.release(self.world_id)


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

#: How a queued job's log line names the work it waits behind.
OCCUPANT_WORDS = {
    "candidate_search": "the candidate search",
    "generation": "another world build",
    "render_studio": "a Render Studio export",
    "resimulate": "a world re-simulation",
    "world_recovery": "a world rebuild",
    "version_update": "a world update",
    "resolution_upgrade": "a full-resolution rebuild",
}


class MemoryGate:
    """Shared occupancy of high-memory work across job registries."""

    def __init__(self) -> None:
        self.lock = threading.RLock()
        #: Told whenever the running work changes, for paused plates.
        self._changed = threading.Condition(self.lock)
        self._running: dict[tuple[str, str], str] = {}
        self._pending: list[tuple[str, str, Callable[[], None]]] = []
        #: The kind each queued request will run as (``blocker``).
        self._pending_kinds: dict[tuple[str, str], str] = {}
        #: How each registry describes one of its jobs (``occupant_card``).
        self._describers: dict[str, Callable[[str], dict[str, Any] | None]] = {}

    def _ordered(self) -> list[tuple[tuple[str, str], str]]:
        """The running work, background plates last: a queued job waits
        behind the work that holds it, not behind plates paused for it."""
        rows = list(self._running.items())
        return ([row for row in rows if row[1] not in YIELDING_KINDS]
                + [row for row in rows if row[1] in YIELDING_KINDS])

    def occupant(self) -> str | None:
        with self.lock:
            for (_registry, world_id), _kind in self._ordered():
                return world_id
        return None

    def blocker(self, kind: str = "") -> str | None:
        """The running work a newcomer of ``kind`` must wait behind, or None.

        Background plate drawing (YIELDING_KINDS) holds back only more
        plate drawing; anything else starts beside it, and the plates
        pause until it is done."""
        with self.lock:
            for (_registry, key), running in self._ordered():
                if kind in YIELDING_KINDS or running not in YIELDING_KINDS:
                    return key
        return None

    def _preempted(self, registry: str, key: str) -> bool:
        if self._running.get((registry, key)) not in YIELDING_KINDS:
            return False
        return any(kind not in YIELDING_KINDS
                   for slot, kind in self._running.items() if slot != (registry, key))

    def preempted(self, registry: str, key: str) -> bool:
        """Whether this background plate job should pause now: work the
        author asked for is running beside it."""
        with self.lock:
            return self._preempted(registry, key)

    def wait_while_preempted(self, registry: str, key: str, *,
                             stop: Callable[[], bool] | None = None,
                             poll: float = 0.5) -> float:
        """Hold a paused plate job until the work it gave way to is done, or
        ``stop`` says the job is ending; the seconds it waited.

        ``stop`` is asked with the gate's lock released: it reads its own
        registry, whose lock is taken before the gate's elsewhere."""
        started = time.monotonic()
        while True:
            if stop is not None and stop():
                break
            with self._changed:
                if not self._preempted(registry, key):
                    break
                self._changed.wait(poll)
        return time.monotonic() - started

    def occupant_kind(self) -> str:
        """The running high-memory work's kind in words, for a log line.
        Reads no registry, so a registry may call it holding its own lock."""
        with self.lock:
            for (registry, _key), kind in self._ordered():
                kind = registry if kind == "starting" else kind
                return OCCUPANT_WORDS.get(kind, str(kind).replace("_", " "))
        return "other work"

    def describe_with(self, registry: str,
                      describer: Callable[[str], dict[str, Any] | None]) -> None:
        with self.lock:
            self._describers[registry] = describer

    def occupant_card(self) -> dict[str, Any] | None:
        """The work a queued job waits behind, as its own registry describes
        it: kind, world, phase, progress and when it started.

        A waiting build used to show only the occupant's opaque id. Read with
        no lock held: a describer takes its own registry's lock, and a
        registry calls the gate while holding that lock.
        """
        with self.lock:
            running = self._ordered()
            describers = dict(self._describers)
        for (registry, key), kind in running:
            card: dict[str, Any] = {"id": key, "registry": registry,
                                    "kind": registry if kind == "starting" else kind}
            describer = describers.get(registry)
            if describer is not None:
                try:
                    card.update(describer(key) or {})
                except Exception:  # a description must never stop a status read
                    pass
            return card
        return None

    def acquire(self, registry: str, world_id: str, kind: str) -> None:
        with self.lock:
            self._running[(registry, world_id)] = kind
            self._changed.notify_all()

    def enqueue(self, registry: str, world_id: str,
                start: Callable[[], None], kind: str = "") -> None:
        with self.lock:
            self._pending.append((registry, world_id, start))
            self._pending_kinds[(registry, world_id)] = kind

    def release(self, registry: str, world_id: str) -> None:
        starts = []
        with self.lock:
            self._running.pop((registry, world_id), None)
            self._changed.notify_all()
            # The queue starts in order while nothing holds its head back:
            # a search queued behind a build starts when the build ends,
            # even with background plates still paused beside it.
            while self._pending:
                next_registry, next_world_id, start = self._pending[0]
                kind = self._pending_kinds.get((next_registry, next_world_id), "")
                if self.blocker(kind) is not None:
                    break
                self._pending.pop(0)
                self._pending_kinds.pop((next_registry, next_world_id), None)
                # Mark the successor as the occupant before its thread exists
                # so a second release racing this one cannot start a third job.
                self._running[(next_registry, next_world_id)] = kind or "starting"
                starts.append(start)
        for start in starts:
            start()

    def pending(self) -> list[tuple[str, str]]:
        with self.lock:
            return [(registry, world_id)
                    for registry, world_id, _start in self._pending]

    def cancel_pending(self, registry: str, world_id: str) -> None:
        """Forget a cancelled queued request without disturbing its occupant."""
        with self.lock:
            self._pending = [entry for entry in self._pending
                             if entry[:2] != (registry, world_id)]
            self._pending_kinds.pop((registry, world_id), None)


MEMORY_GATE = MemoryGate()


def _detached(value: Any) -> Any:
    """A copy of nested dicts and lists that shares no container with ``value``."""
    if isinstance(value, Mapping):
        return {key: _detached(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_detached(item) for item in value]
    return value


class JobRegistry:
    """The job records one Studio process reports into."""

    def __init__(self, name: str = "generation",
                 gate: MemoryGate | None = None) -> None:
        self.name = name
        self.jobs: dict[str, dict[str, Any]] = {}
        self.lock = threading.Lock()
        self.gate = gate or MEMORY_GATE
        self.gate.describe_with(name, self.describe)
        self._checkpoints: dict[str, Checkpoint] = {}
        self._publishing: set[str] = set()
        #: The running build's own estimator (world/progress.py), asked again
        #: at every status read: a phase can run for minutes without a report,
        #: and a figure only re-read at reports counted down to nothing in it.
        self._estimators: dict[str, Callable[[], Mapping[str, Any] | None]] = {}
        #: A world a job's world moved to when its folder took the world's
        #: name (world/world_move.py), mapped to the key the job runs under,
        #: so a status read by either id finds the one job.
        self.aliases: dict[str, str] = {}

    def _key(self, world_id: str) -> str:
        """The key a job for ``world_id`` runs under.  Callers hold ``lock``."""
        if world_id in self.jobs:
            return world_id
        return self.aliases.get(world_id, world_id)

    def world_moved(self, key: str, new_id: str, world_dir: str) -> None:
        """A running job's world was moved to a folder named for it.

        The job keeps running under the key it started with; its record
        reports the new id, so the page polling it opens the world where it
        now is, and a read by the new id finds the same job.
        """
        with self.lock:
            job = self.jobs.get(key)
            if job is None:
                return
            job["world_id"] = new_id
            job.setdefault("moved_from", key)
            self.aliases[new_id] = key
            checkpoint = self._checkpoints.get(key)
            if checkpoint is not None:
                checkpoint.world_id = new_id
                checkpoint.world_dir = world_dir

    # -- records ----------------------------------------------------------

    def describe(self, key: str) -> dict[str, Any] | None:
        """One job as a job waiting behind it shows it (MemoryGate.occupant_card)."""
        with self.lock:
            job = self.jobs.get(self._key(key))
            if job is None:
                return None
            card = {"kind": job.get("kind") or "generation",
                    "world_id": job.get("world_id") or key,
                    "status": job.get("status"),
                    "step": job.get("current_step") or "",
                    "progress": job.get("progress"),
                    "started_at": job.get("started_at")}
            if isinstance(card["step"], (Text, Joined)):
                card["i18n"] = {"step": message(card["step"])}
            checkpoint = self._checkpoints.get(self._key(key))
            world_dir = checkpoint.world_dir if checkpoint is not None else None
        if world_dir:
            from .manifest import load_manifest
            try:
                name = (load_manifest(world_dir) or {}).get("name")
            except (OSError, ValueError):
                name = None
            if name:
                card["name"] = str(name)
        return card

    def with_queue(self, card: dict[str, Any]) -> dict[str, Any]:
        """A queued job's wait, kept apart from its processing time: how long
        it has waited and what it waits behind. Call with no lock held."""
        if card.get("status") == "queued":
            queued_at = card.get("queued_at")
            card["queue"] = {
                "waited": (round(max(0.0, time.time() - float(queued_at)), 1)
                           if queued_at else None),
                "behind": self.gate.occupant_card(),
            }
        return card

    def retire_finished(self, keep: int = FINISHED_JOBS_TO_KEEP) -> None:
        """Drop the oldest finished jobs.  Callers must hold ``lock``."""

        finished = [(job.get("started_at") or 0.0, world_id)
                    for world_id, job in self.jobs.items()
                    if job.get("status") not in ("running", "queued")]
        if len(finished) <= keep:
            return
        finished.sort()
        for _started, world_id in finished[:len(finished) - keep]:
            self.jobs.pop(world_id, None)
            self._checkpoints.pop(world_id, None)
        self.aliases = {alias: key for alias, key in self.aliases.items()
                        if key in self.jobs}

    def active_snapshot(self) -> list[dict[str, Any]]:
        with self.lock:
            return [job_card(world_id, job)
                    for world_id, job in self.jobs.items()
                    if job.get("status") == "running"]

    def generation_in_progress(self) -> tuple[str, dict[str, Any]] | None:
        """The running job that holds the one-build slot, if any.  Callers
        must hold ``lock``."""

        for world_id, job in self.jobs.items():
            if job.get("status") == "running" and job.get("kind") not in BESIDE_BUILDS:
                return world_id, job
        return None

    def jobs_snapshot(self) -> dict[str, Any]:
        with self.lock:
            running, finished = [], []
            for world_id, job in self.jobs.items():
                card = job_card(world_id, job)
                (running if job.get("status") in ("running", "queued")
                 else finished).append(card)
        running = [self.with_queue(card) for card in running]
        finished.sort(key=lambda row: row.get("started_at") or 0.0,
                      reverse=True)
        return {
            "running": running,
            "finished": finished,
            "busy": any(row["status"] == "running" for row in running),
            "note": Text("One full simulation at a time. Everything else in CartoVox "
                         "stays usable while it runs, and navigating away will "
                         "not stop it."),
        }

    def status_snapshot(self, world_id: str, seed: str,
                        since: int) -> dict[str, Any]:
        idle = {"status": "idle", "logs": [], "log_total": 0, "progress": 0}
        with self.lock:
            world_id = self._key(world_id) if world_id else world_id
            if world_id and world_id in self.jobs:
                job = self.jobs[world_id]
            elif seed:
                try:
                    seed_id = int(seed)
                except ValueError:
                    seed_id = None
                job = next(
                    (row for row in self.jobs.values()
                     if row.get("seed") == seed_id),
                    idle,
                )
            else:
                job = idle
            if job.get("status") == "running":
                self._refresh_estimate(world_id, job)
            # Copied all the way down while the lock is held: the response is
            # serialised after it is released, and a worker that grows a
            # nested record (outputs, memory, failure) meanwhile would tear
            # the read or fail it with "dictionary changed size".
            snapshot = _detached({key: value for key, value in job.items() if key != "logs"})
            # The child can move an unfinished world to Trash before its
            # final report reaches us. Even a frame still in flight when
            # Stop was pressed may already be gone by the next poll.
            if snapshot.get("cancel_requested"):
                snapshot.pop("live_preview", None)
            logs = list(job.get("logs") or [])
            snapshot["log_total"] = len(logs)
            snapshot["logs"] = logs[since:] if since <= len(logs) else logs
            snapshot["log_from"] = since if since <= len(logs) else 0
            running_with_start = (snapshot.get("status") == "running"
                                  and bool(snapshot.get("started_at")))
            if running_with_start:
                snapshot["elapsed"] = round(
                    time.time() - snapshot["started_at"], 1)
        if running_with_start:
            snapshot["worker"] = worker_health(snapshot)
        return sidecars(self.with_queue(snapshot))

    def _refresh_estimate(self, world_id: str, job: dict[str, Any]) -> None:
        """The running build's time left as of now.  Callers hold ``lock``."""
        estimator = self._estimators.get(world_id)
        if estimator is not None:
            _apply_estimate(job, estimator)

    def running(self, world_id: str) -> bool:
        with self.lock:
            job = self.jobs.get(self._key(world_id))
            return bool(job and job.get("status") == "running")

    def live_world_ids(self) -> set[str]:
        """Every world a running or queued job owns, by the key it runs under
        and by where its world now is. A new world's folder takes its name
        before its build finishes (world/world_move.py); in that window the
        world is still generating under the new id, and nothing may take it
        for an interrupted run.  Callers hold ``lock``."""
        live: set[str] = set()
        for key, job in self.jobs.items():
            if job.get("status") in ("running", "queued"):
                live.add(key)
                if job.get("world_id"):
                    live.add(str(job["world_id"]))
        return live

    # -- reporters --------------------------------------------------------

    def reporters(self, world_id: str) -> tuple[
            Callable[[str], None], Callable[[float, str], None],
            Callable[[], None]]:
        """The log sink, progress sink, and cancel probe for one job."""

        jobs = self.jobs
        lock = self.lock
        estimators = self._estimators
        checkpoint = self._checkpoints.get(world_id)

        def log_cb(line: str) -> None:
            with lock:
                job = jobs.get(world_id)
                if job is not None:
                    if job.get("cancellable") and job.get("cancel_requested"):
                        raise GenerationCancelled("Cancelled by the author")
                    job["logs"].append(line)
                    job["elapsed"] = time.time() - job["started_at"]
                    job["last_activity_at"] = time.time()

        def progress_cb(fraction: float, label: str,
                        estimate: Callable[[], Mapping[str, Any] | None] | None = None
                        ) -> None:
            with lock:
                job = jobs.get(world_id)
                if job is None:
                    return
                if job.get("cancellable") and job.get("cancel_requested"):
                    raise GenerationCancelled("Cancelled by the author")
                pct = max(0.0, min(100.0, float(fraction) * 100.0))
                job["progress"] = round(max(job["progress"], pct), 1)
                job["current_step"] = label
                elapsed = time.time() - job["started_at"]
                job["elapsed"] = round(elapsed, 1)
                now = time.time()
                job["last_activity_at"] = now
                plate = re.search(r"(?<!completed )plate (\d+) of (\d+)", label)
                completed_plate = re.search(
                    r"completed plate (\d+) of (\d+)", label)
                if plate:
                    job["atlas_phase"] = True
                    job["atlas_total"] = int(plate.group(2))
                    if job.get("atlas_active_plate") != int(plate.group(1)):
                        job["atlas_active_plate"] = int(plate.group(1))
                        job["atlas_plate_started_at"] = now
                elif completed_plate:
                    job["atlas_phase"] = True
                    done = int(completed_plate.group(1))
                    job["atlas_completed"] = done
                    job["atlas_total"] = int(completed_plate.group(2))
                    started = float(job.get("atlas_plate_started_at") or now)
                    duration = max(0.0, now - started)
                    if duration > 0.05 and len(job["atlas_plate_times"]) < done:
                        job["atlas_plate_times"].append(round(duration, 2))
                    job["atlas_active_plate"] = None
                elif job.get("atlas_phase") and job.get("kind") not in PLATE_BATCH_KINDS:
                    job["atlas_phase"] = False
                # A build's pipeline reads its time left from its phases
                # (world/progress.py); plates by the plates already drawn; a
                # job without either by a straight line through the fraction,
                # only honest once there is enough of the run behind it.
                job["eta_range"] = None
                job["eta_confidence"] = None
                estimators.pop(world_id, None)
                if job.get("atlas_phase") and job.get("atlas_plate_times"):
                    samples = job["atlas_plate_times"][-4:]
                    average = sum(samples) / len(samples)
                    remaining = max(0, int(job.get("atlas_total", 0))
                                    - int(job.get("atlas_completed", 0)))
                    job["eta"] = round(
                        average * remaining + max(20.0, elapsed * 0.06))
                elif estimate is not None and _apply_estimate(job, estimate):
                    estimators[world_id] = estimate
                elif job["progress"] >= 3.0 and elapsed > 5.0:
                    total = elapsed / (job["progress"] / 100.0)
                    job["eta"] = round(max(0.0, total - elapsed))
                else:
                    job["eta"] = None
                cp_snapshot = dict(job) if checkpoint is not None else None
            if checkpoint is not None and cp_snapshot is not None:
                checkpoint.write(cp_snapshot)
            # A machine out of memory gets back what the build holds freed,
            # at a report, between steps (world/allocator.relieve).
            from .allocator import relieve
            relieve(*_machine_memory_cached())

        def cancel_cb() -> None:
            with lock:
                job = jobs.get(world_id)
                if (job is not None and job.get("cancellable")
                        and job.get("cancel_requested")):
                    raise GenerationCancelled("Cancelled by the author")

        return log_cb, progress_cb, cancel_cb

    # -- cancellation -----------------------------------------------------

    def only_publishing(self) -> bool:
        """Whether all that holds the memory gate is a finished build still
        writing its world's library: its map is open, and past its peak. A
        Sketch being refined holds the gate for a second simulation."""
        from .progressive import simulating
        if simulating():
            return False
        with self.gate.lock:
            running = [owner for owner, _kind in self.gate._ordered()]
        return bool(running) and all(
            name == self.name and key in self._publishing for name, key in running)

    def request_cancel(self, world_id: str, *,
                       mode: str | None = None) -> tuple[dict[str, Any], int]:
        """Ask a job to stop, answering exactly as the historical route did."""

        with self.lock:
            world_id = self._key(world_id)
            job = self.jobs.get(world_id)
            if not job:
                return {"error": "Active job not found"}, 404
            if not job.get("cancellable"):
                return {"error": ("This edit rebuild protects an existing "
                                  "world and cannot be cancelled mid-commit.")}, 409
            if job.get("status") == "queued":
                job["status"] = "cancelled"
                job["error"] = "Cancelled before it started"
                job["current_step"] = Text("Cancelled while waiting in the queue")
                job["logs"].append("[cancelled] Removed from the job queue.")
                self._drop_pending(world_id)
                return {"status": "cancelled", "world_id": world_id}, 200
            if job.get("status") != "running":
                return {"status": job.get("status")}, 200
            # These jobs consist solely of atomic plate publications. A
            # stale client may still send mode=run before its first poll;
            # stop between plates so progress/log callbacks can record the
            # completed sheet and the exact remaining plan.
            if job.get("kind") in PLATE_BATCH_KINDS or (mode == "atlas" and job.get("atlas_phase")):
                job["skip_remaining_atlas"] = True
                job["current_step"] = (
                    Text("Finishing the current plate; remaining atlas sheets will be deferred…"))
                return {"status": "deferring_atlas", "world_id": world_id}, 200
            job["cancel_requested"] = True
            job["current_step"] = (
                Text("Cancellation requested; finishing the current safe unit…"))
        return {"status": "cancelling", "world_id": world_id}, 200

    def _drop_pending(self, world_id: str) -> None:
        self.gate.cancel_pending(self.name, world_id)

    # -- launching --------------------------------------------------------

    def launch(self, spec: JobLaunch) -> tuple[dict[str, Any], int]:
        """Register and start (or queue) one job atomically."""

        # The job reads the biome table of the request that launched it,
        # even when it starts later from another thread (world/custom_biomes.py).
        from .custom_biomes import carried
        from .build_process import BuildTask
        if not isinstance(spec.runner, BuildTask):
            spec = replace(spec, runner=carried(spec.runner))
        with self.lock:
            if spec.exclusive:
                busy = self.generation_in_progress()
                if busy is not None:
                    other_id, other = busy
                    if spec.exclusive_conflict is not None:
                        return spec.exclusive_conflict(other_id, other), 409
                    return {"error": "Another job is already running",
                            "world_id": other_id}, 409
            if self._key(spec.world_id) in self._publishing:
                return dict(spec.world_conflict), 409
            existing = self.jobs.get(spec.world_id)
            if existing and existing.get("status") in ("running", "queued"):
                return dict(spec.world_conflict), 409
            self.retire_finished()
            job = new_job(
                spec.world_id, spec.seed, spec.preset, spec.first_line,
                spec.first_step, cancellable=spec.cancellable,
                kind=spec.kind, memory_class=spec.memory_class)
            job["memory"] = memory_budget(spec.memory_estimate_bytes)
            if spec.subject:
                job["subject"] = spec.subject
            if spec.world_name:
                job["world_name"] = spec.world_name
            self.jobs[spec.world_id] = job
            checkpoint = Checkpoint(spec.world_id, spec.kind, spec.world_dir)
            self._checkpoints[spec.world_id] = checkpoint
            occupant = None
            if spec.memory_class == HIGH_MEMORY:
                occupant = self.gate.blocker(spec.kind)
            if occupant is not None:
                # The log says what the occupant is, not only its id: a
                # search id read as an opaque hash in the build window.
                behind = self.gate.occupant_kind()
                job["status"] = "queued"
                job["queued_behind"] = occupant
                job["queued_at"] = time.time()
                job["current_step"] = (
                    Text("Waiting for other work to finish; this job starts "
                         "automatically and does not compete for memory"))
                job["logs"].append(
                    f"[queue] queued behind {behind} ({occupant}); "
                    f"{job['memory']['note']}")
                self.gate.enqueue(
                    self.name, spec.world_id,
                    lambda: self._start(spec, checkpoint), spec.kind)
                checkpoint.write(job, force=True)
                response = {"status": "queued", "world_id": spec.world_id,
                            "queued_behind": occupant}
                response.update(spec.started_response)
                return response, 202
            job["logs"].append(f"[memory] {job['memory']['note']}")
            checkpoint.write(job, force=True)
        self._start(spec, checkpoint)
        response = {"status": "started", "world_id": spec.world_id}
        response.update(spec.started_response)
        return response, 200

    def _start(self, spec: JobLaunch, checkpoint: Checkpoint) -> None:
        with self.lock:
            job = self.jobs.get(spec.world_id)
            if job is None or job.get("status") == "cancelled":
                self.gate.release(self.name, spec.world_id)
                return
            if job.get("status") == "queued":
                job["status"] = "running"
                job.pop("queued_behind", None)
                job["waited"] = round(time.time() - float(job.pop("queued_at", time.time())), 1)
                job["started_at"] = time.time()
                job["current_step"] = spec.first_step
                job["logs"].append("[queue] starting now")
        if spec.memory_class == HIGH_MEMORY:
            self.gate.acquire(self.name, spec.world_id, spec.kind)
        handle = JobHandle(self, spec.world_id, checkpoint)
        handle.started = time.time()

        from .allocator import allocation_scope

        @allocation_scope()
        def run() -> None:
            _enter_background_job()
            try:
                if spec.memory_class == HIGH_MEMORY:
                    _release_read_caches()
                # The author's own market goods and biomes are the world's
                # for its job, as for its requests (world/markets.py
                # world_goods, world/custom_biomes.py world_biomes).
                from .custom_biomes import world_biomes
                from .markets import world_goods
                held = spec.world_dir if spec.world_dir and os.path.isdir(spec.world_dir) else None
                from .build_process import BuildTask, supervise
                live = spec.world_dir if spec.kind not in {'version_update', 'rebuild_draft'} else None
                if isinstance(spec.runner, BuildTask):
                    if spec.refinement is not None:
                        from .progressive import generate
                        return generate(handle, spec, held)
                    supervise(handle, spec.runner, held, live=live)
                    return
                from .publication_work import map_first
                with world_goods(held), world_biomes(held), map_first(live, lambda: checkpoint.world_dir):
                    spec.runner(handle)
            except BaseException as error:  # a runner must never die silently
                # Not only Exception: anything that ends this thread (a
                # stage's own BaseException such as CheckpointMiss, an
                # interpreter exit) left the job "running" at its last
                # percentage for as long as the app stayed open.
                handle.fail(error, Text("Failed: {error}", error=str(error or type(error).__name__)))
            finally:
                _leave_background_job()
                self.release(spec.world_id)

        threading.Thread(target=run, name=f"cartovox-generation-{spec.world_id}",
                         daemon=True).start()

    def release(self, world_id: str) -> None:
        """Free the memory gate once a job is terminal (idempotent)."""

        with self.lock:
            job = self.jobs.get(world_id)
            if job is not None and job.get("status") == "running":
                return
            self._publishing.discard(world_id)
            self._estimators.pop(world_id, None)
            heavy = job is None or job.get("memory_class", HIGH_MEMORY) == HIGH_MEMORY
        self.gate.release(self.name, world_id)
        # A finished job leaves nothing parked in the NumPy buffer cache, so
        # the next memory reading sees what the machine really has. A build
        # also leaves the open worlds' read caches stale, so they go too.
        _hand_back_memory(heavy)


REGISTRY = JobRegistry("generation")


def render_registry() -> "RenderJobRegistry":
    return RENDER_REGISTRY


class RenderJobRegistry:
    """Render Studio jobs, kept apart from generation so drawing never reads
    as work that makes closing the app unsafe."""

    def __init__(self, gate: MemoryGate | None = None) -> None:
        self.jobs: dict[str, dict[str, Any]] = {}
        self.lock = threading.Lock()
        self.gate = gate or MEMORY_GATE
        self.name = "render_studio"
        self.gate.describe_with(self.name, self.describe)

    def describe(self, world_id: str) -> dict[str, Any] | None:
        with self.lock:
            job = self.jobs.get(world_id)
            if job is None:
                return None
            return sidecars({"kind": "render_studio", "world_id": world_id,
                             "status": job.get("status"), "name": job.get("name"),
                             "step": job.get("current_step") or "",
                             "progress": job.get("progress"),
                             "started_at": job.get("started_at")})

    def snapshot(self, world_id: str) -> dict[str, Any]:
        with self.lock:
            job = self.jobs.get(world_id)
            snapshot = dict(job) if job else {"status": "idle"}
        if snapshot.get("status") == "queued":
            queued_at = snapshot.get("queued_at")
            snapshot["queue"] = {
                "waited": round(time.time() - queued_at, 1) if queued_at else None,
                "behind": self.gate.occupant_card()}
        return sidecars(snapshot)

    def launch(self, world_id: str, name: str, statement: str,
               runner: Callable[[Callable[[int, int, str], None]], dict[str, Any]],
               *, memory_estimate_bytes: int | None = None) -> tuple[dict[str, Any], int]:
        # Rendered with the launching request's world's biomes, even when it
        # starts later from another thread (world/custom_biomes.py).
        from .custom_biomes import carried
        runner = carried(runner)
        with self.lock:
            running = self.jobs.get(world_id)
            if running and running.get("status") in ("running", "queued"):
                return {"error": "This world is already being rendered.",
                        "status": "render_in_progress"}, 409
            self.jobs[world_id] = {
                "status": "running", "progress": 0, "name": name,
                "current_step": Text("Preparing"), "error": "",
                "statement": statement,
                "memory": memory_budget(memory_estimate_bytes),
            }
            occupant = self.gate.blocker(self.name)
        if occupant is not None:
            with self.lock:
                job = self.jobs[world_id]
                job["status"] = "queued"
                job["queued_behind"] = occupant
                job["queued_at"] = time.time()
                job["current_step"] = Text("Waiting for other work to finish")
            self.gate.enqueue(
                self.name, world_id, lambda: self._start(world_id, name, runner),
                "render_studio")
            return {"status": "queued", "name": name,
                    "queued_behind": occupant}, 202
        self._start(world_id, name, runner)
        return {"status": "started", "name": name}, 200

    def _start(self, world_id: str, name: str,
               runner: Callable[[Callable[[int, int, str], None]], dict[str, Any]]) -> None:
        with self.lock:
            job = self.jobs.get(world_id)
            if job is None or job.get("status") == "cancelled":
                self.gate.release(self.name, world_id)
                return
            job["status"] = "running"
            job.pop("queued_behind", None)
            job.pop("queued_at", None)
            job["started_at"] = time.time()
        self.gate.acquire(self.name, world_id, "render_studio")
        started = time.time()

        def report(done: int, total: int, message: str) -> None:
            with self.lock:
                job = self.jobs.get(world_id)
                if job is not None:
                    job["progress"] = int(done * 100 / max(total, 1))
                    job["current_step"] = message

        from .allocator import allocation_scope

        @allocation_scope()
        def run() -> None:
            try:
                _release_read_caches()
                manifest = runner(report)
                with self.lock:
                    self.jobs[world_id] = {
                        "status": "completed", "progress": 100,
                        "name": name, "error": "",
                        "current_step": (
                            Text("Finished in {seconds}s", seconds=Figure(time.time() - started, ".1f"))),
                        "statement": manifest["honesty"]["statement"],
                        "manifest": manifest,
                    }
            except BaseException as error:  # reported, never swallowed
                with self.lock:
                    self.jobs[world_id] = {
                        "status": "failed", "progress": 0, "name": name,
                        "error": str(error),
                        "current_step": Text("Render failed"),
                        "failure": classify_failure(
                            error, kind="render_studio"),
                    }
            finally:
                self.gate.release(self.name, world_id)
                _hand_back_memory(True)

        threading.Thread(target=run, daemon=True).start()


RENDER_REGISTRY = RenderJobRegistry()
