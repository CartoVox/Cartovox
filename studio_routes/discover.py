"""Discover: the curated worlds shelf (world/discover_catalogue.py).

``GET /api/discover`` lists the bundled catalogue for the Discover page.
``POST /api/discover/build`` starts an ordinary generation job from one
entry's recipe: ``POST /api/generate``'s own route, so the build window,
the Library and the open that follows work as for any other new world.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from .parsers import JsonResponse


def get_discover() -> JsonResponse:
    from world.discover_catalogue import load, public
    from world.ui_text import Text, error_body
    try:
        return JsonResponse(public(load()))
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(Text("Discover could not be read: {error}",
                                            error=str(exc))), 500)


def post_discover_build(body: Mapping[str, Any],
                        context: Mapping[str, Callable[..., Any]]) -> JsonResponse:
    from world.discover_catalogue import (MANIFEST_KEY, entry, generation_body,
                                          library_names, load, unique_name)
    from world.ui_text import Text, error_body
    from .jobs import post_generate
    try:
        row = entry(load(), body.get("id"))
        worlds_root = str(context["worlds_root"]())
        name = unique_name(str(row["name"]), library_names(worlds_root))
        kind = row.get("kind")
        if kind == "flat":
            from .flat_worlds import post_flat_world_build
            return post_flat_world_build({**row["recipe"], "name": name}, context)
        if kind in {"disc", "region"}:
            from .jobs import post_region_world_host
            response = post_region_world_host({**row["recipe"], "name": name}, context)
            if response.status == 200:
                response.body["name"] = name
            return response
        if kind in {"scene", "tabletop"}:
            from .request import resolve_world_directory
            from world.discover_shelves import use_scene
            world_id = str(body.get("world_id") or "")
            folder, error = resolve_world_directory(worlds_root, world_id)
            if error:
                return JsonResponse(error_body(Text("Open a saved world first.")), 400)
            return JsonResponse(use_scene(row, world_id, folder), 201)
        if kind:
            raise ValueError("Open this item in its editor")
        # The simulation names the world as it named the catalogue's build;
        # a name is passed only to keep it apart from one already here.
        request = generation_body(row, name=None if name == row["name"] else name)
    except KeyError:
        return JsonResponse(error_body(Text("No world in Discover has that id")), 404)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(Text("This Discover world could not be started: {error}",
                                            error=str(exc))), 400)
    response = post_generate(request, context, manifest_extras={MANIFEST_KEY: row["id"]})
    if response.status == 200 and isinstance(response.body, dict):
        response.body["name"] = name
    return response


def post_discover_share(body: Mapping[str, Any],
                        context: Mapping[str, Callable[..., Any]]) -> JsonResponse:
    from world.discover_share import prepare, clean_manifest
    from world.ui_text import Text, error_body
    try:
        if body.get("action") == "manifest":
            return JsonResponse(clean_manifest(body.get("manifest")))
        return JsonResponse(prepare(body, context["worlds_root"]()))
    except (ValueError, TypeError, OSError, KeyError) as exc:
        return JsonResponse(error_body(Text("Could not prepare the submission: {error}", error=Text(str(exc)))), 400)
