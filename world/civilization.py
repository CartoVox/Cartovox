"""
Where people would actually settle.

Rather than sprinkling cities at random, this scores every land cell on the
things that historically decided where dense societies formed, then picks
hearths by greedy selection with a minimum separation so cradles do not all
pile into one river valley.

The single most important term is the irrigation bonus: the great early
civilisations did not appear where rainfall was highest, they appeared where a
big river crossed a dry, warm plain. Egypt, Mesopotamia, the Indus and the
Yellow River are all that pattern. Rain-fed temperate farmland scores well too,
but it produces broad settlement rather than a hearth.
"""

from types import SimpleNamespace

import numpy as np

from .settlement_site import site_lonlat
from .sphere import jump_flood_distance, smoothstep
from .biomes import BIOME_INDEX, BIOME_NAMES, POLAR_CLASSES, POLAR_WARMEST_C

#: The share of the water weight (``w_water``) a place within reach of water
#: it can draw on all year earns: a reliable river, fresh lake, oasis or
#: spring in full, a flooding river half (decision_maps.irrigation_credit).
#: The discharge term alone favoured a great river that runs dry in summer
#: over a spring-fed oasis; this is modest beside it (0.5) and farming (0.42
#: of the whole), so it moves a town between near-equal sites, not across a
#: continent: on two 360x180 worlds 13% of towns, at most one capital and six
#: regional centres moved, and the share of settlements on water they can
#: draw on all year rose from 31% to 37%. At 0.3, 22-26% of towns and three
#: capitals moved.
RELIABLE_WATER_SHARE = 0.15

#: What an oasis or spring in the desert adds to a town site's score (the
#: suitability runs 0 to 1). Desert sources farm too little to draw a
#: settlement on farming alone, yet real deserts have their oasis towns,
#: watering and trading stops (Siwa, Kharga, Palmyra, Ghadames). Only the
#: town tier reads it: a capital or regional centre is chosen exactly as
#: before. In full it lifts a typical desert oasis to where a world's
#: weakest towns score, so the better ones gain a town and the rest stay
#: springs: on two desert-heavy 360x180 worlds 15 and 14 towns stood at
#: desert oases (from 0 and 1) and 4% of towns moved; on Earth-like ones
#: one or two did.
OASIS_TOWN_BONUS = 0.25
#: Desert, not steppe: the bonus is full on ground drier than this Köppen
#: aridity and gone by ``OASIS_TOWN_STEPPE_ARIDITY``, either side of the
#: desert line at 0.5. A spring in grassland is a well, not a stop the
#: road has to make; across the semi-arid band it moved a town in four.
OASIS_TOWN_DESERT_ARIDITY = 0.4
OASIS_TOWN_STEPPE_ARIDITY = 0.6

#: How far a saved settlement's score may fall below the site that would
#: take its place before a whole rebuild moves it (`Civilization.previous`).
#: An island built in the open sea moved the score at settlements 2,000 km
#: and more away by 0.08% at the median, 1.4% at the 95th percentile and 5%
#: at the 99th (400 sites, 8 worlds), and 24 names moved there; held at 5%,
#: 3 did, each a site whose own ground changed (its river fell 14-25% or
#: its biome turned, and its soil with it) and lost 5.6-24% of its score.
#: Losing a river costs a site more than this (w_water is 0.13 of the
#: weights), and a town on ground lowered into the sea or a lake, or under
#: a ridge that cost it 12-14%, was placed again in the measurements
#: (docs/scientific-evidence/town-hysteresis-2026-10-24).
HOLD_MARGIN = 0.05


CRADLE_TYPES = [
    "river-valley irrigation",
    "rain-fed agrarian heartland",
    "maritime / archipelagic",
    "highland basin",
    "monsoon delta",
    "steppe margin / pastoral",
]

#: The character of a settlement too cold to raise a crop. It is not one of
#: the founding-hearth types above: a cradle is where a farming society
#: formed, so cradle selection never reaches for one of these for variety.
COLD_MARGIN = "cold margin / hunting and herding"

#: The biome classes the map draws where no month reaches POLAR_WARMEST_C
#: (10 °C, imported from biomes): the polar line, below which the species
#: ranges seldom grow grain.
POLAR_BIOMES = POLAR_CLASSES
_POLAR_IDS = frozenset(BIOME_INDEX[key] for key in POLAR_BIOMES)
_POLAR_NAMES = frozenset(BIOME_NAMES[BIOME_INDEX[key]] for key in POLAR_BIOMES)


#: The warmest month (°C) under which no one settles at all, and the one
#: over which the cold no longer counts against a site. Earth's northernmost
#: towns stand on coasts whose warmest month reaches about +4 °C.
THAW_LINE_C = (-2.0, 4.0)


def liveable_ground(warmest_c, ice_fraction=None, biome=None,
                    vocabulary="terran") -> np.ndarray:
    """How far a cell is ground anyone could live on, 0 to 1: none on an
    ice sheet or on ground the map draws as standing ice (the ``frozen``
    trait: a surveyed ice shelf carries no ice fraction), none where the
    warmest month stays under :data:`THAW_LINE_C`. Ice is read by trait,
    not by biome name, so a planet's own vocabulary decides it."""
    warm = np.asarray(warmest_c, dtype=float)
    out = smoothstep(*THAW_LINE_C, warm)
    if ice_fraction is not None:
        out = out * (1.0 - np.clip(np.asarray(ice_fraction, dtype=float), 0.0, 1.0))
    if biome is not None:
        from .biome_traits import get_vocabulary
        frozen = get_vocabulary(vocabulary).weight(np.asarray(biome), "frozen")
        out = out * (1.0 - np.clip(frozen, 0.0, 1.0))
    return out


def too_cold_to_farm(warmest_c, biome=None) -> bool:
    """Whether a site is too cold to ripen a crop.

    Where no month reaches ``POLAR_WARMEST_C``, or where the biome map draws
    the site as tundra, polar desert or ice. The simulation draws the two on
    the same line (its smoothing never crosses it), but an author's biome
    guide or edit can draw tundra on warmer ground, and a world saved before
    that rule carries smoothed cells across it; the readers (the settlement
    kind, its goods, its city plan and the Agricultural calendar) must not
    call that farmland while the map and the dossier call it tundra.
    ``biome`` is a biome id or its display name ("Tundra").
    """
    try:
        if warmest_c is not None and float(warmest_c) < POLAR_WARMEST_C:
            return True
    except (TypeError, ValueError):
        pass
    if biome is None:
        return False
    if isinstance(biome, str):
        return biome in _POLAR_NAMES
    try:
        return int(biome) in _POLAR_IDS
    except (TypeError, ValueError):
        return False


def settlement_too_cold(place, warmest_c=None) -> bool:
    """Whether a settlement is too cold to ripen a crop, as its kind, its
    market's goods, its city plan, the town builder and its dossier read it.

    A cold-margin town is. Otherwise the record's own ``too_cold_to_farm``,
    written with its kind (``Civilization._too_cold``: past the polar line,
    or the Agricultural calendar's seasons too cold where they are wet
    enough), decides; a record without one (a hand-made place) is read on
    the polar line from its warmest month (``warmest_c`` when it has none)
    and biome.
    """
    if str(place.get("kind") or "") == COLD_MARGIN:
        return True
    verdict = place.get("too_cold_to_farm")
    if verdict is not None:
        return bool(verdict)
    warmest = place.get("temp_warmest_c")
    return too_cold_to_farm(warmest_c if warmest is None else warmest,
                            str(place.get("biome") or "") or None)


def too_cold_by_seasons(place, warmest_c=None) -> bool:
    """Too cold to farm (``settlement_too_cold``) though a month reaches
    10 °C and the map draws no polar ground there: the seasons wet enough to
    grow in are all under 10 °C (decision_maps.seasons_too_cold)."""
    warmest = place.get("temp_warmest_c")
    return (settlement_too_cold(place, warmest_c)
            and not too_cold_to_farm(warmest_c if warmest is None else warmest,
                                     str(place.get("biome") or "") or None))


def settlement_too_dry(place) -> bool:
    """Whether a settlement is too dry to ripen a crop, as its kind, its
    market's goods, its city plan, the town builder and its dossier read it:
    the record's own ``too_dry_to_farm`` (``Civilization._too_dry``: no
    season is a growing window, one would be were its fields watered, and no
    reliable river or fresh lake lies within reach to water them). A town
    too cold to farm is read as that instead, and a record without the
    verdict (a hand-made place) as neither."""
    return bool(place.get("too_dry_to_farm")) and not settlement_too_cold(place)


