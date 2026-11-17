"""
Painted raster brush stamps.

The vector symbols this replaces were flat: a polygon filled with one colour and
another polygon filled with a darker one. Read close up, that is obviously a
computer drawing shapes. A painted map symbol has soft irregular edges, tonal
variation across its body, and light falling on it from a consistent direction.

So each stamp here is built as a little piece of terrain rather than as an icon:

    1. a silhouette mask, its outline warped by noise so no two are identical
    2. a distance transform inside that mask, giving a rounded height field
    3. surface normals from the gradient of that height
    4. directional lighting against those normals, plus ambient and a rim
    5. a colour ramp keyed to height, so tops catch light and bases sink
    6. fractal texture, so the body is never a flat wash
    7. a soft contact shadow baked into the sprite's own alpha

Every kind is generated in several variants at import time, then cached at each
size it gets asked for. Drawing is a plain alpha paste, which is a fast C path
in Pillow -- important, because a regional sheet stamps tens of thousands.
"""

import numpy as np
from PIL import Image, ImageFilter

RES = 192                 # sprite build resolution; downsampled when stamped
# A stamp drawn wider than its RES build -- a high peak or a city on a Full
# plate is 300 to 480 working pixels, a plate's closer look as large -- is
# taken from a second build at this resolution instead, so it is scaled down
# and stays as sharp as the plate. Scaled up from 192 it came out soft
# beside the coast and rivers drawn at the plate's own pixels.
FINE_RES = 576
LIGHT = np.array([-0.55, -0.62, 0.56])   # from the upper left, as maps are lit
LIGHT = LIGHT / np.linalg.norm(LIGHT)


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

def _fbm(rng, shape, scale, octaves=4, gain=0.55):
    """Fractal noise by upsampling white noise at halving scales."""
    H, W = shape
    total = np.zeros(shape, np.float32)
    amp, norm, sc = 1.0, 0.0, float(scale)
    for _ in range(octaves):
        hh = max(2, int(H / max(sc, 1.0)))
        ww = max(2, int(W / max(sc, 1.0)))
        lay = rng.normal(0, 1, (hh, ww)).astype(np.float32)
        lay = np.asarray(Image.fromarray(lay, mode="F").resize((W, H), Image.BICUBIC))
        total += amp * lay
        norm += amp
        amp *= gain
        sc = max(1.5, sc * 0.5)
    return total / max(norm, 1e-6)


def _ramp(stops):
    vals = np.array([s[0] for s in stops], np.float32)
    cols = np.array([s[1] for s in stops], np.float32)

    def f(t):
        out = np.empty(t.shape + (3,), np.float32)
        for c in range(3):
            out[..., c] = np.interp(t, vals, cols[:, c])
        return out
    return f


def _inner_distance(mask, iters=110):
    """
    Distance from each interior pixel to the outside, in pixels.

    Chamfer relaxation rather than a true Euclidean transform: at this sprite
    size the difference is invisible, and it avoids a scipy dependency. A
    fine build (FINE_RES) needs three times the passes, so it asks OpenCV's
    transform, which gives the same distances in one.
    """
    if mask.shape[0] > RES:
        try:
            import cv2
        except ImportError:
            iters = int(iters * mask.shape[0] / RES)
        else:
            inside = np.pad(mask.astype(np.uint8), 1)
            return cv2.distanceTransform(inside, cv2.DIST_L2, 5)[1:-1, 1:-1].astype(np.float32)
    BIG = np.float32(1e6)
    d = np.where(mask, BIG, np.float32(0.0)).astype(np.float32)
    for _ in range(iters):
        prev = d
        n = np.minimum.reduce([
            np.roll(d, 1, 0) + 1.0, np.roll(d, -1, 0) + 1.0,
            np.roll(d, 1, 1) + 1.0, np.roll(d, -1, 1) + 1.0,
            np.roll(np.roll(d, 1, 0), 1, 1) + 1.414,
            np.roll(np.roll(d, 1, 0), -1, 1) + 1.414,
            np.roll(np.roll(d, -1, 0), 1, 1) + 1.414,
            np.roll(np.roll(d, -1, 0), -1, 1) + 1.414,
        ])
        d = np.where(mask, np.minimum(d, n), 0.0)
        if np.array_equal(d, prev):
            break
    return d


def _blur(a, r):
    """
    Separable box blur, three passes, which converges on a Gaussian.

    Pillow's GaussianBlur refuses float ("F") images, and these height fields
    are float throughout -- round-tripping them through uint8 to borrow it would
    quantise exactly the smooth gradients the shading depends on.
    """
    if r <= 0.4:
        return a.astype(np.float32)
    k = max(1, int(round(r)))
    out = a.astype(np.float32)
    win = 2 * k + 1
    for _ in range(3):
        pad = np.pad(out, ((k, k), (0, 0)), mode="edge")
        c = np.cumsum(pad, axis=0)
        c = np.vstack([np.zeros((1, out.shape[1]), np.float32), c])
        out = (c[win:, :] - c[:-win, :]) / win
        pad = np.pad(out, ((0, 0), (k, k)), mode="edge")
        c = np.cumsum(pad, axis=1)
        c = np.hstack([np.zeros((out.shape[0], 1), np.float32), c])
        out = (c[:, win:] - c[:, :-win]) / win
    return out


