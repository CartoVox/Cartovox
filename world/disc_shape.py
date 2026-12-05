"""A disc world's ground on its hidden globe (docs/design/disc-worlds.md).

A disc world is one flat, round world with an Edge. CartoVox builds it on the
region-world engine: a hidden globe is simulated, and the disc is the cap of
that globe round its north pole, laid flat on the equal-area plane centred on
the pole (world/region_maps.py frames a cap round a pole that way). On that
plane the globe's parallels are rings round the hub and its meridians are
spokes, so everything the globe does in bands -- sunlight, the wind belts,
the rain belts, the seasons -- becomes rings round the hub.

The globe itself only has to carry the disc's ground. With ``world_shape =
"disc"`` the tectonics (world/tectonics.py) asks this module:

* where a continental nucleus may stand: drawn evenly over the sphere as on
  any world, then squeezed, area for area, into the inner part of the cap,
  so the disc's land is spread over it as a globe's is over the globe;
* how much of the globe is the disc (:func:`cap_share`), so the continental
  crust and the land fraction are the disc's own;
* which cells are the disc (:func:`disc_cells`): the sea level is solved
  over them alone, and past :data:`RIM_SEA_SHARE` of the rim the ground is
  pushed under the sea, so a ring of sea always runs along the Edge.

A *two-sided* disc (``disc_faces = 2``, world/disc_faces.py) has a back:
its globe's south polar cap, laid flat the same way. The land, the crust,
the rim sea and the hub's smoothing are then the same round both poles, and
the climate latitude is each face's light (:func:`climate_lat_deg`).

``globe`` (the default) builds every world exactly as before: nothing here is
called.
"""

from __future__ import annotations

import math

import numpy as np

SHAPES = ("globe", "disc")
#: The disc's rim, in degrees of arc from the hidden globe's pole: how much
#: of the globe's climate the disc spans from hub to rim. Region frames reach
#: at most 75 degrees (world/region_maps.py MAX_ARC_DEG) and a disc's frame
#: reaches a little past its rim, so 70 is the widest.
RIM_DEG_RANGE = (20.0, 70.0)
DEFAULT_RIM_DEG = 60.0
#: Continental nuclei stand inside this share of the rim's arc, so a
#: continent grown round one stays clear of the Edge.
NUCLEUS_SHARE = 0.78
#: Past this share of the rim's arc the ground is under the sea: the rim sea
#: that falls over the Edge.
RIM_SEA_SHARE = 0.965
#: How far under the waterline the rim sea is held, metres.
RIM_SEA_DEPTH_M = 400.0
#: From this share of the rim's arc the ground sinks toward the rim sea, by
#: up to :data:`RIM_SLOPE_M` at it, so a coast near the Edge is drawn by the
#: ground's own relief rather than ruled round the rim.
RIM_SLOPE_FROM = 0.8
RIM_SLOPE_M = 3000.0


def is_disc(cfg) -> bool:
    return str(getattr(cfg, "world_shape", "globe") or "globe") == "disc"


def two_sided(cfg) -> bool:
    """Whether a disc has a back: its globe's south polar cap, laid flat
    (world/disc_faces.py)."""
    return is_disc(cfg) and int(getattr(cfg, "disc_faces", 1) or 1) == 2


def rim_deg(cfg) -> float:
    """The rim's arc from the pole, degrees, kept within :data:`RIM_DEG_RANGE`."""
    value = float(getattr(cfg, "disc_rim_deg", DEFAULT_RIM_DEG) or DEFAULT_RIM_DEG)
    return float(np.clip(value, *RIM_DEG_RANGE))


def cap_share(cfg) -> float:
    """The share of the globe's surface inside the rim (both rims on a
    two-sided disc)."""
    share = (1.0 - math.cos(math.radians(rim_deg(cfg)))) / 2.0
    return 2.0 * share if two_sided(cfg) else share


def squeeze(v, cfg):
    """A point on the unit sphere moved into the cap, area for area.

    Height above the equator plane is spread evenly over the sphere, so
    mapping it linearly onto the inner cap's range keeps an even spread even
    there; the longitude is kept. ``v`` is one vector or a stack of them.
    On a two-sided disc a point of the northern half goes to the front's
    cap and one of the southern half to the back's, each half spread over
    its cap the same way.
    """
    v = np.asarray(v, dtype=float)
    inner = math.radians(rim_deg(cfg) * NUCLEUS_SHARE)
    low = math.cos(inner)
    height = np.clip(v[..., 2], -1.0, 1.0)
    if two_sided(cfg):
        side = np.where(height >= 0.0, 1.0, -1.0)
        z = side * (low + np.abs(height) * (1.0 - low))
    else:
        z = low + (height + 1.0) / 2.0 * (1.0 - low)
    lon = np.arctan2(v[..., 1], v[..., 0])
    across = np.sqrt(np.clip(1.0 - z * z, 0.0, 1.0))
    return np.stack([across * np.cos(lon), across * np.sin(lon), z], axis=-1)


