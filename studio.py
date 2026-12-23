#!/usr/bin/env python3
"""
CartoVox — Local Worldbuilding Workspace Server

Launches a local interactive web server for visual seed shopping, 
3D planet globe inspection, 2D deep-zoom cartography, and world management.

Usage:
    python3 studio.py
    python3 studio.py --port 8080
"""

import argparse
import contextvars
import hashlib
import hmac
import html
from http.cookies import CookieError, SimpleCookie
import json
import mimetypes
import os
import re
import secrets
import socketserver
import sys
import tempfile
import threading
import time
import traceback
import urllib.parse
from http.server import HTTPServer, BaseHTTPRequestHandler
from typing import Dict, Any

from studio_routes.transport import (
    MIN_GZIP_BYTES, encode_gzip, encoding_preferences, textual,
    vary_accept_encoding,
)

from studio_routes.parsers import (
    BinaryResponse, FileResponse, JsonResponse,
)
from studio_routes.probe import HEALTH_PATH, get_health
# Route modules load on their first request (studio_routes/registry.py).
from studio_routes.registry import (
    dispatch_action_route, dispatch_city_route, dispatch_collection_route,
    dispatch_exact_route, dispatch_history_route, dispatch_job_route,
    dispatch_library_route, dispatch_scene_route, dispatch_upload_route,
    dispatch_world_action_route, dispatch_world_export_route,
    dispatch_world_mutation_route, dispatch_world_read_route,
    dispatch_world_tool_route,
)
from studio_routes.request import (
    MAX_JSON_BODY_BYTES,
    MAX_SETTLEMENT_JSON_BODY_BYTES,
    MAX_CITY_JSON_BODY_BYTES,
    MAX_TRACING_DRAFT_BODY_BYTES,
    MAX_DRAWING_DRAFT_BODY_BYTES,
    MAX_OUTLINE_JSON_BODY_BYTES,
    MAX_WRITING_IMPORT_BODY_BYTES,
    MAX_STRUCTURE_LIBRARY_BODY_BYTES,
    MAX_ATLAS_COLLECTION_BODY_BYTES,
    MAX_SCENE_BACKUP_BODY_BYTES,
    MAX_PROJECT_BACKUP_BYTES,
    LOOPBACK_HOSTS,
    SESSION_HEADER,
    content_length as parse_content_length,
    cross_site_read,
    decode_json_object,
    mutation_error,
    resolve_world_directory,
    trusted_host,
)
from world.download_names import (
    content_type_for as download_content_type, download_name as downloaded_as,
    name_extension as download_extension,
)
from world.jobs import (
    GenerationCancelled, JobLaunch, REGISTRY, RENDER_REGISTRY,
    explain_interrupted_job,
)
from world.manager import delete_world, get_world, worlds_dir
from world.manifest import json_safe, load_manifest, update_manifest
from world.paths import resource_root, resource_path
from world import server_activity
from world.web_assets import WebAssets
from world.windows_safe import open_shared


BASE_DIR = str(resource_root())
WEB_DIR = str(resource_path("web"))
# The dashboard's own files: the source folder, or the sealed pack an
# installed build carries instead (world/web_assets.py).
WEB_ASSETS = WebAssets.default()
#: An installed build serves its interface and API to its own window.
#: The desktop shell hands the server a per-launch key, and the window's first
#: request presents it once and gets it back as a cookie.
WINDOW_KEY_ENV = "CARTOVOX_WINDOW_KEY"
WINDOW_COOKIE = "cvx_window"
WINDOW_HEADER = "X-CartoVox-Window"
WINDOW_LAUNCH_QUERY = "cvx-launch"
# Native lifecycle probes run before the window cookie exists and during close.
WINDOW_PUBLIC_GET_PATHS = frozenset({HEALTH_PATH, "/api/app-state"})
# Python supplements its built-in MIME table from the Windows registry. A
# machine-level .js association can therefore make the same frozen build serve
# scripts as text/plain. WebView2 correctly refuses that response because CartoVox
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
    # Plates and city plans are kept as WebP (world/sheet_files.py).
    ".webp": "image/webp",
    ".otf": "font/otf",
    ".ttf": "font/ttf",
    ".woff2": "font/woff2",
    ".webmanifest": "application/manifest+json; charset=utf-8",
}

CLIENT_DISCONNECTS = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)
#: How long one streamed upload chunk may wait for its next bytes.
CHUNK_READ_TIMEOUT_SECONDS = 60
#: Files served up to this size are read whole before they are sent.
SEND_WHOLE_BYTES = 8 * 1024 * 1024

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
    run. A durable publication record verifies completed output fingerprints
    in the small window before final status is written. A revision ID alone
    cannot prove that a multi-file publication finished.

    When the interrupted worker left a checkpoint, the manifest also records
    which stage it reached, what outputs exist, and whether a saved-world
    action can resume the remaining work.
    """
    root = os.path.realpath(worlds_dir())
    with JOBS_LOCK:
        # By key and by where the job's world now is: a new world's folder
        # takes its name before its build finishes (world/world_move.py).
        live_world_ids = REGISTRY.live_world_ids()
        from world.version_update import recover_staged_copies
        recovered_copies = recover_staged_copies(
            root, live_world_ids=live_world_ids, world_id=world_id)

    if recovered_copies:
        from world.manager import invalidate_search_index
        invalidate_search_index(root)
    previous_versions = {copy["world_id"]: copy for copy in recovered_copies}
    try:
        names = ([str(world_id)] if world_id is not None
                 else sorted(os.listdir(root)))
    except OSError:
        return []

    reconciled = []
    for candidate_id in names:
        # Private copy/build folders are owned by their recovery protocol.
        # A partial manifest must not be promoted by ordinary job recovery.
        if candidate_id.startswith("."):
            continue
        candidate_dir = os.path.realpath(os.path.join(root, candidate_id))
        if (os.path.dirname(candidate_dir) != root
                or not os.path.isdir(candidate_dir)
                or candidate_id in live_world_ids):
            continue
        # A job can be launched after the initial directory scan. Reserve the
        # registry through verification and the status write so it cannot begin
        # replacing files between our evidence check and promotion.
        with JOBS_LOCK:
            if candidate_id in REGISTRY.live_world_ids():
                continue
            from world.publication_journal import pending as publication_pending
            if publication_pending(candidate_dir):
                # A publication a quit cut short is finished or put back first.
                from world.publication_journal import recover as recover_publication_journal
                try:
                    recover_publication_journal(candidate_dir)
                except (OSError, ValueError):
                    pass
            manifest = load_manifest(candidate_dir) or {}
            status = manifest.get("project_status")
            if status not in ("generating", "editing"):
                continue
            # A region world's host planet a quit, a crash or a restart cut
            # short is no world of its own and nothing can choose a region on
            # it now: it is deleted, never kept or put in the Trash.
            from world.region_worlds import remove_host, unchosen_host
            if unchosen_host(manifest):
                if remove_host(candidate_dir):
                    reconciled.append({"world_id": candidate_id, "status": "deleted"})
                continue
            from world.publication import recover as recover_publication
            from world.terrain_snapshot import recover as recover_foundation
            try:
                # A kept-terrain foundation committed before the exit is
                # finished, so its files agree before anything reads them.
                recover_foundation(candidate_dir)
            except (OSError, ValueError):
                pass
            publication = recover_publication(candidate_dir)
            openable = publication["verified"] or publication.get("map_ready")
            if openable:
                # A build may finish before its normal job records a revision.
                # Preserve that completed work as a real recovery point, so the
                # Library and revision history agree about the world being ready.
                active = next((row for row in manifest.get("revisions", [])
                               if row.get("id") == manifest.get("active_revision")), {})
                if (active.get("metadata") or {}).get("publication_build_id") != publication["build_id"]:
                    from world.manifest import record_revision, read_json
                    try:
                        record_revision(
                            candidate_dir, kind="recovered_generation", label="Recovered completed build",
                            resolved_config=read_json(os.path.join(candidate_dir, "world_config.json"), {}))
                    except (OSError, ValueError, TypeError) as error:
                        openable = False
                        publication = {**publication, "verified": False,
                                       "reason": f"Completed files were found but their recovery revision could not be saved: {error}"}
            next_status = ("completed" if openable else
                           "incomplete" if status == "editing" else "interrupted")
            updates = {"project_status": next_status}
            explanation = explain_interrupted_job(candidate_dir)
            if not openable:
                explanation = explanation or {"kind": "publication"}
                explanation["publication"] = publication
                explanation["explanation"] = (
                    str(explanation.get("explanation") or "The world build was interrupted.")
                    + " Its saved outputs could not be verified as one completed build. "
                    "The current files and author edits have been kept; finish rebuilding "
                    "or use a saved recovery copy before treating this world as ready.")
            previous = previous_versions.get(candidate_id)
            if previous is not None:
                explanation = explanation or {"kind": "version_update"}
                explanation["previous_version"] = {
                    "world_id": previous["kept_world_id"], "name": previous["name"]}
                explanation["explanation"] = (
                    str(explanation.get("explanation") or "The version update was interrupted.")
                    + f" The previous version is in the Library as {previous['name']}. "
                    "Open it to compare or use that version to put it back.")
            if explanation is not None:
                updates["interrupted_job"] = explanation
            update_manifest(candidate_dir, updates)
            reconciled.append({"world_id": candidate_id, "status": next_status})
    if world_id is None:
        # And the host planets left for hours, or that reached the Trash.
        from world.region_worlds import discard_hosts
        with JOBS_LOCK:
            live_world_ids = REGISTRY.live_world_ids()
        for gone in discard_hosts(root, keep=sorted(live_world_ids)):
            reconciled.append({"world_id": gone, "status": "deleted"})
    if any(row["status"] == "deleted" for row in reconciled):
        from world.manager import rebuild_index
        rebuild_index()
    return reconciled


def _warm_world_open(world_id, world_dir):
    """A world's open has begun: read ahead what it asks for next."""
    from studio_routes.library import warm_open
    return warm_open(world_id, world_dir)


