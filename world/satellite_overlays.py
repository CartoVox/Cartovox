"""The Satellite look's night side, town lights and edge glow.

Layers laid over the Satellite look's sheet, as its clouds are
(world/satellite_clouds.py): derived pictures, turned and projected as the
sheet is, never saved; ``world_data.npz`` is only read.

* **Night** is the hemisphere facing away from the world's own sun on the
  season's date at the author's hour (local solar time on the prime
  meridian). The sun is placed by the Sky & planet explorer's geometry
  (``sky_observatory.sun_direction``: the saved orbit, tilt, spin and a
  fixed sun where the world has one), so the two always agree. The ground
  darkens through a soft twilight band from the sun's rim on the horizon
  to the end of nautical twilight (12° below), with a faint warm dusk along
  the terminator. On the moon of a giant the host's eclipse puts the day
  out, and the host's reflected light lifts the near side's night to the
  twilight it matches (``exomoon.ground_light``).
* **Town lights** come on as it darkens: every saved settlement, its glow
  sized and brightened by its residents. They are what the world knows of
  them, best first: the saved number; the people of the city the author
  planned there in the city builder; a Population field on an imported lore
  record merged with the town; and otherwise Settlement Studio's design
  estimate by tier, raised or lowered within the tier by how the town ranks
  among its tier on the ground it was placed for (``town_residents``), so
  two towns of one tier rarely glow alike. Roads are faint threads between
  them. Light is an illustration of where people live, not a model of
  lighting.
* **Edge glow** is a thin atmosphere at the limb of the curved projections
  (Equal Earth and the like), and a soft vignette on the rectangular ones.
"""
from __future__ import annotations

import bisect
from collections import OrderedDict
import hashlib
import io
import math
import os
import re
import threading
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

OVERLAY_VERSION = 2
#: Width of the equirectangular night sheet; height is half.
SHEET_WIDTH = 2048
#: The sun's elevation (degrees) at which the ground is fully lit, and at
#: which it is fully night (the end of nautical twilight).
TWILIGHT_DAY_DEG = 0.8
TWILIGHT_NIGHT_DEG = -12.0
#: How dark full night is drawn, and its colour: the ground stays faintly
#: readable, as a moonlit orbital picture's does.
NIGHT_OPACITY = 0.8
NIGHT_RGB = (4.0, 8.0, 22.0)
#: The warm band along the terminator: its width (degrees of sun elevation)
#: and strength.
DUSK_WIDTH_DEG = 3.5
DUSK_OPACITY = 0.1
DUSK_RGB = (255.0, 146.0, 84.0)
#: Town light colour (sodium-warm), and how dark it must be before towns
#: are lit (a share of full night).
LIGHT_RGB = (255.0, 205.0, 132.0)
LIGHTS_ON = (0.25, 0.85)
#: A settlement's glow: radius (pixels of the 2048 sheet) and brightness by
#: residents. A village is a pinprick, a great city a smudge.
LIGHT_RADIUS_PX = (0.7, 0.85, 0.36)
LIGHT_RADIUS_MAX_PX = 7.0
LIGHT_BRIGHTNESS = (0.32, 0.17, 250.0)
#: A town with no number of its own is lit as its tier's design estimate
#: divided or multiplied by up to this, by its standing among the tier: the
#: best-placed town of a tier is lit as twice the tier's figure, the worst
#: as half, so a great town never outshines a modest regional centre much.
TIER_SPREAD = 2.0
#: What a port adds to a town's standing (its ground's suitability, 0-1).
PORT_STANDING = 0.1
#: Custom fields of an imported lore record that say how many live there.
LORE_POPULATION_FIELDS = ("population", "people", "inhabitants", "residents")
#: Roads, as faint threads.
ROAD_BRIGHTNESS = 0.16
#: The edge layer: drawn this wide, with this share of its width as margin
#: on every side so the glow can spread beyond the sheet's own box.
EDGE_WIDTH = 1024
EDGE_MARGIN = 0.04
EDGE_GLOW_PX = 9.0
EDGE_GLOW_OPACITY = 0.55
EDGE_RIM_OPACITY = 0.22
EDGE_RGB = (150.0, 192.0, 255.0)
VIGNETTE_OPACITY = 0.32
#: Projections with no sky around the world: they take the vignette.
RECTANGULAR = ("equirectangular", "mercator")