#: Where a disc's warm and cold rings fall (``disc_warm_ring_deg``,
#: ``disc_climate_scale``): its warmest ring, with the climate of the
#: equator, lies this far in degrees of arc from the hub, and each degree of
#: arc crosses this many degrees of climate. These two are the globe's own
#: belts: its equator 90 degrees from the pole.
WARM_RING_DEG = 90.0
CLIMATE_SCALE = 1.0
#: A cold ring placed between the hub and the rim (``disc_cold_ring_deg``,
#: degrees of arc from the hub): the coldest climate lies on it and the
#: disc warms away from it on both sides, toward the hub and toward the rim,
#: until the equator's warmth. 0 places none: the cold is where the warmest
#: ring's fall puts it.
COLD_RING_DEG = 0.0


def cold_ring_deg(cfg) -> float:
    """The arc from the hub of a disc's cold ring, 0 for none."""
    if not is_disc(cfg):
        return COLD_RING_DEG
    return float(getattr(cfg, "disc_cold_ring_deg", COLD_RING_DEG))


def rings_moved(cfg) -> bool:
    """Whether a disc's warm and cold rings are placed other than where its
    globe's belts put them."""
    if not is_disc(cfg):
        return False
    ring = float(getattr(cfg, "disc_warm_ring_deg", WARM_RING_DEG))
    scale = float(getattr(cfg, "disc_climate_scale", CLIMATE_SCALE))
    return ring != WARM_RING_DEG or scale != CLIMATE_SCALE or cold_ring_deg(cfg) > 0.0


def climate_lat_deg(lat_deg, cfg):
    """The latitude whose sunlight and belts a disc's ground at globe
    latitude ``lat_deg`` has: the scale times its arc short of the warmest
    ring, held to -90..90. The sun, the seasons, the pressure belts and the
    tree line read it; the turning of the winds (Coriolis) keeps the globe's
    own latitude.

    Below zero is the far side of the warm ring, with the seasons of the
    other hemisphere: the sun circles over the warm ring, nearer the hub in
    the hub's summer, so past it the year is turned round. ``lat_deg`` is
    returned itself, untouched, unless the rings are moved, so every disc
    whose rings are its globe's is built exactly as before.

    A disc with a cold ring (:func:`cold_ring_deg`) is the other way round:
    polar on the ring, the scale times the arc away from it short of the
    pole, on either side, and never warmer than the equator, so a warm hub
    and a warm rim lie either side of a cold band."""
    if two_sided(cfg):
        return face_climate_lat_deg(lat_deg, cfg)
    if not rings_moved(cfg):
        return lat_deg
    ring = float(getattr(cfg, "disc_warm_ring_deg", WARM_RING_DEG))
    scale = float(getattr(cfg, "disc_climate_scale", CLIMATE_SCALE))
    arc = 90.0 - np.asarray(lat_deg, dtype=float)
    cold = cold_ring_deg(cfg)
    if cold > 0.0:
        return np.clip(90.0 - scale * np.abs(arc - cold), 0.0, 90.0)
    return np.clip(scale * (ring - arc), -90.0, 90.0)


def climate_lat_rad(lat_rad, cfg):
    """:func:`climate_lat_deg` in radians; ``lat_rad`` itself unless the
    rings are moved or the disc has two faces."""
    if not rings_moved(cfg) and not two_sided(cfg):
        return lat_rad
    return np.deg2rad(climate_lat_deg(np.rad2deg(np.asarray(lat_rad, dtype=float)), cfg))


#: The default light on a two-sided disc and its coin-flip lean
#: (world/disc_faces.py), as the config's defaults.
FACE_LIGHT = "flip"
FLIP_LEAN_DEG = 40.0
#: A two-sided disc's settings with every other world's values. Anything
#: keyed on the whole config (the stage checkpoint, a region tile's reads)
#: leaves them out when a world has these, so no saved world's key moves.
FACE_DEFAULTS = {"disc_faces": 1, "disc_face_light": FACE_LIGHT, "disc_flip_lean_deg": FLIP_LEAN_DEG}


