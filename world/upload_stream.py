"""Streamed chunked binary uploads written directly to disk (IM-1 Part A).

See docs/design/im1-upload-stream.md for the HTTP API, storage layout, quota
policy, cleanup rules, and Part B (path-based decode) handoff contract.
"""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
import hashlib
import json
import mimetypes
import os
from pathlib import Path
import re
import shutil
import threading
import time
from typing import Any, BinaryIO, Mapping
import uuid

from .import_limits import CHUNK_BYTES, import_limit, too_large_text
from .manifest import atomic_write_json
from .paths import data_root
from .ui_text import Text, error_body
from .windows_safe import process_alive, replace_file

SCHEMA_VERSION = 1
DEFAULT_CHUNK_BYTES = CHUNK_BYTES
MAX_CHUNK_BYTES = 16 * 1024 * 1024
STREAM_BUFFER_BYTES = 256 * 1024
HASH_BUFFER_BYTES = 1024 * 1024
STALE_UPLOAD_SECONDS = 24 * 3600
STARTUP_PART_GRACE_SECONDS = 300
_CLEANUP_INTERVAL_SECONDS = 1800

UPLOAD_ID_RE = re.compile(r"^[a-f0-9]{32}$")
SHA256_RE = re.compile(r"^[a-f0-9]{64}$")
WORLD_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,120}$")

VALID_PURPOSES = frozenset({
    "import_source",
    "import_guide",
    "import_mosaic",
    "import_psd",
    "import_vector",
    "rebuild_source",
    "outline_reference",
    "tracing_source",
    "tracing_draft",
    "terrain_foundation",
})

ALLOWED_EXTENSIONS = frozenset({
    ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".bmp", ".gif",
    ".npy", ".npz", ".csv", ".tsv", ".txt", ".asc", ".geojson", ".json",
    ".warmap", ".stl", ".obj", ".shp", ".zip", ".psd", ".bin",
    # What a shapefile keeps beside it, sent with it (world/vector_merge.py).
    ".dbf", ".prj", ".cpg",
})

SAFE_SERVE_MIMES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".gif": "image/gif",
    ".json": "application/json",
    ".geojson": "application/geo+json",
}

_LOCK = threading.RLock()
_LAST_LAZY_CLEANUP = 0.0
#: Uploads a request is streaming into or hashing right now. The store lock
#: is not held across network reads or a multi-gigabyte hash, so a stalled
#: client cannot freeze every other upload and import; instead a second
#: writer, a cancel or a cleanup sees the id here and keeps its hands off.
_BUSY: set[str] = set()
#: Free disk an upload must leave behind, beyond its own remaining bytes.
DISK_HEADROOM_BYTES = 256 * 1024 * 1024

_NOT_FOUND = Text("Upload not found. Choose the file again.")
_INTERRUPTED = Text("The upload was interrupted. It resumes from the last saved part.")
_FINISHED = Text("This upload is already finished.")
_CHANGED = Text("The file changed on the way. Choose the file again.")
_BUSY_TEXT = Text("This upload is still in progress.")


def _quota_text(limit: int) -> Text:
    return Text("Uploads waiting on this device already fill their {limit} MB share. "
                "Finish or cancel other uploads, or free disk space.", limit=_mb(limit))


class UploadError(ValueError):
    """Structured error carrying HTTP status and machine-readable reason."""

    def __init__(self, message: str, *, status: int = 400, reason: str = "invalid",
                 extra: dict[str, Any] | None = None):
        super().__init__(message)
        self.status = int(status)
        self.reason = str(reason)
        self.extra = dict(extra or {})
        #: True once the request body was (partly) read: the HTTP layer
        #: drains an unread chunk body, never one already consumed.
        self.consumed = False

    def body(self) -> dict[str, Any]:
        payload = error_body(self)
        payload["reason"] = self.reason
        payload.update(self.extra)
        return payload


def _mb(value: int) -> int:
    return int(value) // (1024 * 1024)


@dataclass(frozen=True)
class UploadedSource:
    """A committed uploaded file on disk, verified and realpath-contained."""

    upload_id: str
    path: Path
    filename: str
    size: int
    sha256: str
    content_type: str
    purpose: str
    world_id: str | None


