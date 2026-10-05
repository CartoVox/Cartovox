"""Per-view saved-field loading and density resampling."""

from __future__ import annotations

import json
import os

import numpy as np

from .upsample import (
    SCALED_VIEW_REGISTRY,
    field_resampling_kind,
    upsample_categorical,
    upsample_continuous,
    upsample_mask,
    validate_scale,
)
from world.dynamic_map_controls import (
    _HAZARD_CATEGORY_VIEWS,
    _fisheries_native,
    _variant_spec,
)
from world.dynamic_map_types import _FieldBundle, _REQUIRED_FIELDS, _VIEW_ARRAY


def _resampled_fields(data: np.lib.npyio.NpzFile, view_id: str,
                      scale: int, world_dir: str | None = None,
                      variant_key: str | None = None,
                      origin_key: str | None = None,
                      season_key: str = "annual",
                      direction_key: str = "outbound",
                      sea_level_delta_key: str = "0",
                      species_key: str = "") -> _FieldBundle:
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
                    "volcanoes", "coastal_landforms", "landmark_sites", "lithology"}:
        # Threshold categories are classified once on the native simulation
        # grid, then enlarged with nearest-neighbour semantics. This prevents
        # a high-density redraw from changing the scientific class boundary.
        # The fisheries index is solved there too: it spreads river plumes
        # and measures distance to the coast in native cells.
        wanted = {"elevation", "land"}
    wanted.update({"is_river", "drainage_km2", "lake"})
    if view_id == "geological_survey":
        wanted.add("boundary_type")
    fields: dict[str, np.ndarray] = {}

    elevation = np.asarray(data["elevation"], dtype=float)
    fields["elevation"] = upsample_continuous(elevation, scale)
    fields["land"] = fields["elevation"] > 0.0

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
        native = {name: np.asarray(data[name]) for name in _REQUIRED_FIELDS[view_id]}
        native.update({name: np.asarray(data[name]) for name in
                       SCALED_VIEW_REGISTRY[view_id].get("optional_fields", ()) if name in data.files})
        radius_km = 6371.0
        if world_dir:
            try:
                with open(os.path.join(world_dir, "world_config.json"), encoding="utf-8") as handle:
                    radius_km = float(json.load(handle).get("radius_km", radius_km))
            except (OSError, TypeError, ValueError):
                pass
        calculated = calculate(view_id, native, world_dir, radius_km,
                               origin=origin_key, season=season_key)
        if "atlas_routes" in calculated:
            fields["atlas_routes"] = calculated["atlas_routes"]
        component = str(variant["field"]) if variant else _VIEW_ARRAY[view_id]
        values = np.asarray(calculated[component])
        if variant:
            finite = upsample_categorical(np.isfinite(values).astype(np.uint8), scale) > 0
            weights = upsample_continuous(np.isfinite(values).astype(float), scale)
            smooth = upsample_continuous(np.nan_to_num(values, nan=0.0), scale) / np.maximum(weights, 1e-6)
            fields[component] = np.where(finite, smooth, np.nan)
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
            fields[component] = upsample_continuous(
                np.nan_to_num(np.asarray(native, dtype=float), nan=0.0), scale)
        for name in ("lake", "is_river", "drainage_km2"):
            if name in data.files:
                source = np.asarray(data[name])
                kind = field_resampling_kind(name)
                fields[name] = (upsample_continuous(source.astype(float), scale)
                                if kind == "continuous"
                                else upsample_categorical(source, scale)
                                if kind == "categorical"
                                else upsample_mask(source.astype(bool), scale))
        return _FieldBundle(fields)

    if computed == "sea_level_scenario":
        from .sea_level_scenario import scenario_fields
        if not variant:
            raise ValueError("sea_level_scenario requires a property variant")
        canonical_land = upsample_categorical(
            np.asarray(data["land"], dtype=np.uint8), scale).astype(bool)
        calculated = scenario_fields(
            fields["elevation"], canonical_land, sea_level_delta_key)
        fields["land"] = calculated["scenario_land"]
        component = str(variant["field"])
        fields[component] = np.asarray(calculated[component])
        return _FieldBundle(fields)

    if computed == "karst":
        if not world_dir:
            raise ValueError("a saved world path is required for karst")
        if not variant:
            raise ValueError("karst requires a property variant")
        from .geosite_maps import karst_native
        component = str(variant["field"])
        fields[component] = np.where(fields["land"], upsample_continuous(
            np.asarray(karst_native(world_dir)[component], dtype=float), scale), 0.0)
        return _FieldBundle(fields)

    if computed == "species_ranges":
        from .species_ranges import (
            is_sea_species, saved_fields, species, suitability_fields)
        if not variant:
            raise ValueError("species_ranges requires a property variant")
        component = str(variant["field"])
        calculated = suitability_fields(saved_fields(data), species_key or None)
        # A land species is painted on land only and a sea species at sea
        # only, so a coast smoothed by the upsampling tints neither side.
        home = (~fields["land"] if is_sea_species(species(species_key or None))
                else fields["land"])
        fields[component] = np.where(home, upsample_continuous(
            np.asarray(calculated[component], dtype=float), scale), 0.0)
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
        filled = upsample_continuous(np.nan_to_num(native, nan=0.0), scale)
        finite = upsample_categorical(np.isfinite(native).astype(np.uint8), scale) > 0
        fields[component] = np.where(finite, filled, np.nan)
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
        fields[component] = upsample_continuous(
            np.asarray(calculated[component], dtype=float), scale)
        return _FieldBundle(fields)

    for name in sorted(wanted - {"elevation", "land"}):
        if name not in data.files:
            continue
        source = np.asarray(data[name])
        kind = field_resampling_kind(name)
        if kind == "continuous":
            fields[name] = upsample_continuous(source.astype(float), scale)
        elif kind == "categorical":
            fields[name] = upsample_categorical(source, scale)
        elif kind == "binary_boundary":
            fields[name] = upsample_mask(source.astype(bool), scale)
        else:
            raise ValueError(
                f"saved field {name} has no dashboard resampling rule")
    if computed == "seasonal_range":
        fields["seasonal_range"] = (
            np.asarray(fields["temp_warmest"], dtype=float)
            - np.asarray(fields["temp_coldest"], dtype=float)
        )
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
        native = np.nan_to_num(_fisheries_native(data), nan=0.0)
        fields["marine_productivity"] = upsample_continuous(native, scale)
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
                    upsample_continuous(np.asarray(weight, dtype=float), scale),
                    0.0, 1.0)
    elif computed in {"volcanoes", "coastal_landforms", "landmark_sites"}:
        if not world_dir:
            raise ValueError("a saved world path is required for named sites")
        from .geosite_maps import ground_classes
        fields[_VIEW_ARRAY[view_id]] = upsample_categorical(
            ground_classes(world_dir, view_id), scale)
    return _FieldBundle(fields)
