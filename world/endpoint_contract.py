"""Governed contracts for CartoVox's local HTTP surface.

The compatibility dispatcher and declarative exact-route registry are the
runtime sources of truth. This module inventories both, adds reviewed
operational metadata, and compares those routes with browser API actions.
"""

from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path
import re
from typing import Any, Iterable

from studio_routes.request import (
    MAX_JSON_BODY_BYTES,
    MAX_SETTLEMENT_JSON_BODY_BYTES,
    MAX_CITY_JSON_BODY_BYTES,
    MAX_TRACING_DRAFT_BODY_BYTES,
    MAX_DRAWING_DRAFT_BODY_BYTES,
    MAX_WRITING_IMPORT_BODY_BYTES,
    MAX_OUTLINE_JSON_BODY_BYTES,
    MAX_STRUCTURE_LIBRARY_BODY_BYTES,
    MAX_PROJECT_BACKUP_BYTES,
    MAX_ATLAS_COLLECTION_BODY_BYTES,
    MAX_SCENE_BACKUP_BODY_BYTES,
)


ROOT = Path(__file__).resolve().parents[1]
ENDPOINT_CONTRACT_SCHEMA_VERSION = 1

# The AST inventory cannot infer path shapes assembled through ``split`` and
# length checks.  These are actual branches in studio.py, not proposed routes.
DECLARED_DYNAMIC_ROUTES = (
    ("GET", "/api/geologic-history/{history_id}/frame/{path}"),
    ("GET", "/api/worlds/{world_id}/physiography/{path}"),
)

# A containing family condition followed by exact suffix checks can otherwise
# appear as a route accepting arbitrary descendants.  The handler rejects
# these broad shapes; retain only its concrete child routes.
NON_ROUTES = frozenset({
    ("GET", "/api/worlds/{world_id}/render-studio/{path}"),
    ("GET", "/api/worlds/{world_id}/tester-report/{path}"),
})


def _literal_strings(node: ast.AST) -> set[str]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return {node.value}
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return set().union(*(_literal_strings(item) for item in node.elts))
    return set()


def _path_constraints(node: ast.AST) -> dict[str, set[str]]:
    out = {"exact": set(), "starts": set(), "ends": set(), "contains": set()}
    for part in ast.walk(node):
        if isinstance(part, ast.Call) and isinstance(part.func, ast.Attribute):
            if (isinstance(part.func.value, ast.Name)
                    and part.func.value.id == "path"
                    and part.func.attr in {"startswith", "endswith"}
                    and part.args):
                key = "starts" if part.func.attr == "startswith" else "ends"
                out[key].update(_literal_strings(part.args[0]))
        elif isinstance(part, ast.Compare) and len(part.ops) == 1:
            left = part.left
            right = part.comparators[0]
            op = part.ops[0]
            if isinstance(left, ast.Name) and left.id == "path":
                if isinstance(op, ast.Eq):
                    out["exact"].update(_literal_strings(right))
                elif isinstance(op, ast.In):
                    out["exact"].update(_literal_strings(right))
            elif (isinstance(right, ast.Name) and right.id == "path"
                  and isinstance(op, ast.In)):
                out["contains"].update(_literal_strings(left))
    return out


def _merge_constraints(*rows: dict[str, set[str]]) -> dict[str, set[str]]:
    return {
        key: set().union(*(row.get(key, set()) for row in rows))
        for key in ("exact", "starts", "ends", "contains")
    }


def _route_base(prefix: str) -> str:
    known = {
        "/api/worlds/": "/api/worlds/{world_id}",
        "/api/geologic-history/": "/api/geologic-history/{history_id}",
        "/api/trash/": "/api/trash/{entry_id}",
    }
    return known.get(prefix, prefix.rstrip("/") + "/{path}")


def _route_patterns(constraints: dict[str, set[str]]) -> set[str]:
    patterns = {
        path for path in constraints["exact"] if path.startswith("/api/")
    }
    for prefix in constraints["starts"]:
        if not prefix.startswith("/api/"):
            continue
        base = _route_base(prefix)
        suffixes = {
            suffix for suffix in constraints["ends"] if suffix.startswith("/")
        }
        fragments = {
            value for value in constraints["contains"]
            if value.startswith("/")
        }
        if suffixes:
            for suffix in suffixes:
                missing_fragments = {
                    fragment for fragment in fragments
                    if fragment.rstrip("/") not in suffix
                }
                if missing_fragments:
                    patterns.update(
                        base + fragment.rstrip("/") + "/{path}" + suffix
                        for fragment in missing_fragments
                    )
                else:
                    patterns.add(base + suffix)
            continue
        if fragments:
            patterns.update(base + fragment.rstrip("/") + "/{path}"
                            for fragment in fragments)
        else:
            patterns.add(base)
    return patterns