def collection_if_idle(world_id, operation):
    from world.document_lock import DocumentBusy
    # Serialize against starts as well as inspecting the current snapshot.
    with JOBS_LOCK:
        if any(job.get('status') in ('running', 'queued') for job in JOBS.values()):
            raise DocumentBusy('Wait for running or queued jobs to finish before changing collection storage.')
        return operation()


#: The query that names the version of a script or style the page loads.
ASSET_VERSION_QUERY = "v"
IMMUTABLE_CACHE_CONTROL = "public, max-age=31536000, immutable"
_PAGE_TAG = re.compile(r"<(script|link)\b[^>]*>", re.I)
_TAG_URL = re.compile(r'(\s(src|href)=")([^"]*)(")', re.I)


def asset_version(etag: str) -> str:
    """The URL-safe version token of an asset's validator."""
    return etag.strip('"')


def versioned_page(source: str) -> str:
    """The page with each of its scripts and style sheets named by version.

    ``app.js`` becomes ``app.js?v=<its validator>``, which the server
    answers as kept for good: the next launch runs them from the WebView's
    cache without a request each (some 270, revalidated one at a time
    before). A changed file is a new URL, so an update never runs last
    version's copy. Only ``<script src>`` and ``<link rel="stylesheet">``
    are named: a preloaded font must stay the URL its style sheet asks
    for, or it is fetched twice.
    """
    def tag(match):
        text = match.group(0)
        kind = match.group(1).lower()
        if kind == "link" and not re.search(r'\srel="stylesheet"', text, re.I):
            return text

        def url(found):
            if found.group(2).lower() != ("src" if kind == "script" else "href"):
                return found.group(0)
            target = found.group(3)
            if (not target or "?" in target or "#" in target or ":" in target
                    or target.startswith("//")):
                return found.group(0)
            etag = WEB_ASSETS.tag(target)
            if etag is None:
                return found.group(0)
            return (f"{found.group(1)}{target}?{ASSET_VERSION_QUERY}="
                    f"{urllib.parse.quote(asset_version(etag), safe='')}{found.group(4)}")

        return _TAG_URL.sub(url, text)

    return _PAGE_TAG.sub(tag, source)


#: Versioned pages of a packed (installed) build, by asset source, page and
#: validator: its assets never change while it runs, and naming every
#: script and style by version stats or looks up some 570 of them and runs
#: a pattern over the 1.6 MB page (about 10 ms a load, and the packed page
#: is decrypted and inflated first).
_VERSIONED_PAGES: Dict[tuple, str] = {}
_VERSIONED_PAGES_LOCK = threading.Lock()


def versioned_index(filename: str = "index.html") -> str | None:
    """``filename`` read and passed through :func:`versioned_page`; kept for
    the process when the assets are packed. None when there is no such page."""
    assets = WEB_ASSETS
    key = None
    if assets.packed:
        etag = assets.tag(filename)
        if etag is None:
            return None
        key = (id(assets), filename, etag)
        with _VERSIONED_PAGES_LOCK:
            held = _VERSIONED_PAGES.get(key)
        if held is not None:
            return held
    asset = assets.read(filename)
    if asset is None:
        return None
    page = versioned_page(asset[0].decode("utf-8"))
    if key is not None:
        with _VERSIONED_PAGES_LOCK:
            if len(_VERSIONED_PAGES) >= 8:
                _VERSIONED_PAGES.clear()
            _VERSIONED_PAGES[key] = page
    return page


def static_content_type(file_path: str) -> str:
    """Return a stable MIME type for executable and text web assets.

    The browser-facing shell formats are fixed here so Windows file
    associations cannot decide whether WebView2 is allowed to execute the
    dashboard; the download formats come from world/download_names.py, and
    only what neither knows falls back to Python's platform table.
    """
    suffix = os.path.splitext(file_path)[1].lower()
    if suffix in STATIC_CONTENT_TYPES:
        return STATIC_CONTENT_TYPES[suffix]
    # The download formats come from the app's own table, so a Windows
    # registry entry cannot change what a saved file is said to be.
    known = download_content_type(file_path)
    if known:
        return known
    mime_type, _ = mimetypes.guess_type(file_path)
    return mime_type or "application/octet-stream"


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
    if success:
        # What the server read for the world it no longer has.
        from world.read_caches import release
        release()
    return active, success


def _launch_job(spec: JobLaunch) -> tuple[Dict[str, Any], int]:
    """Start or queue one validated background job through the registry."""
    return REGISTRY.launch(spec)