def _grid(res):
    y, x = np.mgrid[0:res, 0:res].astype(np.float32)
    return (x / (res - 1)) * 2 - 1, (y / (res - 1)) * 2 - 1     # x,y in [-1,1]


def _shade(mask, rng, ramp, *, height_pow=0.55, relief=2.6, ambient=0.44,
           texture=0.16, tex_scale=14.0, rim=0.20, tint=1.0,
           height_from=None, edge_soft=1.1):
    """
    Turn a silhouette into a lit, textured, soft-edged RGBA sprite.

    `height_from` overrides the distance-derived height when a shape needs a
    specific form (a cone's ridge, a crystal's facets) rather than a rounded
    body.
    """
    res = mask.shape[0]
    # Texture and edge widths are pixels of a RES build; a fine build draws
    # the same stamp, so they grow with it.
    k = res / RES
    tex_scale, edge_soft = tex_scale * k, edge_soft * k
    dist = _inner_distance(mask)
    if dist.max() > 0:
        h = (dist / dist.max()) ** height_pow
    else:
        h = dist
    if height_from is not None:
        h = np.clip(height_from, 0, 1)
    h = _blur(h, res / 90.0)

    gy, gx = np.gradient(h)
    nx, ny = -gx * relief * res / 96.0, -gy * relief * res / 96.0
    nz = np.ones_like(h)
    ln = np.sqrt(nx * nx + ny * ny + nz * nz)
    diff = np.clip((nx * LIGHT[0] + ny * LIGHT[1] + nz * LIGHT[2]) / ln, 0, 1)

    col = ramp(np.clip(h, 0, 1))
    lit = ambient + (1.0 - ambient) * diff
    # A rim of light along the upper edge reads as a lit crest.
    edge = np.clip(1.0 - h * 2.2, 0, 1) * np.clip(-ny, 0, 1)
    lit = lit + rim * edge

    tex = _fbm(rng, (res, res), tex_scale, octaves=4)
    lit = lit * (1.0 + texture * tex)

    rgb = np.clip(col * lit[..., None] * tint, 0, 255)

    alpha = np.clip(_blur(mask.astype(np.float32), edge_soft) * 1.25, 0, 1)
    # Nibble the outline with noise so the edge is never mathematically clean.
    alpha = np.clip(alpha - np.clip(_fbm(rng, (res, res), 5.0 * k, 3) * 0.30, 0, 1)
                    * (alpha > 0.02) * (alpha < 0.85), 0, 1)

    out = np.zeros((res, res, 4), np.float32)
    out[..., :3] = rgb
    out[..., 3] = alpha * 255
    return out


def _contact_shadow(sprite, spread=0.10, strength=110, lift=0.03):
    """
    Bake a soft shadow under the stamp.

    Cheaper than shadowing at draw time -- one blur here instead of one blurred
    layer per sheet -- and it keeps every symbol's shadow correctly beneath it
    when stamps overlap.
    """
    res = sprite.shape[0]
    a = sprite[..., 3] / 255.0
    ground = np.zeros_like(a)
    band = int(res * 0.20)
    ground[-band:, :] = a[-band:, :]
    sh = _blur(ground, res * spread)
    sh = np.clip(sh * 1.6, 0, 1)
    sh = np.roll(sh, int(res * lift), axis=0)

    out = np.zeros_like(sprite)
    out[..., :3] = 44.0
    out[..., 3] = sh * strength
    # composite the sprite over its own shadow
    sa = sprite[..., 3:4] / 255.0
    oa = out[..., 3:4] / 255.0
    na = sa + oa * (1 - sa)
    rgb = (sprite[..., :3] * sa + out[..., :3] * oa * (1 - sa)) / np.maximum(na, 1e-6)
    res_arr = np.concatenate([rgb, na * 255], axis=-1)
    return res_arr


def _warp_circle(x, y, cx, cy, r, rng, res, rough=0.28, freq=4.0):
    """A disc with a noise-warped boundary."""
    n = _fbm(rng, (res, res), res / (freq * 2.4), octaves=3)
    d = np.hypot(x - cx, y - cy) + n * rough * r
    return d < r


# ---------------------------------------------------------------------------
# shape builders — each returns an RGBA float array
# ---------------------------------------------------------------------------

ROCK = _ramp([(0.0, (74, 66, 62)), (0.25, (104, 94, 88)), (0.55, (140, 130, 122)),
              (0.8, (168, 158, 150)), (1.0, (192, 184, 176))])
ROCK_WARM = _ramp([(0.0, (78, 62, 54)), (0.3, (116, 96, 82)), (0.7, (156, 136, 118)),
                   (1.0, (186, 168, 150))])
