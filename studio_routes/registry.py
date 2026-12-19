"""Declarative route registry for every extracted Studio adapter family.

Nothing here imports a route module until a request needs it. Each exact
route names its adapter as ``"<module>:<function>"`` inside studio_routes,
resolved on its first call; each pattern family (world reads, exports,
jobs, ...) is imported the first time a path under one of its declared
prefixes arrives. The worker used to import every route module, and the
world modules they import, before it could answer at all (about 0.34 s of
a desktop launch); now the Library's first requests import only what they
read. tests/test_studio_route_registry.py proves every family's routes lie
under its prefixes, so no request reaches a family it would have missed.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from studio_routes.parsers import JsonResponse
from studio_routes.probe import HEALTH_PATH


def _resolve(target: str) -> Callable[..., Any]:
    """``"<module>:<name>"`` in studio_routes, imported on first use."""
    module, name = target.split(":", 1)
    return getattr(importlib.import_module(f"studio_routes.{module}"), name)


InputKind = Literal["none", "query", "body", "context"]


@dataclass(frozen=True)
class ExactRoute:
    method: Literal["GET", "POST"]
    path: str
    target: str
    input_kind: InputKind = "none"
    context_key: str | None = None

    @property
    def adapter(self) -> Callable[..., JsonResponse]:
        return _resolve(self.target)


EXACT_ROUTES = (
    ExactRoute('POST', '/api/recipe/code/encode', "create:post_recipe_code_encode", 'body'),
    ExactRoute('POST', '/api/recipe/code/decode', "create:post_recipe_code_decode", 'body'),
    # A frame of Export › Spinning globe, for the job encoding it.
    ExactRoute("POST", "/api/animations/frame", "animation_exports:post_animation_frame", "body"),
    ExactRoute("GET", "/api/artwork-library", "artwork:get_artwork", "query"),
    ExactRoute("POST", "/api/artwork-library", "artwork:post_artwork", "body"),
    ExactRoute("GET", "/api/artwork-library/preview", "artwork:get_artwork_preview", "query"),
    ExactRoute("GET", "/api/symbol-packs", "symbol_packs:get_symbol_packs", "query"),
    ExactRoute("POST", "/api/symbol-packs", "symbol_packs:post_symbol_packs", "body"),
    ExactRoute("GET", "/api/symbol-packs/picture", "symbol_packs:get_symbol_pack_picture", "query"),
    ExactRoute("GET", "/api/symbol-packs/artwork", "symbol_packs:get_symbol_pack_artwork", "query"),
    ExactRoute("GET", "/api/stamp-sketches", "stamp_sketches:get_stamp_sketches", "query"),
    ExactRoute("POST", "/api/stamp-sketches", "stamp_sketches:post_stamp_sketches", "body"),
    ExactRoute("POST", "/api/stamp-sketches/preview", "stamp_sketches:post_stamp_sketch_preview", "body"),
    ExactRoute("GET", "/api/fonts", "author_fonts:get_fonts", "query"),
    ExactRoute("POST", "/api/fonts", "author_fonts:post_fonts", "body"),
    ExactRoute("GET", "/api/fonts/file", "author_fonts:get_font_file", "query"),
    ExactRoute("GET", "/api/series", "series:get_series", "query"),
    ExactRoute("POST", "/api/series", "series:post_series", "body"),
    ExactRoute("GET", "/api/series/diagram", "series:get_series_diagram", "query"),
    ExactRoute("GET", "/api/structure-library", "structures:get_structures", "query"),
    ExactRoute("POST", "/api/structure-library", "structures:post_structures", "body"),
    ExactRoute("GET", "/api/structure-library/preview", "structures:get_structure_preview", "query"),
    ExactRoute("GET", "/api/style-library", "styles:get_styles", "query"),
    ExactRoute("POST", "/api/style-library", "styles:post_styles", "body"),
    ExactRoute("GET", HEALTH_PATH, "probe:get_health"),
    ExactRoute("GET", "/api/app-state", "read:get_app_state",
               "context", "active_jobs"),
    ExactRoute("GET", "/api/app-info", "read:get_app_info"),
    ExactRoute("GET", "/api/release-notes", "read:get_release_notes", "query"),
    ExactRoute("GET", "/api/legal", "read:get_legal", "query"),
    ExactRoute("GET", "/api/import-workshop/limits", "read:get_import_limits"),
    ExactRoute("GET", "/api/import-workshop/guide-keys", "read:get_import_guide_keys"),
    # A big upload in the tracing view: working image + tiles (IM-1 part B).
    ExactRoute("GET", "/api/import-workshop/picture", "import_pictures:get_import_picture", "query"),
    ExactRoute("GET", "/api/import-workshop/picture/working", "import_pictures:get_import_picture_working", "query"),
    ExactRoute("GET", "/api/import-workshop/picture/tile", "import_pictures:get_import_picture_tile", "query"),
    ExactRoute("GET", "/api/generate/active", "read:get_generation_activity",
               "context", "generation_activity"),
    ExactRoute("GET", "/api/build-history", "read:get_build_history"),
    ExactRoute("GET", "/api/workflows", "create:get_workflows", "query"),
    ExactRoute("GET", "/api/render-studio", "read:get_render_studio_catalog", "query"),
    ExactRoute("GET", "/api/showcase-cohort", "read:get_showcase_cohort", "query"),
    ExactRoute("GET", "/api/tester-report", "read:get_tester_report_catalog"),
    ExactRoute("GET", "/api/tectonic-director", "read:get_tectonic_director_catalog"),
    ExactRoute("GET", "/api/erosion-lab", "read:get_erosion_lab_catalog"),
    ExactRoute("GET", "/api/planet-classes", "create:get_planet_classes"),
    ExactRoute("GET", "/api/presets", "create:get_presets"),
    ExactRoute("GET", "/api/briefs", "create:get_briefs"),
    ExactRoute("GET", "/api/variation-controls", "create:get_variation_controls"),
    ExactRoute("GET", "/api/config", "settings:get_config", "query"),
    ExactRoute("GET", "/api/settings-help", "settings:get_settings_help", "query"),
    ExactRoute("GET", "/api/setting-preview", "settings:get_setting_preview", "query"),
    ExactRoute("POST", "/api/setting-preview/map", "settings:post_setting_map_preview", "body"),
    ExactRoute("GET", "/api/creation-checklist", "creation:get_creation_checklist",
               "query"),
    ExactRoute("GET", "/api/example-world", "creation:get_example_world",
               "context", "generation_activity"),
    ExactRoute("POST", "/api/celestial-summary", "create:post_celestial_summary",
               "body"),
    ExactRoute("POST", "/api/creation-checklist", "creation:post_creation_checklist",
               "body"),
    ExactRoute("POST", "/api/settings-help", "settings:post_settings_help", "body"),
    ExactRoute("POST", "/api/config", "settings:post_config", "body"),
    ExactRoute("GET", "/api/performance", "settings:get_performance"),
    ExactRoute("POST", "/api/performance", "settings:post_performance", "body"),
    ExactRoute("POST", "/api/planet-classes/resolve",
               "create:post_planet_class_resolution", "body"),
    ExactRoute("POST", "/api/brief/reading", "create:post_brief_reading", "body"),
    ExactRoute("POST", "/api/brief/placement", "create:post_brief_placement", "body"),
    ExactRoute("POST", "/api/brief/sizing", "create:post_brief_sizing", "body"),
    ExactRoute("POST", "/api/flat-world/candidate", "flat_worlds:post_flat_world_candidate", "body"),
    ExactRoute("POST", "/api/ringworld/candidate", "flat_worlds:post_ringworld_candidate", "body"),
    ExactRoute("POST", "/api/torus/candidate", "flat_worlds:post_torus_candidate", "body"),
    ExactRoute("POST", "/api/region-world/plan", "create:post_region_world_plan", "body"),
    ExactRoute("POST", "/api/region-brief/reading",
               "create:post_described_region_reading", "body"),
    ExactRoute("GET", "/api/brief/vocabulary", "create:get_brief_vocabulary"),
    ExactRoute("POST", "/api/brief/keyword-preview",
               "create:post_brief_keyword_preview", "body"),
    ExactRoute("GET", "/api/tongues/flavours", "create:get_tongue_flavours"),
    ExactRoute("POST", "/api/tongues/preview", "create:post_tongue_preview", "body"),
    ExactRoute("GET", "/api/government/catalog", "government:get_government_catalog"),
    ExactRoute("POST", "/api/government/preview", "government:post_government_preview", "body"),
    ExactRoute("GET", "/api/storage", "storage:get_storage", "query"),
    ExactRoute("GET", "/api/storage/policy", "storage:get_storage_policy"),
    ExactRoute("POST", "/api/storage/policy", "storage:post_storage_policy", "body"),
    ExactRoute("POST", "/api/storage/cleanup/preview",
               "storage:post_storage_cleanup_preview", "body"),
    ExactRoute("POST", "/api/storage/cleanup", "storage:post_storage_cleanup", "body"),
    # Opt-in anonymous usage reports (world/usage_report.py).
    ExactRoute("GET", "/api/usage-report", "usage:get_usage_report"),
    ExactRoute("POST", "/api/usage-report", "usage:post_usage_report", "body"),
    ExactRoute("POST", "/api/usage-report/events", "usage:post_usage_events", "body"),
    ExactRoute("POST", "/api/city-names", "city_world:post_blank_city_names", "body"),
    ExactRoute("GET", "/api/discover", "discover:get_discover"),
    # Earth's ground as a small map, for the Real Earth card's drawn box.
    ExactRoute("GET", "/api/real-earth/preview", "earth:get_preview", "query"),
    # Optional close-zoom height packs (world/earth_heights.py): listed, and
    # downloaded, cancelled or removed only on the author's click.
    ExactRoute("GET", "/api/real-earth/heights", "earth:get_heights"),
    ExactRoute("POST", "/api/real-earth/heights", "earth:post_heights", "body"),
)
_BY_KEY = {(route.method, route.path): route for route in EXACT_ROUTES}


@dataclass(frozen=True)
class RouteFamily:
    """A pattern-routed module: its dispatcher, the route tables it owns,
    and the path prefixes every one of its routes lies under."""
    module: str
    dispatcher: str
    tables: tuple[str, ...]
    prefixes: tuple[str, ...]
    #: Where the path is among the dispatcher's positional arguments.
    path_at: int = 0
    #: Its routes under ``/api/worlds/<id>/`` meet a flat world's own
    #: readers first (studio_routes/flat_worlds.py ``intercept``).
    flat_family: str | None = None

    def owns(self, path: str) -> bool:
        return path.startswith(self.prefixes)

    def dispatch(self, *args: Any, **kwargs: Any) -> Any:
        path = str(args[self.path_at])
        if not self.owns(path):
            return None
        if self.flat_family and path.startswith("/api/worlds/"):
            # A flat world (experimental) is answered by its own readers or
            # told plainly what it does not have yet; a globe passes on.
            from studio_routes.flat_worlds import Measured, ScopedSheet, intercept
            answer = intercept(
                self.flat_family, _FlatRoutes(self), path,
                str(args[0]) if self.path_at == 1 else None, kwargs.get("worlds_root"),
                query=kwargs.get("query"), body=kwargs.get("body"),
                context=kwargs.get("context"))
            if isinstance(answer, (Measured, ScopedSheet)):
                # Run the globe's route measured on the flat world's sheet (or scoped to a ring sheet).
                return answer.run(_resolve(f"{self.module}:{self.dispatcher}"), args, kwargs)
            if answer is not None:
                return answer
        return _resolve(f"{self.module}:{self.dispatcher}")(*args, **kwargs)


class _FlatRoutes:
    """A family's route tables, read only when a flat world asks."""

    def __init__(self, family: RouteFamily) -> None:
        self.family = family

    def __iter__(self):
        for table in self.family.tables:
            yield from _resolve(f"{self.family.module}:{table}")


