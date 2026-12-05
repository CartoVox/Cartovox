"""The cross-section of a doughnut planet's tube (docs/design/torus-worlds.md).

A doughnut planet's ground is a level surface: the self-gravity of the
whole ring plus the centrifugal pull of its spin has no part along it.
Under that pull a tube of circular section would have ground that slopes
(the sideways pull Anders Sandberg's "Torus-Earth" (Andart, 2014) notes),
so the section settles into the slightly egg-shaped curve where the
potential is the same all round. This module finds that curve.

It is the figure of a uniformly rotating, self-gravitating, homogeneous
ring: the problem of Kowalevsky (1885), Poincaré (1885) and F. W. Dyson
("The potential of an anchor ring", Phil. Trans. R. Soc. A 184, 1893),
solved numerically by Wong (1974, ApJ 190, 675), Eriguchi & Sugimoto
(1981) and, to high accuracy, by Ansorg, Kleinwächter & Meinel (2003,
MNRAS 339, 515, "Uniformly rotating axisymmetric fluid configurations
bifurcating from highly flattened Maclaurin spheroids"), whose Table 2
tabulates the spin along the whole sequence of these "Dyson rings";
tests/test_torus_shape.py checks this solver against it and against the
thin-ring expansion Petroff & Horatschek (2008, "Uniformly rotating
polytropic rings in Newtonian gravity") quote, ``Omega^2 = pi G rho
sigma^2 (ln(8 / sigma) - 5/4)`` with ``sigma = r / R``.

The curve, in units of the tube's mean radius r (the radius of a circle
of the same area, so the ring's mass is still ``2 pi^2 R r^2 rho``):

* in polar form about the tube's centre, ``s(theta) = sum c_n cos(n
  theta)`` with ``theta = 0`` toward the outer equator (the section is
  mirror-symmetric about the equatorial plane, so only cosines);
* the centre is the section's centroid, at the major radius R from the
  spin axis, and the area is ``pi``;
* the solve is collocation: ``c_n`` and the spin chosen so the potential
  ``Phi(theta) - Omega^2 rho^2 / 2`` is one constant at points round the
  curve, by Gauss-Newton. The potential of the solid ring is a surface
  integral (``int dV' / |x - x'| = 1/2 oint (x' - x).n' / |x - x'|
  dS'``), its turn round the hole closed form in complete elliptic
  integrals (Abramowitz & Stegun 17.6), the turn round the tube a sum.

With a spin the author fixes rather than the ring's own, no level curve
keeps the section's centre at R: the ring as a whole would drift in or out.
The solve then also allows one uniform outward push (the rock holding the
ring at its radius) and levels the rest.

The map reads the curve by arc length: ``v``, the angle round the tube a
map row stands for, is ``2 pi`` times the share of the perimeter from the
outer equator (:class:`TubeShape`), so the sheet's rows stay evenly spaced
on the ground. On a circle ``v`` is the polar angle and every quantity is
the circle's own formula, exactly.
"""
from __future__ import annotations

import functools
import math

import numpy as np

#: The highest harmonic of the section's polar radius, the source nodes of
#: the quadrature round the tube and the collocation points over its upper
#: half (a power of two plus one, so they fall midway between nodes).
ORDER = 24
NODES = 2048
COLLOCATION = 65
#: Samples of the arc-length table over a whole turn.
TABLE = 2048
#: The author's scale of the physical distortion: 0 is a circle, 1 the
#: level curve, 3 three times its departure from the circle.
SCALE = (0.0, 3.0, 1.0)
#: The fattest ring (R / r) whose level section the solver resolves. The
#: sequence of fluid rings ends a little fatter, near 1.95, where the
#: section's inner rim reaches the spin axis and the hole closes
#: (Ansorg, Kleinwächter & Meinel 2003 follow it on into flattened
#: spheroids). A fatter doughnut keeps this ring's section, eased toward
#: a circle as the aspect falls to its least (:func:`physical_section`).
A_LEVEL = 2.04
#: The terms of the arc-length series a picture reads (:meth:`TubeShape.series`).
SERIES = 24
#: The least hole left open, as a share of R, when an author scales the
#: distortion up: the inner equator stays at least this far from the axis.
LEAST_HOLE = 0.08


