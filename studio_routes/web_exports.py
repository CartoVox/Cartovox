"""HTTP routes for the web map and the world website as background jobs
(world/web_exports.py).

* ``POST /api/worlds/{world_id}/web-exports``: start one. ``kind`` is
  ``web-map`` or ``website``; the other choices are those of the direct
  downloads (``/export/offline-web-map``, ``/export/world-website``), which
  also give the estimate. Follow and stop it as any job, by the id returned.
* ``GET  /api/worlds/{world_id}/web-exports/download?id=``: the finished ZIP.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from studio_routes.parsers import FileResponse, JsonResponse, RouteResponse, query_value
from studio_routes.world_read_common import Query
from world.ui_text import Text, error_body

Context = Mapping[str, Callable[..., Any]]


def post_web_export(world_id: str, world_dir: str, body: Mapping[str, Any], context: Context) -> JsonResponse:
    from world import offline_web_map, web_exports
    from world.jobs import LIGHT_MEMORY, JobLaunch
    body = body or {}
    kind = str(body.get("kind") or "")
    if kind not in web_exports.KINDS:
        return JsonResponse(error_body(Text("Choose a web map or a world website.")), 400)
    request = {"kind": kind, "players": body.get("players") is True,
               "campaign": str(body.get("campaign") or "") or None,
               "language": str(body.get("language") or "en")[:8],
               "theme": str(body.get("theme") or "parchment")[:40], "max_level": body.get("max_level")}
    try:
        # What would refuse the export is said now, not in a failed job.
        campaign = offline_web_map._campaign(world_dir, request["campaign"]) if request["players"] else None
        offline_web_map._layers(world_dir, campaign)
    except KeyError:
        return JsonResponse(error_body(Text("Choose a campaign before exporting a player web map.")), 404)
    except (OSError, TypeError, ValueError) as error:
        return JsonResponse(error_body(error), 400)
    if campaign is not None:
        request["campaign"] = campaign["id"]
    export_id = web_exports.new_id()
    payload, status = context["launch"](JobLaunch(
        # Its own id: a world drawing its atlas, or building, can still be
        # exported, as by the direct download; no world file is written.
        world_id=export_id, seed=None, preset=web_exports.KINDS[kind],
        first_line=f"Exporting the {web_exports.KINDS[kind]}", first_step=Text("Reading the world…"),
        kind="web_export", cancellable=True, memory_class=LIGHT_MEMORY,
        memory_estimate_bytes=web_exports.PEAK_BYTES, started_response={"export_id": export_id},
        runner=lambda handle: web_exports.run_job(handle, world_dir, world_id, request, export_id)))
    return JsonResponse(payload, status)


def get_web_export(world_id: str, world_dir: str, query: Query, _params: Mapping[str, str]) -> RouteResponse:
    from world.web_exports import finished_file
    try:
        path, name = finished_file(world_dir, world_id, query_value(query, "id", "") or "")
    except (OSError, ValueError) as error:
        return JsonResponse(error_body(error), 404)
    return FileResponse(path, download_name=name, content_type="application/zip")