def settlement_cannot_farm(place, warmest_c=None) -> bool:
    """Too cold (``settlement_too_cold``) or too dry
    (``settlement_too_dry``) to ripen a crop: no fields, no crop in its
    market."""
    return settlement_too_cold(place, warmest_c) or bool(place.get("too_dry_to_farm"))


#: A settlement this near the sea (km from its centre to the sea's edge) is
#: on the coast: the maritime kind, a culture called coastal, a coat of arms
#: with an anchor and the Planet Advisor's "coastal" all read this one line
#: (see lives_by_the_sea). They used to read the distance between cell
#: centres, each against its own number (80, 120, 80 and 150 km), so a
#: hearth 89 km from the shore was "on the coast". On the compact, Dim Star
#: and default test worlds every maritime town of the old test (under 80 km
#: between centres) is within 60 km of the shore.
COASTAL_KM = 60.0


def lives_by_the_sea(place) -> bool:
    """A port, or within ``COASTAL_KM`` of the sea's edge: a settlement's
    saved "coastal", a culture called coastal, an anchor in its arms. (A
    port is the town of its stretch of coast ships sail to, which can be a
    cell or two back from the shore on a coarse grid.)"""
    try:
        shore = place.get("shore_distance_km")
        near = shore is not None and float(shore) < COASTAL_KM
    except (TypeError, ValueError, AttributeError):
        near = False
    return bool(near or (hasattr(place, "get") and place.get("port")))


#: How far inland a harbour's shelter is felt (km between cell centres): the
#: harbour field fades to nothing here, and a realm's capital this near the
#: sea, with a port on its ground, may be offered a Harbour Compact.
HARBOUR_REACH_KM = 220.0


def _scaled(values, scale):
    """``values`` on a 0..1 scale from ``scale``'s (min, max), as
    :func:`world.sphere.normalize` scales a field by its own."""
    lo, hi = scale
    if hi - lo < 1e-12:
        return np.full_like(values, 0.5)
    return (values - lo) / (hi - lo)


