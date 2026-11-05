"""Declarative route registry for every extracted Studio adapter family."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from studio_routes.create import (
    post_brief_reading, post_brief_placement, post_brief_sizing, post_described_region_reading,
    post_region_world_plan,
    get_brief_vocabulary, get_tongue_flavours, post_brief_keyword_preview,
    post_tongue_preview,
    get_briefs, get_planet_classes, get_presets, get_variation_controls, get_workflows,
    post_celestial_summary, post_planet_class_resolution,
    post_recipe_code_encode, post_recipe_code_decode,
)
from studio_routes.creation import (
    get_creation_checklist, get_example_world, post_creation_checklist,
)
from studio_routes.artwork import get_artwork, post_artwork, get_artwork_preview
from studio_routes.structures import get_structures, post_structures, get_structure_preview
from studio_routes.styles import get_styles, post_styles
from studio_routes.government import get_government_catalog, post_government_preview
from studio_routes.parsers import JsonResponse
from studio_routes.city_world import post_blank_city_names


def post_usage(body: Mapping[str, Any]) -> JsonResponse:
    """The dashboard's usage batch for a Delta build (world/usage.py).

    Answers the same whether or not this build reports usage, so the page
    never has to know; outside a Delta desktop session nothing is kept.
    """
    from world import usage
    return JsonResponse({"accepted": usage.client_events(body), "recording": usage.enabled()})
from studio_routes.read import (
    get_app_info, get_app_state, get_build_history, get_erosion_lab_catalog,
    get_generation_activity, get_health, get_render_studio_catalog,
    get_import_guide_keys, get_import_limits, get_showcase_cohort,
    get_tectonic_director_catalog,
    get_tester_report_catalog,
    get_legal, get_release_notes,
)
from studio_routes.settings import (
    get_config, get_performance, get_setting_preview, get_settings_help,
    post_config, post_performance, post_settings_help,
)
from studio_routes.storage import (
    get_storage, get_storage_policy, post_storage_cleanup,
    post_storage_cleanup_preview, post_storage_policy,
)
from studio_routes.actions import ACTION_ROUTES, dispatch_action_route
from studio_routes.geologic_history import (
    HISTORY_ROUTES, dispatch_history_route,
)
from studio_routes.jobs import (
    GLOBAL_JOB_ROUTES, WORLD_JOB_ROUTES, dispatch_job_route,
)
from studio_routes.library import LIBRARY_ROUTES, dispatch_library_route
from studio_routes.scenes import SCENE_ROUTES
from studio_routes.cities import CITY_ROUTES
from studio_routes.collection import COLLECTION_ROUTES
from studio_routes.world_actions import (
    WORLD_ACTION_ROUTES, dispatch_world_action_route,
)
from studio_routes.world_read import WORLD_READ_ROUTES, dispatch_world_read_route
from studio_routes.world_exports import (
    WORLD_EXPORT_ROUTES, dispatch_world_export_route,
)
from studio_routes.world_mutations import (
    WORLD_MUTATION_ROUTES, dispatch_world_mutation_route,
)
from studio_routes.world_tools import (
    WORLD_TOOL_ROUTES, dispatch_world_tool_route,
)


InputKind = Literal["none", "query", "body", "context"]


@dataclass(frozen=True)
class ExactRoute:
    method: Literal["GET", "POST"]
    path: str
    adapter: Callable[..., JsonResponse]
    input_kind: InputKind = "none"
    context_key: str | None = None


EXACT_ROUTES = (
    ExactRoute('POST', '/api/recipe/code/encode', post_recipe_code_encode, 'body'),
    ExactRoute('POST', '/api/recipe/code/decode', post_recipe_code_decode, 'body'),
    ExactRoute("GET", "/api/artwork-library", get_artwork, "query"),
    ExactRoute("POST", "/api/artwork-library", post_artwork, "body"),
    ExactRoute("GET", "/api/artwork-library/preview", get_artwork_preview, "query"),
    ExactRoute("GET", "/api/structure-library", get_structures, "query"),
    ExactRoute("POST", "/api/structure-library", post_structures, "body"),
    ExactRoute("GET", "/api/structure-library/preview", get_structure_preview, "query"),
    ExactRoute("GET", "/api/style-library", get_styles, "query"),
    ExactRoute("POST", "/api/style-library", post_styles, "body"),
    ExactRoute("GET", "/api/health", get_health),
    ExactRoute("GET", "/api/app-state", get_app_state,
               "context", "active_jobs"),
    ExactRoute("GET", "/api/app-info", get_app_info),
    ExactRoute("GET", "/api/release-notes", get_release_notes),
    ExactRoute("GET", "/api/legal", get_legal, "query"),
    ExactRoute("GET", "/api/import-workshop/limits", get_import_limits),
    ExactRoute("GET", "/api/import-workshop/guide-keys", get_import_guide_keys),
    ExactRoute("GET", "/api/generate/active", get_generation_activity,
               "context", "generation_activity"),
    ExactRoute("GET", "/api/build-history", get_build_history),
    ExactRoute("GET", "/api/workflows", get_workflows, "query"),
    ExactRoute("GET", "/api/render-studio", get_render_studio_catalog, "query"),
    ExactRoute("GET", "/api/showcase-cohort", get_showcase_cohort, "query"),
    ExactRoute("GET", "/api/tester-report", get_tester_report_catalog),
    ExactRoute("GET", "/api/tectonic-director", get_tectonic_director_catalog),
    ExactRoute("GET", "/api/erosion-lab", get_erosion_lab_catalog),
    ExactRoute("GET", "/api/planet-classes", get_planet_classes),
    ExactRoute("GET", "/api/presets", get_presets),
    ExactRoute("GET", "/api/briefs", get_briefs),
    ExactRoute("GET", "/api/variation-controls", get_variation_controls),
    ExactRoute("GET", "/api/config", get_config, "query"),
    ExactRoute("GET", "/api/settings-help", get_settings_help, "query"),
    ExactRoute("GET", "/api/setting-preview", get_setting_preview, "query"),
    ExactRoute("GET", "/api/creation-checklist", get_creation_checklist,
               "query"),
    ExactRoute("GET", "/api/example-world", get_example_world,
               "context", "generation_activity"),
    ExactRoute("POST", "/api/celestial-summary", post_celestial_summary,
               "body"),
    ExactRoute("POST", "/api/creation-checklist", post_creation_checklist,
               "body"),
    ExactRoute("POST", "/api/settings-help", post_settings_help, "body"),
    ExactRoute("POST", "/api/config", post_config, "body"),
    ExactRoute("GET", "/api/performance", get_performance),
    ExactRoute("POST", "/api/performance", post_performance, "body"),
    ExactRoute("POST", "/api/planet-classes/resolve",
               post_planet_class_resolution, "body"),
    ExactRoute("POST", "/api/brief/reading", post_brief_reading, "body"),
    ExactRoute("POST", "/api/brief/placement", post_brief_placement, "body"),
    ExactRoute("POST", "/api/brief/sizing", post_brief_sizing, "body"),
    ExactRoute("POST", "/api/region-world/plan", post_region_world_plan, "body"),
    ExactRoute("POST", "/api/region-brief/reading",
               post_described_region_reading, "body"),
    ExactRoute("GET", "/api/brief/vocabulary", get_brief_vocabulary),
    ExactRoute("POST", "/api/brief/keyword-preview",
               post_brief_keyword_preview, "body"),
    ExactRoute("GET", "/api/tongues/flavours", get_tongue_flavours),
    ExactRoute("POST", "/api/tongues/preview", post_tongue_preview, "body"),
    ExactRoute("GET", "/api/government/catalog", get_government_catalog),
    ExactRoute("POST", "/api/government/preview", post_government_preview, "body"),
    ExactRoute("GET", "/api/storage", get_storage, "query"),
    ExactRoute("GET", "/api/storage/policy", get_storage_policy),
    ExactRoute("POST", "/api/storage/policy", post_storage_policy, "body"),
    ExactRoute("POST", "/api/storage/cleanup/preview",
               post_storage_cleanup_preview, "body"),
    ExactRoute("POST", "/api/storage/cleanup", post_storage_cleanup, "body"),
    ExactRoute("POST", "/api/usage", post_usage, "body"),
    ExactRoute("POST", "/api/city-names", post_blank_city_names, "body"),
)
_BY_KEY = {(route.method, route.path): route for route in EXACT_ROUTES}


def route_inventory() -> list[dict[str, str]]:
    routes = [
        {"identity": f"{route.method} {route.path}",
         "method": route.method, "pattern": route.path}
        for route in EXACT_ROUTES
    ]
    routes.extend({
        "identity": f"GET {route.pattern}",
        "method": "GET", "pattern": route.pattern,
    } for route in (*WORLD_READ_ROUTES, *WORLD_EXPORT_ROUTES,
                    *WORLD_TOOL_ROUTES))
    routes.extend({
        "identity": f"{route.method} {route.pattern}",
        "method": route.method, "pattern": route.pattern,
    } for route in WORLD_MUTATION_ROUTES)
    routes.extend({
        "identity": f"{route.method} {route.pattern}",
        "method": route.method, "pattern": route.pattern,
    } for route in LIBRARY_ROUTES)
    routes.extend({
        "identity": f"{route.method} {route.pattern}",
        "method": route.method, "pattern": route.pattern,
    } for route in HISTORY_ROUTES)
    routes.extend({
        "identity": f"POST {route.pattern}",
        "method": "POST", "pattern": route.pattern,
    } for route in (*ACTION_ROUTES, *WORLD_ACTION_ROUTES,
                    *GLOBAL_JOB_ROUTES, *WORLD_JOB_ROUTES))
    routes.append({
        "identity": "POST /api/project-backup/import",
        "method": "POST", "pattern": "/api/project-backup/import",
    })
    routes.extend({'identity': f'{method} {path}', 'method': method, 'pattern': path}
                  for method, path in (*SCENE_ROUTES, *COLLECTION_ROUTES, *CITY_ROUTES))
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
