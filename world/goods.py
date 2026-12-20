"""What the ground around each settlement offers its market, read from a saved world.

The markets (world/markets.py) estimate local goods potential. Without a saved
world they read only the words the summary keeps -- a biome, a way of life, a
rock province -- and that is how every world got its goods before this module.
With one, three readings go further:

* the species ranges (world/species_ranges.py): how well each crop, herd,
  hive and tree would do within ``LAND_REACH_KM``, and for a port the best
  marine habitat within ``SEA_REACH_KM``. These are spherical distances to
  sampled cell centres, not navigable travel ranges or production areas;
* the worked deposits (world/deposits.py) whose nearest settlement it is --
  a tin lode, a sapphire field, a marble quarry, each with its name;
* the site itself: warmth, rain, height, how rugged the ground is, its
  bedrock and soil, and whether reliable water (a river that carries a
  town's fields' worth through its driest season, or a fresh lake) is near
  (species_ranges.Habitat.water). The markets use
  these only to *describe* what a town is known for ("a dark, mineral red
  from the volcanic slopes above the town"), never to decide it.

Everything here is read from the files a finished world has saved, so a
build reckons its goods once they are written (world/override.py), and the
same reading on every later lore save gives the same markets. Nothing here
writes to the world; the species sampling is kept in memory per file stamp,
and the deposits are read from their own cache when it is current but never
written into it from here.

Names in the realm's own tongue for a few specialties come from the same
dictionaries the map's names are built from (``Namer``), seeded from the
world, so they are the same on every reading.
"""
from __future__ import annotations

import json
import copy
import math
import os
import zlib
from functools import lru_cache
from typing import Any, Dict, Mapping, Optional, Tuple

import numpy as np

from .manifest import load_json

SAMPLING_VERSION = 2
LAND_REACH_KM = 50.0  # explicit local collection assumption, independent of grid size

#: Land species kept at a settlement only from this suitability up (the
#: markets' rules read 0.5); keeps the reading small.
KEEP = 0.15
#: Marine habitat search radius; sailing access and effort are not simulated.
SEA_REACH_KM = 250.0

_VOLCANIC_ROCK = ("volcanic_arc", "rift_basalt", "flood_basalt")


def _read_json(path: str) -> Any:
    try:
        return load_json(path)
    except (OSError, ValueError):
        return None


def _cell(row: Mapping[str, Any], shape: Tuple[int, int]) -> Optional[Tuple[int, int]]:
    rows, cols = shape
    try:
        r, c = int(row["row"]), int(row["col"])
    except (KeyError, TypeError, ValueError):
        try:
            r = int((90.0 - float(row["lat"])) / 180.0 * rows)
            c = int((float(row["lon"]) + 180.0) / 360.0 * cols)
        except (KeyError, TypeError, ValueError, OverflowError):
            return None
    return min(max(r, 0), rows - 1), c % cols


