"""Bedrock and soil profiles derived from the simulated physical world.

This layer deliberately sits after climate, hydrology, and biome classification:
soil is not a random texture. Parent material comes from tectonic setting and
crustal age; depth and rockiness respond to relief and erosion; drainage and
organic matter respond to water and temperature; rivers, volcanic ground, and
wetlands deposit distinctive young material on top.

The model is a worldbuilding-scale pedology, not a chemical soil solver. Its
continuous fields are kept alongside the readable classes so settlement and
future resource models can use measurements instead of category names.
"""

from __future__ import annotations

import hashlib
from types import SimpleNamespace

import numpy as np

from .biomes import BIOME_INDEX
from .progress import checkpoint
from .read_cache import ReadCache
from .sphere import Noise3D, jump_flood_distance, smoothstep
from .tectonics import ARC, COLLIDE, RIDGE, RIFT, SUBDUCT


# Only detached profile outputs survive a world. Keys cover the actual point
# inputs (including noise permutation), never a world's name or revision.
_PROFILE_READINGS = ReadCache(32 * 1024 * 1024, max_entries=4096)
_PROFILE_OUTPUTS = ("soil_id", "soil_depth_m", "fertility", "rockiness",
                    "drainage", "organic_carbon")


# key, display name, RGB, short interpretation
BEDROCKS = [
    ("water", "Submerged substrate", (47, 83, 112), "Below present sea level."),
    ("ancient_shield", "Ancient crystalline shield", (111, 103, 111),
     "Old, resistant continental interior with commonly thin rocky cover."),
    ("sedimentary_basin", "Sedimentary basin", (181, 157, 112),
     "Low-relief continental basin accumulating layered sediment."),
    ("continental", "Continental crystalline rock", (151, 137, 123),
     "Mixed felsic continental basement away from a diagnostic setting."),
    ("young_orogen", "Young orogenic rock", (126, 112, 102),
     "Recently uplifted and faulted mountain-belt material."),
    ("volcanic_arc", "Volcanic arc or hotspot rock", (113, 78, 70),
     "Young volcanic parent material around arcs and hotspot provinces."),
    ("rift_basalt", "Rift basalt", (82, 91, 91),
     "Mafic rock emplaced along an active continental rift."),
    ("carbonate_platform", "Carbonate platform", (210, 205, 174),
     "Warm, low coastal platform dominated by carbonate sediment."),
    ("flood_basalt", "Flood basalt province", (78, 66, 74),
     "Stacked plateau basalt from a plume head; deep, fertile, mineral-rich."),
]

SOILS = [
    ("water", "No terrestrial soil", (53, 94, 132), "Open water or standing water."),
    ("rocky", "Shallow rocky soil", (137, 132, 128),
     "Thin, stony cover over exposed or resistant bedrock."),
    ("brown_earth", "Brown forest soil", (133, 92, 57),
     "Moderately weathered soil with balanced moisture and fertility."),
    ("podzol", "Acidic podzol", (167, 149, 130),
     "Leached, often thin soil beneath cool coniferous vegetation."),
    ("black_earth", "Black grassland soil", (67, 57, 48),
     "Deep organic-rich soil formed beneath productive grassland."),
    ("laterite", "Leached tropical soil", (174, 76, 48),
     "Strongly weathered tropical soil; often deep but nutrient-poor."),
    ("arid", "Arid mineral soil", (211, 173, 105),
     "Dry, weakly developed soil with little organic accumulation."),
    ("alluvial", "Alluvial floodplain soil", (103, 82, 49),
     "Young sediment renewed by rivers and floodplain deposition."),
    ("volcanic", "Volcanic ash soil", (73, 67, 64),
     "Young porous soil developed from ash or basaltic material."),
    ("peat", "Peat and waterlogged soil", (68, 74, 52),
     "Organic wet ground with persistently poor drainage."),
    ("permafrost", "Permafrost soil", (185, 196, 198),
     "Cold, shallow active layer over seasonally or permanently frozen ground."),
]

