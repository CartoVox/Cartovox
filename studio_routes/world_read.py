"""Saved-world GET registry and validated dispatch."""

from __future__ import annotations

from dataclasses import dataclass
import re

from world.allocator import release_freed_blocks
from studio_routes.map_views import get_map_views
from studio_routes.continent_reads import (
    get_continent_cell, get_continent_map, get_continent_overlays, get_continent_tile,
)
from studio_routes.map_symbols import get_map_symbols
from studio_routes.observatory import get_observatory
from studio_routes.map_measurements import get_map_measurements
from studio_routes.place_finder import get_place_finder, get_place_shortlists
from studio_routes.sync_safety import get_sync_safety
from studio_routes.parsers import JsonResponse, RouteResponse
from studio_routes.request import resolve_world_directory
from studio_routes.world_climate_reads import (
    get_climate_moisture_path,
    get_climate_plausibility,
    get_climate_profiles,
    get_climate_seasons,
    get_climate_why,
    get_rainfall_bands,
    get_weather_sheet,
    get_weather_year,
    get_weather_year_events,
    get_weather_year_frame,
    get_weather_year_vectors,
)
from studio_routes.world_manuscript_reads import (
    get_gazetteer,
    get_gazetteer_entry,
    get_manuscript,
    get_manuscript_chapter,
    get_manuscript_chapter_figure,
    get_manuscript_continuity,
    get_manuscript_export,
    get_manuscript_figures,
    get_manuscript_history,
    get_manuscript_links,
    get_manuscript_scene_context,
    get_manuscript_scene_map,
    get_manuscript_scene_start,
    get_manuscript_search,
    get_manuscript_text,
)
from studio_routes.world_map_reads import (
    get_annotations,
    get_downscale,
    get_downscale_image,
    get_dynamic_map,
    get_feature_selection,
    get_plate_preview,
    get_plates,
    get_presentation,
    get_region,
    get_region_image,
    get_regions,
    get_render_feature_labels,
    get_scaled_map,
    get_map_tile,
    get_satellite_clouds,
    get_satellite_clouds_info,
    get_sculpt_field,
    get_style,
    get_town_plan_drawing,
    get_town_plans,
    get_voxels,
    get_world_file,
)
from studio_routes.world_read_common import (
    Query,
    RouteAdapter,
)
from studio_routes.world_reference_reads import (
    get_aquifers,
    get_arms,
    get_lineages,
    get_flags,
    get_calendar,
    get_campaign_snapshot_diff,
    get_campaigns, get_campaign_invite,
    get_roll_tables,
    get_cartographer_packs,
    get_cell,
    get_classification,
    get_continent,
    get_continent_feature,
    get_continent_features,
    get_continent_focus,
    get_continent_labels,
    get_continents,
    get_deposits,
    get_divisions,
    get_domestication,
    get_edits,
    get_river_lines,
    get_erosion_overlay,
    get_coast_lab,
    get_coast_lab_image,
    get_coast_lab_section,
    get_geology,
    get_geosites,
    get_health,
    get_historical_map,
    get_chronicle_connections,
    get_hotspots,
    get_lexicon,
    get_living_history,
    get_living_history_eras,
    get_living_history_why,
    get_lore_map,
    get_lore_overrides,
    get_maps,
    get_meaning,
    get_world_facts,
    get_names,
    get_names_by_meaning,
    get_nation_brief,
    get_nations,
    get_nations_field,
    get_physiography,
    get_physiography_detail,
    get_reading,
    get_realm_shapes,
    get_regional_projects,
    get_relations_graph,
    get_settlement_catalog,
    get_settlement_context,
    get_tectonic_audit,
    get_travel_places,
)


@dataclass(frozen=True)
class WorldReadRoute:
    """One parameterized GET route rooted at a validated saved world."""

    pattern: str
    expression: re.Pattern[str]
    adapter: RouteAdapter


def _world_route(pattern: str, suffix: str,
                 adapter: RouteAdapter) -> WorldReadRoute:
    return WorldReadRoute(
        pattern=pattern,
        expression=re.compile(
            rf"^/api/worlds/(?P<world_id>[^/]+)/{suffix}$"),
        adapter=adapter,
    )


