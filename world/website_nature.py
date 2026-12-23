"""The world website's pages of rivers, seas, ranges, lakes, deserts and
continents: what each is, and the places it passes.

A page's links are measured on the world's own cells, not guessed from two
points: a river along its whole course (world/river_courses.py), a sea over
the water its coast encloses (worldbook.measure_water_bodies), a range, a
desert or a lake over the ground it covers, each found again as the world's
summary was measured (world/handbook.py) and numbered as its names are.

What a campaign's players read is drawn from the ground the party has seen
and nothing else. With the campaign's fog on, every feature is first cut to
its seen cells: one with none left has no page and is named nowhere; its
links, its pin and the places it is linked from come from what is left; and
its measures (a length, an area) are told only when all of it has been seen,
since they would say how far the unseen part goes. Without fog the world's
natural features are public geography, as in the player vault
(world/player_vault.py ``PUBLIC_KINDS``). Realms and natural regions are not
on the players' site, so no page of theirs names one.
"""

from __future__ import annotations

import math
import os
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

import numpy as np

from .manifest import read_json
from .ui_text import Text, say

#: The kinds with pages of their own here, in the order the site lists them.
KINDS = ("rivers", "lakes", "waters", "oceans", "ranges", "deserts", "continents")
#: What a page links to, by kind, and the heading each list has.
LINKED = {"rivers": Text("Rivers"), "lakes": Text("Lakes"), "waters": Text("Seas"), "oceans": Text("Oceans"),
          "ranges": Text("Mountains"), "deserts": Text("Deserts"), "continents": Text("Continents"),
          "realms": Text("Realms"), "lands": Text("Natural regions"), "cities": Text("Settlements")}
#: The heading over a page's lists.
TITLES = {"rivers": Text("Along its course"), "lakes": Text("On its shores"), "waters": Text("On its shores"),
          "oceans": Text("On its shores"), "ranges": Text("In and around it"), "deserts": Text("In and around it"),
          "continents": Text("On its ground")}
TITLE = Text("The land and water around it")
#: Places a list names before it stops.
MAX_LINKS = 30
#: A town this near a feature is linked with it, or three quarters of a cell
#: where the cells are wider: a town is saved within its cell.
NEAR_KM = 30.0
#: A dossier's section on the feature itself: the page's box. Others before
#: it (imported notes, filed lore) are the author's.
OWN_SECTIONS = ("river", "lake", "sea", "range", "desert", "landmass")
#: The sections told on the author's page after it.
TOLD_SECTIONS = ("climate", "water", "ground")
#: Statuses of facts that are the author's prompts and ideas, not the world's.
AUTHORS_ONLY = ("prompt", "suggestion")
#: Facts of a dossier the page tells better: its links are measured on the
#: ground, these on a circle round one point.
LISTED_FACTS = ("Natural regions", "Realms", "Harbours on it")
#: What a wholly seen feature's own page may say to players: measures, which
#: name nothing. By the fact's English label.
PLAYER_FACTS = {"Length", "Basin", "Flow at the mouth", "Area", "Greatest extent", "Summit", "Typical height",
                "Origin", "Highest point", "Mean climate", "Rain", "Depth", "Farthest from land"}


