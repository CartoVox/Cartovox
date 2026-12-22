"""
Every knob the world turns on.

Nothing that shapes the world is hidden inside a module: if a number matters, it
is here. Edit and re-run, or override any single field from the command line
without touching the file:

    python3 generate.py --set n_cratons=16 --set axial_tilt_deg=32
    python3 generate.py --list-config          # every field, value and type

Fields are grouped in the order the simulation uses them.
"""

import math
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field, fields, replace

from .build_stamp import STAMP_FIELD as BUILD_STAMP_FIELD


@dataclass
class PlanetConfig:
    # ================================================================
    # IDENTITY AND GRID
    # ================================================================
    seed: int = 60613
    # The story seed: -1 follows the world seed exactly. Set separately it
    # redraws places of power, names, lore and city plans on the same land.
    story_seed: int = -1

    # Equirectangular lat/lon sampling of the sphere. width = 2 * height keeps
    # cells square at the equator. Cost scales with width * height.
    width: int = 1440
    height: int = 720

    # ================================================================
    # THE PLANET
    # ================================================================
    radius_km: float = 6100.0          # Earth 6371
    gravity: float = 9.6               # m/s^2
    axial_tilt_deg: float = 24.5       # drives seasonal strength; Earth 23.4; past 90 the planet is turned over, as Uranus (98)
    day_length_hours: float = 26.0     # shorter day = stronger Coriolis
    # Which way the planet turns against its orbit. Every Coriolis term
    # carries the sign, so a retrograde world's trades, westerlies, gyres
    # and rain shadows all run mirror-wise to Earth's.
    rotation_direction: str = "prograde"  # retrograde spins against the orbit: sun rises in the west, wind belts mirror
    illumination_mode: str = "rotating"  # fixed is an approximate permanent day/night scenario
    substellar_lat_deg: float = 0.0   # fixed star-facing point, degrees north
    substellar_lon_deg: float = 0.0   # fixed star-facing point, degrees east
    year_length_days: float = 402.0    # local days per orbit
    stellar_irradiance_wm2: float = 1361.0  # W/m^2 at 1 AU from a one-Sun star; Earth's measured 1361 builds the calibrated climate
    star_luminosity_solar: float = 1.0 # stellar luminosity in Suns
    star_mass_solar: float = 1.0       # stellar mass in Suns; also drives solar tide
    orbital_distance_au: float = 1.0   # semi-major axis in astronomical units
    orbital_eccentricity: float = 0.0  # 0 circular; Earth currently ~0.0167
    longitude_of_periapsis_deg: float = 90.0  # degrees from the northern spring equinox, as tables give it (Earth 102.9); 90 = at northern midwinter
    # Axial precession: the spin axis wobbles round the orbit's normal like a
    # gyroscope, once a period (Earth: about 25,772 years), carrying the
    # seasons round the orbit and the pole star round the sky. The orbit may
    # turn as well (apsidal precession; Earth about 112,000 years); together
    # they walk the closest approach through the seasons (Earth: about
    # 21,000 years). The build simulates one year of the cycle.
    precession_period_years: float = 0.0  # years for the spin axis to go once round its cone; 0 = no wobble
    precession_year: float = 0.0          # which year of the cycle the build simulates; 0 = the closest approach as set
    apsidal_precession_period_years: float = 0.0  # years for the orbit's closest approach to turn once against the stars; 0 = none
    # The tilt itself may swing (Earth 22.1-24.5 degrees every 41,000
    # years): the build simulates the tilt of its year of the cycle, counted
    # as the wobble's is, and Deep Time follows the whole swing.
    obliquity_cycle_amplitude_deg: float = 0.0  # degrees the tilt swings either side of axial_tilt_deg; 0 = steady
    obliquity_cycle_period_years: float = 0.0   # years for one swing of the tilt; 0 = steady
    # A spin locked to the orbit: Mercury's three turns every two orbits, or
    # one face always to the star. The lock sets the day and year from
    # Kepler's law (world/orbit.py spin_orbit_fields); 1:1 also holds the
    # star still (Permanent day/night).
    spin_orbit_resonance: str = "none"  # "none" spins freely; "3:2" as Mercury; "1:1" tidally locked
    # Deep Time only: a tilt with no large moon to steady it wanders
    # chaotically over tens of degrees, as Mars's does (world/orbit.py
    # chaotic_tilt_deg). A build simulates one moment, so it is not read there.
    chaotic_obliquity: bool = False  # Deep Time's tilt wanders as Mars's

    # A compact atmosphere/hydrosphere response, not a radiative-transfer or
    # ocean-chemistry model. Pressure affects the wind-density scale and a
    # bounded temperature response; greenhouse is an explicit temperature
    # forcing so its assumption is visible rather than hidden.
    surface_pressure_bar: float = 1.0          # compact temperature and wind-density response
    atmospheric_greenhouse_c: float = 0.0     # explicit global temperature forcing
    # An author's own seasons (world/author_seasons.py): how much of the
    # year's temperature swing each place keeps, and which part of its year
    # it stays at as the swing shrinks. The sun is untouched, so the days
    # still lengthen and shorten with the tilt.
    season_strength: float = 1.0              # share of the yearly temperature swing kept; 0 = the same warmth all year
    season_hold: str = "year"                 # "year": round the yearly mean; "winter": summers stay as cold as winter; "summer": winters stay as warm as summer
    ocean_salinity_ppt: float = 35.0       # shifts the seawater freezing point
    # -1 keeps ice emergent. A value 0..0.98 asks the climate solver for that
    # global cover and records the temperature offset needed to reach it.
    target_ice_fraction: float = -1.0          # -1 emergent; 0..0.98 tuned target
    # Past the inner edge of the habitable zone a real world's seas boil
    # away (world/runaway_greenhouse.py). Off keeps the seas, as CartoVox
    # always has; on builds a world past the edge as the runaway leaves it,
    # at the stage chosen. A world short of the edge is built as before.
    runaway_greenhouse: bool = False           # let the seas boil away past the runaway edge
    runaway_greenhouse_stage: str = "steam"    # "moist", "steam" or "venus": how far it has gone

    # One dominant moon and an equilibrium-plus-coastal-amplification tide
    # model. The tide is a climatological range, not an hourly fluid solve.
    tides_enabled: bool = True
    moon_mass_lunar: float = 1.0       # mass relative to Earth's Moon
    moon_distance_km: float = 384400.0
    moon_orbital_period_days: float = 27.3217
    moon_inclination_deg: float = 5.1
    tidal_amplification: float = 1.0   # shelf/funnel response multiplier
    max_tidal_range_m: float = 18.0

    # Exomoon mode: the world is the moon of a gas giant or brown dwarf
    # (world/exomoon.py). The host then decides the day (the synodic period
    # of a host-locked orbit), the year (the host's own) and the tilt (the
    # host's obliquity plus the moon's inclination to its equator); the
    # world's own moon is set to none. Off builds every world as before.
    exomoon_enabled: bool = False      # this world orbits a giant planet
    host_mass_jupiter: float = 1.0     # host mass in Jupiters; 13+ is a brown dwarf
    host_radius_jupiter: float = 1.0   # host radius in Jupiters
    host_internal_temperature_k: float = 100.0  # host's own glow; Jupiter ~100 K
    host_obliquity_deg: float = 3.1    # host's equator to its orbit; Jupiter 3.1
    exomoon_distance_km: float = 1000000.0  # moon's orbit radius around the host
    exomoon_inclination_deg: float = 0.2    # moon's orbit to the host's equator
    exomoon_eccentricity: float = 0.0  # >0 flexes the moon: tidal heat, a tide and, close in, volcanoes
    exomoon_sub_host_lon_deg: float = 0.0  # longitude the host hangs over; the near side is centred there

    # Rings and a second star (world/planetary_system.py). Rings lie in the
    # equatorial plane unless tilted from it, and their shadow cools the
    # winter hemisphere. A close second star is circled with the first
    # (circumbinary) and the climate gets both stars' light; a far one
    # (companion) is a bright point adding its light at its distance. Off
    # and "single" build every world as before.
    rings_enabled: bool = False        # rings round the planet; their shadow falls on the winter hemisphere
    ring_inner_radii: float = 1.5      # inner edge, in planet radii from the centre (Saturn ~1.24)
    ring_outer_radii: float = 2.4      # outer edge, in planet radii (Saturn's main rings ~2.27)
    ring_tilt_deg: float = 0.0         # the ring plane's tilt from the equator; 0 = over the equator, as real rings settle
    ring_optical_depth: float = 0.6    # how thick the rings are to light: 0.6 lets through 55% straight on
    ring_colour: str = "#d9c9a3"       # the rings' colour on the globe and in the sky
    star_system: str = "single"        # "circumbinary": the planet circles a close pair; "companion": a far second star
    companion_mass_solar: float = 0.6  # the second star's mass in Suns
    companion_luminosity_solar: float = 0.1  # the second star's luminosity in Suns
    binary_separation_au: float = 0.15  # circumbinary: the two stars' distance apart, AU
    companion_distance_au: float = 40.0  # companion: the far star's distance from the first, AU
    companion_longitude_deg: float = 120.0  # companion: where along the ecliptic it stands, degrees from the spring equinox

    # A disc world (docs/design/disc-worlds.md): Create's A disc world builds
    # its hidden globe with "disc", which puts the land, the crust and the
    # land fraction on the cap round the north pole the disc is laid flat
    # from (world/disc_shape.py), with sea along its rim. "globe" builds
    # every world as before; the disc's own sheet sets these, not Advanced.
    world_shape: str = "globe"         # "disc": the land stands on a disc round the pole
    disc_rim_deg: float = 60.0         # the disc's rim, degrees of arc from the pole
    # Where a disc's warm and cold rings fall (world/disc_shape.py
    # climate_lat_deg): the arc from the hub of its warmest ring, which has
    # the climate of the equator, and the degrees of climate a degree of arc
    # crosses. 90 and 1 are the globe's own belts: every disc as before.
    disc_warm_ring_deg: float = 90.0   # 0: a warm hub; 90: the globe's equator, past any rim
    disc_climate_scale: float = 1.0    # >1 packs the rings closer; <1 spreads them out
    # A cold ring between the hub and the rim, degrees of arc from the hub:
    # the disc is coldest on it and warms toward both hub and rim. 0: none.
    disc_cold_ring_deg: float = 0.0
    # A two-sided disc (world/disc_faces.py): 2 gives it a back, its globe's
    # south polar cap laid flat; the light on its faces is a coin-flip (each
    # face lit evenly as the latitude of the flip's lean) or a sun circling
    # the rim (cold hubs, warm rims). Read only on a disc with two faces.
    disc_faces: int = 1                # 1: one face; 2: a front and a back
    disc_face_light: str = "flip"      # flip or edge
    disc_flip_lean_deg: float = 40.0   # a coin-flip face has this latitude's sunlight
    # A flat world (docs/design/flat-worlds.md, experimental): with
    # world_shape "flat" the world is simulated on a plane, with no globe
    # behind it (world/flat_world.py). Its outline, size and what lies past
    # its edge; its sun or suns, how high they ride, how far their light
    # reaches and how far their path swings over the year; and how far its
    # winds are turned from straight down the pressure gradient (the
    # author's rotation; 0 is a world that does not spin). Read by nothing
    # else: globe and disc worlds are built as before.
    flat_outline: str = "rectangle"    # rectangle, ellipse, or mask (a picture)
    flat_width_km: float = 6000.0      # the sheet, east to west
    flat_height_km: float = 4000.0     # the sheet, north to south
    flat_edge: str = "sea"             # sea, walled, wrap (a flat torus), ring or torus (a doughnut planet)
    flat_mask_path: str = ""           # the outline picture: light is the world
    ring_rim_sea_percent: float = 0.0  # older saved rings keep their original shoreline
    ring_rim_height_m: float = 1500.0
    ring_air_holder: str = "walls"
    ring_edge_treatment: str = "natural"
    ring_wall_wear: str = "none"
    ring_keel_thickness_km: float = 0.0
    ring_landform: str = "continental"  # the land's layout round a generated belt; "engineered" is built sector plates
    ring_sectors: int = 4               # repeats around a patterned belt
    ring_pattern_strength: float = 0.75
    ring_light_source: str = "central"
    ring_spin_hours: float = 0.0       # zero derives spin from surface gravity
    ring_radius_km: float = 0.0        # zero derives radius from floor length
    ring_physics_note: str = ""
    ring_globe: str = ""
    ring_inclination_deg: float = 0.0
    ring_node_deg: float = 0.0
    # A ring drawn from a saved globe (world/ringworld.py globe_belt): the
    # strip it takes (one great circle, or the whole globe stretched pole to
    # rim), where along it the map's seam falls, and whether its sea is
    # re-levelled to the land share. The defaults copy the circle as before.
    ring_globe_mode: str = "great_circle"
    ring_globe_phase_deg: float = 0.0  # the seam's place along the source, degrees past the ascending node
    ring_path_offsets: list[float] = field(default_factory=list)  # signed degrees from the great circle
    ring_globe_land_mode: str = "exact"
    ring_screens: int = 1             # evenly spaced shadows along the belt
    ring_daylight: float = 0.5         # fraction of a lighting cycle exposed to the central lamp
    # The central lamp's place along the spin axis, as its height above the
    # floor's midline seen from the midline (degrees toward the north rim),
    # and the amplitude of a yearly bob along the axis round that place: a
    # ring round a star is stable against moving along its axis, so it
    # oscillates there. Zero for both keeps the lamp on the ring's plane.
    ring_lamp_offset_deg: float = 0.0
    ring_lamp_swing_deg: float = 0.0
    ring_spill_mountains: bool = False  # sediment piled against the rim walls (world/ringworld.py)
    ring_transit_kmh: float = 600.0    # the rim transit's pace in the Journey Lab; 0 is none
    ring_field_inset_km: float = 0.0   # a field-held ring's field stands this far in from each edge
    # A doughnut planet (flat_edge "torus", world/torus_world.py): its
    # major and minor radii, bulk density, an author's spin (0 is the
    # shape's own equilibrium spin) and its terrain pattern.
    torus_major_km: float = 6000.0
    torus_minor_km: float = 2000.0
    torus_density_gcc: float = 5.5
    torus_spin_hours: float = 0.0
    torus_landform: str = "continental"
    torus_pattern_strength: float = 0.75
    torus_physics_note: str = ""
    # The tube's section: 1 is the level, egg-shaped curve physics gives,
    # 0 a round tube, up to 3 times physics' departure from a circle.
    torus_tube_scale: float = 1.0
    flat_sun: str = "circling"         # circling, fixed, or twin
    flat_sun_height_km: float = 3000.0  # how high the sun rides over the plane
    flat_sun_reach: float = 1.2        # how far its light falls, x the sheet's half-diagonal
    flat_season_swing: float = 0.35    # how far its path moves in and out over the year
    flat_wind_turn_deg: float = 0.0    # winds turned this far from the gradient
    flat_spin_gradient: float = 0.5    # the spin's strengthening across half the sheet, x |f0|

    target_land_fraction: float = 0.30  # sea level is solved to hit this
    # Water locked in ice sheets: the sea then stands this far below the
    # level the land fraction solves, after the coasts are shaped, so the
    # shelves around them dry out (Earth's glacial maximum: about 120 m).
    glacial_sea_level_drop_m: float = 0.0  # sea lowered below the solved level by ice
    sea_level_m: float = 0.0  # world datum; legacy numeric-import alias on fresh builds

    # ================================================================
    # TERRAIN IMPORT
    # ================================================================
    # Empty means generate terrain. With a path, this image or .npy elevation
    # grid becomes the terrain foundation; later systems are still simulated.
    terrain_heightmap_path: str = ""
    real_earth: str = ""  # named or generated physical names on the ETOPO foundation
    terrain_source_sea_level_m: float = 0.0  # numeric source waterline; translated to world sea level 0
    terrain_image_mode: str = "auto"          # image interpretation vocabulary below
    terrain_sea_level_fraction: float = 0.50  # image luminance below this is water
    terrain_sea_level_auto: bool = True       # read the water line from the sheet itself
    terrain_land_max_m: float = 6500.0        # the world's highest summit
    terrain_ocean_depth_m: float = 8000.0     # the world's deepest trench
    terrain_height_gamma: float = 1.0         # >1 concentrates relief near extremes
    # How a greyscale heightmap's tones become metres (hypsometry.HEIGHT_RANGES):
    # "auto" fits them to a planet's height curve, "raw" reads them as stored,
    # "full" stretches the file's own range to the summit and trench, and
    # "metres" reads black and white as terrain_height_low_m / _high_m.
    terrain_height_range: str = "auto"
    terrain_height_low_m: float = -8000.0     # black, when the range is "metres"
    terrain_height_high_m: float = 6500.0     # white, when the range is "metres"
    terrain_complete_world: bool = False      # generated terrain outside placed import
    terrain_completion_fill: str = "generated"  # generated terrain or ocean around a region
    terrain_relief_placement: str = "tectonic"  # where borrowed relief gathers in a mask
    # Where a picture's heights come from, side by side of its coastline.
    # "auto" reads the picture where it has shading and raises (or shapes)
    # its own relief where one side is a single flat tone; "picture" always
    # reads it; "guide" follows its shape -- where the highlands, ranges,
    # basins and plains are, and how high each stands -- and lets CartoVox
    # make the ground (world/relief_guide.py); "generated" keeps only the
    # coastline on that side.
    terrain_land_heights: str = "auto"
    terrain_sea_floor: str = "auto"
    # How closely a side read as a guide is followed: 0 keeps only its
    # broadest shape and mixes in the seed's own relief, 1 follows it down to
    # a single range. Read only when a side is "guide".
    terrain_guide_strength: float = 0.5
    terrain_range_height_m: float = 2000.0    # painted or drawn ranges rise this far
    # What the simulation may do to the author's ground. "reconstruct" reads
    # a picture's tones onto a planet's height curve and lets ice and rivers
    # wear the surface, as every import has; "as_supplied" maps the tones
    # straight onto the height range and keeps the imported land and heights
    # out of reach of that wear, so climate, rivers, biomes and settlements
    # run on the ground exactly as it came in.
    terrain_ground: str = "reconstruct"
    terrain_class_steer: float = 1.0          # how far climate follows painted classes

    # ================================================================
    # TECTONICS — plates
    # ================================================================
    n_plates: int = 15
    plate_speed_min: float = 0.6               # deg / Myr
    plate_speed_max: float = 3.2
    plate_boundary_warp: float = 0.30          # raggedness of plate sutures
    plate_junction_repair_passes: int = 12     # raster four-way crosses -> triple points
    primary_ridge_count: int = 3               # mantle upwellings organizing snapshot motion
    plate_motion_coherence: float = 0.82        # shared spreading signal vs local rotation
    plate_motion_twist: float = 0.20            # rotation around each spreading system
    ridge_anchor_separation_deg: float = 42.0   # keep primary ridge systems planetary in scale
    # Empty keeps the stable snapshot generator. Point this at a selected
    # geologic-cycle foundation JSON/NPZ to promote that era into a full world.
    geologic_foundation_path: str = ""

    # Empty generates plates and cratons procedurally. Point this at an intent
    # JSON to pin some of them by hand; the solver resolves everything
    # downstream from whatever is left unspecified.
    tectonic_intent_path: str = ""

    # ================================================================
    # TECTONICS — continents
    # ================================================================
    # Continental crust is seeded as cratons riding on the plates, independently
    # of the plate mosaic. This is what controls how many continents exist.
    n_cratons: int = 12
    n_assemblies: int = 5                      # clusters that cratons weld into
    lone_craton_chance: float = 0.45           # chance a craton drifts off alone
    craton_radius_km: float = 1500.0           # median nucleus radius
    craton_warp: float = 0.115                 # domain warp (~700 km) -> coastlines

    # --- how a continent is shaped, and how much worlds differ ------------
    # Continents were a union of heavily overlapping discs, which is a potato
    # however finely you crinkle its edge. These three give the silhouette its
    # large-scale structure: arms that reach out from the nucleus, and a
    # long-wavelength warp that pulls whole gulfs into the coast.
    craton_lobe_reach: float = 1.25            # how far arms walk, in craton radii
    craton_lobe_taper: float = 0.62            # each arm's size, vs the one before
    craton_gulf_warp: float = 0.26             # long-wavelength warp -> gulfs, capes
    craton_gulf_scale: float = 5.0             # its frequency; lower = broader lobes

    # Worlds should not all be the same *kind* of world. Each draws its own
    # shaping strength from a lognormal around the values above, so most sit
    # near them and one occasionally comes out wildly lobed -- a Europe rather
    # than another Africa. Set to 0 for identical temperament everywhere.
    craton_shape_spread: float = 0.38
    continental_crust_fraction: float = 0.395  # of the globe, including shelves
    n_microcontinents: int = 7                 # rifted-off fragments / big islands
    # How many islands (40,000 km² and up, short of a continent) stand above
    # the sea once it has found its level. Most of a world's islands are the
    # fringe of its own continental crust, cut off where the sea floods a
    # neck: the largest are kept, the rest sink to shallow banks, and the
    # sea is solved again for the same land. -1 keeps every island. A Few
    # islands line in the World Brief sets it.
    island_limit: int = -1

    # --- a counted world ---------------------------------------------------
    # The cratons above weld into `n_assemblies` clusters, which is why a
    # world settles at four to six continents whatever its brief says. A
    # count lays down that many continents instead, each with open sea around
    # it, so "thirty continents" is a thing the geography aims at rather than
    # a number the seed search hopes to stumble on. 0 keeps the cratons.
    continent_target: int = 0
    # How many times the larger half of those counted continents is grown
    # against the smaller half: "two large and two small". 1 draws every
    # continent's share alike, as counted worlds always were; a Large and
    # small continents rule in the World Brief sets it.
    continent_size_grading: float = 1.0
    # Zones group those continents, with wider sea between groups than
    # within them. Cold zones sit toward the poles. An isolated zone has
    # 1,800 km of open ocean around it and no sea lane in or out.
    continent_zones: int = 0
    continent_cold_zones: int = 0
    continent_isolated_zones: int = 0
    # The open sea kept between two zones that can still reach each other.
    # The World Brief's "Two worlds across a wide ocean" widens it, so an old
    # world and a new one have an ocean between them no coaster crosses, and
    # nothing stands in it: no island arc, no volcanic stepping stone.
    continent_zone_gap_km: float = 900.0

    # --- how ragged the shores are -----------------------------------------
    # Every coast is warped at three scales -- gulfs, peninsulas, a fringe of
    # islands. `coast_raggedness` scales all three: 0 leaves the smooth edge
    # of the continental crust, 2 doubles every bay. With margin typing on, a
    # coast facing a subduction trench is kept straighter and a rifted one is
    # bayed and island-strewn, so a continent's outline says which way its
    # plates move; off, every shore is equally ragged, as before 0.8.3.
    coast_raggedness: float = 1.0
    coast_margin_typing: bool = True
    # Waves wear the shores they reach: soft ground between hard headlands
    # facing a long fetch of open sea under the prevailing wind is cut back
    # into bays, hard rock stands out as capes, cliffs and stacks, and hard or
    # high islets stand. 0.6 cuts bays up to about 230 km deep; 0 leaves
    # every coast as the plates drew it. Imported and drawn coasts are held.
    coastal_erosion: float = 0.6
    # The sea builds as well as wears: drift on shallow, low-tide shelves
    # with sand to spare raises barrier islands with lagoons behind them and
    # spits past the corners, and reefs, cays and atolls grow in warm clear
    # shallow water. 1 is the default; 2 doubles the sand and reef growth;
    # 0 builds none. Imported and drawn coasts are held.
    coastal_deposition: float = 1.0

    # Keeps continental nuclei out of the polar caps. 90 = no limit. Land still
    # reaches roughly one craton radius (~15 deg) further poleward than this.
    craton_max_latitude_deg: float = 58.0
    # Keeps continental nuclei out of the tropics: nuclei drawn nearer the
    # equator than this are spread into the band between it and the polar
    # limit above, evenly by area. 0 = no limit, as every world was drawn.
    # Land still reaches roughly one craton radius further toward the
    # equator. A Temperate world line in the World Brief sets it.
    craton_min_latitude_deg: float = 0.0

    # ================================================================
    # TECTONICS — relief
    # ================================================================
    continental_base_m: float = 420.0
    oceanic_base_m: float = -4100.0
    abyssal_floor_m: float = -5600.0
    max_orogeny_m: float = 6100.0              # tallest collisional belt
    trench_depth_m: float = -8900.0
    summit_soft_ceiling_m: float = 6200.0      # relief compresses above this
    ridge_height_m: float = 2200.0             # swell above the abyssal plain

    # --- the grain of a mountain belt -------------------------------------
    # A belt built as one distance-decayed hump is a sausage, and a sausage is
    # what a reader calls a blob. Real orogens are a comb of ranges running
    # parallel to the front -- Occidental, Central and Oriental in the Andes,
    # the whole Valley-and-Ridge -- separated by longitudinal valleys, and the
    # flanks between them are cut to pieces by their own drainage.
    range_spacing_km: float = 128.0     # across-strike spacing of sub-ranges
    range_relief_share: float = 0.46    # how deep the comb cuts into belt height
    dissection_m: float = 1800.0        # valley depth carved into an upland
    dissection_scale: float = 105.0     # its wavelength (higher = finer)

    # How far each boundary type's signal reaches, km
    collision_reach_km: float = 620.0
    subduction_reach_km: float = 430.0
    rift_reach_km: float = 340.0
    ridge_reach_km: float = 700.0
    # A trench is a trough about 100 km across where it is deeper than half
    # its cut -- the narrowest landform the production grid draws; Earth's
    # are 60-70 km. At 190 km its deep part filled small seas and short
    # deep stretches read as broad holes rather than trenches.
    trench_reach_km: float = 120.0

    # An Andean margin is a trench offshore of a continent, not on its shore.
    arc_continent_reach_km: float = 650.0      # continent still overrides at this range
    arc_probe_km: float = 420.0                # how far each side we look for one

    # Rift segments that break through flood and become inland seas; the rest
    # stall as valleys. Share is the fraction of rift length that fails.
    rift_floor_m: float = -1500.0              # trough depth of a stalled rift
    rift_shoulder_m: float = 1350.0            # flanking uplift of a stalled rift
    # Rifts come in segments separated by structural highs the rift never broke
    # through -- Albertine, Tanganyika, Malawi rather than one ditch. Without
    # this a long boundary floods end to end and saws its continent in half.
    rift_segment_share: float = 0.45           # fraction of rift length that is graben
    rift_segment_scale: float = 44.0           # segment length; higher = shorter
    rift_sill_floor: float = 0.18            # how deep the trough is *at* a sill
    rift_sill_uplift_m: float = 420.0  # structural high between grabens

    # How hard a border drawn on the canvas holds its ground. 0 ignores the
    # drawn borders entirely and the realm flood runs as it does on a world
    # nobody drew; values below 1 make your own drawn ground cheap to hold and
    # somebody else's dear. At 1 the land inside the traced border is author
    # canon, regardless of water share, ordinary ruling reach or wilderness.
    drawn_realm_hold: float = 1.0

    # Narrow, near-waterline land is broken into chains: the simulation does
    # not resolve the cross-valleys that do it in reality.
    land_break_m: float = 260.0        # amplitude of the added detail
    land_break_scale: float = 130.0    # its wavelength (higher = finer)
    land_break_reach_km: float = 190.0 # how far inland counts as narrow
    land_break_relief_m: float = 420.0 # how far above the waterline counts as low
    land_break_polar_cap: float = 3.2  # extra detail where the map stretches

    rift_flood_share: float = 0.34             # fraction of rift length that fails
    rift_flood_gain: float = 1.9               # extra depth on a failed segment

    # --- intracratonic basins ---------------------------------------------
    # Broad, shallow sags well inside a landmass. On Earth these are Hudson
    # Bay, the Baltic, the Michigan and Williston basins: the reason a
    # continent has a bite out of it rather than a smooth rim. A few of them do
    # more for a silhouette than any amount of crinkling the coast, because
    # they work at the scale a reader actually sees.
    #
    # Depth is drawn per basin from a long-tailed distribution. Most stay dry
    # and read as lowland; some flood into gulfs; and once in a while a world
    # gets one deep and wide enough to be an inland sea. That last case is rare
    # by design rather than forbidden -- it is the feature a world gets
    # remembered for.
    n_interior_basins: int = 3
    interior_basin_km: float = 1050.0          # median radius
    interior_basin_depth_m: float = 850.0      # median sag at the centre
    interior_basin_depth_spread: float = 0.62  # lognormal sigma; the long tail
    interior_basin_flood_chance: float = 0.22  # share drawn deep enough to drown
    interior_basin_wobble: float = 0.85        # irregularity; 0 = a perfect dish
    interior_basin_aspect_min: float = 1.45    # least elongation of a basin system
    interior_basin_aspect_max: float = 2.80    # longest preferred structural axis
    interior_basin_lobes: int = 3              # overlapping sub-basins per system

    # A hotspot chain is a plume *tail*. The head arrives first and far
    # larger, and leaves flood basalt rather than a volcano: the Deccan and
    # Siberian Traps, hundreds of thousands of square kilometres erupted in a
    # geological instant. Placed at the oldest end of an existing chain, so a
    # province and its island track are one event.
    n_igneous_provinces: int = 2
    igneous_province_km: float = 820.0         # radius of the basalt plateau
    igneous_province_height_m: float = 620.0   # stacked flow thickness
    n_hotspots: int = 9
    hotspot_chain_length: int = 7              # islands per mature chain
    hotspot_island_km: float = 62.0            # radius of one shield volcano
    hotspot_swell_m: float = 420.0             # the rise the whole chain sits on

    # Continental shelf profile. The flat bench between these two distances is
    # what later produces broad beaches and shallow seas.
    shelf_outer_km: float = 230.0
    shelf_inner_km: float = 30.0
    slope_depth_m: float = -1500.0
    shelf_depth_outer_m: float = -140.0
    shelf_depth_inner_m: float = -55.0
    coastal_plain_m: float = 90.0
    coastal_transition_km: float = 180.0        # passive-margin rise from shore to interior
    active_margin_transition_km: float = 95.0   # steeper, but still resolved, Andean margin
    coastal_rise_m_per_km: float = 14.0         # passive-margin elevation envelope
    active_margin_rise_m_per_km: float = 36.0   # active-margin elevation envelope
    nearshore_depth_m_per_km: float = 7.0       # shelf/slope descent immediately offshore
    active_nearshore_depth_m_per_km: float = 24.0

    # --- Freedom from Earth ------------------------------------------
    # This is a fantasy world; Earth's values are a starting point, not a
    # ceiling. These two multiply the whole relief and volcanic signal, so you
    # can build a young, violent planet or a worn-down old one without
    # re-tuning a dozen separate numbers.
    relief_scale: float = 1.0                  # 2.0 = towering, 0.5 = worn down
    volcanism: float = 1.0                     # scales hotspots and arc volcanoes
    # "flat" levels all land to a low plain once the ground is built -- the
    # coastline and the sea stay -- for an author who sculpts every range
    # themselves (world/flat_land.py).
    land_relief: str = "generated"

    # Fractal detail
    noise_octaves: int = 8
    noise_base_frequency: float = 2.1
    noise_lacunarity: float = 2.03
    noise_gain: float = 0.5
    continental_relief_m: float = 900.0        # noise amplitude on land
    oceanic_relief_m: float = 620.0            # noise amplitude on seafloor

    # ================================================================
    # PRESENTATION OF THE SPHERE
    # ================================================================
    # Slide the map's left/right edge into open ocean so continents are drawn
    # whole instead of split across the seam. Longitude is arbitrary on an
    # invented world, so this costs nothing physically.
    center_continents: bool = True
    seam_window_km: float = 1500.0             # width of ocean gap to look for

    # ================================================================
    # CLIMATE — temperature
    # ================================================================
    equator_sst_c: float = 29.5
    polar_sst_c: float = -10.0
    temp_profile_exponent: float = 0.42        # lower = flatter mid-latitudes
    ice_albedo_cooling_c: float = 5.0          # bounded ice-albedo correction
    # Bare ground keeps ice only where the summer cannot clear the winter's
    # snow (world/climate.py). A glacial maximum's sheets are already built,
    # and their height and whiteness keep their own summers cold, so they
    # hold against bare-ground summers this many degrees warmer.
    ice_sheet_hold_c: float = 0.0              # extra summer warmth built ice sheets survive
    ocean_thermal_damping: float = 0.115       # seasonal swing kept over shallow-mixed seas
    land_thermal_damping: float = 0.30         # seasonal swing kept over land
    continentality_gain: float = 0.85          # extra swing far inland
    lapse_rate_c_per_km: float = 6.2
    heat_transport_passes: int = 14            # meridional heat transport strength
    max_seasonal_swing_c: float = 45.0         # rail on the seasonal excursion
    seasons: tuple = ("midwinter", "spring", "midsummer", "autumn")

    # ================================================================
    # CLIMATE — circulation
    # ================================================================
    hadley_edge_deg: float = 31.0              # subtropical high latitude
    ferrel_edge_deg: float = 63.0              # subpolar low latitude (Earth ~60 N, ~65 S)
    itcz_shift_deg: float = 9.0                # ITCZ migration each way
    itcz_land_boost: float = 0.4               # extra migration over hot land (beyond its heat lows)
    thermal_pressure_gain: float = 0.45        # strength of monsoon lows
    pressure_smoothing_km: float = 550.0       # scale below which SLP is unresolved
    divergence_smoothing_km: float = 450.0     # scale below which divergence is noise
    max_wind_ms: float = 32.0
    # Two of the rules of the world's air, both multipliers on Earth's (1).
    # The belts are the zonal pressure bands the trades and westerlies blow
    # between; the strength is how hard a given pressure field drives the
    # air, below the ceiling above.
    wind_belt_strength: float = 1.0            # depth of the pressure belts the prevailing winds blow between
    wind_strength: float = 1.0                 # how hard the pressure field drives the wind

    # ================================================================
    # CLIMATE — rainfall
    # ================================================================
    # Rainfall is solved at this many points around the orbit and then
    # aggregated back into the four named seasons. Four is one sample per
    # season and is what every world so far was built with. Twelve resolves
    # the ITCZ's migration far better — monsoon edges and rain shadows stop
    # snapping between quadrants — at approximately three times the moisture
    # transport cost, which is the single most expensive phase in the run.
    # Must divide into four equal groups, so 4, 8 or 12.
    climate_samples_per_year: int = 4
    moisture_iterations: int = 260
    evaporation_rate: float = 0.050
    orographic_gain: float = 2.9               # rain on windward slopes
    convergence_gain: float = 3.2              # rain in the ITCZ and storm tracks
    convective_gain: float = 1.60              # rain from heat and humidity
    rainout_base: float = 0.0060               # rain needs uplift, not just time
    subsidence_suppression: float = 0.88       # descending air suppresses rain
    land_recycle: float = 0.68                 # share of rain that transpires back
    eddy_mixing: float = 0.45                  # transient-storm moisture transport
    eddy_length_km: float = 420.0
    storm_wander_ms: float = 3.2               # storm-track meander amplitude
    global_mean_precip_mm: float = 1100.0      # planetary water budget; Earth ~1000
    # A region world's what-if prevailing wind (world/whatif_wind.py): ()
    # or (from_deg, speed_ms, lat, lon, width_km, height_km). Laid on the
    # seasons' winds inside the region only; never on a whole planet.
    region_wind: tuple = ()

    # ================================================================
    # CLIMATE — ocean
    # ================================================================
    current_iterations: int = 900              # elliptic solver sweeps
    current_sst_gain: float = 6.0              # max SST anomaly from advection, C
    sst_advect_iterations: int = 90

    # ================================================================
    # HYDROLOGY
    # ================================================================
    river_convergence_min: float = 1.5         # v3: contributing cells per cell of upstream path before a channel is drawn; 0 disables
    hydro_depression_epsilon_m: float = 0.01   # minimum relief counted as a depression
    hydro_micro_depression_area_km2: float = 1800.0  # smaller artifacts are safely filled
    hydro_micro_depression_depth_m: float = 28.0     # shallower artifacts are safely filled
    hydro_breach_max_depth_m: float = 95.0     # maximum shallow obstruction to breach
    hydro_breach_max_length_cells: int = 18    # maximum least-cost breach path
    runoff_infiltration_scale: float = 0.82    # global soil/bedrock infiltration strength
    groundwater_baseflow_fraction: float = 0.64  # recharge returned as sustained flow
    groundwater_recession_per_year: float = 1.55 # aquifer drainage speed
    vegetation_interception_max: float = 0.12  # maximum rainfall held by canopy
    snowmelt_factor_mm_c_day: float = 3.2      # degree-day snowmelt rate
    snowmelt_base_temperature_c: float = -0.5  # melt begins above this temperature
    glacier_melt_mm_yr: float = 360.0          # background meltwater from inherited ice
    river_min_mean_discharge_m3s: float = 6.0  # sustained seasonal channel threshold
    river_min_peak_discharge_m3s: float = 18.0 # flash/ephemeral channel threshold
    river_perennial_min_discharge_m3s: float = 2.0  # low-flow threshold for permanence
    river_perennial_min_fraction: float = 0.12 # low-flow / mean-flow permanence threshold
    landscape_erosional_age_myr: float = 18.0  # older networks develop wider meanders
    sediment_supply_scale: float = 1.0         # promotes wandering and braided channels
    bank_cohesion_scale: float = 1.0           # vegetation/substrate resistance to migration
    floodplain_development: float = 1.0        # scales estimated active floodplain width
    channel_meander_scale: float = 1.0         # scales physically eligible channel curvature
    channel_braiding_threshold: float = 0.62   # sediment per m³ of flow to braid (0.62: 1 kg/m³)
    lake_evaporation_scale: float = 1.0        # open/closed lake water-balance loss
    lake_seepage_mm_yr: float = 90.0           # annual leakage through lake beds
    lake_closed_salinity_aridity: float = 0.48 # aridity threshold for saline closed lakes
    river_threshold_km2: float = 9000.0        # drainage needed to draw a river
    major_river_threshold_km2: float = 220000.0

    erosion_passes: int = 2                    # stream-power + hillslope rounds
    erosion_strength: float = 1.0              # how fast the land wears down: river cutting and slope wear together
    # Separate hands on the two processes `erode` runs. Both default to 1.0
    # and multiply the existing terms, so a world that does not touch them is
    # bit-identical to one built before they existed.
    fluvial_erosion_scale: float = 1.0         # river incision only
    hillslope_diffusion_scale: float = 1.0     # slope creep and infill only
    # The area exponent m of the stream-power law E = K A^m S: how much more a
    # great river cuts than a brook. It pivots on a 10,000 km² river, so it
    # reshapes the valleys without turning every river's cut up or down.
    stream_power_area_exponent: float = 0.45   # how much more a great river cuts than a stream

    # A delta is drawn only where the simulation says one is owed: a big river
    # arriving with no gradient left, with the load to build on a shelf shallow
    # enough (world/delta_building.py). The Rhône's basin is ~98,000 km², the
    # Po's ~74,000; the load decides which of the rivers past this build.
    delta_min_drainage_km2: float = 80000.0
    delta_max_slope: float = 0.0013            # m/m over the last stretch
    delta_max_depth_m: float = -260.0          # sea floor at the mouth
    delta_reach_km: float = 190.0              # fan length for the largest rivers

    # Size/depth classify a substantial lake versus smaller/shallow standing
    # water. Every preserved basin still participates in the water balance;
    # display-scale thresholds cannot grant it an unaccounted river outlet.
    # Small fresh water remains a lake, not a salt pan. This static classification
    # does not establish an observed seasonal drying cycle.
    lake_min_depth_m: float = 55.0     # a lake's DEEPEST point must reach this
    # Area threshold for the substantial-lake class; smaller solved freshwater
    # footprints remain represented with their small/shallow class.
    lake_min_area_km2: float = 6000.0

    # ================================================================
    # SURFACE GEOLOGY AND SOILS
    # ================================================================
    # Parent material comes from tectonics; climate, drainage, vegetation and
    # slope then build or strip the soil profile. This is a worldbuilding-scale
    # pedology model rather than a chemical soil-horizon solver.
    soil_profile_depth_m: float = 2.4          # mature soil depth on workable ground

    # ================================================================
    # GLACIAL HISTORY
    # ================================================================
    # A bounded cold-phase reconstruction runs before final hydrology. It
    # resolves continental/alpine erosion and till at map scale; smaller kettle
    # ponds and shield lakes remain an honest sub-grid density field.
    glaciation_enabled: bool = True
    glacial_history_strength: float = 1.0      # 0 disables; >1 stronger cold-phase legacy
    glacial_max_cooling_c: float = 7.0         # cold-phase anomaly relative to present
    glacial_sheet_reach_km: float = 2350.0     # expansion from persistent accumulation
    glacial_max_erosion_m: float = 185.0       # ordinary map-scale erosional ceiling
    glacial_max_deposition_m: float = 75.0     # retreat-margin till and moraine cover
    glacial_lake_density: float = 1.0          # sub-grid lake-district abundance
    glacial_fjord_depth_m: float = 600.0       # outlet troughs cut below the sea; 0 cuts none

    # ================================================================
    # GEOLOGICAL RESOURCES
    # ================================================================
    # These are overlapping prospectivity provinces, not proven reserve
    # tonnages. Tectonics and basin history decide what can plausibly occur.
    resource_model_enabled: bool = True
    resource_abundance: float = 1.0            # scales all deposit-family potentials
    resource_mountain_bias: float = 0.0        # favour metal deposits in existing mountain geology
    # Banded iron formations are a dated event, not a preference: they record
    # the interval when a world's ocean first carried free oxygen, and they
    # stop once it does. Earth's peak is about 2,500 Myr ago. A world whose
    # crust is all younger than the window simply has none.
    banded_iron_peak_age_myr: float = 2500.0
    banded_iron_window_myr: float = 620.0
    resource_min_prospectivity: float = 0.30   # threshold for a mapped primary province

    # ================================================================
    # BIOMES
    # ================================================================
    # 2 applied Köppen's real warm-half/cold-half rainfall test to the dry
    # threshold; 3 splits the one wetland class into bog and fen, marsh,
    # swamp forest and salt marsh, each from its own water source. It records
    # which classifier built a world; before 1.0 there is only the current
    # one, and a world saved under an older version loads as 4. Model 4
    # refines open grass hosts; it does not simulate fire or grazing.
    biome_model_version: int = 4
    biome_smoothing_passes: int = 1            # 0 raw; 1-3 remove isolated map-cell speckle
    desert_min_area_km2: float = 40000.0       # smaller deserts fold into the steppe around them
    treeline_base_m: float = 4300.0            # tree line at the equator
    treeline_fall_m_per_deg: float = 55.0      # how fast it falls with latitude
    tropical_wet_floor_mm: float = 720.0       # driest season above this = rainforest
    temperate_rain_mm: float = 1700.0          # above this = temperate rainforest
    savanna_max_precip_mm: float = 1800.0
    # How readily trees close in where the climate allows them. 1 is Earth's
    # balance of forest and grassland; above it woodland takes steppe and
    # savanna on drier ground and canopies close, below it the land stays
    # open. True deserts stay deserts either way.
    forest_cover: float = 1.0
    # How readily water stands on flat ground: impermeable clays, blocked
    # outlets, beaver country. 1 is Earth's balance; above it bogs, marshes
    # and swamps spread onto steeper ground and narrower floodplains, below
    # it the land drains. Where they form, and which kind, is still the
    # climate's and the rivers' to decide.
    wetland_cover: float = 1.0
    koppen_offset_summer_mm: float = 280.0     # aridity threshold, summer-wet
    koppen_offset_even_mm: float = 140.0
    koppen_offset_winter_mm: float = 0.0
    # Where dry country begins: a multiplier on Köppen's whole dry line.
    # Above 1 more ground counts as dry and steppe and desert spread; below 1
    # they shrink. The deserts, desert ground and dunes all read the one line.
    dry_line_scale: float = 1.0                # above 1 steppe and desert spread; below 1 they shrink
    # Where the biomes draw their other lines (Rules of the world). Each
    # default is Köppen's or Earth's own, so at the defaults every world
    # draws the biomes it always did (world/biomes.py biome_lines).
    tundra_line_c: float = 10.0                # warmest month below this = tundra
    ice_line_c: float = 0.0                    # warmest month below this = ice
    boreal_line_c: float = -8.0                # coldest month below this = boreal forest
    tropical_line_c: float = 17.0              # coldest month at or above this = tropics
    hot_desert_line_c: float = 12.0            # mean year at or above this = hot desert, below = cold
    mediterranean_summer_c: float = 19.0       # dry summers warmer than this = Mediterranean woodland
    desert_line_share: float = 0.5             # rain under this share of the dry line = desert
    grassland_line_share: float = 1.0          # rain under this share of the dry line = open grass, not forest
    # An author's own biomes (world/custom_biomes.py): a name, colour, map
    # symbol, climate envelope, canopy kind and priority each, classified
    # into the biome table's reserved slots. Edited in Advanced's Your
    # biomes rather than as a field.
    custom_biomes: tuple = ()
    # World-local habitat rules. They feed the Species & varieties reader.
    custom_species: tuple = ()
    ecosystem_mode: str = "balanced"
    reef_max_depth_m: float = 70.0
    reef_min_temp_c: float = 21.0
    shelf_sea_depth_m: float = 220.0

    # ================================================================
    # THE IMPOSSIBLE LAYER
    # ================================================================
    # Magical regions are selected as linked themes that read the physical
    # world. Use the theme flags and n_themes; set fantasy_enabled False for a
    # mundane world. The legacy per-kind controls below remain loadable for old
    # config files but are hidden until a future placer gives them honest
    # independent semantics.
    fantasy_enabled: bool = True
    # Themes, not a catalogue. Each is one linked story anchored where the
    # physical world justifies it; most of the planet stays ordinary.
    theme_volcanic: bool = True
    theme_blight: bool = True
    theme_fey: bool = True
    theme_ocean: bool = True
    theme_frost: bool = True
    theme_fungal: bool = True
    n_themes: int = 3                      # pick this many of the enabled themes
    magic_source: str = "geological"      # lore-system source: geological, celestial, divine, biological, or unknown
    magic_cost: str = "high"              # lore-system cost: low, moderate, high, or catastrophic
    # A place should read as a place, not as a paint spill: ~200-900 km across,
    # not the 5-6 million km2 the old per-kind placer produced.
    power_radius_km: float = 460.0
    n_blightlands: int = 2
    blight_radius_km: float = 900.0
    n_ashlands: int = 2
    ash_radius_km: float = 520.0
    n_firelands: int = 3
    fire_radius_km: float = 300.0
    n_fungal_forests: int = 3
    fungal_radius_km: float = 480.0
    n_feywoods: int = 3
    feywood_radius_km: float = 460.0
    n_frostbound: int = 2
    frost_radius_km: float = 700.0
    n_glasswastes: int = 2
    glass_radius_km: float = 420.0
    n_skylands: int = 3
    skyland_radius_km: float = 320.0
    n_sunken: int = 3
    sunken_radius_km: float = 380.0
    n_maelstroms: int = 2
    maelstrom_radius_km: float = 260.0
    leyline_max_km: float = 9000.0
    draw_leylines: bool = False                # arcane overlay; off the main plates

    # ================================================================
    # CIVILISATION
    # ================================================================
    # How much of a people the world invents. "full" chooses hearths, towns,
    # realms, roads and sea lanes around whatever the author placed.
    # "authored" keeps exactly the places the author drew or pinned and
    # invents none (with nothing placed there is no hearth at all; a realm
    # on the realm roster by name alone still gets one). "none" builds no settlements at
    # all -- no realms, roads, lanes or city plans: a physical world, and
    # the fastest to simulate.
    civilisation: str = "full"
    # Where the realms come from, separately from the towns. "generated"
    # grows realms from the world's own hearths and seats around the
    # author's. "authored" grows only the author's realms -- named on the
    # realm roster, traced as borders, or a capital placed with the Sculptor
    # -- and every generated hearth stays an ordinary town that raises no
    # flag; with no author realm the land is unclaimed. The towns, roads and
    # sea lanes are unchanged ("Clear generated realms").
    realm_source: str = "generated"
    # Whether the world writes lore for its peoples as suggestions: their
    # histories, faiths, governments, rulers, customs, diplomacy and story
    # hooks. "none" keeps only what the maps are made of -- realm and
    # culture names, capitals, territories and measured trade -- for an
    # author who brings their own lore. It is read after the simulation, so
    # changing it on a saved world rebuilds the story only.
    generated_lore: str = "suggestions"
    generated_languages: bool = True
    n_cradles: int = 7                         # primary hearths
    n_secondary: int = 14                      # secondary centres
    n_towns: int = 420                         # third tier, only on close-in plates
    generate_city_maps: bool = True           # draw city plans; settlements and lore stay enabled
    # Every landmass at least this big gets a named city, even if the
    # global draw for hearths passed it over entirely.
    settled_landmass_min_km2: float = 1.0e6
    cradle_min_separation_km: float = 1400.0
    town_min_separation_km: float = 190.0
    irrigation_gain: float = 0.95              # desert-river farming vs rain-fed
    # Relative weights of the suitability terms; they need not sum to 1.
    w_agriculture: float = 0.42
    w_water: float = 0.13
    w_coast: float = 0.14
    w_terrain: float = 0.13
    w_highland: float = 0.09
    w_season: float = 0.09
    w_resources: float = 0.055                # mining/trade bonus; subordinate to food and water
    # Roads and realms
    build_roads: bool = True
    # Whether the roads the author drew on a saved world (the Sculptor's
    # Road tool) are built. They are built with generated roads off too
    # ("Only the roads I draw"); off as well is "No roads".
    drawn_roads: bool = True
    road_coarsen: int = 4                      # realm flood resolution; routes use native cells
    road_max_link_km: float = 2600.0           # maximum great-circle gap between road endpoints
    road_wall_elev_m: float = 4000.0           # above this a road detours to a pass
    build_realms: bool = True                  # political regions around hearths
    realm_reach_km: float = 2600.0             # how far a capital's writ runs
    wilderness_share: float = 0.28             # share of land left unclaimed
    n_minor_realms: int = 8                    # extra polities; exact on traced political maps
    # A keep goes where the road has to climb: the summit of a route that
    # crosses real relief is a pass, and a pass is worth holding.
    pass_min_elev_m: float = 900.0
    pass_min_climb_m: float = 550.0
    pass_min_separation_km: float = 700.0

    build_sea_lanes: bool = True
    # Whether the sea lanes the author drew or imported (an Azgaar map's sea
    # routes, the Road tool's Sea lane rank) are laid. They are laid with
    # generated lanes off too ("Only my sea lanes"); off as well is "No sea
    # lanes".
    drawn_sea_lanes: bool = True
    port_max_coast_km: float = 160.0           # a settlement this near the sea can be a port
    port_share: float = 0.5                    # of those, the better-sheltered share
    sea_lane_max_km: float = 3200.0
    # What the open ocean between worlds means to their peoples
    # (world/contact.py): "connected" lets lanes, trade and wars cross it as
    # reach allows; "distant" gives each world language families of its own;
    # "out of contact" also lets no sea lane, trade or relation cross it, so
    # each side is unaware of the other. An ocean is a divide where it is at
    # least contact.DIVIDE_GAP_KM wide.
    continent_contact: str = "connected"

    # ================================================================
    # NAMING
    # ================================================================
    name_max_syllables: int = 4                # candidates longer than this are redrawn
    name_apostrophe_policy: str = "rare"       # rare keeps language rules; forbid removes apostrophes
    # Linguistic scope is chosen before hearths receive individual languages.
    # A range instead of one fixed number lets seed search keep some variation
    # while avoiding the old default where a large world inevitably used every
    # family in the catalogue.
    # The land decides how many families inside the range: one per language
    # region -- the hearths of one shore within names.REGION_KM of each
    # other -- so a cut-off continent grows its own family (names.NameForge).
    name_family_min: int = 2
    name_family_max: int = 6
    name_family_relation: str = "related_cluster"  # one_family, related_cluster, varied_world
    name_allowed_families: tuple = ()           # empty means classic families plus authored tongues
    name_forbidden_families: tuple = ()         # removed after the allow-list is applied

    # ================================================================
    # OUTPUT
    # ================================================================
    out_dir: str = "out"
    hillshade_exaggeration: float = 5.0
    hillshade_azimuth_deg: float = 315.0
    # The 30 degree grid ruled into the sheets a build saves in the world
    # folder. Off by default since Delta V9: the map on screen and every
    # export are drawn without it, and the Grid button lays one over the map.
    draw_graticule: bool = False
    graticule_step_deg: int = 30
    draw_titles: bool = True
    globe_size: int = 520
    # Output size and sampling. The plate widths are the delivered resolution;
    # the supersample factor is how many samples every drawn edge gets before it
    # is resolved down, which is what makes a coastline read as a drawn line
    # rather than a staircase.
    #
    # Both cost time and memory *quadratically*, and memory is the binding
    # constraint: a 4200 px continent plate at a factor of 3 peaks near 24 GB,
    # and the same plate at a factor of 2 near 16 GB. The renderer warns before
    # it starts if a plate looks too big for the machine. Drop the factor to 2
    # first — it is the cheaper of the two and costs the least visually.
    atlas_supersample: int = 3                 # samples per output pixel, per axis
    plate_width_world: int = 4800
    plate_width_continent: int = 4200
    plate_width_region: int = 3600
    # A plate's height follows its crop, so a tall continent turns a nominal
    # 4200 px width into a taller sheet than that. This bounds the long edge.
    plate_max_dimension: int = 12000           # longest delivered edge of any plate
    atlas_memory_guard: bool = True            # size each plate to fit the machine
    atlas_memory_headroom: float = 0.70        # share of free memory one plate may use
    atlas_label_profile: str = "balanced"      # quiet | balanced | reference
    lake_display_profile: str = "balanced"     # scientific | balanced | major; drawing only
    atlas_village_label_density: float = 0.55  # share of minor settlement labels offered to the placer

    atlas_margin: bool = True                  # legend and scale on paper, not on the map
    atlas_crop_to_land: bool = True            # world plate crops to the inhabited band
    palette: str = "atlas"                     # plate look: atlas | parchment | woodcut | watercolour | portolan | admiralty | admiralty_navy | night
    # Coast and sea. Widths are in final-image pixels, so a line keeps its
    # weight whether the sheet is a world map or one river valley.
    atlas_coast_weight_px: float = 1.7         # the inked shoreline itself
    atlas_coast_hachures: int = 2              # concentric offshore strokes
    atlas_shelf_stroke: bool = True            # a firmer line at the shelf break
    atlas_depth_contours: bool = True          # engraved isobaths in open water
    atlas_sea_rhumbs: bool = True              # faint portolan web over the sea
    # Which biome vocabulary the world is classified in. "terran" is the
    # twenty-three Koeppen classes CartoVox has always used; another is supplied
    # by an extension and registered by name.
    biome_vocabulary: str = "terran"            # biome vocabulary this world is written in

    # Off until deliberately turned on: enabling it means agreeing to run
    # Python you placed in <data root>/extensions/ yourself. Worlds are never
    # a source of code, so importing one somebody sent you stays safe.
    extensions_enabled: bool = False            # load user extensions from the data directory

    # Off by default: turning it on relocates the hearths of every world
    # already made. When on, agriculture may only begin where a founder crop
    # package actually grows.
    use_domestication_hearths: bool = False     # let wild crop packages decide where farming starts

    # Data maps are a data product first, so both of these are off by
    # default: a relief sheet shows the mask the simulation produced unless
    # somebody asks for something else. When on, the dossier declares it.
    data_map_detail_scale: int = 1             # render data maps at Nx grid resolution (1-4)
    data_map_coast_detail: float = 0.0         # sub-cell shoreline crinkle on data maps (0 = off)

    atlas_coast_detail: float = 0.30           # sub-cell crinkle on the shoreline
    atlas_lake_shore_detail: float = 0.22      # sub-cell irregularity on inland water
    atlas_ground_softness: float = 0.55        # biome-edge blur, in grid cells
    plate_region_km: float = 1500.0            # height of an auto-framed regional plate
    plate_max_continents: int = 5
    plate_max_regions: int = 6
    brush_variants: int = 6                    # painted stamp variants per kind
    save_npz: bool = True
    save_json: bool = True