def without_face_defaults(config):
    """``config`` (a mapping of settings) without the two-sided disc's
    settings where they hold their defaults: what a key is made from."""
    return {k: v for k, v in config.items() if not (k in FACE_DEFAULTS and v == FACE_DEFAULTS[k])}


def face_light(cfg) -> str:
    from .disc_faces import LIGHTS
    value = str(getattr(cfg, "disc_face_light", FACE_LIGHT) or FACE_LIGHT)
    return value if value in LIGHTS else FACE_LIGHT


def face_climate_lat_deg(lat_deg, cfg):
    """A two-sided disc's climate latitude (world/disc_faces.py): on each
    face the latitude of its light, north on the front and south on the
    back, so the faces' seasons run opposite. Under a coin-flip it is the
    flip's lean all over a face; under the sun circling the rim it falls
    from the pole's at the hub to the equator's near the rim, ring by ring
    as the face's mean sunlight does. Over the Edge (the band between the
    rims, the disc's thickness) it runs straight from one face's rim
    climate through 0 at the equator to the other's."""
    from .disc_faces import edge_climate_lat_deg
    lat = np.asarray(lat_deg, dtype=float)
    rim = rim_deg(cfg)
    arc = 90.0 - np.abs(lat)
    side = np.where(lat < 0.0, -1.0, 1.0)
    if face_light(cfg) == "flip":
        lean = float(np.clip(float(getattr(cfg, "disc_flip_lean_deg", FLIP_LEAN_DEG)), 0.0, 80.0))
        on_face = np.full(lat.shape, lean)
        at_rim = lean
    else:
        share = np.sin(np.radians(np.minimum(arc, rim)) / 2.0) / math.sin(math.radians(rim) / 2.0)
        on_face = edge_climate_lat_deg(share)
        at_rim = float(edge_climate_lat_deg(1.0))
    band = 90.0 - rim
    over_edge = at_rim * np.abs(lat) / max(band, 1e-9)
    out = side * np.where(arc <= rim, on_face, over_edge)
    return out if out.shape else float(out)


def treeline_lat_deg(lat_deg, cfg) -> np.ndarray:
    """The latitude a world's tree line falls with (``treeline_base_m`` at
    0, less ``treeline_fall_m_per_deg`` each degree): the globe's own, but
    on a disc whose sun stands over the hub, the arc from the hub, since
    there the warmth falls off from the hub as a turning globe's does from
    its equator. Read by latitude, such a disc's warm hub was held below the
    tree line and its mountains a ring of bare rock beyond it. A disc whose
    rings are moved reads its climate latitude (:func:`climate_lat_deg`)."""
    lat = np.asarray(climate_lat_deg(np.asarray(lat_deg, dtype=float), cfg), dtype=float)
    if is_disc(cfg) and str(getattr(cfg, "illumination_mode", "")) == "fixed":
        return 90.0 - lat
    return np.abs(lat)


def colatitude_deg(lat2d_rad) -> np.ndarray:
    return 90.0 - np.rad2deg(np.asarray(lat2d_rad, dtype=float))


def hub_arc_deg(lat2d_rad, cfg) -> np.ndarray:
    """Each cell's arc from its face's hub: from the north pole, or on a
    two-sided disc from the nearer pole."""
    if two_sided(cfg):
        return 90.0 - np.abs(np.rad2deg(np.asarray(lat2d_rad, dtype=float)))
    return colatitude_deg(lat2d_rad)


def back_cells(grid, cfg):
    """A two-sided disc's back on its globe's grid (``True`` south of the
    equator, world/disc_faces.py), or None for every other world: the line
    no realm grows across (world/settlement.py)."""
    if not two_sided(cfg) or getattr(grid, "lat2d", None) is None:
        return None
    from .disc_faces import face_of_lat
    return face_of_lat(np.asarray(grid.lat2d))


def disc_cells(lat2d_rad, cfg) -> np.ndarray:
    """The globe's cells on the disc: inside the rim (either rim on a
    two-sided disc)."""
    return hub_arc_deg(lat2d_rad, cfg) <= rim_deg(cfg)


def hold_rim_sea(elev: np.ndarray, level: float, lat2d_rad, cfg) -> np.ndarray:
    """Ground near and past the rim put under the sea, so the Edge is always
    sea falling away and never a cut through land."""
    share = hub_arc_deg(lat2d_rad, cfg) / rim_deg(cfg)
    t = np.clip((share - RIM_SLOPE_FROM) / (RIM_SEA_SHARE - RIM_SLOPE_FROM), 0.0, 1.0)
    sunk = elev - RIM_SLOPE_M * t * t * (3.0 - 2.0 * t)
    return np.where(share >= RIM_SEA_SHARE, np.minimum(sunk, level - RIM_SEA_DEPTH_M), sunk)


