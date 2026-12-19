"""Read-only application status and tool-catalog HTTP adapters."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from desktop.legal import payload as legal_payload
from desktop.version import APP_DISPLAY_NAME, APP_VERSION, RELEASE_NAME
from desktop.release_notes import release_history
from world.build_history import summary as build_history_summary
from world.tectonic_director import catalog as director_catalog
from world.tester_report import catalog as report_catalog
from world.import_limits import import_limit
from world.paths import worlds_root
from world import transport_kernel

from studio_routes.parsers import JsonResponse, QueryParams
from world.ui_text import Text, error_body


# Each tool catalogue loads when its route is requested.
def render_catalog() -> dict:
    from world.render_studio import catalog
    return catalog()


def erosion_catalog() -> dict:
    from world.erosion_lab import catalog
    return catalog()


def showcase_cohort_summary(**kwargs: Any) -> dict:
    from world.showcase_cohort import summary
    return summary(**kwargs)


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
        "release": RELEASE_NAME,
        "mode": "browser",
        "climate_kernel": transport_kernel.about_state(),
    })


def get_import_limits() -> JsonResponse:
    """Publish the current machine's bounded map-import allowance."""

    return JsonResponse(import_limit(worlds_root()))


def get_import_guide_keys() -> JsonResponse:
    """How each guide layer's colours are read, before anything is uploaded:
    the Köppen palette and the biome classes the review prints and the
    downloadable colour keys draw."""

    from world.import_guides import guide_keys
    return JsonResponse(guide_keys())


def get_release_notes(query: QueryParams | None = None) -> JsonResponse:
    """Every release's notes, or with ``current=1`` only the running one's.

    The title screen reads one version label and a few lines of the running
    release; the whole history is 1.7 MB of JSON (0.6 MB gzipped) and was
    fetched at every launch for that (1.3.1). The reader and the update card
    still ask for all of it, when they open."""
    history = release_history()
    values = (query or {}).get("current") or ()
    if values and str(values[0]).strip().lower() in ("1", "true", "yes"):
        releases = history.get("releases") or []
        current = next((note for note in releases
                        if note.get("version") == history.get("current_version")),
                       releases[0] if releases else None)
        return JsonResponse({**history, "releases": [current] if current else []})
    return JsonResponse(history)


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
        return JsonResponse(error_body(Text("Unknown legal document")), 404)
    return JsonResponse(document)


def get_generation_activity(snapshot: Mapping[str, Any]) -> JsonResponse:
    """Serialize the generation registry's already-redacted public view."""

    return JsonResponse(dict(snapshot))


def get_build_history() -> JsonResponse:
    """Return this machine's bounded, privacy-local build measurements."""

    return JsonResponse(build_history_summary())


def get_render_studio_catalog(query: QueryParams | None = None) -> JsonResponse:
    """Return the complete Render Studio capability catalog.

    With ``painting_look`` it returns only the painting stamp sheet drawn in
    that look's colours (``world_id`` names the world whose own look ``world``
    means; ``ramp`` is the author's colours by height; ``stamp_style`` the
    sheet's drawn or painted stamps), so the editor shows painted stamps as
    the export will draw them.
    """

    if query and query.get("painting_look"):
        return _painting_sheet(query)
    return JsonResponse(render_catalog())


def _painting_sheet(query: QueryParams) -> JsonResponse:
    import json
    import re
    from world import map_appearance, map_painting
    from world.presentation import load_presentation
    try:
        style = (query.get("painting_look") or ["natural"])[0]
        if style == "world":
            world = (query.get("world_id") or [""])[0]
            style = "natural"
            if re.fullmatch(r"[A-Za-z0-9_-]{1,80}", world) and not world.startswith("scene_"):
                folder = worlds_root() / world
                if folder.is_dir() and not folder.is_symlink():
                    style = load_presentation(str(folder))["map_style"]
        style = map_appearance.normalise_map_style(style)
        raw = (query.get("ramp") or [""])[0]
        ramp = map_appearance.clean_custom_ramp(json.loads(raw)) if raw else None
        from world.map_painted_stamps import clean_style
        stamps = clean_style((query.get("stamp_style") or ["drawn"])[0])
        return JsonResponse({"painting": map_painting.stamp_sheet(style, ramp, stamps)})
    except (OSError, ValueError, TypeError, KeyError) as error:
        return JsonResponse(error_body(error), 400)


def get_showcase_cohort(query: QueryParams) -> JsonResponse:
    """Return bounded retained-review progress for the active authoring cohort."""

    world = query.get("world_id") or ()
    scene = query.get("scene_id") or ()
    if len(world) > 1 or len(scene) > 1:
        return JsonResponse(error_body(Text("Choose one showcase project")), 400)
    world_id = str(world[0]) if world else ""
    scene_id = str(scene[0]) if scene else ""
    if bool(world_id) == bool(scene_id):
        return JsonResponse(error_body(Text("Choose one world or scene for the showcase cohort")), 400)
    try:
        return JsonResponse(showcase_cohort_summary(
            world_id=world_id, scene_id=scene_id))
    except FileNotFoundError as error:
        return JsonResponse(error_body(error), 404)
    except (OSError, TypeError, ValueError) as error:
        return JsonResponse(error_body(error), 400)


def get_tester_report_catalog() -> JsonResponse:
    """Return the complete tester-report capability catalog."""

    return JsonResponse(report_catalog())


def get_tectonic_director_catalog() -> JsonResponse:
    """Return the complete Tectonic Director capability catalog."""

    return JsonResponse(director_catalog())


def get_erosion_lab_catalog() -> JsonResponse:
    """Return the complete Erosion Lab capability catalog."""

    return JsonResponse(erosion_catalog())