CONFIG = PlanetConfig()


# Text settings with a fixed vocabulary are choices, not free-form prose.
# Keeping that vocabulary beside the config makes every studio surface render
# the same control and prevents a spelling mistake from silently becoming a
# different simulation mode.
SETTING_CHOICES = {
    "ring_air_holder": (("walls", "Rim walls"), ("field", "A transparent field"),
                        ("terraces", "Terraced walls"), ("dome", "Roofed dome")),
    "ring_edge_treatment": (("natural", "Natural coast"), ("shelves", "Shallow shelves"), ("spillways", "Spillways")),
    "ring_wall_wear": (("none", "None"), ("weathered", "Weathered (10% lower)"), ("ancient", "Ancient (30% lower)")),
    "ring_landform": (("continental", "Continental belt"),
                      ("many", "Many continents"),
                      ("archipelago", "Island chains"),
                      ("isles", "Scattered isles"),
                      ("spine", "Continental spine"),
                      ("belt", "Land belt with straits"),
                      ("strait", "Central strait"),
                      ("braided", "Braided ridges"),
                      ("inland", "Inland seas"),
                      ("engineered", "Engineered sectors")),
    "ring_globe_mode": (("great_circle", "One great circle of the globe"),
                        ("full_wrap", "The whole globe, stretched onto the belt")),
    "ring_globe_land_mode": (("exact", "The globe's own coasts"),
                             ("adjusted", "Sea re-levelled to the land share"),
                             ("exact_biomes", "Globe coasts and land biomes"),
                             ("adjusted_biomes", "Re-levelled sea and globe land biomes")),
    "illumination_mode": (("rotating", "Rotating day and night"),
                          ("fixed", "Permanent day and night (approximate climate)")),
    "world_shape": (
        ("globe", "A globe"),
        ("disc", "A disc with an Edge"),
        ("flat", "A flat world (experimental)"),
    ),
    "disc_face_light": (
        ("flip", "Coin-flip: the disc turns its faces to the sun in turn"),
        ("edge", "The sun circles the rim, lighting both faces low"),
    ),
    "flat_outline": (
        ("rectangle", "A rectangle"),
        ("ellipse", "An ellipse"),
        ("mask", "A shape from a picture"),
    ),
    "flat_edge": (
        ("sea", "Open sea all round"),
        ("walled", "A wall at the world's end"),
        ("ring", "Ringworld"),
        ("torus", "Doughnut planet"),
        ("wrap", "Wraps round, east to west and north to south"),
    ),
    "flat_sun": (
        ("circling", "A sun that circles above"),
        ("fixed", "A sun that stands still"),
        ("twin", "Two suns circling"),
    ),
    "season_hold": (
        ("year", "The yearly average"),
        ("winter", "Winter: summers stay cold"),
        ("summer", "Summer: winters stay warm"),
    ),
    "rotation_direction": (
        ("prograde", "Prograde: with its orbit, as Earth"),
        ("retrograde", "Retrograde: against its orbit, as Venus"),
    ),
    "runaway_greenhouse_stage": (
        ("moist", "Moist greenhouse: seas drawing back"),
        ("steam", "Steam world: seas just boiled away"),
        ("venus", "Venus: water long gone, crushing air"),
    ),
    "spin_orbit_resonance": (
        ("none", "Spins freely"),
        ("3:2", "Three spins every two orbits, as Mercury"),
        ("1:1", "Tidally locked: one face to the star"),
    ),
    "star_system": (
        ("single", "One star"),
        ("circumbinary", "Two close stars, circled together"),
        ("companion", "A far companion star"),
    ),
    "land_relief": (
        ("generated", "Raised by the simulation"),
        ("flat", "Flat: a low plain to sculpt"),
    ),
    "terrain_land_heights": (
        ("auto", "From the picture where it has shading"),
        ("picture", "Always from the picture"),
        ("guide", "The picture as a guide"),
        ("generated", "Raised by CartoVox inside the coastline"),
    ),
    "terrain_height_range": (
        ("auto", "Fitted to a planet's heights"),
        ("raw", "Raw: the tones as stored"),
        ("full", "Full range: brightest land is the summit"),
        ("metres", "Metres you set for black and white"),
    ),
    "terrain_sea_floor": (
        ("auto", "From the picture where it has shading"),
        ("picture", "Always from the picture"),
        ("guide", "The picture as a guide"),
        ("generated", "Shaped by CartoVox"),
    ),
    "terrain_ground": (
        ("reconstruct", "Rebuilt by the simulation from my map"),
        ("as_supplied", "Kept as I supplied it"),
    ),
    "terrain_relief_placement": (
        ("tectonic", "Wherever the seed puts it"),
        ("coastal", "Along the coasts"),
        ("interior", "Deep inland"),
        ("lowland", "Low and rolling"),
    ),
    "terrain_image_mode": (
        ("auto", "Auto detect"),
        ("heightfield", "Heightfield"),
        ("land-water", "Land and water"),
        ("colour-map", "Colour map"),
        ("transparent-mask", "Transparent silhouette"),
        ("hypsometric-map", "Hypsometric relief map"),
        ("contour-map", "Contour/topographic coastline"),
    ),
    "magic_source": (
        ("geological", "Geological"),
        ("celestial", "Celestial"),
        ("divine", "Divine"),
        ("biological", "Biological"),
        ("unknown", "Unknown"),
    ),
    "magic_cost": (
        ("low", "Low"),
        ("moderate", "Moderate"),
        ("high", "High"),
        ("catastrophic", "Catastrophic"),
    ),
    "name_apostrophe_policy": (
        ("rare", "Rare"),
        ("forbid", "Forbid"),
    ),
    "civilisation": (
        ("full", "Generated towns"),
        ("authored", "Only the places I place"),
        ("none", "No peoples — a physical world"),
    ),
    "realm_source": (
        ("generated", "Generated realms"),
        ("authored", "Only the realms I draw"),
    ),
    "generated_lore": (
        ("suggestions", "Suggest lore for me"),
        ("none", "None: I bring my own lore"),
    ),
    "continent_contact": (
        ("connected", "Connected"),
        ("distant", "Distant"),
        ("out_of_contact", "Out of contact"),
    ),
    "name_family_relation": (
        ("one_family", "One family"),
        ("related_cluster", "Related cluster"),
        ("varied_world", "Varied world"),
    ),
    "atlas_label_profile": (
        ("quiet", "Quiet"),
        ("balanced", "Balanced"),
        ("reference", "Reference"),
    ),
    "lake_display_profile": (
        ("scientific", "Scientific"),
        ("balanced", "Balanced"),
        ("major", "Major only"),
    ),
    "palette": (
        ("atlas", "CartoVox"),
        ("parchment", "Parchment"),
        ("woodcut", "Woodcut print"),
        ("watercolour", "Watercolour wash"),
        ("portolan", "Medieval portolan"),
        ("admiralty", "Admiralty chart"),
        ("admiralty_navy", "Admiralty chart, cyan on navy"),
        ("night", "Night atlas"),
    ),
}


