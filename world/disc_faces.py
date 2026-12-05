"""The two faces of a two-sided disc world (docs/design/disc-worlds.md §6).

A two-sided disc is a disc world with a back: the front is its hidden
globe's north polar cap laid flat (world/disc_worlds.py), the back its south
polar cap laid flat, and the Edge between them the band round the globe's
equator, the disc's thickness, always sea. This module holds the plain
geometry and light of the two faces, in numbers only (it reads no
settings: world/disc_shape.py reads them and asks here).

**Lining the faces up.** The front is the equal-area plane centred on the
north pole with longitude 0 toward the bottom of the map; the back is the
plane centred on the south pole turned half round (longitude 180 at the
centre's meridian), so that seen from the back, standing on it, the point
behind the front's ``(x, y)`` is the back's ``(-x, y)``: the disc is turned
over about its up-down line, as a coin is turned to read its other face. A
meridian of the globe runs from the front's rim over the Edge to the back's
rim at the same place round the disc, so seas and belts continue over it.

**The light.** A face is a flat plane with one normal ``n``: a sun in the
direction ``s`` lights it with flux ``S max(0, n . s)`` (Lambert's cosine
law) and no light passes through the disc, so the back has ``-n`` and sees
the sun only while the front does not.

*Coin-flip* (:func:`flip_flux`). The disc turns once a day about an axis
``a`` leaning ``lean`` away from its plane, and over the year the sun's
direction swings ``decl`` above and below the plane at right angles to
``a`` (the year's declination, as a globe's). Then

    n . s = sin(lean) sin(decl) + cos(lean) cos(decl) cos(h)

with ``h`` the turn of the day. That is the sunlight of a globe at latitude
``lean`` with hour angle ``h``, the same at every point of the face; the
back has ``-(n . s)``, the sunlight of latitude ``-lean`` at ``h + 180°``:
its noon is the front's midnight and its summer the front's winter. A face
is lit evenly from hub to rim, so its climate is the climate of one
latitude, its belts set only by its land and sea.

*Sun circles the rim* (:func:`edge_flux`). The sun is near: it circles the
hub at :data:`EDGE_ORBIT_RIMS` rim radii, its circle leaning
:data:`EDGE_INCLINATION_DEG` from the disc's plane, so it rides above the
front for half of each circuit and below the back for the other half. At a
point ``X`` of a face, with the sun at ``P``, the flux is

    F = L max(0, ±(P - X) . n) / |P - X|^3

(the inverse square of the distance times the cosine of the incidence).
Averaged over the circuit and round each ring (:func:`edge_profile`) it is
least at the hub and greatest at the rim, where the sun passes close: the
rim is warmest and both faces are lit at a low, grazing sun, the front by
day while the back has its night.

**Into the climate.** The globe's climate reads a *climate latitude* per
cell (world/disc_shape.py ``climate_lat_deg``). A coin-flip face is the
latitude ``±lean`` throughout. A face under the circling sun takes, ring by
ring, the latitude whose year's mean sunlight on a globe, as a share of the
equator's (:func:`globe_mean_insolation`), is the ring's mean flux as a
share of the rim's (:func:`edge_climate_lat_deg`). The front's latitudes
are north and the back's south, so their seasons run opposite.
"""

from __future__ import annotations

import math
from functools import lru_cache
from typing import Dict, Tuple

import numpy as np

FACES = ("front", "back")
#: Where the light comes from on a two-sided disc.
LIGHTS = ("flip", "edge")
#: How far a coin-flip disc's turning axis leans from its plane, by the
#: climate it gives each face: the sunlight of this latitude.
FLIP_LEANS: Dict[str, float] = {"warm": 15.0, "temperate": 40.0, "cool": 60.0}
DEFAULT_LEAN = "temperate"
#: The circling sun's path: its distance from the hub in rim radii, and how
#: far its circle leans from the disc's plane. Chosen so the hub has about
#: the sunlight of a globe at about 60 degrees and the rim the equator's.
EDGE_ORBIT_RIMS = 2.0
EDGE_INCLINATION_DEG = 15.0
#: The year's swing of the sun above and below a face (a globe's tilt).
YEAR_SWING_DEG = 23.44


def face_of_lat(lat_deg) -> np.ndarray:
    """Each globe latitude's face: ``True`` on the back (south of the
    equator)."""
    return np.asarray(lat_deg, dtype=float) < 0.0


def behind(x_km, y_km) -> Tuple[np.ndarray, np.ndarray]:
    """The point on the other face directly behind ``(x, y)`` of a face, in
    that face's own map: the disc turned over about its up-down line."""
    return -np.asarray(x_km, dtype=float), np.asarray(y_km, dtype=float)


# ---------------------------------------------------------------------------
# The light
# ---------------------------------------------------------------------------

def flip_flux(face: str, lean_deg: float, decl_deg, hour_deg) -> np.ndarray:
    """A coin-flip face's sunlight as a share of the full sun overhead: the
    cosine of the sun's incidence when it is above the face, else 0.
    ``hour_deg`` is the turn of the day (0 the front's noon)."""
    lean, decl, hour = (np.radians(float(lean_deg)), np.radians(np.asarray(decl_deg, dtype=float)),
                        np.radians(np.asarray(hour_deg, dtype=float)))
    cosine = math.sin(lean) * np.sin(decl) + math.cos(lean) * np.cos(decl) * np.cos(hour)
    sign = 1.0 if face == "front" else -1.0
    return np.maximum(sign * cosine, 0.0)


