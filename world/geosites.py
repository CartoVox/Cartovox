"""Geosites: volcanoes, caves and coastal landforms as named records.

A tester asked for volcanoes by kind and state (strato, shield, cinder cones,
calderas, geysers, submarine volcanoes, the hotspot tracks), for karst, sinkholes
and caves, and for fjords, atolls, guyots, barrier islands, lagoons, cays and
sounds to be found and named. The simulation already builds most of these into
its fields -- an arc of peaks above a subduction zone, a chain of edifices over a
plume that sink into guyots as the plate carries them away, limestone platforms
in warm wet ground, glacially scoured inlets -- but it never wrote any of them
down as *things*. This module reads them back out of a saved world.

Like the deposits (``world/deposits.py``) it is computed on request from the
saved fields, cached beside the world keyed by the fingerprint of the files it
reads, and never touches generation: a world built before this module existed
gets volcanoes, caves and coastal landforms without a rebuild. The one thing it
cannot recover from old fields is the exact track of each mantle plume; a world
built since the plumes were saved (``mantle_plumes`` in ``world_summary.json``,
written by :func:`plume_records`) draws each chain from its own plume with ages,
and an older world finds its hotspot volcanoes from the relief instead.

Every rule is an interpretation of simulated fields, not a simulation of
eruptions, dissolution or waves; the records say what put them there in plain
words, and the evidence class of the views built from them says so too.

Volcanoes
---------

==============  ==============================================================
kind            where (Earth examples)
==============  ==============================================================
stratovolcano   peaks of the volcanic front 30-400 km inboard of a subduction
                zone or island arc (Fuji, Rainier, Mayon); also called a
                composite volcano. Old arc rock far from any trench keeps
                extinct ones.
caldera         the largest silicic centres: continental arcs on thick crust
                (Toba, Crater Lake) and a plume under a continent (Yellowstone)
shield          the edifices of a hotspot chain on land (Mauna Loa, Piton de la
                Fournaise); without saved plumes, isolated volcanic highs away
                from any arc
fissure         fissure fields where a ridge reaches land (Iceland), along a
                continental rift floor (Afar) and the feeders of flood basalt
cinder          cinder-cone fields on rift shoulders (East Africa, Auvergne)
geyser          geyser fields in the hottest ground near live volcanoes
                (Yellowstone, Iceland, Taupo, El Tatio)
seamount        a submerged volcano; the youngest of a chain may be live (Loihi)
guyot           a flat-topped seamount: planed at sea level, then carried down
==============  ==============================================================

State follows the boundary and the ground. An arc volcano is active where the
plates converge fast over young crust, dormant where they slow, extinct on a
relict arc; a hotspot volcano is active over the plume, dormant within about
three million years of it, extinct beyond; rift vents follow the rift's own
activity and flood-basalt feeders are extinct.

Caves and karst
---------------

Limestone dissolves where rain and permeable carbonate rock meet. The *sinkhole
potential* is carbonate rock x rain x permeability on low, flat ground with a
shallow water table (the cenote plains of Yucatan, Florida); the *cave-forming
potential* is the same rock under relief with a deep unsaturated zone for water
to cut down through (Mammoth Cave, the Dinaric karst, Gunung Mulu). Notable cave
systems are placed where the cave potential is highest, sinkhole fields where
the sinkhole potential is, and lava tubes in young basalt on the flanks of
shield and fissure volcanoes.

Coastal landforms
-----------------

=============  ===============================================================
kind           found from
=============  ===============================================================
fjord          a stretch of coast the outlet glaciers cut, read from the
               saved troughs (``fjord_density``): the inlets drowned whole
               and the fjords narrower than a cell (Sognefjord, Milford
               Sound); on an author's own map, a deep, narrow inlet between
               steep walls on ground the ice scoured
sound          a narrow channel between two separate landmasses, smaller than
               the straits the world already names (Puget Sound, the Solent)
lagoon         a lagoon the drift closed off behind barrier islands it
               built, with its inlets (``coastal_deposit_kind``; Venice,
               Aveiro); without saved deposits, shallow water almost
               enclosed by low land
barrier        a run of coast whose barrier islands are narrower than a cell
               (``barrier_density``; the Outer Banks, Padre Island, the
               Frisian islands); without saved deposits, a low sandy coast
               on a shallow shelf with modest tides
cay            a shallow reef bank where sand cays stand (``cay_density``;
               the Florida Keys, the Exumas); without saved deposits, a
               cluster of tiny, low islands on warm shallow banks
atoll          a sunken hotspot volcano the reef made an atoll
               (``reef_kind`` 4; Bikini, the Maldives); without saved
               reefs, a summit just under warm water
spit           a ridge of sand the drift built past a bend in the coast, or
               a corner it runs off (``spit_density``; Spurn Head, the
               Curonian Spit)
barrier_reef   a reef field along a shelf's edge (``reef_kind`` 2; the Great
               Barrier Reef, the Belize reef)
fringing_reef  a stretch of coast where the fringing reef thrives
               (``reef_kind`` 1; the Red Sea coasts)
ria            a river valley the sea's rise since the last ice age drowned
               (``coastal_form_m``; Chesapeake Bay, the rias of Galicia)
estuary        a drowned river mouth a big tide keeps open as a funnel (the
               Severn, the Firth of Forth)
headland       a cape the waves worked and could not cut (``coastal_wear_m``;
               Land's End, Cape Wrath)
sea_cliffs     a run of shore the swell raised into cliffs (the Cliffs of
               Moher, the White Cliffs of Dover)
isthmus        a neck of land that alone joins two large landmasses (Panama,
               Corinth)
island_arc     a chain of islands beside an ocean-ocean subduction boundary
               (the Aleutians, the Lesser Antilles)
=============  ===============================================================

Rias, estuaries, headlands, sea cliffs, isthmuses, island arcs, spits and
reefs, and the fjords, lagoons, barriers, cays and atolls of a world that saved
its coastal steps, are read from what those steps saved
(world/geosite_shaped.py). Names are composed by the world's own tongues --
the tongue of the realm the site lies in, else of the nearest realm, else the
world's old tongue -- with an English generic ("Mount Varkesh", "Heldrun
Fjord", "The Ossa Cays"), or a tongue's own where it has one ("Varn Ness").
A drowned valley or an estuary takes its river's name where the river has
one ("The Firth of Varn", "Varn Water").

Cenotes, tower karst, blue holes, tepuis, inselbergs, mesa country,
badlands, canyons, salt flats, sea stacks, sea arches, tombolos, the ice
age's moraines, drumlins, eskers and cirques (a family of their own,
``glacial``), crater lakes, maars and mud volcanoes are read from the saved
rock, water, climate and ice (world/geosite_landforms.py), each family's
after its older kinds so their ids and names hold. A Sculptor stamp whose
shape is a geosite kind is the author's own site of that kind, at the
stamp's centre (``authored``).

Ground, candidate selection, family rules and naming have separate owners;
this module assembles records and owns the persisted cache and API payloads.
"""

