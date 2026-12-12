"""An eruption as an animation file: the Cataclysm Lab's scene drawn
frame by frame on a square about the vent (world/animation_exports.py).

The panel draws the scene live over the map (web/cataclysm-scene.js);
this draws the same reading the same way without a browser: shaded
ground, the ash it leaves, lava, pyroclastic flows and lahars as they
arrive, the cloud over them, the vent's fire and the towns' fates. Read
from a saved world; nothing here writes beside it.
"""

from __future__ import annotations

from typing import Any, Iterator, Mapping, Tuple

import numpy as np

from .eruption import Local

#: Lava's colour as it cools, by hours since it arrived (as the panel's).
LAVA_STOPS = ((0.0, (255, 236, 150)), (2.0, (255, 150, 40)), (12.0, (214, 62, 20)),
              (48.0, (110, 30, 22)), (160.0, (52, 40, 38)))
FATE_COLOURS = {"buried": (224, 68, 46), "cut_off": (240, 138, 36), "spoiled": (232, 197, 71),
                "dusted": (201, 195, 182), "safe": (111, 208, 140)}


def view_half_km(scene: Mapping[str, Any]) -> float:
    """Half the side of the framed square, as the panel frames the map:
    lava fills it; an explosive eruption's takes in its flows three and a
    half times over, within the ash's square."""
    local = scene["local"]["half_km"]
    near = scene.get("near", {}).get("half_km") or local
    if scene.get("style") == "effusive":
        return 1.6 * near
    return min(local, max(3.5 * near, 80.0))


def lava_colour(age: np.ndarray) -> np.ndarray:
    """Lava's colour for each age in hours, as an (..., 3) array."""
    times = np.array([stop[0] for stop in LAVA_STOPS])
    colours = np.array([stop[1] for stop in LAVA_STOPS], dtype=float)
    return np.stack([np.interp(age, times, colours[:, k]) for k in range(3)], axis=-1)


def _noise(shape: Tuple[int, int], seed: int) -> np.ndarray:
    """A fixed fractal grain, -1..1, that frays edges as the panel's does."""
    rng = np.random.default_rng(seed)
    h, w = shape
    out = np.zeros(shape)
    for cells, weight in ((8, 1.0), (16, 0.7), (32, 0.5), (64, 0.35), (128, 0.25)):
        coarse = rng.uniform(-1.0, 1.0, (cells + 1, cells + 1))
        ys = np.linspace(0.0, cells, h)
        xs = np.linspace(0.0, cells, w)
        y0 = np.minimum(ys.astype(int), cells - 1)
        x0 = np.minimum(xs.astype(int), cells - 1)
        fy = (ys - y0)[:, None]
        fx = (xs - x0)[None, :]
        top = coarse[y0][:, x0] * (1 - fx) + coarse[y0][:, x0 + 1] * fx
        bottom = coarse[y0 + 1][:, x0] * (1 - fx) + coarse[y0 + 1][:, x0 + 1] * fx
        out += weight * (top * (1 - fy) + bottom * fy)
    return out / max(float(np.abs(out).max()), 1e-9)


def _sampler(square: Local, view: Local, jitter: np.ndarray, fray: float):
    """Fractional row and column of each view pixel on a square about the
    same vent (all squares share its projection), frayed by the grain."""
    rows = (square.half_km - view.north[:, None]) / square.cell_km + jitter * fray
    cols = (view.east[None, :] + square.half_km) / square.cell_km + jitter.T[::-1] * fray
    return rows, cols