def _edge_sun(turn_rad, orbit: float, inclination_deg: float) -> np.ndarray:
    """The circling sun's place, in rim radii, at each ``turn_rad`` of its
    circuit: x and y in the disc's plane, z above the front."""
    inc = math.radians(float(inclination_deg))
    t = np.asarray(turn_rad, dtype=float)
    return np.stack([orbit * np.cos(t), orbit * math.cos(inc) * np.sin(t),
                     orbit * math.sin(inc) * np.sin(t)], axis=-1)


def edge_flux(face: str, x, y, turn_rad, orbit: float = EDGE_ORBIT_RIMS,
              inclination_deg: float = EDGE_INCLINATION_DEG) -> np.ndarray:
    """Sunlight under the circling sun at face points ``(x, y)`` (in rim
    radii, the face's own map) when the sun is ``turn_rad`` round its
    circuit: ``max(0, ±(P - X) . n) / |P - X|^3``, unscaled. The back is
    read through the disc, at the point behind (:func:`behind`)."""
    px, py = (np.asarray(x, dtype=float), np.asarray(y, dtype=float))
    if face == "back":
        px, py = behind(px, py)
    sun = _edge_sun(turn_rad, orbit, inclination_deg)
    dx, dy, dz = sun[..., 0] - px, sun[..., 1] - py, sun[..., 2]
    distance = np.sqrt(dx * dx + dy * dy + dz * dz)
    sign = 1.0 if face == "front" else -1.0
    return np.maximum(sign * dz, 0.0) / np.maximum(distance, 1e-9) ** 3


@lru_cache(maxsize=8)
def edge_profile(orbit: float = EDGE_ORBIT_RIMS, inclination_deg: float = EDGE_INCLINATION_DEG,
                 rings: int = 41) -> Tuple[Tuple[float, ...], Tuple[float, ...]]:
    """The circling sun's mean flux ring by ring, as a share of the rim's:
    ``(shares of the rim's radius, flux shares)``, averaged over one circuit
    and round each ring. The same on both faces."""
    turns = np.linspace(0.0, 2.0 * math.pi, 720, endpoint=False)
    around = np.linspace(0.0, 2.0 * math.pi, 120, endpoint=False)
    radii = np.linspace(0.0, 1.0, rings)
    means = []
    for r in radii:
        flux = edge_flux("front", (r * np.cos(around))[None, :], (r * np.sin(around))[None, :],
                         turns[:, None], orbit, inclination_deg)
        means.append(float(flux.mean()))
    means = np.asarray(means)
    return tuple(radii.tolist()), tuple((means / means[-1]).tolist())


@lru_cache(maxsize=4)
def globe_mean_insolation(swing_deg: float = YEAR_SWING_DEG) -> Tuple[Tuple[float, ...],
                                                                      Tuple[float, ...]]:
    """A globe's year-mean sunlight at each latitude 0..90 as a share of the
    equator's, for a tilt of ``swing_deg``: the daily mean
    ``(h0 sin φ sin δ + cos φ cos δ sin h0) / π`` with
    ``cos h0 = -tan φ tan δ``, over a year of declinations."""
    lat = np.radians(np.arange(0.0, 90.5, 0.5))
    decl = np.radians(swing_deg) * np.sin(np.linspace(0.0, 2.0 * math.pi, 365, endpoint=False))
    phi, delta = lat[:, None], decl[None, :]
    cos_h0 = np.clip(-np.tan(phi) * np.tan(delta), -1.0, 1.0)
    h0 = np.arccos(cos_h0)
    daily = (h0 * np.sin(phi) * np.sin(delta) + np.cos(phi) * np.cos(delta) * np.sin(h0)) / math.pi
    mean = daily.mean(axis=1)
    return tuple(np.degrees(lat).tolist()), tuple((mean / mean[0]).tolist())


def latitude_for_share(share) -> np.ndarray:
    """The globe latitude, 0..90, whose year-mean sunlight is ``share`` of
    the equator's (the pole's share or less reads as the pole)."""
    lats, shares = globe_mean_insolation()
    # The shares fall with latitude; interp wants them rising.
    return np.interp(np.asarray(share, dtype=float), shares[::-1], lats[::-1])


def edge_climate_lat_deg(r_share) -> np.ndarray:
    """The climate latitude, 0..90, of a ring under the circling sun at
    ``r_share`` of the rim's radius (:func:`edge_profile`)."""
    radii, flux = edge_profile()
    return latitude_for_share(np.interp(np.clip(np.asarray(r_share, dtype=float), 0.0, 1.0),
                                        radii, flux))


def lit(face: str, light: str, lean_deg: float, hour_deg, decl_deg=0.0) -> np.ndarray:
    """Whether a face has the sun at the turn of the day ``hour_deg`` (0 is
    the front's noon): opposite on the two faces."""
    if light == "flip":
        return flip_flux(face, lean_deg, decl_deg, hour_deg) > 0.0
    # Under the circling sun the turn of the day is the sun's turn round its
    # circuit, the front's noon at a quarter turn.
    turn = np.radians(np.asarray(hour_deg, dtype=float) + 90.0)
    above = np.sin(turn) > 0.0
    return above if face == "front" else ~above
