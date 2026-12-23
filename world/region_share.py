"""A region world's own map in everything it hands to players and readers.

The live player view and the player handout (world/player_handout.py), the
interactive page (world/interactive_map.py), the web map
(world/offline_web_map.py) and the website (world/world_website.py) are drawn
on the world's sheet by longitude and latitude. A region world's sheet is its
region (world/region_sheet.py), on the region's own Lambert plane, and its
places are the region's towns: the planet it lies on is out of sight.

:func:`home_map` is that sheet's geometry, or None for every other world,
which keeps the whole-world sheet.
"""

from __future__ import annotations

import math
import os
from typing import Any, Dict, Iterator, List, Mapping, Optional, Tuple

import numpy as np

#: The colour that stands where the party has not been.
COVERED = (11, 12, 15)

#: The page scripts' place on the sheet, as fractions of it, with ``data`` the
#: page's own record: the region's plane when ``data.frame`` is given, the
#: whole world's longitude and latitude otherwise; and the way back.
FRAME_JS = """
  function cvxAt(lon, lat, f) {
    if (!f) return [(lon + 180) / 360, (90 - lat) / 180];
    var r = Math.PI / 180, a = f.lat0 * r, b = lat * r, d = (lon - f.lon0) * r;
    var c = 1 + Math.sin(a) * Math.sin(b) + Math.cos(a) * Math.cos(b) * Math.cos(d);
    var k = f.radius_km * Math.sqrt(2 / Math.max(c, 1e-9));
    return [(k * Math.cos(b) * Math.sin(d) - f.x_min_km) / f.width_km,
      (f.y_max_km - k * (Math.cos(a) * Math.sin(b) - Math.sin(a) * Math.cos(b) * Math.cos(d))) / f.height_km];
  }
  function cvxFrom(u, v, f) {
    if (!f) return [u * 360 - 180, 90 - v * 180];
    var r = Math.PI / 180, a = f.lat0 * r, x = f.x_min_km + u * f.width_km, y = f.y_max_km - v * f.height_km;
    var p = Math.hypot(x, y), c = 2 * Math.asin(Math.min(1, p / (2 * f.radius_km)));
    if (p < 1e-9) return [f.lon0, f.lat0];
    var lat = Math.asin(Math.max(-1, Math.min(1, Math.cos(c) * Math.sin(a) + y * Math.sin(c) * Math.cos(a) / p)));
    var lon = f.lon0 + Math.atan2(x * Math.sin(c), p * Math.cos(a) * Math.cos(c) - y * Math.sin(a) * Math.sin(c)) / r;
    return [((lon + 540) % 360) - 180, lat / r];
  }
"""

#: The web map's deepest level on a region: 4,096 pixels across its longer
#: side, past which a region's own ground has nothing more to show.
MAX_LEVEL = 3
TILE = 512
#: The exports' groups for a region's places (world/interactive_map.py).
GROUPS = {"capital": "capital", "city": "seat", "town": "town", "castle": "town", "village": "town"}


