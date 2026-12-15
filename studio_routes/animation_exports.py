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
    from world.animation_exports import (FLYTHROUGH, STREAMED, TOWN, TURNTABLE, axial_tilt, close_frames,
                                         open_frames, prepare, run_animation)
    from world.jobs import JobLaunch
    root = str(context["worlds_root"]())
    animation_id = "animation_" + uuid4().hex
    try:
        if body.get("kind") == "deep-time":
            source = history_dir(root, str(body.get("history_id") or ""))
        elif body.get("kind") in (FLYTHROUGH, TOWN) and not body.get("world_id"):
            # A city opened on its own belongs to no world: its flight or its
            # animation is drawn from the page alone and reads nothing saved.
            source = root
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
    turntable = spec.kind in STREAMED
    started = {}
    if turntable:
        # The globe draws the frames in the page and sends them one by one
        # (post_animation_frame); the job encodes them as they come, so a
        # few frames are held, never the whole turn.
        open_frames(spec)
        started = ({"frames": spec.frames, "axial_tilt_deg": axial_tilt(source)} if spec.kind == TURNTABLE
                   else {"frames": spec.frames, "width": spec.width, "height": spec.options["height"]})
        held = 256 * 1024**2 + 8 * spec.width * spec.options["height"] * 4
    else:
        held = 256 * 1024**2 + (spec.frames * spec.width**2 * 4 if spec.format == "webp" else 0)
    payload, status = context["launch"](JobLaunch(
        world_id=animation_id, seed=None, preset="saved animation",
        first_line=f"Exporting {spec.kind} as {spec.format.upper()}",
        first_step=(Text("Waiting for the 3D view's frames") if spec.kind == FLYTHROUGH
                    else Text("Waiting for the town's frames") if spec.kind == TOWN
                    else Text("Waiting for the war map's frames") if spec.kind != TURNTABLE and turntable
                    else Text("Waiting for the globe's frames") if turntable else Text("Reading saved frames")),
        kind="animation_export", cancellable=True, memory_estimate_bytes=held,
        started_response=started, runner=lambda handle: run_animation(handle, spec)))
    if turntable and status >= 400:
        close_frames(animation_id)
    return JsonResponse(payload, status)


def post_animation_frame(body: Mapping[str, Any]) -> JsonResponse:
    """One frame of a spinning-globe, war or 3D flight export, drawn by the page."""
    from world.animation_exports import offer_frame
    animation_id = str(body.get("id") or "")
    if not re.fullmatch(r"animation_[a-f0-9]{32}", animation_id):
        return JsonResponse(error_body(Text("Choose a valid saved animation download.")), 400)
    try:
        received = offer_frame(animation_id, body.get("index"), body.get("image"))
    except LookupError as error:
        return JsonResponse(error_body(error), 410)
    except TimeoutError as error:
        return JsonResponse(error_body(error), 503)
    except ValueError as error:
        return JsonResponse(error_body(error), 400)
    return JsonResponse({"received": received})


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
    return FileResponse(str(path), download_name=_saved_as(path, query_value(query, "name", "")),
                        content_type=content_type)


def _saved_as(path: Path, asked: str) -> str:
    """The name an animation downloads as: the one its page asked for
    ("Vellmora-spinning-globe"), else what it shows ("weather-year"), and
    never its job id. The server's Content-Disposition outranks a link's
    download attribute, so every animation used to save as
    "animation_<32 hex digits>.mp4" whatever its page called it."""
    from world.download_names import clean_name
    from world.manifest import read_json

    stem = clean_name(asked)[:120]
    if stem.lower().endswith(path.suffix.lower()):
        stem = stem[:-len(path.suffix)]
    if not stem.strip(" .-_"):
        metadata = path.parent / "animation.json"
        record = read_json(str(metadata), {}) if metadata.resolve().parent == path.parent.resolve() else {}
        kind = str(record.get("kind") or "") if isinstance(record, dict) else ""
        stem = kind if re.fullmatch(r"[a-z][a-z-]{1,40}", kind) else "animation"
    return stem + path.suffix