#: What a night picture is drawn from.
DEPENDENCIES = ("world_data.npz", "world_config.json", "sky_scenario.json",
                "world_summary.json", "world_lore.json", "transport_source.json",
                "world_features.geojson", "lore_merges.json")
_LOCK = threading.Lock()
_KEPT: "OrderedDict[tuple, bytes]" = OrderedDict()
KEPT = 8
#: Rows of the night sheet drawn at once (bounds the memory).
NIGHT_BAND_ROWS = 128


def revision(world_dir):
    """Names this world's night inputs; any change draws the night again.

    The cities the author planned and the lore merged with towns are inputs
    too: they size the lights.
    """
    from .city_world import index_stamp
    from .freshness import digest, input_stamp, stat_stamp
    lore = [list(stat_stamp(path)) for path in _merged_lore_files(world_dir)]
    return digest({"night": OVERLAY_VERSION, "inputs": input_stamp(world_dir, DEPENDENCIES),
                   "cities": [list(row) for row in index_stamp(world_dir)], "lore": lore})[:24]


def normalise_hour(value, day_hours):
    try:
        hour = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("hour must be a number") from exc
    if not math.isfinite(hour) or not 0.0 <= hour <= float(day_hours):
        raise ValueError(f"hour must be between 0 and {float(day_hours):g}")
    return round(hour % float(day_hours), 3)


def _keep(key, body):
    with _LOCK:
        _KEPT[key] = body
        while len(_KEPT) > KEPT:
            _KEPT.popitem(last=False)
    return body


def _kept(key):
    with _LOCK:
        if key in _KEPT:
            _KEPT.move_to_end(key)
            return _KEPT[key]
    return None


# ---------------------------------------------------------------------------
# Night
# ---------------------------------------------------------------------------

def sun_elevation(lat_deg, lon_deg, sun):
    """The sun's elevation (degrees) seen from each latitude/longitude, for a
    substellar unit vector ``sun`` in the planet's frame."""
    lat = np.deg2rad(np.asarray(lat_deg, dtype=np.float64))
    lon = np.deg2rad(np.asarray(lon_deg, dtype=np.float64))
    dot = np.cos(lat) * (np.cos(lon) * sun[0] + np.sin(lon) * sun[1]) + np.sin(lat) * sun[2]
    return np.rad2deg(np.arcsin(np.clip(dot, -1.0, 1.0)))


