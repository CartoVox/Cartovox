"""HTTP routes for twelve monthly satellite-look seasonal plates (world/seasonal_plates.py).

* ``GET  /api/worlds/{world_id}/seasonal-plates/plan``: plate dimensions,
  field derivations, steady-climate notice and the Costed jobs estimate.
* ``POST /api/worlds/{world_id}/seasonal-plates/export``: cost precheck and
  cancellable background job publishing a ZIP of 12 PNGs + manifest + GIF
  plus a standalone looping GIF inside ``<worlds_root>/.seasonal-plates``.
* ``GET  /api/worlds/{world_id}/seasonal-plates/download``: serve one of the
  published export's files (``seasonal_plates.zip``, ``seasonal_year.gif`` or
  ``seasonal_plates.json``) without writing to the world folder.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
import os
from pathlib import Path
from typing import Any
from uuid import uuid4

from studio_routes.job_costs import precheck
from studio_routes.parsers import FileResponse, JsonResponse, RouteResponse, query_value
from studio_routes.world_read_common import Query
from world.ui_text import Text, error_body

Context = Mapping[str, Callable[..., Any]]


def _options_from_query(query: Query) -> dict[str, Any]:
    options: dict[str, Any] = {}
    for key in ("width", "projection", "fps", "captions", "face"):
        value = query_value(query, key)
        if value not in (None, ""):
            options[key] = value
    return options


def get_seasonal_plates_plan(_world_id: str, world_dir: str, query: Query,
                             _params: Mapping[str, str]) -> RouteResponse:
    """Return dimensions, field derivations and the Costed jobs estimate."""
    from world.seasonal_plates import SeasonalPlatesError, plan

    try:
        month = query_value(query, "preview_month")
        if month and month not in {str(m) for m in range(1, 13)}:
            raise SeasonalPlatesError(Text("Choose a month from 1 to 12."))
        planned = plan(world_dir, _options_from_query(query),
                       preview_month=int(month) if month else None)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 409)
    except (SeasonalPlatesError, ValueError, TypeError) as exc:
        return JsonResponse(error_body(exc), 400)
    except OSError as exc:
        return JsonResponse(error_body(exc), 503)
    planned.pop("_source_inputs", None)
    return JsonResponse(planned)


def post_seasonal_plates_export(world_id: str, world_dir: str, body: Mapping[str, Any],
                                context: Context) -> JsonResponse:
    """Validate, cost-check, and launch the cancellable seasonal plates export job."""
    from world.jobs import JobLaunch
    from world.seasonal_plates import EXPORT_ROOT_NAME, SeasonalPlatesError, prepare, run_job

    body = body or {}
    worlds_root_fn = context.get("worlds_root")
    worlds_root = str(worlds_root_fn()) if worlds_root_fn is not None else os.path.dirname(os.path.abspath(world_dir))
    library = Path(worlds_root).resolve()
    output_root = (library / EXPORT_ROOT_NAME).resolve()
    if not output_root.is_relative_to(library):
        return JsonResponse(error_body(Text("The seasonal plates folder must stay inside the local library.")), 400)

    export_id = "seasonal_" + uuid4().hex
    try:
        spec = prepare(world_id, world_dir, str(output_root), export_id, body)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 409)
    except (SeasonalPlatesError, ValueError, TypeError) as exc:
        return JsonResponse(error_body(exc), 400)
    except OSError as exc:
        return JsonResponse(error_body(exc), 503)

    checked = precheck(body, spec.cost)
    if checked is not None:
        return checked

    launch = context.get("launch")
    if launch is None:
        raise RuntimeError("Job route lacks context launch")
    payload, status = launch(JobLaunch(
        world_id=export_id,
        seed=None,
        preset="seasonal plates",
        first_line=f"Exporting 12 seasonal plates ({spec.width}×{spec.height}) and looping GIF",
        first_step=Text("Reading saved seasonal fields…"),
        kind="seasonal_plates",
        cancellable=True,
        # Nothing inside the saved world folder is touched; files publish under .seasonal-plates.
        world_dir=None,
        memory_estimate_bytes=int(spec.cost["peak_bytes"]),
        started_response={
            "export_id": export_id,
            "cost": spec.cost,
            "width": spec.width,
            "height": spec.height,
            "steady_climate": spec.steady_climate,
            "steady_note": spec.steady_note,
        },
        runner=lambda handle: run_job(handle, spec),
    ))
    return JsonResponse(payload, status)


def get_seasonal_plates_download(world_id: str, world_dir: str, query: Query,
                                 _params: Mapping[str, str]) -> RouteResponse:
    """Serve a published ZIP bundle, looping GIF, or JSON manifest for ``world_id``."""
    from world.seasonal_plates import SeasonalPlatesError, resolve_download

    worlds_root = os.path.dirname(os.path.abspath(world_dir))
    export_id = query_value(query, "id", "") or ""
    filename = query_value(query, "file", "seasonal_plates.zip") or "seasonal_plates.zip"
    try:
        path, download_name, content_type = resolve_download(
            worlds_root, world_id, world_dir, export_id, filename
        )
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (SeasonalPlatesError, ValueError, TypeError) as exc:
        return JsonResponse(error_body(exc), 400)
    except OSError as exc:
        return JsonResponse(error_body(exc), 503)
    return FileResponse(str(path), download_name=download_name, content_type=content_type)