@lru_cache(maxsize=4)
def _sample(path: str, stamp: tuple, cells: tuple, ports: frozenset, radius_km: float, *,
            additional_species: tuple = (), authored_habitats: str = "") -> Dict[str, Any]:
    """Per cell: land species (>= KEEP), sea species near ports, and the site."""
    del stamp  # a cache key only
    from .species_ranges import (REQUIRED_FIELDS, SPECIES, MAP_SPECIES_BY_ID,
                                 Habitat, is_sea_species, saved_fields)
    from .surface import BEDROCKS, SOILS
    with np.load(path, allow_pickle=False) as data:
        if any(name not in data.files for name in REQUIRED_FIELDS):
            return {}
        fields = saved_fields(data)
        extra = {name: np.asarray(data[name]) for name in ("bedrock_id", "soil_id")
                 if name in data.files}
    # Wild goods come only from where the wild thing is native: no ivory
    # from a realm of wild life the elephant never reached.
    from .biogeography import read_table
    world_dir = os.path.dirname(path)
    habitat = Habitat(fields, radius_km=radius_km, realms=read_table(world_dir))
    catalogue = list(SPECIES)
    if additional_species:
        source_species = {**MAP_SPECIES_BY_ID, **(json.loads(authored_habitats) if authored_habitats else {})}
        catalogue.extend(source_species[key] for key in additional_species if key in source_species)
    shape = habitat.shape
    land = habitat.land
    from .measurements import cells_within_km
    windows = {cell: cells_within_km(shape, *cell, radius_km, LAND_REACH_KM) for cell in cells}
    seas = {cell: cells_within_km(shape, *cell, radius_km, SEA_REACH_KM) for cell in cells if cell in ports}
    from .publication_cache import ResultMemo, input_digest
    from .species_ranges import WILD_WALKER_GROUPS
    memo = ResultMemo(world_dir, "settlement-goods")
    # The range of a walker is decided on the whole world. A local window
    # therefore depends on today's realm choices as well as its own fields.
    # Reuse the same choices when native suitability is read for misses.
    native_realms = {}
    for species in catalogue:
        if species.get("group") in WILD_WALKER_GROUPS:
            native_realms[species["id"]] = habitat.native_realms(species)
            habitat._memo.clear()
    land_inputs = (habitat.land, habitat.barren, habitat.elevation, habitat.temp_annual,
                   habitat.temp_warmest, habitat.temp_coldest, habitat.canopy, habitat.precip,
                   habitat.water, habitat.ruggedness, habitat.fertility, habitat.drainage_quality,
                   habitat.coast, habitat.irrigation())
    if habitat.bio_realm is not None:
        land_inputs += (habitat.bio_realm,)
    sea_inputs = habitat.sea() if seas else None
    shared_inputs = (shape, radius_km, native_realms, "ice_fraction" in fields)
    if additional_species:
        shared_inputs += (additional_species, authored_habitats)
    shared = input_digest(shared_inputs)
    keys = {}
    kept_results = {}
    for cell, (rows, cols, _distance) in windows.items():
        crop = tuple(field[rows, cols] for field in land_inputs)
        if cell in seas:
            sea_rows, sea_cols, _sea_distance = seas[cell]
            marine = (habitat.ocean[sea_rows, sea_cols], tuple(field[sea_rows, sea_cols]
                      for field in (sea_inputs or {}).values()))
        else:
            marine = None
        key = input_digest((shared, cell, crop, marine,
                            tuple((name, field[cell]) for name, field in extra.items())))
        keys[cell] = key
        value = memo.get(key)
        if value is not None:
            kept_results[cell] = value
    cells = tuple(cell for cell in cells if cell not in kept_results)
    windows = {cell: windows[cell] for cell in cells}
    seas = {cell: seas[cell] for cell in cells if cell in seas}
    out = {cell: {"species": {}, "sea": {}, "species_evidence": {}, "sea_evidence": {},
                  "sea_known": "ice_fraction" in fields,
                  "sampling": {"version": SAMPLING_VERSION, "land_radius_km": LAND_REACH_KM,
                               "sea_radius_km": SEA_REACH_KM if cell in ports else None,
                               "land_samples": int(land[windows[cell][:2]].sum()),
                               "sea_samples": int(habitat.ocean[seas[cell][:2]].sum()) if cell in ports else 0}}
           for cell in cells}
    # Every settlement's window read at once, a species at a time: the
    # windows end to end, each one's best taken as np.argmax takes it (its
    # first largest value).
    joined = {}
    for marine, reach in ((False, windows), (True, seas)):
        kept = [(cell, window) for cell, window in reach.items() if window[0].size]
        if kept:
            sizes = np.array([window[0].size for _cell, window in kept])
            starts = np.concatenate(([0], np.cumsum(sizes)[:-1]))
            joined[marine] = (kept, starts, np.repeat(np.arange(len(kept)), sizes),
                              np.concatenate([window[0] for _cell, window in kept]),
                              np.concatenate([window[1] for _cell, window in kept]))
    samples = {marine: habitat.at_cells(values[-2], values[-1])
               for marine, values in joined.items()}
    for species in catalogue:
        marine = is_sea_species(species)
        key, domain = ("sea", habitat.ocean) if marine else ("species", land)
        if marine not in joined:
            continue
        kept, starts, owner, rr_all, cc_all = joined[marine]
        sampled = samples[marine]
        suit = sampled.suitability(species)
        realms = native_realms.get(species["id"])
        if realms is not None and sampled.bio_realm is not None:
            suit = np.where(np.isin(sampled.bio_realm, realms), suit, 0.0).astype(np.float32)
        values_all = np.where(domain[rr_all, cc_all], suit, 0.0)
        bests = None
        if not np.isnan(values_all).any():
            top = np.maximum.reduceat(values_all, starts)
            at = np.where(values_all == top[owner], np.arange(values_all.size), values_all.size)
            bests = (np.minimum.reduceat(at, starts) - starts).tolist()
        for number, (cell, (rr, cc, distance)) in enumerate(kept):
            values = values_all[starts[number]:starts[number] + rr.size]
            best = bests[number] if bests is not None else int(np.argmax(values))
            value = float(values[best])
            if value >= KEEP:
                # Keep the true value for thresholds: 0.4996 must not become
                # "thrives" merely because its displayed value rounds to 0.5.
                out[cell][key][species["id"]] = value
                out[cell][key + "_evidence"][species["id"]] = {
                    "row": int(rr[best]), "col": int(cc[best]), "distance_km": round(float(distance[best]), 3)}
        sampled._memo.clear()
        habitat._memo.clear()
    bedrock_names = [row[0] for row in BEDROCKS]
    soil_names = [row[0] for row in SOILS]
    for cell in cells:
        r, c = cell
        site = {
            "temp": round(float(habitat.temp_annual[r, c]), 1),
            "warmest": round(float(habitat.temp_warmest[r, c]), 1),
            "coldest": round(float(habitat.temp_coldest[r, c]), 1),
            "precip": round(float(habitat.precip[r, c])),
            "elevation": round(float(habitat.elevation[r, c])),
            "rugged": round(float(np.max(habitat.ruggedness[windows[cell][:2]])), 3),
            "water": bool(habitat.water[r, c] >= 0.4),
        }
        if "bedrock_id" in extra:
            index = int(extra["bedrock_id"][r, c])
            site["bedrock"] = bedrock_names[index] if 0 <= index < len(bedrock_names) else ""
        if "soil_id" in extra:
            index = int(extra["soil_id"][r, c])
            site["soil"] = soil_names[index] if 0 <= index < len(soil_names) else ""
        out[cell]["site"] = site
        memo.put(keys[cell], out[cell])
    memo.save()
    # Keep the same ordering as the full reader, including mixed hits.
    return {cell: kept_results[cell] if cell in kept_results else out[cell] for cell in keys}


