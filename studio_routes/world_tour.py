"""The world tour (world/world_tour.py): its read, its revision-checked save
and its offline page."""
from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any

from studio_routes.parsers import FileResponse, JsonResponse, RouteResponse, query_value
from world.map_documents import DocumentConflict
from world.ui_text import error_body


def get_world_tour(_world_id: str, world_dir: str, _query: Mapping,
                   _params: Mapping) -> JsonResponse:
    from world import world_tour
    from world.ui_text import error_body
    try:
        return JsonResponse(world_tour.read(world_dir))
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def post_world_tour(_world_id: str, world_dir: str, body: Mapping[str, Any],
                    _context: Mapping) -> JsonResponse:
    from world import world_tour
    from world.ui_text import error_body
    try:
        return JsonResponse(world_tour.save(world_dir, dict(body)))
    except DocumentConflict as exc:
        return JsonResponse({'error': str(exc)}, 409)
    except (OSError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_world_tour_page(_world_id: str, world_dir: str, query: Mapping,
                        _params: Mapping) -> RouteResponse:
    """The tour as one offline HTML page, sent as a download; ``players=1``
    leaves out the game master's notes and stops."""
    import tempfile
    from world import world_tour
    from world.windows_safe import replace_file
    from world.ui_text import error_body
    source = query_value(query, "source", "relief") or "relief"
    players = str(query_value(query, "players", "") or "") in ("1", "true")
    try:
        page = world_tour.build(world_dir, source=source, players=players)["html"]
        directory = os.path.join(world_dir, "exports")
        os.makedirs(directory, exist_ok=True)
        name = f"world-tour{'-players' if players else ''}.html"
        target = os.path.join(directory, name)
        fd, temporary = tempfile.mkstemp(dir=directory, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(page)
            replace_file(temporary, target)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return JsonResponse(error_body(exc), 400)
    stem = os.path.basename(os.path.normpath(world_dir))
    return FileResponse(target, download_name=f"{stem}_{name.replace('-', '_')}",
                        content_type="text/html; charset=utf-8")