def darkness(elevation_deg):
    """0 in daylight to 1 at full night, eased through twilight."""
    t = np.clip((TWILIGHT_DAY_DEG - np.asarray(elevation_deg, dtype=np.float64))
                / (TWILIGHT_DAY_DEG - TWILIGHT_NIGHT_DEG), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def dusk(elevation_deg):
    """0-1 the warm band along the terminator."""
    elevation = np.asarray(elevation_deg, dtype=np.float64)
    return np.exp(-((elevation + 3.0) / DUSK_WIDTH_DEG) ** 2)


def _city_merges(world_dir):
    """Imported lore pages merged with the world's towns: (batch, page, town id)."""
    from .lore_merges import _read
    out = []
    for name, value in _read(world_dir)["merges"].items():
        entity = str(value.get("entity") or "")
        if entity.startswith("cities:") and ":" in name:
            batch_id, page_id = name.split(":", 1)
            out.append((batch_id, page_id, entity[len("cities:"):]))
    return out


def _merged_lore_files(world_dir):
    """The import files a town's lore population is read from."""
    from .lore_import import batch_folder
    if not os.path.isfile(os.path.join(world_dir, "lore_merges.json")):
        return []
    paths = []
    for batch_id in sorted({batch for batch, _page, _town in _city_merges(world_dir)}):
        try:
            folder = batch_folder(world_dir, batch_id)
        except ValueError:
            continue
        paths += [str(folder / ".import" / "report.json"), str(folder / ".import" / "records.json")]
    return paths


#: A number of people as an author writes one: "900", "12,000", "12 000" (any
#: space between the thousands), "about 5k", "2.5 million".
_PEOPLE = re.compile(r"(\d{1,3}(?:[,\u00a0\u202f ]\d{3})+|\d+)(\.\d+)?\s*(k|thousand|m|million)?\b",
                     re.IGNORECASE)


def people_written(value):
    """The number of people a lore field says, or None when it says none."""
    text = ", ".join(str(part) for part in value) if isinstance(value, (list, tuple)) else str(value or "")
    found = _PEOPLE.search(text)
    if found is None:
        return None
    people = float(re.sub(r"[,\u00a0\u202f ]", "", found.group(1)) + (found.group(2) or ""))
    scale = (found.group(3) or "").casefold()
    people *= 1e3 if scale in ("k", "thousand") else 1e6 if scale in ("m", "million") else 1.0
    return people if math.isfinite(people) and people > 0 else None


def _lore_residents(world_dir):
    """The people an author's imported lore gives each town, by its id: a
    Population (or People, Inhabitants, Residents) field on a record merged
    with the town (world/lore_merges.py)."""
    from .lore_import import batch_folder, report_at
    if not os.path.isfile(os.path.join(world_dir, "lore_merges.json")):
        return {}
    reports, out = {}, {}
    for batch_id, page_id, town in _city_merges(world_dir):
        if batch_id not in reports:
            try:
                reports[batch_id] = report_at(batch_folder(world_dir, batch_id))
            except (OSError, ValueError, KeyError):
                reports[batch_id] = None        # a trashed or missing batch says nothing
        report = reports[batch_id]
        if report is None or page_id not in report.get("selected", []):
            continue
        page = next((row for row in report["pages"] if row.get("id") == page_id), None)
        for key, value in ((page or {}).get("fields") or {}).items():
            if str(key).strip().casefold() in LORE_POPULATION_FIELDS:
                people = people_written(value)
                if people is not None:
                    out[town] = people
                    break
    return out


def _planned_residents(world_dir):
    """The people of each city the author planned in the city builder, by
    its place's id: those placed in it, or its target before any are."""
    from .city_document import listing
    out = {}
    for row in listing(world_dir):
        people = int(row.get("population") or 0) or int(row.get("target") or 0)
        if people > 0:
            out[str(row.get("place_id") or row["id"])] = float(people)
    return out


def _standing(row):
    """How well a town was placed among its tier: the suitability of its
    ground, and more for a port. None when the row keeps no suitability."""
    try:
        suitability = float(row.get("suitability"))
    except (TypeError, ValueError):
        return None
    if not math.isfinite(suitability):
        return None
    return suitability + (PORT_STANDING if row.get("port") else 0.0)


def _hashed_share(key):
    """A stable 0-1 share for a town the world gives nothing to rank by."""
    return int.from_bytes(hashlib.sha256(str(key).encode()).digest()[:8], "big") / 2.0 ** 64


def _standing_shares(places):
    """Each place's standing within its tier as a 0-1 share, by place
    index: its mid-rank among the tier, so tied places share one. A tier
    with nothing to rank its places by (no suitability, or all alike), and a
    place with none, takes a stable hash of its id instead."""
    tiers = {}
    for index, (tier, _key, _standing) in enumerate(places):
        tiers.setdefault(tier, []).append(index)
    shares = {}
    for members in tiers.values():
        ranked = sorted(places[index][2] for index in members if places[index][2] is not None)
        varied = len(ranked) > 1 and ranked[0] != ranked[-1]
        for index in members:
            standing = places[index][2]
            if not varied or standing is None:
                shares[index] = _hashed_share(places[index][1])
                continue
            below = bisect.bisect_left(ranked, standing)
            level = bisect.bisect_right(ranked, standing) - below
            shares[index] = (below + 0.5 * level) / len(ranked)
    return shares


def town_residents(world_dir, rows, seats):
    """The people each settlement row is lit for, and where the number came
    from, best first: ``saved`` (the row's own population), ``city plan``,
    ``lore`` and, for a town the world keeps no number for, ``standing``:
    its tier's design estimate (a realm capital's that of a capital) scaled
    by up to ``TIER_SPREAD`` either way by its standing in the tier."""
    from .settlement_context import DESIGN_POPULATION, DESIGN_POPULATION_DEFAULT
    planned = _planned_residents(world_dir)
    written = _lore_residents(world_dir)
    places = []
    for row in rows:
        capital = row.get("tier") == "Capital" or str(row.get("id")) in seats
        places.append(("Capital" if capital else row.get("tier"), str(row.get("id")), _standing(row)))
    shares = _standing_shares(places)
    out = []
    for index, row in enumerate(rows):
        key = places[index][1]
        try:
            saved = float(row.get("population") or 0.0)
        except (TypeError, ValueError):
            saved = 0.0
        if math.isfinite(saved) and saved > 0:
            out.append((saved, "saved"))
        elif key in planned:
            out.append((planned[key], "city plan"))
        elif key in written:
            out.append((written[key], "lore"))
        else:
            design = float(DESIGN_POPULATION.get(places[index][0], DESIGN_POPULATION_DEFAULT))
            out.append((design * TIER_SPREAD ** (2.0 * shares[index] - 1.0), "standing"))
    return out


def town_lights(world_dir):
    """Every saved settlement as a light: ``{"lat", "lon", "residents",
    "source", "capital"}``, biggest first (``town_residents`` says where
    each number comes from)."""
    from .manifest import read_json
    from .provinces import capitals
    from .settlement_context import settlement_records
    summary, rows = settlement_records(world_dir)
    try:
        seats = set(capitals(read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}, summary))
    except (KeyError, TypeError, ValueError):
        seats = set()
    placed = []
    for row in rows:
        try:
            lat, lon = float(row["lat"]), float(row["lon"])
        except (KeyError, TypeError, ValueError):
            continue
        if math.isfinite(lat) and math.isfinite(lon):
            placed.append((row, lat, lon))
    sized = town_residents(world_dir, [row for row, _lat, _lon in placed], seats)
    lights = []
    for (row, lat, lon), (residents, source) in zip(placed, sized):
        capital = row.get("tier") == "Capital" or str(row.get("id")) in seats
        lights.append({"lat": lat, "lon": lon, "residents": residents, "source": source,
                       "capital": capital})
    lights.sort(key=lambda light: -light["residents"])
    return lights


