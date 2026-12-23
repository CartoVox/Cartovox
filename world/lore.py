"""
The Lore Forge.

Turns the measured world into short, map-true notes a novelist can start from.
It does not invent ethnography. Architecture, dress and diet are the author's;
what this writes is who lives where, what land they hold, who they touch, and
which named river or range sits on the border.
"""

from typing import Any, Dict, List, Optional
import math
import re

import numpy as np

from .biomes import BIOME_NAMES
from .ui_text import Text
from .civilization import COLD_MARGIN, HARBOUR_REACH_KM, lives_by_the_sea
from .held_passes import is_chokepoint, range_crossings_text
from .measurements import (LAND_BASIS, label_adjacency, label_border_samples, land_outside_lakes,
                           spherical_distance_km, spherical_midpoint)


KIND_LABEL = {
    "river-valley irrigation": "river-valley farmers",
    "rain-fed agrarian heartland": "rain-fed farmers",
    "maritime / archipelagic": "coastal traders",
    "steppe margin / pastoral": "pastoralists of the dry margin",
    "highland basin": "highland clans",
    "monsoon delta": "delta people",
    COLD_MARGIN: "hunters and herders of the cold margin",
}

KIND_GOV = {
    "river-valley irrigation": (
        "Hydraulic Empire",
        "A palace bureaucracy that measures the flood and keeps the canals.",
    ),
    "rain-fed agrarian heartland": (
        "High Kingdom",
        "A monarch over landed lords, held together by harvest and oath.",
    ),
    "maritime / archipelagic": (
        "Merchant League",
        "City-states and trading houses whose wealth is in hulls, not acres.",
    ),
    "steppe margin / pastoral": (
        "Khaganate",
        "A clan confederacy under a war-leader chosen by acclaim.",
    ),
    "highland basin": (
        "Clan Confederation",
        "Tower-holds bound by kinship, the pass as their tax.",
    ),
    "monsoon delta": (
        "Temple Commonwealth",
        "Priests and guilds sharing the floodplain; no single throne.",
    ),
    COLD_MARGIN: (
        "Clan Moot",
        "Hunting and herding clans that meet when the season lets them travel.",
    ),
}

KIND_TITLE = {
    "river-valley irrigation": "Sovereign",
    "rain-fed agrarian heartland": "High King",
    "maritime / archipelagic": "Syndic",
    "steppe margin / pastoral": "Khagan",
    "highland basin": "Thanelord",
    "monsoon delta": "Hierophant",
    COLD_MARGIN: "Moot Speaker",
}

# Environment creates pressures, not a single inevitable constitution.  Each
# list contains plausible responses to the same material situation; the world
# seed selects one while the alternatives remain visible to the author.
GOVERNMENT_ALTERNATIVES = {
    "river-valley irrigation": [
        ("Canal Commonwealth", "Water councils bargain over gates, labour, and flood rights.", "First Keeper"),
        ("Floodplain Principality", "A hereditary court claims the right to measure and divide the flood.", "River Prince"),
        ("Temple Granary State", "Storehouses and ritual calendars make the priesthood the durable institution.", "High Steward"),
    ],
    "rain-fed agrarian heartland": [
        ("High Kingdom", "Landed houses exchange harvest levies for protection and arbitration.", "High King"),
        ("Assembly of Estates", "Market towns, landholders, and sanctuary estates share taxation powers.", "Speaker"),
        ("Crown Marches", "A royal center governs through semi-autonomous frontier lords.", "Crown Warden"),
    ],
    "maritime / archipelagic": [
        ("Merchant League", "Ports cooperate on convoy law while competing for cargo and islands.", "First Syndic"),
        ("Admiralty Republic", "Ship-owning districts elect the officers who protect the sea lanes.", "Lord Admiral"),
        ("Thalassocratic Court", "A sea-court binds island rulers through hostages, marriages, and naval tribute.", "Sea Crown"),
    ],
    "steppe margin / pastoral": [
        ("Clan Confederation", "Mobile houses send oath-bound delegates to a seasonal council.", "First Rider"),
        ("Pastoral Kingdom", "A royal lineage mediates pasture, wells, and wintering grounds.", "Grass King"),
        ("Marcher Compact", "Fortified towns and pastoral clans share defense of the dry frontier.", "March Speaker"),
    ],
    "highland basin": [
        ("Pass Confederacy", "Valley holds cooperate because every route crosses another clan's gate.", "Pass Warden"),
        ("Monastic Principality", "Archive-temples control terraces, water records, and safe crossings.", "Prince-Abbot"),
        ("Council of Holds", "Tower settlements send elders to judge pasture and pass disputes.", "First Elder"),
    ],
    "monsoon delta": [
        ("Temple Commonwealth", "Guilds and river sanctuaries divide authority across the floodplain.", "Hierophant"),
        ("Delta Republic", "Embankment districts elect magistrates to coordinate floods and trade.", "First Magistrate"),
        ("Estuary Throne", "A court at the river mouth taxes both inland grain and overseas traffic.", "Tide Sovereign"),
    ],
    # Too cold to raise a crop: nothing here is paid in harvests or kept in
    # granaries; hunting grounds, herds and winter stores are what is held.
    COLD_MARGIN: [
        ("Clan Moot", "Hunting and herding clans meet at the summer gathering grounds to settle routes, hunts, and feuds.", "Moot Speaker"),
        ("Herd Lordship", "A leading lineage holds the best grazing and calving grounds and rewards those who follow its herds.", "Herd Lord"),
        ("Winter-Camp Compact", "Families that share winter shelter, stores, and hunting grounds bind themselves to common rules.", "Camp Elder"),
    ],
}

# Some language families include an institution in the generated realm name.
# That visible noun outranks an environmental default: a "Sultanate of X —
# High Kingdom" is not useful ambiguity, it is a contradiction.
NAMED_GOVERNMENTS = {
    "caliphate": ("Caliphate", "A court claims religious and temporal authority over the realm.", "Caliph"),
    "sultanate": ("Sultanate", "A dynastic court rules through appointed governors and local compacts.", "Sultan"),
    "emirate": ("Emirate", "A princely house governs the realm through military and provincial officers.", "Emir"),
    "empire": ("Empire", "A sovereign center claims authority over several regions and subject peoples.", "Emperor"),
    "old kingdom": ("Kingdom", "An old royal institution survives through inherited law and landed obligations.", "King"),
    "kingdom": ("Kingdom", "A royal house mediates among landed, urban, and frontier powers.", "King"),
    "principality": ("Principality", "A princely court balances local estates and neighboring powers.", "Prince"),
    "province": ("Provincial Administration", "Governors and district officers rule in the name of a wider or inherited order.", "Governor"),
    "confederacy": ("Confederacy", "Member communities retain local rule while delegating common defense and diplomacy.", "First Delegate"),
    "league": ("League", "Member cities and houses coordinate trade, law, and common defense.", "First Speaker"),
    "dominion": ("Dominion", "A central sovereign delegates wide powers to territorial officers and local elites.", "Lord Protector"),
    "domain": ("Domain", "A hereditary court governs its core lands through household and provincial officers.", "Lord of the Domain"),
    "court": ("Court Principality", "A dynastic court holds the realm together through offices, patronage, and negotiated law.", "Crown Prince"),
    "hold": ("Confederated Hold", "Fortified districts share defense while preserving strong local rule.", "High Warden"),
    "march": ("Marcher Lordship", "Frontier lords hold delegated military authority along a contested border.", "Lord Marcher"),
}


def shore_km(place: Dict[str, Any]) -> Optional[float]:
    """How far a place's centre is from the sea's edge (civilization.
    shore_distance_km; 0 on the coast), or None where it was not recorded."""
    try:
        value = place.get("shore_distance_km")
        return None if value is None else float(value)
    except (TypeError, ValueError, AttributeError):
        return None


def is_coastal(place: Dict[str, Any]) -> bool:
    """Lives by the sea (civilization.lives_by_the_sea: a port, or within
    COASTAL_KM of the sea's edge). A culture is "coastal" in its name and
    its situation alike."""
    return lives_by_the_sea(place)


def sea_words(shore: Optional[float], unknown: str = "at an unrecorded distance from the coast") -> str:
    """'on the coast' or 'about N km from the coast'."""
    if shore is None:
        return unknown
    if shore <= 0.0:
        return "on the coast"
    return f"about {about(shore)} km from the coast"


def about(value: Any) -> str:
    """A measurement said with "about": two significant figures, grouped.

    "about 1,601 mm" claims a precision a one-cell climate does not have;
    "about 1,600 mm" says what the model knows. Values under 100 keep their
    whole number, since rounding 88 mm to 90 hides nothing worth hiding.
    """
    number = round(float(value or 0))
    if abs(number) >= 100:
        step = 10 ** (len(str(abs(number))) - 2)
        number = int(round(number / step) * step)
    return f"{number:,}"


#: How many of a market's goods prose names before "and N more".
GOODS_IN_PROSE = 5

#: A Deep Time supercontinent event's date and landmass are measured by the
#: history (world/geologic_history_eras.py past_geography); lore_status
#: marks the event's other fields of a measured foundation.
DEEP_PAST_MEASURED = {"year": "measured", "participants": "measured"}


def few_goods(names: Any) -> str:
    """A market's goods as prose names them: the first few, then a count.

    A capital's market can list fifty goods; a realm's government
    alternatives quoted every one of them twice, in a paragraph about
    passes. The dossier's market section still lists them all.
    """
    goods = [part.strip() for part in str(names or "").split(", ") if part.strip()]
    if len(goods) <= GOODS_IN_PROSE + 1:
        return ", ".join(goods)
    return f"{', '.join(goods[:GOODS_IN_PROSE])} and {len(goods) - GOODS_IN_PROSE} more goods"


def to_the_sea(place: Dict[str, Any]) -> str:
    """'on the coast' or 'N km to the sea', for a settlement record."""
    shore = shore_km(place)
    if shore is None:
        return "distance to the sea not recorded"
    return "on the coast" if shore <= 0.0 else f"{round(shore):,} km to the sea"


def _coast_value(shore: Optional[float]) -> str:
    """The coast distance as an evidence value."""
    if shore is None:
        return "not recorded"
    return "on the coast" if shore <= 0.0 else f"{round(shore):,} km"


def government_types() -> frozenset:
    """Every government a generated realm can be called: each settlement
    pattern's alternatives, the institutions a realm's name implies and the
    bare forms an authored design takes (world/government.py). The saved
    lore keeps the English; the interface says these in the reader's
    language (tools/localisation/messages.tsv)."""
    from .government import FORMS
    return frozenset([option[0] for options in GOVERNMENT_ALTERNATIVES.values() for option in options]
                     + [government[0] for government in NAMED_GOVERNMENTS.values()]
                     + [form for form, _title in FORMS.values()] + list(PRESSURE_GOVERNMENTS))


#: The governments a realm's water, frontier and exchange pressures offer as
#: interpretations (_generate_interpretation_alternatives).
PRESSURE_GOVERNMENTS = ("Harbour Compact", "River Stewardship Council", "Watershed Assembly",
                        "Pass Wardenship", "Dry March Compact", "Frontier Estates",
                        "Route Commonwealth", "Road Compact", "Resource Consortium", "Provisioning Assembly")


def government_implied_by_name(name: str):
    lowered = str(name or "").lower()
    for marker, government in NAMED_GOVERNMENTS.items():
        if re.search(rf"\b{re.escape(marker)}\b", lowered):
            return government
    return None


#: The niches culture_archetype names a rain-fed people by; any other niche
#: is the hearth's own biome.
RAIN_FED_QUALIFIERS = ("coastal", "upland", "wet-country", "dryland", "cool-country", "temperate")


def culture_words() -> frozenset:
    """Every word the generator saves as a culture's environment or
    archetype: the settlement patterns, their peoples and each rain-fed
    niche, and the message a biome niche is said with. The saved lore keeps
    the English; the interface says these in the reader's language
    (tools/localisation/messages.tsv)."""
    farmers = KIND_LABEL["rain-fed agrarian heartland"]
    return frozenset(list(KIND_LABEL) + list(KIND_LABEL.values())
                     + [f"{qualifier} {farmers}" for qualifier in RAIN_FED_QUALIFIERS]
                     + ["{biome} rain-fed farmers"])


