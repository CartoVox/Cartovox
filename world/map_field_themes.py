"""Native thematic samples for the interactive World map.

The fourth texture carries a colour and a class switch, seasonal ground
and ice, or a two-byte measure with a validity mask. Keep keys, colours,
filters and bounds in Python beside the picture renderer.
"""
import numpy as np
from PIL import ImageColor

from . import map_tile_views as views, planet_palette

LAND_CLASSES = {"soils", "vegetation_types", "bedrock", "koppen", "dryland_landforms",
                "endorheic_basins", "snow_depth", "snow_season"}
CLASSES = LAND_CLASSES | {"biomes", "seafloor", "marine_zones", "tsunami_exposure",
                          "biogeographic_regions"}
VIEWS = CLASSES | views.MEASURE_MAPS | views.FIELD_MAPS


def theme(source, plan):
    """Read one variant once per revision, while holding the tile source lock."""
    view, opts = plan.view, plan.options
    if view == "biomes":
        return {"spec": source.biome_spec}
    return views.native(source, view, opts["variant"], stamp=plan.stamp, season=opts["season"])


def classes(ids, spec, include):
    # Remap sparse class numbers, including unclassified cells. Class votes
    # must not use colours as IDs (two hidden classes still have an edge).
    rows = spec["categories"]
    if len(rows) > 255:
        return None
    table = np.zeros((len(rows)+1, 4), dtype=np.uint8)
    keys = np.array([int(r["value"]) for r in rows] + [np.inf])
    order = np.argsort(keys)
    indices = order[np.searchsorted(keys[order], np.where(np.isfinite(ids), ids, np.inf))]
    indices = np.where(keys[indices] == ids, indices, len(rows))
    for i, row in enumerate(rows):
        if include is None or row["key"] in include:
            table[i] = (*ImageColor.getrgb(row["color"]), 255)
    return indices.astype(np.uint8), list(table[indices].transpose(2, 0, 1))


def measure(source, view, made, options, style, window, info):
    """Interpolate values before colour lookup. Sample the actual legend,
    including author gradients, with the same bounds as the picture."""
    from .dynamic_map_paint import _paint_scalar, PRECIPITATION_BOUNDS_MM
    from .dynamic_map_controls import _variant_spec
    from .upsample import SCALED_VIEW_REGISTRY
    spec = made["spec"]
    variant = options["variant"]
    rain = view == "precipitation"
    if rain:
        name = "precip_annual"
        low, high = 0., float(PRECIPITATION_BOUNDS_MM[-1])
        scalar = {"mask_ocean": True}
    else:
        var = _variant_spec(view, variant or None)
        entry = SCALED_VIEW_REGISTRY[view]
        name = var["field"] if var else entry["primary_field"]
        scalar = (var or entry).get("scalar") or {}
        scale = next((r for r in spec.get("variants", ()) if r["key"] == variant and r.get("auto")),
                     spec.get("value_scale"))
        if not scale:
            return None
        low, high = float(scale["minimum"]), float(scale["maximum"])
        if scalar.get("log"):
            low, high = np.log10(max(low, .001)), np.log10(max(high, .001))
    if high <= low or not np.isfinite([low, high]).all() or name not in made["measures"]:
        return None
    field, where = made["measures"][name]
    values = field[window].astype(float)
    if scalar.get("log"):
        values = np.log10(np.maximum(values, .001))
    packed = np.rint(np.clip((values - low) / (high - low), 0, 1) * 65535).astype(np.uint16)
    valid = where[window] > 0 if isinstance(where, np.ndarray) else np.ones_like(packed, bool)
    if info is not None:
        info["domain"] = (1 if scalar.get("mask_ocean") else -1 if scalar.get("mask_land") else 0)
        if isinstance(where, str):
            info["where"] = 1 if where == "land" else -1
        info["paper"] = view == "bathymetry"
        if rain:
            bounds = PRECIPITATION_BOUNDS_MM / high
            info["rain"] = bounds.tolist()
            table = np.zeros((256, 4), np.uint8)
            for row in spec["categories"]:
                if row["key"] in options["include"]:
                    table[int(row["value"])] = (*ImageColor.getrgb(row["color"]), 255)
        else:
            values = np.linspace(low, high, 256)
            if scalar.get("log"):
                values = 10. ** values
                info["logRange"] = float(high - low)
            land = np.full(256, not scalar.get("mask_land"), bool)
            # Paint over black to get premultiplied colours. A translucent
            # ramp leaves the neutral ground showing through below its key.
            colours = _paint_scalar(np.zeros((256, 3)), {name: values}, view, land,
                                    variant or None, style, scale, options["palette"], source.world_dir)
            alpha = np.ones(256)
            if scalar.get("blend_start") is not None:
                start = float(scalar["blend_start"])
                full = float(scalar.get("blend_full", start + 1))
                alpha = np.clip((np.linspace(low, high, 256) - start) / (full - start), 0, 1)
            table = np.rint(np.column_stack((colours, alpha * 255))).clip(0, 255).astype(np.uint8)
        info["legend"] = table.ravel().tolist()
    return [packed >> 8, packed & 255, valid.astype(np.uint8)*255, np.zeros_like(packed)]


def water(source, palette):
    from . import natural_colour as n
    from .home_fate import DEAD_SEA_RGB, DEAD_WATER_RGB, dead_water
    if dead_water(source.world_dir):
        return [DEAD_SEA_RGB, DEAD_SEA_RGB, DEAD_WATER_RGB, n.ICE_RGB]
    return [planet_palette.tint(rgb, palette, "ocean") for rgb in
            (n.SHALLOW_WATER_RGB, n.DEEP_WATER_RGB, n.WATER_RGB)] + [n.ICE_RGB]
