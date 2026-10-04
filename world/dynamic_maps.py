"""Interactive scientific map layers rendered from a saved numeric world.

The generated PNGs remain durable publication products.  This module provides
the dashboard with a second, deliberately small rendering boundary: users can
isolate categorical classes and turn contextual overlays on and off without
re-running the simulation or altering ``world_data.npz``.
"""

from __future__ import annotations

import colorsys
from functools import lru_cache
from io import BytesIO
import json
import os
import zipfile
from typing import Iterable

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .biomes import BIOMES
from .paths import resource_path
from .render import (
    PRECIPITATION_BOUNDS_MM,
    PRECIPITATION_COLORS,
    PRECIPITATION_OCEAN_COLOR,
    PRECIPITATION_OVER_COLOR,
    hillshade,
)
from .resources import RESOURCES, RESOURCE_INDEX
from .sphere import Grid
from .surface import BEDROCKS, SOILS
from .upsample import (
    SCALED_VIEW_REGISTRY,
    field_resampling_kind,
    scaled_view_required_fields,
    scaled_view_required_files,
    upsample_categorical,
    upsample_continuous,
    upsample_mask,
    validate_scale,
    validate_view_variant,
)


DYNAMIC_MAP_SCHEMA_VERSION = 8
DYNAMIC_VIEW_IDS = frozenset(
    view_id for view_id, spec in SCALED_VIEW_REGISTRY.items()
    if spec.get("dynamic_filter")
)
_VIEW_ARRAY = {
    view_id: str(spec["primary_field"])
    for view_id, spec in SCALED_VIEW_REGISTRY.items()
    if spec.get("dynamic_filter") and spec.get("primary_field")
}
_REQUIRED_FIELDS = {
    view_id: set(scaled_view_required_fields(view_id))
    for view_id in DYNAMIC_VIEW_IDS
}
_HAZARD_CATEGORY_VIEWS = frozenset({
    "seismic_hazard", "tsunami_exposure", "snow_depth", "snow_season",
    "monsoon",
})


def _hex(rgb: Iterable[int]) -> str:
    return "#" + "".join(f"{int(value):02x}" for value in rgb)


def _category(key: str, label: str, color, value: int) -> dict:
    return {
        "key": key,
        "label": label,
        "color": _hex(color) if not isinstance(color, str) else color,
        "value": int(value),
        "default": True,
    }


def _realm_color(realm_id: int) -> tuple[int, int, int]:
    """A stable, well-spaced colour for an arbitrary realm number."""
    hue = (0.08 + realm_id * 0.61803398875) % 1.0
    red, green, blue = colorsys.hsv_to_rgb(hue, 0.54, 0.82)
    return tuple(int(round(channel * 255)) for channel in (red, green, blue))


def _read_realm_names(world_dir: str) -> dict:
    try:
        with open(os.path.join(world_dir, "world_summary.json"),
                  encoding="utf-8") as handle:
            summary = json.load(handle)
        names = (summary.get("names") or {}).get("realms") or {}
        return names if isinstance(names, dict) else {}
    except (OSError, TypeError, ValueError):
        return {}


def _read_physiography(world_dir: str) -> dict:
    try:
        with open(os.path.join(world_dir, "physiography.json"),
                  encoding="utf-8") as handle:
            report = json.load(handle)
        return report if isinstance(report, dict) else {}
    except (OSError, TypeError, ValueError):
        return {}


def _read_domestication(world_dir: str) -> dict:
    try:
        with open(os.path.join(world_dir, "domestication.json"),
                  encoding="utf-8") as handle:
            report = json.load(handle)
        return report if isinstance(report, dict) else {}
    except (OSError, TypeError, ValueError):
        return {}


def _read_aquifers(world_dir: str) -> dict:
    try:
        with open(os.path.join(world_dir, "aquifers.json"),
                  encoding="utf-8") as handle:
            report = json.load(handle)
        return report if isinstance(report, dict) else {}
    except (OSError, TypeError, ValueError):
        return {}


_PHYSIOGRAPHY_FORMS = (
    "coastal_plain", "plain", "basin", "plateau", "hills", "mountains")
_PHYSIOGRAPHY_CHARACTERS = ("frozen", "arid", "temperate", "humid")
_PHYSIOGRAPHY_BASE_COLORS = {
    "frozen": (151, 181, 201),
    "arid": (205, 162, 91),
    "temperate": (124, 161, 102),
    "humid": (67, 139, 119),
}
_PHYSIOGRAPHY_FORM_LIGHT = {
    "coastal_plain": 1.13, "plain": 1.04, "basin": 0.90,
    "plateau": 0.97, "hills": 0.82, "mountains": 0.69,
}
_PHYSIOGRAPHY_FORM_LABELS = {
    "coastal_plain": "coast", "plain": "plain", "basin": "basin",
    "plateau": "plateau", "hills": "hills", "mountains": "mountains",
}
_RIVER_CORRIDOR_COLOR = (66, 130, 164)

_FARMING_POTENTIAL_BANDS = (
    ("very_low", "Very low (<5%)", (139, 132, 116)),
    ("low", "Low (5-20%)", (205, 187, 119)),
    ("moderate", "Moderate (20-40%)", (179, 174, 83)),
    ("high", "High (40-60%)", (104, 153, 76)),
    ("very_high", "Very high (60%+)", (42, 110, 73)),
)
_FARMING_POTENTIAL_THRESHOLDS = (0.05, 0.20, 0.40, 0.60)


def _physiography_key(region: dict) -> str:
    if str(region.get("landform") or "") == "river_corridor":
        return "river_corridor"
    character = str(region.get("character") or "temperate")
    landform = str(region.get("landform") or "plain")
    return f"{character}_{landform}"


def _physiography_color(key: str) -> tuple[int, int, int]:
    if key == "river_corridor":
        return _RIVER_CORRIDOR_COLOR
    character, _, landform = key.partition("_")
    base = _PHYSIOGRAPHY_BASE_COLORS.get(
        character, _PHYSIOGRAPHY_BASE_COLORS["temperate"])
    factor = _PHYSIOGRAPHY_FORM_LIGHT.get(landform, 1.0)
    return tuple(int(round(np.clip(channel * factor, 0, 255)))
                 for channel in base)


def _physiography_categories(world_dir: str) -> list[dict]:
    regions = _read_physiography(world_dir).get("regions") or []
    present = {
        _physiography_key(row) for row in regions if isinstance(row, dict)
    }
    ordered = [
        f"{character}_{landform}"
        for character in _PHYSIOGRAPHY_CHARACTERS
        for landform in _PHYSIOGRAPHY_FORMS
        if f"{character}_{landform}" in present
    ]
    if "river_corridor" in present:
        ordered.append("river_corridor")
    rows = []
    for index, key in enumerate(ordered):
        if key == "river_corridor":
            label = "River corridors"
        else:
            character, _, landform = key.partition("_")
            label = f"{character.title()} {_PHYSIOGRAPHY_FORM_LABELS.get(landform, landform)}"
        rows.append(_category(key, label, _physiography_color(key), index))
    return rows


def _domestication_categories() -> list[dict]:
    return [
        _category(key, label, color, index)
        for index, (key, label, color) in enumerate(_FARMING_POTENTIAL_BANDS)
    ]


def _koppen_categories(world_dir: str) -> list[dict]:
    from .koppen import KOPPEN_CLASSES, classify_saved_world
    present = {
        int(value) for value in np.unique(classify_saved_world(world_dir))
        if int(value) >= 0
    }
    return [
        _category(code, f"{code} · {name}", color, index)
        for index, (code, name, color) in enumerate(KOPPEN_CLASSES)
        if index in present
    ]


def _sea_ice_categories(world_dir: str) -> list[dict]:
    from .sea_ice import SEA_ICE_CLASSES, classify_saved_world
    present = {
        int(value) for value in np.unique(classify_saved_world(world_dir))
        if int(value) > 0
    }
    return [
        _category(key, label, color, value)
        for key, label, color, value in SEA_ICE_CLASSES
        if value in present
    ]


_GROUNDWATER_CLASSES = (
    ("renewable", "Renewable aquifers", (46, 170, 160), 1),
    ("fossil", "Fossil aquifers", (221, 151, 63), 2),
    ("unknown", "Recharge status unknown", (132, 145, 151), 3),
)


def _aquifer_status_key(body: dict) -> str:
    if body.get("renewable") is True:
        return "renewable"
    if body.get("renewable") is False:
        return "fossil"
    return "unknown"


