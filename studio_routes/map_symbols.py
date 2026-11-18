"""Map symbols: the vector library and the placed tiles of a saved world.

``GET /api/worlds/<id>/map-symbols`` answers the library (``kind=library``,
the default): the symbol drawings in the world's map style's set (or the
``set`` asked for, such as ``line_art``) and what
the browser needs to ask for tiles. With ``kind=tile`` and ``level``, ``x``,
``y`` (and ``rev``) it answers the symbols placed in that tile
(world/symbol_placement.py). Neither writes the world.

``GET /api/worlds/<id>/map-names?z=<zoom>`` answers the names the World map
letters at one label zoom (world/world_labels.py); ``heights=metric`` or
``heights=imperial`` writes each summit's height after its name. It writes
nothing of the world's either; the answer is kept in its cache
(world/kept_answers.py).
"""
from __future__ import annotations

from collections.abc import Mapping
import os
import zipfile

from studio_routes.parsers import FileResponse, JsonResponse, RouteResponse, query_value
from studio_routes.world_read_common import Query, _integer_query
from world.ui_text import error_body


def get_map_symbols(_world_id: str, world_dir: str, query: Query,
                    _params: Mapping[str, str]) -> RouteResponse:
    from world import map_symbols, symbol_placement
    try:
        kind = query_value(query, "kind", "library")
        if kind == "library":
            capability = symbol_placement.capability(world_dir)
            # The author may draw the symbols in another family than the
            # look's own: line art on any look (``set=line_art``).
            chosen = query_value(query, "set", "") or ""
            if chosen.startswith("pack:"):
                # The author's own symbol pack (world/symbol_packs.py) over
                # the look's own set, wherever the pack has that subject.
                from world import symbol_packs
                from world.presentation import load_presentation
                library = symbol_packs.world_library(
                    map_symbols.library(capability["set"]), chosen[5:],
                    load_presentation(world_dir).get("map_style"))
                return JsonResponse({**capability, "set": chosen, "library": library})
            if chosen:
                if chosen not in map_symbols.SETS:
                    raise ValueError("unknown map symbol set")
                capability = {**capability, "set": chosen}
            return JsonResponse({**capability, "library": map_symbols.library(capability["set"])})
        if kind != "tile":
            raise ValueError("map symbols kind must be library or tile")
        level = _integer_query(query, "level", "0")
        x, y = _integer_query(query, "x", "0"), _integer_query(query, "y", "0")
        revision = query_value(query, "rev")
        path = symbol_placement.symbol_tile(world_dir, level, x, y, expected_revision=revision)
        return FileResponse(str(path), content_type="application/json",
                            cache_control=("private, max-age=31536000, immutable" if revision
                                           else "private, no-cache, must-revalidate"),
                            etag=f'"{path.stem}"')
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 409)
    except (ValueError, TypeError, KeyError, EOFError, zipfile.BadZipFile) as exc:
        return JsonResponse(error_body(exc), 400)
    except OSError as exc:
        return JsonResponse(error_body(exc), 409)


def get_map_names(_world_id: str, world_dir: str, query: Query,
                  _params: Mapping[str, str]) -> RouteResponse:
    from world import world_labels
    try:
        zoom = _integer_query(query, "z", "0")
        heights = world_labels.clean_heights(query_value(query, "heights", ""))
        # Kept by the saved files it is drawn from (world/kept_answers.py);
        # the compute settings beside the library name the kernels it uses.
        from world.kept_answers import compute_settings, kept
        return JsonResponse(kept(
            world_dir, "map-names", lambda: world_labels.labels_at(world_dir, zoom, heights),
            parts=[os.path.basename(world_dir), zoom, heights], roots=(compute_settings(),)))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 409)
    except (ValueError, TypeError, KeyError, EOFError, zipfile.BadZipFile) as exc:
        return JsonResponse(error_body(exc), 400)