def rotation_sign(source, tilt=None) -> float:
    """+1 for a planet spinning with its orbit, -1 against it.

    The one number the spin becomes. Every Coriolis term in the climate, the
    cyclone beta drift, the wave climate and the lunar day take it as a
    factor, so a prograde world is arithmetically untouched: multiplying by
    1.0.

    ``source`` is a config (a PlanetConfig, or a saved world_config.json as a
    dict), and then both of the settings that decide the spin are read: the
    rotation direction, and the axial tilt, because a tilt past 90 degrees is
    a planet turned over, spinning against its orbit (the IAU convention:
    Uranus 97.8, Venus 177.4). A Retrograde direction on a turned-over planet
    turns it back. A bare direction string is still accepted, with ``tilt``
    beside it when the caller has one.
    """
    direction = source
    if isinstance(source, Mapping):
        direction = source.get("rotation_direction")
        if tilt is None:
            tilt = source.get("axial_tilt_deg")
    elif source is not None and not isinstance(source, str):
        direction = getattr(source, "rotation_direction", None)
        if tilt is None:
            tilt = getattr(source, "axial_tilt_deg", None)
    sign = -1.0 if str(direction or "").strip().lower() == "retrograde" else 1.0
    from .orbit import is_turned_over
    return -sign if is_turned_over(tilt) else sign


