"""Geologically constrained resource prospectivity.

This module predicts provinces, not proven reserves. Each continuous field asks
whether the simulated tectonic, bedrock, basin, climate and erosion history can
support a deposit family. The readable primary class is only a map shorthand;
all overlapping potentials remain available to the cell inspector and exports.
"""

from __future__ import annotations

import numpy as np

from .sphere import Noise3D, jump_flood_distance, smoothstep
from .surface import BEDROCK_INDEX, SOIL_INDEX
from .tectonics import ARC, COLLIDE, RIFT, SUBDUCT


# key, display name, RGB, interpretation
RESOURCES = [
    ("none", "No dominant mapped prospect", (166, 158, 139),
     "No deposit family clears the map's prospectivity threshold."),
    ("hydrocarbons", "Hydrocarbon basin", (64, 54, 42),
     "Organic-rich sediment, suitable burial, maturity and structural traps."),
    ("coal", "Coal-bearing basin", (114, 100, 80),
     "Productive lowland organic burial preserved in sedimentary ground."),
    ("iron", "Iron province", (165, 72, 55),
     "Ancient shield or strongly weathered iron-rich parent material."),
    ("banded_iron", "Banded iron formation", (122, 46, 62),
     "Chemical marine sediment laid down as the early ocean first oxygenated; "
     "the largest iron deposits a world can have."),
    ("copper", "Copper and base-metal belt", (67, 143, 125),
     "Arc, rift or hydrothermal systems that concentrate base metals."),
    ("precious", "Precious-metal province", (205, 167, 65),
     "Orogenic, volcanic and reworked placer settings favourable to gold-group deposits."),
    ("evaporites", "Salt and evaporite basin", (223, 205, 170),
     "Dry enclosed sedimentary basin favourable to salt, potash or gypsum."),
    ("strategic", "Strategic-mineral province", (107, 75, 138),
     "Rift, alkaline, pegmatitic or old-crust setting favourable to uncommon elements."),
    # Keep this deliberately far from iron's rust-red. The dashboard can now
    # isolate either class, but a readable all-resources sheet should not make
    # readers compare two nearly identical orange-brown swatches.
    ("geothermal", "Geothermal province", (210, 70, 157),
     "Young volcanic or rift heat source near permeable ground."),
    # The families a modern-day map is read for. They were added after the
    # nine above, at the end, so every older class keeps its number and its
    # own potential field to the byte; only which family leads a cell moves.
    ("uranium", "Uranium province", (184, 214, 52),
     "Fertile granite, sandstone fed by granite uplands, or a basin laid on old shield."),
    ("lithium", "Lithium brine and pegmatite", (110, 196, 222),
     "Closed dry salt basins beside volcanic uplands, and pegmatite in old granite crust."),
    ("rare_earths", "Rare-earth province", (54, 84, 178),
     "Carbonatite and alkaline intrusions of rifts and mantle plumes in thick old crust."),
    ("bauxite", "Bauxite laterite", (226, 150, 120),
     "Aluminium ore left by deep tropical weathering of stable, well-drained ground."),
    ("phosphate", "Phosphate province", (88, 129, 32),
     "Marine sediment on a coast where cold, nutrient-rich water wells up."),
    ("diamonds", "Diamond province", (200, 232, 244),
     "Kimberlite country: cratons older than about 2.4 billion years, far from active margins."),
    ("offshore_hydrocarbons", "Offshore oil and gas", (232, 120, 30),
     "Shelf sea over continental crust fed by a sedimentary basin, a rift or a great delta."),
]

RESOURCE_INDEX = {row[0]: index for index, row in enumerate(RESOURCES)}
RESOURCE_NAMES = [row[1] for row in RESOURCES]
RESOURCE_COLORS = np.asarray([row[2] for row in RESOURCES], dtype=np.uint8)
RESOURCE_KEYS = [row[0] for row in RESOURCES[1:]]

#: The deposit families "metal-rich mountains" (``resource_mountain_bias``)
#: enriches. Banded iron is not one of them: it is a marine sediment of the
#: early oxygenating ocean, not a mountain-belt ore.
MOUNTAIN_METALS = ("iron", "copper", "precious", "strategic")
#: The families that drew people before industry. Settlement placement reads
#: ``development_potential`` from these alone: nobody founded a town for
#: uranium or bauxite before they had a use for it, and the modern families
#: must not move a world's towns.
PREINDUSTRIAL_KEYS = ("hydrocarbons", "coal", "iron", "banded_iron", "copper", "precious",
                      "evaporites", "strategic", "geothermal")