def extract_server_routes(
        studio_path: Path | None = None, *,
        include_parser_artifacts: bool = False) -> list[dict[str, str]]:
    """Extract the additive public API surface from the guarded dispatchers."""
    path = studio_path or ROOT / "studio.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    methods = {
        "_dispatch_get": "GET",
        "_dispatch_post": "POST",
        "_dispatch_put": "PUT",
        "_dispatch_patch": "PATCH",
        "_dispatch_delete": "DELETE",
    }
    found: set[tuple[str, str]] = set(DECLARED_DYNAMIC_ROUTES)
    if path.resolve() == (ROOT / "studio.py").resolve():
        from studio_routes.registry import route_inventory
        found.update((row["method"], row["pattern"])
                     for row in route_inventory())

    def walk_statements(statements: Iterable[ast.stmt], method: str,
                        inherited: dict[str, set[str]]) -> None:
        for statement in statements:
            if not isinstance(statement, ast.If):
                continue
            own = _path_constraints(statement.test)
            combined = _merge_constraints(inherited, own)
            effective = combined
            if (not own["exact"] and not own["starts"]
                    and (inherited["exact"] or inherited["ends"])):
                effective = {
                    "exact": set(), "starts": set(), "ends": set(),
                    "contains": set(),
                }
            for pattern in _route_patterns(effective):
                found.add((method, pattern))
            walk_statements(statement.body, method, combined)
            if (len(statement.orelse) == 1
                    and isinstance(statement.orelse[0], ast.If)):
                walk_statements(statement.orelse, method, inherited)
            else:
                walk_statements(statement.orelse, method, combined)

    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name in methods:
            walk_statements(node.body, methods[node.name], {
                "exact": set(), "starts": set(), "ends": set(),
                "contains": set(),
            })
    if not include_parser_artifacts:
        found.difference_update(NON_ROUTES)
    return [
        {"identity": f"{method} {pattern}", "method": method,
         "pattern": pattern}
        for method, pattern in sorted(found)
    ]


