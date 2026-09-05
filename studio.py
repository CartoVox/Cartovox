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
import hashlib
import html
import json
import math
import mimetypes
import os
import secrets
import socketserver
import tempfile
import threading
import time
import traceback
import urllib.parse
from http.server import HTTPServer, BaseHTTPRequestHandler
from typing import Dict, Any

from studio_routes.actions import import_project_backup_upload
from studio_routes.creation import studio_grid as creation_studio_grid
from studio_routes.geologic_history import (
    history_dir as _route_history_dir,
    history_response as _route_history_response,
    list_geologic_histories as _route_list_geologic_histories,
)
from studio_routes.jobs import (
    atlas_source_missing_response as _route_atlas_source_missing_response,
    saved_world_seed as _route_saved_world_seed,
)
from studio_routes.parsers import (
    BinaryResponse, FileResponse, JsonResponse,
    query_flag as parse_query_flag,
)
from studio_routes.registry import (
    dispatch_action_route, dispatch_exact_route, dispatch_history_route,
    dispatch_job_route, dispatch_library_route, dispatch_world_action_route,
    dispatch_world_export_route, dispatch_world_mutation_route,
    dispatch_world_read_route, dispatch_world_tool_route,
)
from studio_routes.request import (
    MAX_JSON_BODY_BYTES,
    MAX_OUTLINE_JSON_BODY_BYTES,
    MAX_PROJECT_BACKUP_BYTES,
    SESSION_HEADER,
    content_length as parse_content_length,
    decode_json_object,
    mutation_error,
    request_origin,
    resolve_world_directory,
    trusted_host,
)
from world import jobs as job_registry
from world.jobs import (
    GenerationCancelled, JobLaunch, REGISTRY, RENDER_REGISTRY,
    explain_interrupted_job,
)
from world.manager import (delete_world, get_world, worlds_dir)
from world.manifest import json_safe, load_manifest, update_manifest
from world.paths import resource_root, resource_path


BASE_DIR = str(resource_root())
WEB_DIR = str(resource_path("web"))
def _histories_dir() -> str:
    """Resolved per call, like every other Atlas data path."""
    return os.path.join(worlds_dir(), ".geologic-history")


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

# Every JSON request body except the .atlas upload, which streams to disk.
CLIENT_DISCONNECTS = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)

# In-memory generation jobs tracker.  ``world.jobs`` owns the registry; these
# names remain the compatibility surface for tests and the desktop shell.
JOBS: Dict[str, Dict[str, Any]] = REGISTRY.jobs
JOBS_LOCK = REGISTRY.lock