def light_size(residents):
    """(radius in pixels of the 2048 sheet, brightness 0-1) of a town's glow."""
    base, per, power = LIGHT_RADIUS_PX
    radius = min(LIGHT_RADIUS_MAX_PX, base + per * (max(float(residents), 1.0) / 1000.0) ** power)
    floor, per_decade, reference = LIGHT_BRIGHTNESS
    brightness = float(np.clip(floor + per_decade * math.log10(max(float(residents), 1.0) / reference),
                               0.2, 1.0))
    return radius, brightness


def _roads(world_dir):
    """The saved roads as runs of (lon, lat) points."""
    from .transport_facts import saved_transport_features, transport_kind
    out = []
    for feature in saved_transport_features(world_dir):
        if transport_kind(feature) != "road":
            continue
        geometry = feature.get("geometry") or {}
        coords = geometry.get("coordinates") or []
        runs = coords if geometry.get("type") == "MultiLineString" else [coords]
        for run in runs:
            points = [(float(p[0]), float(p[1])) for p in run if len(p) >= 2]
            if len(points) >= 2:
                out.append(points)
    return out


def light_field(lights, roads, width, height, *, sheet=None, minimum_radius=0.0):
    """Where the lights are, 0-1 on the native sheet (H, W).

    On a globe, a light widens toward the poles. Planar worlds use frame
    degrees for placement and follow their own edge rules.
    """
    scale = width / SHEET_WIDTH
    wrap_x = sheet is None or sheet.wraps
    wrap_y = sheet is not None and sheet.wraps_y
    field = np.zeros((height, width), dtype=np.float32)
    for light in lights:
        radius, brightness = light_size(light["residents"])
        radius = max(radius * scale, minimum_radius)
        x = (light["lon"] + 180.0) / 360.0 * width
        y = (90.0 - light["lat"]) / 180.0 * height
        # Round on the ground: wider in pixels toward the poles.
        stretch = 1.0 / max(math.cos(math.radians(light["lat"])), 0.125) if sheet is None else 1.0
        reach_y = int(math.ceil(radius * 2.5))
        reach_x = int(math.ceil(radius * 2.5 * stretch))
        rows = np.arange(int(y) - reach_y, int(y) + reach_y + 1)
        cols = np.arange(int(x) - reach_x, int(x) + reach_x + 1)
        if not wrap_y:
            rows = rows[(rows >= 0) & (rows < height)]
        if not wrap_x:
            cols = cols[(cols >= 0) & (cols < width)]
        if not rows.size or not cols.size:
            continue
        dy = (rows + 0.5 - y)[:, None] / radius
        dx = (cols + 0.5 - x)[None, :] / (radius * stretch)
        glow = brightness * (np.exp(-(dx * dx + dy * dy)) + 0.6 * np.exp(-4.0 * (dx * dx + dy * dy)))
        np.add.at(field, (rows[:, None] % height, cols[None, :] % width), glow.astype(np.float32))
    if roads:
        threads = Image.new("L", (width, height), 0)
        pen = ImageDraw.Draw(threads)
        for run in roads:
            pixels = [((lon + 180.0) / 360.0 * width, (90.0 - lat) / 180.0 * height) for lon, lat in run]
            for (x0, y0), (x1, y1) in zip(pixels, pixels[1:]):
                # A step across the date line is the road going round, not
                # a line across the whole sheet.
                if (wrap_x and abs(x1 - x0) > width / 2
                        or wrap_y and abs(y1 - y0) > height / 2):
                    continue
                pen.line([(x0, y0), (x1, y1)], fill=255, width=1)
        threads = threads.filter(ImageFilter.GaussianBlur(0.6 * max(scale, 0.5)))
        field += np.asarray(threads, dtype=np.float32) * (ROAD_BRIGHTNESS / 255.0)
    # Overlapping glows saturate rather than clip.
    return 1.0 - np.exp(-1.6 * field)


