"""Declared regional-refinement limits, scientific thresholds and data contracts."""

from __future__ import annotations



SCHEMA_VERSION = 1


#: v2 (28 September 2026, the wider cohort): water crosses the depressions
#: the world's own routing crosses, a channel needs the world's specific
#: discharge, the world's rivers are drawn where their water runs, and salt
#: pans are kept; realms, roads, city plans and sculpted ground follow.
#: v4 (11 October 2026): each fine cell's biome is drawn on its own side of
#: the 10 C polar line, as the world's classifier draws it.
#: v5 (15 October 2026): near the poles the generated detail is laid out on
#: the ground, so polar child maps keep their parent's rivers, and a road
#: cut at the date line is routed as one path. Elsewhere the same bytes.
#: Also: a lake the world lets out at its outlet is let out there, so the
#: river below it keeps its catchment (child maps with a lake outlet).
#: v6 (16 October 2026): a child map reaching a pole has the pole for its
#: edge. The world's water crossing it leaves there and comes back, with its
#: catchment, where it lands, and the converging cells round the pole hold
#: their true areas. Child maps away from the pole row are the same bytes.
#: v7 (18 October 2026): the coast draws what the world saved below its
#: cell size: fjords up the valleys where it saved a fjord density, drowned
#: valleys and tidal funnels where it drowned its coast, headlands, bays,
#: cliffs and platforms where the waves wore it (world/regional_coasts.py).
#: A child map with none of these is the same bytes.
#: v8 (18 October 2026): and what the sea built: barrier islands with their
#: lagoons and inlets, spits, reefs, cays and atolls, from the world's
#: deposit fields (world/regional_deposits.py); where the world saved its
#: reefs, the reef seabed is theirs.
#: v9 (22 October 2026): spits, cays and narrow barriers about a kilometre
#: across are drawn one fine cell wide from 8x, not only at 16x
#: (world/regional_deposits.py DRAW_SHARE). A child map with no deposit
#: fields is the same bytes.
#: v10 (22 October 2026): every lagoon reaches the open sea in the finished
#: map: lagoon water on a pool the generated coast closed is joined to the
#: sea through a cell or two, or not called a lagoon, and the sea on its way
#: out is held while the parent's means are put back, which had lifted it
#: into dams (world/regional_deposits.py). A child map with no deposit
#: fields is the same bytes.
#: v11 (22 October 2026): the finished map keeps every parent cell's mean
#: exactly, with the coast guard kept (the guard after the means had moved
#: them by up to 258 m); sea the generated coast closed off is joined to the
#: open sea again or, a pool on the parent's land, lifted to land; and a
#: parent sea cell stays under half land (world/regional_coasts.py settle).
#: A child map with no coast in it is the same bytes.
#: v12 (24 October 2026): a built island is refined as it is in the world:
#: flat at its height behind a sheer wall, sealed (no river or lake on it),
#: Built ground on the biomes and relief, and no coast form, deposit or reef
#: of the natural shore on its wall (world/built_islands.py). A child map
#: with no built island is the same bytes.
#: v13 (29 October 2026): a parent land cell's runoff is kept as the mean of
#: its fine land, not of all its fine cells, and no fine cell runs off more
#: than its rain (up to 2,200 mm over it on a wet coast before);
#: ``regional_refinement_simulation.keep_runoff``.
#: v14 (6 November 2026): a parent cell whose cells free to take its mean's
#: correction are under a quarter of it (the coast forms hold the rest)
#: moves its held cells too, so no lone fine cell takes the whole
#: correction (regional_coasts.settle, regional_refinement_geometry
#: ``release_pinned``).
#: v15 (6 November 2026): no sea floor more than
#: ``continent_terrain.SEA_FLOOR_MARGIN_M`` below the deepest parent cell
#: round it (``regional_coasts.settle`` ``floor``): trenches kilometres
#: deeper than the world's are gone.
#: v16 (6 November 2026): that margin widened under a parent cell its
#: neighbours stand above (``continent_terrain.sea_floor_margin``), so the
#: sea floor slopes off a shelf rather than stepping at the parent's cells.
#: v17 (7 November 2026): the parent's narrow straits stay open and its
#: narrow land bridges whole (``regional_coasts.block_links``): a band three
#: fine cells wide joins each such pair of parent cells' centres.
#: v18 (7 November 2026): what the sea built keeps its height or depth when
#: a parent cell's held cells are let go to share its mean
#: (``release_pinned`` ``keep``): barriers 1-3 m, lagoons 2-5 m deep, not
#: barriers 90 m high and lagoons 14 m deep.
#: v19: divert the fine river forest around built ground.
ALGORITHM = "cartovox-regional-refinement-v19"