BEDROCK_INDEX = {row[0]: index for index, row in enumerate(BEDROCKS)}
BEDROCK_NAMES = [row[1] for row in BEDROCKS]
BEDROCK_COLORS = np.asarray([row[2] for row in BEDROCKS], dtype=np.uint8)
SOIL_INDEX = {row[0]: index for index, row in enumerate(SOILS)}
SOIL_NAMES = [row[1] for row in SOILS]
SOIL_COLORS = np.asarray([row[2] for row in SOILS], dtype=np.uint8)


# ---------------------------------------------------------------------------
# The parent-material rules that read the ground's height and slope. They are
# the world's (SurfaceGeology._parent_material) and a continent map's, which
# reads them on its finer ground (world/continent_geology.py).
# ---------------------------------------------------------------------------

def broad_lowland(elevation, slope):
    """How much a cell is low, gentle country: 1 below 120 m on a 0.25%
    grade, 0 above 1,250 m or on a 2.8% one."""
    return smoothstep(1250.0, 120.0, elevation) * smoothstep(0.028, 0.0025, slope)


def basin_ground(land, continental, lowland, active_distance, old_interior):
    """A sedimentary basin: broad continental lowland far from any active
    plate boundary, on crust that is not an old interior."""
    return (land & continental & (lowland > 0.57)
            & (active_distance > 330.0) & (old_interior < 0.58))


def warm_coast_ground(land, elevation, temperature, sea_distance, slope, active_distance,
                      reef_reach):
    """A carbonate platform: warm, low, gentle coast within reach of a reef."""
    return (land & (elevation < 420.0) & (temperature > 17.0) & (sea_distance < 230.0)
            & (slope < 0.014) & (active_distance > 380.0) & (reef_reach < 260.0))


def orogen_ground(land, collide_distance, elevation, slope):
    """A young mountain belt: high or steep ground near a collision."""
    return land & (collide_distance < 420.0) & ((elevation > 850.0) | (slope > 0.025))


#: The ground the distance rules give, read after the relief rules: rift
#: basalt within 165 km of a rift, a volcanic arc within 220 km of one.
RIFT_REACH_KM = 165.0
VOLCANIC_REACH_KM = 220.0
FLOOD_BASALT_INTENSITY = 0.30


