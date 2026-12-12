"""Cache-aware rendering of saved-world dynamic scientific maps."""

from __future__ import annotations

from io import BytesIO
import os
from typing import Iterable

from PIL import Image
import numpy as np
from . import planet_palette

from .frames import GlobalFrame
from .sphere import Grid
from .upsample import upsample_water, validate_scale, validate_view_variant
from world.dynamic_map_controls import (
    _HAZARD_CATEGORY_VIEWS, dynamic_map_spec, seasonal_source_issue,
)
from world.dynamic_map_fields import _resampled_fields
from world.dynamic_map_paint import (
    CHANNEL_CLASS_VIEWS,
    _draw_domestication_cradles,
    _draw_groundwater_labels,
    _draw_maritime_ports,
    _draw_natural_region_labels,
    _draw_river_reaches,
    _neutral_geography,
    _paint_categories,
    _paint_coast,
    _paint_domestication,
    _paint_graticule,
    _paint_groundwater,
    _paint_lakes,
    _paint_languages,
    _paint_natural_regions,
    _paint_precipitation,
    _paint_resources,
    _paint_rivers,
    _paint_scalar,
    _region_label_font,
    channel_class_colours,
)
from world.dynamic_map_types import DYNAMIC_VIEW_IDS, _VIEW_ARRAY, _FieldBundle


def _traced_lakes(data, render_data, scale: int, land: np.ndarray):
    """The lakes a dynamic map paints: at 2x and beyond traced from their
    water's level as the relief sheets' are (``upsample.upsample_water``),
    not each cell's square."""
    if scale <= 1 or "lake" not in data.files or "lake" not in render_data.files:
        return render_data

    def field(name):
        return np.asarray(data[name]) if name in data.files else None
    lake = np.asarray(data["lake"], dtype=bool)
    if not lake.any():
        return render_data
    pan = field("salt_pan")
    traced, _pan, _water = upsample_water(
        np.asarray(data["elevation"], dtype=float), lake,
        np.zeros(lake.shape, dtype=bool) if pan is None else pan.astype(bool),
        field("lake_depth_m"), land, scale, lake_id=field("lake_id"))
    return _FieldBundle({"lake": traced})


def _mask_flat_sheet(image, inside):
    from .flat_world import VOID_RGB
    outside = Image.fromarray(~np.asarray(inside, dtype=bool))
    image.paste(VOID_RGB, mask=outside.resize(image.size, Image.Resampling.NEAREST))