def validate_upload_id(value: Any) -> str:
    if not isinstance(value, str) or not UPLOAD_ID_RE.fullmatch(value):
        raise UploadError(Text("Invalid upload path or upload ID."), status=400, reason="invalid_upload_id")
    return value


def _validate_world_id(value: Any) -> str | None:
    if value is None or value == "":
        return None
    text = str(value).strip()
    if not WORLD_ID_RE.fullmatch(text) or text in (".", "..") or "/" in text or "\\" in text:
        raise UploadError(Text("Invalid upload path or upload ID."), status=400, reason="invalid_world_id")
    return text


def _safe_filename(value: Any, fallback: str = "upload.bin") -> str:
    raw = os.path.basename(str(value or "").replace("\\", "/")).strip()
    cleaned = re.sub(r"[\x00-\x1f\x7f]+", "", raw)[:200].strip(" .")
    return cleaned or fallback


def _safe_extension(filename: str) -> str:
    ext = Path(filename).suffix.lower()
    return ext if ext in ALLOWED_EXTENSIONS else ".bin"


def serve_mime(path: Path) -> str:
    """The type a stored upload is served as: a known picture or JSON type
    by its stored extension, otherwise opaque bytes (never HTML or SVG)."""
    return SAFE_SERVE_MIMES.get(Path(path).suffix.lower(), "application/octet-stream")


def _guess_mime(filename: str, supplied: str | None = None) -> str:
    ext = Path(filename).suffix.lower()
    if ext in SAFE_SERVE_MIMES:
        return SAFE_SERVE_MIMES[ext]
    if supplied and isinstance(supplied, str):
        clean = supplied.split(";", 1)[0].strip().lower()
        if clean.startswith(("image/", "application/octet-stream", "application/json",
                             "application/geo+json", "text/plain", "text/csv")):
            return clean
    guessed, _ = mimetypes.guess_type(filename)
    return guessed or "application/octet-stream"


def uploads_root(*, create: bool = True) -> Path:
    root = Path(data_root()) / "uploads"
    if create:
        root.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(root, 0o700)
        except OSError:
            pass
    return root


def _scope_dir(world_id: str | None = None) -> Path:
    root = uploads_root()
    target = (root / "worlds" / world_id) if world_id else (root / "session")
    target.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(target, 0o700)
    except OSError:
        pass
    return target


def _assert_contained(path: Path, root: Path) -> Path:
    real_root = os.path.realpath(str(root))
    real_path = os.path.realpath(str(path))
    if real_path != real_root and not real_path.startswith(real_root + os.sep):
        raise UploadError(Text("Invalid upload path or upload ID."), status=400, reason="invalid_path")
    return Path(real_path)


def _find_meta_path(upload_id: str, world_id: str | None = None) -> Path | None:
    uid = validate_upload_id(upload_id)
    root = uploads_root(create=False)
    if not root.is_dir():
        return None
    candidates: list[Path] = []
    if world_id is not None:
        wid = _validate_world_id(world_id)
        scope = (root / "worlds" / wid) if wid else (root / "session")
        candidates.append(scope / f"{uid}.meta")
    else:
        candidates.append(root / "session" / f"{uid}.meta")
        worlds_sub = root / "worlds"
        if worlds_sub.is_dir():
            for child in sorted(worlds_sub.iterdir()):
                if child.is_dir():
                    candidates.append(child / f"{uid}.meta")
    for candidate in candidates:
        if candidate.is_file():
            return _assert_contained(candidate, root)
    return None


def _read_meta(meta_path: Path) -> dict[str, Any]:
    try:
        raw = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise UploadError(Text("Upload not found. Choose the file again."), status=404, reason="not_found") from exc
    if not isinstance(raw, dict) or raw.get("upload_id") != meta_path.stem:
        raise UploadError(Text("Upload not found. Choose the file again."), status=404, reason="not_found")
    return raw


def _write_meta(meta_path: Path, meta: Mapping[str, Any]) -> None:
    atomic_write_json(str(meta_path), dict(meta))


def _pinned_ids(folder: Path) -> set[str]:
    pinned: set[str] = set()
    for meta_path in folder.glob("*.meta"):
        try:
            meta = _read_meta(meta_path)
        except UploadError:
            continue
        if meta.get("status") == "committed" and meta.get("pinned_by"):
            pinned.add(meta_path.stem)
    return pinned


