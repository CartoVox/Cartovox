"""Names for what a continent map's finer ground resolves
(docs/continent-maps.md, phase C6).

* **The world's features keep the world's names**, and the meaning, the
  saying and the tongue the world gave each (its etymology) go with the
  name: a name the author has changed since keeps no stale meaning.
* **Every other named feature takes a name in its realm's tongue**: the
  family ``names["languages"]`` gives the realm under the feature's anchor
  (or the nearest realm, a lone island's or a far range's), read through
  world/names.py's dictionaries and this world's own tongues
  (world/tongues.py, ``family_specs()``), else the world's old tongue
  (``language_intent.ancient_family``), else the first of
  ``family_order()``.
* **Deterministic by feature id.** A feature's draws are seeded by the
  world's seed, the continent and its id, so the same ground names the same
  thing the same way; features are named in a fixed order (kind, then rank,
  then id).
* **Unique within its realm and kind.** A name is never one the world
  already uses, and never one another feature of its kind on the continent
  holds; after a dozen draws a qualifier (Upper, Lower, North...) makes it
  so.
* **Only features big enough to be named at the level** are named
  (``feature["nameable"]``, world/continent_features.py).

Each name is a record: ``name``, ``meaning`` (the roots' gloss), ``say``,
``language`` and ``named_by`` (``world`` or ``continent``).
"""

from __future__ import annotations

import os
import zlib
from typing import Any, Dict, Iterable, List, Mapping, Optional

import numpy as np

#: How each kind is named: the vocabulary its stem is drawn from (a kind
#: world/names.py knows), and the patterns its name is written in. ``None``
#: takes the tongue's own decorated name for the vocabulary (its generics:
#: "The Spine of X", "X Mere").
KIND_NAMING = {
    "subregion": (None, None),
    "region": (None, None),
    "range": ("range", None),
    "spur": ("range", ("The {s} Spur", "{s} Ridge", "{s} Edge")),
    "peak": ("range", ("Mount {s}", "{s} Peak", "{s} Horn", "Mount {s}")),
    "pass": ("range", ("{s} Pass", "The {s} Gap", "{s} Col")),
    "valley": ("river", ("{s} Vale", "The {s} Valley", "{s} Dale", "{s} Glen")),
    "gorge": ("river", ("The {s} Gorge", "{s} Gorge", "The {s} Defile")),
    "plateau": ("range", ("The {s} Plateau", "{s} Tableland", "The {s} Uplands")),
    "forest": ("forest", None),
    "desert": ("desert", None),
    "dune_sea": ("desert", ("The {s} Erg", "The Sand Sea of {s}", "The {s} Sands")),
    "heath": ("forest", ("{s} Heath", "The {s} Heaths", "{s} Common")),
    "moor": ("bog", ("{s} Moor", "The {s} Moors", "{s} Fell")),
    "marsh": ("marsh", None),
    "bay": ("bay", None),
    "cove": ("bay", ("{s} Cove", "The {s} Cove", "{s} Haven")),
    "strait": ("strait", None),
    "sound": ("strait", ("{s} Sound", "The {s} Sound")),
    "cape": ("bay", ("Cape {s}", "{s} Head", "{s} Point")),
    "peninsula": ("continent", ("The {s} Peninsula", "{s} Peninsula")),
    "island": ("continent", ("{s} Isle", "{s} Island", "{s}")),
    "river": ("river", None),
    "tributary": ("river", None),
    "lake": ("lake", None),
}
#: The tongues' own words for a headland (world/geosite_naming.py).
FAMILY_PATTERNS = {
    "vahlen": {"cape": ("{s} Ness", "{s} Head")},
    "qadir": {"cape": ("Ras {s}", "Cape {s}")},
    "khorash": {"cape": ("The {s} Horn", "{s} Head")},
}
QUALIFIERS = ("Upper", "Lower", "North", "South", "East", "West", "Old", "Little", "Great")
DRAWS = 12
#: A feature off every realm takes the tongue of the nearest one this near.
NEAREST_REALM_KM = 1500.0


