"""The author's Underworld edits (world/underworld_edits.py): read and replace."""
from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from typing import Any

from studio_routes.parsers import JsonResponse, query_flag
from studio_routes.world_read_common import Query, unreadable_project_file
from world import underworld_edits
from world.manifest import UnreadableProjectFile
from world.map_documents import DocumentConflict
from world.ui_text import error_body


def get_underworld_edits(_world_id: str, world_dir: str, query: Query,
                         _params: Mapping[str, str]) -> JsonResponse:
    try:
        document = underworld_edits.read(world_dir)
        if not query_flag(query, "places"):
            return JsonResponse(document)
        from world.underworld import TIERS, world_underworld
        records, _grids = world_underworld(world_dir)
        places = []
        for group in ("caverns", "seas", "rivers", "portals", "tunnels"):
            for row in records.get(group) or []:
                if not row.get("id") or row.get("lat") is None or row.get("lon") is None:
                    continue
                places.append({
                    "group": group, "id": row["id"], "name": row.get("name") or row.get("label") or "",
                    "kind": row.get("kind") or group, "tier": row.get("tier"),
                    "lat": row["lat"], "lon": row["lon"], "source": row.get("source"),
                    "length_km": row.get("length_km"), "area_km2": row.get("area_km2"),
                    "polygon": row.get("polygon"), "points": row.get("points"),
                })
        return JsonResponse({
            **document, "places": places,
            "unplaced": records.get("unplaced_edits") or [],
            "tiers": [{"tier": value, "key": key, "label": label, "note": note}
                      for value, key, label, note in TIERS],
        })
    except UnreadableProjectFile as exc:
        return unreadable_project_file(exc)
    except (OSError, ValueError, TypeError, RuntimeError) as exc:
        return JsonResponse(error_body(exc), 400)


def put_underworld_edits(_world_id: str, world_dir: str, body: Mapping[str, Any],
                         _params: Mapping[str, str]) -> JsonResponse:
    try:
        saved = underworld_edits.write(world_dir, body)
        from world.manager import invalidate_search_index
        invalidate_search_index(os.path.dirname(os.path.abspath(world_dir)))
        return JsonResponse(saved)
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
