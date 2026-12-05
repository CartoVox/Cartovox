"""Who can reach whom: landmasses, the sea between them, and contact.

A world's peoples are divided twice by water.

*Shores* are landmasses joined by sea narrow enough to cross as a matter of
course -- a continent and the islands off its coast. A shore with people on it
grows its own tongues; its islands speak them too.

*Worlds* are shores joined by any sea narrower than :data:`DIVIDE_GAP_KM`.
Open ocean wider than that divides an old world from a new one, and the
``continent_contact`` setting says what that divide means:

``connected``       nothing: sea lanes, trade and wars cross it as reach
                    allows, as they always have;
``distant``         the peoples on either side keep language families of
                    their own and know one another only by long voyages;
``out_of_contact``  as distant, and no sea lane, trade route or relation
                    crosses it: each side is unaware the other exists.

Everything here reads the land mask alone, so the shores and worlds of a
saved world are the ones its build used.

On a two-sided disc (world/disc_faces.py) the Edge divides as an ocean
does, however narrow the sea over it: each face's peoples are a world of
their own (``faces``), and out of contact neither knows the other exists.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Sequence

import numpy as np

#: The choices of ``continent_contact``, in the order the controls list them.
CONTACT_CHOICES = ("connected", "distant", "out_of_contact")
DEFAULT_CONTACT = "connected"

#: Sea narrower than this is crossed as a matter of course: the islands off a
#: continent's coast are settled from it and speak its tongues.
SHORE_LINK_KM = 450.0
#: Open ocean at least this wide divides one world's peoples from another's,
#: when contact is distant or out of contact. Wider than a coaster's run and
#: the widest sea between two zones of reachable continents
#: (tectonics.ZONE_GAP_KM), narrower than an isolation moat.
DIVIDE_GAP_KM = 1200.0
#: Coast cells measured for the gaps; more are sampled evenly down to this.
MAX_COAST_POINTS = 8000


def contact_mode(cfg: Any) -> str:
    value = str(getattr(cfg, "continent_contact", DEFAULT_CONTACT) or DEFAULT_CONTACT)
    return value if value in CONTACT_CHOICES else DEFAULT_CONTACT


def label_landmasses(land: np.ndarray, wrap: bool = True, *, wrap_rows: bool = False) -> np.ndarray:
    """Four-connected landmasses, wrapping in longitude; -1 for water.
    ``wrap`` False keeps the east and west edges apart (a flat world's
    sheet that is not a torus)."""
    import cv2
    land = np.asarray(land, dtype=bool)
    count, labels = cv2.connectedComponents(land.astype(np.uint8), connectivity=4)
    labels = labels.astype(np.int32) - 1          # background 0 -> -1
    if count <= 1:
        return labels
    parent = np.arange(count - 1)

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def join_edges(first, last):
        for a, b in zip(first, last):
            if a >= 0 and b >= 0:
                ra, rb = find(int(a)), find(int(b))
                if ra != rb:
                    parent[max(ra, rb)] = min(ra, rb)
    if wrap:
        join_edges(labels[:, 0], labels[:, -1])
    if wrap_rows:
        join_edges(labels[0], labels[-1])
    roots = np.array([find(i) for i in range(count - 1)])
    _unique, dense = np.unique(roots, return_inverse=True)
    return np.where(labels >= 0, dense[np.clip(labels, 0, None)], -1).astype(np.int32)


def groups_of(n: int, pairs: Iterable) -> np.ndarray:
    """Connected groups of ``n`` items joined by ``pairs``, numbered 0.. in
    order of their first item."""
    parent = list(range(n))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for a, b in pairs:
        ra, rb = find(int(a)), find(int(b))
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)
    roots = np.array([find(i) for i in range(n)], dtype=np.int64)
    return np.unique(roots, return_inverse=True)[1].astype(np.int32)


class Landmasses:
    """The landmasses of one land mask and the open sea between each pair."""

    def __init__(self, grid: Any, land: np.ndarray):
        land = np.asarray(land, dtype=bool)
        plane = bool(getattr(grid, "plane", False))
        self.labels = label_landmasses(land, wrap=not plane or bool(grid.wraps),
                                       wrap_rows=bool(plane and getattr(grid, "wraps_y", grid.wraps)))
        self.count = int(self.labels.max()) + 1 if self.labels.size else 0
        if self.count:
            area = np.broadcast_to(grid.cell_area_km2, land.shape)
            self.area_km2 = np.bincount(self.labels[land], weights=area[land],
                                        minlength=self.count)
        else:
            self.area_km2 = np.zeros(0)
        self.gap_km = self._gaps(grid, land)

    @staticmethod
    def _coast(land: np.ndarray) -> np.ndarray:
        inner = land.copy()
        inner &= np.roll(land, 1, axis=1) & np.roll(land, -1, axis=1)
        inner[1:] &= land[:-1]
        inner[:-1] &= land[1:]
        return land & ~inner

    def _gaps(self, grid: Any, land: np.ndarray) -> np.ndarray:
        """Shortest great-circle distance, km, between each pair's coasts.

        Measured between coast cells, sampled evenly down to
        :data:`MAX_COAST_POINTS` with every landmass keeping one at least,
        so a gap is good to about a cell at Sketch and a few at Full.
        """
        n = self.count
        if n == 0:
            return np.zeros((0, 0), dtype=np.float32)
        rows, cols = np.nonzero(self._coast(land))
        comp = self.labels[rows, cols]
        if len(rows) > MAX_COAST_POINTS:
            keep = np.arange(0, len(rows), int(np.ceil(len(rows) / MAX_COAST_POINTS)))
            _seen, first = np.unique(comp, return_index=True)
            keep = np.union1d(keep, first)
            rows, cols, comp = rows[keep], cols[keep], comp[keep]
        order = np.argsort(comp, kind="stable")
        rows, cols, comp = rows[order], cols[order], comp[order]
        if getattr(grid, "plane", False):
            return self._plane_gaps(grid, rows, cols, comp)
        points = np.asarray(grid.xyz[rows, cols], dtype=np.float32)
        present, starts = np.unique(comp, return_index=True)
        best = np.full((len(present), len(present)), -1.0, dtype=np.float32)
        chunk = 1024
        for lo in range(0, len(points), chunk):
            # The nearest point of every landmass to each point here, then
            # the nearest over each landmass's points in the chunk.
            block = np.maximum.reduceat(points[lo:lo + chunk] @ points.T, starts, axis=1)
            ids, local = np.unique(comp[lo:lo + chunk], return_index=True)
            rows_best = np.maximum.reduceat(block, local, axis=0)
            where = np.searchsorted(present, ids)
            best[where] = np.maximum(best[where], rows_best)
        gap = np.full((n, n), np.inf, dtype=np.float32)
        gap[np.ix_(present, present)] = (float(grid.radius_km)
                                         * np.arccos(np.clip(best, -1.0, 1.0)))
        np.fill_diagonal(gap, 0.0)
        return np.minimum(gap, gap.T)

    def _plane_gaps(self, grid: Any, rows, cols, comp) -> np.ndarray:
        """:meth:`_gaps` on a flat world's plane: the straight km between
        coast cells, the nearest way round a torus."""
        n = self.count
        x = grid.x_km[cols]
        y = grid.y_km[rows]
        present, starts = np.unique(comp, return_index=True)
        best = np.full((len(present), len(present)), np.inf)
        chunk = 1024
        for lo in range(0, len(x), chunk):
            km = grid.distance_km(x[lo:lo + chunk, None], y[lo:lo + chunk, None],
                                  x[None, :], y[None, :])
            block = np.minimum.reduceat(km, starts, axis=1)
            ids, local = np.unique(comp[lo:lo + chunk], return_index=True)
            rows_best = np.minimum.reduceat(block, local, axis=0)
            where = np.searchsorted(present, ids)
            best[where] = np.minimum(best[where], rows_best)
        gap = np.full((n, n), np.inf, dtype=np.float32)
        gap[np.ix_(present, present)] = best.astype(np.float32)
        np.fill_diagonal(gap, 0.0)
        return np.minimum(gap, gap.T)

    def at(self, row: int, col: int) -> int:
        return int(self.labels[int(row), int(col)])

    def joined(self, gap_km: float) -> np.ndarray:
        """Each landmass's group when sea narrower than ``gap_km`` is crossed."""
        if self.count == 0:
            return np.zeros(0, dtype=np.int32)
        a, b = np.nonzero(np.triu(self.gap_km < gap_km, k=1))
        return groups_of(self.count, zip(a.tolist(), b.tolist()))