def _scope_usage_bytes(folder: Path, *, exclude_id: str | None = None) -> int:
    """Bytes of uploads waiting in ``folder``: partial and unpinned committed.

    A picture a saved tracing draft pins is the draft's own storage, kept
    until the draft lets it go; counting it here would let a few kept
    drafts refuse every later import with a quota error nothing can clear.
    """
    total = 0
    if not folder.is_dir():
        return 0
    pinned = _pinned_ids(folder)
    for entry in folder.iterdir():
        if not entry.is_file() or entry.suffix == ".meta":
            continue
        if exclude_id and entry.stem == exclude_id:
            continue
        if entry.stem in pinned and entry.suffix != ".part":
            continue
        try:
            total += entry.stat().st_size
        except OSError:
            pass
    return total


def _limit_for(worlds_root: str | Path, filename: str, purpose: str) -> tuple[int, int]:
    report = import_limit(worlds_root)
    is_rebuild = purpose == "rebuild_source" or Path(filename).suffix.lower() == ".npz"
    file_limit = int(report["rebuild_source_bytes"] if is_rebuild else report["source_bytes"])
    quota_limit = int(report["upload_quota_bytes"])
    return file_limit, quota_limit


def _maybe_lazy_cleanup() -> None:
    global _LAST_LAZY_CLEANUP
    now = time.time()
    if now - _LAST_LAZY_CLEANUP < _CLEANUP_INTERVAL_SECONDS:
        return
    _LAST_LAZY_CLEANUP = now
    try:
        cleanup_uploads(max_age_seconds=STALE_UPLOAD_SECONDS, startup=False)
    except OSError:
        pass


def open_upload(
    *,
    filename: str,
    size: int,
    worlds_root: str | Path,
    content_type: str = "application/octet-stream",
    purpose: str = "import_source",
    world_id: str | None = None,
) -> dict[str, Any]:
    """Create a new chunked upload session and reserve its partial file on disk."""
    _maybe_lazy_cleanup()
    clean_name = _safe_filename(filename)
    if isinstance(size, bool) or not isinstance(size, int) or size < 1:
        raise UploadError(Text("Choose a non-empty file to upload."), status=400, reason="invalid_size")
    clean_purpose = str(purpose or "import_source").strip()
    if clean_purpose not in VALID_PURPOSES:
        raise UploadError(Text("Invalid upload path or upload ID."), status=400, reason="invalid_purpose")
    clean_world = _validate_world_id(world_id)
    file_limit, quota_limit = _limit_for(worlds_root, clean_name, clean_purpose)
    if size > file_limit:
        raise UploadError(
            too_large_text(clean_name, file_limit, import_limit(worlds_root)),
            status=413, reason="too_large", extra={"limit_bytes": file_limit},
        )
    with _LOCK:
        folder = _scope_dir(clean_world)
        used = _scope_usage_bytes(folder)
        if used + size > quota_limit:
            # Reclaim expired files before refusing quota.
            cleanup_uploads(max_age_seconds=STALE_UPLOAD_SECONDS, startup=False)
            used = _scope_usage_bytes(folder)
        if used + size > quota_limit:
            raise UploadError(
                _quota_text(quota_limit),
                status=413, reason="quota_exceeded",
                extra={"limit_bytes": quota_limit, "used_bytes": used},
            )
        upload_id = uuid.uuid4().hex
        ext = _safe_extension(clean_name)
        stored_name = f"{upload_id}{ext}"
        part_path = _assert_contained(folder / f"{upload_id}.part", uploads_root())
        meta_path = _assert_contained(folder / f"{upload_id}.meta", uploads_root())
        now = time.time()
        # Create empty .part file immediately on disk.
        part_path.touch(mode=0o600, exist_ok=False)
        meta = {
            "schema_version": SCHEMA_VERSION,
            "upload_id": upload_id,
            "scope": f"worlds/{clean_world}" if clean_world else "session",
            "world_id": clean_world,
            "filename": clean_name,
            "stored_name": stored_name,
            "content_type": _guess_mime(clean_name, content_type),
            "purpose": clean_purpose,
            "expected_size": int(size),
            "received_bytes": 0,
            "limit_bytes": file_limit,
            "quota_bytes": quota_limit,
            "sha256": None,
            "status": "open",
            "pid": os.getpid(),
            "created_at": now,
            "updated_at": now,
            "pinned_by": [],
        }
        _write_meta(meta_path, meta)
    return {
        "upload_id": upload_id,
        "chunk_bytes": DEFAULT_CHUNK_BYTES,
        "offset": 0,
        "expected_size": int(size),
        "limit_bytes": file_limit,
        "status": "open",
    }


