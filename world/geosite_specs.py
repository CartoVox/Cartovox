"""Declared geosite families, kinds, evidence notes and source contracts."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional


SCHEMA_VERSION = 1


#: Bump when any rule, count or name changes, so cached files are rebuilt.
#: 6: waterfall drops follow the drawn channel (channel_receiver), not the split flow.
#: 7: dry depressions below the sea's level are landmarks.
RULES_VERSION = 7


CACHE_DIR = ".geosites-cache"


CACHE_FILE = "geosites.json"


FAMILIES = (
    ("volcano", "Volcanoes"),
    ("cave", "Caves and karst"),
    ("coast", "Coastal landforms"),
    ("spring", "Hot springs"),
    ("vent", "Sea-floor vents"),
    ("landmark", "Peaks, waterfalls, oases and depressions"),
)


FAMILY_LABELS = dict(FAMILIES)


#: id, family, label, colour, one-line description (hover text, <= 15 words)
KINDS = (
    ("stratovolcano", "volcano", "Stratovolcano", "#b8322a",
     "Steep composite cone of ash and lava above a subduction zone."),
    ("caldera", "volcano", "Caldera", "#8e3b8a",
     "Collapsed crater of a huge silicic eruption."),
    ("shield", "volcano", "Shield volcano", "#d9822b",
     "Broad dome of runny basalt over a mantle plume."),
    ("fissure", "volcano", "Fissure field", "#7a4a2a",
     "Lava welling from long cracks along a rift or ridge."),
    ("cinder", "volcano", "Cinder cone field", "#a5603b",
     "Clusters of small scoria cones on a rift shoulder."),
    ("geyser", "volcano", "Geyser field", "#c99a2e",
     "Hot springs and geysers over shallow magma."),
    ("seamount", "volcano", "Seamount", "#9fbde6",
     "A volcano that never reached, or sank below, the surface."),
    ("guyot", "volcano", "Guyot", "#c6d8ef",
     "Flat-topped seamount, planed by waves before it sank."),
    ("karst_cave", "cave", "Cave system", "#6d5f8f",
     "Passages dissolved in limestone by water sinking underground."),
    ("sinkholes", "cave", "Sinkhole field", "#3f8f6e",
     "Collapse pits and water-filled cenotes in flat limestone country."),
    ("lava_tube", "cave", "Lava tube", "#8a4f3a",
     "Tunnel left by a drained lava river on a volcano's flank."),
    ("fjord", "coast", "Fjord", "#2f6f8f",
     "Deep, narrow inlet cut by glaciers between steep walls."),
    ("sound", "coast", "Sound", "#3f87a6",
     "Narrow sea channel between two landmasses."),
    ("lagoon", "coast", "Lagoon", "#5fb3b0",
     "Shallow water almost cut off from the sea by low land."),
    ("barrier", "coast", "Barrier islands", "#c9a86a",
     "Sandy islands along a low coast, a lagoon behind them."),
    ("cay", "coast", "Cays", "#e0c27a",
     "Tiny low islands of reef sand on warm shallow banks."),
    ("atoll", "coast", "Atoll", "#4fb7a5",
     "Coral ring around the lagoon of a sunken volcano."),
    ("hot_spring", "spring", "Hot spring", "#de6aa6",
     "Ground water heated deep below, rising warm, hot or boiling."),
    ("vent_field", "vent", "Hydrothermal vents", "#f2775a",
     "Sea-floor chimneys gushing hot mineral water; life there needs no sunlight."),
    ("cold_seep", "vent", "Cold seep", "#9fd8c6",
     "Methane and brine seeping from the sea floor, feeding mussel and tube-worm beds."),
    ("peak", "landmark", "Mountain peak", "#886d58",
     "Local summit with over 200 m of relief within two grid cells; not topographic prominence."),
    ("waterfall", "landmark", "Waterfall candidate", "#50a9d1",
     "Routed river reach with over 1% gradient; individual falls cannot be resolved at world-grid scale."),
    ("oasis", "landmark", "Oasis candidate", "#5d9959",
     "Shallow groundwater in desert ground (aridity < 0.5); salinity and drinking-water quality are unknown."),
    ("depression", "landmark", "Depression", "#4f7a52",
     "Dry ground below sea level in a hollow the ocean does not reach."),
)


KIND_IDS = tuple(row[0] for row in KINDS)


KIND_FAMILY = {row[0]: row[1] for row in KINDS}


KIND_LABELS = {row[0]: row[2] for row in KINDS}


KIND_COLOURS = {row[0]: row[3] for row in KINDS}


KIND_NOTES = {row[0]: row[4] for row in KINDS}


VOLCANO_KINDS = tuple(k for k in KIND_IDS if KIND_FAMILY[k] == "volcano")


CAVE_KINDS = tuple(k for k in KIND_IDS if KIND_FAMILY[k] == "cave")


COAST_KINDS = tuple(k for k in KIND_IDS if KIND_FAMILY[k] == "coast")


SPRING_KINDS = tuple(k for k in KIND_IDS if KIND_FAMILY[k] == "spring")


VENT_KINDS = tuple(k for k in KIND_IDS if KIND_FAMILY[k] == "vent")


LANDMARK_KINDS = tuple(k for k in KIND_IDS if KIND_FAMILY[k] == "landmark")


#: The classes of the Volcanoes view: atolls are coastal landforms but sit
#: on a hotspot track, so the volcano view draws them too; hot springs and
#: sea-floor vents are the same heat reaching water. New kinds go on the
#: end, so the class values of the old ones never move.
VOLCANO_VIEW_KINDS = VOLCANO_KINDS + ("atoll",) + SPRING_KINDS + VENT_KINDS


STATUSES = ("active", "dormant", "extinct")


#: Hot springs by the temperature their water reaches the surface at.
SPRING_CLASSES = ("warm", "hot", "boiling")


#: Below this a vent's water is a white smoker's, at or above a black smoker's.
BLACK_SMOKER_C = 300


#: Saved fields the rules read. Only ``land`` and ``elevation`` are required.
FIELDS = (
    "land", "elevation", "boundary_type", "boundary_intensity", "bedrock_id",
    "surface_crust_age_myr", "igneous_province_intensity", "resource_geothermal",
    "continental_crust", "precip_annual", "temp_annual", "ice_fraction",
    "permafrost_fraction", "substrate_permeability", "depth_to_water_m",
    "glacial_erosion_m", "glacial_intensity", "coastal_tidal_range_m", "biome_id",
    "lake", "realm", "resource_hydrocarbons", "resource_evaporites",
    "is_river", "channel_receiver", "discharge_mean_m3s", "aridity", "salt_pan",
    "reef_kind",
)


#: Files whose change can move or rename a site.
FINGERPRINT_FILES = (
    "world_data.npz", "world_config.json", "world_summary.json",
    "world_brief.json", "lexicon.json", "world_features.geojson",
)


def catalogue(counts: Optional[Mapping[str, int]] = None) -> List[Dict[str, Any]]:
    rows = []
    for kind, family, label, colour, note in KINDS:
        row = {"id": kind, "family": family, "label": label, "colour": colour, "note": note}
        if counts is not None:
            row["count"] = int(counts.get(kind, 0))
        rows.append(row)
    return rows


# ---------------------------------------------------------------------------
# Reading the sites back
# ---------------------------------------------------------------------------

#: gazetteer kind of each family: the id a site opens in the World panel
GAZETTEER_KIND = {"volcano": "volcanoes", "cave": "caves", "coast": "coasts",
                  "spring": "springs", "vent": "vents", "landmark": "landmarks"}


_GEOJSON_TYPES = {"volcano": "Volcano", "cave": "Cave", "coast": "Coastal landform",
                  "spring": "Hot spring", "vent": "Sea-floor vent", "landmark": "Landmark"}