def elliptic(m):
    """Complete elliptic integrals K(m) and E(m) of parameter m = k^2, by
    the arithmetic-geometric mean (Abramowitz & Stegun 17.6)."""
    m = np.asarray(m, dtype=float)
    a = np.ones_like(m)
    b = np.sqrt(1.0 - m)
    total = 0.5 * m
    power = 0.5
    for _ in range(40):
        c = 0.5 * (a - b)
        a, b = 0.5 * (a + b), np.sqrt(a * b)
        power *= 2.0
        total = total + power * c * c
        if float(np.max(np.abs(c))) < 1e-16:
            break
    k = math.pi / (2.0 * a)
    return k, k * (1.0 - total)


def _polar(coefficients, theta):
    """The polar radius ``s`` and ``ds/dtheta`` at angles ``theta``."""
    c = np.asarray(coefficients, dtype=float)
    n = np.arange(len(c))
    angle = np.multiply.outer(np.asarray(theta, dtype=float), n)
    return np.cos(angle) @ c, -(np.sin(angle) * n) @ c


def _lookup(table, angle):
    """Linear interpolation in ``table``, sampled evenly from -pi to pi at
    both ends, at angles already in [-pi, pi]: ``np.interp`` without its
    search, several times faster on unsorted angles."""
    cells = len(table) - 1
    position = (np.asarray(angle, dtype=float) + math.pi) * (cells / (2.0 * math.pi))
    index = np.clip(position.astype(np.intp), 0, cells - 1)
    left = table[index]
    return left + (table[index + 1] - left) * (position - index)


def _wrap(angle):
    return (np.asarray(angle, dtype=float) + math.pi) % (2.0 * math.pi) - math.pi


def sources(coefficients, aspect, nodes=NODES):
    """The ring's surface as quadrature nodes round the tube, in units of
    r: each node's distance from the spin axis and height, and its outward
    normal times its share of the perimeter (``n dl``)."""
    theta = (np.arange(nodes) + 0.5) * (2.0 * math.pi / nodes)
    s, ds = _polar(coefficients, theta)
    c, sn = np.cos(theta), np.sin(theta)
    drho = ds * c - s * sn
    dz = ds * sn + s * c
    step = 2.0 * math.pi / nodes
    return aspect + s * c, s * sn, dz * step, -drho * step


def _turns(source, rho, z):
    """The turn round the hole of ``1 / |x - x'|`` and ``cos u / |x - x'|``
    between field points (``rho``, ``z``) and the source nodes."""
    reach, height = source[0], source[1]
    rho = np.asarray(rho, dtype=float)[..., None]
    z = np.asarray(z, dtype=float)[..., None]
    a = rho * rho + reach * reach + (z - height) ** 2
    b = 2.0 * rho * reach
    m = np.minimum(2.0 * b / (a + b), 1.0 - 1e-15)
    k, e = elliptic(m)
    root = np.sqrt(a + b)
    return rho, z, 4.0 * k / root, 4.0 * (2.0 * (k - e) / np.maximum(m, 1e-300) - k) / root


def potential(source, rho, z):
    """The ring's gravitational potential per ``G rho`` (in units of r^2)
    at points (``rho``, ``z``): ``-1/2 oint (x' - x).n' / |x - x'| dS'``."""
    reach, height, n_rho, n_z = source
    rho, z, level, along = _turns(source, rho, z)
    inner = (reach * n_rho + (height - z) * n_z) * level - rho * n_rho * along
    return -0.5 * np.sum(reach * inner, axis=-1)


def field(source, rho, z):
    """The ring's pull per ``G rho`` (in units of r) at points (``rho``,
    ``z``): ``-oint n' / |x - x'| dS'``, (toward the axis negative)."""
    reach, _height, n_rho, n_z = source
    _rho, _z, level, along = _turns(source, rho, z)
    return -np.sum(reach * n_rho * along, axis=-1), -np.sum(reach * n_z * level, axis=-1)


def _constraints(c):
    """The section's area minus a unit circle's, and its centroid's offset."""
    theta = (np.arange(512) + 0.5) * (2.0 * math.pi / 512)
    s, _ds = _polar(c, theta)
    step = 2.0 * math.pi / 512
    return 0.5 * float((s * s).sum()) * step - math.pi, float((s ** 3 * np.cos(theta)).sum()) * step / 3.0


