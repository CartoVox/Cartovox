"""Whole-face Air-Ocean nets, stored as 19 hinges and a world-to-solid turn.

Bits number the 30 physical edges in sorted (lower face, higher face) order.
The projection ID is self-contained so sheet caches, overlays and exports agree.
"""
from __future__ import annotations

import functools
import re

import numpy as np

from . import icosahedral as ico


@functools.lru_cache(1)
def edges():
    faces = ico._net_faces()
    return tuple((a, b) for a in range(20) for b in range(a + 1, 20)
                 if len(set(faces[a][0]).intersection(faces[b][0])) == 2)


def mask_of(hinges):
    return sum(1 << edges().index(tuple(sorted(pair))) for pair in hinges)


# Fuller's Air-Ocean backbone, with the Antarctic and East Asian sectors
# restored to whole faces. Face numbers follow CartoVox's Traveller strip.
FULLER = mask_of(((4, 0), (0, 1), (2, 10), (3, 12), (14, 5), (5, 6),
                  (6, 0), (7, 6), (8, 7), (9, 8), (10, 9), (11, 10),
                  (12, 11), (13, 12), (15, 5), (16, 7), (17, 9),
                  (18, 17), (19, 15)))
STRIP = mask_of([(i, i + 1) for i in range(5, 14)] +
                [(k, 6 + 2*k) for k in range(5)] +
                [(15 + k, 5 + 2*k) for k in range(5)])
# Geographic orientation of the Air-Ocean icosahedron. Our lower ring
# begins at -180 degrees and the globe uses x east at the prime meridian.
def fuller_rotation():
    return (ico._axis_turn(2, np.pi) @ ico._axis_turn(0, np.radians(-87.45184))
            @ ico._axis_turn(1, np.radians(-25.44458)) @ ico._axis_turn(2, np.radians(-83.65929)))


@functools.lru_cache(128)
def unfold(mask):
    """Reflect each third corner across the hinge to place its child."""
    if not isinstance(mask, int) or mask < 0 or mask >> 30 or mask.bit_count() != 19:
        raise ValueError("Invalid Dymaxion net")
    template = ico._net_faces()
    neighbours = [[] for _ in template]
    for bit, (a, b) in enumerate(edges()):
        if mask & (1 << bit):
            neighbours[a].append(b)
            neighbours[b].append(a)
    placed = {0: dict(zip(*template[0]))}
    queue = [0]
    for parent in queue:
        for child in neighbours[parent]:
            if child in placed:
                continue
            names = template[child][0]
            old = placed[parent]
            a, b = [np.asarray(old[n]) for n in names if n in old]
            tip, = [np.asarray(p) for n, p in old.items() if n not in names]
            placed[child] = {n: old[n] if n in old else tuple(a + b - tip) for n in names}
            queue.append(child)
    if len(queue) != 20:
        raise ValueError("Invalid Dymaxion net")
    return [(names, tuple(placed[i][n] for n in names)) for i, (names, _) in enumerate(template)]


TOKEN = re.compile(r"dymaxion-([0-3][0-9a-f]{7})-((?:[pm]\d{7}-){3}[pm]\d{7})")


def token(mask, rotation):
    unfold(mask)
    return f"dymaxion-{mask:08x}-" + ico.turn_id(rotation).removeprefix(ico.TURN_PREFIX)


@functools.lru_cache(128)
def decode(value):
    match = TOKEN.fullmatch(value)
    if not match:
        raise ValueError("Invalid Dymaxion net")
    mask = int(match[1], 16)
    unfold(mask)
    return mask, ico.rotation_of(ico.TURN_PREFIX + match[2])


def valid(value):
    if not isinstance(value, str) or not value.startswith("dymaxion-"):
        return False
    try:
        decode(value)
        return True
    except ValueError:
        return False


@functools.lru_cache(16)
def solid(value):
    mask, rotation = decode(value) if value != "dymaxion" else decode(token(FULLER, fuller_rotation()))
    return ico.Icosahedron(rotation, layout=unfold(mask))


def auto_mask(land, rotation, preferred=FULLER):
    """Maximum-weight spanning tree: hinge as much overland arc as possible."""
    corners = ico._vertices()
    faces = ico._net_faces()
    lookup = ico._land_lookup(land)
    weights = []
    for a, b in edges():
        u, v = sorted(set(faces[a][0]).intersection(faces[b][0]))
        arc = ico.arc_samples(corners[u], corners[v], 96)
        weights.append(int(lookup(arc @ rotation).sum()))
    groups = list(range(20))
    mask = 0
    for i in sorted(range(30), key=lambda i: (weights[i], bool(preferred & (1 << i))), reverse=True):
        a, b = edges()[i]
        src, dst = groups[a], groups[b]
        if src != dst:
            groups = [dst if g == src else g for g in groups]
            mask |= 1 << i
    return mask


def editor_data(world_dir, mode="editor", projection="dymaxion"):
    """A bounded equirectangular terrain preview, or an improved unfolding."""
    import base64
    from pathlib import Path
    from PIL import Image
    from .manifest import read_json
    from .presentation import load_presentation

    root = Path(world_dir)
    with np.load(root / "world_data.npz", allow_pickle=False) as fields:
        land = fields["land"].astype(bool)
        if mode in ("auto", "rotate"):
            current = solid(projection)
            mask = FULLER if projection == "dymaxion" else decode(projection)[0]
            if mode == "auto":
                mask = auto_mask(land, current.rotation, mask)
                current = ico.Icosahedron(current.rotation, layout=unfold(mask))
            rotation = ico.fewest_cuts_rotation(land, solid=current, poles=64, spins=6, samples=96)
            if mode == "auto":
                mask = auto_mask(land, rotation, mask)
            return {"projection": token(mask, rotation)}
        if mode != "editor":
            raise ValueError("Invalid Dymaxion net")
        height, width = land.shape
        w, h = min(width, 720), min(height, 360)
        cols = ((np.arange(w) + .5) * width / w).astype(int)
        rows = ((np.arange(h) + .5) * height / h).astype(int)
        sample = land[np.ix_(rows, cols)]
        # The actual planet's relief look; older fixtures may have fields only.
        from .data_sheets import ensure
        ensure(str(root), "01_relief.png")
        image_path = root / "projection_sources" / "01_relief.png"
        if not image_path.is_file():
            image_path = root / "01_relief.png"
        if image_path.is_file():
            with Image.open(image_path) as image:
                rgb = np.asarray(image.convert("RGB").resize((w, h), Image.Resampling.BILINEAR))
        else:
            rgb = np.where(sample[..., None], [153, 157, 94], [49, 101, 135]).astype("uint8")
    config = read_json(str(root / "world_config.json"), {}) or {}
    return {"width": w, "height": h, "radius": float(config.get("radius_km") or 6371),
            "land": base64.b64encode(np.packbits(sample)).decode("ascii"),
            "rgb": base64.b64encode(rgb.tobytes()).decode("ascii"),
            "projection": load_presentation(world_dir).get("dymaxion_net", token(FULLER, fuller_rotation()))}