def _doubles(pattern: str, stem: str) -> bool:
    """Whether the stem already says the pattern's word ("Skirafell Fell")."""
    words = [w.lower() for w in pattern.replace("{s}", " ").split() if w.lower() not in ("the", "of")]
    return any(len(w) > 3 and w.rstrip("s") in stem.lower() for w in words)


def world_etymology(names: Mapping[str, Any], bucket: str, key: str,
                    name: str) -> Dict[str, Any]:
    """The meaning, saying and tongue the world gave a name, while the name
    is still the one it gave."""
    record = ((names.get("etymology") or {}).get(bucket) or {}).get(key) or {}
    if not isinstance(record, Mapping) or record.get("name") != name:
        return {}
    out = {"meaning": record.get("gloss"), "say": record.get("say"),
           "language": record.get("lang")}
    return {k: v for k, v in out.items() if v}


class ContinentNamer:
    """Names a continent's features in its realms' tongues."""

    def __init__(self, world_dir: str, number: int, *, seed: Optional[int] = None,
                 summary: Optional[Mapping[str, Any]] = None, specs: Any = None):
        from .manifest import read_json
        from .names import family_order
        if summary is None:
            summary = read_json(os.path.join(world_dir, "world_summary.json"), {}) or {}
        if seed is None:
            config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
            seed = int(config.get("seed") or 0)
        self.seed = int(seed)
        self.number = int(number)
        self.names = dict(summary.get("names") or {})
        # A nation's second language, in the stretch of ground its world
        # names were drawn in it (world/realm_tongues.py); ``locate`` gives a
        # feature's latitude and longitude when the caller can.
        from .realm_tongues import applied as _applied_tongues
        self.realm_tongues = _applied_tongues(self.names)
        self.radius_km = float(((summary.get("planet") or {}).get("radius_km")) or 6371.0)
        if self.realm_tongues:
            config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
            self.radius_km = float(config.get("radius_km") or self.radius_km)
        self.locate = None
        self.families = {str(k): str(v) for k, v in (self.names.get("languages") or {}).items() if v}
        intent = self.names.get("language_intent") or {}
        if specs is None:
            try:
                from .tongues import specs_from_world_dir
                specs = specs_from_world_dir(world_dir)
            except (OSError, ValueError, TypeError):
                specs = {}
        self.specs = specs
        self.ancient = (intent.get("ancient_family") or next(iter(self.families.values()), None)
                        or family_order()[0])
        self.languages: Dict[str, Any] = {}
        # Every name the world uses is taken: a fine feature never repeats one.
        self.world_taken = set()
        for bucket in self.names.values():
            if isinstance(bucket, Mapping):
                for value in bucket.values():
                    if isinstance(value, str):
                        self.world_taken.add(value.casefold())
        self.taken: Dict[str, set] = {}

    # -- tongues ------------------------------------------------------------

    def family_for(self, realm: Optional[int], at: Optional[tuple] = None) -> str:
        from .names import family_specs, installed_tongues
        family = self.families.get(f"C{int(realm) + 1}") if realm is not None and realm >= 0 else None
        if family and at is not None and realm is not None:
            from .realm_tongues import zone_family
            spec = self.realm_tongues.get(f"C{int(realm) + 1}")
            if spec:
                family = zone_family(spec, at[0], at[1], self.radius_km) or family
        family = family or self.ancient
        with installed_tongues(self.specs):
            known = family_specs()
        return family if family in known else self.ancient

    def _language(self, family: str):
        from .names import Language, installed_tongues
        language = self.languages.get(family)
        if language is None:
            with installed_tongues(self.specs):
                language = self.languages[family] = Language(
                    family, zlib.crc32(f"{self.seed}:continent-names:{family}".encode()))
        return language

    # -- naming -------------------------------------------------------------

    def _draw(self, feature_id: str, attempt: int):
        key = f"{self.seed}:continent:{self.number}:{feature_id}:{attempt}"
        return np.random.default_rng(zlib.crc32(key.encode("utf-8")))

    def _free(self, kind: str, name: str) -> bool:
        folded = name.casefold()
        return folded not in self.world_taken and folded not in self.taken.get(kind, ())

    def name(self, feature: Mapping[str, Any], realm: Optional[int]) -> Dict[str, Any]:
        """A fresh name for one feature, in its realm's tongue."""
        from .names import installed_tongues
        kind = feature["kind"]
        vocabulary, patterns = KIND_NAMING.get(kind, ("continent", None))
        if kind in ("subregion", "region"):
            vocabulary = feature.get("naming_kind") or "continent"
        if kind == "marsh":
            vocabulary = feature.get("wetland") or "marsh"
        at = None
        if self.locate is not None and self.realm_tongues and kind != "realm":
            try:
                at = self.locate(feature)
            except (KeyError, IndexError, TypeError, ValueError):
                at = None
        family = self.family_for(realm, at)
        patterns = (FAMILY_PATTERNS.get(family) or {}).get(kind) or patterns
        language = self._language(family)
        best = None
        with installed_tongues(self.specs):
            for attempt in range(DRAWS):
                rng = self._draw(feature["id"], attempt)
                composed = language.compose(rng, vocabulary)
                stem = str(composed.get("stem") or "").strip()
                if not stem:
                    continue
                if patterns:
                    pattern = patterns[int(rng.integers(len(patterns)))]
                    if _doubles(pattern, stem):
                        pattern = "{s}"
                    full = pattern.format(s=stem)
                else:
                    full = str(composed.get("name") or stem)
                record = {"name": full, "meaning": composed.get("gloss"),
                          "say": composed.get("say"), "language": family}
                if best is None:
                    best = record
                if self._free(kind, full):
                    best = record
                    break
            else:
                if best is None:
                    best = {"name": feature["id"], "language": family}
                best = self._qualified(kind, feature["id"], best)
        self.taken.setdefault(kind, set()).add(best["name"].casefold())
        best["named_by"] = "continent"
        return {k: v for k, v in best.items() if v}

    def _qualified(self, kind: str, feature_id: str, record: Dict[str, Any]) -> Dict[str, Any]:
        """The best draw made unique with a qualifier, as places that share a
        name are told apart; a number past every qualifier."""
        start = zlib.crc32(f"{self.seed}:{feature_id}:qualifier".encode()) % len(QUALIFIERS)
        for offset in range(len(QUALIFIERS)):
            candidate = f"{QUALIFIERS[(start + offset) % len(QUALIFIERS)]} {record['name']}"
            if self._free(kind, candidate):
                return {**record, "name": candidate}
        number = 2
        while not self._free(kind, f"{record['name']} {number}"):
            number += 1
        return {**record, "name": f"{record['name']} {number}"}

    def keep(self, kind: str, name: str) -> None:
        """Hold a world name for its kind, so no fine feature repeats it."""
        self.taken.setdefault(kind, set()).add(str(name).casefold())


def name_features(namer: ContinentNamer, features: Iterable[Dict[str, Any]],
                  realm_at) -> None:
    """Name every nameable feature in place (``feature["name"]``).

    World features keep the world's name and its etymology; the rest are
    named in kind order, largest first. ``realm_at(feature)`` is the realm
    whose tongue names it.
    """
    from .continent_features import KIND_ORDER
    features = list(features)
    for feature in features:
        world = feature.get("world")
        if world:
            feature["name"] = {"name": world["name"], "named_by": "world",
                               **world_etymology(namer.names, world.get("bucket", ""),
                                                 world["id"], world["name"])}
            namer.keep(feature["kind"], world["name"])
    order = {kind: index for index, kind in enumerate(KIND_ORDER)}
    pending = [f for f in features if f.get("nameable") and "name" not in f
               and f["kind"] in KIND_NAMING]
    pending.sort(key=lambda f: (order.get(f["kind"], len(order)), f["rank"], f["id"]))
    for feature in pending:
        feature["name"] = namer.name(feature, realm_at(feature))