def upload_status(upload_id: str, *, world_id: str | None = None) -> dict[str, Any]:
    """Return current status and authoritative byte offset for resume."""
    with _LOCK:
        meta_path = _find_meta_path(upload_id, world_id=world_id)
        if meta_path is None:
            raise UploadError(Text("Upload not found. Choose the file again."), status=404, reason="not_found")
        meta = _read_meta(meta_path)
        committed = meta.get("status") == "committed"
        return {
            "upload_id": meta["upload_id"],
            "filename": meta["filename"],
            "purpose": meta.get("purpose") or "import_source",
            "status": meta.get("status") or "open",
            "offset": int(meta.get("received_bytes") or 0),
            "expected_size": int(meta.get("expected_size") or 0),
            "chunk_bytes": DEFAULT_CHUNK_BYTES,
            "sha256": meta.get("sha256"),
            "url": f"/api/uploads/{meta['upload_id']}/file" if committed else None,
        }


def write_chunk_stream(
    upload_id: str,
    offset: int,
    stream: BinaryIO,
    content_length: int,
    *,
    worlds_root: str | Path,
) -> dict[str, Any]:
    """Stream raw bytes from ``stream`` directly to ``<upload_id>.part`` at ``offset``.

    Enforces strict sequential chunk ordering, expected_size, the per-file
    limit and scope quota fixed when the upload opened, and enough free disk
    for the rest of the file. The store lock is held only to check and to
    record: the network read runs with the upload marked busy, so a slow or
    stalled client blocks nobody else. On a short read or disconnect the file
    is truncated back to ``offset`` so a resume starts at a chunk boundary.
    """
    uid = validate_upload_id(upload_id)
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise UploadError(_INTERRUPTED, status=400, reason="invalid_offset")
    if isinstance(content_length, bool) or not isinstance(content_length, int) or content_length < 1:
        raise UploadError(_INTERRUPTED, status=400, reason="invalid_chunk_size")
    if content_length > MAX_CHUNK_BYTES:
        raise UploadError(_INTERRUPTED, status=413, reason="chunk_too_large",
                          extra={"max_chunk_bytes": MAX_CHUNK_BYTES})
    with _LOCK:
        meta_path = _find_meta_path(uid)
        if meta_path is None:
            raise UploadError(_NOT_FOUND, status=404, reason="not_found")
        if uid in _BUSY:
            raise UploadError(_BUSY_TEXT, status=409, reason="busy")
        meta = _read_meta(meta_path)
        if meta.get("status") != "open":
            raise UploadError(_FINISHED, status=409, reason="already_committed")
        part_path = _assert_contained(meta_path.with_suffix(".part"), uploads_root())
        if not part_path.is_file():
            raise UploadError(_NOT_FOUND, status=404, reason="not_found")
        current = int(part_path.stat().st_size)
        if offset != current:
            raise UploadError(
                _INTERRUPTED, status=409, reason="offset_mismatch",
                extra={"expected_offset": current, "received_offset": offset},
            )
        expected = int(meta["expected_size"])
        name = str(meta.get("filename") or "")
        # The limits are the ones the upload opened under: free disk shrinks
        # as this very file is written, so re-deriving 0.5% of it per chunk
        # would refuse the last chunks of a file that was allowed to start.
        file_limit = int(meta.get("limit_bytes") or 0)
        quota_limit = int(meta.get("quota_bytes") or 0)
        if not file_limit or not quota_limit:
            file_limit, quota_limit = _limit_for(worlds_root, name, meta.get("purpose") or "import_source")
        effective_limit = min(expected, file_limit)
        if offset + content_length > effective_limit:
            raise UploadError(
                too_large_text(name, file_limit, import_limit(worlds_root)),
                status=413, reason="too_large",
                extra={"limit_bytes": effective_limit, "expected_size": expected},
            )
        folder = meta_path.parent
        used_others = _scope_usage_bytes(folder, exclude_id=uid)
        if used_others + offset + content_length > quota_limit:
            raise UploadError(
                _quota_text(quota_limit), status=413, reason="quota_exceeded",
                extra={"limit_bytes": quota_limit, "used_bytes": used_others + offset},
            )
        try:
            free = int(shutil.disk_usage(folder).free)
        except OSError:
            free = None
        if free is not None and free < (expected - offset) + DISK_HEADROOM_BYTES:
            raise UploadError(
                Text("Not enough free disk space for {name}.", name=name),
                status=507, reason="disk_full", extra={"free_disk_bytes": free},
            )
        _BUSY.add(uid)
    written = 0
    try:
        try:
            with open(part_path, "r+b") as handle:
                handle.seek(offset)
                remaining = content_length
                while remaining > 0:
                    buf = stream.read(min(STREAM_BUFFER_BYTES, remaining))
                    if not buf:
                        raise UploadError(
                            _INTERRUPTED, status=400, reason="incomplete_chunk",
                            extra={"expected_offset": offset},
                        )
                    handle.write(buf)
                    written += len(buf)
                    remaining -= len(buf)
        except BaseException:
            # Roll back the partial write to the clean pre-chunk offset.
            try:
                with open(part_path, "r+b") as handle:
                    handle.truncate(offset)
            except OSError:
                pass
            raise
        new_offset = offset + written
        with _LOCK:
            # A cancel that arrived mid-chunk removed the sidecar; writing it
            # back would resurrect an upload the author threw away.
            if not meta_path.is_file():
                part_path.unlink(missing_ok=True)
                raise UploadError(_NOT_FOUND, status=404, reason="not_found")
            meta = _read_meta(meta_path)
            meta["received_bytes"] = new_offset
            meta["updated_at"] = time.time()
            _write_meta(meta_path, meta)
    except UploadError as exc:
        exc.consumed = True
        raise
    finally:
        with _LOCK:
            _BUSY.discard(uid)
    return {
        "upload_id": uid,
        "offset": new_offset,
        "expected_size": expected,
        "remaining_bytes": max(0, expected - new_offset),
        "status": "open",
    }