def spin_direction(source, tilt=None) -> str:
    """"prograde" or "retrograde": which way the planet really turns.

    The rotation direction setting and a tilt past 90 degrees together, as
    :func:`rotation_sign` reads them.
    """
    return "retrograde" if rotation_sign(source, tilt) < 0 else "prograde"


# ---------------------------------------------------------------------------
# What a field is allowed to be
# ---------------------------------------------------------------------------
# Bounds are here to stop a setting *breaking* the world, not to stop it being
# strange. A 54-degree tilt, a world of islands, a planet with twice Earth's
# relief -- those are the interesting end of the range and they stay reachable.
# What is bounded is the handful of values that make the simulation meaningless
# (a land fraction of zero has no sea level to solve for), that cost memory
# quadratically, or that are a count and cannot be negative.
#
# Anything absent from this table is unbounded on purpose.
LIMITS = {
    "forest_cover": (0.25, 3.0),
    "wetland_cover": (0.25, 3.0),
    "data_map_detail_scale": (1, 4),
    "data_map_coast_detail": (0.0, 1.0),
    # identity and grid -- resolution costs time and memory as w*h
    "width": (180, 5760),
    "height": (90, 2880),

    # the planet
    "radius_km": (800.0, 40000.0),
    "gravity": (0.5, 40.0),
    # Past 90 the planet lies turned over and spins against its orbit, as
    # Uranus (98) does: 97 has the seasons of 83 with the spin reversed.
    "axial_tilt_deg": (0.0, 180.0),
    "day_length_hours": (1.0, 2000.0),
    "substellar_lat_deg": (-90.0, 90.0),
    "disc_rim_deg": (20.0, 70.0),
    "disc_warm_ring_deg": (0.0, 90.0),
    "disc_climate_scale": (0.4, 6.0),
    "disc_cold_ring_deg": (0.0, 70.0),
    "disc_faces": (1, 2),
    "disc_flip_lean_deg": (0.0, 80.0),
    "ring_rim_height_m": (0.0, 2000000.0),
    "ring_keel_thickness_km": (0.0, 2000.0),
    "ring_transit_kmh": (0.0, 20000.0),
    "ring_field_inset_km": (0.0, 8000.0),
    "ring_rim_sea_percent": (0.0, 8.0),
    "ring_daylight": (0.1, 1.0),
    "ring_spin_hours": (0.0, 1e9),
    "ring_radius_km": (0.0, 1e9),
    "ring_inclination_deg": (0.0, 180.0),
    "ring_node_deg": (-180.0, 180.0),
    "ring_globe_phase_deg": (-180.0, 180.0),
    # Past 40 degrees either way the lamp would sit beyond a typical belt's
    # rim walls, whose shadows this model leaves out.
    "ring_lamp_offset_deg": (-40.0, 40.0),
    "ring_lamp_swing_deg": (0.0, 40.0),
    "ring_screens": (1, 32),
    "ring_sectors": (1, 24),
    "ring_pattern_strength": (0.0, 1.0),
    # A flat sheet is at least 500 km a side (studio_routes/flat_worlds.py);
    # a ring may be a habitat cylinder a few km round (world/ringworld.py).
    "torus_major_km": (500.0, 6366.0),
    "torus_minor_km": (40.0, 5800.0),
    "torus_density_gcc": (1.0, 12.0),
    "torus_spin_hours": (0.0, 2000.0),
    "torus_pattern_strength": (0.0, 1.0),
    "torus_tube_scale": (0.0, 3.0),
    "flat_width_km": (5.0, 40000.0),
    "flat_height_km": (5.0, 40000.0),
    "flat_sun_height_km": (100.0, 40000.0),
    "flat_sun_reach": (0.3, 4.0),
    "flat_season_swing": (0.0, 0.9),
    "flat_wind_turn_deg": (-90.0, 90.0),
    "flat_spin_gradient": (0.0, 2.0),
    "substellar_lon_deg": (-180.0, 180.0),
    # A 3:2 world's year is one and a half of its spins, a locked world's
    # one (world/orbit.py spin_orbit_fields).
    "year_length_days": (1.0, 100000.0),
    "stellar_irradiance_wm2": (50.0, 6000.0),
    # TRAPPIST-1, a real star with Earth-sized worlds in its habitable
    # zone, shines 0.00055 Suns.
    "star_luminosity_solar": (0.0001, 1000.0),
    "star_mass_solar": (0.01, 100.0),
    "orbital_distance_au": (0.01, 1000.0),
    "orbital_eccentricity": (0.0, 0.92),
    "longitude_of_periapsis_deg": (0.0, 360.0),
    "precession_period_years": (0.0, 1.0e9),
    "precession_year": (-1.0e9, 1.0e9),
    "apsidal_precession_period_years": (0.0, 1.0e10),
    # Mars's chaotic tilt swings tens of degrees; 45 either way is the most
    # a cycle may ask.
    "obliquity_cycle_amplitude_deg": (0.0, 45.0),
    "obliquity_cycle_period_years": (0.0, 1.0e9),
    "surface_pressure_bar": (0.05, 20.0),
    "atmospheric_greenhouse_c": (-80.0, 120.0),
    "season_strength": (0.0, 2.0),
    "ocean_salinity_ppt": (0.0, 120.0),
    "target_ice_fraction": (-1.0, 0.98),
    "moon_mass_lunar": (0.0, 1000.0),
    "moon_distance_km": (1000.0, 100000000.0),
    "moon_orbital_period_days": (0.1, 100000.0),
    "moon_inclination_deg": (0.0, 180.0),
    "tidal_amplification": (0.0, 20.0),
    "max_tidal_range_m": (0.0, 200.0),
    # Exomoon mode: from an ice giant (Neptune 0.054) to the heaviest brown
    # dwarf; from Io's orbit inward of 6 host radii to a wide Callisto.
    "host_mass_jupiter": (0.03, 80.0),
    "host_radius_jupiter": (0.2, 3.0),
    "host_internal_temperature_k": (0.0, 3000.0),
    "host_obliquity_deg": (0.0, 90.0),
    "exomoon_distance_km": (20000.0, 50000000.0),
    "exomoon_inclination_deg": (0.0, 90.0),
    "exomoon_eccentricity": (0.0, 0.3),
    "exomoon_sub_host_lon_deg": (-180.0, 180.0),
    # Rings from just above the ground to a wide debris disc; a pair of
    # stars from a contact-close pair to a wide one.
    "ring_inner_radii": (1.02, 20.0),
    "ring_outer_radii": (1.05, 40.0),
    "ring_tilt_deg": (0.0, 90.0),
    "ring_optical_depth": (0.01, 5.0),
    "companion_mass_solar": (0.08, 50.0),
    "companion_luminosity_solar": (0.0, 1000.0),
    "binary_separation_au": (0.005, 10.0),
    "companion_distance_au": (2.0, 100000.0),
    "companion_longitude_deg": (0.0, 360.0),
    # 0 leaves nothing to solve a sea level against; 1 leaves no sea.
    "target_land_fraction": (0.02, 1.0),
    "glacial_sea_level_drop_m": (0.0, 300.0),
    "ice_sheet_hold_c": (0.0, 15.0),
    # The import reader's own range (world/hypsometry.py water_tone reads it
    # from here): a sheet whose sea is clipped flat at black is cut just above
    # that tone, (0 + 1.5) / 256, and a tighter bound moved that coastline
    # between a world's first build and every rebuild after it.
    "terrain_sea_level_fraction": (0.004, 0.996),
    "terrain_land_max_m": (100.0, 30000.0),
    "terrain_ocean_depth_m": (100.0, 30000.0),
    "terrain_height_gamma": (0.15, 5.0),
    "terrain_height_low_m": (-30000.0, 30000.0),
    "terrain_height_high_m": (-30000.0, 30000.0),
    "terrain_range_height_m": (100.0, 12000.0),
    "terrain_guide_strength": (0.0, 1.0),
    "terrain_class_steer": (0.0, 1.5),
    "story_seed": (-1, 2147483647),

    # tectonics -- counts, and fractions of a sphere
    "n_plates": (2, 200),
    "plate_junction_repair_passes": (1, 50),
    "primary_ridge_count": (1, 20),
    "plate_motion_coherence": (0.0, 1.0),
    "plate_motion_twist": (0.0, 1.0),
    "ridge_anchor_separation_deg": (5.0, 120.0),
    "n_cratons": (1, 200),
    "n_assemblies": (1, 60),
    "n_microcontinents": (0, 200),
    "continent_target": (0, 60),
    "continent_size_grading": (1.0, 4.0),
    "continent_zones": (0, 12),
    "continent_cold_zones": (0, 12),
    "continent_isolated_zones": (0, 12),
    "continent_zone_gap_km": (420.0, 4000.0),
    "coast_raggedness": (0.0, 2.0),
    "coastal_erosion": (0.0, 2.0),
    "coastal_deposition": (0.0, 2.0),
    "n_igneous_provinces": (0, 12),
    "igneous_province_km": (150.0, 3000.0),
    "igneous_province_height_m": (0.0, 4000.0),
    "n_hotspots": (0, 200),
    "hotspot_chain_length": (1, 60),
    "continental_crust_fraction": (0.02, 0.95),
    "lone_craton_chance": (0.0, 1.0),
    "craton_max_latitude_deg": (0.0, 90.0),
    "craton_min_latitude_deg": (0.0, 60.0),
    "island_limit": (-1, 200),
    "rift_flood_share": (0.0, 1.0),
    "rift_segment_share": (0.05, 1.0),
    "rift_segment_scale": (1.0, 200.0),
    "rift_sill_floor": (0.0, 0.55),
    "rift_sill_uplift_m": (0.0, 4000.0),
    "drawn_realm_hold": (0.0, 1.0),
    "range_spacing_km": (30.0, 600.0),
    "range_relief_share": (0.0, 0.9),
    "dissection_m": (0.0, 3000.0),
    "dissection_scale": (8.0, 400.0),
    "land_break_m": (0.0, 3000.0),
    "land_break_scale": (4.0, 400.0),
    "land_break_reach_km": (0.0, 3000.0),
    "land_break_relief_m": (10.0, 6000.0),
    "land_break_polar_cap": (1.0, 12.0),
    "coastal_transition_km": (20.0, 1000.0),
    "active_margin_transition_km": (10.0, 500.0),
    "coastal_rise_m_per_km": (1.0, 100.0),
    "active_margin_rise_m_per_km": (1.0, 150.0),
    "nearshore_depth_m_per_km": (1.0, 100.0),
    "active_nearshore_depth_m_per_km": (1.0, 200.0),
    "rift_floor_m": (-9000.0, 0.0),
    "rift_shoulder_m": (0.0, 6000.0),
    "rift_flood_gain": (0.0, 6.0),
    "rift_reach_km": (40.0, 1500.0),
    "interior_basin_flood_chance": (0.0, 1.0),
    "n_interior_basins": (0, 40),
    "interior_basin_aspect_min": (1.0, 6.0),
    "interior_basin_aspect_max": (1.0, 8.0),
    "interior_basin_lobes": (1, 7),

    # climate -- iteration counts, and shares
    "climate_samples_per_year": (4, 12),
    "moisture_iterations": (1, 4000),
    "current_iterations": (1, 8000),
    "heat_transport_passes": (0, 200),
    "sst_advect_iterations": (0, 2000),
    "hadley_edge_deg": (1.0, 89.0),
    "ferrel_edge_deg": (1.0, 89.0),

    # rules of the world: winds, wear and the biomes' lines
    "wind_belt_strength": (0.3, 2.0),
    "wind_strength": (0.4, 2.5),
    "erosion_strength": (0.0, 3.0),
    "stream_power_area_exponent": (0.3, 0.6),
    "dry_line_scale": (0.5, 2.0),
    "tropical_wet_floor_mm": (300.0, 1500.0),
    "savanna_max_precip_mm": (900.0, 3000.0),
    "temperate_rain_mm": (900.0, 3200.0),
    "treeline_base_m": (2000.0, 6000.0),
    "tundra_line_c": (4.0, 16.0),
    "ice_line_c": (-6.0, 6.0),
    "boreal_line_c": (-20.0, 0.0),
    "tropical_line_c": (10.0, 24.0),
    "hot_desert_line_c": (0.0, 24.0),
    "mediterranean_summer_c": (14.0, 26.0),
    "desert_line_share": (0.2, 0.9),
    "grassland_line_share": (0.6, 2.0),

    # hydrology and biomes
    "erosion_passes": (0, 10),
    "fluvial_erosion_scale": (0.0, 4.0),
    "hillslope_diffusion_scale": (0.0, 4.0),
    "biome_model_version": (4, 4),
    "biome_smoothing_passes": (0, 3),
    "desert_min_area_km2": (0.0, 2.0e6),
    "river_convergence_min": (0.0, 50.0),
    "hydro_depression_epsilon_m": (0.0, 10.0),
    "hydro_micro_depression_area_km2": (0.0, 1.0e7),
    "hydro_micro_depression_depth_m": (0.0, 1000.0),
    "hydro_breach_max_depth_m": (0.0, 3000.0),
    "hydro_breach_max_length_cells": (0, 1000),
    "runoff_infiltration_scale": (0.0, 3.0),
    "groundwater_baseflow_fraction": (0.0, 1.0),
    "groundwater_recession_per_year": (0.01, 20.0),
    "vegetation_interception_max": (0.0, 0.8),
    "snowmelt_factor_mm_c_day": (0.0, 20.0),
    "snowmelt_base_temperature_c": (-20.0, 10.0),
    "glacier_melt_mm_yr": (0.0, 5000.0),
    "river_min_mean_discharge_m3s": (0.0, 1.0e6),
    "river_min_peak_discharge_m3s": (0.0, 1.0e6),
    "river_perennial_min_discharge_m3s": (0.0, 1.0e6),
    "river_perennial_min_fraction": (0.0, 1.0),
    "landscape_erosional_age_myr": (0.0, 500.0),
    "sediment_supply_scale": (0.0, 5.0),
    "bank_cohesion_scale": (0.0, 5.0),
    "floodplain_development": (0.0, 4.0),
    "channel_meander_scale": (0.0, 4.0),
    "channel_braiding_threshold": (0.0, 1.0),
    "lake_evaporation_scale": (0.1, 4.0),
    "lake_seepage_mm_yr": (0.0, 5000.0),
    "lake_closed_salinity_aridity": (0.0, 1.0),
    "river_threshold_km2": (1.0, 1.0e7),
    "lake_min_depth_m": (1.0, 8000.0),
    "soil_profile_depth_m": (0.1, 12.0),
    "glacial_history_strength": (0.0, 2.0),
    "glacial_max_cooling_c": (0.0, 18.0),
    "glacial_sheet_reach_km": (100.0, 6000.0),
    "glacial_max_erosion_m": (0.0, 800.0),
    "glacial_max_deposition_m": (0.0, 400.0),
    "glacial_lake_density": (0.0, 3.0),
    "glacial_fjord_depth_m": (0.0, 1300.0),
    "resource_abundance": (0.1, 3.0),
    "resource_mountain_bias": (0.0, 2.0),
    "banded_iron_peak_age_myr": (0.0, 4500.0),
    "banded_iron_window_myr": (50.0, 3000.0),
    "resource_min_prospectivity": (0.0, 1.0),
    "atlas_lake_shore_detail": (0.0, 0.6),

    # civilisation -- counts
    "settled_landmass_min_km2": (1.0e4, 5.0e7),
    "n_cradles": (1, 200),
    "n_secondary": (0, 500),
    "n_towns": (0, 4000),
    "n_minor_realms": (0, 200),
    "road_coarsen": (1, 32),
    "wilderness_share": (0.0, 0.9),
    # A city state at the low end, an empire that takes months to cross at the
    # high one. Beyond about 4,000 km no pre-modern capital governs anything.
    "realm_reach_km": (120.0, 4000.0),
    "w_resources": (0.0, 0.5),
    "port_share": (0.0, 1.0),
    "name_max_syllables": (2, 8),
    "name_family_min": (1, 11),
    "name_family_max": (1, 11),

    # output -- these two cost memory quadratically; see atlas_supersample
    "atlas_supersample": (1, 4),
    "plate_width_world": (600, 12000),
    "plate_width_continent": (600, 12000),
    "plate_width_region": (600, 12000),
    "plate_max_dimension": (1200, 20000),
    "atlas_memory_headroom": (0.1, 0.95),
    "atlas_village_label_density": (0.0, 1.0),
    "plate_max_continents": (0, 40),
    "plate_max_regions": (0, 40),
    "brush_variants": (1, 32),
}