def _groundwater_categories(world_dir: str) -> list[dict]:
    statuses = {
        _aquifer_status_key(body)
        for body in (_read_aquifers(world_dir).get("aquifers") or [])
        if isinstance(body, dict)
    }
    return [
        _category(key, label, color, value)
        for key, label, color, value in _GROUNDWATER_CLASSES
        if key in statuses
    ]


def _precipitation_categories() -> list[dict]:
    rows = []
    colors = list(PRECIPITATION_COLORS) + [PRECIPITATION_OVER_COLOR]
    for index, color in enumerate(colors):
        lower = int(PRECIPITATION_BOUNDS_MM[index])
        if index + 1 < len(PRECIPITATION_BOUNDS_MM):
            upper = int(PRECIPITATION_BOUNDS_MM[index + 1]) - 1
            label = f"{lower:,}-{upper:,} mm"
        else:
            label = f"{lower:,}+ mm"
        rows.append(_category(f"band_{index}", label, color, index))
    return rows


def _view_categories(world_dir: str, view_id: str,
                     data: np.lib.npyio.NpzFile) -> list[dict]:
    if SCALED_VIEW_REGISTRY[view_id].get("dynamic_mode") in {
            "scalar", "variants"}:
        return []
    if SCALED_VIEW_REGISTRY[view_id].get("computed") == "environment":
        from .environment_maps import categories
        return categories(view_id, data)
    if view_id in _HAZARD_CATEGORY_VIEWS:
        from .hazard_maps import categories
        return categories(world_dir, view_id)
    if view_id == "soils":
        return [_category(row[0], row[1], row[2], index)
                for index, row in enumerate(SOILS) if row[0] != "water"]
    if view_id == "bedrock":
        return [_category(row[0], row[1], row[2], index)
                for index, row in enumerate(BEDROCKS) if row[0] != "water"]
    if view_id in {"rock_types", "rock_families"}:
        from .lithology import categories
        return categories(view_id == "rock_families")
    if view_id == "geological_survey":
        from .geological_survey import categories
        return categories("boundary_type" in data.files)
    if view_id == "resources":
        return [_category(row[0], row[1], row[2], index)
                for index, row in enumerate(RESOURCES) if row[0] != "none"]
    if view_id == "natural_regions":
        return _physiography_categories(world_dir)
    if view_id == "domestication":
        return _domestication_categories()
    if view_id == "koppen":
        return _koppen_categories(world_dir)
    if view_id == "sea_ice":
        return _sea_ice_categories(world_dir)
    if view_id == "marine_zones":
        from .marine import MARINE_CLASSES, VENT_HABITAT, classify_saved_world
        present = {int(value) for value in np.unique(
            classify_saved_world(world_dir)) if int(value) > 0}
        # The vent and seep habitats come from the geosites, and measuring
        # those takes seconds: listing the catalogue (every world open) must
        # not wait for it. Like the Volcanoes view's kinds they are offered
        # on every world with sea, so the list does not change once the
        # sites are measured; the drawn map and its downloaded key show only
        # the ones there (drawn_spec).
        if present:
            present |= set(VENT_HABITAT.values())
        return [_category(key, label, color, value)
                for key, label, color, value in MARINE_CLASSES
                if value in present]
    if view_id == "groundwater":
        return _groundwater_categories(world_dir)
    if view_id == "vegetation_types":
        from .vegetation_types import VEGETATION_CLASSES, classify_saved_world
        present = {int(value) for value in np.unique(
            classify_saved_world(world_dir)) if int(value) > 0}
        return [_category(key, label, color, value)
                for key, label, color, value in VEGETATION_CLASSES
                if value in present]
    if view_id in {"languages", "faiths"}:
        from .culture_maps import faith_regions, language_regions
        regions = (language_regions(world_dir) if view_id == "languages"
                   else faith_regions(world_dir))
        return [_category(row["key"], row["label"], row["color"], row["value"])
                for row in (regions or {}).get("categories") or []]
    if view_id in {"volcanoes", "coastal_landforms", "landmark_sites"}:
        from .geosite_maps import categories as geosite_categories
        return geosite_categories(world_dir, view_id)
    if view_id == "precipitation":
        return _precipitation_categories()
    if view_id == "biomes":
        return [_category(row[0], row[1], row[2], index)
                for index, row in enumerate(BIOMES)]
    if view_id == "realms":
        realm = np.asarray(data["realm"], dtype=np.int32)
        land = np.asarray(data["land"], dtype=bool)
        names = _read_realm_names(world_dir)
        rows = [_category("wilderness", "Unclaimed wilderness",
                          (112, 120, 105), -1)]
        for realm_id in sorted(int(value) for value in np.unique(realm[land])
                               if int(value) >= 0):
            rows.append(_category(
                f"realm_{realm_id}",
                str(names.get(f"C{realm_id + 1}") or f"Realm {realm_id + 1}"),
                _realm_color(realm_id), realm_id))
        return rows
    if view_id == "river_regimes":
        return [
            _category("perennial", "Perennial channels", (31, 99, 171), 1),
            _category("seasonal", "Seasonal channels", (34, 163, 180), 2),
            _category("ephemeral", "Ephemeral channels", (218, 153, 54), 3),
        ]
    if view_id == "stream_order":
        order = np.asarray(data["stream_order"], dtype=np.int32)
        palette = ((174, 214, 241), (115, 181, 226), (58, 140, 201),
                   (26, 96, 161), (13, 62, 120), (7, 39, 82))
        values = sorted(int(value) for value in np.unique(order) if int(value) > 0)
        return [_category(
            f"order_{value}", f"Strahler order {value}",
            palette[min(value - 1, len(palette) - 1)], value)
            for value in values]
    if view_id == "lake_regimes":
        return [
            _category("open", "Open lake with outlet", (49, 118, 183), 1),
            _category("closed_fresh", "Closed fresh lake", (75, 157, 201), 2),
            _category("closed_saline", "Closed saline lake", (144, 118, 170), 3),
            _category("seasonal_lake", "Seasonal lake", (86, 176, 173), 4),
            _category("seasonal_salt_pan", "Seasonal salt pan", (202, 171, 115), 5),
        ]
    if view_id == "drainage_basins":
        basin = np.asarray(data["drainage_basin_id"], dtype=np.int32)
        land = np.asarray(data["land"], dtype=bool)
        values, counts = np.unique(basin[land & (basin > 0)], return_counts=True)
        ranked = values[np.argsort(-counts, kind="stable")][:32]
        return [_category(
            f"basin_{int(value)}", f"Watershed {int(value)}",
            _realm_color(int(value) + 37), int(value)) for value in ranked]
    raise ValueError(f"unsupported dynamic map view: {view_id}")


def _fisheries_native(data) -> np.ndarray:
    from .marine import productivity_arrays

    def optional(name):
        return np.asarray(data[name]) if name in data.files else None
    return productivity_arrays(
        elevation=data["elevation"], land=data["land"],
        temp_annual=data["temp_annual"], temp_coldest=data["temp_coldest"],
        ice_fraction=data["ice_fraction"], sst_anomaly=optional("sst_anomaly"),
        discharge_mean_m3s=optional("discharge_mean_m3s"),
        is_river=optional("is_river"), current_v=optional("current_v"))


def _scalar_field_values(view_id: str, data) -> np.ndarray | None:
    """The field a continuous plate is painted from, computed ones included."""
    spec = SCALED_VIEW_REGISTRY[view_id]
    if spec.get("computed") == "seasonal_range":
        return (np.asarray(data["temp_warmest"], dtype=float)
                - np.asarray(data["temp_coldest"], dtype=float))
    if spec.get("computed") == "fisheries":
        return _fisheries_native(data)
    field = str(spec.get("primary_field") or "")
    if not field or field not in set(data.files):
        return None
    return np.asarray(data[field], dtype=float)


def _scalar_bounds(values: np.ndarray, scalar: dict) -> tuple[float, float]:
    """The bounds `_paint_scalar` will actually use, in display units.

    Read from the same place the painter reads them, including the percentile
    fallback, so the numbers printed on the scale are the numbers the colours
    were built from rather than a second opinion.
    """
    work = np.asarray(values, dtype=float)
    if scalar.get("log"):
        work = np.log10(np.maximum(work, 1e-3))
    finite = work[np.isfinite(work)]
    vmin = scalar.get("vmin")
    vmax = scalar.get("vmax")
    if vmin is None:
        vmin = float(np.percentile(finite, 1.0)) if finite.size else 0.0
    if vmax is None:
        vmax = float(np.percentile(finite, 99.0)) if finite.size else 1.0
    if not float(vmax) > float(vmin):
        vmax = float(vmin) + 1.0
    if scalar.get("log"):
        return float(10.0 ** vmin), float(10.0 ** vmax)
    return float(vmin), float(vmax)


