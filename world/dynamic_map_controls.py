"""Dynamic-map categories, scales and filter controls."""

from __future__ import annotations

import colorsys
import json
import math
import os
from typing import Iterable
import zipfile

import numpy as np

from .biome_display import biome_display_rows, order_biome_categories
from .manifest import load_json
from .render import (
    PRECIPITATION_BOUNDS_MM,
    PRECIPITATION_COLORS,
    PRECIPITATION_OVER_COLOR,
)
from .resources import RESOURCES
from .surface import BEDROCKS, SOILS
from .upsample import SCALED_VIEW_REGISTRY, scaled_view_required_files
from world.dynamic_map_types import (
    DYNAMIC_MAP_SCHEMA_VERSION,
    DYNAMIC_VIEW_IDS,
    _REQUIRED_FIELDS,
)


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
        summary = load_json(os.path.join(world_dir, "world_summary.json"))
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
    if view_id=='tectonics':
        from .render import plate_colour
        from .tectonic_intent import region_names
        # A plate map's regions under the names the author gave them.
        names = region_names(world_dir)
        return [_category(str(int(value)),names.get(int(value)) or f'Plate {int(value)+1}',
                          plate_colour(value),int(value))
                for value in np.unique(data['plate_id']) if value>=0]
    if SCALED_VIEW_REGISTRY[view_id].get("dynamic_mode") in {
            "scalar", "variants", "natural"}:
        return []
    if SCALED_VIEW_REGISTRY[view_id].get("computed") == "environment":
        from .environment_maps import categories
        return categories(view_id, data, world_dir)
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
    if view_id in {"states", "counties"}:
        from .political_maps import regions
        return (regions(world_dir, view_id, data["land"]) or {}).get("categories") or []
    if view_id == "underworld":
        from .underworld_maps import categories as underworld_categories
        return underworld_categories()
    if view_id in {"volcanoes", "coastal_landforms", "landmark_sites"}:
        from .geosite_maps import categories as geosite_categories
        return geosite_categories(world_dir, view_id)
    if view_id == "precipitation":
        return _precipitation_categories()
    if view_id == "biomes":
        return [_category(row[0], row[1], row[2], index)
                for index, row in biome_display_rows()]
    if view_id == "realms":
        realm = np.asarray(data["realm"], dtype=np.int32)
        land = np.asarray(data["land"], dtype=bool)
        names = _read_realm_names(world_dir)
        # The realm sheet's own colours (world/styles.realm_colour), the
        # author's where they chose one, else the world's active realm
        # palette, so this map, its key, the sheet and the Nations panel agree.
        from .colour_ramps import realm_palette_colours
        from .nations import author_colours
        from .styles import realm_colour
        author = author_colours(world_dir)
        palette = realm_palette_colours(world_dir, None)
        rows = [_category("wilderness", "Unclaimed wilderness",
                          (112, 120, 105), -1)]
        for realm_id in sorted(int(value) for value in np.unique(realm[land])
                               if int(value) >= 0):
            rows.append(_category(
                f"realm_{realm_id}",
                str(names.get(f"C{realm_id + 1}") or f"Realm {realm_id + 1}"),
                realm_colour(realm_id, author, palette), realm_id))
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
            _category("seasonal_lake", "Small freshwater lake", (86, 176, 173), 4),
            _category("seasonal_salt_pan", "Evaporative pan", (202, 171, 115), 5),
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
        # Bounds from the cells the plate paints: a land-only field read
        # across the sea too took its low end from the sea's zeros, and every
        # land value crowded into the top of the ramp.
        if (scalar.get("mask_ocean") or scalar.get("mask_land")) and "land" in data.files:
            land = np.asarray(data["land"], dtype=bool)
            if land.shape == values.shape:
                keep = land if scalar.get("mask_ocean") else ~land
                values = np.where(keep, values, np.nan)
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