_MINERALS: Dict[str, Tuple[str, Dict[str, list]]] = {}


def _deposit_key(world_dir: str) -> str:
    """What the deposits read, less the summary's own file stamp.

    Every lore save rewrites world_summary.json, and the deposits' cache is
    keyed by its stamp; but the deposits read only its settlements and names.
    Keyed by those instead, a save does not place every deposit again.
    """
    import hashlib
    from .deposits import FINGERPRINT_FILES, RULES_VERSION, SCHEMA_VERSION
    from .freshness import stat_stamp
    parts = [f"schema={SCHEMA_VERSION}", f"rules={RULES_VERSION}"]
    for name in FINGERPRINT_FILES:
        if name == "world_summary.json":
            continue
        parts.append(f"{name}:{stat_stamp(os.path.join(world_dir, name))}")
    parts.append(_saved_summary_parts(world_dir)["key"])
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def ground_key(world_dir: str) -> str:
    """Everything :func:`read` and the saved routes read from a world's
    folder, as one key: the deposits' inputs (the grid, the settings, the
    routes, the tongues) and the summary's parts. Equal keys, equal readings."""
    return _deposit_key(os.path.abspath(world_dir))


#: What the ground reading takes from each world's saved summary
#: (``_summary_parts``), by the summary's file stamp: path -> (stamp, parts).
_SUMMARY_PARTS: Dict[str, Tuple[tuple, Dict[str, Any]]] = {}