from __future__ import annotations

import math
import os
import threading
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from world.geosite_candidates import _unitv
from world.geosite_caves import caves
from world.geosite_coastal import coastal_landforms, landmarks
from world import geosite_landforms as forms
from world.geosite_ground import _Ground
from world.geosite_inputs import _read_json, _river_cells, _settlements, fingerprint
from world.geosite_naming import _Namer
from world.geosite_specs import (
    CACHE_DIR,
    CACHE_FILE,
    FAMILIES,
    FAMILY_LABELS,
    FIELDS,
    GAZETTEER_KIND,
    KIND_IDS,
    KIND_LABELS,
    RULES_VERSION,
    SCHEMA_VERSION,
    STATUSES,
    _GEOJSON_TYPES,
    catalogue,
)
from world.geosite_volcanic import hot_springs, sea_vents, volcanic_ground, volcanoes
from .windows_safe import replacing


_PREFIX = {"volcano": "V", "cave": "K", "coast": "F", "spring": "H", "vent": "D", "landmark": "L",
           "glacial": "G"}


def place(fields: Mapping[str, Any], *, seed: int, radius_km: float = 6100.0,
          plumes: Sequence[Mapping[str, Any]] = (),
          named_waters: Sequence[Tuple[int, int]] = (), authored: bool = False,
          coastal_forms: Optional[Mapping[str, Any]] = None,
          river_cells: Optional[Mapping[int, str]] = None,
          stamps: Sequence[Mapping[str, Any]] = ()
          ) -> Tuple[List[Dict[str, Any]], _Ground]:
    """Every site of one world before names and settlements. Pure: the same
    fields, seed and plumes give the same list. ``authored`` marks an
    imported or drawn map's coast, ``coastal_forms`` is the build's report of
    its drowned valleys and estuaries, ``river_cells`` maps a channel
    cell (flat index) to the id of the named river it runs in, and
    ``stamps`` are the Sculptor stamps whose shape is a geosite kind
    (world/geosite_landforms.py ``stamps_from_overrides``)."""
    g = _Ground(fields, radius_km=radius_km)
    volcano_rows = volcanoes(g, seed, plumes)
    atolls = [row for row in volcano_rows if row["kind"] == "atoll"]
    volcano_rows = [row for row in volcano_rows if row["kind"] != "atoll"]
    for k, row in enumerate(volcano_rows, 1):
        row["id"] = f"V{k}"
    cave_rows = caves(g, seed, volcano_rows)
    coast_rows = atolls + coastal_landforms(g, seed, atolls, named_waters, authored=authored,
                                            forms=coastal_forms, river_cells=river_cells,
                                            volcanoes=volcano_rows)
    # Springs and vents last, clear of every other site, so the sites and
    # names above are the same with or without them.
    taken = [_unitv(row["lat"], row["lon"]) for row in volcano_rows + cave_rows + coast_rows]
    spring_rows = hot_springs(g, seed, volcano_rows, taken)
    vent_rows = sea_vents(g, seed, volcano_rows + atolls, taken + [
        _unitv(row["lat"], row["lon"]) for row in spring_rows])
    landmark_rows = landmarks(g, fields, seed)
    # The landforms read from the rock, water, climate and ice: each family's
    # after its older kinds, so their ids and names hold, and clear of every
    # site above.
    taken += [_unitv(row["lat"], row["lon"]) for row in spring_rows + vent_rows + landmark_rows]
    volcano_rows = volcano_rows + forms.volcanic_landforms(g, seed, volcano_rows, taken)
    cave_rows = cave_rows + forms.karst_landforms(g, seed, taken)
    coast_rows = coast_rows + forms.blue_holes(g, seed, taken) + forms.coast_landforms(g, seed, taken)
    landmark_rows = landmark_rows + forms.dryland_landforms(g, seed, taken, river_cells)
    glacial_rows = forms.glacial_landforms(g, seed, taken)
    by_family = {"volcano": volcano_rows, "cave": cave_rows, "coast": coast_rows,
                 "spring": spring_rows, "vent": vent_rows, "landmark": landmark_rows,
                 "glacial": glacial_rows}
    # The author's own, stamped with the Sculptor, last of all.
    for row in forms.stamped(g, stamps):
        by_family[row["family"]].append(row)
    for family, rows in by_family.items():
        # The older volcanoes keep the ids the caves and lakes name as hosts.
        for k, row in enumerate(rows, 1):
            row["id"] = f"{_PREFIX[family]}{k}"
    return [row for rows in by_family.values() for row in rows], g


