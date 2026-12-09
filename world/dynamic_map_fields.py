"""Per-view saved-field loading and density resampling."""

from __future__ import annotations

import json
import os

import numpy as np

from .upsample import (
    SCALED_VIEW_REGISTRY,
    classes_on_drawn_side,
    field_resampling_kind,
    traced_land,
    upsample_categorical,
    upsample_scientific,
    validate_scale,
)
from world.dynamic_map_controls import (
    _HAZARD_CATEGORY_VIEWS,
    _fisheries_native,
    _variant_spec,
)
from world.dynamic_map_types import _FieldBundle, _REQUIRED_FIELDS, _VIEW_ARRAY


#: The hydrography maps whose coast at 2x and beyond is traced from the
#: heights, as the relief sheets' is, rather than each cell's square: their
#: rivers are drawn along their courses on that coast.
TRACED_COAST_VIEWS = frozenset({"stream_order", "river_regimes", "drainage"})


def _on_traced_coast(fields: dict, data, scale: int, world_dir: str | None) -> None:
    """``fields`` on the coast the relief sheets draw (``upsample.traced_land``):
    a pixel the coast moved across takes its class or value from the nearest
    cell on its drawn side (``upsample.classes_on_drawn_side``)."""
    from .species_ranges import saved_radius_km
    native_land = np.asarray(data["land"], dtype=bool)
    elevation = np.asarray(data["elevation"], dtype=float)
    drawn = traced_land(elevation, native_land, scale, saved_radius_km(world_dir))
    moved = drawn != upsample_categorical(native_land, scale)
    fields["land"] = drawn
    for name in list(fields):
        if name in {"elevation", "land", "lake", "is_river"} or name not in data.files:
            continue
        nearest = classes_on_drawn_side(np.asarray(data[name]), native_land, drawn, scale)
        if field_resampling_kind(name) == "continuous":
            fields[name] = np.where(moved, nearest.astype(float),
                                    np.asarray(fields[name], dtype=float))
        else:
            fields[name] = nearest