#: How a disc's region reads its hub from its globe (:func:`smooth_round_pole`,
#: :func:`smooth_ground_round_pole`); part of its tiles' rules
#: (world/region_generation.py ``tile_algorithm``).
#: disc-hub-2: the heat keeps its own variation round each ring; the ground
#: is smoothed round the rings at the pole; a sun over the hub sets the tree
#: line by the arc from the hub (:func:`treeline_lat_deg`).
#: disc-hub-3: the coast follows the smoothed ground round the hub, and
#: small lakes and salt pans there are held round (:func:`round_hub_water`).
HUB_READING = "disc-hub-3"
#: The climate fields a disc's region reads from its globe that are smoothed
#: round the pole (:func:`smooth_round_pole`); winds are left, since their
#: east and north turn with longitude there.
POLE_SMOOTHED = ("temp_", "precip", "_season_", "runoff_", "aridity", "snow", "ice_fraction")
#: Of those, the water's: smoothed over an arc near the hub as well
#: (:data:`HUB_ARC_DEG`). The heat is not: its rings near the pole are
#: already whole, and held to one value round each ring the hub's climate
#: thresholds were drawn as circles (a ring of rainforest round the hub,
#: ruled against the tundra beyond, docs/scientific-evidence/
#: disc-worlds-2026-11-05).
HUB_SMOOTHED = ("precip", "_season_midwinter_precip", "_season_spring_precip",
                "_season_midsummer_precip", "_season_autumn_precip", "runoff_", "aridity",
                "snow")
#: How far round a ring the smoothing reaches: this many of the globe's row
#: spacings times (1 - cos latitude), so 0.4 rows at 30 degrees, 1.5 at 60
#: and 3 at the pole, where that is the whole ring. The globe's rain near
#: its pole runs in sectors bounded by meridians, which on a disc are
#: straight spokes; half this left a dry sector 270 km out from the hub with
#: ruled edges.
POLE_SIGMA_ROWS = 3.0
#: Within this arc of the pole the water's smoothing also reaches round
#: each ring as far as :data:`HUB_REACH_DEG` of arc at the pole, less
#: linearly out to here: near the hub the globe's rain ran in a dry sector
#: sixty columns wide, which the row-based smoothing only blurred at its
#: edges, two ruled spokes out of the hub.
HUB_ARC_DEG = 25.0
HUB_REACH_DEG = 15.0
#: The ground's smoothing round each ring: as far as the ring's cells are
#: narrower than its rows, in row spacings, so near the pole a cell of the
#: globe is about as wide as it is tall. A ring's cells at the pole are
#: slivers a few km wide whose heights the globe's grid leaves differing by
#: hundreds of metres; each keeps its own mean on the region's fine ground,
#: so the sea floor round the hub was drawn as a star of streaks.
GROUND_SIGMA_ROWS = 1.0
#: Where the hub's coast moves (:func:`smooth_ground_round_pole`), new land
#: stands at least this far above the waterline and new sea this far below.
SHORE_MOVED_M = 5.0
#: The globe's measures of its relief that its region's ridges and crests
#: read (world/continent_geology.py), smoothed round the hub's rings with
#: its ground: worked out on cells that are slivers there, the broad ground
#: under the crests and the ridges' evidence ran in spokes out of the hub.
GROUND_AIDS = ("_ridge_broad_m", "ridge_evidence", "_plate_boundary_km", "_active_km",
               "_collide_km", "_rift_km", "_collision_km", "_ridge_boundary_km")


#: Lakes and salt pans near a disc's hub drawn round
#: (:func:`round_hub_water`): those on cells at least this many times as
#: tall as they are wide (within about 48 degrees of arc of the pole), and
#: small against them, no wider as a circle of their own area than this
#: many of the globe's row spacings. A larger lake's shape is its own.
ROUND_ASPECT = 1.5
ROUND_MAX_ROWS = 3.0
#: The per-cell fields that carry a round body's centre on the plane and
#: its radius, km (NaN off them).
ROUND_FIELDS = {"lake": ("_round_lake_x_km", "_round_lake_y_km", "_round_lake_r_km"),
                "salt": ("_round_salt_x_km", "_round_salt_y_km", "_round_salt_r_km")}


