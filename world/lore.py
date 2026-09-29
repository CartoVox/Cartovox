"""
The Lore Forge.

Turns the measured world into short, map-true notes a novelist can start from.
It does not invent ethnography. Architecture, dress and diet are the author's;
what this writes is who lives where, what land they hold, who they touch, and
which named river or range sits on the border.
"""

from typing import Dict, List, Any
import math
import re

import numpy as np

from .biomes import BIOME_NAMES


KIND_LABEL = {
    "river-valley irrigation": "river-valley farmers",
    "rain-fed agrarian heartland": "rain-fed farmers",
    "maritime / archipelagic": "coastal traders",
    "steppe margin / pastoral": "pastoralists of the dry margin",
    "highland basin": "highland clans",
    "monsoon delta": "delta people",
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
}

KIND_TITLE = {
    "river-valley irrigation": "Sovereign",
    "rain-fed agrarian heartland": "High King",
    "maritime / archipelagic": "Syndic",
    "steppe margin / pastoral": "Khagan",
    "highland basin": "Thanelord",
    "monsoon delta": "Hierophant",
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

def government_implied_by_name(name: str):
    lowered = str(name or "").lower()
    for marker, government in NAMED_GOVERNMENTS.items():
        if re.search(rf"\b{re.escape(marker)}\b", lowered):
            return government
    return None


def culture_archetype(kind: str, cradle: Dict[str, Any]) -> str:
    """Keep a shared subsistence type while exposing its measured local niche."""
    base = KIND_LABEL.get(kind, kind)
    if kind != "rain-fed agrarian heartland":
        return base
    coast = float(cradle.get("coast_distance_km", 999.0))
    elevation = float(cradle.get("elevation_m", 0.0))
    precipitation = float(cradle.get("precip_mm", 0.0))
    latitude = abs(float(cradle.get("lat", 0.0)))
    biome = str(cradle.get("biome", "open country")).lower()
    if coast < 120:
        qualifier = "coastal"
    elif elevation > 900:
        qualifier = "upland"
    elif precipitation >= 1400:
        qualifier = "wet-country"
    elif precipitation and precipitation < 650:
        qualifier = "dryland"
    elif latitude >= 48:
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
                 stats: Dict[str, Any]):
        self.seed = seed
        self.rng = np.random.default_rng(seed + 1337)
        self.names = names or {}
        self.civ = civ_data
        self.hydro = hydro_data
        self.fantasy = fantasy_data
        self.settle = settle_data
        self.stats = stats or {}

    def generate_all_lore(self) -> Dict[str, Any]:
        world_name = self.names.get("world", f"World {self.seed}")
        cultures = self._generate_cultures()
        realms = self._generate_realms(cultures)
        trade_and_resources = self._generate_trade_and_resources(realms)
        self._enrich_government_alternatives(realms, trade_and_resources)
        places_lore = self._generate_places_of_power_lore()
        religions = self._generate_religions(
            realms, trade_and_resources, places_lore)
        timeline = self._generate_timeline(
            world_name, realms, trade_and_resources, places_lore)
        story_hooks = self._generate_story_hooks(world_name, realms)
        author_questions = self._generate_author_questions(
            realms, trade_and_resources, places_lore)
        interpretation_alternatives = self._generate_interpretation_alternatives(realms)
        from .lore_status import ensure_lore_field_status
        lore = {
            "schema_version": 3,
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
        return ensure_lore_field_status(lore, generated=True)

    # ------------------------------------------------------------------
    def _people(self, cid, city):
        return (self.names.get("peoples") or {}).get(cid) or f"the people of {city}"

    def _demonym(self, cid, city):
        return (self.names.get("demonyms") or {}).get(cid) or city

    def _nearest_named(self, lat, lon, bucket, limit=8):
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

        best = None
        for index, rec in enumerate(recs[:max(limit, len(named))], 1):
            name = named.get(f"{prefix}{index}")
            point = coord(rec)
            if not name or point is None:
                continue
            la1, la2 = math.radians(lat), math.radians(point[0])
            dlon = math.radians(point[1] - lon)
            dot = math.sin(la1) * math.sin(la2) + math.cos(la1) * math.cos(la2) * math.cos(dlon)
            distance = math.acos(max(-1.0, min(1.0, dot))) * 6371.0
            if best is None or distance < best[0]:
                best = (distance, name, f"{prefix}{index}", rec)
        if best:
            return {"distance_km": round(best[0]), "name": best[1],
                    "id": best[2], "measurement": best[3]}
        return None

    def _adjacent(self):
        """Pairs of realm ids that share a land border, from the travel-cost map."""
        if self.settle is None or getattr(self.settle, "realm", None) is None:
            return {}
        realm = self.settle.realm
        step = max(1, min(realm.shape) // 180)
        r = realm[::step, ::step]
        adj = {}
        for dy, dx in ((1, 0), (0, 1)):
            b = np.roll(np.roll(r, dy, 0), dx, 1)
            m = (r >= 0) & (b >= 0) & (r != b)
            if not m.any():
                continue
            pairs = np.unique(np.stack([r[m], b[m]], axis=1), axis=0)
            for a, c in pairs:
                a, c = int(a), int(c)
                adj.setdefault(a, set()).add(c)
                adj.setdefault(c, set()).add(a)
        return adj

    # ------------------------------------------------------------------
    def _generate_cultures(self) -> List[Dict[str, Any]]:
        cultures = []
        cradles = getattr(self.civ, "cradles", []) or []
        cities = self.names.get("cities") or {}
        culture_names = self.names.get("cultures") or {}
        for i, cradle in enumerate(cradles):
            cid = f"C{i + 1}"
            city = cities.get(cid, f"City {i + 1}")
            kind = cradle.get("kind", "rain-fed agrarian heartland")
            people = self._people(cid, city)
            demo = self._demonym(cid, city)
            biome = cradle.get("biome", "open country")
            lat = cradle.get("lat", 0.0)
            precip = cradle.get("precip_mm", 0.0)
            elev = cradle.get("elevation_m", 0.0)
            coast = cradle.get("coast_distance_km", 999.0)
            ns = "north" if lat >= 0 else "south"
            where = f"{abs(lat):.0f}° {ns}"
            if coast < 80:
                sit = f"on the coast at {where}"
            elif elev > 1200:
                sit = f"in the highlands at {where}, {elev:.0f} m above the sea"
            else:
                sit = f"inland at {where}"
            para = (
                f"{people[0].upper() + people[1:]} are centred on [[{city}]], "
                f"{KIND_LABEL.get(kind, 'a settled people')} {sit}. "
                f"The ground around the hearth is {biome.lower()}, "
                f"with about {precip:.0f} mm of rain a year. "
                f"What they wear, eat and build is yours to write."
            )
            cultures.append({
                "id": f"culture_{i + 1}",
                "name": culture_names.get(
                    cid, people[0].upper() + people[1:] if people else demo),
                "demonym": demo,
                "environment": kind,
                "archetype": culture_archetype(kind, cradle),
                "philosophy": para,
                "architecture": None,
                "attire": None,
                "diet": None,
                "taboos": None,
                "military": None,
                "burial": None,
                "primary_hearth": city,
            })
        return cultures

    def _realm_share(self, realm_id: int, n_realms: int) -> float:
        if self.settle is not None and getattr(self.settle, "realm", None) is not None:
            try:
                area = self.settle.g.cell_area_km2
                mask = self.settle.realm == realm_id
                land_total = float(area[self.settle.land].sum())
                if land_total > 0:
                    return round(float(area[mask].sum()) / land_total * 100.0, 1)
            except Exception:
                pass
        return 0.0

    def _realm_presentation(self, index: int,
                            cradle_count: int) -> tuple[str, List[str]]:
        """Promote physical cradles and realms deliberately named in a brief."""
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

        # A realm is seated on whatever place could hold one, and once there
        # are more polities than second-tier cities that includes the larger
        # towns. They are named in the same registry under their own key, so
        # look there too rather than calling a named town a Frontier Seat.
        towns = getattr(self.civ, "towns", []) or []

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

        for i, cradle in enumerate(seats):
            cid = f"C{i + 1}"
            r_name = named_realms.get(cid, f"Realm of {cid}")
            cap = capital_for(i, cradle)
            kind = cradle.get("kind", "rain-fed agrarian heartland")
            gov_options = GOVERNMENT_ALTERNATIVES.get(
                kind, GOVERNMENT_ALTERNATIVES["rain-fed agrarian heartland"])
            gov_index = int((self.seed + i * 17) % len(gov_options))
            gov_type, gov_desc, title = gov_options[gov_index]
            named_government = government_implied_by_name(r_name)
            if named_government is not None:
                gov_type, gov_desc, title = named_government
            if i < len(cultures):
                culture = cultures[i]
            else:
                family = (self.names.get("languages") or {}).get(cid)
                primary = next((index for index in range(len(cultures))
                                if (self.names.get("languages") or {}).get(
                                    f"C{index + 1}") == family), None)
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
            ruler_word = lang.person(self.rng)
            share = self._realm_share(i, len(seats))
            lat, lon = cradle.get("lat", 0.0), cradle.get("lon", 0.0)
            river = self._nearest_named(lat, lon, "rivers")
            mountain = self._nearest_named(lat, lon, "mountain_ranges")
            desert = self._nearest_named(lat, lon, "deserts")
            local_features = [feature for feature in (river, mountain, desert)
                              if feature and feature["distance_km"] <= 1800]
            strength = (
                f"Holds [[{cap}]] and the {KIND_LABEL.get(kind, 'country')} around it"
                + (f", within reach of [[{river['name']}]]" if river and
                   river["distance_km"] <= 1200 else "")
                + f". About {share:.1f}% of the world's land is in reach."
            )
            if mountain and mountain["distance_km"] <= 1200:
                vuln = f"Movement toward [[{mountain['name']}]] depends on a small number of passes."
            elif desert and desert["distance_km"] <= 1200:
                vuln = f"The dry approach toward [[{desert['name']}]] makes wells and caravan stages strategic."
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
                    "elevation_m": round(float(cradle.get("elevation_m", 0))),
                    "nearby_features": [
                        {"id": feature["id"], "name": feature["name"],
                         "distance_km": feature["distance_km"]}
                        for feature in local_features
                    ],
                },
                "provenance": {
                    "realm_owner_id": i,
                    "seat": {"lat": round(float(cradle.get("lat", 0)), 3),
                             "lon": round(float(cradle.get("lon", 0)), 3)},
                    "derived_fields": ["territory_share_pct", "pressures",
                                       "strategic_strength", "strategic_vulnerability"],
                    "interpretive_fields": ["government_type", "government_desc",
                                            "ruler"],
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
                "allies": [],
                "rivals": [],
                "disputes": [],
            })

        # Relations from actual borders, not a random complete graph.
        for i, neighbours in adj.items():
            if i < 0 or i >= len(realms):
                continue
            for j in sorted(neighbours):
                if j <= i or j >= len(realms):
                    continue
                # Adjacent realms are rivals or uneasy neighbours, not random allies
                # on the far side of the ocean.
                realms[i]["rivals"].append(realms[j]["name"])
                realms[j]["rivals"].append(realms[i]["name"])
                a = seats[i]
                b = seats[j]
                mid_lat = (float(a.get("lat", 0)) + float(b.get("lat", 0))) / 2
                # Circular longitude midpoint is unnecessary for close land
                # neighbours except at the seam, which is centered in ocean.
                mid_lon = (float(a.get("lon", 0)) + float(b.get("lon", 0))) / 2
                border_river = self._nearest_named(mid_lat, mid_lon, "rivers")
                border_range = self._nearest_named(mid_lat, mid_lon, "mountain_ranges")
                if border_river and border_river["distance_km"] <= 900:
                    reason = f"the course of [[{border_river['name']}]]"
                elif border_range and border_range["distance_km"] <= 900:
                    reason = f"the passes of [[{border_range['name']}]]"
                else:
                    reason = "the border neither will yield"
                realms[i]["disputes"].append(f"{realms[j]['name']}: contest over {reason}")
                realms[j]["disputes"].append(f"{realms[i]['name']}: contest over {reason}")

        # One alliance: two non-adjacent cradles that share a language family.
        langs = self.names.get("languages") or {}
        by_fam = {}
        for i in range(len(realms)):
            by_fam.setdefault(langs.get(f"C{i + 1}"), []).append(i)
        for fam, ids in by_fam.items():
            if fam is None or len(ids) < 2:
                continue
            a, b = ids[0], ids[1]
            if b not in adj.get(a, set()):
                realms[a]["allies"].append(realms[b]["name"])
                realms[b]["allies"].append(realms[a]["name"])
                break
        return realms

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
                hazard = str((route or {}).get("major_hazard") or
                             realm.get("strategic_vulnerability") or
                             "a measured local hazard")
                site = None
                first_symbol = f"A map-sign for {hazard}"
                anchor_source = (
                    "trade.routes.major_hazard" if route else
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
                    "label": "Route hazard",
                    "value": str(route.get("major_hazard") or ""),
                    "source": "trade.routes.major_hazard",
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
        }
        seats = list(getattr(self.settle, "realm_seats", []) or
                     (getattr(self.civ, "cradles", []) or []))
        for i, realm in enumerate(realms):
            seat = seats[i] if i < len(seats) else {}
            goods, category = goods_by_kind.get(
                seat.get("kind"), ("local food and worked materials", "Mixed"))
            resources.append({
                "id": f"resource_bundle_{i + 1}",
                "name": goods,
                "category": category,
                "location": realm["capital"],
                "realm_id": realm["id"],
                "use": "A measured production pressure, not exclusive canon.",
            })

        routes = []
        # Roads and lanes are solved by the settlement layer. Pairing capitals
        # remains a summary, but goods and hazards come from their endpoints and
        # midpoint rather than generic filler text.
        n = min(len(realms), len(seats))
        for i in range(min(4, n - 1)):
            a, b = seats[i], seats[i + 1]
            mid_lat = (float(a.get("lat", 0)) + float(b.get("lat", 0))) / 2
            mid_lon = (float(a.get("lon", 0)) + float(b.get("lon", 0))) / 2
            mountain = self._nearest_named(mid_lat, mid_lon, "mountain_ranges")
            desert = self._nearest_named(mid_lat, mid_lon, "deserts")
            if mountain and mountain["distance_km"] <= 750:
                hazard = f"the passes of {mountain['name']}"
            elif desert and desert["distance_km"] <= 750:
                hazard = f"the dry stages beside {desert['name']}"
            else:
                hazard = "seasonal supply and the unfortified frontier"
            routes.append({
                "id": f"trade_route_{i + 1}",
                "name": f"The {realms[i]['capital']} Road",
                "origin": realms[i]["capital"],
                "destination": realms[i + 1]["capital"],
                "goods_traded": f"{resources[i]['name']} for {resources[i + 1]['name']}",
                "major_hazard": hazard,
            })
        return {
            "resources": resources,
            "routes": routes,
            "currency_system": None,
        }

    def _enrich_government_alternatives(
            self, realms: List[Dict[str, Any]], trade: Dict[str, Any]) -> None:
        """Build political options from several saved pressures, not one biome."""
        resources = {
            row.get("realm_id"): row for row in trade.get("resources", [])
            if isinstance(row, dict)
        }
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
            resource = resources.get(realm.get("id")) or {}
            resource_name = str(resource.get("name") or "local provisions")
            resource_category = str(resource.get("category") or "Mixed")
            route_count = len(touching)
            route_fact = (
                f"{route_count} recorded route{'s' if route_count != 1 else ''} "
                f"{'touches' if route_count == 1 else 'touch'} "
                f"{realm.get('capital')}"
            )
            river_fact = (
                f"{river['name']} lies about {river['distance_km']:,} km from "
                f"{realm.get('capital')}" if river else
                "no named river lies within the local-feature radius")
            coast_fact = (
                f"the coast is about {coast_km:,} km from the capital"
                if coast_km is not None else
                "the capital's coast distance is not recorded")
            frontier_fact = str(realm.get("strategic_vulnerability") or
                                "the frontier has no single natural barrier")
            resource_fact = f"the local production bundle is {resource_name}"

            if coast_km is not None and coast_km <= 220:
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
                 "source": "realm.pressures.coast_distance_km"},
                {"dimension": "river_control", "fact": river_fact,
                 "source": "realm.pressures.nearby_features"},
                {"dimension": "trade_connectivity", "fact": route_fact,
                 "source": "trade.routes"},
            ]

            if mountain:
                frontier_type, frontier_title = "Pass Wardenship", "Pass Warden"
                frontier_opening = f"The approaches toward {mountain['name']}"
                frontier_constraint = (
                    f"movement through the limited passes toward {mountain['name']}")
            elif desert:
                frontier_type, frontier_title = "Dry March Compact", "March Speaker"
                frontier_opening = f"The stages beside {desert['name']}"
                frontier_constraint = (
                    f"the strategic wells and caravan stages beside {desert['name']}")
            else:
                frontier_type, frontier_title = "Frontier Estates", "First Warden"
                frontier_opening = "The realm's open approaches"
                frontier_constraint = (
                    "an open frontier without a single natural defensive line")
            frontier_evidence = [
                {"dimension": "frontier_geometry", "fact": frontier_fact,
                 "source": "realm.strategic_vulnerability"},
                {"dimension": "resource_dependence", "fact": resource_fact,
                 "source": "trade.resources"},
            ]

            if len(touching) >= 2:
                exchange_type, exchange_title = "Route Commonwealth", "Road Speaker"
                exchange_opening = "Several recorded routes give carriers and market towns"
            elif touching:
                exchange_type, exchange_title = "Road Compact", "Waykeeper"
                exchange_opening = "The capital's recorded route gives its keepers"
            elif resource_category == "Materials":
                exchange_type, exchange_title = "Resource Consortium", "First Factor"
                exchange_opening = "Dependence on worked materials gives producers"
            else:
                exchange_type, exchange_title = "Provisioning Assembly", "First Provider"
                exchange_opening = "A locally concentrated production bundle gives suppliers"
            exchange_evidence = [
                {"dimension": "trade_connectivity", "fact": route_fact,
                 "source": "trade.routes"},
                {"dimension": "resource_dependence", "fact": resource_fact,
                 "source": "trade.resources"},
                {"dimension": "frontier_geometry", "fact": frontier_fact,
                 "source": "realm.strategic_vulnerability"},
            ]

            candidates = [
                {
                    "type": water_type,
                    "description": (
                        f"{water_opening} in negotiation with route users; "
                        f"{coast_fact}, and {route_fact}."),
                    "ruler_title": water_title,
                    "evidence": water_evidence,
                },
                {
                    "type": frontier_type,
                    "description": (
                        f"{frontier_opening} make defense and access a shared office, "
                        f"while dependence on {resource_name} limits that office's freedom."),
                    "ruler_title": frontier_title,
                    "evidence": frontier_evidence,
                },
                {
                    "type": exchange_type,
                    "description": (
                        f"{exchange_opening} a durable claim to representation; "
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

    def _generate_timeline(
            self, world_name: str, realms: List[Dict[str, Any]],
            trade: Dict[str, Any], places: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        first_place = places[0] if places else None
        if len(realms) >= 2:
            r1, r2 = realms[0]["name"], realms[1]["name"]
            events_now = [
                {"year": "Present",
                 "id": "event_present_frontier",
                 "event": f"[[{r1}]] and [[{r2}]] hold the best-watered ground; "
                          f"most of {world_name} is still nobody's.",
                 "participants": [r1, r2],
                 "location": "their shared settled frontier",
                 "cause": "The climate concentrates reliable water and arable land.",
                 "result": "The two realms meet where settlement is easiest.",
                 "persistent_consequence": "Border pressure and competing water claims remain active.",
                 "canon_status": "generated_suggestion"},
            ]
        elif realms:
            # One realm has no neighbour to meet: "[[X]] and [[X]]" was the
            # sentence a lone realm used to get.
            r1 = realms[0]["name"]
            events_now = [
                {"year": "Present",
                 "id": "event_present_frontier",
                 "event": f"[[{r1}]] holds the best-watered ground; "
                          f"most of {world_name} is still nobody's.",
                 "participants": [r1],
                 "location": "its settled heartland",
                 "cause": "The climate concentrates reliable water and arable land.",
                 "result": "The realm grows where settlement is easiest.",
                 "persistent_consequence": "Its frontier meets only open country.",
                 "canon_status": "generated_suggestion"},
            ]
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
            coast = round(float(pressures.get("coast_distance_km") or 0))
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
                    f"The saved site is a {settlement}, with about {rainfall:,} "
                    f"mm of annual rain and the coast about {coast:,} km away."),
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
                    {"label": "Coast distance", "value": f"{coast:,} km",
                     "source": "realm.pressures.coast_distance_km"},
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
                "cause": (
                    f"The saved route carries {route.get('goods_traded', 'recorded goods')} "
                    f"and meets {route.get('major_hazard', 'a recorded hazard')}."),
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
                    {"label": "Goods pressure",
                     "value": str(route.get("goods_traded") or ""),
                     "source": "trade.routes.goods_traded"},
                    {"label": "Route hazard",
                     "value": str(route.get("major_hazard") or ""),
                     "source": "trade.routes.major_hazard"},
                ],
                "canon_status": "generated_proposal",
            })
        return [
            {
                "era": "I. Before the hearths",
                "summary": "The plates, the rain, the rivers. Nothing here is named yet.",
                "events": [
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
                    "Measured prompts for the author to accept, revise, or reject; "
                    "none of these early-history proposals is canon yet."
                    if early_proposals else
                    "No realm has a hearth yet, so there is no early history to "
                    "propose: it begins with the realms the author draws."),
                "events": early_proposals,
            },
            {
                "era": "III. The present",
                "summary": (
                    "Present-day measurements with social interpretations left open."),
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
        """A seam-safe display midpoint for a mapped frontier."""
        lat = (left[0] + right[0]) / 2.0
        lon_a, lon_b = map(math.radians, (left[1], right[1]))
        lon = math.degrees(math.atan2(
            math.sin(lon_a) + math.sin(lon_b),
            math.cos(lon_a) + math.cos(lon_b)))
        return lat, lon

    def _question_distance_km(self, left: tuple[float, float],
                              right: tuple[float, float]) -> int:
        radius = float((self.stats.get("planet") or {}).get("radius_km") or 6371.0)
        lat1, lat2 = map(math.radians, (left[0], right[0]))
        dlat = lat2 - lat1
        dlon = math.radians(right[1] - left[1])
        chord = (math.sin(dlat / 2) ** 2
                 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2)
        return round(2 * radius * math.asin(min(1.0, math.sqrt(chord))))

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
                    "map_focus": map_focus,
                    "override_target": {
                        **override_target, "note_slug": question_id},
                    "related_entities": list(dict.fromkeys(
                        [realm_id, capital, *[item for item in related if item]])),
                    "canon_status": "author_question",
                })

            rainfall = round(float(pressures.get("annual_rainfall_mm") or 0))
            coast_distance = round(float(pressures.get("coast_distance_km") or 0))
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
            if water_feature is not None and _distance_km(water_feature) > coast_distance:
                water_feature = None
            if water_feature is not None:
                water_relation = (
                    f"; {water_feature['name']} lies about "
                    f"{round(_distance_km(water_feature)):,} km away, nearer than "
                    f"the coast at about {coast_distance:,} km")
            else:
                water_relation = (
                    f" and the coast is about {coast_distance:,} km away")
            water_evidence = [
                {"label": "Annual rainfall", "value": f"{rainfall:,} mm/year",
                 "source": "realm.pressures.annual_rainfall_mm"},
                {"label": "Coast distance", "value": f"{coast_distance:,} km",
                 "source": "realm.pressures.coast_distance_km"},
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
                (f"The saved climate at {capital} records about {rainfall:,} mm of rain each year"
                 f"{water_relation}. The social rule is not authored."),
                ["climate", "water"], water_evidence, capital_focus,
                [str((water_feature or {}).get("id") or "")])

            disputes = list(realm.get("disputes") or [])
            rivals = list(realm.get("rivals") or [])
            if disputes:
                dispute = clean(disputes[0])
                rival_name = dispute.split(":", 1)[0].strip() or (
                    str(rivals[0]) if rivals else "its neighbour")
                reason = dispute.split(":", 1)[-1].strip()
                reason = re.sub(r"^contest over\s+", "", reason,
                                flags=re.I)
                rival = realm_by_name.get(rival_name)
                rival_seat = ((rival or {}).get("provenance") or {}).get("seat") or {}
                try:
                    rival_point = (float(rival_seat["lat"]), float(rival_seat["lon"]))
                except (KeyError, TypeError, ValueError):
                    rival_point = seat_point
                frontier = self._question_midpoint(seat_point, rival_point)
                border_focus = {
                    "name": f"{realm_name}–{rival_name} frontier",
                    "lat": round(frontier[0], 4), "lon": round(frontier[1], 4),
                    "kind": "frontier",
                }
                border_question = (
                    f"What agreement, if any, do {realm_name} and {rival_name} choose for their contested frontier?")
                border_why = (
                    f"The saved frontier record identifies {reason} as contested; no political outcome has been authored.")
                border_related = [str((rival or {}).get("id") or rival_name)]
                border_evidence = [{"label": "Mapped dispute", "value": dispute,
                                    "source": "realm.disputes"}]
            else:
                border_focus = capital_focus
                border_question = (
                    f"What rules, if any, does {realm_name} choose for travel beyond {capital}?")
                border_why = clean(realm.get("strategic_vulnerability")) or (
                    "The mapped approaches are open; no frontier policy has been authored.")
                border_related = []
                border_evidence = [{
                    "label": "Mapped approach", "value": border_why,
                    "source": "realm.strategic_vulnerability"}]
            add("frontier", border_question, border_why,
                ["borders", "travel"], border_evidence, border_focus,
                border_related)

            resource = resources.get(realm.get("id")) or {}
            route = (routes_by_capital.get(capital) or [None])[0]
            resource_name = str(resource.get("name") or "local food and worked materials")
            route_clause = ""
            trade_evidence = [{
                "label": "Production pressure", "value": resource_name,
                "source": "trade.resources",
            }]
            related_trade = [str(resource.get("id") or "")]
            if route:
                route_clause = (f" {route.get('name')} connects "
                                f"{route.get('origin')} to {route.get('destination')}"
                                f" and meets {route.get('major_hazard')}.")
                trade_evidence.extend([
                    {"label": "Mapped route", "value": str(route.get("name") or "route"),
                     "source": "trade.routes"},
                    {"label": "Route pressure", "value": str(route.get("major_hazard") or ""),
                     "source": "trade.routes.major_hazard"},
                ])
                related_trade.append(str(route.get("id") or ""))
            else:
                route_clause = (f" The seat lies about {coast_distance:,} km from the coast;"
                                " no governing custom for that movement is authored.")
            add(
                "exchange",
                f"What rules does {realm_name} choose for moving {resource_name} through {capital}?",
                (f"The atlas records {resource_name} as a local production pressure."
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
                    "kind": "place of power",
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
                    (f"{place_name} lies about {distance:,} km from {capital}. Its presence is mapped;"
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

    @staticmethod
    def _story_distance_km(left: tuple[float, float],
                           right: tuple[float, float]) -> int:
        """Great-circle distance for a hook's named, inspectable relationship."""
        la1, la2 = math.radians(left[0]), math.radians(right[0])
        dlon = math.radians(right[1] - left[1])
        dot = (math.sin(la1) * math.sin(la2)
               + math.cos(la1) * math.cos(la2) * math.cos(dlon))
        return round(math.acos(max(-1.0, min(1.0, dot))) * 6371.0)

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
                climate_detail += f" receiving about {rainfall:,} mm of rain each year"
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
                        f"about {distance:,} km from its mapped center."),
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
                                f"nearest promoted capital, about {distance:,} km away",
                                "realm.provenance.seat + places_of_power.location"),
                        ]),
                    question=question,
                )

        # Border disputes already identify an adjacent pair and the named
        # feature at issue. Do not turn mere proximity into a territorial claim.
        border = None
        realms_by_name = {str(realm.get("name")): realm for realm in realms}
        for left in realms:
            for dispute in left.get("disputes") or []:
                match = re.match(
                    r"([^:]+):\s*contest over the (course|passes) of \[\[([^]]+)\]\]",
                                 str(dispute), flags=re.I)
                if not match or match.group(1) not in realms_by_name:
                    continue
                right = realms_by_name[match.group(1)]
                if realms.index(left) < realms.index(right):
                    border = (left, right, match.group(2).lower(), match.group(3))
                    break
            if border:
                break
        if border:
            left, right, boundary_kind, feature_name = border
            feature_title = (feature_name if feature_name.lower().startswith("the ")
                             else f"The {feature_name}")
            if boundary_kind == "course":
                title = f"{feature_title} settlement"
                descriptor = "named river along a shared frontier"
                synopsis_subject = f"The course of [[{feature_name}]]"
                rights = "cross, draw water, or collect tolls"
                source = "realm.disputes + rivers"
                claim_detail = "adjacent claims contest the river's course"
            else:
                title = f"{feature_title} passes"
                descriptor = "named range whose passes cross a shared frontier"
                synopsis_subject = f"The passes of [[{feature_name}]]"
                rights = "cross, fortify a pass, or collect tolls"
                source = "realm.disputes + mountain_ranges"
                claim_detail = "adjacent claims contest the range's passes"
            question = (
                f"What right to {rights} could {left['name']} and "
                f"{right['name']} recognize without yielding their wider claims?")
            add_hook(
                title=title,
                category="Border",
                synopsis=(
                    f"{synopsis_subject} is contested by "
                    f"[[{left['name']}]] and [[{right['name']}]]. The geographic "
                    "boundary is fixed; authority along it remains open."),
                factions=f"[[{left['name']}]], [[{right['name']}]]",
                location=feature_name,
                chain=[
                    self._story_chain(
                        feature_name, descriptor, source),
                    self._story_chain(
                        f"{left['name']} and {right['name']}",
                        claim_detail,
                        "realm.rivals + realm.disputes"),
                ],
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
                        f"about {distance:,} km away."),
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
                            f"nearest promoted capital, about {distance:,} km away",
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
            places.append({
                "id": f"poi_{i + 1}",
                "name": name,
                "kind": reg.get("kind", ""),
                "lat": round(float(reg.get("lat", 0.0)), 4),
                "lon": round(float(reg.get("lon", 0.0)), 4),
                "location": (
                    f"{reg.get('lat', 0.0):.1f}°"
                    f"{'N' if reg.get('lat', 0) >= 0 else 'S'}, "
                    f"{abs(reg.get('lon', 0.0)):.1f}°"
                    f"{'E' if reg.get('lon', 0) >= 0 else 'W'}"
                ),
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
            })
        return places


# ---------------------------------------------------------------------------
# An author who brings their own lore
# ---------------------------------------------------------------------------

#: Lists that hold nothing but invented material: faiths, the history, story
#: hooks and the questions and alternatives offered about them.
SUGGESTION_LISTS = ("religions", "timeline", "story_hooks", "author_questions",
                    "interpretation_alternatives")
#: Realm fields that are suggestions without a status of their own.
_REALM_SUGGESTIONS = ("government_alternatives", "government_alternative_dimensions")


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
                ruler[field] = None
                if isinstance(statuses, dict):
                    statuses[field] = UNSET_STATUS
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


def apply_generated_lore_setting(lore: Dict[str, Any], cfg: Any) -> Dict[str, Any]:
    """Keep the generated lore, or take its suggestions out (``generated_lore``)."""
    if str(getattr(cfg, "generated_lore", "suggestions") or "suggestions") == "none":
        return without_suggestions(lore)
    return lore