GRASS = _ramp([(0.0, (92, 108, 62)), (0.45, (124, 146, 84)), (1.0, (156, 176, 108))])
SAND = _ramp([(0.0, (176, 152, 106)), (0.5, (214, 192, 142)), (1.0, (238, 222, 178))])


def _mountain(rng, res, snow=0.0, warm=False):
    x, y = _grid(res)
    ground = 0.88

    npk = int(rng.integers(2, 4))
    mask = np.zeros((res, res), bool)
    hf = np.zeros((res, res), np.float32)
    # Warp is scaled by (1 - t) so it roughens the flanks but leaves the summit
    # sharp. Applied uniformly it eats the peak and the glyph stops reading as a
    # mountain at all.
    warp = _fbm(rng, (res, res), res / 7.0, octaves=4) * 0.085

    peaks = []
    for k in range(npk):
        cx = float(rng.uniform(-0.40, 0.40)) if k else float(rng.uniform(-0.14, 0.14))
        top = float(rng.uniform(-0.55, -0.18)) if k else float(rng.uniform(-0.95, -0.72))
        half = float(rng.uniform(0.30, 0.50)) if k else float(rng.uniform(0.46, 0.66))
        peaks.append((cx, top, half))

    for cx, top, half in peaks:
        t = np.clip((ground - y) / max(ground - top, 1e-3), 0, 1)
        wid = half * (1.0 - t) ** 0.88 + 0.012
        inside = (np.abs(x - cx) < wid + warp * (1.0 - t)) & (y < ground) & (y > top)
        mask |= inside
        # Height field: full at the ridge line, falling to the flanks, so the
        # lighting produces a lit face and a shadowed face across the crest.
        ridge = np.clip(1.0 - np.abs(x - cx) / np.maximum(wid, 1e-3), 0, 1)
        hf = np.maximum(hf, np.where(inside, 0.30 + 0.70 * ridge * (0.35 + 0.65 * t), 0))

    if not mask.any():
        return None

    hf = _blur(hf, res / 80.0)
    ramp = ROCK_WARM if warm else ROCK
    spr = _shade(mask, rng, ramp, relief=3.4, ambient=0.38, texture=0.20,
                 tex_scale=8.0, rim=0.28, height_from=hf / max(hf.max(), 1e-6))

    if snow > 0.01:
        highest = min(p[1] for p in peaks)
        line = highest + (ground - highest) * (0.62 - 0.34 * snow)
        edge = _fbm(rng, (res, res), res / 16.0, octaves=3) * 0.055
        cap = mask & ((y + edge) < line)
        capf = _blur(cap.astype(np.float32), res / 150.0)[..., None]
        # Multiply the existing shading rather than replacing it, so the snow
        # keeps the lit and shadowed faces instead of flattening to white.
        lum = np.clip(spr[..., :3].mean(axis=-1, keepdims=True) / 150.0, 0.55, 1.25)
        snow_col = np.array([236, 241, 247], np.float32) * lum
        spr[..., :3] = spr[..., :3] * (1 - capf * 0.95) + snow_col * capf * 0.95
    return spr


def _hill(rng, res):
    x, y = _grid(res)
    cx = float(rng.uniform(-0.12, 0.12))
    r = float(rng.uniform(0.62, 0.86))
    mask = _warp_circle(x, y, cx, 0.60, r, rng, res, rough=0.22) & (y < 0.72)
    if not mask.any():
        return None
    return _shade(mask, rng, GRASS, height_pow=0.62, relief=2.0, ambient=0.50,
                  texture=0.15, tex_scale=12.0, rim=0.16)


def _conifer(rng, res, col):
    x, y = _grid(res)
    ramp = _ramp([(0.0, tuple(np.array(col) * 0.42)),
                  (0.45, tuple(np.array(col) * 0.78)),
                  (1.0, tuple(np.clip(np.array(col) * 1.22, 0, 255)))])
    ground = 0.88
    top = float(rng.uniform(-0.92, -0.72))
    tiers = int(rng.integers(3, 5))
    mask = np.zeros((res, res), bool)
    warp = _fbm(rng, (res, res), res / 14.0, octaves=3) * 0.09
    lean = float(rng.uniform(-0.06, 0.06))

    for k in range(tiers):
        f0 = k / tiers
        f1 = (k + 1.6) / tiers
        ytop = top + (ground - top) * f0
        ybot = min(ground, top + (ground - top) * f1)
        t = np.clip((ybot - y) / max(ybot - ytop, 1e-3), 0, 1)
        wid = (0.40 - 0.20 * f0) * (1.0 - t) ** 0.7
        mask |= (np.abs(x - lean * (y - ground)) < wid + warp) & (y < ybot) & (y > ytop)

    trunk = (np.abs(x) < 0.055) & (y > 0.55) & (y < ground)
    mask |= trunk
    if not mask.any():
        return None
    return _shade(mask, rng, ramp, height_pow=0.5, relief=2.4, ambient=0.46,
                  texture=0.19, tex_scale=8.0, rim=0.22)