def _summary_parts(summary: Mapping[str, Any]) -> Dict[str, Any]:
    """The only parts of a world summary the ground reading depends on: the
    settlements' places, which the deposits are placed near, and the cities'
    and languages' names, which the deposits and ``Namer`` name things from.
    ``key`` is all three as text, the deposits' cache key."""
    names = summary.get("names") or {}
    places = [[row.get("lat"), row.get("lon")] for key in ("cradles", "secondary_centres", "towns",
                                                           "villages", "settlements")
              for row in summary.get(key) or [] if isinstance(row, Mapping)]
    parts = {"cities": names.get("cities"), "languages": names.get("languages")}
    parts["key"] = json.dumps([places, parts["cities"], parts["languages"]], sort_keys=True, default=str)
    return parts


def _saved_summary_parts(world_dir: str) -> Dict[str, Any]:
    """``_summary_parts`` of the summary on disk, parsed only when its file
    stamp is not the one last read or written (``summary_written``). Every
    lore save rewrites the 10 MB summary, and the deposits' key and the
    namer each parsed it again for these few parts."""
    from .freshness import stat_stamp
    path = os.path.join(os.path.abspath(world_dir), "world_summary.json")
    from .manifest import pending_document
    pending = pending_document(path)
    if pending is not None:
        return _summary_parts(pending)
    stamp = stat_stamp(path)
    held = _SUMMARY_PARTS.get(path)
    if held and held[0] == stamp:
        return held[1]
    parts = _summary_parts(_read_json(path) or {})
    _remember_summary(path, stamp, parts)
    return parts


def _remember_summary(path: str, stamp: tuple, parts: Dict[str, Any]) -> None:
    _SUMMARY_PARTS.pop(path, None)
    _SUMMARY_PARTS[path] = (stamp, parts)
    if len(_SUMMARY_PARTS) > 8:
        _SUMMARY_PARTS.pop(next(iter(_SUMMARY_PARTS)))


def summary_written(world_dir: str, summary: Mapping[str, Any]) -> None:
    """Say that world_summary.json was just written from ``summary``, so the
    next ground reading takes its parts from it rather than parsing the file.

    The parts go through JSON as the file did, so they are what a parse of
    the file gives. Call it only straight after writing the file.
    """
    from .freshness import stat_stamp
    path = os.path.join(os.path.abspath(world_dir), "world_summary.json")
    names = summary.get("names") or {}
    written = {key: [{"lat": row.get("lat"), "lon": row.get("lon")} for row in summary.get(key) or []
                     if isinstance(row, Mapping)]
               for key in ("cradles", "secondary_centres", "towns", "villages", "settlements")}
    written["names"] = {"cities": names.get("cities"), "languages": names.get("languages")}
    written = json.loads(json.dumps(written, ensure_ascii=False, default=str))
    _remember_summary(path, stat_stamp(path), _summary_parts(written))


def _minerals(world_dir: str, *, strict: bool = False) -> Optional[Dict[str, list]]:
    """Worked deposits by settlement id; None when the world has none to read."""
    try:
        from .deposits import world_deposits
        where = os.path.abspath(world_dir)
        key = _deposit_key(where)
        held = _MINERALS.get(where)
        if held and held[0] == key:
            return held[1]
        # Read, never cached beside the world from here: a build rewrites
        # its summary right after, which would leave the cache stale, and a
        # world's files should not depend on who asked first.
        result: Dict[str, list] = {}
        for record in world_deposits(where, write_cache=False).get("deposits") or []:
            nearest = record.get("nearest_settlement") or {}
            if record.get("worked") and nearest.get("id"):
                result.setdefault(str(nearest["id"]), []).append(record)
    except (OSError, ValueError, KeyError, TypeError, IndexError, ImportError):
        if strict:
            raise
        return None
    _MINERALS[where] = (key, result)
    if len(_MINERALS) > 8:
        _MINERALS.pop(next(iter(_MINERALS)))
    return result


