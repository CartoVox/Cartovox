"""A world's style packs (world/style_packs.py) over HTTP.

``GET /api/worlds/<id>/style-pack`` reads the world's style, the built-in
presets and whether an Undo waits; ``GET .../style-pack/file`` downloads the
world's style as a ``.cvxstyle`` file (``name``, ``note``, and ``drawing``,
the World map's symbol drawing as the page holds it). ``PATCH
.../style-pack`` previews (``action: preview``) or applies (``apply``) a
``preset`` or a ``file``, undoes the last one (``undo``), or keeps Render
Studio's choices as the world's style (``studio``).
"""
from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any

from studio_routes.parsers import FileResponse, JsonResponse, RouteResponse, query_value
from world import style_packs
from world.ui_text import Text, error_body
from world.windows_safe import replace_file


def get_style_pack(_world_id: str, world_dir: str, _query: Mapping, _params: Mapping) -> JsonResponse:
    return JsonResponse(style_packs.read(world_dir))


def get_style_pack_file(_world_id: str, world_dir: str, query: Mapping, _params: Mapping) -> RouteResponse:
    try:
        drawing = query_value(query, "drawing")
        data, summary = style_packs.export_bytes(world_dir, query_value(query, "name"), query_value(query, "note"),
                                                 drawing if drawing is not None else None)
        directory = os.path.join(world_dir, "exports")
        os.makedirs(directory, exist_ok=True)
        name = style_packs.download_name(summary["name"])
        target = os.path.join(directory, name)
        with open(target + ".tmp", "wb") as handle:
            handle.write(data)
        replace_file(target + ".tmp", target)
    except (OSError, ValueError, TypeError) as error:
        return JsonResponse(error_body(error), 400)
    return FileResponse(target, download_name=name, content_type="application/zip", remove_after=True)


def patch_style_pack(_world_id: str, world_dir: str, body: Mapping[str, Any], _params: Mapping) -> JsonResponse:
    action = body.get("action")
    try:
        if action == "preview":
            return JsonResponse(style_packs.preview(world_dir, body))
        if action == "apply":
            return JsonResponse(style_packs.apply(world_dir, body))
        if action == "undo":
            return JsonResponse(style_packs.undo(world_dir))
        if action == "studio":
            return JsonResponse(style_packs.save_studio(world_dir, body.get("studio"), body.get("name")))
    except FileNotFoundError as error:
        return JsonResponse(error_body(error), 404)
    except (OSError, ValueError, TypeError, KeyError) as error:
        return JsonResponse(error_body(error), 400)
    return JsonResponse(error_body(Text("Unknown style pack action")), 400)