def _residual(c, aspect, constant, lever, spin2):
    """Each collocation point's departure from the level, then the area
    and centroid conditions. ``lever`` multiplies ``rho - aspect``: the
    spin's square when it is solved for, a uniform push when it is fixed."""
    theta = np.linspace(0.0, math.pi, COLLOCATION)
    s, _ds = _polar(c, theta)
    rho = aspect + s * np.cos(theta)
    z = s * np.sin(theta)
    level = potential(sources(c, aspect), rho, z) - 0.5 * spin2 * rho * rho - constant - lever * (rho - aspect)
    area, centroid = _constraints(c)
    return np.concatenate([level, [10.0 * area, 10.0 * centroid]])


def _solve(aspect, spin2=None, iterations=60):
    """The level section's coefficients and ``Omega^2 / (G rho)``: solved
    for when ``spin2`` is None, else held at it with a uniform push."""
    c = np.zeros(ORDER + 1)
    c[0] = 1.0
    # The thin-ring spin (Dyson) as the first guess.
    sigma = 1.0 / aspect
    guess = math.pi * sigma ** 2 * max(math.log(8.0 / sigma) - 1.25, 0.05)
    free_spin = spin2 is None
    spin = guess if free_spin else float(spin2)
    origin = potential(sources(c, aspect), np.array([aspect + 1.0]), np.array([0.0]))[0]
    unknowns = np.concatenate([c, [origin, 0.0 if not free_spin else spin]])

    def unpack(x):
        coefficients, constant, extra = x[:-2], x[-2], x[-1]
        if free_spin:
            return coefficients, constant, 0.0, extra
        return coefficients, constant, extra, spin

    def residual(x):
        coefficients, constant, lever, spin2 = unpack(x)
        return _residual(coefficients, aspect, constant, lever, spin2)

    current = residual(unknowns)
    for _ in range(iterations):
        jacobian = np.empty((len(current), len(unknowns)))
        for index in range(len(unknowns)):
            step = 1e-7 * max(1.0, abs(unknowns[index]))
            moved = unknowns.copy()
            moved[index] += step
            jacobian[:, index] = (residual(moved) - current) / step
        delta = np.linalg.lstsq(jacobian, -current, rcond=None)[0]
        scale = 1.0
        while scale > 1e-3:
            trial = unknowns + scale * delta
            trial_residual = residual(trial)
            if np.linalg.norm(trial_residual) < np.linalg.norm(current):
                break
            scale *= 0.5
        else:
            break
        unknowns, current = trial, trial_residual
        if np.abs(scale * delta).max() < 1e-12:
            break
    coefficients, _constant, lever, spin2 = unpack(unknowns)
    return coefficients, spin2, lever, float(np.abs(current[:COLLOCATION]).max())


@functools.lru_cache(maxsize=64)
def _level(aspect, spin2):
    coefficients, spin2, push, residual = _solve(aspect, None if spin2 < 0 else spin2)
    return tuple(float(value) for value in coefficients), float(spin2), float(push), residual


def level_section(aspect, spin2=None):
    """The level section of a ring of aspect ``R / r``: (its coefficients,
    ``Omega^2 / (G rho)``, the uniform outward push per ``G rho r`` that
    holds it at R (0 at its own spin), the largest departure of the
    potential from the level, per ``G rho r^2``). ``spin2`` None solves
    for the ring's own spin; otherwise it is ``Omega^2 / (G rho)``."""
    return _level(round(float(aspect), 4), -1.0 if spin2 is None else round(float(spin2), 9))


def levelling_spin(coefficients, aspect):
    """The spin, as ``Omega^2 / (G rho)``, that leaves the ground of this
    section as level as it can be (least squares of ``Phi - Omega^2 rho^2
    / 2`` about its mean at the collocation points), and the largest
    departure from the level left, per ``G rho r^2``. On the level section
    it is the ring's own spin exactly; on a thin round tube it is Dyson's.
    It is linear in the spin, so one solve."""
    theta = np.linspace(0.0, math.pi, COLLOCATION)
    s, _ds = _polar(coefficients, theta)
    rho = aspect + s * np.cos(theta)
    z = s * np.sin(theta)
    phi = potential(sources(coefficients, aspect), rho, z)
    system = np.stack([-0.5 * rho * rho, -np.ones_like(rho)], axis=1)
    (spin2, constant), *_rest = np.linalg.lstsq(system, -phi, rcond=None)
    left = phi - 0.5 * spin2 * rho * rho - constant
    return float(spin2), float(np.abs(left).max())