def authored_habitats(goods, species):
    """Only the envelope and domain of an authored species affect its market goods."""
    used = {key for good in goods for key in good["species"]}
    return {row["id"]: {"id": row["id"], "group": "author_species",
                        "domain": row["domain"], **row["envelope"]}
            for row in species if row["id"] in used}


def read(world_dir: str, places: Mapping[str, Mapping[str, Any]], *, strict: bool = False) -> Dict[str, Any]:
    """What the ground offers each settlement (by id: C1, s3, t12 ...).

    Returns ``{"species_known", "deposits_known", "places": {id: {"species",
    "sea", "site", "minerals"}}, "namer"}``; a world whose saved data cannot
    be read says so in the two flags and the markets fall back to the words
    of its summary.
    """
    config = _read_json(os.path.join(world_dir, "world_config.json")) or {}
    missing = []
    from .deposit_edits import UNREADABLE_NOTE, read_or_note
    from .species_ranges import SPECIES_BY_ID, saved_radius_km
    edits, edits_note = read_or_note(world_dir)
    own_goods = (edits or {}).get("goods", ())
    extra_species = tuple(sorted({key for good in own_goods for key in good["species"]
                                  if key not in SPECIES_BY_ID}))
    radius_km = saved_radius_km(world_dir)
    try:
        seed = int(config.get("seed") or 0)
    except (TypeError, ValueError):
        seed = 0
    path = os.path.join(world_dir, "world_data.npz")
    sampled: Dict[Any, Any] = {}
    cell_of: Dict[str, Tuple[int, int]] = {}
    try:
        from .freshness import stat_stamp
        stamp = stat_stamp(path)
        with np.load(path, allow_pickle=False) as data:
            shape = tuple(int(n) for n in data["elevation"].shape) if "elevation" in data.files else None
    except (OSError, ValueError, KeyError):
        if strict:
            raise
        stamp, shape = None, None
    if shape is not None:
        for key, row in places.items():
            cell = _cell(row, shape)
            if cell is not None:
                cell_of[key] = cell
        cells = tuple(sorted(set(cell_of.values())))
        ports = frozenset(cell_of[key] for key, row in places.items()
                          if key in cell_of and row.get("port"))
        try:
            extra = {}
            if extra_species:
                from .author_species import configuration

                authors, _mode = configuration(world_dir)
                habitats = authored_habitats(own_goods, authors)
                extra = {"additional_species": extra_species,
                         "authored_habitats": json.dumps(habitats, sort_keys=True)}
            sampled = _sample(path, stamp, cells, ports, radius_km, **extra)
        except (OSError, ValueError, KeyError, IndexError) as exc:
            if strict:
                raise ValueError("Market species evidence could not be read") from exc
            sampled = {}
    if not sampled and places:
        missing.append("species habitat fields or settlement locations")
        if strict:
            raise ValueError("Market species evidence is missing")
    minerals = _minerals(world_dir, strict=strict)
    if minerals is None:
        missing.append("worked deposit evidence")
    if edits_note:
        # The deposits stand as the rock placed them; the markets say why.
        missing.append(UNREADABLE_NOTE)
    sea_known = bool(sampled) and all(value["sea_known"] for value in sampled.values())
    if not sea_known and any(place.get("port") for place in places.values()):
        missing.append("marine habitat evidence (saved sea ice)")
    out: Dict[str, Dict[str, Any]] = {}
    for key in places:
        reading = sampled.get(cell_of.get(key)) or {}
        out[key] = {"species": dict(reading.get("species") or {}),
                    "sea": dict(reading.get("sea") or {}),
                    "species_evidence": copy.deepcopy(reading.get("species_evidence") or {}),
                    "sea_evidence": copy.deepcopy(reading.get("sea_evidence") or {}),
                    "sampling": dict(reading.get("sampling") or {}),
                    "site": dict(reading.get("site") or {}),
                    "minerals": copy.deepcopy((minerals or {}).get(key) or [])}
    from .freshness import file_hash
    from .species_ranges import SCHEMA_VERSION as species_version, HABITAT_VERSION
    from .deposits import RULES_VERSION as deposit_version
    evidence = {"method": "saved_ground", "species_version": species_version, "habitat_version": HABITAT_VERSION,
                "sampling_version": SAMPLING_VERSION, "land_radius_km": LAND_REACH_KM, "sea_radius_km": SEA_REACH_KM,
                "deposit_rules_version": deposit_version, "missing": missing,
                # The settings this evidence reads, not the settings file: it
                # also records the folder and worker count, which must not
                # make a moved, restored or faster-built world look stale.
                "source_files": {"world_data.npz": file_hash(os.path.join(world_dir, "world_data.npz"))},
                "ground_settings": {"radius_km": float(radius_km)},
                "land_scope": "maximum land suitability among cell centres within 50 km of the settlement cell centre",
                "sea_scope": "maximum marine suitability among cell centres within 250 km of a port cell centre",
                "limits": "Cell-centre samples do not resolve sub-cell habitat; radii do not prove travel access. Habitat suitability and worked deposit placement do not establish yields, labour, technology or consumption."}
    return {"species_known": bool(sampled), "deposits_known": minerals is not None,
            "sea_known": sea_known,
            "evidence": evidence,
            "places": out, "namer": Namer(world_dir, seed)}