SERVICE_OWNER_RULES = (
    ('/underworld-edits', 'world.underworld_edits'),
    ('/tags', 'world.author_tags'),
    ('/detail-sections', 'world.detail_sections'),
    ('/home-fate', 'world.home_fate'),
    ('/rules', 'world.custom_biomes'),
    ('/wildlife', 'world.author_species'),
    ('/food-web', 'world.food_web'),
    ('/foodways', 'world.foodways'),
    ('/realm-dashboard', 'world.realm_dashboard'),
    ('/cave-scene', 'world.cave_scenes'),
    ('/export/vtt-map', 'world.vtt_maps'),
    ('/roll-table', 'world.roll_tables'),
    ('/drawn-relations', 'world.author_relations'),
    ('/export/foundry-module', 'world.foundry_module'),
    ("/api/animations", "world.animation_exports"),
    ("/meaning", "world.world_meaning"),
    ("/facts", "world.world_facts"),
    ("/city-site", "world.city_site"),
    ("/city-names", "world.city_names"),
    ("/city-ground", "world.city_world"),
    ("/places/{place_id}/city", "world.city_world"),
    ("/api/cities", "world.city_document"),
    ("/settlement-catalog", "world.settlement_context"),
    ("/settlement-context", "world.settlement_context"),
    ("/town-plans", "world.town_plans"),
    ("/api/artwork-library", "world.artwork_library"),
    ("/api/fonts", "world.author_fonts"),
    ("/api/structure-library", "world.structure_library"),
    ("/api/style-library", "world.style_library"),
    ("/style-pack", "world.style_packs"),
    ("/api/stamp-sketches", "world.stamp_sketches"),
    ("/api/scenes/floorplan", "world.floorplan.workshop"),
    ("/api/scenes", "world.scene_projects"),
    ("/map-documents", "world.map_documents"),
    ("/render-studio", "world.render_studio"),
    ("/tester-report", "world.tester_report"),
    ("/tracing-drafts", "world.tracing_drafts"),
    ("/drawing-drafts", "world.drawing_drafts"),
    ("/import-workshop/labels", "world.map_text"),
    ("/import-workshop/mosaic", "world.import_mosaic"),
    ("/import-workshop/candidates", "world.import_candidates"),
    ("/import-workshop/merge-vectors", "world.vector_merge"),
    ("/import-workshop/psd", "world.import_psd"),
    ("/erosion-lab", "world.erosion_lab"),
    ("/coast-lab", "world.coast_lab"),
    ("/body-maps", "world.body_maps"),
    ("/cataclysm", "world.cataclysm"),
    ("/generated-lore", "world.lore"),
    ("/civilisation", "world.civilization"),
    ("/naming-families", "world.names"),
    ("/api/government/", "world.government"),
    ("/lexicon", "world.lexicon"),
    ("/tectonic-director", "world.tectonic_director"),
    ("/tectonic-intent", "world.tectonic_intent"),
    ("/geologic-histor", "world.geologic_history"),
    ("/travel/", "world.travel"),
    ("/campaign-battle", "world.battle_sim"),
    ("/campaign-war", "world.campaign_war"),
    ("/campaigns/invite", "world.campaign_invite"),
    ("/campaigns", "world.campaign"),
    ("/hotspots", "world.world_hotspots"),
    ("/regional-projects", "world.regional_projects"),
    # A continent map's named things, their dossiers and labels.
    ("/continents/{path}/labels", "world.continent_gazetteer"),
    ("/continents/{path}/features", "world.continent_gazetteer"),
    ("/continents/{path}/feature", "world.continent_gazetteer"),
    ("/continents/{path}/focus", "world.continent_gazetteer"),
    ("/continents", "world.continents"),
    # A stroke painted on a continent map, made into the world's edit.
    ("/continent-sculpt", "world.continent_sculpt"),
    # The weather year, clouds and night over a continent's or region's frame.
    ("/continent-weather", "world.frame_weather"),
    ("/continent-", "world.continent_views"),
    # A region map's peoples: its places, roads, labels and cards.
    ("/region-maps/{path}/places", "world.region_gazetteer"),
    ("/region-maps/{path}/roads", "world.region_gazetteer"),
    ("/region-maps/{path}/labels", "world.region_gazetteer"),
    ("/region-maps/{path}/feature", "world.region_gazetteer"),
    ("/region-maps/{path}/focus", "world.region_gazetteer"),
    ("/region-atlas", "world.region_atlas"),
    ("/plate-zoom", "world.plate_zoom"),
    # A stroke painted on a region map, made into the world's edit.
    ("/region-sculpt", "world.region_sculpt"),
    ("/region-maps", "world.region_maps"),
    ("/region-world", "world.region_worlds"),
    ("/region-view", "world.region_views"),
    ("/region-tile", "world.region_views"),
    ("/region-cell", "world.region_views"),
    ("/region-overlays", "world.region_views"),
    ("/region-weather", "world.frame_weather"),
    ("/large-map/", "world.large_maps"),
    ("/seasonal-plates/", "world.seasonal_plates"),
    ("/historical-map", "world.historical_maps"),
    ("/chronicle-connections", "world.chronicle_connections"),
    ("}/history", "world.living_history"),
    ("/climate-", "world.climate_lab"),
    ("/planet-whatif", "world.planet_whatif"),
    ("/weather-year/route", "world.weather_route"),
    ("/weather-year/sheet", "world.weather_sheet"),
    ("/weather-year", "world.weather_year"),
    ("/health", "world.health"),
    ("/feature-terrain", "world.feature_terrain"),
    ("/feature-class", "world.feature_classification"),
    ("/feature-realm", "world.feature_realm"),
    ("/feature-fantasy", "world.feature_fantasy"),
    ("/feature-route", "world.feature_routes"),
    ("/feature-civilization", "world.feature_civilization"),
    ("/feature-selection", "world.feature_selection"),
    ("/sculpt-preview", "world.sculpt_preview"),
    ("/sculpt-measure", "world.sculpt_preview"),
    ("/sculpt-quick-look", "world.quick_look"),
    ("/sculpt-field", "world.sculpt_preview"),
    ("/sculpt-review", "world.sculpt_review"),
    ("/sculpt-levels", "world.sculpt_height"),
    ("/biome-names", "world.biome_author"),
    ("/refined-sculpt-height", "world.regional_refinement"),
    ("/rebuild-drafts", "world.rebuild_drafts"),
    ("/voxels", "world.voxels"),
    ("/resimulate", "world.override"),
    ("/reseed", "world.reseed"),
    ("/revisions/", "world.manifest"),
    ("/upgrade-resolution", "world.resolution_upgrade"),
    ("/checkpoint", "world.manifest"),
    ("/edits", "world.feature_edits"),
    ("/lore_overrides", "world.lore_override"),
    ("/manuscript", "world.manuscript"),
    ("/gazetteer", "world.gazetteer"),
    ("/deposits", "world.deposits"),
    ("/lore-map", "world.lore_map"),
    ("/render-studio/feature-labels", "world.feature_lettering"),
    ("/dymaxion", "world.dymaxion"),
    ("/map-thumbnail", "world.dynamic_maps"),
    ("/maps", "world.map_catalog"),
    ("/dynamic-map", "world.dynamic_maps"),
    ("/scaled-map", "world.upsample"),
    ("/map-tile", "world.map_tiles"),
    ("/styles/", "world.styles"),
    ("/reading", "world.hover_reading"),
    ("/station", "world.station_card"),
    ("/reality-check", "world.earth_seasons"),
    ("/region", "world.regions"),
    ("/physiography", "world.physiography"),
    ("/classification", "world.planet_classes"),
    ("/aquifers", "world.aquifers"),
    ("/calendar", "world.calendar"),
    ("/domestication", "world.domestication"),
    ("/downscale", "world.downscale"),
    ("/cell", "world.cell_inspector"),
    ("/cartographer-packs", "world.cartographer_packs"),
    ("/handbooks/", "world.handbook"),
    ("/codex/", "world.codex"),
    ("/rainfall-bands", "world.dynamic_maps"),
    ("/nation-brief", "world.nation_brief"),
    ("/nations/preview", "world.nation_preview"),
    ("/nations", "world.nations"),
    ("/nation-operation", "world.nations"),
    ("/nation-colour", "world.nations"),
    ("/nation-powers", "world.nations"),
    ("/nation-tongues", "world.names"),
    ("/nation-tongue", "world.nations"),
    ("/own-regions", "world.own_regions"),
    ("/names", "world.names"),
    ("/lore-import", "world.lore_import"),
    ("/sync-safety", "world.sync_conflicts"),
    ("/culture-tree", "world.culture_tree"),
    ("/lore", "world.lore"),
    ("/atlas/", "world.plates"),
    ("/annotations", "world.annotations"),
    ("/map-views", "world.map_views"),
    ("/map-sketches", "world.map_sketches"),
    ("/map-measurements", "world.map_measurements"),
    ("/place-finder", "world.place_finder"),
    ("/place-shortlists", "world.place_shortlists"),
    ("/plates", "world.plates"),
    ("/plate-preview/", "world.plates"),
    ("/plate-poster", "world.plates"),
    ("/gallery", "world.gallery"),
    ("/city-plans", "world.city_plans"),
    ("/export/mercator", "world.projection"),
    ("/export/projection", "world.projection"),
    ("/export/scientific_zip", "world.scientific_export"),
    ("/export/project_backup", "world.project_backup"),
    ("/export/free-reader", "world.free_reader"),
    ("/export/world-bible", "world.world_bible"),
    ("/export/offline-web-map", "world.offline_web_map"),
    ("/export/vector-map/", "world.vector_map"),
    ("/export/star-poster/", "world.star_chart"),
    ("/export/", "world.export"),
    ("/project-backup", "world.project_backup"),
    ("/trash", "world.manager"),
    ("/worlds", "world.manager"),
    ("/generate", "generate.build_world"),
    ("/search", "world.search"),
    ("/variations", "world.search"),
    ("/variation-controls", "world.variation_controls"),
    ("/scan", "world.preview"),
    ("/preview/shape", "world.candidate_shape"),
    ("/preview/strait", "world.candidate_strait"),
    ("/preview", "world.preview"),
    ("/creation-checklist", "world.creation_checklist"),
    ("/world-canvas/detect-outline", "world.outline_detection"),
    ("/world-canvas/export", "world.terrain_interchange"),
    ("/edit-plan", "world.edit_plan"),
    ("/settings-help", "world.setting_help"),
    ("/setting-preview", "world.setting_preview"),
    ("/config", "world.config"),
    ("/presets", "world.presets"),
    ("/briefs", "world.brief"),
    ("/brief/", "world.brief"),
    ("/recipe", "world.world_recipe"),
    ("/workflows", "world.workflows"),
    ("/planet-classes", "world.planet_classes"),
    ("/celestial-summary", "world.celestial"),
    ("/app-", "studio.application"),
    ("/storage", "world.storage"),
)