def culture_way(value: Any, status: str = "") -> Any:
    """A culture's saved environment or archetype as a message the reader's
    language can say, or as written: an author's own word, or one the
    generator does not name, stays English."""
    text = str(value or "")
    if status == "author" or not text:
        return text
    if text in culture_words():
        return Text(text)
    suffix = " " + KIND_LABEL["rain-fed agrarian heartland"]
    biome = text[:-len(suffix)] if text.endswith(suffix) else ""
    if biome and biome in {name.lower() for name in BIOME_NAMES}:
        return Text("{biome} rain-fed farmers", biome=Text(biome))
    return text


#: A flat world's "cool country", by the hearth's yearly mean temperature:
#: about the mean of the globe's 48th parallel, where a globe's farmers are
#: called cool-country by latitude. A flat world's frame degrees are a
#: position, never a climate (world/planar_grid.py).
COOL_COUNTRY_C = 8.0


def culture_archetype(kind: str, cradle: Dict[str, Any], *, by_temperature: bool = False) -> str:
    """Keep a shared subsistence type while exposing its measured local niche.

    ``by_temperature`` (a flat world) reads "cool-country" from the hearth's
    yearly mean temperature (:data:`COOL_COUNTRY_C`), not its latitude."""
    base = KIND_LABEL.get(kind, kind)
    if kind != "rain-fed agrarian heartland":
        return base
    elevation = float(cradle.get("elevation_m", 0.0))
    precipitation = float(cradle.get("precip_mm", 0.0))
    latitude = abs(float(cradle.get("lat", 0.0)))
    biome = str(cradle.get("biome", "open country")).lower()
    if is_coastal(cradle):
        qualifier = "coastal"
    elif elevation > 900:
        qualifier = "upland"
    elif precipitation >= 1400:
        qualifier = "wet-country"
    elif precipitation and precipitation < 650:
        qualifier = "dryland"
    elif (cradle.get("temp_annual_c") is not None
          and float(cradle["temp_annual_c"]) <= COOL_COUNTRY_C if by_temperature
          else latitude >= 48):
        qualifier = "cool-country"
    elif biome and biome != "open country":
        qualifier = biome.replace(" biome", "")
    else:
        qualifier = "temperate"
    return f"{qualifier} {base}"