def _broadleaf(rng, res, col):
    x, y = _grid(res)
    ramp = _ramp([(0.0, tuple(np.array(col) * 0.44)),
                  (0.5, tuple(np.array(col) * 0.84)),
                  (1.0, tuple(np.clip(np.array(col) * 1.26, 0, 255)))])
    mask = np.zeros((res, res), bool)
    for _ in range(int(rng.integers(3, 6))):
        cx = float(rng.uniform(-0.34, 0.34))
        cy = float(rng.uniform(-0.42, 0.24))
        r = float(rng.uniform(0.30, 0.48))
        mask |= _warp_circle(x, y, cx, cy, r, rng, res, rough=0.30, freq=5.0)
    trunk = (np.abs(x + 0.02) < 0.06) & (y > 0.10) & (y < 0.88)
    mask |= trunk
    if not mask.any():
        return None
    return _shade(mask, rng, ramp, height_pow=0.58, relief=2.2, ambient=0.47,
                  texture=0.20, tex_scale=9.0, rim=0.24)


def _palm(rng, res, col):
    x, y = _grid(res)
    ramp = _ramp([(0.0, tuple(np.array(col) * 0.45)),
                  (1.0, tuple(np.clip(np.array(col) * 1.25, 0, 255)))])
    lean = float(rng.uniform(-0.16, 0.16))
    mask = np.zeros((res, res), bool)
    # Trunk kept short relative to the crown: the sprite is trimmed to its
    # bounding box, so a long thin trunk makes the whole stamp long and thin.
    crown_y = -0.20
    t = np.clip((0.86 - y) / (0.86 - crown_y), 0, 1)
    mask |= (np.abs(x - lean * t * t) < 0.055 + 0.03 * (1 - t)) & (y < 0.86) & (y > crown_y)
    tipx, tipy = lean, crown_y
    for k in range(int(rng.integers(6, 9))):
        a = np.pi * (0.06 + 0.88 * k / 7) + rng.uniform(-0.10, 0.10)
        L = float(rng.uniform(0.62, 0.92))
        for q in np.linspace(0, 1, 30):
            fx = tipx + np.cos(a) * L * q
            fy = tipy - np.sin(a) * L * q * 0.70 + 0.40 * q * q
            w = 0.085 * (1 - q * 0.72)
            mask |= (np.hypot(x - fx, y - fy) < w)
    if not mask.any():
        return None
    return _shade(mask, rng, ramp, height_pow=0.6, relief=1.8, ambient=0.52,
                  texture=0.16, tex_scale=10.0, rim=0.20)


def _dune(rng, res):
    x, y = _grid(res)
    cx = float(rng.uniform(-0.14, 0.14))
    rx = float(rng.uniform(0.72, 0.94))
    ry = float(rng.uniform(0.26, 0.40))
    n = _fbm(rng, (res, res), res / 10.0, octaves=3) * 0.16
    mask = (((x - cx) / rx) ** 2 + ((y - 0.42) / ry) ** 2 + n) < 1.0
    if not mask.any():
        return None
    return _shade(mask, rng, SAND, height_pow=0.72, relief=1.5, ambient=0.58,
                  texture=0.13, tex_scale=13.0, rim=0.20)


def _volcano(rng, res):
    x, y = _grid(res)
    ground, top = 0.86, -0.52
    t = np.clip((ground - y) / (ground - top), 0, 1)
    warp = _fbm(rng, (res, res), res / 11.0, octaves=3) * 0.10
    wid = 0.80 * (1 - t) ** 0.72 + 0.16 * t
    mask = (np.abs(x) < wid + warp) & (y < ground) & (y > top)
    if not mask.any():
        return None
    dark = _ramp([(0.0, (44, 36, 36)), (0.45, (74, 62, 60)), (1.0, (108, 94, 90))])
    spr = _shade(mask, rng, dark, height_pow=0.5, relief=3.0, ambient=0.38,
                 texture=0.22, tex_scale=8.0, rim=0.18)

    # crater glow and a couple of lava tongues running down the cone
    crater = (np.abs(x) < 0.17) & (np.abs(y - top) < 0.07)
    glow = _blur(crater.astype(np.float32), res / 70.0) * 0.9
    # Narrow tongues. Summed with a broad falloff these saturate the whole cone
    # and the volcano becomes a solid orange triangle.
    for _ in range(int(rng.integers(2, 4))):
        sx = float(rng.uniform(-0.10, 0.10))
        ex = sx + float(rng.uniform(-0.42, 0.42))
        for q in np.linspace(0, 1, 46):
            px = sx + (ex - sx) * q * q
            py = top + (ground - top) * q
            glow += 0.16 * np.exp(-(((x - px) ** 2 + (y - py) ** 2) / 0.0016))
    glow = np.clip(glow, 0, 1) * mask
    hot = np.array([236, 122, 40], np.float32)
    core = np.array([252, 214, 96], np.float32)
    w = glow[..., None]
    spr[..., :3] = spr[..., :3] * (1 - w) + (hot * (1 - glow[..., None] * 0.5)
                                             + core * glow[..., None] * 0.5) * w
    return spr