def _service_owner(pattern: str) -> str:
    for marker, owner in SERVICE_OWNER_RULES:
        if marker in pattern:
            return owner
    return "studio.application"


def _response_contract(method: str, pattern: str) -> dict[str, Any]:
    media_type = "application/json"
    shape = "object"
    if pattern.endswith("/initial-continent") or "/frame/" in pattern:
        media_type, shape = "image/png", "binary"
    elif any(marker in pattern for marker in (
            "/dynamic-map", "/scaled-map", "/downscale/image",
            "/region/image", "/region-world/picture", "/region-atlas/plate", "/styles/",
            "/erosion-lab/overlay",
            "/coast-lab/image", "/cataclysm/frame")):
        media_type, shape = "image/png", "binary"
    elif pattern.startswith("/api/cities/") and pattern.endswith(("/terrain", "/chunks/{district_id}")):
        media_type, shape = "application/gzip", "binary"
    elif pattern.endswith(("/plate-zoom/block", "/title-picture", "/cover", "/card-picture")):
        media_type, shape = "image/webp", "binary"
    elif pattern.endswith("/map-thumbnail"):
        media_type, shape = "image/jpeg", "binary"
    elif pattern.endswith(("/map-tile", "/downscale/sharpen")):
        media_type, shape = "negotiated file type", "binary"
    elif pattern.endswith(("/nations/field", "/nations/preview")):
        media_type, shape = "application/x-cartovox-nations-field", "binary"
    elif pattern.endswith("/own-regions/field"):
        media_type, shape = "application/x-cartovox-regions-field", "binary"
    elif pattern.endswith((
            "/export/mercator", "/export/projection",
            "/render-studio/view")):
        media_type, shape = "image/png", "binary"
    elif pattern.endswith("/render-studio/psd"):
        media_type, shape = "image/vnd.adobe.photoshop", "binary"
    elif pattern.endswith(("/render-studio/preview", "/structure-library/preview", "/artwork-library/preview",
                           "/tabletop/render", "/large-map/preview")):
        media_type, shape = "image/png", "binary"
    elif method == "GET" and pattern.endswith("/large-map/oblique"):
        media_type, shape = "image/png", "binary"
    elif pattern.endswith("/export/stl"):
        media_type, shape = "model/stl", "binary"
    elif pattern.endswith("/export/obj"):
        media_type, shape = "text/plain", "binary"
    elif pattern.endswith(("/export/svg", "/export/vector-map/svg")):
        media_type, shape = "image/svg+xml", "binary"
    elif pattern.endswith(("/export/vector-map/pdf", "/export/star-poster/pdf")):
        media_type, shape = "application/pdf", "binary"
    elif pattern.endswith("/export/geojson"):
        media_type, shape = "application/geo+json", "object"
    elif pattern.endswith(("/zip", "/vector_zip", "/scientific_zip")):
        media_type, shape = "application/zip", "binary"
    elif pattern.endswith("/export/project_backup"):
        media_type, shape = "application/x-atlas-project", "binary"
    elif any(marker in pattern for marker in (
            "/file/", "/render-studio/download", "/large-map/download", "/seasonal-plates/download",
            "/body-maps/file", "/tester-report/download")):
        media_type, shape = "negotiated file type", "binary"
    slug = re.sub(r"[^a-z0-9]+", ".", pattern.lower()).strip(".")
    schema = ({"type": "object"} if shape == "object" else {
        "type": "string", "contentEncoding": "binary",
        "contentMediaType": media_type,
    })
    return {
        "schema_id": f"atlas.api.{method.lower()}.{slug}.response.v1",
        "media_type": media_type,
        "shape": shape,
        "schema": schema,
        "error_schema": "atlas.api.error.v1",
    }


READ_COMPUTE_POSTS = frozenset({
    "/api/scenes/floorplan", "/api/celestial-summary", "/api/creation-checklist", "/api/edit-plan", "/api/scan",
    "/api/geologic-history/initial-plates", "/api/ringworld/candidate", "/api/torus/candidate", "/api/flat-world/candidate",
    "/api/search", "/api/search/pace", "/api/settings-help", "/api/config", "/api/tectonic-intent/check",
    "/api/tectonic-director/preflight", "/api/planet-classes/resolve",
    "/api/preview", "/api/preview/shape", "/api/preview/strait", "/api/setting-preview/map", "/api/variations", "/api/import-workshop/inspect",
    "/api/import-workshop/labels", "/api/import-workshop/mosaic",
    "/api/import-workshop/merge-vectors", "/api/import-workshop/candidates",
    "/api/import-workshop/psd",
    "/api/discover/share", "/api/recipe/inspect", "/api/region-world/plan", "/api/brief/reading", "/api/brief/placement", "/api/brief/sizing", "/api/government/preview",
    "/api/world-canvas/detect-outline",
    "/api/world-canvas/export", "/api/stamp-sketches/preview",
})
RENDER_PREVIEW_READ_SUFFIXES = ("/render-studio/preview", "/render-studio/preview-layers")