class LoreForge:
    """Measured notes for cultures, realms, and the few hooks the map supports."""

    def __init__(self, seed: int, names: Dict[str, Any], civ_data: Any,
                 hydro_data: Any, fantasy_data: Any, settle_data: Any,
                 stats: Dict[str, Any], *, nation_brief=None, publication_dir=None):
        self.seed = seed
        self.rng = np.random.default_rng(seed + 1337)
        self.names = names or {}
        self.civ = civ_data
        self.hydro = hydro_data
        self.fantasy = fantasy_data
        self.settle = settle_data
        self.stats = stats or {}
        self.publication_dir = publication_dir
        self._entity_memo = None
        self.government_requests = {
            str(realm["id"]): realm for realm in (nation_brief or {}).get("realms", [])
            if isinstance(realm, dict) and realm.get("id") and realm.get("government")}

    @property
    def sheet(self):
        """A flat world's sheet, (width km, height km, whether it wraps), or
        None: its places' frame degrees are a position on a plane
        (world/planar_grid.py), measured straight and worded by the part of
        the world they lie in, never as a latitude."""
        if self.stats.get("world_shape") != "flat":
            return None
        planet = self.stats.get("planet") or {}
        size = planet.get("sheet_km") or []
        if len(size) != 2:
            return None
        flat = self.stats.get("flat_world") or {}
        return float(size[0]), float(size[1]), flat.get("edge") in ("ring", "wrap", "torus"), flat.get("edge") in ("wrap", "torus")

    def _distance_km(self, left, right) -> float:
        """The ground distance between two (lat, lon) points: a great circle,
        or straight across a flat world's sheet."""
        if self.sheet is None:
            return spherical_distance_km(left, right, self.radius_km)
        width, height, wraps, wraps_y = self.sheet
        east = (float(right[1]) - float(left[1])) / 360.0 * width
        north = (float(right[0]) - float(left[0])) / 180.0 * height
        if wraps:
            east -= width * round(east / width)
        if wraps_y:
            north -= height * round(north / height)
        return math.hypot(east, north)

    def _sheet_where(self, lat: float, lon: float) -> str:
        """Where a point lies on a flat world's sheet, in km from its middle."""
        width, height = self.sheet[:2]
        east, north = lon / 360.0 * width, lat / 180.0 * height
        return (f"{abs(east):,.0f} km {'east' if east >= 0 else 'west'}, "
                f"{abs(north):,.0f} km {'north' if north >= 0 else 'south'} of the middle")

    def _sheet_part(self, lat: float, lon: float) -> str:
        """The part of a flat world's sheet a point lies in: "in the north-west
        of the world", "in the middle of the world"."""
        ns = "north" if lat > 30.0 else "south" if lat < -30.0 else ""
        ew = "west" if lon < -60.0 else "east" if lon > 60.0 else ""
        part = "-".join(word for word in (ns, ew) if word) or "middle"
        return f"in the {part} of the world"

    @property
    def radius_km(self) -> float:
        """Use the same planet for every fact embedded in generated prose."""
        radius = (self.stats.get("planet") or {}).get("radius_km")
        if radius is None:
            radius = getattr(getattr(self.settle, "g", None), "radius_km", None)
        if radius is None:
            radius = getattr(getattr(self.civ, "g", None), "radius_km", None)
        # Legacy standalone lore fixtures have neither config nor a grid.
        return float(radius if radius is not None else 6371.0)

    def generate_all_lore(self) -> Dict[str, Any]:
        if self.publication_dir is not None:
            from .publication_cache import ResultMemo
            self._entity_memo = ResultMemo(self.publication_dir, "lore-entities")
        world_name = self.names.get("world", f"World {self.seed}")
        cultures = self._generate_cultures()
        realms = self._generate_realms(cultures)
        trade_and_resources = self._generate_trade_and_resources(realms)
        self._enrich_government_alternatives(realms, trade_and_resources)
        places_lore = self._generate_places_of_power_lore()
        # Faith questions and the present day's "mapped condition" are about
        # the world's magic; a landmark the author placed takes none of it.
        magical_places = [place for place in places_lore
                          if place.get("magical") is not False]
        religions = self._generate_religions(
            realms, trade_and_resources, magical_places)
        timeline = self._generate_timeline(
            world_name, realms, trade_and_resources, magical_places)
        story_hooks = self._generate_story_hooks(world_name, realms)
        author_questions = self._generate_author_questions(
            realms, trade_and_resources, places_lore)
        interpretation_alternatives = self._generate_interpretation_alternatives(realms)
        from .lore_status import ensure_lore_field_status
        lore = {
            "schema_version": 3,
            "geographic_evidence_version": 1,
            "status": "generated_suggestions",
            "canon_policy": (
                "Measurements are generated facts. Social interpretations and "
                "faith, history, government, and story material remains a "
                "suggestion until the author accepts it."
            ),
            "world_name": world_name,
            "seed": self.seed,
            "cultures": cultures,
            "realms": realms,
            "religions": religions,
            "trade": trade_and_resources,
            "timeline": timeline,
            "story_hooks": story_hooks,
            "places_of_power": places_lore,
            "author_questions": author_questions,
            "interpretation_alternatives": interpretation_alternatives,
        }
        result = ensure_lore_field_status(lore, generated=True)
        if self._entity_memo is not None and self._entity_memo.misses:
            self._entity_memo.save()
        return result

    def _local_entity(self, kind, inputs, produce):
        """A pure measured row; it may neither use nor advance shared RNG."""
        if self._entity_memo is None:
            return produce()
        import pickle
        from .publication_cache import input_digest
        try:
            key = input_digest((kind, inputs))
        except (pickle.PicklingError, TypeError, AttributeError, RecursionError):
            return produce()
        held = self._entity_memo.get(key)
        if isinstance(held, dict):
            return held
        row = produce()
        self._entity_memo.put(key, row)
        return row

    # ------------------------------------------------------------------
    def _people(self, cid, city):
        return (self.names.get("peoples") or {}).get(cid) or f"the people of {city}"

    def _demonym(self, cid, city):
        return (self.names.get("demonyms") or {}).get(cid) or city

    def _nearest_named(self, lat, lon, bucket):
        """Return the actually nearest measured and named feature."""
        recs = self.stats.get(bucket) or []
        name_bucket, prefix = {
            "rivers": ("rivers", "R"), "mountain_ranges": ("ranges", "M"),
            "deserts": ("deserts", "D"), "lakes": ("lakes", "K"),
        }.get(bucket, (bucket, ""))
        named = self.names.get(name_bucket) or {}

        def coord(rec):
            if rec.get("centroid_lat") is not None:
                return float(rec["centroid_lat"]), float(rec.get("centroid_lon", 0))
            if rec.get("lat") is not None:
                return float(rec["lat"]), float(rec.get("lon", 0))
            raw = rec.get("mouth") or rec.get("centroid") or ""
            match = re.search(r"([0-9.]+)°([NS])\s+([0-9.]+)°([EW])", str(raw))
            if not match:
                return None
            la = float(match.group(1)) * (1 if match.group(2) == "N" else -1)
            lo = float(match.group(3)) * (1 if match.group(4) == "E" else -1)
            return la, lo

        # A river is as near as its course, not its mouth: a capital on its
        # upper reaches, above a lake it runs through, lies on it. A desert is
        # as near as its nearest ground, not its centre: a capital at its
        # edge lies beside it, and an edit that moves the far side of a
        # desert does not move how near it is to a realm on this side.
        courses = (self._river_course_points() if bucket == "rivers" else
                   self._desert_ground_points() if bucket == "deserts" else {})
        best = None
        # Every named record, wherever it stands in the list, and every named
        # river with a traced course whether or not it is among the measured
        # longest: a cut by rank made a far realm's nearest river come and go
        # when an edit elsewhere lengthened or shortened another.
        candidates = []
        for index, rec in enumerate(recs, 1):
            # A measured record carries the number that names it; a kept
            # feature order can make that differ from its place in the list.
            if isinstance(rec.get("rank"), int):
                index = rec["rank"]
            candidates.append((index, rec))
        listed = {index for index, _rec in candidates}
        candidates += [(index, {}) for index in sorted(courses) if index not in listed]
        for index, rec in candidates:
            name = named.get(f"{prefix}{index}")
            course = courses.get(index)
            point = self._nearest_point(lat, lon, course) if course is not None else coord(rec)
            if not name or point is None:
                continue
            distance = self._distance_km((lat, lon), point)
            if best is None or distance < best[0]:
                best = (distance, name, f"{prefix}{index}", rec)
        if best:
            return {"distance_km": round(best[0]), "name": best[1],
                    "id": best[2], "measurement": best[3]}
        return None

    def _river_course_points(self):
        """Each named river's course by number, as (latitudes, longitudes):
        the cells of every traced stretch of it, above the lakes it runs
        through as below them (world/river_courses). Empty for a hydrology
        that carries no traced rivers, whose rivers are measured at their
        recorded mouths."""
        cached = getattr(self, "_course_points", None)
        if cached is not None:
            return cached
        self._course_points = {}
        traced = list(getattr(self.hydro, "rivers", None) or [])
        grid = getattr(self.hydro, "g", None)
        numbers = {int(key[1:]) for key in (self.names.get("rivers") or {})
                   if str(key)[1:].isdigit()}
        if not traced or grid is None or not numbers:
            return self._course_points
        from .river_courses import course_stretches, numbered_courses
        lat = np.asarray(grid.lat2d_deg, dtype=float).reshape(-1)
        lon = np.asarray(grid.lon2d_deg, dtype=float).reshape(-1)
        order = (self.names.get("feature_order") or {}).get("rivers")
        for number, course in numbered_courses(self.hydro, order):
            if number > max(numbers):
                break
            if number not in numbers:
                continue
            cells = np.unique(np.concatenate([np.asarray(path, dtype=np.int64).reshape(-1)
                                              for path in course_stretches(self.hydro, course)]))
            if cells.size:
                self._course_points[number] = (lat[cells], lon[cells])
        return self._course_points

    def _desert_ground_points(self):
        """Each named desert's ground by number, as (latitudes, longitudes):
        the deserts the Worldbook measures (worldbook.py), numbered as it
        numbers them. Empty without the civilisation's ground and biomes,
        whose deserts are measured at their recorded centres."""
        cached = getattr(self, "_desert_points", None)
        if cached is not None:
            return cached
        self._desert_points = {}
        grid = getattr(self.civ, "g", None)
        land = getattr(self.civ, "land", None)
        biome = getattr(self.civ, "biome", None)
        numbers = {int(key[1:]) for key in (self.names.get("deserts") or {})
                   if str(key)[1:].isdigit()}
        if grid is None or land is None or biome is None or not numbers:
            return self._desert_points
        from .analysis import label_components, numbered
        from .biomes import BIOME_INDEX
        desert = np.asarray(land, dtype=bool) & np.isin(np.asarray(biome), [
            BIOME_INDEX["hot_desert"], BIOME_INDEX["cold_desert"], BIOME_INDEX["polar_desert"]])
        _, components = label_components(grid, desert, min_area_km2=60000.0)
        order = (self.names.get("feature_order") or {}).get("deserts")
        lat, lon = np.asarray(grid.lat2d_deg, dtype=float), np.asarray(grid.lon2d_deg, dtype=float)
        for number, component in numbered(components, order, 12):
            if number in numbers:
                rows, cols = component["cells"].T
                self._desert_points[number] = (lat[rows, cols], lon[rows, cols])
        return self._desert_points

    @staticmethod
    def _nearest_point(lat, lon, course):
        """The point of a course nearest (lat, lon), in degrees."""
        lats, lons = np.radians(course[0]), np.radians(course[1])
        here, there = math.radians(float(lat)), math.radians(float(lon))
        chord = (np.sin((lats - here) / 2.0) ** 2
                 + math.cos(here) * np.cos(lats) * np.sin((lons - there) / 2.0) ** 2)
        nearest = int(np.argmin(chord))
        return float(course[0][nearest]), float(course[1][nearest])

    def _held_passes(self, feature):
        """The held passes the Worldbook attributed to a named range."""
        from .held_passes import range_passes
        shape = getattr(getattr(self.settle, "land", None), "shape", None)
        passes = self.stats.get("passes") or []
        if not feature or not passes or shape is None:
            return []
        return range_passes(passes, feature["id"], tuple(shape))

    def _harbours(self) -> Dict[int, int]:
        """How many ports stand on each realm's ground (realm map value -> count)."""
        grid = getattr(self.settle, "realm", None) if self.settle is not None else None
        if grid is None:
            return {}
        out: Dict[int, int] = {}
        for group in ("cradles", "secondary", "towns"):
            for place in getattr(self.civ, group, None) or []:
                if not isinstance(place, dict) or not place.get("port"):
                    continue
                try:
                    owner = int(grid[int(place["row"]), int(place["col"])])
                except (KeyError, TypeError, ValueError, IndexError):
                    continue
                if owner >= 0:
                    out[owner] = out.get(owner, 0) + 1
        return out

    def _adjacent(self):
        """Pairs of realm ids that share a land border, from the travel-cost map."""
        if self.settle is None or getattr(self.settle, "realm", None) is None:
            return {}
        return label_adjacency(self.settle.realm)

    # ------------------------------------------------------------------
    def _generate_cultures(self) -> List[Dict[str, Any]]:
        cultures = []
        cradles = getattr(self.civ, "cradles", []) or []
        cities = self.names.get("cities") or {}
        culture_names = self.names.get("cultures") or {}
        for i, cradle in enumerate(cradles):
            cid = f"C{i + 1}"
            city = cities.get(cid, f"City {i + 1}")
            people = self._people(cid, city)
            demo = self._demonym(cid, city)
            name = culture_names.get(cid, people[0].upper() + people[1:] if people else demo)
            inputs = (i, cradle, city, people, demo, name, self.sheet)
            cultures.append(self._local_entity("culture", inputs, lambda: self._culture_row(
                i, cradle, city, people, demo, name)))
        return cultures

    def _culture_row(self, i, cradle, city, people, demo, name):
        kind = cradle.get("kind", "rain-fed agrarian heartland")
        biome = cradle.get("biome", "open country")
        lat = cradle.get("lat", 0.0)
        precip = cradle.get("precip_mm", 0.0)
        elev = cradle.get("elevation_m", 0.0)
        shore = shore_km(cradle)
        ns = "north" if lat >= 0 else "south"
        at = (f"at {abs(lat):.0f}° {ns}" if self.sheet is None
              else self._sheet_part(lat, cradle.get("lon", 0.0)))
        if is_coastal(cradle):
            # A port or near the sea's edge; how near, said as it is.
            sit = (f"on the coast {at}" if shore is None or shore <= 0.0 else
                   f"near the coast {at}, about {about(shore)} km from the shore")
        elif elev > 1200:
            sit = f"in the highlands {at}, {round(elev):,} m above the sea"
        else:
            sit = f"inland {at}"
        para = (
            f"{people[0].upper() + people[1:]} are centred on [[{city}]], "
            f"{KIND_LABEL.get(kind, 'a settled people')} {sit}. "
            f"The ground around the hearth is {biome.lower()}, "
            f"with about {about(precip)} mm of rain a year. "
            f"What they wear, eat and build is yours to write."
        )
        return {
            "id": f"culture_{i + 1}",
            "name": name,
            "demonym": demo,
            "environment": kind,
            "archetype": culture_archetype(kind, cradle, by_temperature=self.sheet is not None),
            "philosophy": para,
            "architecture": None,
            "attire": None,
            "diet": None,
            "taboos": None,
            "military": None,
            "burial": None,
            "primary_hearth": city,
        }

    def _realm_share(self, realm_id: int, n_realms: int) -> float:
        """The realm's share of the world's land outside lakes, in percent.

        A lake is water, not ground a realm holds, and Living History's
        shares leave lakes out too (measurements.LAND_BASIS).
        """
        if self.settle is not None and getattr(self.settle, "realm", None) is not None:
            try:
                area = self.settle.g.cell_area_km2
                land = land_outside_lakes(self.settle.land, getattr(self.hydro, "lake", None))
                mask = (self.settle.realm == realm_id) & land
                land_total = float(area[land].sum())
                if land_total > 0:
                    return round(float(area[mask].sum()) / land_total * 100.0, 1)
            except Exception:
                pass
        return 0.0

    def _realm_presentation(self, index: int,
                            cradle_count: int) -> tuple[str, List[str]]:
        """Promote physical cradles and realms deliberately named on the realm roster."""
        brief = self.stats.get("nation_brief") or {}
        try:
            described = max(0, int(brief.get("realms_described") or 0))
        except (TypeError, ValueError):
            described = 0
        sources = []
        if index < cradle_count:
            sources.append("primary_cradle")
        if index < described:
            sources.append("nation_brief")
        return ("promoted" if sources else "secondary", sources)

    def _generate_realms(self, cultures: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        realms = []
        cradles = getattr(self.civ, "cradles", []) or []
        secondary = getattr(self.civ, "secondary", []) or []
        seats = list(getattr(self.settle, "realm_seats", []) or cradles)
        named_realms = self.names.get("realms") or {}
        named_cities = self.names.get("cities") or {}
        adj = self._adjacent()
        harbours = self._harbours()

        # A realm is seated on whatever place could hold one, and once there
        # are more polities than second-tier cities that includes the larger
        # towns. They are named in the same registry under their own key, so
        # look there too rather than calling a named town a Frontier Seat.
        towns = getattr(self.civ, "towns", []) or []

        from .nations import capital_moves, civilisation_places
        moves = capital_moves(self.names)
        places = dict(civilisation_places(self.civ)) if moves else {}

        def capital_for(index, seat):
            if index < len(cradles):
                return named_cities.get(f"C{index + 1}", f"City {index + 1}")
            for prefix, places in (("s", secondary), ("t", towns)):
                for place_index, candidate in enumerate(places, 1):
                    if candidate.get("row") == seat.get("row") and \
                            candidate.get("col") == seat.get("col"):
                        return named_cities.get(f"{prefix}{place_index}",
                                                f"Frontier Seat {place_index}")
            return f"Frontier Seat {index + 1}"

        # A two-sided disc whose faces don't know each other
        # (world/disc_faces.py): a realm takes up the culture only of a
        # people on its own face.
        contact = getattr(self.civ, "contact", None)
        lat = getattr(getattr(self.settle, "g", None), "lat", None)
        apart_faces = (getattr(contact, "faces", False)
                       and getattr(contact, "mode", None) == "out_of_contact")

        def face_of(seat):
            if not apart_faces or lat is None:
                return None
            try:
                return bool(lat[int(seat["row"])] < 0.0)
            except (KeyError, TypeError, ValueError, IndexError):
                return None

        for i, cradle in enumerate(seats):
            cid = f"C{i + 1}"
            r_name = named_realms.get(cid, f"Realm of {cid}")
            moved_id = moves.get(cid)
            cap = named_cities.get(moved_id) or capital_for(i, cradle)
            kind = cradle.get("kind", "rain-fed agrarian heartland")
            gov_options = GOVERNMENT_ALTERNATIVES.get(
                kind, GOVERNMENT_ALTERNATIVES["rain-fed agrarian heartland"])
            gov_index = int((self.seed + i * 17) % len(gov_options))
            gov_type, gov_desc, title = gov_options[gov_index]
            cradle = places.get(moved_id, cradle)
            named_government = government_implied_by_name(r_name)
            if named_government is not None:
                gov_type, gov_desc, title = named_government
            if i < len(cultures):
                culture = cultures[i]
            else:
                family = (self.names.get("languages") or {}).get(cid)
                face = face_of(cradle)
                primary = next((index for index in range(len(cultures))
                                if (self.names.get("languages") or {}).get(
                                    f"C{index + 1}") == family
                                and (face is None or index >= len(seats)
                                     or face_of(seats[index]) == face)), None)
                culture = cultures[primary] if primary is not None else {
                    "id": f"culture_frontier_{i + 1}",
                    "name": f"The people of {cap}", "military": None}
            # Ruler given-name from the same language family as the city.
            from .names import Language, family_specs
            spoken = [key for key in (self.names.get("languages") or {}).values()
                      if key in family_specs()]
            fallback = spoken[0] if spoken else "vahlen"
            fam = (self.names.get("languages") or {}).get(cid, fallback)
            if fam not in family_specs():
                fam = fallback
            lang = Language(fam, self.seed + 7000 + i)
            # A given name, not a place name: the roots a people uses for its
            # own children are rank, blood and the sacred, not geography.
            # Drawn from the realm's own seed, not one shared stream, so a
            # realm elsewhere that changes does not rename this one's ruler.
            ruler_word = lang.person(np.random.default_rng([self.seed + 1337, i]))
            share = self._realm_share(i, len(seats))
            lat, lon = cradle.get("lat", 0.0), cradle.get("lon", 0.0)
            river = self._nearest_named(lat, lon, "rivers")
            mountain = self._nearest_named(lat, lon, "mountain_ranges")
            desert = self._nearest_named(lat, lon, "deserts")
            local_features = [feature for feature in (river, mountain, desert)
                              if feature and feature["distance_km"] <= 1800]
            held = (self._held_passes(mountain)
                    if mountain and mountain["distance_km"] <= 1200 else [])
            strength = (
                f"Holds [[{cap}]] and the {KIND_LABEL.get(kind, 'country')} around it"
                + (f", within reach of [[{river['name']}]]" if river and
                   river["distance_km"] <= 1200 else "")
                + f". About {share:.1f}% of {LAND_BASIS} is in reach."
            )
            # Only what the map records: a pass is a col a generated road
            # crosses, a chokepoint only where it was measured as the only
            # practical crossing, and wells or caravan stages are not
            # modelled at all.
            if held:
                vuln = range_crossings_text(mountain["name"], [row for row, _lat, _lon in held])
            elif desert and desert["distance_km"] <= 1200:
                vuln = (f"Crossing [[{desert['name']}]] would depend on wells and caravan "
                        "stages, which the map does not record.")
            elif mountain and mountain["distance_km"] <= 1200:
                vuln = (f"No generated road crosses [[{mountain['name']}]] at a held pass; "
                        "where it is crossed is the author's to decide.")
            else:
                vuln = "Its open frontier has no single natural line on which defense can rely."
            if self.fantasy is not None:
                for reg in getattr(self.fantasy, "regions", []):
                    if reg.get("theme") == "blight":
                        # Is this the blighted cradle?
                        dlat = abs(reg.get("lat", 99) - cradle.get("lat", 0))
                        dlon = abs(reg.get("lon", 99) - cradle.get("lon", 0))
                        if dlat < 8 and dlon < 12:
                            pnm = (self.names.get("powers") or {}).get("P1")
                            vuln = (f"A blight has risen on this realm's farmland"
                                    + (f" ([[{pnm}]])" if pnm else "")
                                    + "; roads into the waste die and the frontier hardens.")
                            break
            presentation_tier, promotion_sources = self._realm_presentation(
                i, len(cradles))
            realms.append({
                "id": f"realm_{i + 1}",
                "name": r_name,
                "capital": cap,
                "culture_id": culture["id"],
                "culture_name": culture["name"],
                "government_type": gov_type,
                "government_desc": gov_desc,
                "government_alternatives": [
                    {"type": option[0], "description": option[1], "ruler_title": option[2]}
                    for option in gov_options if option[0] != gov_type
                ],
                # Political regions remain complete in data and on maps. This
                # tier controls only long-form author-facing presentation.
                "presentation_tier": presentation_tier,
                "promotion_sources": promotion_sources,
                "pressures": {
                    "settlement_pattern": kind,
                    "annual_rainfall_mm": round(float(cradle.get("precip_mm", 0))),
                    "coast_distance_km": round(float(cradle.get("coast_distance_km", 0))),
                    # What a reader is told: from the capital to the sea's
                    # edge, 0 on the coast (civilization.shore_distance_km).
                    "shore_distance_km": (None if shore_km(cradle) is None
                                          else round(shore_km(cradle))),
                    "coastal": is_coastal(cradle),
                    # The ports on the realm's ground, its capital's or not.
                    "harbours": harbours.get(i, 0),
                    "elevation_m": round(float(cradle.get("elevation_m", 0))),
                    "nearby_features": [
                        {"id": feature["id"], "name": feature["name"],
                         "distance_km": feature["distance_km"],
                         **({"held_passes": len(held),
                             "chokepoint_passes": sum(is_chokepoint(row) for row, _lat, _lon in held)}
                            if feature is mountain and mountain["distance_km"] <= 1200 else {})}
                        for feature in local_features
                    ],
                },
                "provenance": {
                    "realm_owner_id": i,
                    "seat": {"lat": round(float(cradle.get("lat", 0)), 3),
                             "lon": round(float(cradle.get("lon", 0)), 3)},
                    "derived_fields": ["territory_share_pct", "pressures", "neighbours", "border_evidence"],
                    "interpretive_fields": ["government_type", "government_desc", "ruler",
                                            "strategic_strength", "strategic_vulnerability",
                                            "allies", "rivals", "disputes"],
                },
                "ruler": {
                    "name": f"{title} {ruler_word}",
                    "title": title,
                    "personality": None,
                    "secret_motive": None,
                },
                "motto": None,
                "territory_share_pct": share,
                "strategic_strength": strength,
                "strategic_vulnerability": vuln,
                "neighbours": [],
                "border_evidence": [],
                "allies": [],
                "rivals": [],
                "disputes": [],
            })
            requested = self.government_requests.get(str(seats[i].get("nation_realm_id") or ""))
            if requested is not None:
                from .government import apply_design
                apply_design(realms[-1], requested["government"],
                             roster_realm_id=requested["id"], named_government=named_government)

        # Map topology establishes neighbours. Rivalry is only a story option;
        # capital midpoints and nearby feature labels do not establish a border.
        labels = getattr(self.settle, "realm", None)
        samples = label_border_samples(labels) if labels is not None else {}
        for i, neighbours in adj.items():
            if i < 0 or i >= len(realms):
                continue
            for j in sorted(neighbours):
                if j <= i or j >= len(realms):
                    continue
                cells = samples.get((i, j))
                point = None
                if cells is not None:
                    height, width = np.shape(labels)
                    positions = [(90 - (row + .5) * 180 / height,
                                  -180 + (col + .5) * 360 / width) for row, col in cells]
                    try:
                        lat, lon = spherical_midpoint(*positions)
                        point = {"lat": round(lat, 4), "lon": round(lon, 4)}
                    except ValueError:
                        pass  # A degenerate grid does not define a unique focus.
                for own, other in ((i, j), (j, i)):
                    realms[own]["neighbours"].append(realms[other]["name"])
                    realms[own]["border_evidence"].append({
                        "realm_id": realms[other]["id"], "name": realms[other]["name"],
                        "source": "world_data.npz:realm", "method": "edge_sharing_cells",
                        "cells": [list(cell) for cell in cells] if cells else [],
                        "sample": point,
                    })
                    realms[own]["rivals"].append(realms[other]["name"])
                    realms[own]["disputes"].append(
                        f"{realms[other]['name']}: possible disagreement over border access; not established")

        apart = self._contact_notes(realms, seats)

        # One suggested alliance: shared language is a prompt, not treaty evidence.
        langs = self.names.get("languages") or {}
        by_fam = {}
        for i in range(len(realms)):
            by_fam.setdefault(langs.get(f"C{i + 1}"), []).append(i)
        for fam, ids in by_fam.items():
            if fam is None or len(ids) < 2:
                continue
            a, b = ids[0], ids[1]
            if b not in adj.get(a, set()) and (a, b) not in apart:
                realms[a]["allies"].append(realms[b]["name"])
                realms[b]["allies"].append(realms[a]["name"])
                break
        return realms

    def _contact_notes(self, realms: List[Dict[str, Any]],
                       seats: List[Dict[str, Any]]) -> set:
        """Say, realm by realm, which peoples lie beyond an ocean it cannot cross.

        Only where the author kept a divide (``continent_contact`` distant or
        out of contact, world/contact.py) and people live on both sides.
        Each such realm gets ``world`` (which inhabited world it is on, 0 the
        largest), ``known_world`` (one sentence for the dossiers) and, out of
        contact, ``out_of_contact_ids``, which the relations table reads as
        No contact. Returns the ``(i, j)`` index pairs that are out of reach
        of each other, both ways round.
        """
        contact = getattr(self.civ, "contact", None)
        if contact is None or not contact.divided:
            return set()
        world_of = []
        for seat in seats[:len(realms)]:
            row, col = seat.get("row"), seat.get("col")
            world_of.append(contact.world_at(int(row), int(col))
                            if row is not None and col is not None else -1)
        out_of_contact = contact.mode == "out_of_contact"
        apart = set()
        for i, realm in enumerate(realms):
            if world_of[i] < 0:
                continue
            others = [j for j in range(len(realms))
                      if world_of[j] >= 0 and world_of[j] != world_of[i]]
            realm["world"] = int(world_of[i])
            if not others:
                continue
            listed = [realms[j]["name"] for j in others[:4]]
            more = len(others) - len(listed)
            names = ", ".join(listed) + (f" and {more} more" if more else "")
            count = f"{len(others)} realm{'s' if len(others) != 1 else ''}"
            if out_of_contact:
                if getattr(contact, "faces", False):
                    # A two-sided disc's faces (world/disc_faces.py): the
                    # other face is past the Edge, a tale and no more.
                    realm["known_world"] = (
                        f"Knows nothing of the {count} on the far face of the world ({names}); "
                        "to its people the other side is a myth told of what lies past the Edge.")
                else:
                    realm["known_world"] = (
                        f"Knows nothing of the {count} beyond the open ocean ({names}); "
                        "no ship has crossed it either way.")
                realm["out_of_contact_ids"] = [realms[j]["id"] for j in others]
                apart.update((i, j) for j in others)
                apart.update((j, i) for j in others)
            elif getattr(contact, "faces", False):
                realm["known_world"] = (
                    f"Knows the {count} on the far face of the world ({names}) only by "
                    "rumour and the rare crossing of the Edge; their tongues are strange to it.")
            else:
                realm["known_world"] = (
                    f"Knows the {count} beyond the open ocean ({names}) only by "
                    "rumour and the rare long voyage; their tongues are strange to it.")
        return apart

    def _generate_religions(
            self, realms: List[Dict[str, Any]], trade: Dict[str, Any],
            places: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Ask bounded faith questions without asserting a faith exists.

        The old capital-name rites invented an institution, clergy, and
        doctrine while leaving their symbol blank.  These records instead
        expose the author decision and the exact brief/map evidence that can
        constrain an answer.
        """
        intent = self.stats.get("generation_intent") or {}
        magic_source = str(intent.get("magic_source") or "geological")
        magic_cost = str(intent.get("magic_cost") or "high")
        source_label = {
            "geological": "world and geology",
            "celestial": "celestial cycles",
            "divine": "divine beings",
            "biological": "living systems",
            "unknown": "an unknown source",
        }.get(magic_source, magic_source.replace("_", " "))
        cost_label = {
            "low": "low",
            "moderate": "moderate",
            "high": "high and lasting",
            "catastrophic": "potentially catastrophic",
        }.get(magic_cost, magic_cost.replace("_", " "))
        routes = [row for row in trade.get("routes", [])
                  if isinstance(row, dict)]
        promoted = [realm for realm in realms
                    if realm.get("presentation_tier") != "secondary"]
        religions = []

        for realm in promoted[:3]:
            seat = (realm.get("provenance") or {}).get("seat") or {}
            try:
                seat_point = (float(seat.get("lat", 0.0)),
                              float(seat.get("lon", 0.0)))
            except (TypeError, ValueError):
                seat_point = (0.0, 0.0)
            place_points = [
                (place, self._question_point(place)) for place in places
                if isinstance(place, dict)
            ]
            place_points = [(place, point) for place, point in place_points
                            if point is not None]
            nearest_place = (min(
                place_points,
                key=lambda item: self._question_distance_km(
                    seat_point, item[1]))[0] if place_points else None)
            route = next((row for row in routes
                          if realm.get("capital") in (
                              row.get("origin"), row.get("destination"))), None)

            if nearest_place:
                anchor_name = str(nearest_place.get("name") or
                                  "the nearest place of power")
                place_system = nearest_place.get("system") or {}
                hazard = str(
                    place_system.get("physical_consequence")
                    or nearest_place.get("supernatural_phenomenon")
                    or nearest_place.get("kind")
                    or "a mapped exceptional place")
                extent = round(float(nearest_place.get("extent_km2") or 0))
                site = anchor_name
                first_symbol = (
                    f"A traced boundary matching {anchor_name}'s mapped "
                    f"footprint ({extent:,} km²)" if extent else
                    f"A traced boundary matching the mapped extent of {anchor_name}")
                anchor_source = "places_of_power.system.physical_consequence"
            else:
                anchor_name = str(realm.get("name") or "this realm")
                hazard = (f"the mapped connection {route['name']}" if route else
                          str(realm.get("strategic_vulnerability") or "an unauthored local concern"))
                site = None
                first_symbol = f"A map-sign for {hazard}"
                anchor_source = (
                    "trade.routes" if route else
                    "realm.strategic_vulnerability")

            basis = [
                {"label": "Brief magic source", "value": source_label,
                 "source": "generation_intent.magic_source"},
                {"label": "Brief magic cost", "value": cost_label,
                 "source": "generation_intent.magic_cost"},
                {"label": "Mapped pressure", "value": hazard,
                 "source": anchor_source},
            ]
            if route:
                basis.append({
                    "label": "Mapped connection",
                    "value": str(route.get("name") or ""),
                    "source": "trade.routes",
                })
            religions.append({
                "id": f"religion_{len(religions) + 1}",
                "name": f"Faith question for {realm.get('name', 'an unnamed realm')}",
                "domain": None,
                "holy_symbol": None,
                "clergy_title": None,
                "primary_doctrine": None,
                "commandment": None,
                "sacred_site": site,
                "author_question": (
                    f"Does {realm.get('name', 'this realm')} recognise any public "
                    f"faith around {anchor_name}, and if so, what practice "
                    f"responds to this mapped condition — {hazard} — while "
                    f"accounting for a {cost_label} cost?"),
                "focus_suggestion": (
                    f"One constrained possibility is a public practice shaped by "
                    f"this mapped condition: {hazard}. It must remain compatible "
                    f"with magic sourced from {source_label} at a {cost_label} "
                    "cost."),
                "symbol_suggestions": [
                    {"suggestion": first_symbol,
                     "basis": hazard,
                     "canon_status": "generated_suggestion"},
                    {"suggestion": (
                        f"A paired source-and-cost mark: {source_label} beside "
                        f"a sign of {cost_label} cost"),
                     "basis": (
                        "The World Brief's magic source and cost, not an "
                        "invented doctrine."),
                     "canon_status": "generated_suggestion"},
                ],
                "measured_basis": basis,
                "magic_frame": {
                    "source": magic_source, "source_label": source_label,
                    "cost": magic_cost, "cost_label": cost_label,
                },
                "canon_status": "generated_suggestion",
            })
        return religions

    def _generate_trade_and_resources(self, realms: List[Dict[str, Any]]) -> Dict[str, Any]:
        resources = []
        goods_by_kind = {
            "river-valley irrigation": ("floodplain grain, flax, and river fish", "Staples"),
            "rain-fed agrarian heartland": ("grain, orchard fruit, and draft animals", "Staples"),
            "maritime / archipelagic": ("salt fish, shell goods, and ship timber", "Maritime"),
            "steppe margin / pastoral": ("horses, wool, hides, and preserved dairy", "Pastoral"),
            "highland basin": ("ore, stone, resin, and highland wool", "Materials"),
            "monsoon delta": ("rice, reeds, dyestuffs, and estuary fish", "Staples"),
            COLD_MARGIN: ("furs, hides, antler, and dried meat", "Hunting and herding"),
        }
        seats = list(getattr(self.settle, "realm_seats", []) or
                     (getattr(self.civ, "cradles", []) or []))
        from .nations import capital_moves, civilisation_places
        moves = capital_moves(self.names)
        places = dict(civilisation_places(self.civ)) if moves else {}
        for i, realm in enumerate(realms):
            seat = places.get(moves.get(f"C{i + 1}")) or (seats[i] if i < len(seats) else {})
            goods, category = goods_by_kind.get(
                seat.get("kind"), ("local food and worked materials", "Mixed"))
            resources.append({
                "id": f"resource_bundle_{i + 1}",
                "name": goods,
                "category": category,
                "location": realm["capital"],
                "realm_id": realm["id"],
                "use": "Suggested by the settlement type; verify actual local goods in its market.",
                "field_status": {"name": "generated_suggestion", "category": "generated_suggestion",
                                 "location": "measured", "use": "generated_suggestion"},
            })

        from .transport_facts import VERSION, lore_routes
        routes, coverage = lore_routes(self.settle, self.names)
        return {
            "resources": resources,
            "routes": routes,
            "currency_system": None,
            "transport_evidence_version": VERSION,
            "transport_coverage": coverage,
            "field_status": {"routes": "measured", "resources": "generated_suggestion"},
        }

    @staticmethod
    def _enrich_government_alternatives(
            realms: List[Dict[str, Any]], trade: Dict[str, Any]) -> None:
        """Build political options from several saved pressures, not one biome."""
        from .lore_status import field_status
        routes = [row for row in trade.get("routes", []) if isinstance(row, dict)]

        for realm in realms:
            pressure = realm.get("pressures") or {}
            nearby = [row for row in pressure.get("nearby_features", [])
                      if isinstance(row, dict)]
            river = next((row for row in nearby
                          if str(row.get("id") or "").startswith("R")), None)
            mountain = next((row for row in nearby
                             if str(row.get("id") or "").startswith("M")), None)
            desert = next((row for row in nearby
                           if str(row.get("id") or "").startswith("D")), None)
            coast_value = pressure.get("coast_distance_km")
            coast_km = (round(float(coast_value))
                        if coast_value is not None else None)
            touching = [route for route in routes
                        if realm.get("capital") in (
                            route.get("origin"), route.get("destination"))]
            from .economic_facts import _at_capital
            resource = _at_capital(trade, realm) or {}
            resource_name = few_goods(resource.get("name") or "local provisions")
            resource_category = str(resource.get("category") or "Mixed")
            route_count = len(touching)
            route_fact = (
                f"{route_count} recorded route{'s' if route_count != 1 else ''} "
                f"{'touches' if route_count == 1 else 'touch'} "
                f"{realm.get('capital')}"
            )
            # Measured to the river's course, a capital can stand on it.
            river_fact = (
                (f"{realm.get('capital')} stands on {river['name']}" if not river['distance_km'] else
                 f"{river['name']} lies about {about(river['distance_km'])} km from "
                 f"{realm.get('capital')}") if river else
                "no named river lies within the local-feature radius")
            shore = shore_km(pressure)
            coast_fact = (
                "the capital stands on the coast" if shore is not None and shore <= 0.0 else
                f"the coast is about {about(shore)} km from the capital"
                if shore is not None else
                "the capital's coast distance is not recorded")
            frontier_fact = (f"{len(realm.get('neighbours') or [])} mapped neighbouring realms; "
                             "border access and defensibility are not measured")
            resource_status = ("author" if field_status(trade, "resources") == "author" else
                               "modelled" if trade.get("resource_evidence_version") else "generated_suggestion")
            resource_fact = (f"the author records {resource_name}" if resource_status == "author" else
                             f"the capital's market model indicates potential for {resource_name}, collected from "
                             "the capital and the towns that bring their goods to it; quantities are not measured"
                             if trade.get("resource_evidence_version") else
                             f"the settlement type suggests {resource_name}; consult the market's local goods")

            # Harbour districts need a harbour: a realm near the sea with no
            # port on its ground was offered one it does not have. Near the
            # sea is the harbour field's own reach, between cell centres.
            if coast_km is not None and coast_km <= HARBOUR_REACH_KM and pressure.get("harbours"):
                water_type, water_title = "Harbour Compact", "First Harbourer"
                water_opening = "Coastal access puts harbour districts"
            elif river:
                water_type, water_title = "River Stewardship Council", "First Steward"
                water_opening = f"Access to {river['name']} puts water stewards"
            else:
                water_type, water_title = "Watershed Assembly", "Water Speaker"
                water_opening = "Distance from coast and named rivers puts local water holders"
            water_evidence = [
                {"dimension": "coastline", "fact": coast_fact,
                 "source": "realm.pressures.shore_distance_km"},
                {"dimension": "river_control", "fact": river_fact,
                 "source": "realm.pressures.nearby_features"},
                {"dimension": "trade_connectivity", "fact": route_fact,
                 "source": "trade.routes"},
            ]

            if mountain:
                frontier_type, frontier_title = "Pass Wardenship", "Pass Warden"
                frontier_opening = f"The approaches toward {mountain['name']}"
                held = int(mountain.get("held_passes") or 0)
                choke = mountain.get("chokepoint_passes")
                # A pass several roads cross may be the only practical
                # crossing for some of them only.
                measured = ("" if choke is None else
                            ", none of them measured as a chokepoint" if not choke else
                            f", {int(choke)} of them the only practical crossing for "
                            f"a road over {'it' if int(choke) == 1 else 'each'}")
                frontier_constraint = (
                    f"the mapped proximity of {mountain['name']} and the {held} held "
                    f"pass{'es' if held != 1 else ''} its roads cross{measured}" if held else
                    f"the mapped proximity of {mountain['name']}; usable passes are not recorded")
            elif desert:
                frontier_type, frontier_title = "Dry March Compact", "March Speaker"
                frontier_opening = f"The stages beside {desert['name']}"
                frontier_constraint = (
                    f"the mapped proximity of {desert['name']}; wells and caravan stages are not recorded")
            else:
                frontier_type, frontier_title = "Frontier Estates", "First Warden"
                frontier_opening = "The realm's open approaches"
                frontier_constraint = (
                    "border access that has not yet been assessed")
            frontier_evidence = [
                {"dimension": "frontier_geometry", "fact": frontier_fact,
                 "source": "realm.neighbours", "status": "measured"},
                {"dimension": "resource_dependence", "fact": resource_fact,
                 "source": "trade.resources", "status": resource_status},
            ]

            if len(touching) >= 2:
                exchange_type, exchange_title = "Route Commonwealth", "Road Speaker"
                exchange_opening = "Several recorded routes give carriers and market towns"
            elif touching:
                exchange_type, exchange_title = "Road Compact", "Waykeeper"
                exchange_opening = "The capital's recorded route gives its keepers"
            elif resource_category == "Materials":
                exchange_type, exchange_title = "Resource Consortium", "First Factor"
                exchange_opening = "If local worked materials prove important, producers could gain"
            else:
                exchange_type, exchange_title = "Provisioning Assembly", "First Provider"
                exchange_opening = "If the goods its markets collect are produced, their suppliers could gain"
            exchange_evidence = [
                {"dimension": "trade_connectivity", "fact": route_fact,
                 "source": "trade.routes"},
                {"dimension": "resource_dependence", "fact": resource_fact,
                 "source": "trade.resources", "status": resource_status},
                {"dimension": "frontier_geometry", "fact": frontier_fact,
                 "source": "realm.neighbours", "status": "measured"},
            ]

            candidates = [
                {
                    "type": water_type,
                    "description": (
                        f"One possibility: {water_opening.lower()} in negotiation with route users; "
                        f"{coast_fact}, and {route_fact}."),
                    "ruler_title": water_title,
                    "evidence": water_evidence,
                },
                {
                    "type": frontier_type,
                    "description": (
                        f"Could {frontier_opening.lower()} justify a shared office for access? "
                        f"The listed goods ({resource_name}) do not establish actual output or access."),
                    "ruler_title": frontier_title,
                    "evidence": frontier_evidence,
                },
                {
                    "type": exchange_type,
                    "description": (
                        f"One possibility: {exchange_opening.lower()} a claim to representation; "
                        "the bargain must also account for "
                        f"{frontier_constraint}."),
                    "ruler_title": exchange_title,
                    "evidence": exchange_evidence,
                },
            ]
            current = str(realm.get("government_type") or "")
            realm["government_alternatives"] = [
                option for option in candidates if option["type"] != current
            ]
            realm["government_alternative_dimensions"] = sorted({
                evidence["dimension"]
                for option in realm["government_alternatives"]
                for evidence in option["evidence"]
            })

    def _deep_past_events(self, world_name: str) -> List[Dict[str, Any]]:
        """The supercontinents a Deep Time history held before the era this
        world was built from, as measured events with their own dates.

        Only a world built from a kept era has them (the foundation's
        ``past_geography``, world/geologic_history_eras.py); the names are
        the history's own and belong to no present-day place.
        """
        past = ((self.stats.get("geologic_foundation") or {}).get("past_geography") or {})
        events: List[Dict[str, Any]] = []
        for number, row in enumerate(past.get("supercontinents") or [], start=1):
            name = str(row.get("name") or "").strip()
            if not name:
                continue
            ago = row.get("assembled_before_present_myr")
            share = row.get("share_of_land")
            when = (f"{float(ago):,.0f} million years ago"
                    if isinstance(ago, (int, float)) and ago > 0 else "At the present")
            events.append({
                "year": when,
                "id": f"event_supercontinent_{number}",
                "event": (f"The supercontinent {name} holds "
                          f"{float(share):.0%} of the dry land in one mass."
                          if isinstance(share, (int, float)) else
                          f"The supercontinent {name} holds the dry land in one mass."),
                "participants": ["tectonic plates", name],
                "location": name,
                "cause": "Plate motion gathered the continents together.",
                "result": f"{name} is the world's one great landmass.",
                "persistent_consequence": "Old sutures and mountain belts mark where its pieces met.",
                "canon_status": "measured_foundation",
                # The date and the landmass are the history's measurements,
                # not suggestions (lore_status marks the rest).
                "field_status": dict(DEEP_PAST_MEASURED),
            })
            broke = row.get("broke_apart_before_present_myr")
            if isinstance(broke, (int, float)):
                events.append({
                    "year": (f"{float(broke):,.0f} million years ago" if broke > 0
                             else "At the present"),
                    "id": f"event_supercontinent_{number}_breakup",
                    "event": f"{name} breaks apart; new oceans open between its pieces.",
                    "participants": ["tectonic plates", name],
                    "location": name,
                    "cause": "Rifting split the supercontinent along its weakest seams.",
                    "result": f"The pieces of {name} begin to drift toward the continents of {world_name}.",
                    "persistent_consequence": "Matching coasts and rocks lie on opposite shores of the young oceans.",
                    "canon_status": "measured_foundation",
                    "field_status": dict(DEEP_PAST_MEASURED),
                })
        return events

    def _generate_timeline(
            self, world_name: str, realms: List[Dict[str, Any]],
            trade: Dict[str, Any], places: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        first_place = places[0] if places else None
        if realms:
            by_id = {realm["id"]: realm for realm in realms}
            border = next(((realm, by_id[row["realm_id"]])
                           for realm in realms for row in realm.get("border_evidence") or []
                           if row.get("realm_id") in by_id), None)
            if border:
                left, right = border
                event = f"[[{left['name']}]] and [[{right['name']}]] share a mapped land border."
                participants = [left["name"], right["name"]]
                location = f"{left['name']}–{right['name']} border"
                evidence = "Edge-sharing realm territories are recorded in realm.border_evidence."
            else:
                first = realms[0]
                event = f"[[{first['capital']}]] is the recorded seat of [[{first['name']}]]."
                participants = [first["name"], first["capital"]]
                location = first["capital"]
                evidence = "The realm record identifies its political seat."
            events_now = [{
                "year": "Present", "id": "event_present_frontier", "event": event,
                "participants": participants, "location": location, "cause": evidence,
                "result": "The mapped arrangement is recorded; its political history remains open.",
                "persistent_consequence": "Contact, disputes and treaties require separate evidence or an author decision.",
                "canon_status": "measured_foundation",
            }]
        else:
            # A world whose realms are left to the author ("Only the realms I
            # draw", feature_edits.apply_realm_source) has towns and roads but
            # no realm yet. Say so, rather than name a placeholder realm.
            events_now = [
                {"year": "Present",
                 "id": "event_present_no_realms",
                 "event": (f"No realm holds any of {world_name} yet: its towns "
                           "and roads stand under no flag, and its realms are "
                           "the author's to draw."),
                 "participants": [],
                 "location": world_name,
                 "cause": "The world's realms were left to the author.",
                 "result": "Every settlement is independent until a realm is drawn.",
                 "persistent_consequence": (
                     "Borders, capitals and claims are the author's decisions."),
                 "canon_status": "measured_foundation"},
            ]
        if first_place:
            p1 = str(first_place.get("name") or "the first place of power")
            consequence = str(
                (first_place.get("system") or {}).get("physical_consequence")
                or first_place.get("supernatural_phenomenon")
                or "a mapped exceptional condition persists")
            events_now.append({
                "year": "Present",
                "id": "event_present_power",
                "event": (
                    f"[[{p1}]] has a mapped footprint; its recorded condition "
                    f"is {consequence}."),
                "participants": [p1],
                "location": p1,
                "cause": consequence,
                "result": "Its social and political meaning is not authored.",
                "persistent_consequence": (
                    "Any historical response remains an author decision."),
                "canon_status": "generated_suggestion",
            })

        early_proposals = []
        if realms:
            first = next((realm for realm in realms
                          if realm.get("presentation_tier") != "secondary"),
                         realms[0])
            pressures = first.get("pressures") or {}
            rainfall = round(float(pressures.get("annual_rainfall_mm") or 0))
            shore = shore_km(pressures)
            settlement = str(pressures.get("settlement_pattern") or
                             "high-suitability hearth")
            early_proposals.append({
                "year": "Proposal · early settlement",
                "id": "proposal_first_hearth",
                "event": (
                    f"Proposal: [[{first['capital']}]] becomes an early durable "
                    f"hearth associated with [[{first['name']}]]."),
                "participants": [first["name"]],
                "location": first["capital"],
                "cause": (
                    f"The saved site is a {settlement}, with about {about(rainfall)} "
                    f"mm of annual rain, {sea_words(shore)}."),
                "result": (
                    "If accepted, the site becomes an early chronological anchor."),
                "persistent_consequence": (
                    "If accepted, later routes and claims may refer back to this hearth."),
                "author_question": (
                    f"Should {first['capital']} be accepted as an early hearth, "
                    "revised to a later foundation, or rejected as history?"),
                "measured_evidence": [
                    {"label": "Settlement pattern", "value": settlement,
                     "source": "realm.pressures.settlement_pattern"},
                    {"label": "Annual rainfall", "value": f"{rainfall:,} mm",
                     "source": "realm.pressures.annual_rainfall_mm"},
                    {"label": "Coast distance", "value": _coast_value(shore),
                     "source": "realm.pressures.shore_distance_km"},
                ],
                "canon_status": "generated_proposal",
            })
        routes = [row for row in trade.get("routes", [])
                  if isinstance(row, dict)]
        if routes:
            route = routes[0]
            early_proposals.append({
                "year": "Proposal · early exchange",
                "id": "proposal_first_exchange",
                "event": (
                    f"Proposal: traffic between [[{route.get('origin')}]] and "
                    f"[[{route.get('destination')}]] makes "
                    f"{route.get('name', 'the recorded route')} an early corridor."),
                "participants": [route.get("origin"), route.get("destination")],
                "location": route.get("origin"),
                "cause": (f"The map records a connection between {route.get('origin')} "
                          f"and {route.get('destination')}. Its age, traffic, cargo and "
                          "historical significance remain author decisions."),
                "result": (
                    "If accepted, exchange becomes an early connective event rather "
                    "than an assumed institution."),
                "persistent_consequence": (
                    "If accepted, later claims may follow the same corridor."),
                "author_question": (
                    f"Should {route.get('name', 'this route')} mark an early exchange "
                    "period, or is it only a present-day connection?"),
                "measured_evidence": [
                    {"label": "Recorded endpoints", "value": (
                        f"{route.get('origin')} to {route.get('destination')}"),
                     "source": "trade.routes"},
                    *([{"label": "Mapped kind", "value": str(route["kind"]).replace("_", " "),
                        "source": "trade.routes.kind"}] if route.get("kind") else []),
                    # The mapped path's own length; traffic and cargo stay unmeasured.
                    *([{"label": "Path length", "value": f"{float(route['length_km']):,.0f} km",
                        "source": "trade.routes.length_km"}]
                      if isinstance(route.get("length_km"), (int, float))
                      and math.isfinite(route["length_km"]) else []),
                ],
                "canon_status": "generated_proposal",
            })
        deep_past = self._deep_past_events(world_name)
        return [
            {
                "era": "I. Before the hearths",
                "summary": ("The supercontinents the world's Deep Time history held, then "
                            "the plates, the rain, the rivers." if deep_past else
                            "The plates, the rain, the rivers. Nothing here is named yet."),
                "events": [
                    *deep_past,
                    {"year": "Deep time",
                     "id": "event_continents_form",
                     "event": f"The continents of {world_name} take their present shape.",
                     "participants": ["tectonic plates"],
                     "location": world_name,
                     "cause": "Long-lived plate motion, uplift, erosion, and sea-level change.",
                     "result": "The present continental basins and barriers emerge.",
                     "persistent_consequence": "Mountains, coasts, climates, and river catchments inherit this structure.",
                     "canon_status": "measured_foundation"},
                ],
            },
            {
                "era": "II. The hearths",
                # With no realm and no recorded route there is nothing to
                # propose, and the era would stand empty under a summary that
                # promises proposals.
                "summary": (
                    "Early history suggested by the lore: accept, change or delete "
                    "each event; none of it is part of your world until you accept it."
                    if early_proposals else
                    "No realm has a hearth yet, so there is no early history to "
                    "propose: it begins with the realms the author draws."),
                "events": early_proposals,
            },
            {
                "era": "III. The present",
                "summary": (
                    "The world as it stands today; what its peoples make of it is "
                    "yours to write."),
                "events": events_now,
            },
        ]

    @staticmethod
    def _question_point(record: Dict[str, Any]) -> tuple[float, float] | None:
        """Read a saved lore point without making coordinates into prose."""
        try:
            if record.get("lat") is not None and record.get("lon") is not None:
                return float(record["lat"]), float(record["lon"])
        except (TypeError, ValueError):
            return None
        match = re.search(
            r"(-?[0-9.]+)°([NS]).*?(-?[0-9.]+)°([EW])",
            str(record.get("location") or ""), re.I)
        if not match:
            return None
        lat = abs(float(match.group(1))) * (1 if match.group(2).upper() == "N" else -1)
        lon = abs(float(match.group(3))) * (1 if match.group(4).upper() == "E" else -1)
        return lat, lon

    @staticmethod
    def _question_midpoint(left: tuple[float, float],
                           right: tuple[float, float]) -> tuple[float, float]:
        """A spherical display focus; use an endpoint if no midpoint exists."""
        try:
            return spherical_midpoint(left, right)
        except ValueError:
            # This is a navigation focus, never evidence for a nearby feature.
            return left

    def _question_distance_km(self, left: tuple[float, float],
                              right: tuple[float, float]) -> int:
        return round(self._distance_km(left, right))

    def _generate_author_questions(
            self, realms: List[Dict[str, Any]], trade: Dict[str, Any],
            places: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Expose 3-5 measured decisions for every promoted cradle realm.

        The questions are navigation and writing prompts, never answers. Each
        one keeps the measurements that caused it, a map focus, and a stable
        override target so presentation does not have to infer those links
        from prose.
        """
        promoted = [realm for realm in realms
                    if realm.get("presentation_tier") == "promoted"]
        if not promoted:
            # Old structured callers have no tier. Keep the migration useful
            # without turning a 30-polity legacy world into a 120-question
            # wall on first open.
            promoted = realms[:min(4, len(realms))]
        realm_indexes = {realm.get("id"): index
                         for index, realm in enumerate(realms)}
        realm_by_name = {str(realm.get("name")): realm for realm in realms}
        resources = {row.get("realm_id"): row
                     for row in (trade.get("resources") or [])}
        routes_by_capital: Dict[str, List[Dict[str, Any]]] = {}
        for route in trade.get("routes") or []:
            for capital in (route.get("origin"), route.get("destination")):
                if capital:
                    routes_by_capital.setdefault(str(capital), []).append(route)

        place_points = [(place, self._question_point(place)) for place in places]
        place_points = [(place, point) for place, point in place_points if point]
        questions: List[Dict[str, Any]] = []

        def clean(value: Any) -> str:
            return re.sub(r"\[\[(.*?)\]\]", r"\1", str(value or "")).strip()

        for realm in promoted:
            realm_id = str(realm.get("id") or "realm")
            realm_name = str(realm.get("name") or "Unnamed realm")
            capital = str(realm.get("capital") or "its capital")
            realm_index = realm_indexes.get(realm.get("id"), 0)
            pressures = realm.get("pressures") or {}
            seat = (realm.get("provenance") or {}).get("seat") or {}
            try:
                seat_point = (float(seat.get("lat", 0.0)),
                              float(seat.get("lon", 0.0)))
            except (TypeError, ValueError):
                seat_point = (0.0, 0.0)
            capital_focus = {
                "feature_id": f"C{realm_index + 1}", "name": capital,
                "lat": round(seat_point[0], 4), "lon": round(seat_point[1], 4),
                "kind": "capital",
            }
            override_target = {
                "kind": "realm", "id": realm_id, "name": realm_name,
            }

            def add(suffix: str, question: str, why_now: str,
                    dimensions: List[str], evidence: List[Dict[str, str]],
                    map_focus: Dict[str, Any], related: List[str]) -> None:
                question_id = f"decision_{realm_id}_{suffix}"
                questions.append({
                    "id": question_id,
                    "realm_id": realm_id,
                    "realm_name": realm_name,
                    "question": question,
                    "why_now": why_now,
                    "dimensions": dimensions,
                    "measured_evidence": evidence,
                    "field_status": {"measured_evidence": "mixed" if any(
                        item.get("status") == "generated_suggestion" for item in evidence) else "measured"},
                    "map_focus": map_focus,
                    "override_target": {
                        **override_target, "note_slug": question_id},
                    "related_entities": list(dict.fromkeys(
                        [realm_id, capital, *[item for item in related if item]])),
                    "canon_status": "author_question",
                })

            rainfall = round(float(pressures.get("annual_rainfall_mm") or 0))
            shore = shore_km(pressures)
            # The nearest *named* water, and only if it is genuinely nearer
            # than the sea.
            #
            # `nearby_features` is ordered by the realm's own listing, not by
            # distance, so taking the first river-or-lake could name one 1,634
            # km away as the water context for a capital 94 km from the coast —
            # and the old wording then dropped the coast from the sentence
            # entirely. Measured on seed 424242, two of seven realms cited the
            # same distant river that way. A causal chain that reaches fifteen
            # times past the thing that actually matters is not a causal chain.
            water_candidates = [
                feature for feature in pressures.get("nearby_features") or []
                if str(feature.get("id") or "").startswith(("R", "K"))
            ]

            def _distance_km(feature):
                """Unknown is not zero. A missing distance must never win the
                comparison below by reading as a feature nought km away."""
                raw = feature.get("distance_km")
                if raw is None:
                    return float("inf")
                try:
                    return float(raw)
                except (TypeError, ValueError):
                    return float("inf")

            water_feature = min(water_candidates, key=_distance_km, default=None)
            if water_feature is not None and (shore is None or _distance_km(water_feature) > shore):
                water_feature = None
            if water_feature is not None and not round(_distance_km(water_feature)):
                # shore is known here: a capital with no recorded shore keeps
                # no water feature above.
                water_relation = (f"; it stands on {water_feature['name']}" + (
                    ", on the coast" if shore <= 0.0
                    else f", and the coast is about {about(shore)} km away"))
            elif water_feature is not None:
                water_relation = (
                    f"; {water_feature['name']} lies about "
                    f"{round(_distance_km(water_feature)):,} km away, nearer than "
                    f"the coast at about {about(shore)} km")
            elif shore is None:
                water_relation = " and its distance from the coast is not recorded"
            elif shore <= 0.0:
                water_relation = " and it stands on the coast"
            else:
                water_relation = f" and the coast is about {about(shore)} km away"
            water_evidence = [
                {"label": "Annual rainfall", "value": f"{rainfall:,} mm/year",
                 "source": "realm.pressures.annual_rainfall_mm"},
                {"label": "Coast distance", "value": _coast_value(shore),
                 "source": "realm.pressures.shore_distance_km"},
            ]
            if water_feature:
                water_evidence.append({
                    "label": "Nearby water", "value": (
                        f"{water_feature['name']} · "
                        f"{round(float(water_feature.get('distance_km') or 0)):,} km"),
                    "source": "realm.pressures.nearby_features",
                })
            add(
                "water",
                f"Who decides how water is shared around {capital}, and what remains outside that authority?",
                (f"The saved climate at {capital} records about {about(rainfall)} mm of rain each year"
                 f"{water_relation}. The social rule is not authored."),
                ["climate", "water"], water_evidence, capital_focus,
                [str((water_feature or {}).get("id") or "")])

            border_record = next(iter(realm.get("border_evidence") or []), None)
            if border_record:
                neighbour_name = border_record["name"]
                sample = border_record.get("sample")
                border_focus = ({"name": f"{realm_name}–{neighbour_name} border sample",
                                 "lat": sample["lat"], "lon": sample["lon"], "kind": "frontier"}
                                if sample else capital_focus)
                border_question = (
                    f"What agreement, if any, do {realm_name} and {neighbour_name} "
                    "choose for passage across their shared border?")
                border_why = ("Their territories share a mapped land border. "
                              "Contact, rivalry and passage rights are not established by that alone.")
                border_related = [border_record["realm_id"]]
                border_evidence = [{"label": "Mapped neighbour", "value": neighbour_name,
                                    "source": "realm.border_evidence", "status": "measured"}]
            else:
                border_focus = capital_focus
                border_question = (
                    f"What rules, if any, does {realm_name} choose for travel beyond {capital}?")
                border_why = "No shared land border is recorded here; travel policy is an author decision."
                border_related = []
                border_evidence = [{"label": "Recorded capital", "value": capital,
                                    "source": "realm.capital", "status": "measured"}]
            add("frontier", border_question, border_why,
                ["borders", "travel"], border_evidence, border_focus,
                border_related)

            resource = resources.get(realm.get("id")) or {}
            route = (routes_by_capital.get(capital) or [None])[0]
            resource_name = few_goods(resource.get("name") or "local food and worked materials")
            route_clause = ""
            trade_evidence = [{
                "label": "Suggested produce", "value": resource_name,
                "source": "trade.resources",
                "status": "generated_suggestion",
            }]
            related_trade = [str(resource.get("id") or "")]
            if route:
                route_clause = (f" {route.get('name')} connects "
                                f"{route.get('origin')} to {route.get('destination')}."
                                " Cargo and traffic are not measured.")
                trade_evidence.extend([
                    {"label": "Mapped route", "value": str(route.get("name") or "route"),
                     "source": "trade.routes"},
                ])
                related_trade.append(str(route.get("id") or ""))
            else:
                route_clause = (f" The seat lies {sea_words(shore)};"
                                " no governing custom for that movement is authored.")
            add(
                "exchange",
                f"What rules does {realm_name} choose for moving {resource_name} through {capital}?",
                (f"The settlement type suggests {resource_name}; this is not a measured cargo."
                 f"{route_clause}"),
                ["resources", "travel"], trade_evidence, capital_focus,
                related_trade)

            if place_points:
                place, point = min(
                    place_points,
                    key=lambda item: self._question_distance_km(seat_point, item[1]))
                distance = self._question_distance_km(seat_point, point)
                place_name = str(place.get("name") or "the nearest place of power")
                place_id = str(place.get("id") or "")
                feature_id = (f"P{place_id.split('_')[-1]}"
                              if place_id.startswith("poi_") else place_id)
                place_focus = {
                    "feature_id": feature_id, "name": place_name,
                    "lat": round(point[0], 4), "lon": round(point[1], 4),
                    "kind": ("place of power" if place.get("magical") is not False
                             else "landmark"),
                }
                evidence = [{
                    "label": "Distance from capital", "value": f"{distance:,} km",
                    "source": "realm.provenance.seat + places_of_power.location",
                }]
                if place.get("extent_km2") is not None:
                    evidence.append({
                        "label": "Measured footprint",
                        "value": f"{round(float(place.get('extent_km2') or 0)):,} km²",
                        "source": "places_of_power.extent_km2",
                    })
                add(
                    "power",
                    f"What relationship, if any, does {realm_name} choose with {place_name}?",
                    (f"{place_name} lies about {about(distance)} km from {capital}. Its presence is mapped;"
                     " ownership, access, and meaning remain open."),
                    ["places_of_power", "travel"], evidence, place_focus,
                    [place_id])
        return questions

    def _generate_interpretation_alternatives(self, realms: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        alternatives = []
        for realm in realms[:4]:
            options = list(realm.get("government_alternatives") or [])
            if not options:
                continue
            alternatives.append({
                "id": f"interpret_{realm['id']}",
                "subject": realm["name"],
                "measured_pressure": realm.get("environmental_pressure", realm.get("strategic_strength", "")),
                "current_suggestion": realm.get("government_type", "Unresolved"),
                "alternatives": options,
                "canon_status": "generated_suggestion",
            })
        return alternatives

    def _story_distance_km(self, left: tuple[float, float],
                           right: tuple[float, float]) -> int:
        """Great-circle distance for a hook's named, inspectable relationship."""
        return round(self._distance_km(left, right))

    def _nearest_story_realm(self, realms: List[Dict[str, Any]],
                             lat: float, lon: float) -> Dict[str, Any] | None:
        """Return the nearest promoted realm and the distance to its capital."""
        nearest = None
        for realm in realms:
            if realm.get("presentation_tier") == "secondary":
                continue
            seat = (realm.get("provenance") or {}).get("seat") or {}
            try:
                point = (float(seat["lat"]), float(seat["lon"]))
            except (KeyError, TypeError, ValueError):
                continue
            distance = self._story_distance_km((lat, lon), point)
            if nearest is None or distance < nearest[0]:
                nearest = (distance, realm)
        if nearest is None:
            return None
        return {"distance_km": nearest[0], "realm": nearest[1]}

    @staticmethod
    def _story_chain(label: str, detail: str, source: str) -> Dict[str, str]:
        return {"label": label, "detail": detail, "source": source}

    def _generate_story_hooks(self, world_name: str,
                              realms: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Offer story decisions whose causal steps are all visible in the lore."""
        del world_name  # Hooks are local, named relationships rather than taglines.
        hooks: List[Dict[str, Any]] = []
        powers = self.names.get("powers") or {}
        regions = list(getattr(self.fantasy, "regions", []) or [])

        def add_hook(*, title: str, category: str, synopsis: str,
                     factions: str | None, location: str,
                     chain: List[Dict[str, str]], question: str) -> None:
            hooks.append({
                "title": title,
                "category": category,
                "synopsis": synopsis,
                "factions_involved": factions,
                "key_location": location,
                "causal_chain": chain,
                "author_question": question,
                "canon_status": "generated_suggestion",
            })

        if realms:
            realm = next((row for row in realms
                          if row.get("presentation_tier") != "secondary"),
                         realms[0])
            pressure = realm.get("pressures") or {}
            settlement = str(pressure.get("settlement_pattern") or
                             "settled hearth").replace(" / ", " and ")
            rainfall = round(float(pressure.get("annual_rainfall_mm") or 0))
            climate_detail = f"a {settlement}"
            if rainfall:
                climate_detail += f" receiving about {about(rainfall)} mm of rain each year"
            question = (
                f"Who controls the land and water around {realm['capital']}, and "
                "what obligation could make that control change hands?")
            add_hook(
                title=f"The claim on {realm['capital']}",
                category="Hearth and authority",
                synopsis=(
                    f"[[{realm['capital']}]] is the capital of [[{realm['name']}]] "
                    f"at {climate_detail}. Its material advantage is established; "
                    "the institution that controls it is not."),
                factions=None,
                location=realm["capital"],
                chain=[
                    self._story_chain(
                        realm["capital"], climate_detail,
                        "realm.pressures.settlement_pattern + annual_rainfall_mm"),
                    self._story_chain(
                        realm["name"], f"political seat at {realm['capital']}",
                        "realm.capital"),
                ],
                question=question,
            )

        # A named airborne hazard carries the strongest physical consequence.
        # Its nearest promoted capital is a distance fact, not a claim that the
        # place already belongs to that realm.
        hazard_index = next((index for index, region in enumerate(regions, 1)
                             if region.get("kind") == "blightland"
                             and not region.get("custom_lore")), None)
        if hazard_index is None:
            hazard_index = next((
                index for index, region in enumerate(regions, 1)
                if region.get("kind") == "ashland"
                and not region.get("custom_lore")), None)
        if hazard_index is not None:
            region = regions[hazard_index - 1]
            place_name = powers.get(f"P{hazard_index}") or region.get("name") \
                or f"Place {hazard_index}"
            consequence = str(region.get("why") or "an airborne hazard persists here")
            source_index = None
            if region.get("kind") == "ashland":
                source_index = next((
                    index for index, candidate in enumerate(regions, 1)
                    if index < hazard_index
                    and candidate.get("kind") == "firelands"
                    and candidate.get("theme") == region.get("theme")), None)
            source_region = regions[source_index - 1] if source_index else None
            source_name = (powers.get(f"P{source_index}")
                           if source_index else None)
            if source_region and not source_name:
                source_name = source_region.get("name")
            nearest = self._nearest_story_realm(
                realms, float(region.get("lat", 0)), float(region.get("lon", 0)))
            if nearest:
                realm = nearest["realm"]
                distance = nearest["distance_km"]
                question = (
                    f"How does {realm['name']} respond to the downwind consequence "
                    f"from {place_name}, and what does it refuse to sacrifice?")
                add_hook(
                    title=f"The reach of {place_name}",
                    category="Downwind consequence",
                    synopsis=(
                        f"[[{place_name}]] marks {consequence}"
                        + (f" from [[{source_name}]]" if source_name else "")
                        + ". "
                        f"[[{realm['capital']}]], the nearest promoted capital, lies "
                        f"about {about(distance)} km from its mapped center."),
                    factions=f"[[{realm['name']}]]",
                    location=place_name,
                    chain=(
                        ([self._story_chain(
                            source_name,
                            str(source_region.get("why") or "volcanic source"),
                            "places_of_power.system.physical_consequence")]
                         if source_name and source_region else [])
                        + [
                            self._story_chain(
                                place_name, consequence,
                                "places_of_power.kind + physical_consequence"),
                            self._story_chain(
                                realm["capital"],
                                f"nearest promoted capital, about {about(distance)} km away",
                                "realm.provenance.seat + places_of_power.location"),
                        ]),
                    question=question,
                )

        # A real shared border can prompt a story; its political meaning and
        # any named terrain along it still require evidence or an author choice.
        realms_by_id = {str(realm.get("id")): realm for realm in realms}
        border = next(((left, realms_by_id[row["realm_id"]])
                       for left in realms for row in left.get("border_evidence") or []
                       if row.get("realm_id") in realms_by_id), None)
        if border:
            left, right = border
            question = (f"Do {left['name']} and {right['name']} keep their shared "
                        "border open, negotiate passage, or dispute it?")
            add_hook(
                title=f"The crossing between {left['capital']} and {right['capital']}",
                category="Border",
                synopsis=(f"[[{left['name']}]] and [[{right['name']}]] share a mapped "
                          "land border. Imagine a traveller seeking passage: who, "
                          "if anyone, can grant or refuse it?"),
                factions=f"[[{left['name']}]], [[{right['name']}]]",
                location=left["name"],
                chain=[self._story_chain(
                    f"{left['name']} and {right['name']}", "edge-sharing realm territories",
                    "realm.border_evidence")],
                question=question,
            )

        # Add one non-hazard place with its own concrete physical reason. The
        # open question concerns access and meaning, never whether it exists.
        other_index = next((index for index, region in enumerate(regions, 1)
                            if index != hazard_index
                            and region.get("why")
                            and not region.get("custom_lore")), None)
        if other_index is not None:
            region = regions[other_index - 1]
            place_name = powers.get(f"P{other_index}") or region.get("name") \
                or f"Place {other_index}"
            consequence = str(region.get("why"))
            nearest = self._nearest_story_realm(
                realms, float(region.get("lat", 0)), float(region.get("lon", 0)))
            if nearest:
                realm = nearest["realm"]
                distance = nearest["distance_km"]
                question = (
                    f"What access, prohibition, or obligation does {place_name} "
                    f"create for {realm['name']}?")
                add_hook(
                    title=f"The terms of {place_name}",
                    category="Place of power",
                    synopsis=(
                        f"[[{place_name}]] persists where there is {consequence}. "
                        f"[[{realm['capital']}]] is the nearest promoted capital, "
                        f"about {about(distance)} km away."),
                    factions=f"[[{realm['name']}]]",
                    location=place_name,
                    chain=[
                        self._story_chain(
                            place_name, str(region.get("kind") or "place of power"),
                            "places_of_power.kind + location"),
                        self._story_chain(
                            "Physical consequence", consequence,
                            "places_of_power.system.physical_consequence"),
                        self._story_chain(
                            realm["capital"],
                            f"nearest promoted capital, about {about(distance)} km away",
                            "realm.provenance.seat + places_of_power.location"),
                    ],
                    question=question,
                )
        return hooks

    def _generate_places_of_power_lore(self) -> List[Dict[str, Any]]:
        places = []
        named = self.names.get("powers") or {}
        intent = self.stats.get("generation_intent") or {}
        author_source = str(intent.get("magic_source") or "geological")
        author_cost = str(intent.get("magic_cost") or "high")
        cost_text = {
            "low": "Use consumes a modest, renewable material or effort; define its local economy.",
            "moderate": "Use demands scarce material, recovery time, or a bounded personal sacrifice.",
            "high": "Use exacts a lasting personal, material, or ecological sacrifice.",
            "catastrophic": "Every major use risks an irreversible regional consequence.",
        }.get(author_cost, "The cost is unresolved and must be defined before this becomes canon.")
        if self.fantasy is None or not hasattr(self.fantasy, "regions"):
            return places
        for i, reg in enumerate(self.fantasy.regions):
            pid = f"P{i + 1}"
            if reg.get("custom_lore") or reg.get("author_named"):
                name = reg.get("name", f"Site {i + 1}")
                origin = reg.get("custom_lore") or reg.get("why", "")
            else:
                name = named.get(pid, reg.get("name", f"Site {i + 1}"))
                origin = reg.get("why") or "placed where the physical world justified it"
            uses_magic = "custom_lore" not in reg or reg.get("magical") is not False
            magic = (author_source, cost_text) if uses_magic else None
            inputs = (i, reg, name, origin, magic, self.sheet)
            places.append(self._local_entity("place", inputs, lambda: self._place_row(
                i, reg, name, origin, author_source, cost_text)))
        return places

    def _place_row(self, i, reg, name, origin, author_source, cost_text):
        if "custom_lore" in reg:
            return self._authored_place(i, reg, name, author_source, cost_text)
        return {
            "id": f"poi_{i + 1}",
            "name": name,
            "kind": reg.get("kind", ""),
            "lat": round(float(reg.get("lat", 0.0)), 4),
            "lon": round(float(reg.get("lon", 0.0)), 4),
            "location": (
                f"{reg.get('lat', 0.0):z.1f}°"
                f"{'N' if reg.get('lat', 0) >= 0 else 'S'}, "
                f"{abs(reg.get('lon', 0.0)):.1f}°"
                f"{'E' if reg.get('lon', 0) >= 0 else 'W'}"
            ) if self.sheet is None else self._sheet_where(float(reg.get("lat", 0.0)),
                                                            float(reg.get("lon", 0.0))),
            "extent_km2": round(reg.get("area_km2", 0)),
            "origin_legend": origin,
            "supernatural_phenomenon": origin,
            "system": {
                "source": (f"{author_source}: " + str(
                    reg.get("theme") or reg.get("kind") or "unknown")),
                "cost": cost_text,
                "constraint": "Its measured footprint is local; effects beyond it require author canon.",
                "failure_mode": None,
                "physical_consequence": reg.get("why") or origin,
            },
            "canon_status": "generated_suggestion",
            "rumored_relic": None,
        }

    def _authored_place(self, index: int, reg: Dict[str, Any], name: str,
                        author_source: str, cost_text: str) -> Dict[str, Any]:
        """A story pin or a described region: the author's place, in their words.

        Their words are the place's description, said once and marked as
        theirs; they used to be copied into both Origin and What happens,
        each tagged a suggestion. A place the author did not call a place
        of magic is a landmark: it takes none of the world's magic, so no
        source, cost or limit is suggested for it. Its size is the author's
        when they gave one, and left unsaid when they did not (a pin is
        drawn at a stock size the author never chose).
        """
        from .lore_status import AUTHOR_STATUS, UNSET_STATUS
        magical = reg.get("magical") is not False
        area = reg.get("area_km2") if reg.get("area_set", True) else None
        kind = str(reg.get("kind") or "")
        lat, lon = float(reg.get("lat", 0.0)), float(reg.get("lon", 0.0))
        system = {"source": None, "cost": None, "constraint": None,
                  "failure_mode": None, "physical_consequence": None}
        system_status = dict.fromkeys(system, UNSET_STATUS)
        if magical:
            system.update(
                source=f"{author_source}: " + str(reg.get("theme") or kind or "unknown"),
                cost=cost_text,
                constraint=("Its measured footprint is local; effects beyond it "
                            "require author canon." if area else None))
            system_status.update(source="generated_suggestion", cost="generated_suggestion",
                                 constraint="generated_suggestion" if area else UNSET_STATUS)
        system["field_status"] = system_status
        description = str(reg.get("custom_lore") or "").strip() or None
        return {
            "id": f"poi_{index + 1}",
            "name": name,
            "kind": kind,
            "magical": magical,
            "lat": round(lat, 4),
            "lon": round(lon, 4),
            "location": (f"{lat:z.1f}°{'N' if lat >= 0 else 'S'}, "
                         f"{abs(lon):.1f}°{'E' if lon >= 0 else 'W'}" if self.sheet is None
                         else self._sheet_where(lat, lon)),
            "extent_km2": round(float(area)) if area else None,
            "origin_legend": description,
            "supernatural_phenomenon": None,
            "system": system,
            "canon_status": "author_canon",
            "rumored_relic": None,
            "field_status": {
                "name": AUTHOR_STATUS, "kind": AUTHOR_STATUS, "lat": AUTHOR_STATUS,
                "lon": AUTHOR_STATUS, "location": AUTHOR_STATUS,
                "extent_km2": "measured" if area else UNSET_STATUS,
                "origin_legend": AUTHOR_STATUS if description else UNSET_STATUS,
                "supernatural_phenomenon": UNSET_STATUS,
                "rumored_relic": UNSET_STATUS,
            },
        }


# ---------------------------------------------------------------------------
# An author who brings their own lore
# ---------------------------------------------------------------------------

#: Lists that hold nothing but invented material: faiths, the history, story
#: hooks and the questions and alternatives offered about them.
SUGGESTION_LISTS = ("religions", "timeline", "story_hooks", "author_questions",
                    "interpretation_alternatives")
#: Realm fields that are suggestions without a status of their own.
_REALM_SUGGESTIONS = ("government_alternatives", "government_alternative_dimensions",
                      "allies", "rivals", "disputes")


def _clear_suggested_fields(record: Any) -> None:
    """Empty every field the record itself marks as a generated suggestion."""
    from .lore_status import FIELD_STATUS_KEY, UNSET_STATUS
    if not isinstance(record, dict):
        return
    statuses = record.get(FIELD_STATUS_KEY)
    if not isinstance(statuses, dict):
        return
    for field, status in list(statuses.items()):
        if status == "generated_suggestion" and field in record:
            record[field] = None
            statuses[field] = UNSET_STATUS


def without_suggestions(lore: Dict[str, Any]) -> Dict[str, Any]:
    """The generated lore with every invented suggestion taken out.

    What stays is what the maps are made of -- realm and culture names,
    capitals, territories, borders and neighbours, measured trade and the
    places of power's positions -- because labels, the gazetteer, city plans
    and the atlas all read it. Histories, faiths, governments, rulers,
    customs, legends and story hooks go. Records keep their fields (empty)
    so the author's own lore edits still have somewhere to land.
    """
    from .lore_status import FIELD_STATUS_KEY, UNSET_STATUS
    lore = dict(lore)
    for key in SUGGESTION_LISTS:
        lore[key] = []
    for culture in lore.get("cultures") or []:
        _clear_suggested_fields(culture)
    for realm in lore.get("realms") or []:
        _clear_suggested_fields(realm)
        for key in _REALM_SUGGESTIONS:
            if key in realm:
                realm[key] = []
        ruler = realm.get("ruler")
        if isinstance(ruler, dict):
            statuses = ruler.get(FIELD_STATUS_KEY)
            for field in [name for name in ruler if name != FIELD_STATUS_KEY]:
                if isinstance(statuses, dict) and statuses.get(field) == "author":
                    continue
                ruler[field] = None
                if isinstance(statuses, dict):
                    statuses[field] = UNSET_STATUS
    trade = lore.get("trade") or {}
    _clear_suggested_fields(trade)
    for field in ("routes", "resources"):
        if trade.get(field) is None:
            trade[field] = []
    for place in lore.get("places_of_power") or []:
        _clear_suggested_fields(place)
        _clear_suggested_fields(place.get("system") if isinstance(place, dict) else None)
    lore["generated_lore"] = "none"
    lore["status"] = "author_lore"
    lore["canon_policy"] = (
        "Measurements are generated facts. This world writes no lore of its "
        "own: histories, faiths, governments and story material are the "
        "author's.")
    return lore


#: What a government's line says instead where the author's year has no
#: summer to gather or reap in (world/author_seasons.py).
_WITHOUT_SUMMER = (
    ("the summer gathering grounds", "the yearly gathering grounds"),
    ("exchange harvest levies", "exchange yearly levies"),
    ("held together by harvest and oath", "held together by custom and oath"),
)


def apply_generated_lore_setting(lore: Dict[str, Any], cfg: Any) -> Dict[str, Any]:
    """Keep the generated lore, or take its suggestions out (``generated_lore``)."""
    from .author_seasons import by_light, summerless
    if by_light(cfg):
        lore["seasons_by_light"] = True
    if summerless(cfg):
        for realm in lore.get("realms") or []:
            line = realm.get("government_desc")
            for said, instead in _WITHOUT_SUMMER if isinstance(line, str) else ():
                line = line.replace(said, instead)
            realm["government_desc"] = line
    if str(getattr(cfg, "generated_lore", "suggestions") or "suggestions") == "none":
        return without_suggestions(lore)
    return lore
