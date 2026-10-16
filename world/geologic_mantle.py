"""A simple mantle driver for Deep Time: low-degree flow, not a fluid model.

Earth's plates are not pushed along a script. Most of what drives them is
slab pull -- the cold, dense edge of a plate sinking at a trench drags the
rest of it along (Forsyth and Uyeda 1975) -- and the mantle beneath is
organised at the largest scales: in the convection models that reproduce a
supercontinent cycle the flow is dominated by spherical-harmonic degrees one
and two, one hemisphere of downwellings and one of upwellings, and continents
gather over the downwellings (Zhong et al. 2007). A supercontinent then
insulates the mantle beneath it, because continental lithosphere conducts
heat poorly and does not subduct; the trapped heat builds an upwelling under
it over a hundred million years or two (Gurnis 1988), and that upwelling is
what tears it apart again (Wilson 1966).

This module keeps exactly that much. The mantle is a temperature anomaly made
of degree-1 and degree-2 terms only, ``T(x) = a.x + x^T Q x`` with ``Q``
symmetric and traceless. Two sources feed it, each relaxing at its own pace:
continents warm the mantle beneath them in proportion to how much of the
planet's continental crust is welded into the same block (a scattered
continent loses its heat sideways; a supercontinent cannot), and sinking
slabs cool the mantle where they go down. The surface flow is down the
gradient of ``T``, from upwellings to downwellings, and a plate is driven by
the drag of that flow across its base plus the pull of its own sinking edge.
"""

from __future__ import annotations

from typing import Dict, Optional

import numpy as np


#: How long the mantle takes to warm under a continent, or forget one that
#: left, in Myr (the e-folding time). Gurnis (1988) found a supercontinent's
#: insulation reversing the flow beneath it within a few hundred million
#: years in two-dimensional models; Zhong et al. (2007) put upwellings under
#: Pangaea within about 100 Myr of its assembly, and Pangaea itself stood
#: from about 320 to 200 million years ago. This is the slow clock of the
#: cycle: at 100 Myr supercontinents came round every 230 Myr or so, at 140
#: every 400 (docs/scientific-evidence/mantle-driver-2026-10-16).
INSULATION_MYR = 140.0
#: Cold slabs sink through the upper mantle in tens of millions of years and
#: pile up in the lower mantle over longer; their pull on the flow above
#: follows the trenches with this lag.
SLAB_MYR = 50.0
#: How strongly a sinking slab cools the mantle against a supercontinent's
#: insulation warming it (per unit area; trenches are narrow, so this is large).
SLAB_COOLING = 9.0
#: A sinking edge pulls its plate harder than the mantle beneath drags it,
#: per unit area of the edge. Slab pull is the larger force on Earth: the
#: plates with long subducting edges are the fast ones (Forsyth and Uyeda
#: 1975), and their speeds track the length of trench they carry.
SLAB_PULL = 14.0
#: The mantle convects whether or not continents sit on it: its own
#: low-degree pattern wanders between degree-one and degree-two states over
#: hundreds of millions of years (Zhong et al. 2007). This is that wander, a
#: random walk of the same terms that relaxes back over this long, at this
#: mean-square size (about a third of an assembled supercontinent's warming).
BACKGROUND_MYR = 250.0
BACKGROUND_POWER = 0.04


def _flat_xyz(grid) -> np.ndarray:
    return np.asarray(grid.xyz, dtype=np.float64).reshape(-1, 3)


