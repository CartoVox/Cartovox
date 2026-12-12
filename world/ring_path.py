"""A closed, constant-speed belt on the source sphere, before tilt and node.

Knots are signed latitudes at equally spaced longitudes in the great
circle's frame. Moving the seam therefore never moves the geography.
"""
from __future__ import annotations

import math

import numpy as np

from .ui_text import Text


def offsets(values):
    if (not isinstance(values, (list, tuple)) or (values and not 4 <= len(values) <= 24)
            or any(type(x) not in (int, float) or not -60 <= x <= 60 for x in values)):
        raise ValueError(Text("Use 4 to 24 belt points with offsets between −60° and 60°."))
    return list(values)


class BeltPath:
    def __init__(self, values, half_width):
        """Build a periodic interpolating cubic. All internal angles are radians."""
        self.knots = np.radians(offsets(values))
        n = len(self.knots)
        self.step = math.tau / n
        # Match first derivatives across each knot, including the last join.
        eye = np.eye(n)
        neighbours = np.roll(eye, 1, 0) + np.roll(eye, -1, 0)
        self.second = np.linalg.solve(4 * eye + neighbours,
                                      6 * ((neighbours - 2 * eye) @ self.knots) / self.step**2)
        self.angles = np.linspace(0, math.tau, 128 * n + 1)
        f, slope, second = self.evaluate(self.angles)
        dt = self.step / 128
        if not _safe(f, slope, second, dt, half_width):
            raise ValueError(Text("This bend would fold the belt. Move the points closer to the circle or make the belt narrower."))
        speed = np.hypot(np.cos(f), slope)
        self.arc = np.r_[0., np.cumsum((speed[1:] + speed[:-1]) * (dt / 2))]
        self.length = float(self.arc[-1])

    def evaluate(self, angle):
        t = np.asarray(angle) / self.step
        left = np.floor(t)
        b = t - left
        a = 1 - b
        i = left.astype(int) % len(self.knots)
        j = (i + 1) % len(self.knots)
        p, q = self.knots[i], self.knots[j]
        u, v = self.second[i], self.second[j]
        return (a*p + b*q + ((a**3-a)*u + (b**3-b)*v) * (self.step**2 / 6),
                (q-p) / self.step + ((1-3*a*a)*u + (3*b*b-1)*v) * (self.step / 6),
                a*u + b*v)

    def frame(self, fraction, phase):
        """Return centre and left normal per column, starting at the map's seam."""
        seam = np.interp((phase + math.pi) % math.tau, self.angles, self.arc)
        t = np.interp((seam + fraction * self.length) % self.length, self.arc, self.angles)
        f, slope, _ = self.evaluate(t)
        c, s, x, y = np.cos(f), np.sin(f), np.cos(t), np.sin(t)
        speed = np.hypot(c, slope)
        # gamma cross the unit tangent, all on the unit sphere.
        return ((c*x, c*y, s), ((slope*y - c*s*x)/speed, (-slope*x - c*s*y)/speed, c*c/speed))


def _safe(f, slope, second, dt, half_width):
    """Bound curvature over complete subintervals, not just at the knots.

    At lateral angle a the along scale is cos(a) - k sin(a), where
    k = (cos(f) f'' + sin(f) (cos²(f) + 2 f'²)) / speed³.
    Also require positive longitude advance on every parallel of the
    ribbon. Each then goes round once as a graph and the positive Jacobian
    orders these graphs by latitude, ruling out distant overlaps too.
    """
    def maximum(x):
        return np.maximum(np.abs(x[:-1]), np.abs(x[1:]))

    # f'' is linear. The error of linear interpolation of f is at most
    # max|f''| dt²/8, and each slope is within dt/2 of one endpoint.
    dd = maximum(second)
    error = dd * dt**2 / 8
    bound = maximum(f) + error
    if half_width >= math.pi / 2 or np.any(bound >= math.pi / 2):
        return False
    d = maximum(slope) + dd * dt / 2
    d_min = np.maximum(0., d - dd * dt * 1.5)
    c = np.cos(bound)
    c_max = np.cos(np.maximum(0., maximum(f) - d * dt - error))
    numerator = dd * c_max + np.sin(bound) * (c_max**2 + 2*d*d)
    bend = math.tan(half_width)
    return (np.all(bend * numerator < np.hypot(c, d_min)**3)
            and np.all(bend * np.sin(bound) * np.hypot(c_max, d) < c*c))
