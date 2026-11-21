"""Biomes an author defines: a name, a colour, a map symbol and a climate.

An author's biome is a row of the one biome table (world/biomes.py), not a
layer beside it. ``BIOMES`` reserves ``MAX_CUSTOM_BIOMES`` slots at its end,
``custom_1`` onwards, so every reader that names, colours or counts a biome
by its saved number -- every biome map and key, the cell inspector, dossiers,
the Compendium, atlas legends and exports -- reads an author's biome the way
it reads tundra. A world's config (``custom_biomes``) says what each slot
holds; `install` makes the table with those names and colours in its slot
rows and points each slot at the generated biome it behaves like (its *host*:
broadleaf forest, grassland, desert and so on), so the readers that ask what
ground is like -- travel, settlements, the illustrated map's trees, city
ground -- treat it as that.

The classifier assigns a cell to an author's biome where the cell's climate
falls inside the biome's envelope (`assign`): annual, warmest and coldest
temperature, rain, how seasonal the rain is, height, and how wet the soil
stays (the share of the year's evaporative demand it meets). ``priority``
orders an author's biomes among themselves (the higher wins where two
envelopes overlap); ``replaces`` limits which generated biomes it may take
(empty takes any land). Open water, lakes and salt pans are never taken.

Each world reads a table of its own (`BiomeTable`), held in a context
variable rather than the module, so two worlds read at the same moment
never show each other's biomes: the world a route opens
(studio_routes/request.py), a background job's world (world/jobs.py), the
config a build classifies and draws with. A world with no biomes of its own
reads every slot as its placeholder, and nothing is classified into one.
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import os
import re
import threading
from collections.abc import Sequence
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Tuple

import numpy as np

MAX_CUSTOM_BIOMES = 12
SLOT_KEYS = tuple(f"custom_{number}" for number in range(1, MAX_CUSTOM_BIOMES + 1))
SIGNATURE_GROUND_FIELDS = ("signature_base_biome", "signature_base_canopy")
NAME_MAX = 40
DESCRIPTION_MAX = 400

#: The placeholder each empty slot keeps: a name an author never sees on a
#: map (nothing is classified into an empty slot) and a neutral swatch.
PLACEHOLDER_NAMES = tuple(f"Your biome {number}" for number in range(1, MAX_CUSTOM_BIOMES + 1))
PLACEHOLDER_COLOUR = (128, 128, 128)

#: What grows in an author's biome. Each kind names the generated biome it
#: behaves like wherever a reader asks what ground is like (its host), and
#: how much of the canopy the climate would grow it keeps.
KINDS: Dict[str, Tuple[str, float]] = {
    "broadleaf_forest": ("temperate_forest", 1.0),
    "conifer_forest": ("taiga", 1.0),
    "rainforest": ("tropical_rain", 1.0),
    "woodland": ("mediterranean", 0.55),
    "shrubland": ("semi_arid", 0.25),
    "grassland": ("temperate_grass", 0.12),
    "desert": ("hot_desert", 0.03),
    "tundra": ("tundra", 0.08),
    "wetland": ("marsh", 0.35),
    "bare_rock": ("alpine", 0.0),
    "ice": ("ice_cap", 0.0),
}
DEFAULT_KIND = "grassland"

#: The map symbol an author's biome is drawn with in keys and on the
#: illustrated map's stamps.
SYMBOLS = ("none", "broadleaf", "conifer", "palm", "grass", "shrub", "reed",
           "dune", "rock", "snow", "mushroom", "crystal", "flower", "bone")

#: The climate an envelope can bound, each with the range a bound may take.
ENVELOPE: Dict[str, Tuple[float, float]] = {
    "temp_mean_c": (-60.0, 50.0),
    "temp_warmest_c": (-60.0, 60.0),
    "temp_coldest_c": (-80.0, 50.0),
    "rain_mm": (0.0, 12000.0),
    "seasonality": (0.0, 1.0),
    "elevation_m": (-500.0, 10000.0),
    "wetness": (0.0, 1.0),
}

#: The generated biomes a ``replaces`` family names.
FAMILIES: Dict[str, Tuple[str, ...]] = {
    "forest": ("taiga", "temperate_forest", "temperate_rain", "mediterranean",
               "monsoon_forest", "tropical_rain", "swamp", "mangrove"),
    "grassland": ("cold_steppe", "temperate_grass", "savanna", "semi_arid",
                  "tall_grass_prairie", "short_grass_prairie",
                  "flooded_grassland", "montane_grassland"),
    "desert": ("hot_desert", "cold_desert", "polar_desert", "sand_dunes", "semi_arid"),
    "cold": ("tundra", "polar_desert", "ice_cap", "alpine"),
    "wetland": ("marsh", "swamp", "bog", "salt_marsh", "mangrove", "flooded_grassland"),
}

PRIORITY_RANGE = (1, 9)
DEFAULT_PRIORITY = 5
_HEX = re.compile(r"^#?([0-9a-fA-F]{6})$")


def _signature_rule(item: Mapping[str, Any]) -> Dict[str, Any]:
    """Climate-only rows retain their original stored representation."""
    from .ui_text import Text

    mode = item.get("match", "climate")
    if mode == "climate":
        return {}
    if mode not in ("species", "both"):
        raise ValueError(Text("Choose how this biome is placed."))
    species = item.get("signature_species")
    if not isinstance(species, (list, tuple)) or not species or any(
        not isinstance(key, str) or not key for key in species
    ):
        raise ValueError(Text("Choose at least one signature species for this biome."))
    return {"match": mode, "signature_species": list(dict.fromkeys(species))}


def _hex_colour(value: Any) -> Optional[str]:
    match = _HEX.match(str(value or "").strip())
    return "#" + match.group(1).lower() if match else None


def rgb(colour: str) -> Tuple[int, int, int]:
    text = (_hex_colour(colour) or "#808080")[1:]
    return tuple(int(text[i:i + 2], 16) for i in (0, 2, 4))


def _bound(value: Any, lo: float, hi: float) -> Optional[float]:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not np.isfinite(number):
        return None
    return float(min(max(number, lo), hi))


def _envelope(raw: Any) -> Dict[str, Dict[str, Optional[float]]]:
    out = {}
    raw = raw if isinstance(raw, Mapping) else {}
    for name, (lo, hi) in ENVELOPE.items():
        given = raw.get(name)
        given = given if isinstance(given, Mapping) else {}
        low = _bound(given.get("min"), lo, hi)
        high = _bound(given.get("max"), lo, hi)
        if low is not None and high is not None and low > high:
            low, high = high, low
        if low is not None or high is not None:
            out[name] = {"min": low, "max": high}
    return out


def normalise(raw: Any) -> List[Dict[str, Any]]:
    """An author's biomes as the config keeps them, or [] for nothing usable.

    Each keeps its slot (``id``) across edits, so renaming or recolouring a
    biome never moves it to another saved number; one without a slot, or
    whose slot another already holds, takes the first free one. Anything
    past ``MAX_CUSTOM_BIOMES``, nameless, or not an object is dropped.
    """
    if isinstance(raw, str):
        try:
            raw = json.loads(raw) if raw.strip() else []
        except ValueError:
            return []
    if not isinstance(raw, (list, tuple)):
        return []
    rows = []
    taken = set()
    for item in raw:
        if not isinstance(item, Mapping):
            continue
        name = re.sub(r"\s+", " ", str(item.get("name") or "")).strip()[:NAME_MAX]
        if not name:
            continue
        slot = str(item.get("id") or "")
        if slot not in SLOT_KEYS or slot in taken:
            slot = ""
        else:
            taken.add(slot)
        kind = str(item.get("kind") or DEFAULT_KIND)
        symbol = str(item.get("symbol") or "none")
        try:
            priority = int(item.get("priority", DEFAULT_PRIORITY))
        except (TypeError, ValueError):
            priority = DEFAULT_PRIORITY
        replaces = item.get("replaces")
        replaces = [str(family) for family in replaces
                    if str(family) in FAMILIES] if isinstance(replaces, (list, tuple)) else []
        rows.append({
            "id": slot,
            "name": name,
            "colour": _hex_colour(item.get("colour") or item.get("color")) or "#808080",
            "symbol": symbol if symbol in SYMBOLS else "none",
            "kind": kind if kind in KINDS else DEFAULT_KIND,
            "priority": min(max(priority, PRIORITY_RANGE[0]), PRIORITY_RANGE[1]),
            "replaces": sorted(set(replaces), key=list(FAMILIES).index),
            "envelope": _envelope(item.get("envelope")),
            "description": re.sub(r"\s+", " ", str(item.get("description") or "")).strip()[:DESCRIPTION_MAX],
            **_signature_rule(item),
        })
        if len(rows) == MAX_CUSTOM_BIOMES:
            break
    free = [key for key in SLOT_KEYS if key not in taken]
    for row in rows:
        if not row["id"]:
            row["id"] = free.pop(0)
    return rows


def from_config(cfg: Any) -> List[Dict[str, Any]]:
    return normalise(getattr(cfg, "custom_biomes", ()) or ())


def validate_signature_species(specs: Iterable[Mapping[str, Any]],
                               authored: Iterable[Mapping[str, Any]]) -> None:
    rules = [row for row in specs if row.get("signature_species")]
    if not rules:
        return
    from .species_ranges import MAP_SPECIES, is_sea_species
    from .ui_text import Text

    available = {row["id"] for row in (*MAP_SPECIES, *authored) if not is_sea_species(row)}
    for rule in rules:
        if not available.issuperset(rule["signature_species"]):
            raise ValueError(Text("Choose land species available in this world for {biome}.", biome=rule["name"]))


def signature_ids(specs: Iterable[Mapping[str, Any]]) -> Tuple[str, ...]:
    return tuple(sorted({key for row in specs for key in row.get("signature_species", ())}))


def signature_envelopes(cfg: Any) -> Dict[str, Any]:
    """Only the author settings that can affect a signature-biome build."""
    return authored_signatures(from_config(cfg), getattr(cfg, "custom_species", ()))


def authored_signatures(specs: Iterable[Mapping[str, Any]], authored: Any) -> Dict[str, Any]:
    keys = signature_ids(specs)
    if not keys:
        return {}
    from .author_species import normalise as species_records

    return {row["id"]: {field: value for field, value in row["envelope"].items()
                        if field not in ("fertility", "drainage")}
            for row in species_records(authored) if row["id"] in keys}


def signature_masks(specs: Iterable[Mapping[str, Any]], cfg: Any, fields: Mapping[str, np.ndarray], *,
                    mutable: np.ndarray, radius_km: float, plane=None) -> Dict[str, np.ndarray]:
    """Read climate and terrain potential on ground before custom biomes.

    Soil, native realms and biological dependencies are resolved later. Do
    not use them to decide which biome the species' habitat can become.
    """
    from .author_species import normalise as species_records
    from .species_ranges import Habitat, LIVES, species, is_sea_species
    from .ui_text import Text

    authored = species_records(getattr(cfg, "custom_species", ()))
    habitat = Habitat(fields, radius_km=radius_km, plane=plane)
    masks = {}
    users = {}
    for rule in specs:
        keys = rule.get("signature_species")
        if keys:
            mask = masks[rule["id"]] = mutable.copy()
            for key in keys:
                users.setdefault(key, []).append(mask)
    for key, targets in users.items():
        row = species(key, authored=authored)
        if is_sea_species(row):
            raise ValueError(Text("Choose land species for a custom biome."))
        envelope = {name: value for name, value in row.items()
                    if name not in ("fertility", "drainage", "requires")}
        suited = habitat.suitability(envelope) >= LIVES
        for mask in targets:
            mask &= suited
        habitat._memo.pop(key, None)
    return masks


# ---- the biome table, one per world being read ---------------------------
#
# Each world reads its own table: the generated biomes, then its own in the
# reserved slots. The table at work is a context variable, not a module
# global, so two worlds read at once -- a Library preview beside an open
# world, two windows, a build while another world is browsed -- never see
# each other's names, colours or stand-ins. A request (studio.py) and a
# background job (world/jobs.py) each run in a context of their own; the
# world a route opens, a job's world, and the config a build classifies and
# draws with each put that world's table in it. ``biomes.BIOMES``,
# ``BIOME_NAMES``, ``BIOME_COLORS`` and ``BIOME_HOSTS`` are views that read
# the table at work, so every reader that indexes them by saved number reads
# the world it is working for without being handed it.


class BiomeTable:
    """The biome table as one world reads it.

    Immutable once made: rows, names and the colour and host arrays are
    shared by every reader of the world at once, and the arrays refuse
    writes. ``derived`` keeps what a module computes from a table (the
    illustrated map's per-biome tables, the Terran vocabulary) beside it.
    """

    __slots__ = ("specs", "fingerprint", "biomes", "names", "colors", "hosts",
                 "_derived", "_lock")

    def __init__(self, rows: Tuple[Dict[str, Any], ...], fingerprint: str):
        from . import biomes as generated
        self.specs = rows
        self.fingerprint = fingerprint
        by_slot = {row["id"]: row for row in rows}
        table = list(generated.GENERATED_BIOMES)
        hosts = np.arange(len(table), dtype=np.int16)
        for key in SLOT_KEYS:
            row = by_slot.get(key)
            if row is None:
                continue
            index = generated.BIOME_INDEX[key]
            table[index] = (key, row["name"], rgb(row["colour"]))
            hosts[index] = generated.BIOME_INDEX[KINDS[row["kind"]][0]]
        colors = np.array([row[2] for row in table], dtype=np.uint8)
        colors.flags.writeable = False
        hosts.flags.writeable = False
        self.biomes = tuple(table)
        self.names = tuple(row[1] for row in table)
        self.colors = colors
        self.hosts = hosts
        self._derived: Dict[str, Any] = {}
        self._lock = threading.Lock()

    def spec_for(self, index: int) -> Optional[Dict[str, Any]]:
        if not 0 <= int(index) < len(self.biomes):
            return None
        key = self.biomes[int(index)][0]
        return next((row for row in self.specs if row["id"] == key), None)

    def derived(self, key: str, build: Callable[["BiomeTable"], Any]) -> Any:
        """``build(self)``, made once per table and kept with it."""
        held = self._derived.get(key)
        if held is None:
            with self._lock:
                held = self._derived.get(key)
                if held is None:
                    held = self._derived[key] = build(self)
        return held


_LOCK = threading.Lock()
#: Tables already made, by their rows' fingerprint: every request for one
#: world shares one table (and what was derived from it).
_TABLES: Dict[str, BiomeTable] = {}
_TABLES_HELD = 64

#: The table at work and whether a world was chosen for this context (a
#: route's or a job's world), which a config read in passing leaves alone.
_STATE: "contextvars.ContextVar[Optional[Tuple[BiomeTable, bool]]]" = \
    contextvars.ContextVar("cartovox_biome_table", default=None)


def table_for(specs: Iterable[Mapping[str, Any]]) -> BiomeTable:
    """The table a world holding these biomes reads."""
    rows = tuple(normalise(list(specs or ())))
    fingerprint = json.dumps(rows, sort_keys=True)
    held = _TABLES.get(fingerprint)
    if held is not None:
        return held
    with _LOCK:
        held = _TABLES.get(fingerprint)
        if held is None:
            if len(_TABLES) >= _TABLES_HELD:
                _TABLES.pop(next(iter(_TABLES)))
            held = _TABLES[fingerprint] = BiomeTable(rows, fingerprint)
    return held


def generated_table() -> BiomeTable:
    """The table of a world with no biomes of its own: every slot a
    placeholder that nothing is classified into."""
    return table_for(())


def current() -> BiomeTable:
    """The table of the world at work in this context."""
    state = _STATE.get()
    return state[0] if state is not None else generated_table()


def install(specs: Iterable[Mapping[str, Any]], *, chosen: Optional[bool] = None) -> bool:
    """Make these biomes the table of the work in this context; True if it
    changed. Nothing outside this context (another request, job or thread)
    sees it. ``chosen`` marks the context's world as chosen (or not); by
    default it keeps whatever it was."""
    table = table_for(specs)
    state = _STATE.get()
    before = state[0] if state is not None else generated_table()
    keep = state[1] if state is not None else False
    _STATE.set((table, keep if chosen is None else bool(chosen)))
    return table is not before


def install_config(cfg: Any) -> bool:
    """The table of the config at work: a build classifies and draws with it."""
    return install(from_config(cfg))


def adopt_config(cfg: Any) -> bool:
    """A saved config just read takes the table, unless the work in this
    context already has its world (a route's or a job's): reading another
    world's settings in passing never relabels the world being read."""
    state = _STATE.get()
    if state is not None and state[1]:
        return False
    return install_config(cfg)


@contextlib.contextmanager
def installed(specs: Iterable[Mapping[str, Any]], *, chosen: bool = True):
    """These biomes are the table for the work inside, then the one before."""
    token = _STATE.set((table_for(specs), bool(chosen)))
    try:
        yield current()
    finally:
        _STATE.reset(token)


def carried(function: Callable[..., Any]) -> Callable[..., Any]:
    """``function`` reading the table it reads here, wherever it is called.

    A thread starts with a context of its own, so work handed to a pool or
    a job thread would read the generated table; carried, it reads the
    world it was handed over for. Each call sets and restores its own
    thread's context, so one carried function may run on many at once.
    """
    state = _STATE.get()

    def run(*args, **kwargs):
        token = _STATE.set(state)
        try:
            return function(*args, **kwargs)
        finally:
            _STATE.reset(token)

    return run


_WORLD_CACHE: Dict[str, Tuple[int, Tuple[Dict[str, Any], ...]]] = {}


def world_specs(world_dir: str) -> Tuple[Dict[str, Any], ...]:
    """The biomes a saved world's config holds, read once per file change."""
    path = os.path.join(world_dir, "world_config.json")
    try:
        stamp = os.stat(path).st_mtime_ns
    except OSError:
        return ()
    held = _WORLD_CACHE.get(path)
    if held is not None and held[0] == stamp:
        return held[1]
    try:
        with open(path, encoding="utf-8") as handle:
            saved = json.load(handle)
    except (OSError, ValueError):
        saved = {}
    specs = tuple(normalise(saved.get("custom_biomes") if isinstance(saved, dict) else ()))
    _WORLD_CACHE[path] = (stamp, specs)
    return specs


def use_world(world_dir: Optional[str]) -> bool:
    """A saved world's table for the rest of the work in this context (a
    request opening the world): its world from now on."""
    if not world_dir:
        return False
    return install(world_specs(world_dir), chosen=True)


def world_biomes(world_dir: Optional[str]):
    """:func:`installed` for a saved world's folder; for no folder, the
    work inside keeps the table it has."""
    if not world_dir:
        return contextlib.nullcontext(current())
    return installed(world_specs(world_dir))


class _TableRows(Sequence):
    """A row list of the table at work (``biomes.BIOMES``, ``BIOME_NAMES``)."""

    __slots__ = ("_field",)

    def __init__(self, field: str):
        self._field = field

    def _now(self) -> tuple:
        return getattr(current(), self._field)

    def __getitem__(self, index):
        return self._now()[index]

    def __len__(self) -> int:
        return len(self._now())

    def __iter__(self):
        return iter(self._now())

    def __contains__(self, value) -> bool:
        return value in self._now()

    def index(self, value, *args) -> int:
        return self._now().index(value, *args)

    def __eq__(self, other) -> bool:
        if isinstance(other, (list, tuple, _TableRows)):
            return list(self._now()) == list(other)
        return NotImplemented

    __hash__ = None

    # The rows were a plain list before they followed the world at work;
    # callers still join them to lists ("BIOME_NAMES + [...]").
    def __add__(self, other):
        if isinstance(other, (list, tuple, _TableRows)):
            return list(self._now()) + list(other)
        return NotImplemented

    def __radd__(self, other):
        if isinstance(other, (list, tuple)):
            return list(other) + list(self._now())
        return NotImplemented

    def __reduce__(self):
        return (tuple, (self._now(),))

    def __repr__(self) -> str:
        return repr(list(self._now()))


class _TableArray(np.lib.mixins.NDArrayOperatorsMixin):
    """An array of the table at work (``biomes.BIOME_COLORS``, the
    illustrated map's per-biome tables): indexes, converts and computes as
    the array it stands for."""

    __slots__ = ("_pick",)

    def __init__(self, pick: Callable[[BiomeTable], np.ndarray]):
        self._pick = pick

    def _now(self) -> np.ndarray:
        return self._pick(current())

    def __array__(self, dtype=None, copy=None):
        now = self._now()
        if dtype is not None and now.dtype != np.dtype(dtype):
            return now.astype(dtype)
        return now.copy() if copy else now

    def __array_ufunc__(self, ufunc, method, *inputs, **kwargs):
        inputs = tuple(value._now() if isinstance(value, _TableArray) else value
                       for value in inputs)
        return getattr(ufunc, method)(*inputs, **kwargs)

    def __getitem__(self, key):
        return self._now()[key]

    def __len__(self) -> int:
        return len(self._now())

    def __iter__(self):
        return iter(self._now())

    def __getattr__(self, name: str):
        return getattr(self._now(), name)

    def __reduce__(self):
        return (np.array, (self._now(),))

    def __repr__(self) -> str:
        return repr(self._now())


def table_rows(field: str) -> Sequence:
    """A view of one of the table's row lists (``"biomes"`` or ``"names"``)."""
    return _TableRows(field)


def table_array(pick: Callable[[BiomeTable], np.ndarray]) -> Any:
    """A view of an array ``pick`` reads from the table at work."""
    return _TableArray(pick)


def active() -> Tuple[Dict[str, Any], ...]:
    """The biomes the table at work holds."""
    return current().specs


# ---- reading the table --------------------------------------------------

def slot_ids() -> Tuple[int, ...]:
    from .biomes import BIOME_INDEX
    return tuple(BIOME_INDEX[key] for key in SLOT_KEYS)


def unused_ids() -> frozenset:
    """Saved numbers of the slots no biome of the world's holds: readers that
    list every biome (keys, choices, roll tables) leave these out."""
    from .biomes import BIOME_INDEX
    used = {row["id"] for row in current().specs}
    return frozenset(BIOME_INDEX[key] for key in SLOT_KEYS if key not in used)


def listed(index: int) -> bool:
    """Whether a biome number belongs in a list of every biome."""
    return int(index) not in unused_ids()


def spec_for(index: int) -> Optional[Dict[str, Any]]:
    """The author's record for a biome number, or None for a generated one."""
    return current().spec_for(index)


def host_ids(biome_id: Any) -> np.ndarray:
    """Each cell's biome number with an author's biome read as its host."""
    hosts = current().hosts
    ids = np.asarray(biome_id)
    clipped = np.clip(ids.astype(np.int64), 0, len(hosts) - 1)
    return np.where((ids >= 0) & (ids < len(hosts)), hosts[clipped], ids).astype(ids.dtype)


def host_key(key: str) -> str:
    """A biome key with an author's biome read as its host's key."""
    from .biomes import BIOME_INDEX
    index = BIOME_INDEX.get(key)
    if index is None:
        return key
    table = current()
    return table.biomes[int(table.hosts[index])][0]


#: How each kind reads in a sentence.
KIND_WORDS = {
    "broadleaf_forest": "broadleaf forest", "conifer_forest": "conifer forest",
    "rainforest": "rainforest", "woodland": "open woodland", "shrubland": "shrubland",
    "grassland": "grassland", "desert": "desert", "tundra": "tundra",
    "wetland": "wetland", "bare_rock": "bare rock", "ice": "ice",
}

#: Each envelope bound in a sentence, with its unit.
_ENVELOPE_WORDS = {
    "temp_mean_c": ("a mean year of {low} to {high} °C", "a mean year above {low} °C",
                    "a mean year below {high} °C"),
    "temp_warmest_c": ("a warmest month of {low} to {high} °C", "a warmest month above {low} °C",
                       "a warmest month below {high} °C"),
    "temp_coldest_c": ("a coldest month of {low} to {high} °C", "a coldest month above {low} °C",
                       "a coldest month below {high} °C"),
    "rain_mm": ("{low} to {high} mm of rain a year", "more than {low} mm of rain a year",
                "less than {high} mm of rain a year"),
    "seasonality": ("rain {low} to {high} seasonal", "rain at least {low} seasonal",
                    "rain at most {high} seasonal"),
    "elevation_m": ("ground {low} to {high} m high", "ground above {low} m",
                    "ground below {high} m"),
    "wetness": ("soil {low} to {high} wet", "soil at least {low} wet", "soil at most {high} wet"),
}


def _figure(name: str, value: float) -> str:
    if name in ("seasonality", "wetness"):
        return f"{round(100 * value)}%"
    return f"{value:,.0f}"


def envelope_words(envelope: Mapping[str, Mapping[str, Optional[float]]]) -> List[Any]:
    """Each bound an envelope sets, as a translatable phrase."""
    from .ui_text import Text
    out = []
    for name, (both, above, below) in _ENVELOPE_WORDS.items():
        bounds = (envelope or {}).get(name) or {}
        low, high = bounds.get("min"), bounds.get("max")
        if low is not None and high is not None:
            out.append(Text(both, low=_figure(name, low), high=_figure(name, high)))
        elif low is not None:
            out.append(Text(above, low=_figure(name, low)))
        elif high is not None:
            out.append(Text(below, high=_figure(name, high)))
    return out


def reading(index: int) -> Optional[Dict[str, Any]]:
    """What the cell inspector and a biome's dossier say of an author's
    biome: what it is, the climate it was drawn in, and the author's words."""
    from .ui_text import Joined, Text
    spec = spec_for(index)
    if spec is None:
        return None
    bounds = envelope_words(spec["envelope"]) if spec.get("match") != "species" else []
    kind = Text(KIND_WORDS[spec["kind"]])
    if spec.get("signature_species") and bounds:
        why = Text("{name} is a biome of your own, {kind}, drawn where its signature species can all live and the climate has {bounds}.",
                   name=spec["name"], kind=kind, bounds=Joined(bounds, ", "))
    elif spec.get("signature_species"):
        why = Text("{name} is a biome of your own, {kind}, drawn where its signature species can all live.",
                   name=spec["name"], kind=kind)
    elif bounds:
        why = Text("{name} is a biome of your own, {kind}, drawn where the climate has {bounds}.",
                   name=spec["name"], kind=kind, bounds=Joined(bounds, ", "))
    else:
        why = Text("{name} is a biome of your own, {kind}, drawn wherever it may replace the generated biomes.",
                   name=spec["name"], kind=kind)
    return {"kind": spec["id"], "name": spec["name"], "why": why,
            "description": spec["description"], "symbol": spec["symbol"],
            "colour": spec["colour"]}


def host_name(name: str) -> str:
    """A biome's name with an author's biome read as its host's name, for
    readers that go by the words (a city plan's arid or cold ground)."""
    from .biomes import BIOME_INDEX
    table = current()
    for row in table.specs:
        if row["name"] == name:
            return table.names[int(table.hosts[BIOME_INDEX[row["id"]]])]
    return name


# ---- the classifier's step ----------------------------------------------

def envelope_mask(envelope: Mapping[str, Mapping[str, Optional[float]]],
                  fields: Mapping[str, np.ndarray], shape) -> np.ndarray:
    """Cells whose climate lies inside every bound an envelope sets."""
    inside = np.ones(shape, dtype=bool)
    for name, bounds in (envelope or {}).items():
        value = fields.get(name)
        if value is None:
            continue
        value = np.asarray(value, dtype=float)
        if bounds.get("min") is not None:
            inside &= value >= float(bounds["min"])
        if bounds.get("max") is not None:
            inside &= value <= float(bounds["max"])
    return inside


def assign(out: np.ndarray, mutable: np.ndarray, specs: Iterable[Mapping[str, Any]],
           fields: Mapping[str, np.ndarray], *,
           signature_masks: Optional[Mapping[str, np.ndarray]] = None) -> Tuple[np.ndarray, np.ndarray]:
    """Author's biomes over the generated ones, and each cell's canopy share.

    ``fields`` holds the climate an envelope reads, by `ENVELOPE` name.
    A biome takes the ``mutable`` cells inside its envelope whose generated
    biome its ``replaces`` families allow, the higher ``priority`` winning
    where two overlap (the later in the list on a tie). The second array is
    the share of the climate's canopy each cell keeps (1 where nothing
    changed).

    A biome's signature mask is the intersection of its species' potential
    habitats on the generated ground. Rules can also require a climate envelope.
    """
    from .biomes import BIOME_INDEX
    base = np.asarray(out, dtype=np.int16)
    result = base.copy()
    canopy = np.ones(base.shape, dtype=float)
    rows = [row for row in normalise(list(specs or ()))]
    if not rows:
        return result, canopy
    mutable = np.asarray(mutable, dtype=bool)
    signature_masks = {} if signature_masks is None else signature_masks
    order = sorted(range(len(rows)), key=lambda i: (rows[i]["priority"], i))
    for i in order:
        row = rows[i]
        if row.get("match") == "species":
            cells = mutable.copy()
        else:
            cells = mutable & envelope_mask(row["envelope"], fields, base.shape)
        if row.get("signature_species"):
            cells &= signature_masks[row["id"]]
        if row["replaces"]:
            allowed = [BIOME_INDEX[key] for family in row["replaces"]
                       for key in FAMILIES[family] if key in BIOME_INDEX]
            cells &= np.isin(base, allowed)
        if not cells.any():
            continue
        result[cells] = BIOME_INDEX[row["id"]]
        canopy[cells] = KINDS[row["kind"]][1]
    return result, canopy


def coverage(biome_id: np.ndarray, land: Optional[np.ndarray] = None,
             area: Optional[np.ndarray] = None) -> List[Dict[str, Any]]:
    """How much ground each of the world's biomes took, for the editor."""
    from .biomes import BIOME_INDEX
    ids = np.asarray(biome_id)
    held = np.ones(ids.shape, dtype=bool) if land is None else np.asarray(land, dtype=bool)
    weights = np.ones(ids.shape, dtype=float) if area is None else np.broadcast_to(
        np.asarray(area, dtype=float), ids.shape)
    total = float(weights[held].sum()) or 1.0
    out = []
    for row in current().specs:
        cells = held & (ids == BIOME_INDEX[row["id"]])
        out.append({"id": row["id"], "name": row["name"],
                    "cells": int(cells.sum()),
                    "land_share": round(float(weights[cells].sum()) / total, 4)})
    return out


# ---- a saved world's rules and biomes -------------------------------------

def _setting_label(name: str) -> str:
    """A rule's name as the Advanced sheet shows it."""
    from .config import CONFIG
    from .setting_help import option_label, unit_for
    return option_label(name, unit_for(name, getattr(CONFIG, name)))


def rules_reading(world_dir: str) -> Dict[str, Any]:
    """A saved world's rules (world/config.py RULE_FIELDS), Earth's, and its
    own biomes with the ground each took, for the rules panel."""
    from .config import CONFIG, LIMITS, RULE_FIELDS, load_saved_config
    from .manifest import read_json
    from .species_ranges import MAP_SPECIES, is_sea_species
    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    cfg, _report = load_saved_config(saved)
    covered: List[Dict[str, Any]] = []
    path = os.path.join(world_dir, "world_data.npz")
    # The ground each took, counted against this world's own table.
    with world_biomes(world_dir):
        if os.path.exists(path) and active():
            try:
                with np.load(path, allow_pickle=False) as data:
                    if "biome_id" in data.files:
                        land = data["land"] if "land" in data.files else None
                        covered = coverage(data["biome_id"], land)
            except (OSError, ValueError, KeyError):
                covered = []
    return {
        "rules": {name: getattr(cfg, name) for name in RULE_FIELDS},
        "earth": {name: getattr(CONFIG, name) for name in RULE_FIELDS},
        "limits": {name: list(LIMITS[name]) for name in RULE_FIELDS if name in LIMITS},
        "labels": {name: _setting_label(name) for name in RULE_FIELDS},
        "custom_biomes": [dict(row) for row in from_config(cfg)],
        "custom_species": list(cfg.custom_species),
        "coverage": covered,
        "max_custom_biomes": MAX_CUSTOM_BIOMES,
        "signature_species": [{"id": row["id"], "name": row["name"], "author": author}
                              for group, author in ((MAP_SPECIES, False), (cfg.custom_species, True))
                              for row in group if not is_sea_species(row)],
    }


def rules_plan(world_dir: str, rules: Any, custom: Any, *, wildlife=None,
               incoming_species=None) -> Dict[str, Any]:
    """The settings applying these rules and biomes to a saved world writes.

    ``rules`` is ``{field: value}`` over RULE_FIELDS (anything else is
    refused); ``custom`` the whole list of the world's own biomes, or None
    to keep them. ValueError when nothing would change.
    """
    from .config import RULE_FIELDS, _coerce_config_value, clamp_field, load_saved_config
    from .manifest import read_json
    from .ui_text import Text
    saved = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    if not saved:
        raise ValueError(Text("This world has no saved configuration to rebuild from"))
    cfg, _report = load_saved_config(saved)
    fields: Dict[str, Any] = {}
    rules = rules if isinstance(rules, Mapping) else {}
    unknown = sorted(str(name) for name in rules if name not in RULE_FIELDS)
    if unknown:
        raise ValueError(Text("These are not rules of the world: {names}", names=", ".join(unknown)))
    for name, raw in rules.items():
        value, _clamped = clamp_field(name, _coerce_config_value(name, raw, getattr(cfg, name)))
        if value != getattr(cfg, name):
            fields[name] = value
    previous = from_config(cfg)
    rows = previous if custom is None else normalise(custom)
    species = cfg.custom_species
    if incoming_species is not None:
        from .author_species import normalise as species_records

        if not isinstance(incoming_species, list):
            raise ValueError(Text("The world’s saved settings could not be read."))
        existing = {row["id"] for row in species}
        additions = [row for row in incoming_species if not isinstance(row, Mapping) or row.get("id") not in existing]
        if additions:
            species = species_records([*species, *additions])
            fields["custom_species"] = species
    if wildlife is not None:
        from .author_species import mode, normalise as species_records

        species = species_records(wildlife.get("species"))
        if authored_signatures(rows, species) == authored_signatures(rows, cfg.custom_species):
            raise ValueError(Text("Save this edit in the species editor."))
        fields.update(custom_species=species, ecosystem_mode=mode(wildlife.get("ecosystem_mode")))
    validate_signature_species(rows, species)
    if rows != previous:
        fields["custom_biomes"] = rows
    if not fields:
        raise ValueError(Text("These rules and biomes are already the world’s."))
    return {"fields": fields, "changed": sorted(fields)}
