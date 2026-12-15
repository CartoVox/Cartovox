"""The author's Underworld edits (world/underworld_edits.py): read and replace."""
from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from studio_routes.parsers import JsonResponse
from studio_routes.world_read_common import Query, unreadable_project_file
from world import underworld_edits
from world.manifest import UnreadableProjectFile
from world.map_documents import DocumentConflict
from world.ui_text import error_body


def get_underworld_edits(_world_id: str, world_dir: str, _query: Query,
                         _params: Mapping[str, str]) -> JsonResponse:
    try:
        return JsonResponse(underworld_edits.read(world_dir))
    except UnreadableProjectFile as exc:
        return unreadable_project_file(exc)
    except (OSError, ValueError, TypeError) as exc:
        return JsonResponse(error_body(exc), 400)


def put_underworld_edits(_world_id: str, world_dir: str, body: Mapping[str, Any],
                         _params: Mapping[str, str]) -> JsonResponse:
    try:
        return JsonResponse(underworld_edits.write(world_dir, body))
    except DocumentConflict as exc:
        try:
            current = underworld_edits.read(world_dir)
        except (OSError, ValueError, RuntimeError):
            current = underworld_edits.empty()
        return JsonResponse({
            **error_body(exc),
            "revision": current["revision"],
            "edits": current["edits"],
            "conflict": {"revision": current["revision"], "edits": current["edits"]},
        }, 409)
    except UnreadableProjectFile as exc:
        return unreadable_project_file(exc)
    except (OSError, ValueError, TypeError) as exc:
        return JsonResponse(error_body(exc), 400)