def _colormap_stops(name: str, count: int = 9) -> list[str]:
    """CSS stops sampled from the very colormap the plate is painted with.

    Hand-written stops would be a second source of truth for the same ramp,
    and the one nobody re-checks after a palette change.
    """
    from matplotlib import colormaps

    ramp = colormaps[name]
    stops = []
    for position in np.linspace(0.0, 1.0, count):
        red, green, blue = ramp(float(position))[:3]
        stops.append("#%02x%02x%02x" % (
            int(round(red * 255)), int(round(green * 255)),
            int(round(blue * 255))))
    return stops


def _scalar_scale(view_id: str, data) -> dict | None:
    """The reading key for a continuous plate.

    A field map without its scale is a picture of a pattern: the reader can
    see that one place is redder than another and cannot say by how much, or
    in what unit, or which end is which. Every static matplotlib sheet in this
    app already carries a colourbar; these redrawn plates carried nothing.
    """
    spec = SCALED_VIEW_REGISTRY[view_id]
    scalar = spec.get("scalar") or {}
    field = str(spec.get("primary_field") or "")

    # Only read the grid when the bounds are not already fixed. Three of the
    # four plates declare vmin and vmax, and a percentile sweep over a million
    # cells on every catalogue build would be paid for nothing.
    if scalar.get("vmin") is not None and scalar.get("vmax") is not None:
        minimum, maximum = _scalar_bounds(np.zeros(1), scalar)
    else:
        try:
            values = _scalar_field_values(view_id, data)
        except (KeyError, ValueError):
            return None
        if values is None:
            return None
        minimum, maximum = _scalar_bounds(values, scalar)
    return {
        "label": str(spec.get("label") or field.replace("_", " ")),
        "unit": str(spec.get("unit") or ""),
        "minimum": minimum,
        "maximum": maximum,
        # A plate painted from its own listed colours shows those colours.
        "gradient": (list(scalar["colors"]) if scalar.get("colors")
                     else _colormap_stops(str(scalar.get("cmap") or "viridis"))),
        # A log ramp's midpoint is not the average of its ends, so the client
        # must not draw an evenly-spaced middle tick and call it the mean.
        "log": bool(scalar.get("log")),
    }


def _base_dynamic_map_spec(world_dir: str, view_id: str) -> dict | None:
    """Return the dashboard control contract when a view can be rebuilt."""
    if view_id not in DYNAMIC_VIEW_IDS:
        return None
    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        return None
    if any(not os.path.isfile(os.path.join(world_dir, filename))
           for filename in scaled_view_required_files(view_id)):
        return None
    scenario_source = None
    environment_parameters = None
    try:
        with np.load(data_path, allow_pickle=False) as data:
            if not _REQUIRED_FIELDS[view_id].issubset(data.files):
                return None
            categories = _view_categories(world_dir, view_id, data)
            # A world with no realms (or no faiths in its lore) has nothing
            # to draw on these, and says so by not offering them.
            if view_id in {"languages", "faiths"} and not categories:
                return None
            fields = set(data.files)
            from .atlas_scenarios import SCENARIO_VIEWS, parameters as scenario_parameters
            if view_id in SCENARIO_VIEWS:
                environment_parameters = scenario_parameters(world_dir, view_id, data)
                if environment_parameters is None:
                    return None
            # Built here, while the archive is open: a log plate reads its
            # bounds off the data rather than off the registry.
            scale = (_scalar_scale(view_id, data)
                     if str(SCALED_VIEW_REGISTRY[view_id].get("dynamic_mode")
                            or "") == "scalar" else None)
            if view_id == "sea_level_scenario":
                scenario_source = (
                    np.asarray(data["elevation"], dtype=float).copy(),
                    np.asarray(data["land"], dtype=bool).copy(),
                )
    # A catalogue request can arrive while a newly generated numeric archive
    # is still being atomically promoted, or it can encounter a damaged legacy
    # archive.  Dynamic controls are optional metadata; neither condition may
    # take the durable PNG catalogue down with it.
    except (EOFError, OSError, KeyError, TypeError, ValueError,
            zipfile.BadZipFile):
        return None

    mode = str(
        SCALED_VIEW_REGISTRY[view_id].get("dynamic_mode") or "categories")
    overlays = []
    if mode in {"scalar", "variants"}:
        result = {
            "schema_version": DYNAMIC_MAP_SCHEMA_VERSION,
            "mode": mode,
            "categories": [],
            "overlays": [],
            "optional_source_fields": [name for name in SCALED_VIEW_REGISTRY[view_id].get("optional_fields", ()) if name in fields],
        }
        # The overlay list stays empty for both modes: a clean field plate is
        # a deliberate choice here, and the 1x source and the cached density
        # redraw have to agree about it. Only the reading key is added.
        #
        # `value_scale`, not `scale`: everywhere else in this app a scale is a
        # resolution -- scale=1, scale=2, "Drawing 2x view" -- and a second
        # meaning on a sibling object is a trap rather than a shorthand.
        if mode == "scalar" and scale:
            result["value_scale"] = scale
        if mode == "variants":
            rows = SCALED_VIEW_REGISTRY[view_id].get("variants") or ()
            result["variants"] = [
                {
                    "key": str(row["key"]),
                    "label": str(row["label"]),
                    "unit": str(row.get("unit") or ""),
                    "minimum": float((row.get("scalar") or {}).get(
                        "vmin", 0.0)),
                    "maximum": float((row.get("scalar") or {}).get(
                        "vmax", 1.0)),
                    "gradient": list(row.get("gradient") or ()),
                    "default": index == 0,
                    **({"description": str(row["description"])}
                       if row.get("description") else {}),
                }
                for index, row in enumerate(rows)
            ]
            from .decision_maps import derived_map_recipe
            recipe = derived_map_recipe(view_id)
            if recipe:
                result["derived_recipe"] = recipe
            if view_id == "maritime_accessibility":
                from .decision_maps import maritime_ports
                from .travel import SEASONS
                ports = maritime_ports(world_dir)
                if not ports:
                    return None
                result["parameters"] = [
                    {
                        "key": "origin", "label": "Port",
                        "default": str(ports[0]["id"]),
                        "options": [
                            {
                                "key": str(port["id"]),
                                "label": f"{port['name']} · {port['tier']}",
                            }
                            for port in ports
                        ],
                    },
                    {
                        "key": "season", "label": "Season",
                        "default": "annual",
                        "options": [
                            {"key": key, "label": label}
                            for key, label in SEASONS.items()
                        ],
                    },
                    {
                        "key": "direction", "label": "Passage",
                        "default": "outbound",
                        "options": [
                            {"key": "outbound", "label": "Outbound from port"},
                            {"key": "inbound", "label": "Inbound to port"},
                        ],
                    },
                ]
            elif view_id == "species_ranges":
                from .species_ranges import species_parameter
                parameter = species_parameter(world_dir)
                if not parameter:
                    return None
                result["parameters"] = [parameter]
            elif view_id == "sea_level_scenario":
                from .sea_level_scenario import scenario_parameter
                radius_km = 6371.0
                try:
                    with open(os.path.join(world_dir, "world_config.json"),
                              "r", encoding="utf-8") as handle:
                        radius_km = float(
                            (json.load(handle) or {}).get("radius_km")
                            or radius_km)
                except (OSError, TypeError, ValueError):
                    pass
                parameter = scenario_parameter(
                    scenario_source[0], scenario_source[1],
                    radius_km=radius_km)
                result["parameters"] = [parameter]
                result["scenario_contract"] = {
                    "canonical_sea_level_delta_m": 0,
                    "canonical_world_changed": False,
                    "revisions_changed": False,
                    "downstream_systems_resimulated": False,
                    "adoption_workflow": (
                        "Use Terrain Sculptor and Apply & re-simulate to make "
                        "a deliberate canonical terrain change."
                    ),
                }
        if environment_parameters is not None:
            result["parameters"] = environment_parameters
            result["scenario_contract"] = {
                "canonical_world_changed": False,
                "revisions_changed": False,
                "dated_history": False,
                "maximum_routing_grid": [240, 120],
            }
        return result
    if view_id == "domestication":
        overlays.extend([
            {
                "key": "spread", "label": "First-origin farming reach",
                "default": True,
            },
            {
                "key": "wild_crops",
                "label": "Four or more wild crop ancestors",
                "default": False,
            },
            {
                "key": "cradles", "label": "Agricultural cradles",
                "default": True,
            },
        ])
    if view_id == "groundwater":
        overlays.extend([
            {
                "key": "arid_support",
                "label": "Arid settlement-supporting bodies",
                "default": True,
            },
            {
                "key": "labels", "label": "Aquifer IDs",
                "default": True,
            },
        ])
    if view_id in {"volcanoes", "coastal_landforms", "landmark_sites"}:
        overlays.append({"key": "labels", "label": "Names", "default": True})
    if view_id == "volcanoes":
        overlays.append({"key": "active_only", "label": "Active only",
                         "default": False})
        from .geosites import _read_json
        summary = _read_json(os.path.join(world_dir, "world_summary.json")) or {}
        if summary.get("mantle_plumes"):
            overlays.append({"key": "tracks", "label": "Hotspot tracks",
                             "default": True})
    if {"is_river", "drainage_km2"}.issubset(fields):
        overlays.append({
            "key": "rivers", "label": "Rivers",
            "default": view_id not in {
                "river_regimes", "stream_order", "domestication", "koppen",
                "sea_ice", "groundwater", "geological_survey", "rock_types", "rock_families",
                "marine_zones", "fisheries", "languages", "faiths",
                "volcanoes", "coastal_landforms", "landmark_sites", *_HAZARD_CATEGORY_VIEWS},
        })
    if "lake" in fields:
        overlays.append({
            "key": "lakes", "label": "Lakes",
            "default": view_id not in {"lake_regimes", "sea_ice", "rock_types", "rock_families"},
        })
    if view_id == "natural_regions":
        overlays.append({
            "key": "labels", "label": "Region names", "default": True,
        })
    if view_id == "geological_survey":
        overlays.append({
            "key": "labels", "label": "Rock unit codes", "default": True,
        })
    if view_id in {"rock_types", "rock_families"}:
        overlays.extend([
            {"key": "labels", "label": "Rock codes", "default": True},
            {"key": "marine_sediments", "label": "Marine sediment · / hatch", "default": True},
            {"key": "land_deposits", "label": "Land deposits · \u005c hatch", "default": True},
            {"key": "ice_cover", "label": "Present ice · white dots", "default": True},
        ])
    overlays.append({"key": "graticule", "label": "30 degree grid", "default": False})
    return {
        "schema_version": DYNAMIC_MAP_SCHEMA_VERSION,
        "mode": mode,
        "categories": categories,
        "overlays": overlays,
        "optional_source_fields": [name for name in SCALED_VIEW_REGISTRY[view_id].get("optional_fields", ()) if name in fields],
    }


