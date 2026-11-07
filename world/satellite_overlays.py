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
  sized and brightened by its residents (the saved number where the world
  keeps one, Settlement Studio's design estimate by tier where it does
  not). Roads are faint threads between them. Light is an illustration of
  where people live, not a model of lighting.
* **Edge glow** is a thin atmosphere at the limb of the curved projections
  (Equal Earth and the like), and a soft vignette on the rectangular ones.
"""
from __future__ import annotations

from collections import OrderedDict
import io
import math
import os
import threading

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

OVERLAY_VERSION = 1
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
DUSK_OPACITY = 0.14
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
                "world_features.geojson")
_LOCK = threading.Lock()
_KEPT: "OrderedDict[tuple, bytes]" = OrderedDict()
KEPT = 8
#: Rows of the night sheet drawn at once (bounds the memory).
NIGHT_BAND_ROWS = 128


def revision(world_dir):
    """Names this world's night inputs; any change draws the night again."""
    from .freshness import digest, input_stamp
    return digest({"night": OVERLAY_VERSION, "inputs": input_stamp(world_dir, DEPENDENCIES)})[:24]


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


def town_lights(world_dir):
    """Every saved settlement as a light: ``{"lat", "lon", "residents",
    "capital"}``, biggest first."""
    from .manifest import read_json
    from .provinces import capitals
    from .settlement_context import DESIGN_POPULATION, DESIGN_POPULATION_DEFAULT, settlement_records
    summary, rows = settlement_records(world_dir)
    try:
        seats = set(capitals(read_json(os.path.join(world_dir, "world_lore.json"), {}) or {}, summary))
    except (KeyError, TypeError, ValueError):
        seats = set()
    lights = []
    for row in rows:
        try:
            lat, lon = float(row["lat"]), float(row["lon"])
        except (KeyError, TypeError, ValueError):
            continue
        if not (math.isfinite(lat) and math.isfinite(lon)):
            continue
        capital = row.get("tier") == "Capital" or str(row.get("id")) in seats
        try:
            residents = float(row.get("population") or 0.0)
        except (TypeError, ValueError):
            residents = 0.0
        if not math.isfinite(residents) or residents <= 0:
            residents = float(DESIGN_POPULATION.get("Capital" if capital else row.get("tier"),
                                                    DESIGN_POPULATION_DEFAULT))
        lights.append({"lat": lat, "lon": lon, "residents": residents, "capital": capital})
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