WORLD_READ_ROUTES = (
    _world_route('/api/worlds/{world_id}/campaigns/invite', 'campaigns/invite', get_campaign_invite),
    _world_route('/api/worlds/{world_id}/map-measurements', 'map-measurements', get_map_measurements),
    _world_route('/api/worlds/{world_id}/place-finder', 'place-finder', get_place_finder),
    _world_route('/api/worlds/{world_id}/place-shortlists', 'place-shortlists', get_place_shortlists),
    _world_route("/api/worlds/{world_id}/map-views", "map-views", get_map_views),
    _world_route('/api/worlds/{world_id}/sync-safety', 'sync-safety', get_sync_safety),
    _world_route("/api/worlds/{world_id}/geology", "geology", get_geology),
    _world_route("/api/worlds/{world_id}/deposits", "deposits", get_deposits),
    _world_route("/api/worlds/{world_id}/geosites", "geosites", get_geosites),
    _world_route(
        "/api/worlds/{world_id}/settlement-catalog",
        "settlement-catalog",
        get_settlement_catalog,
    ),
    _world_route(
        "/api/worlds/{world_id}/settlement-context",
        "settlement-context",
        get_settlement_context,
    ),
    _world_route("/api/worlds/{world_id}/voxels", "voxels", get_voxels),
    # Town plans at their true size, which the World map draws zoomed in.
    _world_route("/api/worlds/{world_id}/town-plans", "town-plans", get_town_plans),
    _world_route("/api/worlds/{world_id}/town-plans/drawing", "town-plans/drawing",
                 get_town_plan_drawing),
    _world_route("/api/worlds/{world_id}/sculpt-field", "sculpt-field",
                 get_sculpt_field),
    _world_route("/api/worlds/{world_id}/calendar", "calendar", get_calendar),
    _world_route("/api/worlds/{world_id}/arms", "arms", get_arms),
    _world_route("/api/worlds/{world_id}/lineages", "lineages", get_lineages),
    _world_route("/api/worlds/{world_id}/flags", "flags", get_flags),
    _world_route("/api/worlds/{world_id}/realm-shapes", "realm-shapes", get_realm_shapes),
    _world_route("/api/worlds/{world_id}/nations/field", "nations/field", get_nations_field),
    _world_route("/api/worlds/{world_id}/nations", "nations", get_nations),
    _world_route("/api/worlds/{world_id}/divisions", "divisions", get_divisions),
    _world_route("/api/worlds/{world_id}/relations-graph", "relations-graph", get_relations_graph),
    _world_route("/api/worlds/{world_id}/domestication", "domestication",
                 get_domestication),
    _world_route("/api/worlds/{world_id}/aquifers", "aquifers", get_aquifers),
    _world_route("/api/worlds/{world_id}/physiography/{path}",
                 r"physiography/(?P<path>[^/]+)", get_physiography_detail),
    _world_route("/api/worlds/{world_id}/physiography", "physiography",
                 get_physiography),
    _world_route("/api/worlds/{world_id}/lore-map", "lore-map", get_lore_map),
    _world_route("/api/worlds/{world_id}/render-studio/feature-labels",
                 "render-studio/feature-labels", get_render_feature_labels),
    _world_route("/api/worlds/{world_id}/regions", "regions", get_regions),
    _world_route("/api/worlds/{world_id}/region/image", "region/image",
                 get_region_image),
    _world_route("/api/worlds/{world_id}/region", "region", get_region),
    _world_route("/api/worlds/{world_id}/downscale/image", "downscale/image",
                 get_downscale_image),
    _world_route("/api/worlds/{world_id}/downscale", "downscale",
                 get_downscale),
    _world_route("/api/worlds/{world_id}/rainfall-bands", "rainfall-bands",
                 get_rainfall_bands),
    _world_route("/api/worlds/{world_id}/reading", "reading", get_reading),
    _world_route("/api/worlds/{world_id}/dynamic-map", "dynamic-map",
                 get_dynamic_map),
    _world_route("/api/worlds/{world_id}/scaled-map", "scaled-map",
                 get_scaled_map),
    _world_route("/api/worlds/{world_id}/map-tile", "map-tile", get_map_tile),
    _world_route("/api/worlds/{world_id}/satellite-clouds/info", "satellite-clouds/info",
                 get_satellite_clouds_info),
    _world_route("/api/worlds/{world_id}/satellite-clouds", "satellite-clouds",
                 get_satellite_clouds),
    _world_route("/api/worlds/{world_id}/map-symbols", "map-symbols", get_map_symbols),
    _world_route("/api/worlds/{world_id}/cartographer-packs",
                 "cartographer-packs", get_cartographer_packs),
    _world_route("/api/worlds/{world_id}/health", "health", get_health),
    _world_route("/api/worlds/{world_id}/campaigns/snapshot-diff",
                 "campaigns/snapshot-diff", get_campaign_snapshot_diff),
    _world_route('/api/worlds/{world_id}/roll-tables', 'roll-tables', get_roll_tables),
    _world_route("/api/worlds/{world_id}/campaigns", "campaigns",
                 get_campaigns),
    _world_route("/api/worlds/{world_id}/hotspots", "hotspots", get_hotspots),
    _world_route("/api/worlds/{world_id}/regional-projects",
                 "regional-projects", get_regional_projects),
    _world_route("/api/worlds/{world_id}/continents", "continents", get_continents),
    _world_route("/api/worlds/{world_id}/continents/{path}",
                 r"continents/(?P<path>[^/]+)", get_continent),
    _world_route("/api/worlds/{world_id}/continent-map", "continent-map", get_continent_map),
    _world_route("/api/worlds/{world_id}/continent-tile", "continent-tile", get_continent_tile),
    _world_route("/api/worlds/{world_id}/continent-cell", "continent-cell", get_continent_cell),
    _world_route("/api/worlds/{world_id}/continent-overlays", "continent-overlays",
                 get_continent_overlays),
    _world_route("/api/worlds/{world_id}/continents/{path}/labels",
                 r"continents/(?P<path>[^/]+)/labels", get_continent_labels),
    _world_route("/api/worlds/{world_id}/continents/{path}/features",
                 r"continents/(?P<path>[^/]+)/features", get_continent_features),
    _world_route("/api/worlds/{world_id}/continents/{path}/feature",
                 r"continents/(?P<path>[^/]+)/feature", get_continent_feature),
    _world_route("/api/worlds/{world_id}/continents/{path}/focus",
                 r"continents/(?P<path>[^/]+)/focus", get_continent_focus),
    _world_route("/api/worlds/{world_id}/historical-map", "historical-map",
                 get_historical_map),
    _world_route("/api/worlds/{world_id}/chronicle-connections", "chronicle-connections",
                 get_chronicle_connections),
    _world_route("/api/worlds/{world_id}/history", "history", get_living_history),
    _world_route("/api/worlds/{world_id}/history/eras", "history/eras", get_living_history_eras),
    _world_route("/api/worlds/{world_id}/history/why", "history/why", get_living_history_why),
    _world_route("/api/worlds/{world_id}/climate-why", "climate-why",
                 get_climate_why),
    _world_route("/api/worlds/{world_id}/cell", "cell", get_cell),
    _world_route("/api/worlds/{world_id}/meaning", "meaning", get_meaning),
    _world_route("/api/worlds/{world_id}/facts", "facts", get_world_facts),
    _world_route("/api/worlds/{world_id}/edits", "edits", get_edits),
    _world_route("/api/worlds/{world_id}/river-lines", "river-lines",
                 get_river_lines),
    _world_route("/api/worlds/{world_id}/maps", "maps", get_maps),
    _world_route("/api/worlds/{world_id}/presentation", "presentation",
                 get_presentation),
    _world_route("/api/worlds/{world_id}/lore_overrides", "lore_overrides",
                 get_lore_overrides),
    _world_route("/api/worlds/{world_id}/names", "names", get_names),
    _world_route("/api/worlds/{world_id}/lexicon", "lexicon", get_lexicon),
    _world_route("/api/worlds/{world_id}/names/by-meaning", "names/by-meaning",
                 get_names_by_meaning),
    _world_route("/api/worlds/{world_id}/travel/places", "travel/places",
                 get_travel_places),
    _world_route("/api/worlds/{world_id}/classification", "classification",
                 get_classification),
    _world_route("/api/worlds/{world_id}/erosion-lab/overlay",
                 "erosion-lab/overlay", get_erosion_overlay),
    _world_route("/api/worlds/{world_id}/coast-lab", "coast-lab", get_coast_lab),
    _world_route("/api/worlds/{world_id}/coast-lab/image",
                 "coast-lab/image", get_coast_lab_image),
    _world_route("/api/worlds/{world_id}/coast-lab/section",
                 "coast-lab/section", get_coast_lab_section),
    _world_route("/api/worlds/{world_id}/tectonic-director/audit",
                 "tectonic-director/audit", get_tectonic_audit),
    _world_route("/api/worlds/{world_id}/climate-profiles",
                 "climate-profiles", get_climate_profiles),
    _world_route("/api/worlds/{world_id}/climate-moisture-path",
                 "climate-moisture-path", get_climate_moisture_path),
    _world_route("/api/worlds/{world_id}/nation-brief", "nation-brief",
                 get_nation_brief),
    _world_route("/api/worlds/{world_id}/climate-seasons",
                 "climate-seasons", get_climate_seasons),
    _world_route("/api/worlds/{world_id}/weather-year",
                 "weather-year", get_weather_year),
    _world_route("/api/worlds/{world_id}/observatory", "observatory", get_observatory),
    _world_route("/api/worlds/{world_id}/weather-year/frame",
                 "weather-year/frame", get_weather_year_frame),
    _world_route("/api/worlds/{world_id}/weather-year/vectors",
                 "weather-year/vectors", get_weather_year_vectors),
    _world_route("/api/worlds/{world_id}/weather-year/events",
                 "weather-year/events", get_weather_year_events),
    _world_route("/api/worlds/{world_id}/weather-year/sheet",
                 "weather-year/sheet", get_weather_sheet),
    _world_route("/api/worlds/{world_id}/climate-plausibility",
                 "climate-plausibility", get_climate_plausibility),
    _world_route("/api/worlds/{world_id}/feature-selection",
                 "feature-selection", get_feature_selection),
    _world_route("/api/worlds/{world_id}/gazetteer/entry", "gazetteer/entry",
                 get_gazetteer_entry),
    _world_route("/api/worlds/{world_id}/gazetteer", "gazetteer", get_gazetteer),
    _world_route("/api/worlds/{world_id}/manuscript/chapter",
                 "manuscript/chapter", get_manuscript_chapter),
    _world_route("/api/worlds/{world_id}/manuscript/history",
                 "manuscript/history", get_manuscript_history),
    _world_route("/api/worlds/{world_id}/manuscript/search",
                 "manuscript/search", get_manuscript_search),
    _world_route("/api/worlds/{world_id}/manuscript/links",
                 "manuscript/links", get_manuscript_links),
    _world_route("/api/worlds/{world_id}/manuscript/figures",
                 "manuscript/figures", get_manuscript_figures),
    _world_route("/api/worlds/{world_id}/manuscript/continuity",
                 "manuscript/continuity", get_manuscript_continuity),
    _world_route("/api/worlds/{world_id}/manuscript/scene-context",
                 "manuscript/scene-context", get_manuscript_scene_context),
    _world_route("/api/worlds/{world_id}/manuscript/scene-start",
                 "manuscript/scene-start", get_manuscript_scene_start),
    _world_route("/api/worlds/{world_id}/manuscript/scene-map",
                 "manuscript/scene-map", get_manuscript_scene_map),
    _world_route("/api/worlds/{world_id}/manuscript/chapter-figure",
                 "manuscript/chapter-figure", get_manuscript_chapter_figure),
    _world_route("/api/worlds/{world_id}/manuscript/text",
                 "manuscript/text", get_manuscript_text),
    _world_route("/api/worlds/{world_id}/manuscript/export",
                 "manuscript/export", get_manuscript_export),
    _world_route("/api/worlds/{world_id}/manuscript", "manuscript",
                 get_manuscript),
    _world_route("/api/worlds/{world_id}/file/{path}",
                 r"file/(?P<path>.*)", get_world_file),
    _world_route("/api/worlds/{world_id}/annotations", "annotations", get_annotations),
    _world_route("/api/worlds/{world_id}/plates", "plates", get_plates),
    _world_route("/api/worlds/{world_id}/plate-preview/{path}",
                 r"plate-preview/(?P<path>.*)", get_plate_preview),
    _world_route("/api/worlds/{world_id}/styles/{path}",
                 r"styles/(?P<path>[^/]+)", get_style),
)


def dispatch_world_read_route(
    path: str,
    *,
    query: Query | None,
    worlds_root: str,
) -> RouteResponse | None:
    """Dispatch a registered world GET, or return None for an unowned path."""

    for route in WORLD_READ_ROUTES:
        match = route.expression.fullmatch(path)
        if match is None:
            continue
        params = match.groupdict()
        world_id = params["world_id"]
        world_dir, error = resolve_world_directory(worlds_root, world_id)
        if error:
            return JsonResponse(error.body, error.status)
        assert world_dir is not None
        try:
            return route.adapter(world_id, world_dir, query or {}, params)
        finally:
            # A map read decodes saved files and paints planes of sizes the
            # next read seldom asks for; macOS keeps them resident until they
            # are released (world/allocator.py). Under a millisecond when
            # there is nothing to release.
            release_freed_blocks()
    return None