def saved_light_field(world_dir, width, height, *, sheet=None, minimum_radius=0.0):
    """Saved town and road lights before any day/night shading is applied."""
    return light_field(town_lights(world_dir), _roads(world_dir), width, height,
                       sheet=sheet, minimum_radius=minimum_radius)


def night_sheet(world_dir, season, hour, width=SHEET_WIDTH):
    """The equirectangular night layer as RGBA pixels (H, W, 4), uint8.

    The season's date (Weather Year's day for it) at ``hour`` of the world's
    day on the prime meridian. Drawn a band of rows at a time; only the
    lights are a whole sheet.
    """
    from .exomoon import enabled as is_exomoon, ground_light
    from .satellite_clouds import normalise_season, season_day
    from .sky_observatory import saved_sky, sun_direction, unit
    season = normalise_season(season)
    cfg, setup = saved_sky(world_dir)
    hour = normalise_hour(hour, cfg.day_length_hours)
    sun = sun_direction(cfg, setup, season_day(world_dir, season) or 0.0, hour)
    from .planet_ring import light_for_sheet
    paired_light = light_for_sheet(world_dir)
    phase = .25 + (season_day(world_dir, season) or 0.0) / cfg.year_length_days if paired_light else 0
    moon = is_exomoon(cfg)
    height = width // 2
    lit_all = saved_light_field(world_dir, width, height)
    lat_all = 90.0 - (np.arange(height) + 0.5) * 180.0 / height
    lon = -180.0 + (np.arange(width) + 0.5) * 360.0 / width
    # A disc's sun rides over its climate's latitudes (world/disc_shape.py
    # climate_lat_deg), as its own map's night does (world/frame_weather.py
    # night_png): the globe it is built on lights the same ground the disc
    # does. Every other world reads its own latitudes.
    from .disc_shape import climate_lat_deg
    sun_lat = np.asarray(climate_lat_deg(lat_all, cfg), dtype=float)
    out = np.empty((height, width, 4), dtype=np.uint8)
    for top in range(0, height, NIGHT_BAND_ROWS):
        rows = slice(top, top + NIGHT_BAND_ROWS)
        elevation = sun_elevation(sun_lat[rows][:, None], lon[None, :], sun)
        if moon:
            # A moon's host eclipses its daylight and lights its near
            # side's nights to the host's phase (world/exomoon.py).
            elevation = ground_light(cfg, unit(lat_all[rows][:, None], lon[None, :]),
                                     sun, elevation)[0]
        night_pixels(elevation, lit_all[rows], out[rows])
        if paired_light:
            paired_light.shade_overlay(out[rows], lat_all[rows, None], lon[None, :], sun, phase)
    return out