def _mushroom(rng, res, col):
    x, y = _grid(res)
    cap = _ramp([(0.0, tuple(np.array(col) * 0.5)), (0.55, col),
                 (1.0, tuple(np.clip(np.array(col) * 1.35, 0, 255)))])
    stalk_w = float(rng.uniform(0.07, 0.12))
    mask = (np.abs(x) < stalk_w) & (y > -0.15) & (y < 0.88)
    cy = float(rng.uniform(-0.34, -0.16))
    rx = float(rng.uniform(0.52, 0.76))
    ry = float(rng.uniform(0.30, 0.44))
    n = _fbm(rng, (res, res), res / 12.0, octaves=3) * 0.16
    dome = (((x) / rx) ** 2 + ((y - cy) / ry) ** 2 + n < 1.0) & (y < cy + ry * 0.42)
    mask |= dome
    if not mask.any():
        return None
    spr = _shade(mask, rng, cap, height_pow=0.6, relief=2.3, ambient=0.48,
                 texture=0.16, tex_scale=11.0, rim=0.26)
    # pale speckles on the cap
    sp = _fbm(rng, (res, res), res / 26.0, octaves=2)
    spots = (sp > 0.9) & dome
    spr[..., :3] = np.where(spots[..., None], np.clip(spr[..., :3] * 1.5 + 40, 0, 255),
                            spr[..., :3])
    return spr


def _deadtree(rng, res, col):
    x, y = _grid(res)
    ramp = _ramp([(0.0, tuple(np.array(col) * 0.55)),
                  (1.0, tuple(np.clip(np.array(col) * 1.3, 0, 255)))])
    mask = (np.abs(x) < 0.055) & (y > -0.55) & (y < 0.90)
    for _ in range(int(rng.integers(4, 7))):
        a = float(rng.uniform(0.45, 2.70))
        y0 = float(rng.uniform(-0.5, 0.35))
        L = float(rng.uniform(0.28, 0.56))
        for s in np.linspace(0, 1, 22):
            bx = np.cos(a) * L * s
            by = y0 - np.sin(a) * L * s * 0.9
            mask |= np.hypot(x - bx, y - by) < 0.042 * (1 - s * 0.6)
    if not mask.any():
        return None
    return _shade(mask, rng, ramp, height_pow=0.7, relief=1.6, ambient=0.55,
                  texture=0.14, tex_scale=12.0, rim=0.18, edge_soft=0.8)


def _crystal(rng, res, col):
    x, y = _grid(res)
    ramp = _ramp([(0.0, tuple(np.array(col) * 0.55)), (0.5, col),
                  (1.0, tuple(np.clip(np.array(col) * 1.4 + 30, 0, 255)))])
    mask = np.zeros((res, res), bool)
    hf = np.zeros((res, res), np.float32)
    for _ in range(int(rng.integers(3, 5))):
        cx = float(rng.uniform(-0.46, 0.46))
        top = float(rng.uniform(-0.88, -0.30))
        half = float(rng.uniform(0.10, 0.20))
        t = np.clip((0.86 - y) / (0.86 - top), 0, 1)
        wid = half * (1.0 - t * 0.35)
        inside = (np.abs(x - cx) < wid) & (y < 0.86) & (y > top)
        mask |= inside
        # facet: brightness flips across the prism's own centreline
        hf = np.maximum(hf, np.where(inside, 0.35 + 0.65 * (x > cx), 0))
    if not mask.any():
        return None
    spr = _shade(mask, rng, ramp, relief=1.2, ambient=0.55, texture=0.08,
                 tex_scale=18.0, rim=0.42, height_from=hf, edge_soft=0.7)
    return spr


def _ice_spire(rng, res):
    return _crystal(rng, res, (206, 228, 244))


def _lava(rng, res):
    x, y = _grid(res)
    n = _fbm(rng, (res, res), res / 9.0, octaves=4) * 0.28
    mask = (((x / 0.94) ** 2 + ((y - 0.30) / 0.46) ** 2) + n) < 1.0
    if not mask.any():
        return None
    crust = _ramp([(0.0, (36, 30, 30)), (0.6, (62, 52, 50)), (1.0, (92, 78, 74))])
    spr = _shade(mask, rng, crust, height_pow=0.8, relief=1.4, ambient=0.55,
                 texture=0.26, tex_scale=7.0, rim=0.10)
    cracks = _fbm(rng, (res, res), res / 7.0, octaves=4)
    hot = np.clip(1.0 - np.abs(cracks) * 7.5, 0, 1) * mask
    hot = _blur(hot, res / 150.0)
    glow = np.array([242, 138, 46], np.float32)
    core = np.array([255, 226, 132], np.float32)
    w = hot[..., None]
    spr[..., :3] = spr[..., :3] * (1 - w) + (glow * 0.55 + core * 0.45) * w
    return spr