#: The one family that lies under the sea: the continental shelf, shallower
#: than this over continental crust (world/deposits.py ``SHELF_DEPTH_M``).
OFFSHORE_KEYS = ("offshore_hydrocarbons",)
SHELF_DEPTH_M = 350.0
#: Rare-earth carbonatites follow continental rifts and mantle plumes
#: (Bayan Obo, Mountain Pass, the Kola alkaline province, Mount Weld) within
#: a few hundred kilometres.
ALKALINE_REACH_KM = 450.0
#: How much colder than its latitude a sea must run to have laid a phosphate
#: province beside it, in degrees C. A degree and a half is where fisheries
#: count water as upwelled (world/marine.py), but the great phosphorites lie
#: only beside the strongest cold coasts, the cores of the Humboldt, Benguela
#: and north-west African upwellings, four to eight degrees below the open
#: sea; at a degree and a half the family led 3-4% of a world's land.
PHOSPHATE_UPWELLING_C = -4.5
#: The modern strategic families that are mapped by their own name where they
#: are strong. A salar's brine or a carbonatite is the reason such ground is
#: prospected, though the same ground is salt, copper or gold country too: on
#: the readable class each of them counts for 1 / :data:`LEAD_SHARE` of its
#: potential wherever that potential is at least its core floor here. Below
#: the floor it competes as itself, so it never takes over a belt it only
#: tints. Lithium's floor is the strong line every family shares, which on
#: generated worlds is the salt pans and nothing else; rare earths' is higher,
#: the ground within about 150 km of a rift or plume (the carbonatite cores),
#: since the alkaline halo spreads 450 km into old crust.
STRATEGIC_CORES = {"lithium": 0.42, "rare_earths": 0.5}
LEAD_SHARE = 0.6
#: The modern families' reaches are measured on a grid at most this wide.
REACH_WIDTH = 720
#: How far from a convergent plate boundary the enrichment reaches. The ore
#: belts of mountains (porphyry copper, orogenic gold, tin granites) follow
#: subduction and collision belts and their fold-and-thrust country, within a
#: few hundred kilometres of the plate edge (the Andes, the Alps-Zagros).
OROGEN_REACH_KM = 450.0


def orogen_enrichment(bias, convergent_km, orogen):
    """The metal-rich mountains multiplier: ``1 + bias`` in mapped fold belts
    and beside convergent boundaries, fading to 1 by :data:`OROGEN_REACH_KM`.

    Keyed to the saved plates, not to height: a plateau or an old craton
    raised high far from any convergence is not mountain-belt ore country.
    ``convergent_km`` is the distance to the nearest collision, subduction or
    arc boundary; ``orogen`` marks young-orogen bedrock. Resource potentials
    and deposit placement both use it, so the two layers agree.
    """
    belt = np.maximum(smoothstep(OROGEN_REACH_KM, 0.15 * OROGEN_REACH_KM, convergent_km),
                      np.asarray(orogen, dtype=float))
    return 1.0 + float(np.clip(bias, 0.0, 2.0)) * belt


def primary_classes(potentials, land, minimum, keys=None):
    """The readable class, the strongest land potential and the land
    family count, from every family's potential (or only ``keys``').

    On land the class is the strongest land family; on the shelf sea it is
    offshore oil and gas where that clears ``minimum``. Ties go to the
    earlier family, so an older class keeps every cell no new family beats.
    Lithium and rare earths lead their own cores (:data:`STRATEGIC_CORES`).
    """
    land = np.asarray(land, dtype=bool)
    keys = RESOURCE_KEYS if keys is None else keys
    onshore = [key for key in keys if key not in OFFSHORE_KEYS]
    stack = np.stack([np.asarray(potentials[key], dtype=float) for key in onshore])
    prospectivity = stack.max(axis=0)
    rank = stack.copy()
    for row, key in enumerate(onshore):
        if key in STRATEGIC_CORES:
            core = stack[row] >= STRATEGIC_CORES[key]
            rank[row] = np.where(core, stack[row] / LEAD_SHARE, stack[row])
    primary = np.asarray([RESOURCE_INDEX[key] for key in onshore],
                         dtype=np.int16)[np.argmax(rank, axis=0)]
    primary[(~land) | (prospectivity < minimum)] = RESOURCE_INDEX["none"]
    for key in (key for key in OFFSHORE_KEYS if key in keys):
        sea = np.asarray(potentials[key], dtype=float)
        primary[(~land) & (sea >= minimum)] = RESOURCE_INDEX[key]
    diversity = np.where(land, (stack >= 0.42).sum(axis=0), 0).astype(np.int16)
    return primary, np.where(land, prospectivity, 0.0), diversity


