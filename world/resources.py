"""Geologically constrained resource prospectivity.

This module predicts provinces, not proven reserves. Each continuous field asks
whether the simulated tectonic, bedrock, basin, climate and erosion history can
support a deposit family. The readable primary class is only a map shorthand;
all overlapping potentials remain available to the cell inspector and exports.
"""

from __future__ import annotations

import numpy as np

from .sphere import Noise3D, jump_flood_distance, smoothstep
from .surface import BEDROCK_INDEX
from .tectonics import ARC, COLLIDE, RIFT, SUBDUCT


# key, display name, RGB, interpretation
RESOURCES = [
    ("none", "No dominant mapped prospect", (166, 158, 139),
     "No deposit family clears the map's prospectivity threshold."),
    ("hydrocarbons", "Hydrocarbon basin", (76, 69, 58),
     "Organic-rich sediment, suitable burial, maturity and structural traps."),
    ("coal", "Coal-bearing basin", (106, 91, 72),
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
    ("strategic", "Strategic-mineral province", (117, 89, 151),
     "Rift, alkaline, pegmatitic or old-crust setting favourable to uncommon elements."),
    # Keep this deliberately far from iron's rust-red. The dashboard can now
    # isolate either class, but a readable all-resources sheet should not make
    # readers compare two nearly identical orange-brown swatches.
    ("geothermal", "Geothermal province", (210, 70, 157),
     "Young volcanic or rift heat source near permeable ground."),
]

RESOURCE_INDEX = {row[0]: index for index, row in enumerate(RESOURCES)}
RESOURCE_NAMES = [row[1] for row in RESOURCES]
RESOURCE_COLORS = np.asarray([row[2] for row in RESOURCES], dtype=np.uint8)
RESOURCE_KEYS = [row[0] for row in RESOURCES[1:]]

#: The deposit families "metal-rich mountains" (``resource_mountain_bias``)
#: enriches. Banded iron is not one of them: it is a marine sediment of the
#: early oxygenating ocean, not a mountain-belt ore.
MOUNTAIN_METALS = ("iron", "copper", "precious", "strategic")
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

    def _texture(self, offset, frequency=6.5):
        value = self.noise.fbm(
            self.g.xyz, octaves=4, freq=frequency, lacunarity=2.03,
            gain=0.50, offset=float(offset))
        return np.clip(0.82 + 0.24 * value, 0.58, 1.08)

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

    def _empty(self):
        shape = self.land.shape
        self.potentials = {
            key: np.zeros(shape, dtype=float) for key in RESOURCE_KEYS}
        for key, value in self.potentials.items():
            setattr(self, f"{key}_potential", value)
        self.primary_id = np.zeros(shape, dtype=np.int16)
        self.prospectivity = np.zeros(shape, dtype=float)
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
        bias = float(self.cfg.resource_mountain_bias)
        if bias > 0:
            enrichment = orogen_enrichment(
                bias, self._distance(np.isin(btype, (ARC, SUBDUCT, COLLIDE))), orogen)
            for key in MOUNTAIN_METALS:
                values[key] = values[key] * enrichment
        self.potentials = {
            key: np.where(L, np.clip(value * abundance, 0.0, 1.0), 0.0)
            for key, value in values.items()
        }
        for key, value in self.potentials.items():
            setattr(self, f"{key}_potential", value)

        stack = np.stack([self.potentials[key] for key in RESOURCE_KEYS])
        prospectivity = stack.max(axis=0)
        primary = np.argmax(stack, axis=0).astype(np.int16) + 1
        minimum = float(self.cfg.resource_min_prospectivity)
        primary[(~L) | (prospectivity < minimum)] = RESOURCE_INDEX["none"]
        self.primary_id = primary
        self.prospectivity = np.where(L, prospectivity, 0.0)
        self.diversity = np.where(L, (stack >= 0.42).sum(axis=0), 0).astype(np.int16)
        # A modest extractability proxy for settlement: a rich deposit in
        # nearly bare high mountains is less development-ready than the same
        # geology in reachable ground.
        self.development_potential = np.where(
            L, self.prospectivity * (0.72 + 0.28 * (1.0 - rockiness)), 0.0)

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
        }

    def run(self):
        if not bool(getattr(self.cfg, "resource_model_enabled", True)):
            return self._empty()
        self._derive()
        self._summarize()
        return self