class MantleDriver:
    """A slowly evolving degree-1/2 mantle temperature anomaly."""

    def __init__(self, grid, insulation: np.ndarray,
                 insulation_myr: Optional[float] = None,
                 slab_myr: Optional[float] = None,
                 rng: Optional[np.random.Generator] = None):
        self.grid = grid
        self.xyz = _flat_xyz(grid)
        area = np.asarray(grid.cell_area_km2, dtype=np.float64).reshape(-1)
        # Solid angle of each cell: the projections below are integrals over
        # the sphere.
        self.solid_angle = area / float(area.sum()) * 4.0 * np.pi
        self.insulation_myr = float(INSULATION_MYR if insulation_myr is None
                                    else insulation_myr)
        self.slab_myr = float(SLAB_MYR if slab_myr is None else slab_myr)
        # The run starts from an assembled supercontinent that has stood long
        # enough to have warmed the mantle beneath it: the breakup it begins
        # with is this upwelling's doing.
        self.hot = self.project(insulation)
        self.cold = (np.zeros(3), np.zeros((3, 3)))
        self.rng = rng
        self.background = (np.zeros(3), np.zeros((3, 3)))
        if rng is not None:
            self.background = self._random_pattern(1.0)

    # -- the field ------------------------------------------------------

    def project(self, source: np.ndarray):
        """Degree-1 and degree-2 parts of a field on the grid.

        ``a = 3/(4 pi) int S x dW`` and ``Q = 15/(8 pi) int S (x x^T - I/3) dW``
        reproduce ``a.x + x^T Q x`` exactly for a field that is one.
        """
        weights = np.asarray(source, dtype=np.float64).reshape(-1) * self.solid_angle
        xyz = self.xyz
        a = 3.0 / (4.0 * np.pi) * (weights @ xyz)
        second = (xyz * weights[:, None]).T @ xyz
        q = 15.0 / (8.0 * np.pi) * (second - np.eye(3) * float(weights.sum()) / 3.0)
        return a, q

    def _random_pattern(self, variance: float):
        """A random degree-1/2 pattern of mean square ``variance * BACKGROUND_POWER``.

        Each part carries half the power: ``|a|^2 / 3`` for degree one and
        ``2/15 tr(Q^2)`` for degree two, so a part of mean square ``p`` has
        ``a`` with variance ``p`` per axis and ``Q`` with ``tr(Q^2)`` of
        ``7.5 p``.
        """
        share = 0.5 * variance * BACKGROUND_POWER
        a = self.rng.normal(0.0, np.sqrt(share), 3)
        raw = self.rng.normal(size=(3, 3))
        q = 0.5 * (raw + raw.T)
        q -= np.eye(3) * np.trace(q) / 3.0
        q *= np.sqrt(7.5 * share / max(float(np.trace(q @ q)), 1e-12))
        return a, q

    def coefficients(self):
        parts = (self.hot, self.cold, self.background)
        return sum(part[0] for part in parts), sum(part[1] for part in parts)

    def temperature(self, xyz: Optional[np.ndarray] = None) -> np.ndarray:
        a, q = self.coefficients()
        points = self.xyz if xyz is None else np.asarray(xyz, dtype=np.float64)
        return points @ a + np.einsum("ni,ij,nj->n", points, q, points)

    def surface_flow(self) -> np.ndarray:
        """Flow at the top of the mantle: down the temperature gradient.

        On the sphere ``grad(a.x) = a - x (a.x)`` and
        ``grad(x^T Q x) = 2 (Q x - x (x^T Q x))``. Hot mantle rises and
        spreads; the flow at the surface runs from upwellings to downwellings.
        """
        a, q = self.coefficients()
        x = self.xyz
        qx = x @ q
        gradient = (a[None, :] - x * (x @ a)[:, None]
                    + 2.0 * (qx - x * np.einsum("ni,ni->n", qx, x)[:, None]))
        return -gradient

    # -- evolution ------------------------------------------------------

    def advance(self, dt_myr: float, insulation: np.ndarray,
                sinking: np.ndarray) -> None:
        """Relax each part towards what its source would hold it at."""
        hot_target = self.project(insulation)
        cold_a, cold_q = self.project(np.asarray(sinking, dtype=np.float64))
        cold_target = (-SLAB_COOLING * cold_a, -SLAB_COOLING * cold_q)
        hot_keep = float(np.exp(-dt_myr / self.insulation_myr))
        cold_keep = float(np.exp(-dt_myr / self.slab_myr))
        self.hot = tuple(target + (now - target) * hot_keep
                         for now, target in zip(self.hot, hot_target))
        self.cold = tuple(target + (now - target) * cold_keep
                          for now, target in zip(self.cold, cold_target))
        if self.rng is not None:
            # An Ornstein-Uhlenbeck step: decay, and fresh variance enough to
            # hold the mean square where it is.
            keep = float(np.exp(-dt_myr / BACKGROUND_MYR))
            kick = self._random_pattern(1.0 - keep ** 2)
            self.background = tuple(now * keep + fresh
                                    for now, fresh in zip(self.background, kick))

    # -- reading it -----------------------------------------------------

    def summary(self) -> Dict[str, object]:
        """Where the mantle rises and sinks, and how strongly, for the record."""
        temperature = self.temperature()
        weights = self.solid_angle
        hottest = int(np.argmax(temperature))
        coldest = int(np.argmin(temperature))
        a, q = self.coefficients()

        # Power per degree, as the mean square of each part over the sphere:
        # |a|^2 / 3 for degree 1, 2/15 tr(Q^2) for degree 2.
        def power(a, q):
            return float(a @ a) / 3.0, 2.0 / 15.0 * float(np.trace(q @ q))

        degree1, degree2 = power(a, q)

        def point(index):
            x, y, z = self.xyz[index]
            return [round(float(np.degrees(np.arcsin(np.clip(z, -1.0, 1.0)))), 2),
                    round(float(np.degrees(np.arctan2(y, x))), 2)]

        return {
            "upwelling_lat_lon": point(hottest),
            "downwelling_lat_lon": point(coldest),
            "degree1_power": round(degree1, 6),
            "degree2_power": round(degree2, 6),
            "degree1_share": round(degree1 / max(degree1 + degree2, 1e-12), 4),
            # How much of the anomaly is continents' warmth and how much the
            # chill of sunk slabs.
            "insulation_power": round(sum(power(*self.hot)), 6),
            "slab_power": round(sum(power(*self.cold)), 6),
            "background_power": round(sum(power(*self.background)), 6),
            "temperature_range": round(float(temperature[hottest] - temperature[coldest]), 5),
            "rms": round(float(np.sqrt(np.sum(temperature ** 2 * weights)
                                       / np.sum(weights))), 5),
        }