class GeologicalResources:
    """Derive overlapping deposit-family potentials and primary provinces."""

    def __init__(self, grid, cfg, elevation, land, tectonics, climate,
                 hydrology, surface, glaciation=None):
        self.g = grid
        self.cfg = cfg
        self.elevation = np.asarray(elevation, dtype=float)
        self.land = np.asarray(land, dtype=bool)
        self.tectonics = tectonics
        self.climate = climate
        self.hydrology = hydrology
        self.surface = surface
        self.glaciation = glaciation
        self.noise = Noise3D(int(cfg.seed) + 99173)

    def _texture(self, offset, frequency=6.5, *, shelf=None):
        """Sample only where the prospectivity uses this texture.

        Every onshore result is masked to land. The only intermediate
        onshore value used to find an offshore setting is also read on
        land (the basins that feed the shelf). The offshore term multiplies
        by its existing shelf mask before it applies the texture.
        """
        if shelf is None:
            mask, points = self._land_texture
        else:
            mask, points = shelf, self.g.xyz[shelf]
        if not points.size:
            return np.ones(self.land.shape)
        value = self.noise.fbm(
            points, octaves=4, freq=frequency, lacunarity=2.03,
            gain=0.50, offset=float(offset))
        value = np.clip(0.82 + 0.24 * value, 0.58, 1.08)
        if mask is None:
            return value
        texture = np.ones(self.land.shape)
        texture[mask] = value
        return texture

    def _distance(self, mask):
        return jump_flood_distance(self.g, np.asarray(mask, dtype=bool))[0]

    def _interior_basin_influence(self):
        """Continuous footprint of generated inland/palaeo-sedimentary basins."""
        influence = np.zeros(self.land.shape, dtype=float)
        for basin in getattr(self.tectonics, "interior_basins", []) or []:
            try:
                lat = np.deg2rad(float(basin["lat"]))
                lon = np.deg2rad(float(basin["lon"]))
                centre = np.array([
                    np.cos(lat) * np.cos(lon),
                    np.cos(lat) * np.sin(lon),
                    np.sin(lat),
                ])
                distance = np.arccos(np.clip(
                    np.einsum("ijk,k->ij", self.g.xyz, centre), -1.0, 1.0)
                ) * self.g.radius_km
                radius = max(float(basin.get("radius_km", 700.0)), 80.0)
                influence = np.maximum(
                    influence, np.exp(-((distance / (radius * 1.25)) ** 2)))
            except (KeyError, TypeError, ValueError):
                continue
        return influence

    def _plume_cells(self):
        """Cells over a mantle plume: each hotspot's root and the young end
        of its chain (the older links have drifted off the plume)."""
        mask = np.zeros(self.land.shape, dtype=bool)
        flat = self.g.xyz.reshape(-1, 3)
        for hotspot in getattr(self.tectonics, "hotspots", []) or []:
            points = [hotspot.get("root")]
            points += [pos for pos, age in hotspot.get("chain", []) if float(age) <= 0.35]
            for point in points:
                try:
                    vector = np.asarray(point, dtype=float).reshape(3)
                except (TypeError, ValueError):
                    continue
                mask.flat[int(np.argmax(flat @ vector))] = True
        return mask

    def _reach(self, mask, km):
        """1 on ``mask``, fading to 0 by ``km`` from it (0 everywhere when
        the mask is empty)."""
        return smoothstep(km, 0.15 * km, self._coarse_distance(mask))

    def _coarse_distance(self, mask):
        """Km to the nearest True cell, measured on a grid at most
        :data:`REACH_WIDTH` wide: the reaches are hundreds of kilometres,
        and a 2880-wide world would spend seconds on each at full size."""
        mask = np.asarray(mask, dtype=bool)
        if not mask.any():
            return np.full(mask.shape, np.pi * float(self.g.radius_km))
        if mask.shape[1] <= REACH_WIDTH or getattr(self.g, "plane", False):
            # A flat world's plane measures its own distances at any size.
            return self._distance(mask)
        from .deposits import distance_km
        return distance_km(mask, float(self.g.radius_km), REACH_WIDTH)

    def _modern(self, *, sedimentary, carbonate, shield, orogen, volcanic, rift,
                palaeo_basin, btype, active_distance, stable_basin, age, precip,
                temperature, drainage, dry, enclosed, lowland, hydrocarbons):
        """The families a modern-day map is read for (the last seven classes).

        Each is a setting a geologist would name, built from the same saved
        ground as the nine above; none of them reads or changes those.
        """
        L = self.land
        continental = L & (np.asarray(self.surface.bedrock_id, dtype=np.int16)
                           == BEDROCK_INDEX["continental"])
        felsic = np.clip(1.0 * shield + 0.85 * continental + 0.7 * orogen, 0.0, 1.0)
        old_crust = smoothstep(500.0, 1800.0, age)

        # Uranium. Granite that fractionated far enough to hold it (Erzgebirge,
        # Rossing); sandstone the granite uplands drained into, where oxidised
        # groundwater dropped it at a roll front (Colorado Plateau, Chu-Sarysu);
        # and a basin laid straight on old shield, where it gathers at the
        # unconformity (Athabasca, Alligator Rivers).
        felsic_source = self._reach(L & (shield | orogen | continental), 380.0)
        shield_near = self._reach(L & shield, 260.0)
        basin = np.clip(sedimentary + 0.7 * palaeo_basin, 0.0, 1.0)
        # Fertile granite is the late, fractionated kind: a collision belt's
        # or the old crust beside a mountain front, not every granite.
        collision_reach = self._reach(np.isin(btype, (COLLIDE,)), 600.0)
        granite = felsic * old_crust * np.maximum(orogen, collision_reach)
        sandstone = basin * felsic_source * (0.4 + 0.6 * dry) * lowland
        unconformity = basin * shield_near * smoothstep(1200.0, 2200.0, age)
        uranium = np.maximum.reduce([0.6 * granite, 0.75 * sandstone, 0.95 * unconformity]) \
            * self._texture(211.0, 7.4)

        # Lithium. Brine under the salt flats of closed dry basins with young
        # felsic volcanoes upstream (the Atacama, Uyuni, Hombre Muerto), and
        # spodumene pegmatite in old granite crust (Greenbushes, Pilgangoora).
        volcanic_upland = self._reach(np.isin(btype, (ARC, SUBDUCT)) | (L & volcanic), 750.0)
        pan = np.clip(np.asarray(enclosed, dtype=float), 0.0, 1.0)
        # Beside volcanic uplands a salar's brine is lithium's first; the
        # salt crust is the evaporite family's.
        salar = np.maximum(pan, 0.6 * self._reach(L & (pan > 0.2), 120.0)) \
            * dry * (0.55 + 0.65 * volcanic_upland)
        pegmatite = np.clip(0.34 * shield * smoothstep(1800.0, 2700.0, age)
                            + 0.3 * orogen * old_crust * collision_reach, 0.0, 1.0)
        lithium = np.maximum(salar, pegmatite) * self._texture(227.0, 8.6)

        # Rare earths: carbonatite and alkaline intrusions. They rise where a
        # continent is stretched or a plume heats its base, and are biggest in
        # thick old crust.
        rift_reach = self._reach(L & ((btype == RIFT) | rift), ALKALINE_REACH_KM)
        plume_reach = self._reach(self._plume_cells(), ALKALINE_REACH_KM)
        flood = np.clip(np.asarray(getattr(self.tectonics, "igneous_province_intensity",
                                           np.zeros(L.shape)), dtype=float) / 0.6, 0.0, 1.0)
        alkaline = np.maximum.reduce([rift_reach, 0.9 * plume_reach, 0.7 * flood])
        thick_old = np.clip(shield + 0.75 * continental, 0.0, 1.0) * (0.45 + 0.55 * old_crust)
        rare_earths = alkaline * thick_old * (0.6 + 0.4 * stable_basin) \
            * self._texture(239.0, 9.2)

        # Bauxite: what is left when deep tropical weathering has carried off
        # everything but aluminium and iron. It needs hot, wet, well-drained
        # ground that has lain still for millions of years (the Guinea and
        # Darling Range plateaus, Weipa); young or steep ground never lets it
        # form.
        tropical = smoothstep(19.0, 25.0, temperature) * smoothstep(1000.0, 1800.0, precip)
        soil = getattr(self.surface, "soil_id", None)
        laterite = (np.asarray(soil, dtype=np.int16) == SOIL_INDEX["laterite"]) \
            if soil is not None else np.zeros(L.shape, dtype=bool)
        bauxite = tropical * (0.6 + 0.4 * laterite) * smoothstep(40.0, 250.0, age) \
            * smoothstep(150.0, 550.0, active_distance) \
            * smoothstep(1700.0, 500.0, self.elevation) \
            * np.clip(0.6 + 0.4 * drainage, 0.0, 1.0) \
            * np.clip(felsic + 0.8 * rift + 0.6 * sedimentary, 0.0, 1.0) \
            * self._texture(251.0, 7.8) / 0.9

        # Phosphate: marine sediment laid where cold upwelling water fed the
        # shelf with phosphorus (Morocco's Khouribga, the Phosphoria, Peru's
        # Sechura). The saved sea's strongest cold coasts (see
        # :data:`PHOSPHATE_UPWELLING_C`) stand in for the old one.
        sst_anomaly = getattr(self.climate, "sst_anomaly", None)
        sst_anomaly = (np.asarray(sst_anomaly, dtype=float) if sst_anomaly is not None
                       else np.zeros(L.shape))
        upwelling_sea = (~L) & (self._coarse_distance(L) <= 260.0) \
            & (sst_anomaly <= PHOSPHATE_UPWELLING_C) & (self.elevation > -3000.0)
        marine_sediment = np.clip(0.75 * sedimentary + 0.9 * carbonate + 0.45 * palaeo_basin,
                                  0.0, 1.0)
        phosphate = 0.85 * marine_sediment * self._reach(upwelling_sea, 160.0) \
            * smoothstep(700.0, 60.0, self.elevation) * self._texture(263.0, 6.6)

        # Diamonds: kimberlite pipes punch through only the oldest, coldest,
        # thickest keels of cratons (Clifford's rule: Kimberley, Jwaneng,
        # Mir, Ekati), far from any active plate edge.
        diamonds = 0.8 * smoothstep(2300.0, 2800.0, age) \
            * np.clip(shield + 0.5 * continental, 0.0, 1.0) \
            * smoothstep(350.0, 1100.0, active_distance) * self._texture(277.0, 8.8)

        # Offshore oil and gas: the shelf sea over continental crust, filled
        # by sediment shed from a basin on the land beside it or laid in a
        # rift beneath it (Campos, the North Sea), or by a great delta (the
        # Niger, the Mississippi).
        crust = getattr(self.tectonics, "continental_mask", None)
        crust = np.asarray(crust, dtype=bool) if crust is not None \
            else np.ones(L.shape, dtype=bool)
        shelf = (~L) & (self.elevation < 0.0) & (self.elevation > -SHELF_DEPTH_M) & crust
        fed = self._reach(L & (hydrocarbons >= 0.25), 320.0)
        passive = smoothstep(200.0, 700.0, active_distance)
        coast_land = L & (self.g.neighbors8(L.astype(np.int8)).min(axis=0) == 0)
        great_rivers = coast_land & (np.asarray(self.hydrology.drainage_km2, dtype=float)
                                     >= 4.0 * float(self.cfg.major_river_threshold_km2))
        offshore = shelf * np.maximum.reduce([
            fed * (0.55 + 0.45 * passive),
            0.8 * self._reach(btype == RIFT, 320.0),
            0.85 * self._reach(great_rivers, 380.0)]) * self._texture(289.0, 5.6, shelf=shelf)

        return {
            "uranium": uranium,
            "lithium": lithium,
            "rare_earths": rare_earths,
            "bauxite": bauxite,
            "phosphate": phosphate,
            "diamonds": diamonds,
            "offshore_hydrocarbons": offshore,
        }

    def _empty(self):
        shape = self.land.shape
        self.potentials = {
            key: np.zeros(shape, dtype=float) for key in RESOURCE_KEYS}
        for key, value in self.potentials.items():
            setattr(self, f"{key}_potential", value)
        self.primary_id = np.zeros(shape, dtype=np.int16)
        self.prospectivity = np.zeros(shape, dtype=float)
        self.early_primary_id = self.primary_id
        self.early_prospectivity = self.prospectivity
        self.diversity = np.zeros(shape, dtype=np.int16)
        self.development_potential = np.zeros(shape, dtype=float)
        self.summary = {
            "enabled": False,
            "model": "geological prospectivity, not proven reserves",
            "high_prospectivity_land_share": 0.0,
            "primary_land_shares": {},
        }
        return self

    def _derive(self):
        L = self.land
        bedrock = np.asarray(self.surface.bedrock_id, dtype=np.int16)
        age = np.asarray(self.surface.crust_age_myr, dtype=float)
        rockiness = np.asarray(self.surface.rockiness, dtype=float)
        organic = np.asarray(self.surface.organic_carbon, dtype=float)
        drainage = np.asarray(self.surface.drainage, dtype=float)
        precip = np.asarray(self.climate.precip_annual, dtype=float)
        temperature = np.asarray(self.climate.temp_annual, dtype=float)

        sedimentary = bedrock == BEDROCK_INDEX["sedimentary_basin"]
        carbonate = bedrock == BEDROCK_INDEX["carbonate_platform"]
        shield = bedrock == BEDROCK_INDEX["ancient_shield"]
        orogen = bedrock == BEDROCK_INDEX["young_orogen"]
        volcanic = bedrock == BEDROCK_INDEX["volcanic_arc"]
        rift = bedrock == BEDROCK_INDEX["rift_basalt"]
        palaeo_basin = self._interior_basin_influence()

        btype = np.asarray(
            getattr(self.tectonics, "btype", np.zeros(L.shape)), dtype=np.int16)
        active_distance = self._distance(
            L & np.isin(btype, (ARC, SUBDUCT, RIFT, COLLIDE)))
        volcanic_distance = self._distance(
            L & (np.isin(btype, (ARC, SUBDUCT, RIFT)) | volcanic | rift))
        hydrothermal = smoothstep(420.0, 20.0, volcanic_distance)
        stable_basin = smoothstep(260.0, 950.0, active_distance)

        burial = np.clip(
            0.72 * sedimentary + 0.52 * carbonate + 0.68 * palaeo_basin,
            0.0, 1.0)
        maturity = (
            smoothstep(35.0, 260.0, age)
            * smoothstep(1800.0, 720.0, age)
        )
        organic_source = np.clip(0.32 + 0.46 * organic
                                 + 0.22 * smoothstep(350.0, 1450.0, precip),
                                 0.0, 1.0)
        structural_traps = self._texture(11.0, 5.2)
        hydrocarbons = (
            burial * (0.32 + 0.68 * maturity) * organic_source
            * (0.58 + 0.42 * stable_basin) * structural_traps
        )

        lowland = smoothstep(1350.0, 80.0, self.elevation)
        productive = (
            smoothstep(350.0, 1500.0, precip)
            * smoothstep(2.0, 23.0, temperature)
            * smoothstep(34.0, 25.0, temperature)
        )
        coal = (
            np.clip(0.78 * sedimentary + 0.55 * palaeo_basin, 0.0, 1.0)
            * productive * lowland * (0.50 + 0.50 * organic)
            * self._texture(29.0, 7.0)
        )

        deep_age = smoothstep(850.0, 2600.0, age)
        weathered_iron = smoothstep(17.0, 29.0, temperature) \
            * smoothstep(600.0, 1900.0, precip)
        iron = (
            np.clip(0.92 * shield + 0.28 * weathered_iron, 0.0, 1.0)
            * (0.48 + 0.52 * deep_age)
            * (0.62 + 0.38 * rockiness)
            * self._texture(47.0, 6.2)
        )

        # Banded iron formation.
        #
        # These were folded into the shield term above, which loses what makes
        # them different: they are not weathered rock and not a magmatic
        # concentration. They are a chemical *sediment*, precipitated out of an
        # anoxic iron-rich ocean during the interval when free oxygen first
        # appeared — and they stop, permanently, once it has. Every world-class
        # iron district on Earth is one: Hamersley, Transvaal, Minas Gerais,
        # Krivoy Rog, the Mesabi Range.
        #
        # So the gate is *age*, not climate. The window is a genuine
        # geochemical event rather than a preference, which is why it reads
        # from an explicit configured age rather than a tuned constant. A world
        # whose crust is all young simply has none, and that is the right
        # answer for it.
        oxidation = np.exp(-(
            ((age - float(self.cfg.banded_iron_peak_age_myr))
             / max(float(self.cfg.banded_iron_window_myr), 1.0)) ** 2))
        # Marine chemical sediment, so it accumulates on the drowned margins
        # and shallow interiors of a craton rather than its uplifted core.
        cratonic_shelf = np.clip(
            0.72 * shield + 0.46 * sedimentary + 0.38 * palaeo_basin, 0.0, 1.0)
        banded_iron = (
            oxidation * cratonic_shelf
            * (0.55 + 0.45 * stable_basin)
            * smoothstep(2600.0, 300.0, self.elevation)
            * self._texture(59.0, 5.4)
        )

        copper = (
            np.clip(0.88 * hydrothermal + 0.62 * volcanic + 0.50 * rift,
                    0.0, 1.0)
            * (0.54 + 0.46 * self._texture(71.0, 8.0))
        )

        glacial_rework = np.asarray(
            getattr(self.glaciation, "erosion_m", np.zeros(L.shape)),
            dtype=float)
        glacial_rework = smoothstep(12.0, 110.0, glacial_rework)
        river_rework = smoothstep(
            float(self.cfg.river_threshold_km2) * 1.5,
            float(self.cfg.major_river_threshold_km2),
            np.asarray(self.hydrology.drainage_km2, dtype=float))
        precious = (
            np.clip(0.58 * orogen + 0.62 * hydrothermal + 0.24 * shield,
                    0.0, 1.0)
            * (0.50 + 0.50 * self._texture(103.0, 9.5))
        )
        precious = np.maximum(
            precious,
            (0.44 * shield + 0.36 * hydrothermal)
            * np.maximum(glacial_rework, river_rework) * 0.82)

        dry = smoothstep(1.0, 0.28, np.asarray(self.surface.aridity, dtype=float)) \
            if hasattr(self.surface, "aridity") else smoothstep(500.0, 80.0, precip)
        enclosed = np.asarray(
            getattr(self.hydrology, "salt_pan", np.zeros(L.shape)), dtype=float)
        evaporites = (
            np.clip(0.70 * sedimentary + 0.48 * carbonate
                    + 0.62 * palaeo_basin, 0.0, 1.0)
            * np.clip(0.24 + 0.76 * dry + 0.45 * enclosed, 0.0, 1.0)
            * lowland * self._texture(137.0, 5.7)
        )

        crust_transition = shield * smoothstep(650.0, 80.0, active_distance)
        strategic = (
            np.clip(0.58 * rift + 0.46 * volcanic + 0.38 * crust_transition,
                    0.0, 1.0)
            * (0.48 + 0.52 * self._texture(173.0, 10.0))
        )
        permeability = np.clip(0.45 + 0.35 * drainage + 0.20 * rockiness,
                               0.0, 1.0)
        geothermal = np.clip(
            hydrothermal * permeability * (0.58 + 0.42 * volcanic), 0.0, 1.0)

        # A world built from a Deep Time era keeps the ore belts its crust's
        # past left in it: arcs that went quiet, collisions worn down, rifts
        # that failed, plumes that moved on. Their ground is no longer at a
        # boundary, so nothing above sees it; the history does.
        relict = self._relict_belts()
        if relict:
            grain = 0.54 + 0.46 * self._texture(191.0, 8.0)
            copper = np.maximum(copper, np.maximum(
                0.82 * relict["arc"], 0.62 * relict["rift"]) * grain)
            precious = np.maximum(precious, np.maximum(
                0.78 * relict["collision"], 0.6 * relict["suture"]) * grain)
            strategic = np.maximum(strategic, 0.6 * relict["plume"] * grain)

        abundance = float(np.clip(self.cfg.resource_abundance, 0.1, 3.0))
        values = {
            "hydrocarbons": hydrocarbons,
            "coal": coal,
            "iron": iron,
            "banded_iron": banded_iron,
            "copper": copper,
            "precious": precious,
            "evaporites": evaporites,
            "strategic": strategic,
            "geothermal": geothermal,
        }
        values.update(self._modern(
            sedimentary=sedimentary, carbonate=carbonate, shield=shield, orogen=orogen,
            volcanic=volcanic, rift=rift, palaeo_basin=palaeo_basin, btype=btype,
            active_distance=active_distance, stable_basin=stable_basin, age=age,
            precip=precip, temperature=temperature, drainage=drainage, dry=dry,
            enclosed=enclosed, lowland=lowland, hydrocarbons=hydrocarbons))
        bias = float(self.cfg.resource_mountain_bias)
        if bias > 0:
            enrichment = orogen_enrichment(
                bias, self._distance(np.isin(btype, (ARC, SUBDUCT, COLLIDE))), orogen)
            for key in MOUNTAIN_METALS:
                values[key] = values[key] * enrichment
        self.potentials = {
            key: np.where(~L if key in OFFSHORE_KEYS else L,
                          np.clip(value * abundance, 0.0, 1.0), 0.0)
            for key, value in values.items()
        }
        for key, value in self.potentials.items():
            setattr(self, f"{key}_potential", value)
        minimum = float(self.cfg.resource_min_prospectivity)
        self.primary_id, self.prospectivity, self.diversity = primary_classes(
            self.potentials, L, minimum)
        # What a town's early market knew of the ground under it
        # (world/markets.py reads it from the settlement record).
        self.early_primary_id, self.early_prospectivity, _ = primary_classes(
            self.potentials, L, minimum, PREINDUSTRIAL_KEYS)
        # A modest extractability proxy for settlement: a rich deposit in
        # nearly bare high mountains is less development-ready than the same
        # geology in reachable ground. Read from the families that drew
        # people before industry (:data:`PREINDUSTRIAL_KEYS`).
        early = np.stack([self.potentials[key] for key in PREINDUSTRIAL_KEYS]).max(axis=0)
        self.development_potential = np.where(
            L, early * (0.72 + 0.28 * (1.0 - rockiness)), 0.0)

    def _relict_belts(self):
        """The ore belts of the Deep Time era this world was built from
        (world/geologic_history.py ORE_BELTS) over its continents, as 0..1;
        none for any other world."""
        mask = getattr(self.tectonics, "foundation_event_mask", None)
        if mask is None:
            return {}
        from .geologic_history import ore_belts
        continental = np.asarray(getattr(self.tectonics, "continental_mask", self.land), dtype=bool)
        return {key: belt.astype(float) for key, belt in
                ore_belts(mask, continental & self.land).items()}

    def _summarize(self):
        area = np.asarray(self.g.cell_area_km2, dtype=float)
        land_area = float(area[self.land].sum())
        shares = {}
        for index, name in enumerate(RESOURCE_NAMES[1:], 1):
            shares[name] = round(float(
                area[self.land & (self.primary_id == index)].sum()
                / max(land_area, 1.0)), 5)
        self.summary = {
            "enabled": True,
            "model": "geological prospectivity, not proven reserves",
            "high_prospectivity_land_share": round(float(
                area[self.land & (self.prospectivity >= 0.62)].sum()
                / max(land_area, 1.0)), 5),
            "primary_land_shares": shares,
            "offshore_prospect_km2": round(float(area[
                ~self.land & (self.primary_id == RESOURCE_INDEX["offshore_hydrocarbons"])].sum())),
        }

    def run(self):
        if not bool(getattr(self.cfg, "resource_model_enabled", True)):
            return self._empty()
        self._land_texture = ((None, self.g.xyz) if self.land.all()
                              else (self.land, self.g.xyz[self.land]))
        try:
            self._derive()
        finally:
            del self._land_texture
        self._summarize()
        return self