class SurfaceGeology:
    """Derive readable soil classes and continuous physical soil properties."""

    def __init__(self, grid, cfg, elevation, land, tectonics, climate,
                 hydrology, biome_id, aridity, glaciation=None):
        self.g = grid
        self.cfg = cfg
        self.elevation = np.asarray(elevation, dtype=float)
        self.land = np.asarray(land, dtype=bool)
        self.tectonics = tectonics
        self.climate = climate
        self.hydrology = hydrology
        self.biome_id = np.asarray(biome_id)
        self.aridity = np.asarray(aridity, dtype=float)
        self.glaciation = glaciation
        self.noise = Noise3D(int(cfg.seed) + 73013)

    def _distance(self, mask):
        return jump_flood_distance(self.g, np.asarray(mask, dtype=bool))[0]

    def _hotspot_distance(self):
        source = np.zeros(self.land.shape, dtype=bool)
        xyz = self.g.xyz.reshape(-1, 3)
        for hotspot in getattr(self.tectonics, "hotspots", []) or []:
            chain = hotspot.get("chain", []) if isinstance(hotspot, dict) else []
            points = [row[0] for row in chain if len(row)]
            if not points and isinstance(hotspot, dict) and hotspot.get("root") is not None:
                points = [hotspot["root"]]
            for point in points:
                index = int(np.argmax(xyz @ np.asarray(point, dtype=float)))
                source.reshape(-1)[index] = True
        return self._distance(source)

    def _parent_material(self):
        g, tec, L = self.g, self.tectonics, self.land
        boundary = np.asarray(getattr(tec, "btype", np.zeros(L.shape)), dtype=np.int16)
        active = L & np.isin(boundary, (COLLIDE, SUBDUCT, ARC, RIFT))
        active_distance = self._distance(active)
        collide_distance = self._distance(L & np.isin(boundary, (COLLIDE, SUBDUCT)))
        volcanic_distance = np.minimum(
            self._distance(L & np.isin(boundary, (ARC, SUBDUCT))),
            self._hotspot_distance(),
        )
        rift_distance = self._distance(L & np.isin(boundary, (RIFT, RIDGE)))

        slope = np.asarray(self.hydrology.max_slope, dtype=float)
        continental = np.asarray(
            getattr(tec, "continental_mask", L), dtype=bool)
        lowland = broad_lowland(self.elevation, slope)
        age_noise = 0.5 + 0.5 * self.noise.fbm(
            g.xyz, octaves=4, freq=2.4, lacunarity=2.03, gain=0.52,
            offset=31.0)
        old_interior = (
            smoothstep(380.0, 1750.0, active_distance)
            * (0.72 + 0.28 * age_noise)
            * continental
        )
        craton_field = getattr(tec, "craton_field", None)
        if isinstance(craton_field, np.ndarray) and craton_field.shape == L.shape:
            # The signed craton field is a better shield proxy than plate-edge
            # distance alone: an old continental nucleus may cross a modern
            # plate boundary without ceasing to be ancient crust.
            craton_core = smoothstep(120.0, 1150.0, craton_field)
            old_interior = np.maximum(
                old_interior,
                craton_core * (0.76 + 0.24 * age_noise) * continental,
            )

        foundation_age = getattr(tec, "foundation_crust_age_myr", None)
        if isinstance(foundation_age, np.ndarray) and foundation_age.shape == L.shape:
            crust_age = np.maximum(np.asarray(foundation_age, dtype=float), 0.0)
            old_interior = np.maximum(
                old_interior,
                smoothstep(900.0, 2600.0, crust_age) * continental,
            )
        else:
            crust_age = np.clip(
                180.0 + 2450.0 * old_interior + 360.0 * age_noise,
                0.0, 4200.0)

        bedrock = np.full(L.shape, BEDROCK_INDEX["water"], dtype=np.int16)
        bedrock[L] = BEDROCK_INDEX["continental"]
        bedrock[L & (old_interior > 0.63)] = BEDROCK_INDEX["ancient_shield"]

        basin = basin_ground(L, continental, lowland, active_distance, old_interior)
        bedrock[basin] = BEDROCK_INDEX["sedimentary_basin"]

        # Carbonate platforms are built, not deposited.
        #
        # Limestone on a warm shelf is the accumulated skeletons of the reef
        # that grew there — the reef builds the rim and the platform fills in
        # behind it. CartoVox already classifies reef water in `biomes`, from the
        # same shelf depth and sea temperature, and then this rule ignored it
        # and re-derived a warm coast from scratch, gated on a noise field.
        # Two independent answers to one question, and the noise gate meant
        # the platform could land where no reef ever could.
        #
        # Asking the reef layer directly makes the limestone a consequence of
        # the ecology that produces it, and drops a magic number.
        reef = np.asarray(self.biome_id) == BIOME_INDEX["reef"]
        reef_reach = self._distance(reef) if reef.any() else np.full(
            L.shape, np.inf)
        warm_coast = warm_coast_ground(
            L, self.elevation, np.asarray(self.climate.temp_annual), self._distance(~L),
            slope, active_distance, reef_reach)
        bedrock[warm_coast] = BEDROCK_INDEX["carbonate_platform"]
        self.reef_distance_km = reef_reach

        orogen = orogen_ground(L, collide_distance, self.elevation, slope)
        bedrock[orogen] = BEDROCK_INDEX["young_orogen"]
        bedrock[L & (rift_distance < RIFT_REACH_KM)] = BEDROCK_INDEX["rift_basalt"]
        bedrock[L & (volcanic_distance < VOLCANIC_REACH_KM)] = BEDROCK_INDEX["volcanic_arc"]

        # A flood basalt province buries whatever it lands on — that is the
        # whole point of a trap — so it is assigned last and overrides the
        # settings above rather than competing with them.
        province = np.asarray(
            getattr(self.tectonics, "igneous_province_intensity",
                    np.zeros(L.shape)), dtype=float)
        if province.shape == L.shape:
            bedrock[L & (province > FLOOD_BASALT_INTENSITY)] = BEDROCK_INDEX["flood_basalt"]
        self.igneous_province_intensity = province

        self.active_boundary_distance_km = active_distance
        self.volcanic_distance_km = volcanic_distance
        self.crust_age_myr = np.where(L, crust_age, 0.0)
        self.bedrock_id = bedrock
        self.old_interior = old_interior
        return bedrock

    def _profiles(self):
        """Read pointwise soil profiles on land; keep global geology upstream.

        Fixed native-cell windows make an unchanged region reusable even when
        land elsewhere appears or disappears. Coast distances, parent rock,
        drainage and climate must already be current: none is cropped here.
        """
        shape = self.land.shape
        cfg = SimpleNamespace(**{
            name: float(getattr(self.cfg, name, default)) for name, default in (
                ("glacial_max_erosion_m", 185.0),
                ("glacial_max_deposition_m", 75.0),
                ("soil_profile_depth_m", 2.4))})
        # Explicit input closure for _profiles_on_cells. Its compact receiver
        # has no access to whole-world arrays or unkeyed configuration.
        fields = {
            "max_slope": self.hydrology.max_slope,
            "drainage_km2": self.hydrology.drainage_km2,
            "water": getattr(self.hydrology, "water", False),
            "temp_annual": self.climate.temp_annual,
            "precip_annual": self.climate.precip_annual,
            "ice_fraction": getattr(self.climate, "ice_fraction", 0.0),
            "erosion_m": getattr(self.glaciation, "erosion_m", 0.0),
            "deposition_m": getattr(self.glaciation, "deposition_m", 0.0),
            "lake_potential": getattr(self.glaciation, "lake_potential", 0.0),
            "cell_area_km2": self.g.cell_area_km2,
            "aridity": self.aridity,
            "volcanic_distance_km": self.volcanic_distance_km,
            "old_interior": self.old_interior,
            "bedrock_id": self.bedrock_id,
            "biome_id": self.biome_id,
        }
        seasons = getattr(self.climate, "seasons", None) or {}
        rains = [np.asarray(entry["precip_raw"])
                 for entry in seasons.values()
                 if isinstance(entry, dict) and entry.get("precip_raw") is not None]
        rains = [rain for rain in rains if rain.shape == shape]
        for index, rain in enumerate(rains):
            fields[f"rain_{index}"] = rain
        fields = {name: np.asarray(value) for name, value in fields.items()}
        xyz = np.asarray(self.g.xyz).reshape(-1, 3)
        prefix = hashlib.sha256()
        prefix.update(np.asarray(list(vars(cfg).values()), dtype=np.float64).tobytes())
        prefix.update(self.noise.perm.tobytes())
        outputs = {name: np.zeros(shape, dtype=np.int16 if name == "soil_id" else float)
                   for name in _PROFILE_OUTPUTS}
        outputs["soil_id"].fill(SOIL_INDEX["water"])
        land = self.land.ravel()
        for start in range(0, land.size, 4096):
            checkpoint()
            cells = np.flatnonzero(land[start:start + 4096]) + start
            if not cells.size:
                continue
            # flat indexing gathers without materialising broadcast planes
            # such as latitude-row cell areas. Cast climate values only in
            # the selected formula inputs, not on the whole rain grid.
            selected = {name: (np.full((1, cells.size), value.flat[0], dtype=value.dtype)
                               if value.size == 1 else value.flat[cells][None, :])
                        for name, value in fields.items()}
            selected["xyz"] = xyz[cells][None, :, :]
            digest = prefix.copy()
            for name, value in selected.items():
                digest.update(f"{name}:{value.dtype.str}:{value.shape};".encode("ascii"))
                digest.update(value.tobytes())
            key = digest.digest()
            reading = _PROFILE_READINGS.get(key)
            if reading is None:
                def subset(*names):
                    return SimpleNamespace(**{name: selected[name] for name in names})

                climate = subset("temp_annual", "precip_annual", "ice_fraction")
                climate.seasons = {index: {"precip_raw": selected[f"rain_{index}"]}
                                   for index in range(len(rains))}
                points = SimpleNamespace(
                    cfg=cfg, land=np.ones((1, cells.size), dtype=bool), noise=self.noise,
                    g=subset("xyz", "cell_area_km2"), climate=climate,
                    hydrology=subset("max_slope", "drainage_km2", "water"),
                    glaciation=subset("erosion_m", "deposition_m", "lake_potential"),
                    **{name: selected[name] for name in (
                        "aridity", "volcanic_distance_km", "old_interior",
                        "bedrock_id", "biome_id")})
                SurfaceGeology._profiles_on_cells(points)
                reading = tuple(getattr(points, name) for name in _PROFILE_OUTPUTS)
                _PROFILE_READINGS.put(key, reading)
            for name, value in zip(_PROFILE_OUTPUTS, reading):
                outputs[name].ravel()[cells] = value.ravel()
        for name, value in outputs.items():
            setattr(self, name, value)

    @staticmethod
    def _profiles_on_cells(self):
        """Original cellwise profile arithmetic, also used for a cold window."""
        cfg, L = self.cfg, self.land
        slope = np.asarray(self.hydrology.max_slope, dtype=float)
        drainage_area = np.asarray(self.hydrology.drainage_km2, dtype=float)
        temperature = np.asarray(self.climate.temp_annual, dtype=float)
        precipitation = np.asarray(self.climate.precip_annual, dtype=float)
        ice = np.asarray(getattr(self.climate, "ice_fraction", np.zeros(L.shape)),
                         dtype=float)

        warmth = smoothstep(-8.0, 22.0, temperature) * smoothstep(38.0, 26.0, temperature)
        moisture = smoothstep(160.0, 1250.0, precipitation)
        weathering = np.clip(warmth * (0.28 + 0.72 * moisture), 0.0, 1.0)
        # A few-percent grade is normal soil-bearing country, not bare rock.
        # Only genuinely steep terrain should approach the erosional ceiling.
        # At a global raster, a 0.8% grade is already dissected country and a
        # 5.5% cell-to-cell grade represents severe mountain relief.
        erosion = smoothstep(0.008, 0.055, slope)
        upstream_cells = drainage_area / np.maximum(
            np.asarray(self.g.cell_area_km2, dtype=float), 1.0)
        deposition = (
            smoothstep(4.0, 24.0, upstream_cells)
            * smoothstep(0.012, 0.0012, slope)
        )
        volcanic = smoothstep(330.0, 35.0, self.volcanic_distance_km)
        glacial_erosion = np.asarray(
            getattr(self.glaciation, "erosion_m", np.zeros(L.shape)),
            dtype=float)
        glacial_deposition = np.asarray(
            getattr(self.glaciation, "deposition_m", np.zeros(L.shape)),
            dtype=float)
        glacial_lakes = np.asarray(
            getattr(self.glaciation, "lake_potential", np.zeros(L.shape)),
            dtype=float)
        erosion_scale = max(
            float(getattr(cfg, "glacial_max_erosion_m", 185.0)), 1.0)
        deposition_scale = max(
            float(getattr(cfg, "glacial_max_deposition_m", 75.0)), 1.0)
        ice_scour = np.clip(glacial_erosion / erosion_scale, 0.0, 1.0)
        till = np.clip(glacial_deposition / deposition_scale, 0.0, 1.0)

        detail = self.noise.fbm(
            self.g.xyz, octaves=4, freq=14.0, lacunarity=2.05, gain=0.48,
            offset=87.0)
        detail = 0.86 + 0.22 * np.clip(detail, -1.0, 1.0)
        base_depth = float(getattr(cfg, "soil_profile_depth_m", 2.4))
        depth = base_depth * (
            0.30 + 0.72 * weathering + 0.58 * deposition + 0.28 * volcanic)
        depth *= (1.0 - 0.58 * erosion)
        # Shields are often thin and patchy, but "old" must not mean that an
        # entire continental interior has only centimetres of soil.
        depth *= (1.0 - 0.24 * self.old_interior)
        depth *= (1.0 - 0.42 * ice_scour)
        depth *= (1.0 + 0.34 * till)
        depth *= detail
        depth = np.where(L, np.clip(depth, 0.04, 8.0), 0.0)

        floodplain = deposition > 0.54
        # Ground stays waterlogged where water gathers on a humid flat. Three
        # things, all needed:
        # - wet: `aridity` is precipitation over the Koeppen dry threshold,
        #   so it rises with wetness (physiography's ARID_MOISTURE note). The
        #   ramp runs from steppe (0.62) to humid (1.30). It used to run the
        #   other way, which put poor drainage and organic soil on semi-dry
        #   flats and none on humid ones.
        # - flat: a gentle grade.
        # - gathering: a few cells of ground draining into this one. Without
        #   it a coarse grid reads half its land as flat and humid, and
        #   waterlogged ground covered ~45% of land where Earth's gleyed and
        #   peat soils are ~8% (docs/scientific-evidence/wet-flat-soils-2026-09-28).
        wet_flat = (
            moisture * smoothstep(0.010, 0.0015, slope)
            * smoothstep(0.62, 1.30, self.aridity)
            * smoothstep(2.0, 12.0, upstream_cells)
        )
        # Peat builds only where the ground never dries out: a flat that
        # floods in the wet season and bakes in the dry one (a savanna's)
        # grows a dark clay, not peat. The driest season's rain as a share of
        # the seasonal mean stands for that; a climate without seasons (a
        # test fixture) leaves the rule as it was.
        seasons = getattr(self.climate, "seasons", None) or {}
        season_rain = [np.asarray(entry.get("precip_raw"), dtype=float)
                       for entry in seasons.values()
                       if isinstance(entry, dict) and entry.get("precip_raw") is not None]
        season_rain = [rain for rain in season_rain if rain.shape == L.shape]
        if len(season_rain) >= 2:
            stack = np.stack(season_rain)
            driest_share = stack.min(axis=0) / np.maximum(stack.mean(axis=0), 1e-6)
            year_round = smoothstep(0.15, 0.35, driest_share)
        else:
            year_round = np.ones(L.shape)
        free_drainage = np.clip(
            0.22 + 0.48 * smoothstep(0.001, 0.035, slope)
            + 0.24 * smoothstep(0.3, 1.8, depth)
            - 0.58 * wet_flat - 0.24 * glacial_lakes,
            0.0, 1.0)
        free_drainage = np.where(L, free_drainage, 0.0)

        shield = self.bedrock_id == BEDROCK_INDEX["ancient_shield"]
        orogen = self.bedrock_id == BEDROCK_INDEX["young_orogen"]
        rockiness = np.clip(
            0.05 + 0.56 * erosion + 0.24 * self.old_interior
            + 0.15 * shield + 0.23 * orogen
            + 0.31 * ice_scour - 0.38 * deposition - 0.16 * volcanic
            - 0.16 * till,
            0.0, 1.0)
        rockiness = np.where(L, rockiness, 0.0)

        grass = np.isin(self.biome_id, (
            BIOME_INDEX["temperate_grass"], BIOME_INDEX["cold_steppe"],
            BIOME_INDEX["savanna"],
            BIOME_INDEX["tall_grass_prairie"], BIOME_INDEX["short_grass_prairie"],
            BIOME_INDEX["flooded_grassland"], BIOME_INDEX["montane_grassland"],
        ))
        forest = np.isin(self.biome_id, (
            BIOME_INDEX["temperate_forest"], BIOME_INDEX["temperate_rain"],
            BIOME_INDEX["taiga"], BIOME_INDEX["swamp"],
        ))
        # Waterlogged ground is where dead plants stop rotting: wetland soils
        # hold more organic carbon than any other, and a bog's is nearly all
        # of it (peat is a Histosol, over a fifth organic matter by weight).
        wetland = np.isin(self.biome_id, [BIOME_INDEX[key] for key in (
            "marsh", "swamp", "bog", "salt_marsh", "mangrove")])
        bog = self.biome_id == BIOME_INDEX["bog"]
        organic = np.clip(
            0.08 + 0.54 * grass + 0.24 * forest + 0.48 * wet_flat
            + 0.40 * wetland + 0.40 * bog
            - 0.34 * smoothstep(27.0, 36.0, temperature)
            - 0.44 * smoothstep(1.0, 0.35, self.aridity),
            0.0, 1.0)
        organic = np.where(L, organic, 0.0)

        # Nutrient richness of the parent rock, indexed by BEDROCKS. Basalt
        # weathers to some of the most fertile ground on Earth — the Deccan's
        # black cotton soil grows a third of India's cotton — so a trap scores
        # above the arc volcanics it is chemically related to.
        #
        # Built from BEDROCK_INDEX rather than a bare positional list: the
        # previous literal had exactly as many entries as there were classes,
        # so adding one turned a lookup into a crash. Loudly, thankfully.
        parent_richness = np.zeros(len(BEDROCKS), dtype=float)
        for key, value in (
            ("water", 0.0), ("ancient_shield", 0.24),
            ("sedimentary_basin", 0.58), ("continental", 0.45),
            ("young_orogen", 0.50), ("volcanic_arc", 0.78),
            ("rift_basalt", 0.68), ("carbonate_platform", 0.56),
            ("flood_basalt", 0.82),
        ):
            parent_richness[BEDROCK_INDEX[key]] = value
        parent = parent_richness[np.clip(
            self.bedrock_id, 0, len(BEDROCKS) - 1)]
        leaching = (
            smoothstep(1300.0, 3000.0, precipitation)
            * smoothstep(18.0, 28.0, temperature)
        )
        fertility = np.clip(
            parent + 0.34 * deposition + 0.24 * organic + 0.22 * volcanic
            + 0.08 * weathering - 0.38 * leaching - 0.32 * rockiness
            - 0.20 * smoothstep(0.72, 0.25, free_drainage),
            0.0, 1.0)
        # A bog is peat fed by rain alone: acid, waterlogged and starved of the
        # nutrients a river or groundwater would bring, which is what makes
        # it a bog and not a fen. Nothing grows on it that a farmer wants
        # until it is drained.
        fertility = np.where(bog, fertility * 0.45, fertility)
        fertility = np.where(L, fertility, 0.0)

        soil = np.full(L.shape, SOIL_INDEX["water"], dtype=np.int16)
        soil[L] = SOIL_INDEX["brown_earth"]
        soil[L & np.isin(self.biome_id, (
            BIOME_INDEX["taiga"], BIOME_INDEX["cold_desert"]
        ))] = SOIL_INDEX["podzol"]
        soil[L & grass & (organic > 0.42) & (self.aridity > 0.62)] = \
            SOIL_INDEX["black_earth"]
        soil[L & np.isin(self.biome_id, (
            BIOME_INDEX["tropical_rain"], BIOME_INDEX["monsoon_forest"]
        )) & (leaching > 0.44)] = SOIL_INDEX["laterite"]
        soil[L & np.isin(self.biome_id, (
            BIOME_INDEX["hot_desert"], BIOME_INDEX["cold_desert"],
            BIOME_INDEX["semi_arid"], BIOME_INDEX["sand_dunes"]
        ))] = SOIL_INDEX["arid"]
        # Exposed parent rock beats the ordinary climate-zone soil. Exceptional
        # cover-forming processes below can still lay permafrost, peat, ash, or
        # young alluvium over that substrate.
        soil[L & ((depth < 0.34) | (rockiness > 0.72))] = SOIL_INDEX["rocky"]
        soil[L & shield & (depth < 1.15) & (rockiness > 0.36)] = \
            SOIL_INDEX["rocky"]
        soil[L & (ice > 0.18)] = SOIL_INDEX["permafrost"]
        soil[L & (wet_flat * year_round > 0.48) & (organic > 0.46)] = SOIL_INDEX["peat"]
        soil[L & (volcanic > 0.58)] = SOIL_INDEX["volcanic"]
        soil[L & floodplain] = SOIL_INDEX["alluvial"]
        # Whatever the ground under it, a bog's surface is its own peat.
        soil[L & bog] = SOIL_INDEX["peat"]
        soil[np.asarray(getattr(self.hydrology, "water", np.zeros(L.shape)),
                        dtype=bool)] = SOIL_INDEX["water"]

        self.soil_id = soil
        self.soil_depth_m = depth
        self.fertility = fertility
        self.rockiness = rockiness
        self.drainage = free_drainage
        self.organic_carbon = organic

    def _summary(self):
        area = np.asarray(self.g.cell_area_km2, dtype=float)
        land_area = float(area[self.land].sum())
        shares = {}
        for index, name in enumerate(SOIL_NAMES):
            if index == SOIL_INDEX["water"]:
                continue
            shares[name] = round(
                float(area[self.land & (self.soil_id == index)].sum())
                / max(land_area, 1.0), 5)
        values = self.land & ~np.asarray(
            getattr(self.hydrology, "water", np.zeros(self.land.shape)), bool)
        self.summary = {
            "model": "tectonics-climate-hydrology-biome pedology",
            "soil_land_shares": shares,
            "median_depth_m": round(float(np.median(self.soil_depth_m[values])), 3)
                if values.any() else 0.0,
            "median_fertility": round(float(np.median(self.fertility[values])), 3)
                if values.any() else 0.0,
            "rocky_land_share": round(float(
                area[self.land & (self.rockiness >= 0.65)].sum()
                / max(land_area, 1.0)), 5),
        }

    def run(self):
        self._parent_material()
        self._profiles()
        self._summary()
        from .lithology import classify
        fields = dict(elevation=self.elevation, land=self.land, bedrock_id=self.bedrock_id,
                      soil_id=self.soil_id, biome_id=self.biome_id,
                      reef_distance_km=self.reef_distance_km,
                      boundary_type=getattr(self.tectonics, 'btype', np.zeros(self.land.shape)),
                      continental_crust=getattr(self.tectonics, 'continental_mask', self.land),
                      geologic_crust_age_myr=getattr(self.tectonics, 'foundation_crust_age_myr', np.full(self.land.shape, 1e9)),
                      lake=getattr(self.hydrology, 'lake', np.zeros(self.land.shape, bool)),
                      salt_pan=getattr(self.hydrology, 'salt_pan', np.zeros(self.land.shape, bool)),
                      ice_fraction=getattr(self.climate, 'ice_fraction', np.zeros(self.land.shape)))
        if self.glaciation is not None:
            fields['glacial_deposition_m'] = getattr(self.glaciation, 'deposition_m', np.zeros(self.land.shape))
        # A flat world's plane is its own grid; a globe's is made from its radius.
        plane = self.g if getattr(self.g, "plane", False) else None
        for name, values in classify(fields, self.cfg.seed, self.g.radius_km, grid=plane).items():
            setattr(self, name, values)
        return self