def _stream_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            block = handle.read(HASH_BUFFER_BYTES)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def sha256_of(source: bytes | os.PathLike[str]) -> str:
    """Compute SHA-256 hex digest of a file Path (streamed) or bytes buffer."""
    if isinstance(source, (str, os.PathLike)):
        return _stream_sha256(Path(source))
    return hashlib.sha256(source).hexdigest()


def commit_upload(upload_id: str, *, size: int, sha256: str) -> dict[str, Any]:
    """Verify final byte count and streaming SHA-256, then atomically commit.

    The hash of a multi-gigabyte file runs outside the store lock, with the
    upload marked busy so no chunk, cancel or cleanup touches it meanwhile.
    """
    uid = validate_upload_id(upload_id)
    if isinstance(size, bool) or not isinstance(size, int) or size < 1:
        raise UploadError(_CHANGED, status=400, reason="invalid_size")
    expected_hash = str(sha256 or "").strip().lower()
    if not SHA256_RE.fullmatch(expected_hash):
        raise UploadError(_CHANGED, status=400, reason="invalid_sha256")
    with _LOCK:
        meta_path = _find_meta_path(uid)
        if meta_path is None:
            raise UploadError(_NOT_FOUND, status=404, reason="not_found")
        if uid in _BUSY:
            raise UploadError(_BUSY_TEXT, status=409, reason="busy")
        meta = _read_meta(meta_path)
        if meta.get("status") == "committed":
            if int(meta.get("expected_size") or 0) == size and meta.get("sha256") == expected_hash:
                return _committed_response(meta)
            raise UploadError(_FINISHED, status=409, reason="already_committed")
        part_path = _assert_contained(meta_path.with_suffix(".part"), uploads_root())
        if not part_path.is_file():
            raise UploadError(_NOT_FOUND, status=404, reason="not_found")
        actual_size = int(part_path.stat().st_size)
        expected_size = int(meta.get("expected_size") or 0)
        if actual_size != expected_size or actual_size != size:
            raise UploadError(
                _CHANGED, status=409, reason="size_mismatch",
                extra={"received_bytes": actual_size, "expected_size": expected_size, "commit_size": size},
            )
        _BUSY.add(uid)
    try:
        actual_hash = _stream_sha256(part_path)
        with _LOCK:
            if not meta_path.is_file():
                part_path.unlink(missing_ok=True)
                raise UploadError(_NOT_FOUND, status=404, reason="not_found")
            if actual_hash != expected_hash:
                # Remove the corrupt file so it cannot be committed or reused.
                part_path.unlink(missing_ok=True)
                meta_path.unlink(missing_ok=True)
                raise UploadError(
                    _CHANGED, status=422, reason="hash_mismatch",
                    extra={"expected_sha256": expected_hash, "actual_sha256": actual_hash},
                )
            meta = _read_meta(meta_path)
            stored_name = str(meta.get("stored_name") or f"{uid}.bin")
            final_path = _assert_contained(meta_path.parent / stored_name, uploads_root())
            replace_file(part_path, final_path)
            meta["status"] = "committed"
            meta["received_bytes"] = actual_size
            meta["sha256"] = actual_hash
            meta["updated_at"] = time.time()
            _write_meta(meta_path, meta)
            return _committed_response(meta)
    finally:
        with _LOCK:
            _BUSY.discard(uid)


