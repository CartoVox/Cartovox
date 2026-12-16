"""HTTP adapters for streamed chunked uploads and streamed portable drafts (IM-1 Part A)."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
import re
from typing import Any

from studio_routes.parsers import FileResponse, JsonResponse, RouteResponse
from world.ui_text import Text, error_body
from world import upload_stream

Body = Mapping[str, Any]
Query = Mapping[str, Sequence[str]]
Context = Mapping[str, Callable[..., Any]]

_UPLOAD_STATUS_RE = re.compile(r"^/api/uploads/(?P<upload_id>[a-f0-9]{32})$")
_UPLOAD_FILE_RE = re.compile(r"^/api/uploads/(?P<upload_id>[a-f0-9]{32})/file$")
_UPLOAD_COMMIT_RE = re.compile(r"^/api/uploads/(?P<upload_id>[a-f0-9]{32})/commit$")
_UPLOAD_CHUNK_RE = re.compile(r"^/api/uploads/(?P<upload_id>[a-f0-9]{32})/chunk$")
_DRAFT_FILE_RE = re.compile(r"^/api/tracing-drafts/(?P<draft_id>[a-f0-9]{32})/file$")

UPLOAD_ROUTES: tuple[tuple[str, str], ...] = (
    ("POST", "/api/uploads"),
    ("POST", "/api/uploads/{upload_id}/chunk"),
    ("POST", "/api/uploads/{upload_id}/commit"),
    ("GET", "/api/uploads/{upload_id}"),
    ("GET", "/api/uploads/{upload_id}/file"),
    ("DELETE", "/api/uploads/{upload_id}"),
    ("GET", "/api/tracing-drafts/{draft_id}/file"),
)


def is_chunk_upload_path(path: str) -> bool:
    """True when ``path`` targets the raw-binary chunk upload endpoint."""
    return path.startswith("/api/uploads/") and path.endswith("/chunk")


def match_chunk_upload_id(path: str) -> str | None:
    """Return upload_id if ``path`` is the raw binary chunk endpoint, else None."""
    match = _UPLOAD_CHUNK_RE.fullmatch(path)
    return match.group("upload_id") if match else None


def _worlds_root(context: Context | None) -> str:
    supplier = (context or {}).get("worlds_root")
    if callable(supplier):
        return str(supplier())
    from world.paths import worlds_root
    return str(worlds_root())


def dispatch_upload_route(
    method: str,
    path: str,
    *,
    query: Query | None = None,
    body: Body | None = None,
    context: Context | None = None,
) -> RouteResponse | None:
    """Dispatch JSON/file upload routes (raw binary /chunk is streamed by studio.py)."""
    verb = method.upper()
    try:
        if verb == "POST" and path == "/api/uploads":
            payload = body or {}
            opened = upload_stream.open_upload(
                filename=str(payload.get("filename") or ""),
                size=payload.get("size"),
                worlds_root=_worlds_root(context),
                content_type=str(payload.get("content_type") or "application/octet-stream"),
                purpose=str(payload.get("purpose") or "import_source"),
                world_id=payload.get("world_id"),
            )
            return JsonResponse(opened, 201)

        if verb == "POST":
            match = _UPLOAD_COMMIT_RE.fullmatch(path)
            if match:
                payload = body or {}
                committed = upload_stream.commit_upload(
                    match.group("upload_id"),
                    size=payload.get("size"),
                    sha256=str(payload.get("sha256") or ""),
                )
                return JsonResponse(committed, 200)

        if verb == "GET":
            match = _UPLOAD_STATUS_RE.fullmatch(path)
            if match:
                return JsonResponse(upload_stream.upload_status(match.group("upload_id")), 200)
            match = _UPLOAD_FILE_RE.fullmatch(path)
            if match:
                uploaded = upload_stream.resolve_upload(match.group("upload_id"))
                # An upload is whatever the author picked: serve it as a
                # picture or opaque bytes, sandboxed, never as a page.
                return FileResponse(
                    str(uploaded.path),
                    content_type=upload_stream.serve_mime(uploaded.path),
                    cache_control="private, max-age=3600",
                    sandboxed=True,
                )
            match = _DRAFT_FILE_RE.fullmatch(path)
            if match:
                from world.tracing_drafts import export_portable_draft_file
                temp_path, download_name = export_portable_draft_file(match.group("draft_id"))
                return FileResponse(
                    str(temp_path),
                    content_type="application/json; charset=utf-8",
                    download_name=download_name,
                    remove_after=True,
                )

        if verb == "DELETE":
            match = _UPLOAD_STATUS_RE.fullmatch(path)
            if match:
                return JsonResponse(upload_stream.cancel_upload(match.group("upload_id")), 200)
    except upload_stream.UploadError as exc:
        return JsonResponse(exc.body(), exc.status)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (ValueError, OSError) as exc:
        return JsonResponse(error_body(exc), 400)

    # Return 400 on malformed upload IDs under /api/uploads/ instead of 404 fallthrough.
    if path.startswith("/api/uploads/"):
        return JsonResponse(error_body(Text("Invalid upload path or upload ID.")), 400)
    return None