def _launch_render_job(world_id: str, name: str, statement: str, runner, *,
                       memory_estimate_bytes: int | None = None):
    return RENDER_REGISTRY.launch(
        world_id, name, statement, runner,
        memory_estimate_bytes=memory_estimate_bytes)


from world.document_lock import DocumentBusy as ProjectDocumentBusy
from world.sync_conflicts import SyncConflict as ProjectSyncConflict


def _server_busy() -> bool:
    """A build, export or render is running (any job, or the memory gate)."""
    from world.jobs import MEMORY_GATE, REGISTRY
    return MEMORY_GATE.occupant() is not None or bool(REGISTRY.active_snapshot())


#: Hands the read caches back once the server has done no real work for a
#: while (world/read_caches.py); started by the server that answers requests.
IDLE_RELEASE = None


def apply_build_priority():
    """Run below the author's other programs when Settings › Performance
    says Background (world/performance.py); a failure never stops the server."""
    try:
        from world.performance import apply_build_priority as apply
        return apply()
    except Exception:  # noqa: BLE001
        return "normal"


def start_idle_release():
    """Start the quiet-spell release of the read caches; return it."""
    global IDLE_RELEASE
    if IDLE_RELEASE is None:
        from world.read_caches import IdleRelease
        IDLE_RELEASE = IdleRelease(_server_busy).start()
    return IDLE_RELEASE


def start_map_tile_pool():
    """Draw the World map's tiles on worker processes that keep the open
    world warm (world/map_tile_pool.py); return the pool. Nothing starts
    until a world is opened."""
    from world.map_tile_pool import enable
    return enable()


def _canon_edit_path(path: str) -> bool:
    return path.endswith(("/lore_overrides", "/lore_overrides/merge"))


#: Gzip answers to a client on this machine. Off: on loopback the bytes cost
#: nothing to move and compressing them cost more than everything else (569
#: scripts and styles, 320 ms with gzip, about 120 ms without and kept alive).
#: A client that refuses identity still gets gzip.
GZIP_ON_LOOPBACK = False
#: How long a kept-alive connection may wait for its next request.
KEEP_ALIVE_IDLE_SECONDS = 60.0


