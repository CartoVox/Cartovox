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
    from world.discover_downloads import history
    from world.ui_text import Text, error_body
    try:
        catalogue = load()
        return JsonResponse({**public(catalogue), "downloads": history(catalogue)})
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(Text("Discover could not be read: {error}",
                                            error=str(exc))), 500)


def post_discover_download(body: Mapping[str, Any]) -> JsonResponse:
    """A browser has handed a bundled file to its download manager."""
    from world.discover_downloads import record
    from world.ui_text import Text, error_body
    try:
        return JsonResponse(record(body.get("id")))
    except (ValueError, KeyError, OSError) as exc:
        return JsonResponse(error_body(Text("Could not remember this download.")),
                            500 if isinstance(exc, OSError) else 400)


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


def post_open_shared(body: Mapping[str, Any], context: Mapping[str, Callable[..., Any]]) -> JsonResponse:
    """Preview and open the same portable bundle without adding it to Discover."""
    import base64
    from world import discover_share
    from world.ui_text import Text, error_body

    try:
        data = body.get("file")
        if not isinstance(data, str) or len(data) > 4 * ((discover_share.MAX_FILE + 2) // 3):
            raise ValueError("This Discover submission exceeds the size limit.")
        manifest, pictures = discover_share.unpack(base64.b64decode(data, validate=True))
        if body.get("action") == "preview":
            return JsonResponse({key: manifest[key] for key in ("kind", "title", "pitch", "special", "credit")}
                                | {"pictures": {k: discover_share.encoded(raw) for k, raw in pictures.items()}})
        if body.get("action") != "open":
            raise ValueError("Unknown Discover submission format.")
        return _open_recipe(manifest, str(body.get("world_id") or ""), context)
    except (ValueError, TypeError, OSError, KeyError) as exc:
        return JsonResponse(error_body(Text("Could not open the shared file: {error}", error=Text(str(exc)))), 400)


def _open_recipe(manifest: dict, world_id: str, context: Mapping[str, Callable[..., Any]]) -> JsonResponse:
    from urllib.parse import urlencode
    from world.discover_catalogue import generation_body, library_names, unique_name
    from world.ui_text import Text, error_body

    kind, recipe, title = manifest["kind"], manifest["recipe"], manifest["title"]
    root = str(context["worlds_root"]())
    if kind in {"world", "flat", "region", "disc"}:
        name = unique_name(title, library_names(root))
        if kind == "world":
            from .jobs import post_generate
            return post_generate(generation_body({"recipe": recipe}, name=name), context)
        if kind == "flat":
            from .flat_worlds import post_flat_world_build
            return post_flat_world_build({**recipe, "name": name}, context)
        from .jobs import post_region_world_host
        response = post_region_world_host({**recipe, "name": name}, context)
        if response.status == 200:
            response.body["region_recipe"] = {**recipe, "name": name}
        return response
    if kind == "city":
        if "snapshot" in recipe:
            from world.city_document import create
            saved = create(recipe["snapshot"])
            query = {"city": saved["id"]}
        else:
            query = {"shared_city": title, **recipe}
        return JsonResponse({"url": "/city-builder.html?" + urlencode(query)})
    if kind in {"ship", "dungeon"}:
        from world import site_builder
        spec = {**recipe, "name": title}
        result = site_builder.create({**spec, "token": site_builder.preview(spec)["token"]})
        return JsonResponse({"url": result["url"]}, 201)
    if kind == "style":
        import io
        import json
        import zipfile
        from world import discover_share, style_packs
        with io.BytesIO() as output:
            with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr(style_packs.MANIFEST, json.dumps(recipe))
            return JsonResponse({"style_file": discover_share.encoded(output.getvalue())})

    from .request import resolve_world_directory
    from world import scene_projects
    folder = None
    if world_id or kind == "tabletop":
        folder, error = resolve_world_directory(root, world_id)
        if error:
            return JsonResponse(error_body(Text("Open a saved world first.")), 400)
    project = scene_projects.create(title, imported_appearance=recipe["appearance"],
                                    link={"world_id": world_id} if world_id else None)
    query = {"scene": project["id"]}
    if kind == "tabletop":
        from world.campaign import update_campaigns
        from world.windows_safe import remove_tree
        try:
            campaign = update_campaigns(folder, {"action": "create_from_shared", "name": title,
                                                 "setup": recipe["setup"]})
        except Exception:
            remove_tree(scene_projects.resolve(project["id"]))
            raise
        query.update(world_id=world_id, campaign=campaign["active_id"])
    page = "tabletop" if kind == "tabletop" else "scene-studio"
    return JsonResponse({"url": f"/{page}.html?" + urlencode(query)}, 201)
