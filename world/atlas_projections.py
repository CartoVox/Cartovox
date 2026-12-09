"""Spherical atlas projections in unit-radius coordinates, north positive.

Goode uses the land-oriented interruptions (two northern lobes and four
southern lobes). Each lobe keeps its centre on the same equatorial baseline.
The browser mirrors this geometry in web/map-projection.js.
"""
from __future__ import annotations

import math

import numpy as np


_HALF_PI = math.pi / 2
_WINKEL_STANDARD_COS = 2 / math.pi
_WINKEL_X = (math.pi + 2) / 2
_GOODE_JOIN = math.radians(40 + 44 / 60 + 11.8 / 3600)
_GOODE_OFFSET = 0.0528035274542
GOODE_LOBES = (
    (-180, -40, 0, 90, -100), (-40, 180, 0, 90, 30),
    (-180, -100, -90, 0, -160), (-100, -20, -90, 0, -60),
    (-20, 80, -90, 0, 20), (80, 180, -90, 0, 140),
)
EXTENTS = {
    "orthographic": (1.0, 1.0),
    "winkel-tripel": (_WINKEL_X, _HALF_PI),
    "sinusoidal": (math.pi, _HALF_PI),
    "goode-homolosine": (math.pi, math.sqrt(2) - _GOODE_OFFSET),
}
ATLAS_PROJECTIONS = {
    "orthographic": ("Orthographic", "hemisphere centred on the map meridian",
                     "azimuthal", "Shape and scale compress toward the horizon."),
    "winkel-tripel": ("Winkel tripel", "whole world in a rounded frame",
                      "compromise", "Balances distortion of area, direction and distance."),
    "sinusoidal": ("Sinusoidal", "whole world with pointed poles",
                   "equal-area", "Relative area is preserved; shapes shear away from the central meridian."),
    "goode-homolosine": ("Interrupted Goode homolosine", "whole world in six lobes",
                         "equal-area", "Relative area is preserved; interruptions reduce distortion within each lobe."),
}


def lobe_index(lon, lat):
    """Goode lobe at wrapped longitudes and latitudes in degrees."""
    return np.where(lat >= 0, np.where(lon < -40, 0, 1),
                    2 + np.searchsorted((-100, -20, 80), lon, side="right"))


def _goode_profile(lat):
    """Horizontal scale and height for Goode's sinusoidal/Mollweide join."""
    polar = np.abs(lat) > _GOODE_JOIN
    # Bisect the monotone Mollweide equation, including near the poles.
    low, high = np.zeros_like(lat), np.full_like(lat, _HALF_PI)
    target = math.pi * np.sin(np.abs(lat))
    if np.any(polar):
        for _ in range(40):
            mid = (low + high) / 2
            lower = 2 * mid + np.sin(2 * mid) < target
            low, high = np.where(lower, mid, low), np.where(lower, high, mid)
    theta = (low + high) / 2
    pole = np.abs(lat) >= _HALF_PI
    scale = np.where(pole, 0, 2 * math.sqrt(2) / math.pi * np.cos(theta))
    height = np.where(pole, EXTENTS["goode-homolosine"][1], math.sqrt(2) * np.sin(theta) - _GOODE_OFFSET)
    return np.where(polar, scale, np.cos(lat)), np.where(polar, np.copysign(height, lat), lat)


def _goode_inverse_profile(y):
    polar = np.abs(y) > _GOODE_JOIN
    pole = np.abs(y) >= EXTENTS["goode-homolosine"][1] - 1e-14
    theta = np.arcsin(np.clip((np.abs(y) + _GOODE_OFFSET) / math.sqrt(2), 0, 1))
    lat = np.arcsin(np.clip((2 * theta + np.sin(2 * theta)) / math.pi, 0, 1))
    return (np.where(pole, 0, np.where(polar, 2 * math.sqrt(2) / math.pi * np.cos(theta), np.cos(y))),
            np.where(polar, np.copysign(np.where(pole, _HALF_PI, lat), y), y))


def _winkel(lon, lat, *, jacobian=False):
    c, s = np.cos(lat), np.sin(lat)
    ch, sh = np.cos(lon / 2), np.sin(lon / 2)
    q = np.clip(c * ch, -1, 1)
    alpha = np.arccos(q)
    sin_alpha = np.sin(alpha)
    small = alpha < 1e-4
    scale = np.where(small, 1 + alpha**2 / 6, alpha / np.where(small, 1, sin_alpha))
    x = c * sh * scale + lon * _WINKEL_STANDARD_COS / 2
    y = (s * scale + lat) / 2
    if not jacobian:
        return x, y
    ds = np.where(small, -1 / 3, (alpha * q - sin_alpha) / np.where(small, 1, sin_alpha**3))
    dl = -ds * c * sh / 2
    dp = -ds * s * ch
    return (x, y, (c * ch * scale + _WINKEL_STANDARD_COS) / 2 + c * sh * dl,
            sh * (c * dp - s * scale), s * dl / 2, (c * scale + s * dp + 1) / 2)