def _bilinear(field: np.ndarray, rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
    n = field.shape[0]
    y = np.clip(rows - 0.5, 0.0, n - 1.001)
    x = np.clip(cols - 0.5, 0.0, n - 1.001)
    y0 = y.astype(int)
    x0 = x.astype(int)
    fy = y - y0
    fx = x - x0
    return ((field[y0, x0] * (1 - fx) + field[y0, x0 + 1] * fx) * (1 - fy)
            + (field[y0 + 1, x0] * (1 - fx) + field[y0 + 1, x0 + 1] * fx) * fy)


def _nearest(field: np.ndarray, rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
    n = field.shape[0]
    return field[np.clip(rows.astype(int), 0, n - 1), np.clip(cols.astype(int), 0, n - 1)]


def _inside(square: Local, rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
    return (rows >= 0) & (rows < square.n) & (cols >= 0) & (cols < square.n)


def _edge_fade(n: int, rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
    edge = np.clip(np.minimum.reduce([rows, cols, n - rows, n - cols]) / (n * 0.14), 0.0, 1.0)
    return edge * edge * (3 - 2 * edge)


def _over(rgb: np.ndarray, colour: np.ndarray, alpha: np.ndarray) -> None:
    rgb *= 1.0 - alpha[..., None]
    rgb += colour * alpha[..., None]


def _ground(world: Any, view: Local) -> np.ndarray:
    """Shaded ground: sea by depth, land by height, lit from the north-west.
    Shaded on a coarser square and drawn up smoothly, so the seeded relief
    reads as hills rather than facets."""
    from PIL import Image
    from .eruption import local_ground, roughen
    coarse = Local(view.lat0, view.lon0, view.half_km, max(32, view.n // 4), view.radius_km)
    height = local_ground(world, coarse, smooth=True)
    # The world's cells are kilometres apart: seeded relief between them,
    # as the flows run over, so the hills read in a close view.
    height = np.where(height > 0, np.maximum(roughen(height, coarse.n), 1.0), height)
    rgb = np.empty((*height.shape, 3))
    depth = np.clip(-height / 4000.0, 0, 1)[..., None]
    rgb[:] = np.array([64, 110, 140]) * (1 - depth) + np.array([24, 52, 80]) * depth
    rise = np.clip(height / 3500.0, 0, 1)[..., None]
    land = np.array([118, 140, 92]) * (1 - rise) + np.array([206, 192, 160]) * rise
    on_land = height > 0
    rgb[on_land] = land[on_land]
    dy, dx = np.gradient(np.where(on_land, height, 0.0), coarse.cell_km * 1000.0)
    shade = np.clip(1.0 + 12.0 * (-dx * 0.7 + dy * 0.7), 0.6, 1.3)
    rgb[on_land] *= shade[on_land, None]
    picture = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), mode="RGB")
    return np.asarray(picture.resize((view.n, view.n), Image.Resampling.BICUBIC), dtype=float)


def frames(world: Any, result: Mapping[str, Any], count: int, width: int,
           scales: Tuple[Tuple[float, float], Tuple[float, float]]) -> Iterator[Tuple[Any, str]]:
    """``count`` pictures ``width`` pixels square, from the eruption's start
    to its end, each with an English caption."""
    from PIL import Image, ImageDraw, ImageFont
    played = result["played"]
    event = result["event"]
    local: Local = played["local"]
    near: Local = played["near"]
    scene = {"local": local.describe(), "near": near.describe(), "style": played["style"]}
    half = view_half_km(scene)
    size = int(max(64, min(width, 2048)))
    view = Local(local.lat0, local.lon0, half, size, local.radius_km)
    base = _ground(world, view)
    grain = _noise((size, size), int(abs(local.lat0 * 1000 + local.lon0)) + 7)
    end_h = float(played["end_h"])
    frames_air = played["local_air"]
    frames_down = played["local_deposit"]
    count_f = frames_air.shape[0]
    (air_lo, air_hi), (down_lo, down_hi) = scales
    ash_rows, ash_cols = _sampler(local, view, grain, 1.3)
    ash_in = _inside(local, ash_rows, ash_cols)
    fade = np.where(ash_in, _edge_fade(local.n, ash_rows, ash_cols), 0.0)
    flow_rows, flow_cols = _sampler(near, view, grain, 0.5)
    flow_in = _inside(near, flow_rows, flow_cols)
    lava_at = np.where(flow_in, _nearest(played["lava_h"], flow_rows, flow_cols), np.inf)
    pdc_at = np.where(flow_in, _nearest(played["pdc_h"], flow_rows, flow_cols), np.inf)
    mud_at = np.where(flow_in, _nearest(played["lahar_h"], flow_rows, flow_cols), np.inf)

    def cover(arrivals, hours):
        """How much of each pixel a flow covers by now, read between the
        cells so its edge is smooth rather than stepped."""
        reached = (arrivals <= hours).astype(float)
        if not reached.any():
            return np.zeros((size, size))
        # A light blur first, so the edge follows the flow, not the cells.
        reached = (4 * reached + np.roll(reached, 1, 0) + np.roll(reached, -1, 0)
                   + np.roll(reached, 1, 1) + np.roll(reached, -1, 1)) / 8.0
        share = np.where(flow_in, _bilinear(reached, flow_rows, flow_cols), 0.0)
        edge = np.clip((share - 0.3) / 0.25, 0.0, 1.0)
        return edge * edge * (3 - 2 * edge)
    centre = (size / 2.0, size / 2.0)
    yy, xx = np.mgrid[0:size, 0:size]
    from_vent = np.hypot(yy + 0.5 - centre[1], xx + 0.5 - centre[0])
    duration = float(played["plan"]["duration_h"])
    explosive = played["style"] == "explosive"
    font = ImageFont.load_default()
    places = [row for row in result.get("places", []) if row.get("lat") is not None]
    name = result["facts"].get("volcano") or "the volcano"

    def logged(values, low, high):
        out = (np.log10(np.maximum(values, 1e-12)) - low) / max(high - low, 1e-6)
        return np.where(values > 0, np.clip(out, 0.0, 1.0), 0.0)

    for index in range(count):
        hours = end_h * index / max(count - 1, 1)
        position = hours / max(end_h, 1e-9) * (count_f - 1)
        k = min(count_f - 2, int(position))
        mix = position - k
        air = frames_air[k] * (1 - mix) + frames_air[k + 1] * mix
        down = frames_down[k] * (1 - mix) + frames_down[k + 1] * mix
        rgb = base.copy()
        settled = np.where(ash_in, _bilinear(logged(down, down_lo, down_hi), ash_rows, ash_cols), 0.0)
        shade = 168 - 92 * settled + grain * 16
        _over(rgb, np.stack([shade + 8, shade + 2, shade - 8], -1),
              np.where(settled > 0.02, np.minimum(0.88, 0.78 * settled ** 1.25), 0.0) * fade)
        # Lahars, then pyroclastic flows, then lava, each once it has come.
        mud = cover(played["lahar_h"], hours)
        if mud.any():
            wet = np.clip(1 - np.maximum(hours - mud_at, 0.0) / 24.0, 0, 1)
            colour = np.stack([92 - 22 * wet, 76 - 20 * wet, 60 - 16 * wet], -1) + grain[..., None] * 10
            _over(rgb, colour, mud * 0.92)
        flow = cover(played["pdc_h"], hours)
        glow = np.zeros((size, size))
        if flow.any():
            age = np.where(np.isfinite(pdc_at), np.maximum(hours - pdc_at, 0.0), 99.0)
            hot = np.clip(1 - age / 4.0, 0, 1)
            colour = np.stack([152 + 60 * hot, 146 + 10 * hot, 138 - 40 * hot], -1) + grain[..., None] * 16
            front = (flow > 0) & (age < 1.0)
            colour[front] = 215
            _over(rgb, colour, flow * 0.94)
            glow = np.maximum(glow, flow * 0.6 * hot)
        lava = cover(played["lava_h"], hours)
        if lava.any():
            age = np.where(np.isfinite(lava_at), np.maximum(hours - lava_at, 0.0), 0.0)
            colour = lava_colour(age) * np.where((age > 8) & (grain > 0.25), 0.6, 1.0)[..., None]
            _over(rgb, colour, lava * 0.97)
            glow = np.maximum(glow, lava * np.clip(1 - age / 72.0, 0, 1))
        if glow.any():
            # Heat lights the ground about it.
            soft = glow
            for _ in range(3):
                soft = (soft + np.roll(soft, 2, 0) + np.roll(soft, -2, 0) + np.roll(soft, 2, 1)
                        + np.roll(soft, -2, 1)) / 5.0
            rgb += np.stack([255 * soft, 120 * soft, 24 * soft], -1) * 0.6
        thick = np.where(ash_in, _bilinear(logged(air, air_lo, air_hi), ash_rows, ash_cols), 0.0)
        if thick.max() > 0.015:
            gy, gx = np.gradient(thick)
            lit = np.clip((-gx - gy) * 3 * size / 64.0, -1, 1)
            body = np.minimum(1, thick * 1.25)
            light = 66 + 92 * (1 - body) ** 1.5 + 42 * lit + grain * 12
            alpha = np.where(thick > 0.015, np.clip(thick ** 0.9 * 0.95, 0, 0.82), 0.0) * fade
            _over(rgb, np.stack([light + 9, light + 5, light + 2], -1), alpha)
        # The vent's fire while it erupts, fading after.
        strength = 1.0 if hours <= duration else max(0.0, 1 - (hours - duration) / max(24.0, duration)) * 0.35
        if strength > 0.01:
            radius = (14.0 if explosive else 9.0) * size / 960.0
            core = np.exp(-(from_vent / radius) ** 2)
            halo = np.exp(-(from_vent / (radius * 3.2)) ** 2) * 0.45
            rgb += strength * (np.stack([255 * core, 230 * core, 140 * core], -1)
                               + np.stack([255 * halo, 90 * halo, 20 * halo], -1))
        picture = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), mode="RGB")
        draw = ImageDraw.Draw(picture)
        for row in places:
            east, north = local.offsets(float(row["lat"]), float(row["lon"]))
            x = (east + half) / view.cell_km
            y = (half - north) / view.cell_km
            if not (0 <= x < size and 0 <= y < size):
                continue
            arrived = row.get("buried_at_h", row.get("ash_from_h"))
            shown = row["fate"] == "safe" or (arrived is not None and hours >= arrived)
            colour = FATE_COLOURS.get(row["fate"], (255, 255, 255)) if shown else (243, 239, 230)
            draw.ellipse((x - 6, y - 6, x + 6, y + 6), outline=(14, 16, 20), width=4)
            draw.ellipse((x - 6, y - 6, x + 6, y + 6), outline=colour, width=2)
            draw.text((x + 10, y - 6), str(row["name"]), fill=(14, 16, 20), font=font,
                      stroke_width=2, stroke_fill=(243, 239, 230))
        when = f"day {hours / 24:.1f}" if played["days"] else f"hour {hours:.0f}"
        yield picture, f"The waking of {name} | {when} | {index + 1}/{count}"


def film(world_dir: str, event: Mapping[str, Any], count: int, width: int,
         subject: str = "") -> Iterator[Tuple[Any, str]]:
    """The frames of an eruption's animation for an export."""
    from .cataclysm import _scene_scales, simulate, world_for
    result = simulate(world_dir, event, subject=subject)
    if result.get("played") is None:
        raise ValueError("Only an eruption has a scene to film.")
    world = world_for(world_dir, subject=subject)
    yield from frames(world, result, count, width, _scene_scales(result["played"]))

