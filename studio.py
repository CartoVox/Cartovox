#!/usr/bin/env python3
"""
Atlas Studio — Local Worldbuilding Workspace Server

Launches a local interactive web server for visual seed shopping, 
3D planet globe inspection, 2D deep-zoom cartography, and world management.

Usage:
    python3 studio.py
    python3 studio.py --port 8080
"""

import argparse
import base64
import binascii
import dataclasses
import hashlib
import hmac
import html
import io
import json
import math
import mimetypes
import os
import re
import secrets
import socketserver
import tempfile
import threading
import time
import traceback
import urllib.parse
import uuid
import zipfile
from http.server import HTTPServer, BaseHTTPRequestHandler
from typing import Dict, Any

from PIL import Image

from world.config import CONFIG, config_schema, apply_dict_overrides
from world.presets import list_presets, get_preset_config
from world.preview import generate_preview, scan_batch
from world.brief import compile_brief, list_starter_briefs, normalize_brief
from world.search import search_candidates, controlled_variations
from world.metrics import evaluate_brief_contract, story_affordances
from world.manager import (list_worlds, get_world, register_world,
                           update_world, delete_world, create_world_identity,
                           rebuild_index, invalidate_search_index,
                           migrate_legacy_world, worlds_dir)
from world.manifest import (ensure_manifest, json_safe, load_manifest, read_json,
                            record_revision, restore_revision_files,
                            atomic_write_json, update_manifest)
from world.geologic_history import (
    CycleConfig, GeologicCycle, load_initial_mask, save_history,
    select_saved_foundation, ensure_saved_history_frame,
    render_initial_continent_preview, with_tectonic_tempo)
from world.cell_inspector import inspect_world_cell
from world.map_catalog import build_map_catalog
from world.generation_quality import enforce_studio_quality
from world.paths import resource_root, resource_path
from generate import build_world


BASE_DIR = str(resource_root())
WEB_DIR = str(resource_path("web"))
def _histories_dir() -> str:
    """Resolved per call, like every other Atlas data path."""
    return os.path.join(worlds_dir(), ".geologic-history")


def _config_migration_note(world_dir: str) -> dict:
    """What re-simulating this world would have to fill in from defaults.

    Old configs have always loaded; the fields Atlas has gained since were
    filled silently. Reporting it here means an author sees the difference
    before asking for a re-simulation, not only afterwards in the run log.

    Takes an already-resolved directory: a world id must reach the library
    root through _resolve_world_dir, never through a bare join.
    """
    from world.config import describe_config_migration, load_saved_config
    try:
        saved = read_json(os.path.join(world_dir, "world_config.json"), {})
    except OSError:
        return {"is_current": True}
    if not isinstance(saved, dict) or not saved:
        return {"is_current": True, "no_saved_config": True}
    _cfg, report = load_saved_config(saved)
    report["summary"] = describe_config_migration(report)
    return report
SESSION_HEADER = "X-Atlas-Session"
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
# Python supplements its built-in MIME table from the Windows registry. A
# machine-level .js association can therefore make the same frozen build serve
# scripts as text/plain. WebView2 correctly refuses that response because Atlas
# also sends X-Content-Type-Options: nosniff, leaving every dashboard control
# without its JavaScript handler. These are application assets, so their types
# must be deterministic rather than inherited from the host machine.
STATIC_CONTENT_TYPES = {
    ".css": "text/css; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".svg": "image/svg+xml",
    ".ttf": "font/ttf",
    ".webmanifest": "application/manifest+json; charset=utf-8",
}
# A style key is interpolated into a filename, so bound it to the shape the
# renderers actually produce rather than trusting the request path.
STYLE_KEY_RE = re.compile(r"^[a-z0-9_]{1,32}$")
# Every JSON request body except the .atlas upload, which streams to disk.
MAX_JSON_BODY_BYTES = 36 * 1024 * 1024
CLIENT_DISCONNECTS = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)

# In-memory generation jobs tracker
JOBS: Dict[str, Dict[str, Any]] = {}
JOBS_LOCK = threading.Lock()


def _reconcile_interrupted_generations(world_id=None):
    """Turn persisted orphan jobs into honest, removable library entries.

    Generation workers live only in this process.  If the app is force-closed,
    the project manifest can survive with ``project_status=generating`` even
    though no worker can ever finish it.  Reinstallation does not normally
    remove the user's data directory, so that stale status used to survive a
    reinstall and kept the Library's delete action disabled forever.

    A live worker always owns a JOBS entry before it creates its manifest.  A
    generating manifest without such an entry is therefore an interrupted
    run.  The one exception is the tiny commit window where the first revision
    was already written but the final status was not; preserve that completed
    work instead of demoting it.
    """
    with JOBS_LOCK:
        live_world_ids = {
            key for key, job in JOBS.items()
            if job.get("status") == "running"
        }

    root = os.path.realpath(worlds_dir())
    try:
        names = ([str(world_id)] if world_id is not None
                 else sorted(os.listdir(root)))
    except OSError:
        return []

    reconciled = []
    for candidate_id in names:
        candidate_dir = os.path.realpath(os.path.join(root, candidate_id))
        if (os.path.dirname(candidate_dir) != root
                or not os.path.isdir(candidate_dir)
                or candidate_id in live_world_ids):
            continue
        manifest = load_manifest(candidate_dir) or {}
        if manifest.get("project_status") != "generating":
            continue
        next_status = ("completed" if manifest.get("active_revision")
                       else "interrupted")
        update_manifest(candidate_dir, {"project_status": next_status})
        reconciled.append({"world_id": candidate_id, "status": next_status})
    return reconciled


def static_content_type(file_path: str) -> str:
    """Return a stable MIME type for executable and text web assets.

    Binary map and download formats still use Python's platform table. The
    browser-facing shell formats are fixed here so Windows file associations
    cannot decide whether WebView2 is allowed to execute the dashboard.
    """
    suffix = os.path.splitext(file_path)[1].lower()
    if suffix in STATIC_CONTENT_TYPES:
        return STATIC_CONTENT_TYPES[suffix]
    mime_type, _ = mimetypes.guess_type(file_path)
    return mime_type or "application/octet-stream"

# Renders get their own registry rather than sharing the generation one. A
# render only ever writes into the world's ``renders/`` folder, so it is not
# work that makes closing the app unsafe, and it must not make the studio
# report "generation in progress" for a world that is merely being drawn.
RENDER_JOBS: Dict[str, Dict[str, Any]] = {}
RENDER_JOBS_LOCK = threading.Lock()


def _retire_finished_jobs(keep: int = 12) -> None:
    """Drop the oldest finished jobs, keeping the log the studio still polls.

    Every job held its whole transcript for the life of the process, and the
    desktop shell is meant to stay open for days. Running jobs are never
    touched, and the most recent finished ones stay so a client that reconnects
    can still read how the last run ended.

    Callers must already hold JOBS_LOCK.
    """
    finished = [(job.get("started_at") or 0.0, world_id)
                for world_id, job in JOBS.items()
                if job.get("status") != "running"]
    if len(finished) <= keep:
        return
    finished.sort()
    for _started, world_id in finished[:len(finished) - keep]:
        JOBS.pop(world_id, None)


def _job_card(world_id, job):
    """One job as the progress dock needs it — never its transcript.

    The dock is drawn from this on every workspace and after every reload, so
    it carries what it takes to say *what* is running and *how far in*, and
    stops short of the logs, which are the detail view's job and are large.
    """
    return {
        "world_id": world_id,
        "status": job.get("status"),
        "current_step": job.get("current_step"),
        "progress": job.get("progress"),
        "cancellable": bool(job.get("cancellable")),
        "atlas_phase": bool(job.get("atlas_phase")),
        "seed": job.get("seed"),
        "preset": job.get("preset"),
        "elapsed": job.get("elapsed"),
        "eta": job.get("eta"),
        "started_at": job.get("started_at"),
        "error": job.get("error") or "",
    }


def active_jobs_snapshot():
    """Return a small, immutable view of work unsafe to interrupt on app close.

    The desktop shell reads this to decide whether closing is safe, so the
    original four keys stay exactly where they were; the rest are additions the
    progress dock needs.
    """
    with JOBS_LOCK:
        return [_job_card(world_id, job)
                for world_id, job in JOBS.items()
                if job.get("status") == "running"]


def generation_in_progress():
    """The running generation, if there is one, as ``(world_id, job)``.

    One full simulation at a time: two of them compete for memory and CPU and
    make an already-long build unpredictable. The client has its own guard, but
    that guard is a variable a page reload resets — which is exactly the moment
    an author has most reason to believe nothing is running — so the rule is
    kept here too.

    Callers must already hold JOBS_LOCK.
    """
    for world_id, job in JOBS.items():
        if job.get("status") == "running":
            return world_id, job
    return None


def generation_jobs_snapshot():
    """Running jobs, and the ones that finished recently enough to still report.

    A build can outlive the page that started it — that is the entire point of
    UX4 — so a client coming back has two questions, not one: is something
    running, and did the thing I started finish while I was away? Finished jobs
    are already retained (``_retire_finished_jobs`` keeps the last twelve), so
    answering the second costs nothing.
    """
    with JOBS_LOCK:
        running, finished = [], []
        for world_id, job in JOBS.items():
            card = _job_card(world_id, job)
            (running if job.get("status") == "running" else finished).append(card)
    finished.sort(key=lambda row: row.get("started_at") or 0.0, reverse=True)
    return {
        "running": running,
        "finished": finished,
        "busy": bool(running),
        "note": "One full simulation at a time. Everything else in Atlas stays "
                "usable while it runs, and navigating away will not stop it.",
    }


def _query_flag(query, name: str, default: bool = False) -> bool:
    """One reading of a boolean query parameter, for every endpoint.

    This existed twice with two different spellings — ``== "true"`` on the
    creation checklist and ``== "1"`` on the search index — so `?quick=1`
    silently meant *not* quick and returned a confidently wrong preflight with
    a 200. A caller that spells a flag the other way now gets what it asked
    for rather than the opposite, and an unrecognised value falls back to the
    endpoint's own default instead of quietly reading as false.
    """
    values = query.get(name) or []
    if not values:
        return default
    raw = str(values[0]).strip().lower()
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    # An empty `?quick=` is the flag named with no argument, which every other
    # CLI in this project reads as "on". Anything else is not a boolean at all.
    return True if raw == "" else default


DYNAMIC_MAP_OVERLAY_KEYS = (
    "rivers", "lakes", "graticule", "labels", "spread", "wild_crops",
    "cradles", "arid_support",
)


def _dynamic_map_options(query, control_spec: dict) -> dict:
    """Read the shared filters used by original and high-density map routes."""
    include_values = query.get("include")
    selected = None
    if include_values is not None:
        raw = include_values[0]
        selected = [] if raw == "_none" else [
            value for value in raw.split(",") if value
        ]
    overlay_defaults = {
        row["key"]: row.get("default", True)
        for row in control_spec.get("overlays", [])
    }
    options = {
        "selected_keys": selected,
        "variant": (query.get("variant") or [None])[0],
    }
    options.update({
        key: _query_flag(query, key, bool(overlay_defaults.get(key, False)))
        for key in DYNAMIC_MAP_OVERLAY_KEYS
    })
    return options


def _saved_world_seed(world_dir: str):
    """The seed a saved world was built with, or None if it cannot be known.

    The manifest is authoritative, and `world_config.json` answers for a world
    that has not been adopted yet — the same fallback `world.manager` uses to
    list one. This used to fall back to the shipped default seed whenever the
    manifest could not answer, for a world whose real seed was sitting on disk
    all along. Re-deriving an existing world under a different seed is exactly
    the silent change of geography Atlas promises not to make, so a caller
    that cannot establish the seed is expected to refuse rather than guess.
    """
    manifest = load_manifest(world_dir) or {}
    seed = manifest.get("seed")
    if seed is None:
        from world.manager import _saved_seed
        seed = _saved_seed(world_dir)
    try:
        return None if seed is None else int(seed)
    except (TypeError, ValueError):
        return None


def _atlas_source_missing_response(world_dir: str):
    """The precondition both later-plate routes share, checked before starting.

    Both used to answer `200 started` and then fail the job on this, so the
    client was told a rebuild had begun for something that could never work.
    """
    if os.path.isfile(os.path.join(world_dir, "atlas_source.json")):
        return None
    return {
        "error": ("This world predates deferred-atlas sources; re-simulate it "
                  "once to enable later plate rendering"),
        "reason": "no_atlas_source",
    }


def _studio_grid(cfg, quick: bool):
    """The grid a committed Studio run would actually use.

    A build time is mostly a function of how many cells there are, so the
    runtime estimate compares against builds of the same grid. Studio floors
    every committed run at one of two sizes, which is also what keeps the
    project's own 180x90 test fixtures out of an author's estimate.
    """
    resolved, _ = enforce_studio_quality(cfg, quick=quick)
    return int(resolved.width), int(resolved.height)


def _history_dir(history_id: str) -> str:
    """Resolve an opaque history id without permitting path traversal."""
    clean = str(history_id or "")
    if not clean.startswith("history_") or not clean.replace("_", "").isalnum():
        raise ValueError("invalid geological history id")
    return os.path.join(_histories_dir(), clean)


def _history_response(history_id: str, manifest: Dict[str, Any]):
    """Add local HTTP frame URLs to a durable history manifest."""
    public = dict(manifest)
    public["id"] = history_id
    public["snapshots"] = []
    for snapshot in manifest.get("snapshots") or []:
        row = dict(snapshot)
        if row.get("frame"):
            filename = os.path.basename(str(row["frame"]))
            row["frame_url"] = (
                f"/api/geologic-history/{urllib.parse.quote(history_id)}/frame/"
                f"{urllib.parse.quote(filename)}")
        public["snapshots"].append(row)
    return public


def _list_geologic_histories():
    if not os.path.isdir(_histories_dir()):
        return []
    rows = []
    for history_id in sorted(os.listdir(_histories_dir()), reverse=True):
        try:
            history_dir = _history_dir(history_id)
        except ValueError:
            continue
        manifest = read_json(os.path.join(history_dir, "history.json"), {})
        if manifest.get("kind") != "geologic-cycle-history":
            continue
        config = manifest.get("config") or {}
        selected = manifest.get("selected_foundation") or {}
        rows.append({
            "id": history_id,
            "seed": config.get("seed"),
            "duration_myr": config.get("duration_myr"),
            "snapshot_count": len(manifest.get("snapshots") or []),
            "selected_age_myr": selected.get("selected_age_myr"),
            "modified_at": os.path.getmtime(
                os.path.join(history_dir, "history.json")),
        })
    return sorted(rows, key=lambda row: row["modified_at"], reverse=True)


class GenerationCancelled(RuntimeError):
    """Raised cooperatively at the next reported pipeline boundary."""


def _pct(fraction):
    """A fraction as a percentage, or None if it was never measured."""
    return None if fraction is None else round(float(fraction) * 100.0, 1)


def _new_job(world_id, seed, preset, first_line, first_step, *, cancellable=False):
    return {
        "status": "running",
        "world_id": world_id,
        "seed": seed,
        "preset": preset,
        "logs": [first_line],
        "progress": 0.0,
        "current_step": first_step,
        "started_at": time.time(),
        "elapsed": 0.0,
        "eta": None,
        "cancellable": bool(cancellable),
        "atlas_phase": False,
        "atlas_completed": 0,
        "atlas_total": 0,
        "atlas_plate_times": [],
        "skip_remaining_atlas": False,
    }


def _job_reporters(world_id):
    """
    The log sink and the progress sink for one job.

    These are deliberately separate. Logs are the transcript; progress is the
    pipeline telling us where it is. Inferring the second from the first is
    what used to leave the bar parked at 90% for ten minutes.
    """

    def log_cb(line):
        with JOBS_LOCK:
            job = JOBS.get(world_id)
            if job is not None:
                if job.get("cancellable") and job.get("cancel_requested"):
                    raise GenerationCancelled("Cancelled by the author")
                job["logs"].append(line)
                job["elapsed"] = time.time() - job["started_at"]

    def progress_cb(fraction, label):
        with JOBS_LOCK:
            job = JOBS.get(world_id)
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
            plate = re.search(r"(?<!completed )plate (\d+) of (\d+)", label)
            completed_plate = re.search(r"completed plate (\d+) of (\d+)", label)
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
            elif job.get("atlas_phase"):
                job["atlas_phase"] = False
            # Straight-line extrapolation on the weighted fraction. It is only
            # honest once there is enough of the run behind it to divide by.
            if job.get("atlas_phase") and job.get("atlas_plate_times"):
                samples = job["atlas_plate_times"][-4:]
                average = sum(samples) / len(samples)
                remaining = max(0, int(job.get("atlas_total", 0))
                                - int(job.get("atlas_completed", 0)))
                # The dossier/lore/style tail is small beside plate rendering,
                # but include a measured allowance rather than declaring the
                # run done when the last plate finishes.
                job["eta"] = round(average * remaining + max(20.0, elapsed * 0.06))
            elif job["progress"] >= 3.0 and elapsed > 5.0:
                total = elapsed / (job["progress"] / 100.0)
                job["eta"] = round(max(0.0, total - elapsed))
            else:
                job["eta"] = None

    def cancel_cb():
        # This intentionally has its own small lock acquisition. Long-running
        # numerical phases can invoke it without first writing a log line or
        # progress update, making Cancel responsive inside tectonics rather
        # than only after tectonics has finished.
        with JOBS_LOCK:
            job = JOBS.get(world_id)
            if (job is not None and job.get("cancellable")
                    and job.get("cancel_requested")):
                raise GenerationCancelled("Cancelled by the author")

    return log_cb, progress_cb, cancel_cb


class StudioHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        # Suppress noisy standard HTTP access logs
        pass

    def _send_json(self, data: Any, status: int = 200, *,
                   body_etag: bool = False,
                   cache_control: str | None = "no-store"):
        # json.dumps emits the bare tokens NaN and Infinity by default. They
        # are not valid JSON and JSON.parse throws on them, so one stray
        # non-finite float would make the whole response unreadable rather
        # than degrading a single field. Replace them with null instead.
        body = json.dumps(json_safe(data), allow_nan=False).encode("utf-8")
        response_options = {
            "status": status,
            "cache_control": cache_control,
        }
        if body_etag:
            response_options["etag"] = self._body_etag(body)
        return self._send_bytes(
            body, "application/json; charset=utf-8",
            # The browser must never reopen a world from a cached manifest
            # after the local Atlas process has stopped.  Cached project JSON
            # was the source of a convincing but false "maps unavailable"
            # state: the dashboard survived while every live map request died.
            **response_options)

    @staticmethod
    def _body_etag(body: bytes) -> str:
        """A validator for a response, derived from the bytes it sends.

        Content-derived rather than parameter-derived on purpose: it is
        automatically right when the world is re-simulated or sculpted, where
        a stamp built from the query string would happily serve a stale map.
        """
        return '"' + hashlib.sha256(body).hexdigest()[:32] + '"'

    def _send_bytes(self, body: bytes, content_type: str,
                    status: int = 200, *, cache_control: str | None = "no-cache",
                    extra_headers: Dict[str, str] | None = None,
                    etag: str | None = None):
        """Send a complete response without logging routine browser aborts.

        `etag` makes a repeat request cheap. The dashboard loads a map twice
        on purpose -- once into a detached Image so the swap does not flash,
        then onto the visible element -- and without a validator the browser
        has nothing to revalidate against, so the second load re-rendered and
        re-transferred the whole PNG.
        """
        if etag:
            supplied = str(getattr(self, "headers", {}).get(
                "If-None-Match", ""))
            candidates = {item.strip() for item in supplied.split(",")}
            if etag in candidates or "*" in candidates:
                try:
                    self.send_response(304)
                    self.send_header("ETag", etag)
                    if cache_control:
                        self.send_header("Cache-Control", cache_control)
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers()
                    return True
                except CLIENT_DISCONNECTS:
                    return False
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            if cache_control:
                self.send_header("Cache-Control", cache_control)
            self.send_header("X-Content-Type-Options", "nosniff")
            if etag:
                self.send_header("ETag", etag)
            for key, value in (extra_headers or {}).items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body)
            return True
        except CLIENT_DISCONNECTS:
            return False

    def _request_origin(self, value: str) -> tuple[str, int] | None:
        """Return a validated loopback host/port pair from Host or Origin."""
        try:
            parsed = urllib.parse.urlsplit(
                value if "://" in value else f"//{value}"
            )
            hostname = (parsed.hostname or "").lower()
            port = parsed.port
        except ValueError:
            return None
        if hostname not in LOOPBACK_HOSTS or port is None:
            return None
        return hostname, port

    @property
    def _server_port(self) -> int:
        return int(self.server.server_address[1])

    def _trusted_host(self) -> bool:
        authority = self._request_origin(self.headers.get("Host", ""))
        return bool(authority and authority[1] == self._server_port)

    def _authorize_mutation(self) -> bool:
        """Accept writes only from the page served by this Atlas process.

        The random header cannot be attached by another website without a
        successful CORS preflight (which Atlas rejects). Host validation also
        prevents a DNS-rebinding page from reading the token-bearing index.
        Native tools may omit Origin, but they still need the session token.
        """
        if not self._trusted_host():
            self._send_json({"error": "Untrusted local request host"}, 403)
            return False
        origin = self.headers.get("Origin")
        if origin:
            authority = self._request_origin(origin)
            if not authority or authority[1] != self._server_port:
                self._send_json(
                    {"error": "Cross-origin requests are not supported"}, 403
                )
                return False
        expected = str(getattr(self.server, "atlas_session_token", ""))
        supplied = self.headers.get(SESSION_HEADER, "")
        if not expected or not hmac.compare_digest(supplied, expected):
            self._send_json(
                {"error": "Missing or invalid Atlas session token"}, 403
            )
            return False
        return True

    @staticmethod
    def _error_text(exc: BaseException) -> str:
        """The message an exception carries, without Python's punctuation.

        ``str()`` on a KeyError returns the repr of its argument, so every
        "not found" answer reached the author wrapped in stray quotes.
        """
        if isinstance(exc, KeyError) and exc.args:
            return str(exc.args[0])
        return str(exc)

    def _number_field(self, source: Dict[str, Any], name: str, default,
                      *, cast=int):
        """Coerce one request field, or None after answering with a 400.

        Returns a ``(value, ok)`` pair. Several endpoints called ``int()``
        straight on a request field, which raised out of the handler and left
        the client with a dropped connection instead of a reason.
        """
        raw = source.get(name, default)
        if raw is None:
            raw = default
        try:
            value = cast(raw)
        except (TypeError, ValueError):
            self._send_json(
                {"error": f"{name} must be a number"}, 400)
            return None, False
        if cast is float and not math.isfinite(value):
            self._send_json({"error": f"{name} must be a finite number"}, 400)
            return None, False
        return value, True

    def _content_length(self) -> int | None:
        """Parse Content-Length, or None after answering with a 400.

        A header that is not a number used to raise straight out of the
        handler, which drops the connection with no status line at all — the
        client sees a transport failure instead of the reason it was refused.
        """
        raw = self.headers.get("Content-Length", "0")
        try:
            length = int(raw)
        except (TypeError, ValueError):
            self._send_json({"error": "Content-Length must be a number"}, 400)
            return None
        if length < 0:
            self._send_json({"error": "Content-Length must not be negative"}, 400)
            return None
        return length

    def _read_json_body(self, limit: int = MAX_JSON_BODY_BYTES):
        """Read and parse a bounded JSON body, or None after sending an error.

        Returns a ``(body, ok)`` pair so a legitimately empty body is still
        distinguishable from a refusal.
        """
        content_len = self._content_length()
        if content_len is None:
            return None, False
        if content_len > limit:
            self._send_json(
                {"error": f"Request body is larger than {limit // (1024 * 1024)} MB"},
                413)
            return None, False
        if content_len == 0:
            return {}, True
        raw = self.rfile.read(content_len)
        try:
            body = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            self._send_json({"error": "Request body is not valid JSON"}, 400)
            return None, False
        if not isinstance(body, dict):
            self._send_json({"error": "Request body must be a JSON object"}, 400)
            return None, False
        return body, True

    def _resolve_world_dir(self, world_id: str, *,
                           must_exist: bool = True) -> str | None:
        """Resolve a world id to a directory strictly inside the library.

        Every endpoint that touches a world folder must go through this. A bare
        ``os.path.join(worlds_dir(), world_id)`` accepts ``..`` and walks straight
        out of the library: the file endpoint served the whole project tree that
        way, and re-simulation would have written a world into it.

        The world folder must be an immediate child of the library root, which
        is the same rule ``manager.delete_world`` and ``manager.get_world``
        already apply. Returns None *after* sending the error response, so a
        caller can simply ``if world_dir is None: return``.
        """
        worlds_root = os.path.realpath(worlds_dir())
        candidate = os.path.realpath(os.path.join(worlds_root, str(world_id)))
        if os.path.dirname(candidate) != worlds_root:
            self._send_json({"error": "Invalid world"}, 400)
            return None
        if must_exist and not os.path.isdir(candidate):
            self._send_json({"error": "World not found"}, 404)
            return None
        return candidate

    def _send_index(self):
        """Serve the dashboard with this process's unguessable write token."""
        index_path = os.path.join(WEB_DIR, "index.html")
        try:
            with open(index_path, "r", encoding="utf-8") as handle:
                source = handle.read()
        except OSError:
            return self.send_error(404, "Dashboard not found")
        token = html.escape(
            str(getattr(self.server, "atlas_session_token", "")), quote=True
        )
        body = source.replace("__ATLAS_SESSION_TOKEN__", token).encode("utf-8")
        return self._send_bytes(
            body, "text/html; charset=utf-8", cache_control="no-store",
            extra_headers={"Referrer-Policy": "no-referrer"})

    def _send_file(self, file_path: str, status: int = 200,
                   download_name: str | None = None,
                   content_type: str | None = None, *,
                   cache_control: str = "no-cache",
                   etag: str | None = None):
        if not os.path.exists(file_path) or not os.path.isfile(file_path):
            self.send_error(404, "File Not Found")
            return
        mime_type = content_type or static_content_type(file_path)

        if etag:
            supplied = str(getattr(self, "headers", {}).get(
                "If-None-Match", ""))
            candidates = {item.strip() for item in supplied.split(",")}
            if etag in candidates or "*" in candidates:
                try:
                    self.send_response(304)
                    self.send_header("ETag", etag)
                    self.send_header("Cache-Control", cache_control)
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers()
                    return True
                except CLIENT_DISCONNECTS:
                    return False

        file_size = os.path.getsize(file_path)
        try:
            self.send_response(status)
            self.send_header("Content-Type", mime_type)
            self.send_header("Content-Length", str(file_size))
            self.send_header("Cache-Control", cache_control)
            self.send_header("X-Content-Type-Options", "nosniff")
            if etag:
                self.send_header("ETag", etag)
            if download_name:
                safe_name = os.path.basename(download_name).replace('"', "")
                self.send_header("Content-Disposition",
                                 f'attachment; filename="{safe_name}"')
            self.end_headers()
            with open(file_path, "rb") as f:
                while chunk := f.read(65536):
                    self.wfile.write(chunk)
            return True
        except CLIENT_DISCONNECTS:
            return False

    def do_OPTIONS(self):
        # The Studio UI and API intentionally share one loopback origin. Do
        # not opt the local API into cross-origin requests from arbitrary sites.
        self.send_error(403, "Cross-origin requests are not supported")

    # One guarded entry point per verb.
    #
    # A handler that raises leaves BaseHTTPRequestHandler with no status line
    # to send, so the client sees a dropped connection rather than a reason.
    # Several endpoints did exactly that on a non-numeric field. Anything
    # unhandled becomes a 500 with a logged traceback instead.
    def _guarded(self, dispatch):
        try:
            return dispatch()
        except CLIENT_DISCONNECTS:
            return None
        except (TypeError, ValueError, KeyError) as exc:
            return self._send_json({"error": str(exc)}, 400)
        except Exception:
            traceback.print_exc()
            return self._send_json(
                {"error": "The local Atlas server could not complete that request."},
                500)

    def do_GET(self):
        return self._guarded(self._dispatch_get)

    def do_POST(self):
        return self._guarded(self._dispatch_post)

    def do_PATCH(self):
        return self._guarded(self._dispatch_patch)

    def do_DELETE(self):
        return self._guarded(self._dispatch_delete)

    def _dispatch_get(self):
        if not self._trusted_host():
            return self._send_json({"error": "Untrusted local request host"}, 403)
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)

        # -------------------------------------------------------------
        # API Routes
        # -------------------------------------------------------------
        if path == "/api/health":
            return self._send_json({"status": "ok", "app": "Atlas Studio"})

        elif path == "/api/app-state":
            active_jobs = active_jobs_snapshot()
            return self._send_json({
                "active_jobs": active_jobs,
                "safe_to_close": not active_jobs,
            })

        elif path == "/api/search":
            # One index over the whole library, rebuilt on demand when it is
            # missing or older than the newest world.
            from world.manager import rebuild_search_index
            from world.search_index import load_index, search
            index = load_index(worlds_dir())
            if not index or _query_flag(query, "refresh"):
                index = rebuild_search_index()
            limit, ok = self._number_field(
                {"limit": (query.get("limit") or ["40"])[0]}, "limit", 40)
            if not ok:
                return
            kinds = [k for k in (query.get("kind") or []) if k]
            return self._send_json(search(
                index, (query.get("q") or [""])[0], limit=limit,
                world_id=(query.get("world_id") or [""])[0],
                kinds=kinds or None))

        elif path.startswith("/api/worlds/") and path.endswith("/build-record"):
            # How this world was built, for an author looking at it later.
            #
            # `world_config.json` holds all 336 resolved fields, and printing
            # them would answer nothing: almost none of them were chosen. What
            # an author wants is the short list they are responsible for — the
            # seed, the preset, and the settings that differ from what that
            # preset asked for.
            #
            # The run shape is reported from what is on disk rather than from
            # the record, because the record does not hold it: Quick versus
            # full and the atlas toggles are studio run options, not config
            # fields. Saying "plates present" is true; saying "you chose Quick"
            # would be a guess dressed as provenance.
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            # `dataclasses` and `get_preset_config` are module-level imports.
            # Re-importing them here would make both names local to this whole
            # dispatch function, so every earlier branch that uses them — the
            # preset route among them — would raise UnboundLocalError.
            from world.config import load_saved_config
            from world.setting_help import provenance

            manifest = load_manifest(world_dir) or {}
            saved_raw = read_json(
                os.path.join(world_dir, "world_config.json"), {}) or {}
            if not saved_raw:
                return self._send_json({
                    "world_id": world_id,
                    "recorded": False,
                    "note": ("This world has no saved configuration, so what it "
                             "was built with cannot be recovered."),
                })
            saved_cfg, migration = load_saved_config(saved_raw)
            preset_key = str(manifest.get("preset") or "balanced")
            preset_cfg = get_preset_config(preset_key)

            # Two kinds of field are not author decisions and must not be
            # listed as though they were.
            #
            # Paths are bookkeeping, and `out_dir` is an absolute path on this
            # machine — echoing it to the client would put the author's
            # directory layout in a panel about world design. What those files
            # mean is already reported as the `sources` booleans below.
            #
            # The grid and its iteration counts are how a Quick run manifests.
            # They differ from the preset, but the author chose "Quick", not
            # "moisture_iterations: 140". Reported as run shape instead, which
            # is the true statement.
            SHAPE_FIELDS = {"width", "height", "moisture_iterations",
                            "current_iterations"}
            skipped = 0
            changed, from_preset = [], []
            for field in dataclasses.fields(saved_cfg):
                name = field.name
                if name == "out_dir" or name.endswith("_path"):
                    skipped += 1
                    continue
                preset_value = getattr(preset_cfg, name, None)
                author_value = getattr(saved_cfg, name, None)
                record = provenance(name, preset_value, author_value)
                if name in SHAPE_FIELDS:
                    continue
                entry = {"field": name, "value": record.get(
                    "value", record["preset"]), "default": record["default"],
                    "preset": record["preset"]}
                if record["changed"]:
                    changed.append(entry)
                elif record["from_preset"]:
                    from_preset.append(entry)

            width = getattr(saved_cfg, "width", None)
            height = getattr(saved_cfg, "height", None)
            full_width = getattr(preset_cfg, "width", None)
            resolution = {
                "width": width,
                "height": height,
                "full_width": full_width,
                "full_height": getattr(preset_cfg, "height", None),
                # Said as an observation, not as a recovered choice: the run
                # option itself is not in the record.
                "reduced": bool(width and full_width and width < full_width),
            }

            plates_dir = os.path.join(world_dir, "atlas")
            plate_files = []
            if os.path.isdir(plates_dir):
                plate_files = [name for name in os.listdir(plates_dir)
                               if name.lower().endswith(".png")]
            return self._send_json({
                "world_id": world_id,
                "recorded": True,
                "seed": _saved_world_seed(world_dir),
                "preset": preset_key,
                "changed": changed,
                "from_preset": from_preset,
                "resolution": resolution,
                "field_count": len(dataclasses.fields(saved_cfg)) - skipped,
                "migration": migration,
                "sources": {
                    "terrain_import": bool(saved_raw.get("terrain_heightmap_path")),
                    "tectonic_intent": bool(saved_raw.get("tectonic_intent_path")),
                    "geologic_foundation": bool(
                        saved_raw.get("geologic_foundation_path")),
                },
                "atlas": {
                    "plate_count": len(plate_files),
                    "source_available": os.path.isfile(
                        os.path.join(world_dir, "atlas_source.json")),
                },
            })

        elif path == "/api/app-info":
            # Which version is this? In the installed shell the native bridge
            # answers, but in an ordinary browser nothing did, so an author
            # running Atlas in a tab had no way to find out at all. That is not
            # a native capability to explain away — it was simply unplumbed.
            #
            # Deliberately three fields. Paths, architecture, tester identity
            # and update state stay behind the native bridge, where the shell
            # can decide what is safe to show; this route exists so that the
            # version is not a desktop-only fact.
            from desktop.version import APP_DISPLAY_NAME, APP_VERSION
            return self._send_json({
                "name": APP_DISPLAY_NAME,
                "version": APP_VERSION,
                "mode": "browser",
            })

        elif path == "/api/workflows":
            from world.workflows import catalog, resolve
            chosen_path = (query.get("path") or [""])[0]
            chosen_purpose = (query.get("purpose") or [""])[0]
            payload = catalog()
            if chosen_path or chosen_purpose:
                payload["resolved"] = resolve(chosen_path, chosen_purpose)
            return self._send_json(payload)

        elif path == "/api/render-studio":
            from world.render_studio import catalog as render_catalog
            return self._send_json(render_catalog())

        elif path == "/api/tester-report":
            from world.tester_report import catalog as report_catalog
            return self._send_json(report_catalog())

        elif path == "/api/tectonic-director":
            from world.tectonic_director import catalog as director_catalog
            return self._send_json(director_catalog())

        elif path == "/api/erosion-lab":
            from world.erosion_lab import catalog as erosion_catalog
            return self._send_json(erosion_catalog())

        elif path == "/api/planet-classes":
            from world.planet_classes import catalog as planet_catalog
            return self._send_json(planet_catalog())

        elif path == "/api/presets":
            return self._send_json({"presets": list_presets()})

        elif path == "/api/briefs":
            return self._send_json({"briefs": list_starter_briefs()})

        elif path == "/api/config":
            preset = query.get("preset", [None])[0]
            cfg = get_preset_config(preset) if preset else CONFIG
            return self._send_json({
                "groups": config_schema(cfg),
                "preset": preset or "balanced",
            })

        elif path == "/api/settings-help":
            # What each control actually changes. GET answers without knowing
            # the author's sheet; POST to the same path adds the values, which
            # is what turns "only used when glaciation is on" into "ignored
            # right now".
            preset = query.get("preset", [None])[0]
            cfg = get_preset_config(preset) if preset else CONFIG
            from world.setting_help import describe as describe_settings
            from world.setting_preview import previewable
            payload = describe_settings(cfg)
            payload["preset"] = preset or "balanced"
            payload["previewable"] = previewable()
            return self._send_json(payload)

        elif path == "/api/setting-preview":
            # A demonstration of one setting, computed by calling the code the
            # simulation calls. Fields with no closed form answer that they
            # have none rather than drawing something plausible.
            field = query.get("field", [""])[0]
            preset = query.get("preset", [None])[0]
            raw = query.get("value", [None])[0]
            cfg = get_preset_config(preset) if preset else CONFIG
            value = None
            if raw is not None:
                try:
                    value = float(raw)
                except (TypeError, ValueError):
                    value = raw
            try:
                from world.setting_preview import preview as preview_setting
                return self._send_json(preview_setting(field, value, cfg))
            except KeyError as exc:
                return self._send_json({"error": self._error_text(exc)}, 404)
            except (TypeError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)

        elif path == "/api/creation-checklist":
            # The five steps of making a world, resolved against how far the
            # author has got. GET answers with nothing chosen; POST adds their
            # answers so the summaries and the estimate are about their run.
            from world.build_history import load as load_build_history
            from world.creation_checklist import plan as checklist_plan
            preset = query.get("preset", [None])[0]
            cfg = get_preset_config(preset) if preset else CONFIG
            quick = _query_flag(query, "quick")
            grid = _studio_grid(cfg, quick)
            return self._send_json(checklist_plan(
                path_id=query.get("path", [""])[0],
                purpose_id=query.get("purpose", [""])[0],
                preset_config=cfg,
                quick=quick,
                atlas=_query_flag(query, "atlas"),
                history=load_build_history(),
                width=grid[0], height=grid[1],
                storage_path=worlds_dir()))

        elif path == "/api/generate/active":
            # What the progress dock draws itself from, and how a reloaded
            # page finds the run it started before it was reloaded.
            return self._send_json(generation_jobs_snapshot())

        elif path == "/api/build-history":
            from world.build_history import summary as build_history
            return self._send_json(build_history())

        elif path == "/api/worlds":
            _reconcile_interrupted_generations()
            return self._send_json({"worlds": list_worlds()})

        elif path == "/api/geologic-histories":
            return self._send_json({"histories": _list_geologic_histories()})

        elif path == "/api/geologic-history/initial-continent":
            seed = max(-2147483648, min(
                2147483647, int(query.get("seed", ["60613"])[0])))
            height = max(48, min(
                180, int(query.get("height", ["180"])[0])))
            continent_fraction = max(0.08, min(
                0.65, float(query.get("continental_fraction", ["0.36"])[0])))
            cfg = dataclasses.replace(
                CycleConfig(), seed=seed, width=height * 2, height=height,
                continental_fraction=continent_fraction)
            body = render_initial_continent_preview(cfg)
            return self._send_bytes(
                body, "image/png", etag=self._body_etag(body),
                cache_control="private, max-age=300")

        elif path.startswith("/api/geologic-history/"):
            parts = path.strip("/").split("/")
            if len(parts) < 3:
                return self._send_json({"error": "Geological history not found"}, 404)
            try:
                history_id = urllib.parse.unquote(parts[2])
                history_dir = _history_dir(history_id)
            except ValueError as exc:
                return self._send_json({"error": str(exc)}, 400)
            if len(parts) == 5 and parts[3] == "frame":
                filename = os.path.basename(urllib.parse.unquote(parts[4]))
                if filename != urllib.parse.unquote(parts[4]):
                    return self._send_json({"error": "Invalid frame path"}, 400)
                frame_path = os.path.join(history_dir, "frames", filename)
                try:
                    frame_path = ensure_saved_history_frame(history_dir, filename)
                except (FileNotFoundError, OSError, ValueError, KeyError):
                    # Histories created by very early prototypes may not retain
                    # every numeric layer. Their original frame remains usable.
                    pass
                return self._send_file(frame_path)
            if len(parts) == 3:
                manifest = read_json(os.path.join(history_dir, "history.json"), {})
                if manifest.get("kind") == "geologic-cycle-history":
                    return self._send_json(_history_response(history_id, manifest))
                return self._send_json({"error": "Geological history not found"}, 404)
            return self._send_json({"error": "Geological history route not found"}, 404)

        elif path == "/api/library/rebuild":
            return self._send_json(rebuild_index())

        elif path == "/api/trash":
            from world.trash import prune_trash, trash_state
            # Expiry is applied when the author looks, not on a timer: a
            # background sweep in a desktop app that may be closed for weeks
            # would be the least predictable moment to destroy something.
            expired = prune_trash()
            state = trash_state()
            state["expired_now"] = [
                {key: row[key] for key in ("entry_id", "name", "size_bytes")}
                for row in expired
            ]
            return self._send_json(state)

        elif path.startswith("/api/worlds/") and path.endswith("/travel/places"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            try:
                from world.travel import travel_places
                return self._send_json(travel_places(world_dir))
            except FileNotFoundError as exc:
                return self._send_json({"error": str(exc)}, 404)
            except (OSError, KeyError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)

        elif path.startswith("/api/worlds/") and (
                path.endswith("/downscale")
                or path.endswith("/downscale/image")):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            lat, ok = self._number_field(
                {"lat": (query.get("lat") or ["0"])[0]}, "lat", 0.0,
                cast=float)
            if not ok:
                return
            lon, ok = self._number_field(
                {"lon": (query.get("lon") or ["0"])[0]}, "lon", 0.0,
                cast=float)
            if not ok:
                return
            span, ok = self._number_field(
                {"span": (query.get("span") or ["12"])[0]}, "span", 12.0,
                cast=float)
            if not ok:
                return
            scale, ok = self._number_field(
                {"scale": (query.get("scale") or ["4"])[0]}, "scale", 4)
            if not ok:
                return
            try:
                from world.downscale import (render_window, resimulate_region,
                                             summarise)
                result = resimulate_region(world_dir, lat, lon, span, scale)
            except FileNotFoundError as exc:
                return self._send_json({"error": str(exc)}, 404)
            except (OSError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)
            if path.endswith("/image"):
                target = os.path.join(
                    world_dir,
                    f"downscale_{int(lat)}_{int(lon)}_{int(span)}_{scale}x.png")
                render_window(result, target)
                return self._send_file(target, content_type="image/png")
            return self._send_json(summarise(result))

        elif path.startswith("/api/worlds/") and "/render-studio" in path:
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            from world import render_studio as render_studio_mod

            if path.endswith("/render-studio/renders"):
                return self._send_json({
                    "renders": render_studio_mod.list_renders(world_dir)})

            if path.endswith("/render-studio/job"):
                with RENDER_JOBS_LOCK:
                    job = RENDER_JOBS.get(world_id)
                    return self._send_json(dict(job) if job else {"status": "idle"})

            if path.endswith("/render-studio/view"):
                name = (query.get("name") or [""])[0]
                try:
                    bundle = render_studio_mod.resolve_render(world_dir, name)
                    target = render_studio_mod.ensure_composite(bundle)
                except FileNotFoundError as exc:
                    return self._send_json({"error": str(exc)}, 404)
                except (OSError, TypeError, ValueError) as exc:
                    return self._send_json({"error": str(exc)}, 409)
                return self._send_file(
                    target, content_type="image/png",
                    cache_control="private, no-cache, must-revalidate")

            if path.endswith("/render-studio/download"):
                name = (query.get("name") or [""])[0]
                try:
                    bundle = render_studio_mod.resolve_render(world_dir, name)
                except ValueError as exc:
                    return self._send_json({"error": str(exc)}, 400)
                if not os.path.isdir(bundle):
                    return self._send_json({"error": "No such render"}, 404)
                target = bundle + ".zip"
                try:
                    render_studio_mod.archive(bundle, target)
                except OSError as exc:
                    return self._send_json({"error": str(exc)}, 400)
                return self._send_file(
                    target, download_name=f"{world_id}_{name}.zip")

            return self.send_error(404, "Unknown API endpoint")

        elif path.startswith("/api/worlds/") and path.endswith(
                "/classification"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            # Derived on read from the world's own saved configuration, so a
            # world built before the taxonomy existed carries one too and
            # nothing about it changes.
            from world.planet_classes import classify_planet
            saved = read_json(
                os.path.join(world_dir, "world_config.json"), {}) or {}
            if not saved:
                return self._send_json(
                    {"error": "This world saved no configuration to classify"},
                    404)
            return self._send_json(classify_planet(saved))

        elif path.startswith("/api/worlds/") and path.endswith(
                "/erosion-lab/overlay"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            from world import erosion_lab as erosion_lab_mod

            key = (query.get("key") or ["incision"])[0]
            settings = {}
            for control in erosion_lab_mod.CONTROLS:
                raw = (query.get(control["id"]) or [None])[0]
                if raw is not None:
                    settings[control["id"]] = raw
            divisor = (query.get("divisor")
                       or [erosion_lab_mod.DEFAULT_DIVISOR])[0]
            try:
                overlay = erosion_lab_mod.overlay_field(
                    world_dir, key, settings, divisor=int(divisor))
            except FileNotFoundError as exc:
                return self._send_json({"error": str(exc)}, 404)
            except (OSError, TypeError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)
            target = os.path.join(world_dir, f"erosion_overlay_{key}.png")
            erosion_lab_mod.render_overlay(overlay, target)
            return self._send_file(target, content_type="image/png")

        elif path.startswith("/api/worlds/") and path.endswith(
                "/tectonic-director/audit"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            try:
                from world.tectonic_director import audit
                return self._send_json(audit(world_dir))
            except FileNotFoundError as exc:
                return self._send_json({"error": str(exc)}, 404)
            except (OSError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)

        elif path.startswith("/api/worlds/") and "/tester-report" in path:
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            from world import tester_report as tester_report_mod

            if path.endswith("/tester-report/reports"):
                return self._send_json({
                    "reports": tester_report_mod.list_reports(world_dir)})

            if path.endswith("/tester-report/download"):
                name = (query.get("name") or [""])[0]
                try:
                    folder = tester_report_mod.resolve_report(world_dir, name)
                except ValueError as exc:
                    return self._send_json({"error": str(exc)}, 400)
                if not os.path.isdir(folder):
                    return self._send_json({"error": "No such report"}, 404)
                target = folder + ".zip"
                try:
                    tester_report_mod.archive(folder, target)
                except OSError as exc:
                    return self._send_json({"error": str(exc)}, 400)
                return self._send_file(target, download_name=f"{name}.zip")

            return self.send_error(404, "Unknown API endpoint")

        elif path.startswith("/api/worlds/") and path.endswith("/calendar"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            # Derived from the saved orbit on demand, so a world made before
            # this existed has a calendar too.
            from world.calendar import build_calendar, date_for_day, describe
            from world.config import load_saved_config
            cfg, _migration = load_saved_config(
                read_json(os.path.join(world_dir, "world_config.json"), {}))
            calendar = build_calendar(cfg)
            calendar["summary"] = describe(calendar)
            day = (query.get("day") or [""])[0]
            if day:
                value, ok = self._number_field({"day": day}, "day", 0.0,
                                               cast=float)
                if not ok:
                    return
                calendar["date"] = date_for_day(calendar, value)
            return self._send_json(calendar)

        elif path.startswith("/api/worlds/") and path.endswith("/domestication"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            report = read_json(
                os.path.join(world_dir, "domestication.json"), None)
            if not report:
                return self._send_json(
                    {"error": "This world has no domestication survey; "
                              "re-simulate it to derive one"}, 404)
            return self._send_json(report)

        elif path.startswith("/api/worlds/") and path.endswith("/aquifers"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            report = read_json(os.path.join(world_dir, "aquifers.json"), None)
            if not report:
                return self._send_json(
                    {"error": "This world has no aquifer survey; "
                              "re-simulate it to derive one"}, 404)
            return self._send_json(report)

        elif (path.startswith("/api/worlds/")
              and len(path.split("/")) == 6
              and path.split("/")[4] == "physiography"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            report = read_json(
                os.path.join(world_dir, "physiography.json"), None)
            if not report:
                return self._send_json(
                    {"error": "This world has no physiographic regions; "
                              "re-simulate it to derive them"}, 404)
            from world.physiography import region_detail
            detail = region_detail(
                report, urllib.parse.unquote(path.split("/")[5]))
            if detail is None:
                return self._send_json(
                    {"error": "Physiographic region not found"}, 404)
            return self._send_json(
                detail,
                body_etag=True,
                cache_control="private, no-cache, must-revalidate")

        elif path.startswith("/api/worlds/") and path.endswith("/physiography"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            report = read_json(
                os.path.join(world_dir, "physiography.json"), None)
            if not report:
                return self._send_json(
                    {"error": "This world has no physiographic regions; "
                              "re-simulate it to derive them"}, 404)
            return self._send_json(report)

        elif path.startswith("/api/worlds/") and path.endswith("/lore-map"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            try:
                from world.lore_map import build_lore_overlay
                return self._send_json(build_lore_overlay(world_dir))
            except FileNotFoundError as exc:
                return self._send_json({"error": str(exc)}, 404)
            except (OSError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)

        elif path.startswith("/api/worlds/") and path.endswith("/regions"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            try:
                from world.regions import region_catalog
                return self._send_json(region_catalog(world_dir))
            except FileNotFoundError as exc:
                return self._send_json({"error": str(exc)}, 404)
            except (OSError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)

        elif path.startswith("/api/worlds/") and path.endswith("/region/image"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            try:
                from world.regions import render_regional_image
                body = render_regional_image(
                    world_dir,
                    float(query.get("lat", ["0"])[0]),
                    float(query.get("lon", ["0"])[0]),
                    float(query.get("radius_km", ["1200"])[0]),
                    str(query.get("view", ["relief"])[0]),
                )
                return self._send_bytes(body, "image/png",
                                        etag=self._body_etag(body))
            except FileNotFoundError as exc:
                return self._send_json({"error": str(exc)}, 404)
            except (OSError, KeyError, TypeError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)

        elif path.startswith("/api/worlds/") and path.endswith("/region"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            try:
                from world.regions import regional_brief
                return self._send_json(regional_brief(
                    world_dir,
                    float(query.get("lat", ["0"])[0]),
                    float(query.get("lon", ["0"])[0]),
                    float(query.get("radius_km", ["1200"])[0]),
                ))
            except FileNotFoundError as exc:
                return self._send_json({"error": str(exc)}, 404)
            except (OSError, KeyError, TypeError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)

        elif path.startswith("/api/worlds/") and path.endswith("/cartographer-packs"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            from world.cartographer_packs import build_cartographer_packs
            return self._send_json(build_cartographer_packs(
                build_map_catalog(world_id, world_dir)))

        elif path.startswith("/api/worlds/") and path.endswith("/health"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            try:
                from world.health import load_or_build_simulation_health
                return self._send_json(load_or_build_simulation_health(world_dir))
            except FileNotFoundError as exc:
                return self._send_json({"error": str(exc)}, 404)
            except (OSError, KeyError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)

        elif path.startswith("/api/worlds/") and path.endswith("/campaigns"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            try:
                from world.campaign import load_campaigns
                return self._send_json(load_campaigns(world_dir))
            except (OSError, KeyError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)

        elif path.startswith("/api/worlds/") and \
                path.endswith("/campaigns/snapshot-diff"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            try:
                from world.campaign import compare_snapshots
                return self._send_json(compare_snapshots(
                    world_dir,
                    (query.get("campaign_id") or [""])[0],
                    (query.get("before") or [""])[0],
                    (query.get("after") or [""])[0] or None))
            except KeyError as exc:
                return self._send_json({"error": self._error_text(exc)}, 404)
            except (OSError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)

        elif path.startswith("/api/worlds/") and path.endswith("/regional-projects"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            try:
                from world.regional_projects import load_regional_projects
                return self._send_json(load_regional_projects(world_dir))
            except FileNotFoundError as exc:
                return self._send_json({"error": str(exc)}, 404)
            except (OSError, KeyError, TypeError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)

        elif path.startswith("/api/worlds/") and path.endswith("/historical-map"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            try:
                from world.historical_maps import load_historical_map
                return self._send_json(load_historical_map(world_dir))
            except FileNotFoundError as exc:
                return self._send_json({"error": str(exc)}, 404)
            except (OSError, KeyError, TypeError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)

        elif path.startswith("/api/worlds/") and (
                path.endswith("/climate-profiles")
                or path.endswith("/climate-moisture-path")):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            latitude, ok = self._number_field(
                {"lat": (query.get("lat") or ["0"])[0]}, "lat", 0.0,
                cast=float)
            if not ok:
                return
            longitude, ok = self._number_field(
                {"lon": (query.get("lon") or ["0"])[0]}, "lon", 0.0,
                cast=float)
            if not ok:
                return
            try:
                from world.climate_lab import moisture_path, profiles
                worker = (moisture_path if path.endswith("moisture-path")
                          else profiles)
                return self._send_json(worker(world_dir, latitude, longitude))
            except FileNotFoundError as exc:
                return self._send_json({"error": str(exc)}, 404)
            except (OSError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)

        elif path.startswith("/api/worlds/") and path.endswith(
                "/nation-brief"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            from world.nation_brief import IDENTITIES, load_brief
            from world.names import family_catalog
            report = read_json(
                os.path.join(world_dir, "nation_brief_report.json"), None)
            return self._send_json({
                "brief": load_brief(world_dir),
                "report": report,
                "identities": [{"id": key, **{k: v for k, v in spec.items()
                                              if k in ("label", "needs")}}
                               for key, spec in IDENTITIES.items()],
                "language_families": family_catalog(),
            })

        elif path.startswith("/api/worlds/") and path.endswith(
                "/climate-seasons"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            at = None
            if query.get("lat") and query.get("lon"):
                latitude, ok = self._number_field(
                    {"lat": query["lat"][0]}, "lat", 0.0, cast=float)
                if not ok:
                    return
                longitude, ok = self._number_field(
                    {"lon": query["lon"][0]}, "lon", 0.0, cast=float)
                if not ok:
                    return
                at = {"lat": latitude, "lon": longitude}
            try:
                from world.climate_lab import seasonal_frames
                return self._send_json(seasonal_frames(
                    world_dir, (query.get("layer") or ["temperature"])[0],
                    at=at))
            except FileNotFoundError as exc:
                return self._send_json({"error": str(exc)}, 404)
            except (OSError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)

        elif path.startswith("/api/worlds/") and path.endswith(
                "/climate-plausibility"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            try:
                from world.climate_lab import plausibility
                return self._send_json(plausibility(world_dir))
            except FileNotFoundError as exc:
                return self._send_json({"error": str(exc)}, 404)
            except (OSError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)

        elif path.startswith("/api/worlds/") and path.endswith("/climate-why"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            latitude, ok = self._number_field(
                {"lat": (query.get("lat") or ["0"])[0]}, "lat", 0.0,
                cast=float)
            if not ok:
                return
            longitude, ok = self._number_field(
                {"lon": (query.get("lon") or ["0"])[0]}, "lon", 0.0,
                cast=float)
            if not ok:
                return
            try:
                from world.climate_explain import explain
                return self._send_json(explain(world_dir, latitude, longitude))
            except FileNotFoundError as exc:
                return self._send_json({"error": str(exc)}, 404)
            except (OSError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)

        elif path.startswith("/api/worlds/") and path.endswith("/cell"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            try:
                latitude = float(query.get("lat", [""])[0])
                longitude = float(query.get("lon", [""])[0])
                return self._send_json(
                    inspect_world_cell(world_dir, latitude, longitude))
            except (TypeError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)
            except FileNotFoundError as exc:
                return self._send_json({"error": str(exc)}, 404)

        elif path.startswith("/api/worlds/") and path.endswith("/edits"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            from world.edit_schema import flatten_operations, SCHEMA_VERSION
            from world.override import get_world_overrides
            manifest = load_manifest(world_dir) or {}
            overrides = get_world_overrides(world_dir)
            return self._send_json({
                "schema_version": SCHEMA_VERSION,
                "world_id": world_id,
                "active_revision": manifest.get("active_revision"),
                "operations": flatten_operations(overrides),
                # Replacement rebuilds need the whole record, including
                # unknown forward-compatible keys that are not UI operations.
                "overrides": overrides,
            })

        elif (path.startswith("/api/worlds/")
              and path.endswith("/feature-selection")):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            feature_id = str((query.get("feature_id") or [""])[0])
            try:
                from world.feature_selection import render_feature_selection
                return self._send_json(
                    render_feature_selection(world_dir, feature_id))
            except FileNotFoundError as exc:
                return self._send_json({"error": str(exc)}, 404)
            except (OSError, TypeError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)

        elif path.startswith("/api/worlds/") and path.endswith("/rainfall-bands"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            try:
                from world.render import PRECIPITATION_BANDS_FILENAME
                rainfall_path = os.path.join(
                    world_dir, PRECIPITATION_BANDS_FILENAME)
                if not os.path.isfile(rainfall_path):
                    from world.projection import render_saved_precipitation
                    rainfall_path = render_saved_precipitation(world_dir)
                return self._send_file(rainfall_path)
            except FileNotFoundError as exc:
                return self._send_json({"error": str(exc)}, 404)
            except (OSError, KeyError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)

        elif path.startswith("/api/worlds/") and path.endswith("/dynamic-map"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            view_id = query.get("view", [""])[0]
            try:
                from world.dynamic_maps import (
                    dynamic_map_spec, render_dynamic_map,
                )
                control_spec = dynamic_map_spec(world_dir, view_id) or {}
                body = render_dynamic_map(
                    world_dir, view_id,
                    **_dynamic_map_options(query, control_spec),
                )
                return self._send_bytes(body, "image/png",
                                        etag=self._body_etag(body))
            except FileNotFoundError as exc:
                return self._send_json({"error": str(exc)}, 404)
            except (OSError, KeyError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)

        elif path.startswith("/api/worlds/") and path.endswith("/maps"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            try:
                return self._send_json(build_map_catalog(world_id, world_dir))
            except (EOFError, OSError, KeyError, TypeError, ValueError,
                    zipfile.BadZipFile) as exc:
                # Keep this endpoint JSON-shaped even when an individual
                # saved product is unreadable so the dashboard can retry and
                # explain the problem instead of failing on an HTML error.
                return self._send_json({
                    "error": "The generated map catalogue is temporarily unavailable.",
                    "detail": str(exc),
                    "world_id": world_id,
                }, 503)

        elif (path.startswith("/api/worlds/")
              and path.endswith("/scaled-map")
              and len(path.strip("/").split("/")) == 4):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return

            from world.upsample import (
                SCALED_SOURCE_FILES, SCALED_VIEW_REGISTRY, render_scaled_source,
                scaled_source_etag, validate_scale, validate_view_variant,
            )

            view = (query.get("view") or [""])[0]
            if view not in SCALED_SOURCE_FILES:
                return self._send_json({
                    "error": (
                        "That view cannot be redrawn from saved numerical fields."
                    ),
                    "supported_views": list(SCALED_SOURCE_FILES),
                }, 400)
            raw_scale = (query.get("scale") or [""])[0]
            try:
                scale = validate_scale(raw_scale)
                variant = validate_view_variant(
                    view, (query.get("variant") or [None])[0])
            except ValueError as exc:
                return self._send_json({"error": str(exc)}, 400)

            data_path = os.path.join(world_dir, "world_data.npz")
            if not os.path.isfile(data_path):
                return self._send_json({
                    "error": (
                        "This legacy or import-only world has no saved "
                        "numerical archive for a high-density drawing."
                    ),
                    "world_id": world_id,
                    "view": view,
                }, 409)

            try:
                if SCALED_VIEW_REGISTRY[view].get("dynamic_filter"):
                    from world.dynamic_maps import (
                        dynamic_map_spec, render_dynamic_map,
                    )
                    control_spec = dynamic_map_spec(world_dir, view) or {}
                    body = render_dynamic_map(
                        world_dir, view, scale=scale,
                        **_dynamic_map_options(query, control_spec),
                    )
                    return self._send_bytes(
                        body, "image/png", etag=self._body_etag(body))
                if variant is None:
                    target = render_scaled_source(world_dir, view, scale)
                    etag = scaled_source_etag(world_dir, view, scale)
                else:
                    target = render_scaled_source(
                        world_dir, view, scale, variant=variant)
                    etag = scaled_source_etag(
                        world_dir, view, scale, variant=variant)
            except FileNotFoundError as exc:
                return self._send_json({"error": str(exc)}, 409)
            except (EOFError, KeyError, TypeError, ValueError,
                    zipfile.BadZipFile) as exc:
                return self._send_json({
                    "error": "The saved numerical archive cannot render this map.",
                    "detail": str(exc),
                }, 422)
            except OSError as exc:
                return self._send_json({
                    "error": "The high-density drawing is temporarily unavailable.",
                    "detail": str(exc),
                }, 503)
            return self._send_file(
                target,
                content_type="image/png",
                cache_control="private, no-cache, must-revalidate",
                etag=etag,
            )

        elif path.startswith("/api/worlds/") and "/file/" in path:
            parts = path.split("/")
            world_id = parts[3]
            filename = "/".join(parts[5:]) if len(parts) > 5 else ""
            # Two independent escapes to close, not one. The filename check
            # below only ever bounded the path *within* whatever directory the
            # id resolved to, so a `..` id simply moved the whole sandbox up a
            # level and served the entire project tree from inside it.
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            file_path = os.path.realpath(os.path.join(world_dir, filename))
            # Stay inside the world folder: no .., no absolute escapes.
            if not file_path.startswith(world_dir + os.sep):
                return self._send_json({"error": "Invalid path"}, 400)
            return self._send_file(file_path)

        elif path.startswith("/api/worlds/") and path.endswith("/plates"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            plates_dir = os.path.join(world_dir, "plates")
            plates = []
            if os.path.isdir(plates_dir):
                for fn in sorted(os.listdir(plates_dir)):
                    if not fn.endswith(".png"):
                        continue
                    unlabelled = fn.endswith("-unlabelled.png")
                    source_fn = (fn[:-len("-unlabelled.png")] + ".png"
                                 if unlabelled else fn)
                    kind = "world" if source_fn.startswith("00-") else (
                        "region" if source_fn[:2].isdigit() and int(source_fn[:2]) >= 10
                        else "continent")
                    if source_fn == "00-world.png":
                        title = "Illustrated world — named"
                        if unlabelled:
                            title = "Illustrated world — no labels"
                    else:
                        base_title = (source_fn[3:-4].replace("-", " ").title()
                                      if len(source_fn) > 7 else source_fn)
                        title = f"{base_title} — {'no labels' if unlabelled else 'labeled'}"
                    variant = "unlabelled" if unlabelled else "named"
                    plates.append({
                        "file": fn,
                        "source_file": os.path.splitext(source_fn)[0],
                        "kind": kind,
                        "title": title,
                        "variant": variant,
                        "label_mode": "none" if variant == "unlabelled" else "full",
                        "url": f"/api/worlds/{world_id}/file/plates/{fn}",
                    })
            styles = []
            styles_dir = os.path.join(world_dir, "styles")
            if os.path.isdir(styles_dir):
                for fn in sorted(os.listdir(styles_dir)):
                    if fn.endswith(".png"):
                        key = fn.replace("style_", "").replace(".png", "")
                        styles.append({
                            "key": key,
                            "file": fn,
                            "url": f"/api/worlds/{world_id}/styles/{key}",
                        })
            summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
            return self._send_json({
                "plates": plates, "styles": styles,
                "atlas_render": summary.get("atlas_render") or {},
            })

        elif path.startswith("/api/worlds/") and "/styles/" in path:
            parts = path.split("/")
            world_id = parts[3]
            style_key = parts[5] if len(parts) > 5 else "tolkien"
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            if not STYLE_KEY_RE.fullmatch(style_key):
                return self._send_json({"error": "Invalid style"}, 400)
            style_path = os.path.join(world_dir, "styles", f"style_{style_key}.png")
            if style_key in {"ink", "political", "realms", "grimdark"}:
                try:
                    from world.styles import (
                        render_saved_derived_style,
                        saved_derived_style_needs_refresh)
                    if saved_derived_style_needs_refresh(world_dir, style_key):
                        style_path = render_saved_derived_style(
                            world_dir, style_key)
                except (OSError, KeyError, ValueError):
                    pass
            if os.path.exists(style_path):
                return self._send_file(style_path)
            return self._send_json({"error": "Style map not found"}, 404)

        elif path.startswith("/api/worlds/") and path.endswith("/export/mercator"):
            world_id = path.split("/")[3]
            source_key = query.get("source", ["relief"])[0]
            source_map = {
                "relief": os.path.join("projection_sources", "01_relief.png"),
                "biomes": os.path.join("projection_sources", "02_biomes.png"),
                "style_tolkien": os.path.join("styles", "style_tolkien.png"),
                "style_nautical": os.path.join("styles", "style_nautical.png"),
                "style_modern": os.path.join("styles", "style_modern.png"),
                "style_political": os.path.join("styles", "style_political.png"),
                "style_realms": os.path.join("styles", "style_realms.png"),
                "style_ink": os.path.join("styles", "style_ink.png"),
                "style_grimdark": os.path.join("styles", "style_grimdark.png"),
            }
            relative_source = source_map.get(source_key)
            if not relative_source:
                return self._send_json({"error": "Unsupported Mercator source"}, 400)

            worlds_root = os.path.realpath(worlds_dir())
            world_dir = os.path.realpath(os.path.join(worlds_root, world_id))
            if not world_dir.startswith(worlds_root + os.sep):
                return self._send_json({"error": "Invalid world"}, 400)
            source_path = os.path.realpath(os.path.join(world_dir, relative_source))
            if not source_path.startswith(world_dir + os.sep):
                return self._send_json({"error": "Invalid source map"}, 400)
            if not os.path.isfile(source_path) and source_key in {"relief", "biomes"}:
                # Legacy worlds predate clean projection sources. Rebuild one
                # from their saved numerical fields so the historical title
                # strip is not stretched across the Mercator polar cap.
                try:
                    from world.projection import render_saved_projection_source
                    source_path = render_saved_projection_source(
                        world_dir, source_key)
                except (OSError, KeyError, ValueError, json.JSONDecodeError):
                    source_path = ""
            elif source_key in {
                    "style_ink", "style_political", "style_realms",
                    "style_grimdark"}:
                try:
                    from world.styles import (
                        render_saved_derived_style,
                        saved_derived_style_needs_refresh)
                    style_key = source_key.removeprefix("style_")
                    if saved_derived_style_needs_refresh(world_dir, style_key):
                        source_path = render_saved_derived_style(
                            world_dir, style_key)
                except (OSError, KeyError, ValueError):
                    source_path = ""
            if not os.path.isfile(source_path):
                return self._send_json({"error": "Source map not found"}, 404)
            export_dir = os.path.join(world_dir, "projections", "mercator")
            output_name = f"{os.path.splitext(os.path.basename(relative_source))[0]}_mercator.png"
            output_path = os.path.join(export_dir, output_name)
            try:
                from world.projection import export_mercator_image
                export_mercator_image(source_path, output_path)
            except (OSError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)
            return self._send_file(
                output_path,
                download_name=f"{world_id}_{output_name}",
            )

        elif path.startswith("/api/worlds/") and path.endswith("/export/svg"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            svg_path = os.path.join(world_dir, "vectors", "world_map.svg")
            # A world generated before the exporter traced real coastlines has
            # an SVG made of one rectangle per land cell, which zooms to
            # squares. Rebuild it from the saved fields rather than serving a
            # vector file that is not really vector.
            try:
                from world.upsample import render_saved_svg, svg_needs_rebuild
                if svg_needs_rebuild(world_dir):
                    svg_path = render_saved_svg(world_dir)
            except (FileNotFoundError, OSError, ValueError, KeyError):
                pass
            if os.path.exists(svg_path):
                return self._send_file(
                    svg_path, download_name=f"{world_id}_world_map.svg",
                    content_type="image/svg+xml")
            return self._send_json({"error": "SVG map not found"}, 404)

        elif path.startswith("/api/worlds/") and path.endswith("/export/geojson"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            geo_path = os.path.join(world_dir, "world_features.geojson")
            if os.path.exists(geo_path):
                return self._send_file(
                    geo_path, download_name=f"{world_id}_features.geojson",
                    content_type="application/geo+json")
            return self._send_json({"error": "GeoJSON not found"}, 404)

        elif path.startswith("/api/worlds/") and path.endswith("/export/vector_zip"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            zip_path = os.path.join(world_dir, "vectors_bundle.zip")
            if os.path.exists(zip_path):
                return self._send_file(
                    zip_path, download_name=f"{world_id}_vectors_bundle.zip",
                    content_type="application/zip")
            return self._send_json({"error": "Vector bundle zip not found"}, 404)

        elif path.startswith("/api/worlds/") and path.endswith("/export/project_backup"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            world = get_world(world_id)
            if not world or not world.get("ready"):
                return self._send_json(
                    {"error": "Only a committed world can be backed up"}, 409)
            try:
                from world.project_backup import export_project_backup
                backup_path = export_project_backup(world_dir)
            except (OSError, ValueError, zipfile.BadZipFile) as exc:
                return self._send_json({"error": str(exc)}, 400)
            return self._send_file(
                backup_path, download_name=f"{world_id}_project.atlas",
                content_type="application/zip")

        elif path.startswith("/api/worlds/") and path.endswith("/export/scientific_zip"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            try:
                from world.scientific_export import export_scientific_bundle
                zip_path = export_scientific_bundle(world_dir)
            except FileNotFoundError as exc:
                return self._send_json({"error": str(exc)}, 404)
            except (OSError, KeyError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)
            return self._send_file(
                zip_path,
                download_name=f"{world_id}_scientific_data.zip",
            )

        elif path.startswith("/api/worlds/") and path.endswith("/handbooks/zip"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            zip_path = os.path.join(world_dir, "realm_handbooks.zip")
            if os.path.exists(zip_path):
                return self._send_file(
                    zip_path, download_name=f"{world_id}_realm_handbooks.zip",
                    content_type="application/zip")
            return self._send_json({"error": "Realm handbooks not found"}, 404)

        elif path.startswith("/api/worlds/") and path.endswith("/codex/zip"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            zip_path = os.path.join(world_dir, "codex_vault.zip")
            if os.path.exists(zip_path):
                return self._send_file(
                    zip_path, download_name=f"{world_id}_obsidian_vault.zip",
                    content_type="application/zip")
            return self._send_json({"error": "Codex vault zip not found"}, 404)

        elif path.startswith("/api/worlds/") and path.endswith("/lore_overrides"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            from world.lore_override import get_lore_overrides
            return self._send_json({"overrides": get_lore_overrides(world_dir)})

        elif path.startswith("/api/worlds/") and path.endswith("/names"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            from world.naming import load_name_choices
            return self._send_json({
                "registry": read_json(os.path.join(world_dir, "name_registry.json"), {}),
                "choices": load_name_choices(world_dir),
            })

        elif path.startswith("/api/worlds/"):
            world_id = path.split("/")[3]
            _reconcile_interrupted_generations(world_id)
            world = get_world(world_id)
            if world:
                world_dir = self._resolve_world_dir(world_id)
                if world_dir is None:
                    return
                # So the author is told what re-simulating would fill in
                # *before* they ask for it, not only in the run log.
                world["config_migration"] = _config_migration_note(world_dir)
                return self._send_json(world)
            return self._send_json({"error": "World not found"}, 404)

        elif path == "/api/generate/status":
            world_id = query.get("world_id", [""])[0]
            seed = query.get("seed", [""])[0]
            try:
                since = max(0, int(query.get("since", ["0"])[0]))
            except ValueError:
                since = 0
            idle = {"status": "idle", "logs": [], "log_total": 0, "progress": 0}
            with JOBS_LOCK:
                if world_id and world_id in JOBS:
                    job = JOBS[world_id]
                elif seed:
                    try:
                        sid = int(seed)
                    except ValueError:
                        sid = None
                    job = next((j for j in JOBS.values() if j.get("seed") == sid),
                               idle)
                else:
                    job = idle
                # Copy under the lock: the worker thread is appending to this
                # same dict, and json.dumps runs outside it.
                out = dict(job)
                logs = out.pop("logs", [])
                out["log_total"] = len(logs)
                # Send only what the client has not seen. A fourteen-minute run
                # otherwise re-sends its whole transcript once a second.
                out["logs"] = logs[since:] if since <= len(logs) else logs
                out["log_from"] = since if since <= len(logs) else 0
                if out.get("status") == "running" and out.get("started_at"):
                    out["elapsed"] = round(time.time() - out["started_at"], 1)
            return self._send_json(out)

        # -------------------------------------------------------------
        # Static Web UI Files
        # -------------------------------------------------------------
        if path == "/" or path == "/index.html":
            return self._send_index()
        elif path.startswith("/"):
            web_root = os.path.realpath(WEB_DIR)
            static_file = os.path.realpath(os.path.join(
                web_root, urllib.parse.unquote(path).lstrip("/")
            ))
            if not static_file.startswith(web_root + os.sep):
                return self._send_json({"error": "Invalid static path"}, 400)
            if os.path.exists(static_file) and os.path.isfile(static_file):
                return self._send_file(static_file)

        self.send_error(404, "Page Not Found")

    def _dispatch_post(self):
        if not self._authorize_mutation():
            return
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        content_len = self._content_length()
        if content_len is None:
            return
        if path == "/api/project-backup/import":
            if content_len <= 0:
                return self._send_json({"error": "Choose an .atlas project backup"}, 400)
            if content_len > 4 * 1024 * 1024 * 1024:
                return self._send_json({"error": "Project backup is larger than 4 GB"}, 413)
            os.makedirs(worlds_dir(), exist_ok=True)
            fd, upload_path = tempfile.mkstemp(
                prefix=".upload-", suffix=".atlas", dir=worlds_dir())
            try:
                remaining = content_len
                with os.fdopen(fd, "wb") as output:
                    while remaining:
                        chunk = self.rfile.read(min(1024 * 1024, remaining))
                        if not chunk:
                            raise ValueError("Project backup upload ended early")
                        output.write(chunk)
                        remaining -= len(chunk)
                from world.project_backup import import_project_backup
                imported = import_project_backup(upload_path, worlds_dir())
                rebuild_index()
                invalidate_search_index()
                world = get_world(imported["world_id"])
                return self._send_json({"world": world, **imported}, 201)
            except (OSError, ValueError, zipfile.BadZipFile) as exc:
                return self._send_json({"error": str(exc)}, 400)
            finally:
                try:
                    os.unlink(upload_path)
                except OSError:
                    pass
        if content_len > MAX_JSON_BODY_BYTES:
            return self._send_json(
                {"error": "Request body is larger than 36 MB"}, 413)
        body_bytes = self.rfile.read(content_len) if content_len > 0 else b"{}"
        try:
            body = json.loads(body_bytes.decode("utf-8")) if body_bytes else {}
        except (UnicodeDecodeError, ValueError):
            return self._send_json(
                {"error": "Request body is not valid JSON"}, 400)
        if not isinstance(body, dict):
            return self._send_json(
                {"error": "Request body must be a JSON object"}, 400)

        # -------------------------------------------------------------
        # API Scan Batch
        # -------------------------------------------------------------
        if path == "/api/geologic-history/run":
            try:
                seed = int(body.get("seed", 60613))
                height = max(48, min(180, int(body.get("height", 120))))
                duration = max(100.0, min(800.0, float(body.get("duration_myr", 420))))
                step = max(2.0, min(15.0, float(body.get("step_myr", 5))))
                snapshot_interval = max(
                    step, min(100.0, float(body.get("snapshot_interval_myr", 20))))
                if duration / step > 400:
                    raise ValueError("This run requests too many geological time steps")
                if duration / snapshot_interval > 80:
                    raise ValueError("This run requests too many timeline snapshots")
                plates = max(3, min(36, int(body.get("n_plates", 12))))
                continent_fraction = max(
                    0.08, min(0.65, float(body.get("continental_fraction", 0.36))))
                star_luminosity = max(
                    0.05, min(20.0, float(body.get("star_luminosity_solar", 1.0))))
                orbital_distance = max(
                    0.05, min(50.0, float(body.get("orbital_distance_au", 1.0))))
                cfg = dataclasses.replace(
                    CycleConfig(), seed=seed, width=height * 2, height=height,
                    duration_myr=duration, step_myr=step,
                    snapshot_interval_myr=snapshot_interval, n_plates=plates,
                    continental_fraction=continent_fraction,
                    star_luminosity_solar=star_luminosity,
                    orbital_distance_au=orbital_distance,
                    milankovitch_enabled=bool(
                        body.get("milankovitch_enabled", True)),
                    breakup_end_myr=duration * 0.36,
                    convergence_start_myr=duration * 0.46)
                cfg = with_tectonic_tempo(
                    cfg, str(body.get("tectonic_tempo", "measured")))

                history_id = f"history_{uuid.uuid4().hex[:12]}"
                history_dir = _history_dir(history_id)
                os.makedirs(history_dir, exist_ok=False)
                initial_mask = None
                mask_data = body.get("initial_mask")
                if mask_data:
                    if not isinstance(mask_data, str) or "," not in mask_data:
                        raise ValueError("initial continent drawing is not a valid image")
                    header, encoded = mask_data.split(",", 1)
                    if header != "data:image/png;base64":
                        raise ValueError("initial continent drawing must be a PNG")
                    raw = base64.b64decode(encoded, validate=True)
                    if len(raw) > 8 * 1024 * 1024:
                        raise ValueError("initial continent drawing is too large")
                    with Image.open(io.BytesIO(raw)) as image:
                        image.verify()
                    mask_path = os.path.join(history_dir, "initial_continent.png")
                    with open(mask_path, "wb") as handle:
                        handle.write(raw)
                    initial_mask = load_initial_mask(mask_path, cfg.width, cfg.height)

                history = GeologicCycle(cfg, initial_mask).run()
                selected_age = float(body.get("selected_age_myr", duration))
                manifest = save_history(
                    history, history_dir, selected_age_myr=selected_age,
                    render_frames=True)
                return self._send_json(_history_response(history_id, manifest), 201)
            except Exception as exc:
                return self._send_json({"error": str(exc)}, 400)

        if (path.startswith("/api/geologic-history/")
                and path.endswith("/select")):
            parts = path.strip("/").split("/")
            if len(parts) != 4:
                return self._send_json({"error": "Invalid geological history route"}, 404)
            try:
                history_id = urllib.parse.unquote(parts[2])
                history_dir = _history_dir(history_id)
                if not os.path.isdir(history_dir):
                    return self._send_json({"error": "Geological history not found"}, 404)
                foundation = select_saved_foundation(
                    history_dir, body.get("age_myr", 0))
                manifest = read_json(os.path.join(history_dir, "history.json"), {})
                return self._send_json({
                    "foundation": foundation,
                    "history": _history_response(history_id, manifest),
                })
            except Exception as exc:
                return self._send_json({"error": str(exc)}, 400)

        if path.startswith("/api/worlds/") and path.endswith("/travel/route"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            try:
                from world.travel import solve_travel_route
                result = solve_travel_route(
                    world_dir,
                    str(body.get("start_id") or ""),
                    str(body.get("end_id") or ""),
                    mode=str(body.get("mode") or "foot"),
                    season=str(body.get("season") or "annual"),
                    profile=str(body.get("profile") or "balanced"),
                    party_size=body.get("party_size") or 4,
                )
                return self._send_json(result)
            except FileNotFoundError as exc:
                return self._send_json({"error": str(exc)}, 404)
            except (OSError, KeyError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)

        if path.startswith("/api/trash/"):
            action = path[len("/api/trash/"):]
            from world.trash import (delete_trash_entry, empty_trash,
                                     restore_from_trash, trash_state)
            entry_id = str(body.get("entry_id") or "")
            try:
                if action == "restore":
                    result = restore_from_trash(entry_id)
                    rebuild_index()
                    invalidate_search_index()
                    return self._send_json({
                        **result, "world": get_world(result["world_id"]),
                        "trash": trash_state(),
                    })
                if action == "delete":
                    delete_trash_entry(entry_id)
                    return self._send_json({"trash": trash_state()})
                if action == "empty":
                    result = empty_trash()
                    return self._send_json({**result, "trash": trash_state()})
            except KeyError as exc:
                return self._send_json({"error": self._error_text(exc)}, 404)
            except (OSError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)
            return self._send_json({"error": "Unknown trash action"}, 404)

        if path == "/api/generate/cancel":
            world_id = str(body.get("world_id") or "")
            with JOBS_LOCK:
                job = JOBS.get(world_id)
                if not job:
                    return self._send_json({"error": "Active job not found"}, 404)
                if not job.get("cancellable"):
                    return self._send_json(
                        {"error": "This edit rebuild protects an existing world and cannot be cancelled mid-commit."},
                        409)
                if job.get("status") != "running":
                    return self._send_json({"status": job.get("status")})
                if body.get("mode") == "atlas" and job.get("atlas_phase"):
                    job["skip_remaining_atlas"] = True
                    job["current_step"] = "Finishing the current plate; remaining atlas sheets will be deferred…"
                    return self._send_json({
                        "status": "deferring_atlas", "world_id": world_id})
                job["cancel_requested"] = True
                job["current_step"] = "Cancellation requested; finishing the current safe unit…"
            return self._send_json({"status": "cancelling", "world_id": world_id})

        if path.startswith("/api/worlds/") and path.endswith("/atlas/render-variants"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            manifest = load_manifest(world_dir) or {}
            blocked = _atlas_source_missing_response(world_dir)
            if blocked:
                return self._send_json(blocked, 409)
            seed = _saved_world_seed(world_dir)
            if seed is None:
                return self._send_json({
                    "error": ("This world does not record the seed it was built "
                              "with, so its plates cannot be redrawn from it."),
                    "reason": "no_seed",
                }, 409)
            refresh_labels = bool(body.get("refresh_labels"))
            label_output = ("named" if refresh_labels else str(
                body.get("label_output") or "both").strip().lower())
            if label_output not in ("named", "unlabelled", "both"):
                return self._send_json({
                    "error": "Atlas lettering must be labeled, no labels, or both"
                }, 400)
            missing_only = bool(body.get("missing_only")) and not refresh_labels
            retry_quality = ("draft" if str(
                body.get("quality") or "").lower() == "draft" else "")
            preset = str(manifest.get("preset") or "balanced")
            with JOBS_LOCK:
                existing = JOBS.get(world_id)
                if existing and existing.get("status") == "running":
                    return self._send_json(
                        {"error": "This world already has an active job"}, 409)
                _retire_finished_jobs()
                JOBS[world_id] = _new_job(
                    world_id, seed, preset,
                    f"[   0.0s] redrawing atlas variants for {world_id}",
                    "Loading the saved atlas source…", cancellable=True)
            log_cb, progress_cb, _cancel_cb = _job_reporters(world_id)

            def run_atlas_variants():
                from world.deferred_atlas import render_saved_atlas_variants
                started = time.time()

                def stop_atlas():
                    with JOBS_LOCK:
                        job = JOBS.get(world_id)
                        return bool(job and (job.get("skip_remaining_atlas")
                                             or job.get("cancel_requested")))

                try:
                    result = render_saved_atlas_variants(
                        world_dir, label_output=label_output,
                        missing_only=missing_only,
                        progress_callback=progress_cb,
                        stop_callback=stop_atlas, log_callback=log_cb,
                        quality=retry_quality)
                    completed_count = int(
                        result.get("completed_plate_count") or 0)
                    requested_count = int(
                        result.get("requested_plate_count") or 0)
                    skipped_count = len(result.get("skipped") or [])
                    stopped = bool(result.get("stopped"))
                    refresh_complete = (
                        refresh_labels and not stopped
                        and completed_count == requested_count)
                    if refresh_complete:
                        update_manifest(world_dir, {"health": {
                            "maps_stale": False,
                            "reason": "Atlas labels match the current canon.",
                        }})
                    current = load_manifest(world_dir) or {}
                    record_revision(
                        world_dir, kind="atlas_render",
                        label=("Refreshed atlas labels" if refresh_labels else
                               "Created atlas lettering variants"),
                        resolved_config=read_json(
                            os.path.join(world_dir, "world_config.json"), {}),
                        brief=current.get("brief"),
                        extra={"atlas_render": result.get("atlas_render"),
                               "label_output": label_output,
                               "missing_only": missing_only},
                    )
                    with JOBS_LOCK:
                        job = JOBS[world_id]
                        job["status"] = "completed"
                        job["progress"] = 100
                        job["elapsed"] = round(time.time() - started, 1)
                        job["eta"] = 0
                        job["atlas_phase"] = False
                        job["current_step"] = (
                            "Atlas redraw paused; completed sheets were kept"
                            if stopped else
                            "Atlas labels now match the current canon"
                            if refresh_complete else
                            f"Updated {completed_count} atlas plate"
                            f"{'s' if completed_count != 1 else ''}; "
                            f"{skipped_count} already complete")
                        job["outputs"] = {
                            "atlas_requested": True,
                            "atlas_render": result.get("atlas_render") or {},
                        }
                except Exception as exc:
                    import traceback
                    with JOBS_LOCK:
                        job = JOBS[world_id]
                        job["status"] = "failed"
                        job["error"] = str(exc)
                        job["eta"] = None
                        job["atlas_phase"] = False
                        job["current_step"] = f"Atlas redraw failed: {exc}"
                        job["logs"].append(f"[ERROR] {traceback.format_exc()}")

            threading.Thread(target=run_atlas_variants, daemon=True).start()
            return self._send_json({"status": "started", "world_id": world_id})

        if path.startswith("/api/worlds/") and path.endswith("/atlas/render-unlabelled"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            manifest = load_manifest(world_dir) or {}
            blocked = _atlas_source_missing_response(world_dir)
            if blocked:
                return self._send_json(blocked, 409)
            seed = _saved_world_seed(world_dir)
            if seed is None:
                return self._send_json({
                    "error": ("This world does not record the seed it was built "
                              "with, so its plates cannot be redrawn from it."),
                    "reason": "no_seed",
                }, 409)
            preset = str(manifest.get("preset") or "balanced")
            with JOBS_LOCK:
                existing = JOBS.get(world_id)
                if existing and existing.get("status") == "running":
                    return self._send_json(
                        {"error": "This world already has an active job"}, 409)
                _retire_finished_jobs()
                JOBS[world_id] = _new_job(
                    world_id, seed, preset,
                    f"[   0.0s] creating the no-label world plate for {world_id}",
                    "Loading the saved atlas source…", cancellable=False)
            log_cb, progress_cb, _cancel_cb = _job_reporters(world_id)

            def run_unlabelled_atlas():
                from world.deferred_atlas import render_unlabelled_world_plate
                started = time.time()
                try:
                    result = render_unlabelled_world_plate(
                        world_dir, progress_callback=progress_cb,
                        log_callback=log_cb)
                    log_cb("created plates/00-world-unlabelled.png")
                    current = load_manifest(world_dir) or {}
                    record_revision(
                        world_dir, kind="atlas_render",
                        label="Created no-label world plate",
                        resolved_config=read_json(
                            os.path.join(world_dir, "world_config.json"), {}),
                        brief=current.get("brief"),
                        extra={"atlas_render": result.get("atlas_render")},
                    )
                    with JOBS_LOCK:
                        job = JOBS[world_id]
                        job["status"] = "completed"
                        job["progress"] = 100
                        job["elapsed"] = round(time.time() - started, 1)
                        job["eta"] = 0
                        job["current_step"] = "The no-label world plate is ready"
                        job["outputs"] = {
                            "atlas_requested": True,
                            "atlas_render": result.get("atlas_render") or {},
                        }
                except Exception as exc:
                    import traceback
                    with JOBS_LOCK:
                        job = JOBS[world_id]
                        job["status"] = "failed"
                        job["error"] = str(exc)
                        job["eta"] = None
                        job["current_step"] = f"No-label plate failed: {exc}"
                        job["logs"].append(f"[ERROR] {traceback.format_exc()}")

            threading.Thread(target=run_unlabelled_atlas, daemon=True).start()
            return self._send_json({"status": "started", "world_id": world_id})

        if path.startswith("/api/worlds/") and path.endswith("/atlas/render-deferred"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            manifest = load_manifest(world_dir) or {}
            blocked = _atlas_source_missing_response(world_dir)
            if blocked:
                return self._send_json(blocked, 409)
            seed = _saved_world_seed(world_dir)
            if seed is None:
                return self._send_json({
                    "error": ("This world does not record the seed it was built "
                              "with, so its plates cannot be redrawn from it."),
                    "reason": "no_seed",
                }, 409)
            preset = str(manifest.get("preset") or "balanced")
            # A plate deferred for want of memory would fail identically if it
            # were retried at the size that already failed, so the retry can
            # ask for Draft.
            retry_quality = ("draft" if str(body.get("quality") or "").lower() == "draft"
                             else "")
            label_output = str(body.get("label_output") or "").strip().lower()
            if label_output and label_output not in (
                    "named", "unlabelled", "both"):
                return self._send_json({
                    "error": "Atlas lettering must be labeled, no labels, or both"
                }, 400)
            with JOBS_LOCK:
                existing = JOBS.get(world_id)
                if existing and existing.get("status") == "running":
                    return self._send_json({"error": "This world already has an active job"}, 409)
                _retire_finished_jobs()
                JOBS[world_id] = _new_job(
                    world_id, seed, preset,
                    f"[   0.0s] resuming deferred atlas plates for {world_id}"
                    + (" at draft quality" if retry_quality else ""),
                    "Loading the saved atlas source…", cancellable=True)
            log_cb, progress_cb, _cancel_cb = _job_reporters(world_id)

            def run_deferred_atlas():
                from world.deferred_atlas import render_deferred_atlas
                started = time.time()

                def stop_atlas():
                    with JOBS_LOCK:
                        job = JOBS.get(world_id)
                        return bool(job and (job.get("skip_remaining_atlas")
                                             or job.get("cancel_requested")))

                try:
                    result = render_deferred_atlas(
                        world_dir, progress_callback=progress_cb,
                        stop_callback=stop_atlas, log_callback=log_cb,
                        quality=retry_quality, label_output=label_output)
                    remaining = len(result.get("deferred") or [])
                    completed_count = int(result.get("completed_plate_count") or 0)
                    log_cb(
                        f"rendered {completed_count} deferred plate"
                        f"{'s' if completed_count != 1 else ''}; "
                        f"{remaining} remaining")
                    current = load_manifest(world_dir) or {}
                    record_revision(
                        world_dir, kind="atlas_render",
                        label="Rendered deferred atlas plates",
                        resolved_config=read_json(
                            os.path.join(world_dir, "world_config.json"), {}),
                        brief=current.get("brief"),
                        extra={"atlas_render": result.get("atlas_render")},
                    )
                    with JOBS_LOCK:
                        job = JOBS[world_id]
                        job["status"] = "completed"
                        job["progress"] = 100
                        job["elapsed"] = round(time.time() - started, 1)
                        job["eta"] = 0
                        job["atlas_phase"] = False
                        job["current_step"] = (
                            f"Atlas paused with {remaining} plates remaining"
                            if remaining else "All requested atlas plates are ready")
                        job["outputs"] = {
                            "atlas_requested": True,
                            "atlas_render": result.get("atlas_render") or {},
                        }
                except Exception as exc:
                    import traceback
                    with JOBS_LOCK:
                        job = JOBS[world_id]
                        job["status"] = "failed"
                        job["error"] = str(exc)
                        job["eta"] = None
                        job["atlas_phase"] = False
                        job["current_step"] = f"Deferred atlas failed: {exc}"
                        job["logs"].append(f"[ERROR] {traceback.format_exc()}")

            threading.Thread(target=run_deferred_atlas, daemon=True).start()
            return self._send_json({"status": "started", "world_id": world_id})

        if path == "/api/scan":
            seeds = body.get("seeds", [60613])
            preset = body.get("preset", "balanced")
            width = body.get("width", 240)
            height = body.get("height", 120)
            overrides = body.get("overrides", None)
            
            results = scan_batch(seeds, preset=preset, width=width, height=height, overrides=overrides)
            return self._send_json({"results": results})

        elif path == "/api/search":
            return self._send_json(search_candidates(
                body.get("brief"),
                count=body.get("count", 6),
                budget=body.get("budget", 30),
                search_seed=body.get("search_seed", 60613),
                width=body.get("width", 240),
                height=body.get("height", 120),
                expert_overrides=body.get("overrides") or {},
                taste_profile=body.get("taste_profile") or {},
            ))

        elif path == "/api/variations":
            parent_seed, ok = self._number_field(body, "parent_seed", 60613)
            if not ok:
                return
            return self._send_json(controlled_variations(
                parent_seed, body.get("brief"),
                count=body.get("count", 24),
                width=body.get("width", 240),
                height=body.get("height", 120),
                expert_overrides=body.get("overrides") or {},
                taste_profile=body.get("taste_profile") or {},
            ))

        # -------------------------------------------------------------
        # API Single Preview
        # -------------------------------------------------------------
        elif path.startswith("/api/worlds/") and path.endswith(
                "/nation-brief/check"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            try:
                from world.nation_brief import check as check_brief
                return self._send_json(
                    check_brief(world_dir, body.get("brief") or body))
            except FileNotFoundError as exc:
                return self._send_json({"error": str(exc)}, 404)
            except (OSError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)

        elif path.startswith("/api/worlds/") and path.endswith(
                "/nation-brief"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            try:
                from world.nation_brief import save_brief
                saved = save_brief(world_dir, body.get("brief") or body)
            except (OSError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)
            return self._send_json({"brief": saved, "saved": True,
                                    "note": "Re-simulate this world to place "
                                            "the realms it describes."})

        elif path.startswith("/api/worlds/") and path.endswith(
                "/climate-compare"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            try:
                from world.climate_lab import compare_climate
                return self._send_json(compare_climate(
                    world_dir, body.get("changes") or {}))
            except FileNotFoundError as exc:
                return self._send_json({"error": str(exc)}, 404)
            except (OSError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)

        elif path.startswith("/api/worlds/") and path.endswith(
                "/climate-review"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            try:
                from world.climate_lab import review_bundle
                bundle = review_bundle(
                    world_dir, body.get("locations") or [],
                    body.get("note") or "")
            except FileNotFoundError as exc:
                return self._send_json({"error": str(exc)}, 404)
            except (OSError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)
            # Written beside the world so the author chooses what to share.
            # Nothing leaves this machine.
            target = os.path.join(world_dir, "climate_review.json")
            atomic_write_json(target, bundle)
            return self._send_json({"written": "climate_review.json",
                                    "review": bundle})

        elif path.startswith("/api/worlds/") and (
                path.endswith("/render-studio/plan")
                or path.endswith("/render-studio/preview")
                or path.endswith("/render-studio/render")):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            from world import render_studio as render_studio_mod

            options = {
                "resolution": body.get("resolution") or "4k",
                "base": body.get("base") or "full",
                "layers": body.get("layers"),
                "textures": body.get("textures") or {},
                "detail": float(body.get("detail") or 0.0),
            }
            try:
                render_plan = render_studio_mod.plan(world_dir, **options)
            except FileNotFoundError as exc:
                return self._send_json({"error": str(exc)}, 404)
            except (OSError, TypeError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)
            public = {key: value for key, value in render_plan.items()
                      if not key.startswith("_")}

            if path.endswith("/render-studio/plan"):
                return self._send_json(public)

            if path.endswith("/render-studio/preview"):
                # Small enough to answer inside the request, and drawn through
                # the same code as the real sheet so it cannot flatter it.
                # Beside the renders it previews, not loose in the world
                # folder: it is scratch, and world folders are the project.
                preview_dir = render_studio_mod.renders_dir(world_dir)
                os.makedirs(preview_dir, exist_ok=True)
                target = os.path.join(preview_dir, "_preview.png")
                try:
                    render_studio_mod.preview(world_dir, target, width=1024,
                                              **options)
                except (OSError, ValueError) as exc:
                    return self._send_json({"error": str(exc)}, 400)
                return self._send_file(target, content_type="image/png")

            with RENDER_JOBS_LOCK:
                running = RENDER_JOBS.get(world_id)
                if running and running.get("status") == "running":
                    return self._send_json({
                        "error": "This world is already being rendered.",
                        "status": "render_in_progress"}, 409)

            name = render_studio_mod.render_dirname(
                render_plan["base"], render_plan["resolution"]["width"])
            try:
                out_dir = render_studio_mod.resolve_render(world_dir, name)
            except ValueError as exc:
                return self._send_json({"error": str(exc)}, 400)

            with RENDER_JOBS_LOCK:
                RENDER_JOBS[world_id] = {
                    "status": "running", "progress": 0, "name": name,
                    "current_step": "Preparing", "error": "",
                    "statement": render_plan["honesty"]["statement"],
                }

            def run_render_job():
                started = time.time()

                def report(done, total, message):
                    with RENDER_JOBS_LOCK:
                        job = RENDER_JOBS.get(world_id)
                        if job is not None:
                            job["progress"] = int(done * 100 / max(total, 1))
                            job["current_step"] = message

                try:
                    manifest = render_studio_mod.render(
                        world_dir, out_dir, plan=render_plan, progress=report)
                    with RENDER_JOBS_LOCK:
                        RENDER_JOBS[world_id] = {
                            "status": "completed", "progress": 100,
                            "name": name, "error": "",
                            "current_step": (
                                f"Finished in {time.time() - started:.1f}s"),
                            "statement": manifest["honesty"]["statement"],
                            "manifest": manifest,
                        }
                except Exception as exc:  # reported, never swallowed
                    with RENDER_JOBS_LOCK:
                        RENDER_JOBS[world_id] = {
                            "status": "failed", "progress": 0, "name": name,
                            "error": str(exc),
                            "current_step": "Render failed",
                        }

            threading.Thread(target=run_render_job, daemon=True).start()
            return self._send_json({
                "status": "started", "name": name,
                "tiles": render_plan["tiles"],
                "honesty": render_plan["honesty"],
                "empty_layers": render_plan["empty_layers"]})

        elif path.startswith("/api/worlds/") and (
                path.endswith("/tester-report/preview")
                or path.endswith("/tester-report/write")):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            from world import tester_report as tester_report_mod

            def _coordinate(key):
                raw = body.get(key)
                if raw in (None, ""):
                    return None
                try:
                    value = float(raw)
                except (TypeError, ValueError):
                    return None
                return value if math.isfinite(value) else None

            share = body.get("share")
            share = share if isinstance(share, dict) else {}
            try:
                report = tester_report_mod.build(
                    world_dir,
                    expected=body.get("expected") or "",
                    observed=body.get("observed") or "",
                    steps=body.get("steps") or "",
                    latitude=_coordinate("latitude"),
                    longitude=_coordinate("longitude"),
                    layer=body.get("layer") or "",
                    checklist_id=body.get("checklist") or "",
                    answers=body.get("answers") or {},
                    share={key: bool(value) for key, value in share.items()})
            except FileNotFoundError as exc:
                return self._send_json({"error": str(exc)}, 404)
            except (OSError, TypeError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)

            if path.endswith("/tester-report/preview"):
                # Read it before you write it: the whole privacy claim rests on
                # the tester being able to see exactly what was collected.
                return self._send_json({
                    "report": report,
                    "markdown": tester_report_mod.to_markdown(report)})

            try:
                written = tester_report_mod.write(
                    world_dir, report, screenshot=body.get("screenshot") or None)
            except (OSError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)
            return self._send_json({
                "name": written["name"], "files": written["files"],
                "markdown": written["markdown"],
                "folder": f"{tester_report_mod.REPORTS_DIRNAME}/{written['name']}"})

        elif path == "/api/edit-plan":
            # What a batch of pending edits would rebuild, what it provably
            # leaves alone, what it costs today, and what it would cost if
            # Atlas could rebuild from partway through. Read-only: nothing here
            # applies an edit.
            edits = body.get("edits")
            if edits is not None and not isinstance(edits, dict):
                return self._send_json(
                    {"error": "Pending edits must be an object"}, 400)
            fields = body.get("settings_fields")
            if fields is not None and not isinstance(fields, list):
                return self._send_json(
                    {"error": "Settings fields must be a list"}, 400)
            quick = bool(body.get("quick"))
            grid = _studio_grid(CONFIG, quick)
            from world.build_history import load as load_build_history
            from world.edit_plan import plan as edit_plan
            return self._send_json(edit_plan(
                edits or {},
                settings_fields=[str(f) for f in (fields or [])],
                history=load_build_history(),
                width=grid[0], height=grid[1],
                quick=quick, atlas=bool(body.get("atlas"))))

        elif path == "/api/creation-checklist":
            # The same five steps, plus what the author has actually answered:
            # their settings, which steps they have opened, and the shape of
            # the run — which is what the summaries and the estimate are about.
            values = body.get("values")
            if values is not None and not isinstance(values, dict):
                return self._send_json(
                    {"error": "Settings values must be an object"}, 400)
            visited = body.get("visited")
            if visited is not None and not isinstance(visited, list):
                return self._send_json(
                    {"error": "Visited steps must be a list"}, 400)
            atlas_options = body.get("atlas_options")
            if atlas_options is not None and not isinstance(atlas_options, dict):
                return self._send_json(
                    {"error": "Atlas options must be an object"}, 400)
            preset = body.get("preset") or None
            cfg = get_preset_config(preset) if preset else CONFIG
            from world.build_history import load as load_build_history
            from world.creation_checklist import plan as checklist_plan
            quick = bool(body.get("quick"))
            grid = _studio_grid(cfg, quick)
            return self._send_json(checklist_plan(
                path_id=str(body.get("path") or ""),
                purpose_id=str(body.get("purpose") or ""),
                values=values or {},
                preset_config=cfg,
                quick=quick,
                atlas=bool(body.get("atlas")),
                atlas_options=atlas_options or {},
                history=load_build_history(),
                visited=[str(v) for v in (visited or [])],
                width=grid[0], height=grid[1],
                storage_path=worlds_dir()))

        elif path == "/api/settings-help":
            # The same description as the GET, plus the author's current sheet
            # so a gated setting can say it is switched off *now* rather than
            # merely switchable — and so the resolved-value summary can tell a
            # preset's choice apart from the author's.
            preset = body.get("preset") or None
            values = body.get("values")
            if values is not None and not isinstance(values, dict):
                return self._send_json(
                    {"error": "Settings values must be an object"}, 400)
            cfg = get_preset_config(preset) if preset else CONFIG
            from world.setting_help import describe as describe_settings
            from world.setting_preview import previewable
            payload = describe_settings(cfg, values=values)
            payload["preset"] = preset or "balanced"
            payload["previewable"] = previewable()
            return self._send_json(payload)

        elif path == "/api/import-workshop/inspect":
            # A data URL, the same shape the heightfield picker already
            # produces, so the workshop reads what the client already sends.
            payload = body.get("data_url") or ""
            _, _, encoded = str(payload).partition(",")
            try:
                raw = base64.b64decode(encoded or "", validate=False)
            except (ValueError, binascii.Error):
                return self._send_json(
                    {"error": "That upload could not be decoded"}, 400)
            try:
                from world.import_workshop import (inspect as inspect_source,
                                                   json_safe)
                result = inspect_source(
                    raw, body.get("filename") or "",
                    body.get("operations") or [],
                    kind=body.get("kind") or "",
                    sea_level=float(body.get("sea_level", 0.5)),
                    ocean_sensitivity=float(body.get(
                        "ocean_sensitivity", 0.22)),
                    intents=body.get("intents") or [])
            except (TypeError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)
            return self._send_json(json_safe(result))

        elif path == "/api/planet-classes/resolve":
            # Compose the two decisions an author actually makes, and report
            # where a geography's request lost to the planet's.
            from world.planet_classes import resolve as resolve_planet
            try:
                return self._send_json(resolve_planet(
                    str(body.get("planet_profile") or "earthlike"),
                    str(body.get("geography") or "balanced")))
            except ValueError as exc:
                return self._send_json({"error": str(exc)}, 400)

        elif path == "/api/tectonic-director/preflight":
            # What this intent would do, and what it already cannot do, before
            # a ten-minute simulation discovers it.
            from world.tectonic_director import preflight

            def _count(key, default=0):
                try:
                    return max(0, int(body.get(key) or default))
                except (TypeError, ValueError):
                    return default

            try:
                return self._send_json(preflight(
                    body.get("tectonic_intent"),
                    n_plates=_count("n_plates"),
                    n_cratons=_count("n_cratons"),
                    n_hotspots=_count("n_hotspots")))
            except (TypeError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)

        elif path == "/api/tectonic-intent/check":
            # Validate an intent and say what it would pin, before a build.
            from world.tectonic_intent import describe, is_empty, normalise
            document = body.get("tectonic_intent")
            intent = normalise(document if isinstance(document, dict) else body)
            return self._send_json({
                "intent": intent,
                "empty": is_empty(intent),
                "summary": describe(intent),
            })

        elif path == "/api/preview":
            seed, ok = self._number_field(body, "seed", 60613)
            if not ok:
                return
            preset = body.get("preset", "balanced")
            width = body.get("width", 720)
            height = body.get("height", 360)
            overrides = body.get("overrides", None)
            brief = body.get("brief") if isinstance(body.get("brief"), dict) else None
            if brief:
                cfg, resolved, messages = compile_brief(
                    brief, seed=seed, width=width, height=height,
                    expert_overrides=overrides or {})
                preset = resolved["topology"]["archetype"]
                # ``generate_preview`` owns grid replacement; pass every other
                # resolved value so the preview matches the committed recipe.
                resolved_values = {field.name: getattr(cfg, field.name)
                                   for field in dataclasses.fields(cfg)
                                   if field.name not in ("seed", "width", "height", "out_dir")}
                preview = generate_preview(seed, preset=preset, width=width,
                                           height=height, overrides=resolved_values)
                preview["contract"] = evaluate_brief_contract(
                    brief, preview["metrics"])
                preview["story_affordances"] = story_affordances(
                    preview["metrics"], preset, brief.get("avoid"))
                preview["brief_messages"] = messages
            else:
                preview = generate_preview(seed, preset=preset, width=width,
                                           height=height, overrides=overrides)
            return self._send_json(preview)

        # -------------------------------------------------------------
        # API Generate Full World (Background Thread)
        # -------------------------------------------------------------
        elif path == "/api/generate":
            seed, ok = self._number_field(body, "seed", 60613)
            if not ok:
                return
            preset = body.get("preset", "balanced")
            atlas = bool(body.get("atlas", True))
            raw_atlas_options = body.get("atlas_options") or {}
            village_label_density = None
            if "village_label_density" in raw_atlas_options:
                try:
                    village_label_density = max(0.0, min(
                        1.0, float(raw_atlas_options["village_label_density"])))
                except (TypeError, ValueError):
                    return self._send_json(
                        {"error": "Atlas village-label density must be between 0 and 1"},
                        400)
            if "label_profile" in raw_atlas_options:
                label_profile = str(
                    raw_atlas_options["label_profile"]).strip().lower()
            elif village_label_density is not None:
                # Compatibility for a cached pre-profile Studio client.
                label_profile = ("quiet" if village_label_density <= 0.3 else
                                 "reference" if village_label_density >= 0.8 else
                                 "balanced")
            else:
                label_profile = "balanced"
            if label_profile not in ("quiet", "balanced", "reference"):
                return self._send_json(
                    {"error": "Atlas label profile must be quiet, balanced, or reference"},
                    400)
            label_output = str(raw_atlas_options.get(
                "label_output", "both")).strip().lower()
            if label_output not in ("named", "unlabelled", "both"):
                return self._send_json({
                    "error": "Atlas lettering must be labeled, no labels, or both"
                }, 400)
            raw_lake_profile = str(raw_atlas_options.get(
                "lake_profile", "balanced")).strip().lower()
            if raw_lake_profile not in (
                    "all", "scientific", "balanced", "major"):
                return self._send_json({
                    "error": "Lake detail must be scientific, balanced, or major"
                }, 400)
            from world.lake_display import normalise_lake_display_profile
            lake_profile = normalise_lake_display_profile(raw_lake_profile)
            atlas_options = {
                "quality": ("draft" if raw_atlas_options.get("quality") == "draft"
                            else "publication"),
                "include_world": bool(raw_atlas_options.get("include_world", True)),
                "include_continents": bool(raw_atlas_options.get("include_continents", True)),
                "include_regions": bool(raw_atlas_options.get("include_regions", True)),
                "label_output": label_output,
                "label_profile": label_profile,
                "lake_profile": lake_profile,
                "village_label_density": village_label_density,
            }
            if atlas and not any(atlas_options[key] for key in (
                    "include_world", "include_continents", "include_regions")):
                return self._send_json(
                    {"error": "Choose at least one atlas sheet type or turn Illustrated atlas off"},
                    400)
            quick = bool(body.get("quick", False))
            world_name = body.get("name", "")
            user_overrides = body.get("overrides") or {}
            world_brief = body.get("brief") if isinstance(body.get("brief"), dict) else None
            foundation_history_id = str(body.get("foundation_history_id") or "")
            terrain_upload = body.get("terrain_import")
            terrain_bytes = None
            terrain_filename = ""
            terrain_source_bytes = None
            terrain_source_filename = ""
            terrain_preparation = None
            if terrain_upload:
                if foundation_history_id:
                    return self._send_json({
                        "error": "Choose either a heightfield import or a selected deep-time era, not both"
                    }, 400)
                try:
                    if not isinstance(terrain_upload, dict):
                        raise ValueError("map upload is invalid")
                    data_url = str(terrain_upload.get("data_url") or "")
                    header, encoded = data_url.split(",", 1)
                    mime_extensions = {
                        "data:image/png;base64": ".png",
                        "data:image/jpeg;base64": ".jpg",
                        "data:image/tiff;base64": ".tiff",
                    }
                    extension = mime_extensions.get(header)
                    if not extension:
                        raise ValueError("map must be a PNG, JPEG, or TIFF image")
                    terrain_source_bytes = base64.b64decode(encoded, validate=True)
                    if len(terrain_source_bytes) > 24 * 1024 * 1024:
                        raise ValueError("map upload is larger than 24 MB")
                    with Image.open(io.BytesIO(terrain_source_bytes)) as image:
                        image.verify()
                        if image.width < 16 or image.height < 8:
                            raise ValueError("map image is too small")
                        if image.width * image.height > 80_000_000:
                            raise ValueError("map image has too many pixels")
                    interpretation = terrain_upload.get("interpretation")
                    if not isinstance(interpretation, dict) \
                            or not interpretation.get("confirmed"):
                        raise ValueError(
                            "Review the interpreted coastline and choose Use "
                            "this coastline before generating")
                    operations = interpretation.get("operations") or []
                    if not isinstance(operations, list):
                        raise ValueError("map cleanup operations must be a list")
                    from world.import_workshop import prepare_generation
                    terrain_preparation = prepare_generation(
                        terrain_source_bytes,
                        str(terrain_upload.get("name") or "source-map"),
                        operations,
                        kind=str(interpretation.get("kind") or ""),
                        sea_level=float(interpretation.get(
                            "sea_level", 0.5)),
                        ocean_sensitivity=float(interpretation.get(
                            "ocean_sensitivity", 0.22)))
                    terrain_preparation["report"]["source_sha256"] = (
                        hashlib.sha256(terrain_source_bytes).hexdigest())
                    terrain_bytes = terrain_preparation["data"]
                    terrain_filename = (
                        f"source_heightfield{terrain_preparation['extension']}")
                    terrain_source_filename = f"source_map_original{extension}"
                except (ValueError, TypeError, binascii.Error, OSError,
                        Image.DecompressionBombError) as exc:
                    return self._send_json({"error": str(exc)}, 400)
            # A nation brief may arrive inline, which is what makes it a
            # *pre*-generation brief: it is written into the new world before
            # the run rather than needing a world directory to exist first.
            nation_brief = None
            if isinstance(body.get("nation_brief"), dict):
                from world.nation_brief import normalise as normalise_brief
                candidate = normalise_brief(body["nation_brief"])
                if candidate["realms"]:
                    nation_brief = candidate

            # An intent may arrive inline, so a client never has to write a
            # file to place a plate seed or a shield.
            tectonic_intent = None
            if isinstance(body.get("tectonic_intent"), dict):
                from world.tectonic_intent import is_empty, normalise
                candidate = normalise(body["tectonic_intent"])
                if not is_empty(candidate):
                    tectonic_intent = candidate

            foundation_path = ""
            if foundation_history_id:
                try:
                    foundation_dir = _history_dir(foundation_history_id)
                    foundation_path = os.path.join(
                        foundation_dir, "selected_foundation.json")
                except ValueError as exc:
                    return self._send_json({"error": str(exc)}, 400)
                if not os.path.isfile(foundation_path):
                    return self._send_json(
                        {"error": "Select an era from that geological history first"}, 400)
            
            # A seed is a recipe input, not a project identity. Every commit
            # gets an opaque folder, so repeating a seed/preset is always safe.
            world_id = create_world_identity()
            out_dir = os.path.join(worlds_dir(), world_id)
            
            n_over = len(user_overrides)
            opening = (f"[   0.0s] starting seed {seed}, preset {preset}"
                       + (f", {n_over} custom setting{'' if n_over == 1 else 's'}"
                          if n_over else "")
                       + (", from selected deep-time era" if foundation_path else "")
                       + (", from confirmed imported map" if terrain_bytes else "")
                       + (", quick" if quick else "")
                       + ((f", with {atlas_options['quality']} atlas") if atlas else ""))
            with JOBS_LOCK:
                busy = generation_in_progress()
                if busy is not None:
                    other_id, job = busy
                    return self._send_json({
                        "error": ("Atlas builds one world at a time. "
                                  f"{other_id} is still running — wait for it "
                                  "to finish, or cancel it first."),
                        "world_id": other_id,
                        "current_step": job.get("current_step"),
                        "progress": job.get("progress"),
                        "status": "generation_in_progress"}, 409)
                _retire_finished_jobs()
                JOBS[world_id] = _new_job(world_id, seed, preset, opening,
                                          "Preparing the simulation…",
                                          cancellable=True)
            log_cb, progress_cb, cancel_cb = _job_reporters(world_id)

            def run_job():
                t0 = time.time()
                if world_brief:
                    cfg, resolved_brief, brief_messages = compile_brief(
                        world_brief, seed=seed, expert_overrides=user_overrides)
                    preset_name = resolved_brief["topology"]["archetype"]
                else:
                    cfg = get_preset_config(preset)
                    cfg = apply_dict_overrides(cfg, user_overrides)
                    cfg = dataclasses.replace(cfg, seed=seed)
                    resolved_brief = None
                    brief_messages = []
                    preset_name = preset
                if foundation_path:
                    cfg = dataclasses.replace(
                        cfg, geologic_foundation_path=foundation_path)
                cfg = dataclasses.replace(cfg, out_dir=out_dir)
                if nation_brief is not None:
                    from world.nation_brief import BRIEF_FILE
                    os.makedirs(out_dir, exist_ok=True)
                    atomic_write_json(os.path.join(out_dir, BRIEF_FILE),
                                      nation_brief)
                if tectonic_intent is not None:
                    os.makedirs(out_dir, exist_ok=True)
                    atomic_write_json(
                        os.path.join(out_dir, "tectonic_intent.json"),
                        tectonic_intent)
                    cfg = dataclasses.replace(
                        cfg, tectonic_intent_path="tectonic_intent.json")
                if terrain_bytes is not None:
                    cfg = dataclasses.replace(
                        cfg, terrain_heightmap_path=terrain_filename,
                        terrain_image_mode=terrain_preparation[
                            "terrain_image_mode"],
                        terrain_sea_level_fraction=terrain_preparation[
                            "terrain_sea_level_fraction"])
                cfg, quality_adjustments = enforce_studio_quality(
                    cfg, quick=quick)
                # This is a renderer policy shared by relief and illustrated
                # sheets, so it remains meaningful when the atlas itself is
                # disabled.
                cfg = dataclasses.replace(
                    cfg, lake_display_profile=atlas_options["lake_profile"])
                if atlas:
                    atlas_updates = {
                        "atlas_label_profile": atlas_options["label_profile"],
                    }
                    # Old clients may still send the former header value. It
                    # remains a compatible Advanced multiplier, but is no
                    # longer the product-level label policy.
                    if atlas_options["village_label_density"] is not None:
                        atlas_updates["atlas_village_label_density"] = (
                            atlas_options["village_label_density"])
                    cfg = dataclasses.replace(cfg, **atlas_updates)
                if atlas:
                    from world.generation_quality import apply_atlas_finish
                    cfg = apply_atlas_finish(cfg, atlas_options["quality"])
                for field, adjustment in quality_adjustments.items():
                    log_cb(
                        "[quality] "
                        f"{field} {adjustment['requested']} -> "
                        f"{adjustment['effective']} for the "
                        f"{adjustment['tier']} tier")
                if terrain_bytes is not None:
                    os.makedirs(out_dir, exist_ok=True)
                    terrain_path = os.path.join(out_dir, terrain_filename)
                    with open(terrain_path + ".tmp", "wb") as handle:
                        handle.write(terrain_bytes)
                    os.replace(terrain_path + ".tmp", terrain_path)
                    source_path = os.path.join(
                        out_dir, terrain_source_filename)
                    with open(source_path + ".tmp", "wb") as handle:
                        handle.write(terrain_source_bytes)
                    os.replace(source_path + ".tmp", source_path)
                    atomic_write_json(
                        os.path.join(out_dir, "terrain_import_recipe.json"),
                        terrain_preparation["report"])
                ensure_manifest(out_dir, world_id=world_id, seed=seed,
                                preset=preset_name,
                                name=world_name or f"World {seed}",
                                brief=resolved_brief, resolved_config=cfg,
                                project_status="generating")
                rebuild_index()
                if resolved_brief:
                    atomic_write_json(os.path.join(out_dir, "world_brief.json"),
                                      resolved_brief)
                for message in brief_messages:
                    log_cb(f"[brief:{message['level']}] {message['message']}")

                try:
                    def atlas_stop_cb():
                        with JOBS_LOCK:
                            job = JOBS.get(world_id)
                            return bool(job and job.get("skip_remaining_atlas"))

                    stats = build_world(cfg, atlas_enabled=atlas,
                                        log_callback=log_cb,
                                        progress_callback=progress_cb,
                                        cancel_callback=cancel_cb,
                                        atlas_plan=atlas_options,
                                        atlas_stop_callback=atlas_stop_cb,
                                        # Save the light renderer source and
                                        # exact plate framing for non-atlas
                                        # commits. Later atlas creation is a
                                        # render batch, not a simulation.
                                        prepare_deferred_atlas=not atlas)
                    archive_cfg = (dataclasses.replace(
                        cfg, geologic_foundation_path="geologic_foundation.json")
                        if foundation_path else cfg)
                    actual_name = (stats.get("names") or {}).get("world") or world_name or f"World {seed}"
                    
                    # Archive the FULL run's real measurements, not a low-res preview.
                    p = stats.get("planet", {})
                    landmasses = stats.get("landmasses", [])
                    conts = [lm for lm in landmasses if lm.get("area_km2", 0) >= 2.0e6]
                    reg_stats = {
                        "continent_count": len(conts),
                        "island_count": max(0, len(landmasses) - len(conts)),
                        "largest_continent_mkm2": round(landmasses[0]["area_km2"]/1e6, 2) if landmasses else 0.0,
                        "top_continents_mkm2": [round(lm["area_km2"]/1e6, 2) for lm in conts[:4]],
                        "total_land_mkm2": round(p.get("land_area_km2", 0)/1e6, 2),
                        "land_fraction_pct": round(p.get("land_fraction", 0)*100, 1),
                        "polar_land_pct": _pct(p.get("polar_land_fraction")),
                        "usable_land_pct": _pct(p.get("usable_land_fraction")),
                        "northern_hemisphere_pct": _pct(p.get("northern_land_fraction")),
                        "highest_peak_m": round(p.get("highest_point_m", 0)),
                        "deepest_trench_m": round(p.get("deepest_point_m", 0)),
                        # Which settings this world was actually built from.
                        # The full resolved config is in world_config.json; the
                        # overrides are kept here too so the library can show
                        # at a glance that a world is not a plain preset run.
                        "overrides": dict(user_overrides),
                        "quick": quick,
                        "quality": "quick" if quick else "full",
                        "quality_adjustments": quality_adjustments,
                    }
                    register_world(world_id, seed=seed, name=actual_name,
                                   preset=preset_name, stats=reg_stats,
                                   resolved_config=archive_cfg, brief=resolved_brief)
                    record_revision(
                        out_dir, kind="generation", label="Initial generation",
                        resolved_config=archive_cfg, brief=resolved_brief,
                        extra={"atlas": atlas, "atlas_options": atlas_options,
                               "atlas_render": stats.get("atlas_render"), "quick": quick,
                               "overrides": dict(user_overrides),
                               "quality_adjustments": quality_adjustments,
                               "geologic_history_id": foundation_history_id or None,
                               "terrain_import": (
                                   terrain_preparation["report"]
                                   if terrain_preparation else None)},
                    )
                    update_manifest(out_dir, {"project_status": "completed"})
                    rebuild_index()
                    
                    with JOBS_LOCK:
                        JOBS[world_id]["status"] = "completed"
                        JOBS[world_id]["progress"] = 100
                        JOBS[world_id]["elapsed"] = round(time.time() - t0, 1)
                        JOBS[world_id]["eta"] = 0
                        JOBS[world_id]["atlas_phase"] = False
                        JOBS[world_id]["outputs"] = {
                            "atlas_requested": atlas,
                            "atlas_render": stats.get("atlas_render") or {},
                        }
                        JOBS[world_id]["current_step"] = f"Finished in {time.time() - t0:.1f}s"
                except GenerationCancelled as exc:
                    # A new world is built in its own opaque folder. Move the
                    # incomplete folder to project-local trash so cancellation
                    # can never leave a half-world in the Library.
                    delete_world(world_id)
                    with JOBS_LOCK:
                        JOBS[world_id]["status"] = "cancelled"
                        JOBS[world_id]["error"] = str(exc)
                        JOBS[world_id]["elapsed"] = round(time.time() - t0, 1)
                        JOBS[world_id]["eta"] = None
                        JOBS[world_id]["current_step"] = "Cancelled safely; incomplete files moved to trash"
                        JOBS[world_id]["logs"].append("[cancelled] The run stopped at a safe pipeline boundary.")
                except Exception as e:
                    import traceback
                    err_msg = traceback.format_exc()
                    if os.path.isdir(out_dir):
                        try:
                            update_manifest(out_dir, {"project_status": "failed"})
                            rebuild_index()
                        except OSError:
                            pass
                    with JOBS_LOCK:
                        JOBS[world_id]["status"] = "failed"
                        JOBS[world_id]["error"] = str(e)
                        JOBS[world_id]["eta"] = None
                        JOBS[world_id]["current_step"] = f"Failed: {e}"
                        JOBS[world_id]["logs"].append(f"[ERROR] {err_msg}")

            thread = threading.Thread(target=run_job, daemon=True)
            thread.start()

            return self._send_json({"status": "started", "world_id": world_id, "seed": seed})

        elif path.startswith("/api/worlds/") and path.endswith("/migrate"):
            world_id = path.split("/")[3]
            migrated = migrate_legacy_world(world_id)
            if migrated:
                return self._send_json({"world": migrated})
            return self._send_json({"error": "World not found"}, 404)

        elif path.startswith("/api/worlds/") and path.endswith("/checkpoint"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            world = get_world(world_id)
            if not world or world.get("legacy"):
                return self._send_json(
                    {"error": "Open or safely adopt this world before checkpointing"}, 404)
            manifest = load_manifest(world_dir) or {}
            label = str(body.get("label") or "Author checkpoint").strip()[:120]
            revision = record_revision(
                world_dir, kind="checkpoint", label=label,
                resolved_config=read_json(
                    os.path.join(world_dir, "world_config.json"), {}),
                brief=manifest.get("brief"),
            )
            rebuild_index()
            return self._send_json({"revision": revision,
                                    "world": get_world(world_id)})

        elif (path.startswith("/api/worlds/") and "/revisions/" in path
              and path.endswith("/restore")):
            parts = path.split("/")
            world_id = parts[3]
            revision_id = parts[5] if len(parts) > 6 else ""
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            manifest = load_manifest(world_dir)
            if not manifest:
                return self._send_json({"error": "World not found"}, 404)
            if not any(item.get("id") == revision_id
                       for item in manifest.get("revisions", [])):
                return self._send_json({"error": "Revision not found"}, 404)
            seed = _saved_world_seed(world_dir)
            if seed is None:
                # Restoring re-runs the whole cascade. Without the world's own
                # seed that would rebuild a different planet under the same
                # name, which is worse than declining to restore at all.
                return self._send_json({
                    "error": ("This world does not record the seed it was built "
                              "with, so a revision cannot be restored without "
                              "rebuilding a different world."),
                    "reason": "no_seed",
                }, 409)
            preset = manifest.get("preset") or "balanced"
            with JOBS_LOCK:
                _retire_finished_jobs()
                JOBS[world_id] = _new_job(
                    world_id, seed, preset,
                    f"[   0.0s] restoring {revision_id} into {world_id}",
                    "Checkpointing the current canon…")
            log_cb, progress_cb, cancel_cb = _job_reporters(world_id)

            def run_restore_job():
                from world.override import resimulate_with_overrides
                t0 = time.time()
                try:
                    current = load_manifest(world_dir) or {}
                    record_revision(
                        world_dir, kind="pre_restore", label=f"Before restoring {revision_id}",
                        resolved_config=read_json(
                            os.path.join(world_dir, "world_config.json"), {}),
                        brief=current.get("brief"),
                    )
                    restored = restore_revision_files(world_dir, revision_id)
                    log_cb(f"restored {len(restored['files'])} authoritative files from {revision_id}")
                    resimulate_with_overrides(
                        world_id, seed, preset, {}, log_callback=log_cb,
                        progress_callback=progress_cb,
                        cancel_callback=cancel_cb)
                    restored_brief = read_json(
                        os.path.join(world_dir, "world_brief.json"), None)
                    record_revision(
                        world_dir, kind="restore", label=f"Restored {revision_id}",
                        resolved_config=read_json(
                            os.path.join(world_dir, "world_config.json"), {}),
                        brief=restored_brief,
                        extra={"restored_from": revision_id},
                    )
                    with JOBS_LOCK:
                        JOBS[world_id]["status"] = "completed"
                        JOBS[world_id]["progress"] = 100
                        JOBS[world_id]["elapsed"] = round(time.time() - t0, 1)
                        JOBS[world_id]["current_step"] = f"Restored {revision_id}"
                except GenerationCancelled as exc:
                    with JOBS_LOCK:
                        JOBS[world_id]["status"] = "cancelled"
                        JOBS[world_id]["error"] = str(exc)
                        JOBS[world_id]["elapsed"] = round(time.time() - t0, 1)
                        JOBS[world_id]["eta"] = None
                        JOBS[world_id]["current_step"] = "Restore cancelled"
                        JOBS[world_id]["logs"].append("[cancelled] Restore stopped at a safe pipeline boundary.")
                except Exception as exc:
                    import traceback
                    with JOBS_LOCK:
                        JOBS[world_id]["status"] = "failed"
                        JOBS[world_id]["error"] = str(exc)
                        JOBS[world_id]["logs"].append(f"[ERROR] {traceback.format_exc()}")

            threading.Thread(target=run_restore_job, daemon=True).start()
            return self._send_json({"status": "started", "world_id": world_id,
                                    "revision": revision_id})

        elif path.startswith("/api/worlds/") and path.endswith(
                "/erosion-lab/preview"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            try:
                from world.erosion_lab import preview as erosion_preview
                divisor = int(body.get("divisor") or 4)
                return self._send_json(erosion_preview(
                    world_dir, body.get("settings") or {}, divisor=divisor))
            except FileNotFoundError as exc:
                return self._send_json({"error": str(exc)}, 404)
            except (OSError, TypeError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)

        elif path.startswith("/api/worlds/") and path.endswith(
                "/erosion-lab/accept"):
            # Accepting is the only destructive step, and it is the ordinary
            # re-simulation path: the settings are merged into the world's own
            # config and the whole cascade runs again, exactly as a sculpt does.
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            from world.erosion_lab import overrides_for, revision_label

            settings = body.get("settings") or {}
            if not isinstance(settings, dict):
                return self._send_json(
                    {"error": "Erosion settings must be an object"}, 400)
            saved = read_json(os.path.join(world_dir, "world_config.json"), {})
            if not isinstance(saved, dict) or not saved:
                return self._send_json(
                    {"error": "This world has no saved configuration to "
                              "re-simulate from"}, 400)
            try:
                seed = int(saved.get("seed", body.get("seed", 60613)))
            except (TypeError, ValueError):
                return self._send_json({"error": "Seed must be a whole number"}, 400)
            manifest = load_manifest(world_dir) or {}
            preset = manifest.get("preset") or body.get("preset") or "balanced"
            label = revision_label(settings)

            with JOBS_LOCK:
                running = JOBS.get(world_id)
                if running and running.get("status") == "running":
                    return self._send_json({
                        "error": ("This project already has a job running. "
                                  "Wait for it to finish or cancel it first."),
                        "world_id": world_id,
                        "status": "generation_in_progress"}, 409)
                _retire_finished_jobs()
                JOBS[world_id] = _new_job(
                    world_id, seed, preset,
                    f"[   0.0s] re-simulating {world_id} — {label}", label)
            log_cb, progress_cb, cancel_cb = _job_reporters(world_id)

            updated = dict(saved)
            updated.update(overrides_for(settings))
            atomic_write_json(
                os.path.join(world_dir, "world_config.json"), updated)

            def run_erosion_job():
                from world.override import resimulate_with_overrides
                started = time.time()
                try:
                    resimulate_with_overrides(
                        world_id, seed, preset, {},
                        log_callback=log_cb, progress_callback=progress_cb,
                        cancel_callback=cancel_cb)
                    record_revision(
                        world_dir, kind="erosion", label=label,
                        resolved_config=read_json(
                            os.path.join(world_dir, "world_config.json"), {}),
                        brief=(load_manifest(world_dir) or {}).get("brief"),
                        extra={"erosion_settings": dict(settings)})
                    with JOBS_LOCK:
                        JOBS[world_id]["status"] = "completed"
                        JOBS[world_id]["progress"] = 100
                        JOBS[world_id]["current_step"] = (
                            f"Finished in {time.time() - started:.1f}s")
                except GenerationCancelled as exc:
                    with JOBS_LOCK:
                        JOBS[world_id]["status"] = "cancelled"
                        JOBS[world_id]["error"] = str(exc)
                        JOBS[world_id]["current_step"] = "Erosion run cancelled"
                except Exception as exc:
                    import traceback
                    with JOBS_LOCK:
                        JOBS[world_id]["status"] = "failed"
                        JOBS[world_id]["error"] = str(exc)
                        JOBS[world_id]["logs"].append(
                            f"[ERROR] {traceback.format_exc()}")

            threading.Thread(target=run_erosion_job, daemon=True).start()
            return self._send_json({"status": "started", "world_id": world_id,
                                    "label": label,
                                    "settings": overrides_for(settings)})

        elif path.startswith("/api/worlds/") and path.endswith(
                "/feature-civilization-operation"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            try:
                from world.feature_civilization import (
                    build_settlement_feature_operation,
                )
                payload = build_settlement_feature_operation(
                    world_dir,
                    body.get("feature_id"),
                    body.get("action"),
                    target_latitude=body.get("target_latitude"),
                    target_longitude=body.get("target_longitude"),
                    expected_revision=body.get("active_revision"),
                )
                return self._send_json(payload)
            except RuntimeError as exc:
                return self._send_json({"error": str(exc)}, 409)
            except FileNotFoundError as exc:
                return self._send_json({"error": str(exc)}, 409)
            except (KeyError, TypeError, ValueError) as exc:
                return self._send_json({"error": self._error_text(exc)}, 400)

        elif path.startswith("/api/worlds/") and path.endswith(
                "/feature-class-operation"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            try:
                from world.feature_classification import (
                    build_biome_feature_operation,
                )
                payload = build_biome_feature_operation(
                    world_dir,
                    body.get("feature_id"),
                    body.get("action"),
                    expected_revision=body.get("active_revision"),
                )
                return self._send_json(payload)
            except RuntimeError as exc:
                return self._send_json({"error": str(exc)}, 409)
            except FileNotFoundError as exc:
                return self._send_json({"error": str(exc)}, 409)
            except (KeyError, TypeError, ValueError) as exc:
                return self._send_json({"error": self._error_text(exc)}, 400)

        elif path.startswith("/api/worlds/") and path.endswith(
                "/feature-realm-operation"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            try:
                from world.feature_realm import build_realm_feature_operation
                payload = build_realm_feature_operation(
                    world_dir,
                    body.get("feature_id"),
                    body.get("action"),
                    expected_revision=body.get("active_revision"),
                )
                return self._send_json(payload)
            except RuntimeError as exc:
                return self._send_json({"error": str(exc)}, 409)
            except FileNotFoundError as exc:
                return self._send_json({"error": str(exc)}, 409)
            except (KeyError, TypeError, ValueError) as exc:
                return self._send_json({"error": self._error_text(exc)}, 400)

        elif path.startswith("/api/worlds/") and path.endswith(
                "/feature-fantasy-operation"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            try:
                from world.feature_fantasy import (
                    build_fantasy_feature_operation,
                )
                payload = build_fantasy_feature_operation(
                    world_dir,
                    body.get("feature_id"),
                    body.get("action"),
                    expected_revision=body.get("active_revision"),
                )
                return self._send_json(payload)
            except RuntimeError as exc:
                return self._send_json({"error": str(exc)}, 409)
            except FileNotFoundError as exc:
                return self._send_json({"error": str(exc)}, 409)
            except (KeyError, TypeError, ValueError) as exc:
                return self._send_json({"error": self._error_text(exc)}, 400)

        elif path.startswith("/api/worlds/") and path.endswith(
                "/feature-route-operation"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            try:
                from world.feature_routes import build_route_feature_operation
                payload = build_route_feature_operation(
                    world_dir,
                    body.get("feature_id"),
                    body.get("action"),
                    latitude=body.get("latitude"),
                    longitude=body.get("longitude"),
                    expected_revision=body.get("active_revision"),
                )
                return self._send_json(payload)
            except RuntimeError as exc:
                return self._send_json({"error": str(exc)}, 409)
            except FileNotFoundError as exc:
                return self._send_json({"error": str(exc)}, 409)
            except (KeyError, TypeError, ValueError) as exc:
                return self._send_json({"error": self._error_text(exc)}, 400)

        elif path.startswith("/api/worlds/") and path.endswith(
                "/feature-terrain-operation"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            try:
                from world.feature_terrain import (
                    build_feature_terrain_operation,
                )
                payload = build_feature_terrain_operation(
                    world_dir,
                    body.get("feature_id"),
                    body.get("action"),
                    amount_m=body.get("amount_m", 1200),
                    strength=body.get("strength", 0.8),
                    expected_revision=body.get("active_revision"),
                )
                return self._send_json(payload)
            except RuntimeError as exc:
                return self._send_json({"error": str(exc)}, 409)
            except FileNotFoundError as exc:
                return self._send_json({"error": str(exc)}, 409)
            except (KeyError, TypeError, ValueError) as exc:
                return self._send_json({"error": self._error_text(exc)}, 400)

        elif path.startswith("/api/worlds/") and path.endswith(
                "/sculpt-preview"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            # A body that carries the edits under some other name previewed
            # nothing and answered 200, so a mistyped field looked exactly like
            # a world the brushes did not touch. An empty body still means "no
            # pending edits", which is how the editor clears the overlay.
            if "elevation_nudges" not in body and any(
                    key != "active_revision" for key in body):
                return self._send_json({
                    "error": ("Pending terrain edits must be sent as "
                              "'elevation_nudges'."),
                    "received": sorted(str(key) for key in body),
                }, 400)
            try:
                from world.sculpt_preview import preview_world
                payload = preview_world(
                    world_dir,
                    world_id,
                    body.get("elevation_nudges", []),
                    expected_revision=body.get("active_revision"),
                )
                return self._send_json(payload)
            except RuntimeError as exc:
                # The client asked about a revision that is no longer active.
                # It will reload the project rather than drawing stale terrain.
                return self._send_json({"error": str(exc)}, 409)
            except FileNotFoundError as exc:
                return self._send_json({"error": str(exc)}, 409)
            except (KeyError, TypeError, ValueError) as exc:
                return self._send_json({"error": self._error_text(exc)}, 400)
            except (EOFError, OSError, zipfile.BadZipFile) as exc:
                return self._send_json({
                    "error": "The saved terrain could not be read for preview.",
                    "detail": str(exc),
                }, 422)

        elif (path.startswith("/api/worlds/")
              and path.endswith("/upgrade-resolution")):
            source_world_id = path.split("/")[3]
            source_dir = self._resolve_world_dir(source_world_id)
            if source_dir is None:
                return
            try:
                from world.resolution_upgrade import resolution_upgrade_plan
                upgrade_plan = resolution_upgrade_plan(source_dir)
                seed = _saved_world_seed(source_dir)
                if seed is None:
                    raise ValueError(
                        "This world does not record the seed needed for a full rebuild.")
                source_manifest = load_manifest(source_dir) or {}
                preset = str(source_manifest.get("preset") or "balanced")
            except (OSError, TypeError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 409)

            # A finer grid changes simulated results, so it gets a new opaque
            # project identity.  The Quick world remains an exact, untouched
            # fallback rather than being treated as a rendering cache.
            target_world_id = create_world_identity()
            target_dir = os.path.join(worlds_dir(), target_world_id)
            with JOBS_LOCK:
                busy = generation_in_progress()
                if busy is not None:
                    other_id, job = busy
                    return self._send_json({
                        "error": ("Atlas builds one world at a time. "
                                  f"{other_id} is still running — wait for it "
                                  "to finish, or cancel it first."),
                        "world_id": other_id,
                        "current_step": job.get("current_step"),
                        "status": "generation_in_progress",
                    }, 409)
                _retire_finished_jobs()
                JOBS[target_world_id] = _new_job(
                    target_world_id, seed, preset,
                    (f"[   0.0s] rebuilding {source_world_id} at full "
                     "simulation resolution"),
                    "Copying the saved world recipe…", cancellable=True)
            log_cb, progress_cb, cancel_cb = _job_reporters(target_world_id)

            def run_resolution_upgrade():
                from world.override import resimulate_with_overrides
                from world.resolution_upgrade import prepare_resolution_upgrade
                started = time.time()
                try:
                    _cfg, prepared = prepare_resolution_upgrade(
                        source_dir, target_dir, target_world_id)
                    log_cb(
                        "[upgrade] Quick project left untouched; rebuilding a "
                        "separate full-simulation project")
                    log_cb(
                        f"[upgrade] grid {prepared['source']['width']}x"
                        f"{prepared['source']['height']} -> "
                        f"{prepared['target']['width']}x"
                        f"{prepared['target']['height']}")
                    stats = resimulate_with_overrides(
                        target_world_id, seed, preset, {},
                        log_callback=log_cb, progress_callback=progress_cb,
                        cancel_callback=cancel_cb)
                    target_manifest = load_manifest(target_dir) or {}
                    update_manifest(target_dir, {
                        "name": prepared["target_name"],
                        "project_status": "completed",
                    })
                    record_revision(
                        target_dir, kind="resolution_upgrade",
                        label="Full-resolution rebuild",
                        resolved_config=read_json(
                            os.path.join(target_dir, "world_config.json"), {}),
                        brief=target_manifest.get("brief"),
                        extra={
                            "source_world_id": source_world_id,
                            "source_resolution": prepared["source"],
                            "target_resolution": prepared["target"],
                            "continuity_notice": prepared["notice"],
                        },
                    )
                    rebuild_index()
                    invalidate_search_index()
                    try:
                        from world.build_history import (directory_size,
                                                         record as record_build)
                        atlas_render = stats.get("atlas_render") or {}
                        record_build(
                            time.time() - started, quick=False,
                            atlas=bool(atlas_render.get("requested")),
                            width=prepared["target"]["width"],
                            height=prepared["target"]["height"],
                            samples_per_year=int(getattr(_cfg, "samples_per_year", 4)),
                            label_output=(atlas_render.get("selection") or {}).get(
                                "label_output", "both"),
                            requested_plate_count=int(
                                atlas_render.get("requested_count") or 0),
                            completed_plate_count=int(
                                atlas_render.get("completed_count") or 0),
                            atlas_source=os.path.isfile(os.path.join(
                                target_dir, "atlas_source.json")),
                            output_bytes=directory_size(target_dir),
                        )
                    except Exception:
                        pass
                    with JOBS_LOCK:
                        JOBS[target_world_id]["status"] = "completed"
                        JOBS[target_world_id]["progress"] = 100
                        JOBS[target_world_id]["elapsed"] = round(
                            time.time() - started, 1)
                        JOBS[target_world_id]["eta"] = 0
                        JOBS[target_world_id]["outputs"] = {
                            "resolution_upgrade": prepared,
                            "atlas_render": stats.get("atlas_render") or {},
                        }
                        JOBS[target_world_id]["current_step"] = (
                            f"Finished full-resolution rebuild in "
                            f"{time.time() - started:.1f}s")
                except GenerationCancelled as exc:
                    if os.path.isdir(target_dir):
                        delete_world(target_world_id)
                    with JOBS_LOCK:
                        JOBS[target_world_id]["status"] = "cancelled"
                        JOBS[target_world_id]["error"] = str(exc)
                        JOBS[target_world_id]["elapsed"] = round(
                            time.time() - started, 1)
                        JOBS[target_world_id]["eta"] = None
                        JOBS[target_world_id]["current_step"] = (
                            "Cancelled safely; the Quick project was not changed")
                        JOBS[target_world_id]["logs"].append(
                            "[cancelled] The incomplete full-resolution copy "
                            "was moved to trash.")
                except Exception as exc:
                    err_msg = traceback.format_exc()
                    if os.path.isdir(target_dir):
                        try:
                            update_manifest(target_dir, {"project_status": "failed"})
                            rebuild_index()
                        except OSError:
                            pass
                    with JOBS_LOCK:
                        JOBS[target_world_id]["status"] = "failed"
                        JOBS[target_world_id]["error"] = str(exc)
                        JOBS[target_world_id]["eta"] = None
                        JOBS[target_world_id]["current_step"] = f"Failed: {exc}"
                        JOBS[target_world_id]["logs"].append(
                            f"[ERROR] {err_msg}")

            threading.Thread(
                target=run_resolution_upgrade, daemon=True).start()
            return self._send_json({
                "status": "started",
                "world_id": target_world_id,
                "source_world_id": source_world_id,
                "seed": seed,
                "resolution_upgrade": upgrade_plan,
            })

        elif path.startswith("/api/worlds/") and path.endswith("/resimulate"):
            world_id = path.split("/")[3]
            # This was the one world-mutating endpoint that checked nothing.
            # An unvalidated id reached os.makedirs() inside the worker, so a
            # `..` segment ran a whole simulation into the project root, and
            # any unknown id silently created a phantom world.
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            try:
                seed = int(body.get("seed", 60613))
            except (TypeError, ValueError):
                return self._send_json({"error": "Seed must be a whole number"}, 400)
            preset = body.get("preset", "balanced")
            overrides = body.get("overrides") or {}
            if not isinstance(overrides, dict):
                return self._send_json(
                    {"error": "Sculpt overrides must be an object"}, 400)
            override_strategy = str(
                body.get("override_strategy") or "append").strip().lower()
            if override_strategy not in {"append", "replace"}:
                return self._send_json({
                    "error": "override_strategy must be append or replace",
                }, 400)

            # Replacing the durable operation list is safe only if the browser
            # edited the same revision that is still active on disk.  Without
            # this check, a second window or a restore could be overwritten by
            # an older draft that happens to finish later.
            manifest = load_manifest(world_dir) or {}
            current_revision = str(
                manifest.get("active_revision") or "legacy")
            expected_revision = body.get("active_revision")
            if override_strategy == "replace" and expected_revision is None:
                return self._send_json({
                    "error": ("Replacing applied edits requires the active "
                              "revision that was loaded in the editor."),
                    "active_revision": current_revision,
                }, 400)
            if (expected_revision is not None
                    and str(expected_revision) != current_revision):
                return self._send_json({
                    "error": ("This world changed after the edit list was "
                              "loaded. Reload it before applying changes."),
                    "expected_revision": str(expected_revision),
                    "active_revision": current_revision,
                }, 409)

            # Two re-simulations of one world write the same directory. Refuse
            # the second rather than letting them interleave.
            with JOBS_LOCK:
                running = JOBS.get(world_id)
                if running and running.get("status") == "running":
                    return self._send_json({
                        "error": ("This project already has a job running. "
                                  "Wait for it to finish or cancel it first."),
                        "world_id": world_id,
                        "status": "generation_in_progress",
                    }, 409)
                _retire_finished_jobs()
                JOBS[world_id] = _new_job(
                    world_id, seed, preset,
                    f"[   0.0s] re-simulating {world_id} with your edits",
                    "Applying sculpt edits…")
            log_cb, progress_cb, cancel_cb = _job_reporters(world_id)

            def run_resim_job():
                from world.override import resimulate_with_overrides
                t0 = time.time()
                try:
                    resimulate_with_overrides(world_id, seed, preset, overrides,
                                              log_callback=log_cb,
                                              progress_callback=progress_cb,
                                              cancel_callback=cancel_cb,
                                              merge_existing=(
                                                  override_strategy == "append"))
                    manifest = load_manifest(world_dir) or {}
                    record_revision(
                        world_dir, kind="sculpt", label="Terrain sculpt",
                        resolved_config=read_json(
                            os.path.join(world_dir, "world_config.json"), {}),
                        brief=manifest.get("brief"),
                        extra={
                            "operation_count": sum(
                                len(value) for value in overrides.values()
                                if isinstance(value, list)),
                            "override_strategy": override_strategy,
                        },
                    )
                    from world.diff import diff_world
                    try:
                        report = diff_world(world_dir)
                    except Exception:
                        report = ""
                    with JOBS_LOCK:
                        job = JOBS.get(world_id)
                        if job and report:
                            job["logs"].append("")
                            job["logs"].append("— continuity diff —")
                            for ln in report.splitlines():
                                job["logs"].append(ln)
                        JOBS[world_id]["status"] = "completed"
                        JOBS[world_id]["progress"] = 100
                        JOBS[world_id]["current_step"] = f"Finished in {time.time() - t0:.1f}s"
                except GenerationCancelled as exc:
                    with JOBS_LOCK:
                        JOBS[world_id]["status"] = "cancelled"
                        JOBS[world_id]["error"] = str(exc)
                        JOBS[world_id]["elapsed"] = round(time.time() - t0, 1)
                        JOBS[world_id]["eta"] = None
                        JOBS[world_id]["current_step"] = "Re-simulation cancelled"
                        JOBS[world_id]["logs"].append("[cancelled] Re-simulation stopped at a safe pipeline boundary.")
                except Exception as e:
                    import traceback
                    err_msg = traceback.format_exc()
                    with JOBS_LOCK:
                        JOBS[world_id]["status"] = "failed"
                        JOBS[world_id]["error"] = str(e)
                        JOBS[world_id]["logs"].append(f"[ERROR] {err_msg}")

            threading.Thread(target=run_resim_job, daemon=True).start()
            return self._send_json({
                "status": "started", "world_id": world_id, "seed": seed,
                "override_strategy": override_strategy,
            })

        self.send_error(404, "Unknown API endpoint")

    def _dispatch_patch(self):
        if not self._authorize_mutation():
            return
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        # PATCH had neither the size cap nor the parse guard that POST has, so
        # a malformed body killed the connection without any status line and an
        # oversized one was read straight into memory. Every campaign,
        # chronicle, regional-project and rename write arrives through here.
        body, ok = self._read_json_body()
        if not ok:
            return

        if path.startswith("/api/worlds/") and path.endswith("/historical-map"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            try:
                from world.historical_maps import update_historical_map
                return self._send_json(update_historical_map(world_dir, body))
            except KeyError as exc:
                return self._send_json({"error": self._error_text(exc)}, 404)
            except (OSError, TypeError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)

        if path.startswith("/api/worlds/") and path.endswith("/regional-projects"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            try:
                from world.regional_projects import update_regional_projects
                return self._send_json(update_regional_projects(world_dir, body))
            except KeyError as exc:
                return self._send_json({"error": self._error_text(exc)}, 404)
            except (OSError, TypeError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)

        if path.startswith("/api/worlds/") and path.endswith("/campaigns"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            try:
                from world.campaign import update_campaigns
                result = update_campaigns(world_dir, body)
                invalidate_search_index()
                return self._send_json(result)
            except KeyError as exc:
                return self._send_json({"error": self._error_text(exc)}, 404)
            except (OSError, TypeError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)

        if path.startswith("/api/worlds/") and path.endswith("/names/batch"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            selections = body.get("selections") or []
            if not isinstance(selections, list) or len(selections) > 120:
                return self._send_json({"error": "Batch selections must be a list of at most 120 names"}, 400)
            try:
                from world.naming import choose_names
                from world.lore_override import (get_lore_overrides,
                                                 save_lore_overrides,
                                                 reapply_to_world)
                result = choose_names(world_dir, selections, locked=True)
                overrides = get_lore_overrides(world_dir)
                renames = overrides.setdefault("renames", {})
                for selection in result["applied"]:
                    bucket, feature_id = selection["entity_id"].split(":", 1)
                    renames.setdefault(bucket, {})[feature_id] = selection["selected"]
                save_lore_overrides(world_dir, overrides)
                lore = reapply_to_world(world_dir)
                registry = read_json(os.path.join(world_dir, "name_registry.json"), {}) or {}
                manifest = load_manifest(world_dir) or {}
                record_revision(
                    world_dir, kind="name_choice",
                    label=f"Locked {len(result['applied'])} name alternatives",
                    resolved_config=read_json(
                        os.path.join(world_dir, "world_config.json"), {}),
                    brief=manifest.get("brief"),
                    extra={"name_count": len(result["applied"])},
                )
                invalidate_search_index()
                return self._send_json({
                    "applied": result["applied"], "registry": registry,
                    "lore": lore,
                })
            except (KeyError, TypeError, ValueError) as exc:
                return self._send_json({"error": str(exc)}, 400)

        if path.startswith("/api/worlds/") and path.endswith("/names"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            entity_id = str(body.get("entity_id", ""))
            selected = str(body.get("selected", "")).strip()
            if ":" not in entity_id or not selected:
                return self._send_json(
                    {"error": "entity_id and selected name are required"}, 400)
            from world.naming import (choose_name, load_name_choices,
                                      write_name_registry)
            from world.lore_override import (get_lore_overrides,
                                             save_lore_overrides,
                                             reapply_to_world)
            choice = choose_name(world_dir, entity_id, selected,
                                 body.get("locked", True))
            bucket, feature_id = entity_id.split(":", 1)
            overrides = get_lore_overrides(world_dir)
            overrides.setdefault("renames", {}).setdefault(bucket, {})[feature_id] = selected
            save_lore_overrides(world_dir, overrides)
            lore = reapply_to_world(world_dir)
            summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
            registry = write_name_registry(world_dir, summary.get("names") or {},
                                           int((load_manifest(world_dir) or {}).get("seed") or 0))
            from world.manifest import update_manifest
            manifest = update_manifest(world_dir, {"health": {
                "maps_stale": True,
                "reason": "A locked name changed; regenerate map labels when ready.",
            }})
            record_revision(
                world_dir, kind="name_choice", label=f"Locked {selected}",
                resolved_config=read_json(os.path.join(world_dir, "world_config.json"), {}),
                brief=manifest.get("brief"),
            )
            invalidate_search_index()
            return self._send_json({"choice": choice, "registry": registry,
                                    "lore": lore})

        if path.startswith("/api/worlds/") and path.endswith("/lore_overrides"):
            world_id = path.split("/")[3]
            world_dir = self._resolve_world_dir(world_id)
            if world_dir is None:
                return
            from world.lore_override import (save_lore_overrides,
                                             reapply_to_world)
            overrides = body.get("overrides", body)
            save_lore_overrides(world_dir, overrides)
            lore = reapply_to_world(world_dir)
            manifest = load_manifest(world_dir) or {}
            record_revision(
                world_dir, kind="canon_edit", label="Lore and canon edit",
                resolved_config=read_json(
                    os.path.join(world_dir, "world_config.json"), {}),
                brief=manifest.get("brief"),
            )
            invalidate_search_index()
            return self._send_json({"overrides": overrides, "lore": lore})

        if path.startswith("/api/worlds/"):
            world_id = path.split("/")[3]
            res = update_world(world_id, body)
            if res:
                return self._send_json(res)
            return self._send_json({"error": "World not found"}, 404)
        self.send_error(404)

    def _dispatch_delete(self):
        if not self._authorize_mutation():
            return
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if path.startswith("/api/worlds/"):
            world_id = path.split("/")[3]
            # Keep the job-state check and recoverable move inside the same
            # lock. Otherwise a deletion request can race a worker that still
            # owns and writes to the project directory.
            with JOBS_LOCK:
                job = JOBS.get(world_id)
                active = bool(job and job.get("status") == "running")
                success = False if active else delete_world(world_id)
            if active:
                return self._send_json({
                    "error": (
                        "This project has an active job. Cancel it and wait "
                        "for termination before removing the project."
                    ),
                    "world_id": world_id,
                    "status": "generation_in_progress",
                }, 409)
            return self._send_json({"success": success})
        self.send_error(404)


class ThreadingHTTPServer(socketserver.ThreadingMixIn, HTTPServer):
    daemon_threads = True


def create_server(port=8080, host="127.0.0.1"):
    """Create a loopback-only server and return it with its actual port."""
    server_address = (host, port)
    try:
        httpd = ThreadingHTTPServer(server_address, StudioHandler)
    except OSError:
        if port == 0:
            raise
        # Preserve the friendly source workflow if 8080 is already in use.
        port += 1
        server_address = (host, port)
        httpd = ThreadingHTTPServer(server_address, StudioHandler)
    httpd.atlas_session_token = secrets.token_urlsafe(32)
    return httpd, int(httpd.server_address[1])


def run_server(port=8080, host="127.0.0.1"):
    httpd, actual_port = create_server(port, host)

    print("-" * 72)
    print(" ATLAS STUDIO — Local Worldbuilding Workspace")
    print(f" Open your browser at: http://localhost:{actual_port}")
    print("    Press Ctrl+C to stop the server.")
    print("-" * 72)

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down Studio server.")
    finally:
        httpd.server_close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Launch Atlas Studio")
    parser.add_argument("--port", type=int, default=8080, help="Port to listen on (default 8080)")
    parser.add_argument("--host", default="127.0.0.1",
                        help="Interface to bind (default: local computer only)")
    args = parser.parse_args()
    run_server(args.port, args.host)
