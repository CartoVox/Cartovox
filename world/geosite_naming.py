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
    "sinkholes": ("The {s} Sinks", "{s} Sinkholes", "The {s} Dolines"),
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


# The landforms the coastal steps shaped (world/geosite_shaped.py). A fjord
# coast of many inlets is a system ("fjord_system"), named in the plural.
_GENERICS.update({"fjord_system": ("The {s} Fjords", "{s} Fjords"),
                  "ria": ("{s} Inlet", "The {s} Inlet", "{s} Ria"),
                  "estuary": ("The {s} Estuary", "{s} Estuary", "The Mouth of {s}"),
                  "headland": ("Cape {s}", "{s} Head", "{s} Point"),
                  "sea_cliffs": ("The {s} Cliffs", "{s} Cliffs", "The Cliffs of {s}"),
                  "isthmus": ("The {s} Isthmus", "The Isthmus of {s}"),
                  "island_arc": ("The {s} Islands", "The {s} Isles", "The {s} Arc"),
                  "spit": ("{s} Spit", "The {s} Spit", "The {s} Bar"),
                  "barrier_reef": ("The {s} Reef", "The Great {s} Reef", "The {s} Barrier Reef"),
                  "fringing_reef": ("The {s} Reefs", "The {s} Reef Coast")})


# The landforms read from the rock, water, climate and ice
# (world/geosite_landforms.py), and the cenotes of the karst.
_GENERICS.update({"cenote": ("The {s} Cenote", "{s} Cenote", "The Well of {s}"),
                  "karst_towers": ("The {s} Towers", "The {s} Pinnacles", "The {s} Stone Forest"),
                  "blue_hole": ("The {s} Blue Hole", "{s} Blue Hole", "The Great {s} Hole"),
                  "sea_stacks": ("The {s} Stacks", "The {s} Needles", "The Old Men of {s}"),
                  "natural_arch": ("The {s} Arch", "{s} Arch", "The {s} Door"),
                  "tombolo": ("The {s} Tombolo", "{s} Bar", "The {s} Causeway"),
                  "tepui": ("Mount {s}", "{s} Tepui", "The {s} Table"),
                  "inselberg": ("{s} Rock", "The {s} Dome", "Mount {s}"),
                  "mesa_country": ("The {s} Mesas", "{s} Mesa Country", "The {s} Buttes"),
                  "badlands": ("The {s} Badlands", "The {s} Breaks", "{s} Badlands"),
                  "canyon": ("The {s} Canyon", "{s} Gorge", "The {s} Gorge"),
                  "salt_flat": ("The {s} Salt Flat", "{s} Salt Pan", "The {s} Flats"),
                  "moraine": ("The {s} Moraine", "{s} Ridge", "The {s} Moraines"),
                  "drumlins": ("The {s} Drumlins", "{s} Drumlin Field"),
                  "esker": ("The {s} Esker", "{s} Esker", "The {s} Ridge"),
                  "cirque": ("The {s} Cirque", "{s} Cirque", "The {s} Corrie"),
                  "crater_lake": ("{s} Crater Lake", "Lake {s}", "The {s} Crater Lake"),
                  "maar": ("The {s} Maar", "{s} Maar"),
                  "mud_volcano": ("The {s} Mud Volcano", "The {s} Mud Pots", "The {s} Mud Hills")})


# The Underworld's halls, seas, rivers and shafts (world/underworld.py).
_GENERICS.update({"mega_cavern": ("The Halls of {s}", "{s} Cavern", "The Great {s} Cavern", "The {s} Vault"),
                  "rift_chasm": ("The {s} Chasm", "The {s} Rift Halls", "The Deep Cleft of {s}"),
                  "magma_hall": ("The {s} Forge", "The Burning Halls of {s}", "The {s} Furnace"),
                  "aquifer_vault": ("The {s} Cistern", "The Drowned Halls of {s}", "The {s} Vaults"),
                  "underground_sea": ("The {s} Deep", "The Sunless Sea of {s}", "The {s} Underlake"),
                  "underground_river": ("The {s} Underflow", "The Sunken {s}", "The {s} Run", "The Dark {s}"),
                  "mine": ("The {s} Mine", "The {s} Delvings", "The {s} Shafts"),
                  "caldera_vent": ("The {s} Throat", "The {s} Vent")})


#: Where a tongue has its own words for a landform (as its map generics in
#: world/names.py do): the northern tongue's firths, waters and nesses, the
#: desert tongue's ras, the old tongue's maws and horns.
_FAMILY_GENERICS = {
    "vahlen": {"estuary": ("The Firth of {s}", "{s} Firth", "{s} Water"),
               "ria": ("{s} Water", "{s} Inlet"),
               "cirque": ("{s} Corrie", "The {s} Corrie", "The {s} Cirque"),
               "headland": ("{s} Ness", "{s} Head"),
               "isthmus": ("The {s} Neck", "The Isthmus of {s}")},
    "aeloria": {"ria": ("The {s} Reach", "{s} Inlet"),
                "headland": ("Cape {s}", "{s} Point")},
    "qadir": {"estuary": ("The Mouth of {s}", "{s} Estuary"),
              "salt_flat": ("Chott {s}", "The {s} Salt Flat"),
              "headland": ("Ras {s}", "Cape {s}")},
    "shen": {"estuary": ("The {s} Estuary", "{s} Mouth"),
             "headland": ("{s} Point", "Cape {s}")},
    "motu": {"ria": ("{s} Inlet", "{s} Harbour"),
             "headland": ("{s} Point", "Cape {s}")},
    "khorash": {"estuary": ("The {s} Maw", "The Mouth of {s}"),
                "headland": ("The {s} Horn", "{s} Head")},
}


