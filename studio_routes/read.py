"""Read-only application status and tool-catalog HTTP adapters."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from desktop.legal import payload as legal_payload
from desktop.version import APP_DISPLAY_NAME, APP_VERSION
from desktop.release_notes import release_history
from world.build_history import summary as build_history_summary
from world.erosion_lab import catalog as erosion_catalog
from world.render_studio import catalog as render_catalog
from world.showcase_cohort import summary as showcase_cohort_summary
from world.tectonic_director import catalog as director_catalog
from world.tester_report import catalog as report_catalog
from world.import_limits import import_limit
from world.paths import worlds_root

from studio_routes.parsers import JsonResponse, QueryParams


def get_health() -> JsonResponse:
    """Return the minimal local-server liveness contract."""

    return JsonResponse({"status": "ok", "app": "CartoVox"})


def get_app_state(active_jobs: Iterable[Mapping[str, Any]]) -> JsonResponse:
    """Describe whether closing CartoVox would interrupt a running build."""

    jobs = [dict(job) for job in active_jobs]
    return JsonResponse({
        "active_jobs": jobs,
        "safe_to_close": not jobs,
    })


def get_app_info() -> JsonResponse:
    """Publish only browser-safe identity fields from the version source."""

    return JsonResponse({
        "name": APP_DISPLAY_NAME,
        "version": APP_VERSION,
        "mode": "browser",
    })


def get_import_limits() -> JsonResponse:
    """Publish the current machine's bounded map-import allowance."""

    return JsonResponse(import_limit(worlds_root()))


def get_release_notes() -> JsonResponse:
    return JsonResponse(release_history())


def post_release_notes_refresh() -> JsonResponse:
    return JsonResponse(release_history(refresh=True))


def get_legal(query: QueryParams) -> JsonResponse:
    """Serve the licence terms this build was distributed under.

    The terms have to stay readable after installation: an agreement a user
    cannot re-read is not much of an agreement.  The version, effective date
    and text all come from `desktop.legal`, which is also what the first-run
    gate reads, so the two surfaces cannot drift apart.
    """

    values = query.get("document") or ()
    requested = str(values[0]).strip().lower() if values else ""
    document = legal_payload(requested or "eula")
    if document is None:
        return JsonResponse({"error": "Unknown legal document"}, 404)
    return JsonResponse(document)


def get_generation_activity(snapshot: Mapping[str, Any]) -> JsonResponse:
    """Serialize the generation registry's already-redacted public view."""

    return JsonResponse(dict(snapshot))


def get_build_history() -> JsonResponse:
    """Return this machine's bounded, privacy-local build measurements."""

    return JsonResponse(build_history_summary())


def get_render_studio_catalog() -> JsonResponse:
    """Return the complete Render Studio capability catalog."""

    return JsonResponse(render_catalog())


def get_showcase_cohort(query: QueryParams) -> JsonResponse:
    """Return bounded retained-review progress for the active authoring cohort."""

    world = query.get("world_id") or ()
    scene = query.get("scene_id") or ()
    if len(world) > 1 or len(scene) > 1:
        return JsonResponse({"error": "Choose one showcase project"}, 400)
    world_id = str(world[0]) if world else ""
    scene_id = str(scene[0]) if scene else ""
    if bool(world_id) == bool(scene_id):
        return JsonResponse({"error": "Choose one world or scene for the showcase cohort"}, 400)
    try:
        return JsonResponse(showcase_cohort_summary(
            world_id=world_id, scene_id=scene_id))
    except FileNotFoundError as error:
        return JsonResponse({"error": str(error)}, 404)
    except (OSError, TypeError, ValueError) as error:
        return JsonResponse({"error": str(error)}, 400)


def get_tester_report_catalog() -> JsonResponse:
    """Return the complete tester-report capability catalog."""

    return JsonResponse(report_catalog())


def get_tectonic_director_catalog() -> JsonResponse:
    """Return the complete Tectonic Director capability catalog."""

    return JsonResponse(director_catalog())


def get_erosion_lab_catalog() -> JsonResponse:
    """Return the complete Erosion Lab capability catalog."""

    return JsonResponse(erosion_catalog())