def clamp_field(name, value):
    """A value forced into its field's allowed range, or unchanged if free.

    NaN is rejected outright rather than clamped. Every comparison with NaN is
    False, so ``min(max(nan, lo), hi)`` hands NaN straight back and the caller
    is told it was "clamped" — which is how a NaN land fraction reached the sea
    level solver, where ``frac > target`` is never true and the bisection ran
    all the way down to the lowest point on the planet. The world came out
    entirely land, with no error anywhere.
    """
    if name == "illumination_mode" and value not in ("rotating", "fixed"):
        raise ValueError("illumination_mode must be 'rotating' or 'fixed'")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(
            f"{name} must be a finite number, not {value!r}")
    bounds = LIMITS.get(name)
    if bounds is None or isinstance(value, bool) or not isinstance(value, (int, float)):
        return value, False
    lo, hi = bounds
    out = min(max(value, lo), hi)
    if isinstance(value, int) and not isinstance(value, bool):
        out = int(round(out))
    return out, out != value


# Fields the studio should not expose as sliders (identity / paths, or legacy
# controls that the current runtime does not read). Keeping legacy fields in the
# dataclass preserves old config files without pretending they affect a run.
_HIDDEN_IN_STUDIO = {
    "generated_languages",  # The saved-world authorship choice on the dashboard.
    "seed", "out_dir", "save_npz", "save_json", "geologic_foundation_path",
    "real_earth", "terrain_heightmap_path", "terrain_complete_world", "terrain_completion_fill", "tectonic_intent_path",
    # Studio owns these through its explicit Preview, Quick, and Full quality
    # tiers. Exposing raw grid and solver budgets let an old preview recipe
    # quietly degrade the next finished world's every map and numerical field.
    "width", "height", "moisture_iterations", "current_iterations",
    "use_domestication_hearths", "extensions_enabled", "biome_vocabulary", "generate_city_maps",
    # An author's biomes have their own editor (web/custom-biomes.js).
    "custom_biomes", "custom_species", "ecosystem_mode",
    # A region world's what-if wind is set in the Weather panel (web/region-wind.js).
    "region_wind",
    # Provenance, not a knob: it records which classifier produced a world.
    "biome_model_version",
    "sea_level_m", "terrain_source_sea_level_m", "rift_reach_km", "subduction_reach_km",
    "globe_size", "atlas_crop_to_land",
    # A disc world's shape is set by Create's A disc world, which builds the
    # disc round its hidden globe; on a globe they would only crowd the land
    # into one cap (docs/design/disc-worlds.md).
    "world_shape", "disc_rim_deg", "disc_warm_ring_deg", "disc_climate_scale",
    "disc_cold_ring_deg", "disc_faces", "disc_face_light", "disc_flip_lean_deg",
    # A flat world's sheet sets these (docs/design/flat-worlds.md).
    "flat_outline", "flat_width_km", "flat_height_km", "flat_edge", "flat_mask_path",
    "ring_rim_sea_percent", "ring_rim_height_m", "ring_air_holder", "ring_edge_treatment", "ring_wall_wear",
    "ring_keel_thickness_km", "ring_daylight", "ring_screens",
    "ring_landform", "ring_sectors", "ring_pattern_strength",
    "ring_light_source", "ring_spin_hours", "ring_radius_km", "ring_physics_note",
    "ring_globe", "ring_inclination_deg", "ring_node_deg", "ring_spill_mountains", "ring_transit_kmh",
    "ring_field_inset_km", "ring_globe_mode", "ring_globe_phase_deg", "ring_globe_land_mode", "ring_path_offsets",
    "ring_lamp_offset_deg", "ring_lamp_swing_deg",
    "torus_major_km", "torus_minor_km", "torus_density_gcc", "torus_spin_hours",
    "torus_landform", "torus_pattern_strength", "torus_physics_note", "torus_tube_scale",
    "flat_sun", "flat_sun_height_km", "flat_sun_reach", "flat_season_swing",
    "flat_wind_turn_deg", "flat_spin_gradient",
    "n_blightlands", "blight_radius_km", "n_ashlands", "ash_radius_km",
    "n_firelands", "fire_radius_km", "n_fungal_forests", "fungal_radius_km",
    "n_feywoods", "feywood_radius_km", "n_frostbound", "frost_radius_km",
    "n_glasswastes", "glass_radius_km", "n_skylands", "skyland_radius_km",
    "n_sunken", "sunken_radius_km", "n_maelstroms", "maelstrom_radius_km",
}