def _doubles(pattern: str, stem: str) -> bool:
    """Whether the stem already holds the pattern's generic word ("fjord" in
    "Skirafjord" for "{s} Fjords")."""
    words = [word.lower() for word in pattern.replace("{s}", " ").split()]
    words = [word[:-1] if word.endswith("s") and not word.endswith("ss") else word
             for word in words if word not in ("the", "of")]
    return any(len(word) > 3 and word in stem.lower() for word in words)


def _patterns(key: str, family: Optional[str]) -> Tuple[str, ...]:
    return (_FAMILY_GENERICS.get(family or "") or {}).get(key) or _GENERICS[key]


def river_stem(name: str) -> str:
    """The river's own word, without the generic its name wraps it in
    ("The Varn", "Varn Water", "The Water of Varn" are all "Varn")."""
    from .names import FAMILIES
    core = str(name or "").strip()
    if core.lower().startswith("the "):
        core = core[4:].strip()
    if " of " in core:
        return core.rsplit(" of ", 1)[1].strip()
    generics = {"river"}
    for spec in FAMILIES.values():
        for word in (spec.get("generic") or {}).get("river") or ():
            generics.add(str(word).lower())
    for word in sorted(generics, key=len, reverse=True):
        if core.lower().endswith(" " + word):
            return core[:-len(word) - 1].strip()
    return core


_COMPOSE_KIND = {
    "volcano": "range", "cave": "range", "coast": "bay", "spring": "river", "vent": "sea",
    "landmark": "range", "glacial": "range",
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
        self.rivers = dict(names.get("rivers") or {})
        self.river_roots = dict((names.get("etymology") or {}).get("rivers") or {})

    def river_name(self, river_id: str) -> Optional[str]:
        name = self.rivers.get(river_id)
        return str(name) if name else None

    def _named_for_river(self, record: Mapping[str, Any], rng) -> Dict[str, Any]:
        """A drowned valley or an estuary named after its river, in the
        river's own tongue: "The Firth of Varn", "Varn Water"."""
        name = self.river_name(str(record.get("river_id") or ""))
        if not name:
            return {}
        roots = self.river_roots.get(record["river_id"]) or {}
        # The river's own word, unless the author has renamed it since.
        stem = str(roots.get("stem") or "") if roots.get("name") == name else ""
        stem = stem or river_stem(name)
        if not stem:
            return {}
        language = roots.get("lang") if roots.get("name") == name else None
        language = language or self._family(int(record["row"]), int(record["col"]))
        patterns = _patterns(record["kind"], language)
        first = int(rng.integers(len(patterns)))
        # "Osk Water" may be the river's own name: the next generic, then.
        tried = (patterns[(first + k) % len(patterns)].format(s=stem) for k in range(len(patterns)))
        full = next((name for name in tried if name.casefold() not in self.taken), None)
        if full is None:
            return {}
        self.taken.add(full.casefold())
        out = {"name": full, "named_for": name}
        if roots.get("name") == name:
            out.update({"name_meaning": roots.get("gloss"), "name_say": roots.get("say"),
                        "name_language": roots.get("lang")})
        return {key: value for key, value in out.items() if value}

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
        from .names import FAMILIES as NAME_FAMILIES, Language, _compose_gloss, installed_tongues
        # A coastal landform's name is drawn for its kind and place, not its
        # number: one more fjord found does not rename every sound after it.
        key = (f"{record['kind']}@{int(record['row'])},{int(record['col'])}"
               if record.get("family") == "coast" else record["id"])
        if record.get("river_id"):
            named = self._named_for_river(record, _rng(self.seed, key, "river-name"))
            if named:
                return named
        family = self._family(int(record["row"]), int(record["col"]))
        rng = _rng(self.seed, key, "name")
        patterns = _patterns(record.get("generic") or record["kind"], family)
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
                        f"{self.seed}:geosite-name:{key}:{attempt}".encode()))
                    # The site supplies its own generic. Draw the same
                    # stem as Language.draft, without decorating it or
                    # finding an exonym for every rejected name. Each
                    # attempt has its own seed, so no later draw moves.
                    bare, parts = language.stem(draw, kind)
                    stem = language.mark(bare).strip()
                    # "Skirafjord Fjords": the stem already says what the
                    # generic says.
                    if not stem or _doubles(pattern, stem):
                        continue
                    full = pattern.format(s=stem)
                    if full.casefold() in self.taken or stem.casefold() in self.taken:
                        continue
                    meaning = _compose_gloss(parts)
                    readable, _ = language.say(stem)
                    self.taken.add(full.casefold())
                    self.taken.add(stem.casefold())
                    return {"name": full, "name_meaning": meaning,
                            "name_say": readable, "name_language": family}
        except (KeyError, ValueError, TypeError, ImportError):
            return {}
        return {}