def _committed_response(meta: Mapping[str, Any]) -> dict[str, Any]:
    uid = str(meta["upload_id"])
    return {
        "upload_id": uid,
        "filename": str(meta["filename"]),
        "size": int(meta["expected_size"]),
        "sha256": str(meta["sha256"]),
        "content_type": str(meta.get("content_type") or "application/octet-stream"),
        "purpose": str(meta.get("purpose") or "import_source"),
        "status": "committed",
        "url": f"/api/uploads/{uid}/file",
    }


def cancel_upload(upload_id: str, *, force: bool = False) -> dict[str, Any]:
    """Delete an open partial file or unpinned committed upload.

    A chunk being streamed when the cancel arrives finds the sidecar gone
    when it finishes and removes its partial file itself.
    """
    uid = validate_upload_id(upload_id)
    with _LOCK:
        meta_path = _find_meta_path(uid)
        if meta_path is None:
            raise UploadError(_NOT_FOUND, status=404, reason="not_found")
        meta = _read_meta(meta_path)
        pins = list(meta.get("pinned_by") or [])
        if pins and not force:
            raise UploadError(Text("A saved tracing draft still uses this file."),
                              status=409, reason="pinned")
        part_path = _assert_contained(meta_path.with_suffix(".part"), uploads_root())
        stored_name = str(meta.get("stored_name") or f"{uid}.bin")
        final_path = _assert_contained(meta_path.parent / stored_name, uploads_root())
        busy = uid in _BUSY
        for target in (meta_path, final_path) if busy else (part_path, final_path, meta_path):
            try:
                target.unlink(missing_ok=True)
            except OSError:
                pass
    return {"deleted": True, "upload_id": uid}


def resolve_upload(upload_id: str, *, world_id: str | None = None) -> UploadedSource:
    """Resolve a committed upload_id to its verified Path on disk (never reads bytes)."""
    uid = validate_upload_id(upload_id)
    with _LOCK:
        meta_path = _find_meta_path(uid, world_id=world_id)
        if meta_path is None:
            raise UploadError(_NOT_FOUND, status=404, reason="not_found")
        meta = _read_meta(meta_path)
        if meta.get("status") != "committed":
            raise UploadError(_BUSY_TEXT, status=409, reason="not_committed")
        if world_id is not None and meta.get("world_id") not in (None, world_id):
            raise UploadError(_NOT_FOUND, status=403, reason="wrong_world")
        stored_name = str(meta.get("stored_name") or f"{uid}.bin")
        final_path = _assert_contained(meta_path.parent / stored_name, uploads_root())
        if not final_path.is_file():
            raise UploadError(_NOT_FOUND, status=404, reason="not_found")
        actual_size = int(final_path.stat().st_size)
        if actual_size != int(meta.get("expected_size") or -1):
            raise UploadError(_CHANGED, status=409, reason="size_mismatch")
        return UploadedSource(
            upload_id=uid,
            path=final_path,
            filename=str(meta["filename"]),
            size=actual_size,
            sha256=str(meta["sha256"]),
            content_type=str(meta.get("content_type") or "application/octet-stream"),
            purpose=str(meta.get("purpose") or "import_source"),
            world_id=meta.get("world_id"),
        )