#: The settings that change how generation works rather than what it starts
#: from: how hard the winds blow, how fast the land wears, how rivers cut and
#: where the biomes draw their lines. Advanced shows them together as one
#: group, wherever they sit below, and an author can save, share and load
#: them as a set of rules (web/advanced-settings.js).
RULES_GROUP = "RULES OF THE WORLD"
RULE_FIELDS = (
    "wind_strength", "wind_belt_strength",
    "erosion_strength", "fluvial_erosion_scale", "stream_power_area_exponent",
    "hillslope_diffusion_scale",
    "dry_line_scale", "tropical_wet_floor_mm", "savanna_max_precip_mm",
    "temperate_rain_mm", "treeline_base_m",
    "tundra_line_c", "ice_line_c", "boreal_line_c", "tropical_line_c",
    "desert_line_share", "grassland_line_share", "hot_desert_line_c",
    "mediterranean_summer_c",
)


def source_notes_and_groups():
    """Each field's trailing comment and the section header it sits under.

    Read from this file's own source. An installed build ships no source, so
    there the same two tables come from ``world/source_facts.json``, which the
    build writes from this function (world/source_facts.py).
    """
    src_path = os.path.join(os.path.dirname(__file__), "config.py")
    try:
        with open(src_path, encoding="utf-8") as handle:
            src = handle.read()
    except OSError:
        from .source_facts import load_facts
        facts = load_facts()
        if facts is not None:
            return dict(facts["config_notes"]), dict(facts["config_groups"])
        src = ""

    notes = {}
    groups_by_field = {}
    current_group = "General"
    lines = src.splitlines()
    i = 0
    while i < len(lines):
        stripped = lines[i].strip()
        if stripped.startswith("# ==="):
            i += 1
            while i < len(lines) and lines[i].strip().startswith("# ==="):
                i += 1
            if i < len(lines) and lines[i].strip().startswith("# "):
                title = lines[i].strip()[2:].strip()
                if title and not title.startswith("==="):
                    current_group = title
                i += 1
                while i < len(lines) and lines[i].strip().startswith("# ==="):
                    i += 1
            continue
        if stripped.startswith("#"):
            i += 1
            continue
        if ":" in stripped:
            name = stripped.split(":", 1)[0].strip()
            if name.isidentifier():
                groups_by_field[name] = current_group
                # The comment starts at the first "#" after a space: a
                # colour default ("#d9c9a3") holds one of its own.
                comment = re.search(r"\s#", stripped)
                if comment:
                    notes[name] = stripped[comment.end():].strip()
        i += 1

    return notes, groups_by_field