def _auto_variant_bounds(world_dir: str, view_id: str, data) -> dict:
    """{variant key: (low, high)} for the properties that leave their range
    to the world.

    A property whose range differs from world to world (a planet nearer its
    star has more sunlight everywhere) declares no vmin/vmax; its ends are
    the 1st and 99th percentile of the cells it paints, rounded outward to
    two significant figures, so the key prints plain numbers and the map
    and the key agree.
    """
    rows = [row for row in SCALED_VIEW_REGISTRY[view_id].get("variants") or ()
            if (row.get("scalar") or {}).get("vmin") is None
            or (row.get("scalar") or {}).get("vmax") is None]
    if not rows:
        return {}
    import contextlib
    import io
    from .dynamic_map_fields import _resampled_fields
    bounds = {}
    for row in rows:
        scalar = row.get("scalar") or {}
        # A saved config re-read here prints its build-log notes (a clamped
        # width on a tiny test world); the catalogue is a read, not a build.
        with contextlib.redirect_stdout(io.StringIO()):
            fields = _resampled_fields(data, view_id, 1, world_dir, str(row["key"]))
        values = np.asarray(fields[row["field"]], dtype=float)
        land = np.asarray(fields["land"], dtype=bool)
        if scalar.get("mask_ocean"):
            values = np.where(land, values, np.nan)
        if scalar.get("mask_land"):
            values = np.where(land, np.nan, values)
        low, high = _scalar_bounds(values, scalar)
        if scalar.get("vmin") is not None:
            low = float(scalar["vmin"])
        if scalar.get("vmax") is not None:
            high = float(scalar["vmax"])
        bounds[str(row["key"])] = (_round_bound(low, down=True),
                                   _round_bound(high, down=False))
    return bounds


def _round_bound(value: float, down: bool) -> float:
    """``value`` rounded outward to two significant figures."""
    if not np.isfinite(value) or value == 0:
        return 0.0
    step = 10.0 ** (math.floor(math.log10(abs(value))) - 1)
    return float((math.floor if down else math.ceil)(value / step) * step)


def seasonal_source_issue(world_dir: str, view_id: str) -> str | None:
    """Only reject seasonal inputs actually consumed by this dynamic view."""
    if view_id not in DYNAMIC_VIEW_IDS:
        return None
    if view_id == "natural_colour":
        from .natural_colour import saved_source_issue
        return saved_source_issue(world_dir)
    if view_id == 'uv_exposure':
        from .snow_reflection import saved_reflection_issue
        issue = saved_reflection_issue(world_dir)
        if issue:
            return issue
    from .seasonal_inputs import saved_seasonal_issue
    from .koppen import SEASONAL_PRECIPITATION_FIELDS
    optional = (SEASONAL_PRECIPITATION_FIELDS
                if view_id in {"vegetation_types", "uv_exposure"} else ())
    return saved_seasonal_issue(
        world_dir, _REQUIRED_FIELDS[view_id], optional_group=optional)


