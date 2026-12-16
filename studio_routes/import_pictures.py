"""Big imported pictures for the tracing view (IM-1 part B).

``GET /api/import-workshop/picture?upload=<id>`` describes an uploaded
picture's tile pyramid (world/picture_tiles.py), building it on first use;
``.../picture/working`` and ``.../picture/tile`` serve its working image and
one tile. The upload itself comes from part A's store (world/upload_stream).
"""

from __future__ import annotations

import re
from typing import Any, Optional

from studio_routes.parsers import FileResponse, JsonResponse, QueryParams, RouteResponse
from world import picture_tiles
from world.ui_text import error_body

_UPLOAD_ID = re.compile(r"^[a-f0-9]{32}$")
_NUMBER = re.compile(r"^[0-9]{1,6}$")
# A built pyramid never changes under its key (the upload's SHA-256).
_IMMUTABLE = "private, max-age=31536000, immutable"


def _first(query: QueryParams, key: str) -> str:
    return (query.get(key) or [""])[0]


def _upload(query: QueryParams) -> Optional[Any]:
    upload_id = _first(query, "upload")
    if not _UPLOAD_ID.match(upload_id):
        return None
    try:
        from world.upload_stream import UploadError, resolve_upload
    except ImportError:  # pragma: no cover - before part A lands
        return None
    try:
        return resolve_upload(upload_id)
    except (UploadError, OSError, ValueError):
        return None


def _missing() -> JsonResponse:
    return JsonResponse(error_body(ValueError("That picture is no longer available; import it again")), 404)


def get_import_picture(query: QueryParams) -> RouteResponse:
    upload = _upload(query)
    if upload is None:
        return _missing()
    try:
        record = picture_tiles.describe(upload.path, upload.sha256)
    except (OSError, ValueError) as error:
        return JsonResponse(error_body(error), 400)
    return JsonResponse({**record, "key": upload.sha256 if record.get("tiled") else ""})


def _key(query: QueryParams) -> str:
    key = _first(query, "key")
    return key if picture_tiles._valid_key(key) else ""


def get_import_picture_working(query: QueryParams) -> RouteResponse:
    path = picture_tiles.working_file(_key(query)) if _key(query) else None
    if path is None:
        return _missing()
    kind = "image/png" if path.suffix == ".png" else "image/jpeg"
    return FileResponse(str(path), content_type=kind, cache_control=_IMMUTABLE)


def get_import_picture_tile(query: QueryParams) -> RouteResponse:
    key = _key(query)
    numbers = [_first(query, name) for name in ("level", "column", "row")]
    if not key or not all(_NUMBER.match(value) for value in numbers):
        return _missing()
    path = picture_tiles.tile_file(key, *(int(value) for value in numbers))
    if path is None:
        return _missing()
    kind = "image/png" if path.suffix == ".png" else "image/jpeg"
    return FileResponse(str(path), content_type=kind, cache_control=_IMMUTABLE)