_WORLD = ("/api/worlds/",)
FAMILIES = {
    "world_read": RouteFamily("world_read", "dispatch_world_read_route",
                              ("WORLD_READ_ROUTES",), _WORLD, flat_family="world_read"),
    "world_exports": RouteFamily("world_exports", "dispatch_world_export_route",
                                 ("WORLD_EXPORT_ROUTES",), _WORLD,
                                 flat_family="world_exports"),
    "world_tools": RouteFamily("world_tools", "dispatch_world_tool_route",
                               ("WORLD_TOOL_ROUTES",), _WORLD, flat_family="world_tools"),
    "world_mutations": RouteFamily("world_mutations", "dispatch_world_mutation_route",
                                   ("WORLD_MUTATION_ROUTES",), _WORLD, path_at=1,
                                   flat_family="world_mutations"),
    "world_actions": RouteFamily("world_actions", "dispatch_world_action_route",
                                 ("WORLD_ACTION_ROUTES",), _WORLD,
                                 flat_family="world_actions"),
    "library": RouteFamily("library", "dispatch_library_route", ("LIBRARY_ROUTES",), (
        "/api/worlds", "/api/animations/download", "/api/gallery", "/api/generate/status",
        "/api/library/", "/api/search", "/api/trash"), path_at=1),
    "geologic_history": RouteFamily("geologic_history", "dispatch_history_route",
                                    ("HISTORY_ROUTES",), ("/api/geologic-histor",), path_at=1),
    "actions": RouteFamily("actions", "dispatch_action_route", ("ACTION_ROUTES",), (
        "/api/drawing-drafts", "/api/edit-plan", "/api/generate/cancel", "/api/import-workshop/",
        "/api/preview", "/api/project-backup/", "/api/recipe/inspect", "/api/scan",
        "/api/search", "/api/tectonic-director/", "/api/tectonic-intent/",
        "/api/tracing-drafts", "/api/trash/", "/api/variations", "/api/vtt-export",
        "/api/world-canvas/")),
    "jobs": RouteFamily("jobs", "dispatch_job_route", ("GLOBAL_JOB_ROUTES", "WORLD_JOB_ROUTES"), (
        "/api/animations", "/api/example-world", "/api/real-earth/", "/api/flat-world/", "/api/generate",
        "/api/region-world/host", "/api/worlds/",
        "/api/discover/build", "/api/discover/download", "/api/discover/share", "/api/discover/open-share"), flat_family="jobs"),
    "scenes": RouteFamily("scenes", "dispatch_scene_route", ("SCENE_ROUTES",),
                          ("/api/scenes",), path_at=1),
    "cities": RouteFamily("cities", "dispatch_city_route", ("CITY_ROUTES",),
                          ("/api/cities",), path_at=1),
    "collection": RouteFamily("collection", "dispatch_collection_route", ("COLLECTION_ROUTES",),
                              ("/api/collection",), path_at=1),
    "uploads": RouteFamily("uploads", "dispatch_upload_route", ("UPLOAD_ROUTES",),
                           ("/api/uploads", "/api/tracing-drafts/"), path_at=1),
}
_TABLE_FAMILY = {table: family for family in FAMILIES.values() for table in family.tables}