class StudioHandler(BaseHTTPRequestHandler):
    # HTTP/1.1 keeps a connection open for the next request: a world's open
    # made some 600 connections and threads, one per script, read and tile.
    # Every answer carries Content-Length (_send_bytes, _send_file, the 302
    # and 304s; send_error closes). A request with a body closes after its
    # answer (a refusal can leave the body unread on the connection), and so
    # does one that sent no answer or failed half-way (handle_one_request).
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        # Suppress noisy standard HTTP access logs
        pass

    def parse_request(self):
        # Timed from the request line, not from the connection's wait for it.
        self._request_started = time.monotonic()
        server_activity.request_began()
        ok = super().parse_request()
        try:
            self.connection.settimeout(None)
        except OSError:
            pass
        if ok and self._has_body():
            self.close_connection = True
        return ok

    def _has_body(self) -> bool:
        headers = getattr(self, "headers", None)
        if headers is None:
            return False
        if headers.get("Transfer-Encoding"):
            return True
        length = str(headers.get("Content-Length", "") or "").strip()
        return bool(length) and length != "0"

    def send_response(self, *args, **kwargs):
        self._responded = True
        return super().send_response(*args, **kwargs)

    def send_header(self, keyword, value):
        if keyword.lower() == "connection":
            self._connection_header = True
        return super().send_header(keyword, value)

    def end_headers(self):
        # Say so when the connection closes after this answer, so the client
        # never sends its next request on it.
        if self.close_connection and not getattr(self, "_connection_header", False):
            self.send_header("Connection", "close")
        return super().end_headers()

    def handle_one_request(self):
        self._request_started = None
        self._responded = False
        self._connection_header = False
        try:
            # An idle kept-alive connection is closed after a while.
            self.connection.settimeout(KEEP_ALIVE_IDLE_SECONDS)
        except OSError:
            pass
        try:
            # Each request in a context of its own: what it installs for the
            # world it reads (that world's own biomes, world/custom_biomes.py)
            # ends with it, so the next request on this connection, or one
            # on another thread, never reads it.
            contextvars.copy_context().run(super().handle_one_request)
        finally:
            started = self._request_started
            if started is not None:
                if not self._responded:
                    # Nothing was sent: a kept-alive client would wait for it.
                    self.close_connection = True
                server_activity.request_ended()
                if IDLE_RELEASE is not None:
                    IDLE_RELEASE.request_done(time.monotonic() - started,
                                              getattr(self, "path", None))

    def _compress_responses(self) -> bool:
        """Whether to gzip textual answers to this client: not on loopback."""
        if GZIP_ON_LOOPBACK:
            return True
        host = str((getattr(self, "client_address", None) or ("",))[0])
        try:
            import ipaddress
            return not ipaddress.ip_address(host.split("%", 1)[0]).is_loopback
        except ValueError:
            return True

    def _send_json(self, data: Any, status: int = 200, *,
                   body_etag: bool = False,
                   cache_control: str | None = "no-store",
                   extra_headers: Dict[str, str] | None = None):
        # json.dumps emits the bare tokens NaN and Infinity by default. They
        # are not valid JSON and JSON.parse throws on them, so one stray
        # non-finite float would make the whole response unreadable rather
        # than degrading a single field. Replace them with null instead.
        # Almost every answer has none, so it is written as it is first:
        # walking it in Python to copy it took as long as writing it (a
        # world record, 1.6 MB at Sketch: 12 ms walked and written, 6 ms
        # written), and only an answer that does hold one is walked again.
        try:
            text = json.dumps(data, allow_nan=False)
        except ValueError:
            text = json.dumps(json_safe(data), allow_nan=False)
        body = text.encode("utf-8")
        response_options = {
            "status": status,
            "cache_control": cache_control,
        }
        if extra_headers:
            response_options["extra_headers"] = extra_headers
        if body_etag:
            response_options["etag"] = self._body_etag(body)
        return self._send_bytes(
            body, "application/json; charset=utf-8",
            # The browser must never reopen a world from a cached manifest
            # after the local CartoVox process has stopped.  Cached project JSON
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
            if response.headers:
                options["extra_headers"] = dict(response.headers)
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
            if response.download_name:
                options["extra_headers"] = {"Content-Disposition": self._attachment_header(
                    response.download_name, response.content_type)}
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
            if response.sandboxed:
                options["sandboxed"] = True
            args = [response.path]
            if response.status != 200:
                args.append(response.status)
            try:
                return self._send_file(*args, **options)
            finally:
                if response.remove_after:
                    try:
                        os.unlink(response.path)
                    except OSError:
                        pass
        raise TypeError("Registered route returned an unsupported response")

    @staticmethod
    def _file_etag(file_path: str) -> str | None:
        """A validator for a file on disk, from its size and modification time.

        Cheap enough to compute on every request, and it changes whenever an
        update replaces the file, which is the only way a bundled asset ever
        changes.
        """
        try:
            stat = os.stat(file_path)
        except OSError:
            return None
        return f'"{stat.st_size:x}-{stat.st_mtime_ns:x}"'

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
                    etag: str | None = None,
                    cache_compression: bool = False):
        """Send a complete response without logging routine browser aborts.

        `etag` makes a repeat request cheap. The dashboard loads a map twice
        on purpose -- once into a detached Image so the swap does not flash,
        then onto the visible element -- and without a validator the browser
        has nothing to revalidate against, so the second load re-rendered and
        re-transferred the whole PNG.
        """
        request_headers = getattr(self, "headers", {})
        response_headers = dict(extra_headers or {})
        can_encode = (textual(content_type) and status not in {204, 206, 304}
                      and not request_headers.get("Range")
                      and not any(key.lower() in {"content-range", "content-encoding"}
                                  for key in response_headers))
        if can_encode:
            vary_key = next((key for key in response_headers if key.lower() == "vary"), "Vary")
            response_headers[vary_key] = vary_accept_encoding(response_headers.get(vary_key, ""))
            prefer_gzip, identity_q = encoding_preferences(request_headers.get("Accept-Encoding"))
            prefer_gzip = prefer_gzip and (identity_q == 0 or self._compress_responses())
            if prefer_gzip and (len(body) >= MIN_GZIP_BYTES or identity_q == 0):
                encoded = encode_gzip(body, cache=cache_compression)
                if len(encoded) < len(body) or identity_q == 0:
                    body = encoded
                    response_headers["Content-Encoding"] = "gzip"
                    # The validator denotes decoded content, so gzip uses its
                    # weak form instead of claiming identical wire bytes.
                    if etag and not etag.startswith("W/"):
                        etag = "W/" + etag
            elif identity_q == 0:
                return self.send_error(406, "No acceptable content encoding")
        if etag:
            supplied = str(request_headers.get("If-None-Match", ""))
            candidates = {item.strip().removeprefix("W/") for item in supplied.split(",")}
            if etag.removeprefix("W/") in candidates or "*" in candidates:
                try:
                    self.send_response(304)
                    self.send_header("ETag", etag)
                    if cache_control:
                        self.send_header("Cache-Control", cache_control)
                    self.send_header("X-Content-Type-Options", "nosniff")
                    for key, value in response_headers.items():
                        self.send_header(key, value)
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
            for key, value in response_headers.items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(body)
            return True
        except CLIENT_DISCONNECTS:
            return False

    @property
    def _server_port(self) -> int:
        return int(self.server.server_address[1])

    def _trusted_host(self) -> bool:
        return trusted_host(self.headers, self._server_port)

    def _cross_site_read(self) -> bool:
        """A browser says another site sent this read (see ``cross_site_read``)."""
        headers = getattr(self, "headers", None) or {}
        if not (headers.get("Sec-Fetch-Site") or headers.get("Origin")):
            return False
        return cross_site_read(headers, self._server_port)

    def _authorize_mutation(self) -> bool:
        """Accept writes only from the page served by this CartoVox process.

        The random header cannot be attached by another website without a
        successful CORS preflight (which CartoVox rejects). Host validation also
        prevents a DNS-rebinding page from reading the token-bearing index.
        Native tools may omit Origin, but they still need the session token.
        """
        expected = str(getattr(self.server, "atlas_session_token", ""))
        error = mutation_error(self.headers, self._server_port, expected)
        if error:
            self._send_json(error.body, error.status)
            return False
        if not self._window_allowed():
            self._send_json({"error": "This API requires the application window"}, 403)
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

    #: How much of a refused body is read and dropped so its 413 arrives.
    REFUSED_BODY_DRAIN_BYTES = 2 * 1024 * 1024 * 1024

    def _refuse_large_body(self, content_len: int, limit: int) -> None:
        """Answer 413 for a body over ``limit``, read first so the answer lands.

        A 413 sent before the body was read, on a connection then closed with
        that body unread, is a reset. A browser still sending the body then
        has nothing to read but the reset, and Windows' WebView2 reported a
        too-large tracing draft as "Failed to fetch": no status, no reason.
        """
        self.close_connection = True
        remaining = content_len if content_len <= self.REFUSED_BODY_DRAIN_BYTES else 0
        try:
            while remaining > 0:
                chunk = self.rfile.read(min(remaining, 1024 * 1024))
                if not chunk:
                    break
                remaining -= len(chunk)
        except CLIENT_DISCONNECTS:
            return
        self._send_json(
            {"error": f"Request body is larger than {limit // (1024 * 1024)} MB",
             "reason": "too_large", "limit_bytes": limit},
            413, extra_headers={"Connection": "close"})

    def _read_json_body(self, limit: int = MAX_JSON_BODY_BYTES):
        """Read and parse a bounded JSON body, or None after sending an error.

        Returns a ``(body, ok)`` pair so a legitimately empty body is still
        distinguishable from a refusal.
        """
        content_len = self._content_length()
        if content_len is None:
            return None, False
        if content_len > limit:
            self._refuse_large_body(content_len, limit)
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

    def _window_allowed(self) -> bool:
        """Require the desktop launch credential for UI and application API.

        This is an additional bearer credential, not a replacement for write
        token/origin checks or isolation from other processes on this machine.
        Only the two read-only native lifecycle probes are public.
        """
        key = str(getattr(self.server, "atlas_window_key", "") or "")
        if not key:
            return True
        supplied = str(self.headers.get(WINDOW_HEADER, "") or "")
        if not supplied:
            try:
                morsel = SimpleCookie(self.headers.get("Cookie", "") or "").get(WINDOW_COOKIE)
            except CookieError:
                morsel = None
            supplied = morsel.value if morsel is not None else ""
        return bool(supplied) and hmac.compare_digest(supplied, key)

    def _send_window_only(self):
        body = ("<!doctype html><meta charset='utf-8'><title>CartoVox</title>"
                "<body style='font:16px system-ui;padding:40px;background:#111317;"
                "color:#e9e4da'><h1>CartoVox runs in its own window</h1>"
                "<p>Open CartoVox from its application icon.</p>").encode("utf-8")
        return self._send_bytes(body, "text/html; charset=utf-8", 403,
                                cache_control="no-store")

    def _accept_window_launch(self, path: str, query) -> bool:
        """Turn the window's one-time launch key into its session cookie."""
        key = str(getattr(self.server, "atlas_window_key", "") or "")
        offered = (query.get(WINDOW_LAUNCH_QUERY) or [""])[0]
        if not key or not offered or not hmac.compare_digest(str(offered), key):
            return False
        self.send_response(302)
        self.send_header("Location", path or "/")
        # Lax, not Strict: the Delta unlock screen is an HTML string, so its
        # move to this address counts as cross-site, and a Strict cookie is
        # withheld from the redirect it answers. The window then got "runs in
        # its own window" until the app was reopened. The cookie lives only in
        # the app's own webview, so Lax gives nothing to another browser.
        self.send_header("Set-Cookie", f"{WINDOW_COOKIE}={key}; Path=/; HttpOnly; SameSite=Lax")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()
        return True

    def _send_index(self, filename="index.html"):
        """Serve the dashboard with this process's unguessable write token."""
        source = versioned_index(filename)
        if source is None:
            return self.send_error(404, "Dashboard not found")
        token = html.escape(
            str(getattr(self.server, "atlas_session_token", "")), quote=True
        )
        body = source.replace("__ATLAS_SESSION_TOKEN__", token).encode("utf-8")
        sent = self._send_bytes(
            body, "text/html; charset=utf-8", cache_control="no-store",
            extra_headers={"Referrer-Policy": "no-referrer"})
        if filename == "index.html" and getattr(self.server, "startup_read_ahead", True):
            warm_start_reads()
        return sent

    @staticmethod
    def _attachment_header(download_name: str, mime_type: str) -> str:
        """The ``Content-Disposition`` that saves a download as ``download_name``."""
        # send_header does not reject controls; the name is made safe
        # for every desktop, and given the extension its content type
        # needs, before it is encoded. The quoted legacy fallback must
        # also be printable ASCII for Python's header encoder.
        clean_name = downloaded_as(download_name, mime_type)
        # A name with no ASCII letters keeps its extension there:
        # "download.pdf", never ".pdf", which a Mac hides.
        stem, dot, extension = (clean_name.rpartition(".")
                                if download_extension(clean_name)
                                else (clean_name, "", ""))
        safe_name = "".join(
            char for char in stem
            if 32 <= ord(char) < 127 and char not in '"\\'
        ).strip(" .") or "download"
        safe_name += dot + extension
        encoded_name = urllib.parse.quote(clean_name, safe="")
        return (f'attachment; filename="{safe_name}"; '
                f"filename*=UTF-8''{encoded_name}")

    def _send_file(self, file_path: str, status: int = 200,
                   download_name: str | None = None,
                   content_type: str | None = None, *,
                   cache_control: str = "no-cache",
                   etag: str | None = None,
                   sandboxed: bool = False):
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

        # Opened before the headers, so Content-Length is the size of the file
        # actually sent, and shared for deletion on Windows, where a save
        # cannot replace a file a reader holds. A file of up to
        # SEND_WHOLE_BYTES is read whole and closed before the client is
        # written to, so a slow client does not hold it either.
        try:
            source = open_shared(file_path)
        except FileNotFoundError:
            self.send_error(404, "File Not Found")
            return
        try:
            file_size = os.fstat(source.fileno()).st_size
            body = None
            if file_size <= SEND_WHOLE_BYTES:
                body = source.read()
                source.close()
                file_size = len(body)
            self.send_response(status)
            self.send_header("Content-Type", mime_type)
            self.send_header("Content-Length", str(file_size))
            self.send_header("Cache-Control", cache_control)
            self.send_header("X-Content-Type-Options", "nosniff")
            if etag:
                self.send_header("ETag", etag)
            if sandboxed:
                self.send_header("Content-Security-Policy", "sandbox")
            if download_name:
                self.send_header("Content-Disposition",
                                 self._attachment_header(download_name, mime_type))
            self.end_headers()
            if body is not None:
                self.wfile.write(body)
            else:
                sent = 0
                while sent < file_size and (chunk := source.read(min(65536, file_size - sent))):
                    self.wfile.write(chunk)
                    sent += len(chunk)
                if sent < file_size:
                    # The file shrank while it was sent: the answer is short
                    # of its Content-Length, so end it by closing.
                    self.close_connection = True
            return True
        except CLIENT_DISCONNECTS:
            return False
        finally:
            source.close()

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
        from world.ui_text import REQUESTED_WORLD
        asked = REQUESTED_WORLD.set(self._requested_world_dir())
        try:
            return self._answered(dispatch)
        finally:
            REQUESTED_WORLD.reset(asked)

    def _answered(self, dispatch):
        try:
            return dispatch()
        except CLIENT_DISCONNECTS:
            return None
        except (ProjectDocumentBusy, ProjectSyncConflict) as exc:
            return self._send_json({'error': str(exc), 'reason': 'project_sync_conflict'}, 409)
        except (TypeError, ValueError, KeyError) as exc:
            return self._send_json({"error": str(exc)}, 400)
        except Exception as exc:
            traceback.print_exc()
            # An answer may have been half sent: never keep this connection.
            self.close_connection = True
            # A full disk, a locked folder or a damaged world is the author's
            # to put right.
            from world.ui_text import error_body, write_refusal
            if write_refusal(exc) is not None:
                return self._send_json({**error_body(exc), "reason": "write_refused"}, 500)
            # The reason itself, so a screenshot says what failed: a tester's
            # restore, rebuild and render all answered this sentence alone.
            reason = " ".join(f"{type(exc).__name__}: {exc}".split())[:300]
            return self._send_json(
                {"error": ("The local CartoVox server could not complete that "
                           f"request ({reason})."),
                 "reason": "server_error"},
                500)

    def _requested_world_dir(self) -> str | None:
        """The folder of the world this request's path names, or None."""
        parts = urllib.parse.urlparse(str(getattr(self, "path", ""))).path.split("/")
        if parts[1:3] != ["api", "worlds"] or len(parts) < 4:
            return None
        name = urllib.parse.unquote(parts[3])
        folder = os.path.join(worlds_dir(), name)
        return folder if name not in ("", ".", "..") and os.path.basename(name) == name and os.path.isdir(folder) else None

    def do_GET(self):
        return self._guarded(self._read_get)

    def _read_get(self):
        path = urllib.parse.urlparse(self.path).path
        if (path.startswith("/api/") and path not in WINDOW_PUBLIC_GET_PATHS
                and not self._window_allowed()):
            return self._dispatch_get()
        if path.startswith("/api/worlds/"):
            # Authorization and path validation still precede folder access.
            if not self._trusted_host() or self._cross_site_read():
                return self._dispatch_get()
            world_id = path.split("/", 4)[3]
            if world_id:
                if path.endswith("/downscale/sharpen"):
                    from world.downscale import WindowAbandoned, watch_window_consumer

                    with watch_window_consumer(self._map_reader_connected):
                        try:
                            return self._with_world_read(world_id, self._dispatch_get)
                        except WindowAbandoned:
                            self.close_connection = True
                            return None
                return self._with_world_read(world_id, self._dispatch_get)
        return self._dispatch_get()

    def _map_reader_connected(self) -> bool:
        """Check for EOF without taking bytes from the local HTTP stream."""
        from select import select
        from socket import MSG_PEEK

        try:
            readable, _, _ = select([self.connection], [], [], 0)
            return not readable or bool(self.connection.recv(1, MSG_PEEK))
        except CLIENT_DISCONNECTS:
            return False

    def _unfinished_publication(self):
        from world.ui_text import Text, error_body
        return self._send_json(error_body(Text(
            "The map is saved. Resume writing the remaining files before using this tool.")), 503)

    def _with_world_read(self, world_id, callback):
        world_dir = self._resolve_world_dir(world_id, must_exist=False)
        if world_dir is None:
            return
        from world.custom_biomes import world_biomes
        from world.folder_access import reading
        from world.markets import world_goods
        from world.publication_journal import pending, recover
        if pending(world_dir):
            # A publication a quit cut short is finished or put back before
            # anything reads the world (docs/design/es1-publication-journal.md).
            recover(world_dir)
        from world.publication_work import listed, needed, wait
        path = urllib.parse.urlparse(self.path).path
        if needed(path) and not wait(world_dir, only_listed=listed(path)):
            return self._unfinished_publication()
        # Hold the lease through rendering and response transmission so
        # Use this version cannot move the files mid-response.
        with reading(world_dir), world_goods(world_dir), world_biomes(world_dir):
            return callback()

    def do_POST(self):
        return self._guarded(self._dispatch_post)

    def do_PUT(self):
        return self._guarded(self._dispatch_put)

    def do_PATCH(self):
        return self._guarded(self._dispatch_patch)

    def do_DELETE(self):
        return self._guarded(self._dispatch_delete)

    def _dispatch_get(self):
        if not self._trusted_host():
            return self._send_json({"error": "Untrusted local request host"}, 403)
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if path.startswith("/api/") and self._cross_site_read():
            return self._send_json(
                {"error": "Cross-site requests are not supported"}, 403)
        if (path.startswith("/api/") and path not in WINDOW_PUBLIC_GET_PATHS
                and not self._window_allowed()):
            return self._send_json(
                {"error": "This API requires the application window"}, 403)

        if path == HEALTH_PATH:
            return self._send_registered_response(get_health())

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

        response = dispatch_collection_route('GET', path)
        if response is not None:
            return self._send_registered_response(response)

        response = dispatch_upload_route('GET', path, query=query,
                                         context={"worlds_root": worlds_dir})
        if response is not None:
            return self._send_registered_response(response)

        response = dispatch_scene_route('GET', path, query=query,
                                        context={'render_job': render_job_snapshot})
        if response is not None:
            return self._send_registered_response(response)

        response = dispatch_city_route('GET', path, query=query, worlds_root=worlds_dir())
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
                "warm_open": _warm_world_open,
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
        if self._accept_window_launch(path, query):
            return None
        if not self._window_allowed():
            return self._send_window_only()
        if path == "/" or path == "/index.html":
            return self._send_index()
        elif path in ("/scene-studio.html", "/scene-player.html", "/tabletop.html",
                      "/city-builder.html", "/empire-sim.html"):
            return self._send_index(path[1:])
        elif path.startswith("/"):
            relative = urllib.parse.unquote(path).lstrip("/")
            if ".." in relative.replace("\\", "/").split("/"):
                return self._send_json({"error": "Invalid static path"}, 400)
            asset = WEB_ASSETS.read(relative)
            if asset is not None:
                # `no-cache` means "store, but revalidate": without a
                # validator the browser had nothing to revalidate against and
                # re-downloaded every script, style and font on every reload
                # -- about 7 MB. With one, a warm reload is 304s.
                # The page names its scripts and styles by their validator
                # (versioned_page): that URL can only ever be these bytes,
                # so it is kept without asking again (a launch revalidated
                # some 270 of them, one at a time, through this server).
                versioned = (query.get(ASSET_VERSION_QUERY) or [""])[0]
                cache_control = (IMMUTABLE_CACHE_CONTROL
                                 if versioned and versioned == asset_version(asset[1])
                                 else "no-cache")
                return self._send_bytes(
                    asset[0], static_content_type(relative), etag=asset[1],
                    cache_compression=True, cache_control=cache_control)

        self.send_error(404, "Page Not Found")

    def _receive_project_backup(self, content_len: int):
        """Stream a bounded ``.atlas`` upload to disk, then adopt it."""
        if content_len <= 0:
            return self._send_json({"error": "Choose an .cartovox project backup"}, 400)
        if content_len > MAX_PROJECT_BACKUP_BYTES:
            return self._send_json({"error": "Project backup is larger than 20 GB"}, 413)
        os.makedirs(worlds_dir(), exist_ok=True)
        fd, upload_path = tempfile.mkstemp(
            prefix=".upload-", suffix=".cartovox", dir=worlds_dir())
        locate = self.headers.get("X-CartoVox-Locate")
        try:
            with os.fdopen(fd, "w+b") as output:
                if locate is not None:
                    from world.project_backup import pack_located_folder
                    pack_located_folder(self.rfile, content_len, output, locate)
                else:
                    remaining = content_len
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
        from studio_routes.actions import import_project_backup_upload
        try:
            return self._send_registered_response(
                import_project_backup_upload(upload_path, worlds_dir(), restore_id=locate))
        finally:
            try:
                os.unlink(upload_path)
            except OSError:
                pass

    def _receive_upload_chunk(self, upload_id: str, content_len: int,
                              query: dict[str, list[str]]) -> None:
        """Stream a raw binary upload chunk directly to disk (IM-1 Part A)."""
        from world import upload_stream
        from world.ui_text import Text, error_body

        raw_offset = (self.headers.get("X-Upload-Offset")
                      or (query.get("offset") or [""])[0]).strip()
        if content_len > upload_stream.MAX_CHUNK_BYTES:
            self._refuse_large_body(content_len, upload_stream.MAX_CHUNK_BYTES)
            return
        try:
            # A stalled client must not hold this upload busy for ever: the
            # read times out, the chunk is rolled back and a resume can go on.
            self.connection.settimeout(CHUNK_READ_TIMEOUT_SECONDS)
        except OSError:
            pass
        try:
            offset = int(raw_offset) if raw_offset.isdigit() else -1
            result = upload_stream.write_chunk_stream(
                upload_id, offset, self.rfile, content_len, worlds_root=worlds_dir())
            return self._send_json(result, 200)
        except upload_stream.UploadError as exc:
            # Refused before any byte was read: drain the body so the
            # client sees the answer rather than a reset connection.
            if not exc.consumed:
                self._drain_chunk(content_len, upload_stream.MAX_CHUNK_BYTES)
            return self._send_json(exc.body(), exc.status)
        except CLIENT_DISCONNECTS:
            return
        except OSError as exc:
            return self._send_json(
                dict(error_body(Text("Upload of {name} failed.", name=upload_id)),
                     reason="io_error", detail=str(exc)), 500)

    def _drain_chunk(self, content_len: int, cap: int) -> None:
        remaining = min(max(0, int(content_len)), int(cap))
        try:
            while remaining > 0:
                buf = self.rfile.read(min(256 * 1024, remaining))
                if not buf:
                    break
                remaining -= len(buf)
        except CLIENT_DISCONNECTS:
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
        from studio_routes.uploads import is_chunk_upload_path, match_chunk_upload_id
        if is_chunk_upload_path(path):
            chunk_id = match_chunk_upload_id(path)
            if chunk_id is None:
                from world.ui_text import Text, error_body
                self._drain_chunk(content_len, 16 * 1024 * 1024)
                return self._send_json(dict(error_body(Text("Invalid upload path or upload ID.")),
                                            reason="invalid_upload_id"), 400)
            query = urllib.parse.parse_qs(parsed.query)
            return self._receive_upload_chunk(chunk_id, content_len, query)
        json_limit = MAX_SETTLEMENT_JSON_BODY_BYTES if path == "/api/scenes" else MAX_JSON_BODY_BYTES
        from studio_routes.cities import is_city_save
        if is_city_save(path):
            json_limit = MAX_CITY_JSON_BODY_BYTES
        if path == "/api/tracing-drafts":
            json_limit = MAX_TRACING_DRAFT_BODY_BYTES
        if path == "/api/drawing-drafts":
            json_limit = MAX_DRAWING_DRAFT_BODY_BYTES
        if path in {"/api/world-canvas/detect-outline", "/api/world-canvas/export"}:
            json_limit = MAX_OUTLINE_JSON_BODY_BYTES
        if path.endswith(("/writing/import", "/codex/vault-sync")):
            json_limit = MAX_WRITING_IMPORT_BODY_BYTES
        if path == "/api/structure-library":
            json_limit = MAX_STRUCTURE_LIBRARY_BODY_BYTES
        if path == "/api/symbol-packs":
            # A pack's zip arrives whole, as base64 (world/symbol_packs.py).
            from world.symbol_packs import MAX_ZIP_BYTES
            json_limit = MAX_ZIP_BYTES * 4 // 3 + 1024 * 1024
        if path in ('/api/scenes/import', '/api/scenes/import-tree'):
            json_limit = MAX_SCENE_BACKUP_BODY_BYTES
        if path == '/api/scenes/import-atlas':
            json_limit = MAX_ATLAS_COLLECTION_BODY_BYTES
        if path in ("/api/import-workshop/inspect", "/api/import-workshop/mosaic",
                    "/api/import-workshop/merge-vectors", "/api/import-workshop/candidates",
                    "/api/import-workshop/psd", "/api/preview/shape",
                    "/api/generate"):
            from world.import_limits import import_limit
            json_limit = max(
                json_limit,
                int(import_limit(worlds_dir())["json_request_bytes"]))
        body, ok = self._read_json_body(json_limit)
        if not ok:
            return

        return self._with_project_edit(path, body, lambda: self._post_adapters(path, body))

    def _with_project_edit(self, path, body, callback):
        if not path.startswith('/api/worlds/') or path.endswith('/sync-safety'):
            return callback()
        suffix = path.split("/", 4)[-1]
        if suffix == 'publication':
            return callback()
        if self.command == 'POST':
            from world.endpoint_contract import READ_COMPUTE_SUFFIXES, RENDER_PREVIEW_READ_SUFFIXES
            # Reload reads the detail overlay even while a project save
            # is finishing. Only list is read-only: note can mark sections stale.
            if path.split("/", 4)[-1] == "detail-sections" and body.get("action", "list") == "list":
                return self._with_world_read(path.split("/", 4)[3], callback)
            if path.endswith(RENDER_PREVIEW_READ_SUFFIXES):
                return self._with_world_read(path.split("/", 4)[3], callback)
            if path.endswith(READ_COMPUTE_SUFFIXES): return callback()
        # Only changes and library reads depend on the background writers.
        # Wait outside the document lock and folder lease: the worker needs
        # both to publish the vault and seal the completed build.
        world_id = path.split('/', 4)[3]
        canon_edit = self.command == "PATCH" and _canon_edit_path(path)
        directory = self._resolve_world_dir(world_id, must_exist=canon_edit)
        if directory is None:
            return
        from world.publication_work import stop, wait
        if self.command == "DELETE" and path.count("/") == 3:
            stop(directory)  # The world itself goes: its library is not needed.
        elif not wait(directory):
            return self._unfinished_publication()
        # Starting or discarding private trade output cannot claim the
        # author's project. Restrict this to the two exact preview actions.
        if ((self.command == "POST" and suffix == "history/run" and body.get("mode") == "trade")
                or (self.command == "PATCH" and suffix == "history/trade" and body.get("action") == "discard")):
            return self._with_world_read(path.split("/", 4)[3], callback)
        # These POST actions inspect existing lore and preserve no author changes.
        reads = {'preview', 'list', 'aliases', 'catalog', 'read', 'originals', 'report',
                 'relationship-preview', 'relationship-links-preview', 'merge-suggest',
                 'merge-all-preview', 'duplicates'}
        if self.command == 'POST':
            if path.endswith('/home-fate'):
                applying_to_original = (body.get('action') == 'apply'
                                        and body.get('destination') == 'overwrite')
                if body.get('estimate_only') or (body.get('action') != 'epoch' and not applying_to_original):
                    return self._with_world_read(path.split("/", 4)[3], callback)
            if path.endswith('/lore-import') and body.get('action') in reads: return callback()
            if path.endswith('/cave-scene') and body.get('action') == 'preview': return callback()
            if path.endswith('/codex/vault-sync') and body.get('action') in ('preview', 'status', 'inbox-status', 'inbox-preview', 'live-status', 'live-pending', 'live-compare', 'pages-list', 'pages-read'): return callback()
            # Use this version moves both world folders: it waits for their
            # readers to finish (world/folder_access.py) and only then takes
            # the document lock itself. Held from here, the lock kept a
            # reader of the world from finishing while the move waited for it.
            if path.endswith('/version-update') and body.get('action') == 'put-back': return callback()
        if not os.path.isdir(directory): return callback()
        if canon_edit:
            world_id = os.path.basename(directory)
        from world.document_lock import EDIT_TIMEOUT, document_lock
        from world.edit_session import claim
        from world.custom_biomes import world_biomes
        from world.markets import world_goods
        from studio_routes.jobs import labels_changed_stamp, refresh_labels_after_edit
        try:
            labels_before = labels_changed_stamp(directory)
        except (OSError, ValueError):
            labels_before = None
        with document_lock(directory, timeout=EDIT_TIMEOUT), world_goods(directory), world_biomes(directory):
            claim(directory)
            result = callback()
        try:
            # A rename's redraw belongs to the server. Return its canonical
            # job id on a canon PATCH so the editor can observe it.
            label_job = refresh_labels_after_edit(world_id, directory, labels_before, {
                "worlds_root": worlds_dir, "launch": _launch_job})
            if (canon_edit and label_job and isinstance(result, JsonResponse)
                    and result.status == 200):
                result.body["atlas_label_job"] = label_job
        except Exception as exc:  # noqa: BLE001 - preserve the successful save
            self.log_message("label redraw after a save did not start: %s", exc)
        try:
            # A finished world this session edits gets its card if it has
            # none; the Library listing never writes one.
            from world.world_collection import issue_missing
            issue_missing(directory)
        except (OSError, ValueError, RuntimeError):
            pass
        return result

    def _post_adapters(self, path, body):
        response = dispatch_collection_route('POST', path, body=body, context={'with_idle': collection_if_idle})
        if response is not None:
            return self._send_registered_response(response)

        response = dispatch_upload_route('POST', path, body=body,
                                         context={"worlds_root": worlds_dir})
        if response is not None:
            return self._send_registered_response(response)

        response = dispatch_scene_route('POST', path, body=body,
            context={'render_job': render_job_snapshot, 'launch_render': _launch_render_job})
        if response is not None:
            return self._send_registered_response(response)

        response = dispatch_city_route('POST', path, body=body, worlds_root=worlds_dir())
        if response is not None:
            return self._send_registered_response(response)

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
            path, body=body, worlds_root=worlds_dir(), context={"launch": _launch_job})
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

    def _dispatch_put(self):
        if not self._authorize_mutation():
            return
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        body, ok = self._read_json_body()
        if not ok:
            return

        def edit():
            response = dispatch_world_mutation_route("PUT", path, body=body, worlds_root=worlds_dir())
            if response is None:
                return self.send_error(404)
            return self._send_registered_response(response)

        response = self._with_project_edit(path, body, edit)
        if isinstance(response, JsonResponse):
            return self._send_registered_response(response)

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

        def edit():
            response = dispatch_world_mutation_route("PATCH", path, body=body, worlds_root=worlds_dir())
            if response is None:
                return self.send_error(404)
            if not _canon_edit_path(path):
                return self._send_registered_response(response)
            return response

        response = self._with_project_edit(path, body, edit)
        if isinstance(response, JsonResponse):
            return self._send_registered_response(response)

    def _dispatch_delete(self):
        if not self._authorize_mutation():
            return
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        # A region map's ?level= frees one of its levels, not the whole map.
        query = urllib.parse.parse_qs(parsed.query)
        return self._with_project_edit(path, {}, lambda: self._delete_adapters(path, query))

    def _delete_adapters(self, path, query=None):
        response = dispatch_upload_route("DELETE", path, query=query or {},
                                         context={"worlds_root": worlds_dir})
        if response is not None:
            return self._send_registered_response(response)
        response = dispatch_library_route(
            "DELETE", path, query=query or {}, worlds_root=worlds_dir(),
            context={"delete_world": delete_world_if_idle})
        if response is not None:
            return self._send_registered_response(response)
        self.send_error(404)


