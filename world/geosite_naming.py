"""World-tongue geosite names and composed geographic generics."""

from __future__ import annotations

import os
from typing import Any, Dict, Mapping, Optional, Tuple
import zlib

import numpy as np

from world.geosite_ground import _rng
from world.geosite_inputs import _read_json


# ---------------------------------------------------------------------------
# Settlements, realms and names
# ---------------------------------------------------------------------------

_GENERICS = {
    "stratovolcano": ("Mount {s}", "Mount {s}", "{s} Volcano", "{s}"),
    "caldera": ("{s} Caldera", "The {s} Caldera"),
    "shield": ("Mount {s}", "{s} Shield", "{s}"),
    "fissure": ("The {s} Fissures", "{s} Lava Field", "The {s} Rift Vents"),
    "cinder": ("The {s} Cones", "{s} Cone Field"),
    "geyser": ("The {s} Geysers", "{s} Hot Springs", "The Springs of {s}"),
    "seamount": ("{s} Seamount",),
    "guyot": ("{s} Guyot", "{s} Tablemount"),
    "karst_cave": ("The {s} Caves", "{s} Cavern", "The Halls of {s}"),
    "sinkholes": ("The {s} Sinks", "The {s} Cenotes", "{s} Sinkholes"),
    "lava_tube": ("The {s} Lava Tube", "{s} Tunnel"),
    "fjord": ("{s} Fjord", "{s} Fjord", "The {s} Fjord"),
    "sound": ("{s} Sound", "The {s} Sound"),
    "lagoon": ("{s} Lagoon", "The {s} Lagoon"),
    "barrier": ("The {s} Banks", "The {s} Barrier Islands", "The {s} Strand"),
    "cay": ("The {s} Cays", "The {s} Keys"),
    "atoll": ("{s} Atoll",),
    "hot_spring": ("{s} Hot Springs", "The Springs of {s}", "{s} Baths", "The {s} Springs"),
    "vent_field": ("The {s} Vents", "The {s} Smokers", "{s} Vent Field"),
    "cold_seep": ("The {s} Seep", "The {s} Seeps"),
}


_GENERICS.update({"peak": ("Mount {s}", "{s} Peak"),
                  "waterfall": ("{s} Falls", "The Falls of {s}"),
                  "oasis": ("{s} Oasis", "The Wells of {s}"),
                  "depression": ("The {s} Depression", "The {s} Sink", "{s} Basin")})


_COMPOSE_KIND = {
    "volcano": "range", "cave": "range", "coast": "bay", "spring": "river", "vent": "sea",
    "landmark": "range",
}


class _Namer:
    """Names in the tongue of the realm a site lies in, else of the nearest
    realm, else the world's old tongue."""

    def __init__(self, world_dir: str, seed: int, g: _Ground):
        self.seed = int(seed)
        self.languages: Dict[str, Any] = {}
        summary = _read_json(os.path.join(world_dir, "world_summary.json")) or {}
        names = summary.get("names") or {}
        self.realm_families = dict(names.get("languages") or {})
        intent = names.get("language_intent") or {}
        self.ancient = intent.get("ancient_family") or next(iter(self.realm_families.values()), None)
        self.taken = set()
        for bucket in names.values():
            if isinstance(bucket, dict):
                for value in bucket.values():
                    if isinstance(value, str):
                        self.taken.add(value.casefold())
        try:
            from .tongues import specs_from_world_dir
            self.specs = specs_from_world_dir(world_dir)
        except (OSError, ValueError, TypeError, ImportError):
            self.specs = {}
        self.g = g
        self._nearest = None

    def _nearest_realm(self) -> Optional[Tuple[np.ndarray, np.ndarray]]:
        """The nearest realm to every cell and how far it is, measured on a
        coarse grid: which tongue names a remote peak needs no finer."""
        from .sphere import Grid, jump_flood_distance
        realm = self.g.realm
        if not (realm >= 0).any():
            return None
        rows, cols = realm.shape
        f = 1
        while cols // (f * 2) >= 360 and rows % (f * 2) == 0 and cols % (f * 2) == 0:
            f *= 2
        blocks = realm.reshape(rows // f, f, cols // f, f).max(axis=(1, 3))
        dist, seed = jump_flood_distance(Grid(cols // f, rows // f, self.g.radius_km), blocks >= 0)
        label = np.where(seed >= 0, blocks.reshape(-1)[np.maximum(seed, 0)], -1)
        return (np.repeat(np.repeat(dist, f, axis=0), f, axis=1),
                np.repeat(np.repeat(label, f, axis=0), f, axis=1))

    def _family(self, r: int, c: int) -> Optional[str]:
        realm = int(self.g.realm[r, c])
        if realm < 0:
            if self._nearest is None:
                self._nearest = self._nearest_realm() or False
            if self._nearest is not False:
                dist, label = self._nearest
                if dist[r, c] <= 1500.0 and label[r, c] >= 0:
                    realm = int(label[r, c])
        family = self.realm_families.get(f"C{realm + 1}") if realm >= 0 else None
        return family or self.ancient

    def name(self, record: Mapping[str, Any]) -> Dict[str, Any]:
        from .names import FAMILIES as NAME_FAMILIES, Language, installed_tongues
        family = self._family(int(record["row"]), int(record["col"]))
        rng = _rng(self.seed, record["id"], "name")
        patterns = _GENERICS[record["kind"]]
        pattern = patterns[int(rng.integers(len(patterns)))]
        if family is None:
            # A world with no tongues of its own (an imported map, say): the
            # landform takes the name of the town nearest it.
            town = str((record.get("nearest_settlement") or {}).get("name") or "").strip()
            if not town:
                return {}
            full = pattern.format(s=town)
            if full.casefold() in self.taken:
                return {}
            self.taken.add(full.casefold())
            return {"name": full}
        try:
            with installed_tongues(self.specs):
                if family not in NAME_FAMILIES and family not in self.specs:
                    return {}
                language = self.languages.get(family)
                if language is None:
                    language = self.languages[family] = Language(
                        family, zlib.crc32(f"{self.seed}:geosites:{family}".encode()))
                kind = _COMPOSE_KIND[record["family"]]
                for attempt in range(8):
                    draw = np.random.default_rng(zlib.crc32(
                        f"{self.seed}:geosite-name:{record['id']}:{attempt}".encode()))
                    composed = language.compose(draw, kind)
                    stem = str(composed.get("stem") or "").strip()
                    if not stem:
                        continue
                    full = pattern.format(s=stem)
                    if full.casefold() in self.taken or stem.casefold() in self.taken:
                        continue
                    self.taken.add(full.casefold())
                    self.taken.add(stem.casefold())
                    return {"name": full, "name_meaning": composed.get("gloss"),
                            "name_say": composed.get("say"), "name_language": family}
        except (KeyError, ValueError, TypeError, ImportError):
            return {}
        return {}