def _base_dynamic_map_spec(world_dir: str, view_id: str) -> dict | None:
    """Return the dashboard control contract when a view can be rebuilt."""
    if view_id not in DYNAMIC_VIEW_IDS:
        return None
    data_path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(data_path):
        return None
    if view_id in {"states", "counties"}:
        from .political_maps import ensure_saved
        ensure_saved(world_dir)
    if seasonal_source_issue(world_dir, view_id):
        return None
    if any(not os.path.isfile(os.path.join(world_dir, filename))
           for filename in scaled_view_required_files(view_id)):
        return None
    scenario_source = None
    auto_bounds = {}
    environment_parameters = None
    maritime_origins = None
    from .manifest import saved_archive
    try:
        with saved_archive(data_path) as data:
            if not _REQUIRED_FIELDS[view_id].issubset(data.files):
                return None
            categories = _view_categories(world_dir, view_id, data)
            # A world with no realms (or no faiths in its lore) has nothing
            # to draw on these, and says so by not offering them.
            if view_id in {"languages", "faiths", "states", "counties"} and not categories:
                return None
            fields = set(data.files)
            if view_id == "natural_colour":
                from .natural_colour import source_spec, COLOUR_KEY
                source = source_spec(data)
                return {
                    "schema_version": DYNAMIC_MAP_SCHEMA_VERSION,
                    "mode": "natural", "categories": [], "overlays": [],
                    "colour_key": list(COLOUR_KEY),
                    "parameters": [{"key": "season", "label": "Season", "default": "annual",
                                    "options": [{"key": "annual", "label": "Annual"}] + [
                                        {"key": season, "label": season.capitalize()}
                                        for season in source["seasons"]]}],
                    "optional_source_fields": source["optional_source_fields"],
                    "reading_note": source["reading_note"], "recipe": source["recipe"],
                }
            if view_id == "maritime_accessibility":
                from .decision_maps import reachable_maritime_ports
                maritime_origins = reachable_maritime_ports(world_dir, data)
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
            auto_bounds = _auto_variant_bounds(world_dir, view_id, data)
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
        if view_id == 'uv_exposure':
            unused = {'snowpack_mm'} if 'snow_reflection_model_version' in fields else set()
            rain_frames = {f'season_{season}_precip_raw' for season in ('midwinter','spring','midsummer','autumn')}
            if not rain_frames <= fields:
                unused.update(rain_frames)
            result['optional_source_fields'] = [name for name in result['optional_source_fields'] if name not in unused]
            result['recipe'] = {
                'reading_version': 2,
                'snow_reflection': ('season-mean reference-year proxy' if 'snow_reflection_model_version' in fields
                                    else 'legacy end-of-year storage applied to every season'),
                'rainfall': 'duration-weighted annual normalization',
                'scope': 'Earth-like ozone and Sun-like spectrum; not measured albedo or glacier age',
            }
            result['reading_note'] = (
                'Snow reflection follows saved season means in this reference year.'
                if 'snow_reflection_model_version' in fields else
                'This older world has no seasonal snow reflection; its end-of-year snow is used for every season.') + (
                ' Cloud follows duration-weighted rainfall. UV assumes Earth-like ozone and a Sun-like spectrum; '
                'snow reflection is a proxy, not measured albedo or glacier age.')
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
                    **(dict(zip(("minimum", "maximum"), auto_bounds[str(row["key"])]),
                            auto=True)
                       if str(row["key"]) in auto_bounds else {
                        "minimum": float((row.get("scalar") or {}).get(
                            "vmin", 0.0)),
                        "maximum": float((row.get("scalar") or {}).get(
                            "vmax", 1.0)),
                    }),
                    "gradient": list(row.get("gradient") or ()),
                    **({"classes": [dict(item) for item in row["classes"]]}
                       if row.get("classes") else {}),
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
            if view_id == "border_trade":
                result["reading_note"] = (
                    "Access cost follows passable ground to saved roads and marine ports. "
                    "Blank access cells have no reachable network. Equivalent caravan days "
                    "are a barrier-based comparison, not Travel's itinerary time. Resource "
                    "contrasts describe potential, not production or traded goods.")
            elif view_id == "maritime_accessibility":
                result["reading_note"] = (
                    "Equivalent sailing days compare wind, current, ice and depth costs; "
                    "they are not Travel's itinerary time. Ground approaches to the quay "
                    "are excluded. Only ports with a reachable marine quay are offered. "
                    "Unreachable water and lakes have no sailing estimate.")
            if view_id in {"border_trade", "maritime_accessibility"} and "lake" not in fields:
                result["reading_note"] += (
                    " This older archive has no lake mask, so inland water cannot be distinguished.")
            if view_id == "maritime_accessibility":
                from world.travel_settings import SEASONS
                ports = maritime_origins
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
                comparison = {"key": "compare_species", "label": "Compare with", "default": "none",
                              "options": [{"key": "none", "label": "Choose a second species"},
                                          *parameter["options"]]}
                result["parameters"] = [parameter, comparison]
                result["comparison_contract"] = {
                    "meaning": "habitat envelopes, not observed distribution, history or counts",
                    "marine_data_available": "ice_fraction" in fields,
                    "difference": "first species minus second species suitability",
                    "overlap": "minimum of both suitability values",
                    "mixed_domains": "no comparable cells; land and sea habitats are incomparable",
                    "unmapped_domain": "lake surfaces excluded from marine envelopes; wetland species are land-cell envelopes",
                    "scores": "0 to 1 suitability indices, not area percentages; overlap is minimum, not coexistence",
                    "zero_unknown": "zero is unsuitable within a known habitat; unmapped domains and missing marine inputs are not compared"}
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
                        "Use Terrain Sculptor and Review & re-simulate to make "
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
    if view_id == "underworld":
        # Its own marks, under the keys the renderer already carries: the
        # tunnels under the hotspot tracks' and its rivers under the rivers'.
        overlays.extend([{"key": "labels", "label": "Names", "default": True},
                         {"key": "tracks", "label": "Tunnels", "default": True},
                         {"key": "rivers", "label": "Underground rivers", "default": True}])
        overlays.append({"key": "graticule", "label": "30 degree grid", "default": False})
        return {
            "schema_version": DYNAMIC_MAP_SCHEMA_VERSION,
            "mode": mode,
            "categories": categories,
            "overlays": overlays,
            "optional_source_fields": [],
        }
    if view_id == "volcanoes":
        overlays.append({"key": "active_only", "label": "Active only",
                         "default": False})
        from world.geosite_inputs import _read_json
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