READ_COMPUTE_SUFFIXES = (
    *RENDER_PREVIEW_READ_SUFFIXES,
    "/campaign-battle", "/campaign-war", "/climate-compare", "/planet-whatif", "/coast-lab/try", "/erosion-lab/preview", "/city-names",
    "/feature-civilization-operation", "/feature-class-operation",
    "/feature-fantasy-operation", "/feature-realm-operation",
    "/feature-route-operation", "/feature-terrain-operation",
    "/feature-keep-operation",
    "/nation-brief/check", "/nation-operation", "/nations/preview", "/river-line-check", "/river-suggestions",
    "/lake-suggestions",
    "/render-studio/flyover", "/render-studio/editable-terrain",
    "/render-studio/plan", "/sculpt-preview", "/sculpt-measure", "/sculpt-quick-look",
    "/sculpt-review", "/continent-sculpt", "/region-sculpt", "/refined-sculpt-height",
    "/tester-report/preview", "/travel/route", "/travel/roll", "/travel/itinerary",
    "/weather-year/route", "/lexicon/rename/preview",
)
JOB_CONTROL_SUFFIXES = (
    "/atlas/render-deferred", "/atlas/render-unlabelled",
    "/atlas/render-variants", "/erosion-lab/accept", "/climate-apply", "/rules-apply", "/coast-lab/apply", "/generated-lore", "/civilisation", "/naming-families", "/nation-tongues",
    "/render-studio/render", "/reseed", "/resimulate", "/restore", "/upgrade-resolution", "/rebuild-drafts",
    "/history/run", "/geologic-history/run", "/geologic-history/from-world",
    "/home-fate",
)


def _side_effect(method: str, pattern: str) -> str:
    if method != "GET" and pattern.endswith(("/campaigns/invite", "/tabletop/invite")):
        return "local-session-control"
    if method == "GET":
        if pattern == "/api/geologic-history/{history_id}/job":
            # A poll may retire an interrupted checkpoint and its staging area.
            return "read-with-job-recovery"
        if pattern == "/api/library/rebuild":
            return "local-index-rebuild"
        if pattern == "/api/search":
            return "read-with-index-cache"
        if (pattern == "/api/worlds/{world_id}" or pattern.endswith((
                "/maps", "/lore-map", "/cartographer-packs", "/dynamic-map"))):
            # Opening legacy political maps may complete missing saved divisions.
            return "derived-artifact-write"
        if pattern.endswith((
                "/downscale/image", "/downscale/sharpen", "/erosion-lab/overlay",
                "/export/mercator", "/export/projection",
                "/export/vector-map/svg", "/export/vector-map/pdf", "/export/star-poster/pdf",
                "/export/offline-web-map", "/export/world-bible", "/manuscript/export", "/manuscript/ebook-check",
                "/render-studio/download", "/render-studio/psd",
                "/render-studio/view", "/tester-report/download", "/style-pack/file")):
            return "derived-artifact-write"
        if any(marker in pattern for marker in (
                "/scaled-map", "/map-tile", "/map-thumbnail", "/styles/", "/deposits", "/continents",
                "/continent-", "/body-maps")):
            # A continent's record is a derived cache, written when missing;
            # an open continent map reads it (world/continent_views.py). A
            # moon's or planet's map is drawn into body_maps/ when its cache
            # is missing or stale (world/body_maps.py).
            return "local-cache-write"
        if ("/region-maps/{path}/" in pattern or "/region-atlas" in pattern
                or pattern.endswith("/region-weather")):
            # A region map's peoples record is a derived cache under
            # regions/, settled when missing (world/region_peoples.py), and
            # its night lights read it (world/frame_weather.py); so are its
            # atlas plates, drawn when missing (world/region_atlas.py).
            return "local-cache-write"
        if pattern.endswith(("/downscale", "/meaning", "/facts", "/dymaxion", "/coast-lab",
                             "/coast-lab/image", "/coast-lab/section",
                             "/cataclysm", "/cataclysm/frame",
                             "/plate-zoom", "/plate-zoom/block", "/plate-zoom/labels",
                             "/seasonal-plates/plan")):
            return "read-only-computation"
        return "read-only"
    if pattern in READ_COMPUTE_POSTS or pattern.endswith(READ_COMPUTE_SUFFIXES):
        return "read-only-computation"
    if pattern in {"/api/generate/cancel", "/api/geologic-history/{history_id}/cancel"}:
        return "job-control"
    if pattern in ("/api/animations", "/api/animations/frame"):
        return "derived-artifact-write"
    if pattern == "/api/storage/cleanup":
        return "local-cache-eviction"
    if pattern == "/api/storage/cleanup/preview":
        return "read-only-computation"
    if pattern == "/api/storage/policy":
        return "local-preference-write"
    if pattern in ("/api/usage-report", "/api/usage-report/events"):
        # The author's opt-in choice and the page's counts; the only routes
        # that can lead to a request leaving the computer, and only after
        # the author turned usage reports on (world/usage_report.py).
        return "opt-in-usage-report"
    if pattern == "/api/real-earth/heights":
        # A Real Earth height pack downloaded, cancelled or removed, only
        # when the author clicks: the download is verified against the
        # SHA-256 the app carries before it is installed under the app's
        # data folder (world/earth_heights.py).
        return "author-requested-download"
    if pattern == "/api/generate" or pattern.endswith(JOB_CONTROL_SUFFIXES):
        return "background-job-and-world-write"
    if pattern.endswith(("/tabletop/render", "/large-map/preview")):
        return "read-only-computation"
    if pattern.endswith("/tester-report/write"):
        return "derived-artifact-write"
    if pattern.endswith("/continents/{path}/generate"):
        # A background job writing a continent's tiles, a derived cache.
        return "derived-artifact-write"
    if pattern.endswith("/continents/{path}/detail"):
        if method == "DELETE":
            # Free finer detail: the Fine and Finest tiles, built again on
            # demand, removed.
            return "local-cache-eviction"
        # A background job writing a continent's finer tiles, a derived cache.
        return "derived-artifact-write"
    if pattern == "/api/region-world/host":
        # A host planet is an ordinary new world, built by the generation job.
        return "background-job-and-world-write"
    if pattern.endswith("/region-world/candidates"):
        return "read-only-computation"
    if pattern.endswith("}/region-world"):
        # The chosen region recorded and its map built by the region map job.
        return "background-job-and-world-write"
    if pattern.endswith("/large-map/oblique"):
        # The tilted picture, written beside the finished sheet it tilts.
        return "derived-artifact-write"
    if pattern.endswith("/large-map/export"):
        # A background job writing one picture into the export cache.
        return "derived-artifact-write"
    if pattern.endswith("/seasonal-plates/export"):
        # A background job writing twelve seasonal plates and a GIF into .seasonal-plates.
        return "derived-artifact-write"
    if pattern.endswith("/region-maps/{path}/generate"):
        # A background job writing a region's tiles under regions/.
        return "derived-artifact-write"
    if method == "DELETE" and pattern.endswith("/continents/{path}"):
        # A continent map goes to the continents' own Trash.
        return "recoverable-derived-delete"
    if method == "DELETE" and pattern.endswith("/region-maps/{path}"):
        # A region map goes to the regions' own Trash, kept a week.
        return "recoverable-derived-delete"
    if method == "DELETE":
        return "recoverable-world-delete"
    return "local-project-mutation"