def light_field(lights, roads, width, height):
    """Where the lights are, 0-1 on the equirectangular sheet (H, W)."""
    scale = width / SHEET_WIDTH
    field = np.zeros((height, width), dtype=np.float32)
    for light in lights:
        radius, brightness = light_size(light["residents"])
        radius *= scale
        x = (light["lon"] + 180.0) / 360.0 * width
        y = (90.0 - light["lat"]) / 180.0 * height
        # Round on the ground: wider in pixels toward the poles.
        stretch = 1.0 / max(math.cos(math.radians(light["lat"])), 0.125)
        reach_y = int(math.ceil(radius * 2.5))
        reach_x = int(math.ceil(radius * 2.5 * stretch))
        rows = np.arange(int(y) - reach_y, int(y) + reach_y + 1)
        rows = rows[(rows >= 0) & (rows < height)]
        cols = np.arange(int(x) - reach_x, int(x) + reach_x + 1)
        if not rows.size:
            continue
        dy = (rows + 0.5 - y)[:, None] / radius
        dx = (cols + 0.5 - x)[None, :] / (radius * stretch)
        glow = brightness * (np.exp(-(dx * dx + dy * dy)) + 0.6 * np.exp(-4.0 * (dx * dx + dy * dy)))
        wrapped = cols % width
        np.add.at(field, (rows[:, None], wrapped[None, :]), glow.astype(np.float32))
    if roads:
        threads = Image.new("L", (width, height), 0)
        pen = ImageDraw.Draw(threads)
        for run in roads:
            pixels = [((lon + 180.0) / 360.0 * width, (90.0 - lat) / 180.0 * height) for lon, lat in run]
            for (x0, y0), (x1, y1) in zip(pixels, pixels[1:]):
                # A step across the date line is the road going round, not
                # a line across the whole sheet.
                if abs(x1 - x0) > width / 2:
                    continue
                pen.line([(x0, y0), (x1, y1)], fill=255, width=1)
        threads = threads.filter(ImageFilter.GaussianBlur(0.6 * max(scale, 0.5)))
        field += np.asarray(threads, dtype=np.float32) * (ROAD_BRIGHTNESS / 255.0)
    # Overlapping glows saturate rather than clip.
    return 1.0 - np.exp(-1.6 * field)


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
    moon = is_exomoon(cfg)
    height = width // 2
    lit_all = light_field(town_lights(world_dir), _roads(world_dir), width, height)
    lat_all = 90.0 - (np.arange(height) + 0.5) * 180.0 / height
    lon = -180.0 + (np.arange(width) + 0.5) * 360.0 / width
    out = np.empty((height, width, 4), dtype=np.uint8)
    for top in range(0, height, NIGHT_BAND_ROWS):
        rows = slice(top, top + NIGHT_BAND_ROWS)
        elevation = sun_elevation(lat_all[rows][:, None], lon[None, :], sun)
        if moon:
            # A moon's host eclipses its daylight and lights its near
            # side's nights to the host's phase (world/exomoon.py).
            elevation = ground_light(cfg, unit(lat_all[rows][:, None], lon[None, :]),
                                     sun, elevation)[0]
        night_pixels(elevation, lit_all[rows], out[rows])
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
    cfg, _setup = saved_sky(world_dir)
    return {"available": True, "day_of_year": season_day(world_dir, season),
            "day_length_hours": float(cfg.day_length_hours),
            "fixed_sun": cfg.illumination_mode == "fixed",
            "towns": len(town_lights(world_dir))}


# ---------------------------------------------------------------------------
# Edge glow
# ---------------------------------------------------------------------------

def edge_sheet(projection, width=EDGE_WIDTH):
    """The limb glow (curved projections) or vignette (rectangular ones) as
    RGBA pixels, the sheet's box plus ``EDGE_MARGIN`` of its width all round,
    and that margin in pixels."""
    from .presentation import normalise_projection, project_image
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
    out[..., :3] = np.array(EDGE_RGB, np.float32)
    out[..., 3] = np.clip(alpha * 255.0, 0, 255)
    return out, margin


def edge_layer(projection="equirectangular"):
    """The edge picture as served: WebP bytes. The same for every world."""
    from .presentation import normalise_projection
    projection = normalise_projection(projection)
    key = ("edge", OVERLAY_VERSION, projection)
    kept = _kept(key)
    if kept is not None:
        return kept
    return _keep(key, _webp(Image.fromarray(edge_sheet(projection)[0], "RGBA")))


def composite_png(world_dir, sheet_png, *, clouds=None, night=None, edge=False,
                  projection="equirectangular", centre_lon=0.0):
    """A map sheet (PNG bytes) with the Satellite look's layers the author is
    looking at drawn over it, for a download: ``clouds`` a season,
    ``night`` a (season, hour), ``edge`` the glow inside the sheet's box."""
    from .satellite_clouds import cloud_layer
    layers = []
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
        pixels, margin = edge_sheet(projection)
        glow = Image.fromarray(pixels[margin:pixels.shape[0] - margin, margin:pixels.shape[1] - margin],
                               "RGBA")
        out = Image.alpha_composite(out, glow.resize(out.size, Image.Resampling.BICUBIC))
    if mode != "RGBA":
        out = out.convert("RGB")
    body = io.BytesIO()
    out.save(body, format="PNG", compress_level=4)
    return body.getvalue()
