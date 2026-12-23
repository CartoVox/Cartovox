"""Native-cell readings from exactly the fields used by dynamic map painters."""
from functools import lru_cache
import os

import numpy as np

from .freshness import input_stamp
from .manifest import read_json
from .ui_text import Joined, Text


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


def _loaded(directory, view, parameters):
    from .dynamic_map_types import DYNAMIC_VIEW_IDS
    if view not in DYNAMIC_VIEW_IDS:
        return None
    from .render_cache import view_files
    stamp = input_stamp(directory, view_files(view))
    return _field(os.path.realpath(directory), view, stamp,
                  tuple(sorted((parameters or {}).items())))


#: How many bars a key's histogram strip has.
HISTOGRAM_BINS = 24


def histogram(directory, view, parameters=None, bins=HISTOGRAM_BINS):
    """How much of the painted map falls in each step of its colour scale.

    The strip a key draws over its ramp: each bar the share of the painted
    area (cells weighted by the cosine of their latitude, so a polar row
    counts for what it covers) between two ticks of the scale, plus the
    shares beyond either end, which the ramp paints in its end colours.
    None for a view without a continuous scale.
    """
    if view == "relief":
        from .map_catalog import _relief_scale
        scale = _relief_scale(directory)
        if not scale:
            return None
        with np.load(os.path.join(directory, "world_data.npz"), allow_pickle=False) as data:
            values = data["elevation"]
        loaded = values, {"mode": "scalar"}, scale
    else:
        loaded = _loaded(directory, view, parameters)
    if not loaded:
        return None
    values, spec, scale = loaded
    if spec.get("mode") not in {"scalar", "variants"} or scale.get("classes"):
        return None
    low, high = scale.get("minimum"), scale.get("maximum")
    if low is None or high is None or values.ndim != 2:
        return None
    rows = values.shape[0]
    latitude = np.deg2rad(90 - (np.arange(rows) + .5) * 180 / rows)
    weight = np.broadcast_to(np.cos(latitude)[:, None], values.shape)
    finite = np.isfinite(values)
    if not finite.any():
        return None
    work, weight = values[finite], weight[finite]
    low, high = float(low), float(high)
    if scale.get("log"):
        work = np.log10(np.maximum(work, 1e-3))
        low, high = np.log10(max(low, 1e-3)), np.log10(max(high, 1e-3))
    if not high > low:
        return None
    total = float(weight.sum())
    counts, _ = np.histogram(np.clip(work, low, high), bins=bins, range=(low, high), weights=weight)
    return dict(
        view=view, bins=[round(float(count) / total, 5) for count in counts],
        below=round(float(weight[work < low].sum()) / total, 5),
        above=round(float(weight[work > high].sum()) / total, 5),
        minimum=float(scale["minimum"]), maximum=float(scale["maximum"]),
        log=bool(scale.get("log")))


def reading(directory, view, row, col, parameters=None):
    """What the painted view shows at one native cell, as one line."""
    loaded = _loaded(directory, view, parameters)
    if not loaded:
        return None
    values, spec, scale = loaded
    if values.ndim != 2 or row >= values.shape[0] or col >= values.shape[1]:
        return None
    value = float(values[row, col])
    if not np.isfinite(value):
        return dict(line=Text("No saved value at this cell"))
    # Class and view names are said in the reader's language at the client
    # (world/ui_text.py); a name the catalogue lacks stays English.
    if int(value) in spec.get("_cell_labels", {}):
        return dict(value=value, line=_named(spec["_cell_labels"][int(value)]))
    category = next((item for item in spec.get("categories", []) if item.get("value") == value), None)
    if category:
        return dict(value=value, line=_named(category["label"]))
    if spec.get("mode") in {"scalar", "variants"}:
        label = scale.get("label") or _view_title(view)
        # A property drawn as classes (the sea-level scenario's) names the
        # class under the pointer, as its key does, not its number.
        named = next((row for row in scale.get("classes") or ()
                      if float(row.get("value")) == value), None)
        if named:
            return dict(value=value, line=Text("{label}: {value}", label=_named(label),
                                               value=_named(named["label"])))
        unit = scale.get("unit", "")
        return dict(value=value, unit=unit, label=_named(label),
                    line=Text("{label}: {value}", label=_named(label),
                              value=_reading_value(value, unit)))
    return dict(value=value, line=Text("{title}: nothing drawn here", title=Text(_view_title(view))))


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