def landmass_near(masses: Landmasses, row: int, col: int, radius: int = 3) -> int:
    """The landmass at a cell, or the nearest one within ``radius`` cells."""
    own = masses.at(row, col)
    if own >= 0:
        return own
    h, w = masses.labels.shape
    for r in range(1, radius + 1):
        rows = np.clip(np.arange(row - r, row + r + 1), 0, h - 1)
        cols = np.arange(col - r, col + r + 1) % w
        window = masses.labels[np.ix_(rows, cols)]
        hit = window[window >= 0]
        if hit.size:
            return int(np.bincount(hit).argmax())
    return -1


class Contact:
    """The shores and worlds of one build, and what the author allows.

    ``places`` are the settled points (rows and cols) whose landmasses count
    as inhabited; a divide only matters where people live on both sides.
    """

    def __init__(self, grid: Any, land: np.ndarray, mode: str = DEFAULT_CONTACT,
                 places: Sequence[Dict[str, Any]] = (), back: Optional[np.ndarray] = None):
        self.mode = mode if mode in CONTACT_CHOICES else DEFAULT_CONTACT
        self.masses = Landmasses(grid, land)
        self.shore_of_mass = self.masses.joined(SHORE_LINK_KM)
        world_of_mass = self.masses.joined(DIVIDE_GAP_KM)
        #: ``back`` marks a two-sided disc's back (its cells south of the
        #: equator): the Edge divides its peoples from the front's, so the
        #: two faces are never one world.
        self.faces = back is not None
        if self.faces and self.masses.count:
            land_cells = self.masses.labels >= 0
            on_back = np.bincount(self.masses.labels[land_cells],
                                  weights=np.asarray(back, dtype=float)[land_cells],
                                  minlength=self.masses.count)
            cells = np.bincount(self.masses.labels[land_cells], minlength=self.masses.count)
            face = (on_back * 2 > cells).astype(np.int64)
            world_of_mass = world_of_mass.astype(np.int64) * 2 + face
        settled = set()
        for place in places:
            mass = landmass_near(self.masses, place["row"], place["col"])
            if mass >= 0:
                settled.add(int(world_of_mass[mass]))
        # Number the inhabited worlds by their land, largest first; an empty
        # world (an uninhabited island far out) belongs to no one.
        area = np.bincount(world_of_mass, weights=self.masses.area_km2,
                           minlength=int(world_of_mass.max()) + 1 if world_of_mass.size else 0)
        ranked = sorted(settled, key=lambda key: -area[key])
        index = {key: i for i, key in enumerate(ranked)}
        self.world_of_mass = np.array([index.get(int(key), -1) for key in world_of_mass],
                                      dtype=np.int32)
        self.world_area_km2 = [float(area[key]) for key in ranked]
        self.worlds = len(ranked)
        self.shore_area_km2 = np.bincount(
            self.shore_of_mass, weights=self.masses.area_km2,
            minlength=int(self.shore_of_mass.max()) + 1 if self.shore_of_mass.size else 0)

    # -- reading -------------------------------------------------------------

    @property
    def divided(self) -> bool:
        """Whether the author's choice separates anyone on this world."""
        return self.mode != "connected" and self.worlds > 1

    def mass_at(self, row: int, col: int) -> int:
        return landmass_near(self.masses, row, col)

    def shore_at(self, row: int, col: int) -> int:
        mass = self.mass_at(row, col)
        return int(self.shore_of_mass[mass]) if mass >= 0 else -1

    def world_at(self, row: int, col: int) -> int:
        mass = self.mass_at(row, col)
        return int(self.world_of_mass[mass]) if mass >= 0 else -1

    def apart(self, a: Dict[str, Any], b: Dict[str, Any]) -> bool:
        """Whether two places are on opposite sides of a divide the author keeps."""
        if not self.divided:
            return False
        wa, wb = self.world_at(a["row"], a["col"]), self.world_at(b["row"], b["col"])
        return wa >= 0 and wb >= 0 and wa != wb

    def unreachable(self, a: Dict[str, Any], b: Dict[str, Any]) -> bool:
        """Whether no route may join the two places (out of contact only)."""
        return self.mode == "out_of_contact" and self.apart(a, b)

    def narrowest_divide_km(self) -> Optional[float]:
        """The narrowest ocean between two inhabited worlds, or None."""
        if self.worlds < 2:
            return None
        gaps = self.masses.gap_km
        best = np.inf
        for a in range(self.masses.count):
            wa = self.world_of_mass[a]
            if wa < 0:
                continue
            others = (self.world_of_mass >= 0) & (self.world_of_mass != wa)
            if others.any():
                best = min(best, float(gaps[a][others].min()))
        return None if not np.isfinite(best) else round(best, 1)

    def summary(self) -> Dict[str, Any]:
        return {
            "mode": self.mode,
            "divide_gap_km": DIVIDE_GAP_KM,
            "shore_link_km": SHORE_LINK_KM,
            "worlds": self.worlds,
            "divided": self.divided,
            "world_area_km2": [round(value) for value in self.world_area_km2],
            "narrowest_divide_km": self.narrowest_divide_km(),
        }


def build_contact(grid: Any, land: np.ndarray, cfg: Any, civ: Any) -> Contact:
    """The contact map of one build, from its land and its settled places.
    A two-sided disc's faces are divided at the Edge (world/disc_faces.py)."""
    places: List[Dict[str, Any]] = []
    for attribute in ("cradles", "secondary", "towns"):
        places.extend(place for place in (getattr(civ, attribute, None) or [])
                      if place.get("row") is not None and place.get("col") is not None)
    from .disc_shape import two_sided
    back = None
    if two_sided(cfg) and getattr(grid, "lat2d", None) is not None:
        back = np.broadcast_to(np.asarray(grid.lat2d) < 0.0, np.shape(land))
    return Contact(grid, land, contact_mode(cfg), places, back=back)


def largest_two_gap_km(grid: Any, land: np.ndarray) -> Optional[float]:
    """Open sea between the two largest landmasses, km (a measurement aid)."""
    masses = Landmasses(grid, land)
    if masses.count < 2:
        return None
    first, second = np.argsort(-masses.area_km2)[:2]
    return float(masses.gap_km[first, second])