#: Refinement factors an author may choose. Sixteen is the county lens's:
#: on the Full grid its fine cells are 1.7 km, the scale of a county map,
#: and below that a town's own plan (Settlement Studio) takes over. Past
#: sixteen the method still runs, but what it adds is generated rather than
#: the world's: at 32x a 100 km child map draws four times the streams of
#: 16x (one every 6 km, from 8 km2 catchments) out of the same few dozen
#: parent cells, and the sheet reads as noise (docs/scientific-evidence/
#: county-lens-2026-10-02).
FACTORS = (2, 4, 8, 16)


DEFAULT_FACTOR = 4


#: Parent cells carried around the child map on every side. The erosion,
#: the river corridors and the biome analogues look one or two cells out;
#: nothing in the margin is reported, only drawn where the sheet reaches it.
MARGIN_CELLS = 3


#: Generated detail near the poles. Poleward of 60 degrees (on the usual
#: 2:1 grid) fine cells close up east-west, and noise drawn cell by cell
#: puts ridges and valleys a few kilometres apart east-west and fifty
#: north-south: a meridional grain that turns the world's rivers out of
#: their courses (a 2x lens at 84 degrees kept 9 of its parent's 14 river
#: cells, at a sixth of their catchment). Poleward of the first shape the
#: detail is spread east-west on the ground instead, its features growing
#: from the grid's own 2:1 to round at the second (about 75 degrees) and
#: round from there to the pole
#: (docs/scientific-evidence/polar-child-maps-2026-10-15).
POLAR_DETAIL_FROM = 0.5


POLAR_DETAIL_ROUND = 0.25


#: Fine cells one refinement may hold, margin included. A child map too big
#: for its factor is refined at the next coarser one, and says so.
MAX_FINE_CELLS = 600_000


#: Stream-power erosion passes over the generated relief, and the share of
#: the window's relief the most active channels may remove in total. The
#: same detachment-limited law as the HD region (`downscale.erode`).
EROSION_PASSES = 5


EROSION_STRENGTH = 0.22


#: River corridors: half-width in parent cells, and depth as a multiple of
#: the local generated detail (plus a floor in metres). Deep enough that the
#: fine noise cannot turn a trunk river out of its parent's course; shallow
#: and wide enough that the fine ground, not a ruler, draws its line.
CORRIDOR_HALF_WIDTH_CELLS = 0.5


CORRIDOR_WARP_CELLS = 0.3


#: The parent's flow paths that are not drawn rivers but already gather this
#: many cells of catchment are laid in as corridors too, at this share of a
#: river corridor's depth (see parent_boundary).
FLOW_PATH_MIN_CELLS = 3.0


FLOW_PATH_WEIGHT = 0.5


#: Fewest fine cells of catchment a drawn channel needs. The parent's own
#: threshold (9,000 km2) is about this many cells at the Full tier.
MIN_CHANNEL_CELLS = 12


#: A headwater stream shorter than this many fine cells is not drawn: at the
#: size a child map is read it is a hair on the side of its river, and
#: dropping it is the usual cartographic pruning of a drainage network. The
#: water it carries is still in the river below.
MIN_HEAD_CELLS = 3


#: Share of the fine relief kept on the floor of a hollow the world fills
#: for routing (see _route). Enough texture for water to gather into
#: branching channels; too little for it to decide where the hollow spills.
FLOOR_TEXTURE = 0.3


CORRIDOR_DEPTH_DETAIL = 1.1


CORRIDOR_DEPTH_FLOOR_M = 8.0


#: Biome analogues: how far apart two climates are, in degrees and in the
#: log of rainfall, before the nearer parent cell stops winning.
ANALOGUE_TEMPERATURE_C = 1.5


ANALOGUE_LOG_RAIN = 0.18


ANALOGUE_DISTANCE_WEIGHT = 1.0


#: Where a child map's refinement is kept, beside the world it refines. It is
#: a cache: the record in `regional_projects.json` is the child map's, and
#: the arrays can be simulated again from it bit for bit.
CACHE_DIR = ".regional-refinements"


#: The child map views drawn from refined data: every view a child map has.
from .regional_art import ART_VIEWS

REFINED_VIEWS = ("relief", "biomes", "precipitation", "realms", *ART_VIEWS)


SHEET_WIDTH = 1800


PARENT_FIELDS = (
    "elevation", "land", "is_river", "lake", "lake_outlet", "drainage_km2",
    "flow_receiver_a", "flow_receiver_b", "flow_fraction_a", "flow_fraction_b", "channel_receiver",
    "discharge_mean_m3s", "discharge_peak_m3s", "hydrology_routing_elevation_m",
    "salt_pan", "sealed_runoff_mask", "temp_annual", "temp_warmest", "temp_coldest",
    "precip_annual", "runoff_annual_mm", "wind_u", "wind_v", "biome_id",
    "realm", "canopy", "soil_rockiness", "soil_drainage",
    # The sub-cell coast (world/regional_coasts.py COAST_FIELDS).
    "fjord_density", "coastal_wear_m", "coastal_form_m", "coastal_tidal_range_m",
    "coastal_deposit_kind", "barrier_density", "spit_density", "reef_kind", "reef_density",
    "cay_density",
)


_OFFSETS = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))