#: A string setting whose value is a colour, as ``#rrggbb``.
_HEX_COLOUR = re.compile(r"#[0-9a-fA-F]{6}")


def config_schema(cfg: PlanetConfig = None):
    """
    Grouped field list for the studio: name, type, value, note, group.
    Notes come from the trailing comments in this file.
    """
    cfg = cfg or CONFIG
    notes, groups_by_field = source_notes_and_groups()

    groups = []
    by_id = {}
    for f in fields(cfg):
        if f.name in _HIDDEN_IN_STUDIO:
            continue
        val = getattr(cfg, f.name)
        if isinstance(val, bool):
            typ = "bool"
        elif isinstance(val, int):
            typ = "int"
        elif isinstance(val, float):
            typ = "float"
        elif isinstance(val, tuple):
            typ = "tuple"
            val = ",".join(str(x) for x in val)
        else:
            val = str(val)
            # A colour is picked, not spelled (Advanced draws a colour well).
            typ = "colour" if _HEX_COLOUR.fullmatch(val) else "str"
        gid = (RULES_GROUP if f.name in RULE_FIELDS
               else groups_by_field.get(f.name, "Other"))
        if gid not in by_id:
            rec = {"id": gid, "name": gid, "fields": []}
            by_id[gid] = rec
            groups.append(rec)
        bounds = LIMITS.get(f.name)
        by_id[gid]["fields"].append({
            "name": f.name,
            "type": typ,
            "value": val,
            "note": notes.get(f.name, ""),
            "min": None if bounds is None else bounds[0],
            "max": None if bounds is None else bounds[1],
            "choices": [
                {"value": choice, "label": label}
                for choice, label in SETTING_CHOICES.get(f.name, ())
            ],
        })
    if RULES_GROUP in by_id:
        by_id[RULES_GROUP]["fields"].sort(
            key=lambda field: RULE_FIELDS.index(field["name"]))
    return groups


def _coerce_config_value(name, raw, current):
    """One conversion contract for applied settings and migration evidence."""
    if name == "ring_path_offsets":
        from .ring_path import offsets
        return offsets(raw)
    if name == "custom_biomes":
        from .custom_biomes import normalise
        return tuple(normalise(raw))
    if name == "region_wind":
        from .whatif_wind import normalise
        return normalise(raw)
    if name in {"custom_species", "ecosystem_mode"}:
        from . import author_species
        return (tuple(author_species.normalise(raw)) if name == "custom_species"
                else author_species.mode(raw))
    if isinstance(current, bool):
        if isinstance(raw, bool):
            return raw
        value = str(raw).strip().lower()
        if value not in {"1", "true", "yes", "on", "0", "false", "no", "off"}:
            raise ValueError(f"{name} must be true or false")
        return value in {"1", "true", "yes", "on"}
    if isinstance(current, int):
        if isinstance(raw, bool) or (isinstance(raw, float) and
                                    (not math.isfinite(raw) or not raw.is_integer())):
            raise ValueError(f"{name} must be a whole number")
        return int(raw)
    if isinstance(current, float):
        if isinstance(raw, bool):
            raise ValueError(f"{name} must be a number")
        value = float(raw)
        if not math.isfinite(value):
            raise ValueError(f"{name} must be a finite number")
        return value
    if isinstance(current, tuple):
        return tuple(raw) if isinstance(raw, (list, tuple)) else tuple(x.strip() for x in str(raw).split(","))
    if isinstance(current, str) and not isinstance(raw, str):
        raise ValueError(f"{name} must be text")
    return raw


def apply_dict_overrides(cfg: PlanetConfig, overrides: dict) -> PlanetConfig:
    """Apply a {field: value} map, coercing to each field's declared type."""
    if not overrides:
        return cfg
    known = {f.name: f for f in fields(cfg)}
    updates = {}
    for key, raw in overrides.items():
        if key not in known:
            continue
        try:
            val = _coerce_config_value(key, raw, getattr(cfg, key))
        except (TypeError, ValueError, OverflowError) as exc:
            print(f"    note: ignoring {key}: {exc}", flush=True)
            continue
        # Last line of defence: the studio bounds its inputs, but the API is
        # reachable without it, and a value outside these ranges does not make
        # a strange world -- it makes a broken one.
        try:
            val, clamped = clamp_field(key, val)
        except ValueError as exc:
            print(f"    note: ignoring {key}: {exc}", flush=True)
            continue
        if clamped:
            print(f"    note: {key} was outside its allowed range and has been "
                  f"clamped to {val}.", flush=True)
        updates[key] = val
    return replace(cfg, **updates) if updates else cfg


# ---------------------------------------------------------------------------
# Loading a config saved by an older version
# ---------------------------------------------------------------------------

