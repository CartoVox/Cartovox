"""Deep Time background jobs; only fully saved histories are published."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import os
import shutil
import time
from typing import Any

from .geologic_history import GeologicCycle, save_history
from .jobs import Checkpoint, GenerationCancelled, JobLaunch, REGISTRY, checkpoint_path
from .manifest import atomic_write_json, read_json

KIND = "geologic_history"
JOBS_DIRNAME = ".geologic-history-jobs"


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


def run_history(handle, spec: HistorySpec) -> None:
    from studio_routes.geologic_history import history_dir
    directory = job_dir(spec.worlds_root, spec.history_id)
    staging = os.path.join(directory, "output")
    final = history_dir(spec.worlds_root, spec.history_id)
    try:
        handle.cancel()
        os.makedirs(staging, exist_ok=False)
        for name, raw in (("initial_continent.png", spec.initial_bytes),
                          ("initial_plates.png", spec.plate_bytes)):
            if raw is not None:
                with open(os.path.join(staging, name), "wb") as stream:
                    stream.write(raw)
        handle.progress(0.01, "Preparing the geological cycle")
        cycle = GeologicCycle(spec.cfg, spec.initial_mask, spec.plate_mask)
        history = cycle.run(cancel_callback=handle.cancel,
            progress_callback=lambda fraction, label: handle.progress(.05 + .65 * fraction, label))
        handle.cancel()
        handle.progress(.70, "Saving geological eras and timeline")
        manifest = save_history(history, staging, selected_age_myr=spec.selected_age_myr,
            render_frames=True, cancel_callback=handle.cancel,
            progress_callback=lambda fraction, label: handle.progress(.70 + .25 * fraction, label))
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
        os.rename(staging, final)
        handle.complete("Geological history completed", outputs={
            "history_id": spec.history_id, "history_url": f"/api/geologic-history/{spec.history_id}",
            "snapshot_count": len(manifest["snapshots"]), "foundation_ready": True})
    except GenerationCancelled as exc:
        shutil.rmtree(staging, ignore_errors=True)
        handle.cancelled(exc, "Geological history cancelled", "[cancelled] Incomplete geological outputs removed.")
    except Exception as exc:
        shutil.rmtree(staging, ignore_errors=True)
        handle.fail(exc, f"Geological history failed: {exc}")


def launch_history(spec: HistorySpec):
    directory = job_dir(spec.worlds_root, spec.history_id)
    os.makedirs(directory, exist_ok=False)
    atomic_write_json(os.path.join(directory, "request.json"), {
        "history_id": spec.history_id, "kind": KIND, "owner_pid": os.getpid(),
        "created_at": time.time(), "config": vars(spec.cfg),
        "controls": {"tectonic_tempo": spec.tectonic_tempo}})
    body, status = REGISTRY.launch(JobLaunch(
        world_id=spec.history_id, seed=spec.cfg.seed, preset="Deep Time",
        first_line="[deep-time] Geological cycle queued", first_step="Preparing the geological cycle",
        runner=lambda handle: run_history(handle, spec), kind=KIND, cancellable=True,
        world_dir=directory, started_response={"history_id": spec.history_id,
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


def history_job_status(worlds_root: str, history_id: str) -> dict:
    directory = job_dir(worlds_root, history_id)
    def unavailable(evidence):
        # Unreadable ownership or publication evidence is not permission to
        # remove files. Make reconnect terminal while preserving all outputs.
        return {"status": "failed", "progress": 0, "cancellable": False,
                "history_id": history_id, "current_step": "Saved geological job unavailable",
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
                "current_step": "Geological history completed", "outputs": {"foundation_ready": True}}
    status = saved.get("status")
    if status == "completed":
        return unavailable("Completed geological history")
    if status not in ("running", "queued", "failed", "cancelled", None):
        return unavailable("Saved geological checkpoint status")
    if status in ("running", "queued", None):
        pid = request.get("owner_pid")
        if type(pid) is not int or pid <= 0:
            return unavailable("Saved geological job owner")
        if pid != os.getpid():
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                pass
            except PermissionError:
                return {"status": "running", "cancellable": False, "current_step": "Run belongs to another local server"}
            else:
                return {"status": status or "running", "cancellable": False,
                        "current_step": "Run belongs to another local server", "progress": saved.get("progress", 0)}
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
    snapshot = REGISTRY.status_snapshot(history_id, "", 0)
    if status == 200 and snapshot.get("status") == "cancelled":
        # The shared registry drops a queued worker without invoking its
        # runner; persist that terminal state here for restart/reconnect.
        Checkpoint(history_id, KIND, job_dir(worlds_root, history_id)).write(snapshot, force=True)
    return result, status