def _floating(rng, res, col):
    x, y = _grid(res)
    rock = _ramp([(0.0, (62, 54, 50)), (0.5, (104, 92, 84)), (1.0, (146, 132, 120))])
    n = _fbm(rng, (res, res), res / 10.0, octaves=3) * 0.20
    top = (((x / 0.82) ** 2 + ((y + 0.10) / 0.26) ** 2) + n) < 1.0
    t = np.clip((y + 0.10) / 0.95, 0, 1)
    keel = (np.abs(x) < 0.62 * (1 - t) ** 0.6) & (y > -0.10) & (y < 0.72)
    mask = top | keel
    if not mask.any():
        return None
    spr = _shade(mask, rng, rock, height_pow=0.6, relief=2.4, ambient=0.44,
                 texture=0.20, tex_scale=10.0, rim=0.22)
    green = np.array(col, np.float32)
    capf = _blur((top & (y < -0.02)).astype(np.float32), res / 120.0)[..., None]
    spr[..., :3] = spr[..., :3] * (1 - capf * 0.9) + green * capf * 0.9
    return spr


def _whirl(rng, res):
    x, y = _grid(res)
    ang = np.arctan2(y, x)
    rad = np.hypot(x, y)
    arms = np.sin(ang * 2.0 + rad * 11.0 + rng.uniform(0, 6.3))
    mask = (arms > 0.42) & (rad < 0.92) & (rad > 0.08)
    if not mask.any():
        return None
    foam = _ramp([(0.0, (150, 186, 200)), (0.6, (206, 226, 234)), (1.0, (240, 250, 252))])
    spr = _shade(mask, rng, foam, height_pow=0.8, relief=1.0, ambient=0.7,
                 texture=0.10, tex_scale=16.0, rim=0.2, edge_soft=1.6)
    spr[..., 3] *= np.clip(1.0 - rad, 0, 1) * 1.4
    return spr


def _ice_floe(rng, res):
    x, y = _grid(res)
    n = _fbm(rng, (res, res), res / 8.0, octaves=3) * 0.26
    mask = (((x / 0.88) ** 2 + ((y - 0.18) / 0.46) ** 2) + n) < 1.0
    if not mask.any():
        return None
    ice = _ramp([(0.0, (186, 206, 222)), (0.5, (224, 238, 248)), (1.0, (248, 252, 255))])
    return _shade(mask, rng, ice, height_pow=0.75, relief=1.6, ambient=0.62,
                  texture=0.10, tex_scale=14.0, rim=0.30)


def _marsh(rng, res, col):
    x, y = _grid(res)
    ramp = _ramp([(0.0, tuple(np.array(col) * 0.5)),
                  (1.0, tuple(np.clip(np.array(col) * 1.3, 0, 255)))])
    mask = np.zeros((res, res), bool)
    for _ in range(int(rng.integers(5, 9))):
        bx = float(rng.uniform(-0.6, 0.6))
        hgt = float(rng.uniform(0.5, 1.0))
        lean = float(rng.uniform(-0.18, 0.18))
        for s in np.linspace(0, 1, 26):
            px = bx + lean * s * s
            py = 0.78 - hgt * s
            mask |= np.hypot(x - px, y - py) < 0.035 * (1 - s * 0.5)
    if not mask.any():
        return None
    return _shade(mask, rng, ramp, height_pow=0.8, relief=1.2, ambient=0.6,
                  texture=0.10, tex_scale=14.0, rim=0.16, edge_soft=0.8)


def _ruin(rng, res):
    x, y = _grid(res)
    stone = _ramp([(0.0, (108, 100, 88)), (0.5, (156, 148, 132)), (1.0, (196, 188, 172))])
    mask = np.zeros((res, res), bool)
    for _ in range(int(rng.integers(3, 6))):
        cx = float(rng.uniform(-0.62, 0.62))
        w = float(rng.uniform(0.07, 0.14))
        h = float(rng.uniform(0.35, 0.95))
        broken = _fbm(rng, (res, res), res / 20.0, octaves=2) * 0.10
        mask |= (np.abs(x - cx) < w) & (y < 0.86) & (y > 0.86 - h + broken)
    base = (np.abs(y - 0.84) < 0.07) & (np.abs(x) < 0.78)
    mask |= base
    if not mask.any():
        return None
    return _shade(mask, rng, stone, height_pow=0.65, relief=2.0, ambient=0.5,
                  texture=0.18, tex_scale=11.0, rim=0.24)


def _port(rng, res, tier):
    """A town with a mole and a mast: the symbol says *this is where you land*."""
    spr = _city(rng, res, tier)
    if spr is None:
        return None
    x, y = _grid(res)
    timber = _ramp([(0.0, (88, 70, 52)), (0.6, (132, 108, 78)), (1.0, (172, 148, 112))])
    # A quay running out from the foot of the town, and one mast beyond it.
    mole = (np.abs(y - 0.80) < 0.055) & (x > 0.18) & (x < 0.96)
    mast = (np.abs(x - 0.74) < 0.030) & (y < 0.78) & (y > 0.30)
    sail = (np.abs(x - 0.74) < 0.16 * np.clip((y - 0.30) / 0.34, 0, 1)) \
        & (y < 0.64) & (y > 0.30)
    mask = mole | mast | sail
    if not mask.any():
        return spr
    extra = _shade(mask, rng, timber, height_pow=0.6, relief=1.6, ambient=0.55,
                   texture=0.10, tex_scale=14.0, rim=0.18)
    if extra is None:
        return spr
    # Source-over on the raw arrays; everything in this module is numpy until
    # the library packs it, and Pillow's compositor cannot see these yet.
    ea = extra[..., 3:4] / 255.0
    sa = spr[..., 3:4] / 255.0
    oa = ea + sa * (1 - ea)
    out = np.zeros_like(spr)
    out[..., :3] = np.where(oa > 1e-6,
                            (extra[..., :3] * ea + spr[..., :3] * sa * (1 - ea))
                            / np.maximum(oa, 1e-6), 0.0)
    out[..., 3:4] = oa * 255.0
    return out


