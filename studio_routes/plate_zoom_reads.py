"""Closer looks at an atlas plate (world/plate_zoom.py).

* ``GET …/plate-zoom?path=plates/<file>`` (a World atlas plate) or
  ``?region=R&level=L&id=P`` (a region world's plate): the plate's map
  field, its closer levels and the tile its blocks keep to, as JSON;
* ``GET …/plate-zoom/block?…&zoom=K&x=&y=&w=&h=&ratio=``: one block of
  closer level ``K`` as WebP;
* ``GET …/plate-zoom/labels?…`` (the same block): where that block set its
  names, in the plate's pixels, for the label editor while zoomed in.

Nothing is written into the world; blocks are kept in memory.
"""

from __future__ import annotations

from collections.abc import Mapping
import zipfile

from studio_routes.parsers import BinaryResponse, JsonResponse, RouteResponse, query_value
from studio_routes.world_read_common import Query
from world.ui_text import error_body

#: The query names a closer look reads: the plate (``path``, or ``region``,
#: ``level`` and ``id``) and the block (``zoom``, its closer level, and
#: ``x``, ``y``, ``w``, ``h`` and the screen's ``ratio``).
NAMES = ("path", "region", "level", "id", "lang", "zoom", "x", "y", "w", "h", "ratio")


def _asked(query: Query) -> dict:
    return {name: query_value(query, name) for name in NAMES}


def _guarded(read):
    """Answer the errors every closer look shares."""
    def answer(world_id: str, world_dir: str, query: Query,
               params: Mapping[str, str]) -> RouteResponse:
        from world.plate_zoom import NoCloserLook
        try:
            return read(world_dir, _asked(query))
        except NoCloserLook as exc:
            return JsonResponse({**error_body(exc), "levels": 0}, 404)
        except FileNotFoundError as exc:
            return JsonResponse(error_body(exc), 409)
        except (KeyError, LookupError) as exc:
            return JsonResponse({"error": str(exc.args[0] if exc.args else exc)}, 404)
        except (ValueError, TypeError, EOFError, zipfile.BadZipFile) as exc:
            return JsonResponse(error_body(exc), 400)
        except MemoryError as exc:
            return JsonResponse(error_body(exc), 503)
        except OSError as exc:
            return JsonResponse(error_body(exc), 503)
    answer.__name__ = read.__name__
    answer.__doc__ = read.__doc__
    return answer


def get_plate_zoom(world_id: str, world_dir: str, query: Query,
                   params: Mapping[str, str]) -> RouteResponse:
    """A plate's map field and closer levels. A sheet without them -- a
    city plan, a curved world sheet, a plate whose sheet or fields are
    missing -- answers with none, and the viewer only magnifies it."""
    from world.plate_zoom import describe
    try:
        return JsonResponse(describe(world_dir, _asked(query)))
    except (OSError, LookupError, ValueError, TypeError, EOFError, zipfile.BadZipFile) as exc:
        return JsonResponse({**error_body(exc), "levels": 0})


@_guarded
def get_plate_zoom_block(world_dir: str, asked: dict) -> RouteResponse:
    """One block of a plate's closer level, as WebP."""
    from world.plate_zoom import block_bytes
    body = block_bytes(world_dir, asked)
    return BinaryResponse(body, "image/webp", cache_control="private, max-age=3600")


@_guarded
def get_plate_zoom_labels(world_dir: str, asked: dict) -> RouteResponse:
    """Where one block of a plate's closer level set its names, in the
    plate's pixels, as JSON."""
    from world.plate_zoom import block_labels
    return JsonResponse(block_labels(world_dir, asked))