class Nature:
    """The natural features of a world and their cells, for a site.

    ``features[id]`` is ``{"kind", "name", "cells", "whole"}``: the cells in
    the order of the course for a river, source first; ``whole`` is False
    when the fog hides some of them.
    """

    def __init__(self, world_dir: str, fog: Optional[Mapping[str, Any]] = None, radius_km: float = 6371.0,
                 home: Any = None):
        from .grid_for import is_flat
        from .region_maps import world_grid
        self.dir, self.home = world_dir, home
        self.summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
        self.names = self.summary.get("names") or {}
        self.features: Dict[str, Dict[str, Any]] = {}
        self.layers: Dict[str, np.ndarray] = {}
        self.seen: Optional[np.ndarray] = None
        self.flat = is_flat(world_dir)
        try:
            self.grid = world_grid(world_dir)
            with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as saved:
                self.layers = {key: np.asarray(saved[key]) for key in (
                    "land", "elevation", "biome_id", "lake_id", "landmass_id", "realm", "physiographic_region",
                    *(("lake", "is_river", "channel_receiver", "drainage_km2") if self.flat else ()))
                    if key in saved.files}
            self.land = self.layers["land"].astype(bool)
            if self.land.shape != (self.grid.h, self.grid.w):
                raise ValueError("the saved fields are of another grid")
        except (OSError, KeyError, ValueError):
            # Nothing was saved to measure: the pages stand without links.
            self.grid = None
            return
        self.lat = np.asarray(self.grid.lat2d_deg, dtype=np.float64)
        self.lon = np.asarray(self.grid.lon2d_deg, dtype=np.float64)
        self.cell_km = (float(self.grid.cell_km) if self.flat else
                        math.pi * float(self.grid.radius_km) / self.grid.h)
        self._measure()
        if fog and fog.get("enabled"):
            from . import campaign_fog
            self.seen = campaign_fog.raster_visibility(
                fog, self.grid.w, self.grid.h, radius_km, longitudes=self.lon[0], latitudes=self.lat[:, 0]).reshape(-1)
            self._keep(self.seen, partly=True)
        if home is not None:
            # A region world's site is of its region: what lies outside it is
            # not on its map.
            self._keep(np.array([home.holds(lon, lat) for lon, lat in
                                 zip(self.lon.reshape(-1), self.lat.reshape(-1))], dtype=bool))

    def _keep(self, mask: np.ndarray, partly: bool = False) -> None:
        for key, row in list(self.features.items()):
            cells = row["cells"][mask[row["cells"]]]
            if not cells.size:
                del self.features[key]
                continue
            if partly:
                row["whole"] = cells.size == row["cells"].size
            row["cells"] = cells

    # -- what lies where --------------------------------------------------
    def _add(self, kind: str, code: str, name: Any, cells: Any, **more: Any) -> None:
        cells = np.asarray(cells, dtype=np.int64).reshape(-1)
        if name and cells.size:
            self.features[f"{kind}:{code}"] = {"kind": kind, "name": str(name), "cells": cells, "whole": True, **more}

    def _measure(self) -> None:
        for part in (self._rivers, self._heights, self._deserts, self._lakes, self._seas, self._continents):
            try:
                part()
            except (ImportError, OSError, KeyError, IndexError, TypeError, ValueError):
                continue  # an older save lacks this layer: its pages have no links

    def _rivers(self) -> None:
        from .hydrology_export import saved_named_rivers
        from .river_courses import course_stretches, drawn_mouth, numbered_courses
        names = self.names.get("rivers") or {}
        if self.flat:
            return self._flat_rivers(names)
        hydro = saved_named_rivers(self.dir, self.land) if names else None
        if hydro is None:
            return
        for number, course in numbered_courses(hydro, (self.names.get("feature_order") or {}).get("rivers")):
            name = names.get(f"R{number}")
            if not name:
                continue
            paths = [np.asarray(path, dtype=np.int64).reshape(-1) for path in course_stretches(hydro, course)]
            self._add("rivers", f"R{number}", name, np.concatenate(paths[::-1]),
                      mouth=int(drawn_mouth(hydro, course)[0]), end=int(paths[0][-1]), length_km=course.get("length_km"),
                      basin_km2=course.get("drainage_km2"))

    def _flat_rivers(self, names: Mapping[str, Any]) -> None:
        """A flat world saves its channels, not its courses: each named river
        is followed up from its mouth by its largest water, as it was
        measured (world/flat_peoples.py ``measure``)."""
        river, down, drains = (self.layers[key].reshape(-1) for key in ("is_river", "channel_receiver", "drainage_km2"))
        river = river.astype(bool)
        cells = np.flatnonzero(river & (down >= 0))
        cells = cells[river[down[cells]]]
        above: Dict[int, List[int]] = {}
        for cell in cells:
            above.setdefault(int(down[cell]), []).append(int(cell))
        for row in self.summary.get("rivers") or []:
            mouth = self._cell(row["mouth"]["lat"], row["mouth"]["lon"])
            if not river[mouth]:
                continue
            trunk = [mouth]
            while trunk[-1] in above and len(trunk) < river.size:
                trunk.append(max(above[trunk[-1]], key=lambda cell: drains[cell]))
            self._add("rivers", f"R{row['rank']}", names.get(f"R{row['rank']}"), trunk[::-1], mouth=mouth,
                      end=int(down[mouth]) if down[mouth] >= 0 else mouth, length_km=row.get("length_km"),
                      basin_km2=row.get("basin_km2"))

    def _cell(self, lat: float, lon: float) -> int:
        row = min(self.grid.h - 1, max(0, int((90.0 - float(lat)) / 180.0 * self.grid.h)))
        return row * self.grid.w + int((float(lon) + 180.0) / 360.0 * self.grid.w) % self.grid.w

    def _numbered(self, kind: str, mask: np.ndarray, least_km2: float, limit: int, rows: Sequence[Any]) -> None:
        """The bodies of ``mask`` under the numbers they are named by. One
        whose size is not the summary's is another body than the named one."""
        from .analysis import label_components, numbered
        letter = {"ranges": "M", "deserts": "D"}[kind]
        _labels, bodies = label_components(self.grid, mask, min_area_km2=least_km2)
        for number, body in numbered(bodies, (self.names.get("feature_order") or {}).get(kind), limit):
            row = rows[number - 1] if number <= len(rows) else None
            area = float((row or {}).get("area_km2") or 0.0)
            if row is not None and abs(area - float(body["area_km2"])) <= 0.05 * area:
                self._add(kind, f"{letter}{number}", (self.names.get(kind) or {}).get(f"{letter}{number}"),
                          self._flat(body["cells"]))

    def _flat(self, cells: Any) -> np.ndarray:
        cells = np.asarray(cells, dtype=np.int64)
        return cells[:, 0] * self.grid.w + cells[:, 1]

    def _heights(self) -> None:
        self._numbered("ranges", self.land & (self.layers["elevation"] > 1800.0), 25000.0, 16,
                       self.summary.get("mountain_ranges") or [])

    def _deserts(self) -> None:
        from .biomes import BIOME_INDEX
        dry = [BIOME_INDEX[key] for key in ("hot_desert", "cold_desert", "polar_desert",
                                            *(() if self.flat else ("sand_dunes",)))]
        self._numbered("deserts", self.land & np.isin(self.layers["biome_id"], dry), 60000.0, 12,
                       self.summary.get("deserts") or [])

    def _lakes(self) -> None:
        if self.flat:
            from .sea_basins import water_components
            lakes = water_components(self.grid, self.layers["lake"].astype(bool))[0].reshape(-1)
        else:
            lakes = self.layers["lake_id"].reshape(-1)
        for index, site in enumerate(self.names.get("lake_sites") or [], 1):
            if not isinstance(site, Mapping):
                continue
            own = int(lakes[int(site["row"]) * self.grid.w + int(site["col"])])
            if own > 0 or (own == 0 and (lakes < 0).any()):
                self._add("lakes", f"K{index}", site.get("name"), np.flatnonzero(lakes == own))

    def _seas(self) -> None:
        from worldbook import measure_water_bodies
        sites = self.names.get("water_sites") or []
        measured = {(row["row"], row["col"]): self._flat(row["cells"])
                    for row in measure_water_bodies(self.grid, self.land, with_cells=True)}
        rest = ~self.land.reshape(-1)
        for index, site in enumerate(sites, 1):
            cells = measured.get((site.get("row"), site.get("col"))) if isinstance(site, Mapping) else None
            if cells is not None:
                rest[cells] = False
                self._add("waters", f"W{index}", site.get("name"), cells)
        # The open water belongs to the ocean whose name lies nearest.
        named = [(index, site) for index, site in enumerate(self.names.get("ocean_sites") or [], 1)
                 if isinstance(site, Mapping) and site.get("name")]
        open_water = np.flatnonzero(rest)
        if named and open_water.size:
            nearest = np.argmin(np.stack([
                self._away(open_water, *self._centre(int(site["row"]) * self.grid.w + int(site["col"])))
                for _index, site in named]), axis=0)
            for order, (index, site) in enumerate(named):
                self._add("oceans", f"O{index}", site["name"], open_water[nearest == order])

    def _continents(self) -> None:
        masses = self.layers["landmass_id"]
        for index, row in enumerate(self.summary.get("landmasses") or [], 1):
            name = (self.names.get("continents") or {}).get(f"L{index}")
            if name and isinstance(row, Mapping):
                self._add("continents", f"L{index}", name, np.flatnonzero(masses.reshape(-1) == int(row.get("id", row.get("label")))))

    def _centre(self, cell: int) -> Tuple[float, float]:
        return float(self.lat.reshape(-1)[cell]), float(self.lon.reshape(-1)[cell])

    def _away(self, cells: np.ndarray, lat: float, lon: float) -> np.ndarray:
        """Kilometres from a place to each cell's centre: over the globe, or
        straight across a flat world's sheet and round where it joins."""
        if self.flat:
            rows, cols = np.divmod(cells, self.grid.w)
            across = cols - ((lon + 180.0) / 360.0 * self.grid.w - 0.5)
            down = rows - ((90.0 - lat) / 180.0 * self.grid.h - 0.5)
            if getattr(self.grid, "wraps", False):
                across -= np.round(across / self.grid.w) * self.grid.w
            if getattr(self.grid, "wraps_y", False):
                down -= np.round(down / self.grid.h) * self.grid.h
            return np.hypot(across, down) * self.cell_km
        lat1, lon1 = math.radians(lat), math.radians(lon)
        lat2, lon2 = np.radians(self.lat.reshape(-1)[cells]), np.radians(self.lon.reshape(-1)[cells])
        half = (np.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2)
        return 2 * float(self.grid.radius_km) * np.arcsin(np.sqrt(np.clip(half, 0.0, 1.0)))

    # -- where a page's pin stands ----------------------------------------
    def pin(self, key: str) -> Tuple[Optional[float], Optional[float]]:
        """A seen place of the feature: a river's lowest seen cell, else the
        seen cell nearest the middle of what is seen."""
        row = self.features.get(key)
        if row is None:
            return None, None
        cells = row["cells"]
        if row["kind"] == "rivers":
            cell = int(cells[-1])
        else:
            some = cells[np.linspace(0, cells.size - 1, min(48, cells.size)).astype(np.int64)]
            cell = int(cells[int(np.argmin(sum(self._away(cells, *self._centre(one)) for one in some)))])
        lat, lon = self._centre(cell)
        return round(lat, 3), round(lon, 3)

    # -- links --------------------------------------------------------------
    def links(self, towns: Iterable[Mapping[str, Any]], *, peoples: bool) -> Dict[str, Dict[str, List[str]]]:
        """``{id: {kind: [ids]}}``, both ways, among the features here, the
        ``towns`` (``id``, ``lat``, ``lon``) and, for ``peoples``, the realms
        and natural regions. A river's are in the order it passes them."""
        out: Dict[str, Dict[str, List[Tuple[Any, str]]]] = {}
        if self.grid is None:
            return {}

        def tie(a: str, b: str, rank_a: Any, rank_b: Any) -> None:
            for one, other, rank in ((a, b, rank_a), (b, a, rank_b)):
                rows = out.setdefault(one, {}).setdefault(other.split(":", 1)[0], [])
                if all(known != other for _rank, known in rows):
                    rows.append((rank, other))

        from .surface_topology import neighbours
        around = neighbours(self.grid)
        owner = {kind: np.full(self.land.size, -1, dtype=np.int64) for kind in KINDS}
        ids: List[str] = []
        for key, row in self.features.items():
            owner[row["kind"]][row["cells"]] = len(ids)
            ids.append(key)

        def crossed(cells: np.ndarray, kind: str) -> List[Tuple[int, int, str]]:
            """(first step, cells, id) of the features of ``kind`` on ``cells``."""
            found = owner[kind][cells]
            keys, first, count = np.unique(found, return_index=True, return_counts=True)
            return [(int(step), int(many), ids[int(which)]) for which, step, many in zip(keys, first, count) if which >= 0]

        for key, row in self.features.items():
            kind, cells = row["kind"], row["cells"]
            if kind == "rivers":
                for other in ("ranges", "deserts", "continents", "lakes"):
                    for step, many, found in crossed(cells, other):
                        tie(key, found, step, -many)
                # A course ends on the sea cell it runs into, or on the shore
                # of its lake; running along a coast is no mouth.
                if self.seen is None or self.seen[row["mouth"]]:
                    for beside in ([row["end"]], around[:, row["mouth"]]):
                        beside = np.asarray(beside)
                        ends = [found for other in ("waters", "oceans", "lakes")
                                for _step, _many, found in crossed(beside, other)]
                        if ends:
                            tie(key, ends[0], cells.size, -(row.get("basin_km2") or 0.0))
                            break
            elif kind in ("ranges", "deserts", "lakes"):
                for _step, many, found in crossed(cells, "continents"):
                    tie(key, found, -many, -many)
                if kind == "ranges":
                    for _step, many, found in crossed(cells, "deserts"):
                        tie(key, found, -many, -many)
            elif kind in ("waters", "oceans"):
                shore = np.unique(around[:, cells])
                for _step, many, found in crossed(shore, "continents"):
                    tie(key, found, -many, -many)
                if kind == "waters":
                    for other in ("oceans", "waters"):
                        for _step, many, found in crossed(shore, other):
                            if found != key:
                                tie(key, found, -many, -many)
        self._link_towns(towns, tie)
        if peoples:
            self._link_ground(tie, around)
        return {key: {kind: [found for _rank, found in sorted(rows, key=lambda one: one[0])]
                      for kind, rows in groups.items()} for key, groups in out.items()}

    def _link_towns(self, towns: Iterable[Mapping[str, Any]], tie) -> None:
        rows = [row for row in towns if row.get("lat") is not None and row.get("lon") is not None]
        if not rows:
            return
        reach = {"rivers": 0.75, "ranges": 0.75, "deserts": 0.75, "lakes": 1.0, "waters": 1.0, "oceans": 1.0,
                 "continents": 0.75}
        for key, feature in self.features.items():
            limit = max(NEAR_KM, reach[feature["kind"]] * self.cell_km)
            for row in rows:
                reached = self._away(feature["cells"], float(row["lat"]), float(row["lon"]))
                best = int(np.argmin(reached))
                away = round(float(reached[best]), 1)
                if away <= limit:
                    tie(key, row["id"], best if feature["kind"] == "rivers" else away, away)

    def _link_ground(self, tie, around: np.ndarray) -> None:
        """The realms and natural regions on a feature's ground, or on the
        shore of its water."""
        regions = (read_json(os.path.join(self.dir, "physiography.json"), {}) or {}).get("regions") or []
        layers = [(self.layers.get("realm"), lambda value: f"realms:C{value + 1}"),
                  (self.layers.get("physiographic_region"),
                   lambda value: f"lands:{regions[value]['id']}" if value < len(regions) else "")]
        for layer, named in layers:
            if layer is None:
                continue
            flat = layer.reshape(-1)
            for key, row in self.features.items():
                cells = row["cells"]
                if row["kind"] in ("waters", "oceans", "lakes"):
                    cells = np.unique(around[:, cells])
                keys, first, count = np.unique(flat[cells], return_index=True, return_counts=True)
                for value, step, many in zip(keys, first, count):
                    found = named(int(value)) if value >= 0 else ""
                    if found:
                        tie(key, found, int(step) if row["kind"] == "rivers" else -int(many), -int(many))