def dynamic_map_spec(world_dir: str, view_id: str) -> dict | None:
    """The palette and class controls share the renderer's color grading."""
    spec = _base_dynamic_map_spec(world_dir, view_id)
    if not spec:
        return spec
    from .presentation import load_presentation
    from .map_appearance import grade_hex
    presentation = load_presentation(world_dir)
    style = presentation["map_style"]
    spec["map_style"] = style
    spec["shallows"] = presentation["shallows"]
    if view_id == "geological_survey":
        from .geological_survey import READING_NOTE
        spec["reading_note"] = READING_NOTE
    if view_id in {"rock_types", "rock_families"}:
        from .lithology import READING_NOTE, catalogue
        try:
            saved_geology = catalogue(world_dir)
            spec["authored_regions"] = len(saved_geology['regions'])
            spec["reading_note"] = READING_NOTE + ' ' + saved_geology['source'] + f"; {len(saved_geology['regions'])} authored regions."
        except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
            spec["reading_note"] = READING_NOTE + ' Saved author regions cannot be read: ' + str(exc)
    if view_id == "volcanoes":
        from .geosite_maps import STATE_NOTE
        spec["reading_note"] = STATE_NOTE
    if SCALED_VIEW_REGISTRY[view_id].get("computed") == "environment":
        from .environment_maps import BY_ID
        spec["reading_note"] = BY_ID[view_id]["limitation"]
    if view_id == "landmark_sites":
        spec["reading_note"] = "Grid-scale peaks and candidate waterfalls/oases. River drops span cells; groundwater salinity is unknown."
    for row in spec.get("categories", []):
        row["color"] = grade_hex(row["color"], style)
    for scale in [spec.get("value_scale")] + list(spec.get("variants", [])):
        if scale and scale.get("gradient"):
            scale["gradient"] = [grade_hex(color, style) for color in scale["gradient"]]
    return spec


def drawn_spec(world_dir: str, view_id: str, spec: dict) -> dict:
    """``spec`` with only the classes the drawn map holds, for its key.

    The catalogue offers the Marine zones' vent and seep habitats on every
    world with sea, so listing it never waits for the geosites; once the map
    has been drawn they are measured, and the key names only those there."""
    if view_id in {"rock_types", "rock_families"} and spec.get("categories"):
        from .lithology import effective
        fields, _, _ = effective(world_dir)
        field = "rock_family_id" if view_id == "rock_families" else "lithology_id"
        present = set(map(int, np.unique(fields[field])))
        return {**spec, "categories": [row for row in spec["categories"] if int(row["value"]) in present]}
    if view_id != "marine_zones" or not spec.get("categories"):
        return spec
    from .marine import habitats_saved_world
    present = {int(value) for value in np.unique(habitats_saved_world(world_dir))}
    return {**spec, "categories": [row for row in spec["categories"]
                                   if int(row["value"]) in present]}


def _neutral_geography(grid: Grid, elevation: np.ndarray,
                       land: np.ndarray, map_style="natural",
                       shallows="glow") -> tuple[np.ndarray, np.ndarray]:
    from .map_appearance import ramp, ramp_stops, sea_colour_depth, sea_relief_shading
    sea_stops = ramp_stops(map_style)[1]
    shade = hillshade(grid, elevation, vert_exag=2.8)
    land_color = np.array([151.0, 150.0, 139.0])
    relief = sea_relief_shading(shallows)
    sea_shade = relief * shade + (1.0 - relief) * 0.75
    rgb = np.where(
        land[..., None],
        land_color * (0.68 + 0.42 * shade[..., None]),
        ramp(sea_colour_depth(elevation, shallows), sea_stops)
        * (0.88 + 0.16 * sea_shade[..., None]),
    )
    return rgb, shade


def _paint_categories(rgb: np.ndarray, shade: np.ndarray,
                      values: np.ndarray, categories: list[dict],
                      selected: set[str], land: np.ndarray,
                      view_id: str) -> np.ndarray:
    for row in categories:
        if row["key"] not in selected:
            continue
        mask = values == int(row["value"])
        if view_id in {"soils", "bedrock", "realms", "river_regimes",
                       "stream_order", "lake_regimes", "drainage_basins",
                       "koppen", "vegetation_types", "faiths", "dryland_landforms", "endorheic_basins"}:
            mask &= land
        if view_id == "seafloor":
            mask &= ~land
        color = np.array(ImageColor_getrgb(row["color"]), dtype=float)
        lit = color * (0.76 + 0.31 * shade[..., None])
        rgb = np.where(mask[..., None], lit, rgb)
    return rgb


def _paint_languages(rgb: np.ndarray, shade: np.ndarray, data: "_FieldBundle",
                     categories: list[dict], selected: set[str],
                     land: np.ndarray) -> np.ndarray:
    """Each family in its colour; where a world saved how far its realms grew,
    a frontier's speech blends the families either side of it
    (world/culture_maps.py)."""
    chosen = [row for row in categories if row["key"] in selected]
    if not chosen:
        return rgb
    total = np.zeros(land.shape)
    mixed = np.zeros(land.shape + (3,))
    for row in chosen:
        name = f"language_weight_{int(row['value'])}"
        weight = np.asarray(data[name], dtype=float) if name in data.files \
            else (np.asarray(data["language_family"]) == int(row["value"])).astype(float)
        colour = np.array(ImageColor_getrgb(row["color"]), dtype=float)
        mixed += weight[..., None] * colour
        total += weight
    # A family switched off leaves its ground unpainted rather than handing
    # it to its neighbour.
    family = np.asarray(data["language_family"], dtype=np.int32)
    shown = land & np.isin(family, [int(row["value"]) for row in chosen]) & (total > 1e-3)
    colour = mixed / np.maximum(total, 1e-6)[..., None]
    lit = colour * (0.76 + 0.31 * shade[..., None])
    return np.where(shown[..., None], lit, rgb)


