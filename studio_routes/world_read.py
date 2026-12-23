"""Saved-world GET registry and validated dispatch."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import re

from world.allocator import release_freed_blocks
from world.ui_text import Text, error_body
from studio_routes.map_views import get_map_views
from studio_routes.wildlife import get_food_web, get_food_web_cascade, get_foodways_file, get_wildlife
from studio_routes.map_sketches import get_map_sketches
from studio_routes.underworld import get_underworld_edits
from studio_routes.story_canvas import get_story_canvases
from studio_routes.realm_dashboard import get_realm_dashboard, get_realm_dashboard_file
from studio_routes.world_tour import get_world_tour, get_world_tour_page
from studio_routes.cities import get_city_site
from studio_routes.city_world import get_place_city
from studio_routes.region_world_reads import (
    get_region_atlas,
    get_region_atlas_plate,
    get_region_cell,
    get_region_feature,
    get_region_features,
    get_region_focus,
    get_region_engine_pack,
    get_region_heightmap,
    get_region_labels,
    get_region_print_tiles,
    get_region_overlays,
    get_region_places,
    get_region_roads,
    get_region_terrain3d,
    get_region_tile,
    get_region_view,
    get_region_weather,
    get_region_world,
    get_region_world_picture,
    get_disc_faces,
    get_disc_sheet,
    get_region_world_sheet,
    get_region_world_sheet_info,
    get_title_picture,
)
from studio_routes.continent_reads import (
    get_blocky_shores,
    get_continent_atlas, get_continent_atlas_plate,
    get_continent_cell, get_continent_engine_pack, get_continent_heightmap, get_continent_map,
    get_continent_slope_curve,
    get_continent_terrain3d,
    get_continent_overlays, get_continent_print_tiles,
    get_continent_tile, get_continent_weather,
    get_world_slope_curve,
)
from studio_routes.map_symbols import get_map_names, get_map_symbols
from studio_routes.large_maps import (get_large_map_download, get_large_map_latest, get_large_map_oblique,
                                      get_large_map_plan, get_large_map_poster, get_large_map_sheet)
from studio_routes.seasonal_plates import get_seasonal_plates_download, get_seasonal_plates_plan
from studio_routes.web_exports import get_web_export
from studio_routes.observatory import (
    get_body_map_file, get_body_maps,
    get_constellation_lore, get_constellations, get_eclipse_calendar, get_impact_history, get_observatory,
    get_neighbourhood, get_orrery,
    get_planet_comparison, get_star_chart)
from studio_routes.almanac import (
    get_almanac, get_almanac_file, get_climograph, get_climograph_file,
)
from studio_routes.book_map import get_book_map
from studio_routes.treasure_map import get_treasure_map
from studio_routes.props_studio import get_props
from studio_routes.society import (
    get_coinage, get_dynasty, get_family_chart, get_family_gedcom, get_name_forge, get_name_forge_file, get_price_list,
    get_price_list_file, get_relations_graph_file, get_town_inn, get_town_inn_file,
    get_town_services, get_town_services_file, get_more_arms, get_more_arms_file, get_trade_flows, get_trade_flows_file,
)
from studio_routes.calendars import (
    get_calendar_calendarium, get_calendar_dates, get_calendar_foundry, get_calendar_sheet, get_calendars,
    get_natal_sky, get_sky_dates, get_sky_dates_day,
    get_campaign_today,
)
from studio_routes.living_world import (
    get_campaign_heard, get_campaign_living, get_campaign_market, get_campaign_session_log, get_campaign_since,
)
from studio_routes.colour_ramps import get_colour_ramps
from studio_routes.style_packs import get_style_pack, get_style_pack_file
from studio_routes.furniture_designs import get_furniture_design_preview, get_furniture_designs
from studio_routes.map_measurements import (
    get_beacon_chain, get_cutaway_block, get_map_measurements, get_terrain_profile, get_viewshed,
)
from studio_routes.travel_sheets import (
    get_manuscript_book_paths, get_manuscript_book_paths_figure,
    get_travel_contagion, get_travel_contagion_file, get_travel_contagion_places,
    get_travel_distances, get_travel_distances_file, get_travel_news, get_travel_pointcrawl,
    get_travel_pointcrawl_file, get_travel_reach, get_travel_reach_file,
)
from studio_routes.mountain_guide_reads import get_mountain_guide
from studio_routes.plate_motion_reads import get_plate_motions
from studio_routes.place_finder import get_place_finder, get_place_shortlists
from studio_routes.plate_zoom_reads import (get_plate_zoom, get_plate_zoom_block,
                                            get_plate_zoom_labels)
from studio_routes.sync_safety import get_sync_safety
from studio_routes.parsers import JsonResponse, RouteResponse, query_value
from studio_routes.request import resolve_world_directory
from studio_routes.world_climate_reads import (
    get_climate_moisture_path,
    get_climate_plausibility,
    get_reality_check,
    get_climate_profiles,
    get_climate_seasons,
    get_climate_why,
    get_planet_whatif,
    get_rainfall_bands,
    get_weather_sheet,
    get_weather_year,
    get_weather_year_events,
    get_weather_year_frame,
    get_weather_year_vectors,
)
from studio_routes.world_manuscript_reads import (
    get_gazetteer,
    get_tags,
    get_omni_search,
    get_gazetteer_cards,
    get_gazetteer_entry,
    get_tongue_figure,
    get_tongue_font,
    get_tongue_say,
    get_tongue_voice,
    get_culture_tree,
    get_tongue_studio,
    get_manuscript,
    get_manuscript_chapter,
    get_manuscript_chapter_figure,
    get_manuscript_continuity,
    get_manuscript_ebook_check,
    get_manuscript_export,
    get_manuscript_figures,
    get_manuscript_glossary,
    get_manuscript_history,
    get_manuscript_lifelines,
    get_manuscript_links,
    get_manuscript_scene_context,
    get_manuscript_scene_map,
    get_manuscript_scene_start,
    get_manuscript_search,
    get_manuscript_text,
)
from studio_routes.empire_sim import get_empire_lore, get_empire_overview, get_empire_region
from studio_routes.map_thumbnails import get_map_thumbnail
from studio_routes.world_map_reads import (
    get_annotations,
    get_atlas_labels,
    get_atlas_plate_edits,
    get_downscale,
    get_downscale_image,
    get_downscale_sharpen,
    get_dynamic_map,
    get_feature_selection,
    get_plate_poster,
    get_plate_preview,
    get_plates,
    get_dymaxion,
    get_presentation,
    get_region,
    get_region_image,
    get_regions,
    get_render_feature_labels,
    get_scaled_map,
    get_map_tile,
    get_satellite_clouds,
    get_satellite_clouds_info,
    get_satellite_edge,
    get_satellite_night,
    get_satellite_snow,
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
    get_campaigns, get_campaign_catchup, get_campaign_invite, get_campaign_starters,
    get_roll_tables, get_hex_keys, get_bestiary, get_bestiary_range,
    get_cartographer_packs,
    get_cell,
    get_classification,
    get_rules,
    get_continent,
    get_continent_feature,
    get_continent_features,
    get_continent_focus,
    get_continent_labels,
    get_continents,
    get_region_map,
    get_region_maps,
    get_deposits,
    get_divisions,
    get_domestication,
    get_edits,
    get_river_lines,
    get_river_services_navigable,
    get_river_source_field,
    get_waterworks,
    get_erosion_overlay,
    get_erosion_settings,
    get_cataclysm,
    get_cataclysm_frame,
    get_cataclysm_scene,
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
    get_trade_preview,
    get_history_calendar,
    get_living_history_why,
    get_lore_detail,
    get_lore_map,
    get_lore_entry_history,
    get_lore_overrides,
    get_maps,
    get_meaning,
    get_world_facts,
    get_names,
    get_names_by_meaning,
    get_nation_brief,
    get_nations,
    get_nations_field,
    get_own_regions,
    get_own_regions_field,
    get_physiography,
    get_physiography_detail,
    get_map_histogram,
    get_reading,
    get_station,
    get_realm_shapes,
    get_regional_projects,
    get_relations_graph,
    get_settlement_catalog,
    get_settlement_context,
    get_tectonic_audit,
    get_travel_places,
)


def _flat_world_card(world_id: str, world_dir: str, query: Query,
                     params: dict[str, str]) -> RouteResponse:
    from studio_routes.flat_worlds import get_flat_world
    return get_flat_world(world_id, world_dir, query, params)


def _flat_world_night(world_id: str, world_dir: str, query: Query,
                      params: dict[str, str]) -> RouteResponse:
    from studio_routes.flat_worlds import get_flat_world
    return get_flat_world(world_id, world_dir, query, params)


def _ring_system_read(world_id: str, world_dir: str, query: Query,
                      params: dict[str, str]) -> RouteResponse:
    from studio_routes.flat_worlds import get_ring_system
    return get_ring_system(world_id, world_dir, query, params)


def get_rebuild_drafts(_world_id: str, world_dir: str, _query: Query,
                       _params: dict[str, str]) -> JsonResponse:
    from world import rebuild_drafts

    try:
        drafts = rebuild_drafts.list_drafts(world_dir)
    except FileNotFoundError:
        # A save can replace a file between the signature's directory walk
        # and its stat. Retry from a fresh walk under the ordinary read lease.
        drafts = rebuild_drafts.list_drafts(world_dir)
    return JsonResponse({"drafts": drafts})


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


def get_publication(_world_id, world_dir, _query, _params):
    from world.publication_work import status
    return JsonResponse(status(world_dir))


def get_multitrack_timeline(_world_id: str, world_dir: str,
                            _query: Query,
                            _params: Mapping[str, str]) -> JsonResponse:
    """Unified multi-track timeline across realms, wars, characters, faiths and chapters."""
    from world.multitrack_timeline import build as build_multitrack_timeline
    try:
        return JsonResponse(build_multitrack_timeline(world_dir))
    except (OSError, KeyError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_manuscript_cover_spec(_world_id: str, world_dir: str,
                              query: Query,
                              _params: Mapping[str, str]) -> JsonResponse:
    """Full-wrap cover builder geometry, printer presets, maps, fonts and CMYK notice."""
    from world.manuscript import cover_builder
    try:
        pages = int((query_value(query, "pages") or "").strip() or 300)
        return JsonResponse(cover_builder.cover_spec(
            world_dir,
            printer=query_value(query, "printer", "kdp"),
            trim=query_value(query, "trim", "6x9"),
            stock=query_value(query, "stock", "cream"),
            pages=pages,
            book=query_value(query, "book") or None,
        ))
    except (OSError, KeyError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_vector_edits(_world_id: str, world_dir: str,
                     _query: Query,
                     _params: Mapping[str, str]) -> JsonResponse:
    """Editable borders, coasts, rivers, roads, sea lanes, snap guides and rebuild notice."""
    from world.vector_edits import read_vectors
    try:
        return JsonResponse(read_vectors(world_dir))
    except (OSError, KeyError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_series_crosslink(_world_id: str, world_dir: str,
                         query: Query,
                         _params: Mapping[str, str]) -> JsonResponse:
    """Resolve a [[World name::Place]] cross-world link inside a shared Series."""
    from world.series_hub import resolve_cross_link
    target = (query_value(query, "target") or "").strip()
    if not target:
        return JsonResponse(error_body(Text("Give a World::Place link target.")), 400)
    try:
        res = resolve_cross_link(world_dir, target)
        if res is None:
            return JsonResponse(error_body(Text("Cross-world links use World name::Place syntax.")), 400)
        return JsonResponse(res, 200 if res.get("resolved") else 404)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_tokens(_world_id: str, world_dir: str,
               _query: Query,
               _params: Mapping[str, str]) -> JsonResponse:
    """List saved tokens/medallions, presets, and selectable characters/creatures/realms."""
    from world.token_composer import list_tokens
    try:
        return JsonResponse(list_tokens(world_dir))
    except (OSError, KeyError, TypeError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


WORLD_READ_ROUTES = (
    _world_route("/api/worlds/{world_id}/rebuild-drafts", "rebuild-drafts", get_rebuild_drafts),
    _world_route('/api/worlds/{world_id}/campaigns/invite', 'campaigns/invite', get_campaign_invite),
    _world_route('/api/worlds/{world_id}/map-measurements', 'map-measurements', get_map_measurements),
    # The author's own colour ramps (world/colour_ramps.py).
    _world_route('/api/worlds/{world_id}/colour-ramps', 'colour-ramps', get_colour_ramps),
    # The author's own compass roses and borders (world/furniture_designs.py).
    _world_route('/api/worlds/{world_id}/furniture-designs', 'furniture-designs', get_furniture_designs),
    # The world's whole style as one shareable file (world/style_packs.py).
    _world_route('/api/worlds/{world_id}/style-pack', 'style-pack', get_style_pack),
    _world_route('/api/worlds/{world_id}/style-pack/file', 'style-pack/file', get_style_pack_file),
    _world_route('/api/worlds/{world_id}/furniture-designs/preview', 'furniture-designs/preview',
                 get_furniture_design_preview),
    # A flat world's card on the World map (studio_routes/flat_worlds.py).
    _world_route('/api/worlds/{world_id}/flat-world', 'flat-world', _flat_world_card),
    # A flat world's night at a month and hour, laid over its map.
    _world_route('/api/worlds/{world_id}/flat-world/night', 'flat-world/night', _flat_world_night),
    # A flat world's whole sheet as ground for Explore in 3D (a ring's bent).
    _world_route('/api/worlds/{world_id}/flat-world/terrain3d', 'flat-world/terrain3d', _flat_world_night),
    _world_route('/api/worlds/{world_id}/ring-system', 'ring-system', _ring_system_read),
    # The ground along a measured line, and what a tower on it sees.
    _world_route('/api/worlds/{world_id}/terrain-profile', 'terrain-profile', get_terrain_profile),
    # A block diagram cut out of the ground under a measured line or box.
    _world_route('/api/worlds/{world_id}/cutaway-block', 'cutaway-block', get_cutaway_block),
    _world_route('/api/worlds/{world_id}/viewshed', 'viewshed', get_viewshed),
    _world_route('/api/worlds/{world_id}/beacon-chain', 'beacon-chain', get_beacon_chain),
    _world_route('/api/worlds/{world_id}/plate-motions', 'plate-motions', get_plate_motions),
    _world_route('/api/worlds/{world_id}/mountain-guide', 'mountain-guide', get_mountain_guide),
    _world_route('/api/worlds/{world_id}/place-finder', 'place-finder', get_place_finder),
    _world_route('/api/worlds/{world_id}/place-shortlists', 'place-shortlists', get_place_shortlists),
    _world_route("/api/worlds/{world_id}/map-views", "map-views", get_map_views),
    # The author's tour of saved views (world/world_tour.py) and its offline page.
    _world_route("/api/worlds/{world_id}/map-sketches", "map-sketches", get_map_sketches),
    # Author edits laid over the Underworld reading (world/underworld_edits.py).
    _world_route("/api/worlds/{world_id}/underworld-edits", "underworld-edits", get_underworld_edits),
    # The author's story canvases (world/story_canvas.py).
    _world_route("/api/worlds/{world_id}/story-canvases", "story-canvases", get_story_canvases),
    _world_route("/api/worlds/{world_id}/world-tour", "world-tour", get_world_tour),
    _world_route("/api/worlds/{world_id}/world-tour/page", "world-tour/page", get_world_tour_page),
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
    # The ground a place offers a city (world/city_site.py).
    _world_route("/api/worlds/{world_id}/places/{place_id}/city-site",
                 r"places/(?P<place_id>[^/]+)/city-site", get_city_site),
    # A place's city as the dossier and the maps show it (world/city_world.py).
    _world_route("/api/worlds/{world_id}/places/{place_id}/city",
                 r"places/(?P<place_id>[^/]+)/city", get_place_city),
    _world_route("/api/worlds/{world_id}/voxels", "voxels", get_voxels),
    # Town plans at their true size, which the World map draws zoomed in.
    _world_route("/api/worlds/{world_id}/town-plans", "town-plans", get_town_plans),
    _world_route("/api/worlds/{world_id}/town-plans/drawing", "town-plans/drawing",
                 get_town_plan_drawing),
    _world_route("/api/worlds/{world_id}/sculpt-field", "sculpt-field",
                 get_sculpt_field),
    _world_route("/api/worlds/{world_id}/calendar", "calendar", get_calendar),
    # The cultures' calendars (world/calendar_designer.py) and their exports.
    _world_route("/api/worlds/{world_id}/calendars/sheet", "calendars/sheet", get_calendar_sheet),
    _world_route("/api/worlds/{world_id}/calendars/dates", "calendars/dates", get_calendar_dates),
    _world_route("/api/worlds/{world_id}/calendars/foundry", "calendars/foundry", get_calendar_foundry),
    _world_route("/api/worlds/{world_id}/calendars/calendarium", "calendars/calendarium",
                 get_calendar_calendarium),
    _world_route("/api/worlds/{world_id}/calendars", "calendars", get_calendars),
    # One day across every calendar with its sky, and a character's natal
    # sky as a reading or an engraved wheel (world/sky_dates.py).
    _world_route("/api/worlds/{world_id}/sky-dates/day", "sky-dates/day", get_sky_dates_day),
    _world_route("/api/worlds/{world_id}/sky-dates", "sky-dates", get_sky_dates),
    _world_route("/api/worlds/{world_id}/natal-sky", "natal-sky", get_natal_sky),
    _world_route("/api/worlds/{world_id}/arms", "arms", get_arms),
    _world_route("/api/worlds/{world_id}/lineages", "lineages", get_lineages),
    _world_route("/api/worlds/{world_id}/flags", "flags", get_flags),
    _world_route("/api/worlds/{world_id}/realm-shapes", "realm-shapes", get_realm_shapes),
    _world_route("/api/worlds/{world_id}/nations/field", "nations/field", get_nations_field),
    _world_route("/api/worlds/{world_id}/nations", "nations", get_nations),
    _world_route("/api/worlds/{world_id}/own-regions/field", "own-regions/field", get_own_regions_field),
    _world_route("/api/worlds/{world_id}/own-regions", "own-regions", get_own_regions),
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
    # The lore the world record leaves out until a page needs it.
    _world_route("/api/worlds/{world_id}/lore-detail", "lore-detail", get_lore_detail),
    _world_route("/api/worlds/{world_id}/render-studio/feature-labels",
                 "render-studio/feature-labels", get_render_feature_labels),
    _world_route("/api/worlds/{world_id}/regions", "regions", get_regions),
    _world_route("/api/worlds/{world_id}/region/image", "region/image",
                 get_region_image),
    _world_route("/api/worlds/{world_id}/region", "region", get_region),
    _world_route("/api/worlds/{world_id}/downscale/image", "downscale/image",
                 get_downscale_image),
    _world_route("/api/worlds/{world_id}/downscale/sharpen", "downscale/sharpen",
                 get_downscale_sharpen),
    _world_route("/api/worlds/{world_id}/downscale", "downscale",
                 get_downscale),
    _world_route("/api/worlds/{world_id}/rainfall-bands", "rainfall-bands",
                 get_rainfall_bands),
    _world_route("/api/worlds/{world_id}/reading", "reading", get_reading),
    _world_route("/api/worlds/{world_id}/station", "station", get_station),
    _world_route("/api/worlds/{world_id}/map-histogram", "map-histogram",
                 get_map_histogram),
    _world_route("/api/worlds/{world_id}/dynamic-map", "dynamic-map",
                 get_dynamic_map),
    _world_route("/api/worlds/{world_id}/scaled-map", "scaled-map",
                 get_scaled_map),
    _world_route("/api/worlds/{world_id}/map-tile", "map-tile", get_map_tile),
    _world_route("/api/worlds/{world_id}/satellite-clouds/info", "satellite-clouds/info",
                 get_satellite_clouds_info),
    _world_route("/api/worlds/{world_id}/satellite-clouds", "satellite-clouds",
                 get_satellite_clouds),
    _world_route("/api/worlds/{world_id}/satellite-night", "satellite-night",
                 get_satellite_night),
    _world_route("/api/worlds/{world_id}/satellite-snow", "satellite-snow",
                 get_satellite_snow),
    _world_route("/api/worlds/{world_id}/satellite-edge", "satellite-edge",
                 get_satellite_edge),
    _world_route("/api/worlds/{world_id}/map-symbols", "map-symbols", get_map_symbols),
    _world_route("/api/worlds/{world_id}/map-names", "map-names", get_map_names),
    _world_route("/api/worlds/{world_id}/cartographer-packs",
                 "cartographer-packs", get_cartographer_packs),
    _world_route("/api/worlds/{world_id}/health", "health", get_health),
    _world_route("/api/worlds/{world_id}/campaigns/snapshot-diff",
                 "campaigns/snapshot-diff", get_campaign_snapshot_diff),
    _world_route('/api/worlds/{world_id}/roll-tables', 'roll-tables', get_roll_tables),
    _world_route('/api/worlds/{world_id}/hex-keys', 'hex-keys', get_hex_keys),
    _world_route('/api/worlds/{world_id}/bestiary', 'bestiary', get_bestiary),
    _world_route('/api/worlds/{world_id}/bestiary/range', 'bestiary/range', get_bestiary_range),
    _world_route("/api/worlds/{world_id}/campaigns/today", "campaigns/today",
                 get_campaign_today),
    _world_route("/api/worlds/{world_id}/campaigns/living", "campaigns/living",
                 get_campaign_living),
    _world_route("/api/worlds/{world_id}/campaigns/heard", "campaigns/heard",
                 get_campaign_heard),
    _world_route("/api/worlds/{world_id}/campaigns/market", "campaigns/market",
                 get_campaign_market),
    _world_route("/api/worlds/{world_id}/campaigns/since", "campaigns/since",
                 get_campaign_since),
    _world_route("/api/worlds/{world_id}/campaigns/session-log", "campaigns/session-log",
                 get_campaign_session_log),
    _world_route("/api/worlds/{world_id}/campaigns/starters", "campaigns/starters",
                 get_campaign_starters),
    _world_route("/api/worlds/{world_id}/campaigns/catchup", "campaigns/catchup",
                 get_campaign_catchup),
    _world_route("/api/worlds/{world_id}/campaigns", "campaigns",
                 get_campaigns),
    _world_route("/api/worlds/{world_id}/hotspots", "hotspots", get_hotspots),
    _world_route("/api/worlds/{world_id}/regional-projects",
                 "regional-projects", get_regional_projects),
    _world_route("/api/worlds/{world_id}/continents", "continents", get_continents),
    _world_route("/api/worlds/{world_id}/continents/{path}",
                 r"continents/(?P<path>[^/]+)", get_continent),
    _world_route("/api/worlds/{world_id}/continent-blocky-shores", "continent-blocky-shores",
                 get_blocky_shores),
    _world_route("/api/worlds/{world_id}/continent-slope-curve", "continent-slope-curve",
                 get_continent_slope_curve),
    _world_route("/api/worlds/{world_id}/world-slope-curve", "world-slope-curve",
                 get_world_slope_curve),
    _world_route("/api/worlds/{world_id}/continent-map", "continent-map", get_continent_map),
    _world_route("/api/worlds/{world_id}/continent-tile", "continent-tile", get_continent_tile),
    _world_route("/api/worlds/{world_id}/continent-cell", "continent-cell", get_continent_cell),
    _world_route("/api/worlds/{world_id}/continent-heightmap", "continent-heightmap",
                 get_continent_heightmap),
    _world_route("/api/worlds/{world_id}/continent-terrain3d", "continent-terrain3d",
                 get_continent_terrain3d),
    _world_route("/api/worlds/{world_id}/continent-engine-pack", "continent-engine-pack",
                 get_continent_engine_pack),
    _world_route("/api/worlds/{world_id}/continent-print-tiles", "continent-print-tiles",
                 get_continent_print_tiles),
    _world_route("/api/worlds/{world_id}/continent-overlays", "continent-overlays",
                 get_continent_overlays),
    _world_route("/api/worlds/{world_id}/continent-weather", "continent-weather",
                 get_continent_weather),
    _world_route("/api/worlds/{world_id}/continent-atlas", "continent-atlas", get_continent_atlas),
    _world_route("/api/worlds/{world_id}/continent-atlas/plate", "continent-atlas/plate",
                 get_continent_atlas_plate),
    _world_route("/api/worlds/{world_id}/continents/{path}/labels",
                 r"continents/(?P<path>[^/]+)/labels", get_continent_labels),
    _world_route("/api/worlds/{world_id}/continents/{path}/features",
                 r"continents/(?P<path>[^/]+)/features", get_continent_features),
    _world_route("/api/worlds/{world_id}/continents/{path}/feature",
                 r"continents/(?P<path>[^/]+)/feature", get_continent_feature),
    _world_route("/api/worlds/{world_id}/continents/{path}/focus",
                 r"continents/(?P<path>[^/]+)/focus", get_continent_focus),
    _world_route("/api/worlds/{world_id}/large-map/plan", "large-map/plan", get_large_map_plan),
    _world_route("/api/worlds/{world_id}/large-map/download", "large-map/download",
                 get_large_map_download),
    _world_route("/api/worlds/{world_id}/large-map/latest", "large-map/latest",
                 get_large_map_latest),
    _world_route("/api/worlds/{world_id}/large-map/poster", "large-map/poster",
                 get_large_map_poster),
    _world_route("/api/worlds/{world_id}/large-map/sheet", "large-map/sheet",
                 get_large_map_sheet),
    _world_route("/api/worlds/{world_id}/large-map/oblique", "large-map/oblique",
                 get_large_map_oblique),
    _world_route("/api/worlds/{world_id}/seasonal-plates/plan", "seasonal-plates/plan",
                 get_seasonal_plates_plan),
    _world_route("/api/worlds/{world_id}/seasonal-plates/download", "seasonal-plates/download",
                 get_seasonal_plates_download),
    _world_route("/api/worlds/{world_id}/web-exports/download", "web-exports/download", get_web_export),
    _world_route("/api/worlds/{world_id}/region-maps", "region-maps", get_region_maps),
    _world_route("/api/worlds/{world_id}/region-maps/{path}",
                 r"region-maps/(?P<path>[^/]+)", get_region_map),
    # A region map's peoples (R4): its places, roads, labels and cards.
    _world_route("/api/worlds/{world_id}/region-maps/{path}/places",
                 r"region-maps/(?P<path>[^/]+)/places", get_region_places),
    _world_route("/api/worlds/{world_id}/region-maps/{path}/roads",
                 r"region-maps/(?P<path>[^/]+)/roads", get_region_roads),
    _world_route("/api/worlds/{world_id}/region-maps/{path}/labels",
                 r"region-maps/(?P<path>[^/]+)/labels", get_region_labels),
    _world_route("/api/worlds/{world_id}/region-maps/{path}/features",
                 r"region-maps/(?P<path>[^/]+)/features", get_region_features),
    _world_route("/api/worlds/{world_id}/region-maps/{path}/feature",
                 r"region-maps/(?P<path>[^/]+)/feature", get_region_feature),
    _world_route("/api/worlds/{world_id}/region-maps/{path}/focus",
                 r"region-maps/(?P<path>[^/]+)/focus", get_region_focus),
    # A region's atlas plates (R5).
    _world_route("/api/worlds/{world_id}/region-atlas", "region-atlas", get_region_atlas),
    _world_route("/api/worlds/{world_id}/region-atlas/plate", "region-atlas/plate",
                 get_region_atlas_plate),
    # Closer looks at an atlas plate, drawn as the Atlas viewer zooms in.
    _world_route("/api/worlds/{world_id}/plate-zoom", "plate-zoom", get_plate_zoom),
    _world_route("/api/worlds/{world_id}/plate-zoom/block", "plate-zoom/block",
                 get_plate_zoom_block),
    _world_route("/api/worlds/{world_id}/plate-zoom/labels", "plate-zoom/labels",
                 get_plate_zoom_labels),
    _world_route("/api/worlds/{world_id}/region-world", "region-world", get_region_world),
    _world_route("/api/worlds/{world_id}/region-world/picture", "region-world/picture",
                 get_region_world_picture),
    # A two-sided disc's two faces in one picture.
    _world_route("/api/worlds/{world_id}/disc-faces", "disc-faces", get_disc_faces),
    _world_route("/api/worlds/{world_id}/disc-sheet", "disc-sheet", get_disc_sheet),
    # The title screen's sharper picture of a disc, region or flat world.
    _world_route("/api/worlds/{world_id}/title-picture", "title-picture", get_title_picture),
    _world_route("/api/worlds/{world_id}/region-world/sheet", "region-world/sheet",
                 get_region_world_sheet),
    _world_route("/api/worlds/{world_id}/region-world/sheet-info", "region-world/sheet-info",
                 get_region_world_sheet_info),
    _world_route("/api/worlds/{world_id}/region-heightmap", "region-heightmap",
                 get_region_heightmap),
    _world_route("/api/worlds/{world_id}/region-terrain3d", "region-terrain3d",
                 get_region_terrain3d),
    _world_route("/api/worlds/{world_id}/region-engine-pack", "region-engine-pack",
                 get_region_engine_pack),
    _world_route("/api/worlds/{world_id}/region-print-tiles", "region-print-tiles",
                 get_region_print_tiles),
    _world_route("/api/worlds/{world_id}/region-view", "region-view", get_region_view),
    _world_route("/api/worlds/{world_id}/region-tile", "region-tile", get_region_tile),
    _world_route("/api/worlds/{world_id}/region-cell", "region-cell", get_region_cell),
    _world_route("/api/worlds/{world_id}/region-overlays", "region-overlays",
                 get_region_overlays),
    _world_route("/api/worlds/{world_id}/region-weather", "region-weather",
                 get_region_weather),
    _world_route("/api/worlds/{world_id}/historical-map", "historical-map",
                 get_historical_map),
    _world_route("/api/worlds/{world_id}/chronicle-connections", "chronicle-connections",
                 get_chronicle_connections),
    _world_route("/api/worlds/{world_id}/history", "history", get_living_history),
    _world_route("/api/worlds/{world_id}/history/trade", "history/trade", get_trade_preview),
    _world_route("/api/worlds/{world_id}/history/calendar", "history/calendar", get_history_calendar),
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
    _world_route("/api/worlds/{world_id}/river-source-field", "river-source-field",
                 get_river_source_field),
    _world_route("/api/worlds/{world_id}/river-services/navigable", "river-services/navigable",
                 get_river_services_navigable),
    _world_route("/api/worlds/{world_id}/waterworks", "waterworks",
                 get_waterworks),
    _world_route("/api/worlds/{world_id}/vector-edits", "vector-edits",
                 get_vector_edits),
    _world_route("/api/worlds/{world_id}/publication", "publication", get_publication),
    _world_route("/api/worlds/{world_id}/maps", "maps", get_maps),
    _world_route("/api/worlds/{world_id}/dymaxion", "dymaxion", get_dymaxion),
    _world_route("/api/worlds/{world_id}/presentation", "presentation",
                 get_presentation),
    _world_route("/api/worlds/{world_id}/atlas-labels", "atlas-labels",
                 get_atlas_labels),
    _world_route("/api/worlds/{world_id}/atlas-plate-edits", "atlas-plate-edits",
                 get_atlas_plate_edits),
    _world_route("/api/worlds/{world_id}/lore_overrides", "lore_overrides",
                 get_lore_overrides),
    _world_route("/api/worlds/{world_id}/lore_entry_history", "lore_entry_history",
                 get_lore_entry_history),
    _world_route("/api/worlds/{world_id}/names", "names", get_names),
    _world_route("/api/worlds/{world_id}/lexicon", "lexicon", get_lexicon),
    _world_route("/api/worlds/{world_id}/names/by-meaning", "names/by-meaning",
                 get_names_by_meaning),
    _world_route("/api/worlds/{world_id}/travel/places", "travel/places",
                 get_travel_places),
    _world_route("/api/worlds/{world_id}/classification", "classification",
                 get_classification),
    _world_route("/api/worlds/{world_id}/rules", "rules", get_rules),
    _world_route("/api/worlds/{world_id}/wildlife", "wildlife", get_wildlife),
    _world_route("/api/worlds/{world_id}/food-web/cascade", "food-web/cascade", get_food_web_cascade),
    _world_route("/api/worlds/{world_id}/food-web", "food-web", get_food_web),
    _world_route("/api/worlds/{world_id}/foodways/file", "foodways/file", get_foodways_file),
    _world_route("/api/worlds/{world_id}/realm-dashboard/file", "realm-dashboard/file",
                 get_realm_dashboard_file),
    _world_route("/api/worlds/{world_id}/realm-dashboard", "realm-dashboard", get_realm_dashboard),
    _world_route("/api/worlds/{world_id}/erosion-lab/overlay",
                 "erosion-lab/overlay", get_erosion_overlay),
    _world_route("/api/worlds/{world_id}/erosion-lab/settings",
                 "erosion-lab/settings", get_erosion_settings),
    _world_route("/api/worlds/{world_id}/cataclysm", "cataclysm", get_cataclysm),
    _world_route("/api/worlds/{world_id}/cataclysm/frame", "cataclysm/frame",
                 get_cataclysm_frame),
    _world_route("/api/worlds/{world_id}/cataclysm/scene", "cataclysm/scene",
                 get_cataclysm_scene),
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
    _world_route("/api/worlds/{world_id}/planet-whatif",
                 "planet-whatif", get_planet_whatif),
    _world_route("/api/worlds/{world_id}/weather-year",
                 "weather-year", get_weather_year),
    _world_route("/api/worlds/{world_id}/observatory/eclipses", "observatory/eclipses",
                 get_eclipse_calendar),
    _world_route("/api/worlds/{world_id}/observatory/neighbourhood", "observatory/neighbourhood",
                 get_neighbourhood),
    _world_route("/api/worlds/{world_id}/observatory/orrery", "observatory/orrery",
                 get_orrery),
    _world_route("/api/worlds/{world_id}/body-maps/file", "body-maps/file", get_body_map_file),
    _world_route("/api/worlds/{world_id}/body-maps", "body-maps", get_body_maps),
    _world_route("/api/worlds/{world_id}/observatory/constellations/lore",
                 "observatory/constellations/lore", get_constellation_lore),
    _world_route("/api/worlds/{world_id}/observatory/constellations",
                 "observatory/constellations", get_constellations),
    _world_route("/api/worlds/{world_id}/observatory", "observatory", get_observatory),
    _world_route("/api/worlds/{world_id}/impact-history", "impact-history", get_impact_history),
    _world_route("/api/worlds/{world_id}/star-chart", "star-chart", get_star_chart),
    _world_route("/api/worlds/{world_id}/planet-comparison", "planet-comparison",
                 get_planet_comparison),
    _world_route("/api/worlds/{world_id}/climograph/file", "climograph/file", get_climograph_file),
    _world_route("/api/worlds/{world_id}/climograph", "climograph", get_climograph),
    _world_route("/api/worlds/{world_id}/almanac/file", "almanac/file", get_almanac_file),
    _world_route("/api/worlds/{world_id}/almanac", "almanac", get_almanac),
    _world_route("/api/worlds/{world_id}/name-forge/file", "name-forge/file", get_name_forge_file),
    _world_route("/api/worlds/{world_id}/name-forge", "name-forge", get_name_forge),
    _world_route("/api/worlds/{world_id}/town-services/file", "town-services/file", get_town_services_file),
    _world_route("/api/worlds/{world_id}/town-services/inn/file", "town-services/inn/file", get_town_inn_file),
    _world_route("/api/worlds/{world_id}/town-services/inn", "town-services/inn", get_town_inn),
    _world_route("/api/worlds/{world_id}/town-services", "town-services", get_town_services),
    _world_route("/api/worlds/{world_id}/price-list/file", "price-list/file", get_price_list_file),
    _world_route("/api/worlds/{world_id}/price-list", "price-list", get_price_list),
    _world_route("/api/worlds/{world_id}/coinage", "coinage", get_coinage),
    _world_route("/api/worlds/{world_id}/relations-graph/file", "relations-graph/file", get_relations_graph_file),
    _world_route("/api/worlds/{world_id}/family-tree", "family-tree", get_family_chart),
    _world_route("/api/worlds/{world_id}/family-tree/gedcom", "family-tree/gedcom", get_family_gedcom),
    _world_route("/api/worlds/{world_id}/dynasty", "dynasty", get_dynasty),
    _world_route("/api/worlds/{world_id}/tokens", "tokens", get_tokens),
    _world_route("/api/worlds/{world_id}/multitrack-timeline", "multitrack-timeline", get_multitrack_timeline),
    _world_route("/api/worlds/{world_id}/travel/reach/file", "travel/reach/file", get_travel_reach_file),
    _world_route("/api/worlds/{world_id}/travel/reach", "travel/reach", get_travel_reach),
    _world_route("/api/worlds/{world_id}/travel/news", "travel/news", get_travel_news),
    _world_route("/api/worlds/{world_id}/travel/contagion/places", "travel/contagion/places",
                 get_travel_contagion_places),
    _world_route("/api/worlds/{world_id}/travel/contagion/file", "travel/contagion/file",
                 get_travel_contagion_file),
    _world_route("/api/worlds/{world_id}/travel/contagion", "travel/contagion", get_travel_contagion),
    _world_route("/api/worlds/{world_id}/travel/distances/file", "travel/distances/file",
                 get_travel_distances_file),
    _world_route("/api/worlds/{world_id}/travel/distances", "travel/distances", get_travel_distances),
    _world_route("/api/worlds/{world_id}/travel/pointcrawl/file", "travel/pointcrawl/file",
                 get_travel_pointcrawl_file),
    _world_route("/api/worlds/{world_id}/travel/pointcrawl", "travel/pointcrawl", get_travel_pointcrawl),
    _world_route("/api/worlds/{world_id}/trade-flows/file", "trade-flows/file", get_trade_flows_file),
    _world_route("/api/worlds/{world_id}/trade-flows", "trade-flows", get_trade_flows),
    _world_route("/api/worlds/{world_id}/arms/more/file", "arms/more/file", get_more_arms_file),
    _world_route("/api/worlds/{world_id}/arms/more", "arms/more", get_more_arms),
    _world_route("/api/worlds/{world_id}/book-map", "book-map", get_book_map),
    _world_route("/api/worlds/{world_id}/treasure-map", "treasure-map", get_treasure_map),
    _world_route("/api/worlds/{world_id}/props", "props", get_props),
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
    # The saved seasons beside Earth's (world/earth_seasons.py, TP-6).
    _world_route("/api/worlds/{world_id}/reality-check",
                 "reality-check", get_reality_check),
    _world_route("/api/worlds/{world_id}/feature-selection",
                 "feature-selection", get_feature_selection),
    _world_route("/api/worlds/{world_id}/gazetteer/entry", "gazetteer/entry",
                 get_gazetteer_entry),
    _world_route("/api/worlds/{world_id}/gazetteer/cards", "gazetteer/cards",
                 get_gazetteer_cards),
    _world_route("/api/worlds/{world_id}/gazetteer", "gazetteer", get_gazetteer),
    _world_route("/api/worlds/{world_id}/tags", "tags", get_tags),
    # The command palette's search of the whole open world (world/omni_search.py).
    _world_route("/api/worlds/{world_id}/omni-search", "omni-search", get_omni_search),
    # A tongue's script sheet and the tree of tongues (world/tongue_script.py).
    _world_route("/api/worlds/{world_id}/tongues/figure", "tongues/figure", get_tongue_figure),
    # An English line said in a tongue, and written in its script.
    _world_route("/api/worlds/{world_id}/tongues/say", "tongues/say", get_tongue_say),
    # A name or a line planned as sounds, for the speaker buttons (web/tongue-voice.js).
    _world_route("/api/worlds/{world_id}/tongues/voice", "tongues/voice", get_tongue_voice),
    # A tongue's script and grammar studio, and its script as a font.
    _world_route("/api/worlds/{world_id}/culture-tree", "culture-tree", get_culture_tree),
    _world_route("/api/worlds/{world_id}/tongues/studio", "tongues/studio", get_tongue_studio),
    _world_route("/api/worlds/{world_id}/tongues/font", "tongues/font", get_tongue_font),
    _world_route("/api/worlds/{world_id}/manuscript/chapter",
                 "manuscript/chapter", get_manuscript_chapter),
    _world_route("/api/worlds/{world_id}/manuscript/history",
                 "manuscript/history", get_manuscript_history),
    _world_route("/api/worlds/{world_id}/manuscript/search",
                 "manuscript/search", get_manuscript_search),
    _world_route("/api/worlds/{world_id}/manuscript/lifelines",
                 "manuscript/lifelines", get_manuscript_lifelines),
    _world_route("/api/worlds/{world_id}/manuscript/links",
                 "manuscript/links", get_manuscript_links),
    _world_route("/api/worlds/{world_id}/manuscript/figures",
                 "manuscript/figures", get_manuscript_figures),
    _world_route("/api/worlds/{world_id}/manuscript/continuity",
                 "manuscript/continuity", get_manuscript_continuity),
    _world_route("/api/worlds/{world_id}/manuscript/cover-spec",
                 "manuscript/cover-spec", get_manuscript_cover_spec),
    _world_route("/api/worlds/{world_id}/series/resolve",
                 "series/resolve", get_series_crosslink),
    _world_route("/api/worlds/{world_id}/manuscript/scene-context",
                 "manuscript/scene-context", get_manuscript_scene_context),
    _world_route("/api/worlds/{world_id}/manuscript/scene-start",
                 "manuscript/scene-start", get_manuscript_scene_start),
    _world_route("/api/worlds/{world_id}/manuscript/scene-map",
                 "manuscript/scene-map", get_manuscript_scene_map),
    _world_route("/api/worlds/{world_id}/manuscript/book-paths/figure", "manuscript/book-paths/figure",
                 get_manuscript_book_paths_figure),
    _world_route("/api/worlds/{world_id}/manuscript/book-paths", "manuscript/book-paths",
                 get_manuscript_book_paths),
    _world_route("/api/worlds/{world_id}/manuscript/chapter-figure",
                 "manuscript/chapter-figure", get_manuscript_chapter_figure),
    _world_route("/api/worlds/{world_id}/manuscript/text",
                 "manuscript/text", get_manuscript_text),
    _world_route("/api/worlds/{world_id}/manuscript/glossary",
                 "manuscript/glossary", get_manuscript_glossary),
    _world_route("/api/worlds/{world_id}/manuscript/export",
                 "manuscript/export", get_manuscript_export),
    _world_route("/api/worlds/{world_id}/manuscript/ebook-check",
                 "manuscript/ebook-check", get_manuscript_ebook_check),
    _world_route("/api/worlds/{world_id}/manuscript", "manuscript",
                 get_manuscript),
    _world_route("/api/worlds/{world_id}/file/{path}",
                 r"file/(?P<path>.*)", get_world_file),
    _world_route("/api/worlds/{world_id}/annotations", "annotations", get_annotations),
    _world_route("/api/worlds/{world_id}/plates", "plates", get_plates),
    _world_route("/api/worlds/{world_id}/plate-poster", "plate-poster", get_plate_poster),
    _world_route("/api/worlds/{world_id}/map-thumbnail", "map-thumbnail", get_map_thumbnail),
    _world_route("/api/worlds/{world_id}/empire-overview", "empire-overview", get_empire_overview),
    _world_route("/api/worlds/{world_id}/empire-region", "empire-region", get_empire_region),
    _world_route("/api/worlds/{world_id}/empire-lore", "empire-lore", get_empire_lore),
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