# Renders get their own registry rather than sharing the generation one. A
# render only ever writes into the world's ``renders/`` folder, so it is not
# work that makes closing the app unsafe, and it must not make the studio
# report "generation in progress" for a world that is merely being drawn.
RENDER_JOBS: Dict[str, Dict[str, Any]] = RENDER_REGISTRY.jobs
RENDER_JOBS_LOCK = RENDER_REGISTRY.lock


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

    When the interrupted worker left a checkpoint, the manifest also records
    which stage it reached, what outputs exist, and whether a saved-world
    action can resume the remaining work.
    """
    with JOBS_LOCK:
        live_world_ids = {
            key for key, job in JOBS.items()
            if job.get("status") in ("running", "queued")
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
        updates = {"project_status": next_status}
        explanation = explain_interrupted_job(candidate_dir)
        if explanation is not None:
            updates["interrupted_job"] = explanation
        update_manifest(candidate_dir, updates)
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


def _retire_finished_jobs(keep: int = job_registry.FINISHED_JOBS_TO_KEEP) -> None:
    """Drop the oldest finished jobs.  Callers must already hold JOBS_LOCK."""
    REGISTRY.retire_finished(keep)


def _job_card(world_id, job):
    """One job as the progress dock needs it — never its transcript."""
    return job_registry.job_card(world_id, job)


def active_jobs_snapshot():
    """Return a small, immutable view of work unsafe to interrupt on app close."""
    return REGISTRY.active_snapshot()


def generation_in_progress():
    """The running generation, if there is one, as ``(world_id, job)``.

    One full simulation at a time.  Callers must already hold JOBS_LOCK.
    """
    return REGISTRY.generation_in_progress()


def generation_jobs_snapshot():
    """Running jobs, and the ones that finished recently enough to report."""
    return REGISTRY.jobs_snapshot()


def render_job_snapshot(world_id: str) -> Dict[str, Any]:
    """Return one immutable Render Studio job state for a GET adapter."""
    return RENDER_REGISTRY.snapshot(world_id)


def generation_status_snapshot(
        world_id: str, seed: str, since: int) -> Dict[str, Any]:
    """Return one immutable, incrementally paged generation job status."""
    return REGISTRY.status_snapshot(world_id, seed, since)


def delete_world_if_idle(world_id: str) -> tuple[bool, bool]:
    """Atomically refuse an active project or move an idle one to trash."""

    with JOBS_LOCK:
        job = JOBS.get(world_id)
        active = bool(job and job.get("status") in ("running", "queued"))
        success = False if active else delete_world(world_id)
    return active, success


def _launch_job(spec: JobLaunch) -> tuple[Dict[str, Any], int]:
    """Start or queue one validated background job through the registry."""
    return REGISTRY.launch(spec)


def _launch_render_job(world_id: str, name: str, statement: str, runner, *,
                       memory_estimate_bytes: int | None = None):
    return RENDER_REGISTRY.launch(
        world_id, name, statement, runner,
        memory_estimate_bytes=memory_estimate_bytes)


def _query_flag(query, name: str, default: bool = False) -> bool:
    """One reading of a boolean query parameter, for every endpoint."""
    return parse_query_flag(query, name, default)


def _saved_world_seed(world_dir: str):
    """The seed a saved world was built with, or None if it cannot be known."""
    return _route_saved_world_seed(world_dir)


def _atlas_source_missing_response(world_dir: str):
    """The later-plate precondition, answered before any job starts."""
    return _route_atlas_source_missing_response(world_dir)


def _studio_grid(cfg, quick: bool):
    """The grid a committed Studio run would actually use."""
    return creation_studio_grid(cfg, quick)


def _history_dir(history_id: str) -> str:
    """Resolve an opaque history id without permitting path traversal."""
    return _route_history_dir(worlds_dir(), history_id)


def _history_response(history_id: str, manifest: Dict[str, Any]):
    """Add local HTTP frame URLs to a durable history manifest."""
    return _route_history_response(history_id, manifest)


def _list_geologic_histories():
    return _route_list_geologic_histories(worlds_dir())


def _new_job(world_id, seed, preset, first_line, first_step, *,
             cancellable=False):
    return job_registry.new_job(world_id, seed, preset, first_line,
                                first_step, cancellable=cancellable)


def _job_reporters(world_id):
    """The log sink, the progress sink, and the cancel probe for one job."""
    return REGISTRY.reporters(world_id)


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

    def _send_registered_response(self, response):
        """Serialize a typed adapter result through the compatibility server."""

        if isinstance(response, JsonResponse):
            options = {}
            if response.body_etag:
                options["body_etag"] = True
            if response.cache_control != "no-store":
                options["cache_control"] = response.cache_control
            return self._send_json(response.body, response.status, **options)
        if isinstance(response, BinaryResponse):
            etag = response.etag
            if response.body_etag:
                etag = self._body_etag(response.body)
            options = {}
            if response.cache_control != "no-cache":
                options["cache_control"] = response.cache_control
            if etag is not None:
                options["etag"] = etag
            args = [response.body, response.content_type]
            if response.status != 200:
                args.append(response.status)
            return self._send_bytes(*args, **options)
        if isinstance(response, FileResponse):
            options = {}
            if response.download_name is not None:
                options["download_name"] = response.download_name
            if response.content_type is not None:
                options["content_type"] = response.content_type
            if response.cache_control != "no-cache":
                options["cache_control"] = response.cache_control
            if response.etag is not None:
                options["etag"] = response.etag
            args = [response.path]
            if response.status != 200:
                args.append(response.status)
            return self._send_file(*args, **options)
        raise TypeError("Registered route returned an unsupported response")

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
        return request_origin(value)

    @property
    def _server_port(self) -> int:
        return int(self.server.server_address[1])

    def _trusted_host(self) -> bool:
        return trusted_host(self.headers, self._server_port)

    def _authorize_mutation(self) -> bool:
        """Accept writes only from the page served by this Atlas process.

        The random header cannot be attached by another website without a
        successful CORS preflight (which Atlas rejects). Host validation also
        prevents a DNS-rebinding page from reading the token-bearing index.
        Native tools may omit Origin, but they still need the session token.
        """
        expected = str(getattr(self.server, "atlas_session_token", ""))
        error = mutation_error(self.headers, self._server_port, expected)
        if error:
            self._send_json(error.body, error.status)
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
        length, error = parse_content_length(self.headers)
        if error:
            self._send_json(error.body, error.status)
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
        body, error = decode_json_object(self.rfile.read(content_len))
        if error:
            self._send_json(error.body, error.status)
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
        candidate, error = resolve_world_directory(
            worlds_dir(), world_id, must_exist=must_exist)
        if error:
            self._send_json(error.body, error.status)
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
        response = dispatch_exact_route(
            "GET", path, query=query,
            context={
                "active_jobs": active_jobs_snapshot,
                "generation_activity": generation_jobs_snapshot,
            },
        )
        if response is not None:
            return self._send_registered_response(response)

        response = dispatch_world_read_route(
            path, query=query, worlds_root=worlds_dir())
        if response is not None:
            return self._send_registered_response(response)

        response = dispatch_world_export_route(
            path, query=query, worlds_root=worlds_dir())
        if response is not None:
            return self._send_registered_response(response)

        response = dispatch_world_tool_route(
            path, query=query, worlds_root=worlds_dir(),
            context={"render_job": render_job_snapshot})
        if response is not None:
            return self._send_registered_response(response)

        response = dispatch_library_route(
            "GET", path, query=query, worlds_root=worlds_dir(),
            context={
                "worlds_root": worlds_dir,
                "reconcile": _reconcile_interrupted_generations,
                "generation_status": generation_status_snapshot,
            },
        )
        if response is not None:
            return self._send_registered_response(response)

        response = dispatch_history_route(
            "GET", path, query=query, worlds_root=worlds_dir())
        if response is not None:
            return self._send_registered_response(response)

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

    def _receive_project_backup(self, content_len: int):
        """Stream a bounded ``.atlas`` upload to disk, then adopt it."""
        if content_len <= 0:
            return self._send_json({"error": "Choose an .atlas project backup"}, 400)
        if content_len > MAX_PROJECT_BACKUP_BYTES:
            return self._send_json({"error": "Project backup is larger than 20 GB"}, 413)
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
        except (OSError, ValueError) as exc:
            try:
                os.unlink(upload_path)
            except OSError:
                pass
            return self._send_json({"error": str(exc)}, 400)
        try:
            return self._send_registered_response(
                import_project_backup_upload(upload_path, worlds_dir()))
        finally:
            try:
                os.unlink(upload_path)
            except OSError:
                pass

    def _dispatch_post(self):
        if not self._authorize_mutation():
            return
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        content_len = self._content_length()
        if content_len is None:
            return
        if path == "/api/project-backup/import":
            return self._receive_project_backup(content_len)
        json_limit = MAX_JSON_BODY_BYTES
        if path == "/api/world-canvas/detect-outline":
            json_limit = MAX_OUTLINE_JSON_BODY_BYTES
        if path in ("/api/import-workshop/inspect", "/api/generate"):
            from world.import_limits import import_limit
            json_limit = max(
                json_limit,
                int(import_limit(worlds_dir())["json_request_bytes"]))
        body, ok = self._read_json_body(json_limit)
        if not ok:
            return

        response = dispatch_exact_route("POST", path, body=body)
        if response is not None:
            return self._send_json(response.body, response.status)

        response = dispatch_action_route(
            path, body=body,
            context={
                "worlds_root": worlds_dir,
                "request_cancel": REGISTRY.request_cancel,
            })
        if response is not None:
            return self._send_registered_response(response)

        response = dispatch_history_route(
            "POST", path, body=body, worlds_root=worlds_dir())
        if response is not None:
            return self._send_registered_response(response)

        response = dispatch_world_action_route(
            path, body=body, worlds_root=worlds_dir())
        if response is not None:
            return self._send_registered_response(response)

        response = dispatch_job_route(
            path, body=body, worlds_root=worlds_dir(),
            context={
                "worlds_root": worlds_dir,
                "launch": _launch_job,
                "launch_render": _launch_render_job,
            })
        if response is not None:
            return self._send_registered_response(response)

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

        response = dispatch_world_mutation_route(
            "PATCH", path, body=body, worlds_root=worlds_dir())
        if response is not None:
            return self._send_registered_response(response)
        self.send_error(404)

    def _dispatch_delete(self):
        if not self._authorize_mutation():
            return
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        response = dispatch_library_route(
            "DELETE", path, query={}, worlds_root=worlds_dir(),
            context={"delete_world": delete_world_if_idle})
        if response is not None:
            return self._send_registered_response(response)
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
    # Advertise the address we actually bound. Resolving localhost can select
    # IPv6 even though this server listens on IPv4, including a self-connect
    # when a client's ephemeral port happens to equal the requested port.
    print(f" Open your browser at: http://{httpd.server_address[0]}:{actual_port}")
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