def _fort(rng, res):
    """
    A keep on a knuckle of rock: curtain, gate tower, and a taller donjon.

    Drawn as a distinct silhouette rather than a small city, because its job on
    the plate is to say *the road cannot go round this*.
    """
    x, y = _grid(res)
    stone = _ramp([(0.0, (104, 96, 84)), (0.5, (162, 152, 136)), (1.0, (214, 206, 190))])
    mask = np.zeros((res, res), bool)

    ground = 0.86
    # A low mound, not a mountain: the crag is a plinth for the walls.
    t = np.clip((ground - y) / 0.22, 0, 1)
    mask |= (np.abs(x) < 0.58 - 0.16 * t) & (y < ground) & (y > ground - 0.22)

    # Curtain wall with merlons along the top.
    wall_top = 0.30
    mask |= (np.abs(x) < 0.44) & (y < ground - 0.20) & (y > wall_top)
    for k in range(7):
        bx = -0.44 + 0.88 * k / 6
        mask |= (np.abs(x - bx) < 0.048) & (y < wall_top) & (y > wall_top - 0.11)

    # Gate tower on the right, donjon on the left and taller.
    for bx, half, top in ((0.30, 0.105, 0.02), (-0.20, 0.150, -0.40)):
        mask |= (np.abs(x - bx) < half) & (y < wall_top + 0.06) & (y > top)
        for m in (-1, 0, 1):
            mask |= (np.abs(x - bx - m * half * 0.62) < half * 0.26) \
                & (y < top) & (y > top - 0.11)

    if not mask.any():
        return None
    return _shade(mask, rng, stone, height_pow=0.60, relief=2.6, ambient=0.50,
                  texture=0.15, tex_scale=12.0, rim=0.26)


def _city(rng, res, tier):
    x, y = _grid(res)
    wall_c = _ramp([(0.0, (128, 116, 100)), (0.5, (176, 164, 144)), (1.0, (212, 202, 182))])
    roof_c = np.array([158, 78, 62], np.float32)
    mask = np.zeros((res, res), bool)
    roof = np.zeros((res, res), bool)

    if tier <= 0:
        houses, span = 2, 0.30
    elif tier == 1:
        houses, span = 3, 0.44
    else:
        houses, span = 5, 0.62

    # The wall is a low band with crenellations, not a filled block: filling the
    # whole enclosure hides the town and the stamp reads as one grey slab.
    base_y = 0.80
    if tier >= 2:
        wall_top = 0.52
        mask |= (np.abs(x) < span + 0.12) & (y < base_y) & (y > wall_top)
        for k in range(9):
            bx = -(span + 0.10) + 2 * (span + 0.10) * k / 8
            mask |= (np.abs(x - bx) < 0.040) & (y < wall_top) & (y > wall_top - 0.10)
        roof_y = wall_top - 0.02
    else:
        roof_y = base_y

    for k in range(houses):
        bx = float(rng.uniform(-span * 0.85, span * 0.85))
        bw = float(rng.uniform(0.085, 0.145))
        bh = float(rng.uniform(0.22, 0.42)) * (1.0 + 0.25 * (tier >= 3))
        body = (np.abs(x - bx) < bw) & (y < roof_y) & (y > roof_y - bh)
        mask |= body
        t = np.clip((roof_y - bh - y) / 0.15, 0, 1)
        rf = ((np.abs(x - bx) < bw * 1.30 * (1 - t)) & (y < roof_y - bh)
              & (y > roof_y - bh - 0.15))
        mask |= rf
        roof |= rf

    if tier >= 3:
        # a keep, so the seat of a realm reads at a glance
        mask |= (np.abs(x) < 0.125) & (y < roof_y) & (y > -0.50)
        spire = np.clip((-0.50 - y) / 0.24, 0, 1)
        rf = (np.abs(x) < 0.185 * (1 - spire)) & (y < -0.50) & (y > -0.74)
        mask |= rf
        roof |= rf

    if not mask.any():
        return None
    spr = _shade(mask, rng, wall_c, height_pow=0.6, relief=2.2, ambient=0.5,
                 texture=0.14, tex_scale=13.0, rim=0.24)
    rf = _blur(roof.astype(np.float32), res / 160.0)[..., None]
    spr[..., :3] = spr[..., :3] * (1 - rf * 0.88) + roof_c * rf * 0.88
    return spr