#: Classes that are the water every map shares (the biome map's sea and
#: lakes): they keep the look's own colours, not the palette family's.
SHARED_WATER_CLASSES = frozenset(("ocean", "shelf", "reef", "lake"))
#: Class maps whose colours mean the thing itself (ice is white, the clean
#: waterways map is its exact greys and blues): graded with the look only.
OWN_COLOUR_VIEWS = frozenset(("sea_ice", "waterways", "underworld"))


def dynamic_map_spec(world_dir: str, view_id: str, *, planet_palette_id: str | None = None) -> dict | None:
    """The palette and class controls share the renderer's color grading."""
    spec = _base_dynamic_map_spec(world_dir, view_id)
    if not spec:
        return spec
    from .presentation import load_presentation
    from .map_appearance import grade_hex
    from . import planet_palette
    presentation = load_presentation(world_dir)
    style = presentation["map_style"]
    spec["map_style"] = style
    spec["shallows"] = presentation["shallows"]
    palette = planet_palette.EARTH
    if view_id in planet_palette.CLASS_VIEWS or view_id == "natural_colour":
        palette = planet_palette_id or presentation.get("planet_palette", planet_palette.EARTH)
    if palette != planet_palette.EARTH:
        spec["planet_palette"] = palette
    if view_id=='tectonics':
        spec['parameters']=[dict(key='land_fill',label='Land fill',default='50',control='range',options=[
            dict(key=str(value),label=f'{value}%') for value in range(0,101,5)])]
        spec['reading_note']='Dark coastlines distinguish land from sea. Hover a plate for its saved area, oceanic reference age and rotation. Motion speed is modelled, not measured.'
    if spec.get('mode') in {'scalar','variants'}:
        from .map_palettes import options
        # The world's own ramps join the built-in ones where they fit the
        # units this map's key is read in (world/colour_ramps.py).
        scales = [scale for scale in [spec.get('value_scale')] + list(spec.get('variants') or []) if scale]
        units = [str(scale.get('unit') or '') for scale in scales]
        first = scales[0] if scales else {}
        spec.setdefault('parameters',[]).append(dict(key='palette',label='Colour gradient',default='default',options=options(
            world_dir, units, first.get('minimum'), first.get('maximum'))))
    if not presentation["rivers"]:
        # The author switched the rivers off for this world's maps: a data
        # map opens without them too, and its own Rivers box can still
        # bring them back for that one map.
        for overlay in spec.get("overlays", []):
            if overlay.get("key") == "rivers":
                overlay["default"] = False
    if view_id == "geological_survey":
        from .geological_survey import READING_NOTE
        spec["reading_note"] = READING_NOTE
    if view_id == "monsoon":
        spec["reading_note"] = (
            "Rain swing is per local day, based on four saved seasons. "
            "A finer drawing adds no climate detail.")
    if view_id in {"rock_types", "rock_families"}:
        from .lithology import READING_NOTE, catalogue
        from .ui_text import Text
        # One message, so a language orders the note, the source and the
        # count as it needs; the key says it from spec["i18n"].
        try:
            saved_geology = catalogue(world_dir)
            spec["authored_regions"] = len(saved_geology['regions'])
            spec["reading_note"] = Text("{note} {source}; {count} authored regions.", note=Text(READING_NOTE),
                                        source=saved_geology["source"],
                                        count=len(saved_geology['regions']))
        except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
            spec["reading_note"] = Text("{note} Saved author regions cannot be read: {error}",
                                        note=Text(READING_NOTE), error=str(exc))
        spec["i18n"] = {"reading_note": spec["reading_note"].message()}
    if view_id == "volcanoes":
        from .geosite_maps import STATE_NOTE
        spec["reading_note"] = STATE_NOTE
    if SCALED_VIEW_REGISTRY[view_id].get("computed") == "environment":
        from .environment_maps import BY_ID
        # A history map says which origins are missing from its list, and
        # why, in the parameter's own note beside its picker.
        spec["reading_note"] = BY_ID[view_id]["limitation"]
    if view_id == "landmark_sites":
        spec["reading_note"] = "Grid-scale peaks and candidate waterfalls/oases. River drops span cells; groundwater salinity is unknown."
    # Every class map's colours in the look's one palette family
    # (map_appearance.categorical_colors), so switching from climates to
    # realms to tongues reads as one atlas. The water's own classes keep
    # the look's sea, which every map shares, and the sea ice its ice; a
    # colour an author chose for a realm is theirs: graded with the look,
    # not reset.
    from .map_appearance import categorical_hex
    authored = set(SHARED_WATER_CLASSES)
    if view_id in OWN_COLOUR_VIEWS:
        authored = {row["key"] for row in spec.get("categories", [])}
    if view_id == "realms":
        from .colour_ramps import realm_palette_colours
        from .nations import author_colours
        authored |= {f"realm_{value}" for value in author_colours(world_dir)}
        if realm_palette_colours(world_dir, None):
            authored |= {row["key"] for row in spec.get("categories", [])
                         if str(row.get("key") or "").startswith("realm_")}
    for row in spec.get("categories", []):
        grade = grade_hex if row["key"] in authored else categorical_hex
        row["color"] = grade(row["color"], style)
        row["color"] = planet_palette.class_colour(view_id, row, palette)
    if view_id == "biomes":
        spec["categories"] = order_biome_categories(spec["categories"])
    for scale in [spec.get("value_scale")] + list(spec.get("variants", [])):
        if scale and scale.get("gradient"):
            scale["gradient"] = [grade_hex(color, style) for color in scale["gradient"]]
        for row in (scale or {}).get("classes") or ():
            row["color"] = grade_hex(row["color"], style)
    for parameter in spec.get('parameters',[]):
        if parameter['key']=='palette':
            for option in parameter['options']:
                option['gradient']=[grade_hex(color,style) for color in option['gradient']]
    return spec


def drawn_spec(world_dir: str, view_id: str, spec: dict) -> dict:
    """``spec`` with only the classes the drawn map holds, for its key.

    The catalogue offers the Marine zones' vent and seep habitats on every
    world with sea, so listing it never waits for the geosites; once the map
    has been drawn they are measured, and the key names only those there."""
    if view_id == "biomes":
        return {**spec, "categories": order_biome_categories(spec.get("categories") or [])}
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


def _variant_spec(view_id: str, variant_key: str | None) -> dict | None:
    rows = SCALED_VIEW_REGISTRY[view_id].get("variants") or ()
    if not rows:
        return None
    chosen = str(variant_key or rows[0]["key"])
    for row in rows:
        if str(row.get("key")) == chosen:
            return row
    raise ValueError("unknown map property: " + chosen)