def night_pixels(elevation, lights, out):
    """The night over ground where the sun stands ``elevation`` degrees,
    with the ``lights`` (0-1) there coming on as it darkens, written into
    ``out`` (RGBA uint8, the same shape)."""
    night, dusk_rgb, light_rgb = (np.array(c, np.float32) for c in (NIGHT_RGB, DUSK_RGB, LIGHT_RGB))
    on_low, on_high = LIGHTS_ON
    dark = darkness(elevation).astype(np.float32)
    band = (dusk(elevation) * (1.0 - dark)).astype(np.float32)
    shown = np.clip((dark - on_low) / (on_high - on_low), 0.0, 1.0)
    lit = lights * (shown * shown * (3.0 - 2.0 * shown))
    shade = NIGHT_OPACITY * dark
    warm = DUSK_OPACITY * band
    base = shade + warm * (1.0 - shade)
    # Lights over the darkened ground, both over the sheet.
    alpha = lit + base * (1.0 - lit)
    under = night * shade[..., None] + dusk_rgb * (warm * (1.0 - shade))[..., None]
    rgb = ((light_rgb * lit[..., None] + under * (1.0 - lit)[..., None])
           / np.maximum(alpha, 1e-6)[..., None])
    out[..., :3] = np.clip(rgb, 0, 255)
    out[..., 3] = np.clip(alpha * 255.0, 0, 255)
    return out


def _projected(pixels, projection, centre_lon):
    from .presentation import normalise_projection, project_image, turn_source
    image = Image.fromarray(pixels, "RGBA")
    projection = normalise_projection(projection)
    return project_image(turn_source(image, centre_lon), projection)


def _webp(image):
    body = io.BytesIO()
    image.save(body, format="WEBP", quality=84, method=2)
    return body.getvalue()


def _centre(centre_lon):
    return ((float(centre_lon) + 180.0) % 360.0 + 360.0) % 360.0 - 180.0


def night_layer(world_dir, season, hour, *, projection="equirectangular", centre_lon=0.0):
    """The night picture as served: WebP bytes, in the map's projection."""
    from .presentation import normalise_projection
    projection = normalise_projection(projection)
    centre = _centre(centre_lon)
    key = ("night", os.path.realpath(world_dir), revision(world_dir), str(season),
           round(float(hour), 3), projection, round(centre, 3))
    kept = _kept(key)
    if kept is not None:
        return kept
    return _keep(key, _webp(_projected(night_sheet(world_dir, season, hour), projection, centre)))


def night_summary(world_dir, season):
    """What the night side is drawn for: the season's date, the day's length,
    whether the sun stands still, and how many towns are lit."""
    from .satellite_clouds import normalise_season, season_day
    from .sky_observatory import saved_sky
    season = normalise_season(season)
    cfg, setup = saved_sky(world_dir)
    day = season_day(world_dir, season)
    return {"available": True, "day_of_year": day,
            "day_length_hours": float(cfg.day_length_hours),
            "fixed_sun": cfg.illumination_mode == "fixed",
            "towns": len(town_lights(world_dir)),
            "subsolar": subsolar_points(cfg, setup, day or 0.0)}


#: The hours of a day the night can be drawn for: the Satellite look's hour
#: slider steps a 48th of the world's day (web/map-satellite.js HOUR_STEPS).
HOUR_STEPS = 48


def subsolar_points(cfg, setup, day, steps=HOUR_STEPS):
    """Where the sun stands overhead at each step of the world's day, as
    [latitude, longitude] in degrees: the Planet turns its sunlit side to
    the same sun the night picture is drawn for."""
    from .sky_observatory import sun_direction
    points = []
    for step in range(steps):
        sun = sun_direction(cfg, setup, day, step * float(cfg.day_length_hours) / steps)
        latitude = math.degrees(math.asin(max(-1.0, min(1.0, float(sun[2])))))
        longitude = math.degrees(math.atan2(float(sun[1]), float(sun[0])))
        points.append([round(latitude, 3), round(longitude, 3)])
    return points


# ---------------------------------------------------------------------------
# The season's snow
# ---------------------------------------------------------------------------

#: The Satellite look's ground carries only the snow that lies all year
#: (world/satellite.py). The season's own snow is this layer: the saved
#: snow reflection proxy for the season beyond the year's least, as a
#: share of the ground it could still cover, drawn this colour and at most
#: this opaque, so the relief under it still reads.
SNOW_RGB = (238.0, 242.0, 246.0)
SNOW_OPACITY = 0.86


