"""Native-cell readings from exactly the fields used by dynamic map painters."""
from functools import lru_cache
import os

import numpy as np

from .freshness import input_stamp
from .manifest import read_json


@lru_cache(maxsize=4)
def _field(directory, view, stamp, parameters):
    """The painted field of one view, its spec and its value scale."""
    del stamp
    from .dynamic_map_controls import dynamic_map_spec, _variant_spec
    from .dynamic_map_fields import _resampled_fields
    from .upsample import SCALED_VIEW_REGISTRY
    params = dict(parameters)
    spec = dynamic_map_spec(directory, view)
    if not spec:
        return None
    variant = _variant_spec(view, params.get("variant"))
    name = variant["field"] if variant else SCALED_VIEW_REGISTRY[view].get("primary_field")
    if not name:
        return None
    with np.load(os.path.join(directory, "world_data.npz"), allow_pickle=False) as data:
        fields = _resampled_fields(
            data, view, 1, directory, params.get("variant"), params.get("origin"),
            params.get("season", "annual"), params.get("direction", "outbound"),
            params.get("sea_level_delta", "0"), params.get("species", ""),
            params.get("compare_species", "none"))
        values = np.asarray(fields[name])
        scalar = (variant or {}).get("scalar") or SCALED_VIEW_REGISTRY[view].get("scalar") or {}
        if scalar.get("mask_ocean"):
            values = np.where(np.asarray(fields["land"], bool), values, np.nan)
        if scalar.get("mask_land"):
            values = np.where(np.asarray(fields["land"], bool), np.nan, values)
    if view == "natural_regions":
        report = read_json(os.path.join(directory, "physiography.json"), {}) or {}
        spec["_cell_labels"] = {
            index: (item.get("name") or item.get("id") or "Natural region") + " · " + item.get("label", "")
            for index, item in enumerate(report.get("regions", []))}
    scale = (next((row for row in spec.get("variants", [])
                   if row["key"] == (variant or {}).get("key")), None)
             or spec.get("value_scale") or {})
    return values, spec, scale


def reading(directory, view, row, col, parameters=None):
    """What the painted view shows at one native cell, as one line."""
    from .dynamic_map_types import DYNAMIC_VIEW_IDS
    if view not in DYNAMIC_VIEW_IDS:
        return None
    from .render_cache import view_files
    stamp = input_stamp(directory, view_files(view))
    loaded = _field(os.path.realpath(directory), view, stamp,
                    tuple(sorted((parameters or {}).items())))
    if not loaded:
        return None
    values, spec, scale = loaded
    if values.ndim != 2 or row >= values.shape[0] or col >= values.shape[1]:
        return None
    value = float(values[row, col])
    if not np.isfinite(value):
        return dict(line="No saved value at this cell")
    if int(value) in spec.get("_cell_labels", {}):
        return dict(value=value, line=spec["_cell_labels"][int(value)])
    category = next((item for item in spec.get("categories", []) if item.get("value") == value), None)
    if category:
        return dict(value=value, line=category["label"])
    if spec.get("mode") in {"scalar", "variants"}:
        label = scale.get("label") or _view_title(view)
        # A property drawn as classes (the sea-level scenario's) names the
        # class under the pointer, as its key does, not its number.
        named = next((row for row in scale.get("classes") or ()
                      if float(row.get("value")) == value), None)
        if named:
            return dict(value=value, line=f"{label}: {named['label']}")
        return dict(value=value, line=f"{label}: {_reading_value(value, scale.get('unit', ''))}")
    return dict(value=value, line=f"{_view_title(view)}: nothing drawn here")


def _view_title(view):
    """The view's own title, as the map list names it."""
    from .map_catalog import STATIC_MAP_VIEWS
    return next((row["title"] for row in STATIC_MAP_VIEWS if row["id"] == view),
                view.replace("_", " ").capitalize())


def plain_number(value):
    """A reading's number as a person writes it: thousands grouped, a few
    decimals where they matter, and never 2.6e-08 or 1.97e+03."""
    value = float(value)
    size = abs(value)
    if size < 0.0005:
        return "0"
    if size >= 1000:
        return f"{value:,.0f}"
    if size >= 100:
        return f"{value:.0f}"
    text = f"{value:.1f}" if size >= 10 else f"{value:.2f}" if size >= 0.1 else f"{value:.3f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def _reading_value(value, unit):
    """``value`` with its unit; a range written as a unit ("0 to 1") is
    bracketed so it does not read as part of the number."""
    unit = str(unit or "").strip()
    number = plain_number(value)
    if not unit:
        return number
    if unit[0].isdigit() or unit[0] in "-−":
        return f"{number} ({unit})"
    return f"{number} {unit}"


def plate_reading(directory, fields, row, col, shape):
    """The plate under one cell: its number, size, age, rotation and speed here."""
    ids = fields.get("plate_id")
    if ids is None or ids.shape != shape:
        return None
    identifier = int(ids[row, col])
    if identifier < 0:
        return dict(line="No saved plate at this cell")
    provenance = read_json(os.path.join(directory, "tectonic_provenance.json"), {}) or {}
    plate = next((item for item in provenance.get("plates", []) if item.get("id") == identifier), {})
    from .tectonic_intent import region_names
    name = region_names(directory).get(identifier)
    parts = [f"{name} (plate {identifier + 1})" if name else f"Plate {identifier + 1}"]
    for key, label, unit in [("area_mkm2", "Area", "million km²"),
                             ("oceanic_crust_reference_age_myr", "Oceanic reference age", "Myr"),
                             ("angular_speed_deg_per_myr", "Rotation", "°/Myr")]:
        value = plate.get(key)
        if isinstance(value, (int, float)) and np.isfinite(value):
            parts.append(f"{label} {value:g} {unit}")
    pole = plate.get("euler_pole") or {}
    if not isinstance(pole, dict):
        pole = {}
    if all(type(pole.get(key)) in (int, float) and np.isfinite(pole[key])
           for key in ("latitude_deg", "longitude_deg")):
        parts.append(f"Euler pole {pole['latitude_deg']:g}°, {pole['longitude_deg']:g}°")
    east, north = fields.get("plate_velocity_east"), fields.get("plate_velocity_north")
    if east is not None and north is not None and east.shape == north.shape == shape:
        from .species_ranges import saved_radius_km
        # The saved velocity is angular (radians per Myr): km/Myr at the
        # world's own radius, and 1 km/Myr is 0.1 cm/yr.
        speed = float(np.hypot(east[row, col], north[row, col])) * saved_radius_km(directory) / 10
        if np.isfinite(speed):
            parts.append(f"{speed:.2g} cm/yr here (modelled)")
    return dict(id=identifier, line=" · ".join(parts))