def pin_upload(upload_id: str, owner: str) -> None:
    """Pin a committed upload so 24h cleanup preserves it while ``owner`` references it."""
    uid = validate_upload_id(upload_id)
    tag = str(owner or "").strip()[:120]
    if not tag:
        return
    with _LOCK:
        meta_path = _find_meta_path(uid)
        if meta_path is None:
            raise UploadError(Text("Upload not found. Choose the file again."), status=404, reason="not_found")
        meta = _read_meta(meta_path)
        if meta.get("status") != "committed":
            raise UploadError(_BUSY_TEXT, status=409, reason="not_committed")
        pins = list(meta.get("pinned_by") or [])
        if tag not in pins:
            pins.append(tag)
            meta["pinned_by"] = pins
            meta["updated_at"] = time.time()
            _write_meta(meta_path, meta)


def unpin_upload(upload_id: str, owner: str) -> None:
    """Release a pin held by ``owner`` on a committed upload."""
    uid = validate_upload_id(upload_id)
    tag = str(owner or "").strip()[:120]
    with _LOCK:
        meta_path = _find_meta_path(uid)
        if meta_path is None:
            return
        meta = _read_meta(meta_path)
        pins = [item for item in (meta.get("pinned_by") or []) if item != tag]
        if pins != (meta.get("pinned_by") or []):
            meta["pinned_by"] = pins
            meta["updated_at"] = time.time()
            _write_meta(meta_path, meta)


def store_committed_file(
    source_path: Path,
    *,
    filename: str,
    worlds_root: str | Path,
    purpose: str = "import_mosaic",
    content_type: str = "image/png",
    world_id: str | None = None,
    move: bool = False,
) -> dict[str, Any]:
    """Commit an already-written server file into the upload store.

    ``move=True`` renames ``source_path`` into place (it must sit on the
    upload store's disk, as ``scratch_path()`` files do) instead of copying.
    """
    clean_name = _safe_filename(filename)
    size = int(source_path.stat().st_size)
    sha256 = _stream_sha256(source_path)
    opened = open_upload(
        filename=clean_name, size=size, worlds_root=worlds_root,
        content_type=content_type, purpose=purpose, world_id=world_id,
    )
    uid = opened["upload_id"]
    with _LOCK:
        meta_path = _find_meta_path(uid)
        assert meta_path is not None
        part_path = _assert_contained(meta_path.with_suffix(".part"), uploads_root())
        if move:
            replace_file(source_path, part_path)
        else:
            with open(source_path, "rb") as src, open(part_path, "wb") as dst:
                while True:
                    buf = src.read(HASH_BUFFER_BYTES)
                    if not buf:
                        break
                    dst.write(buf)
        meta = _read_meta(meta_path)
        meta["received_bytes"] = size
        _write_meta(meta_path, meta)
    return commit_upload(uid, size=size, sha256=sha256)


def scratch_path(world_id: str | None = None) -> Path:
    """A new empty file in the upload store for server-side decoding.

    It ends in ``.part`` with no sidecar, so a crash leaves nothing the
    next start's cleanup does not remove.
    """
    import tempfile
    folder = _scope_dir(_validate_world_id(world_id))
    fd, name = tempfile.mkstemp(prefix="scratch-", suffix=".part", dir=str(folder))
    os.close(fd)
    return Path(name)


def store_committed_bytes(
    data: bytes,
    *,
    filename: str,
    worlds_root: str | Path,
    purpose: str = "import_mosaic",
    content_type: str = "image/png",
    world_id: str | None = None,
) -> dict[str, Any]:
    """Store server-produced bytes (e.g. a built mosaic) as a committed upload."""
    clean_name = _safe_filename(filename)
    size = len(data)
    sha256 = hashlib.sha256(data).hexdigest()
    opened = open_upload(
        filename=clean_name, size=size, worlds_root=worlds_root,
        content_type=content_type, purpose=purpose, world_id=world_id,
    )
    uid = opened["upload_id"]
    with _LOCK:
        meta_path = _find_meta_path(uid)
        assert meta_path is not None
        part_path = _assert_contained(meta_path.with_suffix(".part"), uploads_root())
        part_path.write_bytes(data)
        meta = _read_meta(meta_path)
        meta["received_bytes"] = size
        _write_meta(meta_path, meta)
    return commit_upload(uid, size=size, sha256=sha256)