dispatch_world_read_route = FAMILIES["world_read"].dispatch
dispatch_world_export_route = FAMILIES["world_exports"].dispatch
dispatch_world_tool_route = FAMILIES["world_tools"].dispatch
dispatch_world_mutation_route = FAMILIES["world_mutations"].dispatch
dispatch_world_action_route = FAMILIES["world_actions"].dispatch
dispatch_library_route = FAMILIES["library"].dispatch
dispatch_history_route = FAMILIES["geologic_history"].dispatch
dispatch_action_route = FAMILIES["actions"].dispatch
dispatch_job_route = FAMILIES["jobs"].dispatch
dispatch_scene_route = FAMILIES["scenes"].dispatch
dispatch_city_route = FAMILIES["cities"].dispatch
dispatch_collection_route = FAMILIES["collection"].dispatch
dispatch_upload_route = FAMILIES["uploads"].dispatch


def __getattr__(name: str):
    """A family's route table (``WORLD_READ_ROUTES`` ...), imported when asked."""
    family = _TABLE_FAMILY.get(name)
    if family is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    return _resolve(f"{family.module}:{name}")


def route_inventory() -> list[dict[str, str]]:
    """Every route, for the endpoint contract; imports every family."""
    tables = {table: _resolve(f"{family.module}:{table}")
              for table, family in _TABLE_FAMILY.items()}
    routes = [
        {"identity": f"{route.method} {route.path}",
         "method": route.method, "pattern": route.path}
        for route in EXACT_ROUTES
    ]
    routes.extend({
        "identity": f"GET {route.pattern}",
        "method": "GET", "pattern": route.pattern,
    } for route in (*tables['WORLD_READ_ROUTES'], *tables['WORLD_EXPORT_ROUTES'],
                    *tables['WORLD_TOOL_ROUTES']))
    routes.extend({
        "identity": f"{route.method} {route.pattern}",
        "method": route.method, "pattern": route.pattern,
    } for route in tables['WORLD_MUTATION_ROUTES'])
    routes.extend({
        "identity": f"{route.method} {route.pattern}",
        "method": route.method, "pattern": route.pattern,
    } for route in tables['LIBRARY_ROUTES'])
    routes.extend({
        "identity": f"{route.method} {route.pattern}",
        "method": route.method, "pattern": route.pattern,
    } for route in tables['HISTORY_ROUTES'])
    routes.extend({
        "identity": f"POST {route.pattern}",
        "method": "POST", "pattern": route.pattern,
    } for route in (*tables['ACTION_ROUTES'], *tables['WORLD_ACTION_ROUTES'],
                    *tables['GLOBAL_JOB_ROUTES'], *tables['WORLD_JOB_ROUTES']))
    routes.append({
        "identity": "POST /api/project-backup/import",
        "method": "POST", "pattern": "/api/project-backup/import",
    })
    routes.extend({'identity': f'{method} {path}', 'method': method, 'pattern': path}
                  for method, path in (*tables['SCENE_ROUTES'], *tables['COLLECTION_ROUTES'],
                                       *tables['CITY_ROUTES'], *tables['UPLOAD_ROUTES']))
    return sorted(routes, key=lambda row: row["identity"])


def dispatch_exact_route(
    method: str,
    path: str,
    *,
    query: Mapping[str, Sequence[str]] | None = None,
    body: Mapping[str, Any] | None = None,
    context: Mapping[str, Callable[[], Any]] | None = None,
) -> JsonResponse | None:
    """Call one registered adapter, or return None for the legacy dispatcher."""

    route = _BY_KEY.get((method, path))
    if route is None:
        return None
    if route.input_kind == "query":
        return route.adapter(query or {})
    if route.input_kind == "body":
        return route.adapter(body or {})
    if route.input_kind == "context":
        supplier = (context or {}).get(str(route.context_key))
        if supplier is None:
            raise RuntimeError(
                f"Registered route {method} {path} lacks context "
                f"{route.context_key}")
        return route.adapter(supplier())
    return route.adapter()
