"""An eruption as an animation file: the Cataclysm Lab's scene drawn
frame by frame on a square about the vent (world/animation_exports.py).

The panel draws the scene live over the map (web/cataclysm-scene.js);
this draws the same reading the same way without a browser, at the
export's own resolution: the ground with a smooth coast and the relief
the map draws between the world's cells, the ash it leaves, lava,
pyroclastic flows and lahars as they arrive, the cloud and the column
over them, the vent's fire and the towns' fates. Read from a saved
world; nothing here writes beside it.
"""

from __future__ import annotations

import math
from typing import Any, Dict, Iterator, List, Mapping, Tuple

import numpy as np

from .eruption import Local
from .glyph_fallback import draw_text as draw_fallback_text
from .glyph_fallback import text_length as fallback_text_length

#: Lava's colour as it cools, by hours since it arrived (as the panel's).
LAVA_STOPS = ((0.0, (255, 240, 170)), (1.5, (255, 168, 52)), (8.0, (232, 78, 22)),
              (30.0, (128, 34, 22)), (90.0, (58, 40, 38)), (400.0, (44, 38, 38)))
FATE_COLOURS = {"buried": (224, 68, 46), "cut_off": (240, 138, 36), "spoiled": (232, 197, 71),
                "dusted": (201, 195, 182), "safe": (111, 208, 140)}
#: The panel's view is about this many pixels across; sizes in it scale
#: with the export's width.
PANEL_PX = 960.0


def view_half_km(scene: Mapping[str, Any]) -> float:
    """Half the side of the framed square, as the panel frames the map at
    the eruption's end: lava fills it; a small explosive eruption's takes
    in its flows two and a half times over and its umbrella cloud up to
    150 km out; a great one's (VEI 5 and up) the whole reach of its
    umbrella with room about it, so the land under it is seen."""
    local = scene["local"]["half_km"]
    near = scene.get("near", {}).get("half_km") or local
    if scene.get("style") == "effusive":
        return 0.95 * near
    umbrella = float(scene.get("umbrella_km") or 0.0)
    if (scene.get("vei") or 0) >= 5:
        return min(local, max(1.3 * umbrella, 2.5 * near))
    return min(local, max(2.5 * near, min(0.9 * umbrella, 150.0), 30.0))


def scene_hours(share: float, end_h: float, explosive: bool, climax_h: float) -> float:
    """The hour at a share of the run, as the panel's scrubber spreads
    them (cataclysm-lab.js sceneHours): an explosive eruption spends the
    first quarter on its opening hours, to a little past its climax, and
    quickens after; lava's clock is even."""
    if not explosive:
        return end_h * share
    opening = min(1.6 * climax_h, 0.5 * end_h)
    k = float(np.clip(1.2 * math.log(end_h / max(opening, 1e-3)), 0.5, 4.5))
    if share <= 0.25:
        return opening * share / 0.25
    rest = (share - 0.25) / 0.75
    return opening + (end_h - opening) * math.expm1(k * rest) / math.expm1(k)


def umbrella_km(plan: Mapping[str, Any], hours: float) -> float:
    """The umbrella's edge, km from the column (eruption.umbrella_at)."""
    share = min(1.0, max(0.0, hours / max(float(plan.get("spread_h") or 1.0), 1e-6)))
    return float(plan.get("umbrella_km") or 0.0) * max(share ** (2.0 / 3.0), 0.04)


def camera_half_km(scene: Mapping[str, Any], hours: float) -> float:
    """Half the side of the view at an hour, as the panel's camera has it
    (cataclysm-lab.js sceneHalf): lava and a small eruption hold still; a
    great one opens close on its climax, eases out as its umbrella
    spreads and, VEI 6 up, comes back in on its deposits once the cloud
    has gone."""
    local = scene["local"]["half_km"]
    near = scene.get("near", {}).get("half_km") or local
    vei = scene.get("vei") or 0
    if scene.get("style") == "effusive" or vei < 5:
        return view_half_km(scene)
    plan = {"umbrella_km": scene.get("umbrella_km") or 0.0,
            "spread_h": scene.get("spread_h") or scene.get("duration_h") or 1.0}
    pdc = float(scene.get("pdc_km") or 0.0)
    flows = max((1.6 if vei >= 6 else 2.2) * pdc, 30.0)
    far = min(local, max(1.3 * plan["umbrella_km"], flows))
    climax = float(scene.get("climax_h") or 0.0)
    opening = min(far, max(flows, 1.1 * umbrella_km(plan, climax)))
    east, north = scene.get("drift_kmh") or (0.0, 0.0)
    drifted = math.hypot(east, north) * 0.5 * min(hours, float(plan["spread_h"]))
    wanted = max(flows, 1.15 * umbrella_km(plan, hours) + drifted)
    spreading = max(opening, min(far, wanted))
    if vei < 6:
        return spreading
    duration = float(scene.get("duration_h") or 0.0)
    settled = 1.5 * duration
    end = float(scene.get("end_h") or settled)
    back = float(_smoothstep(settled, settled + 0.35 * (end - settled), np.array(hours)))
    deposit = min(far, max(3.0 * pdc, 0.45 * plan["umbrella_km"]))
    return spreading + (deposit - spreading) * back


def lava_colour(age: np.ndarray) -> np.ndarray:
    """Lava's colour for each age in hours, as an (..., 3) array."""
    times = np.array([stop[0] for stop in LAVA_STOPS])
    colours = np.array([stop[1] for stop in LAVA_STOPS], dtype=float)
    return np.stack([np.interp(age, times, colours[:, k]) for k in range(3)], axis=-1)