def resolve_source_input(
    entry: Mapping[str, Any],
    *,
    filename_key: str = "filename",
    fallback_name: str = "source-map",
    world_id: str | None = None,
) -> tuple[Path | bytes, str, int]:
    """Return ``(Path, filename, size)`` for an ``upload_id`` entry, or
    ``(bytes, filename, size)`` for a legacy base64 ``data_url`` entry.

    NEVER calls ``path.read_bytes()``: Part B reads directly from the returned Path.
    """
    uid = entry.get("upload_id")
    if uid:
        uploaded = resolve_upload(str(uid), world_id=world_id)
        supplied_name = str(entry.get(filename_key) or entry.get("name") or "").strip()
        return uploaded.path, supplied_name or uploaded.filename, uploaded.size
    data_url = str(entry.get("data_url") or "")
    header, sep, encoded = data_url.partition(",")
    if not sep or not header.startswith("data:") or not header.endswith(";base64"):
        raise ValueError("Source must supply an upload_id or base64 data URL")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("That upload could not be decoded") from exc
    supplied_name = str(entry.get(filename_key) or entry.get("name") or fallback_name).strip() or fallback_name
    return raw, supplied_name, len(raw)


def _pid_alive(pid: Any) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    if pid == os.getpid():
        return True
    # Never os.kill(pid, 0): on Windows that ends the process it asks about.
    return process_alive(pid)


def cleanup_uploads(
    *,
    max_age_seconds: float = STALE_UPLOAD_SECONDS,
    startup: bool = False,
    now: float | None = None,
) -> dict[str, int]:
    """Delete stale partial files and expired unpinned committed uploads.

    Called at server startup (``startup=True``) and lazily at runtime.
    Never removes committed uploads pinned by an active tracing draft.
    """
    current = time.time() if now is None else float(now)
    removed_partials = 0
    removed_committed = 0
    removed_orphans = 0
    root = uploads_root(create=False)
    if not root.is_dir():
        return {
            "removed_partials": 0,
            "removed_committed": 0,
            "removed_orphans": 0,
        }
    with _LOCK:
        folders = [root / "session"]
        worlds_sub = root / "worlds"
        if worlds_sub.is_dir():
            folders.extend(child for child in worlds_sub.iterdir() if child.is_dir())
        for folder in folders:
            if not folder.is_dir():
                continue
            known_files: set[str] = set()
            for meta_path in list(folder.glob("*.meta")):
                try:
                    meta = _read_meta(meta_path)
                except UploadError:
                    try:
                        age = current - meta_path.stat().st_mtime
                    except OSError:
                        continue
                    if startup or age >= max_age_seconds:
                        meta_path.unlink(missing_ok=True)
                        removed_orphans += 1
                    continue
                uid = str(meta["upload_id"])
                stored_name = str(meta.get("stored_name") or f"{uid}.bin")
                known_files.add(meta_path.name)
                known_files.add(f"{uid}.part")
                known_files.add(stored_name)
                if uid in _BUSY:
                    continue
                status = meta.get("status")
                updated = float(meta.get("updated_at") or meta.get("created_at") or 0.0)
                age = max(0.0, current - updated)
                if status != "committed":
                    stale_startup = startup and (
                        not _pid_alive(meta.get("pid")) or age >= STARTUP_PART_GRACE_SECONDS
                    )
                    if stale_startup or age >= max_age_seconds:
                        (folder / f"{uid}.part").unlink(missing_ok=True)
                        meta_path.unlink(missing_ok=True)
                        removed_partials += 1
                else:
                    pins = list(meta.get("pinned_by") or [])
                    if not pins and age >= max_age_seconds:
                        (folder / stored_name).unlink(missing_ok=True)
                        (folder / f"{uid}.part").unlink(missing_ok=True)
                        meta_path.unlink(missing_ok=True)
                        removed_committed += 1
            # Sweep orphan .part / .bin files lacking a sidecar.
            for entry in list(folder.iterdir()):
                if not entry.is_file() or entry.name in known_files:
                    continue
                try:
                    age = max(0.0, current - entry.stat().st_mtime)
                except OSError:
                    continue
                if (startup and entry.suffix == ".part") or age >= max_age_seconds:
                    try:
                        entry.unlink(missing_ok=True)
                        removed_orphans += 1
                    except OSError:
                        pass
    return {
        "removed_partials": removed_partials,
        "removed_committed": removed_committed,
        "removed_orphans": removed_orphans,
    }
