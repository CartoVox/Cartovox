"""Canon positions for places of power, kept apart from generated sites."""
from collections import defaultdict
import re

from .annotations import vertex
from .ui_text import Text


def power_id(value):
    match = re.fullmatch(r"(?:P|poi_|power_)([1-9][0-9]*)", str(value))
    return f"P{match[1]}" if match else None


def clean_position(value):
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError(Text("Choose a valid map position."))
    point = vertex(value)
    if point is None:
        raise ValueError(Text("Choose a valid map position."))
    return point


def apply_position(place, value, sheet=None):
    from .lore_status import mark_author_fields
    lon, lat = clean_position(value)
    if sheet is not None:
        width, height = sheet.width_km, sheet.height_km
        east, north = lon / 360.0 * width, lat / 180.0 * height
        location = (f"{abs(east):,.0f} km {'east' if east >= 0 else 'west'}, "
                    f"{abs(north):,.0f} km {'north' if north >= 0 else 'south'} of the middle")
    else:
        location = f"{abs(lat):.1f}°{'N' if lat >= 0 else 'S'}, {abs(lon):.1f}°{'E' if lon >= 0 else 'W'}"
    place.update(lon=lon, lat=lat, location=location)
    mark_author_fields(place, ("lon", "lat", "location"))


def authored_pairs(before, after):
    """Describe-region ids and unique authored landmarks survive rank changes."""
    def index(rows):
        result = defaultdict(list)
        for slot, row in enumerate(rows, 1):
            if not isinstance(row, dict) or not ("custom_lore" in row or row.get("author_named")):
                continue
            region = (row.get("region_brief") or {}).get("id")
            key = ("region", region) if region else ("place", row.get("name"), row.get("kind"))
            result[key].append(f"P{slot}")
        return result

    old, new = index(before), index(after)
    known = {ident for ids in old.values() for ident in ids}
    pairs = {ids[0]: old[key][0] for key, ids in new.items() if len(ids) == len(old.get(key, ())) == 1}
    return known, pairs
