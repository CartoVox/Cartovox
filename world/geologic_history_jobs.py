"""Deep Time background jobs; only fully saved histories are published."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import os
import shutil
import threading
import time
from typing import Any
import uuid

from .geologic_history import GeologicCycle, save_history
from .jobs import GenerationCancelled, JobLaunch, LIGHT_MEMORY, REGISTRY, checkpoint_path
from .manifest import atomic_write_json, read_json
from .windows_safe import process_alive, rename_path
from .ui_text import Text

KIND = "geologic_history"
JOBS_DIRNAME = ".geologic-history-jobs"
HEARTBEAT_FILENAME = "heartbeat"
#: A running cycle touches its heartbeat this often, from a thread of its
#: own, so a long silent step still beats.
HEARTBEAT_SECONDS = 2.0
#: A run another server owns whose heartbeat is older than this has
#: stopped, whatever process now holds its old PID.
STALE_AFTER_SECONDS = 20.0
#: How long a finished run's request and checkpoint stay for a page that
#: reconnects to hear how it ended.
FINISHED_RETENTION_SECONDS = 24 * 3600.0
#: This server process. A PID can be reused by any later process, and a
#: process of another user answers PermissionError, so the PID alone never
#: proves a run is still going.
SERVER_TOKEN = uuid.uuid4().hex
_UNAVAILABLE_STEP = Text("Saved geological job unavailable")
#: Launching and reading an unregistered run do not interleave: a run
#: between making its folder and joining the registry is not a dead one.
_LOCK = threading.RLock()


def job_dir(worlds_root: str, history_id: str) -> str:
    from studio_routes.geologic_history import history_dir
    history_dir(worlds_root, history_id)  # shared opaque-ID validation
    return os.path.join(worlds_root, JOBS_DIRNAME, history_id)


@dataclass(frozen=True)
class HistorySpec:
    history_id: str
    worlds_root: str
    cfg: Any
    initial_mask: Any = None
    plate_mask: Any = None
    initial_bytes: bytes | None = None
    plate_bytes: bytes | None = None
    selected_age_myr: float | None = None
    tectonic_tempo: str = "measured"
    source_history_id: str | None = None
    extra_myr: float = 100.0
    # Age my world: the built world the first era is read from (read only),
    # and what the history records of it (world/geologic_from_world.py).
    source_world_dir: str | None = None
    aged_from: Mapping[str, Any] | None = None


def _beat(directory: str) -> None:
    path = os.path.join(directory, HEARTBEAT_FILENAME)
    try:
        with open(path, "a", encoding="utf-8"):
            pass
        os.utime(path, None)
    except OSError:
        pass


def _heartbeat(directory: str, stop: threading.Event) -> None:
    while not stop.wait(HEARTBEAT_SECONDS):
        _beat(directory)


def run_history(handle, spec: HistorySpec) -> None:
    from studio_routes.geologic_history import history_dir
    directory = job_dir(spec.worlds_root, spec.history_id)
    staging = os.path.join(directory, "output")
    final = history_dir(spec.worlds_root, spec.history_id)
    stop = threading.Event()
    threading.Thread(target=_heartbeat, args=(directory, stop), daemon=True).start()
    try:
        handle.cancel()
        os.makedirs(staging, exist_ok=False)
        for name, raw in (("initial_continent.png", spec.initial_bytes),
                          ("initial_plates.png", spec.plate_bytes)):
            if raw is not None:
                with open(os.path.join(staging, name), "wb") as stream:
                    stream.write(raw)
        handle.progress(0.01, Text("Preparing the geological cycle"))
        progress = lambda fraction, label: handle.progress(.05 + .65 * fraction, label)
        source = None
        if spec.source_history_id:
            from .geologic_checkpoint import continue_checkpoint
            source = history_dir(spec.worlds_root, spec.source_history_id)
            cycle, history = continue_checkpoint(source, spec.extra_myr,
                cancel_callback=handle.cancel, progress_callback=progress)
            for name in ("initial_continent.png", "initial_plates.png"):
                original = os.path.join(source, name)
                if os.path.isfile(original):
                    shutil.copyfile(original, os.path.join(staging, name))
        elif spec.source_world_dir:
            from .geologic_from_world import after_run, drawing_pngs, seed_cycle
            cycle, fidelity = seed_cycle(spec.source_world_dir, spec.cfg)
            for name, raw in zip(("initial_continent.png", "initial_plates.png"), drawing_pngs(cycle)):
                with open(os.path.join(staging, name), "wb") as stream:
                    stream.write(raw)
            history = cycle.run(cancel_callback=handle.cancel, progress_callback=progress)
            fidelity = after_run(history, fidelity)
        else:
            cycle = GeologicCycle(spec.cfg, spec.initial_mask, spec.plate_mask)
            history = cycle.run(cancel_callback=handle.cancel, progress_callback=progress)
        handle.cancel()
        handle.progress(.70, Text("Saving geological eras and timeline"))
        manifest = save_history(history, staging, selected_age_myr=spec.selected_age_myr,
            render_frames=True, cancel_callback=handle.cancel,
            progress_callback=lambda fraction, label: handle.progress(.70 + .25 * fraction, label))
        from .geologic_checkpoint import save_checkpoint
        manifest["continuation"] = save_checkpoint(cycle, history, staging)
        if spec.source_world_dir:
            manifest["aged_from"] = {**dict(spec.aged_from or {}), "fidelity": fidelity}
        if source:
            # A continued aged world is still that world's future.
            aged = (read_json(os.path.join(source, "history.json"), {}) or {}).get("aged_from")
            if isinstance(aged, Mapping):
                manifest["aged_from"] = dict(aged)
            manifest["continued_from"] = {
                "history_id": spec.source_history_id,
                "terminal_age_myr": history.config.duration_myr - spec.extra_myr,
                "extra_myr": spec.extra_myr,
                "forcing_duration_myr": cycle.cfg.duration_myr}
        atomic_write_json(os.path.join(staging, "history.json"), manifest)
        handle.cancel()
        # This new directory is published as one commit; existing completed
        # histories are never overwritten, even if an ID was supplied badly.
        if os.path.exists(final):
            raise FileExistsError("A completed history already uses this identity")
        # Accepting cancellation and entering the tiny publication commit
        # share the job lock; no accepted stop is lost between these states.
        with handle.lock:
            job = handle.job()
            if job and job.get("cancel_requested"):
                raise GenerationCancelled("Cancelled by the author")
            if job:
                job["cancellable"] = False
                job["logs"].append("[commit] Publishing the completed geological history")
        os.makedirs(os.path.dirname(final), exist_ok=True)
        rename_path(staging, final)
        handle.complete(Text("Geological history completed"), outputs={
            "history_id": spec.history_id, "history_url": f"/api/geologic-history/{spec.history_id}",
            "snapshot_count": len(manifest["snapshots"]), "foundation_ready": True})
    except GenerationCancelled as exc:
        shutil.rmtree(staging, ignore_errors=True)
        handle.cancelled(exc, Text("Geological history cancelled"), "[cancelled] Incomplete geological outputs removed.")
    except Exception as exc:
        shutil.rmtree(staging, ignore_errors=True)
        handle.fail(exc, Text("Geological history failed: {error}", error=str(exc)))
    finally:
        stop.set()


def launch_history(spec: HistorySpec):
    with _LOCK:
        sweep_jobs(spec.worlds_root)
        return _launch(spec)


def _launch(spec: HistorySpec):
    directory = job_dir(spec.worlds_root, spec.history_id)
    os.makedirs(directory, exist_ok=False)
    atomic_write_json(os.path.join(directory, "request.json"), {
        "history_id": spec.history_id, "kind": KIND, "owner_pid": os.getpid(),
        "owner_token": SERVER_TOKEN, "created_at": time.time(), "config": vars(spec.cfg),
        "controls": {"tectonic_tempo": spec.tectonic_tempo},
        "continued_from": spec.source_history_id,
        **({"aged_from": dict(spec.aged_from)} if spec.aged_from else {})})
    _beat(directory)
    body, status = REGISTRY.launch(JobLaunch(
        world_id=spec.history_id, seed=spec.cfg.seed, preset="Deep Time",
        first_line="[deep-time] Geological cycle queued", first_step=Text("Preparing the geological cycle"),
        runner=lambda handle: run_history(handle, spec), kind=KIND, cancellable=True,
        # Beside a world build, never queued behind one or in front of one.
        memory_class=LIGHT_MEMORY, world_dir=directory, started_response={"history_id": spec.history_id,
            "job_id": spec.history_id, "job_url": f"/api/geologic-history/{spec.history_id}/job",
            "cancel_url": f"/api/geologic-history/{spec.history_id}/cancel"}))
    if status >= 400:
        shutil.rmtree(directory, ignore_errors=True)
    return body, 202 if status < 400 else status


def _registered(worlds_root, history_id):
    directory = job_dir(worlds_root, history_id)
    with REGISTRY.lock:
        checkpoint = REGISTRY._checkpoints.get(history_id)
        job = REGISTRY.jobs.get(history_id)
        return bool(job and job.get("kind") == KIND and checkpoint
                    and os.path.realpath(checkpoint.world_dir or "") == os.path.realpath(directory))


def _owner_running(directory: str, request: Mapping[str, Any], pid: int) -> bool:
    """Whether the server that started an unregistered run is still running it.

    This server, by token or by PID, is not: it would have it registered.
    Another server is while the run's heartbeat is fresh. Where the OS says
    the PID is gone, that settles it sooner.
    """
    if request.get("owner_token") == SERVER_TOKEN or pid == os.getpid():
        return False
    try:
        if not process_alive(pid):
            return False
    except OSError:
        pass
    try:
        beat = os.path.getmtime(os.path.join(directory, HEARTBEAT_FILENAME))
    except OSError:
        return False
    return time.time() - beat < STALE_AFTER_SECONDS


def sweep_jobs(worlds_root: str) -> None:
    """Clear what interrupted and finished runs left in the jobs folder.

    Reading a run settles one whose server stopped (its staging goes and it
    reads failed). A finished run's folder goes once a day has passed.
    Runs of a live server and runs whose evidence is unreadable are kept.
    """
    root = os.path.join(worlds_root, JOBS_DIRNAME)
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return
    with _LOCK:
        for name in names:
            try:
                directory = job_dir(worlds_root, name)
                if _registered(worlds_root, name):
                    continue
                status = history_job_status(worlds_root, name)
            except (ValueError, OSError):
                continue
            if (status.get("status") not in ("completed", "failed", "cancelled")
                    or status.get("current_step") == _UNAVAILABLE_STEP):
                continue
            # A stopped run's staging is never published.
            shutil.rmtree(os.path.join(directory, "output"), ignore_errors=True)
            try:
                ended = max(os.path.getmtime(os.path.join(directory, entry))
                            for entry in os.listdir(directory))
            except (OSError, ValueError):
                continue
            if time.time() - ended > FINISHED_RETENTION_SECONDS:
                shutil.rmtree(directory, ignore_errors=True)


def history_job_status(worlds_root: str, history_id: str) -> dict:
    with _LOCK:
        return _job_status(worlds_root, history_id)


def _job_status(worlds_root: str, history_id: str) -> dict:
    directory = job_dir(worlds_root, history_id)
    def unavailable(evidence):
        # Unreadable ownership or publication evidence is not permission to
        # remove files. Make reconnect terminal while preserving all outputs.
        return {"status": "failed", "progress": 0, "cancellable": False,
                "history_id": history_id, "current_step": _UNAVAILABLE_STEP,
                "error": f"{evidence} is unreadable or unavailable. Outputs were preserved; start a new cycle."}

    if _registered(worlds_root, history_id):
        result = REGISTRY.status_snapshot(history_id, "", 0)
        if result.get("status") == "completed":
            from studio_routes.geologic_history import history_dir, valid_history_manifest
            manifest = read_json(os.path.join(history_dir(worlds_root, history_id), "history.json"))
            if not valid_history_manifest(manifest):
                return unavailable("Completed geological history")
        request = read_json(os.path.join(directory, "request.json"), {}) or {}
        if isinstance(request, dict) and isinstance(request.get("config"), dict):
            result["config"] = request["config"]
            if isinstance(request.get("controls"), dict):
                result["controls"] = request["controls"]
        return result
    request_path = os.path.join(directory, "request.json")
    request = read_json(request_path)
    if request is None and not os.path.exists(request_path):
        return {"status": "missing", "error": "Geological job not found"}
    if not isinstance(request, Mapping):
        return unavailable("Saved geological request")
    if request.get("kind") != KIND or request.get("history_id") != history_id:
        return unavailable("Saved geological request identity")
    saved_path = checkpoint_path(directory)
    saved = read_json(saved_path, {}) if not os.path.exists(saved_path) else read_json(saved_path)
    if not isinstance(saved, Mapping):
        return unavailable("Saved geological checkpoint")
    from studio_routes.geologic_history import history_dir, valid_history_manifest
    final = history_dir(worlds_root, history_id)
    manifest_path = os.path.join(final, "history.json")
    manifest = read_json(manifest_path)
    if os.path.exists(manifest_path):
        if not valid_history_manifest(manifest):
            return unavailable("Completed geological manifest")
        return {"status": "completed", "progress": 100, "cancellable": False, "history_id": history_id,
                "current_step": Text("Geological history completed"), "outputs": {"foundation_ready": True}}
    status = saved.get("status")
    if status == "completed":
        return unavailable("Completed geological history")
    if status not in ("running", "queued", "failed", "cancelled", None):
        return unavailable("Saved geological checkpoint status")
    if status in ("running", "queued", None):
        pid = request.get("owner_pid")
        if type(pid) is not int or pid <= 0:
            return unavailable("Saved geological job owner")
        if _owner_running(directory, request, pid):
            return {"status": status or "running", "cancellable": False, "history_id": history_id,
                    "current_step": Text("Run belongs to another local server"), "progress": saved.get("progress", 0)}
        shutil.rmtree(os.path.join(directory, "output"), ignore_errors=True)
        saved.update(status="failed", error="The local server stopped before this history completed. Start a new cycle.")
        atomic_write_json(checkpoint_path(directory), saved)
    return {"status": saved.get("status", "failed"), "progress": saved.get("progress", 0),
            "current_step": saved.get("stage") or "Interrupted geological run",
            "error": saved.get("error"), "cancellable": False, "history_id": history_id}


def cancel_history(worlds_root: str, history_id: str):
    if not _registered(worlds_root, history_id):
        return {"error": "No cancellable geological job belongs to this server"}, 409
    result, status = REGISTRY.request_cancel(history_id)
    if status == 409:
        # Past the commit point the registry's own words are about edit
        # rebuilds; say what is happening to this cycle instead.
        return {"error": ("The cycle has finished and is being saved, so it can "
                          "no longer be cancelled.")}, 409
    return result, status
