"""Wild founder crops, and the few places a farming revolution could start.

CartoVox scores settlement suitability from climate, soil, water and resources.
That is a *score*: it says a place would be good to live, and then a hearth is
placed where the score is high. It never says *why* agriculture began there
rather than in the next valley, which is the question the world's own design
voice — the causal chain — keeps asking.

This layer supplies the cause. Farming did not begin wherever the land was
pleasant. It began in a very small number of places, and what those places had
in common was not fertility but a **package**: several complementary wild
plants growing together, in ground varied enough that a forager met all of
them within a season's walk. Earth managed this perhaps a dozen times in
ten thousand years, on a planet of pleasant valleys.

So the model here is deliberately stingy:

* **Wild stands** are where a crop's ancestor actually grows, from its own
  climate and soil envelope — not from a general goodness score.
* **A centre needs a package, not a plant.** One cereal is a food; a cereal
  with a pulse and an oil crop is an agriculture. Centres require several
  complementary stands in the same place.
* **A centre needs a mosaic.** Varied relief and varied vegetation within
  reach, because that is what puts many species in front of one people.
* **Farming spreads only where its own crops grow.** A package domesticated
  in a winter-rain hill country stops at the edge of winter rain, which is
  why the spread map is not simply "everywhere warm".

This layer is **opt-in for settlement**. Reported always; allowed to move
hearths only when `use_domestication_hearths` is set, because turning it on
by default would relocate the cities of every world already made.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional

import numpy as np

SCHEMA_VERSION = 1


def _band(value, low, high, soft=0.0):
    """One inside a range, falling to zero over `soft` beyond each edge."""
    value = np.asarray(value, dtype=float)
    if soft <= 0.0:
        return ((value >= low) & (value <= high)).astype(float)
    rise = np.clip((value - (low - soft)) / soft, 0.0, 1.0)
    fall = np.clip(((high + soft) - value) / soft, 0.0, 1.0)
    return np.clip(np.minimum(rise, fall), 0.0, 1.0)


#: The founder packages. Each is a real domestication syndrome rather than a
#: generic "crop": a winter-rain cereal belt is a different agriculture from a
#: monsoon wetland, and they begin in different places for different reasons.
#:
#: `role` is what the crop contributes to a package. A centre needs several
#: distinct roles, because a people cannot live on grain alone — the
#: staple/protein/oil triad is what actually appears at every real hearth.
CROPS: tuple = (
    {
        "id": "winter_cereal", "name": "Winter cereal", "role": "staple",
        "note": "Wild grasses of mild, winter-wet hill country.",
        "temp_annual": (7.0, 21.0), "temp_coldest": (-6.0, 13.0),
        "precip_mm": (280.0, 950.0), "moisture": (0.6, 2.6),
        "elevation_m": (0.0, 2200.0), "wants_dry_summer": True,
    },
    {
        "id": "summer_cereal", "name": "Summer cereal", "role": "staple",
        "note": "Drought-tolerant grasses of warm summer-rain savanna.",
        "temp_annual": (18.0, 31.0), "temp_coldest": (2.0, 26.0),
        "precip_mm": (380.0, 1150.0), "moisture": (0.7, 3.0),
        "elevation_m": (0.0, 2000.0), "wants_dry_summer": False,
    },
    {
        "id": "wetland_grain", "name": "Wetland grain", "role": "staple",
        "note": "Marsh grasses of warm floodplains and deltas.",
        "temp_annual": (17.0, 30.0), "temp_coldest": (0.0, 25.0),
        "precip_mm": (1000.0, 4000.0), "moisture": (2.4, 12.0),
        "elevation_m": (0.0, 1100.0), "wants_dry_summer": False,
    },
    {
        "id": "highland_tuber", "name": "Highland tuber", "role": "staple",
        "note": "Frost-hardy roots of cool, wet uplands.",
        "temp_annual": (2.0, 15.0), "temp_coldest": (-12.0, 7.0),
        "precip_mm": (450.0, 1600.0), "moisture": (1.1, 5.0),
        "elevation_m": (900.0, 4200.0), "wants_dry_summer": False,
    },
    {
        "id": "pulse", "name": "Pulse", "role": "protein",
        "note": "Legumes; the protein beside every founder grain.",
        "temp_annual": (8.0, 28.0), "temp_coldest": (-8.0, 22.0),
        "precip_mm": (280.0, 1200.0), "moisture": (0.6, 3.4),
        "elevation_m": (0.0, 3000.0), "wants_dry_summer": False,
    },
    {
        "id": "oil_tree", "name": "Oil and fruit tree", "role": "oil",
        "note": "Long-lived trees of mild slopes; oil, fruit and shade.",
        "temp_annual": (11.0, 24.0), "temp_coldest": (-2.0, 18.0),
        "precip_mm": (320.0, 1000.0), "moisture": (0.6, 2.8),
        "elevation_m": (0.0, 1800.0), "wants_dry_summer": True,
    },
    {
        "id": "fibre", "name": "Fibre plant", "role": "fibre",
        "note": "Flax and its kin; cloth, cord and rope.",
        "temp_annual": (6.0, 24.0), "temp_coldest": (-14.0, 18.0),
        "precip_mm": (320.0, 1300.0), "moisture": (0.8, 3.6),
        "elevation_m": (0.0, 2600.0), "wants_dry_summer": False,
    },
)

CROP_INDEX = {crop["id"]: index for index, crop in enumerate(CROPS)}

#: A wild stand needs this much of the envelope satisfied. Set high: a plant
#: that merely survives somewhere is not a plant anyone would think to sow.
STAND_THRESHOLD = 0.62

#: A centre needs a full package — staple, protein, oil and fibre. Three
#: roles let a quarter of all land qualify as a cradle, which is the opposite
#: of what the record shows: Earth managed this about a dozen times.
MIN_ROLES = 4
MIN_STANDS = 4

#: How varied the surroundings must be. Domestication centres were all in
#: ecologically mixed ground; uniform plains grew one grass very well and
#: never started anything.
MIN_MOSAIC = 0.55

#: Reach over which a forager meets their neighbourhood, in kilometres.
MOSAIC_REACH_KM = 120.0

#: Centres are kept this far apart, so a single fertile region is one origin
#: rather than forty adjacent ones.
CENTRE_SEPARATION_KM = 1500.0
MAX_CENTRES = 12

#: How far a package carries from its origin, in kilometres. Farming spread
#: across Europe at roughly a kilometre a year over four millennia.
SPREAD_REACH_KM = 4200.0

#: Farming crosses from its cradle's realm of wild life (world/biogeography.py)
#: to another only over a sea this narrow: to Britain, Crete or Japan, never
#: across an ocean. It fills its own realm, and the realms joined to it by
#: land, first.
SEA_CROSSING_KM = 400.0


def crop_envelope(crop: Mapping[str, Any], *, land, temp_annual=None,
                  temp_coldest=None, precip_mm=None, moisture=None,
                  elevation=None, summer_dryness=None,
                  soil_fertility=None, slope=None) -> np.ndarray:
    """How well one crop's wild ancestor grows in each cell, 0 to 1.

    Every term is optional: a world that predates the soil model still gets
    an answer from climate alone, rather than reporting a planet with no
    plants on it.
    """
    land = np.asarray(land, dtype=bool)
    score = np.ones(land.shape, dtype=float)
    for field, key, soft in ((temp_annual, "temp_annual", 4.0),
                             (temp_coldest, "temp_coldest", 5.0),
                             (precip_mm, "precip_mm", 220.0),
                             (moisture, "moisture", 0.7),
                             (elevation, "elevation_m", 500.0)):
        if field is None:
            continue
        low, high = crop[key]
        score = score * _band(field, low, high, soft)

    if summer_dryness is not None:
        dryness = np.clip(np.asarray(summer_dryness, dtype=float), 0.0, 1.0)
        # A winter-rain crop wants its summer dry; the rest are indifferent
        # rather than penalised, because most founder crops simply are.
        score = score * ((0.35 + 0.65 * dryness) if crop["wants_dry_summer"]
                         else 1.0)
    if soil_fertility is not None:
        score = score * (0.45 + 0.55 * np.clip(
            np.asarray(soil_fertility, dtype=float), 0.0, 1.0))
    if slope is not None:
        score = score * np.clip(
            1.0 - np.asarray(slope, dtype=float) / 0.22, 0.15, 1.0)
    return np.where(land, np.clip(score, 0.0, 1.0), 0.0)


def habitat_mosaic(grid, land, elevation=None, biome_id=None, *,
                   reference: Optional[float] = None,
                   record: Optional[Dict[str, Any]] = None) -> np.ndarray:
    """How varied a cell's surroundings are, 0 to 1.

    Relief variety and vegetation variety within a forager's range. This is
    the term that keeps the model stingy: a uniform plain can grow one grass
    superbly and still never begin anything, because nobody there met a
    second plant worth planting beside it.

    Relief is read against the world's eightieth percentile of it, recorded
    in ``record`` as ``relief_reference_m``; a local rebuild hands the saved
    one back as ``reference``.
    """
    land = np.asarray(land, dtype=bool)
    km_per_cell = float(np.pi * grid.radius_km / max(grid.h, 1))
    radius = max(1, int(round(MOSAIC_REACH_KM / max(km_per_cell, 1e-6))))

    relief_term = np.zeros(land.shape)
    if elevation is not None:
        from .physiography import local_relief
        relief = local_relief(grid, elevation)
        if reference is None:
            reference = (float(np.percentile(relief[land], 80))
                         if land.any() else 1.0)
        if record is not None:
            record["relief_reference_m"] = float(reference)
        # Some relief is variety; a cliff is an obstacle. Peaks near the
        # eightieth percentile and falls away above it.
        scaled = relief / max(reference, 1e-6)
        relief_term = np.clip(scaled, 0.0, 1.0) * np.clip(
            2.2 - scaled, 0.0, 1.0)

    biome_term = np.zeros(land.shape)
    if biome_id is not None:
        biome_id = np.asarray(biome_id)
        # How many of the sampled neighbours differ from the cell itself.
        # Comparing every sample against every other was quadratic and cost
        # more than the rest of the layer put together, for a number this
        # proxies perfectly well.
        differing = np.zeros(land.shape)
        samples = 0
        for dy in range(-radius, radius + 1, max(1, radius)):
            for dx in range(-radius, radius + 1, max(1, radius)):
                if dy == 0 and dx == 0:
                    continue
                shifted = np.roll(np.roll(biome_id, dy, axis=0), dx, axis=1)
                differing += (shifted != biome_id)
                samples += 1
        biome_term = np.clip(differing / max(samples * 0.55, 1.0), 0.0, 1.0)

    return np.where(land, np.clip(0.55 * relief_term + 0.45 * biome_term,
                                  0.0, 1.0), 0.0)


def _greedy_centres(grid, score, land, separation_km, limit):
    """Best cells, kept apart, so one fertile region is one origin."""
    km_per_cell = float(np.pi * grid.radius_km / max(grid.h, 1))
    radius = max(1, int(round(separation_km / max(km_per_cell, 1e-6))))
    working = np.where(land, score, -1.0).copy()
    chosen = []
    for _ in range(int(limit)):
        index = int(np.argmax(working))
        if working.reshape(-1)[index] <= 0.0:
            break
        row, column = divmod(index, grid.w)
        chosen.append((row, column))
        rows = np.arange(max(0, row - radius), min(grid.h, row + radius + 1))
        columns = (np.arange(column - radius, column + radius + 1) % grid.w)
        working[np.ix_(rows, columns)] = -1.0
    return chosen


def _held_centres(grid, score, land, held: Mapping[str, Any]):
    """A local rebuild's centres: the saved ones away from the edit, in their
    saved places and numbers, and as many again inside the region as stood
    there.

    The centres are the world's best cells taken greedily, so one cell the
    edit improved could take a number ahead of every centre after it, and
    each cell farmed from one of those changed its origin, far from the
    edit. A new centre takes the number of one the region lost, the best
    first, kept :data:`CENTRE_SEPARATION_KM` from every standing centre; where
    the region has no cell left that could be one, the best cell anywhere,
    as the greedy choice over the world would take it.
    """
    km_per_cell = float(np.pi * grid.radius_km / max(grid.h, 1))
    radius = max(1, int(round(CENTRE_SEPARATION_KM / max(km_per_cell, 1e-6))))
    region = np.asarray(held["region"], dtype=bool)
    saved = [(int(row), int(column)) for row, column in held["centres"]]
    kept = {slot: site for slot, site in enumerate(saved) if not region[site]}
    anywhere = np.where(land, score, -1.0)
    inside = np.where(region, anywhere, -1.0)

    def clear(row, column):
        rows = np.arange(max(0, row - radius), min(grid.h, row + radius + 1))
        columns = (np.arange(column - radius, column + radius + 1) % grid.w)
        for working in (inside, anywhere):
            working[np.ix_(rows, columns)] = -1.0

    for site in kept.values():
        clear(*site)
    placed = dict(kept)
    for slot in [slot for slot in range(len(saved)) if slot not in kept]:
        for working in (inside, anywhere):
            index = int(np.argmax(working))
            if working.reshape(-1)[index] > 0.0:
                placed[slot] = divmod(index, grid.w)
                clear(*placed[slot])
                break
    return [placed[slot] for slot in sorted(placed)]


def _great_circle_km(grid, row: int, column: int) -> np.ndarray:
    """Distance from one cell to every other, in kilometres.

    Closed form rather than a flood fill. Distance to a *set* needs jump
    flooding; distance to a single point does not, and iterating one flood
    per cradle cost twelve seconds for a number that is one arccosine.
    On a flat world's plane it is the straight distance on the sheet.
    """
    if getattr(grid, "plane", False):
        east, north = grid.offsets_km(grid.x_km[column], grid.y_km[row])
        return np.hypot(east, north)
    lat = grid.lat2d
    lon = grid.lon2d
    lat0 = float(lat[row, column])
    lon0 = float(lon[row, column])
    cosine = (np.sin(lat) * math.sin(lat0)
              + np.cos(lat) * math.cos(lat0) * np.cos(lon - lon0))
    return np.arccos(np.clip(cosine, -1.0, 1.0)) * float(grid.radius_km)


def build_domestication(grid, land, *, temp_annual=None, temp_coldest=None,
                        precip_mm=None, moisture=None, elevation=None,
                        summer_dryness=None, soil_fertility=None, slope=None,
                        biome_id=None, biogeography=None,
                        held: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """Wild stands, domestication centres, and the reach of each package.

    With ``biogeography`` (world/biogeography.build_realms), a package
    spreads within its cradle's realm and the realms joined to it by land
    first, and then across seas no wider than ``SEA_CROSSING_KM``.

    ``held`` (a local rebuild, world/local_rebuild.py): the saved
    ``centres`` (row, column, in order), the ``region`` around the edit and
    the saved ``relief_reference_m``; see :func:`_held_centres`."""
    land = np.asarray(land, dtype=bool)
    area = np.asarray(grid.cell_area_km2, dtype=float)

    stands = {}
    envelopes = np.zeros((len(CROPS),) + land.shape)
    for index, crop in enumerate(CROPS):
        envelope = crop_envelope(
            crop, land=land, temp_annual=temp_annual,
            temp_coldest=temp_coldest, precip_mm=precip_mm, moisture=moisture,
            elevation=elevation, summer_dryness=summer_dryness,
            soil_fertility=soil_fertility, slope=slope)
        envelopes[index] = envelope
        stands[crop["id"]] = envelope >= STAND_THRESHOLD

    stand_stack = envelopes >= STAND_THRESHOLD
    stand_count = stand_stack.sum(axis=0)
    roles = {}
    for index, crop in enumerate(CROPS):
        roles.setdefault(crop["role"], []).append(index)
    role_count = np.zeros(land.shape)
    for members in roles.values():
        role_count += stand_stack[members].any(axis=0)

    scale: Dict[str, Any] = {}
    mosaic = habitat_mosaic(grid, land, elevation, biome_id, record=scale,
                            reference=(held or {}).get("relief_reference_m"))

    # A cradle needs a package, a mosaic, and stands that are actually good
    # rather than merely present.
    #
    # Breadth counts as well as quality: taking only the mean of the best few
    # envelopes saturated at 1.0 across a quarter of the planet, so the
    # choice of cradle was effectively arbitrary. Multiplying by the share of
    # the whole inventory that grows there separates a place with everything
    # from a place with just enough.
    breadth = stand_stack.sum(axis=0) / float(len(CROPS))
    package_strength = (np.sort(envelopes, axis=0)[-MIN_STANDS:].mean(axis=0)
                        * breadth)
    eligible = (land & (stand_count >= MIN_STANDS)
                & (role_count >= MIN_ROLES) & (mosaic >= MIN_MOSAIC))
    cradle_score = np.where(eligible, package_strength * mosaic, 0.0)

    centres = []
    sites = (_held_centres(grid, cradle_score, eligible, held)
             if held is not None and held.get("centres") is not None
             else _greedy_centres(grid, cradle_score, eligible, CENTRE_SEPARATION_KM, MAX_CENTRES))
    for order, (row, column) in enumerate(sites):
        founders = [CROPS[index]["id"] for index in range(len(CROPS))
                    if stand_stack[index, row, column]]
        centres.append({
            "id": f"cradle_{order:02d}",
            "latitude_deg": round(float(np.rad2deg(grid.lat2d[row, column])), 3),
            "longitude_deg": round(float(np.rad2deg(grid.lon2d[row, column])), 3),
            "row": int(row), "column": int(column),
            "founder_crops": founders,
            "roles": sorted({CROPS[CROP_INDEX[name]]["role"]
                             for name in founders}),
            "package_strength": round(float(package_strength[row, column]), 4),
            "habitat_mosaic": round(float(mosaic[row, column]), 4),
        })

    # Farming reaches where its own package still grows, within a walk of its
    # origin. A crop stops at the edge of its envelope, which is why this is
    # not simply "everywhere warm".
    farmed = np.zeros(land.shape, dtype=bool)
    origin = np.full(land.shape, -1, dtype=np.int16)
    reaches = []
    for index, centre in enumerate(centres):
        distance = _great_circle_km(grid, centre["row"], centre["column"])
        members = [CROP_INDEX[name] for name in centre["founder_crops"]]
        grows = envelopes[members].max(axis=0) >= STAND_THRESHOLD
        reaches.append(land & grows & (distance <= SPREAD_REACH_KM))
    stages = [reaches]
    if biogeography is not None and biogeography.get("realms"):
        home, across = _realm_stages(biogeography, centres)
        stages = [[reach & home[i] for i, reach in enumerate(reaches)],
                  [reach & across[i] for i, reach in enumerate(reaches)]]
    reached = [np.zeros(land.shape, dtype=bool) for _ in centres]
    for stage in stages:
        for index, reach in enumerate(stage):
            origin = np.where(reach & ~farmed, index, origin)
            farmed |= reach
            reached[index] |= reach
    for centre, reach in zip(centres, reached):
        centre["reached_km2"] = round(float(area[reach].sum()), 1)
        centre["reached_land_share"] = round(
            float(area[reach].sum() / max(area[land].sum(), 1.0)), 4)

    land_area = max(float(area[land].sum()), 1.0)
    return {
        "schema_version": SCHEMA_VERSION,
        "crops": [{key: crop[key] for key in ("id", "name", "role", "note")}
                  for crop in CROPS],
        "centre_count": len(centres),
        "centres": centres,
        "farmed_land_share": round(float(area[farmed].sum() / land_area), 4),
        "wild_stand_land_share": {
            crop["id"]: round(
                float(area[stands[crop["id"]]].sum() / land_area), 4)
            for crop in CROPS
        },
        "eligible_cradle_land_share": round(
            float(area[eligible].sum() / land_area), 5),
        # The relief the mosaic was read against, unrounded, for a local rebuild.
        "mosaic_relief_reference_m": scale.get("relief_reference_m"),
        "stand_count": stand_count.astype(np.int16),
        "wild_stands": stand_stack,
        "farming_potential": np.where(land, package_strength, 0.0),
        "habitat_mosaic_field": mosaic,
        "farmed": farmed,
        "farming_origin": origin,
    }


def _realm_stages(biogeography: Mapping[str, Any], centres):
    """Per centre: the ground of its own realm group, and of the groups a
    narrow sea away."""
    from .biogeography import land_groups
    realm = np.asarray(biogeography["realm_map"])
    group = np.asarray(land_groups(biogeography), dtype=np.int64)
    gap = np.asarray([[np.inf if value is None else value for value in row]
                      for row in biogeography["gap_km"]], dtype=float)
    group_map = np.where(realm >= 0, group[np.maximum(realm, 0)], -1)
    home, across = [], []
    for centre in centres:
        own = int(realm[centre["row"], centre["column"]])
        if own < 0:
            home.append(np.zeros(realm.shape, bool))
            across.append(np.zeros(realm.shape, bool))
            continue
        mine = np.flatnonzero(group == group[own])
        near = {int(group[b]) for b in range(len(group))
                if group[b] != group[own] and gap[mine, b].min() <= SEA_CROSSING_KM}
        home.append(group_map == group[own])
        across.append(np.isin(group_map, sorted(near)))
    return home, across


def summarise(result: Mapping[str, Any]) -> Dict[str, Any]:
    """The JSON-safe part: everything except the rasters."""
    return {key: value for key, value in result.items()
            if not isinstance(value, np.ndarray)}
