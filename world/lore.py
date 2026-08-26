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

_UNSET = "Not generated — write this in the override layer."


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
        religions = self._generate_religions(realms)
        trade_and_resources = self._generate_trade_and_resources(realms)
        timeline = self._generate_timeline(world_name, realms)
        story_hooks = self._generate_story_hooks(world_name, realms)
        places_lore = self._generate_places_of_power_lore()
        author_questions = self._generate_author_questions(realms, places_lore)
        interpretation_alternatives = self._generate_interpretation_alternatives(realms)
        return {
            "schema_version": 2,
            "status": "generated_suggestions",
            "canon_policy": (
                "Measurements are generated facts. Social interpretations and "
                "story hooks remain suggestions until the author accepts them."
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
                "architecture": _UNSET,
                "attire": _UNSET,
                "diet": _UNSET,
                "taboos": _UNSET,
                "military": _UNSET,
                "burial": _UNSET,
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

    def _generate_realms(self, cultures: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        realms = []
        cradles = getattr(self.civ, "cradles", []) or []
        secondary = getattr(self.civ, "secondary", []) or []
        seats = list(getattr(self.settle, "realm_seats", []) or cradles)
        named_realms = self.names.get("realms") or {}
        named_cities = self.names.get("cities") or {}
        adj = self._adjacent()

        def capital_for(index, seat):
            if index < len(cradles):
                return named_cities.get(f"C{index + 1}", f"City {index + 1}")
            for secondary_index, candidate in enumerate(secondary, 1):
                if candidate.get("row") == seat.get("row") and \
                        candidate.get("col") == seat.get("col"):
                    return named_cities.get(f"s{secondary_index}",
                                            f"Frontier Seat {secondary_index}")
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
                    "name": f"The people of {cap}", "military": _UNSET}
            # Ruler given-name from the same language family as the city.
            from .names import Language, FAMILIES
            fam = (self.names.get("languages") or {}).get(cid, "vahlen")
            if fam not in FAMILIES:
                fam = "vahlen"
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
                    "personality": "unspecified",
                    "secret_motive": _UNSET,
                },
                "motto": "—",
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

    def _generate_religions(self, realms: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        # One rite per language family, sacred site a named city or range.
        langs = self.names.get("languages") or {}
        seen = {}
        religions = []
        range_nm = (self.names.get("ranges") or {}).get("M1")
        for i, r in enumerate(realms):
            fam = langs.get(f"C{i + 1}")
            if fam in seen:
                continue
            seen[fam] = True
            site = r["capital"]
            kind = ""
            if getattr(self.civ, "cradles", None) and i < len(self.civ.cradles):
                kind = self.civ.cradles[i].get("kind", "")
            religions.append({
                "id": f"religion_{len(religions) + 1}",
                "name": f"The {r['capital']} Rite",
                "domain": KIND_LABEL.get(kind, "the land they hold"),
                "holy_symbol": "—",
                "clergy_title": "Keepers",
                "primary_doctrine": (
                    f"Spoken in [[{r['name']}]], kept at [[{site}]]"
                    + (f" and the high places of [[{range_nm}]]" if range_nm else "")
                    + "."
                ),
                "commandment": "Keep the named places. The rest is the author's.",
                "sacred_site": site,
            })
            if len(religions) >= 3:
                break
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
            "currency_system": "Unspecified — coinage is the author's.",
        }

    def _generate_timeline(self, world_name: str, realms: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        r1 = realms[0]["name"] if realms else "the first realm"
        r2 = realms[1]["name"] if len(realms) > 1 else r1
        powers = list((self.names.get("powers") or {}).values())
        p1 = powers[0] if powers else None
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
        if p1:
            events_now.append({
                "year": "Present",
                "id": "event_present_power",
                "event": f"[[{p1}]] is on the map. Whatever made it is still there.",
                "participants": [p1],
                "location": p1,
                "cause": "A measured magical anomaly persists at this location.",
                "result": "Travel and settlement react to a known exceptional place.",
                "persistent_consequence": "Its origin and political meaning remain an author decision.",
                "canon_status": "generated_suggestion",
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
                "summary": "People settle the sites the climate already favoured.",
                "events": [
                    {"year": "The first cities",
                     "id": "event_first_hearth",
                     "event": (f"[[{realms[0]['name']}]] is founded at "
                               f"[[{realms[0]['capital']}]]"
                               if realms else "The first hearths are lit."),
                     "participants": ([realms[0]["name"]] if realms else ["the first settlers"]),
                     "location": (realms[0]["capital"] if realms else "an unresolved hearth"),
                     "cause": "A high-suitability hearth offers water, food, and defensible access.",
                     "result": "Permanent settlement becomes a political centre.",
                     "persistent_consequence": "Later routes and claims orient around the founding hearth.",
                     "canon_status": "generated_suggestion"},
                ],
            },
            {
                "era": "III. The present",
                "summary": "The map as drawn.",
                "events": events_now,
            },
        ]

    def _generate_author_questions(self, realms: List[Dict[str, Any]],
                                   places: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Expose the consequential choices the simulation must not make."""
        questions: List[Dict[str, Any]] = []
        if realms:
            realm = realms[0]
            questions.append({
                "id": "decision_first_legitimacy",
                "question": f"Why do people accept the rule of {realm['name']} from {realm['capital']}?",
                "why_now": "The terrain explains why the capital matters, but not why authority is legitimate.",
                "related_entities": [realm["id"], realm["capital"]],
                "canon_status": "unresolved",
            })
        if len(realms) > 1:
            questions.append({
                "id": "decision_frontier",
                "question": f"What happened the first time {realms[0]['name']} and {realms[1]['name']} tried to enforce the same frontier?",
                "why_now": "Their measured access and settlement pressures put them in contact; the human outcome is yours.",
                "related_entities": [realms[0]["id"], realms[1]["id"]],
                "canon_status": "unresolved",
            })
        if places:
            questions.append({
                "id": "decision_magic_ownership",
                "question": f"Who is allowed to use {places[0]['name']}, and what proves that right?",
                "why_now": "The generator knows the source, cost, and footprint, but not the culture's moral answer.",
                "related_entities": [places[0]["id"]],
                "canon_status": "unresolved",
            })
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

    def _generate_story_hooks(self, world_name: str,
                              realms: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        hooks = []
        powers = self.names.get("powers") or {}
        power_items = list(powers.items())
        r1 = None
        seats = list(getattr(self.settle, "realm_seats", []) or [])
        if len(seats) > 1:
            mid_lat = (float(seats[0].get("lat", 0)) +
                       float(seats[1].get("lat", 0))) / 2
            mid_lon = (float(seats[0].get("lon", 0)) +
                       float(seats[1].get("lon", 0))) / 2
            nearest = self._nearest_named(mid_lat, mid_lon, "rivers")
            if nearest and nearest["distance_km"] <= 1000:
                r1 = nearest["name"]
        blight = None
        if self.fantasy is not None:
            for i, reg in enumerate(getattr(self.fantasy, "regions", []), 1):
                if reg.get("kind") == "blightland":
                    blight = powers.get(f"P{i}") or reg.get("name")
                    break

        if realms:
            hooks.append({
                "title": f"The heir of {realms[0]['capital']}",
                "category": "Succession",
                "synopsis": (
                    f"The sovereign of [[{realms[0]['name']}]] is dying in "
                    f"[[{realms[0]['capital']}]]. Whoever holds the city holds the "
                    f"{KIND_LABEL.get((getattr(self.civ, 'cradles', [{}]) or [{}])[0].get('kind', ''), 'heartland')}."
                ),
                "factions_involved": f"The court of [[{realms[0]['name']}]]",
                "key_location": realms[0]["capital"],
            })
        if blight and realms:
            hooks.append({
                "title": "The downwind farms",
                "category": "Survival",
                "synopsis": (
                    f"[[{blight}]] is eating farmland belonging to a named realm. "
                    f"The roads into it already die. Someone has to decide whether "
                    f"the capital is abandoned or the waste is fought."
                ),
                "factions_involved": "Whoever still lives on that frontier",
                "key_location": blight,
            })
        if r1 and len(realms) > 1:
            hooks.append({
                "title": f"The {r1} crossing",
                "category": "Border",
                "synopsis": (
                    f"[[{r1}]] is the river the atlas already drew. "
                    f"[[{realms[0]['name']}]] and [[{realms[1]['name']}]] both claim a crossing."
                ),
                "factions_involved": f"[[{realms[0]['name']}]], [[{realms[1]['name']}]]",
                "key_location": r1,
            })
        if power_items:
            pid, pnm = power_items[-1]
            hooks.append({
                "title": f"What sits in {pnm}",
                "category": "Place of power",
                "synopsis": (
                    f"[[{pnm}]] is on the map for a reason the simulation can point to. "
                    f"The dossier lists that reason. The story of who goes there is yours."
                ),
                "factions_involved": "—",
                "key_location": pnm,
            })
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
                    "failure_mode": "Unresolved — define how use goes wrong.",
                    "physical_consequence": reg.get("why") or origin,
                },
                "canon_status": "generated_suggestion",
                "rumored_relic": "—",
            })
        return places