def season_snow(world_dir, season):
    """The season's snow beyond the year's least (0-1, on the native grid,
    land only), or None when the world saves no seasonal snow."""
    from .freshness import stat_stamp
    from .satellite_clouds import normalise_season
    path = os.path.realpath(os.path.join(world_dir, "world_data.npz"))
    return _season_snow(path, stat_stamp(path), normalise_season(season))


@lru_cache(maxsize=4)
def _season_snow(path, stamp, season):
    del stamp
    from .snow_reflection import SEASONS, saved_reflection
    with np.load(path, allow_pickle=False) as data:
        land = np.asarray(data["land"], dtype=bool)
        try:
            stack = saved_reflection(data, land.shape)
        except ValueError:
            return None
    if stack is None or stack.shape[0] != len(SEASONS) or season not in SEASONS:
        return None
    stack = np.asarray(stack, dtype=np.float32)
    least = stack.min(axis=0)
    extra = np.clip((stack[SEASONS.index(season)] - least) / np.maximum(1.0 - least, 1e-3), 0.0, 1.0)
    extra = (extra * land).astype(np.float32)
    extra.setflags(write=False)
    return extra


def snow_sheet(world_dir, season, width=SHEET_WIDTH):
    """The equirectangular snow layer as RGBA pixels (H, W, 4), uint8:
    transparent everywhere when the world saves no seasonal snow."""
    extra = season_snow(world_dir, season)
    height = width // 2
    out = np.zeros((height, width, 4), dtype=np.uint8)
    if extra is None or not extra.any():
        return out
    # Drawn smooth between cells, as the sheet's own ground is.
    cover = np.asarray(Image.fromarray(extra, "F").resize((width, height), Image.Resampling.BILINEAR),
                       dtype=np.float32)
    out[..., :3] = np.array(SNOW_RGB, dtype=np.float32)
    out[..., 3] = np.clip(np.clip(cover, 0.0, 1.0) * SNOW_OPACITY * 255.0, 0, 255)
    return out


def snow_layer(world_dir, season, *, projection="equirectangular", centre_lon=0.0):
    """The season's snow as served: WebP bytes, in the map's projection."""
    from .freshness import stat_stamp
    from .presentation import normalise_projection
    from .satellite_clouds import normalise_season
    projection = normalise_projection(projection)
    centre = _centre(centre_lon)
    path = os.path.realpath(os.path.join(world_dir, "world_data.npz"))
    key = ("snow", path, tuple(stat_stamp(path)), normalise_season(season), projection, round(centre, 3))
    kept = _kept(key)
    if kept is not None:
        return kept
    return _keep(key, _webp(_projected(snow_sheet(world_dir, season), projection, centre)))


def snow_summary(world_dir, season):
    """Whether the world keeps seasonal snow, and the share of its land the
    season's snow covers beyond the year's least."""
    extra = season_snow(world_dir, season)
    if extra is None:
        return {"available": False}
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        land = np.asarray(data["land"], dtype=bool)
    share = float((extra[land] > 0.5).mean()) if land.any() else 0.0
    return {"available": True, "land_share": round(share, 4)}


# ---------------------------------------------------------------------------
# Edge glow
# ---------------------------------------------------------------------------