def _winkel_inverse(x, y):
    x, y = np.broadcast_arrays(x, y)
    lon = np.clip(x * math.pi / _WINKEL_X, -math.pi, math.pi)
    lat = np.clip(y, -_HALF_PI, _HALF_PI)
    for _ in range(10):
        px, py, a, b, c, d = _winkel(lon, lat, jacobian=True)
        dx, dy = px - x, py - y
        det = a * d - b * c
        lon = np.clip(lon - (d * dx - b * dy) / det, -math.pi, math.pi)
        lat = np.clip(lat - (a * dy - c * dx) / det, -_HALF_PI, _HALF_PI)
    px, py = _winkel(lon, lat)
    return lon, lat, (np.abs(px - x) < 1e-9) & (np.abs(py - y) < 1e-9)


def forward(projection, lon, lat, *, lobe=None):
    """Radians to projection units. Far-side orthographic points are NaN."""
    if projection == "orthographic":
        visible = np.abs(lon) <= _HALF_PI + 1e-12
        return np.where(visible, np.cos(lat) * np.sin(lon), np.nan), np.where(visible, np.sin(lat), np.nan)
    if projection == "winkel-tripel":
        return _winkel(lon, lat)
    if projection == "sinusoidal":
        return lon * np.cos(lat), lat
    if lobe is None:
        lobe = lobe_index(np.degrees(lon), np.degrees(lat))
    centre = np.radians(np.asarray(GOODE_LOBES)[lobe, 4])
    scale, y = _goode_profile(lat)
    return centre + (lon - centre) * scale, y


def inverse(projection, x, y):
    """Projection units to longitude, latitude and a valid-ground mask."""
    x, y = np.broadcast_arrays(x, y)
    if projection == "orthographic":
        visible = np.hypot(x, y) <= math.sqrt(1 + 1e-12)
        # Give vectorized raster readers finite placeholders at masked
        # pixels, including rejected points from the forward projection.
        x = np.where(visible, x, 0.0)
        y = np.where(visible, y, 0.0)
        z = np.sqrt(np.maximum(0, 1 - x*x - y*y))
        return np.arctan2(x, z), np.arcsin(np.clip(y, -1, 1)), visible
    if projection == "winkel-tripel":
        return _winkel_inverse(x, y)
    if projection == "sinusoidal":
        scale = np.cos(y)
        lon = x / np.maximum(scale, 1e-15)
        valid = (np.abs(y) <= _HALF_PI) & (np.abs(x) <= math.pi * scale + 1e-12)
        return np.clip(lon, -math.pi, math.pi), y, valid

    scale, lat = _goode_inverse_profile(y)
    lon = np.zeros_like(x)
    valid = np.zeros_like(x, dtype=bool)
    for west, east, south, north, centre in GOODE_LOBES:
        west, east, centre = map(math.radians, (west, east, centre))
        dx = x - centre
        match = ((y >= 0) if south == 0 else (y < 0)) & (
            (dx >= (west - centre) * scale - 1e-12) & (dx <= (east - centre) * scale + 1e-12))
        lon = np.where(match, centre + dx / np.maximum(scale, 1e-15), lon)
        valid |= match
    return np.clip(lon, -math.pi, math.pi), lat, valid & (np.abs(y) <= EXTENTS[projection][1])


def fraction_box_on_sheet(projection, box):
    """Does a label's entire fractional box fit, without touching a gap?

    Each interval narrows toward its pole. For boxes spanning the equator,
    the northern and southern parts each have to fit their own outer row.
    """
    x0, y0, x1, y1 = box
    if not (0 <= x0 <= x1 <= 1 and 0 <= y0 <= y1 <= 1):
        return False
    if projection == "goode-homolosine":
        for fy in (y0, y1):
            y = (1 - 2 * fy) * EXTENTS[projection][1]
            if y == 0:
                continue
            scale, _ = _goode_inverse_profile(np.asarray(y))
            if not any(
                (centre + (west - centre) * scale + 180) / 360 <= x0
                and x1 <= (centre + (east - centre) * scale + 180) / 360
                for west, east, south, _, centre in GOODE_LOBES if (south == 0) == (y >= 0)
            ):
                return False
        return True
    fx = np.array([x0, x1, x0, x1])
    fy = np.array([y0, y0, y1, y1])
    xmax, ymax = EXTENTS[projection]
    return bool(inverse(projection, (fx * 2 - 1) * xmax, (1 - fy * 2) * ymax)[2].all())