def shore_distance_km(grid, land, coast_dist, nearest_sea):
    """Distance from each land cell's centre to the edge of the sea.

    ``coast_dist`` (``sphere.jump_flood_distance`` from the sea) measures to
    the nearest sea cell's *centre*, so a town on a cell that touches the
    sea read 30-70 km "to the sea". This takes off the part of that line
    that lies inside the sea cell, and reads a cell that touches the sea
    (one of its eight neighbours is sea) as on the coast, 0 km: the map
    cannot place the shore more finely than its cells.

    On a flat world's plane (world/planar_grid.py) every cell is a square of
    ``cell_km``: the line's part inside the sea cell is read on it, east
    and west wrapping only on a torus.
    """
    if getattr(grid, "plane", False):
        return _plane_shore_distance_km(grid, land, coast_dist, nearest_sea)
    h, w = grid.h, grid.w
    land = np.asarray(land, dtype=bool)
    seed = np.asarray(nearest_sea).reshape(h, w)
    known = seed >= 0
    sj, si = np.divmod(np.maximum(seed, 0), w)
    rows = np.arange(h)[:, None]
    cols = np.arange(w)[None, :]
    ns_km = np.pi * grid.radius_km / h
    ew_km = 2.0 * np.pi * grid.radius_km / w
    sea_lat = np.deg2rad(90.0 - (sj + 0.5) * 180.0 / h)
    mid_lat = np.deg2rad(90.0 - ((sj + rows) / 2.0 + 0.5) * 180.0 / h)
    dx = ((si - cols + w // 2) % w - w // 2) * ew_km * np.cos(mid_lat)
    dy = (sj - rows) * ns_km
    norm = np.maximum(np.hypot(dx, dy), 1e-9)
    ux, uy = np.abs(dx) / norm, np.abs(dy) / norm
    half_ew = 0.5 * ew_km * np.maximum(np.cos(sea_lat), 1e-6)
    with np.errstate(divide="ignore"):
        inside = np.minimum(np.where(ux > 1e-9, half_ew / ux, np.inf),
                            np.where(uy > 1e-9, 0.5 * ns_km / uy, np.inf))
    shore = np.maximum(np.asarray(coast_dist, dtype=float) - np.where(known, inside, 0.0), 0.0)
    touching = grid.neighbors8(~land).any(axis=0)
    return np.where(land & ~touching, shore, 0.0)


def _plane_shore_distance_km(grid, land, coast_dist, nearest_sea):
    """:func:`shore_distance_km` on a flat world's plane."""
    h, w = grid.h, grid.w
    land = np.asarray(land, dtype=bool)
    seed = np.asarray(nearest_sea).reshape(h, w)
    known = seed >= 0
    sj, si = np.divmod(np.maximum(seed, 0), w)
    rows = np.arange(h)[:, None]
    cols = np.arange(w)[None, :]
    dx = (si - cols).astype(float)
    dy = (sj - rows).astype(float)
    if grid.wraps:
        dx = dx - w * np.round(dx / w)
    if getattr(grid, "wraps_y", grid.wraps):
        dy = dy - h * np.round(dy / h)
    dx, dy = dx * grid.cell_km, dy * grid.cell_km
    norm = np.maximum(np.hypot(dx, dy), 1e-9)
    ux, uy = np.abs(dx) / norm, np.abs(dy) / norm
    half = 0.5 * grid.cell_km
    with np.errstate(divide="ignore"):
        inside = np.minimum(np.where(ux > 1e-9, half / ux, np.inf),
                            np.where(uy > 1e-9, half / uy, np.inf))
    shore = np.maximum(np.asarray(coast_dist, dtype=float) - np.where(known, inside, 0.0), 0.0)
    touching = grid.neighbors8(~land).any(axis=0)
    return np.where(land & ~touching, shore, 0.0)


def _plane_cell_km(grid, a: int, b: int) -> float:
    """The straight km between two cells (flat indices) of a flat world's
    plane, the nearest way round a torus."""
    ja, ia = divmod(int(a), grid.w)
    jb, ib = divmod(int(b), grid.w)
    return float(grid.distance_km(grid.x_km[ia], grid.y_km[ja], grid.x_km[ib], grid.y_km[jb]))


class Civilization:
    def __init__(self, grid, cfg, elev, land, climate, hydro, biome_id, canopy,
                 aridity, surface=None, resources=None, farming=None,
                 anchors=None, adopt=None, groundwater=None, held=None,
                 previous=None, flooded=None, barred=None):
        self.g = grid
        # Ground under the author's reservoirs (world/dams.py): no town stands
        # there, so the villages a dam drowns move away. None for most worlds.
        self.flooded = flooded
        # Ground nobody can live on at all (a ring's strip exposed to space,
        # world/flat_peoples.py): it scores nothing. None for most worlds.
        self.barred = barred
        self.cfg = cfg
        self.elev = elev
        self.land = land
        self.climate = climate
        self.hydro = hydro
        self.biome = biome_id
        self.canopy = canopy
        self.aridity = aridity
        self.surface = surface
        self.resources = resources
        # Where a founder crop package actually grows. Only consulted when
        # `use_domestication_hearths` is set, because letting it decide by
        # default would move the cities of every world already made.
        self.farming = farming
        # Cells an author pinned on the realm roster. These are taken before
        # selection begins; everything else is chosen exactly as before, so a
        # world with no roster is untouched.
        self.anchors = list(anchors or [])
        # Roster realms with no place of their own (`nation_brief.
        # unhomed_realms`): the model's own best hearths carry their names.
        self.adopt = list(adopt or [])
        # The aquifers (aquifers.build_aquifers): where the water table
        # lies and how much rock holds it, which find the oases and springs
        # (decision_maps.groundwater_sources). None: no oasis waters a field.
        self.groundwater = groundwater
        # The saved world's peoples, held outside the area a local rebuild
        # reaches (world/local_peoples.py): its suitability scale and sites.
        self.held = held
        # The saved world's settlements, as cells by tier in their saved
        # order (world/name_continuity.previous_cells), on a whole rebuild.
        # A greedy top-N moves a marginal town for any edit anywhere: an
        # island in the open sea shifts the planet's rain by a fraction of a
        # percent, and a town that won its slot by less than that loses it.
        # So each one keeps its place unless the site that would take it
        # scores more than HOLD_MARGIN better (`_hold`). None: a new world,
        # chosen afresh.
        self.previous = previous or {}
        # What the selection itself chose, by tier (`pick_centres`), and
        # whether it held a saved site over a better new one doing it.
        self.selected = None
        self.substituted = False

    # ------------------------------------------------------------------

    def score(self):
        g, cfg = self.g, self.cfg
        L = self.land
        t_ann = self.climate.temp_annual
        t_cold = self.climate.temp_coldest
        t_hot = self.climate.temp_warmest
        p_ann = self.climate.precip_annual
        slope = self.hydro.max_slope
        elev = self.elev

        coast_dist, nearest_sea = jump_flood_distance(g, ~L)
        self.coast_dist = coast_dist
        self.shore_dist = shore_distance_km(g, L, coast_dist, nearest_sea)

        # -- growing season ------------------------------------------------
        temps = np.stack([s["temperature"] for s in self.climate.seasons.values()])
        growing = (temps > 6.0).sum(axis=0) / temps.shape[0]
        heat_stress = smoothstep(40.0, 30.0, t_hot)
        frost = smoothstep(-26.0, -4.0, t_cold)
        season = growing * heat_stress * frost

        # -- water ---------------------------------------------------------
        disch = self.hydro.discharge_m3yr
        # Scaled by the world's own range of rivers, or by the saved world's
        # where a local rebuild holds it, so an edit's river does not rescale
        # every other one.
        river_log = np.log10(np.maximum(disch, 1.0))
        river_scale = (self.held.scale["river"] if self.held is not None
                       else (float(np.min(river_log)), float(np.max(river_log))))
        river = smoothstep(0.55, 0.95, _scaled(river_log, river_scale))
        rain_ok = smoothstep(0.55, 1.25, self.aridity) * smoothstep(3.6, 2.2, self.aridity)

        # The hydraulic-civilisation term: a big river through dry warm country.
        irrigation = river * smoothstep(1.15, 0.45, self.aridity) * smoothstep(8.0, 19.0, t_ann)

        # -- soil ----------------------------------------------------------
        # New worlds carry a measured pedology layer. Retain the old compact
        # proxy for legacy callers and focused unit tests that do not construct
        # the full surface-geology pipeline.
        if self.surface is not None:
            soil = np.asarray(self.surface.fertility, dtype=float)
            soil_workability = (
                (1.0 - 0.72 * np.asarray(self.surface.rockiness, dtype=float))
                * (0.55 + 0.45 * np.asarray(self.surface.drainage, dtype=float))
                * smoothstep(0.12, 0.85,
                             np.asarray(self.surface.soil_depth_m, dtype=float))
            )
        else:
            floodplain = smoothstep(0.006, 0.0008, slope) * smoothstep(
                6000.0, 60000.0, self.hydro.drainage_km2)
            young_crust = smoothstep(1400.0, 200.0, self._distance_to_relief())
            soil = np.clip(
                0.35 + 0.75 * floodplain + 0.30 * young_crust, 0.0, 1.0)
            soil_workability = np.ones_like(soil)

        # -- terrain workability -------------------------------------------
        workable = (smoothstep(0.05, 0.006, slope)
                    * smoothstep(3600.0, 900.0, elev)
                    * soil_workability)

        # -- sea access and harbours ---------------------------------------
        landf = L.astype(float)
        enclosure = g.smooth(landf, passes=9, weight=0.55)
        shallow_water = (~L) & (elev > -260.0)
        sheltered = np.where(shallow_water, enclosure, 0.0)
        harbour = g.smooth(sheltered, passes=5, weight=0.55)
        harbour = np.where(L, harbour, 0.0) * smoothstep(HARBOUR_REACH_KM, 0.0, coast_dist)
        sea_access = smoothstep(400.0, 0.0, coast_dist)
        tides = getattr(self.hydro, "tides", None)
        if tides is not None and tides.enabled:
            tidal_range = tides.coastal_range_m
            # Moderate tides flush harbours and open estuaries; extreme ranges
            # expose broad flats and make fixed quays difficult. The effect is
            # useful but subordinate to the actual shape of the harbour.
            tidal_port = (smoothstep(0.25, 1.8, tidal_range)
                          * smoothstep(11.0, 4.5, tidal_range))
            harbour *= 0.78 + 0.42 * tidal_port
            intertidal_cost = 1.0 - 0.28 * tides.intertidal_fraction
        else:
            tidal_range = np.zeros_like(elev)
            tidal_port = np.zeros_like(elev)
            intertidal_cost = 1.0

        # -- metals, stone and defensible ground ---------------------------
        d_relief = self._distance_to_relief()
        # Best is *near* mountains, not in them: ore and timber within reach,
        # farmland underfoot.
        highland_access = np.exp(-(((d_relief - 190.0) / 230.0) ** 2))
        resource_development = (
            np.asarray(self.resources.development_potential, dtype=float)
            if self.resources is not None else np.zeros_like(elev, dtype=float)
        )

        # -- penalties -----------------------------------------------------
        jungle_cost = 1.0 - 0.30 * smoothstep(0.75, 0.98, self.canopy) * smoothstep(
            18.0, 25.0, t_ann)
        from .biome_traits import get_vocabulary
        terrain = get_vocabulary(getattr(cfg, "biome_vocabulary", "terran"))
        # Fever is the old wetland penalty; soft ground is its own: nobody
        # builds on a quaking bog or a tidal flat, feverish or not. Weights,
        # not memberships, so a marsh's edge is poor ground rather than none.
        disease = 1.0 - 0.22 * terrain.weight(self.biome, "fevered")
        disease *= 1.0 - 0.2 * terrain.weight(self.biome, "waterlogged")

        # -- combine -------------------------------------------------------
        # Irrigation and rainfall are weighted to be roughly peers. Pushing the
        # irrigation term much above rain-fed farming makes every hearth on the
        # planet a desert river valley; the historical record has both patterns,
        # and the other terms should be free to break the tie.
        agriculture = season * soil * np.clip(
            rain_ok + cfg.irrigation_gain * irrigation, 0.0, 1.6)

        # Water to draw on all year: a reliable river, fresh lake, oasis or
        # spring within reach, a flooding river half (the calendar's own).
        reliable = self._irrigation_credit()
        reliable = (np.zeros_like(elev, dtype=float) if reliable is None
                    else np.asarray(reliable, dtype=float))

        raw = (
            cfg.w_agriculture * agriculture
            + cfg.w_water * (0.5 * river + 0.5 * irrigation
                             + RELIABLE_WATER_SHARE * reliable)
            + cfg.w_coast * (0.6 * harbour + 0.4 * sea_access)
            + cfg.w_terrain * workable
            + cfg.w_highland * highland_access
            + cfg.w_season * season
            + cfg.w_resources * resource_development
        ) * jungle_cost * disease * intertidal_cost

        if self.farming is not None and getattr(
                cfg, "use_domestication_hearths", False):
            # A settlement still needs everything else it always needed; what
            # this adds is that agriculture cannot begin where no package of
            # wild crops grows. Ground with no package is not forbidden, only
            # much poorer — foraging and herding are not nothing.
            reach = np.clip(np.asarray(self.farming, dtype=float), 0.0, 1.0)
            raw = raw * (0.28 + 0.72 * reach)

        raw = np.where(L, raw, 0.0)
        raw = np.where(self.hydro.water, raw * 0.15, raw)      # not on the lake itself
        raw = g.smooth(raw, passes=2, weight=0.3) * L
        # Nobody founds a town on an ice sheet or where no month thaws. The
        # harbour, the workable ground and the mountains near by still scored
        # there, so a tidally locked world's night side, at -100 C, took
        # cities and realm seats (world sweep, 2026-12-11). After the
        # smoothing, which would carry a thawed coast's score onto the ice.
        live = liveable_ground(t_hot, getattr(self.climate, "ice_fraction", None), self.biome,
                               getattr(self.cfg, "biome_vocabulary", "terran"))
        raw = raw * live
        # The ground a realm can rule: settlement.build_realms measures its
        # ruled share and its wilderness over this, not over the ice.
        self.liveable = L & (live > 0.0)
        if getattr(self, "flooded", None) is not None:
            raw = np.where(self.flooded, 0.0, raw)

        self.components = {
            "agriculture": agriculture * L,
            "irrigation": irrigation * L,
            "reliable_water": reliable * L,
            "harbour": harbour * L,
            "tidal_port": tidal_port * L,
            "workable": workable * L,
            "highland_access": highland_access * L,
            "growing_season": season * L,
            "soil_fertility": soil * L,
            "soil_workability": soil_workability * L,
            "resource_development": resource_development * L,
        }
        raw_scale = (self.held.scale["raw"] if self.held is not None
                     else (float(np.min(raw)), float(np.max(raw))))
        self.scale = {"river": river_scale, "raw": raw_scale}
        self.suitability = np.clip(_scaled(raw, raw_scale) * L, 0.0, 1.0)
        if getattr(self, "barred", None) is not None:
            self.suitability = np.where(self.barred, 0.0, self.suitability)
            self.liveable = self.liveable & ~self.barred
        if self.held is not None:
            # Outside the area the edit reaches the ground scores as it did.
            self.suitability = np.where(self.held.region, self.suitability,
                                        self.held.suitability)
        return self.suitability

    def _distance_to_relief(self):
        if not hasattr(self, "_drelief"):
            rugged = self.land & (self.elev > 1500.0)
            if not rugged.any():
                rugged = self.land & (self.elev > np.percentile(self.elev[self.land], 92))
            d, _ = jump_flood_distance(self.g, rugged)
            self._drelief = d
        return self._drelief

    # ------------------------------------------------------------------

    def _exclude(self, work, idx, min_sep_km):
        """Zero the score within `min_sep_km` of one site."""
        g = self.g
        h, w = g.h, g.w
        if getattr(g, "plane", False):
            # A flat world's plane: the straight distance from the site.
            j, i = divmod(int(idx), w)
            east, north = g.offsets_km(g.x_km[i], g.y_km[j])
            work[(np.hypot(east, north) < min_sep_km).reshape(-1)] = 0.0
            return
        dlat_km = np.pi * g.radius_km / h
        j, i = divmod(int(idx), w)
        dj = int(np.ceil(min_sep_km / max(dlat_km, 1e-6))) + 1
        lat = np.deg2rad(g.lat2d_deg[j, i])
        dlon_km = max(2 * np.pi * g.radius_km * np.cos(lat) / w, 1e-6)
        di = int(np.ceil(min_sep_km / dlon_km)) + 1
        # Only the cells within the radius can be affected, so the test runs
        # on a window rather than on the whole sphere. At several hundred
        # sites a full-globe arccos per pick is most of the run.
        if di >= w // 2 or dj >= h // 2:
            d = np.arccos(np.clip(g.xyz.reshape(-1, 3) @ g.xyz[j, i], -1, 1))
            work[d * g.radius_km < min_sep_km] = 0.0
            return
        rows = np.arange(max(0, j - dj), min(h, j + dj + 1))
        cols = np.mod(np.arange(i - di, i + di + 1), w)
        sel = np.ix_(rows, cols)
        dd = np.arccos(np.clip(g.xyz[sel] @ g.xyz[j, i], -1, 1)) * g.radius_km
        blk = work.reshape(h, w)
        blk[sel] = np.where(dd < min_sep_km, 0.0, blk[sel])

    @staticmethod
    def _hold(work, idx, standing):
        """The site to take instead of ``idx``: the best saved one still
        standing, unless ``idx`` scores more than HOLD_MARGIN better.

        A saved site the tier has excluded, or on ground that no longer
        scores (sea, a lake, ice, sealed ground), is not standing. One that
        lost more than the margin to ground that really changed -- a river
        moved, the land raised or drowned -- gives way.
        """
        if not standing or idx in standing:
            return idx
        held = max(standing, key=lambda cell: float(work[cell]))
        if work[held] > 0.02 and work[held] >= (1.0 - HOLD_MARGIN) * work[idx]:
            return int(held)
        return idx

    @staticmethod
    def _in_saved_order(picks, saved):
        """The saved sites among ``picks`` in their saved order, in the slots
        saved sites took: a capital's number is its place in the list, and
        two hearths that kept their sites but traded rank traded every name
        the realms and peoples carry. A new site keeps the slot it was taken in.
        """
        rank = {}
        for position, cell in enumerate(saved):
            rank.setdefault(int(cell), position)
        kept = iter(sorted((cell for cell in picks if cell in rank), key=rank.get))
        return [next(kept) if cell in rank else cell for cell in picks]

    def pick_centres(self):
        """
        Greedy selection with a minimum separation on the sphere, per tier.

        Each tier gets its own exclusion radius and its own working copy of the
        score. Sharing one working field across tiers -- which is what this used
        to do -- meant a cradle's 1,400 km exclusion stayed carved out of the
        map for every later tier, so no town could exist within 1,400 km of a
        capital. Regional plates framed on a capital therefore showed exactly
        one settlement and an empty province around it, which is the opposite of
        how settlement works: the ground near a great city is the *most* settled
        ground there is.
        """
        cfg = self.cfg
        # "Don't add towns" has to mean none. The counts below only ever
        # displaced invented places one for one, so an author who pinned
        # three towns and asked for nothing more still got seven hearths.
        # A runaway-greenhouse world is one no one could live on: its
        # generated towns are none (world/runaway_greenhouse.py).
        from .runaway_greenhouse import peoples_mode
        mode = peoples_mode(cfg)
        if mode == "none":
            self.cradles, self.secondary, self.towns = [], [], []
            return self.cradles, self.secondary
        anchored, pinned_secondary, anchor_by_index = self._anchor_sites()
        authored = mode == "authored"
        if self.held is not None and not authored:
            self.selected = None
            return self._pick_held(anchored, pinned_secondary, anchor_by_index)
        chosen = self._choose(self.previous, anchored, pinned_secondary, anchor_by_index, authored)
        anchored, pinned_secondary = chosen.anchored, chosen.pinned_secondary
        seeded = chosen.seeded
        second_idx = pinned_secondary + seeded + chosen.secondary
        town_idx = chosen.towns
        # The placement's own choice, for the next rebuild to be checked
        # against (`settles`); what the author placed is not in it.
        self.selected = {"cradles": chosen.cradles, "seeded": seeded,
                         "secondary": chosen.secondary, "towns": town_idx}
        self.substituted = chosen.substituted

        # Anchored sites lead the cradle list, so a briefed realm is a
        # founding hearth rather than an afterthought.
        cradle_idx = anchored + [i for i in chosen.cradles if i not in anchored]
        self.cradles = [self._describe(i, True) for i in cradle_idx]
        self.secondary = [self._describe(i, False) for i in second_idx]
        self._mark_anchors(anchor_by_index)
        # A landmass seat is the only city on its continent, so it has to
        # outrank the realm-seat cut however modest its farmland is. Without
        # this a continent gains a city and stays 100% wilderness -- a named
        # dot on ground nobody rules.
        seeded_set = set(seeded)
        for rec, idx in zip(self.secondary, second_idx):
            rec["landmass_seat"] = idx in seeded_set
        self.towns = [self._describe(i, False) for i in town_idx]
        self._mark_ports()
        self._size_places()
        return self.cradles, self.secondary

    def _size_places(self, keep_saved=False):
        """Each place's people, from the ground that feeds it
        (world/settlement_population.py). ``keep_saved``: a local rebuild,
        where a place it kept keeps the people it was saved with: the
        ground's figure, before its roads grew it, which the roads are laid
        between and the growth after them starts from again
        (settlement_population.grow_at_crossroads)."""
        from .settlement_population import assign
        tiers = (self.cradles, self.secondary, self.towns)
        if not keep_saved:
            assign(self.g, self.suitability, self.land, self._lake(), tiers)
            return
        saved = [{key: rec[key] for key in ("population", "hinterland_people") if key in rec}
                 for rows in tiers for rec in rows]
        for before, rec in zip(saved, (rec for rows in tiers for rec in rows)):
            if "ground_population" in rec and "population" in before:
                before["population"] = rec["ground_population"]
        assign(self.g, self.suitability, self.land, self._lake(), tiers)
        for rec, before in zip((rec for rows in tiers for rec in rows), saved):
            if "population" in before:
                rec.update(before)

    def _lake(self):
        lake = getattr(self.hydro, "lake", None)
        return np.zeros_like(self.land, dtype=bool) if lake is None else lake

    def _anchor_sites(self):
        """The author's anchors: founding hearths, second-tier centres, and
        each anchor by its cell.

        Author anchors come first. They are not scored against each other or
        against the map: an author who pinned a homeland has already made
        the decision that selection would otherwise make.

        An anchor names the tier it belongs in. A pinned capital is a
        founding hearth; a town the author marked on the canvas is a
        second-tier centre, because a town that quietly outranked every
        hearth the model chose would answer a request nobody made. Anchors
        that name no tier are founding hearths, which is what the nation
        brief has always meant by one.
        """
        anchored = []
        pinned_secondary = []
        anchor_by_index = {}
        for anchor in self.anchors:
            index = int(anchor.get("index", -1))
            if not (0 <= index < self.suitability.size) or index in anchor_by_index:
                continue
            anchor_by_index[index] = anchor
            if str(anchor.get("tier") or "cradle") == "secondary":
                pinned_secondary.append(index)
            else:
                anchored.append(index)
        return anchored, pinned_secondary, anchor_by_index

    def settles(self, standing):
        """Whether a rebuild holding ``standing`` would choose this placement again.

        ``standing`` is this placement's sites as the next rebuild reads them
        (world/name_continuity.standing_cells); a checkpoint answers that
        rebuild only if it would (world/stage_checkpoint._fixed_point). Where
        they are the sites chosen and none was held over a better site, each
        step takes again the site it took. Otherwise -- a site held over a
        better one, which the next rebuild would weigh against the sites
        this one placed, or a town the author moved or removed -- the
        selection is asked again.
        """
        if self.selected is None:
            return True
        chosen = self.selected

        def same(cradles, seeded, secondary, towns):
            # A capital's number is its place in the list. A centre or town
            # standing on a cell it stood on keeps its number whatever order
            # it was taken in (name_continuity.keep_places).
            return (list(cradles) == list(chosen["cradles"])
                    and sorted(seeded) == sorted(chosen["seeded"])
                    and sorted(secondary) == sorted(chosen["secondary"])
                    and sorted(towns) == sorted(chosen["towns"]))

        standing = standing or {}
        anchors = {int(anchor.get("index", -1)) for anchor in self.anchors}
        kept = {tier: [cell for cell in standing.get(tier) or [] if cell not in anchors]
                for tier in ("cradles", "secondary", "towns")}
        if (not self.substituted and kept["cradles"] == list(chosen["cradles"])
                and sorted(kept["secondary"]) == sorted(chosen["seeded"] + chosen["secondary"])
                and sorted(kept["towns"]) == sorted(chosen["towns"])):
            return True
        from .runaway_greenhouse import peoples_mode
        mode = peoples_mode(self.cfg)
        again = self._choose(standing, *self._anchor_sites(), mode == "authored")
        return same(again.cradles, again.seeded, again.secondary, again.towns)

    def _choose(self, previous, anchored, pinned_secondary, anchor_by_index, authored):
        """The cells each tier chooses, holding the sites in ``previous`` (by
        tier, as ``self.previous`` holds them) where they still stand.

        Sets nothing on the placement, so a rebuild can also ask what the
        next one would choose (:meth:`settles`).
        """
        g, cfg = self.g, self.cfg
        w = g.w
        base = self.suitability.reshape(-1)
        exclude = self._exclude
        anchored, pinned_secondary = list(anchored), list(pinned_secondary)
        placed = list(anchored) + list(pinned_secondary)
        substituted = []

        def take(n, min_sep_km, diversify_types=False, score=None, standing=()):
            work = (base if score is None else score).copy()
            for idx in placed:
                exclude(work, idx, min_sep_km)
            standing = list(standing)
            out = []
            site_types = set()
            for _ in range(n):
                idx = int(np.argmax(work))
                if work[idx] <= 0.02:
                    break
                if diversify_types and out:
                    peak = float(work[idx])
                    candidate_count = min(768, int(np.count_nonzero(work > 0)))
                    if candidate_count:
                        top = np.argpartition(work, -candidate_count)[-candidate_count:]
                        # Variety among the hearth types only: a site too
                        # cold to farm is never taken for being different.
                        alternatives = []
                        for candidate in top:
                            candidate = int(candidate)
                            if work[candidate] < peak * 0.82:
                                continue
                            kind = self._site_kind(candidate)
                            if kind not in site_types and kind in CRADLE_TYPES:
                                alternatives.append(candidate)
                        if alternatives:
                            idx = max(alternatives, key=lambda candidate: work[candidate])
                held = self._hold(work, idx, standing)
                if held != idx:
                    substituted.append(idx)
                idx = held
                out.append(idx)
                site_types.add(self._site_kind(idx))
                exclude(work, idx, min_sep_km)
            placed.extend(out)
            return out

        def seed_unclaimed_landmasses(min_sep_km, min_area_km2, standing=()):
            """
            One centre on every substantial landmass that the global draw
            missed entirely.

            `take` is a global greedy over suitability, and a global greedy can
            shut a whole continent out: whichever landmass holds the highest
            peaks of the score sweeps the draw, and a continent that is merely
            slightly worse in absolute terms gets nothing. In one archipelago
            world that left an 18-million-square-kilometre continent -- larger
            than Africa, and with *better* 95th-percentile farmland than the
            winner -- with no city, no realm, and 100% wilderness, while 76% of
            the world's cities sat on a single landmass.

            Concentration is realistic; Afro-Eurasia really does hold most of
            Earth's ancient hearths. A blank continent is not. So the hearths
            are still drawn globally, and only landmasses that came away with
            nothing at all are given a seat here -- the smallest correction
            that stops a continent from being a coloured shape with no name.
            """
            from .analysis import label_components
            _lab, comps = label_components(g, self.land, min_area_km2=min_area_km2)
            if not comps:
                return []
            claimed = {int(_lab.reshape(-1)[idx]) for idx in placed}
            work = base.copy()
            for idx in placed:
                exclude(work, idx, min_sep_km)
            out = []
            for c in sorted(comps, key=lambda c: -c["area_km2"]):
                if c["id"] in claimed:
                    continue
                flat = c["cells"][:, 0] * w + c["cells"][:, 1]
                vals = work[flat]
                j = int(np.argmax(vals))
                # An ice sheet with no habitable cell stays empty, as it should.
                if vals[j] <= 0.02:
                    continue
                idx = int(flat[j])
                labels = _lab.reshape(-1)
                held = self._hold(work, idx, [cell for cell in standing
                                              if int(labels[cell]) == c["id"]])
                if held != idx:
                    substituted.append(idx)
                idx = held
                out.append(idx)
                exclude(work, idx, min_sep_km)
            placed.extend(out)
            return out

        # An anchored realm fills a cradle slot rather than adding one. The
        # author pinned where a founding hearth goes, not that the world
        # should have one more of them; the brief's own realm count is the
        # place to ask for more. Keeping only the author's places invents no
        # hearth at all, even when they placed none: "only the places I
        # place" with nothing placed is a world with no places yet, to be
        # drawn into (a briefed realm still gets one, below).
        # A nation added to a built world is the exception: the author asked
        # for one more, and the founding hearths the world already had stay.
        if authored:
            wanted = 0
        else:
            wanted = max(0, cfg.n_cradles - sum(
                1 for idx in anchored if not anchor_by_index[idx].get("added")))
        # A realm briefed by name alone still needs a hearth to be a realm.
        wanted = max(wanted, len(self.adopt))
        cradle_idx = self._in_saved_order(take(
            wanted, cfg.cradle_min_separation_km, diversify_types=True,
            standing=previous.get("cradles") or ()), previous.get("cradles") or ())
        if authored and not anchored and pinned_secondary:
            # Only towns were placed: the best-sited of them leads, so realms
            # and lore start from one of the author's own places.
            lead = max(pinned_secondary, key=lambda idx: float(base[idx]))
            pinned_secondary.remove(lead)
            anchored.append(lead)

        sec_sep = cfg.cradle_min_separation_km * 0.42
        seeded = ([] if authored else
                  seed_unclaimed_landmasses(sec_sep, cfg.settled_landmass_min_km2,
                                            standing=previous.get("secondary") or ()))
        # A pinned town fills a second-tier slot rather than adding one, for
        # the same reason a pinned homeland fills a cradle slot: the author
        # said where a town goes, not that the world should hold one more.
        second_idx = (
            [] if authored else take(
                max(0, cfg.n_secondary - len(seeded) - len(pinned_secondary)),
                sec_sep, standing=previous.get("secondary") or ()))
        # A third tier. Twenty-one places on a planet is a diagram; a regional
        # plate needs somewhere for a traveller to sleep between them. These
        # never appear on a world sheet -- there they would be a rash of specks.
        #
        # What the author placed comes out of this budget too. It used to be
        # taken whole: a tester who drew thirty towns got thirty more beside
        # them, and said so -- "I wanted what I created to take precedence
        # over what was simulated". The two tiers above already worked this
        # way and the comments above say why; this one did not, so the rule
        # was true of the places an author cared most about and false of the
        # ones there are most of.
        town_idx = [] if authored else take(
            max(0, cfg.n_towns - len(anchored) - len(pinned_secondary)),
            cfg.town_min_separation_km, score=self._town_score(),
            standing=previous.get("towns") or ())

        return SimpleNamespace(anchored=anchored, pinned_secondary=pinned_secondary,
                               cradles=cradle_idx, seeded=seeded, secondary=second_idx,
                               towns=town_idx, substituted=bool(substituted))

    def _mark_anchors(self, anchor_by_index):
        # Preserve the stable realm roster identity on the hearth it pinned,
        # and the author's own name on a site they placed by hand. Naming can
        # then apply a realm-level language lock without guessing from
        # coordinates, and put a drawn city's name on the cell it was drawn on
        # instead of on whichever settlement came out nearest to it.
        for record in self.cradles + self.secondary:
            anchor = anchor_by_index.get(int(record["index"]))
            if anchor is None:
                continue
            record["nation_realm_id"] = anchor.get("id")
            record["nation_realm_name"] = anchor.get("realm")
            if anchor.get("name"):
                record["pinned_name"] = str(anchor["name"])
            if anchor.get("pinned"):
                record["pinned_site"] = True
                record["pinned_moved_km"] = anchor.get("moved_km")
        # The model's own hearths, best first, take the briefed realms that
        # named no place; the names then follow the hearth like any other.
        free = [record for record in self.cradles
                if int(record["index"]) not in anchor_by_index]
        for record, realm in zip(free, self.adopt):
            record["nation_realm_id"] = realm.get("id")
            record["nation_realm_name"] = realm.get("realm")

    def _pick_held(self, anchored, pinned_secondary, anchor_by_index):
        """The saved world's sites, chosen again only inside the held region.

        A local rebuild (world/local_peoples.py) keeps every hearth, centre
        and town that stands outside the area its edit reaches, record and
        all. Each tier then takes back as many sites inside that area as it
        held there, best first by the same scores, apart from every site it
        keeps by the separation of the later tier of the two (as a full
        placement leaves them), and each new site takes the slot of the
        nearest one it replaces, so the lists keep their order.
        """
        held, cfg = self.held, self.cfg
        region = np.asarray(held.region, dtype=bool).reshape(-1)
        # Outside this footprint we keep each saved farming verdict.
        # Authored anchors are described afresh, even across the planet.
        self._farm_sites = np.array(held.region, dtype=bool, copy=True)
        self._farm_sites.flat[list(anchored) + list(pinned_secondary)] = True
        sec_sep = cfg.cradle_min_separation_km * 0.42
        tiers = (("cradles", cfg.cradle_min_separation_km, self.suitability.reshape(-1), True),
                 ("secondary", sec_sep, self.suitability.reshape(-1), False),
                 ("towns", cfg.town_min_separation_km, self._town_score(), False))
        separation = [sep for _name, sep, _score, _primary in tiers]
        authored = set(anchor_by_index)

        def kept_record(rec):
            row = dict(rec)
            for key in ("nation_realm_id", "nation_realm_name", "pinned_name",
                        "pinned_site", "pinned_moved_km"):
                row.pop(key, None)
            return row

        # An author's site is placed as an anchor again, wherever it now lands.
        saved = {name: [rec for rec in held.sites.get(name) or []
                        if not any(key in rec for key in ("pinned_name", "pinned_site"))
                        and int(rec["index"]) not in authored]
                 for name, *_rest in tiers}
        standing = [(0 if index in anchored else 1, index)
                    for index in list(anchored) + list(pinned_secondary)]
        standing += [(tier, int(rec["index"])) for tier, (name, *_rest) in enumerate(tiers)
                     for rec in saved[name] if not region[int(rec["index"])]]
        lists = {}
        for tier, (name, sep, score, primary) in enumerate(tiers):
            inside = [rec for rec in saved[name] if region[int(rec["index"])]]
            picks = []
            if inside:
                work = np.where(region, score, 0.0)
                for other, index in standing:
                    self._exclude(work, index, separation[max(tier, other)])
                for _ in range(len(inside)):
                    idx = int(np.argmax(work))
                    if work[idx] <= 0.02:
                        break
                    picks.append(idx)
                    self._exclude(work, idx, sep)
                standing += [(tier, idx) for idx in picks]
            # Each new site takes the slot of the nearest site it replaces.
            free = list(picks)
            rows = []
            for rec in saved[name]:
                index = int(rec["index"])
                if not region[index]:
                    rows.append(kept_record(rec))
                    continue
                if not free:
                    continue
                here = self.g.xyz.reshape(-1, 3)[index]
                nearest = max(free, key=lambda idx: float(self.g.xyz.reshape(-1, 3)[idx] @ here))
                free.remove(nearest)
                row = self._describe(nearest, primary)
                if "landmass_seat" in rec:
                    row["landmass_seat"] = bool(rec["landmass_seat"])
                row["held_new"] = True
                rows.append(row)
            lists[name] = rows
        # An author's sites are placed afresh, as anchors always are.
        authors = [self._describe(i, True) for i in anchored]
        pinned = [self._describe(i, False) for i in pinned_secondary]
        for rec in authors + pinned:
            rec["held_new"] = True
        self.cradles = authors + lists["cradles"]
        self.secondary = pinned + lists["secondary"]
        self.towns = lists["towns"]
        self._mark_anchors(anchor_by_index)
        for rec in pinned:
            rec["landmass_seat"] = False
        self._mark_held_ports()
        self._size_places(keep_saved=True)
        return self.cradles, self.secondary

    def _mark_held_ports(self):
        """Ports among the sites a local rebuild placed again.

        The sites it kept keep their saved port; a new one is a port where
        its harbour is as good as the saved world's poorest port's and a ship
        can leave its water, the cut :meth:`_mark_ports` made over all of them.
        """
        everyone = list(self.cradles) + list(self.secondary) + list(self.towns)
        new = [rec for rec in everyone if rec.pop("held_new", False)]
        for rec in new:
            rec["port"] = False
        if new:
            sails = self._open_water(everyone)
            leaves = {id(rec): sail for rec, sail in zip(everyone, sails)}
            for rec in new:
                if (rec["coast_distance_km"] < self.cfg.port_max_coast_km
                        and rec["harbour"] > 0.0 and rec["harbour"] >= self.held.port_harbour):
                    rec["port"] = leaves[id(rec)]
                rec["coastal"] = lives_by_the_sea(rec)

    def _mark_ports(self):
        """
        Which coastal settlements are ports.

        What counts as a good harbour is a property of this coastline, not a
        number that can be written down in advance -- the shelter field peaks
        near 0.3 on one world and near 0.9 on another, so a fixed threshold
        marks everything a port on one seed and nothing on the next. Worse,
        sites are chosen mostly for their farmland, so even a world's best
        settled harbours sit well down its coastal distribution.

        So the comparison is against the settlements themselves: of the ones
        close enough to the sea to be trading at all, the better-sheltered half
        are the ports. That is what "port" means on a map anyway -- not an
        absolute quality of the bay, but which of these towns is the one you
        sail to.

        A port is also on water a ship can leave, as the sea lanes read it
        (:meth:`_open_water`). A town whose only sea is a pocket the lanes
        cannot sail out of is the best-sheltered there is -- the harbour
        field is the land around the water -- and was a port no lane could
        reach: 15 of the compact test world's 18 ports that ended none, 20 of
        the default world's 32. It is no port, and no other town takes its
        place: the half is still of the places near the sea, so the shelter a
        port needs is the same. It stays a shore town, coastal by its
        distance to the shore.
        """
        cfg = self.cfg
        everyone = list(self.cradles) + list(self.secondary) + list(self.towns)
        for rec in everyone:
            rec["port"] = False
        coastal = [r for r in everyone
                   if r["coast_distance_km"] < cfg.port_max_coast_km
                   and r["harbour"] > 0.0]
        coastal.sort(key=lambda r: -r["harbour"])
        sails = {id(rec): leaves for rec, leaves in zip(everyone, self._open_water(everyone))}
        for rec in coastal[:max(1, int(len(coastal) * cfg.port_share))]:
            rec["port"] = sails[id(rec)]
        # Ports known, every settlement's "coastal" can say whether it lives
        # by the sea (see lives_by_the_sea).
        for rec in everyone:
            rec["coastal"] = lives_by_the_sea(rec)

    def _open_water(self, places):
        """Whether each place has a quay on water a ship can leave.

        Read as the sea lanes read it (settlement._build_generated_sea_lanes):
        a place within ``port_max_coast_km`` of the sea has a quay, the
        nearest sea cell by ground, on each marine basin (a four-edge body of
        sea, lakes apart) in that reach. A ship can leave the world's largest
        sea, and a basin another place has a quay on at another cell, where a
        lane can sail between the two. A pocket the lane router keeps apart
        from the ocean, with no other harbour on it (or none at another
        cell), it cannot.
        """
        from .transport_routing import router_for
        g, cfg = self.g, self.cfg
        near = [rec.get("coast_distance_km", np.inf) <= cfg.port_max_coast_km for rec in places]
        if not any(near):
            return [False] * len(places)
        land = np.asarray(self.land, dtype=bool)
        lake = np.asarray(getattr(getattr(self, "hydro", None), "lake", False), dtype=bool)
        marine = router_for(g, ~land & ~lake)
        shore = router_for(g, land & ~lake)
        reach = max(float(cfg.port_max_coast_km), shore.vertical)
        labels = marine.labels
        quays = []
        for rec, close in zip(places, near):
            found = {}
            if close:
                found = shore.shore_access((int(rec["row"]), int(rec["col"])), labels, reach)
            quays.append({basin: tuple(path[-1]) for basin, (_km, path) in found.items()})
        area = np.bincount(labels.ravel(), weights=np.broadcast_to(
            marine.cos_lat[:, None], labels.shape).ravel(), minlength=2)
        area[0] = 0.0
        largest = int(np.argmax(area))
        cells = {}
        for mine in quays:
            for basin, cell in mine.items():
                cells.setdefault(basin, set()).add(cell)
        return [any(basin == largest or len(cells[basin]) > 1 for basin in mine)
                for mine in quays]

    def _near_delta(self, row: int, col: int) -> bool:
        """Whether a delta the hydrology built lies within its fan's reach
        (and at least 150 km) of this cell."""
        deltas = getattr(self.hydro, "deltas", None) or []
        if not deltas:
            return False
        here = self.g.xyz[row, col]
        plane = getattr(self.g, "plane", False)
        for delta in deltas:
            if plane:
                km = _plane_cell_km(self.g, row * self.g.w + col,
                                    int(delta["row"]) * self.g.w + int(delta["col"]))
                if km <= max(150.0, float(delta.get("reach_km") or 0.0)):
                    return True
                continue
            there = self.g.xyz[int(delta["row"]), int(delta["col"])]
            km = float(np.arccos(np.clip(np.dot(here, there), -1.0, 1.0))) * self.g.radius_km
            if km <= max(150.0, float(delta.get("reach_km") or 0.0)):
                return True
        return False

    def _downstream_distance_to_ocean(self, idx, max_steps=96):
        """Return routed channel distance to an ocean mouth, in kilometres.

        Proximity to a coast is not enough to make a delta: an inland town can
        sit a short walk from the sea while its river drains into a closed
        basin. Following the solved single channel receiver makes the label
        depend on terminal drainage instead of the map silhouette.
        """
        cache = getattr(self, "_ocean_route_cache", None)
        if cache is None:
            cache = self._ocean_route_cache = {}
        start = int(idx)
        if start in cache:
            return cache[start]

        downstream = np.asarray(
            getattr(self.hydro, "channel_downstream", []),
            dtype=np.int64).reshape(-1)
        land = np.asarray(self.land, dtype=bool).reshape(-1)
        xyz = self.g.xyz.reshape(-1, 3)
        if downstream.size != land.size:
            cache[start] = float("inf")
            return cache[start]

        cursor = start
        path = []
        distance = 0.0
        seen = set()
        reached_ocean = False
        for _ in range(max(1, int(max_steps))):
            if cursor < 0 or cursor >= land.size or cursor in seen:
                break
            if not land[cursor]:
                reached_ocean = True
                break
            if cursor in cache:
                tail = cache[cursor]
                if np.isfinite(tail):
                    distance += tail
                    reached_ocean = True
                break
            seen.add(cursor)
            path.append((cursor, distance))
            nxt = int(downstream[cursor])
            if nxt < 0 or nxt >= land.size or nxt == cursor:
                break
            if getattr(self.g, "plane", False):
                distance += _plane_cell_km(self.g, cursor, nxt)
            else:
                angle = np.arccos(np.clip(np.dot(xyz[cursor], xyz[nxt]), -1.0, 1.0))
                distance += float(angle * self.g.radius_km)
            cursor = nxt

        result = distance if reached_ocean else float("inf")
        cache[start] = result
        if reached_ocean:
            for cell, distance_at_cell in path:
                cache[cell] = max(0.0, result - distance_at_cell)
        return result

    def _site_kind(self, idx):
        """Classify one plausible settlement from measured site conditions."""
        g = self.g
        h, w = g.h, g.w
        j, i = divmod(idx, w)
        arid = float(self.aridity[j, i])
        drain = float(self.hydro.drainage_km2[j, i])
        harbour = float(self.components["harbour"][j, i])
        elev = float(self.elev[j, i])
        shore = float(self.shore_dist[j, i])
        ocean_route = self._downstream_distance_to_ocean(idx)
        seas = float(
            (self.climate.precip_wettest[j, i] - self.climate.precip_driest[j, i])
            / max(self.climate.precip_wettest[j, i] + self.climate.precip_driest[j, i], 1e-6)
        )

        # Character follows from what the site actually offers. A monsoon
        # delta needs both: a delta the hydrology built within reach, and
        # rain that comes in the warm season (a dry-summer or desert river
        # mouth is not one, however seasonal its rain). It is on the coast
        # by the one coastal line (COASTAL_KM to the sea's edge), so a delta
        # town is always a "coastal" one; it used to be within 90 km between
        # cell centres, a line of its own.
        warm_rain = getattr(self.climate, "precip_warm_season", None)
        cold_rain = getattr(self.climate, "precip_cold_season", None)
        summer_wet = (warm_rain is None or cold_rain is None
                      or float(warm_rain[j, i]) > float(cold_rain[j, i]))
        # The farming kinds need a season warm enough, and wet or watered
        # enough, to ripen a crop. Where there is none (see _too_cold and
        # _too_dry) a harbour still fishes and an upland or dry plain still
        # keeps herds; anywhere else too cold is a cold margin, never
        # farmland, and too dry a dry plain's herds.
        too_cold = self._too_cold(j, i)
        no_crop = too_cold or self._too_dry(j, i)
        if (not no_crop and drain > 90000.0 and seas > 0.32 and elev < 350.0
                and shore < COASTAL_KM and ocean_route < 190.0
                and harbour > 0.018 and summer_wet and arid >= 1.0
                and self._near_delta(j, i)):
            kind = "monsoon delta"
        elif not no_crop and drain > 120000.0 and arid < 1.1 and elev < 900.0:
            kind = "river-valley irrigation"
        elif harbour > 0.035 and shore < COASTAL_KM and elev < 450.0:
            kind = "maritime / archipelagic"
        elif elev > 1200.0:
            kind = "highland basin"
        elif arid < 1.05 or (no_crop and not too_cold):
            kind = "steppe margin / pastoral"
        elif too_cold:
            kind = COLD_MARGIN
        else:
            kind = "rain-fed agrarian heartland"
        return kind

    def _too_cold(self, j, i):
        """Whether the site at (j, i) is too cold to ripen a crop.

        Past the polar line: no month reaches 10 °C, or the map draws tundra,
        polar desert or ice (too_cold_to_farm; the species ranges seldom grow
        grain there). Or by the Agricultural calendar's seasons, the reading
        Living History's food and the map make: no season is a growing
        window, though one would be were it warm enough, because the seasons
        wet (or watered) enough to grow in are all under 10 °C
        (_seasons_limits). The record keeps the verdict as
        ``too_cold_to_farm``, and the market, the city plan, the town
        builder and the dossier read it from there.
        """
        warmest = getattr(self.climate, "temp_warmest", None)
        biome = getattr(self, "biome", None)
        if too_cold_to_farm(None if warmest is None else float(warmest[j, i]),
                            None if biome is None else int(biome[j, i])):
            return True
        limits = self._seasons_limits(j, i)
        return bool(limits is not None and limits["too_cold"][j, i])

    def _too_dry(self, j, i):
        """Whether the site at (j, i) is too dry to ripen a crop, and not too
        cold: by the Agricultural calendar's seasons no season is a growing
        window, though one would be were its fields watered, and no reliable
        river, fresh lake, oasis or spring lies within reach to water them
        (decision_maps.seasons_too_dry; a field within reach is watered
        already). The record keeps the verdict as ``too_dry_to_farm``."""
        if self._too_cold(j, i):
            return False
        limits = self._seasons_limits(j, i)
        return bool(limits is not None and limits["too_dry"][j, i])

    def _seasons_limits(self, j, i):
        """Farming limits across the grid or the sites under review, read
        as the saved world reads it: the archive's half-resolution seasons
        (climate.seasonal_frames) with the annual mean's fine detail (the
        seasons' one shared reading), with the soil, water and slope evidence
        at the archive's precision, so a town's verdict is the calendar's at
        its cell. Returns None where the
        simulation has no seasons, soils or groundwater (a bare test world).
        """
        sites = getattr(self, "_farm_sites", None)
        if sites is not None and not sites[j, i]:
            # A later query outside the held selection needs the whole map.
            self._farm_sites = sites = None
        elif hasattr(self, "_season_limits"):
            return self._season_limits
        self._season_limits = None
        surface = getattr(self, "surface", None)
        climate = getattr(self, "climate", None)
        water = self._irrigation_fields()
        needed = ((climate, "seasons"), (climate, "precip_annual"), (climate, "temp_warmest"),
                  (climate, "temp_annual"), (getattr(self, "hydro", None), "groundwater_storage_mm"),
                  (surface, "fertility"), (surface, "soil_depth_m"), (surface, "drainage"),
                  (surface, "rockiness"), (self, "biome"), (self, "elev"))
        if water is None or any(getattr(owner, name, None) is None for owner, name in needed):
            return None
        from .climate import seasonal_frames
        from .decision_maps import SEASONS, seasons_farming_limits
        frames = seasonal_frames(climate, fields=("temperature", "precip_raw"))
        if any(f"season_{season}_{field}" not in frames
               for season in SEASONS for field in ("temperature", "precip_raw")):
            return None
        fields = {
            **water, "elevation": self.elev,
            "precip_annual": climate.precip_annual, "soil_fertility": surface.fertility,
            "soil_depth_m": surface.soil_depth_m, "soil_drainage": surface.drainage,
            "soil_rockiness": surface.rockiness,
            "groundwater_storage_mm": self.hydro.groundwater_storage_mm,
            "temp_warmest": climate.temp_warmest, "biome_id": self.biome, **frames,
            # As the archive keeps it, so a town's verdict is the saved world's.
            "temp_annual": np.asarray(climate.temp_annual, dtype=np.float32),
        }
        weights = getattr(climate, "season_weights", None)
        self._season_limits = seasons_farming_limits(
            fields, radius_km=float(self.g.radius_km),
            season_weights=None if weights is None else np.asarray(weights, dtype=float),
            sites=sites, irrigated=self._irrigation_credit(), **self._plane_reading())
        return self._season_limits

    def _irrigation_fields(self):
        """The fields the calendar's irrigation reads (decision_maps.
        IRRIGATION_FIELDS: which rivers, lakes, oases and springs water
        fields), as the archive saves them, so a town's reading is the saved
        world's. None where the hydrology has no rivers or dry-season flow
        (a bare test world)."""
        hydro = getattr(self, "hydro", None)
        if any(getattr(hydro, name, None) is None
               for name in ("is_river", "lake", "discharge_min_m3s")) \
                or getattr(self, "land", None) is None:
            return None
        fields = {
            "land": np.asarray(self.land, dtype=bool), "is_river": hydro.is_river,
            "lake": hydro.lake,
            "discharge_min_m3s": np.asarray(hydro.discharge_min_m3s, dtype=np.float32),
        }
        for name in ("channel_regime_id", "lake_regime_id", "salt_pan"):
            if getattr(hydro, name, None) is not None:
                fields[name] = getattr(hydro, name)
        if getattr(hydro, "discharge_peak_m3s", None) is not None:
            fields["discharge_peak_m3s"] = np.asarray(hydro.discharge_peak_m3s, dtype=np.float32)
        ground = getattr(self, "groundwater", None) or {}
        if (ground.get("depth_to_water_m") is not None
                and ground.get("saturated_thickness_m") is not None
                and getattr(self, "aridity", None) is not None):
            fields["depth_to_water_m"] = np.asarray(ground["depth_to_water_m"], dtype=np.float32)
            fields["aquifer_thickness_m"] = np.asarray(ground["saturated_thickness_m"],
                                                       dtype=np.float32)
            fields["aridity"] = np.asarray(self.aridity, dtype=np.float32)
        return fields

    def _plane_reading(self):
        """The calendar's ``plane`` on a flat world (world/decision_maps.py
        measures distances and slopes on it rather than on a globe made from
        the radius); nothing on a globe, so its readings are as they were."""
        return {"plane": self.g} if getattr(self.g, "plane", False) else {}

    def _irrigation_classes(self):
        """``decision_maps.irrigation_classes`` over the whole grid, read from
        ``_irrigation_fields``; computed once. None without them."""
        if not hasattr(self, "_irrigation"):
            fields = self._irrigation_fields()
            self._irrigation = None
            if fields is not None:
                from .decision_maps import irrigation_classes
                self._irrigation = irrigation_classes(fields, radius_km=float(self.g.radius_km),
                                                      **self._plane_reading())
        return self._irrigation

    def _irrigation_credit(self):
        """``decision_maps.irrigation_credit`` over the whole grid (the
        credit of each cell's ``_irrigation_classes``). None without them."""
        classes = self._irrigation_classes()
        if classes is None:
            return None
        from .decision_maps import IRRIGATION_CREDITS
        credits = np.array([IRRIGATION_CREDITS[key] for key in sorted(IRRIGATION_CREDITS)],
                           dtype=np.float32)
        return credits[classes]

    def _town_score(self):
        """The town tier's site score, flat: the suitability, plus
        ``OASIS_TOWN_BONUS`` on desert an oasis or spring waters (its
        irrigation class, 2) rather than a river or lake, fading out across
        the desert's edge (``OASIS_TOWN_DESERT_ARIDITY`` to
        ``OASIS_TOWN_STEPPE_ARIDITY``)."""
        score = self.suitability.reshape(-1)
        classes = self._irrigation_classes()
        if classes is None:
            return score
        desert = smoothstep(OASIS_TOWN_STEPPE_ARIDITY, OASIS_TOWN_DESERT_ARIDITY,
                            np.asarray(self.aridity, dtype=float))
        oasis = np.where((np.asarray(classes) == 2) & self.land, desert, 0.0)
        if getattr(self, "barred", None) is not None:
            # No spring rises in a vacuum.
            oasis = np.where(self.barred, 0.0, oasis)
        return score + OASIS_TOWN_BONUS * oasis.reshape(-1)

    def _describe(self, idx, primary):
        g = self.g
        h, w = g.h, g.w
        j, i = divmod(idx, w)
        # Where the place stands in its cell: on its river's bank or its shore
        # as the map draws them (world/settlement_site.py), not the cell's centre.
        if getattr(self, "_sites", None) is None:
            from .settlement_site import for_world
            self._sites = for_world(g, self.hydro, self.elev, self.land)
        site_row, site_col, site_on = self._sites.site(j, i)
        lon, lat = site_lonlat(site_row, site_col, w, h)

        arid = float(self.aridity[j, i])
        river = float(self.hydro.discharge_m3yr[j, i])
        drain = float(self.hydro.drainage_km2[j, i])
        harbour = float(self.components["harbour"][j, i])
        elev = float(self.elev[j, i])
        coast = float(self.coast_dist[j, i])
        shore = float(self.shore_dist[j, i])
        ocean_route = self._downstream_distance_to_ocean(idx)
        kind = self._site_kind(idx)

        from .biomes import BIOME_NAMES
        # A port is not a town that happens to be near water: it needs a coast
        # close enough to walk to and a shore shape that shelters a hull. Both
        # are already measured, so the map can mark it rather than guess.
        # Filled in by _mark_ports once every site is known; see there for why
        # it cannot be decided one settlement at a time.
        is_port = False
        return {
            "index": int(idx),
            "row": int(j),
            "col": int(i),
            "port": is_port,
            "harbour": harbour,
            "site_row": site_row,
            "site_col": site_col,
            **({"site_on": site_on} if site_on else {}),
            "lat": lat,
            "lon": lon,
            "primary": bool(primary),
            "kind": kind,
            "suitability": float(self.suitability[j, i]),
            "elevation_m": elev,
            "biome": BIOME_NAMES[int(self.biome[j, i])],
            "temp_annual_c": float(self.climate.temp_annual[j, i]),
            "temp_coldest_c": float(self.climate.temp_coldest[j, i]),
            "temp_warmest_c": float(self.climate.temp_warmest[j, i]),
            # The verdicts the kind was chosen on (_too_cold, _too_dry), which
            # the market, the city plan, the builder and the dossier read.
            "too_cold_to_farm": self._too_cold(j, i),
            "too_dry_to_farm": self._too_dry(j, i),
            "precip_mm": float(self.climate.precip_annual[j, i]),
            "aridity": arid,
            "drainage_km2": drain,
            "discharge_m3yr": river,
            # Between cell centres: what the ports, sea lanes and harbour
            # field read. What a reader is told is the shore distance.
            "coast_distance_km": coast,
            "shore_distance_km": round(shore, 1),
            # Ports are not known yet; _mark_ports settles it.
            "coastal": bool(shore < COASTAL_KM),
            "river_distance_to_ocean_km": (
                round(ocean_route, 2) if np.isfinite(ocean_route) else None),
            "soil_fertility": (float(self.surface.fertility[j, i])
                                if self.surface is not None else None),
            "soil_rockiness": (float(self.surface.rockiness[j, i])
                                if self.surface is not None else None),
            # The families that drew people before industry: a town's early
            # market trades what they knew (world/resources.py).
            "resource_prospectivity": (
                float(self.resources.early_prospectivity[j, i])
                if self.resources is not None else None),
            "primary_resource_id": (
                int(self.resources.early_primary_id[j, i])
                if self.resources is not None else None),
        }

    def run(self):
        self.score()
        self.pick_centres()
        return self