# ---------------------------------------------------------------------------
# library
# ---------------------------------------------------------------------------

class BrushLibrary:
    """Builds every stamp once, then serves cached, resized copies."""

    def __init__(self, seed=0, variants=6, res=RES):
        import threading
        self.res = res
        self.variants = variants
        self._seed = seed + 20259
        self._sprites = {}
        self._cache = {}
        # Plates may be drawn side by side (world.override._render_plates);
        # a stamp is built once, by whichever asks first, while the others wait.
        self._lock = threading.Lock()

    # -- construction ------------------------------------------------

    def _build(self, key, res=None):
        res = int(res or self.res)
        slot = key if res == self.res else (key, res)
        if slot in self._sprites:
            return self._sprites[slot]
        with self._lock:
            if slot not in self._sprites:
                self._sprites[slot] = self._draw(key, res)
        return self._sprites[slot]

    def _draw(self, key, res=None):
        # Each kind of stamp draws from its own stream, seeded by the library's
        # seed and the stamp's own key: the same stamps whichever plate asks
        # first, and however many plates are drawn at once. (One shared stream
        # made a stamp depend on which plates had been drawn before it.) A
        # fine build has a stream of its own, so the RES build's stamps are
        # the ones they always were.
        import zlib
        res = int(res or self.res)
        stream = [self._seed, zlib.crc32(repr(key).encode("utf-8"))]
        if res != self.res:
            stream.append(res)
        rng = np.random.default_rng(stream)
        n = self.variants
        out = []

        kind = key[0]
        args = key[1:]
        for _ in range(n):
            if kind == "mountain":
                spr = _mountain(rng, res, snow=args[0], warm=args[1])
            elif kind == "hill":
                spr = _hill(rng, res)
            elif kind == "conifer":
                spr = _conifer(rng, res, args[0])
            elif kind == "broad":
                spr = _broadleaf(rng, res, args[0])
            elif kind == "palm":
                spr = _palm(rng, res, args[0])
            elif kind == "dune":
                spr = _dune(rng, res)
            elif kind == "volcano":
                spr = _volcano(rng, res)
            elif kind == "mushroom":
                spr = _mushroom(rng, res, args[0])
            elif kind == "deadtree":
                spr = _deadtree(rng, res, args[0])
            elif kind == "crystal":
                spr = _crystal(rng, res, args[0])
            elif kind == "ice_spire":
                spr = _ice_spire(rng, res)
            elif kind == "lava":
                spr = _lava(rng, res)
            elif kind == "floating":
                spr = _floating(rng, res, args[0])
            elif kind == "whirl":
                spr = _whirl(rng, res)
            elif kind == "ice_floe":
                spr = _ice_floe(rng, res)
            elif kind == "marsh":
                spr = _marsh(rng, res, args[0])
            elif kind == "ruin":
                spr = _ruin(rng, res)
            elif kind == "city":
                spr = _city(rng, res, args[0])
            elif kind == "port":
                spr = _port(rng, res, args[0])
            elif kind == "fort":
                spr = _fort(rng, res)
            else:
                raise KeyError(kind)
            if spr is None:
                continue
            if kind not in ("whirl", "lava", "ice_floe"):
                spr = _contact_shadow(spr)
            # trim to the used box so scaling wastes no pixels
            a = spr[..., 3] > 3
            if not a.any():
                continue
            ys, xs = np.nonzero(a)
            spr = spr[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
            out.append(Image.fromarray(np.clip(spr, 0, 255).astype(np.uint8), "RGBA"))
        return out

    # -- serving -----------------------------------------------------

    def get(self, kind, *args, size=32, variant=0, flip=False):
        """A stamp of the requested kind, scaled so its width is `size`."""
        key = (kind,) + tuple(args)
        pool = self._build(key) or []
        if not pool:
            return None
        base = pool[variant % len(pool)]
        # Quantise the size so the resize cache actually hits.
        w = max(4, int(round(size / 2.0)) * 2)
        if w > base.width and self.res < FINE_RES:
            # Wider than its build: drawn from the fine one, scaled down.
            fine = self._build(key, FINE_RES) or []
            if fine:
                base = fine[variant % len(fine)]
        ck = (key, variant % len(pool), bool(flip), w)
        hit = self._cache.get(ck)
        if hit is not None:
            return hit
        h = max(4, int(round(base.height * w / base.width)))
        im = base.resize((w, h), Image.LANCZOS)
        if flip:
            im = im.transpose(Image.FLIP_LEFT_RIGHT)
        if len(self._cache) > 20000:
            self._cache.clear()
        self._cache[ck] = im
        return im

    def release_sizes(self):
        """Let go of the resized copies; the built stamps stay.

        A copy's size follows its plate's scale, so a copy is seldom asked for
        again by a later plate. Their pixels are Pillow's own memory, invisible
        to tracemalloc, and kept across a plate set they grew to 2 GiB.
        """
        self._cache.clear()