def ImageColor_getrgb(color: str) -> tuple[int, int, int]:
    """Parse our own controlled #rrggbb strings without another PIL import."""
    value = color.lstrip("#")
    if len(value) != 6:
        raise ValueError(f"invalid map colour: {color}")
    return tuple(int(value[index:index + 2], 16) for index in (0, 2, 4))


def _paint_resources(rgb: np.ndarray, shade: np.ndarray,
                     data: np.lib.npyio.NpzFile, categories: list[dict],
                     selected: set[str], land: np.ndarray) -> np.ndarray:
    chosen = [row for row in categories if row["key"] in selected]
    if not chosen:
        return rgb
    potentials = np.stack([
        np.asarray(data[f"resource_{row['key']}"], dtype=np.float32)
        for row in chosen
    ])
    winner = np.argmax(potentials, axis=0)
    strength = np.max(potentials, axis=0)
    visible = land & (strength >= 0.22)
    color_stack = np.asarray([
        ImageColor_getrgb(row["color"]) for row in chosen
    ], dtype=float)
    color = color_stack[winner]
    saturation = np.clip((strength - 0.18) / 0.64, 0.18, 1.0)[..., None]
    neutral = rgb.copy()
    colored = neutral * (1.0 - saturation) + color * saturation
    colored *= (0.82 + 0.24 * shade[..., None])
    return np.where(visible[..., None], colored, rgb)


def _paint_precipitation(rgb: np.ndarray, data: np.lib.npyio.NpzFile,
                         categories: list[dict], selected: set[str],
                         land: np.ndarray) -> np.ndarray:
    rainfall = np.asarray(data["precip_annual"], dtype=float)
    band = np.digitize(rainfall, PRECIPITATION_BOUNDS_MM[1:], right=False)
    for row in categories:
        if row["key"] not in selected:
            continue
        mask = land & (band == int(row["value"]))
        rgb[mask] = np.asarray(ImageColor_getrgb(row["color"]), dtype=float)
    rgb[~land] = np.asarray(ImageColor_getrgb(PRECIPITATION_OCEAN_COLOR),
                            dtype=float)
    return rgb


def _inner_boundary(mask: np.ndarray) -> np.ndarray:
    """Cells inside a mask that touch its edge; longitude wraps."""
    mask = np.asarray(mask, dtype=bool)
    boundary = mask & ~np.roll(mask, 1, axis=1)
    boundary |= mask & ~np.roll(mask, -1, axis=1)
    boundary[1:] |= mask[1:] & ~mask[:-1]
    boundary[:-1] |= mask[:-1] & ~mask[1:]
    boundary[0] |= mask[0]
    boundary[-1] |= mask[-1]
    return boundary


def _paint_domestication(rgb: np.ndarray, shade: np.ndarray,
                         data: _FieldBundle, categories: list[dict],
                         selected: set[str], land: np.ndarray,
                         *, spread: bool, wild_crops: bool) -> np.ndarray:
    """Draw package strength first, then evidence about origins and reach."""
    potential = np.asarray(data["farming_potential"], dtype=float)
    band = np.digitize(
        potential, _FARMING_POTENTIAL_THRESHOLDS, right=False)
    for row in categories:
        if row["key"] not in selected:
            continue
        mask = land & (band == int(row["value"]))
        color = np.asarray(ImageColor_getrgb(row["color"]), dtype=float)
        lit = color * (0.75 + 0.33 * shade[..., None])
        rgb = np.where(mask[..., None], lit, rgb)

    if spread:
        origin = np.asarray(data["farming_origin"], dtype=np.int32)
        for origin_id in sorted(
                int(value) for value in np.unique(origin) if int(value) >= 0):
            mask = land & (origin == origin_id)
            color = np.asarray(_realm_color(origin_id + 71), dtype=float)
            rgb[mask] = rgb[mask] * 0.78 + color * 0.22
            rgb[_inner_boundary(mask)] *= 0.62

    if wild_crops:
        crop_count = np.asarray(data["wild_crop_count"], dtype=np.int32)
        outline = _inner_boundary(land & (crop_count >= 4))
        rgb[outline] = (
            rgb[outline] * 0.25 + np.asarray((245, 209, 96)) * 0.75)
    return rgb


def _paint_groundwater(rgb: np.ndarray, shade: np.ndarray,
                       data: _FieldBundle, categories: list[dict],
                       selected: set[str], land: np.ndarray,
                       world_dir: str, *, arid_support: bool) -> np.ndarray:
    """Draw aquifer bodies while preserving depth and thickness evidence."""
    aquifer_ids = np.asarray(data["aquifer_id"], dtype=np.int32)
    depth = np.maximum(
        np.asarray(data["depth_to_water_m"], dtype=float), 0.0)
    thickness = np.maximum(
        np.asarray(data["aquifer_thickness_m"], dtype=float), 0.0)
    bodies = _read_aquifers(world_dir).get("aquifers") or []
    colors = {
        row["key"]: np.asarray(ImageColor_getrgb(row["color"]), dtype=float)
        for row in categories if row["key"] in selected
    }
    outlined = np.zeros(land.shape, dtype=bool)
    bulk = np.clip(thickness / 600.0, 0.0, 1.0)
    accessibility = np.exp(-depth / 240.0)
    alpha = 0.30 + 0.58 * bulk
    light = 0.62 + 0.23 * shade + 0.18 * accessibility

    for index, body in enumerate(bodies):
        if not isinstance(body, dict):
            continue
        status = _aquifer_status_key(body)
        color = colors.get(status)
        if color is None:
            continue
        mask = land & (aquifer_ids == index)
        if not mask.any():
            continue

        # Saturated thickness controls how strongly the body reads, while a
        # shallow water table is brighter than an equally thick deep body.
        local_alpha = alpha[mask, None]
        painted = np.clip(color * light[mask, None], 0.0, 255.0)
        rgb[mask] = rgb[mask] * (1.0 - local_alpha) \
            + painted * local_alpha
        rgb[_inner_boundary(mask)] *= 0.58
        if arid_support and body.get("supports_arid_settlement"):
            outlined |= _inner_boundary(mask)

    if outlined.any():
        accent = np.asarray((191, 91, 205), dtype=float)
        rgb[outlined] = rgb[outlined] * 0.18 + accent * 0.82
    return rgb


def _draw_domestication_cradles(image: Image.Image, world_dir: str,
                                 scale: int) -> None:
    centres = _read_domestication(world_dir).get("centres") or []
    if not centres:
        return
    draw = ImageDraw.Draw(image)
    width, height = image.size
    radius = max(6, 6 * scale)
    font = _region_label_font(max(9, 9 * scale))
    for index, centre in enumerate(centres):
        if not isinstance(centre, dict):
            continue
        try:
            x = int(round((float(centre["column"]) + 0.5) * scale)) % width
            y = int(round((float(centre["row"]) + 0.5) * scale))
        except (KeyError, TypeError, ValueError):
            continue
        y = min(height - 1, max(0, y))
        fill = _realm_color(index + 71)
        for shift in (-width, 0, width):
            cx = x + shift
            if cx + radius < 0 or cx - radius >= width:
                continue
            draw.ellipse(
                (cx - radius, y - radius, cx + radius, y + radius),
                fill=fill, outline=(249, 235, 185), width=max(2, scale),
            )
            label = str(index + 1)
            box = draw.textbbox((0, 0), label, font=font)
            draw.text(
                (cx - (box[2] - box[0]) / 2,
                 y - (box[3] - box[1]) / 2 - box[1]),
                label, font=font, fill=(30, 28, 24),
            )