def edge_sheet(projection, width=EDGE_WIDTH, *, palette="earth"):
    """The limb glow (curved projections) or vignette (rectangular ones) as
    RGBA pixels, the sheet's box plus ``EDGE_MARGIN`` of its width all round,
    and that margin in pixels."""
    from .presentation import normalise_projection, project_image
    from .planet_palette import tint
    from .satellite import blur
    projection = normalise_projection(projection)
    if projection in RECTANGULAR:
        # The box's own shape: a world map with no sky around it.
        source = Image.new("RGBA", (width, width // 2), (255, 255, 255, 255))
        box = project_image(source, projection) if projection != "equirectangular" else source
        h, w = box.size[1], box.size[0]
        margin = int(round(EDGE_MARGIN * w))
        y = (np.arange(h) + 0.5) / h * 2.0 - 1.0
        x = (np.arange(w) + 0.5) / w * 2.0 - 1.0
        r = np.sqrt(x[None, :] ** 2 + y[:, None] ** 2) / math.sqrt(2.0)
        t = np.clip((r - 0.55) / 0.45, 0.0, 1.0)
        alpha = np.zeros((h + 2 * margin, w + 2 * margin), np.float32)
        alpha[margin:margin + h, margin:margin + w] = VIGNETTE_OPACITY * t * t * (3.0 - 2.0 * t)
        out = np.zeros(alpha.shape + (4,), np.uint8)
        out[..., 3] = np.clip(alpha * 255.0, 0, 255)
        return out, margin
    source = Image.new("RGBA", (width, width // 2), (255, 255, 255, 255))
    shape = np.asarray(project_image(source, projection).getchannel("A"), dtype=np.float32) / 255.0
    h, w = shape.shape
    margin = int(round(EDGE_MARGIN * w))
    inside = np.zeros((h + 2 * margin, w + 2 * margin), np.float32)
    inside[margin:margin + h, margin:margin + w] = shape
    spread = blur(inside, EDGE_GLOW_PX * width / EDGE_WIDTH)
    # Outside the limb the air glows, fading outward; just inside, a thin
    # haze where the eye looks through the most atmosphere.
    outer = np.clip(2.0 * spread, 0.0, 1.0) ** 1.6 * (1.0 - inside) * EDGE_GLOW_OPACITY
    rim = np.clip(1.0 - blur(inside, 0.35 * EDGE_GLOW_PX * width / EDGE_WIDTH), 0.0, 1.0) * 2.0
    inner = np.clip(rim, 0.0, 1.0) * inside * EDGE_RIM_OPACITY
    alpha = outer + inner * (1.0 - outer)
    out = np.zeros(alpha.shape + (4,), np.uint8)
    out[..., :3] = tint(np.array(EDGE_RGB, np.float32), palette, "sky")
    out[..., 3] = np.clip(alpha * 255.0, 0, 255)
    return out, margin


def edge_layer(projection="equirectangular", *, palette="earth"):
    """The projection's atmosphere or vignette as WebP bytes."""
    from .presentation import normalise_projection
    projection = normalise_projection(projection)
    key = ("edge", OVERLAY_VERSION, projection, palette)
    kept = _kept(key)
    if kept is not None:
        return kept
    return _keep(key, _webp(Image.fromarray(edge_sheet(projection, palette=palette)[0], "RGBA")))


def composite_png(world_dir, sheet_png, *, clouds=None, night=None, edge=False, snow=None,
                  projection="equirectangular", centre_lon=0.0):
    """A map sheet (PNG bytes) with the Satellite look's layers the author is
    looking at drawn over it, for a download: ``snow`` and ``clouds`` a
    season, ``night`` a (season, hour), ``edge`` the glow inside the
    sheet's box. The snow lies on the ground, under everything else."""
    from .satellite_clouds import cloud_layer
    layers = []
    if snow:
        layers.append(snow_layer(world_dir, snow, projection=projection, centre_lon=centre_lon))
    if clouds:
        layers.append(cloud_layer(world_dir, clouds, 0, projection=projection, centre_lon=centre_lon))
    if night:
        layers.append(night_layer(world_dir, night[0], night[1], projection=projection,
                                  centre_lon=centre_lon))
    with Image.open(io.BytesIO(sheet_png)) as sheet:
        mode = sheet.mode
        out = sheet.convert("RGBA")
    for body in layers:
        with Image.open(io.BytesIO(body)) as layer:
            out = Image.alpha_composite(out, layer.convert("RGBA").resize(out.size, Image.Resampling.BICUBIC))
    if edge:
        from .presentation import load_presentation
        palette = load_presentation(world_dir).get("planet_palette", "earth")
        pixels, margin = edge_sheet(projection, palette=palette)
        glow = Image.fromarray(pixels[margin:pixels.shape[0] - margin, margin:pixels.shape[1] - margin],
                               "RGBA")
        out = Image.alpha_composite(out, glow.resize(out.size, Image.Resampling.BICUBIC))
    if mode != "RGBA":
        out = out.convert("RGB")
    body = io.BytesIO()
    out.save(body, format="PNG", compress_level=4)
    return body.getvalue()