class ThreadingHTTPServer(socketserver.ThreadingMixIn, HTTPServer):
    daemon_threads = True
    startup_read_ahead = True
    # The dashboard opens a burst of connections at load (fonts, sheets,
    # scripts, the first plates); Chromium alone keeps six per host. Python's
    # default backlog of five pending connections turned that burst into
    # ERR_CONNECTION_RESET for whichever asset arrived last.
    request_queue_size = 128

    def handle_error(self, request, client_address):
        # A browser that drops an idle keep-alive connection (a closed tab, a
        # reload) is not an error; printing a traceback for it made the
        # terminal look like the server had crashed.
        if isinstance(sys.exc_info()[1], (ConnectionResetError, BrokenPipeError,
                                          ConnectionAbortedError)):
            return
        super().handle_error(request, client_address)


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
    httpd.atlas_window_key = os.environ.get(WINDOW_KEY_ENV, "").strip()
    try:
        from world.upload_stream import cleanup_uploads
        cleanup_uploads(startup=True)
        from world.progressive import recover
        recover(worlds_dir())
    except OSError:
        pass
    return httpd, int(httpd.server_address[1])


#: What a launch's first reads import, in the order they are asked for: the
#: Library's list and its cards' readers, then the world reads (the title
#: planet's picture, then the reopened world's).
START_READ_MODULES = (
    "studio_routes.library", "world.storage", "world.upsample",
    "studio_routes.world_read",
)