def _smoothstep(low: float, high: float, value: np.ndarray) -> np.ndarray:
    t = np.clip((value - low) / (high - low), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _noise(size: int, spans: Tuple[float, ...], seed: int) -> np.ndarray:
    """A fixed fractal grain, -1..1: white noise smoothed at wavelengths of
    the picture over each of ``spans``, each finer one weaker. Smoothed by
    a Gaussian, so it has no lattice for the eye to find."""
    rng = np.random.default_rng(seed)
    white = rng.standard_normal((size, size))
    fy = np.fft.fftfreq(size)[:, None]
    fx = np.fft.rfftfreq(size)[None, :]
    f2 = fx * fx + fy * fy
    response = np.zeros_like(f2)
    weight = 1.0
    for span in spans:
        sigma = max(size / max(span, 1e-3) / 2.5, 0.35)
        gauss = np.exp(-2.0 * math.pi ** 2 * sigma ** 2 * f2)
        # Each octave scaled to the same spread before it is weighed.
        spread = math.sqrt(max(float((gauss ** 2).mean()), 1e-12))
        response += weight * gauss / spread
        weight *= 0.62
    out = np.fft.irfft2(np.fft.rfft2(white) * response, s=(size, size))
    return np.clip(out / max(3.0 * float(out.std()), 1e-9), -1.0, 1.0)


class _Reader:
    """Reads fields on a square about the vent at the picture's pixels,
    between the square's cells (the weights worked out once)."""

    def __init__(self, square: Local, view: Local, jitter: Tuple[np.ndarray, np.ndarray]):
        rows = (square.half_km - view.north[:, None]) / square.cell_km + jitter[0]
        cols = (view.east[None, :] + square.half_km) / square.cell_km + jitter[1]
        n = square.n
        self.inside = (rows >= 0) & (rows < n) & (cols >= 0) & (cols < n)
        y = np.clip(rows - 0.5, 0.0, n - 1.001)
        x = np.clip(cols - 0.5, 0.0, n - 1.001)
        self.y0 = y.astype(int)
        self.x0 = x.astype(int)
        self.fy = y - self.y0
        self.fx = x - self.x0
        edge = np.clip(np.minimum.reduce([rows, cols, n - rows, n - cols]) / (n * 0.14), 0.0, 1.0)
        self.fade = np.where(self.inside, edge * edge * (3 - 2 * edge), 0.0)

    def corners(self, field: np.ndarray):
        y0, x0 = self.y0, self.x0
        return field[y0, x0], field[y0, x0 + 1], field[y0 + 1, x0], field[y0 + 1, x0 + 1]

    def weights(self):
        fy, fx = self.fy, self.fx
        return (1 - fx) * (1 - fy), fx * (1 - fy), (1 - fx) * fy, fx * fy

    def __call__(self, field: np.ndarray) -> np.ndarray:
        a, b, c, d = self.corners(np.asarray(field, dtype=float))
        wa, wb, wc, wd = self.weights()
        return np.where(self.inside, a * wa + b * wb + c * wc + d * wd, 0.0)

    def hours(self, field: np.ndarray) -> np.ndarray:
        """Hours read between the cells that have one; infinite where none
        of the four has."""
        total = np.zeros(self.fy.shape)
        weight = np.zeros(self.fy.shape)
        for value, w in zip(self.corners(np.asarray(field, dtype=float)), self.weights()):
            known = np.isfinite(value)
            total += np.where(known, np.where(known, value, 0.0) * w, 0.0)
            weight += np.where(known, w, 0.0)
        out = np.where(weight > 1e-6, total / np.maximum(weight, 1e-9), np.inf)
        return np.where(self.inside, out, np.inf)


def _blur(values: np.ndarray, radius: float) -> np.ndarray:
    from PIL import Image, ImageFilter
    if radius <= 0.2:
        return values
    peak = float(values.max())
    if peak <= 0:
        return values
    picture = Image.fromarray(np.clip(values / peak * 255.0, 0, 255).astype(np.uint8), mode="L")
    soft = picture.filter(ImageFilter.GaussianBlur(radius))
    return np.asarray(soft, dtype=float) / 255.0 * peak


def _shifted(values: np.ndarray, dx: int, dy: int) -> np.ndarray:
    """``values`` moved ``dx`` right and ``dy`` down, the edge carried in."""
    h, w = values.shape
    rows = np.clip(np.arange(h) - dy, 0, h - 1)
    cols = np.clip(np.arange(w) - dx, 0, w - 1)
    return values[rows][:, cols]


def _over(rgb: np.ndarray, colour: np.ndarray, alpha: np.ndarray) -> None:
    rgb *= 1.0 - alpha[..., None]
    rgb += colour * alpha[..., None]


def _edge(signed: np.ndarray) -> np.ndarray:
    """How much of each pixel lies on the positive side of a smooth field:
    a soft one-pixel edge along its zero line, never a step."""
    gy, gx = np.gradient(signed)
    width = np.maximum(np.hypot(gx, gy), 1e-6)
    return np.clip(signed / width + 0.5, 0.0, 1.0)


def _ground(world: Any, view: Local, seed: int) -> np.ndarray:
    """The ground at the picture's own pixels: the world's height read
    along smooth curves with the relief the map draws between its cells,
    the coast and the lakes as smooth lines frayed a little below a cell,
    sea by depth and land by height, lit from the north-west."""
    from .eruption import local_ground, sample_bilinear, sample_cubic
    from .eruption_flows import drawn_ground
    size = view.n
    base = local_ground(world, view, smooth=True)
    height = drawn_ground(world, view, base)
    rows = world.elevation_full.shape[0]
    world_cell_km = math.pi * float(world.radius_km) / rows
    across = 2.0 * view.half_km / world_cell_km
    fray = _noise(size, (across * 1.5, across * 3.0, across * 6.0), seed + 11)
    land_share = np.clip(sample_cubic(np.asarray(world.land_full, dtype=float),
                                      view.lat_grid, view.lon_grid), 0.0, 1.0)
    closer = getattr(world, "closer", None)
    if closer is not None and np.isfinite(base).all():
        land_share = np.where(base > 0, np.maximum(land_share, 0.75), np.minimum(land_share, 0.25))
    land = _edge(land_share - 0.5 + 0.16 * fray)
    lake_field = world.fields.get("lake") if hasattr(world, "fields") else None
    lake = np.zeros((size, size))
    if lake_field is not None and np.asarray(lake_field).any():
        share = np.clip(sample_bilinear(np.asarray(lake_field, dtype=float),
                                        view.lat_grid, view.lon_grid), 0.0, 1.0)
        if share.max() > 0.3:
            share = np.clip(sample_cubic(np.asarray(lake_field, dtype=float),
                                         view.lat_grid, view.lon_grid), 0.0, 1.0)
            lake = _edge(share - 0.5 + 0.14 * fray) * land
    on_land = np.maximum(height, 1.0)
    depth = np.maximum(-np.minimum(height, -1.0), 1.0)
    # Land by height, a little greener low and paler high.
    stops = np.array([0.0, 300.0, 1000.0, 2000.0, 3500.0, 6000.0])
    tints = np.array([(176, 186, 146), (188, 190, 150), (204, 194, 156), (196, 182, 152),
                      (226, 220, 208), (244, 242, 238)], dtype=float)
    ground = np.stack([np.interp(on_land, stops, tints[:, k]) for k in range(3)], -1)
    # Lit from the north-west, steeper for the eye than it stands.
    dy, dx = np.gradient(on_land, view.cell_km * 1000.0)
    lift = 3.0
    nx, ny = -lift * dx, lift * dy           # rows run south: north is -dy
    light = np.array([-0.6, 0.6, 0.53])
    light /= np.linalg.norm(light)
    lit = (nx * light[0] + ny * light[1] + light[2]) / np.sqrt(nx * nx + ny * ny + 1.0) / light[2]
    ground *= np.clip(0.25 + 0.75 * lit, 0.62, 1.22)[..., None]
    # The sea: pale over the shelf by the coast, deep blue offshore.
    shallow = np.array([118.0, 176.0, 192.0])
    deep = np.array([46.0, 94.0, 130.0])
    k = np.clip(depth / 2500.0, 0.0, 1.0) ** 0.6
    sea = shallow * (1 - k[..., None]) + deep * k[..., None]
    rgb = sea * (1 - land[..., None]) + ground * land[..., None]
    _over(rgb, np.array([92.0, 150.0, 176.0]), lake * 0.95)
    return rgb


def _font(size: float, style: str):
    from PIL import ImageFont
    try:
        from .atlas import _font as atlas_font
        face = atlas_font(max(8, int(round(size))), style)
        if face is not None:
            return face
    except Exception:
        pass
    try:
        return ImageFont.load_default(size=max(8, int(round(size))))
    except TypeError:
        return ImageFont.load_default()


def _place_label(x: float, y: float, width: float, height: float, taken: List[Tuple],
                 size: int, gap: float) -> Tuple[float, float, float, float]:
    """Where a town's name and fate go: right, left, below or above its
    ring, the first that keeps inside and clear of the rest (the panel's
    rule)."""
    options = [(x + gap, y - height / 2), (x - gap - width, y - height / 2),
               (x - width / 2, y + gap), (x - width / 2, y - gap - height)]

    def fits(left, top):
        if left < 2 or top < 2 or left + width > size - 2 or top + height > size - 2:
            return False
        return all(left + width <= b[0] or left >= b[2] or top + height <= b[1] or top >= b[3]
                   for b in taken)
    left, top = next((o for o in options if fits(*o)), options[0])
    return (left, top, left + width, top + height)


def _chip(place: Mapping[str, Any]) -> str:
    if place.get("fate") == "safe":
        return "safe"
    if place.get("fate") == "buried" and place.get("buried_by"):
        return "buried"
    metres = float(place.get("ash_m") or 0.0)
    if metres < 0.1:
        mm = max(metres * 1000.0, 0.1)
        return f"{mm:.1f} mm" if mm < 1 else f"{mm:.0f} mm"
    return f"{metres:.1f} m" if metres < 10 else f"{metres:.0f} m"


def _disc(rgb: np.ndarray, x: float, y: float, r: float, stops, *, add: bool = False,
          strength: float = 1.0) -> None:
    """A radial gradient disc: ``stops`` are (share of r, (r, g, b), alpha)."""
    if r <= 0.5:
        return
    h, w, _ = rgb.shape
    x0, x1 = max(0, int(x - r - 1)), min(w, int(x + r + 2))
    y0, y1 = max(0, int(y - r - 1)), min(h, int(y + r + 2))
    if x0 >= x1 or y0 >= y1:
        return
    yy, xx = np.mgrid[y0:y1, x0:x1]
    t = np.hypot(xx + 0.5 - x, yy + 0.5 - y) / r
    at = [s[0] for s in stops]
    colour = np.stack([np.interp(t, at, [s[1][k] for s in stops]) for k in range(3)], -1)
    alpha = np.interp(t, at, [s[2] for s in stops]) * (t <= 1.0) * strength
    patch = rgb[y0:y1, x0:x1]
    if add:
        patch += colour * alpha[..., None]
    else:
        _over(patch, colour, alpha)


def _hash(k: float) -> float:
    """The panel's fixed scatter (cataclysm-scene.js hash): 0..1."""
    value = math.sin(k * 12.9898 + 4.1414) * 43758.5453
    return value - math.floor(value)


def _segment(rgb: np.ndarray, x0: float, y0: float, x1: float, y1: float, half_width: float, stops,
             strength: float = 1.0) -> None:
    """A round-ended stroke from (x0, y0) to (x1, y1), its colour and alpha
    running along it by ``stops`` (share of the way, (r, g, b), alpha)."""
    h, w, _ = rgb.shape
    pad = half_width + 1
    left, right = max(0, int(min(x0, x1) - pad)), min(w, int(max(x0, x1) + pad) + 1)
    top, bottom = max(0, int(min(y0, y1) - pad)), min(h, int(max(y0, y1) + pad) + 1)
    if left >= right or top >= bottom:
        return
    yy, xx = np.mgrid[top:bottom, left:right] + 0.5
    dx, dy = x1 - x0, y1 - y0
    length = max(dx * dx + dy * dy, 1e-9)
    along = np.clip(((xx - x0) * dx + (yy - y0) * dy) / length, 0.0, 1.0)
    off = np.hypot(xx - (x0 + along * dx), yy - (y0 + along * dy))
    at = [stop[0] for stop in stops]
    colour = np.stack([np.interp(along, at, [stop[1][k] for stop in stops]) for k in range(3)], -1)
    alpha = np.interp(along, at, [stop[2] for stop in stops]) * np.clip(half_width - off + 0.5, 0.0, 1.0)
    _over(rgb[top:bottom, left:right], colour, alpha * strength)


def frames(world: Any, result: Mapping[str, Any], count: int, width: int,
           scales: Tuple[Tuple[float, float], Tuple[float, float]]) -> Iterator[Tuple[Any, str]]:
    """``count`` pictures ``width`` pixels square, from the eruption's start
    to its end, each with an English caption."""
    from PIL import Image, ImageDraw
    played = result["played"]
    facts = result.get("facts", {})
    local: Local = played["local"]
    near: Local = played["near"]
    plan = played["plan"]
    vei = int(facts.get("vei") or 0)
    scene = {"local": local.describe(), "near": near.describe(), "style": played["style"],
             "vei": vei, "umbrella_km": plan.get("umbrella_km") or 0.0}
    end_h = float(played["end_h"])
    duration = float(plan["duration_h"])
    explosive = played["style"] == "explosive"
    climax = float(played.get("climax_h") or 0.25 * duration)
    scene.update(pdc_km=float(played.get("pdc_km") or 0.0), climax_h=climax, duration_h=duration,
                 end_h=end_h, spread_h=float(plan.get("spread_h") or duration),
                 drift_kmh=played.get("drift_kmh") or (0.0, 0.0))
    size = int(max(64, min(width, 2048)))
    px = size / PANEL_PX                         # the panel's pixel, here
    seed = int(abs(local.lat0 * 1000 + local.lon0 * 7)) + 7
    ramp = max(0.2, end_h * 0.01)
    frames_air = played["local_air"]
    frames_down = played["local_deposit"]
    count_f = frames_air.shape[0]
    (air_lo, air_hi), (down_lo, down_hi) = scales
    plume = float(plan.get("plume_km") or 0.0)
    places = [row for row in result.get("places", []) if row.get("lat") is not None][:8]
    name_font = _font(13.5 * px, "body@600")
    chip_font = _font(11.0 * px, "sans@600")
    title = facts.get("volcano") or "the volcano"
    rng = np.random.default_rng(seed)
    rows_km = local.half_km - (np.arange(local.n) + 0.5) * local.cell_km
    cols_km = (np.arange(local.n) + 0.5) * local.cell_km - local.half_km
    pdc_km = float(played.get("pdc_km") or 0.0)
    # How far the flows ran along each of the ring's bearings: a front
    # stalls there, against the ridges that held it.
    ran_km = np.zeros(120)
    pdc_cover = played.get("pdc_cover")
    if pdc_cover is not None and pdc_km > 0:
        cover_n = np.asarray(pdc_cover).shape[0]
        for k in range(120):
            turn = (k + _hash(k)) / 120 * math.tau
            for step in range(1, 61):
                rr = pdc_km * step / 60
                col = int((rr * math.cos(turn) + near.half_km) / (2 * near.half_km) * cover_n)
                row = int((near.half_km - rr * math.sin(turn)) / (2 * near.half_km) * cover_n)
                if 0 <= row < cover_n and 0 <= col < cover_n and pdc_cover[row, col] >= 0.15:
                    ran_km[k] = rr

    def logged(values, low, high):
        out = (np.log10(np.maximum(values, 1e-12)) - low) / max(high - low, 1e-6)
        return np.where(values > 0, np.clip(out, 0.0, 1.0), 0.0)

    # The camera eases as the panel's does. Each frame is drawn on the
    # nearest wider of a ladder of views (each a two-thirds of the last),
    # then cropped and scaled to its own: the ground and its grains are
    # made once a rung.
    times = [scene_hours(index / max(count - 1, 1), end_h, explosive, climax) for index in range(count)]
    halves = [camera_half_km(scene, hours) for hours in times]
    widest = max(halves)
    ladder = [widest]
    while ladder[-1] / 1.5 >= min(halves) * 0.999:
        ladder.append(ladder[-1] / 1.5)
    rungs: Dict[int, Dict[str, Any]] = {}

    def rung(step: int) -> Dict[str, Any]:
        if step in rungs:
            return rungs[step]
        half = ladder[step]
        view = Local(local.lat0, local.lon0, half, size, local.radius_km)
        base = _ground(world, view, seed)
        # Grains at the panel's scales: in the ash square's cells for the
        # ash, in the near square's for the flows.
        ash_span = 2.0 * half / local.cell_km
        flow_span = 2.0 * half / near.cell_km
        grain = _noise(size, tuple(ash_span / s for s in (16, 8, 4, 2, 1)), seed + 1)
        twist = _noise(size, tuple(ash_span / s for s in (16, 8, 4, 2, 1)), seed + 2)
        flow_grain = _noise(size, tuple(flow_span / s for s in (12, 6, 3, 1.5)), seed + 3)
        flow_twist = _noise(size, tuple(flow_span / s for s in (12, 6, 3, 1.5)), seed + 4)
        fine = _noise(size, tuple(flow_span / s for s in (3, 1.5)), seed + 5)
        ash = _Reader(local, view, (twist * 1.3, grain * 1.3))
        # The cloud's slope across 2.8 of its cells, lit from the
        # north-west, as the panel reads it: smooth over the cells' edges.
        ash_nw = _Reader(local, view, (twist * 1.3 - 1.4, grain * 1.3 - 1.4))
        ash_se = _Reader(local, view, (twist * 1.3 + 1.4, grain * 1.3 + 1.4))
        flows = _Reader(near, view, (flow_twist * 0.35, flow_grain * 0.35))
        # The flows at the picture's pixels: how much of each they cover,
        # when they came and their channels.
        kinds: Dict[str, Dict[str, np.ndarray]] = {}
        for kind in ("lahar", "pdc", "lava"):
            cover = played.get(f"{kind}_cover")
            if cover is None or not np.asarray(cover).any():
                continue
            kinds[kind] = {"cover": flows(cover), "at": flows.hours(played[f"{kind}_at"]),
                           "channel": flows(played[f"{kind}_channel"])}
        angle = np.arctan2(*np.mgrid[0:size, 0:size] + 0.5 - size / 2.0)
        scale = size / (2.0 * half)                 # pixels a km
        least = max(18.0, 0.05 * PANEL_PX) if vei >= 6 else 18.0
        rungs[step] = dict(
            half=half, base=base, grain=grain, flow_grain=flow_grain, flow_twist=flow_twist, fine=fine,
            ash=ash, ash_nw=ash_nw, ash_se=ash_se, kinds=kinds,
            streak=0.5 + 0.5 * np.sin(angle * 38 + flow_grain * 4), scale=scale,
            column=max(least * px, min(170.0 * px, (2 + 0.6 * plume) * scale)),
            vent_r=max((13.0 if explosive else 9.0) * px, min(90.0 * px, (3.0 if explosive else 2.0) * scale)),
            caldera=float(facts.get("caldera_km") or 0.0) / 2.0 * scale,
            sea_points=[(east * scale + size / 2.0, size / 2.0 - north * scale, float(hour))
                        for east, north, hour in played.get("sea_entries", [])],
            yy_xx=np.mgrid[0:size, 0:size] + 0.5)
        return rungs[step]

    centre = size / 2.0

    for index in range(count):
        hours = times[index]
        step = max(k for k, value in enumerate(ladder) if value >= halves[index] * 0.999)
        here = rung(step)
        (base, grain, flow_grain, flow_twist, fine, ash, ash_nw, ash_se, kinds, streak, scale, column,
         vent_r, caldera, sea_points) = (here[name] for name in (
            "base", "grain", "flow_grain", "flow_twist", "fine", "ash", "ash_nw", "ash_se", "kinds",
            "streak", "scale", "column", "vent_r", "caldera", "sea_points"))
        yy, xx = here["yy_xx"]
        vei_ring = explosive and vei >= 6 and kinds.get("pdc") is not None
        zoom = here["half"] / halves[index]
        position = hours / max(end_h, 1e-9) * (count_f - 1)
        k = min(count_f - 2, int(position))
        mix = position - k
        air = frames_air[k] * (1 - mix) + frames_air[k + 1] * mix
        down = frames_down[k] * (1 - mix) + frames_down[k + 1] * mix
        clock = index * 0.35
        rgb = base.copy()
        # The ash on the ground darkens and greys it, the relief reading
        # through: a pale blanket where a dusting fell, darker in steps
        # through each tenfold of depth, a line at each (the isopachs).
        settled = ash(logged(down, down_lo, down_hi))
        if not explosive:
            dust = np.where(settled > 0.03, np.minimum(0.9, 1.1 * settled ** 0.9), 0.0) * ash.fade
            shade = 214 - 120 * settled ** 1.3 + grain * 10
            tone = np.stack([shade + 4, shade + 1, shade - 4], -1)
            rgb *= 1 - dust[..., None] + dust[..., None] * tone / 255.0
            _over(rgb, tone, 0.3 * dust)
        else:
            metres = 10.0 ** (down_lo + settled * (down_hi - down_lo))
            depth_log = np.log10(np.maximum(metres, 1e-6))
            depth = np.clip((depth_log + 3.6) / 3.6, 0.0, 1.0)
            band = np.clip(depth_log + 3.3, 0.0, 4.0)
            step = _smoothstep(0.7, 1.0, band % 1.0)
            dust = (np.minimum(0.92, 0.5 + 0.45 * depth) * _smoothstep(-3.4, -3.1, depth_log)
                    * (settled > 0.003) * ash.fade)
            shade = 228 - 132 * depth ** 0.8 - 10 * step + grain * 8
            tone = np.stack([shade + 4, shade + 1, shade - 5], -1)
            rgb *= 1 - dust[..., None] + dust[..., None] * tone / 255.0
            _over(rgb, tone, 0.3 * dust)
            level = np.floor(np.where(dust > 0, depth_log + 3.0, -9.0))
            line = np.zeros((size, size))
            line[:, 1:] += level[:, 1:] != level[:, :-1]
            line[1:, :] += level[1:, :] != level[:-1, :]
            line = np.clip(_blur(np.minimum(line, 1.0) * (level > -1) * (level < 4), 0.6 * px) * 2.0, 0.0, 1.0)
            if line.any():
                _over(rgb, np.array([58.0, 52.0, 46.0]), 0.5 * line)
        # The flows: drawn onto their own layer, then laid down with a soft
        # shadow under them.
        layer = np.zeros((size, size, 3))
        alpha = np.zeros((size, size))
        heat = np.zeros((size, size))

        def lay(colour, a):
            _over(layer, colour, a)
            alpha[:] = alpha + a * (1 - alpha)
        mud = kinds.get("lahar")
        if mud is not None:
            age = hours - mud["at"]
            shown = np.clip((age + ramp) / ramp, 0.0, 1.0) * (mud["cover"] > 0.3)
            if shown.any():
                wet = np.clip(1 - age / 36.0, 0.0, 1.0)
                sheen = mud["channel"] * wet
                colour = np.stack([112 - 34 * wet + 18 * sheen, 92 - 28 * wet + 14 * sheen,
                                   70 - 20 * wet + 10 * sheen], -1) + flow_grain[..., None] * 13
                front = np.clip(1 - np.maximum(age, 0.0) / (4 * ramp), 0.0, 1.0) * (age < 4 * ramp)
                churn = 0.5 + 0.5 * np.sin(clock * 6 + flow_grain * 9 + flow_twist * 5)
                colour += np.stack([(78 + 40 * churn), (62 + 30 * churn), (40 + 18 * churn)], -1) * front[..., None]
                lay(colour, 0.94 * _smoothstep(0.38, 0.6, mud["cover"]) * shown)
        flow = kinds.get("pdc")
        if flow is not None:
            age = hours - flow["at"]
            seen = (flow["cover"] > 0.2) & (age > -ramp)
            if seen.any():
                shown = np.clip((age + ramp) / ramp, 0.0, 1.0)
                hot = np.clip(1 - age / 5.0, 0.0, 1.0)
                # Ignimbrite: a warm pinkish-tan sheet, darkest where it
                # ponded in the valleys, with a darker rim.
                valley = np.clip(flow["channel"] * 1.4, 0.0, 1.0)
                rim = 1 - _smoothstep(0.36, 0.62, flow["cover"])
                colour = np.stack([216 - 30 * valley + 14 * streak + flow_grain * 18 - 34 * rim + 40 * hot,
                                   174 - 38 * valley + 10 * streak + flow_grain * 16 - 40 * rim + 18 * hot,
                                   146 - 40 * valley + 8 * streak + flow_grain * 14 - 40 * rim - 30 * hot], -1)
                a = 0.95 * _smoothstep(0.36, 0.58, flow["cover"]) * shown
                front = seen & (age < 5 * ramp)
                if front.any():
                    kf = np.where(front, 1 - np.maximum(age, 0.0) / (5 * ramp), 0.0)
                    puff = 0.5 + 0.5 * np.sin(clock * 5 + flow_grain * 11 + flow_twist * 7)
                    cloud_shade = 176 + 66 * puff
                    billow = np.stack([cloud_shade, cloud_shade - 3, cloud_shade - 9], -1)
                    colour = colour * (1 - kf[..., None]) + billow * kf[..., None]
                    a = np.maximum(a, 0.9 * kf * _smoothstep(0.2, 0.42, flow["cover"] + 0.12 * puff) * shown)
                lay(colour, np.where(seen, a, 0.0))
                heat = np.maximum(heat, np.where(seen & (flow["cover"] > 0.5) & (age >= 0),
                                                 0.7 * np.clip(1 - age / 4.0, 0.0, 1.0), 0.0))
        lava = kinds.get("lava")
        if lava is not None:
            age = hours - lava["at"]
            shown = np.clip((age + ramp) / ramp, 0.0, 1.0) * (lava["cover"] > 0.3)
            if shown.any():
                live = hours <= duration + 6
                cooling = np.maximum(age, 0.0) * ((1 - 0.85 * lava["channel"] ** 1.3) if live else 1.0)
                colour = lava_colour(cooling)
                crust = cooling > 6
                crack = np.abs(fine)
                glowing = np.clip(1 - cooling / 160.0, 0.0, 1.0)
                lit = crust & (crack < 0.06) & (glowing > 0)
                kc = np.where(lit, (1 - crack / 0.06) * glowing, 0.0)[..., None]
                cracked = colour + (np.array([255.0, 110.0, 0.0]) - colour) * kc * np.array([1.0, 0.8, 1.0])
                rough = (0.86 + 0.14 * flow_grain)[..., None]
                colour = np.where(crust[..., None], np.where(lit[..., None], cracked, colour * rough), colour)
                kf = np.clip(1 - np.maximum(age, 0.0) / (3 * ramp), 0.0, 1.0) * (age < 3 * ramp)
                colour += (np.array([255.0, 246.0, 196.0]) - colour) * kf[..., None]
                lay(colour, 0.97 * _smoothstep(0.38, 0.6, lava["cover"]) * shown)
                heat = np.maximum(heat, np.where((lava["cover"] > 0.5) & (age >= 0),
                                                 np.clip(1 - cooling / 60.0, 0.0, 1.0), 0.0))
        if alpha.any():
            shadow = _shifted(_blur(alpha, 1.5 * px), 0, max(1, int(round(px))))
            rgb *= 1 - 0.5 * shadow[..., None]
            ready = np.where(alpha[..., None] > 1e-6, layer / np.maximum(alpha[..., None], 1e-6), 0.0)
            _over(rgb, ready, alpha)
        if heat.any():
            glow = _blur(heat, 5.0 * px)
            rgb += np.stack([255 * glow, (70 + 110 * glow) * glow, 20 * glow], -1) * 0.75
        # Steam where lava runs into the sea.
        for x, y, start in sea_points:
            age = hours - start
            if age < 0 or age > duration + 24:
                continue
            strength = age if age < 1 else max(0.0, 1 - max(0.0, hours - duration) / 24.0)
            for puff_k in range(6):
                phase = (clock * 0.35 + puff_k / 6) % 1
                _disc(rgb, x + math.sin(puff_k * 2.1) * 6 * px + phase * 10 * px, y - phase * 26 * px,
                      (6 + 22 * phase) * px, [(0, (250, 250, 248), 0.95), (0.6, (236, 238, 240), 0.5),
                                              (1, (230, 232, 236), 0.0)],
                      strength=strength * 0.55 * (1 - phase))
        # A collapsing caldera.
        if caldera > 0 and hours > 0.35 * duration:
            f = float(_smoothstep(0.35 * duration, 0.9 * duration, np.array(hours)))
            r = max(7.0 * px, caldera)
            _disc(rgb, centre + 0.15 * r, centre + 0.18 * r, r,
                  [(0, (46, 40, 36), 0.95), (0.75, (66, 58, 50), 0.9), (1, (90, 80, 70), 0.0)],
                  strength=0.25 + 0.75 * f)
            # Its walls, lit on the south-east face, and after the eruption
            # a dark lake on its floor.
            yy_c, xx_c = here["yy_xx"]
            ring_d = np.abs(np.hypot(xx_c - centre, yy_c - centre) - 0.92 * r)
            wall = np.clip(1 - ring_d / max(1.0, 0.09 * r), 0.0, 1.0) * f
            sun = np.clip(((xx_c - centre) + (yy_c - centre)) / max(r, 1e-6) / 1.4, -1.0, 1.0)
            tone = 130 + 100 * sun
            _over(rgb, np.stack([tone, tone - 10, tone - 24], -1), 0.8 * wall)
            filled = float(_smoothstep(duration, duration + 0.4 * (end_h - duration), np.array(hours)))
            if filled > 0:
                _disc(rgb, centre, centre, 0.8 * r,
                      [(0, (58, 98, 118), 1.0), (0.85, (28, 52, 70), 1.0), (1, (28, 52, 70), 0.0)],
                      strength=filled)
        # The cloud, and its shadow cast to the south-east.
        air_level = logged(air, air_lo, air_hi)
        thick = ash(air_level)
        if thick.max() > 0.08:
            # In tones by how much ash it holds: a thin tan haze the land
            # reads through, thickening to bright billowed tops.
            lit = np.clip((ash_nw(air_level) - ash_se(air_level)) * 9, -1.0, 1.0)
            drift = int(clock * 0.6) * 3
            billow = 1 - 2 * np.abs(np.roll(grain, drift, axis=1))
            density = _smoothstep(0.25, 0.95, thick + grain * 0.05)
            light = 160 + 64 * density + 34 * lit + 34 * billow * density + 10 * grain
            cover = np.where(thick > 0.08, 0.16 * _smoothstep(0.08, 0.3, thick) + 0.7 * density ** 1.3,
                             0.0) * ash.fade
            shadow = _shifted(_blur(cover, 3 * px), int(9 * px), int(12 * px))
            rgb *= 1 - 0.24 * shadow[..., None]
            _over(rgb, np.stack([light + 12 - 6 * density, light + 4 - 2 * density, light - 12 + 4 * density], -1),
                  cover)
        # The umbrella's spreading edge: a gravity current about its
        # drifting ash, thick over the column, thinner out, with a lit head.
        reach_r = umbrella_km(plan, hours)
        fading = 1 - float(_smoothstep(duration, duration + max(12.0, 0.5 * duration), np.array(hours)))
        if explosive and reach_r > 0 and hours > 0.02 and fading > 0.01:
            mass = air.sum()
            follow = float(_smoothstep(0.0, float(plan.get("spread_h") or duration), np.array(hours)))
            ce = float((air.sum(0) * cols_km).sum() / mass) * follow if mass > 0 else 0.0
            cn = float((air.sum(1) * rows_km).sum() / mass) * follow if mass > 0 else 0.0
            cx, cy = centre + ce * scale, centre - cn * scale
            dx, dy = xx - cx, yy - cy
            dist = np.hypot(dx, dy)
            theta = np.arctan2(dy, dx)
            radius = reach_r * scale
            lobes = int(np.clip(round(radius / 6), 28, 140))
            lump = (0.03 * np.sin(7 * theta + 1.3 + 0.08 * hours) + 0.02 * np.sin(13 * theta + 4.1 - 0.11 * hours)
                    + 0.012 * np.sin(23 * theta + 2.2)
                    + 0.014 * (np.abs(np.sin(lobes * theta / 2 + 0.4 * np.sin(3 * theta) + 0.05 * hours)) ** 0.6 - 0.75))
            edge_r = radius * (1 + lump)
            inside = _edge(edge_r - dist)
            vent_d = np.hypot(xx - centre, yy - centre) / np.maximum(edge_r, 1e-6)
            out = np.clip(dist / np.maximum(edge_r, 1e-6), 0.0, 1.0)
            share = np.clip(0.5 * vent_d + 0.5 * out, 0.0, 1.0)
            body = np.interp(share, [0, 0.3, 0.65, 0.9, 1.0], [0.78, 0.5, 0.24, 0.34, 0.5]) * inside * fading
            shadow = _shifted(_blur(inside, 6 * px), int(8 * px), int(11 * px))
            rgb *= 1 - 0.16 * fading * shadow[..., None]
            _over(rgb, np.stack([232 - 14 * share, 226 - 14 * share, 214 - 14 * share], -1), body)
            width = max(4 * px, min(36 * px, 0.05 * radius))
            head = np.clip(1 - (edge_r - dist) / width, 0.0, 1.0) ** 1.5 * inside
            sun = -(dx + dy) / np.maximum(dist, 1e-6) / math.sqrt(2)
            head_tone = 215 + 37 * sun
            _over(rgb, np.stack([head_tone + 4, head_tone + 1, head_tone - 6], -1), 0.86 * head * fading)
            crisp = np.clip(1 - np.abs(edge_r - dist) / max(1.0, px), 0.0, 1.0)
            _over(rgb, np.array([150.0, 140.0, 128.0]), 0.55 * crisp * fading)
        # A great eruption's column falling all round: a ring of flows
        # racing out from the vent at its climax.
        if vei_ring and pdc_km > 0:
            onset = 0.01 * duration
            kmh = 0.7 * pdc_km / max(climax - onset, 1e-3)
            ring_km = (hours - onset) * kmh
            if 0 < ring_km < pdc_km:
                weight = 1 - (ring_km / pdc_km) ** 3
                placed = []
                for k in range(120):
                    turn = (k + _hash(k)) / 120 * math.tau
                    ran = ran_km[k]
                    if ran <= 0:
                        continue
                    lead = 0.86 + 0.2 * _hash(k + 7) + 0.05 * math.sin(5 * turn + clock * 1.7)
                    rr = min(ring_km * lead, ran)
                    stalled = (min(1.0, max(0.0, 1 - (ring_km * lead - ran) / (0.3 * pdc_km)))
                               if ring_km * lead > ran else 1.0)
                    if stalled <= 0.02:
                        continue
                    x = centre + rr * math.cos(turn) * scale
                    y = centre - rr * math.sin(turn) * scale
                    b = max(4 * px, 0.17 * rr * scale * (0.55 + 0.9 * _hash(k + 13) ** 2))
                    placed.append((x, y, centre + 0.3 * (x - centre), centre + 0.3 * (y - centre), b,
                                   weight * stalled))
                for x, y, bx, by, b, w in placed:
                    _segment(rgb, bx, by, x, y, 0.45 * b, [(0, (70, 58, 48), 0.0), (0.55, (84, 70, 58), 0.5),
                                                            (1, (110, 94, 80), 0.8)], strength=w)
                for x, y, bx, by, b, w in placed:
                    _disc(rgb, x, y, b * 1.6, [(0, (255, 120, 40), 0.36), (1, (255, 80, 20), 0.0)],
                          add=True, strength=w)
                for x, y, bx, by, b, w in placed:
                    _disc(rgb, x - 0.3 * b, y - 0.35 * b, b,
                          [(0, (232, 222, 208), 0.95), (0.55, (146, 132, 116), 0.92), (1, (84, 72, 62), 0.0)],
                          strength=w)
        # The vent's fire while it erupts, fading after; the column over it.
        live = hours <= duration
        fade = 1.0 if live else max(0.0, 1 - (hours - duration) / max(24.0, duration))
        # An explosive vent wanes after its climax rather than going out.
        wane = 1.0 if live else math.exp(-(hours - duration) / (duration + 12))
        strength = ((1.0 if live else max(0.2, 0.9 * wane)) if explosive
                    else (0.9 if live else 0.3 * fade))
        if strength > 0.01:
            _disc(rgb, centre, centre, vent_r * 3.4,
                  [(0, (255, 96, 20), 0.6), (0.4, (255, 60, 0), 0.2), (1, (255, 40, 0), 0.0)],
                  add=True, strength=strength)
            _disc(rgb, centre, centre, vent_r,
                  [(0, (255, 255, 240), 1.0), (0.25, (255, 214, 90), 0.95), (0.6, (255, 90, 10), 0.5),
                   (1, (255, 60, 0), 0.0)], add=True, strength=strength)
        if explosive and (live or wane > 0.08):
            r = column * (0.35 + 0.65 * min(1.0, hours / 0.6)) * (0.45 + 0.55 * wane)
            dim = 0.4 + 0.6 * wane
            _disc(rgb, centre + r * 0.35, centre + r * 0.45, r * 1.6,
                  [(0, (20, 18, 16), 0.38), (0.6, (20, 18, 16), 0.14), (1, (20, 18, 16), 0.0)], strength=dim)
            # The vent's fire lighting the cloud round the column's foot,
            # and the dark skirt of ash it boils up out of.
            _disc(rgb, centre, centre, r * 1.9,
                  [(0, (255, 120, 40), 0.0), (0.5, (255, 120, 40), 0.55), (0.7, (255, 84, 20), 0.3),
                   (1, (255, 60, 0), 0.0)], add=True, strength=wane)
            _disc(rgb, centre + 0.08 * r, centre + 0.1 * r, r * 1.25,
                  [(0, (46, 38, 32), 0.9), (0.7, (62, 52, 44), 0.72), (0.88, (84, 70, 58), 0.3),
                   (1, (84, 70, 58), 0.0)], strength=dim)
            for k in range(9):
                turn = k / 9 * math.tau + clock * 0.25 * (1 if k % 2 else -1)
                swell = 0.5 + 0.5 * math.sin(clock * 1.3 + k * 1.7)
                br = r * (0.42 + 0.12 * swell)
                bx = centre + math.cos(turn) * r * 0.55
                by = centre + math.sin(turn) * r * 0.55
                _disc(rgb, bx - br * 0.1, by - br * 0.1, br,
                      [(0, (236, 232, 224), 0.96), (0.55, (150, 142, 132), 0.92), (1, (84, 76, 68), 0.0)],
                      strength=dim)
            _disc(rgb, centre - r * 0.08, centre - r * 0.1, r * 0.75,
                  [(0, (240, 236, 228), 1.0), (0.6, (178, 170, 160), 0.95), (1, (140, 134, 124), 0.0)],
                  strength=dim)
        picture = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), mode="RGB")
        draw = ImageDraw.Draw(picture)
        for _ in range(2 if explosive and live and vei >= 5 else 0):
            # Lightning from the column out through the ash of a big one.
            turn = rng.uniform(0, math.tau)
            points = [(centre + math.cos(turn) * column * 0.25, centre + math.sin(turn) * column * 0.25)]
            for _ in range(8):
                turn += rng.uniform(-0.6, 0.6)
                x, y = points[-1]
                points.append((x + math.cos(turn) * column * 0.19, y + math.sin(turn) * column * 0.19))
            draw.line(points, fill=(150, 170, 255), width=max(2, int(4 * px)))
            draw.line(points, fill=(250, 252, 255), width=max(1, int(1.4 * px)))
        if zoom > 1.0005:
            # This frame's own view, out of its rung's.
            side = size / zoom
            corner = (size - side) / 2.0
            picture = picture.crop((corner, corner, corner + side, corner + side)).resize(
                (size, size), Image.Resampling.LANCZOS)
            draw = ImageDraw.Draw(picture)
            scale *= zoom
            column *= zoom
        # The towns: a ring in the colour of their fate, the name and the
        # fate beside it, clear of each other and of the column.
        taken: List[Tuple] = []
        keep = (0.8 * column if explosive and live else 12 * px)
        taken.append((centre - keep, centre - keep, centre + keep, centre + keep))
        rows = []
        for row in places:
            east, north = local.offsets(float(row["lat"]), float(row["lon"]))
            x = east * scale + centre
            y = centre - north * scale
            if not (-20 <= x <= size + 20 and -20 <= y <= size + 20):
                continue
            rows.append((row, x, y))
            taken.append((x - 7 * px, y - 7 * px, x + 7 * px, y + 7 * px))
        for row, x, y in rows:
            arrived = None if row["fate"] == "safe" else row.get("buried_at_h", row.get("ash_from_h"))
            shown = arrived is None or hours >= arrived
            colour = FATE_COLOURS.get(row["fate"], (255, 255, 255)) if shown else (243, 239, 230)
            ring = 5.5 * px
            draw.ellipse((x - ring, y - ring, x + ring, y + ring), outline=(12, 14, 18), width=max(2, int(3 * px)))
            draw.ellipse((x - ring, y - ring, x + ring, y + ring), outline=colour, width=max(1, int(1.8 * px)))
            name = str(row["name"])
            chip = _chip(row) if shown else ""
            name_w = fallback_text_length(draw, name, name_font)
            chip_w = fallback_text_length(draw, chip, chip_font) + 12 * px if chip else 0.0
            box = _place_label(x, y, name_w + (6 * px + chip_w if chip else 0.0), 17 * px, taken, size, 10 * px)
            taken.append(box)
            middle = (box[1] + box[3]) / 2
            draw_fallback_text(draw, (box[0], middle), name, name_font, (33, 29, 24), anchor="lm",
                      stroke_width=max(1, int(round(1.6 * px))), stroke_fill=(246, 241, 229))
            if chip:
                left = box[0] + name_w + 6 * px
                draw.rounded_rectangle((left, box[1] + px, left + chip_w, box[1] + 16 * px),
                                       radius=7.5 * px, fill=(14, 16, 20))
                draw_fallback_text(draw, (left + 6 * px, middle), chip, chip_font, colour, anchor="lm")
        when = f"day {hours / 24:.1f}" if played["days"] else f"hour {hours:.0f}"
        yield picture, f"The waking of {title} | {when} | {index + 1}/{count}"


def film(world_dir: str, event: Mapping[str, Any], count: int, width: int,
         subject: str = "") -> Iterator[Tuple[Any, str]]:
    """The frames of an eruption's animation for an export."""
    from .cataclysm import _scene_scales, simulate, world_for
    result = simulate(world_dir, event, subject=subject)
    if result.get("played") is None:
        raise ValueError("Only an eruption has a scene to film.")
    world = world_for(world_dir, subject=subject)
    yield from frames(world, result, count, width, _scene_scales(result["played"]))