class Namer:
    """A word in a realm's own tongue for a drink ("Aurvel", 'golden water'),
    the way the deposits and the map name things: the realm's language family
    from the saved names, the author's tongues installed, seeded per world."""

    def __init__(self, world_dir: Optional[str], seed: int):
        self.seed = int(seed)
        self.languages: Dict[str, Any] = {}
        names = _saved_summary_parts(world_dir) if world_dir else {}
        self.families = dict(names.get("languages") or {})
        self.taken = {str(v).casefold() for v in (names.get("cities") or {}).values()}
        self.specs: Dict[str, Any] = {}
        if world_dir:
            try:
                from .tongues import specs_from_world_dir
                self.specs = specs_from_world_dir(world_dir)
            except (OSError, ValueError, TypeError, ImportError):
                self.specs = {}

    def family(self, capital_id: Optional[str]) -> Optional[str]:
        return self.families.get(str(capital_id)) if capital_id else None

    def word(self, family: Optional[str], key: str, kind: str = "river") -> Optional[Dict[str, Any]]:
        if not family:
            return None
        from .names import FAMILIES, Language, installed_tongues
        rng = np.random.default_rng(zlib.crc32(f"{self.seed}:specialty-name:{key}".encode()))
        try:
            with installed_tongues(self.specs):
                if family not in FAMILIES and family not in self.specs:
                    return None
                language = self.languages.get(family)
                if language is None:
                    language = self.languages[family] = Language(
                        family, zlib.crc32(f"{self.seed}:specialties:{family}".encode()))
                for _ in range(8):
                    composed = language.compose(rng, kind)
                    stem = str(composed.get("stem") or "").strip()
                    if stem and len(stem) <= 12 and stem.casefold() not in self.taken:
                        self.taken.add(stem.casefold())
                        return {"word": stem, "meaning": composed.get("gloss") or "",
                                "say": composed.get("say") or "", "lang": family}
        except (KeyError, ValueError, TypeError, ImportError):
            return None
        return None


def site_words(site: Mapping[str, Any]) -> Dict[str, bool]:
    """Plain facts about a site the descriptions read."""
    bedrock, soil = str(site.get("bedrock") or ""), str(site.get("soil") or "")
    return {"volcanic": bedrock in _VOLCANIC_ROCK or soil == "volcanic",
            "limestone": bedrock == "carbonate_platform",
            "high": float(site.get("elevation") or 0.0) >= 700.0 or float(site.get("rugged") or 0.0) >= 0.6,
            "heath": soil in ("podzol", "peat")}