#: The field a disc's region reads its hub's mean-holding groups from
#: (:func:`hub_groups`, world/continent_terrain.py ``keep_world_means``).
HUB_GROUP_FIELD = "_hub_group"


def hub_groups(height: int, width: int) -> np.ndarray:
    """Each globe cell's group as a disc's region holds its ground's means:
    near the pole a ring's cells are joined, consecutive along the ring, as
    many as make a group about as wide as the ring's rows are tall (one,
    the cell itself, where a cell is about square). The region puts each
    world cell's mean back on its fine cells exactly; on slivers each one's
    correction differed from its neighbours', and the ground round the hub
    was drawn in spokes. Numbered by the flat index of the group's first
    cell, so a group reads the same in any crop."""
    lat = 90.0 - (np.arange(height) + 0.5) * 180.0 / height
    cos_lat = np.maximum(np.cos(np.deg2rad(lat)), 1e-9)
    aspect = (width / (2.0 * height)) / cos_lat
    span = np.clip(np.round(aspect), 1, width).astype(np.int64)
    cols = np.arange(width)[None, :]
    first = (cols // span[:, None]) * span[:, None]
    return (np.arange(height)[:, None] * width + first).astype(np.int64)


#: Where each face's plane is centred: the front on the north pole, the
#: back on the south pole turned half round (world/disc_faces.py).
FACE_CENTRES = {"front": (90.0, 0.0), "back": (-90.0, 180.0)}


def plane_xy(lat_deg, lon_deg, radius_km: float):
    """Where a disc's globe's latitude and longitude lie on its plane, km
    right of the hub and toward the top of the map (world/disc_worlds.py
    ``plane_km``). A point south of the equator lies on a two-sided disc's
    back, on the back's own plane."""
    from .frames import LAEAFrame
    lat = np.asarray(lat_deg, dtype=float)
    lon = np.asarray(lon_deg, dtype=float)
    frame = LAEAFrame(*FACE_CENTRES["front"], 1.0, 1, 1, float(radius_km))
    x, y = frame.forward_km(lat, lon)
    x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    back = lat < 0.0
    if back.any():
        frame = LAEAFrame(*FACE_CENTRES["back"], 1.0, 1, 1, float(radius_km))
        bx, by = frame.forward_km(lat, lon)
        x = np.where(back, np.asarray(bx, dtype=float), x)
        y = np.where(back, np.asarray(by, dtype=float), y)
    return x, y


def round_hub_water(fields, cfg, radius_km: float) -> None:
    """Lakes and salt pans near a disc's hub, held to round ground.

    Near the pole the globe's cells are slivers, many times taller than
    wide, so a small lake or salt pan of a few cells was a narrow wedge
    pointing at the hub: the region held a lake to its own cells and the
    ring round them, and a salt pan to its cells. Each small one there now
    has a centre (its cells' area-weighted centre on the plane) and a
    radius (a circle of its own area): the region reads them per cell
    (``ROUND_FIELDS``), lays the lake's bed in a bowl that fills to its
    level (:func:`round_lake_ground`) and draws the salt pan on its ground,
    each shore wandering round the circle in lobes of its own
    (:func:`round_share`). In place, for a disc's region as it reads its
    globe (world/region_generation.py); a globe's are never changed."""
    if not is_disc(cfg):
        return
    from .coast_metrics import components
    land = np.asarray(fields["land"], dtype=bool)
    height, width = land.shape
    lat = 90.0 - (np.arange(height) + 0.5) * 180.0 / height
    lon = -180.0 + (np.arange(width) + 0.5) * 360.0 / width
    cos_lat = np.maximum(np.cos(np.deg2rad(lat)), 1e-9)
    sliver = (1.0 / cos_lat >= ROUND_ASPECT)[:, None] & np.ones((1, width), dtype=bool)
    row_km = math.pi * float(radius_km) / height
    area = (row_km * row_km * (2.0 * height / width) * cos_lat)[:, None] * np.ones((1, width))
    x, y = plane_xy(lat[:, None] * np.ones((1, width)), lon[None, :] * np.ones((height, 1)),
                    radius_km)
    lake = np.asarray(fields.get("lake", np.zeros(land.shape, dtype=bool)), dtype=bool)
    lake_id = np.asarray(fields.get("lake_id", np.full(land.shape, -1)), dtype=np.int64)
    salt = np.asarray(fields.get("salt_pan", np.zeros(land.shape, dtype=bool)), dtype=bool)
    bodies = {"lake": np.where(lake & (lake_id >= 0), lake_id, -1),
              "salt": components(salt & ~lake)}

    for kind, labels in bodies.items():
        names = ROUND_FIELDS[kind]
        out = {name: np.full(land.shape, np.nan, dtype=np.float32) for name in names}
        for k in np.unique(labels[sliver & (labels >= 0)]):
            cells = labels == k
            if not sliver[cells].all():
                continue
            total = float(area[cells].sum())
            radius = math.sqrt(total / math.pi)
            if 2.0 * radius > ROUND_MAX_ROWS * row_km:
                continue
            out[names[0]][cells] = float(np.average(x[cells], weights=area[cells]))
            out[names[1]][cells] = float(np.average(y[cells], weights=area[cells]))
            out[names[2]][cells] = radius
        fields.update(out)


def round_bodies(fields, kind: str):
    """Each round body (:func:`round_hub_water`) among a crop's cells: its
    id (a lake's; 0 for a salt pan), centre and radius on the plane, km.
    Empty off a disc."""
    names = ROUND_FIELDS[kind]
    if names[2] not in fields:
        return []
    r = np.asarray(fields[names[2]], dtype=float)
    held = np.isfinite(r)
    if not held.any():
        return []
    xs = np.asarray(fields[names[0]], dtype=float)[held]
    ys = np.asarray(fields[names[1]], dtype=float)[held]
    rs = r[held]
    ids = (np.asarray(fields["lake_id"], dtype=np.int64)[held] if kind == "lake"
           else np.zeros(rs.shape, dtype=np.int64))
    return sorted(set(zip(ids.tolist(), xs.tolist(), ys.tolist(), rs.tolist())))


#: A round lake's ground (:func:`round_lake_ground`): its own cells outside
#: its circle stand at least this far above its level, metres, and its bed
#: lies at least this far below it at the circle's edge.
ROUND_SHORE_M = 2.0
#: A bowl's floor stays at least this far above the waterline, metres.
ROUND_DRY_M = 0.5


#: How far a round body's shore wanders in and out of its circle, as a
#: share of its radius, over each of its lobes (two to four round it).
ROUND_WOBBLE = (0.14, 0.1, 0.07)


def round_share(px, py, body) -> np.ndarray:
    """How far each plane point lies from a round body's centre, as a share
    of its radius in that direction: its shore wanders in and out of the
    circle in a few broad lobes of its own (:data:`ROUND_WOBBLE`, phased by
    the body's id and centre), so no two are the same and none is a ruled
    circle. ``body`` is a row of :func:`round_bodies`."""
    k, cx, cy, radius = body[:4]
    rng = np.random.default_rng([abs(int(k)), int(abs(cx) * 10.0), int(abs(cy) * 10.0)])
    phases = rng.uniform(0.0, 2.0 * math.pi, size=len(ROUND_WOBBLE))
    angle = np.arctan2(py - cy, px - cx)
    wobble = 1.0 + sum(amplitude * np.sin((lobes + 2) * angle + phase)
                       for lobes, (amplitude, phase) in enumerate(zip(ROUND_WOBBLE, phases)))
    return np.hypot(px - cx, py - cy) / (max(radius, 1e-9) * wobble)


def round_lake_ground(z, lat, lon, cells, fields, radius_km: float, sea_level: float = 0.0):
    """A disc's fine ground under its round lakes (:func:`round_hub_water`):
    a bowl inside each circle, from its edge to the lake's own depth at its
    middle, below the lake's level; and the lake's own sliver cells beyond
    the circle, which the region held to the lake's bed, raised above it,
    so the water fills the circle and not the sliver. ``z`` at the fine
    cells' ``lat`` and ``lon``, which lie in the crop's ``cells`` (row and
    column arrays) of ``fields``; itself, untouched, off a disc. A bowl
    never digs ground below the waterline (``sea_level``), which would draw
    the sea inside the lake."""
    bodies = round_bodies(fields, "lake")
    if not bodies:
        return z
    ids = np.asarray(fields["lake_id"], dtype=np.int64)
    level = np.asarray(fields.get("_lake_level_m", np.full(ids.shape, np.nan)), dtype=float)
    depth = np.asarray(fields.get("lake_depth_m", np.zeros(ids.shape)), dtype=float)
    row, col = cells
    px, py = plane_xy(lat, lon, radius_km)
    out = np.asarray(z, dtype=float).copy()
    bowls = np.zeros(out.shape, dtype=bool)
    slivers = []
    for body in bodies:
        mine = ids == body[0]
        surface = float(np.nanmax(np.where(mine, level, np.nan)))
        if not np.isfinite(surface):
            continue
        deep = max(float(np.nanmean(np.where(mine, depth, np.nan))), ROUND_SHORE_M)
        share = round_share(px, py, body)
        bed = surface - ROUND_SHORE_M - (deep - ROUND_SHORE_M) * np.clip(1.0 - share * share, 0.0, 1.0)
        bed = np.maximum(bed, np.minimum(sea_level + ROUND_DRY_M, out))
        bowl = share <= 1.0
        out = np.where(bowl, np.minimum(out, bed), out)
        bowls |= bowl
        slivers.append((mine[row, col], surface))
    # A sliver runs dry only outside every bowl: one lake's sliver may cross
    # another lake's bowl.
    for sliver, surface in slivers:
        out = np.where(sliver & ~bowls, np.maximum(out, surface + ROUND_SHORE_M), out)
    return out


def _ring_sigma(height: int, width: int, rows: float) -> np.ndarray:
    """Each row's smoothing round its ring, in columns: ``rows`` row
    spacings times (1 / cos latitude - 1), none where a ring's cells are as
    wide as its rows (the equator) and the whole ring at the pole."""
    lat = 90.0 - (np.arange(height) + 0.5) * 180.0 / height
    cos_lat = np.maximum(np.cos(np.deg2rad(lat)), 1e-9)
    return rows * (1.0 / cos_lat - 1.0) * (180.0 / height) / (360.0 / width)


def _round_rings(values: np.ndarray, sigma: np.ndarray,
                 weight: np.ndarray = None, south: bool = False) -> np.ndarray:
    """``values`` (rows, columns) smoothed round each northern ring whose
    ``sigma`` (columns) is at least half a column, by a Gaussian that wraps,
    as its Fourier transform; weighted by ``weight`` where it is given (a
    cell of no weight takes its neighbours' mean and gives none). ``south``
    smooths the southern rings too (a two-sided disc's back)."""
    height, width = values.shape
    out = np.asarray(values, dtype=np.float64).copy()
    reach = height if south else height // 2
    rows = np.array([r for r in range(reach) if sigma[r] >= 0.5], dtype=np.int64)
    if not rows.size:
        return out
    wave = np.fft.rfftfreq(width) * 2.0 * np.pi
    gain = np.exp(-0.5 * (sigma[rows, None] * wave[None, :]) ** 2)

    def blur(array):
        return np.fft.irfft(np.fft.rfft(array, axis=1) * gain, n=width, axis=1)

    if weight is None:
        out[rows] = blur(out[rows])
        return out
    w = np.asarray(weight, dtype=np.float64)[rows]
    total = blur(out[rows] * w)
    share = blur(w)
    out[rows] = np.where(share > 1e-6, total / np.maximum(share, 1e-6), out[rows])
    return out


def smooth_round_pole(fields, cfg) -> None:
    """A disc's hub is its globe's pole, where a latitude-longitude grid's
    cells are slivers: its moisture transport leaves the rings nearest the
    pole streaked from one sliver to the next (a Sketch globe's top row ran
    from 92 to 11,268 mm of rain), which on the disc are spokes out of the
    hub. Each ring of cells is smoothed along itself as far as its cells are
    narrower than its rows (:data:`POLE_SIGMA_ROWS`), and the water's fields
    within :data:`HUB_ARC_DEG` of the pole over an arc of the globe as well,
    so their smoothing reaches round the whole ring at the pole and fades
    out toward the equator: near the hub the disc's rain runs in rings. The
    heat keeps its own variation round each ring (land against sea), so
    its thresholds are not drawn as circles. In place, on the climate
    fields only, for a disc's region as it reads its globe
    (world/region_generation.py)."""
    if not is_disc(cfg):
        return
    south = two_sided(cfg)
    shape = np.asarray(fields["land"]).shape
    height, width = shape
    lat = 90.0 - (np.arange(height) + 0.5) * 180.0 / height
    cos_lat = np.maximum(np.cos(np.deg2rad(lat)), 1e-9)
    ring = _ring_sigma(height, width, POLE_SIGMA_ROWS)
    # And near the hub, an arc of the globe round each ring (a cell of a
    # ring spans its longitude step times cos latitude of arc).
    from_hub = (90.0 - np.abs(lat)) if south else (90.0 - lat)
    reach = HUB_REACH_DEG * np.clip(1.0 - from_hub / HUB_ARC_DEG, 0.0, 1.0)
    hub = np.maximum(ring, reach / ((360.0 / width) * cos_lat))
    for name, value in list(fields.items()):
        if not name.startswith(POLE_SMOOTHED) or "wind" in name:
            continue
        array = np.asarray(value)
        if array.shape != shape or array.dtype.kind != "f":
            continue
        sigma = hub if name.startswith(HUB_SMOOTHED) else ring
        fields[name] = _round_rings(array, sigma, south=south).astype(array.dtype)


def smooth_ground_round_pole(fields, cfg) -> None:
    """The ground round a disc's hub as its region reads it: each ring of
    the globe's heights near the pole smoothed along itself as far as its
    cells are narrower than its rows (:data:`GROUND_SIGMA_ROWS`), so near
    the hub a feature is as wide as the globe's rows are tall whichever way
    it runs. The coast follows: a ring's land is where the land holds most
    of the ring round a cell, so the globe's slivers of land and sea, which
    on the disc were spokes and a fan of coast pointing at the hub, are
    drawn as the shores round them (a lake stays land); then the land is
    smoothed among the land and the sea among the sea, each kept on its
    side of the waterline, and no lake's ground is touched: a large lake
    keeps its own shape, and a small one is drawn round
    (:func:`round_hub_water`). The sea floor's
    eased means and bound and the routing surface follow the heights.
    Without it the region held each sliver's own mean: the sea floor round
    the hub was a star of streaks, and a mountain belt across the hub a
    ruled line among spokes. In place, for a disc's region as it reads its
    globe (world/region_generation.py); a globe's are never changed."""
    if not is_disc(cfg):
        return
    from .continent_terrain import (SEA_FLOOR_BOUND_FIELD, SEA_FLOOR_EASE_FIELD,
                                    sea_floor_bound, sea_floor_ease)
    elevation = np.asarray(fields["elevation"])
    height, width = elevation.shape
    land = np.asarray(fields["land"], dtype=bool)
    lake = np.asarray(fields.get("lake", np.zeros(land.shape, dtype=bool)), dtype=bool)
    sigma = _ring_sigma(height, width, GROUND_SIGMA_ROWS)
    south = two_sided(cfg)
    z = np.asarray(elevation, dtype=np.float64)
    dry = land & ~lake
    sea = ~land
    # Where the land holds most of the ring round a cell (a lake counts as
    # land, and stays it).
    share = _round_rings(land.astype(np.float64), sigma, south=south)
    dry_after = (share >= 0.5) & ~lake
    sea_after = ~dry_after & ~lake
    sea_level = float(getattr(cfg, "sea_level_m", 0.0))
    out = z.copy()
    out = np.where(dry_after, _round_rings(z, sigma, dry, south=south), out)
    out = np.where(sea_after, _round_rings(z, sigma, sea, south=south), out)
    # The land stays above the waterline and the sea below it: as they were
    # where the coast stays, a shore's margin where it moved.
    out = np.where(dry_after, np.maximum(out, np.where(dry, np.minimum(z, sea_level),
                                                         sea_level + SHORE_MOVED_M)), out)
    out = np.where(sea_after, np.minimum(out, np.where(sea, np.maximum(z, sea_level),
                                                         sea_level - SHORE_MOVED_M)), out)
    # The measures the region's ridges and relief are read from, worked
    # out on the globe's grid with its slivers, round each ring as well.
    for name in GROUND_AIDS:
        value = fields.get(name)
        if value is not None and np.shape(value) == z.shape and np.asarray(value).dtype.kind == "f":
            fields[name] = _round_rings(np.asarray(value, dtype=np.float64),
                                        sigma, south=south).astype(np.asarray(value).dtype)
    change = out - z
    land_after = dry_after | lake
    fields["elevation"] = out.astype(elevation.dtype)
    fields["land"] = land_after.astype(np.asarray(fields["land"]).dtype)
    routing = fields.get("hydrology_routing_elevation_m")
    if routing is not None:
        # Held ground moves with the heights; ground that changed sides is
        # routed on its new height.
        kept = (dry & dry_after) | lake | (sea & sea_after)
        fields["hydrology_routing_elevation_m"] = np.where(
            kept, np.asarray(routing, dtype=np.float64) + np.where(land, change, 0.0),
            out).astype(np.asarray(routing).dtype)
    if SEA_FLOOR_EASE_FIELD in fields:
        fields[SEA_FLOOR_EASE_FIELD] = sea_floor_ease(fields["elevation"], land_after, sea_level)
    if SEA_FLOOR_BOUND_FIELD in fields:
        fields[SEA_FLOOR_BOUND_FIELD] = sea_floor_bound(fields["elevation"], sea_level)