#: The gap in the page's requests the start reads' import waits for, and
#: the longest it waits.
START_READS_QUIET_SECONDS = 0.02
START_READS_QUIET_LIMIT_SECONDS = 2.0
_START_READS = threading.Lock()
_start_reads_warmed = False


def warm_start_reads():
    """Import, on a thread, the modules a launch's first reads need, once
    a process; return the thread, or None when it has been started before.

    Started as the page is sent: the page then parses its scripts and
    paints the start screen (0.1 s, in the window, not here), and its first
    reads arrive after that; each imported its readers as it arrived (the
    Library's list 0.1 s, the title planet's picture 0.15 s), one after
    another under the one interpreter lock, while the start screen waited.
    Imported meanwhile, they are there when asked for; a read that comes
    first waits for the import under way rather than doing it again.
    Started with the server, or while the page's scripts are still being
    fetched (a WebView with nothing cached), it held up the page itself:
    the start screen came 0.1 s later. It waits for a gap in the requests.
    """
    global _start_reads_warmed
    with _START_READS:
        if _start_reads_warmed:
            return None
        _start_reads_warmed = True

    def warm():
        import importlib
        server_activity.wait_for_quiet(START_READS_QUIET_SECONDS, START_READS_QUIET_LIMIT_SECONDS,
                                       poll_s=0.005)
        for name in START_READ_MODULES:
            try:
                importlib.import_module(name)
            except Exception:
                # The read that needs it imports it again and says why.
                traceback.print_exc()

    thread = threading.Thread(target=warm, name="cartovox-start-reads", daemon=True)
    thread.start()
    return thread