def endpoint_contracts(studio_path: Path | None = None) -> list[dict[str, Any]]:
    """Return a deterministic contract for every extracted API route."""
    contracts = []
    for route in extract_server_routes(studio_path):
        method = route["method"]
        pattern = route["pattern"]
        raw_upload = pattern == "/api/project-backup/import"
        accepts_body = method in {"POST", "PUT", "PATCH"}
        max_body = (MAX_PROJECT_BACKUP_BYTES if raw_upload else
                    MAX_JSON_BODY_BYTES if accepts_body else 0)
        if method == 'POST' and pattern in ('/api/scenes/import', '/api/scenes/import-tree'):
            max_body = MAX_SCENE_BACKUP_BODY_BYTES
        if method == 'POST' and pattern == '/api/scenes/import-atlas':
            max_body = MAX_ATLAS_COLLECTION_BODY_BYTES
        if method == "POST" and pattern == "/api/scenes":
            max_body = MAX_SETTLEMENT_JSON_BODY_BYTES
        if method == "POST" and pattern in ("/api/cities", "/api/cities/{city_id}"):
            max_body = MAX_CITY_JSON_BODY_BYTES
        if pattern == "/api/tracing-drafts":
            max_body = MAX_TRACING_DRAFT_BODY_BYTES
        if pattern == "/api/drawing-drafts":
            max_body = MAX_DRAWING_DRAFT_BODY_BYTES
        if accepts_body and pattern in {"/api/world-canvas/detect-outline", "/api/world-canvas/export"}:
            max_body = MAX_OUTLINE_JSON_BODY_BYTES
        if accepts_body and pattern.endswith(("/writing/import", "/codex/vault-sync")):
            max_body = MAX_WRITING_IMPORT_BODY_BYTES
        if method == "POST" and pattern == "/api/structure-library":
            max_body = MAX_STRUCTURE_LIBRARY_BODY_BYTES
        contracts.append({
            "schema_version": ENDPOINT_CONTRACT_SCHEMA_VERSION,
            "id": route["identity"],
            "method": method,
            "pattern": pattern,
            "request": {
                "path_parser": "urllib.parse.urlparse",
                "query_parser": (
                    "urllib.parse.parse_qs" if method == "GET" else "none"),
                "body_parser": (
                    "bounded-raw-atlas-stream" if raw_upload else
                    "bounded-json-object" if accepts_body else "none"),
                "max_body_bytes": max_body,
            },
            "response": _response_contract(method, pattern),
            "authorization": {
                "policy": (
                    "trusted-loopback-host" if method == "GET" else
                    "trusted-loopback-host+same-process-session-token"),
                "guard": (
                    "StudioHandler._trusted_host" if method == "GET" else
                    "StudioHandler._authorize_mutation"),
            },
            "side_effect": _side_effect(method, pattern),
            "owner": {
                "handler": f"studio.StudioHandler._dispatch_{method.lower()}",
                "service": _service_owner(pattern),
            },
            "compatibility": {
                "status": "public-existing-route",
                "removal_policy": "separately-approved-compatibility-change",
            },
            "test_reference": "tests/test_endpoint_contract.py",
        })
    return contracts


FETCH_RE = re.compile(
    r"\bfetch\(\s*(?P<quote>[`\"'])(?P<url>.*?)(?P=quote)", re.DOTALL)
FETCH_ALIAS_RE = re.compile(
    r"\b(?:const|let|var)\s+(?P<name>[a-zA-Z_$][\w$]*)\s*=\s*"
    r"(?:[a-zA-Z_$][\w$]*\.)*fetch\s*;")
EDITOR_REQUEST_RE = re.compile(
    r"\bthis\.request\(\s*(?P<quote>[`\"'])(?P<url>.*?)(?P=quote)",
    re.DOTALL)
OPEN_ALIAS_RE = re.compile(
    r"\b(?:const|let|var)\s+(?P<name>[a-zA-Z_$][\w$]*)\s*=\s*"
    r"context\.(?:openExternal|open)\b")
OPEN_RE = re.compile(
    r"\bwindow\.open\(\s*(?P<quote>[`\"'])(?P<url>.*?)(?P=quote)",
    re.DOTALL)