def build(world_dir: str) -> Dict[str, Any]:
    """Find, place and name every geosite of a saved world (uncached)."""
    path = os.path.join(world_dir, "world_data.npz")
    if not os.path.isfile(path):
        raise FileNotFoundError("This world has no saved data to read volcanoes, caves or coasts from.")
    from .field_source import WorldFieldSource
    return build_from_source(WorldFieldSource(world_dir))


def build_from_source(source) -> Dict[str, Any]:
    """Find, place and name every geosite on a field source's frame.

    Names, settlements, plumes and named waters are the source's world's;
    the ground they are read from is the source's own.
    """
    world_dir = source.world_dir
    config = _read_json(source.path("world_config.json")) or {}
    summary = _read_json(source.path("world_summary.json")) or {}
    seed = int(config.get("seed", 0) or 0)
    radius_km = float(config.get("radius_km", 6100.0) or 6100.0)
    data = source.fields(FIELDS)
    if "land" not in data.files or "elevation" not in data.files:
        raise ValueError("This world's saved data has no land or elevation.")
    fields = {name: data[name] for name in FIELDS if name in data.files}
    plumes = summary.get("mantle_plumes") or []
    named = [(int(site["row"]), int(site["col"]))
             for site in ((summary.get("names") or {}).get("water_sites") or [])
             if isinstance(site, dict) and site.get("row") is not None]
    records, g = place(fields, seed=seed, radius_km=radius_km, plumes=plumes, named_waters=named,
                       authored=bool(config.get("terrain_heightmap_path")),
                       coastal_forms=summary.get("coastal_forms"),
                       river_cells=_river_cells(world_dir, summary),
                       stamps=forms.stamps_from_overrides(_read_json(os.path.join(world_dir, "overrides.json"))))
    settlements = _settlements(world_dir)
    s_lat = np.array([s["lat"] for s in settlements], dtype=float)
    s_lon = np.array([s["lon"] for s in settlements], dtype=float)
    namer = _Namer(world_dir, seed, g)
    from .deposits import great_circle_km
    from .geosite_specs import LANDFORM_KINDS
    # The older kinds are named first, so a newer kind never takes the
    # name one of them had.
    order = sorted(records, key=lambda row: row["kind"] in LANDFORM_KINDS or bool(row.get("authored")))
    for record in order:
        nearest = None
        if settlements:
            d = great_circle_km(record["lat"], record["lon"], s_lat, s_lon, radius_km)
            k = int(np.argmin(d))
            nearest = {"id": settlements[k]["id"], "name": settlements[k]["name"],
                       "tier": settlements[k]["tier"], "distance_km": round(float(d[k]), 1)}
        record["nearest_settlement"] = nearest
        realm = int(g.realm[record["row"], record["col"]])
        record["realm"] = realm if realm >= 0 else None
        record["kind_label"] = KIND_LABELS[record["kind"]]
        if record.get("river_id"):
            record["river"] = namer.river_name(record["river_id"])
        record.update(namer.name(record))
        record.pop("generic", None)
        record.setdefault("name", None)
        record["label"] = record["name"] or KIND_LABELS[record["kind"]]
    counts: Dict[str, int] = {}
    for record in records:
        counts[record["kind"]] = counts.get(record["kind"], 0) + 1
    tracks = []
    for plume in plumes:
        points = [[float(p["lon"]), float(p["lat"])] for p in plume.get("chain") or []
                  if isinstance(p, dict) and "lat" in p and "lon" in p]
        if len(points) >= 2:
            tracks.append({"id": plume.get("id"), "points": points,
                           "ages_myr": [p.get("age_myr") for p in plume.get("chain") or []]})
    return {
        # Not JSON: world_geosites keeps it beside the cache file instead.
        "_volcanic_ground": volcanic_ground(g, records),
        "schema_version": SCHEMA_VERSION,
        "rules_version": RULES_VERSION,
        "seed": seed,
        "shape": [g.rows, g.cols],
        "plumes_saved": bool(plumes),
        "kinds": catalogue(counts),
        "families": [{"id": key, "label": label} for key, label in FAMILIES],
        "tracks": tracks,
        "sites": records,
    }