def _named(label):
    """A class or property name as a message. A "Cfa · Humid subtropical"
    name is said part by part, as the map's key says it (web/map-legend.js),
    so its code stays and its words translate."""
    label = str(label)
    if " · " in label:
        return Joined([Text(part) for part in label.split(" · ")], " · ")
    return Text(label)


def _reading_value(value, unit):
    """``value`` with its unit; a range written as a unit ("0 to 1") is
    bracketed so it does not read as part of the number."""
    unit = str(unit or "").strip()
    number = plain_number(value)
    if not unit:
        return number
    if unit[0].isdigit() or unit[0] in "-−":
        return Text("{number} ({unit})", number=number, unit=_named(unit))
    return Text("{number} {unit}", number=number, unit=_named(unit))


def _euler_place(directory, latitude, longitude):
    """Where an Euler pole sits: km from the hub on a disc, km from the
    middle on a flat sheet, or None on a globe (degrees stay as they are)."""
    from .disc_worlds import disc_of, hub_of
    from .flat_closer import sheet_for
    disc = disc_of(directory)
    if disc is not None:
        at = hub_of(disc, latitude, longitude)
        values = dict(distance=f"{at['distance_km']:,.0f}", bearing=f"{at['bearing_deg']:g}")
        return (Text("{distance} km from the hub on the back, bearing {bearing}°", **values)
                if at.get("face") == "back" else
                Text("{distance} km from the hub, bearing {bearing}°", **values))
    sheet = sheet_for(directory)
    if sheet is None:
        return None
    east = float(longitude) / 360.0 * sheet.width_km
    north = float(latitude) / 180.0 * sheet.height_km
    if sheet.wraps:
        east -= sheet.width_km * round(east / sheet.width_km)
    if sheet.wraps_y:
        north -= sheet.height_km * round(north / sheet.height_km)
    values = dict(east=f"{abs(east):,.0f}", north=f"{abs(north):,.0f}")
    if east >= 0:
        return (Text("{east} km east and {north} km north of the middle", **values) if north >= 0
                else Text("{east} km east and {north} km south of the middle", **values))
    return (Text("{east} km west and {north} km north of the middle", **values) if north >= 0
            else Text("{east} km west and {north} km south of the middle", **values))


def plate_reading(directory, fields, row, col, shape):
    """The plate under one cell: its number, size, age, rotation and speed here."""
    ids = fields.get("plate_id")
    if ids is None or ids.shape != shape:
        return None
    identifier = int(ids[row, col])
    if identifier < 0:
        return dict(line=Text("No saved plate at this cell"))
    provenance = read_json(os.path.join(directory, "tectonic_provenance.json"), {}) or {}
    plate = next((item for item in provenance.get("plates", []) if item.get("id") == identifier), {})
    from .tectonic_intent import region_names
    name = region_names(directory).get(identifier)
    parts = [Text("{name} (plate {number})", name=name, number=identifier + 1) if name
             else Text("Plate {number}", number=identifier + 1)]
    for key, label in [("area_mkm2", "Area {value} million km²"),
                       ("oceanic_crust_reference_age_myr", "Oceanic reference age {value} Myr"),
                       ("angular_speed_deg_per_myr", "Rotation {value} °/Myr")]:
        value = plate.get(key)
        if isinstance(value, (int, float)) and np.isfinite(value):
            parts.append(Text(label, value=f"{value:g}"))
    pole = plate.get("euler_pole") or {}
    if not isinstance(pole, dict):
        pole = {}
    if all(type(pole.get(key)) in (int, float) and np.isfinite(pole[key])
           for key in ("latitude_deg", "longitude_deg")):
        place = _euler_place(directory, pole["latitude_deg"], pole["longitude_deg"])
        if place is not None:
            parts.append(Text("Euler pole {where}", where=place))
        else:
            parts.append(Text("Euler pole {latitude}°, {longitude}°", latitude=f"{pole['latitude_deg']:g}",
                              longitude=f"{pole['longitude_deg']:g}"))
    east, north = fields.get("plate_velocity_east"), fields.get("plate_velocity_north")
    if east is not None and north is not None and east.shape == north.shape == shape:
        from .species_ranges import saved_radius_km
        # The saved velocity is angular (radians per Myr): km/Myr at the
        # world's own radius, and 1 km/Myr is 0.1 cm/yr.
        speed = float(np.hypot(east[row, col], north[row, col])) * saved_radius_km(directory) / 10
        if np.isfinite(speed):
            parts.append(Text("{speed} cm/yr here (modelled)", speed=f"{speed:.2g}"))
    return dict(id=identifier, line=Joined(parts, " · "))