class HomeMap:
    """A built region world's sheet: its plane and its pictures."""

    def __init__(self, world_dir: str, rid: str, level: str, frame: Mapping[str, Any]):
        self.dir, self.rid, self.level = world_dir, rid, level
        self.lat0, self.lon0 = float(frame["lat0"]), float(frame["lon0"])
        self.radius_km = float(frame["radius_km"])
        self.width_km = float(frame["width"]) * float(frame["cell_km"])
        self.height_km = float(frame["height"]) * float(frame["cell_km"])
        self.x_min_km, self.y_max_km = float(frame["x_min_km"]), float(frame["y_max_km"])

    def record(self) -> Dict[str, float]:
        """The plane as the pages' script reads it (``FRAME_JS``)."""
        return {key: getattr(self, key) for key in
                ("lat0", "lon0", "radius_km", "x_min_km", "y_max_km", "width_km", "height_km")}

    def at(self, lon: float, lat: float) -> Tuple[float, float]:
        """A place as fractions of the sheet from its north-west corner; off
        the region they lie outside 0 to 1."""
        from .region_worlds import forward_laea
        x, y = forward_laea(self.lat0, self.lon0, float(lat), float(lon), self.radius_km)
        return (float(x) - self.x_min_km) / self.width_km, (self.y_max_km - float(y)) / self.height_km

    def holds(self, lon: Any, lat: Any) -> bool:
        try:
            u, v = self.at(lon, lat)
        except (TypeError, ValueError):
            return False
        return 0.0 <= u <= 1.0 and 0.0 <= v <= 1.0

    def ground(self, u: np.ndarray, v: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        """Longitude and latitude of every crossing of the fractions ``u``
        (across) and ``v`` (down)."""
        from .region_worlds import inverse_laea
        lat, lon = inverse_laea(self.lat0, self.lon0, self.x_min_km + np.asarray(u)[None, :] * self.width_km,
                                self.y_max_km - np.asarray(v)[:, None] * self.height_km, self.radius_km)
        return lon, lat

    def size(self, longer: int) -> Tuple[int, int]:
        """The picture's width and height with its longer side ``longer``."""
        k = longer / max(self.width_km, self.height_km)
        return max(1, round(self.width_km * k)), max(1, round(self.height_km * k))

    def picture(self, view: str, longer: int, marks: Optional[Mapping[str, Any]] = None):
        """The region's sheet in ``view``, its longer side ``longer`` pixels,
        with the roads, borders and places of ``marks`` over it."""
        from PIL import Image
        from .region_sheet import _draw_marks, compose
        sheet = compose(self.dir, self.rid, self.level, view, longer).convert("RGBA")
        image = Image.new("RGBA", sheet.size, (0, 0, 0, 255))
        image.alpha_composite(sheet)
        if marks:
            _draw_marks(image, marks)
        return image.convert("RGB")

    def marks(self, campaign: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
        """The region's peoples as drawn on its sheet. For a campaign's players
        only what it shows them: the places they know (never one under the
        fog), and the roads and borders once their categories are shown."""
        from .region_peoples import read
        peoples = read(self.dir, self.rid, self.level) or {}
        if campaign is None:
            return dict(peoples)
        from . import campaign_fog
        from .player_handout import visible
        shown = set(campaign.get("visible_lore_categories") or [])
        known = {row["id"] for row in own_places(self.dir) if visible(row, campaign)}
        places = [row for row in peoples.get("places") or []
                  if (row["id"] in known or (row["class"] in ("village", "hamlet") and "settlements" in shown))
                  and campaign_fog.visible(campaign.get("fog"), row["lon"], row["lat"], self.radius_km)]
        return {"places": places,
                "roads": peoples.get("roads") if "roads" in shown else [],
                "crossings": peoples.get("crossings") if "roads" in shown else [],
                "divisions": peoples.get("divisions") if "provinces" in shown else []}

    def levels(self, top: int) -> List[Dict[str, int]]:
        """The web map's levels: each picture's size and its tiles."""
        rows = []
        for level in range(min(top, MAX_LEVEL) + 1):
            width, height = self.size(TILE * 2 ** level)
            rows.append({"width": width, "height": height,
                         "columns": math.ceil(width / TILE), "rows": math.ceil(height / TILE)})
        return rows

    def tiles(self, layers: Mapping[str, Any], top: int, campaign: Optional[Mapping[str, Any]],
              suffix: str, watch: Any = None) -> Iterator[Tuple[str, bytes]]:
        """Every tile of the web map, as (path in the archive, encoded bytes)."""
        from .offline_web_map import _encoded
        fog = (campaign or {}).get("fog") or {}
        fog = fog if fog.get("enabled") else None
        marks = self.marks(campaign)
        rows = self.levels(top)
        if watch is not None:
            watch.begin(len(layers) * len(rows), 1, 0)
        for layer in layers:
            for level, row in enumerate(rows):
                image = self.picture(layer, max(row["width"], row["height"]), marks)
                if image.size != (row["width"], row["height"]):
                    from PIL import Image
                    image = image.resize((row["width"], row["height"]), Image.Resampling.LANCZOS)
                if fog:
                    image = self.concealed(image, fog, self.radius_km)
                for y in range(row["rows"]):
                    for x in range(row["columns"]):
                        box = (x * TILE, y * TILE, min(row["width"], (x + 1) * TILE),
                               min(row["height"], (y + 1) * TILE))
                        yield f"tiles/{layer}/{level}/{x}/{y}.{suffix}", _encoded(image.crop(box), bool(fog))
                if watch is not None:
                    watch.picture()

    def concealed(self, image, fog: Mapping[str, Any], radius_km: float):
        """The picture with everything under the campaign's fog blacked out.
        Each pixel is taken whole from one the party has seen, never mixed
        with a covered neighbour."""
        from PIL import Image
        from . import campaign_fog
        width, height = image.size
        lon, lat = self.ground((np.arange(width) + 0.5) / width, (np.arange(height) + 0.5) / height)
        seen = campaign_fog.raster_visibility(fog, width, height, radius_km, longitudes=lon, latitudes=lat)
        pixels = np.asarray(image.convert("RGB")).copy()
        pixels[~seen] = COVERED
        return Image.fromarray(pixels)

    @staticmethod
    def seen_box(image) -> Optional[List[int]]:
        """The part of a :meth:`concealed` picture the party has seen, with
        some room round it, in pixels (left, top, right, bottom): where the
        players' page opens. None where nothing or nearly all of it shows."""
        seen = (np.asarray(image) != COVERED).any(axis=2)
        rows, cols = np.flatnonzero(seen.any(axis=1)), np.flatnonzero(seen.any(axis=0))
        if not rows.size:
            return None
        width, height = image.size
        room = 0.15 * max(rows[-1] - rows[0] + 1, cols[-1] - cols[0] + 1)
        box = [int(max(cols[0] - room, 0)), int(max(rows[0] - room, 0)),
               int(min(cols[-1] + 1 + room, width)), int(min(rows[-1] + 1 + room, height))]
        return None if box[2] - box[0] > 0.8 * width or box[3] - box[1] > 0.8 * height else box


def home_map(world_dir: str) -> Optional[HomeMap]:
    """The sheet of a built region world, or None. A disc keeps its own way of
    measuring its map and is left out."""
    from .disc_worlds import disc_of
    from .region_views import frame_fields
    from .region_worlds import home, home_peoples_file
    files = home_peoples_file(world_dir)
    if not files or not os.path.isfile(os.path.join(world_dir, files[0])) or disc_of(world_dir) is not None:
        return None
    record = home(world_dir)
    rid, level = str(record["region"]), str(record["level"])
    try:
        return HomeMap(world_dir, rid, level, frame_fields(world_dir, rid, level))
    except (KeyError, ValueError, OSError):
        return None


def own_places(world_dir: str) -> List[Dict[str, Any]]:
    """The region's capital, towns and castles as map features, named by the
    campaign's place categories (world/lore_map.py)."""
    from .manifest import read_json
    from .region_worlds import home_peoples_file
    files = home_peoples_file(world_dir)
    peoples = (read_json(os.path.join(world_dir, files[0]), {}) or {}) if files else {}
    rows = []
    for row in peoples.get("places") or []:
        if row.get("class") not in ("capital", "city", "town", "castle") or row.get("lat") is None:
            continue
        category = "capitals" if row["class"] == "capital" else "ports" if row.get("port") else "settlements"
        rows.append({"id": str(row["id"]), "name": str(row["name"]), "category": category, "class": row["class"],
                     "lat": float(row["lat"]), "lon": float(row["lon"]),
                     "population": int(row.get("population") or 0)})
    return rows


#: Map features that belong to the planet's own towns, realms and roads: a
#: region has its own.
_PLANET_CATEGORIES = frozenset({"capitals", "ports", "settlements", "markets", "regiments", "passes",
                                "provinces", "realm_borders", "roads", "sea_lanes", "railways",
                                "river_services", "walls", "route_sites", "religions", "cultures"})


def features(world_dir: str, overlay: Mapping[str, Any], sheet: HomeMap) -> List[Dict[str, Any]]:
    """What a region world's players' map may show: the region's own places,
    and of the world's other features those that lie in the region."""
    own = own_places(world_dir)
    return own + [dict(row) for row in overlay.get("features") or []
                  if row.get("category") not in _PLANET_CATEGORIES
                  and sheet.holds(row.get("lon"), row.get("lat"))]