_LOCK = threading.Lock()


_MEMORY: Dict[str, tuple] = {}


_BUILDING: Dict[str, threading.Lock] = {}


_GROUND_MEMORY: Dict[str, tuple] = {}


GROUND_FILE = "volcanic_ground.npz"


def _save_ground(world_dir: str, key: str, ground: np.ndarray) -> None:
    path = os.path.join(world_dir, CACHE_DIR, GROUND_FILE)
    with replacing(path, ".npz") as temporary:
        np.savez_compressed(temporary, ground=ground.astype(np.int16), fingerprint=np.array(key))


def cached_volcanic_ground(world_dir: str) -> np.ndarray:
    """The Volcanoes view's ground classes, measured with the sites and kept
    in memory and in ``.geosites-cache/volcanic_ground.npz``."""
    world_dir = os.path.abspath(world_dir)
    key = fingerprint(world_dir)
    with _LOCK:
        held = _GROUND_MEMORY.get(world_dir)
    if held and held[0] == key:
        return held[1]
    path = os.path.join(world_dir, CACHE_DIR, GROUND_FILE)
    try:
        with np.load(path, allow_pickle=False) as data:
            if str(data["fingerprint"]) == key:
                ground = np.asarray(data["ground"])
                with _LOCK:
                    _GROUND_MEMORY[world_dir] = (key, ground)
                return ground
    except (OSError, KeyError, ValueError):
        pass
    # Not measured yet: measuring the sites keeps the ground beside them, so
    # the view and its symbols cost one measuring, not two.
    world_geosites(world_dir)
    with _LOCK:
        held = _GROUND_MEMORY.get(world_dir)
    if held and held[0] == key:
        return held[1]
    # Sites cached before the ground was kept, or kept without it: measure
    # both again (the cached sites stay as they are).
    with _LOCK:
        _MEMORY.pop(world_dir, None)
    result = build(world_dir)
    ground = result.pop("_volcanic_ground")
    with _LOCK:
        _GROUND_MEMORY[world_dir] = (key, ground)
        while len(_GROUND_MEMORY) > 8:
            _GROUND_MEMORY.pop(next(iter(_GROUND_MEMORY)))
    try:
        os.makedirs(os.path.join(world_dir, CACHE_DIR), exist_ok=True)
        _save_ground(world_dir, key, ground)
    except OSError:
        pass
    return ground