#: Bumped whenever a field is added to, removed from, or renamed in
#: PlanetConfig. A saved world records the version it was written with, so a
#: later CartoVox can say precisely what it had to fill in.
#:
#: 1  every world written before the version was recorded at all
#: 2  adds biome_model_version, climate_samples_per_year, the igneous province
#:    fields and the banded iron window
#: 3  adds tectonic_intent_path
#: 4  adds data_map_detail_scale and data_map_coast_detail
#: 5  adds use_domestication_hearths
#: 6  adds extensions_enabled
#: 7  adds biome_vocabulary
#: 9  removes lake_seasonal_storage_years and atlas_river_meander, two controls
#:    nothing ever read. The first could not bind: measured across three seeds,
#:    every lake this model keeps holds between 2 and 730 years of its own
#:    throughput, so a dry-season storage test never fires anywhere in the
#:    field's range. The second was superseded upstream -- `_reach_geometry`
#:    gives every reach a real cubic curve whose sinuosity comes from
#:    `channel_meander_scale`, and a decorative sine on top of a measured one
#:    would be double-counting. A world saved with either field still loads;
#:    the migration report names them under `unknown_fields`.
#: 10 adds atlas_label_profile, the scale-aware editorial label hierarchy.
#: 11 adds lake_display_profile, a presentation-only lake generalisation rule.
#: 12 adds explicit language-family range, relationship and allow/forbid intent.
#: 13 adds river_convergence_min and hydrology model version 3, which only
#:    draws a channel where flow has converged (more contributing cells than
#:    cells of upstream path) so a smooth mountain front no longer reads as a
#:    fan of parallel rivers. Saved worlds keep the version they were built with.
#: 14 removes current_relaxation and wind_drift_gain: numerical relaxation
#:    and the relative stress response are internal ocean-solver constants.
#: 15 adds story_seed (-1 follows the world seed) and the import interview's
#:    fields terrain_relief_placement, terrain_range_height_m and
#:    terrain_class_steer, each defaulting to what the build did before.
#: 16 adds terrain_completion_fill for regional maps with ocean-only surroundings.
#: 17 adds coast_raggedness and coast_margin_typing, both defaulting to the
#:    coasts every world was already built with.
#: 18 adds civilisation ("full" places hearths exactly as before; "authored"
#:    keeps only the author's places; "none" places nobody).
#: 19 adds land_relief ("flat" levels the land to a plain to sculpt) and
#:    terrain_land_heights / terrain_sea_floor (a picture side that is one
#:    flat tone gets relief CartoVox raises instead of one flat height).
#: 20 removes hydrology_model_version, lake_shore_depth_m,
#:    lake_min_drainage_km2, saltpan_min_depth_m, saltpan_min_drainage_km2 and
#:    saltpan_evaporative_threshold. Before 1.0 only one hydrology model exists
#:    (the lake-node, channel-tree model 3), so its version records nothing,
#:    and the other five were read only by the pre-graph lake and salt-pan
#:    solver retired with models 1 and 2: the lake-node solver decides salt pans
#:    from each basin's water balance. A world saved with any of them still
#:    loads; the migration report names them under `unknown_fields`.
#: 21 adds rotation_direction ("prograde" keeps every world's spin as it
#:    was; "retrograde" flips the sign of the Coriolis parameter so the
#:    wind belts, gyres and rain shadows mirror, and the sun rises in the
#:    west).
#: 21 also adds generated_lore ("suggestions" writes lore as every world
#:    did; "none" keeps names, capitals and territories and no invented
#:    histories, faiths, governments or hooks).
#: 21 also adds forest_cover (1 keeps every world's forests as they were).
#: 22 adds terrain_ground ("reconstruct" builds every import as before;
#:    "as_supplied" keeps the imported land and heights as they came in).
#: 22 also adds continent_target and the three continent_zones fields
#:    (0 keeps the craton assemblies every world was built from).
#: 23 adds wetland_cover (1 keeps the wetlands biome model 3 draws).
#: 24 adds realm_source ("generated" grows realms as every world did;
#:    "authored" grows only the author's realms and keeps the towns).
#: 25 adds drawn_roads (on builds the roads the author drew with the
#:    Sculptor's Road tool, with generated roads or without them).
#: 26 adds drawn_sea_lanes (on lays the sea lanes the author drew or
#:    imported, with generated lanes or without them).
#: 27 adds coastal_erosion (0 keeps every world's coasts as they were).
#: 28 separates numeric source sea level from the world's zero elevation datum.
#: 29 removes climate_workers. How many climate seasons are solved at once is
#:    decided by each run from the machine's spare memory
#:    (world/generation_performance.py), and was never a property of the
#:    world: the seasons solved side by side hold the same numbers as one at a
#:    time. A world saved with it still loads; the migration report names it
#:    under `unknown_fields`.
#: 31 adds continent_zone_gap_km (900 keeps the sea between zones as it was)
#:    and continent_contact ("connected" lets routes cross every ocean as
#:    before; "distant" and "out_of_contact" keep worlds apart).
#: 32 adds terrain_guide_strength and the "guide" choice of
#:    terrain_land_heights / terrain_sea_floor (a drawing followed as a guide:
#:    its shape kept, its ground generated). Read only for a side set to
#:    "guide", so every other world builds as it did.
#: 33 adds glacial_sea_level_drop_m (0 keeps the sea where the land fraction
#:    solves it; the Ice age planet lowers it 120 m) and ice_sheet_hold_c (0
#:    keeps land ice to bare ground's summers, as before).
#: 34 adds glacial_fjord_depth_m (how far below the sea the outlet glaciers
#:    cut their troughs; 0 cuts no fjords, as before).
#: 35 adds coastal_deposition (0 builds no barriers, lagoons, spits, reefs
#:    or atolls, as before).
#: 36 adds Exomoon mode: exomoon_enabled (False builds every world as
#:    before) and the host and orbit it reads, host_mass_jupiter,
#:    host_radius_jupiter, host_internal_temperature_k, host_obliquity_deg,
#:    exomoon_distance_km, exomoon_inclination_deg and exomoon_eccentricity.
#: 37 adds axial precession: precession_period_years and precession_year
#:    (0 keeps the closest approach where its setting puts it).
#: 38 adds world_shape ("globe" builds every world as before; "disc" puts
#:    the land on a cap round the pole, laid flat as a disc world) and
#:    disc_rim_deg, the disc's rim in degrees from the pole.
#: 39 adds the rules of the world: wind_strength, wind_belt_strength,
#:    stream_power_area_exponent and dry_line_scale (1, 1, 0.45 and 1 keep
#:    every world's winds, valleys and deserts as they were).
#: 40 adds exomoon_sub_host_lon_deg, the longitude a moon's giant host hangs
#:    over (0 keeps it over 0° N 0° E, as before).
#: 41 adds disc_warm_ring_deg and disc_climate_scale, where a disc's
#:    warm and cold rings fall (90 and 1 keep its globe's own belts, as
#:    before).
#: 42 adds terrain_height_range ("auto" fits a heightmap's tones to a planet's
#:    height curve, as every import before) and terrain_height_low_m /
#:    terrain_height_high_m, the heights of black and white it reads as
#:    "metres".
#: 43 reads precession_period_years as the spin axis's wobble round its
#:    cone and adds apsidal_precession_period_years, the orbit's own turn
#:    (0 keeps every closest approach where the wobble alone puts it).
#: 44 adds the obliquity cycle, obliquity_cycle_amplitude_deg and
#:    obliquity_cycle_period_years (0 keeps every tilt steady), and
#:    spin_orbit_resonance ("none" spins every world freely, as before).
#: 45 adds chaotic_obliquity, Deep Time's Mars-like wandering tilt (off
#:    keeps every history's regular swing).
#: 46 renames two orbit settings onto the scales reference books use:
#:    solar_constant becomes stellar_irradiance_wm2, where Earth's measured
#:    1361 W/m2 builds the climate the old 1395 did, and periapsis_phase_deg
#:    becomes longitude_of_periapsis_deg, counted from the northern spring
#:    equinox (Earth 102.9; the old 0 is 90). The old names load as unknown
#:    fields, so a saved value is never read on the wrong scale.
#: 47 adds disc_cold_ring_deg, a cold ring placed on a disc between its
#:    hub and rim (0 places none: every disc as before).
#: 48 adds the biomes' boundary lines as rules (tundra_line_c, ice_line_c,
#:    boreal_line_c, tropical_line_c, hot_desert_line_c,
#:    mediterranean_summer_c, desert_line_share, grassland_line_share; each
#:    default is the line every world was classified with) and
#:    custom_biomes, an author's own biomes (empty keeps the generated ones).
#: 49 adds world_shape "flat", a true flat world (experimental), and its
#:    settings: flat_outline, flat_width_km, flat_height_km, flat_edge,
#:    flat_mask_path, flat_sun, flat_sun_height_km, flat_sun_reach,
#:    flat_season_swing, flat_wind_turn_deg and flat_spin_gradient (read
#:    only by a flat world: every globe and disc as before).
#: 50 adds world-local species and the ecosystem setting.
#: 51 adds rings (rings_enabled, ring_inner_radii, ring_outer_radii,
#:    ring_tilt_deg, ring_optical_depth, ring_colour) and a second star
#:    (star_system, companion_mass_solar, companion_luminosity_solar,
#:    binary_separation_au, companion_distance_au, companion_longitude_deg).
#:    Off and "single" build every world as before.
#: 52 adds runaway_greenhouse and runaway_greenhouse_stage: a world past the
#:    runaway-greenhouse edge loses its seas when asked (off builds every
#:    world as before).
#: 53 adds a two-sided disc: disc_faces, disc_face_light and
#:    disc_flip_lean_deg (1 face builds every disc as before).
#: 54 adds torus_tube_scale, the doughnut planet's tube section against the
#:    level one physics gives (read only by a doughnut planet).
#: 55 adds a ring's globe placement (ring_globe_mode, ring_globe_phase_deg,
#:    ring_globe_land_mode) and its lamp's place on the axis
#:    (ring_lamp_offset_deg, ring_lamp_swing_deg), read only by a ring; the
#:    defaults build every ring as before.
#: 56 adds continent_size_grading (1 keeps every counted world's continent
#:    sizes as they were).
#: 57 adds craton_min_latitude_deg (0 keeps nuclei anywhere up to the polar
#:    limit) and island_limit (-1 keeps every island); the defaults build
#:    every world as before.
CONFIG_SCHEMA_VERSION = 57

SCHEMA_VERSION_FIELD = "config_schema_version"

#: Keys `world_config.json` carries that are not simulation fields. The build
#: stamp (world/build_stamp.py) is provenance, not a setting, so a saved
#: config never reports it as a field it dropped.
_NON_FIELD_KEYS = {SCHEMA_VERSION_FIELD, BUILD_STAMP_FIELD}

#: Fields a saved world fills with something other than the new-world
#: default when its file predates them. ``terrain_sea_level_auto`` arrived
#: without a schema bump (still 16), and its default reads the water line
#: from the sheet afresh -- right for a raw sheet handed to the CLI, wrong
#: for a saved world, whose stored sheet was already cut at its saved level
#: and which every build since saves with False (the workshop and reseed
#: settle the level once). Filled True, a world-completion canvas read its
#: transparent margin as a clipped sea floor and the whole import became land.
_SAVED_WORLD_FILLS = {"terrain_sea_level_auto": False}


# These choices are saved only when selected. Their absence is the original
# ring recipe, including in older configs and checkpoint identities.
OPTIONAL_RING_DEFAULTS = {"ring_edge_treatment": "natural", "ring_wall_wear": "none",
                          "ring_keel_thickness_km": 0.0, "ring_path_offsets": [],
                          "ring_field_inset_km": 0.0}


# Absent optional choices carry their original behaviour in saved configs,
# checkpoints and replay recipes, without marking old worlds for migration.
OPTIONAL_SAVED_DEFAULTS = {**OPTIONAL_RING_DEFAULTS, "real_earth": "", "region_wind": (),
                           "season_strength": 1.0, "season_hold": "year"}


def omit_unused_ring_choices(record):
    for key, default in OPTIONAL_SAVED_DEFAULTS.items():
        if record.get(key) == default:
            del record[key]
    return record


def write_world_config(world_dir: str, cfg: "PlanetConfig", *, stamp: "dict | None" = None,
                       **replacements) -> dict:
    """Write `world_config.json`: every field, stamped with this schema.

    Every path that finishes a world goes through here — a new build, a
    re-simulation after edits, a rebuild at a finer tier — so the file always
    says which schema it was written under. Re-simulation used to write the
    fields alone, and a sculpted world then reported no version at all, as if
    it predated the stamp. ``replacements`` are the values the saved copy must
    hold instead of the running ones, such as paths made local to the world.

    The file also records the build that wrote it (``made_with``: app
    version, release name and generator epoch), so a later build can say,
    before it rebuilds the world, that its generator is not the one that
    made it (world/build_stamp.py). ``stamp`` keeps another one: a local
    rebuild leaves an older generator's stamp on the ground it kept.
    """
    from .build_stamp import current_stamp
    from .manifest import atomic_write_json

    record = {item.name: getattr(cfg, item.name) for item in fields(cfg)}
    record.update(replacements)
    omit_unused_ring_choices(record)
    record[SCHEMA_VERSION_FIELD] = CONFIG_SCHEMA_VERSION
    record[BUILD_STAMP_FIELD] = current_stamp() if stamp is None else dict(stamp)
    atomic_write_json(os.path.join(world_dir, "world_config.json"), record)
    return record


def load_saved_config(saved: dict, *, base: "PlanetConfig" = None):
    """Rebuild a config from a saved snapshot, and report what changed.

    CartoVox has always tolerated an old `world_config.json` — missing fields
    simply kept their current defaults, and unknown ones were skipped. What it
    never did was *say so*. An author re-simulating a world built three
    releases ago got a different planet with no indication that eight new
    fields had been filled in behind them.

    Returns a ``(config, report)`` pair. The report is the whole point:

        saved_version      the schema version the file was written with
        current_version    the version this build understands
        filled_defaults    fields the model has now and the file did not
        unknown_fields     fields the file has and the model no longer does
        clamped            fields whose saved value is outside today's bounds
        rejected           fields whose saved value could not be used at all
        is_current         True when nothing had to be filled or dropped
    """
    base = CONFIG if base is None else base
    saved = saved if isinstance(saved, dict) else {}
    known = {f.name for f in fields(base)}

    report = {
        "saved_version": saved.get(SCHEMA_VERSION_FIELD),
        "current_version": CONFIG_SCHEMA_VERSION,
        "filled_defaults": {},
        "unknown_fields": sorted(
            key for key in saved
            if key not in known and key not in _NON_FIELD_KEYS),
        "clamped": {},
        "rejected": {},
    }

    overrides = {}
    for name in sorted(known):
        if name not in saved:
            if name in OPTIONAL_SAVED_DEFAULTS:
                overrides[name] = [] if name == "ring_path_offsets" else OPTIONAL_SAVED_DEFAULTS[name]
                continue
            if name in _SAVED_WORLD_FILLS:
                overrides[name] = _SAVED_WORLD_FILLS[name]
            report["filled_defaults"][name] = overrides.get(name, getattr(base, name))

    for key, value in saved.items():
        if key not in known:
            continue
        try:
            coerced = _coerce_config_value(key, value, getattr(base, key))
            clamped_value, was_clamped = clamp_field(key, coerced)
        except (TypeError, ValueError, OverflowError) as exc:
            report["rejected"][key] = str(exc)
            continue
        if was_clamped:
            report["clamped"][key] = {"from": value, "to": clamped_value}
        overrides[key] = value

    cfg = apply_dict_overrides(base, overrides)
    # The world's own biomes become the table of the work reading it
    # (world/custom_biomes.py), unless that work already has its world: a
    # route or job reading another world's settings never relabels its own.
    from .custom_biomes import adopt_config
    adopt_config(cfg)
    report["is_current"] = not (report["filled_defaults"]
                                or report["unknown_fields"]
                                or report["clamped"] or report["rejected"])
    return cfg, report


def describe_config_migration(report: dict) -> str:
    """One human sentence for a migration report, or "" when nothing moved.

    The sentence is a ``Text`` (world/ui_text.py), so a reader can be told
    it in their own language; its English is the sentence itself.
    """
    from .ui_text import Joined, Text
    if not report or report.get("is_current"):
        return ""
    parts = []
    filled = len(report.get("filled_defaults") or {})
    unknown = len(report.get("unknown_fields") or [])
    clamped = len(report.get("clamped") or {})
    rejected = len(report.get("rejected") or {})
    if filled:
        parts.append(Text("1 new setting filled from current defaults") if filled == 1
                     else Text("{count} new settings filled from current defaults", count=filled))
    if unknown:
        parts.append(Text("1 setting no longer used") if unknown == 1
                     else Text("{count} settings no longer used", count=unknown))
    if clamped:
        parts.append(Text("1 value outside today's range") if clamped == 1
                     else Text("{count} values outside today's range", count=clamped))
    if rejected:
        parts.append(Text("1 unusable value") if rejected == 1
                     else Text("{count} unusable values", count=rejected))
    saved_version = report.get("saved_version")
    origin = (Text("Saved with config schema v{version}", version=saved_version)
              if saved_version else Text("Saved before configs recorded a version"))
    return Text("{origin}: {changes}.", origin=origin, changes=Joined(parts, ", "))