#: How long the server is quiet before the map stack's import starts, and
#: the longest it waits for that.
MAP_STACK_QUIET_SECONDS = 0.5
MAP_STACK_QUIET_LIMIT_SECONDS = 20.0


def warm_map_stack(delay: float = 0.0):
    """Import the map stack on a background thread; return the thread.

    A world's first /maps imports world.map_catalog and, through
    world.render, Matplotlib; /edits imports world.override, which needs the
    same modules. With no Matplotlib font cache yet (a first launch, or a
    fresh MPLCONFIGDIR) that import builds one, which on macOS runs
    ``system_profiler SPFontsDataType``: 8 s on an idle machine, far longer
    on a busy one. Inside a request both calls sat on the import lock and a
    freshly opened or imported world's map never arrived. Started when the
    server starts, the import runs while the title screen and Library show.

    ``delay`` holds it back that long first, and then until the server has
    been quiet a moment (world/server_activity.py). The import shares the
    interpreter with the requests that paint the first screen: started at
    once it cost the desktop window about 0.2 s before the Library
    appeared, and started at a fixed 2.5 s it landed on the reopened
    world's map catalogue (0.75 s for an 8 ms answer). A world opened
    sooner imports what it needs itself.
    """
    def warm():
        if delay > 0:
            time.sleep(delay)
            server_activity.wait_for_quiet(MAP_STACK_QUIET_SECONDS,
                                           MAP_STACK_QUIET_LIMIT_SECONDS)
        try:
            # What every kept answer and drawn picture is keyed by
            # (world/render_cache.py): a world's first read worked it out,
            # importing the renderers and, run from source, hashing every
            # module under world/ (0.15 s), while the opening waited.
            from world.render_cache import app_revision
            app_revision()
            import world.map_catalog  # noqa: F401
            import world.override  # noqa: F401
            # Two requests importing it first at once can deadlock on each
            # other's modules (studio_routes/world_read_common.py).
            from studio_routes.world_read_common import import_snapshot_readers
            import_snapshot_readers()
        except Exception:
            # A request that needs these modules imports them again and
            # reports the failure where it can be seen.
            traceback.print_exc()

    thread = threading.Thread(target=warm, name="cartovox-map-stack-warmup", daemon=True)
    thread.start()
    return thread


def run_server(port=8080, host="127.0.0.1"):
    httpd, actual_port = create_server(port, host)
    warm_map_stack()
    start_idle_release()
    start_map_tile_pool()
    apply_build_priority()

    print("-" * 72)
    print(" CARTOVOX — Local Worldbuilding Workspace")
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
    parser = argparse.ArgumentParser(description="Launch CartoVox")
    parser.add_argument("--port", type=int, default=8080, help="Port to listen on (default 8080)")
    # Loopback only. The request policy accepts only a loopback Host header,
    # so another interface served no legitimate client, while a remote one
    # could forge that header, read the session token from the page and write.
    parser.add_argument("--host", default="127.0.0.1", choices=sorted(LOOPBACK_HOSTS),
                        help="Loopback interface to bind (default: 127.0.0.1)")
    args = parser.parse_args()
    run_server(args.port, args.host)