def _resampled_fields(data: np.lib.npyio.NpzFile, view_id: str,
                      scale: int, world_dir: str | None = None,
                      variant_key: str | None = None,
                      origin_key: str | None = None,
                      season_key: str = "annual",
                      direction_key: str = "outbound",
                      sea_level_delta_key: str = "0",
                      species_key: str = "", compare_species_key: str = "none", *,
                      native_ground: tuple[np.ndarray, np.ndarray, np.ndarray] | None = None,
                      planet_palette_id: str = "earth") -> _FieldBundle:
    """Load only fields used by one dynamic drawing under the central rules."""
    scale = validate_scale(scale)
    computed = SCALED_VIEW_REGISTRY[view_id].get("computed")
    wanted = set(_REQUIRED_FIELDS[view_id])
    variant = _variant_spec(view_id, variant_key)
    if variant:
        wanted = {"elevation", "land", str(variant["field"])}
    if computed in {"koppen", "sea_ice", "marine_zones", "fisheries",
                    "vegetation_types", "biodiversity", "uv_exposure",
                    "languages", "faiths", "hazard",
                    "volcanoes", "coastal_landforms", "landmark_sites", "lithology",
                    "underworld"}:
        # Threshold categories are classified once on the native simulation
        # grid, then enlarged with nearest-neighbour semantics. This prevents
        # a high-density redraw from changing the scientific class boundary.
        # The fisheries index is solved there too: it spreads river plumes
        # and measures distance to the coast in native cells.
        wanted = {"elevation", "land"}
    wanted.update({"is_river", "drainage_km2", "lake"})
    if view_id=='tectonics':wanted.update({'boundary_type','plate_velocity_east','plate_velocity_north'} & set(data.files))
    if view_id == "geological_survey":
        wanted.add("boundary_type")
    fields: dict[str, np.ndarray] = {}

    if native_ground is not None and scale == 1:
        elevation, native_land, fields["elevation"] = native_ground
        fields["land"] = native_land
    else:
        elevation = np.asarray(data["elevation"], dtype=float)
        native_land = np.asarray(data["land"], dtype=bool)
        fields["elevation"] = upsample_scientific(elevation, scale)
        fields["land"] = upsample_categorical(native_land, scale)
    if computed == "natural_colour":
        from .natural_colour import native_rgb
        from .species_ranges import saved_radius_km
        rgb = native_rgb(data, season_key, radius_km=saved_radius_km(world_dir),
                         palette=planet_palette_id, world_dir=world_dir)
        # Keep the saved land/water footprint while interpolating colour
        # within each domain. Ocean blue never bleeds onto a land cell.
        fields["natural_colour_rgb"] = np.stack([
            np.where(fields["land"],
                     upsample_scientific(rgb[..., channel], scale, valid=native_land),
                     upsample_scientific(rgb[..., channel], scale, valid=~native_land))
            for channel in range(3)], axis=-1)
        return _FieldBundle(fields)
    scalar = (variant or SCALED_VIEW_REGISTRY[view_id]).get("scalar") or {}
    domain = (native_land if scalar.get("mask_ocean") else
              ~native_land if scalar.get("mask_land") else None)

    def scalar_drawing(values, *, valid=domain):
        return upsample_scientific(values, scale, valid=valid)

    if computed == "lithology":
        from .lithology import effective
        if world_dir is None:
            raise ValueError("Rock maps require a saved world")
        native, _, _ = effective(world_dir, data)
        fields["land"] = upsample_categorical(np.asarray(data["land"], bool), scale)
        for name, values in native.items():
            fields[name] = upsample_categorical(values, scale)
    if computed == "environment":
        from .environment_maps import calculate
        from .species_ranges import saved_radius_km
        native = {name: np.asarray(data[name]) for name in _REQUIRED_FIELDS[view_id]}
        native.update({name: np.asarray(data[name]) for name in
                       SCALED_VIEW_REGISTRY[view_id].get("optional_fields", ()) if name in data.files})
        radius_km = saved_radius_km(world_dir)
        calculated = calculate(view_id, native, world_dir, radius_km,
                               origin=origin_key, season=season_key)
        if "atlas_routes" in calculated:
            fields["atlas_routes"] = calculated["atlas_routes"]
        for strokes in ("dune_crests", "dune_coasts"):
            if strokes in calculated:
                fields[strokes] = calculated[strokes]
        component = str(variant["field"]) if variant else _VIEW_ARRAY[view_id]
        values = np.asarray(calculated[component])
        if variant:
            fields[component] = scalar_drawing(values)
        else:
            fields[component] = upsample_categorical(values, scale)
        return _FieldBundle(fields)

    if computed == "hazard":
        # Solved once on the saved grid, then enlarged: categories
        # nearest-neighbour so a class edge never moves with the density,
        # indices smoothly because they are smooth fields.
        if not world_dir:
            raise ValueError("a saved world path is required for hazard maps")
        from . import hazard_maps
        if view_id in _HAZARD_CATEGORY_VIEWS:
            fields[_VIEW_ARRAY[view_id]] = upsample_categorical(
                hazard_maps.native_classes(world_dir, view_id), scale)
        else:
            component = str(variant["field"])
            native = hazard_maps.native_scalar(
                world_dir, view_id, str(variant["key"]))
            fields[component] = scalar_drawing(native)
        for name in ("lake", "is_river", "drainage_km2"):
            if name in data.files:
                source = np.asarray(data[name])
                kind = field_resampling_kind(name)
                fields[name] = (upsample_scientific(source.astype(float), scale)
                                if kind == "continuous"
                                else upsample_categorical(source, scale)
                                if kind == "categorical"
                                else upsample_categorical(source.astype(bool), scale))
        return _FieldBundle(fields)

    if computed == "sea_level_scenario":
        from .sea_level_scenario import scenario_fields
        if not variant:
            raise ValueError("sea_level_scenario requires a property variant")
        calculated = scenario_fields(elevation, native_land, sea_level_delta_key)
        fields["land"] = upsample_categorical(calculated["scenario_land"], scale)
        component = str(variant["field"])
        values = np.asarray(calculated[component])
        fields[component] = (scalar_drawing(values)
                             if component == "sea_level_relative_elevation_m"
                             else upsample_categorical(values, scale))
        return _FieldBundle(fields)

    if computed == "karst":
        if not world_dir:
            raise ValueError("a saved world path is required for karst")
        if not variant:
            raise ValueError("karst requires a property variant")
        from .geosite_maps import karst_native
        component = str(variant["field"])
        fields[component] = scalar_drawing(karst_native(world_dir)[component], valid=native_land)
        return _FieldBundle(fields)

    if computed == "species_ranges":
        from .species_ranges import (
            is_sea_species, saved_fields, species, suitability_fields, comparison_fields, saved_radius_km)
        if not variant:
            raise ValueError("species_ranges requires a property variant")
        from .biogeography import read_table
        realms = read_table(world_dir)
        component = str(variant["field"])
        if component != "species_suitability":
            if compare_species_key == "none":
                raise ValueError("Choose a second species to compare habitat envelopes")
            calculated = comparison_fields(saved_fields(data), species_key or None,
                                           compare_species_key, radius_km=saved_radius_km(world_dir),
                                           realms=realms, world_dir=world_dir)
        else:
            calculated = suitability_fields(saved_fields(data), species_key or None,
                                            radius_km=saved_radius_km(world_dir),
                                            realms=realms, world_dir=world_dir)
        # A land species is painted on land only and a sea species at sea
        # only, so a coast smoothed by the upsampling tints neither side.
        home = (~native_land if is_sea_species(species(species_key or None, world_dir=world_dir)) else native_land)
        fields[component] = scalar_drawing(calculated[component], valid=home)
        return _FieldBundle(fields)

    if computed in {"biodiversity", "uv_exposure"}:
        if not world_dir:
            raise ValueError(f"a saved world path is required for {view_id}")
        if not variant:
            raise ValueError(f"{view_id} requires a property variant")
        if computed == "biodiversity":
            from .biodiversity import biodiversity_saved_world
            calculated = biodiversity_saved_world(world_dir)
        else:
            from .uv_exposure import uv_saved_world
            calculated = uv_saved_world(world_dir)
        component = str(variant["field"])
        native = np.asarray(calculated[component], dtype=float)
        # Upsample through the finite values only, so a sea-masked reading
        # keeps a clean coast instead of bleeding NaN inland.
        fields[component] = scalar_drawing(native)
        return _FieldBundle(fields)

    if computed in {
            "water_security", "agricultural_calendar",
            "floodplain_exposure", "maritime_accessibility",
            "border_trade", "moisture_provenance", "ridge_systems"}:
        from .decision_maps import calculate_derived_map_fields
        if not variant:
            raise ValueError(f"{view_id} requires a component variant")
        native = {
            name: np.asarray(data[name])
            for name in _REQUIRED_FIELDS[view_id]
        }
        native.update({name:np.asarray(data[name]) for name in
            SCALED_VIEW_REGISTRY[view_id].get("optional_fields",()) if name in data.files})
        component = str(variant["field"])
        radius_km = 6371.0
        if world_dir:
            try:
                with open(os.path.join(world_dir, "world_config.json"),
                          "r", encoding="utf-8") as handle:
                    radius_km = float(
                        (json.load(handle) or {}).get("radius_km") or radius_km)
            except (OSError, TypeError, ValueError):
                pass
        calculated = calculate_derived_map_fields(
            view_id, native, world_dir=world_dir,
            radius_km=radius_km,
            origin_id=origin_key, season=season_key,
            direction=direction_key)
        values = np.asarray(calculated[component],dtype=float)
        # A no-route cell is missing, never an interpolated finite journey.
        # Normalize through known samples, then retain the exact native mask.
        fields[component] = scalar_drawing(values)
        fields["land"] = upsample_categorical(np.asarray(data["land"],bool),scale)
        return _FieldBundle(fields)

    for name in sorted(wanted - {"elevation", "land"}):
        if name not in data.files:
            continue
        source = np.asarray(data[name])
        kind = field_resampling_kind(name)
        if kind == "continuous":
            # These views select classes/winners from numerical inputs. Keep
            # their native decision rather than classify interpolated values.
            fields[name] = (upsample_categorical(source, scale)
                            if view_id in {"precipitation", "resources", "domestication"}
                            else scalar_drawing(source, valid=domain
                                if name == (str(variant["field"]) if variant else
                                            SCALED_VIEW_REGISTRY[view_id].get("primary_field"))
                                else None))
        elif kind == "categorical":
            fields[name] = upsample_categorical(source, scale)
        elif kind == "binary_boundary":
            fields[name] = upsample_categorical(source.astype(bool), scale)
        else:
            raise ValueError(
                f"saved field {name} has no dashboard resampling rule")
    if computed == "seasonal_range":
        # Pair the observations before interpolation. Separately normalized
        # fields can use different neighbours where either month is missing.
        fields["seasonal_range"] = scalar_drawing(
            np.asarray(data["temp_warmest"], dtype=float)
            - np.asarray(data["temp_coldest"], dtype=float))
    elif computed == "koppen":
        if not world_dir:
            raise ValueError("a saved world path is required for Köppen")
        from .koppen import classify_saved_world
        fields["koppen_class"] = upsample_categorical(
            classify_saved_world(world_dir), scale)
    elif computed == "sea_ice":
        if not world_dir:
            raise ValueError("a saved world path is required for sea ice")
        from .sea_ice import classify_saved_world
        fields["sea_ice_class"] = upsample_categorical(
            classify_saved_world(world_dir), scale)
    elif computed == "marine_zones":
        if not world_dir:
            raise ValueError("a saved world path is required for marine zones")
        from .marine import habitats_saved_world
        fields["marine_zone_class"] = upsample_categorical(
            habitats_saved_world(world_dir), scale)
    elif computed == "fisheries":
        fields["marine_productivity"] = scalar_drawing(_fisheries_native(data))
    elif computed == "political_divisions":
        if not world_dir:
            raise ValueError("a saved world path is required for political divisions")
        from .political_maps import regions
        political = regions(world_dir, view_id, native_land)
        if not political:
            raise ValueError("Create these divisions in Political hierarchy before opening this map")
        fields["political_division"] = upsample_categorical(political["grid"], scale)
    elif computed in {"vegetation_types", "faiths", "languages"}:
        if not world_dir:
            raise ValueError(f"a saved world path is required for {view_id}")
        if computed == "vegetation_types":
            from .vegetation_types import classify_saved_world as classify_vegetation
            fields["vegetation_class"] = upsample_categorical(
                classify_vegetation(world_dir), scale)
        elif computed == "faiths":
            from .culture_maps import faith_regions
            regions = faith_regions(world_dir)
            if not regions:
                raise ValueError("this world has no faiths to map")
            fields["faith_region"] = upsample_categorical(regions["grid"], scale)
        else:
            from .culture_maps import language_regions
            regions = language_regions(world_dir)
            if not regions:
                raise ValueError("this world has no languages to map")
            fields["language_family"] = upsample_categorical(
                regions["family_grid"], scale)
            # Each family's share of a cell's speech, for the frontier blend.
            for row, weight in zip(regions["categories"], regions["weights"]):
                fields[f"language_weight_{row['value']}"] = np.clip(
                    upsample_scientific(np.asarray(weight, dtype=float), scale),
                    0.0, 1.0)
    elif computed == "underworld":
        if not world_dir:
            raise ValueError("a saved world path is required for the underworld")
        from .underworld_maps import native_biomes
        fields[_VIEW_ARRAY[view_id]] = upsample_categorical(
            native_biomes(world_dir, native_land.shape), scale)
    elif computed in {"volcanoes", "coastal_landforms", "landmark_sites"}:
        if not world_dir:
            raise ValueError("a saved world path is required for named sites")
        from .geosite_maps import ground_classes
        fields[_VIEW_ARRAY[view_id]] = upsample_categorical(
            ground_classes(world_dir, view_id), scale)
    if view_id in TRACED_COAST_VIEWS and scale > 1:
        _on_traced_coast(fields, data, scale, world_dir)
    return _FieldBundle(fields)