def cached_geosites(world_dir: str) -> Optional[Dict[str, Any]]:
    """The world's geosites if they are already measured (in memory or in
    the cache file), else None -- for callers that must stay instant, such
    as the map catalogue listing a view's classes."""
    world_dir = os.path.abspath(world_dir)
    key = fingerprint(world_dir)
    with _LOCK:
        held = _MEMORY.get(world_dir)
    if held and held[0] == key:
        return held[1]
    cached = _read_json(os.path.join(world_dir, CACHE_DIR, CACHE_FILE))
    if isinstance(cached, dict) and cached.get("fingerprint") == key \
            and cached.get("schema_version") == SCHEMA_VERSION:
        return cached
    return None


def world_geosites(world_dir: str, *, write_cache: bool = True) -> Dict[str, Any]:
    """Every geosite of a saved world, computed once per data fingerprint and
    kept in ``<world>/.geosites-cache/geosites.json``."""
    world_dir = os.path.abspath(world_dir)
    with _LOCK:
        building = _BUILDING.setdefault(world_dir, threading.Lock())
    with building:
        key = fingerprint(world_dir)
        with _LOCK:
            held = _MEMORY.get(world_dir)
            if held and held[0] == key:
                return held[1]
        cache_path = os.path.join(world_dir, CACHE_DIR, CACHE_FILE)
        cached = _read_json(cache_path)
        if isinstance(cached, dict) and cached.get("fingerprint") == key \
                and cached.get("schema_version") == SCHEMA_VERSION:
            result = cached
        else:
            result = build(world_dir)
            result["fingerprint"] = key
            ground = result.pop("_volcanic_ground", None)
            if ground is not None:
                with _LOCK:
                    _GROUND_MEMORY[world_dir] = (key, ground)
            if write_cache:
                try:
                    from .manifest import atomic_write_json
                    os.makedirs(os.path.dirname(cache_path), exist_ok=True)
                    atomic_write_json(cache_path, result, compact=True)
                    if ground is not None:
                        _save_ground(world_dir, key, ground)
                except OSError:
                    pass
        with _LOCK:
            _MEMORY[world_dir] = (key, result)
            if len(_MEMORY) > 8:
                _MEMORY.pop(next(iter(_MEMORY)))
        return result


def select(result: Mapping[str, Any], *, families: Optional[Sequence[str]] = None,
           kinds: Optional[Sequence[str]] = None, status: Optional[str] = None
           ) -> List[Dict[str, Any]]:
    """Filter a world's sites by family ids, kind ids and state."""
    family_set = set(families or ())
    if family_set - set(FAMILY_LABELS):
        raise ValueError("family must be one of " + ", ".join(FAMILY_LABELS))
    kind_set = set(kinds or ())
    if kind_set - set(KIND_IDS):
        raise ValueError("kind must be one of " + ", ".join(KIND_IDS))
    if status and status not in STATUSES:
        raise ValueError("status must be one of " + ", ".join(STATUSES))
    out = []
    for site in result.get("sites") or []:
        if family_set and site["family"] not in family_set:
            continue
        if kind_set and site["kind"] not in kind_set:
            continue
        if status and site.get("status") != status:
            continue
        out.append(site)
    return out


def _gazetteer_id(site: Mapping[str, Any]) -> Optional[str]:
    if not site.get("name"):
        return None
    return f"{GAZETTEER_KIND[site['family']]}:{site['id']}"