def _paint_natural_regions(rgb: np.ndarray, shade: np.ndarray,
                           region_ids: np.ndarray, categories: list[dict],
                           selected: set[str], land: np.ndarray,
                           world_dir: str) -> np.ndarray:
    """Colour named regions by their landform/character family.

    The filter intentionally has a few meaningful physiographic families,
    rather than hundreds of checkboxes for individual named places. Region
    identity remains legible through boundaries, labels, search, and the cell
    inspector.
    """
    regions = _read_physiography(world_dir).get("regions") or []
    color_by_key = {
        row["key"]: np.asarray(ImageColor_getrgb(row["color"]), dtype=float)
        for row in categories if row["key"] in selected
    }

    # One lookup and one pass, rather than one pass per region.
    #
    # This loop used to walk all 830 regions of a full world, and each turn
    # built two whole 720x1440x3 float grids -- the lit colour and a fresh
    # `np.where` copy -- to paint the handful of cells belonging to one
    # region. That is about 41 GB of allocation churn for a single frame, and
    # it cost 6.6 s at 1x and 27 s at 2x. The filter panel re-pays that on
    # every toggle, because the render cache is keyed on the exact parameter
    # set: unchecking one of seventeen classes took 7.2 s in the app.
    #
    # A region's colour depends only on its index, so a palette indexed by
    # that id turns the whole thing into one gather. The lit term is hoisted
    # because it never varied between iterations in the first place.
    region_count = len(regions)
    palette = np.zeros((region_count + 1, 3), dtype=float)
    painted = np.zeros(region_count + 1, dtype=bool)
    for region_index, region in enumerate(regions):
        if not isinstance(region, dict):
            continue
        color = color_by_key.get(_physiography_key(region))
        if color is None:
            continue
        palette[region_index] = color
        painted[region_index] = True

    # The trailing slot is the "no region" bucket, so out-of-range and
    # negative ids land somewhere harmless instead of wrapping.
    ids = np.where((region_ids >= 0) & (region_ids < region_count),
                   region_ids, region_count)
    fill = land & painted[ids]
    lit = palette[ids] * (0.74 + 0.34 * shade)[..., None]
    rgb = np.where(fill[..., None], lit, rgb)

    # A region map answers a different question from a landform heatmap only
    # if the contiguous places themselves remain visible. Draw both sides of
    # every internal edge so narrow river-corridor regions are not lost.
    valid = land & (region_ids >= 0)
    boundary = np.zeros(valid.shape, dtype=bool)
    east = np.roll(region_ids, -1, axis=1)
    east_valid = valid & np.roll(valid, -1, axis=1)
    changed = east_valid & (region_ids != east)
    boundary |= changed | np.roll(changed, 1, axis=1)
    changed = (valid[:-1] & valid[1:]
               & (region_ids[:-1] != region_ids[1:]))
    boundary[:-1] |= changed
    boundary[1:] |= changed
    rgb[boundary] *= 0.58
    return rgb


@lru_cache(maxsize=12)
def _region_label_font(size: int) -> ImageFont.ImageFont:
    try:
        return ImageFont.truetype(
            str(resource_path("web", "vendor", "fonts",
                              "Newsreader-Variable.ttf")), size=size)
    except OSError:
        return ImageFont.load_default()


def _boxes_overlap_wrapped(a: tuple[float, float, float, float],
                           b: tuple[float, float, float, float],
                           width: int, padding: float = 2.0) -> bool:
    for shift in (-width, 0, width):
        if (a[0] - padding < b[2] + shift
                and a[2] + padding > b[0] + shift
                and a[1] - padding < b[3]
                and a[3] + padding > b[1]):
            return True
    return False