SOURCE_RE = re.compile(
    r"\.src\s*=\s*(?P<quote>[`\"'])(?P<url>.*?)(?P=quote)", re.DOTALL)
BASE_RE = re.compile(
    r"\b(?:const|let|var)\s+(?P<name>[a-zA-Z_$][\w$]*)\s*=\s*"
    r"(?P<quote>[`\"'])(?P<url>/api/.*?)(?P=quote)", re.DOTALL)


def _editor_request_uses_fetch(source: str) -> bool:
    """Recognize MapEditor's owned transport, not arbitrary request methods.

    The editor retains fetch options while adding lifetime cancellation. Keep
    its call inventory only when that method still delegates to native fetch.
    This deliberately is not general JavaScript call-graph inference.
    """
    if not re.search(r"\bclass\s+MapEditor\s*\{", source):
        return False
    method = re.search(
        r"^  async request\(\s*(?P<url>[\w$]+)\s*,\s*"
        r"(?P<options>[\w$]+)\s*=\s*\{\}\s*\)\s*\{"
        r"(?P<body>.*?)(?=^  (?:async\s+)?[\w$]+\(|\Z)",
        source, re.MULTILINE | re.DOTALL)
    if not method:
        return False
    return bool(re.search(
        rf"\bfetch\(\s*{re.escape(method.group('url'))}\s*,\s*"
        rf"\{{\s*\.\.\.{re.escape(method.group('options'))}\b",
        method.group('body')))


def _normalise_frontend_path(raw: str, bases: dict[str, str]) -> str | None:
    value = raw.strip()
    base_match = re.match(r"\$\{([a-zA-Z_$][\w$]*)\}", value)
    if base_match and base_match.group(1) in bases:
        value = bases[base_match.group(1)] + value[base_match.end():]
    if not value.startswith("/api/"):
        return None
    # Common callers build ``?lat=…`` or a URLSearchParams suffix separately.
    # That interpolation belongs to the query contract, not the route path.
    value = re.sub(r"(?<!/)\$\{(?:query|params)\}$", "", value)
    value = value.split("?", 1)[0]
    value = re.sub(r"\$\{[^}]+\}", "{value}", value)
    parts = value.split("/")
    for index, part in enumerate(parts):
        if part != "{value}":
            continue
        previous = parts[index - 1] if index else ""
        if previous == "worlds":
            parts[index] = "{world_id}"
        elif previous == "scenes":
            parts[index] = "{scene_id}"
        elif previous == "geologic-history":
            parts[index] = "{history_id}"
        elif previous == "trash":
            parts[index] = "{entry_id}"
        else:
            parts[index] = "{path}"
    pattern = "/".join(parts)
    if "/file/{path}" in pattern:
        pattern = pattern.split("/file/{path}", 1)[0] + "/file/{path}"
    if "/styles/{path}" in pattern:
        pattern = pattern.split("/styles/{path}", 1)[0] + "/styles/{path}"
    return pattern.rstrip("/") or "/"


