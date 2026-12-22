"""Small pictures of a world's own maps (1.0 polish items 18 and 33).

The Map layers drawer and the command palette show each map as a picture of
this world rather than as a name to guess from. A thumbnail is the map's own
drawing, reduced: a saved sheet is read and shrunk, a saved-field view is
drawn once at its plain size and shrunk. Either way the result is a small
JPEG kept under ``previews/maps/`` (rebuildable cache, like the Atlas plate
previews), named by the revision of what it was drawn from, so an edit that
changes a map makes a new picture and a visit that changes nothing reads
the kept one.

Thumbnails are always the plain equirectangular drawing, cropped to the
drawer's 2:1 frame: the drawer is choosing a map, not reading it, and a
projected or keyed copy per look would multiply the cache for no gain.
"""
from __future__ import annotations

from collections.abc import Mapping
import glob
import io
import os
import re
import tempfile

from studio_routes.parsers import FileResponse, JsonResponse, RouteResponse, query_flag, query_value
from studio_routes.world_read_common import Query
from world.ui_text import Text, error_body, write_refusal
from world.windows_safe import replace_file

THUMB_DIR = ("previews", "maps")
#: Twice the drawer's 80 px tile, so it stays sharp on a Retina screen.
THUMB_SIZE = (160, 80)
#: The saved relief shown full width while the interactive map opens.
OPENING_SIZE = (640, 320)
_VIEW_ID = re.compile(r"^[a-z0-9_]{1,64}$")
_FILE_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,96}\.(?:png|webp|jpe?g)$")
_REVISION = re.compile(r"^[0-9a-f]{1,40}$")


def _source(world_dir: str, query: Query) -> tuple[str, str, object] | JsonResponse:
    """(cache stem, revision, how to read the picture) for a request."""
    from world import render_cache

    view = query_value(query, "view", "") or ""
    name = query_value(query, "file", "") or ""
    if bool(view) == bool(name):
        return JsonResponse(error_body(Text("Name one map view or one saved map file")), 400)
    if name:
        if not _FILE_NAME.match(name) or name.startswith("."):
            return JsonResponse(error_body(Text("Invalid path")), 400)
        from world.data_sheets import ensure
        ensure(world_dir, name)
        path = os.path.join(world_dir, name)
        if not os.path.isfile(path):
            return JsonResponse(error_body(Text("Map not found")), 404)
        return f"file-{os.path.splitext(name)[0]}", render_cache.file_revision(path), path
    from world.dynamic_maps import DYNAMIC_VIEW_IDS

    if not _VIEW_ID.match(view) or view not in DYNAMIC_VIEW_IDS:
        return JsonResponse(error_body(Text("Map not found")), 404)
    return f"view-{view}", render_cache.view_revision(world_dir, view), view


def _picture(world_dir: str, source: object):
    """The full-size picture, opened with Pillow."""
    from PIL import Image

    if isinstance(source, str) and os.path.isabs(source):
        return Image.open(source)
    from world.dynamic_maps import render_dynamic_map
    from world.manifest import shared_reads

    with shared_reads():
        body = render_dynamic_map(world_dir, str(source))
    return Image.open(io.BytesIO(body))


def _write_thumbnail(world_dir: str, source: object, target: str, size: tuple[int, int]) -> None:
    from PIL import ImageOps

    folder = os.path.dirname(target)
    os.makedirs(folder, exist_ok=True)
    with _picture(world_dir, source) as image:
        small = ImageOps.fit(image.convert("RGB"), size, method=3)
    # A temporary file of its own: a drawer and the palette may ask for the
    # same picture at once.
    descriptor, temporary = tempfile.mkstemp(prefix=".tmp-", suffix=".jpg", dir=folder)
    os.close(descriptor)
    try:
        small.save(temporary, "JPEG", quality=80, optimize=True)
        replace_file(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def get_map_thumbnail(_world_id: str, world_dir: str, query: Query,
                      _params: Mapping[str, str]) -> RouteResponse:
    """A shelf thumbnail or the larger saved opening picture, drawn once."""
    found = _source(world_dir, query)
    if isinstance(found, JsonResponse):
        return found
    stem, revision, source = found
    opening = query_flag(query, "opening", False) and os.path.isabs(source)
    if opening:
        stem = f"opening-{stem}"
    size = OPENING_SIZE if opening else THUMB_SIZE
    folder = os.path.join(world_dir, *THUMB_DIR)
    target = os.path.join(folder, f"{stem}-{revision}.jpg")
    if not os.path.isfile(target):
        try:
            _write_thumbnail(world_dir, source, target, size)
        except FileNotFoundError as exc:
            return JsonResponse(error_body(exc), 404)
        except (OSError, KeyError, ValueError) as exc:
            return JsonResponse(error_body(Text("Preview could not be built: {error}", error=write_refusal(exc) or str(exc))), 409)
        # The picture this one replaces is no longer anything's.
        for old in glob.glob(os.path.join(glob.escape(folder), f"{glob.escape(stem)}-*.jpg")):
            if old != target:
                try:
                    os.unlink(old)
                except OSError:
                    pass
    # An address carrying the catalogue's own revision names one picture.
    named = _REVISION.match(query_value(query, "rev", "") or "")
    control = "private, max-age=31536000, immutable" if named else "private, no-cache"
    return FileResponse(target, content_type="image/jpeg", cache_control=control,
                        etag=f"thumb-{stem}-{revision}")