def _region_label_anchor(region_ids: np.ndarray, region_index: int,
                         region: dict, scale: int) -> tuple[int, int] | None:
    """Return a centroid anchored inside the region, including seam regions."""
    height, width = region_ids.shape
    centroid = region.get("centroid") or {}
    try:
        latitude = float(centroid["latitude_deg"])
        longitude = float(centroid["longitude_deg"])
    except (KeyError, TypeError, ValueError):
        return None
    target_y = int(round((90.0 - latitude) / 180.0 * (height - 1)))
    target_x = int(round((longitude + 180.0) / 360.0 * width)) % width
    if region_ids[target_y, target_x] == region_index:
        return target_x, target_y

    row_span = region.get("row_span") or (0, max(height // scale - 1, 0))
    try:
        first = max(0, int(row_span[0]) * scale)
        last = min(height, (int(row_span[1]) + 1) * scale)
    except (IndexError, TypeError, ValueError):
        first, last = 0, height
    rows, columns = np.nonzero(region_ids[first:last] == region_index)
    if not rows.size:
        return None
    rows = rows + first
    dx = np.abs(columns - target_x)
    dx = np.minimum(dx, width - dx)
    best = int(np.argmin((rows - target_y) ** 2 + dx ** 2))
    return int(columns[best]), int(rows[best])


def _draw_natural_region_labels(image: Image.Image,
                                region_ids: np.ndarray,
                                selected: set[str], world_dir: str,
                                scale: int) -> None:
    report = _read_physiography(world_dir)
    regions = report.get("regions") or []
    minimum_area = float(report.get("minimum_region_km2") or 0.0)
    ranked = sorted(
        ((index, row) for index, row in enumerate(regions)
         if isinstance(row, dict)
         and float(row.get("area_km2") or 0.0) >= minimum_area
         and _physiography_key(row) in selected
         and (row.get("name") or row.get("label"))),
        key=lambda item: float(item[1].get("area_km2") or 0.0),
        reverse=True,
    )
    if not ranked:
        return

    draw = ImageDraw.Draw(image)
    width, height = image.size
    placed: list[tuple[float, float, float, float]] = []
    for rank, (region_index, region) in enumerate(ranked):
        anchor = _region_label_anchor(region_ids, region_index, region, scale)
        if anchor is None:
            continue
        label = str(region.get("name") or region.get("label")).strip()
        if not label:
            continue
        font_size = max(8, int(round((10 if rank < 16 else 9) * scale)))
        font = _region_label_font(font_size)
        text_box = draw.textbbox((0, 0), label, font=font, stroke_width=1)
        text_width = text_box[2] - text_box[0]
        text_height = text_box[3] - text_box[1]
        left = anchor[0] - text_width / 2
        top = anchor[1] - text_height / 2
        box = (left, top, left + text_width, top + text_height)
        if any(_boxes_overlap_wrapped(box, other, width) for other in placed):
            continue
        placed.append(box)
        for shift in (-width, 0, width):
            shifted_left = left + shift
            if shifted_left >= width or shifted_left + text_width < 0:
                continue
            draw.text(
                (shifted_left, top), label, font=font,
                fill=(43, 39, 32), stroke_width=max(1, scale),
                stroke_fill=(239, 232, 210),
            )


def _aquifer_label_anchor(aquifer_ids: np.ndarray, aquifer_index: int,
                          body: dict) -> tuple[int, int] | None:
    height, width = aquifer_ids.shape
    centroid = body.get("centroid") or {}
    try:
        latitude = float(centroid["latitude_deg"])
        longitude = float(centroid["longitude_deg"])
    except (KeyError, TypeError, ValueError):
        return None
    target_y = min(height - 1, max(
        0, int(round((90.0 - latitude) / 180.0 * (height - 1)))))
    target_x = int(round((longitude + 180.0) / 360.0 * width)) % width
    if aquifer_ids[target_y, target_x] == aquifer_index:
        return target_x, target_y

    rows, columns = np.nonzero(aquifer_ids == aquifer_index)
    if not rows.size:
        return None
    dx = np.abs(columns - target_x)
    dx = np.minimum(dx, width - dx)
    best = int(np.argmin((rows - target_y) ** 2 + dx ** 2))
    return int(columns[best]), int(rows[best])


def _draw_groundwater_labels(image: Image.Image, aquifer_ids: np.ndarray,
                             selected: set[str], world_dir: str,
                             scale: int) -> None:
    bodies = _read_aquifers(world_dir).get("aquifers") or []
    ranked = sorted(
        ((index, body) for index, body in enumerate(bodies)
         if isinstance(body, dict)
         and _aquifer_status_key(body) in selected),
        key=lambda item: (
            bool(item[1].get("supports_arid_settlement")),
            item[1].get("renewable") is False,
            float(item[1].get("area_km2") or 0.0),
        ),
        reverse=True,
    )
    if not ranked:
        return

    draw = ImageDraw.Draw(image)
    width, _height = image.size
    placed: list[tuple[float, float, float, float]] = []
    font = _region_label_font(max(8, 9 * scale))
    for aquifer_index, body in ranked[:32]:
        anchor = _aquifer_label_anchor(aquifer_ids, aquifer_index, body)
        if anchor is None:
            continue
        label = str(body.get("id") or f"aq_{aquifer_index:04d}") \
            .upper().replace("_", "-")
        text_box = draw.textbbox((0, 0), label, font=font, stroke_width=1)
        text_width = text_box[2] - text_box[0]
        text_height = text_box[3] - text_box[1]
        left = anchor[0] - text_width / 2
        top = anchor[1] - text_height / 2
        box = (left, top, left + text_width, top + text_height)
        if any(_boxes_overlap_wrapped(box, other, width, padding=4.0)
               for other in placed):
            continue
        placed.append(box)
        for shift in (-width, 0, width):
            shifted_left = left + shift
            if shifted_left >= width or shifted_left + text_width < 0:
                continue
            draw.text(
                (shifted_left, top), label, font=font,
                fill=(28, 42, 48), stroke_width=max(1, scale),
                stroke_fill=(229, 244, 242),
            )


def _draw_maritime_ports(image: Image.Image, world_dir: str,
                         origin_key: str, scale: int) -> None:
    """Mark every sailing endpoint and name the selected catchment origin."""
    from .decision_maps import maritime_ports
    ports = maritime_ports(world_dir)
    if not ports:
        return
    draw = ImageDraw.Draw(image)
    font = _region_label_font(max(10, 11 * scale))
    width, height = image.size
    for port in ports:
        x = (float(port.get("col") or 0) + 0.5) * scale
        y = (float(port.get("row") or 0) + 0.5) * scale
        x %= width
        y = float(np.clip(y, 0, height - 1))
        selected = str(port.get("id")) == str(origin_key)
        radius = (4.5 if selected else 2.4) * scale
        fill = (248, 189, 67) if selected else (230, 244, 242)
        outline = (45, 55, 69) if selected else (39, 92, 111)
        draw.ellipse(
            (x - radius, y - radius, x + radius, y + radius),
            fill=fill, outline=outline, width=max(1, scale))
        if selected:
            label = str(port.get("name") or port.get("id") or "Port")
            draw.text(
                (x + 7 * scale, y - 7 * scale), label, font=font,
                fill=(248, 246, 235), stroke_width=max(1, scale),
                stroke_fill=(22, 30, 42))


def _paint_scalar(rgb: np.ndarray, data: _FieldBundle, view_id: str,
                  land: np.ndarray,
                  variant_key: str | None = None, map_style="natural") -> np.ndarray:
    """Paint a clean field plate, rerendered rather than resizing a sheet."""
    from matplotlib import colormaps
    from matplotlib.colors import ListedColormap

    view_spec = SCALED_VIEW_REGISTRY[view_id]
    variant = _variant_spec(view_id, variant_key)
    scalar = (variant.get("scalar") if variant else view_spec.get("scalar")) \
        or {}
    field_name = str(
        variant["field"] if variant else view_spec["primary_field"])
    values = np.asarray(data[field_name], dtype=float)
    if scalar.get("log"):
        values = np.log10(np.maximum(values, 1e-3))
    finite = values[np.isfinite(values)]
    if not finite.size:
        return rgb
    vmin = scalar.get("vmin")
    vmax = scalar.get("vmax")
    if vmin is None:
        vmin = float(np.percentile(finite, 1.0))
    if vmax is None:
        vmax = float(np.percentile(finite, 99.0))
    if not float(vmax) > float(vmin):
        vmax = float(vmin) + 1.0
    normalized = np.clip(
        (values - float(vmin)) / (float(vmax) - float(vmin)), 0.0, 1.0)
    colors = scalar.get("colors")
    # A listed ramp paints its colours as steps; a smooth one blends them.
    if colors and scalar.get("smooth"):
        from matplotlib.colors import LinearSegmentedColormap
        colormap = LinearSegmentedColormap.from_list(
            f"{view_id}-ramp", list(colors))
    elif colors:
        colormap = ListedColormap(list(colors))
    else:
        colormap = colormaps[str(scalar.get("cmap") or "viridis")]
    from .map_appearance import grade_colors
    painted = grade_colors(np.asarray(colormap(normalized)[..., :3]) * 255.0, map_style)
    valid = np.isfinite(values)
    if scalar.get("mask_ocean"):
        valid &= land
    if scalar.get("mask_land"):
        valid &= ~land
    if scalar.get("blend_start") is not None:
        blend_start = float(scalar["blend_start"])
        blend_full = float(scalar.get("blend_full", blend_start + 1.0))
        if blend_full <= blend_start:
            raise ValueError("scalar blend_full must exceed blend_start")
        alpha = np.nan_to_num(np.clip(
            (values - blend_start) / (blend_full - blend_start), 0.0, 1.0
        ), nan=0.0)[..., None]
        blended = rgb * (1.0 - alpha) + painted * alpha
        return np.where(valid[..., None], blended, rgb)
    return np.where(valid[..., None], painted, rgb)


def _paint_lakes(rgb: np.ndarray, data: np.lib.npyio.NpzFile,
                 enabled: bool) -> np.ndarray:
    if not enabled or "lake" not in data.files:
        return rgb
    lake = np.asarray(data["lake"], dtype=bool)
    rgb[lake] = np.array([65.0, 120.0, 176.0])
    return rgb


def _paint_rivers(rgb: np.ndarray, grid: Grid,
                  data: np.lib.npyio.NpzFile, enabled: bool,
                  land: np.ndarray) -> np.ndarray:
    if not enabled or not {"is_river", "drainage_km2"}.issubset(data.files):
        return rgb
    river = np.asarray(data["is_river"], dtype=bool) & land
    drainage = np.asarray(data["drainage_km2"], dtype=float)
    values = drainage[river & np.isfinite(drainage)]
    if not values.size:
        return rgb
    threshold = max(float(np.percentile(values, 8.0)), 1.0)
    strength = np.where(
        river,
        np.clip((np.log10(np.maximum(drainage, 1.0)) - np.log10(threshold))
                / 2.0 + 0.38, 0.38, 1.0),
        0.0,
    )
    grown = strength.copy()
    for loss in (0.42, 0.62):
        grown = np.maximum(grown, grid.neighbors8(grown).max(axis=0) - loss)
    alpha = np.clip(grown, 0.0, 0.92)[..., None]
    river_color = np.array([40.0, 111.0, 174.0])
    return rgb * (1.0 - alpha) + river_color * alpha


def _draw_river_reaches(image: Image.Image, world_dir: str | None,
                        scale: int) -> Image.Image | None:
    """Draw the saved reach graph as lines whose weight follows discharge.

    At Original scale the historical mask painter stays; at 2x and beyond a
    dilated cell mask turns every channel into a blob and a dense first-order
    network into a fan.  The persisted reach graph carries the real
    hierarchy, so density redraws use it.
    """
    from .upsample import saved_river_reaches

    if not world_dir:
        return None
    grid = Grid(image.width // max(scale, 1), image.height // max(scale, 1), 6371.0)
    reaches = saved_river_reaches(world_dir, grid, scale=scale)
    if not reaches:
        return None
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay, "RGBA")
    discharges = [max(float(row.get("mean_discharge_m3s") or 0.0), 0.0)
                  for row in reaches]
    floor = max(float(np.percentile(discharges, 8.0)) if discharges else 1.0, 1.0)
    for row, discharge in zip(reaches, discharges):
        order = int(row.get("stream_order") or 1)
        # Weight by discharge first and hierarchy second, in output pixels.
        relative = np.log10(max(discharge, 1.0)) - np.log10(floor)
        width = 0.35 * scale + 0.28 * scale * max(relative, 0.0) + 0.12 * scale * (order - 1)
        width = int(round(min(max(width, 1.0), 1.6 * scale)))
        alpha = int(min(255, 150 + 24 * order))
        points = [(float(x), float(y)) for x, y in row["geometry_xy"]]
        if len(points) < 2:
            continue
        # A reach that crosses the seam is drawn in two runs.
        runs, current = [], [points[0]]
        for previous, point in zip(points, points[1:]):
            if abs(point[0] - previous[0]) > image.width / 2:
                runs.append(current)
                current = [point]
            else:
                current.append(point)
        runs.append(current)
        for run in runs:
            if len(run) >= 2:
                draw.line(run, fill=(40, 111, 174, alpha), width=width, joint="curve")
    return Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB")


def _paint_coast(rgb: np.ndarray, grid: Grid, land: np.ndarray) -> np.ndarray:
    coast = land & (grid.neighbors8(land.astype(np.int8)).min(axis=0) == 0)
    rgb[coast] *= 0.55
    return rgb


def _paint_graticule(rgb: np.ndarray, enabled: bool) -> np.ndarray:
    if not enabled:
        return rgb
    height, width = rgb.shape[:2]
    rows = [int(round((90 - latitude) / 180 * (height - 1)))
            for latitude in range(-60, 61, 30)]
    cols = [int(round((longitude + 180) / 360 * (width - 1)))
            for longitude in range(-150, 181, 30)]
    grid_color = np.array([238.0, 241.0, 242.0])
    rgb[rows, :, :] = rgb[rows, :, :] * 0.72 + grid_color * 0.28
    rgb[:, cols, :] = rgb[:, cols, :] * 0.72 + grid_color * 0.28
    return rgb


class _FieldBundle:
    """The small npz-like interface used by the painters after resampling."""

    def __init__(self, fields: dict[str, np.ndarray]):
        self._fields = fields
        self.files = tuple(fields)

    def __getitem__(self, name: str) -> np.ndarray:
        return self._fields[name]


def _variant_spec(view_id: str, variant_key: str | None) -> dict | None:
    rows = SCALED_VIEW_REGISTRY[view_id].get("variants") or ()
    if not rows:
        return None
    chosen = str(variant_key or rows[0]["key"])
    for row in rows:
        if str(row.get("key")) == chosen:
            return row
    raise ValueError("unknown map property: " + chosen)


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


def _render(data_path: str, view_id: str, variant_key: str,
            origin_key: str, season_key: str, direction_key: str,
            sea_level_delta_key: str, species_key: str,
            selected_keys: tuple[str, ...],
            river_enabled: bool, lake_enabled: bool,
            graticule_enabled: bool, label_enabled: bool,
            spread_enabled: bool, wild_crops_enabled: bool,
            cradles_enabled: bool, arid_support_enabled: bool,
            scale: int, tracks_enabled: bool = False,
            active_only: bool = False, marine_sediments: bool = False,
            land_deposits: bool = False, ice_cover: bool = False, *,
            map_style: str = "natural", shallows: str = "glow") -> bytes:
    world_dir = os.path.dirname(data_path)
    with np.load(data_path, allow_pickle=False) as data:
        spec = dynamic_map_spec(world_dir, view_id)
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
            sea_level_delta_key, species_key)
        elevation = np.asarray(render_data["elevation"], dtype=float)
        land = np.asarray(render_data["land"], dtype=bool)
        if elevation.ndim != 2 or land.shape != elevation.shape:
            raise ValueError("saved map fields do not share a two-dimensional grid")
        grid = Grid(elevation.shape[1], elevation.shape[0], 6371.0)
        rgb, shade = _neutral_geography(grid, elevation, land, spec["map_style"],
                                        spec.get("shallows", "glow"))
        if view_id in {"bathymetry", "ocean_crust_age"}:
            # These are ocean-only sheets: no continental hypsometry or
            # shading. Submerged continental crust is blank on the age map.
            rgb[land] = (244, 241, 232)
            if view_id == "ocean_crust_age":
                rgb[~np.isfinite(render_data["ocean_age_myr"])] = (244, 241, 232)

        if spec.get("mode") in {"scalar", "variants"}:
            rgb = _paint_scalar(
                rgb, render_data, view_id, land, variant_key or None, spec["map_style"])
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
                        land_deposits=land_deposits, ice_cover=ice_cover, scale=scale)
        elif view_id == "geological_survey":
            from .geological_survey import paint
            rgb = paint(shade, render_data, categories, selected, land)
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
                spread=spread_enabled, wild_crops=wild_crops_enabled)
        elif view_id == "groundwater":
            values = np.asarray(
                render_data[_VIEW_ARRAY[view_id]], dtype=np.int32)
            if values.shape != elevation.shape:
                raise ValueError(
                    "saved aquifer field does not match the world grid")
            rgb = _paint_groundwater(
                rgb, shade, render_data, categories, selected, land,
                world_dir, arid_support=arid_support_enabled)
        elif view_id in _HAZARD_CATEGORY_VIEWS:
            from .hazard_maps import paint as paint_hazard
            values = np.asarray(
                render_data[_VIEW_ARRAY[view_id]], dtype=np.int32)
            rgb = paint_hazard(
                rgb, shade, values, categories, selected, land, view_id)
        elif view_id == "natural_regions":
            values = np.asarray(
                render_data[_VIEW_ARRAY[view_id]], dtype=np.int32)
            if values.shape != elevation.shape:
                raise ValueError(
                    "saved natural-regions field does not match the world grid")
            rgb = _paint_natural_regions(
                rgb, shade, values, categories, selected, land, world_dir)
        else:
            values = np.asarray(
                render_data[_VIEW_ARRAY[view_id]], dtype=np.int32)
            if values.shape != elevation.shape:
                raise ValueError(f"saved {view_id} field does not match the world grid")
            rgb = _paint_categories(
                rgb, shade, values, categories, selected, land, view_id)

        rgb = _paint_lakes(rgb, render_data, lake_enabled)
        rgb = _paint_coast(rgb, grid, land)
        vector_rivers = bool(river_enabled) and scale > 1 and bool(world_dir)
        drawn = None
        if vector_rivers:
            probe = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB")
            drawn = _draw_river_reaches(probe, world_dir, scale)
        if drawn is None:
            # Original scale, or a world without a saved reach graph: the
            # historical mask painter.
            rgb = _paint_rivers(
                rgb, grid, render_data, river_enabled, land)
            rgb = _paint_graticule(rgb, graticule_enabled)
            image = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB")
        else:
            image = Image.fromarray(np.clip(_paint_graticule(
                np.asarray(drawn, dtype=float), graticule_enabled),
                0, 255).astype(np.uint8), "RGB")
        if view_id == "natural_regions" and label_enabled:
            _draw_natural_region_labels(
                image, values, selected, world_dir, scale)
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
                image, values, selected, world_dir, scale)
        if view_id == "domestication" and cradles_enabled:
            _draw_domestication_cradles(image, world_dir, scale)
        if view_id == "maritime_accessibility":
            _draw_maritime_ports(image, world_dir, origin_key, scale)
        if view_id in _HAZARD_CATEGORY_VIEWS:
            from .hazard_maps import draw_marks
            draw_marks(image, world_dir, view_id, selected, scale)
        if view_id in {"volcanoes", "coastal_landforms", "landmark_sites", "karst"}:
            from .geosite_maps import VIEW_KINDS, draw_sites
            chosen = (selected if view_id != "karst"
                      else set(VIEW_KINDS["karst"]))
            draw_sites(image, world_dir, view_id, chosen, scale,
                       labels=label_enabled or view_id == "karst",
                       tracks=tracks_enabled, active_only=active_only)
        if view_id == "marine_zones":
            # The vent fields and seeps marked as habitats carry their
            # symbol, so a site one cell wide reads at world scale.
            from .geosite_maps import draw_sites
            from .marine import VENT_HABITAT
            keys = {"vent_field": "vents", "cold_seep": "seeps"}
            chosen = {kind for kind in VENT_HABITAT if keys[kind] in selected}
            if chosen:
                draw_sites(image, world_dir, view_id, chosen, scale, labels=False)

        if view_id == "isotherms":
            from .environment_maps import draw_isotherms
            draw_isotherms(image, render_data["isotherm_temperature_c"], scale)
        if "atlas_routes" in render_data.files:
            from .atlas_scenarios import draw_routes
            draw_routes(image, render_data["atlas_routes"], scale)

    output = BytesIO()
    image.save(output, format="PNG", compress_level=4)
    return output.getvalue()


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
        raise ValueError(f"{view_id} is unavailable for this saved world")
    variant_key = str(validate_view_variant(view_id, variant) or "")
    supplied_parameters = {
        "origin": origin, "season": season, "direction": direction,
        "sea_level_delta": sea_level_delta, "species": species,
    }
    parameter_values = {"origin": "", "season": "annual",
                        "direction": "outbound", "sea_level_delta": "0",
                        "species": ""}
    for parameter in spec.get("parameters") or []:
        key = str(parameter.get("key") or "")
        options = {
            str(row.get("key")) for row in parameter.get("options") or []
        }
        chosen = supplied_parameters.get(key)
        chosen = str(chosen if chosen not in (None, "")
                     else parameter.get("default") or "")
        if chosen not in options:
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
        parameter_values["species"], selected,
        bool(rivers), bool(lakes), bool(graticule), bool(labels),
        bool(spread), bool(wild_crops), bool(cradles), bool(arid_support),
        scale, bool(tracks), bool(active_only),
        bool(marine_sediments), bool(land_deposits), bool(ice_cover))
    # Kept in memory and in the world's render cache (world/render_cache.py),
    # keyed by the files the view is drawn from and the look -- not by when
    # presentation.json was saved, which a projection change also touches.
    from . import render_cache
    map_style, shallows = spec["map_style"], spec.get("shallows", "glow")
    records = render_cache.view_records(world_dir, view_id)
    cache_key = render_cache.key("dynamic", records, map_style, shallows, arguments)

    # The look is pinned for the draw; a world rebuilt during it is not, so
    # such a picture is handed back but not kept.
    return render_cache.cached(
        world_dir, cache_key,
        lambda: _render(data_path, *arguments, map_style=map_style, shallows=shallows),
        keep=lambda: render_cache.view_records(world_dir, view_id) == records)