def _render(data_path: str, view_id: str, variant_key: str,
            origin_key: str, season_key: str, direction_key: str,
            sea_level_delta_key: str, species_key: str, compare_species_key: str,
            selected_keys: tuple[str, ...],
            river_enabled: bool, lake_enabled: bool,
            graticule_enabled: bool, label_enabled: bool,
            spread_enabled: bool, wild_crops_enabled: bool,
            cradles_enabled: bool, arid_support_enabled: bool,
            scale: int, tracks_enabled: bool = False,
            active_only: bool = False, marine_sediments: bool = False,
            land_deposits: bool = False, ice_cover: bool = False, palette_key: str = 'default', land_fill_key: str = '50', *,
            map_style: str = "natural", shallows: str = "glow",
            palette_id: str = planet_palette.EARTH) -> bytes:
    world_dir = os.path.dirname(data_path)
    with np.load(data_path, allow_pickle=False) as data:
        spec = dynamic_map_spec(world_dir, view_id, planet_palette_id=palette_id)
        if not spec:
            raise ValueError(f"{view_id} is unavailable for this saved world")
        # Painted in the look the picture is kept under, even if the author
        # chose another while it was drawing.
        spec["map_style"], spec["shallows"] = map_style, shallows
        categories = spec["categories"]
        valid = {row["key"] for row in categories}
        selected = set(selected_keys)
        unknown = selected - valid
        if unknown:
            raise ValueError("unknown map classes: " + ", ".join(sorted(unknown)))

        render_data = _resampled_fields(
            data, view_id, scale, world_dir, variant_key or None,
            origin_key or None, season_key, direction_key,
            sea_level_delta_key, species_key, compare_species_key, planet_palette_id=palette_id)
        elevation = np.asarray(render_data["elevation"], dtype=float)
        land = np.asarray(render_data["land"], dtype=bool)
        if elevation.ndim != 2 or land.shape != elevation.shape:
            raise ValueError("saved map fields do not share a two-dimensional grid")
        from .species_ranges import saved_radius_km
        radius_km = saved_radius_km(world_dir)
        from .planar_grid import sheet_grid, sheet_of
        sheet = sheet_of(world_dir)
        native_shape = (elevation.shape[0] // scale, elevation.shape[1] // scale)
        if sheet:
            grid = sheet_grid(sheet, *elevation.shape)
            east, north = grid.gradient(elevation / 1000.0)
            grid.terrain_slopes = (east, -north)
            frame = GlobalFrame.of(sheet_grid(sheet, *native_shape)) if scale > 1 else GlobalFrame.of(grid)
        else:
            grid = Grid(elevation.shape[1], elevation.shape[0], radius_km)
            frame = GlobalFrame(native_shape[1], native_shape[0], radius_km)
        if view_id == "natural_colour":
            from .natural_colour import paint
            image = Image.fromarray(paint(render_data["natural_colour_rgb"], elevation, land,
                                          radius_km=radius_km, grid=grid), "RGB")
            if sheet and "flat_inside" in data:
                _mask_flat_sheet(image, data["flat_inside"])
            output = BytesIO()
            image.save(output, format="PNG", compress_level=4)
            return output.getvalue()
        if view_id == "underworld":
            # Its own dark style, not a tint over the relief
            # (world/underworld_maps.py).
            from .underworld_maps import paint as paint_underworld
            image = paint_underworld(world_dir, render_data, selected, scale, frame=frame,
                                     labels=label_enabled, tunnels=tracks_enabled,
                                     rivers=river_enabled, graticule=graticule_enabled)
            if sheet and "flat_inside" in data:
                _mask_flat_sheet(image, data["flat_inside"])
            output = BytesIO()
            image.save(output, format="PNG", compress_level=4)
            return output.getvalue()
        rgb, shade = _neutral_geography(grid, elevation, land, spec["map_style"],
                                        spec.get("shallows", "glow"))
        if palette_id != planet_palette.EARTH:
            rgb[~land] = planet_palette.tint(rgb[~land], palette_id, "ocean")
        # A channel class map at 2x and beyond draws its classes along the
        # courses, not as each cell's square of the world's grid.
        class_courses = view_id in CHANNEL_CLASS_VIEWS and scale > 1 and bool(world_dir)
        rgb = paint_view(
            view_id, rgb, shade, render_data, spec, set() if class_courses else selected, land,
            frame=frame,
            world_dir=world_dir, variant_key=variant_key, palette_key=palette_key,
            land_fill_key=land_fill_key, marine_sediments=marine_sediments,
            land_deposits=land_deposits, ice_cover=ice_cover, spread_enabled=spread_enabled,
            wild_crops_enabled=wild_crops_enabled, arid_support_enabled=arid_support_enabled,
            scale=scale)
        if view_id == "biomes" and world_dir:
            # The sea that never thaws is ice here as on the saved biome
            # sheet (world/sea_ice.py); the class filter redraws through here.
            from .sea_ice import wash_frozen_sea
            from .upsample import scaled_frozen_sea
            cover = scaled_frozen_sea(world_dir, scale, land)
            if cover is not None and cover.shape == land.shape:
                rgb = wash_frozen_sea(np.asarray(rgb, dtype=float), cover)
        if view_id in {"natural_regions", "groundwater"}:
            values = np.asarray(render_data[_VIEW_ARRAY[view_id]], dtype=np.int32)

        rgb = _paint_lakes(rgb, _traced_lakes(data, render_data, scale, land), lake_enabled,
                           palette=palette_id)
        rgb = _paint_coast(rgb, grid, land)
        vector_rivers = bool(river_enabled) and scale > 1 and bool(world_dir)
        drawn = None
        if class_courses:
            probe = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB")
            drawn = _draw_river_reaches(probe, world_dir, scale, frame=frame,
                                        colour_of=channel_class_colours(
                                            world_dir, view_id, categories, selected))
            if drawn is None:
                rgb = paint_view(view_id, rgb, shade, render_data, spec, selected, land,
                                 frame=frame, world_dir=world_dir, scale=scale)
        elif vector_rivers:
            probe = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB")
            drawn = _draw_river_reaches(probe, world_dir, scale, frame=frame)
        if drawn is None:
            # Original scale, or a world without a saved reach graph: the
            # historical mask painter.
            rgb = _paint_rivers(
                rgb, grid, render_data, river_enabled, land)
            rgb = _paint_graticule(rgb, graticule_enabled, frame)
            image = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB")
        else:
            image = Image.fromarray(np.clip(_paint_graticule(
                np.asarray(drawn, dtype=float), graticule_enabled, frame),
                0, 255).astype(np.uint8), "RGB")
        if view_id == "natural_regions" and label_enabled:
            _draw_natural_region_labels(
                image, values, selected, world_dir, scale, frame=frame)
        if view_id == "geological_survey" and label_enabled:
            from .geological_survey import draw_unit_labels
            exposed = land.copy()
            if lake_enabled and "lake" in render_data.files:
                exposed &= ~np.asarray(render_data["lake"], dtype=bool)
            draw_unit_labels(image, render_data["bedrock_id"], exposed,
                             categories, selected, scale,
                             _region_label_font(max(10, 9 * scale)))
        if view_id in {"rock_types", "rock_families"} and label_enabled:
            from .geological_survey import draw_unit_labels
            draw_unit_labels(image, render_data[_VIEW_ARRAY[view_id]],
                             np.ones(land.shape, bool), categories, selected, scale,
                             _region_label_font(max(10, 9 * scale)))
        if view_id == "groundwater" and label_enabled:
            _draw_groundwater_labels(
                image, values, selected, world_dir, scale, frame=frame)
        if view_id == "domestication" and cradles_enabled:
            _draw_domestication_cradles(image, world_dir, scale, frame=frame)
        if view_id == "maritime_accessibility":
            _draw_maritime_ports(image, world_dir, origin_key, scale, frame=frame)
        if view_id in _HAZARD_CATEGORY_VIEWS:
            from .hazard_maps import draw_marks
            draw_marks(image, world_dir, view_id, selected, scale, frame=frame)
        if view_id in {"volcanoes", "coastal_landforms", "landmark_sites", "karst"}:
            from .geosite_maps import VIEW_KINDS, draw_sites
            chosen = (selected if view_id != "karst"
                      else set(VIEW_KINDS["karst"]))
            draw_sites(image, world_dir, view_id, chosen, scale,
                       labels=label_enabled or view_id == "karst",
                       tracks=tracks_enabled, active_only=active_only, frame=frame)
        if view_id == "marine_zones":
            # The vent fields and seeps marked as habitats carry their
            # symbol, so a site one cell wide reads at world scale.
            from .geosite_maps import draw_sites
            from .marine import VENT_HABITAT
            keys = {"vent_field": "vents", "cold_seep": "seeps"}
            chosen = {kind for kind in VENT_HABITAT if keys[kind] in selected}
            if chosen:
                draw_sites(image, world_dir, view_id, chosen, scale, labels=False,
                           frame=frame)

        if view_id == "isotherms":
            from .environment_maps import draw_isotherms
            draw_isotherms(image, render_data["isotherm_temperature_c"], scale)
        if view_id == "dune_fields" and "dune_coasts" in render_data.files:
            from .environment_maps import draw_dune_coasts
            draw_dune_coasts(image, render_data["dune_coasts"], scale, selected)
        if view_id == "dune_fields" and "dune_crests" in render_data.files:
            from .environment_maps import draw_dune_crests
            draw_dune_crests(image, render_data["dune_crests"], scale, selected)
        if "atlas_routes" in render_data.files:
            from .atlas_scenarios import draw_routes
            draw_routes(image, render_data["atlas_routes"], scale)
        if sheet and "flat_inside" in data:
            _mask_flat_sheet(image, data["flat_inside"])

    output = BytesIO()
    image.save(output, format="PNG", compress_level=4)
    return output.getvalue()


def paint_view(view_id: str, rgb: np.ndarray, shade: np.ndarray, render_data, spec: dict,
               selected: set, land: np.ndarray, *, frame, world_dir: str | None,
               variant_key: str = "", palette_key: str = "default", land_fill_key: str = "50",
               marine_sediments: bool = False, land_deposits: bool = False,
               ice_cover: bool = False, spread_enabled: bool = False,
               wild_crops_enabled: bool = False, arid_support_enabled: bool = False,
               scale: int = 1) -> np.ndarray:
    """One view's colours over its neutral ground ``rgb`` (lit by ``shade``),
    from fields on ``frame``: the world's own grid, a continent's or a
    region map's (world/continent_catalog.py draws them tile by tile)."""
    categories = spec["categories"]
    if view_id in {"bathymetry", "ocean_crust_age"}:
        # These are ocean-only sheets: no continental hypsometry or
        # shading. Submerged continental crust is blank on the age map.
        rgb[land] = (244, 241, 232)
        if view_id == "ocean_crust_age":
            rgb[~np.isfinite(render_data["ocean_age_myr"])] = (244, 241, 232)

    if view_id=='tectonics':
        from .tectonic_map import paint
        rgb=paint(rgb,render_data,categories,selected,land,float(land_fill_key)/100,frame)
    elif spec.get("mode") in {"scalar", "variants"}:
        value_scale = spec.get("value_scale")
        # A property whose range is the world's own is painted over the
        # range its key prints (dynamic_map_controls._auto_variant_bounds).
        rows = spec.get("variants") or []
        chosen = variant_key or next((row["key"] for row in rows if row.get("default")), "")
        auto = next((row for row in rows if row["key"] == chosen and row.get("auto")), None)
        if auto:
            value_scale = auto
        rgb = _paint_scalar(
            rgb, render_data, view_id, land, variant_key or None, spec["map_style"],
            value_scale=value_scale,palette=palette_key, world_dir=world_dir)
    elif view_id == "resources":
        rgb = _paint_resources(
            rgb, shade, render_data, categories, selected, land)
    elif view_id == "precipitation":
        rgb = _paint_precipitation(
            rgb, render_data, categories, selected, land)
    elif view_id in {"rock_types", "rock_families"}:
        from .lithology import paint
        rgb = paint(shade, render_data, categories, selected,
                    view_id == "rock_families", marine_sediments=marine_sediments,
                    land_deposits=land_deposits, ice_cover=ice_cover, scale=scale,
                    frame=frame)
    elif view_id == "geological_survey":
        from .geological_survey import paint
        rgb = paint(shade, render_data, categories, selected, land, frame)
    elif view_id == "languages":
        rgb = _paint_languages(rgb, shade, render_data, categories,
                               selected, land)
    elif view_id in {"volcanoes", "coastal_landforms", "landmark_sites"}:
        from .geosite_maps import paint_ground
        rgb = paint_ground(
            rgb, np.asarray(render_data[_VIEW_ARRAY[view_id]]),
            categories, selected)
    elif view_id == "domestication":
        rgb = _paint_domestication(
            rgb, shade, render_data, categories, selected, land,
            spread=spread_enabled, wild_crops=wild_crops_enabled, frame=frame)
    elif view_id == "groundwater":
        values = np.asarray(
            render_data[_VIEW_ARRAY[view_id]], dtype=np.int32)
        if values.shape != land.shape:
            raise ValueError(
                "saved aquifer field does not match the world grid")
        rgb = _paint_groundwater(
            rgb, shade, render_data, categories, selected, land,
            world_dir, arid_support=arid_support_enabled, frame=frame)
    elif view_id in _HAZARD_CATEGORY_VIEWS:
        from .hazard_maps import paint as paint_hazard
        values = np.asarray(
            render_data[_VIEW_ARRAY[view_id]], dtype=np.int32)
        rgb = paint_hazard(
            rgb, shade, values, categories, selected, land, view_id)
    elif view_id == "natural_regions":
        values = np.asarray(
            render_data[_VIEW_ARRAY[view_id]], dtype=np.int32)
        if values.shape != land.shape:
            raise ValueError(
                "saved natural-regions field does not match the world grid")
        rgb = _paint_natural_regions(
            rgb, shade, values, categories, selected, land, world_dir, frame=frame)
    else:
        values = np.asarray(
            render_data[_VIEW_ARRAY[view_id]], dtype=np.int32)
        if values.shape != land.shape:
            raise ValueError(f"saved {view_id} field does not match the world grid")
        rgb = _paint_categories(
            rgb, shade, values, categories, selected, land, view_id)
        if view_id == "drainage_basins":
            # The divides between the watersheds shown (world/catchments.py).
            from .catchments import divide_cells
            shown = [int(row["value"]) for row in categories if row["key"] in selected]
            rgb[divide_cells(values, land, basins=shown, frame=frame)] *= 0.58

    return rgb


def render_dynamic_map(world_dir: str, view_id: str,
                       selected_keys: Iterable[str] | None = None,
                       *, rivers: bool | None = None,
                       lakes: bool | None = None,
                       graticule: bool | None = None,
                       labels: bool | None = None,
                       spread: bool | None = None,
                       wild_crops: bool | None = None,
                       cradles: bool | None = None,
                       arid_support: bool | None = None,
                       tracks: bool | None = None,
                       active_only: bool | None = None,
                       marine_sediments: bool | None = None,
                       land_deposits: bool | None = None,
                       ice_cover: bool | None = None,
                       variant: str | None = None,
                       origin: str | None = None,
                       season: str | None = None,
                       direction: str | None = None,
                       sea_level_delta: str | None = None,
                       species: str | None = None,
                       compare_species: str | None = None,
                       palette: str | None = None,
                       land_fill: str | None = None,
                       scale: int = 1) -> bytes:
    """Render one filtered PNG without mutating the saved world."""
    if view_id not in DYNAMIC_VIEW_IDS:
        raise ValueError(f"unsupported dynamic map view: {view_id}")
    scale = validate_scale(scale)
    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        raise FileNotFoundError("This world has no saved dynamic map data")
    spec = dynamic_map_spec(world_dir, view_id)
    if not spec:
        if view_id == "maritime_accessibility" and not seasonal_source_issue(world_dir, view_id):
            from .decision_maps import maritime_ports, reachable_maritime_ports
            if maritime_ports(world_dir) and not reachable_maritime_ports(world_dir):
                raise ValueError("No marine shore is reachable from any saved port")
        from .atlas_scenarios import SCENARIO_VIEWS, no_start_reason
        if view_id in SCENARIO_VIEWS and (reason := no_start_reason(world_dir, view_id)):
            raise ValueError(reason)
        raise ValueError(seasonal_source_issue(world_dir, view_id)
                         or f"{view_id} is unavailable for this saved world")
    variant_key = str(validate_view_variant(view_id, variant) or "")
    supplied_parameters = {
        "origin": origin, "season": season, "direction": direction,
        "sea_level_delta": sea_level_delta, "species": species, "compare_species": compare_species, "palette":palette,'land_fill':land_fill,
    }
    parameter_values = {"origin": "", "season": "annual",
                        "direction": "outbound", "sea_level_delta": "0",
                        "species": "", "compare_species": "none", "palette":"default",'land_fill':'50'}
    for parameter in spec.get("parameters") or []:
        key = str(parameter.get("key") or "")
        options = {
            str(row.get("key")) for row in parameter.get("options") or []
        }
        chosen = supplied_parameters.get(key)
        chosen = str(chosen if chosen not in (None, "")
                     else parameter.get("default") or "")
        if chosen not in options:
            if view_id == "maritime_accessibility" and key == "origin":
                from .decision_maps import maritime_ports
                if any(str(port["id"]) == chosen for port in maritime_ports(world_dir)):
                    raise ValueError("No marine shore is reachable from the selected port")
            raise ValueError(
                f"{key} must be one of " + ", ".join(sorted(options)))
        parameter_values[key] = chosen
    overlay_defaults = {
        row["key"]: row.get("default", True)
        for row in spec.get("overlays", [])
    }
    if rivers is None:
        rivers = bool(overlay_defaults.get("rivers", False))
    if lakes is None:
        lakes = bool(overlay_defaults.get("lakes", False))
    if graticule is None:
        graticule = bool(overlay_defaults.get("graticule", False))
    if labels is None:
        labels = bool(overlay_defaults.get("labels", False))
    if spread is None:
        spread = bool(overlay_defaults.get("spread", False))
    if wild_crops is None:
        wild_crops = bool(overlay_defaults.get("wild_crops", False))
    if cradles is None:
        cradles = bool(overlay_defaults.get("cradles", False))
    if arid_support is None:
        arid_support = bool(overlay_defaults.get("arid_support", False))
    if tracks is None:
        tracks = bool(overlay_defaults.get("tracks", False))
    if active_only is None:
        active_only = bool(overlay_defaults.get("active_only", False))
    if marine_sediments is None:
        marine_sediments = bool(overlay_defaults.get("marine_sediments", False))
    if land_deposits is None:
        land_deposits = bool(overlay_defaults.get("land_deposits", False))
    if ice_cover is None:
        ice_cover = bool(overlay_defaults.get("ice_cover", False))
    if spec.get("mode") in {"scalar", "variants"}:
        # Scalar plates intentionally expose no contextual overlay controls;
        # their 1x dynamic source and cached density redraw must therefore use
        # the same clean field-only presentation.
        rivers = lakes = graticule = labels = False
        spread = wild_crops = cradles = arid_support = tracks = active_only = False
    if selected_keys is None:
        selected_keys = [row["key"] for row in spec["categories"]
                         if row.get("default", True)]
    selected = tuple(sorted({str(value) for value in selected_keys if value}))
    arguments = (
        view_id, variant_key,
        parameter_values["origin"], parameter_values["season"],
        parameter_values["direction"], parameter_values["sea_level_delta"],
        parameter_values["species"], parameter_values["compare_species"], selected,
        bool(rivers), bool(lakes), bool(graticule), bool(labels),
        bool(spread), bool(wild_crops), bool(cradles), bool(arid_support),
        scale, bool(tracks), bool(active_only),
        bool(marine_sediments), bool(land_deposits), bool(ice_cover),parameter_values['palette'],parameter_values['land_fill'])
    # Kept in memory and in the world's render cache (world/render_cache.py),
    # keyed by the files the view is drawn from and the look -- not by when
    # presentation.json was saved, which a projection change also touches.
    from . import render_cache
    map_style, shallows = spec["map_style"], spec.get("shallows", "glow")
    records = render_cache.view_records(world_dir, view_id)
    palette_id = spec.get("planet_palette", planet_palette.EARTH)
    extra = (palette_id,) if palette_id != planet_palette.EARTH else ()
    cache_key = render_cache.key("dynamic", records, map_style, shallows, arguments, *extra)

    # The look is pinned for the draw; a world rebuilt during it is not, so
    # such a picture is handed back but not kept.
    return render_cache.cached(
        world_dir, cache_key,
        lambda: _render(data_path, *arguments, map_style=map_style, shallows=shallows,
                        palette_id=palette_id),
        keep=lambda: render_cache.view_records(world_dir, view_id) == records)