def physical_section(aspect, spin2=None):
    """The section physics gives a doughnut of aspect ``R / r``: the level
    section (:func:`level_section`), at the ring's own spin or at an
    author's ``spin2`` (``Omega^2 / (G rho)``). Fatter than
    :data:`A_LEVEL` no fluid ring stands, and the section is
    :data:`A_LEVEL`'s eased toward a circle in proportion as the aspect
    falls to 1.1. An author's spin the level cannot follow (the section
    would close the hole or fold) falls back to the ring's own."""
    aspect = float(aspect)
    if aspect < A_LEVEL:
        coefficients = level_section(A_LEVEL)[0]
        return scaled(coefficients, max(0.0, (aspect - 1.1) / (A_LEVEL - 1.1)))
    if spin2 is not None:
        coefficients, _spin, _push, residual = level_section(aspect, spin2)
        if residual < 1e-3 and _opens(coefficients, aspect):
            return coefficients
    return level_section(aspect)[0]


def _opens(coefficients, aspect):
    """Whether a section encloses its centre and leaves the hole open."""
    theta = np.linspace(0.0, 2.0 * math.pi, 721)
    s, _ds = _polar(coefficients, theta)
    return bool(s.min() > 0.0) and aspect - float(_polar(coefficients, [math.pi])[0][0]) > LEAST_HOLE * aspect


def authored_section(coefficients, aspect, scale):
    """The physical section ``scale`` times as far from a circle, the
    scale lowered as far as needed to leave the hole open."""
    scale = min(max(float(scale), SCALE[0]), SCALE[1])
    out = scaled(coefficients, scale)
    low, high = 0.0, scale
    if _opens(out, aspect):
        return out
    for _ in range(30):
        middle = 0.5 * (low + high)
        if _opens(scaled(coefficients, middle), aspect):
            low = middle
        else:
            high = middle
    return scaled(coefficients, low)


def scaled(coefficients, scale):
    """The section ``scale`` times as far from a circle (0 the circle
    itself), its area and centroid restored by ``c_0`` and ``c_1``."""
    c = np.asarray(coefficients, dtype=float).copy()
    if not scale:
        out = np.zeros_like(c)
        out[0] = 1.0
        return tuple(float(value) for value in out)
    c[1:] *= float(scale)
    c[0] = 1.0 + (c[0] - 1.0) * float(scale)
    for _ in range(30):
        area, centroid = _constraints(c)
        # d(area)/dc0 = 2 pi c0, d(centroid)/dc1 about pi c0^2.
        c[0] -= area / (2.0 * math.pi * c[0])
        c[1] -= centroid / (math.pi * c[0] ** 2)
        if abs(area) < 1e-14 and abs(centroid) < 1e-14:
            break
    return tuple(float(value) for value in c)


