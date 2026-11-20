"""Validate saved animation sources and publish verified local downloads."""
from __future__ import annotations

from pathlib import Path
from collections.abc import Callable, Mapping, Sequence
import re
from typing import Any
from uuid import uuid4

from studio_routes.parsers import FileResponse, JsonResponse, RouteResponse, query_value
from studio_routes.request import resolve_world_directory
from world.ui_text import Text, error_body


Context = Mapping[str, Callable[..., Any]]


def post_animation(body: Mapping[str, Any], context: Context) -> JsonResponse:
    from studio_routes.geologic_history import history_dir
    from world.animation_exports import prepare, run_animation
    from world.jobs import JobLaunch
    root = str(context["worlds_root"]())
    animation_id = "animation_" + uuid4().hex
    try:
        if body.get("kind") == "deep-time":
            source = history_dir(root, str(body.get("history_id") or ""))
        else:
            source, error = resolve_world_directory(root, str(body.get("world_id") or ""))
            if error:
                return JsonResponse(error.body, error.status)
        if not Path(source).resolve().is_relative_to(Path(root).resolve()):
            raise ValueError("The saved animation source must stay inside the local library.")
        if not (Path(root) / ".animations").resolve().is_relative_to(Path(root).resolve()):
            raise ValueError("The animation folder must stay inside the local library.")
        spec = prepare(source, str(Path(root) / ".animations"), animation_id, body)
    except (OSError, ValueError, TypeError, KeyError) as error:
        return JsonResponse(error_body(error), 400)
    payload, status = context["launch"](JobLaunch(
        world_id=animation_id, seed=None, preset="saved animation",
        first_line=f"Exporting {spec.kind} as {spec.format.upper()}",
        first_step=Text("Reading saved frames"), kind="animation_export", cancellable=True,
        memory_estimate_bytes=256 * 1024**2 + (spec.frames * spec.width**2 * 4
                                               if spec.format == "webp" else 0),
        runner=lambda handle: run_animation(handle, spec)))
    return JsonResponse(payload, status)


def get_animation(_world_id: str | None, _world_dir: str | None,
                  query: Mapping[str, Sequence[str]], _params: Mapping[str, str],
                  context: Context) -> RouteResponse:
    animation_id = query_value(query, "id", "")
    filename = query_value(query, "file", "")
    if not re.fullmatch(r"animation_[a-f0-9]{32}", animation_id) or filename not in (
            "animation.gif", "animation.webp", "animation.mp4", "animation.webm", "animation.json"):
        return JsonResponse(error_body(Text("Choose a valid saved animation download.")), 400)
    library = Path(context["worlds_root"]()).resolve()
    root = library / ".animations"
    path = root / animation_id / filename
    if not root.resolve().is_relative_to(library) or not path.resolve().is_relative_to(root.resolve()) or not path.is_file():
        return JsonResponse(error_body(Text("This animation is not available. Start a fresh export.")), 404)
    content_type = {"gif": "image/gif", "webp": "image/webp", "mp4": "video/mp4", "webm": "video/webm",
                    "json": "application/json"}[path.suffix[1:]]
    return FileResponse(str(path), download_name=animation_id + path.suffix, content_type=content_type)