def _label(fact: Mapping[str, Any]) -> str:
    label = fact.get("label")
    return label.key if isinstance(label, Text) else str(label or "")


def _said(value: Any, language: str) -> str:
    return say(value, language) if language != "en" else str(value)


def _fact_value(fact: Mapping[str, Any], field: str, language: str) -> str:
    """A dossier's label or value in the site's language: the dossier keeps
    the message it was written from beside its English."""
    from .ui_text import revive
    return _said(revive((fact.get("i18n") or {}).get(field), fact.get(field)), language)


def unknown_names(world_dir: str, nature: Nature, known: Set[str]) -> List[str]:
    """Every name of the world the players' site does not tell."""
    from .gazetteer import build_gazetteer_index
    names = {str(row.get("name") or "") for row in build_gazetteer_index(world_dir, write_cache=False)["entries"]}
    for bucket in nature.names.values():
        if isinstance(bucket, Mapping):
            names.update(str(value) for value in bucket.values() if isinstance(value, str))
    return sorted(name for name in names - known if len(name) >= 3)


def entries(world_dir: str, nature: Nature, have: Set[str], *, players: bool) -> List[Dict[str, Any]]:
    """The features that have a page, as index rows: ``id``, ``kind``,
    ``kind_label``, ``name``, ``subtitle``, ``lat``, ``lon``. Those in
    ``have`` the site lists already."""
    from .gazetteer import build_gazetteer_index
    index = {row["id"]: row for row in build_gazetteer_index(world_dir, write_cache=False)["entries"]
             if row.get("kind") in KINDS}
    rows = []
    for key, feature in nature.features.items():
        if key in have:
            continue
        known = index.get(key) or {}
        lat, lon = known.get("lat"), known.get("lon")
        if players or lat is None or nature.home is not None:
            lat, lon = nature.pin(key)
        measures = "" if players and not feature["whole"] else str(known.get("subtitle") or _measures(feature))
        rows.append({"id": key, "kind": feature["kind"], "name": feature["name"],
                     "kind_label": str(known.get("kind_label") or _KIND_LABELS[feature["kind"]]),
                     "subtitle": measures, "lat": lat, "lon": lon})
    return sorted(rows, key=lambda row: KINDS.index(row["kind"]))