class TubeShape:
    """The tube's section as the map reads it, in units of the mean
    radius r: the curve by arc length.

    ``v`` (radians, periodic) is ``2 pi`` times the share of the
    perimeter from the outer equator, so ``v = 0`` is the outer equator,
    ``+-pi`` the inner and evenly spaced ``v`` evenly spaced ground.
    :meth:`x` is a point's offset outward from the tube's centre (toward
    the outer equator), :meth:`z` its height, :meth:`normal` the ground's
    outward normal, :attr:`perimeter` the way round the tube. A circle
    (``coefficients`` (1, 0, ...)) answers with ``cos v`` and ``sin v``
    exactly."""

    def __init__(self, coefficients=(1.0,)):
        c = tuple(float(value) for value in coefficients) or (1.0,)
        while len(c) > 1 and c[-1] == 0.0:
            c = c[:-1]
        self.coefficients = c
        self.circle = c == (1.0,)
        if self.circle:
            self.perimeter = 2.0 * math.pi
            self.mean_x = 0.0
            return
        theta = np.linspace(-math.pi, math.pi, 8 * TABLE + 1)
        s, ds = _polar(c, theta)
        if not s.min() > 0.0:
            raise ValueError("a tube's section must enclose its centre")
        self._s_of_theta = s
        speed = np.hypot(s, ds)
        run = np.concatenate([[0.0], np.cumsum(0.5 * (speed[1:] + speed[:-1]) * np.diff(theta))])
        run -= np.interp(0.0, theta, run)
        self.perimeter = float(run[-1] - run[0])
        v_of_theta = 2.0 * math.pi * run / self.perimeter
        self._theta_table = theta
        self._v_of_theta = v_of_theta
        v = np.linspace(-math.pi, math.pi, TABLE + 1)
        angle = np.interp(v, v_of_theta, theta)
        s, ds = _polar(c, angle)
        cos, sin = np.cos(angle), np.sin(angle)
        tangent_x, tangent_z = ds * cos - s * sin, ds * sin + s * cos
        length = np.hypot(tangent_x, tangent_z)
        self._v = v
        self._x = s * cos
        self._z = s * sin
        self._nx = tangent_z / length
        self._nz = -tangent_x / length
        # The running integral of x over v, for the mean of R + r x
        # between two angles; x's mean over a turn is not zero.
        step = np.diff(v)
        self._xint = np.concatenate([[0.0], np.cumsum(0.5 * (self._x[1:] + self._x[:-1]) * step)])
        self.mean_x = float(self._xint[-1] / (2.0 * math.pi))
        self._xint_zero = float(np.interp(0.0, v, self._xint))

    def __eq__(self, other):
        return isinstance(other, TubeShape) and self.coefficients == other.coefficients

    def __hash__(self):
        return hash(self.coefficients)

    def __repr__(self):
        return f"TubeShape({self.coefficients!r})"

    def _read(self, table, v):
        return _lookup(table, _wrap(v))

    def x(self, v):
        """Offset outward from the tube's centre (units of r)."""
        return np.cos(v) if self.circle else self._read(self._x, v)

    def z(self, v):
        """Height over the equatorial plane (units of r)."""
        return np.sin(v) if self.circle else self._read(self._z, v)

    def normal(self, v):
        """The ground's outward unit normal in (outward, up)."""
        if self.circle:
            return np.cos(v), np.sin(v)
        return self._read(self._nx, v), self._read(self._nz, v)

    def normal_slope(self, v):
        """``d n_z / dv``: how fast the ground turns toward the vertical."""
        if self.circle:
            return np.cos(v)
        return self._read(np.gradient(self._nz, self._v), v)

    def v_of_theta(self, theta):
        """The angle round the tube (by arc length) of the point at polar
        angle ``theta`` about the tube's centre."""
        if self.circle:
            return np.asarray(theta, dtype=float)
        return _lookup(self._v_of_theta, _wrap(theta))

    def x_integral(self, v):
        """``int_0^v x dv`` (units of r times radians), unwrapped."""
        if self.circle:
            return np.sin(v)
        v = np.asarray(v, dtype=float)
        turns = np.floor((v + math.pi) / (2.0 * math.pi))
        inside = v - 2.0 * math.pi * turns
        return _lookup(self._xint, inside) - self._xint_zero + turns * 2.0 * math.pi * self.mean_x

    def mean_x_between(self, va, vb):
        """The mean of :meth:`x` between two angles (either order)."""
        va = np.asarray(va, dtype=float)
        vb = np.asarray(vb, dtype=float)
        span = vb - va
        close = np.abs(span) < 1e-9
        safe = np.where(close, 1.0, span)
        mean = (self.x_integral(vb) - self.x_integral(va)) / safe
        return np.where(close, self.x(va), mean) if close.any() else mean

    def series(self, terms=SERIES):
        """What a picture needs to draw the curve without the table (web/
        flythrough-torus.js, web/torus-map.js): the polar coefficients,
        two sine series, ``v(theta) = theta + sum b_n sin(n theta)`` and
        ``theta(v) = v + sum d_n sin(n v)``, ``n`` from 1, all zero on a
        circle, the perimeter (units of r) and the poles' ``v``."""
        if self.circle:
            return {"polar": [1.0], "v_of_theta": [], "theta_of_v": [], "perimeter": 2.0 * math.pi,
                    "pole_v": math.pi / 2.0}
        samples = 4 * terms
        theta = np.linspace(-math.pi, math.pi, 8 * TABLE + 1)
        s, ds = _polar(self.coefficients, theta)
        speed = np.hypot(s, ds)
        run = np.concatenate([[0.0], np.cumsum(0.5 * (speed[1:] + speed[:-1]) * np.diff(theta))])
        run -= np.interp(0.0, theta, run)
        v_of_theta = 2.0 * math.pi * run / self.perimeter
        grid = (np.arange(samples) + 0.5) * (math.pi / samples)
        n = np.arange(1, terms + 1)
        basis = np.sin(np.multiply.outer(grid, n))
        forward = np.linalg.lstsq(basis, np.interp(grid, theta, v_of_theta) - grid, rcond=None)[0]
        inverse = np.linalg.lstsq(basis, np.interp(grid, v_of_theta, theta) - grid, rcond=None)[0]
        return {"polar": [round(float(value), 9) for value in self.coefficients],
                "v_of_theta": [round(float(value), 9) for value in forward],
                "theta_of_v": [round(float(value), 9) for value in inverse],
                "perimeter": round(self.perimeter, 9), "pole_v": round(self.pole_v, 9)}

    @functools.cached_property
    def pole_v(self):
        """The angle round the tube of the north pole of the tube: where
        the ground faces straight up (``pi / 2`` on a circle)."""
        if self.circle:
            return math.pi / 2.0
        upper = (self._v > 0.0) & (self._v < math.pi)
        index = int(np.argmax(np.where(upper, self._nz, -np.inf)))
        # The vertex of the parabola through the samples round the peak.
        left, middle, right = self._nz[index - 1], self._nz[index], self._nz[index + 1]
        bend = left - 2.0 * middle + right
        shift = 0.5 * (left - right) / bend if bend else 0.0
        return float(self._v[index] + shift * (self._v[1] - self._v[0]))

    @functools.cached_property
    def measures(self):
        """The section's size in units of r: ``outer`` and ``inner`` (the
        reach of the outer and inner equators from the centre), ``top``
        (the height of the tube's top), ``width`` and ``height``,
        ``aspect`` (width over height), and the curvature at each equator
        against a circle's (above 1 the more pointed end)."""
        if self.circle:
            return {"outer": 1.0, "inner": 1.0, "top": 1.0, "width": 2.0, "height": 2.0,
                    "wide_by": 1.0, "outer_curvature": 1.0, "inner_curvature": 1.0}
        theta = np.linspace(0.0, math.pi, 4 * TABLE + 1)
        s, _ds = _polar(self.coefficients, theta)
        outer, inner = float(s[0]), float(s[-1])
        top = float((s * np.sin(theta)).max())

        def curvature(at):
            # Of a polar curve: (s^2 + 2 s'^2 - s s'') / (s^2 + s'^2)^1.5;
            # s' is 0 on the equators by symmetry.
            c = np.asarray(self.coefficients)
            n = np.arange(len(c))
            radius = float(np.cos(n * at) @ c)
            second = float(-(n * n * np.cos(n * at)) @ c)
            return (radius * radius - radius * second) / radius ** 3

        return {"outer": outer, "inner": inner, "top": top, "width": outer + inner, "height": 2.0 * top,
                "wide_by": (outer + inner) / (2.0 * top),
                "outer_curvature": curvature(0.0), "inner_curvature": curvature(math.pi)}

    def surface_area(self, aspect):
        """The doughnut's surface area in units of r^2: ``oint 2 pi (R +
        r x) dl``."""
        return 2.0 * math.pi * self.perimeter * (aspect + self.mean_x)

    def distance_bound(self, aspect, p):
        """A lower bound on the distance (units of r) from points ``p``
        (..., 3) to the doughnut's surface, positive outside: the radial gap
        to the curve times the least cosine between a ray from the centre
        and the curve's normal, for sphere tracing (exact on a circle)."""
        ring = np.hypot(p[..., 0], p[..., 1]) - aspect
        z = p[..., 2]
        if self.circle:
            return np.hypot(ring, z) - 1.0
        reach = np.hypot(ring, z)
        # The polar radius from its fine table: its interpolation error is
        # below 1e-6 r, taken off so the bound never overstates.
        s = _lookup(self._s_of_theta, np.arctan2(z, ring)) + 1e-6
        return (reach - s) * self.lipschitz

    @functools.cached_property
    def lipschitz(self):
        theta = np.linspace(-math.pi, math.pi, 4 * TABLE + 1)
        s, ds = _polar(self.coefficients, theta)
        # |grad (|q| - s(theta))| = sqrt(1 + (s' / |q|)^2), |q| >= min s outside.
        return 1.0 / math.hypot(1.0, float(np.abs(ds).max()) / float(s.min()))


CIRCLE = TubeShape()