def near(world_dir: str, lat: float, lon: float, radius_km: Optional[float] = None,
         limit: int = 6) -> List[Dict[str, Any]]:
    """The sites within ``radius_km`` of a point, nearest first, each with
    its ``distance_km`` and the gazetteer id it opens. Without a radius, the
    reach is two cells of the world's own grid (at least 200 km)."""
    result = world_geosites(world_dir)
    sites = result.get("sites") or []
    if not sites:
        return []
    config = _read_json(os.path.join(world_dir, "world_config.json")) or {}
    radius = float(config.get("radius_km", 6100.0) or 6100.0)
    if radius_km is None:
        rows = int((result.get("shape") or [180])[0] or 180)
        radius_km = max(200.0, 2.0 * math.pi * radius / rows)
    from .deposits import great_circle_km
    lats = np.array([s["lat"] for s in sites], dtype=float)
    lons = np.array([s["lon"] for s in sites], dtype=float)
    d = great_circle_km(float(lat), float(lon), lats, lons, radius)
    out = []
    for k in np.argsort(d, kind="stable"):
        if d[k] > radius_km or len(out) >= max(int(limit), 0):
            break
        site = sites[int(k)]
        out.append({**site, "distance_km": round(float(d[k]), 1),
                    "gazetteer_id": _gazetteer_id(site)})
    return out


def route_payload(world_dir: str, *, families: Optional[Sequence[str]] = None,
                  kinds: Optional[Sequence[str]] = None,
                  status: Optional[str] = None) -> Dict[str, Any]:
    """What ``GET /api/worlds/<id>/geosites`` answers."""
    result = world_geosites(world_dir)
    chosen = select(result, families=families, kinds=kinds, status=status)
    return {
        "schema_version": SCHEMA_VERSION,
        "fingerprint": result.get("fingerprint"),
        "kinds": result.get("kinds") or catalogue(),
        "families": result.get("families") or [{"id": k, "label": v} for k, v in FAMILIES],
        "plumes_saved": bool(result.get("plumes_saved")),
        "tracks": result.get("tracks") or [],
        "total": len(result.get("sites") or []),
        "count": len(chosen),
        "sites": [{**site, "gazetteer_id": _gazetteer_id(site)} for site in chosen],
    }


def geojson_features(world_dir: str) -> List[Dict[str, Any]]:
    """Every site as a GeoJSON point (type Volcano, Cave or Coastal landform)
    and every saved hotspot track as a line, for the map-features exports;
    empty when the world cannot be read."""
    try:
        result = world_geosites(world_dir)
    except (OSError, ValueError, KeyError, TypeError):
        return []
    features = []
    for site in result.get("sites") or []:
        props = {"type": _GEOJSON_TYPES[site["family"]], "id": site["id"],
                 "name": site.get("label"), "kind": site["kind"],
                 "kind_label": site.get("kind_label")}
        for key in ("status", "elevation_m", "age_myr", "length_km", "depth_m", "temperature_c",
                    "temperature_class", "vent_type", "reason", "drop_across_cell_m", "depth_to_water_m",
                    "river", "tidal_range_m", "width_km", "islands", "relief_m", "extent_km2",
                    "authored"):
            if site.get(key) is not None:
                props[key] = site[key]
        town = site.get("nearest_settlement") or {}
        if town.get("name"):
            props["nearest_settlement"] = town["name"]
            props["nearest_settlement_km"] = town.get("distance_km")
        features.append({"type": "Feature",
                         "geometry": {"type": "Point", "coordinates": [site["lon"], site["lat"]]},
                         "properties": props})
    for track in result.get("tracks") or []:
        points = [list(point) for point in track.get("points") or []]
        if len(points) < 2:
            continue
        lines, line = [], [points[0]]
        for a, b in zip(points[:-1], points[1:]):
            if abs(b[0] - a[0]) > 180.0:   # crossing the seam: start a new part
                lines.append(line)
                line = []
            line.append(b)
        lines.append(line)
        lines = [part for part in lines if len(part) >= 2]
        if not lines:
            continue
        geometry = ({"type": "LineString", "coordinates": lines[0]} if len(lines) == 1
                    else {"type": "MultiLineString", "coordinates": lines})
        features.append({"type": "Feature", "geometry": geometry,
                         "properties": {"type": "Hotspot track", "id": track.get("id"),
                                        "ages_myr": ", ".join(
                                            f"{age:g}" for age in track.get("ages_myr") or []
                                            if isinstance(age, (int, float)))}})
    return features
