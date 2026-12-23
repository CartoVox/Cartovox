"""Living History's engine: years of politics over an already-solved world.

Each tick is one year. The ground does not change -- no terrain, climate or
river is re-simulated -- but the people on it do. A tick:

1. **Weather of the year.** Every climate zone (a tile about 1,500 km on a
   side) draws a rainfall anomaly that carries a little into the next year,
   so droughts run in spells; each parcel adds its own. The swing is scaled
   by the parcel's inferred rain variability (``history_ground``: drier and
   more seasonal ground swings harder), and the harvest follows it.
2. **Food.** A parcel feeds its people from what its ground grows that year,
   and from its fisheries, herds and the wild (``history_wild``) with the
   hands the fields do not employ -- more of them in a bad year, so a fishing
   or herding country weathers a failed harvest better. Connected regions of
   one realm pool harvest and absolute parcel stocks; unmet need causes
   scenario famine deaths. Food never crosses an unrecorded sea gap or a
   foreign-controlled corridor just because two parcels share a flag.
3. **Treasury.** Revenue is people times trade (harbours, rivers, markets,
   the resources the ground holds, roads); upkeep takes most of it, war takes
   more. The treasury is counted in years of revenue.
4. **Strength.** Fighting strength grows with people (a little less than in
   proportion), treasury and stability. Capital support fades with controlled
   parcel-network cost, with discounts only on recorded route edges. Local
   frontier residents provide a defence floor even without a capital path.
5. **Stability** drifts toward what the realm can bear: lower when it is
   large and far-flung, after famine, plague, a lost war or a succession
   crisis; higher in peace and plenty.
6. **Pressures trip events**, using scenario rates rather than empirically
   calibrated hazards (see ``history_health``): plague emerging where people
   and trade are densest and spreading along roads and sea lanes; secession
   of a far, unhappy province; collapse of a realm that cannot hold; war
   between neighbours where one is strong and the other weak, hungry or
   divided; settlers taking unclaimed ground when the farmland is full;
   roads built by rich, settled realms; towns growing, and towns abandoned
   when the country around them empties.
7. **Eras.** Every hundred years -- a Chronicle era -- a realm at peace, in
   order and trading takes a step of technology, or learns one from a
   neighbour ahead of it, which raises its yields; and a town whose country
   lived by its fisheries, herds or the wild that era is told so.

The author's pins (``history_pins``) are hard constraints applied where the
outcome is decided; every time one changes what would have happened, the
event says so.

Determinism: every year draws from its own stream,
``sha256((seed, "living-history/<variant>/<year>"))`` -- the pattern
``world/names.py`` uses -- so the same world, pins and settings give the
same log, a run resumed from a checkpoint matches one that never stopped, and
lengthening a run does not change the years it already had.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

import numpy as np

from . import history_events as ev
from .history_years import PIN_FIELDS, settle
from .history_ground import HARBOUR_TRADE, Ground, gc_km
from .measurements import LAND_BASIS as MEASURED_LAND_BASIS
from .population import LABOUR_YIELD, reference_population
from .history_reach import ROAD_DISCOUNT, graph as reach_graph, shortest_paths, distance_text as reach_text

#: 15: fisheries, herds and foraging feed people beyond the fields, and
#: realms gain technology era by era (world/history_wild.py).
#: 16: an event's causes cite the earlier events they name (``events``), so
#: the Chronicle can say what led to what; a plague keeps its toll (``deaths``)
#: so an era can be named for a great mortality.
ENGINE_VERSION = 16
TEMPOS = {"calm": 0.6, "steady": 1.0, "turbulent": 1.6}
TEMPO_LABELS = {"calm": "Calm", "steady": "Steady", "turbulent": "Turbulent"}
SPAN_MIN, SPAN_MAX = 100, 600

#: Strength fades by e every REACH_KM from the capital (about half per 1,000 km).
REACH_KM = 1400.0
#: Pre-modern intrinsic growth, per year, when food is plentiful.
GROWTH_RATE = 0.010
#: Fixed parcel storage ceiling, as years of its scenario population capacity.
GRANARY_YEARS = 0.6
#: Food every province holds at the start, as years of its people's need.
START_STORE_YEARS = 0.25
#: How much a zone's rainfall anomaly carries into the next year.
DROUGHT_PERSISTENCE = 0.45
#: Hazards, per year, before the tempo scales them.
WAR_BASE = 0.008
SUCCESSION_HAZARD = 0.012
PLAGUE_HAZARD = 0.011
SECESSION_BASE = 0.06
COLLAPSE_BASE = 0.18
EXPANSION_BASE = 0.04
ROAD_BASE = 0.02
TOWN_GROWTH_BASE = 0.01
#: A town grows into a regional centre once its country holds this many times
#: the people it held when the town began: at the start of the run for a town
#: of the saved world, at its founding for a town founded since.
TOWN_GROWTH_FACTOR = 1.35
ABANDON_BASE = 0.12
#: A year's hunger is a famine once it kills this share of one province's
#: people, however few that is of the realm's.
FAMINE_LOCAL_SHARE = 0.015
#: How many years a famine, recorded lean year or plague leaves a realm looking weak to its
#: neighbours.
OPENING_YEARS = 4
#: A famine opens a realm to its neighbours in proportion to its toll: one
#: that killed this share of the realm's people in a year gives the full
#: opening (war on the realm 2.5 times as likely), one that killed a tenth
#: of it a tenth of that, and one under FAMINE_OPENING_FLOOR none.
FAMINE_OPENING_SHARE = 0.01
#: A famine that killed less than this share of the realm's people in its
#: worst year leaves no opening at all, and no war names it. Famine years are
#: bimodal -- one hungry province of a large realm (a thousandth of a percent
#: of it, or less) or the realm's own harvest failing (3% and more) -- and
#: below 0.1% a famine gave under a tenth of a war's chance while a quarter
#: to a half of the wars that named a famine named one of these (cross-output
#: audit 3, finding 13; probes/history3_famine_floor.py). A year's hunger
#: under it costs the realm no stability either, so it brings no collapse or
#: secession on and none names it among its shocks: under the floor famines
#: took a thousandth of the stability a run's famines took, owed no collapse
#: and 0.006 of 8-9 expected secession attempts a run, yet one in five
#: secessions that named a famine named one of these
#: (probes/history3_unrest_famines.py). Hunger over it that is no famine
#: (under FAMINE_LOCAL_SHARE in every province) is a lean year: it shakes
#: the realm by its toll as a famine does, and is told and named as one is.
FAMINE_OPENING_FLOOR = 0.001
#: The war hazard's hunger term is 1 + this times the strongest annual hunger opening.
FAMINE_OPENING_WEIGHT = 1.5
#: Hunger on unclaimed ground is told by one event for each span of this many
#: years of the run that has any: no realm records a famine there, and its
#: provinces feed alone, so some of them go hungry in most years.
UNCLAIMED_HUNGER_YEARS = 10
#: The run's hunger deaths (half the food ledger's unmet need), and the part
#: each kind of event tells: realms' famines, realms' lean years (hunger
#: under the famine threshold in every province that killed
#: FAMINE_OPENING_FLOOR of the realm or more), the hunger events on
#: unclaimed ground, and none, for a realm's year of hunger under both.
HUNGER_LEDGER = {"total": 0.0, "in_famines": 0.0, "in_lean_years": 0.0, "unclaimed": 0.0,
                 "under_threshold": 0.0}
#: Food beyond the fields (world/history_wild.py): what one pair of hands
#: the fields do not employ gets a year from the water, the herds and the
#: wild, in person-years, up to the parcel's ceiling for each. Hands go to
#: the best-paid first; in a bad year the hands of the failed fields join them.
FISH_YIELD = 1.3
HERD_YIELD = 1.2
FORAGE_YIELD = 1.0
#: In a year the harvest fails, the failed fields' hands can take from the
#: water and the herds up to this share of their ceiling, for a harvest lost
#: entirely (in proportion for less): boats borrowed, herds eaten into.
HARD_YEAR_REACH = 0.5
#: How much a year's catch varies about normal, zone by zone, on its own
#: random stream: the sea does not fail with the rain.
FISH_CV = 0.12
#: A year's herds and wild food follow its rain more gently than its crops.
HERD_RAIN_POWER, HERD_RANGE = 0.5, (0.5, 1.15)
FORAGE_RAIN_POWER, FORAGE_RANGE = 0.4, (0.6, 1.1)
#: A run is judged in eras of this many years -- the Chronicle's eras
#: (living_history.ERA_YEARS) -- for each realm's technology and each town's
#: livelihood.
ERA_YEARS = 100
#: A town lives by its fisheries, herds or the wild once its country drew
#: this share of its food from one of them over an era.
LIVELIHOOD_SHARE = 0.25
#: Each step of a realm's technology raises its fields' ceiling by this share,
#: and its fisheries' and herds' by the second; there are at most TECH_MAX.
TECH_FIELD_GAIN = 0.08
TECH_WILD_GAIN = 0.05
TECH_MAX = 5
#: An era's score (peace, order and trade) at which a realm makes a step of
#: its own, and at which it learns one from a neighbour already ahead: about
#: the 75th and 25th percentiles of realms' eras on a 720x360 test world, so
#: a few lead and most follow a step behind.
TECH_SCORE = 0.66
TECH_LEARN_SCORE = 0.56
#: What each step is, by what the realm lives by.
TECH_STEPS = {
    "farms": ("heavier ploughs", "a rotation of its fields", "water mills", "manured and drained fields",
              "new crops brought from abroad"),
    "fisheries": ("larger boats", "better nets and weirs", "salting and drying the catch",
                  "fishing fleets that stay out for weeks", "the deep-water banks"),
    "herds": ("better breeds", "winter fodder", "the seasonal round of the pastures", "wells along the grazing",
              "cheese and salted meat that keep through the year"),
}
SOURCE_NAMES = ("farms", "fisheries", "herds", "foraging")
#: Ground and shares of it are the history parcels', which leave lakes out,
#: as the lore's realm territory shares do (measurements.LAND_BASIS).
LAND_BASIS = MEASURED_LAND_BASIS


@dataclass(frozen=True)
class RunParams:
    start_year: int = 0
    span: int = 400
    tempo: str = "steady"
    variant: int = 0

    @classmethod
    def read(cls, value: Mapping[str, Any]) -> "RunParams":
        try:
            span = int(value.get("span", 400))
            start = int(value.get("start_year", 0) or 0)
            variant = int(value.get("variant", 0) or 0)
        except (TypeError, ValueError):
            raise ValueError("Span, start year and variant are whole numbers") from None
        if not SPAN_MIN <= span <= SPAN_MAX:
            raise ValueError(f"A history runs {SPAN_MIN} to {SPAN_MAX} years")
        if abs(start) > 100_000:
            raise ValueError("The start year is out of range")
        if not 0 <= variant <= 9999:
            raise ValueError("The variant is between 0 and 9999")
        tempo = str(value.get("tempo") or "steady")
        if tempo not in TEMPOS:
            raise ValueError(f"Tempo is one of {', '.join(TEMPOS)}")
        return cls(start, span, tempo, variant)

    def as_dict(self) -> Dict[str, Any]:
        return {"start_year": self.start_year, "span": self.span, "tempo": self.tempo, "variant": self.variant}


def year_rng(seed: int, variant: int, year: int, stream: str = "") -> np.random.Generator:
    from .names import _stable_hash
    label = f"living-history/{variant}/{year}" + (f"/{stream}" if stream else "")
    return np.random.default_rng(_stable_hash((int(seed), label)) % (2 ** 31))


def _era_marks() -> Dict[str, float]:
    """What an era of a realm's years adds up to, for its technology."""
    return {"years": 0, "stability": 0.0, "war_years": 0, "openness": 0.0}


def _note_event(note: Sequence[Any]) -> Optional[str]:
    """The id of the event a realm note was told by, if it has one."""
    return note[3] if len(note) > 3 and isinstance(note[3], str) else None


class Stopped(RuntimeError):
    """The run was asked to stop; the last checkpoint holds its progress."""


# ---------------------------------------------------------------------------
# The engine
# ---------------------------------------------------------------------------