_KIND_LABELS = {"rivers": "River", "lakes": "Lake", "waters": "Sea or bay", "oceans": "Ocean",
                "ranges": "Mountain range", "deserts": "Desert", "continents": "Continent"}


def _measures(feature: Mapping[str, Any]) -> str:
    from .gazetteer import _km, _km2
    if feature["kind"] != "rivers":
        return ""
    return " · ".join([str(_km(feature.get("length_km"))), f"basin {_km2(feature.get('basin_km2'))}"])


def told(world_dir: str, nature: Nature, ids: Sequence[str], links: Mapping[str, Mapping[str, Sequence[str]]], *,
         players: bool, unknown: Sequence[str] = (), language: str = "en") -> Dict[str, Dict[str, Any]]:
    """What each page says: ``facts`` for its box, ``said`` (how the name is
    said and what it means) and ``sections`` of more facts."""
    from .gazetteer import build_gazetteer_entry, bulk_world
    out: Dict[str, Dict[str, Any]] = {}

    def safe(text: str) -> bool:
        return not any(name in text for name in unknown)

    with bulk_world(world_dir) as world:
        for key in ids:
            feature = nature.features.get(key) or {}
            partly = players and not feature.get("whole")
            facts: List[Dict[str, str]] = []
            sections: List[Dict[str, Any]] = []
            said = ""
            try:
                dossier = build_gazetteer_entry(world_dir, key, world=world)
            except (KeyError, OSError, ValueError):
                dossier = {}
                if feature.get("kind") == "rivers" and not partly:
                    from .gazetteer import _km, _km2
                    facts = [{"label": _said(label, language), "value": _said(value, language)} for label, value in (
                        (Text("Length"), _km(feature.get("length_km"))),
                        (Text("Basin"), _km2(feature.get("basin_km2"))))]
            # The dossier names the sea its delta fans into by the nearest name,
            # which can be another water than the one the river runs into.
            reached = {other for kind in ("waters", "oceans") for other in (links.get(key) or {}).get(kind, ())}
            passed_over = set(LISTED_FACTS) | ({"Delta"} if any(
                row.get("kind") in ("waters", "oceans") and row.get("id") not in reached
                for row in dossier.get("related") or []) else set())
            spoken = dossier.get("pronunciation") or {}
            if spoken.get("say"):
                said = str(spoken["say"]) + (f" — “{spoken['gloss']}”" if spoken.get("gloss") else "")
                said = said if safe(said) else ""
            for section in dossier.get("sections") or []:
                own = section.get("id") in OWN_SECTIONS
                if not own and (players or section.get("id") not in TOLD_SECTIONS):
                    continue
                rows = [{"label": _fact_value(fact, "label", language), "value": _fact_value(fact, "value", language)}
                        for fact in section.get("facts") or []
                        if fact.get("value") not in (None, "") and fact.get("status") not in AUTHORS_ONLY
                        and _label(fact) not in passed_over
                        and not (players and (partly or _label(fact) not in PLAYER_FACTS
                                              or not safe(f"{fact.get('label')} {fact.get('value')}")))]
                if own:
                    facts = rows
                elif rows:
                    sections.append({"title": _fact_value(section, "title", language), "facts": rows})
            out[key] = {"facts": facts, "said": said, "sections": sections,
                        "caveats": [] if players or not sections else
                        [_said(note, language) for note in dossier.get("caveats") or []][:2]}
            if partly:
                out[key]["facts"] = [{"label": _said(Text("Known"), language), "value": _said(
                    Text("Only part of it has been seen"), language)}]
    return out