def extract_frontend_actions(web_dir: Path | None = None) -> list[dict[str, Any]]:
    """Extract literal browser API actions without executing the dashboard."""
    directory = web_dir or ROOT / "web"
    records: dict[tuple[str, str], dict[str, Any]] = {}
    for path in sorted(directory.glob("*.js")):
        if path.name.endswith(".min.js"):
            continue
        source = path.read_text(encoding="utf-8")
        bases = {
            match.group("name"): match.group("url")
            for match in BASE_RE.finditer(source)
        }
        fetch_aliases = {
            match.group("name") for match in FETCH_ALIAS_RE.finditer(source)
        }
        alias_fetches = []
        for alias in sorted(fetch_aliases):
            pattern = re.compile(
                rf"\b{re.escape(alias)}\(\s*"
                r"(?P<quote>[`\"'])(?P<url>.*?)(?P=quote)", re.DOTALL)
            alias_fetches.extend(pattern.finditer(source))
        open_aliases = {
            match.group("name") for match in OPEN_ALIAS_RE.finditer(source)
        }
        alias_opens = []
        for alias in sorted(open_aliases):
            pattern = re.compile(
                rf"\b{re.escape(alias)}\(\s*"
                r"(?P<quote>[`\"'])(?P<url>.*?)(?P=quote)", re.DOTALL)
            alias_opens.extend(pattern.finditer(source))
        matches = [
            *( (match, "fetch") for match in FETCH_RE.finditer(source)),
            *( (match, "fetch") for match in alias_fetches),
            *( (match, "window.open") for match in OPEN_RE.finditer(source)),
            *( (match, "window.open") for match in alias_opens),
            *( (match, "image.src") for match in SOURCE_RE.finditer(source)),
        ]
        # Canonical-name edits share a revision-aware helper. Resolve only
        # its literal suffix callers, while it retains the owned PATCH
        # transport; an arbitrary helper is not a declared API call.
        naming = re.search(
            r'async function saveNames\(worldId, revision, suffix, change(?:, options)?\)\s*\{'
            r'(?P<body>.*?)(?=\nasync function|\Z)', source, re.DOTALL)
        if (path.name == 'codex-content.js' and 'request' in fetch_aliases and naming
                and re.search(r"\bmethod:\s*['\"]PATCH['\"]", naming['body'])
                and 'request(`/api/worlds/${encodeURIComponent(worldId)}/${suffix}`' in naming['body']):
            matches = [(match, transport) for match, transport in matches
                       if not (naming.start() <= match.start() < naming.end()
                               and match['url'] == '/api/worlds/${encodeURIComponent(worldId)}/${suffix}')]
            callers = re.compile(r'\bsaveNames\(\s*[\w$.]+\s*,\s*[\w$.]+\s*,\s*'
                                 r'''(?P<quote>['"])(?P<url>names(?:/batch)?)(?P=quote)''')
            matches.extend((match, 'name-save') for match in callers.finditer(source))
        if path.name == 'editor.js' and _editor_request_uses_fetch(source):
            matches.extend((match, 'fetch')
                           for match in EDITOR_REQUEST_RE.finditer(source))
        # Scene and shared-library pages wrap authenticated transport: json's
        # optional second argument is a POST body; request retains fetch options.
        if path.name in ('scene-studio.js', 'scene-hotspots.js', 'scene-views.js', 'render-structure-library.js', 'render-structure-links.js', 'render-artwork-library.js', 'render-style-library.js'):
            for helper in ('json', 'request'):
                helper_re = re.compile(
                    rf"\b{helper}\(\s*" + r"(?P<quote>[`\"'])(?P<url>.*?)(?P=quote)", re.DOTALL)
                matches.extend((match, 'scene-json' if helper == 'json' else 'fetch')
                               for match in helper_re.finditer(source))
        # Travel reads its sheet's picture through one cancellable fetch
        # helper (travel.js requestSheet), given each address as a literal.
        if path.name == 'travel.js':
            sheet_re = re.compile(
                r"\brequestSheet\(\s*(?P<quote>[`\"'])(?P<url>.*?)(?P=quote)", re.DOTALL)
            matches.extend((match, 'fetch') for match in sheet_re.finditer(source))
        for match, transport in matches:
            naming_call = transport == 'name-save'
            pattern = ('/api/worlds/{world_id}/' + match['url'] if naming_call else
                       _normalise_frontend_path(match.group("url"), bases))
            if naming_call:transport = 'fetch'
            if not pattern:
                continue
            method = "PATCH" if naming_call else "GET"
            if transport == 'scene-json' and source[match.end():].lstrip().startswith(','):
                method = 'POST'
            if transport == "fetch" and not naming_call:
                tail = source[match.end():match.end() + 500]
                tail = tail.split(");", 1)[0]
                method_match = re.search(
                    r"\bmethod\s*:\s*['\"](GET|POST|PATCH|DELETE)['\"]",
                    tail, re.IGNORECASE)
                if method_match:
                    method = method_match.group(1).upper()
            key = (method, pattern)
            line = source.count("\n", 0, match.start()) + 1
            record = records.setdefault(key, {
                "schema_version": ENDPOINT_CONTRACT_SCHEMA_VERSION,
                "id": f"{method} {pattern}", "method": method,
                "pattern": pattern, "sources": [], "transports": [],
                "endpoint_binding": "method-and-normalised-path",
                "test_reference": "tests/test_endpoint_contract.py",
            })
            record["sources"].append(
                f"web/{path.name}:{line}")
            record["transports"].append(transport)
    for record in records.values():
        record["sources"] = sorted(set(record["sources"]))
        record["transports"] = sorted(set(record["transports"]))
    return [records[key] for key in sorted(records)]


def _pattern_regex(pattern: str) -> re.Pattern[str]:
    escaped = re.escape(pattern)
    if pattern == "/api/worlds/{world_id}/file/{path}":
        # World artifacts include nested paths such as maps/ringworld.png.
        escaped = escaped.removesuffix(re.escape("{path}")) + ".+"
    escaped = re.sub(r"\\\{[^}]+\\\}", r"[^/]+", escaped)
    return re.compile(f"^{escaped}$")


def _action_has_endpoint(action: dict[str, Any], endpoints: list[dict]) -> bool:
    return any(
        action["method"] == endpoint["method"]
        and (_pattern_regex(endpoint["pattern"]).match(action["pattern"])
             or _pattern_regex(action["pattern"]).match(endpoint["pattern"]))
        for endpoint in endpoints
    )


def endpoint_contract_report(root: Path | None = None) -> dict[str, Any]:
    """Return deterministic route/action governance findings."""
    project_root = root or ROOT
    endpoints = endpoint_contracts(project_root / "studio.py")
    actions = extract_frontend_actions(project_root / "web")
    endpoint_ids = {row["id"] for row in endpoints}
    action_ids = {
        endpoint["id"] for endpoint in endpoints
        if any(_action_has_endpoint(action, [endpoint]) for action in actions)
    }
    counts = Counter(row["id"] for row in endpoints)
    duplicate_ids = sorted(key for key, value in counts.items() if value > 1)
    frontend_without_endpoint = sorted(
        action["id"] for action in actions
        if not _action_has_endpoint(action, endpoints))
    return {
        "schema_version": ENDPOINT_CONTRACT_SCHEMA_VERSION,
        "semantics": {
            "orphan_endpoint": (
                "No literal fetch, window.open, or image.src binding was found "
                "in first-party browser JavaScript. Server-provided URLs, local "
                "integration routes, and compatibility reads may be intentional."
            ),
            "frontend_without_endpoint": (
                "A literal first-party browser transport has no matching "
                "method-and-path contract and must be fixed before release."
            ),
        },
        "summary": {
            "endpoints": len(endpoints),
            "frontend_actions": len(actions),
            "orphan_endpoints": len(endpoint_ids - action_ids),
            "frontend_without_endpoint": len(frontend_without_endpoint),
            "duplicate_endpoint_id": len(duplicate_ids),
            "endpoint_without_contract_test": sum(
                not bool(row.get("test_reference")) for row in endpoints),
        },
        "findings": {
            "orphan_endpoints": sorted(endpoint_ids - action_ids),
            "frontend_without_endpoint": frontend_without_endpoint,
            "duplicate_endpoint_id": duplicate_ids,
            "endpoint_without_contract_test": sorted(
                row["id"] for row in endpoints
                if not row.get("test_reference")),
        },
    }