class Engine:
    def __init__(self, ground: Ground, seed: int, params: RunParams,
                 pins: Sequence[Mapping[str, Any]] = (), roads: Optional[Sequence[Mapping[str, Any]]] = None,
                 namer: Optional[ev.HistoryNamer] = None) -> None:
        self.g = ground
        self.seed = int(seed)
        self.params = params
        self.tempo = TEMPOS[params.tempo]
        P = ground.count
        self.P = P
        # Static pair arrays for vectorised frontier work.
        pairs = sorted(set(ground.edge_cells) | set(getattr(ground, "land_route_links", ())))
        self.adj_a = np.asarray([a for a, _ in pairs], np.int64)
        self.adj_b = np.asarray([b for _, b in pairs], np.int64)
        sea = sorted({(min(a, b), max(a, b)) for a in range(P) for b in ground.sea_links[a]})
        self.sea_a = np.asarray([a for a, _ in sea], np.int64)
        self.sea_b = np.asarray([b for _, b in sea], np.int64)
        self.zones = np.unique(ground.zone)
        self.zone_index = np.searchsorted(self.zones, ground.zone)
        self.namer = namer or ev.HistoryNamer(seed, self._world_names())
        self.pins = [dict(pin) for pin in pins]
        self._setup_state(ground.recorded_routes if roads is None else roads)
        # The world's own political scale. The simulation grew its realms as
        # far as its settings let a realm reach, so the distance at which the
        # realms it drew already govern comfortably, and how many provinces a
        # typical one holds, are what a realm here can bear; a run measures
        # overstretch against them instead of against Earth's distances.
        self._refresh()
        owned = self.owner >= 0
        held = self.dcap[owned & np.isfinite(self.dcap)]
        self.comfort_km = float(np.clip(np.percentile(held, 75), 450.0, 2600.0)) if held.size else 1100.0
        self.reach_km = max(REACH_KM, 1.3 * self.comfort_km)
        counts = np.bincount(self.owner[owned], minlength=len(self.realms))
        counts = counts[counts > 0]
        self.typical_parcels = float(max(6.0, 2.0 * np.median(counts))) if counts.size else 6.0

    # -- state ---------------------------------------------------------

    def _world_names(self) -> List[str]:
        return [row["name"] for row in self.g.realms] + [row["name"] for row in self.g.settlements]

    def _setup_state(self, roads: Sequence[Mapping[str, Any]]) -> None:
        g, P = self.g, self.P
        value_to_index = {row["value"]: i for i, row in enumerate(g.realms)}
        self.owner = np.asarray([value_to_index.get(int(v), -1) for v in g.initial_owner], np.int32)
        # Who held what at the start; the change log (self.changes) says the rest.
        self.start_owner = self.owner.copy()
        rng = year_rng(self.seed, self.params.variant, self.params.start_year - 1)
        # Keep the political random stream independent of this population rule.
        rng.uniform(0.72, 0.86, P)
        rng.uniform(0.25, 0.45, P)
        self.pop, self.population_evidence = reference_population(g, roads=roads)
        # Every province is lived on, claimed or not, and starts with a
        # quarter-year of food. Unclaimed ones used to start with none and
        # starved in the first lean year: a loss of the run's start, not of
        # anything the model says about unclaimed ground, which stores food
        # like any other once the run is under way.
        self.food_store = START_STORE_YEARS * self.pop
        # Food beyond the fields, a normal year's ceiling per parcel; none on
        # a ground nobody measured (history_wild.measure).
        self.fish, self.herds, self.forage = (
            np.asarray(getattr(g, name, np.zeros(P)), np.float64) for name in ("fish", "herds", "forage"))
        self.fish_year = np.ones(P)
        self.last_extra = np.zeros((len(SOURCE_NAMES) - 1, P))
        self.last_normal = np.zeros(P)
        # Each source's food per parcel over the era so far (SOURCE_NAMES).
        self.era_food = np.zeros((len(SOURCE_NAMES), P))
        self.peak = self.pop.copy()
        self.initial_pop = self.pop.copy()
        self.heritage = self.owner.copy()
        self.held_since = np.full(P, self.params.start_year - 200, np.int32)
        self.anom = np.zeros(len(self.zones))
        self.year = self.params.start_year - 1
        self.realms: List[Dict[str, Any]] = []
        names_by_id = {row["id"]: row["name"] for row in g.realms}
        for i, row in enumerate(g.realms):
            parcels = np.flatnonzero(self.owner == i)
            capital = self._capital_for(row, parcels)
            self.realms.append({
                "index": i, "id": row["id"], "name": row["name"], "family": row.get("family"),
                "culture_id": row.get("culture_id"), "capital": capital,
                "founded": None, "ended": None if parcels.size else self.params.start_year,
                "origin": "world", "parent": None,
                "treasury": 1.5, "stability": float(rng.uniform(0.55, 0.75)),
                "weariness": 0.0, "last_war": -10_000, "busy": -1,
                "rivals": sorted(r for r in row.get("rivals") or [] if isinstance(r, str)),
                "disputes": [str(d) for d in row.get("disputes") or [] if isinstance(d, str)],
                "allies": sorted(r for r in row.get("allies") or [] if isinstance(r, str)),
                "political_sources": dict(row.get("political_sources") or {}),
                "food": [], "notes": [], "famine_year": None, "famine_tolls": [], "lean_year": None,
                "plague_year": None, "lost_war_year": None, "crisis_year": None,
                "too_small": not parcels.size, "technology": 0, "era": _era_marks(),
            })
            # Rivals and allies in the lore are names or ids; keep ids.
        self.capitals: List[List[int]] = [[self.params.start_year, i, int(row["capital"])]
                                          for i, row in enumerate(self.realms) if row["capital"] >= 0]
        by_name = {row["name"].casefold(): row["id"] for row in g.realms}
        for realm in self.realms:
            realm["rivals"] = sorted({by_name.get(str(r).casefold(), r) for r in realm["rivals"]} & set(names_by_id))
            realm["allies"] = sorted({by_name.get(str(r).casefold(), r) for r in realm["allies"]} & set(names_by_id))
        # Settlements: alive at the start, each in its parcel.
        self.towns: List[Dict[str, Any]] = []
        self.parcel_of_town: Dict[int, int] = {}
        for parcel, members in enumerate(g.towns):
            for i in members:
                self.parcel_of_town[i] = parcel
        for i, row in enumerate(g.settlements):
            parcel = self.parcel_of_town.get(i, -1)
            heritage = int(self.owner[parcel]) if parcel >= 0 else -1
            self.towns.append({
                "index": i, "id": row["id"], "name": row["name"], "names": [[None, row["name"]]],
                "tier": int(row["tier"]), "start_tier": int(row["tier"]),
                "parcel": parcel, "lon": row["lon"], "lat": row["lat"],
                "alive": parcel >= 0, "founded": None, "ended": None, "origin": "world",
                "family": self.realms[heritage]["family"] if heritage >= 0 else None,
                "port": bool(row.get("port")), "history": [],
            })
        self._set_harbours()
        # Roads: each a chain of parcels; an edge between two parcels on one.
        self.roads: List[Dict[str, Any]] = []
        self.road_edges: Dict[Tuple[int, int], int] = {}
        self._road_cache: Dict[str, Any] = {}
        for row in roads:
            self._add_road(row.get("name") or "an old road", row.get("parcels") or [], None,
                           row.get("line") or [], kind=row.get("kind") or "road", source=row.get("id"),
                           edge_km=row.get('edge_km'))
        self.changes: List[List[int]] = []
        self.events: List[Dict[str, Any]] = []
        self.plagues: List[Dict[str, Any]] = []
        self.pin_state = {pin["id"]: {"forced": 0, "events": [], "status": "held", "reason": ""}
                          for pin in self.pins}
        self.stats: Dict[str, Any] = {"year": [], "realms": [], "max_share": [], "population": [],
                                            "transfers": [], "food_budget": [],
                                            "hunger_deaths": dict(HUNGER_LEDGER)}
        self.stats['initial_population'] = float(self.initial_pop.sum())
        self.transfers_this_year = 0
        self.dcap = np.full(P, np.inf)
        self._dirty: Set[int] = set(range(len(self.realms)))
        self._road_comp = None
        self._road_owner = None
        self._reach_graph = None
        self.land_km2 = float(g.area.sum())

    def _capital_for(self, row: Mapping[str, Any], parcels: np.ndarray) -> int:
        if not parcels.size:
            return -1
        wanted = str(row.get("capital") or "").casefold()
        for parcel in parcels.tolist():
            for i in self.g.towns[parcel]:
                if self.g.settlements[i]["name"].casefold() == wanted:
                    return int(parcel)
        return int(parcels[np.argmax(self.pop[parcels] if hasattr(self, "pop") else self.g.capacity[parcels])])

    # -- small helpers -------------------------------------------------

    def alive(self, r: int) -> bool:
        return r >= 0 and self.realms[r]["ended"] is None

    def parcels_of(self, r: int) -> np.ndarray:
        return np.flatnonzero(self.owner == r)

    def realm_name(self, r: int) -> str:
        return self.realms[r]["name"] if r >= 0 else "no one"

    def seat_name(self, parcel: int) -> str:
        best = None
        for i in self.g.towns[parcel] if parcel >= 0 else []:
            town = self.towns[i]
            if town["alive"] and (best is None or town["tier"] < best["tier"]):
                best = town
        for town in self.towns[len(self.g.settlements):]:
            if town["parcel"] == parcel and town["alive"] and best is None:
                best = town
        return best["name"] if best else ""

    def _set_harbours(self) -> None:
        """A parcel has a harbour while a port town stands in it.

        The saved world's ports open the run's harbours; one closes with the
        last port town in its parcel, abandoned or sacked, and reopens if a pin
        refounds it. A town founded during the run stands at its parcel's
        centre, not on a known shore, and opens none.
        """
        harbour = np.zeros(self.P, bool)
        for town in self.towns:
            if town["alive"] and town.get("port") and town["parcel"] >= 0:
                harbour[town["parcel"]] = True
        self.harbour = harbour

    def harbour_towns(self, parcels: np.ndarray) -> int:
        """How many port towns stand in these parcels."""
        held = set(np.asarray(parcels, np.int64).tolist())
        return sum(1 for town in self.towns
                   if town["alive"] and town.get("port") and town["parcel"] in held)

    def _end_town(self, town: Dict[str, Any], year: int, how: str) -> None:
        town["alive"] = False
        town["ended"] = year
        town["history"].append([year, how, town["name"]])
        self._set_harbours()

    def seat_town(self, parcel: int) -> Optional[Dict[str, Any]]:
        candidates = [self.towns[i] for i in self.g.towns[parcel]] if parcel >= 0 else []
        candidates += [t for t in self.towns[len(self.g.settlements):] if t["parcel"] == parcel]
        alive = [t for t in candidates if t["alive"]]
        return min(alive, key=lambda t: (t["tier"], t["index"])) if alive else None

    def seat_town_at(self, parcel: int, year: int) -> Optional[Dict[str, Any]]:
        """The leading town of a parcel as it stood in ``year``.

        Rebuilt from each town's own record (founding, the year it was sacked
        or abandoned and refounded, the year it grew), so a capital sacked
        later in the run is still the capital it was at the start.
        """
        candidates = [self.towns[i] for i in self.g.towns[parcel]] if parcel >= 0 else []
        candidates += [t for t in self.towns[len(self.g.settlements):] if t["parcel"] == parcel]

        def state(town):
            if town["founded"] is not None and town["founded"] > year:
                return None
            alive = town["parcel"] >= 0
            tier = 2 if town["founded"] is not None else int(town.get("start_tier", town["tier"]))
            for when, kind, _text in sorted(town["history"], key=lambda row: row[0]):
                if when > year:
                    break
                if kind in ("abandoned", "sacked"):
                    alive = False
                elif kind == "refounded":
                    alive = True
                elif kind == "grown":
                    tier = min(tier, 1)
            return tier if alive else None

        ranked = [(tier, town["index"], town) for town in candidates
                  if (tier := state(town)) is not None]
        return min(ranked, key=lambda row: row[:2])[2] if ranked else None

    def place_name(self, parcel: int) -> str:
        name = self.seat_name(parcel)
        if name:
            return name
        return f"the country {self._bearing(parcel)}"

    def _bearing(self, parcel: int) -> str:
        """Where a parcel without a town lies, as its own world says it: the
        degrees of a globe, km from the middle of a flat world's sheet, or km
        from a disc's hub."""
        lat, lon = float(self.g.lat[parcel]), float(self.g.lon[parcel])
        disc = getattr(self.g, "disc", None)
        if disc is not None:
            from .disc_worlds import hub_of
            at = hub_of(disc, lat, lon)
            face = " on the back" if at.get("face") == "back" else ""
            return f"{at['distance_km']:,.0f} km from the hub at bearing {at['bearing_deg']:.0f}°{face}"
        from .planar_grid import current_sheet
        sheet = current_sheet()
        if sheet is not None:
            east, north = (float(v) for v in sheet.forward_km(lat, lon))
            return (f"{abs(east):,.0f} km {'east' if east >= 0 else 'west'} and "
                    f"{abs(north):,.0f} km {'north' if north >= 0 else 'south'} of the middle")
        ns = "N" if lat >= 0 else "S"
        ew = "E" if lon >= 0 else "W"
        return f"at {abs(lat):.0f}°{ns} {abs(lon):.0f}°{ew}"

    def note(self, r: int, year: int, kind: str, text: str, event_id: Optional[str] = None) -> List[Any]:
        """Remember a shock or a turn in realm ``r``'s story, and the event that told it.

        A note is ``[year, kind, text, event id]``; a later event that names
        the note as a cause cites that event (:func:`ev.cause`'s ``events``),
        so the Chronicle can say what led to what. The row is returned so a
        note written before its event exists can be given the event's id.
        """
        notes = self.realms[r]["notes"]
        row = [year, kind, text, event_id]
        notes.append(row)
        del notes[:-12]
        return row

    def _pin_hit(self, pin: Mapping[str, Any], event_id: Optional[str], text: str) -> Dict[str, str]:
        state = self.pin_state[pin["id"]]
        state["forced"] += 1
        state["status"] = "held_by_pin"
        if event_id and event_id not in state["events"]:
            state["events"].append(event_id)
            del state["events"][:-40]
        return {"pin": pin["id"], "text": text}

    def _pin_text(self, pin: Mapping[str, Any]) -> str:
        from .history_pins import describe
        realms = {row["id"]: row["name"] for row in self.realms}
        towns = {row["id"]: row["name"] for row in self.towns}
        return describe(pin, realms, towns)

    def _realm_index(self, realm_id: Optional[str]) -> int:
        for row in self.realms:
            if row["id"] == realm_id:
                return row["index"]
        return -1

    # Pins -------------------------------------------------------------

    def protects_from_ending(self, r: int, by: int, year: int) -> Optional[Dict[str, Any]]:
        """The pin that forbids realm r ending (at the hands of ``by``), if any."""
        rid = self.realms[r]["id"]
        bid = self.realms[by]["id"] if by >= 0 else None
        for pin in self.pins:
            if pin["realm"] != rid:
                continue
            if pin["kind"] == "realm_endures":
                return pin
            if pin["kind"] == "never_annexed_by" and pin["other"] == bid:
                return pin
            if pin["kind"] == "realm_ends" and pin.get("year") is not None and year < pin["year"]:
                return pin
        return None

    def border_pin(self, a: int, b: int, year: int) -> Optional[Dict[str, Any]]:
        ids = {self.realms[a]["id"], self.realms[b]["id"]}
        for pin in self.pins:
            if pin["kind"] != "border_holds" or {pin["realm"], pin["other"]} != ids:
                continue
            if pin.get("from_year") is not None and year < pin["from_year"]:
                continue
            if pin.get("to_year") is not None and year > pin["to_year"]:
                continue
            return pin
        return None

    def town_pin(self, town: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
        for pin in self.pins:
            if pin["kind"] == "settlement_endures" and pin["settlement"] == town["id"]:
                return pin
        return None

    # -- distances -----------------------------------------------------

    def _road_components(self) -> np.ndarray:
        if self._road_comp is None or not np.array_equal(self._road_owner, self.owner):
            from .history_food import lowest_parcels
            pairs = self._road_pairs()
            comp = lowest_parcels(self.owner, pairs).astype(np.int64)
            self._road_comp = np.where(self._on_road(), comp, -1 - np.arange(self.P))
            self._road_owner = self.owner.copy()
        return self._road_comp

    def _road_key(self) -> Tuple[int, int]:
        # Roads are only ever added, so the count of their edges names the set.
        return id(self.road_edges), len(self.road_edges)

    def _road_pairs(self) -> np.ndarray:
        """The road edges as an array of parcel pairs, made again only when a road is built."""
        if self._road_cache.get("pairs_key") != self._road_key():
            self._road_cache["pairs"] = np.asarray(list(self.road_edges), np.int64).reshape(-1, 2)
            self._road_cache["pairs_key"] = self._road_key()
        return self._road_cache["pairs"]

    def _on_road(self) -> np.ndarray:
        """Whether a road touches each parcel."""
        if self._road_cache.get("on_road_key") != self._road_key():
            on_road = np.zeros(self.P, bool)
            pairs = self._road_pairs()
            on_road[pairs[:, 0]] = on_road[pairs[:, 1]] = True
            self._road_cache["on_road"] = on_road
            self._road_cache["on_road_key"] = self._road_key()
        return self._road_cache["on_road"]

    def _food_edges(self) -> Tuple[np.ndarray, List[Set[int]]]:
        """The land and road edges food is pooled along, sorted, and each
        parcel's neighbours along them: the same every year until a road is built."""
        if self._road_cache.get("food_key") != self._road_key():
            edges = sorted(set(self.g.edge_cells) | set(self.road_edges))
            links: List[Set[int]] = [set() for _ in range(self.P)]
            for a, b in edges:
                links[a].add(b)
                links[b].add(a)
            self._road_cache["food"] = (np.asarray(edges, np.int64).reshape(-1, 2), links)
            self._road_cache["food_key"] = self._road_key()
        return self._road_cache["food"]

    def _network(self):
        if self._reach_graph is None:
            self._reach_graph = reach_graph(self.g, self.roads)
        return self._reach_graph

    def _refresh(self) -> None:
        if not self._dirty:
            return
        for r in sorted(self._dirty):
            realm = self.realms[r]
            parcels = self.parcels_of(r)
            if not parcels.size:
                continue
            cap = realm["capital"]
            if cap < 0 or self.owner[cap] != r:
                cap = int(parcels[np.argmax(self.pop[parcels])])
                realm["capital"] = cap
                self.capitals.append([max(self.year, self.params.start_year), r, cap])
            distance, _ = shortest_paths(self._network(), self.owner == r, [cap])
            self.dcap[parcels] = distance[parcels]
        self._dirty.clear()

    def dirty(self, *realms: int) -> None:
        for r in realms:
            if r >= 0:
                self._dirty.add(int(r))

    # -- roads ---------------------------------------------------------

    def _add_road(self, name: str, parcels: Sequence[int], year: Optional[int],
                  line: Sequence[Sequence[float]], *, kind: str = "road", source: Any = None,
                  edge_km=None) -> int:
        index = len(self.roads)
        chain = [int(p) for p in parcels if 0 <= int(p) < self.P]
        self.roads.append({"index": index, "name": name, "year": year, "parcels": chain,
                           "line": [list(map(float, pt)) for pt in line], "kind": kind, "source": source,
                           **({'edge_km': list(edge_km)} if edge_km is not None else {})})
        for a, b in zip(chain, chain[1:]):
            if a != b:
                self.road_edges.setdefault((min(a, b), max(a, b)), index)
        self._road_comp = None
        self._reach_graph = None
        return index

    def routes_touching(self, r: int) -> int:
        """How many routes have a step on realm ``r``'s ground: each saved road,
        railway or sea lane once however many pieces and parcel steps it has,
        and each road built in this history."""
        owned = self.owner == r
        routes = set()
        for road in self.roads:
            chain = road["parcels"]
            if any(a != b and (owned[a] or owned[b]) for a, b in zip(chain, chain[1:])):
                source = road.get("source")
                routes.add(str(source).split("#")[0] if source is not None else ("built", road["index"]))
        return len(routes)

    def road_between(self, parcels_a: Iterable[int], parcels_b: Iterable[int]) -> Optional[Dict[str, Any]]:
        set_b = set(int(p) for p in parcels_b)
        for a in sorted(set(int(p) for p in parcels_a)):
            for b in sorted(set_b):
                index = self.road_edges.get((min(a, b), max(a, b)))
                if index is not None:
                    return self.roads[index]
        return None

    # -- realm sums ----------------------------------------------------

    def _sums(self) -> Dict[str, np.ndarray]:
        R = len(self.realms)
        owned = self.owner >= 0
        o = self.owner[owned]
        return {
            "pop": np.bincount(o, weights=self.pop[owned], minlength=R),
            "area": np.bincount(o, weights=self.g.area[owned], minlength=R),
            "count": np.bincount(o, minlength=R),
            "revenue": np.bincount(o, weights=(self.pop * self.trade_now())[owned], minlength=R),
        }

    def trade_now(self) -> np.ndarray:
        road = self._on_road().astype(np.float64)
        return self.g.trade_inland + HARBOUR_TRADE * self.harbour + 0.3 * road

    def strength(self, r: int, sums: Mapping[str, np.ndarray], *, population=None) -> float:
        realm = self.realms[r]
        pop = float(sums["pop"][r] if population is None else population)
        if pop <= 0:
            return 0.0
        treasury = min(max(realm["treasury"], 0.0), 3.0) / 3.0
        return (pop ** 0.85) * (0.7 + 0.3 * treasury) * (0.4 + 0.6 * realm["stability"]) * (1.0 - 0.6 * realm["weariness"])

    # -- the year ------------------------------------------------------

    def run(self, progress: Optional[Callable[[int, int], None]] = None,
            stop: Optional[Callable[[], bool]] = None,
            checkpoint: Optional[Callable[[Dict[str, Any]], None]] = None,
            checkpoint_every: int = 25) -> None:
        first = self.year + 1
        last = self.params.start_year + self.params.span - 1
        for year in range(first, last + 1):
            if stop is not None and stop():
                raise Stopped(f"Stopped at year {year}")
            self.tick(year)
            done = year - self.params.start_year + 1
            if progress is not None:
                progress(done, self.params.span)
            if checkpoint is not None and done % checkpoint_every == 0 and year < last:
                checkpoint(self.snapshot())

    def tick(self, year: int) -> None:
        self.year = year
        rng = year_rng(self.seed, self.params.variant, year)
        self.transfers_this_year = 0
        self._pins_due(year)
        self._refresh()
        harvest = self._weather(rng)
        self._food(year, harvest)
        sums = self._sums()
        self._treasury(sums)
        self._stability(year, sums)
        self._succession(year, rng)
        self._plague(year, rng)
        self._refresh()
        sums = self._sums()
        self._collapse(year, rng, sums)
        self._refresh()
        sums = self._sums()
        self._secession(year, rng, sums)
        self._refresh()
        sums = self._sums()
        self._wars(year, rng, sums)
        self._refresh()
        sums = self._sums()
        self._expansion(year, rng, sums)
        self._roads(year, rng, sums)
        self._towns(year, rng)
        self._record(year)
        if (year - self.params.start_year + 1) % ERA_YEARS == 0:
            self._era_end(year)

    # 1. Weather ---------------------------------------------------------

    def _weather(self, rng: np.random.Generator) -> np.ndarray:
        rho = DROUGHT_PERSISTENCE
        self.anom = rho * self.anom + math.sqrt(1 - rho * rho) * rng.standard_normal(len(self.zones))
        local = rng.standard_normal(self.P)
        z = 0.8 * self.anom[self.zone_index] + 0.6 * local
        # A year's rain is lognormal about the normal, with the ground's own
        # coefficient of variation: it can halve in a bad year, never go below nothing.
        sigma = np.sqrt(np.log1p(self.g.rain_cv ** 2))
        self.rain = np.exp(sigma * z - 0.5 * sigma ** 2)
        # The catch varies zone by zone on its own stream, so the sea does
        # not fail with the rain, and the political draws are not moved.
        catch = year_rng(self.seed, self.params.variant, self.year, "sea").standard_normal(len(self.zones))
        s = math.sqrt(math.log1p(FISH_CV ** 2))
        self.fish_year = np.exp(s * catch - 0.5 * s * s)[self.zone_index]
        # Deliberate scenario response, not a fitted crop-yield elasticity.
        return np.clip(self.rain ** 1.3, 0.15, 1.35)

    # 2. Food ------------------------------------------------------------

    def _levels(self, owners: np.ndarray) -> np.ndarray:
        """Each parcel's technology: its realm's, none on unclaimed ground."""
        levels = np.asarray([float(row.get("technology", 0)) for row in self.realms] + [0.0])
        return levels[np.where(owners >= 0, owners, -1)]

    def _supply(self, parcels, pop: np.ndarray, owners: np.ndarray, harvest=1.0,
                years: Sequence[Any] = (1.0, 1.0, 1.0)) -> Tuple[np.ndarray, ...]:
        """A year's food of these parcels: (their fields in a normal year,
        fisheries, herds, foraging), in person-years.

        The fields take the hands they can employ (as many as their ceiling,
        over LABOUR_YIELD), and give their normal crop times the year's
        harvest. The hands they cannot employ fish, herd and forage, best
        paid first, each up to the parcel's ceiling for it that year. In a bad
        year the hands of the failed share of the fields turn to them too: to
        the water and the herds only as far as HARD_YEAR_REACH of their
        ceiling for a harvest lost entirely (boats borrowed, herds eaten into;
        a fleet or a herd is not made in a hungry year), and to the wild as
        far as it gives.
        """
        level = self._levels(owners)
        fields = self.g.food_capacity[parcels] * (1.0 + TECH_FIELD_GAIN * level)
        farm_hands = np.minimum(pop, fields / LABOUR_YIELD)
        lost = np.clip(1.0 - np.asarray(harvest, np.float64), 0.0, 1.0)
        hands = pop - farm_hands
        idle = farm_hands * lost
        wild = 1.0 + TECH_WILD_GAIN * level
        out = [np.minimum(pop * LABOUR_YIELD, fields)]
        for ceiling, gain, rate, year in ((self.fish, wild, FISH_YIELD, years[0]),
                                          (self.herds, wild, HERD_YIELD, years[1])):
            room = ceiling[parcels] * gain * year
            take = np.minimum(hands * rate, room)
            hands = np.maximum(hands - take / rate, 0.0)
            more = np.minimum(np.minimum(idle * rate, room - take), HARD_YEAR_REACH * lost * room)
            idle = np.maximum(idle - more / rate, 0.0)
            out.append(take + more)
        out.append(np.minimum((hands + idle) * FORAGE_YIELD, self.forage[parcels] * years[2]))
        return tuple(out)

    def _balance_food(self, need, production, opening, groups, storage):
        from .history_food import balance
        return balance(need, production, opening, groups, storage)

    def _food(self, year: int, harvest: np.ndarray) -> None:
        from .history_food import regions, summary
        cap = self.g.capacity
        rain = getattr(self, "rain", np.ones(self.P))
        years = (self.fish_year,
                 np.clip(rain ** HERD_RAIN_POWER, *HERD_RANGE), np.clip(rain ** FORAGE_RAIN_POWER, *FORAGE_RANGE))
        normal, fish, herds, forage = self._supply(slice(None), self.pop, self.owner, harvest, years)
        farms = normal * harvest
        wild = fish + herds + forage
        production = farms + wild
        sources = np.stack([farms, fish, herds, forage])
        self.era_food += sources
        self.last_sources = sources
        self.last_normal = normal
        # What the hard year added beyond the fields: herds eaten into, boats
        # out more, the failed fields' hands foraging.
        steady = np.stack(self._supply(slice(None), self.pop, self.owner, 1.0, years)[1:])
        self.last_extra = np.maximum(sources[1:] - steady, 0.0)
        need = self.pop
        surplus = production - need
        R = len(self.realms)
        owned = self.owner >= 0
        o = self.owner[owned]
        realm_surplus = np.bincount(o, weights=surplus[owned], minlength=R)
        realm_need = np.bincount(o, weights=need[owned], minlength=R)
        # The harvest the realm's rows and droughts speak of is its fields'.
        realm_prod = np.bincount(o, weights=farms[owned], minlength=R)
        realm_normal = np.bincount(o, weights=normal[owned], minlength=R)
        farmed = np.maximum(normal, 1e-9)
        realm_rain = np.bincount(o, weights=(self.rain * farmed)[owned], minlength=R) / np.maximum(
            np.bincount(o, weights=farmed[owned], minlength=R), 1e-9)
        edges, self.food_links = self._food_edges()
        groups = regions(self.owner, edges)
        opening = self.food_store
        ledger = self._balance_food(need, production, opening, groups, GRANARY_YEARS * cap)
        groups = ledger["groups"]
        self.food_store = ledger['closing'].copy()
        self.last_food = ledger
        budget = summary(ledger, year=year)
        budget["sources"] = {name: float(row.sum()) for name, row in zip(SOURCE_NAMES, sources)}
        self.stats['food_budget'].append(budget)
        # The hunger the year would have left, region by region, had the
        # water, the herds and the wild given no more than in a normal year:
        # what the hard year's turn to them spared each realm.
        size = int(groups.max()) + 1
        extra = self.last_extra.sum(axis=0)
        short = np.maximum(np.bincount(groups, weights=need, minlength=size)
                           - np.bincount(groups, weights=opening + production - extra, minlength=size), 0.0)
        spared = np.minimum(short, np.bincount(groups, weights=extra, minlength=size))
        # A receiver cannot promise the same spare harvest to multiple migrations.
        self.migration_room = np.maximum(np.bincount(groups, weights=surplus), 0.0)
        group_unmet = np.bincount(groups, weights=ledger['unmet'])
        self.migration_room[group_unmet > 1e-8] = 0.0
        deaths = 0.5 * ledger['unmet']
        # Every hunger death in the ledger, and which events tell it: a
        # realm's famines and lean years, the hunger events on unclaimed
        # ground (where no realm records a famine), or none, for a realm's
        # hunger that killed under the famine threshold in every province
        # and under FAMINE_OPENING_FLOOR of the realm, which shook nothing.
        hunger = self.stats.setdefault("hunger_deaths", dict(HUNGER_LEDGER))
        hunger["total"] += float(deaths.sum())
        hunger["unclaimed"] += float(deaths[~owned].sum())
        flights: List[Tuple[int, float]] = []
        for r in range(R):
            realm = self.realms[r]
            if not self.alive(r) or realm_need[r] <= 0:
                continue
            need_r = realm_need[r]
            ratio = realm_surplus[r] / need_r
            mine = np.flatnonzero(self.owner == r)
            worst = int(mine[np.argmin(self.rain[mine])])
            # [year, surplus share of need, harvest share of normal, mean rain
            # share over the farmland, rain share in the worst province, that province]
            realm["food"].append([year, round(float(ratio), 4),
                                  round(float(realm_prod[r] / max(realm_normal[r], 1e-9)), 4),
                                  round(float(realm_rain[r]), 3), round(float(self.rain[worst]), 3), worst])
            del realm["food"][:-15]
            realm['food_balance'] = summary(ledger, year=year, mask=self.owner == r)
            affected = mine[ledger['unmet'][mine] > 1e-8]
            total = float(deaths[mine].sum())
            local_fraction = (float(np.max(deaths[affected] / np.maximum(need[affected], 1e-9)))
                              if affected.size else 0.0)
            fraction = total / need_r
            shaken = bool(affected.size) and fraction >= FAMINE_OPENING_FLOOR
            if shaken:
                # Hunger shakes a realm in proportion to its toll, from
                # FAMINE_OPENING_FLOOR of its people up; under it, as it opens
                # the realm to no war, it brings no collapse or secession on.
                realm["stability"] -= min(0.25, 1.6 * fraction)
            if local_fraction >= FAMINE_LOCAL_SHARE:
                hunger["in_famines"] += total
                self._famine_event(year, r, fraction, total, affected)
                # The year's toll on the whole realm, which sizes the
                # opening the famine leaves its neighbours.
                tolls = [row for row in realm.get("famine_tolls") or [] if year - row[0] <= OPENING_YEARS]
                realm["famine_tolls"] = tolls + [[int(year), float(fraction), realm["famine_event"]]]
            elif shaken:
                # No famine in any province, but it shook the realm: told,
                # so what it cost the realm has a name.
                hunger["in_lean_years"] += total
                self._lean_year_event(year, r, fraction, total, affected)
            else:
                hunger["under_threshold"] += total
            if local_fraction >= 0.05:
                flights.append((r, fraction))
            if not shaken and local_fraction < FAMINE_LOCAL_SHARE:
                self._hunger_averted(year, r, groups, short, spared)
        self._unclaimed_hunger(year, deaths)
        growth = GROWTH_RATE * self.pop * (1.0 - self.pop / np.maximum(cap, 1e-9))
        self.pop = np.maximum(self.pop + growth - deaths, 0.0)
        self.peak = np.maximum(self.peak, self.pop)
        for r, fraction in flights:
            self._migration(year, r, fraction)

    def _hunger_averted(self, year: int, r: int, groups: np.ndarray, short: np.ndarray,
                        spared: np.ndarray) -> None:
        """Tell a year a farming country's harvest failed and its water, herds or the wild fed it.

        It is told where the year, had the fisheries, herds and wild food
        given only what they give in a normal year, would have left hunger
        that killed :data:`FAMINE_OPENING_FLOOR` of the realm's people or
        more, or :data:`FAMINE_LOCAL_SHARE` of a region's, by the scenario's
        rule (half the unmet need) -- a lean year or a famine -- and the year
        had neither; and where that hungry ground is farming country (its
        fields feed a quarter of its people in a normal year or more) whose
        harvest failed (under 92% of normal, as ``_drought_cause`` reads a
        bad one). Named for the source whose hard year gave most there; a
        run of such years is one.
        """
        realm = self.realms[r]
        mine = np.flatnonzero(self.owner == r)
        need = float(self.pop[mine].sum())
        hungry = np.unique(groups[mine])
        hungry = hungry[short[hungry] > 1e-8]
        if need <= 0 or not hungry.size:
            return
        lacking = 0.5 * float(short[hungry].sum())
        region_need = np.bincount(groups[mine], weights=self.pop[mine], minlength=short.size)[hungry]
        local = float(np.max(0.5 * short[hungry] / np.maximum(region_need, 1e-9)))
        if lacking < FAMINE_OPENING_FLOOR * need and local < FAMINE_LOCAL_SHARE:
            return
        parcels = mine[np.isin(groups[mine], hungry)]
        normal = float(self.last_normal[parcels].sum())
        harvest = float(self.last_sources[0, parcels].sum()) / max(normal, 1e-9)
        if normal < 0.25 * float(self.pop[parcels].sum()) or harvest >= 0.92:
            return
        given = self.last_extra[:, parcels].sum(axis=1)
        source = SOURCE_NAMES[1 + int(np.argmax(given))]
        saved = 0.5 * float(spared[hungry].sum())
        word = {"fisheries": "The fisheries feed", "herds": "Herds carry", "foraging": "Wild food carries"}[source]
        causes = [ev.cause("Harvest", f"In {ev.dated(year)} the fields of {realm['name']}'s hungry regions gave "
                                      f"{ev.pct(harvest)} of a normal harvest. With their stores and a normal year's "
                                      f"fish, herds and wild food they would have fallen {2 * lacking:,.0f} "
                                      f"person-years short of their need, enough by the scenario's rule to kill "
                                      f"{ev.share_text(lacking / need)} of the realm's people and "
                                      f"{ev.share_text(local)} of the worst-hit region's.",
                           "regional food ledger without the hard year's turn to the wild"),
                  self._wild_cause(parcels, f"sparing about {ev.people(saved)} deaths", hard_year=True),
                  self._ground_cause(parcels, "hungry ground")]
        causes = [row for row in causes if row is not None]
        last = realm.get("averted_event")
        if last is not None and realm.get("averted_year") == year - 1:
            event = next((row for row in reversed(self.events) if row["id"] == last), None)
            if event is not None:
                first = int(event["year"])
                event["end_year"] = year + 1
                event["title"] = f"{word} {realm['name']} through the failed harvests of {ev.dated_span(first, year)}"
                event["spared_deaths"] += saved
                event["would_be_share"] = max(event["would_be_share"], lacking / need)
                event["would_be_local_share"] = max(event["would_be_local_share"], local)
                event["affected_parcels"] = sorted(set(event["affected_parcels"]) | set(parcels.tolist()))
                event["causes"] = causes
                ev.settle_event(event)
                if (event["would_be_local_share"] >= FAMINE_LOCAL_SHARE
                        and event["would_be_share"] >= FAMINE_OPENING_FLOOR):
                    event["prominence"] = max(event["prominence"], 2)
                realm["averted_year"] = year
                return
        point = int(parcels[np.argmax(self.last_extra[:, parcels].sum(axis=0))])
        event = ev.make_event(
            year=year, kind="hunger_averted", title=f"{word} {realm['name']} through the failed harvest of {ev.dated(year)}",
            subject=realm["id"], participants=[realm["name"]], realms=[realm["id"]], causes=causes,
            # One that kept off a famine that would have shaken the realm is
            # told in the Chronicle.
            prominence=2 if local >= FAMINE_LOCAL_SHARE and lacking >= FAMINE_OPENING_FLOOR * need else 1,
            consequence="No famine or lean year was recorded.",
            geometry=ev.point_geometry(self.g.lon[point], self.g.lat[point]),
            extra={"spared_deaths": saved, "would_be_share": lacking / need, "would_be_local_share": local,
                   "source": source,
                   "affected_parcels": parcels.tolist(), "food_unit": "person_year"})
        self.events.append(event)
        realm["averted_event"] = event["id"]
        realm["averted_year"] = year

    def _wild_cause(self, parcels: np.ndarray, sparing: str = "", *,
                    hard_year: bool = False) -> Optional[Dict[str, str]]:
        """What the water, the herds and the wild gave these parcels this year,
        or with ``hard_year`` what they gave beyond a normal year, if anything."""
        table = self.last_extra if hard_year else self.last_sources[1:]
        fish, herds, forage = (float(v) for v in table[:, parcels].sum(axis=1))
        if max(fish, herds, forage) < 0.5:
            return None
        parts = [f"{label} {value:,.0f}" for label, value in
                 (("fisheries", fish), ("herds", herds), ("wild food", forage)) if value >= 0.5]
        text = (("in the hard year, beyond a normal year's, " if hard_year else "beyond the fields, ")
                + ", ".join(parts[:-1]) + (" and " if len(parts) > 1 else "") + parts[-1]
                + " person-years of food" + (f", {sparing}" if sparing else "") + ".")
        return ev.cause("Food beyond the fields", text[0].upper() + text[1:],
                        "fisheries, herds and wild food of the parcels' own ground and waters")

    def _migration(self, year: int, r: int, fraction: float) -> None:
        """Move people out of one hungry region to a linked, fed receiving region."""
        realm = self.realms[r]
        mine = self.parcels_of(r)
        if not mine.size or year - (realm.get("flight_year") if realm.get("flight_year") is not None else -99) < 8:
            return
        ledger = self.last_food
        groups = ledger['groups']
        hungry = mine[ledger['unmet'][mine] > 1e-8]
        choices = []
        for group in np.unique(groups[hungry]):
            source = hungry[groups[hungry] == group]
            local_fraction = float(0.5 * ledger['unmet'][source].sum()
                                   / max(ledger['need'][source].sum(), 1e-9))
            if local_fraction < 0.05:
                continue
            # Transit inside the source region follows the very same ownership
            # and route graph as its food pool. No other island supplies movers.
            members = np.flatnonzero(groups == group)
            exits = sorted({q for p in members for q in self.food_links[p] if self.owner[q] != r})
            for q in exits:
                spare = min(float(self.migration_room[groups[q]]),
                            max(float(0.9 * self.g.capacity[q] - self.pop[q]), 0.0))
                movers = min(min(0.03, 0.4 * local_fraction) * float(self.pop[source].sum()), spare)
                if movers >= 1000:
                    choices.append((movers, -int(q), -int(group)))
        if not choices:
            return
        movers, negative_end, negative_group = max(choices)
        end, group = -negative_end, -negative_group
        target = int(self.owner[end])
        source = hungry[groups[hungry] == group]
        start = int(source[np.argmax(self.pop[source])])
        spare_before = float(self.migration_room[groups[end]])
        taken = np.minimum(self.pop[source], movers * self.pop[source] / max(self.pop[source].sum(), 1e-9))
        self.pop[source] -= taken
        moved = float(taken.sum())
        self.pop[end] += moved
        self.peak[end] = max(self.peak[end], self.pop[end])
        self.migration_room[groups[end]] = max(0.0, spare_before - moved)
        realm["flight_year"] = year
        where = self.realms[target]["name"] if target >= 0 else f"unclaimed country {self._bearing(end)}"
        told = ([row[2] for row in realm.get("famine_tolls") or [] if row[0] == year]
                + ([realm["lean_event"]] if realm.get("lean_year") == year and realm.get("lean_event") else []))
        causes = [ev.cause("Famine", f"The famine of {ev.dated(year)} killed {ev.share_text(fraction)} of {realm['name']}'s people.",
                           "food balance", events=told[:1])]
        causes.append(ev.cause("Bread", f"The connected receiving region had covered its annual food need, "
                               f"with {spare_before:,.0f} person-years of simulated harvest surplus still available "
                               "to support new settlers. Future harvests remain uncertain.", "receiving region's food ledger"))
        causes.append(ev.cause("Access", "A land edge or recorded route connects the affected region to this receiving province. "
                               "No migration is inferred from a surplus on an unconnected island.", "history food network"))
        causes.append(self._ground_cause(np.asarray([end]), "ground they went to"))
        self.events.append(ev.make_event(
            year=year, kind="migration", title=f"Hunger drives {ev.people(taken.sum())} from {realm['name']} into {where}",
            subject=realm["id"], participants=[realm["name"]] + ([where] if target >= 0 else []),
            realms=[realm["id"]] + ([self.realms[target]["id"]] if target >= 0 else []), causes=causes,
            consequence=f"{ev.people(taken.sum())} people left {realm['name']}'s hungriest provinces.",
            geometry=ev.line_geometry([(self.g.lon[start], self.g.lat[start]), (self.g.lon[end], self.g.lat[end])]),
            extra={"moved_people": moved, "source_parcels": source.tolist(), "destination_parcel": end,
                   "receiving_surplus_before": spare_before, "food_unit": "person_year"}))
        self.note(r, year, "migration", f"the flight of {ev.dated(year)}", self.events[-1]["id"])

    def _drought_cause(self, r: int, within: int = 6) -> Optional[Dict[str, Any]]:
        """The realm's worst harvest in the last few years, if it was a bad one."""
        food = [row for row in self.realms[r]["food"] if row[0] >= self.year - within]
        if not food:
            return None
        worst = min(food, key=lambda row: row[2])
        if worst[2] >= 0.92:
            return None
        return {"year": int(worst[0]), "harvest": float(worst[2]), "rain": float(worst[3]),
                "worst_rain": float(worst[4]), "worst": int(worst[5])}

    def _drought_text(self, r: int, drought: Mapping[str, Any]) -> str:
        realm = self.realms[r]
        place = self.place_name(drought["worst"])
        return (f"In {ev.dated(drought['year'])} the rain over {realm['name']}'s farmland came to {ev.pct(drought['rain'])} of "
                f"normal ({ev.pct(drought['worst_rain'])} around {place}), and its harvest to "
                f"{ev.pct(drought['harvest'])}.")

    def _surplus_fall(self, r: int, year: int) -> Optional[str]:
        food = self.realms[r]["food"]
        before = [row[1] for row in food if row[0] < year]
        at = [row[1] for row in food if row[0] == year]
        if not before or not at:
            return None
        normal, now = float(np.mean(before[-10:])), float(at[0])
        name = self.realms[r]["name"]
        if normal > 0 and now < 0:
            return (f"{name}'s usual grain surplus ({ev.pct(normal)} above need) became a shortfall of "
                    f"{ev.pct(-now)}")
        if normal > 0 and now < normal:
            return f"{name}'s grain surplus fell {ev.pct((normal - now) / normal)}"
        return None

    def _famine_event(self, year: int, r: int, fraction: float, total: float, affected: np.ndarray) -> None:
        realm = self.realms[r]
        ledger = realm['food_balance']
        region = np.isin(self.last_food['groups'], self.last_food['groups'][affected])
        affected_supply = float((self.last_food['opening'][region] + self.last_food['production'][region]).sum())
        affected_need = float(self.last_food['need'][region].sum())
        # What made this a famine: one province's loss, whatever the realm's.
        local = 0.5 * self.last_food['unmet'][affected] / np.maximum(self.last_food['need'][affected], 1e-9)
        worst = float(np.max(local))
        # The provinces where it was a famine by that measure, not a graze.
        struck = affected[local >= FAMINE_LOCAL_SHARE].tolist()
        threshold = (f"A famine is recorded when hunger kills {ev.share_text(FAMINE_LOCAL_SHARE)} of one "
                     f"province's people in a year; in {ev.dated(year)} the worst-hit province lost {ev.share_text(worst)}.")
        causes = [ev.cause("Food access", f"In {ev.dated(year)}, the affected provinces had {affected_supply:,.0f} person-years "
                           f"of stored food and harvest for {affected_need:,.0f} person-years of need. "
                           "Pooling follows connected regions controlled by this realm.", "regional food ledger"),
                  ev.cause("Granaries", f"Reachable food was insufficient: the scenario assigns {ev.people(total)} deaths "
                           f"this year ({ev.share_text(fraction)} of the realm's pre-harvest population). "
                           f"Other regions retain {ledger['closing']:,.0f} person-years of food; those stores cannot "
                           f"feed provinces without a usable connection. {threshold}",
                           "conserved food balance; scenario mortality rule"),
                  self._ground_cause(affected, "affected farmland")]
        wild = self._wild_cause(np.flatnonzero(region))
        if wild is not None:
            causes.append(wild)
        last = realm.get("famine_event")
        if last is not None and realm["famine_year"] == year - 1:
            # The same hunger running on: one famine, longer and deadlier.
            event = self._running_on(last, affected)
            if event is not None:
                event["end_year"] = year + 1
                event["deaths"] = event.get("deaths", 0.0) + total
                event["deaths_share"] = max(event.get("deaths_share", 0.0), fraction)
                event['causes'] = causes
                event["causes"][1] = ev.cause(
                    "Granaries", f"Over {year - event['year'] + 1} years, insufficient reachable food caused "
                                 f"{ev.people(event['deaths'])} scenario deaths. Peak annual mortality was "
                                 f"{ev.share_text(event['deaths_share'])} of the realm's population that year. "
                                 f"Other regions retain {ledger['closing']:,.0f} person-years of food in {ev.dated(year)}. "
                                 f"{threshold}",
                    "conserved food balance; scenario mortality rule")
                event['food_balance'] = dict(ledger)
                event['affected_parcels'] = sorted(set(event['affected_parcels']) | set(affected.tolist()))
                event['last_affected_parcels'] = affected.tolist()
                event['famine_parcels'] = sorted(set(event['famine_parcels']) | set(struck))
                # The ground of the whole famine, as its deaths and its years
                # are, not only of its last year.
                event["causes"][2] = self._ground_cause(np.asarray(event['affected_parcels']), "affected farmland")
                ev.settle_event(event)
                if fraction >= FAMINE_OPENING_FLOOR or event["deaths_share"] < FAMINE_OPENING_FLOOR:
                    # A year under the floor leaves the last fall standing.
                    event["consequence"] = self._famine_consequence(realm, fraction)
                if event["deaths_share"] >= 0.04:
                    event["prominence"] = max(event["prominence"], 2)
                realm["famine_year"] = year
                return
        realm["famine_year"] = year
        point = int(affected[np.argmax(self.last_food['unmet'][affected])])
        event = ev.make_event(year=year, kind="famine", title=f"Famine in {realm['name']}", subject=realm["id"],
                              prominence=2 if fraction >= 0.04 else 1,
                              participants=[realm["name"]], realms=[realm["id"]], causes=causes,
                              consequence=self._famine_consequence(realm, fraction),
                              geometry=ev.point_geometry(self.g.lon[point], self.g.lat[point]),
                              extra={"deaths": total, "deaths_share": fraction, "deaths_share_basis": "peak annual share",
                                     "affected_parcels": affected.tolist(), "last_affected_parcels": affected.tolist(),
                                     "famine_parcels": sorted(struck), "food_balance": dict(ledger)})
        self.events.append(event)
        realm["famine_event"] = event["id"]
        self.note(r, year, "famine", f"the famine of {ev.dated(year)}", event["id"])

    def _running_on(self, last: str, affected: np.ndarray) -> Optional[Dict[str, Any]]:
        """Last year's famine or lean year, if this year's hunger is the same one running on.

        It is when most of this year's hunger is where last year's was. One
        shared parcel is not enough: a small island hungry year after year
        otherwise absorbed every later mainland famine, which was then dated,
        and pinned, to the island's first hungry year.
        """
        event = next((row for row in reversed(self.events) if row["id"] == last), None)
        if event is None:
            return None
        hunger = self.last_food['unmet'][affected]
        carried = np.isin(affected, event['last_affected_parcels'])
        return event if carried.any() and hunger[carried].sum() >= 0.5 * hunger.sum() else None

    def _lean_year_event(self, year: int, r: int, fraction: float, total: float, affected: np.ndarray) -> None:
        """Tell a realm's year of hunger that was no famine but shook it.

        Hunger that kills under :data:`FAMINE_LOCAL_SHARE` of every
        province's people is no famine; one that still kills
        :data:`FAMINE_OPENING_FLOOR` of the realm's people or more costs the
        realm stability by its toll, as a famine does. That is a lean year:
        the realm's food falling short across most or all of it, thinly
        everywhere (cross-output audit 3; probes/history3_lean_years.py). It
        is told in a famine's style -- the food the hungry provinces had, the
        deaths, the worst-hit province, the ground -- a lean year running on
        into the next is one event, and a collapse's or secession's Shocks
        name it. Its dated annual toll can also raise the scenario chance of
        a neighbour's war, using the same bounded opening as a famine.
        """
        realm = self.realms[r]
        ledger = realm['food_balance']
        food = self.last_food
        region = np.isin(food['groups'], food['groups'][affected])
        supply = float((food['opening'][region] + food['production'][region]).sum())
        need = float(food['need'][region].sum())
        worst = float(np.max(0.5 * food['unmet'][affected] / np.maximum(food['need'][affected], 1e-9)))
        annual_toll = {"year": int(year), "deaths": float(total), "population": float(ledger["need"]),
                       "realm_share": float(fraction), "worst_local_share": worst}
        provinces = int(np.count_nonzero(self.owner == r))
        spread = (f"all {provinces} of its provinces" if affected.size == provinces
                  else f"{affected.size} of its {provinces} provinces")
        rest = ("" if affected.size == provinces or ledger['closing'] < 0.5 else
                f" Other regions retain {ledger['closing']:,.0f} person-years of food; those stores cannot feed "
                "provinces without a usable connection.")
        rule = (f"A lean year is recorded when hunger kills {ev.share_text(FAMINE_OPENING_FLOOR)} of a realm's "
                f"people in a year or more without killing {ev.share_text(FAMINE_LOCAL_SHARE)} of any one "
                f"province's, which would make it a famine; in {ev.dated(year)} the worst-hit province lost "
                f"{ev.share_text(worst)}.")
        causes = [ev.cause("Food access", f"In {ev.dated(year)}, the hungry provinces had {supply:,.0f} person-years "
                           f"of stored food and harvest for {need:,.0f} person-years of need. "
                           "Pooling follows connected regions controlled by this realm.", "regional food ledger"),
                  ev.cause("Granaries", f"Reachable food was insufficient: the scenario assigns {ev.people(total)} "
                           f"deaths this year ({ev.share_text(fraction)} of the realm's pre-harvest population), "
                           f"spread thinly over {spread}.{rest} {rule}",
                           "conserved food balance; scenario mortality rule"),
                  self._ground_cause(affected, "hungry farmland")]
        wild = self._wild_cause(np.flatnonzero(region))
        if wild is not None:
            causes.append(wild)
        last = realm.get("lean_event")
        if last is not None and realm.get("lean_year") == year - 1:
            event = self._running_on(last, affected)
            if event is not None:
                first = int(event["year"])
                event["end_year"] = year + 1
                event["title"] = f"Lean years in {realm['name']}"
                event["deaths"] += total
                event["deaths_share"] = max(event["deaths_share"], fraction)
                causes[1] = ev.cause(
                    "Granaries", f"Over {year - first + 1} years, insufficient reachable food caused "
                                 f"{ev.people(event['deaths'])} scenario deaths, spread thinly; peak annual "
                                 f"mortality was {ev.share_text(event['deaths_share'])} of the realm's "
                                 f"population that year. In {ev.dated(year)} the hunger reached {spread}.{rest} {rule}",
                    "conserved food balance; scenario mortality rule")
                event["affected_parcels"] = sorted(set(event["affected_parcels"]) | set(affected.tolist()))
                event["last_affected_parcels"] = affected.tolist()
                causes[2] = self._ground_cause(np.asarray(event["affected_parcels"]), "hungry farmland")
                event["causes"] = causes
                ev.settle_event(event)
                event["food_balance"] = dict(ledger)
                event.setdefault("annual_tolls", []).append(annual_toll)
                event["consequence"] = f"Stability fell to {realm['stability']:.2f}."
                realm["lean_year"] = year
                for note in realm["notes"]:
                    if note[0] == first and note[1] == "lean_year":
                        note[2] = f"the lean years of {ev.dated_span(first, year)}"
                return
        realm["lean_year"] = year
        point = int(affected[np.argmax(food['unmet'][affected])])
        event = ev.make_event(year=year, kind="lean_year", title=f"Lean year in {realm['name']}", subject=realm["id"],
                              participants=[realm["name"]], realms=[realm["id"]], causes=causes,
                              consequence=f"Stability fell to {realm['stability']:.2f}.",
                              geometry=ev.point_geometry(self.g.lon[point], self.g.lat[point]),
                              extra={"deaths": total, "deaths_share": fraction, "deaths_share_basis": "peak annual share",
                                     "affected_parcels": affected.tolist(), "last_affected_parcels": affected.tolist(),
                                     "annual_tolls": [annual_toll],
                                     "food_balance": dict(ledger)})
        self.events.append(event)
        realm["lean_event"] = event["id"]
        self.note(r, year, "lean_year", f"the lean year of {ev.dated(year)}", event["id"])

    @staticmethod
    def _famine_consequence(realm: Mapping[str, Any], fraction: float) -> str:
        """What a year of famine did to the realm's stability.

        Hunger costs stability from :data:`FAMINE_OPENING_FLOOR` of the
        realm's people up; a year under it cost none.
        """
        if fraction >= FAMINE_OPENING_FLOOR:
            return f"Stability fell to {realm['stability']:.2f}."
        return (f"Stability held at {realm['stability']:.2f}: hunger that kills under "
                f"{ev.share_text(FAMINE_OPENING_FLOOR)} of a realm's people in a year does not shake it.")

    def _unclaimed_hunger(self, year: int, deaths: np.ndarray) -> None:
        """Tell the year's hunger deaths on unclaimed ground.

        No realm records a famine there, and unclaimed provinces feed only
        from their own harvest and store, so some of them go hungry in most
        years. One ``hunger`` event for each :data:`UNCLAIMED_HUNGER_YEARS`
        of the run that has any tells them, as a realm's famine is told: the
        food the hungry provinces had, how many died, where and when the worst
        of it fell, and the ground it fell on. Its deaths are all the ledger's
        on unclaimed ground in those years.
        """
        ledger = self.last_food
        unclaimed = self.owner < 0
        hungry = np.flatnonzero(unclaimed & (ledger['unmet'] > 1e-8))
        if not hungry.size:
            return
        total = float(deaths[unclaimed].sum())
        fraction = total / max(float(ledger['need'][unclaimed].sum()), 1e-9)
        local = deaths[hungry] / np.maximum(ledger['need'][hungry], 1e-9)
        start = self.params.start_year
        span_start = start + (year - start) // UNCLAIMED_HUNGER_YEARS * UNCLAIMED_HUNGER_YEARS
        event = next((row for row in reversed(self.events) if row["kind"] == "hunger"), None)
        if event is None or event["year"] < span_start:
            event = ev.make_event(
                year=year, kind="hunger", title="Hunger on unclaimed ground", subject="unclaimed",
                extra={"deaths": 0.0, "deaths_share": 0.0, "worst_year": int(year),
                       "deaths_share_basis": "peak annual share of the people on unclaimed ground",
                       "deaths_by_year": [], "parcel_deaths": [], "affected_parcels": [], "worst_province": None})
            self.events.append(event)
        else:
            event["end_year"] = year + 1
        event["deaths"] += total
        event["deaths_by_year"].append([int(year), total])
        if fraction > event["deaths_share"]:
            event["deaths_share"], event["worst_year"] = fraction, int(year)
        if event["deaths_share"] >= 0.04:
            event["prominence"] = max(event["prominence"], 2)
        by_parcel = {int(p): float(d) for p, d in event["parcel_deaths"]}
        for p in np.flatnonzero(unclaimed & (deaths > 0)).tolist():
            by_parcel[p] = by_parcel.get(p, 0.0) + float(deaths[p])
        event["parcel_deaths"] = [[p, by_parcel[p]] for p in sorted(by_parcel)]
        event["affected_parcels"] = sorted(set(event["affected_parcels"]) | set(hungry.tolist()))
        k = int(np.argmax(local))
        if event["worst_province"] is None or float(local[k]) > event["worst_province"][2]:
            event["worst_province"] = [int(year), int(hungry[k]), float(local[k])]
        # The words, for the span so far.
        first = int(event["year"])
        when = ev.dated_span(first, year)
        heaviest = sorted(by_parcel, key=lambda p: (-by_parcel[p], p))[:3]
        places = [f"{self.place_name(p)} ({ev.people(by_parcel[p])})" for p in heaviest]
        places_text = places[0] if len(places) == 1 else ", ".join(places[:-1]) + " and " + places[-1]
        worst_year, worst_parcel, worst_share = event["worst_province"]
        supply = float((ledger['opening'][hungry] + ledger['production'][hungry]).sum())
        need = float(ledger['need'][hungry].sum())
        provinces = len(event["affected_parcels"])
        event["causes"] = [
            ev.cause("Food access", f"Unclaimed provinces feed only from their own harvest and store; no realm pools "
                                    f"food across them. In {when}, {provinces} of them went hungry"
                                    + (", with" if year == first else f"; in {ev.dated(year)} the hungry ones had")
                                    + f" {supply:,.0f} person-years of stored food and harvest for "
                                    f"{need:,.0f} person-years of need.",
                     "local food ledger of unclaimed provinces"),
            ev.cause("Granaries", f"Food on hand was insufficient: the scenario assigns {ev.people(event['deaths'])} "
                                  f"deaths on unclaimed ground in {when}"
                                  + (", " if year == first else f"; the worst year, {ev.dated(event['worst_year'])}, killed ")
                                  + f"{ev.share_text(event['deaths_share'])} of its people. "
                                  f"Most died around {places_text}; the worst-hit "
                                  f"province, {self.place_name(worst_parcel)}, lost {ev.share_text(worst_share)} "
                                  f"of its people in {ev.dated(worst_year)}. No realm records a famine on unclaimed ground; "
                                  "this tells every hunger death there in these years.",
                     "conserved food balance; scenario mortality rule"),
            self._ground_cause(np.asarray(event["affected_parcels"]), "hungry unclaimed ground")]
        ev.settle_event(event)
        event["consequence"] = f"{ev.people(event['deaths'])} people died of hunger on ground no realm held."
        event["geometry"] = ev.point_geometry(self.g.lon[heaviest[0]], self.g.lat[heaviest[0]])
        from .history_food import summary
        event["food_balance"] = summary(ledger, year=year, mask=unclaimed)

    def _ground_cause(self, parcels: np.ndarray, what: str = "ground") -> Dict[str, str]:
        parcels = np.asarray(parcels, np.int64)
        if not parcels.size:
            return ev.cause("Geography", "No ground to speak of.", "history ground")
        area = self.g.area[parcels]
        precip = float(np.average(self.g.precip[parcels], weights=area))
        cv = float(np.average(self.g.rain_cv[parcels], weights=area))
        season = float(np.average(self.g.seasonality[parcels], weights=area))
        rough = float(np.average(self.g.rough[parcels], weights=area))
        bits = [f"{ev.km2(area.sum())} of {what} with about {precip:,.0f} mm of saved annual rainfall "
                f"and inferred scenario variability of {ev.pct(cv)}"]
        if season > 0.5:
            bits.append("local wettest seasons holding a majority of annual rain on average")
        if rough > 0.35:
            bits.append("in high, broken country")
        if self.g.river[parcels].any():
            bits.append("on a great river")
        if self.harbour[parcels].any():
            bits.append("with a harbour")
        return ev.cause("Geography", "; ".join(bits) + ".", "saved rainfall, seasons, relief and rivers")

    # 3. Treasury --------------------------------------------------------

    def _treasury(self, sums: Mapping[str, np.ndarray]) -> None:
        for r, realm in enumerate(self.realms):
            if not self.alive(r):
                continue
            # Revenue left over after upkeep, in years of revenue; a large
            # realm's garrisons and officials eat more of what it raises.
            count = int(sums["count"][r]) if r < len(sums["count"]) else 1
            upkeep = 0.025 * math.log2(1.0 + count / self.typical_parcels)
            realm["treasury"] = min(4.0, realm["treasury"] + 0.08 * (0.5 + realm["stability"]) - upkeep)
            realm["weariness"] = max(0.0, realm["weariness"] - 0.04)

    # 5. Stability -------------------------------------------------------

    def _stability(self, year: int, sums: Mapping[str, np.ndarray]) -> None:
        # Three generations under one crown and a people is that crown's own.
        settled = (self.owner >= 0) & (year - self.held_since >= 80)
        self.heritage[settled] = self.owner[settled]
        for r, realm in enumerate(self.realms):
            if not self.alive(r):
                continue
            parcels = self.parcels_of(r)
            if not parcels.size:
                continue
            pop = self.pop[parcels]
            # Bound each province before averaging: a tiny disconnected
            # island cannot turn an entire realm's stretch into infinity.
            far = np.clip(self.dcap[parcels] / self.comfort_km - 1.0, 0.0, 0.35 / 0.45)
            stretch = float(np.average(far, weights=np.maximum(pop, 1e-9)))
            size = 0.07 * math.log2(1.0 + parcels.size / self.typical_parcels)
            foreign = float(np.average(self.heritage[parcels] != r, weights=np.maximum(pop, 1e-9)))
            target = 0.78 - min(0.35, 0.45 * stretch) - size - 0.12 * foreign
            if realm["treasury"] > 1.0:
                target += 0.05
            realm["stability"] += 0.12 * (target - realm["stability"])
            realm["stability"] = float(min(1.0, max(0.0, realm["stability"])))
            realm["stretch"] = stretch

    def _succession(self, year: int, rng: np.random.Generator) -> None:
        for r, realm in enumerate(self.realms):
            if not self.alive(r):
                continue
            if rng.random() < SUCCESSION_HAZARD * self.tempo:
                blow = float(rng.uniform(0.12, 0.28))
                realm["stability"] = max(0.0, realm["stability"] - blow)
                realm["crisis_year"] = year
                cap = realm["capital"]
                self.events.append(ev.make_event(
                    year=year, kind="succession", title=f"Succession crisis in {realm['name']}",
                    subject=realm["id"], participants=[realm["name"]], realms=[realm["id"]],
                    causes=[ev.cause("Politics", f"A disputed succession in {realm['name']} cost the crown "
                                                 f"{blow:.2f} of its standing (stability now {realm['stability']:.2f}).",
                                     "succession hazard")],
                    geometry=ev.point_geometry(self.g.lon[cap], self.g.lat[cap])))
                self.note(r, year, "succession", f"the succession crisis of {ev.dated(year)}", self.events[-1]["id"])

    # 6a. Plague -------------------------------------------------------

    def _plague(self, year: int, rng: np.random.Generator) -> None:
        sums = self._sums()
        # Spread of the plagues still moving.
        for plague in self.plagues:
            if plague["done"]:
                continue
            if year - plague["year"] > plague["length"]:
                plague["done"] = True
                continue
            new = []
            for r in list(plague["front"]):
                if not self.alive(r):
                    continue
                for other, link in self._realm_links(r):
                    if other in plague["hit"] or not self.alive(other):
                        continue
                    chance = {"road": 0.55, "railway": 0.55, "sea": 0.35, "land": 0.3}[link]
                    if rng.random() < chance:
                        new.append((other, r, link))
            plague["front"] = []
            for other, source, link in new:
                if other in plague["hit"]:
                    continue
                self._strike(plague, other, year, rng, source, link)
        # A new plague, where people and trade are densest.
        if rng.random() < PLAGUE_HAZARD * self.tempo:
            alive = [r for r in range(len(self.realms)) if self.alive(r) and sums["pop"][r] > 0]
            if alive:
                weight = np.asarray([sums["revenue"][r] * (sums["pop"][r] / max(sums["area"][r], 1.0)) ** 0.5
                                     for r in alive])
                origin = alive[int(rng.choice(len(alive), p=weight / weight.sum()))]
                cap = self.realms[origin]["capital"]
                place = self.place_name(cap) or self.realms[origin]["name"]
                plague = {"id": f"plague_{year}", "year": year, "origin": origin, "front": [], "hit": [],
                          "deaths": 0.0, "length": int(rng.integers(3, 7)), "done": False, "spread": [],
                          "name": self.namer.plague(self.realms[origin]["family"], f"{year}", place),
                          # ev.make_event's id for the plague told below.
                          "event_id": f"y{year}-plague-{self.realms[origin]['id']}"}
                self.plagues.append(plague)
                self._strike(plague, origin, year, rng, None, None)
                density = sums["pop"][origin] / max(sums["area"][origin], 1.0)
                routes = self.routes_touching(origin)
                harbours = self.harbour_towns(self.parcels_of(origin))
                causes = [
                    ev.cause("Trade", f"{self.realms[origin]['name']} was among the world's busiest realms: "
                                      f"{routes} route{'s' if routes != 1 else ''} (roads, railways and sea "
                                      f"lanes) reaching its ground and {harbours} harbour "
                                      f"town{'s' if harbours != 1 else ''}, {density:.1f} people per km².",
                             "realm revenue and density"),
                ]
                event = ev.make_event(year=year, kind="plague", title=f"{plague['name'][0].upper()}{plague['name'][1:]}",
                                      subject=f"{self.realms[origin]['id']}", participants=[self.realms[origin]["name"]],
                                      realms=[self.realms[origin]["id"]], causes=causes,
                                      geometry=ev.point_geometry(self.g.lon[cap], self.g.lat[cap]),
                                      extra={"plague": plague["id"]})
                plague["event_id"] = event["id"]
                self.events.append(event)
        # Finish the stories of plagues that stopped this year.
        for plague in self.plagues:
            if plague["done"] and plague.get("told"):
                continue
            event = next((row for row in reversed(self.events) if row["id"] == plague.get("event_id")), None)
            if event is None:
                continue
            plague["told"] = plague["done"]
            names = [self.realms[r]["name"] for r in plague["hit"]]
            event["participants"] = list(dict.fromkeys(names))
            event["realms"] = list(dict.fromkeys(self.realms[r]["id"] for r in plague["hit"]))
            spread = [row for row in plague["spread"]]
            causes = event["causes"][:1]
            if spread:
                parts = [f"{self.realms[t]['name']} in {ev.dated(y)} ({'by road' if link == 'road' else 'by railway' if link == 'railway' else 'by sea' if link == 'sea' else 'over the border'} from {self.realms[s]['name']})"
                         for t, s, link, y in spread[:8]]
                causes.append(ev.cause("Spread", "It spread to " + ", ".join(parts) + ".", "realm links"))
            event["causes"] = causes
            ev.settle_event(event)
            event["deaths"] = float(plague["deaths"])
            event["consequence"] = (f"{ev.people(plague['deaths'])} died across {len(plague['hit'])} "
                                    f"realm{'s' if len(plague['hit']) != 1 else ''}.")
            last = max([plague["year"]] + [row[3] for row in spread])
            if last > plague["year"]:
                event["end_year"] = last + 1

    def _realm_links(self, r: int) -> List[Tuple[int, str]]:
        links: Dict[int, str] = {}
        for a_arr, b_arr, kind in ((self.adj_a, self.adj_b, "land"), (self.sea_a, self.sea_b, "sea")):
            if not a_arr.size:
                continue
            oa, ob = self.owner[a_arr], self.owner[b_arr]
            for x, y, pa, pb in ((oa, ob, a_arr, b_arr), (ob, oa, b_arr, a_arr)):
                hit = (x == r) & (y >= 0) & (y != r)
                for other, p, q in zip(y[hit].tolist(), pa[hit].tolist(), pb[hit].tolist()):
                    route = self.road_edges.get((min(p, q), max(p, q)))
                    mode = self.roads[route]["kind"] if route is not None else kind
                    link = "sea" if mode == "sea_lane" else mode
                    priority = {"land": 0, "sea": 1, "railway": 2, "road": 2}
                    if priority.get(link, 0) > priority.get(links.get(other), -1):
                        links[other] = link
        return sorted(links.items())

    def _strike(self, plague: Dict[str, Any], r: int, year: int, rng: np.random.Generator,
                source: Optional[int], link: Optional[str]) -> None:
        parcels = self.parcels_of(r)
        if not parcels.size:
            return
        rate = float(rng.uniform(0.08, 0.28))
        died = self.pop[parcels] * rate
        self.pop[parcels] -= died
        plague["deaths"] += float(died.sum())
        plague["hit"].append(r)
        plague["front"].append(r)
        if source is not None:
            plague["spread"].append([r, source, link, year])
        realm = self.realms[r]
        realm["stability"] = max(0.0, realm["stability"] - 0.12)
        realm["plague_year"] = year
        realm["plague_event"] = plague.get("event_id")
        self.note(r, year, "plague", f"{plague['name']} ({ev.dated(year)}), which killed {ev.share_text(rate)} of its people",
                  plague.get("event_id"))

    # 6b. Collapse ------------------------------------------------------

    def _collapse(self, year: int, rng: np.random.Generator, sums: Mapping[str, np.ndarray]) -> None:
        for r, realm in enumerate(list(self.realms)):
            if not self.alive(r) or realm["busy"] == year:
                continue
            parcels = self.parcels_of(r)
            if parcels.size < 4 or realm["stability"] >= 0.15:
                continue
            if rng.random() >= COLLAPSE_BASE * self.tempo:
                continue
            pin = self.protects_from_ending(r, -1, year)
            if pin is not None:
                # The realm stays whole; the pin holds it together.
                realm["stability"] = max(realm["stability"], 0.2)
                note = self._pin_hit(pin, None, self._pin_text(pin))
                self._log_pin_note(year, r, note, "kept from collapsing")
                continue
            count = int(np.clip(parcels.size // 6, 2, 5))
            seats = self._seats(r, parcels, count)
            if len(seats) < 2:
                continue
            assignment = self._nearest_seat(parcels, seats)
            causes = self._unrest_causes(r, sums)
            successors = []
            for k, seat in enumerate(seats):
                group = parcels[assignment == k]
                if not group.size:
                    continue
                if realm["capital"] in group.tolist():
                    continue
                new = self._new_realm(year, group, seat, parent=r, origin="collapse")
                successors.append(new)
            realm["stability"] = 0.45
            realm["busy"] = year
            names = [self.realms[s]["name"] for s in successors]
            if not successors:
                continue
            title = f"{realm['name']} breaks apart"
            changed = [[int(p), realm["id"], self.realms[s]["id"]] for s in successors for p in self.parcels_of(s)]
            event = ev.make_event(
                year=year, kind="collapse", title=title, subject=realm["id"],
                participants=[realm["name"]] + names, realms=[realm["id"]] + [self.realms[s]["id"] for s in successors],
                causes=causes,
                consequence=(f"{', '.join(names)} rose from its provinces; {realm['name']} retained "
                             f"{ev.frontier_text(int(self.parcels_of(r).size))}."),
                geometry=ev.area_geometry(self.g.labels, [p for s in successors for p in self.parcels_of(s)]),
                parcels=changed)
            self.events.append(event)
            for s in successors:
                self.note(s, year, "founding", f"its founding in the collapse of {realm['name']} ({ev.dated(year)})", event["id"])
            self.note(r, year, "collapse", f"its collapse in {ev.dated(year)}", event["id"])

    def _seats(self, r: int, parcels: np.ndarray, count: int) -> List[int]:
        """The capital and the most populous parcels far enough from one another."""
        capital = self.realms[r]["capital"]
        order = sorted(parcels.tolist(), key=lambda p: (-(self.pop[p] * (1.5 if self.seat_town(p) else 1.0)), p))
        seats = [capital]
        distance, _ = shortest_paths(self._network(), self.owner == r, seats)
        for p in order:
            if len(seats) >= count:
                break
            if p in seats:
                continue
            if distance[p] >= 500.0:
                seats.append(int(p))
                distance, _ = shortest_paths(self._network(), self.owner == r, seats)
        return seats

    def _nearest_seat(self, parcels: np.ndarray, seats: Sequence[int]) -> np.ndarray:
        """Which seat each parcel is nearest to over the realm's own ground (graph distance)."""
        allowed = np.zeros(self.P, bool)
        allowed[parcels] = True
        _, assignment = shortest_paths(self._network(), allowed, seats)
        # No seat in a component means it remains with the existing owner.
        # A nearby island never supplies an imaginary connecting path.
        return assignment[parcels]

    def _unrest_causes(self, r: int, sums: Mapping[str, np.ndarray]) -> List[Dict[str, str]]:
        """Why realm ``r`` came apart: its shocks, its stability and its reach.

        The shocks are the realm's famines, lean years, plagues, succession
        crises and lost wars of the last 25 years, the latest four told. A
        famine whose worst year so far killed under
        :data:`FAMINE_OPENING_FLOOR` of the realm's people is not one: it cost
        the realm no stability and opened it to no war, and it is not named,
        as a war does not name it. A lean year always killed that much, and
        shook the realm by its toll as a famine does.
        """
        realm = self.realms[r]
        causes = []
        since = self.year - 25
        tolls = {int(event["year"]): float(event.get("deaths_share") or 0.0) for event in self.events
                 if event["kind"] == "famine" and event["realms"] == [realm["id"]] and event["year"] >= since}
        shocks = [note for note in realm["notes"] if note[0] >= since
                  and note[1] in {"famine", "lean_year", "plague", "succession", "war_lost"}
                  and (note[1] != "famine" or tolls.get(note[0], 0.0) >= FAMINE_OPENING_FLOOR)][-4:]
        if shocks:
            causes.append(ev.cause("Shocks", f"{realm['name']} had suffered {', '.join(note[2] for note in shocks)}.",
                                   "realm record", events=[_note_event(note) for note in shocks]))
        causes.append(ev.cause("Stability", f"Its stability had fallen to {realm['stability']:.2f} "
                                            f"(0 = ungovernable, 1 = settled).", "stability"))
        parcels = self.parcels_of(r)
        if parcels.size:
            reachable = np.isfinite(self.dcap[parcels])
            far = float(np.max(self.dcap[parcels][reachable])) if reachable.any() else 0.
            disconnected = int((~reachable).sum())
            causes.append(ev.cause("Reach", f"It held {ev.km2(sums['area'][r])} across "
                                            f"{ev.frontier_text(int(parcels.size))}; its farthest connected province cost "
                                            f"{reach_text(far)} from the capital. "
                                            f"{disconnected} provinces had no controlled path to it.",
                                   "controlled parcel graph and recorded route geometry"))
        return causes

    def _new_realm(self, year: int, parcels: np.ndarray, seat: int, *, parent: int, origin: str,
                   name: Optional[str] = None, realm_id: Optional[str] = None,
                   family: Optional[str] = None) -> int:
        index = len(self.realms)
        heritage = int(self.heritage[seat]) if seat >= 0 else -1
        family = family or (self.realms[heritage]["family"] if heritage >= 0 else self.realms[parent]["family"]
                            if parent >= 0 else None)
        seat_name = self.seat_name(seat)
        revived = None
        if name is None and heritage >= 0 and heritage != parent and not self.alive(heritage):
            # A people long annexed takes its old name back.
            revived = self.realms[heritage]["name"]
            name = revived
            self.namer.taken.add(name.casefold())
        if name is None:
            name = self.namer.realm(family, f"{year}/{origin}/{seat}", seat_name)
        self.realms.append({
            "index": index, "id": realm_id or f"lh_{year}_{seat}", "name": name, "family": family,
            "culture_id": self.realms[heritage]["culture_id"] if heritage >= 0 else None,
            "capital": int(seat), "founded": year, "ended": None, "origin": origin,
            "parent": self.realms[parent]["id"] if parent >= 0 else None, "revived": revived,
            "treasury": 0.8, "stability": 0.6, "weariness": 0.0, "last_war": year,
            "busy": year, "rivals": [self.realms[parent]["id"]] if parent >= 0 else [], "allies": [],
            "political_sources": {key: "scenario" for key in ("rivals", "allies", "disputes")},
            "food": [], "notes": [], "famine_year": None, "famine_tolls": [], "lean_year": None,
            "plague_year": None, "lost_war_year": None, "crisis_year": None, "too_small": False,
            # A people keeps what it knew under its old crown.
            "technology": int(self.realms[parent].get("technology", 0) if parent >= 0 else
                              self.realms[heritage].get("technology", 0) if heritage >= 0 else 0),
            "era": _era_marks(),
        })
        self.capitals.append([year, index, int(seat)])
        self.transfer(parcels, index, year)
        # A people that takes its own crown is that crown's own.
        self.heritage[np.asarray(list(parcels), np.int64)] = index
        return index

    def transfer(self, parcels: Iterable[int], to: int, year: int) -> None:
        moved = []
        for p in sorted(set(int(x) for x in parcels)):
            old = int(self.owner[p])
            if old == to:
                continue
            self.owner[p] = to
            self.held_since[p] = year
            self.changes.append([year, p, to])
            moved.append(p)
            self.dirty(old, to)
            if old >= 0 and self.realms[old]["capital"] == p:
                self.realms[old]["capital"] = -1
        self.transfers_this_year += len(moved)
        for r in range(len(self.realms)):
            if self.alive(r) and not (self.owner == r).any():
                self.realms[r]["ended"] = year

    def _log_pin_note(self, year: int, r: int, note: Mapping[str, str], what: str) -> None:
        realm = self.realms[r]
        realm.setdefault("pin_notes", []).append([year, what, note["pin"]])

    # 6c. Secession -----------------------------------------------------

    def _allow_secession(self, r, seat, group, year):
        return True

    def _secession(self, year: int, rng: np.random.Generator, sums: Mapping[str, np.ndarray]) -> None:
        for r in range(len(self.realms)):
            realm = self.realms[r]
            if not self.alive(r) or realm["busy"] == year or realm["stability"] >= 0.48:
                continue
            parcels = self.parcels_of(r)
            if parcels.size < 5:
                continue
            hazard = SECESSION_BASE * self.tempo * (0.48 - realm["stability"]) / 0.48
            if rng.random() >= hazard:
                continue
            capital = realm["capital"]
            far = [p for p in parcels.tolist() if self.dcap[p] >= 0.5 * self.comfort_km and p != capital]
            if not far:
                continue
            # The unhappiest far province: far, foreign-born, populous.
            def score(p):
                foreign = 1.6 if self.heritage[p] != r else 1.0
                distance = self.dcap[p] if np.isfinite(self.dcap[p]) else self.comfort_km
                return (np.isfinite(self.dcap[p]), -(distance * foreign * (1.0 + (self.seat_town(p) is not None)) *
                         math.sqrt(max(self.pop[p], 1.0))), p)
            seat = sorted(far, key=score)[0]
            assignment = self._nearest_seat(parcels, [capital, seat])
            group = parcels[assignment == 1]
            if group.size < 1 or group.size > 0.5 * parcels.size:
                group = np.asarray([seat])
            if not self._allow_secession(r, seat, group, year):
                continue
            rebels = float(self.pop[group].sum()) ** 0.85 * 0.9
            if rebels <= 0:
                continue
            crown = self.strength(r, sums) * math.exp(-float(self.dcap[seat]) / self.reach_km)
            p_success = rebels ** 2 / (rebels ** 2 + crown ** 2)
            causes = self._unrest_causes(r, sums)
            heritage = int(self.heritage[seat])
            if heritage >= 0 and heritage != r:
                causes.append(ev.cause("People", f"{self.place_name(seat)} had been "
                                                  f"{self.realms[heritage]['name']}'s before "
                                                  f"{realm['name']} took it.", "parcel heritage"))
            causes.append(ev.cause("Distance", f"Capital access for {self.place_name(seat)}: {reach_text(self.dcap[seat])}; the crown could bring "
                                               f"{ev.pct(crown / max(crown + rebels, 1e-9))} of the force there.",
                                   "scenario strength fading with controlled path cost"))
            causes.append(self._ground_cause(group))
            realm["busy"] = year
            if rng.random() < p_success:
                new = self._new_realm(year, group, seat, parent=r, origin="secession")
                name = self.realms[new]["name"]
                revived = self.realms[new].get("revived")
                title = (f"{name} rises again from {realm['name']}" if revived
                         else f"{name} breaks away from {realm['name']}")
                event = ev.make_event(
                    year=year, kind="secession", title=title, subject=self.realms[new]["id"],
                    participants=[name, realm["name"]], realms=[self.realms[new]["id"], realm["id"]],
                    causes=causes,
                    consequence=f"{name} holds {ev.frontier_text(int(group.size))} "
                                f"({ev.km2(self.g.area[group].sum())}) with its seat at {self.place_name(seat)}.",
                    geometry=ev.area_geometry(self.g.labels, group),
                    parcels=[[int(p), realm["id"], self.realms[new]["id"]] for p in group])
                self.events.append(event)
                self.note(r, year, "secession", f"the loss of {name} in {ev.dated(year)}", event["id"])
                self.note(new, year, "founding", f"its secession from {realm['name']} ({ev.dated(year)})", event["id"])
                realm["stability"] = min(0.6, realm["stability"] + 0.15)
            else:
                realm["stability"] = max(0.0, realm["stability"] - 0.05)
                realm["treasury"] -= 0.5
                self.pop[group] *= 0.97
                self.events.append(ev.make_event(
                    year=year, kind="revolt", title=f"Revolt at {self.place_name(seat)} crushed by {realm['name']}",
                    subject=f"{realm['id']}-{seat}", participants=[realm["name"]], realms=[realm["id"]],
                    causes=causes, consequence="The province stayed; the crown's treasury paid for it.",
                    geometry=ev.point_geometry(self.g.lon[seat], self.g.lat[seat])))

    # 6d. War -------------------------------------------------------------

    def _contacts(self) -> Dict[Tuple[int, int], Dict[str, List[int]]]:
        """For every pair of realms that touch: their contact parcels, by land and by sea."""
        out: Dict[Tuple[int, int], Dict[str, List[int]]] = {}
        for a_arr, b_arr, kind in ((self.adj_a, self.adj_b, "land"), (self.sea_a, self.sea_b, "sea")):
            if not a_arr.size:
                continue
            oa, ob = self.owner[a_arr], self.owner[b_arr]
            hit = (oa != ob) & (oa >= 0) & (ob >= 0)
            for p, q, x, y in zip(a_arr[hit].tolist(), b_arr[hit].tolist(), oa[hit].tolist(), ob[hit].tolist()):
                for (r, s, mine, theirs) in ((x, y, p, q), (y, x, q, p)):
                    row = out.setdefault((r, s), {"land": [], "sea": [], "mine": []})
                    row[kind].append(theirs)
                    row["mine"].append(mine)
        return out

    def _war_factor(self, a: int, b: int) -> float:
        """A variant's own pull on a pair's war odds; exactly 1 in an ordinary run."""
        return 1.0

    def _learning_contacts(self) -> Dict[Tuple[int, int], Dict[str, List[int]]]:
        """The realms one can learn from at an era's end; in an ordinary run its neighbours."""
        return self._contacts()

    def _wars(self, year: int, rng: np.random.Generator, sums: Mapping[str, np.ndarray]) -> None:
        contacts = self._contacts()
        strength = {r: self.strength(r, sums) for r in range(len(self.realms)) if self.alive(r)}
        pairs = sorted(contacts)
        # Every pair has its chance in a fresh order each year, so no realm
        # always moves first.
        for index in rng.permutation(len(pairs)).tolist():
            a, b = pairs[index]
            if not (self.alive(a) and self.alive(b)):
                continue
            A, B = self.realms[a], self.realms[b]
            if A["busy"] == year or B["busy"] == year:
                continue
            contact = contacts[(a, b)]
            theirs = sorted(set(contact["land"] or contact["sea"]))
            if not theirs:
                continue
            by_sea = not contact["land"]
            if B["id"] in A["allies"]:
                relation = 0.05
            elif B["id"] in A["rivals"]:
                relation = 2.5
            else:
                relation = 1.0
            relation *= self._war_factor(a, b)
            mine = sorted(set(contact["mine"]))
            attack = strength.get(a, 0.0) * float(np.mean(np.exp(-self.dcap[mine] / self.reach_km)))
            rough = float(np.mean(self.g.rough[theirs]))
            # A small realm defends a compact, walled heartland.
            small = 1.4 if self.parcels_of(b).size <= 3 else 1.0
            central_defence = strength.get(b, 0.0) * float(np.mean(np.exp(-self.dcap[theirs] / self.reach_km)))
            local_defence = self.strength(b, sums, population=float(self.pop[theirs].sum()))
            defence = max(central_defence, local_defence) * (1.0 + 0.6 * rough) * small
            if defence <= 0 or attack <= 0:
                continue
            ratio = attack / defence
            # A crown with an empty treasury rarely starts a war it cannot pay for.
            ambition = min(1.2, 0.15 + 0.35 * min(max(A["treasury"], 0.0), 3.0)) * (
                1.0 if A["stability"] >= 0.3 else 0.3)
            ambition *= (1.0 - A["weariness"]) * (0.2 if year - A["last_war"] < 6 else 1.0)
            recent = lambda value: value is not None and year - value <= OPENING_YEARS  # noqa: E731
            opening, _toll, _kind = self._hunger_opening(b)
            opportunity = (min(max(ratio, 0.2), 3.0) ** 1.2) * (
                1.0 + FAMINE_OPENING_WEIGHT * opening + 1.2 * recent(B["plague_year"])
                + 2.0 * max(0.0, 0.45 - B["stability"]))
            hazard = min(0.25, WAR_BASE * self.tempo * ambition * opportunity * relation * (0.3 if by_sea else 1.0))
            if rng.random() >= hazard:
                continue
            # The balance of power: B's other neighbours, smaller than A and
            # no friends of it, send help rather than see A grow -- but never
            # a realm that is B's rival: rivals do not rescue each other.
            helpers = []
            for (x, c) in pairs:
                if x != b or c == a or not self.alive(c) or self.realms[c]["id"] in A["allies"]:
                    continue
                if (self.realms[c]["id"] in (B.get("rivals") or [])
                        or B["id"] in (self.realms[c].get("rivals") or [])):
                    continue
                if strength.get(c, 0.0) >= strength.get(a, 0.0) or self.realms[c]["busy"] == year:
                    continue
                frontier = sorted(set(contacts[(c, b)]["mine"])) if (c, b) in contacts else []
                attenuation = float(np.mean(np.exp(-self.dcap[frontier] / self.reach_km))) if frontier else 0.
                force = 0.35 * strength.get(c, 0.0) * attenuation
                if force > 0:
                    helpers.append((c, force))
            if helpers:
                defence += sum(value for _c, value in helpers)
            self._fight(year, rng, a, b, attack, defence, theirs, mine, sums, by_sea,
                        helpers=[c for c, _value in helpers])

    def _famine_opening(self, r: int) -> Tuple[float, Optional[List[Any]]]:
        """How far realm ``r``'s recent famines open it to its neighbours.

        The worst year of famine in the last :data:`OPENING_YEARS`, as a share
        of the realm's people, against :data:`FAMINE_OPENING_SHARE`: 0 for no
        famine, or for one whose worst year killed under
        :data:`FAMINE_OPENING_FLOOR` of the realm, 1 for one that killed
        :data:`FAMINE_OPENING_SHARE` or more. Returns the opening and that
        year's toll, ``[year, share of the realm, famine event id]``, or
        ``None`` when no famine opens the realm.
        """
        tolls = [row for row in self.realms[r].get("famine_tolls") or []
                 if self.year - row[0] <= OPENING_YEARS]
        if not tolls:
            return 0.0, None
        worst = max(tolls, key=lambda row: (row[1], row[0]))
        if float(worst[1]) < FAMINE_OPENING_FLOOR:
            return 0.0, None
        return min(1.0, float(worst[1]) / FAMINE_OPENING_SHARE), worst

    def _recent_famine(self, r: int) -> Optional[str]:
        """The famine that left realm ``r`` an opening to its neighbours, sized.

        A famine of the last :data:`OPENING_YEARS` makes war on a realm more
        likely in proportion to its worst year's toll, so the war says which
        famine, how many it killed and how much of an opening it made. One
        that killed under :data:`FAMINE_OPENING_FLOOR` of the realm made none,
        and is not named.
        """
        realm = self.realms[r]
        opening, toll = self._famine_opening(r)
        if toll is None:
            return None
        event = next((row for row in reversed(self.events) if row["id"] == toll[2]), None)
        if event is None:
            return None
        first, end = int(event["year"]), int(event.get("end_year") or event["year"] + 1)
        when = ev.dated_span(first, max(first, end - 1))
        return (f"{realm['name']} had suffered the famine of {when}, which killed "
                f"{ev.people(event.get('deaths', 0.0))} (at worst {ev.share_text(event.get('deaths_share', 0.0))} "
                f"of its people in a year). A famine of the last {OPENING_YEARS} years that killed at least "
                f"{ev.share_text(FAMINE_OPENING_FLOOR)} of a realm's people in a year opens it to its neighbours "
                f"in proportion to its toll, fully at {ev.share_text(FAMINE_OPENING_SHARE)}: this one made "
                + ("the full opening." if opening >= 1.0 else f"{ev.pct(opening)} of a full opening."))

    def _hunger_opening(self, r: int) -> Tuple[float, Optional[List[Any]], Optional[str]]:
        """One strongest annual hunger toll, never a sum of years or event kinds.

        Famine semantics are unchanged. Lean years need their actual annual
        receipts: a legacy label or a coalesced event's all-time peak cannot
        establish a recent toll. This is a scenario war hazard, not evidence
        that hunger historically caused a war or a calibrated forecast.
        """
        opening, toll = self._famine_opening(r)
        kind = "famine" if toll is not None else None
        for event in self._lean_events(self.realms[r]["id"]):
            if not event.get("id") or not event.get("affected_parcels"):
                continue
            first = event["year"]
            end = event.get("end_year") or first + 1
            for row in event.get("annual_tolls") or []:
                if not isinstance(row, Mapping):
                    continue
                year, share = row.get("year"), row.get("realm_share")
                deaths, population, local = row.get("deaths"), row.get("population"), row.get("worst_local_share")
                if (not all(isinstance(value, (int, float)) and math.isfinite(value)
                            for value in (year, share, deaths, population, local))
                        or year != int(year) or not first <= year < end
                        or not 0 <= self.year - year <= OPENING_YEARS
                        or population <= 0 or deaths <= 0
                        or not FAMINE_OPENING_FLOOR <= share < FAMINE_LOCAL_SHARE
                        or not 0 < local < FAMINE_LOCAL_SHARE
                        or (share > local and not math.isclose(share, local, rel_tol=1e-9))
                        or not math.isclose(share, deaths / population, rel_tol=1e-9)):
                    continue
                candidate = min(1.0, float(share) / FAMINE_OPENING_SHARE)
                # Famine wins an equal annual share, preserving its existing cause.
                if (toll is None or share > toll[1]
                        or (kind == "lean_year" and share == toll[1] and year > toll[0])):
                    opening, toll, kind = candidate, [int(year), float(share), event["id"]], "lean_year"
        return opening, toll, kind

    def _lean_events(self, realm_id: Any) -> List[Dict[str, Any]]:
        """One realm's lean-year events, in event order.

        Every contact pair asks every year, so the events are indexed as they
        are appended rather than scanned whole each time. The list only grows
        and an event keeps its kind and realms; a restore brings a new list,
        which is indexed afresh.
        """
        index = getattr(self, "_lean_index", None)
        if index is None or index[0] is not self.events:
            index = self._lean_index = [self.events, 0, {}]
        events, start, by_realm = index
        for event in events[start:]:
            realms = event.get("realms")
            if event.get("kind") == "lean_year" and isinstance(realms, list) and len(realms) == 1:
                by_realm.setdefault(realms[0], []).append(event)
        index[1] = len(events)
        return by_realm.get(realm_id, [])

    def _lean_war_receipt(self, r: int) -> Optional[Dict[str, Any]]:
        opening, toll, kind = self._hunger_opening(r)
        if kind != "lean_year":
            return None
        return {"event_id": toll[2], "realm": self.realms[r]["id"], "year": toll[0],
                "annual_share": toll[1], "opening": opening,
                "hunger_multiplier": 1.0 + FAMINE_OPENING_WEIGHT * opening,
                "source": "lean_year annual_tolls; scenario war-opening rule"}

    def _war_causes(self, a: int, b: int, attack: float, defence: float, front_a: float,
                    front_b: float, sums: Mapping[str, np.ndarray]) -> List[Dict[str, str]]:
        """Why A went to war with B, strongest reason first."""
        A, B = self.realms[a], self.realms[b]
        causes = []
        drought = self._drought_cause(b)
        if drought is not None:
            fall = self._surplus_fall(b, drought["year"])
            text = (f"{fall} after {ev.drought_of(drought['year'])}" if fall else
                    f"{B['name']}'s harvest fell to {ev.pct(drought['harvest'])} of normal in "
                    f"{ev.drought_of(drought['year'])}")
            text += (f": rain over its farmland came to {ev.pct(drought['rain'])} of normal, "
                     f"{ev.pct(drought['worst_rain'])} around {self.place_name(drought['worst'])}.")
            causes.append(ev.cause("Drought", text, "climate zone anomaly × the ground's rain variability"))
        lean = self._lean_war_receipt(b)
        famine = self._recent_famine(b) if lean is None else None
        if famine is not None:
            causes.append(ev.cause("Famine", famine, "realm record; famines make a realm an opening",
                                   events=[self._famine_opening(b)[1][2]]))
        if lean is not None:
            causes.append(ev.cause("Lean year", f"The recorded lean year in {B['name']} in {ev.dated(lean['year'])} "
                                   f"killed {ev.share_text(lean['annual_share'])} of its pre-harvest population, "
                                   "while every province lost under 1.5%. In this scenario, the strongest "
                                   f"annual hunger toll of the last {OPENING_YEARS} years opens the realm "
                                   "to its neighbours: 0.1% is the floor and 1.0% gives the full opening. "
                                   f"This receipt gives {ev.pct(lean['opening'])} of a full opening, making "
                                   f"the hunger term {lean['hunger_multiplier']:.3f}× its baseline. "
                                   "Repeated years and famine do not add together; war remains a chance, "
                                   "not a necessary outcome. This is a storytelling assumption, not a calibrated forecast.",
                                   f"event {lean['event_id']}, annual_tolls year {ev.dated(lean['year'])}; scenario war-opening rule",
                                   events=[lean["event_id"]]))
        if B["plague_year"] is not None and self.year - B["plague_year"] <= OPENING_YEARS:
            causes.append(ev.cause("Plague", f"{B['name']} was still burying the dead of the plague of "
                                             f"{ev.dated(B['plague_year'])}.", "realm record", events=[B.get("plague_event")]))
        if B["stability"] < 0.45:
            why = [note for note in B["notes"] if note[0] >= self.year - 15
                   and note[1] in {"succession", "war_lost", "secession"}]
            causes.append(ev.cause("Division", f"{B['name']} was divided (stability {B['stability']:.2f}"
                                               + (f", after {why[-1][2]}" if why else "") + ").", "stability",
                                   events=[_note_event(why[-1])] if why else ()))
        def purse(realm: Mapping[str, Any]) -> str:
            held = max(realm["treasury"], 0.0)
            return "was empty" if held < 0.05 else f"held {ev.years_of(held)} of revenue"
        causes.append(ev.cause("Treasuries", f"{A['name']}'s treasury {purse(A)}; {B['name']}'s {purse(B)}.",
                               "treasury in years of revenue"))
        causes.append(ev.cause("Strength", f"At the frontier {A['name']} could bring "
                                           f"{attack / max(defence, 1e-9):.1f}× the force {B['name']} could: "
                                           f"capital access for {A['name']}: {reach_text(front_a)}; "
                                           f"for {B['name']}: {reach_text(front_b)}. "
                                           "Defence is at least the scenario force of local frontier residents.",
                               "controlled path attenuation and local defence floor"))
        if B["id"] in A["rivals"]:
            dispute = next((text.split(":", 1)[1].strip() for text in A.get("disputes") or []
                            if text.split(":", 1)[0].strip().casefold() == B["name"].casefold() and ":" in text), "")
            dispute = dispute.replace("[[", "").replace("]]", "")
            status = A.get("political_sources", {}).get("rivals", "legacy")
            basis = ("the author's starting rivalry" if status == "author" else
                     "a rivalry created during this scenario" if status == "scenario" else
                     "a suggested starting rivalry" if status == "generated_suggestion" else
                     "an unverified saved rivalry used as a starting assumption")
            text = f"This run uses {basis} between {A['name']} and {B['name']}."
            if dispute:
                dispute_status = A.get("political_sources", {}).get("disputes", "legacy")
                text += f" The saved dispute ({dispute_status.replace('_', ' ')}) is: {dispute}."
            source = ("history engine: scenario rivalry" if status == "scenario" else
                      f"world_lore.json rivals: {status}; scenario initial condition")
            causes.append(ev.cause("Rivalry", text, source))
        return causes

    def _fight(self, year: int, rng: np.random.Generator, a: int, b: int, attack: float, defence: float,
               theirs: List[int], mine: List[int], sums: Mapping[str, np.ndarray], by_sea: bool,
               helpers: Sequence[int] = ()) -> None:
        A, B = self.realms[a], self.realms[b]
        A["busy"] = B["busy"] = year
        A["last_war"] = B["last_war"] = year
        duration = int(rng.integers(1, 5))
        p_win = attack ** 2 / (attack ** 2 + defence ** 2)
        won = rng.random() < p_win
        ratio = attack / defence
        front_a = float(np.mean(self.dcap[mine]))
        front_b = float(np.mean(self.dcap[theirs]))
        causes = self._war_causes(a, b, attack, defence, front_a, front_b, sums)
        lean_receipt = self._lean_war_receipt(b)
        if helpers:
            names = [self.realms[c]["name"] for c in helpers]
            names = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
            causes.append(ev.cause("Allies", f"{names} came to {B['name']}'s aid against the larger "
                                             f"{A['name']}.", "balance of power"))
        b_parcels = self.parcels_of(b)
        # Notes this war leaves, given the war's event id once it is told.
        told: List[List[Any]] = []
        pins_noted: List[Dict[str, str]] = []
        taken: List[int] = []
        annex = False
        winner, loser = (a, b) if won else (b, a)
        if won:
            A["treasury"] -= 0.6
            B["treasury"] -= 0.8
            A["weariness"] = min(1.0, A["weariness"] + 0.15)
            B["stability"] = max(0.0, B["stability"] - 0.12)
            A["stability"] = min(1.0, A["stability"] + 0.04)
            count = int(np.clip(1 + math.floor((ratio - 1.0) * 1.5), 1, 4))
            count = min(count, max(1, int(math.ceil(0.4 * b_parcels.size))))
            # Swallowing a whole realm takes a decisive war, not a skirmish.
            annex = (ratio >= 1.6 and b_parcels.size <= count + 1) or (
                ratio >= 3.0 and B["stability"] < 0.3 and b_parcels.size <= 6)
            if not annex:
                count = min(count, b_parcels.size - 1)
            if annex:
                pin = self.protects_from_ending(b, a, year)
                if pin is not None:
                    annex = False
                    pins_noted.append(self._pin_hit(pin, None, self._pin_text(pin)))
            taken = b_parcels.tolist() if annex else self._frontier_take(a, b, theirs, count)
            if not annex and B["capital"] in taken:
                pin = self.protects_from_ending(b, a, year)
                if pin is not None or len(taken) >= b_parcels.size:
                    taken = [p for p in taken if p != B["capital"]]
                    if pin is not None:
                        pins_noted.append(self._pin_hit(pin, None, self._pin_text(pin)))
        else:
            A["treasury"] -= 0.8
            B["treasury"] -= 0.5
            A["stability"] = max(0.0, A["stability"] - 0.1)
            A["weariness"] = min(1.0, A["weariness"] + 0.2)
            A["lost_war_year"] = year
            told.append(self.note(a, year, "war_lost", f"its defeat by {B['name']} in {ev.dated(year)}"))
            if rng.random() < 0.35 and not by_sea:
                taken = self._frontier_take(b, a, mine, 1)
                if self.parcels_of(a).size <= len(taken):
                    taken = []
                if A["capital"] in taken:
                    taken = []
        border = self.border_pin(a, b, year)
        if border is not None and taken:
            pins_noted.append(self._pin_hit(border, None, self._pin_text(border)))
            taken = []
            annex = False
        # Towns renamed by a conqueror of another tongue.
        renames = []
        ends = []
        conqueror = self.realms[winner]
        for p in taken:
            seat = self.seat_town(p)
            if seat is None or seat["family"] == conqueror["family"] or not conqueror["family"]:
                continue
            if rng.random() < 0.22:
                pin = self.town_pin(seat)
                if pin is not None:
                    pins_noted.append(self._pin_hit(pin, None, self._pin_text(pin)))
                    continue
                new_name = self.namer.town(conqueror["family"], f"{year}/rename/{seat['id']}")
                renames.append({"from": seat["name"], "to": new_name})
                seat["names"].append([year, new_name])
                seat["history"].append([year, "renamed", new_name])
                seat["name"] = new_name
                seat["family"] = conqueror["family"]
        # A sack: a town of the loser burned in the war's last year.
        if taken and rng.random() < 0.06:
            for p in taken:
                seat = self.seat_town(p)
                if seat is None or seat["tier"] < 2:
                    continue
                pin = self.town_pin(seat)
                if pin is not None:
                    pins_noted.append(self._pin_hit(pin, None, self._pin_text(pin)))
                    break
                self._end_town(seat, year, "sacked")
                ends.append(seat["name"])
                self.pop[p] *= 0.7
                break
        road = self.road_between(taken, self.parcels_of(winner)) if taken else None
        if road is not None:
            built = f"built in year {ev.dated(road['year'])}" if road["year"] is not None else "of old"
            causes.append(ev.cause("Route", f"The advance followed {road['name']}, {built}.", "roads"))
        elif by_sea and taken:
            causes.append(ev.cause("Route", "The war was carried by sea between the two coasts.", "sea links"))
        if taken:
            causes.append(self._ground_cause(np.asarray(taken), "ground taken"))
        for note in pins_noted:
            causes.append(ev.cause("Pin", f"held by your pin: {note['text']}", "history pins"))
        before_area = float(self.g.area[self.parcels_of(winner)].sum())
        self.pop[taken] *= 0.96
        if taken:
            self.transfer(taken, winner, year)
        after_area = float(self.g.area[self.parcels_of(winner)].sum())
        place = ", ".join(dict.fromkeys(self.place_name(p) for p in taken[:3] if self.seat_name(p))) or None
        W, L = self.realms[winner], self.realms[loser]
        if annex and taken:
            kind, title = "annexation", f"{W['name']} annexes {L['name']}"
            consequence = (f"{L['name']} is no more; {W['name']} now holds {ev.km2(after_area)} "
                           f"({ev.share_text(after_area / self.land_km2)} of {LAND_BASIS}).")
            told.append(self.note(winner, year, "annexed", f"its annexation of {L['name']} in {ev.dated(year)}"))
        elif taken:
            kind = "conquest"
            what = place or ev.frontier_text(len(taken))
            title = (f"{W['name']} takes {what} from {L['name']}" if won
                     else f"{W['name']} throws back {L['name']} and takes {what}")
            consequence = (f"{W['name']} grew from {ev.km2(before_area)} to {ev.km2(after_area)}; "
                           f"{L['name']} keeps {ev.frontier_text(int(self.parcels_of(loser).size))}.")
            told.append(self.note(loser, year, "war_lost", f"its loss of {place or 'ground'} to {W['name']} in {ev.dated(year)}"))
        else:
            kind = "war"
            title = (f"{A['name']} defeats {B['name']}, but no ground changes hands" if won
                     else f"{A['name']}'s war on {B['name']} fails")
            consequence = (f"{W['name']} held the field, but no ground changed hands."
                           if not pins_noted else "No ground changed hands.")
        geometry = (ev.area_geometry(self.g.labels, taken) if taken
                    else ev.point_geometry(self.g.lon[theirs[0]], self.g.lat[theirs[0]]))
        event = ev.make_event(
            year=year, kind=kind, title=title, subject=f"{A['id']}-{B['id']}",
            participants=[A["name"], B["name"]], realms=[A["id"], B["id"]], causes=causes,
            consequence=consequence, geometry=geometry,
            parcels=[[int(p), L["id"], W["id"]] for p in taken], ends=ends, renames=renames,
            end_year=year + duration if duration > 1 else None, pins=pins_noted,
            extra={"winner": W["id"], "loser": L["id"],
                   **({"hunger_opening": lean_receipt} if lean_receipt is not None else {})},
            # A skirmish over one stretch of country with no city in it is
            # in the log and the tracer; the Chronicle tells the wars that
            # took cities, several provinces, or a whole realm.
            prominence=None if (annex or len(taken) >= 2 or any(
                (self.seat_town(p) or {}).get("tier", 2) < 2 for p in taken)) else 1)
        self.events.append(event)
        for row in told:
            row[3] = event["id"]
        for note in pins_noted:
            state = self.pin_state[note["pin"]]
            if event["id"] not in state["events"]:
                state["events"].append(event["id"])

    def _frontier_take(self, a: int, b: int, front: List[int], count: int) -> List[int]:
        """Up to ``count`` of b's parcels, starting at the front and along roads first."""
        b_set = set(self.parcels_of(b).tolist())
        a_set = set(self.parcels_of(a).tolist())

        def priority(p: int) -> Tuple[float, int]:
            road = any((min(p, q), max(p, q)) in self.road_edges for q in self.g.neighbours[p] if q in a_set)
            return (-(2.0 if road else 1.0) * (1.0 + self.g.capacity[p] / max(self.g.capacity.max(), 1.0)), p)
        frontier = sorted((p for p in front if p in b_set), key=priority)
        taken: List[int] = []
        for p in frontier:
            if len(taken) >= count:
                break
            taken.append(p)
        while len(taken) < count:
            ring = sorted({q for p in taken for q in self.g.neighbours[p] if q in b_set and q not in taken},
                          key=priority)
            if not ring:
                break
            taken.append(ring[0])
        return taken

    # 6e. Expansion into unclaimed ground -------------------------------

    def _expansion_plan(self, realm: int, target: int):
        """Move only reachable residents, with room and a normal-year food budget."""
        from .history_food import regions
        prospective = self.owner.copy()
        prospective[target] = realm
        groups = regions(prospective, self._food_edges()[0])
        members = np.flatnonzero(groups == groups[target])
        source = members[self.owner[members] == realm]
        total = float(self.pop[source].sum())
        room = max(0., .9 * float(self.g.capacity[target]) - float(self.pop[target]))
        requested = min(.03 * total, room)
        if requested <= 1e-8 or not total:
            return source, 0.
        need = float(self.pop[members].sum())

        def harvest(moved):
            # A normal year's food, fields and beyond, as the realm would hold the ground.
            left = self.pop[source] * (1. - moved/total)
            there = np.asarray([target])
            return float(sum(part.sum() for part in self._supply(source, left, self.owner[source]))
                         + sum(part.sum() for part in self._supply(
                             there, self.pop[there] + moved, np.asarray([realm]))))

        if harvest(requested) >= need:
            return source, requested
        if harvest(0.) < need:
            return source, 0.
        low, high = 0., requested
        for _ in range(40):
            middle = (low+high)/2.
            if harvest(middle) >= need:
                low = middle
            else:
                high = middle
        return source, low

    def _expansion(self, year: int, rng: np.random.Generator, sums: Mapping[str, np.ndarray]) -> None:
        free = self.owner < 0
        if not free.any():
            return
        claims: Dict[int, List[int]] = {}
        for a_arr, b_arr in ((self.adj_a, self.adj_b), (self.sea_a, self.sea_b)):
            if not a_arr.size:
                continue
            oa, ob = self.owner[a_arr], self.owner[b_arr]
            for x, y, q in ((oa, ob, b_arr), (ob, oa, a_arr)):
                hit = (x >= 0) & (y < 0)
                for r, p in zip(x[hit].tolist(), q[hit].tolist()):
                    claims.setdefault(r, []).append(p)
        for r in sorted(claims):
            realm = self.realms[r]
            if not self.alive(r) or realm["busy"] == year or realm["stability"] < 0.35:
                continue
            parcels = self.parcels_of(r)
            fullness = float(self.pop[parcels].sum() / max(self.g.capacity[parcels].sum(), 1e-9))
            pressure = max(0.0, (fullness - 0.6) / 0.4)
            if rng.random() >= EXPANSION_BASE * self.tempo * pressure:
                continue
            options = sorted(set(claims[r]), key=lambda p: (-self.g.capacity[p], p))
            options = [p for p in options if self.owner[p] < 0 and self.g.capacity[p] > 0]
            if not options:
                continue
            plan = next(((p, source, movers) for p in options
                         for source, movers in [self._expansion_plan(r, p)] if movers > 1e-8), None)
            if plan is None:
                continue
            p, source, movers = plan
            realm["busy"] = year
            self.transfer([p], r, year)
            self.heritage[p] = r if self.heritage[p] < 0 else self.heritage[p]
            leaving = self.pop[source] * (movers / float(self.pop[source].sum()))
            settlers = float(leaving.sum())
            self.pop[source] -= leaving
            self.pop[p] += settlers
            self.peak[p] = max(self.peak[p], self.pop[p])
            causes = [ev.cause("Pressure", f"{realm['name']}'s settlement capacity was {ev.pct(min(fullness, 1.0))} full; "
                                           f"{ev.people(settlers)} settlers moved from connected territory.", "population against residence capacity"),
                      ev.cause("Food and room", "The receiving province has spare residence capacity, and the connected region can cover its combined food need in a reference year after this move. Future weather and political access remain uncertain.", "reference harvest and recorded access"),
                      self._ground_cause(np.asarray([p]), "new ground")]
            town = self.seat_town(p)
            founded = None
            if town is None and self.g.capacity[p] > np.percentile(self.g.capacity, 40):
                founded = self._found_town(year, p, realm)
            if founded is not None:
                title = f"{realm['name']} founds {founded['name']}"
                kind = "town_founded"
                geometry = ev.point_geometry(founded["lon"], founded["lat"])
            else:
                title = f"{realm['name']} settles {self.place_name(p)}"
                kind = "settled"
                geometry = ev.area_geometry(self.g.labels, [p])
            self.events.append(ev.make_event(
                year=year, kind=kind, title=title, subject=f"{realm['id']}-{p}", participants=[realm["name"]],
                realms=[realm["id"]], causes=causes,
                consequence=f"{realm['name']} now holds {ev.frontier_text(int(parcels.size) + 1)}.",
                geometry=geometry, parcels=[[int(p), None, realm["id"]]],
                settlements=[founded["id"]] if founded else []))

    def _found_town(self, year: int, parcel: int, realm: Mapping[str, Any]) -> Dict[str, Any]:
        index = len(self.towns)
        name = self.namer.town(realm["family"], f"{year}/found/{parcel}")
        lon, lat = float(self.g.lon[parcel]), float(self.g.lat[parcel])
        # The country's people when the town is founded: its growth is told
        # from there, not from a year it did not stand in.
        town = {"index": index, "id": f"lh{year}_{parcel}", "name": name, "names": [[year, name]], "tier": 2,
                "parcel": int(parcel), "lon": lon, "lat": lat, "alive": True, "founded": year, "ended": None,
                "origin": "founded", "family": realm["family"], "port": False,
                "founded_population": float(self.pop[parcel]), "history": [[year, "founded", name]]}
        self.towns.append(town)
        return town

    # 6f. Roads -------------------------------------------------------------

    def _roads(self, year: int, rng: np.random.Generator, sums: Mapping[str, np.ndarray]) -> None:
        comp = self._road_components()
        for r in range(len(self.realms)):
            realm = self.realms[r]
            if not self.alive(r) or realm["treasury"] < 2.0 or realm["stability"] < 0.5:
                continue
            if rng.random() >= ROAD_BASE * self.tempo:
                continue
            parcels = self.parcels_of(r)
            capital = realm["capital"]
            targets = [p for p in parcels.tolist() if p != capital and self.seat_town(p) is not None
                       and comp[p] != comp[capital]]
            if not targets:
                continue
            target = max(targets, key=lambda p: (self.pop[p], -p))
            path = self._path(capital, target, set(parcels.tolist()))
            if not path or len(path) < 2:
                continue
            name = f"{self.place_name(capital)}–{self.place_name(target)} road"
            line = [(self.g.lon[p], self.g.lat[p]) for p in path]
            index = self._add_road(name, path, year, [list(pt) for pt in line])
            comp = self._road_components()
            self.dirty(r)
            realm["treasury"] -= 1.0
            length = sum(float(gc_km(self.g.lat[p], self.g.lon[p], self.g.lat[q], self.g.lon[q], self.g.radius_km))
                         for p, q in zip(path, path[1:]))
            self.events.append(ev.make_event(
                year=year, kind="road", title=f"{realm['name']} builds the {name}", subject=f"{realm['id']}-{target}",
                participants=[realm["name"]], realms=[realm["id"]],
                causes=[ev.cause("Treasury", f"{realm['name']} had {ev.years_of(realm['treasury'] + 1.0)} of revenue "
                                             f"in hand and was settled (stability {realm['stability']:.2f}).",
                                 "treasury and stability"),
                        ev.cause("Purpose", f"{self.place_name(target)}, its most populous town off the roads, "
                                            f"was joined to the capital by a {ev.distance_text(length)} schematic parcel path.", "realm towns and history parcel centres")],
                consequence="The route joins the history network: connected regions may share food, "
                            "with scenario bonuses to trade and political reach.",
                geometry=ev.line_geometry(line), extra={"road": index},
                prominence=2 if length >= 700.0 else 1))

    def _path(self, start: int, goal: int, allowed: Set[int]) -> List[int]:
        import heapq
        dist = {start: 0.0}
        prev: Dict[int, int] = {}
        heap = [(0.0, start)]
        while heap:
            d, p = heapq.heappop(heap)
            if p == goal:
                break
            if d > dist.get(p, math.inf):
                continue
            for q in sorted(self.g.neighbours[p]):
                if q not in allowed:
                    continue
                nd = d + float(gc_km(self.g.lat[p], self.g.lon[p], self.g.lat[q], self.g.lon[q], self.g.radius_km)) \
                    * (1.0 + 2.0 * self.g.rough[q])
                if nd < dist.get(q, math.inf):
                    dist[q] = nd
                    prev[q] = p
                    heapq.heappush(heap, (nd, q))
        if goal not in dist:
            return []
        path = [goal]
        while path[-1] != start:
            path.append(prev[path[-1]])
        return path[::-1]

    # 6g. Towns -------------------------------------------------------------

    def _towns(self, year: int, rng: np.random.Generator) -> None:
        for town in self.towns:
            if not town["alive"] or town["parcel"] < 0:
                continue
            p = town["parcel"]
            owner = int(self.owner[p])
            if owner < 0:
                continue
            realm = self.realms[owner]
            if (town["tier"] == 2 and self.pop[p] > 0
                    and self.pop[p] >= TOWN_GROWTH_FACTOR * self._growth_base(town, p)
                    and self.pop[p] >= 0.8 * self.g.capacity[p] and self.seat_town(p) is town
                    and rng.random() < TOWN_GROWTH_BASE * self.tempo):
                town["tier"] = 1
                town["history"].append([year, "grown", town["name"]])
                self.events.append(ev.make_event(
                    year=year, kind="town_grown", title=f"{town['name']} grows into a regional centre",
                    subject=town["id"], participants=[realm["name"], town["name"]], realms=[realm["id"]],
                    causes=[ev.cause("Growth", self._growth_text(town, p), "parcel population"),
                            self._ground_cause(np.asarray([p]))],
                    geometry=ev.point_geometry(town["lon"], town["lat"]), settlements=[town["id"]]))
                continue
            if town["tier"] < 2 or p == realm["capital"] or self.peak[p] <= 0:
                continue
            emptied = self.pop[p] / max(self.peak[p], 1e-9)
            if emptied < 0.55 and rng.random() < ABANDON_BASE * self.tempo * (0.55 - emptied) / 0.55:
                pin = self.town_pin(town)
                if pin is not None:
                    self.pop[p] = max(self.pop[p], 0.55 * self.peak[p])
                    self._pin_hit(pin, None, self._pin_text(pin))
                    continue
                self._end_town(town, year, "abandoned")
                shock_records = self._town_shock_records(owner, p, year)[-3:]
                shocks = [row[1] for row in shock_records]
                local_wars = [row[2] for row in shock_records if row[2] is not None]
                # The famines and plagues told cite the events that told them.
                told = {(note[0], note[2]): _note_event(note) for note in realm["notes"]}
                cited = [row[2] or told.get((row[0], row[1])) for row in shock_records]
                self.events.append(ev.make_event(
                    year=year, kind="town_abandoned", title=f"{town['name']} is abandoned", subject=town["id"],
                    participants=[realm["name"], town["name"]], realms=[realm["id"]],
                    causes=[ev.cause("Emptying", f"The country around {town['name']} had fallen to "
                                                 f"{ev.pct(emptied)} of its peak population"
                                                 + (f", after {', '.join(shocks)}" if shocks else "") + ".",
                                     "parcel population; recorded local war parcel transfers (local_war_events)"
                                     if local_wars else "parcel population",
                                     events=cited), self._ground_cause(np.asarray([p]))],
                    geometry=ev.point_geometry(town["lon"], town["lat"]), settlements=[town["id"]],
                    ends=[town["name"]],
                    extra={"local_war_events": local_wars} if local_wars else None))

    def _growth_base(self, town: Mapping[str, Any], p: int) -> float:
        """The country's people a town's growth is measured from.

        A town of the saved world grows from the start of the run. A town
        founded since grows from its founding, settlers included: measured
        from the start, the settlers who founded it were growth enough.
        """
        then = town.get("founded_population")
        if town.get("founded") is not None and then is not None:
            return float(then)
        return float(self.initial_pop[p])

    def _growth_text(self, town: Mapping[str, Any], p: int) -> str:
        """How the country around a growing town grew, from where its growth is measured."""
        name, now = town["name"], ev.people(self.pop[p])
        founded, then = town.get("founded"), town.get("founded_population")
        if founded is None or then is None:
            return (f"The country around {name} grew from {ev.people(self.initial_pop[p])} people in "
                    f"{ev.dated(self.params.start_year)} to {now}.")
        return (f"The country around {name} grew from {ev.people(then)} people when {name} was founded "
                f"there in {ev.dated(founded)}, settlers included, to {now}.")

    def _town_shocks(self, r: int, p: int, year: int) -> List[str]:
        """Recent famines, plagues and recorded war losses local to parcel ``p``."""
        return [row[1] for row in self._town_shock_records(r, p, year)]

    def _town_shock_records(self, r: int, p: int, year: int) -> List[Tuple[int, str, Optional[str]]]:
        """Local shock descriptions with the identity of any war they cite.

        A famine is the town's only where it was a famine in the town's own
        province: where a year of it killed :data:`FAMINE_LOCAL_SHARE` of the
        province's people, the measure that makes a famine at all. The realm's
        other famines did not empty this country, nor did one that reached it
        only thinly: over 20 measured runs, 3 of the 708 famines reaching an
        abandoned town's province killed 0.2-1.3% of its people in their worst
        year, 0.3-1% of its fall from its peak, where the famines named made
        2-54% of the fall (tenth to ninetieth percentile; cross-output audit
        3, probes/history3_town_famines.py). The realm-wide toll is not the
        measure: a famine that killed under 0.1% of a large realm killed up
        to a quarter of a named town's own country. A lean year, under that
        share in every province, is never one. A plague is the town's only
        if the province was the realm's when it struck.

        A realm's defeat elsewhere does not directly empty this province.
        A war belongs here only where its recorded parcel transfer names
        this province, its loser and its winner: the fight reduces the
        population of the taken parcels. That local loss stays with the
        ground after ownership changes. Describe the taking of the province,
        not a defeat of the town or its present realm. Read one record per
        actual war event, never the realm's potentially repeated loss notes.
        An authored realm-end transfer is political, with no combat loss;
        its explicit origin marker excludes it. Protective notes on an
        actual fight do not exclude that fight. Unknown subjects and missing
        event identities are not evidence, and repeated raw event IDs are
        cited only once.
        This is recorded scenario context, not proof that war caused the
        town's later abandonment.
        """
        realm = self.realms[r]
        hungry = {event["year"] for event in self.events if event["kind"] == "famine"
                  and event["realms"] == [realm["id"]] and p in event["famine_parcels"]}
        records = [(y, text, None) for y, kind, text, *_ in realm["notes"] if year - 30 <= y <= year
                   and kind in {"famine", "plague"} and (kind != "famine" or y in hungry)
                   and (kind != "plague" or self._owner_before(p, y) == r)]
        names = {row["id"]: row["name"] for row in self.realms}
        seen_wars: Set[str] = set()
        for event in self.events:
            winner, loser = event.get("winner"), event.get("loser")
            event_id = event.get("id")
            if (event["kind"] not in {"conquest", "annexation"} or not year - 30 <= event["year"] <= year
                    or event.get("transfer_origin") == "authored_realm_end"
                    or winner not in names or loser not in names or winner == loser
                    or not isinstance(event_id, str) or not event_id or event_id in seen_wars
                    or [p, loser, winner] not in event.get("parcels", [])):
                continue
            seen_wars.add(event_id)
            text = f"the taking of this province by {names[winner]} in year {ev.dated(event['year'])}"
            records.append((event["year"], text, event_id))
        return sorted(records, key=lambda row: row[0])

    def _owner_before(self, p: int, year: int) -> int:
        """Which realm held parcel ``p`` as ``year`` began, from the run's change log."""
        owner = self.start_owner[p]
        for when, parcel, to in self.changes:
            if when >= year:
                break
            if parcel == p:
                owner = to
        return int(owner)

    # Pins due this year --------------------------------------------------

    def _pins_due(self, year: int) -> None:
        for pin in self.pins:
            if pin.get("year") != year:
                continue
            if pin["kind"] == "realm_ends":
                self._pin_realm_ends(year, pin)
            elif pin["kind"] == "realm_founded":
                self._pin_realm_founded(year, pin)

    def _pin_realm_ends(self, year: int, pin: Mapping[str, Any]) -> None:
        r = self._realm_index(pin["realm"])
        state = self.pin_state[pin["id"]]
        if r < 0 or not self.alive(r):
            state["status"] = "held" if r >= 0 and self.realms[r]["ended"] is not None else "broken"
            if state["status"] == "broken":
                state["reason"] = "No such realm in this run."
            return
        self._refresh()
        sums = self._sums()
        parcels = self.parcels_of(r)
        contacts = self._contacts()
        neighbours = sorted({s for (x, s) in contacts if x == r and self.alive(s)},
                            key=lambda s: (-self.strength(s, sums), s))
        neighbours = [s for s in neighbours if self.protects_from_ending(r, s, year + 1) is None]
        realm = self.realms[r]
        note = self._pin_hit(pin, None, self._pin_text(pin))
        causes = self._unrest_causes(r, sums)
        causes.append(ev.cause("Pin", f"held by your pin: {note['text']}", "history pins"))
        if neighbours:
            winner = neighbours[0]
            W = self.realms[winner]
            self.transfer(parcels, winner, year)
            event = ev.make_event(
                year=year, kind="annexation", title=f"{W['name']} annexes {realm['name']}", subject=f"{W['id']}-{realm['id']}",
                participants=[W["name"], realm["name"]], realms=[W["id"], realm["id"]], causes=causes,
                consequence=f"{realm['name']} is no more; its ground passed to its strongest neighbour, {W['name']}.",
                geometry=ev.area_geometry(self.g.labels, parcels),
                parcels=[[int(p), realm["id"], W["id"]] for p in parcels], pins=[note],
                extra={"winner": W["id"], "loser": realm["id"],
                       "transfer_origin": "authored_realm_end"})
        else:
            # No neighbour to take it: it falls apart into its peoples' own lands.
            self.transfer(parcels, -1, year)
            event = ev.make_event(
                year=year, kind="realm_end", title=f"The end of {realm['name']}", subject=realm["id"],
                participants=[realm["name"]], realms=[realm["id"]], causes=causes,
                consequence=f"{realm['name']}'s lands fell out of any crown's hands.",
                geometry=ev.area_geometry(self.g.labels, parcels),
                parcels=[[int(p), realm["id"], None] for p in parcels], pins=[note])
        self.events.append(event)
        state["events"].append(event["id"])

    def _pin_realm_founded(self, year: int, pin: Mapping[str, Any]) -> None:
        state = self.pin_state[pin["id"]]
        town = next((t for t in self.towns if t["id"] == pin["settlement"]), None)
        if town is None or town["parcel"] < 0:
            state.update(status="broken", reason="That settlement is not on the history map.")
            return
        p = town["parcel"]
        refounded = not town["alive"]
        if refounded:
            town["alive"] = True
            town["ended"] = None
            town["history"].append([year, "refounded", town["name"]])
            self._set_harbours()
        owner = int(self.owner[p])
        if owner >= 0 and self.realms[owner]["capital"] == p and self.parcels_of(owner).size <= 1:
            # The settlement is the whole of a realm: the realm is renamed in effect.
            group = np.asarray([p])
        elif owner >= 0:
            parcels = self.parcels_of(owner)
            capital = self.realms[owner]["capital"]
            seats = [capital, p] if capital != p else [p, int(parcels[parcels != p][0])]
            assignment = self._nearest_seat(parcels, seats)
            group = parcels[assignment == seats.index(p)]
            if group.size > max(1, parcels.size // 3):
                d = gc_km(self.g.lat[p], self.g.lon[p], self.g.lat[group], self.g.lon[group], self.g.radius_km)
                group = group[np.argsort(d, kind="stable")[:max(1, parcels.size // 3)]]
        else:
            group = np.asarray([p] + sorted(q for q in self.g.neighbours[p] if self.owner[q] < 0)[:2])
        name = pin["name"]
        self.namer.taken.add(str(name).casefold())
        new = self._new_realm(year, group, p, parent=owner, origin="pin", name=name, realm_id=f"pin_{pin['id']}",
                              family=town["family"])
        note = self._pin_hit(pin, None, self._pin_text(pin))
        parent = self.realms[owner]["name"] if owner >= 0 else None
        causes = [ev.cause("Pin", f"held by your pin: {note['text']}", "history pins")]
        if owner >= 0:
            causes += self._unrest_causes(owner, self._sums())
        event = ev.make_event(
            year=year, kind="founding", title=f"{name} is founded at {town['name']}", subject=self.realms[new]["id"],
            participants=[name] + ([parent] if parent else []),
            realms=[self.realms[new]["id"]] + ([self.realms[owner]["id"]] if owner >= 0 else []),
            causes=causes,
            consequence=(f"{name} holds {ev.frontier_text(int(group.size))}"
                         + (f", taken from {parent}" if parent else "") + "."
                         + (f" {town['name']} was refounded for it." if refounded else "")),
            geometry=ev.area_geometry(self.g.labels, group),
            parcels=[[int(q), self.realms[owner]["id"] if owner >= 0 else None, self.realms[new]["id"]] for q in group],
            settlements=[town["id"]], pins=[note])
        self.events.append(event)
        state["events"].append(event["id"])

    # Records --------------------------------------------------------------

    def _record(self, year: int) -> None:
        alive = [r for r in range(len(self.realms)) if self.alive(r)]
        owned = self.owner >= 0
        areas = np.bincount(self.owner[owned], weights=self.g.area[owned], minlength=len(self.realms))
        self.stats["year"].append(year)
        self.stats["realms"].append(len(alive))
        self.stats["max_share"].append(round(float(areas.max() / self.land_km2) if areas.size else 0.0, 5))
        self.stats["population"].append(round(float(self.pop.sum()), 1))
        self.stats["transfers"].append(int(self.transfers_this_year))
        sums = self._sums()
        for r in alive:
            realm = self.realms[r]
            marks = realm.setdefault("era", _era_marks())
            marks["years"] += 1
            marks["stability"] += float(realm["stability"])
            marks["war_years"] += int(realm["last_war"] == year)
            if sums["pop"][r] > 0:
                marks["openness"] += float(sums["revenue"][r] / sums["pop"][r])

    # The end of an era ------------------------------------------------------

    def _era_end(self, year: int) -> None:
        """Judge the era just ended: each realm's technology, each town's livelihood.

        A realm's era scores its mean stability, times one less half its
        share of years at war, times 0.75 plus a quarter of its trade per
        head (0 inland, 1 at the busiest harbour, river and market country).
        From :data:`TECH_SCORE` it takes a step of its own; from
        :data:`TECH_LEARN_SCORE` it learns one from a neighbour already
        ahead of it. The best-scoring realm to go beyond every other is
        the era's pioneer, the one step the Chronicle tells.
        """
        first = year - ERA_YEARS + 1
        food = self.era_food
        before = [int(row.get("technology", 0)) for row in self.realms]
        top = max(before, default=0)
        contacts = self._learning_contacts()
        steps = []
        for r, realm in enumerate(self.realms):
            marks = realm.get("era") or _era_marks()
            realm["era"] = _era_marks()
            if not self.alive(r) or not marks["years"] or before[r] >= TECH_MAX:
                continue
            mine = self.parcels_of(r)
            if not mine.size:
                continue
            years = marks["years"]
            stability = marks["stability"] / years
            war = marks["war_years"] / years
            # Trade per head over the inland base of 1: roads, harbours, markets.
            openness = float(np.clip((marks["openness"] / years - 1.0) / 0.8, 0.0, 1.0))
            score = stability * (1.0 - 0.5 * war) * (0.75 + 0.25 * openness)
            ahead = sorted({s for (x, s) in contacts if x == r and self.alive(s) and before[s] > before[r]},
                           key=lambda s: (-before[s], s))
            own = score >= TECH_SCORE
            if own or (ahead and score >= TECH_LEARN_SCORE):
                steps.append((r, mine, marks, stability, openness, score, None if own else ahead[0]))
        leaders = [row for row in steps if row[6] is None and before[row[0]] == top]
        pioneer = max(leaders, key=lambda row: (row[5], -row[0]))[0] if leaders else None
        for r, mine, marks, stability, openness, score, teacher_index in steps:
            realm = self.realms[r]
            level = before[r] + 1
            realm["technology"] = level
            lives = SOURCE_NAMES[int(np.argmax(food[:3, mine].sum(axis=1)))]
            step = TECH_STEPS[lives][level - 1]
            teacher = None if teacher_index is None else self.realms[teacher_index]
            war_years, years = marks["war_years"], marks["years"]
            causes = [ev.cause("Peace and order",
                               f"Over {ev.dated_span(first, year)} {realm['name']}'s stability averaged {stability:.2f}"
                               + (f", and it was at war in {war_years} of its {years} years" if war_years else
                                  ", and it fought no war") + ".", "realm stability and wars over the era"),
                      ev.cause("Trade", f"Its trade per head stood {ev.pct(openness)} of the way from an inland "
                                        "province's to the busiest harbour, river and market country's.",
                               "realm revenue per head over the era")]
            if teacher is not None:
                causes.append(ev.cause("Neighbours", f"{teacher['name']}, beside it, already knew more.",
                                       "realm contacts and technology"))
            causes.append(ev.cause(
                "Score", f"An era scores stability times (1 - half its years at war) times (0.75 + a quarter of "
                         f"its trade); this one scored {score:.2f}. A realm makes a step of its own from "
                         f"{TECH_SCORE:.2f}, and learns one from a neighbour ahead of it from {TECH_LEARN_SCORE:.2f}.",
                "scenario technology rule"))
            self.events.append(ev.make_event(
                year=year, kind="advance",
                title=(f"{realm['name']} learns {step} from {teacher['name']}" if teacher is not None
                       else f"{realm['name']} takes up {step}"),
                subject=realm["id"], participants=[realm["name"]] + ([teacher["name"]] if teacher else []),
                realms=[realm["id"]] + ([teacher["id"]] if teacher else []), causes=causes,
                prominence=2 if r == pioneer else 1,
                consequence=(f"Its fields' ceiling stands {ev.pct(TECH_FIELD_GAIN * level)} and its fisheries' and "
                             f"herds' {ev.pct(TECH_WILD_GAIN * level)} above the run's start"
                             + (", ahead of every other realm of the world." if r == pioneer else ".")),
                geometry=ev.point_geometry(self.g.lon[realm["capital"]], self.g.lat[realm["capital"]])
                if realm["capital"] >= 0 else None,
                extra={"technology": level, "score": round(score, 4), "lives_by": lives,
                       "learned_from": teacher["id"] if teacher else None}))
        self.stats.setdefault("technology", []).append(
            [year, [int(row.get("technology", 0)) if self.alive(r) else None for r, row in enumerate(self.realms)]])
        self._livelihoods(year, first)
        self.era_food[:] = 0.0

    def _livelihoods(self, year: int, first: int) -> None:
        """Tell each town whose country drew a share of its food from the water, herds or the wild.

        A town's country is its parcel; the leading town there is told,
        once for each livelihood it takes up, in the year its era ends.
        """
        food = self.era_food
        total = food.sum(axis=0)
        told = set()
        for town in self.towns:
            p = town["parcel"]
            if not town["alive"] or p < 0 or p in told or total[p] <= 0 or self.seat_town(p) is not town:
                continue
            told.add(p)
            shares = food[1:, p] / total[p]
            k = int(np.argmax(shares))
            if shares[k] < LIVELIHOOD_SHARE:
                continue
            source = SOURCE_NAMES[1 + k]
            if any(kind == "livelihood" and text == source for _when, kind, text in town["history"]):
                continue
            town["history"].append([year, "livelihood", source])
            owner = int(self.owner[p])
            realm = self.realms[owner] if owner >= 0 else None
            what = {"fisheries": "its fisheries", "herds": "its herds", "foraging": "what the wild gives"}[source]
            parts = [f"{ev.pct(share)} from {label}" for label, share in
                     zip(("its fisheries", "its herds", "wild food", "its fields"), food[[1, 2, 3, 0], p] / total[p])
                     if share >= 0.005]
            causes = [ev.cause("Livelihood", f"Over {ev.dated_span(first, year)} the country around {town['name']} drew its food "
                                             + (", ".join(parts[:-1]) + " and " if len(parts) > 1 else "")
                                             + f"{parts[-1]}.", "parcel food by source over the era"),
                      self._ground_cause(np.asarray([p]))]
            self.events.append(ev.make_event(
                year=year, kind="livelihood", title=f"{town['name']} lives by {what}", subject=town["id"],
                participants=([realm["name"]] if realm else []) + [town["name"]],
                realms=[realm["id"]] if realm else [], causes=causes,
                prominence=2 if town["tier"] < 2 or shares[k] >= 0.5 else 1,
                consequence=f"{ev.pct(shares[k])} of the food of {town['name']}'s country came from {what}.",
                geometry=ev.point_geometry(town["lon"], town["lat"]), settlements=[town["id"]],
                extra={"lives_by": source, "shares": {name: round(float(value), 4) for name, value in
                                                      zip(SOURCE_NAMES, food[:, p] / total[p])}}))

    def finish_pins(self) -> List[Dict[str, Any]]:
        """Each pin's outcome once the run is over."""
        out = []
        end_year = self.params.start_year + self.params.span - 1
        for pin in self.pins:
            state = dict(self.pin_state[pin["id"]])
            kind = pin["kind"]
            r = self._realm_index(pin.get("realm"))
            if kind in {"realm_endures", "never_annexed_by"} and r >= 0 and not self.alive(r):
                state.update(status="broken", reason=f"{self.realms[r]['name']} ended in year {ev.dated(self.realms[r]['ended'])}.")
            if kind == "realm_ends":
                year = pin.get("year")
                if year is None or year < self.params.start_year or year > end_year:
                    state.update(status="outside", reason="The year is outside this run.")
                elif r >= 0 and self.realms[r]["ended"] != year and state["status"] != "held_by_pin":
                    state.update(status="broken", reason=f"It ended in year {ev.dated(self.realms[r]['ended'])}.")
            if kind == "realm_founded":
                year = pin.get("year")
                if year is None or year < self.params.start_year or year > end_year:
                    state.update(status="outside", reason="The year is outside this run.")
            if kind == "settlement_endures":
                town = next((t for t in self.towns if t["id"] == pin["settlement"]), None)
                if town is not None and not town["alive"]:
                    state.update(status="broken", reason=f"{town['name']} ended in year {ev.dated(town['ended'])}.")
            state["id"] = pin["id"]
            state["text"] = self._pin_text(pin)
            out.append(settle(state, PIN_FIELDS))
        return out

    # Checkpoints ----------------------------------------------------------

    def snapshot(self) -> Dict[str, Any]:
        return {
            "engine_version": ENGINE_VERSION, "year": self.year,
            "owner": self.owner.tolist(), "pop": self.pop.tolist(), "peak": self.peak.tolist(),
            "food_store": self.food_store.tolist(), "era_food": self.era_food.tolist(),
            "last_food": {key: value.tolist() if isinstance(value, np.ndarray) else value
                          for key, value in getattr(self, 'last_food', {}).items()},
            "heritage": self.heritage.tolist(), "held_since": self.held_since.tolist(),
            "anom": self.anom.tolist(),
            "realms": self.realms, "towns": self.towns, "roads": self.roads,
            "road_edges": [[a, b, i] for (a, b), i in self.road_edges.items()],
            "changes": self.changes, "capitals": self.capitals, "events": self.events, "plagues": self.plagues,
            "pin_state": self.pin_state, "stats": self.stats, "taken": sorted(self.namer.taken),
        }

    def restore(self, state: Mapping[str, Any]) -> None:
        import copy
        if state.get("engine_version") != ENGINE_VERSION:
            raise ValueError("The checkpoint was written by another engine")
        state = copy.deepcopy(dict(state))
        self.year = int(state["year"])
        self.owner = np.asarray(state["owner"], np.int32)
        self.pop = np.asarray(state["pop"], np.float64)
        self.food_store = np.asarray(state["food_store"], np.float64)
        if (self.food_store.shape != (self.P,) or not np.isfinite(self.food_store).all()
                or (self.food_store < 0).any()):
            raise ValueError("The checkpoint's food stocks are invalid")
        if self.year >= self.params.start_year:
            from .history_food import restored_ledger
            self.last_food = restored_ledger(state['last_food'], self.food_store)
        self.era_food = np.asarray(state["era_food"], np.float64)
        if self.era_food.shape != (len(SOURCE_NAMES), self.P) or not np.isfinite(self.era_food).all():
            raise ValueError("The checkpoint's food by source is invalid")
        self.peak = np.asarray(state["peak"], np.float64)
        self.heritage = np.asarray(state["heritage"], np.int32)
        self.held_since = np.asarray(state["held_since"], np.int32)
        self.anom = np.asarray(state["anom"], np.float64)
        self.realms = state["realms"]
        self.towns = state["towns"]
        self._set_harbours()
        self.roads = state["roads"]
        self.road_edges = {(int(a), int(b)): int(i) for a, b, i in state["road_edges"]}
        self._road_cache = {}
        self.changes = state["changes"]
        self.capitals = state["capitals"]
        self.events = state["events"]
        self.plagues = state["plagues"]
        self.pin_state = state["pin_state"]
        self.stats = state["stats"]
        self.namer.taken = set(state["taken"])
        self._road_comp = None
        self._road_owner = None
        self._reach_graph = None
        self._dirty = set(range(len(self.realms)))
        self.dcap = np.full(self.P, np.inf)
