"""Experimental deep-time plate and continental-crust evolution.

The main :mod:`world.tectonics` model deliberately remains a fast, polished
snapshot generator.  This module is the separate, opt-in history model: it
starts with one assembled supercontinent (procedural or author supplied),
transports persistent crust on named plates, and records geological events and
climate proxies through time.

This is a finite-area raster model rather than a mantle-convection solver; the
plates are driven by a low-degree mantle (``world.geologic_mantle``).  Its
important invariant is continuity: every later cell either descends from a
specific earlier crust cell or is explicitly created at a spreading centre.
Overlaps are resolved as collision/subduction instead of silently painting a
new random plate mosaic on every frame.
"""

from __future__ import annotations

import base64
import dataclasses
import io
import json
import math
import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from PIL.PngImagePlugin import PngInfo

from .analysis import label_components
from .geologic_mantle import SLAB_PULL, MantleDriver
from .manifest import atomic_savez_compressed, atomic_write_json
from .orbit import (OrbitalState, REFERENCE_SOLAR_CONSTANT_WM2,
                    annual_insolation_by_latitude, annual_mean_stellar_flux,
                    chaotic_tilt_range_deg, fixed_stellar_insolation,
                    milankovitch_state, _seed_phase)
from .sphere import Grid, Noise3D, jump_flood_distance, normalize, smoothstep
from .windows_safe import replacing
from .ui_text import Text


OCEANIC, CONTINENTAL = 0, 1

EVENT_STABLE = 0
EVENT_SPREADING = 1
EVENT_RIFTING = 2
EVENT_SUBDUCTION = 3
EVENT_COLLISION = 4
EVENT_SUTURE = 5
EVENT_ARC = 6
EVENT_HOTSPOT = 7

EVENT_NAMES = {
    EVENT_STABLE: "stable crust",
    EVENT_SPREADING: "seafloor spreading",
    EVENT_RIFTING: "continental rifting",
    EVENT_SUBDUCTION: "subduction",
    EVENT_COLLISION: "continental collision",
    EVENT_SUTURE: "terrane suture",
    EVENT_ARC: "island-arc volcanism",
    EVENT_HOTSPOT: "hotspot volcanism",
}

#: How many episodes of its own past a piece of crust remembers
#: (``GeologicCycle._record_events``). One episode is one run of steps under
#: the same event; when a ninth begins, the oldest is forgotten. The bit
#: field ``event_mask`` keeps every kind it ever went through regardless.
EVENT_HISTORY_DEPTH = 8
#: A crust's record, carried with it as the plates move it: the episodes
#: (code, first and last Myr), every kind of event it ever had as bits, and
#: the time it spent as a flooded shelf, in all and in warm water.
#: Events that are one episode when they follow each other on the same
#: ground (``_record_events``): collision and suture, subduction and arc.
EPISODE_FAMILY = np.array([EVENT_STABLE, EVENT_SPREADING, EVENT_RIFTING,
                           EVENT_SUBDUCTION, EVENT_COLLISION, EVENT_COLLISION,
                           EVENT_SUBDUCTION, EVENT_HOTSPOT], dtype=np.uint8)
RECORD_FIELDS = ("event_codes", "event_from_myr", "event_to_myr", "event_mask",
                 "shelf_sea_myr", "warm_shelf_myr")
#: The warmest seas build limestone: carbonate platforms and reefs need a
#: tropical sea (Bahamas, the Great Barrier Reef), about 20 C and more.
CARBONATE_SEA_C = 20.0
#: The part of the record a kept era hands the finished world.
FOUNDATION_RECORD = ("event_mask", "shelf_sea_myr", "warm_shelf_myr")
#: A continent flooded this long keeps a sedimentary record worth the name:
#: fossil-bearing marine beds, and limestone where the sea was warm.
FOSSIL_SHELF_MYR = 10.0
#: The ore belts a continent's past leaves in it, read off the kinds of event
#: its crust went through (``event_mask``), with the deposits each is known
#: for. Only continental crust keeps them: ocean floor is subducted, and its
#: ores with it. A subducting margin under a continent is an Andean arc.
ORE_BELTS = (
    ("suture", (EVENT_SUTURE,), "jade and chromite along an old suture"),
    ("collision", (EVENT_COLLISION,), "gold veins of an old collision belt"),
    ("arc", (EVENT_ARC, EVENT_SUBDUCTION), "copper porphyry in the roots of an old volcanic arc"),
    ("rift", (EVENT_RIFTING,), "copper shale of an old rift basin"),
    ("plume", (EVENT_HOTSPOT,), "nickel and platinum in an old plume's lavas"),
)


def ore_belts(event_mask: np.ndarray, continental: np.ndarray) -> Dict[str, np.ndarray]:
    """Each ore belt of ``ORE_BELTS`` as a mask over the continental crust."""
    mask = np.asarray(event_mask, dtype=np.uint8)
    continental = np.asarray(continental, dtype=bool)
    belts = {}
    for key, codes, _ in ORE_BELTS:
        bits = np.uint8(sum(1 << code for code in codes))
        belts[key] = continental & ((mask & bits) != 0)
    return belts

HISTORY_FRAME_RENDER_SCALE = 5
HISTORY_FRAME_BANNER_HEIGHT = 64
HISTORY_FRAME_RENDER_VERSION = "4"
PAINTED_INITIAL_SPEED_MAX_DEG_MYR = 2.0


def cycle_phase(config: "CycleConfig", age_myr: float,
                last_rift_myr: Optional[float] = None) -> str:
    """Where an era falls in the cycle. A supercontinent that rifted during
    the run starts the cycle again, timed from its rift as the first one is
    timed from the start."""
    if age_myr <= 1e-9:
        return "assembled supercontinent"
    if last_rift_myr is not None and age_myr >= last_rift_myr:
        age_myr = max(age_myr - last_rift_myr, 1e-6)
    if age_myr <= config.breakup_end_myr:
        return "breakup"
    if age_myr < config.convergence_start_myr:
        return "dispersal"
    return "reassembly"


@dataclass(frozen=True)
class CycleConfig:
    """Controls for one deep-time experiment.

    The history grid is intentionally smaller than a final rendered world.  A
    selected era is a tectonic foundation that can later be refined by the
    existing high-resolution world pipeline.
    """

    seed: int = 60613
    # "fixed" is a star that never moves in the sky (Permanent day/night):
    # the thermal history then warms the point under the star, not the
    # equator (``_climate``). The point is in degrees north and east.
    illumination_mode: str = "rotating"
    substellar_lat_deg: float = 0.0
    substellar_lon_deg: float = 0.0
    # A moon of a giant planet (world/exomoon.py ``deep_time_terms``): the
    # host's tide heats it (W/m^2 through its surface, at most Io's) and
    # raises this many more plumes, fixed in the moon's frame round the
    # meridians under and opposite the host's longitude; the host's light
    # (as starlight would add, W/m^2) and the year's share in its shadow
    # enter the heat budget. The day is the solar day the circulation turns
    # with: a host-locked moon's is its orbit, days long, and a slow
    # rotator's Hadley cells reach toward its poles (``_climate``). The
    # defaults are a planet, and run every history as before.
    host_tidal_heating_wm2: float = 0.0
    host_tidal_plumes: int = 0
    host_sub_lon_deg: float = 0.0
    host_light_wm2: float = 0.0
    host_eclipse_share: float = 0.0
    day_length_hours: float = 24.0
    # The moon's orbit through the run (world/exomoon.py tidal_recession):
    # today's distance is the present's, ``(a/a_now)^(13/2)`` changes by the
    # rate each million years, and the orbit stays between the floor and
    # ceiling shares of today's. A rate of 0 holds the orbit, as a planet's.
    host_orbit_km: float = 0.0
    host_orbit_recession_per_myr: float = 0.0
    host_orbit_floor: float = 0.0
    host_orbit_ceiling: float = 0.0
    # Today's tidal heat before Io's cap, so a moon that drifts outward
    # cools from what its tide truly gives.
    host_tidal_heating_uncapped_wm2: float = 0.0
    # The plumes each W/m^2 of that heat raises, so their count follows the
    # drifting heat, and the two torques that turn the orbit's node today
    # (the host's bulge, the star's ring; radians per Myr), so the tilt's
    # swing turns at each distance's pace (``host_orbit_terms``).
    host_plumes_per_wm2: float = 0.0
    host_swing_bulge_per_myr: float = 0.0
    host_swing_star_per_myr: float = 0.0
    width: int = 240
    height: int = 120
    radius_km: float = 6100.0
    n_plates: int = 12
    n_terranes: int = 11
    continental_fraction: float = 0.36
    duration_myr: float = 420.0
    step_myr: float = 5.0
    snapshot_interval_myr: float = 20.0
    # How much of the run lies *after* the present. A history is a past by
    # default: the era an author keeps is the finished world's present, and
    # the frames beyond it are already its future -- but a run tuned to end
    # on the reassembled continent ends there, so by the time the default
    # foundation is chosen there may be one or two frames of future left. A
    # look-ahead extends the run past the phases the past is timed by
    # (breakup and convergence are set from the past alone) and keeps the
    # default foundation out of the extension, so an author who asked for
    # 400 million years ahead gets 400 million years of frames beyond the
    # present to scrub, and can keep any of them instead.
    lookahead_myr: float = 0.0
    plate_speed_min_deg_myr: float = 0.25
    plate_speed_max_deg_myr: float = 0.85
    breakup_end_myr: float = 150.0
    convergence_start_myr: float = 190.0
    motion_reorientation: float = 0.18
    erosion_fraction_per_10myr: float = 0.075
    crust_diffusion: float = 0.08
    # How the mosaic is laid over the assembled continent.
    #
    # A Fibonacci spiral spreads plates evenly over the sphere, so a
    # supercontinent covering a third of it sat on about four of them and could
    # therefore only ever break into about four pieces -- each one enormous.
    # Earth does the opposite: the Pacific is one plate the size of a
    # hemisphere while the continents are diced into Africa, Arabia, India,
    # Eurasia, the Americas, Australia, Antarctica and a dozen slivers between
    # them. Breakup is what makes plates, so the plates are small where the
    # breakup happened. Seeding this share of them inside the assembled mass is
    # what lets a history produce continents of different sizes instead of
    # three copies of the same one.
    continental_plate_share: float = 0.62
    # How long a stretch of continent has to keep pulling apart before the
    # crust gives and an ocean opens in the gap. Thirty-two million years was
    # a reasonable figure for the old mosaic, where a rift boundary stayed
    # continent-against-continent for a long time because there were so few of
    # them. With the continent diced finely the two sides part sooner, the
    # boundary becomes ocean-against-ocean, and every rift on the planet
    # stalled part-grown -- so the model could describe rifting and could no
    # longer describe it finishing. Earth's fastest complete this in about
    # that long: the Gulf of Aden went from rift to spreading ridge in under
    # twenty million years, the southern Red Sea in about twenty-five.
    rift_opening_myr: float = 22.0
    rift_thinning_km_per_myr: float = 0.85
    rift_breakup_thickness_km: float = 18.0
    # The share of continental blocks that answer the summons back into one
    # continent. A reassembly that collects every last fragment is tidier than
    # any that has happened: while Pangaea was closing, Cimmeria was rifting
    # off Gondwana and travelling the other way, and the North and South China
    # blocks stayed out of it entirely -- which is exactly why the Tethys had
    # islands in it. Steering every group at one point ended most runs with a
    # single landmass, and the end of the run is the era Studio offers first.
    assembly_participation: float = 0.7
    # What happens to the crust where two continents overlap after a step.
    # Until now the overlap simply shared its cells: crust twice as thick on
    # half the footprint, so colliding continents passed into each other and
    # the supercontinent at the end of a run was smaller than the pieces that
    # made it. Real shortening is taken up two ways -- crust thickens (Tibet
    # stands on crust nearly doubled) and crust escapes sideways (Indochina
    # was pushed out of India's way) -- and continental crust is too buoyant
    # to disappear. This is the share of the overlap's volume that escapes,
    # squeezed into the sea beside the collision zone as ordinary continental
    # crust; the rest thickens in place. The reach is how far, in degrees of
    # arc, the escaping crust may travel from the overlap to find a coast --
    # in degrees and not cells, because a reach that spans a strait on a
    # fine grid bridges an ocean on a coarse one. It was four degrees for
    # every collision, short of Earth's (Indochina left a front some fifteen
    # degrees from the sea it moved into); now each collision reaches as far
    # as its own front is wide (``_escape_reach_deg``), between the old four
    # degrees and Indochina's fifteen. A-10 (2026-09-27) measured fixed
    # reaches of twelve and twenty degrees: grown through the continent the
    # extra crust filled the straits of continents that were closing anyway,
    # grown through sea and land alike (as here) it did not. What finds no
    # coast within the reach thickens the overlap instead (see the collision
    # step).
    collision_escape_share: float = 0.5
    collision_escape_reach_deg: float = 15.0
    collision_escape_min_reach_deg: float = 4.0
    # How long two continents push into each other before they weld into one
    # plate. Welding was instant: the step that recorded a suture also gave
    # the two plates one angular velocity, so continents met along their
    # original outlines and stopped, like two jigsaw pieces. India has been
    # driving into Asia for about fifty million years and is not welded yet;
    # the shortening in between is what raised Tibet and pushed Indochina
    # aside. Until this clock runs out the plates keep their own motions --
    # which also lets a continent joined at one point swing about it -- and
    # the overlap is what the escape share above turns into a bulge. Once
    # welded, the block keeps turning: its motion is the balance of its
    # members' torques (``_synchronise_plate_groups``), not their average.
    collision_weld_myr: float = 12.0
    # How much of a front has to be in contact before its clock runs. Any
    # touch used to count, so two blocks of the assembled continent that
    # grazed at one cell as the breakup began welded for good fifteen
    # million years in, and the reassembly then gathered every block into
    # one rigid plate that never moved apart again. A suture is a front:
    # the Himalaya is 2,500 km long, the Alps a thousand. The first welds of
    # a run had fronts of 50-90 km, one cell; half a thousand kilometres,
    # held for the whole clock (a shorter front restarts it), is several
    # cells at any resolution Studio runs and short of every real suture.
    weld_min_contact_km: float = 500.0
    # Supercontinents do not last. Pangaea stood for roughly a hundred
    # million years before the Atlantic opened, and it opened largely along
    # the sutures that had closed the ocean before it (Wilson's cycle). Under
    # the timetable a welded group that holds at least this share of the
    # continental crust for this long rifts along the last suture that
    # joined it, and the two sides set off away from its middle as the first
    # breakup did; under the mantle driver the mantle decides when
    # (``_mantle_rifts``). Zero tenure turns rifting off under either.
    supercontinent_share: float = 0.75
    supercontinent_tenure_myr: float = 100.0
    # Ocean-floor volcanism. Without it the only land a history can ever show
    # is the continent it started with, cut into however many pieces the
    # mosaic allows: an archipelago has no way to exist, because nothing in the
    # model builds land anywhere except where land already was.
    arc_growth_m_per_myr: float = 95.0        # volcanic pile at the vents
    arc_thickening_km_per_myr: float = 0.34   # the crust the arc is building
    arc_mature_thickness_km: float = 34.0     # where arc thickening stops
    # Below this an arc is still oceanic crust with volcanoes standing on it --
    # the Marianas, Tonga, the Aleutians. Above it the arc has built crust of
    # continental thickness and behaves like a small continent, which is what
    # Japan and New Zealand are.
    arc_maturity_km: float = 30.0
    arc_segment_scale: float = 15.0           # spacing of vents along an arc
    n_hotspots: int = 8
    hotspot_radius_km: float = 270.0
    hotspot_growth_m_per_myr: float = 260.0
    hotspot_thickening_km_per_myr: float = 0.42
    hotspot_plateau_share: float = 0.3        # plumes that erupt a plateau
    # No island in an ocean stands much higher than this: Mauna Kea reaches
    # 4,200 m and Teide 3,700, and a cell here is 150 km across. Without the
    # ceiling a long-lived vent grew until volcanism balanced erosion, which
    # put 11,000 m spires in the middle of the sea.
    oceanic_summit_m: float = 3600.0
    co2_start_ppm: float = 1100.0
    co2_end_ppm: float = 420.0
    solar_constant_wm2: float = 1395.0
    star_luminosity_solar: float = 1.0
    star_mass_solar: float = 1.0
    orbital_distance_au: float = 1.0
    milankovitch_enabled: bool = True
    obliquity_mean_deg: float = 23.44
    obliquity_amplitude_deg: float = 2.4
    obliquity_period_myr: float = 0.041
    eccentricity_mean: float = 0.028
    eccentricity_short_amplitude: float = 0.018
    eccentricity_short_period_myr: float = 0.095
    eccentricity_long_amplitude: float = 0.012
    eccentricity_long_period_myr: float = 0.405
    precession_period_myr: float = 0.023
    # A tilt with no large moon to steady it wanders chaotically, as Mars's
    # (world/orbit.py chaotic_tilt_deg); off keeps the regular swing alone.
    chaotic_obliquity: bool = False
    # Feedback progression (Phase 8.4). Since Delta V2 the ice, isostasy and
    # sea-level model is the default: a cold era grows ice, the crust under it
    # sinks, the sea falls and shelves are exposed. ``legacy`` turns the
    # feedbacks off and reproduces the earlier model exactly.
    feedback_model: str = "ice_isostasy_v1"
    # Plates the author placed: ((lat, lon, heading_deg), ...), heading a
    # compass bearing the plate sets off along, or -1 to leave its motion to
    # the breakup plan. "More control in deep time (craton placement, plate
    # movement direction, starting fault lines)" -- the crust is drawn, the
    # seeds say where plates are (and so where their boundaries fall), and
    # the heading says which way each one goes (tester round 2026-09-23).
    plate_hints: tuple = ()
    # Plates the author painted (Delta V3, TF-15: "I'd like to be able to
    # draw my own plates"). The painting itself is handed to the cycle beside
    # the crust drawing, as the crust mask is; this is the file it was read
    # from, kept in the history's record so a reopened history says its
    # plates were painted, and it is what lets a painted run have as few as
    # two plates. A painted plate keeps its outline through the run (see
    # ``_painted_plates_now``), and a placed plate then only lends its
    # heading to the painted plate under it.
    plate_mask: str = ""
    # Optional starting angular speeds, keyed by original painted swatch ID
    # (not the continental-first model index). Empty preserves the existing
    # RNG and breakup plan exactly. Later steering/welding/rifting still apply.
    plate_initial_speeds: tuple = ()
    # How the plate mosaic is laid over the crust (Delta V2, v0.9.1 tester:
    # "the plates and landforms don't line up ... continental plates vs.
    # oceanic plates. They're just random blobs about the same sizes").
    # ``continent_aware_v1`` splits the drawn continent only among the plates
    # seeded on it, at varied sizes, and lets every continental plate hold
    # its continent and a margin of sea (see ``_plate_reach``). ``legacy`` is
    # the earlier even nearest-seed mosaic, bit for bit.
    plate_layout: str = "continent_aware_v1"
    # What moves the plates once the breakup plan has run (``MANTLE_MODELS``).
    # ``convection_v1`` is a low-degree mantle (``world.geologic_mantle``):
    # plates are pulled towards downwellings and their own trenches, a
    # supercontinent warms the mantle under it until an upwelling tears it
    # apart, and plumes are born, erupt a flood-basalt head and die.
    # ``scripted`` is the earlier timetable -- converge at
    # ``convergence_start_myr``, rift after ``supercontinent_tenure_myr`` --
    # with fixed plumes, bit for bit.
    mantle_model: str = "convection_v1"
    # Log-normal spread of ocean plate sizes and of the continent's split
    # between its plates; 0 makes them even.
    plate_size_spread: float = 0.9
    continental_size_spread: float = 1.0
    # How much further an ocean plate reaches than a continental one before
    # the spread and the continental lift.
    ocean_plate_reach_deg: float = 7.0
    # Sea a continental plate carries beyond its coast at the start.
    continental_margin_deg: float = 4.0
    ice_threshold_c: float = -6.0
    ice_thickness_per_degree_m: float = 160.0
    ice_max_thickness_m: float = 3400.0
    albedo_cooling_c: float = 5.0
    albedo_global_cooling_c: float = 10.0

    def validate(self) -> "CycleConfig":
        if self.illumination_mode not in ("rotating", "fixed"):
            raise ValueError("illumination_mode must be rotating or fixed")
        if not (-90.0 <= self.substellar_lat_deg <= 90.0
                and -180.0 <= self.substellar_lon_deg <= 180.0):
            raise ValueError("the point under the star must be a latitude and longitude in degrees")
        if self.width < 24 or self.height < 12:
            raise ValueError("history grid must be at least 24 by 12")
        if self.width != self.height * 2:
            raise ValueError("history width must equal twice its height")
        # Two painted plates make a planet with one boundary, which is a
        # thing an author may want to watch; the model seeds three at least.
        plate_floor = 2 if self.plate_mask else 3
        if not plate_floor <= self.n_plates <= 80:
            raise ValueError(f"n_plates must be between {plate_floor} and 80")
        if not 1 <= self.n_terranes <= 200:
            raise ValueError("n_terranes must be between 1 and 200")
        if not 0.08 <= self.continental_fraction <= 0.65:
            raise ValueError("continental_fraction must be between 0.08 and 0.65")
        if not 0.0 <= self.continental_plate_share <= 0.95:
            raise ValueError("continental_plate_share must be between 0 and 0.95")
        if self.n_hotspots < 0:
            raise ValueError("n_hotspots cannot be negative")
        if not 0 <= self.host_tidal_plumes <= 30:
            raise ValueError("a host's tide raises between 0 and 30 plumes")
        if not (0.0 <= self.host_tidal_heating_wm2 <= 2.5
                and self.host_light_wm2 >= 0.0 and 0.0 <= self.host_eclipse_share < 1.0):
            raise ValueError("a host's tidal heat, light and eclipses are out of range")
        if not -180.0 <= self.host_sub_lon_deg <= 180.0:
            raise ValueError("the longitude under the host is in degrees")
        if self.host_orbit_recession_per_myr and not (
                self.host_orbit_km > 0.0 and 0.0 < self.host_orbit_floor <= 1.0
                <= self.host_orbit_ceiling
                and self.host_tidal_heating_uncapped_wm2 >= 0.0):
            raise ValueError("a moon's drifting orbit needs today's distance and its bounds")
        if min(self.host_plumes_per_wm2, self.host_swing_bulge_per_myr,
               self.host_swing_star_per_myr) < 0.0:
            raise ValueError("a moon's plume yield and node torques cannot be negative")
        if not 1.0 <= self.day_length_hours <= 2000.0:
            raise ValueError("day_length_hours must be between 1 and 2,000")
        if not 0.0 <= self.collision_escape_share <= 1.0:
            raise ValueError("collision_escape_share must be between 0 and 1")
        if self.collision_escape_reach_deg < 0:
            raise ValueError("collision_escape_reach_deg cannot be negative")
        if self.collision_escape_min_reach_deg < 0:
            raise ValueError("collision_escape_min_reach_deg cannot be negative")
        if self.collision_weld_myr < 0:
            raise ValueError("collision_weld_myr cannot be negative")
        if self.weld_min_contact_km < 0:
            raise ValueError("weld_min_contact_km cannot be negative")
        if not 0.0 < self.supercontinent_share <= 1.0:
            raise ValueError("supercontinent_share must be above 0 and at most 1")
        if self.supercontinent_tenure_myr < 0:
            raise ValueError("supercontinent_tenure_myr cannot be negative")
        if self.arc_maturity_km <= 7.0:
            raise ValueError("an arc must mature above ordinary ocean crust")
        if self.rift_opening_myr <= 0:
            raise ValueError("rift_opening_myr must be positive")
        if self.step_myr <= 0 or self.duration_myr <= 0:
            raise ValueError("duration and step must be positive")
        if not 0.0 <= self.lookahead_myr < self.duration_myr:
            raise ValueError(
                "lookahead_myr must be non-negative and shorter than the run")
        if self.snapshot_interval_myr < self.step_myr:
            raise ValueError("snapshot interval cannot be shorter than one step")
        if self.convergence_start_myr <= self.breakup_end_myr:
            raise ValueError("convergence must begin after the breakup phase")
        if min(self.obliquity_period_myr, self.eccentricity_short_period_myr,
               self.eccentricity_long_period_myr,
               self.precession_period_myr) <= 0.0:
            raise ValueError("Milankovitch periods must be positive")
        if self.feedback_model not in FEEDBACK_MODELS:
            choices = ", ".join(FEEDBACK_MODELS)
            raise ValueError(f"feedback_model must be one of: {choices}")
        if self.plate_layout not in PLATE_LAYOUTS:
            choices = ", ".join(PLATE_LAYOUTS)
            raise ValueError(f"plate_layout must be one of: {choices}")
        if self.mantle_model not in MANTLE_MODELS:
            choices = ", ".join(MANTLE_MODELS)
            raise ValueError(f"mantle_model must be one of: {choices}")
        if not 0.0 <= self.plate_size_spread <= 1.5:
            raise ValueError("plate_size_spread must be between 0 and 1.5")
        if not 0.0 <= self.continental_size_spread <= 1.5:
            raise ValueError("continental_size_spread must be between 0 and 1.5")
        if not 0.0 <= self.ocean_plate_reach_deg <= 30.0:
            raise ValueError("ocean_plate_reach_deg must be between 0 and 30")
        if not 0.0 <= self.continental_margin_deg <= 20.0:
            raise ValueError("continental_margin_deg must be between 0 and 20")
        # Under a painting a placed plate is only a heading, so any number
        # of them may stand on the same painted plate.
        if len(self.plate_hints) > self.n_plates and not self.plate_mask:
            raise ValueError("more plates were placed than the run has plates")
        for hint in self.plate_hints:
            if len(hint) != 3:
                raise ValueError("a placed plate needs a latitude, longitude and heading")
            lat, lon, heading = (float(value) for value in hint)
            if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
                raise ValueError("a placed plate is not on the planet")
            if not (heading == -1.0 or 0.0 <= heading < 360.0):
                raise ValueError("a plate heading is a bearing from 0 to 360")
        if (not isinstance(self.plate_initial_speeds, (tuple, list))
                or len(self.plate_initial_speeds) > 80):
            raise ValueError("starting plate speeds must be a list of at most 80 plates")
        if self.plate_initial_speeds and not self.plate_mask:
            raise ValueError("starting plate speeds need painted plates")
        seen = set()
        for row in self.plate_initial_speeds:
            if not isinstance(row, (tuple, list)) or len(row) != 2:
                raise ValueError("a starting plate speed needs a painted plate number and speed")
            number, speed = row
            if (isinstance(number, (bool, np.bool_))
                    or not isinstance(number, (int, np.integer))
                    or not 1 <= number <= 255):
                raise ValueError("a starting speed's painted plate number must be an integer from 1 to 255")
            if number in seen:
                raise ValueError(f"Plate {number} has more than one starting speed")
            seen.add(number)
            if (isinstance(speed, (bool, np.bool_))
                    or not isinstance(speed, (int, float, np.integer, np.floating))
                    or not np.isfinite(speed)
                    or not 0.0 <= speed <= PAINTED_INITIAL_SPEED_MAX_DEG_MYR):
                raise ValueError(Text("Use a starting angular speed from 0 to 2 degrees per million years, or leave it blank."))
        if self.ice_thickness_per_degree_m < 0 or self.ice_max_thickness_m < 0:
            raise ValueError("ice thickness controls must be non-negative")
        return self



PLATE_LAYOUTS = {
    "legacy": "Even plates laid over crust and sea alike",
    "continent_aware_v1": "Plates of varied size that carry whole continents",
}

MANTLE_MODELS = {
    "scripted": "A timetable: break up, then converge on the far side",
    "convection_v1": "A low-degree mantle: slabs pull, supercontinents insulate, plumes come and go",
}
#: How long the breakup plan holds before the mantle steers, in Myr. The plan
#: is the mantle's own first act -- the warmed mantle under the assembled
#: continent pushing it apart -- laid out as a rift network so neighbouring
#: blocks part instead of shearing; the driver takes over once it has opened.
MANTLE_HANDOVER_MYR = 40.0
#: A welded block rifts when the mantle would pull its last suture open at
#: least this fast, in degrees per Myr (0.15 is about 1.6 cm a year) ...
MANTLE_RIFT_OPENING_DEG_MYR = 0.15
#: ... and only once the weld has held this long: a suture just made is still
#: being driven together, and a weld that broke at once would be a bounce.
MANTLE_RIFT_HOLD_MYR = 40.0
#: Driven speed against the plate's own speed, at most and at least: the
#: mantle sets which plates are fast and which slow, within the tempo.
MANTLE_SPEED_RANGE = (0.3, 1.8)
#: How long a plume lives, in Myr: Earth's hotspot tracks run from a few tens
#: of millions of years to Tristan's and Kerguelen's 130 or so.
PLUME_LIFE_MYR = (70.0, 190.0)
#: A plume head is several times wider than its tail (Campbell and Griffiths
#: 1990): flood basalt across hundreds of kilometres, not one volcano.
PLUME_HEAD_SCALE = 2.8
#: Track points are kept every this many Myr, as far back as the second.
HOTSPOT_TRACK_STEP_MYR = 10.0
HOTSPOT_TRACK_SPAN_MYR = 120.0

FEEDBACK_SCHEMA_VERSION = 2
FEEDBACK_STEPS = (
    "glacial_loading", "isostatic_rebound", "ice_sea_level",
    "coastline_shelf_response", "albedo_feedback", "glacial_epochs",
)
FEEDBACK_MODELS = {
    "legacy": {
        "label": "No ice feedbacks (off)",
        "steps": (),
    },
    "ice_isostasy_v1": {
        "label": "Ice, isostasy, and sea level (v1)",
        "steps": FEEDBACK_STEPS,
    },
}
ICE_DENSITY = 917.0
WATER_DENSITY = 1027.0
MANTLE_DENSITY = 3300.0
ISOSTATIC_RESPONSE_MYR = 0.01
#: Each step's ocean plates are turned toward their shares in this many
#: rounds, from the last step's reaches, read on every third cell; each round
#: moves a reach by this share of its cap-radius error (``_held_mosaic``).
OCEAN_SHARE_ROUNDS = 3
OCEAN_SHARE_STRIDE = 3
OCEAN_SHARE_GAIN = 0.6

# Glacial epochs (``glacial_epochs``): whether an era is an icehouse or a
# greenhouse, read from the history itself. Earth's ice ages came when a
# continent stood over a pole or land closed round a polar sea, and carbon
# dioxide fell below a threshold the geography sets (Crowell 1999; DeConto
# and Pollard 2003 put Antarctica's near 2.8 times pre-industrial, a little
# higher once the Drake and Tasman gateways had opened round it; the northern
# ice sheets of the last 3 Myr needed far less). The evidence is in
# docs/scientific-evidence/synced-ice-ages-2026-10-15.
GLACIAL_CAP_DEG = 60.0             # a polar cap: the land an ice sheet takes
GLACIAL_INNER_CAP_DEG = 75.0       # the pole itself: continent or sea
GLACIAL_RING_DEG = (55.0, 75.0)    # the land round a polar sea
GLACIAL_SEAWAY_DEG = (40.0, 65.0)  # where a circumpolar seaway may run
GLACIAL_CAP_LAND_MIN = 0.30
GLACIAL_INNER_LAND_MIN = 0.30
GLACIAL_RING_LAND_MIN = 0.50
#: A seaway is open past a scatter of islands: at most this share of land
#: on one latitude circle (an arc or a plume island does not dam a current).
GLACIAL_SEAWAY_LAND_MAX = 0.03
#: The carbon dioxide below which each geography glaciates, in ppm.
GLACIAL_THRESHOLDS_PPM = {
    "isolated polar continent": 780.0,
    "polar continent": 700.0,
    "polar sea ringed by land": 470.0,
}
#: How much warmer than bare ground built sheets survive at full strength,
#: as the finished world's own Ice age lever (``ice_sheet_hold_c``) does.
ICEHOUSE_HOLD_C = 4.0
#: A greenhouse era's poles: a flatter equator-to-pole gradient, so its ice
#: keeps to the highest polar ground (the Cretaceous had polar forests).
GREENHOUSE_POLAR_WARMTH_C = 7.0
#: Volcanic degassing and silicate weathering are each measured against the
#: run's own recent mean (an exponential memory this long), so the cell
#: counts of any grid compare and the run's carbon path stays its trend.
DEGASSING_MEMORY_MYR = 100.0
#: How far degassing follows the history's volcanism: its rate against the
#: recent mean, to this power. The count of new crust and vents swings
#: further than Earth's degassing: a fifth to 2.4 times its mean, where
#: Earth's is put at about half either way at most over the Phanerozoic.
#: At 0.3, 95% of steps degas within -28% and +11% of the mean,
#: and the balance stays inside ``CARBON_FACTOR_RANGE`` in all but 2 of 336
#: steps over four histories (it hit it in 57)
#: (docs/scientific-evidence/erosion-incision-2026-10-17).
DEGASSING_AMPLITUDE = 0.3
#: Warming per doubling of carbon dioxide in the history's climate, and the
#: rain's response to warmth (``GeologicCycle._climate``).
DEEP_TIME_SENSITIVITY_C = 3.0
DEEP_TIME_RAIN_PER_C = 0.012
#: A slowly turning world's circulation (``GeologicCycle._climate``), from
#: the finished climate's own reach (world/climate.py): nothing below a
#: 48-hour day, all of it from 480. Its Hadley cells reach toward the poles
#: (Held & Hou 1980, J. Atmos. Sci. 37:515), so they carry more heat out of
#: the tropics and the equator-to-pole contrast falls (Kaspi & Showman 2015,
#: ApJ 804:60, about halving from Earth's rotation to a tenth of it); the
#: subtropical dry belt follows the cells' edge poleward, and the storm
#: tracks weaken as the subpolar trough does in the finished climate.
SLOW_DAY_HOURS = (48.0, 480.0)
SLOW_CONTRAST_CUT = 0.45
SLOW_DRY_BELT_SHIFT_DEG = 15.0
SLOW_STORM_CUT = 0.5
#: A moon's tidal heat as the starlight that would warm it as much
#: (world/exomoon.py ``HostLight.mean_flux``): absorbed sunlight is
#: S (1 - A) / 4 with an Earth-like Bond albedo.
TIDAL_HEAT_ALBEDO = 0.3
#: The most tidal heat the climate takes: Io's (world/exomoon.py
#: ``IO_HEAT_FLOW_WM2``).
HOST_HEAT_CAP_WM2 = 2.5


def host_orbit_terms(config: "CycleConfig", time_myr: float) -> Dict[str, float]:
    """A moon's orbit at ``time_myr`` and what its host gives it there.

    The tide the moon raises on its host moves the orbit (world/exomoon.py
    ``tidal_recession``): ``(a/a_now)^(13/2)`` changes at a constant rate,
    and today's orbit is the run's present, the end of its past. The terms
    then follow the distance: the tide's heat as ``a^-7.5`` (``n e^2 / a^6``
    at a held eccentricity), the host's light as ``a^-2``, the share of the
    orbit in its shadow as ``a^-1`` (the shadow's reach, ``R/a``, is small),
    and the host-locked day as the orbit's period, ``a^1.5`` (the host's
    year changes the synodic day by a fraction of a percent, left out). The
    tide's plumes follow its heat (``tidal_plume_count_for``: in proportion,
    whole plumes, at most the cap), and the tilt's swing turns as the node's
    two torques give at the distance: the host's bulge as ``a^-3.5``
    (``n (R/a)^2``) and the star as ``a^1.5`` (``1/n``). At the present
    every term is exactly the configured one.
    """
    cfg = config
    terms = {"share": 1.0, "eclipse": float(cfg.host_eclipse_share),
             "light": float(cfg.host_light_wm2), "heat": float(cfg.host_tidal_heating_wm2),
             "day_hours": float(cfg.day_length_hours), "plumes": int(cfg.host_tidal_plumes),
             "swing_years": float(cfg.obliquity_period_myr) * 1.0e6}
    rate = float(cfg.host_orbit_recession_per_myr)
    present = float(cfg.duration_myr - cfg.lookahead_myr)
    if not rate or abs(float(time_myr) - present) < 1e-9:
        return terms
    share = _host_orbit_share(cfg, time_myr)
    terms.update(
        share=share,
        eclipse=min(0.999, terms["eclipse"] / share),
        light=terms["light"] / share ** 2,
        heat=min(HOST_HEAT_CAP_WM2, float(cfg.host_tidal_heating_uncapped_wm2) * share ** -7.5),
        day_hours=float(np.clip(terms["day_hours"] * share ** 1.5, 1.0, 2000.0)))
    if cfg.host_plumes_per_wm2 > 0.0:
        from .exomoon import TIDAL_PLUME_CAP
        raised = (float(cfg.host_plumes_per_wm2)
                  * float(cfg.host_tidal_heating_uncapped_wm2) * share ** -7.5)
        terms["plumes"] = int(min(TIDAL_PLUME_CAP, math.floor(raised + 1e-9)))
    turn = _swing_rate(cfg, share)
    if turn > 0.0:
        terms["swing_years"] = 2.0 * math.pi / turn * 1.0e6
    return terms


def _host_orbit_share(cfg: "CycleConfig", time_myr: float) -> float:
    """The moon's orbit at ``time_myr`` as a share of today's, held between
    its floor and ceiling (``host_orbit_terms``)."""
    present = float(cfg.duration_myr - cfg.lookahead_myr)
    grown = 1.0 + float(cfg.host_orbit_recession_per_myr) * (float(time_myr) - present)
    floor = float(cfg.host_orbit_floor)
    return floor if grown <= floor ** 6.5 else min(float(cfg.host_orbit_ceiling),
                                                   grown ** (2.0 / 13.0))


def _swing_rate(cfg: "CycleConfig", share: float) -> float:
    """How fast the node, and so the tilt's swing, turns with the orbit at
    ``share`` of today's: radians per Myr, 0 when the torques are unknown."""
    return (float(cfg.host_swing_bulge_per_myr) * share ** -3.5
            + float(cfg.host_swing_star_per_myr) * share ** 1.5)


def host_swing_phase(config: "CycleConfig", time_myr: float) -> Optional[float]:
    """Where the tilt's swing stands at ``time_myr``, radians, as the node
    has turned through the drifting orbit; None when the orbit is held, and
    the swing turns at its configured period (world/orbit.py
    ``milankovitch_state``).

    At the present it is that period's own phase; elsewhere it adds the
    node's turn since, integrated in closed form: with ``g = 1 + rate t``
    the orbit's share is ``g^(2/13)``, so the bulge's ``a^-3.5`` is
    ``g^(-7/13)`` and the star's ``a^1.5`` is ``g^(3/13)``, each a power of
    ``g``; where the orbit rests at its floor or ceiling the rate is
    constant.
    """
    cfg = config
    rate = float(cfg.host_orbit_recession_per_myr)
    if not rate or not (cfg.host_swing_bulge_per_myr or cfg.host_swing_star_per_myr):
        return None
    present = float(cfg.duration_myr - cfg.lookahead_myr)
    start = 2.0 * math.pi * present / float(cfg.obliquity_period_myr)
    time_myr = float(time_myr)
    if abs(time_myr - present) < 1e-9:
        return start
    low, high = float(cfg.host_orbit_floor) ** 6.5, float(cfg.host_orbit_ceiling) ** 6.5
    bulge, star = float(cfg.host_swing_bulge_per_myr), float(cfg.host_swing_star_per_myr)

    def antiderivative(at: float) -> float:
        g = 1.0 + rate * (at - present)
        return (bulge * g ** (6.0 / 13.0) * 13.0 / 6.0
                + star * g ** (16.0 / 13.0) * 13.0 / 16.0) / rate

    first, last = min(present, time_myr), max(present, time_myr)
    edges = [present + (low - 1.0) / rate, present + (high - 1.0) / rate]
    points = sorted({first, last, *(edge for edge in edges if first < edge < last)})
    turned = 0.0
    for left, right in zip(points, points[1:]):
        g = 1.0 + rate * (0.5 * (left + right) - present)
        if low < g < high:
            turned += antiderivative(right) - antiderivative(left)
        else:
            turned += _swing_rate(cfg, _host_orbit_share(cfg, 0.5 * (left + right))) * (right - left)
    return start + (turned if time_myr > present else -turned)
#: Silicate weathering, the carbon cycle's long-term thermostat (Walker, Hays
#: and Kasting 1981; the weathering terms of Berner's GEOCARB III, Berner and
#: Kothavala 2001). On each land cell it rises with temperature as
#: exp(0.09 dT) (Brady 1991), with runoff to the 0.65 power, and on ground
#: that keeps fresh rock at the surface: mountains, where erosion strips the
#: weathered skin (Raymo and Ruddiman 1992), and young volcanic rock, since
#: basalt weathers five to ten times as fast as granite (Dessert et al. 2003).
WEATHERING_ACTIVATION_PER_C = 0.09
WEATHERING_RUNOFF_EXPONENT = 0.65
WEATHERING_REFERENCE_C = 15.0
WEATHERING_REFERENCE_MM = 1000.0
#: Mountains weather up to this many times more besides, from the first height
#: to the second.
WEATHERING_RELIEF_GAIN = 2.0
WEATHERING_RELIEF_M = (500.0, 3000.0)
#: Fresh arc, plume and rift rock weathers this many times more besides,
#: fading with this e-folding age.
WEATHERING_FRESH_GAIN = 4.0
WEATHERING_FRESH_MYR = 20.0
#: Land plants take up more carbon dioxide as it rises: GEOCARB's
#: (2R / (1 + R))^0.4, whose slope at today's level is 0.2.
WEATHERING_FERTILISATION = 0.2
#: How weathering answers carbon dioxide, d ln W / d ln CO2: warming, the rain
#: it brings, and the plants. Weathering keeps pace with degassing, so carbon
#: dioxide settles where (degassing / weatherability) ** (1 / this).
WEATHERING_CO2_RESPONSE = (
    DEEP_TIME_SENSITIVITY_C
    * (WEATHERING_ACTIVATION_PER_C + WEATHERING_RUNOFF_EXPONENT * DEEP_TIME_RAIN_PER_C)
    / math.log(2.0) + WEATHERING_FERTILISATION)
#: How far the balance may take carbon dioxide from the run's path.
CARBON_FACTOR_RANGE = (0.5, 2.0)
#: Fresh rock: the events that leave it at the surface.
WEATHERING_FRESH_EVENTS = (EVENT_ARC, EVENT_HOTSPOT, EVENT_RIFTING)


def feedback_description(config: "CycleConfig") -> Dict[str, object]:
    """The versioned, author-facing statement of what a run fed back."""
    model = FEEDBACK_MODELS[config.feedback_model]
    return {
        "schema_version": FEEDBACK_SCHEMA_VERSION,
        "model": config.feedback_model,
        "label": model["label"],
        "steps": {step: step in model["steps"] for step in FEEDBACK_STEPS},
        "time_resolution_myr": float(config.step_myr),
        "assumptions": [
            "One explicit feedback iteration per time step; ice sheets and "
            "isostasy are treated as in equilibrium with the step's climate "
            "because both respond in tens of thousands of years, far below "
            "the step resolution.",
            "Ice thickness grows linearly with annual-mean cold below the ice "
            "threshold and is capped; it is a proxy, not an ice-sheet model.",
            "Isostatic depression is the Airy ratio of ice to mantle density; "
            "no flexural rigidity or mantle viscosity is modelled.",
            "Sea level falls by the ice volume spread over the ocean area; no "
            "thermal expansion, no geoid change.",
            "Coastline and shelf response is the exposure of crust between the "
            "lowered sea level and the datum; no shelf sedimentation.",
            "Albedo feedback is a linear cooling where ice sits plus a global "
            "term scaled by ice area; no radiative transfer.",
            "Glacial epochs: an era is an icehouse when carbon dioxide (the "
            "run's path, moved to where silicate weathering keeps pace with "
            "volcanic degassing, damped toward Earth's range) is below the threshold "
            "its polar geography sets; built ice sheets then hold against "
            "warmer ground, and a greenhouse era's poles are warmer. The "
            "orbit sampled at each step sets glacial or interglacial.",
            "This is not thermochemical mantle physics or celestial mechanics.",
        ],
    }


def kept_era_severity(manifest: Dict[str, object]) -> float:
    """How deep in an ice age a kept era stood: 0 for a greenhouse era.

    The same ``severity`` that set the era's own sheets; the world built
    from the era takes the Ice age planet's climate in this proportion
    (``world.presets.glacial_climate``), so its ice follows its history's.
    """
    epoch = (manifest.get("metrics") or {}).get("glacial_epoch") or {}
    if epoch.get("state") != "icehouse":
        return 0.0
    return float(np.clip(float(epoch.get("severity") or 0.0), 0.0, 1.0))


TECTONIC_TEMPO_PROFILES = {
    "gentle": {
        "plate_speed_min_deg_myr": 0.16,
        "plate_speed_max_deg_myr": 0.58,
        "motion_reorientation": 0.12,
    },
    "measured": {
        "plate_speed_min_deg_myr": 0.25,
        "plate_speed_max_deg_myr": 0.85,
        "motion_reorientation": 0.18,
    },
    "restless": {
        "plate_speed_min_deg_myr": 0.38,
        "plate_speed_max_deg_myr": 1.18,
        "motion_reorientation": 0.26,
    },
}


def with_tectonic_tempo(config: CycleConfig, tempo: str) -> CycleConfig:
    """Apply one bounded, author-facing plate-motion character."""
    key = str(tempo or "measured").strip().lower()
    if key not in TECTONIC_TEMPO_PROFILES:
        choices = ", ".join(TECTONIC_TEMPO_PROFILES)
        raise ValueError(f"tectonic tempo must be one of: {choices}")
    return dataclasses.replace(config, **TECTONIC_TEMPO_PROFILES[key])


@dataclass
class GeologicState:
    """All persistent state at one geological instant."""

    time_myr: float
    plate_id: np.ndarray
    crust_kind: np.ndarray
    terrane_id: np.ndarray
    crust_age_myr: np.ndarray
    crust_thickness_km: np.ndarray
    rift_progress: np.ndarray
    elevation_m: np.ndarray
    last_event: np.ndarray
    last_event_myr: np.ndarray
    temperature_c: np.ndarray
    precipitation_mm: np.ndarray
    ice_thickness_m: Optional[np.ndarray] = None
    isostatic_depression_m: Optional[np.ndarray] = None
    sea_level_m: float = 0.0
    # The crust's carried record (``RECORD_FIELDS``); None until a cycle
    # starts one (``GeologicCycle._initial_state``).
    event_codes: Optional[np.ndarray] = None
    event_from_myr: Optional[np.ndarray] = None
    event_to_myr: Optional[np.ndarray] = None
    event_mask: Optional[np.ndarray] = None
    shelf_sea_myr: Optional[np.ndarray] = None
    warm_shelf_myr: Optional[np.ndarray] = None

    def record(self) -> Dict[str, np.ndarray]:
        """The carried record as arrays, empty where none was kept."""
        shape = self.plate_id.shape
        empty = empty_record(shape)
        return {name: (empty[name] if getattr(self, name) is None
                       else getattr(self, name)) for name in RECORD_FIELDS}

    def copy(self) -> "GeologicState":
        return GeologicState(
            **{name: (None if getattr(self, name) is None
                      else getattr(self, name).copy()) for name in RECORD_FIELDS},
            time_myr=float(self.time_myr),
            plate_id=self.plate_id.copy(),
            crust_kind=self.crust_kind.copy(),
            terrane_id=self.terrane_id.copy(),
            crust_age_myr=self.crust_age_myr.copy(),
            crust_thickness_km=self.crust_thickness_km.copy(),
            rift_progress=self.rift_progress.copy(),
            elevation_m=self.elevation_m.copy(),
            last_event=self.last_event.copy(),
            last_event_myr=self.last_event_myr.copy(),
            temperature_c=self.temperature_c.copy(),
            precipitation_mm=self.precipitation_mm.copy(),
            ice_thickness_m=(None if self.ice_thickness_m is None
                             else self.ice_thickness_m.copy()),
            isostatic_depression_m=(
                None if self.isostatic_depression_m is None
                else self.isostatic_depression_m.copy()),
            sea_level_m=float(self.sea_level_m),
        )

    @property
    def relative_elevation_m(self) -> np.ndarray:
        """Elevation against the era's sea level (identical when it is zero)."""
        if not self.sea_level_m:
            return self.elevation_m
        return self.elevation_m - np.float32(self.sea_level_m)


@dataclass
class GeologicSnapshot:
    age_myr: float
    state: GeologicState
    metrics: Dict[str, object]
    events: Dict[str, int]
    plate_seed_xyz: np.ndarray
    plate_euler_xyz: np.ndarray
    plate_speed_deg_myr: np.ndarray
    plate_group_id: np.ndarray
    # The age of the latest supercontinent rift at or before this era, if
    # the run has had one: the cycle's phase is timed from it.
    last_rift_myr: Optional[float] = None
    painted_plate_motion: Optional[Dict[str, object]] = None
    # Where the era stands in its cycle, when the run read it off the crust
    # (the mantle driver has no timetable to read it from).
    phase: Optional[str] = None


@dataclass
class GeologicHistory:
    config: CycleConfig
    snapshots: List[GeologicSnapshot] = field(default_factory=list)
    event_ledger: List[Dict[str, object]] = field(default_factory=list)

    def nearest_snapshot(self, age_myr: float) -> GeologicSnapshot:
        if not self.snapshots:
            raise ValueError("history contains no snapshots")
        return min(self.snapshots, key=lambda snap: abs(snap.age_myr - age_myr))


def _land_mask(state: GeologicState) -> np.ndarray:
    """Dry land, and the ice sheets standing on ground their weight sank."""
    land = state.relative_elevation_m > 0.0
    if state.ice_thickness_m is not None:
        land = land | (state.ice_thickness_m > 0.0)
    return land


def _unloaded_elevation(state: GeologicState) -> np.ndarray:
    """The era's ground against its own sea, with no ice weighing on it.

    What a kept era hands the finished world: that world grows its own ice
    from its own climate and has no isostasy, so a hollow pressed in by the
    history's sheets would only drown its polar land.
    """
    elevation = state.relative_elevation_m
    if state.isostatic_depression_m is not None:
        elevation = elevation + state.isostatic_depression_m
    return np.asarray(elevation, dtype=np.float32)


def empty_record(shape) -> Dict[str, np.ndarray]:
    """A crust record with nothing in it yet, for a grid of ``shape``."""
    height, width = shape
    stack = (height, width, EVENT_HISTORY_DEPTH)
    return {
        "event_codes": np.zeros(stack, dtype=np.uint8),
        "event_from_myr": np.zeros(stack, dtype=np.float32),
        "event_to_myr": np.zeros(stack, dtype=np.float32),
        "event_mask": np.zeros((height, width), dtype=np.uint8),
        "shelf_sea_myr": np.zeros((height, width), dtype=np.float32),
        "warm_shelf_myr": np.zeros((height, width), dtype=np.float32),
    }


def _cells(array: np.ndarray) -> np.ndarray:
    """A record array as one row per cell (a view)."""
    return array.reshape(array.shape[0] * array.shape[1], *array.shape[2:])


def _carry_record(record: Dict[str, np.ndarray], cells: np.ndarray,
                  origin: Dict[str, np.ndarray], sources: np.ndarray) -> None:
    """Give the flat ``cells`` of ``record`` the record ``origin`` held at
    ``sources``: the crust there came from there."""
    if not len(cells):
        return
    for name in RECORD_FIELDS:
        _cells(record[name])[cells] = _cells(origin[name])[sources]


def _clear_record(record: Dict[str, np.ndarray], mask: np.ndarray) -> None:
    """New crust remembers nothing."""
    for name in RECORD_FIELDS:
        record[name][mask] = 0


def _record_events(record: Dict[str, np.ndarray], mask: np.ndarray,
                   event: np.ndarray, time_myr: float, gap_myr: float) -> None:
    """Add this step's event to the record of every cell in ``mask``.

    A cell whose newest episode is the same event, ended no more than
    ``gap_myr`` ago, extends that episode; otherwise a new one begins, and a
    full record forgets its oldest. The flicker of a boundary sweeping to and
    fro across a margin is one episode, not eight. A collision and the
    suture it closes are one orogeny, and a sinking plate and the arc it
    feeds one margin (``EPISODE_FAMILY``): the episode keeps the later code
    of the pair, the suture or the arc, which says more.
    """
    cells = np.flatnonzero(mask.reshape(-1))
    if not len(cells):
        return
    codes = _cells(record["event_codes"])
    starts = _cells(record["event_from_myr"])
    ends = _cells(record["event_to_myr"])
    new = event.reshape(-1)[cells].astype(np.uint8)
    filled = np.count_nonzero(codes[cells], axis=1)
    top = np.maximum(filled - 1, 0)
    newest = codes[cells, top]
    extend = ((filled > 0) & (EPISODE_FAMILY[newest] == EPISODE_FAMILY[new])
              & (time_myr - ends[cells, top] <= gap_myr + 1e-6))
    ends[cells[extend], top[extend]] = time_myr
    codes[cells[extend], top[extend]] = np.maximum(newest[extend], new[extend])
    begin, slot = cells[~extend], filled[~extend]
    full = slot >= EVENT_HISTORY_DEPTH
    if full.any():
        rows = begin[full]
        for array in (codes, starts, ends):
            array[rows, :-1] = array[rows, 1:]
        slot = np.where(full, EVENT_HISTORY_DEPTH - 1, slot)
    codes[begin, slot] = new[~extend]
    starts[begin, slot] = time_myr
    ends[begin, slot] = time_myr
    mask_cells = _cells(record["event_mask"])
    mask_cells[cells] |= (np.uint8(1) << new).astype(np.uint8)


def _weighted_threshold(values: np.ndarray, weights: np.ndarray,
                        fraction: float) -> float:
    flat = values.reshape(-1)
    area = weights.reshape(-1)
    order = np.argsort(flat)[::-1]
    cumulative = np.cumsum(area[order])
    target = float(np.clip(fraction, 0.0, 1.0)) * float(area.sum())
    index = min(int(np.searchsorted(cumulative, target)), len(order) - 1)
    return float(flat[order[index]])


def _unit(vector: np.ndarray) -> np.ndarray:
    return vector / max(float(np.linalg.norm(vector)), 1e-12)


def _rodrigues(points: np.ndarray, axes: np.ndarray,
               angles_rad: np.ndarray) -> np.ndarray:
    """Rotate one or many unit vectors around corresponding unit axes."""
    cosine = np.cos(angles_rad)[..., None]
    sine = np.sin(angles_rad)[..., None]
    dot = np.sum(points * axes, axis=-1, keepdims=True)
    return points * cosine + np.cross(axes, points) * sine + axes * dot * (1.0 - cosine)


def _rotation_matrices(axes: np.ndarray, angles_rad: np.ndarray) -> np.ndarray:
    """The same rotations as matrices, one (3, 3) per axis, for composing."""
    axes = np.asarray(axes, dtype=np.float64)
    cosine = np.cos(angles_rad)[:, None, None]
    sine = np.sin(angles_rad)[:, None, None]
    x, y, z = axes[:, 0], axes[:, 1], axes[:, 2]
    zero = np.zeros_like(x)
    cross = np.stack([
        np.stack([zero, -z, y], axis=-1),
        np.stack([z, zero, -x], axis=-1),
        np.stack([-y, x, zero], axis=-1)], axis=-2)
    outer = axes[:, :, None] * axes[:, None, :]
    return np.eye(3)[None] * cosine + cross * sine + outer * (1.0 - cosine)


#: How far a point is displaced before it is asked which plate it belongs to,
#: as a fraction of the planet's radius. The same number the finished-world
#: tectonics uses (`plate_boundary_warp`), for the same reason.
PLATE_BOUNDARY_WARP = 0.30

#: Seed offset for that displacement, so the warp is reproducible from a saved
#: foundation's seed alone and the promoted world's boundaries land exactly
#: where the history put them.
WARP_NOISE_OFFSET = 7001

#: A painted plate is a continental plate when at least this share of its
#: area is crust. The Pacific carries a sliver of California and is an ocean
#: plate; India and Antarctica are a third crust and are not.
CONTINENTAL_PLATE_CRUST_SHARE = 1.0 / 6.0


def warp_field(noise, xyz: np.ndarray,
               strength: float = PLATE_BOUNDARY_WARP) -> np.ndarray:
    """Displace query points before the nearest-plate test.

    A plain nearest-seed test on a sphere draws its boundaries as great-circle
    arcs: every suture is a straight line and every triple junction a sharp
    corner. That is visible in the finished world and unmistakable in what it
    builds along those lines — an island arc came out as a row of dots ruled
    across the ocean and folded at a hard angle, which a tester described as
    "quite out there ... you can attribute it to the straightness of the
    boundaries".

    Warping the *query point* rather than the boundary keeps the mosaic a
    partition — every point still belongs to exactly one plate, with no gaps
    and no overlaps — while the line between two plates wanders like a real
    suture. The displacement is smooth and large-scale on purpose: a
    high-frequency warp would speckle plate ownership from one cell to the
    next, and a cell whose plate changes without its neighbours' is a cell
    the transport step treats as newly opened ocean floor.
    """
    displaced = xyz + strength * np.stack(
        [noise.fbm(xyz, 4, 1.7, 2.0, 0.55, offset=index * 31.7)
         for index in range(3)], axis=-1)
    return displaced / np.linalg.norm(displaced, axis=-1, keepdims=True)


def plate_domain(noise, xyz: Optional[np.ndarray], seeds: np.ndarray,
                 strength: float = PLATE_BOUNDARY_WARP,
                 reach: Optional[np.ndarray] = None,
                 among: Optional[np.ndarray] = None,
                 query: Optional[np.ndarray] = None) -> np.ndarray:
    """Which plate owns each point, with a ragged suture between them.

    Without ``reach`` a point belongs to the nearest seed. With it, each
    plate's distance is shortened by its own reach (radians), an additively
    weighted Voronoi: a boundary sits nearer the plate with less reach, so
    plates differ in size and each region stays one connected piece.
    ``among`` limits the choice to some plates (indices), for splitting the
    continent among the plates seeded on it. ``query`` is ``xyz`` already
    warped (``warp_field`` at ``strength``), for points asked about again.
    """
    if query is None:
        query = warp_field(noise, np.asarray(xyz, dtype=np.float64), strength)
    seeds = np.asarray(seeds, dtype=np.float64)
    if among is not None:
        among = np.asarray(among, dtype=np.int64)
        seeds = seeds[among]
    dots = np.einsum("...k,pk->...p", query, seeds)
    if reach is None:
        choice = np.argmax(dots, axis=-1)
    else:
        weights = np.asarray(reach, dtype=np.float64)
        if among is not None:
            weights = weights[among]
        choice = np.argmin(np.arccos(np.clip(dots, -1.0, 1.0)) - weights,
                           axis=-1)
    if among is not None:
        choice = among[choice]
    return choice.astype(np.int16)


class GeologicCycle:
    """Evolve an assembled continent through a breakup/reassembly cycle."""

    def __init__(self, config: CycleConfig = CycleConfig(),
                 initial_continent_mask: Optional[np.ndarray] = None,
                 initial_plate_mask: Optional[np.ndarray] = None):
        self.cfg = config.validate()
        self.grid = Grid(config.width, config.height, config.radius_km)
        self.rng = np.random.default_rng(config.seed)
        self.noise = Noise3D(config.seed + 7001)
        self.initial_mask = self._normalise_initial_mask(initial_continent_mask)
        self.supercontinent_centre = self._mask_centroid(self.initial_mask)
        self.assembly_target = -self.supercontinent_centre
        # The author's plate map, as plate indices, or None when the mosaic
        # is the model's to lay. Where it is painted, each plate's rotation
        # since the start is kept so its outline can be carried rigidly.
        self.painted_plates = self._normalise_plate_mask(initial_plate_mask)
        self.plate_rotation = None
        if self.painted_plates is not None:
            self.plate_seed_xyz = self._painted_plate_seeds()
            self.plate_rotation = np.broadcast_to(
                np.eye(3), (config.n_plates, 3, 3)).copy()
        else:
            self.plate_seed_xyz = self._plate_seeds()
        self.plate_reach, self.continent_plate_id = self._plate_reach()
        self.plate_euler_xyz, self.plate_speed_deg_myr = self._plate_motions()
        self.plate_group_id = np.arange(config.n_plates, dtype=np.int16)
        self.aloof_plates = self._aloof_plates()
        self.plumes = self._plumes()
        self._suture_contact_km: Dict[tuple, float] = {}
        self._collision_clock: Dict[tuple, float] = {}
        # When the reassembly's steering starts, and how long each large
        # welded group has held its share; a rifted supercontinent restarts
        # the first and clears the second.
        self._convergence_from = float(config.convergence_start_myr)
        self._group_tenure: Dict[int, float] = {}
        self._group_history: Dict[int, tuple] = {}
        self._supercontinent_rifts = 0
        self._last_rift_myr: Optional[float] = None
        # The recent rate of volcanic degassing (cells of new crust and vents
        # per Myr) and the glacial state of the latest step (``_glacial_epoch``).
        self._degassing_reference: Optional[float] = None
        self._degassing_ratio = 1.0
        # The land's weatherability against the run's recent mean, and the
        # carbon dioxide factor the two settle at (``_carbon_balance``).
        self._weathering_reference: Optional[float] = None
        self._weathering_ratio = 1.0
        self._carbon_factor = 1.0
        self._last_glacial_epoch: Optional[Dict[str, object]] = None
        # The mantle under the plates (``convection_v1``): the anomaly, where
        # slabs sank and which way they pull, when each weld was made, and
        # the plumes' heads and tracks carried on the plates as markers.
        self.mantle: Optional[MantleDriver] = None
        if config.mantle_model == "convection_v1":
            self.mantle = MantleDriver(
                self.grid, self.initial_mask.astype(np.float64),
                rng=np.random.default_rng([config.seed, 8807]))
            cells = self.grid.h * self.grid.w
            self._sinking = np.zeros(cells, dtype=bool)
            self._slab_pull = np.zeros((cells, 3))
            self._welded_at: Dict[int, float] = {}
            self._head_hits: set = set()
            self._plume_rifts = 0
            self._plume_life_rng = np.random.default_rng([config.seed, 8803])
            for index, plume in enumerate(self.plumes):
                life = float(self._plume_life_rng.uniform(*PLUME_LIFE_MYR))
                plume["id"] = index
                plume["life_myr"] = life
                # Already alive at the start, at some point in its life.
                plume["born_myr"] = -float(
                    self._plume_life_rng.uniform(0.0, life))
            self._plume_births = 0
            self._next_track_myr = 0.0
            self.igneous_provinces: List[Dict[str, object]] = []
            self._marker_xyz = np.zeros((0, 3))
            self._marker_plate = np.zeros(0, dtype=np.int64)
            self._marker_ref = np.zeros(0, dtype=np.int64)
            self._marker_lip = np.zeros(0, dtype=bool)
            self._marker_myr = np.zeros(0)
        self.plumes += self._tidal_plumes(len(self.plumes))
        self.state = self._initial_state()

    # -- initial state -------------------------------------------------

    def _normalise_initial_mask(self, mask: Optional[np.ndarray]) -> np.ndarray:
        if mask is None:
            return self._procedural_supercontinent()
        out = np.asarray(mask, dtype=bool)
        if out.shape != (self.grid.h, self.grid.w):
            raise ValueError(
                f"initial continent mask must be {self.grid.h}x{self.grid.w}")
        area_fraction = float(
            self.grid.cell_area_km2[out].sum() / self.grid.total_area_km2)
        if area_fraction < 0.03:
            raise ValueError("initial continent mask contains too little crust")
        if area_fraction > 0.85:
            raise ValueError("initial continent mask leaves too little connected ocean")
        return out.copy()

    def _procedural_supercontinent(self) -> np.ndarray:
        g, rng, cfg = self.grid, self.rng, self.cfg
        centre = _unit(rng.normal(size=3))
        # Prefer temperate centres while allowing the assembled mass to span
        # the equator.  This avoids beginning every history on a polar cap.
        centre[2] *= 0.32
        centre = _unit(centre)
        distance = np.arccos(np.clip(np.einsum("ijk,k->ij", g.xyz, centre), -1, 1))
        score = -distance

        cursor = centre
        for index in range(9):
            tangent = rng.normal(size=3)
            tangent -= tangent.dot(cursor) * cursor
            tangent = _unit(tangent)
            angle = rng.uniform(0.10, 0.25)
            cursor = _unit(cursor * np.cos(angle) + tangent * np.sin(angle))
            reach = rng.uniform(0.28, 0.55) * (1.0 - index * 0.025)
            d = np.arccos(np.clip(np.einsum("ijk,k->ij", g.xyz, cursor), -1, 1))
            score = np.maximum(score, -d + reach * rng.uniform(0.30, 0.72))

        broad = self.noise.fbm(g.xyz, 4, 2.4, 2.0, 0.5, offset=11.0)
        detail = self.noise.fbm(g.xyz, 4, 7.5, 2.0, 0.5, offset=29.0)
        score += broad * 0.20 + detail * 0.055
        # A small equal-area polar cap occupies a visually enormous strip in
        # equirectangular output. Keep the assembled nucleus out of the last
        # few polar rows; fragments may still drift there later.
        score -= (np.abs(g.lat2d_deg) / 90.0) ** 8 * 0.72
        threshold = _weighted_threshold(
            score, g.cell_area_km2, cfg.continental_fraction)
        mask = score >= threshold

        # Keep the assembly honest: discard detached noise specks and then
        # grow the main body back to the requested continental inventory.
        labels, components = label_components(g, mask)
        if components:
            mask = labels == int(components[0]["id"])
        target = cfg.continental_fraction * g.total_area_km2
        for _ in range(20):
            if float(g.cell_area_km2[mask].sum()) >= target * 0.985:
                break
            frontier = g.neighbors8(mask).any(axis=0)
            candidates = frontier & ~mask
            if not candidates.any():
                break
            cutoff = _weighted_threshold(
                score[candidates], g.cell_area_km2[candidates], 0.20)
            mask |= candidates & (score >= cutoff)
        return mask

    def _mask_centroid(self, mask: np.ndarray) -> np.ndarray:
        weights = self.grid.cell_area_km2[mask]
        centre = np.sum(self.grid.xyz[mask] * weights[:, None], axis=0)
        return _unit(centre)

    def _cell_of(self, lat: float, lon: float):
        """The history cell under a latitude and longitude in degrees."""
        g = self.grid
        row = int(np.clip(round((90.0 - lat) / 180.0 * g.h - 0.5), 0, g.h - 1))
        col = int(round((lon + 180.0) / 360.0 * g.w - 0.5)) % g.w
        return row, col

    def _normalise_plate_mask(self, mask: Optional[np.ndarray]):
        """Turn the author's painting into a complete, ordered plate map.

        The painting numbers plates as the author sees them (1, 2, 3 ...; 0
        where nothing was painted). Here every painted plate must be one
        piece -- a plate in two pieces is two plates, and the run would
        carry both under one motion -- and unpainted ground joins the
        nearest painted plate, so an author can paint the plates they care
        about and leave the sea to fall where it falls. The plates are then
        renumbered with the continental ones first, which is how the rest of
        the model tells them apart: the breakup plan, the blocks that stay
        aloof from the reassembly and the mosaic's continental share all
        read "the first ``continental_plate_count`` plates".
        """
        if mask is None:
            if self.cfg.plate_initial_speeds:
                raise ValueError("starting plate speeds need the painted plate map")
            self.painted_numbers = None
            return None
        g = self.grid
        painted = np.asarray(mask)
        if painted.shape != (g.h, g.w):
            raise ValueError(f"the plate map must be {g.h}x{g.w}")
        numbers = [int(number) for number in np.unique(painted) if number > 0]
        for number, _speed in self.cfg.plate_initial_speeds:
            if number not in numbers:
                raise ValueError(f"Plate {number} has a starting speed but is not painted")
        if len(numbers) < 2:
            raise ValueError(
                "Paint at least two plates, or clear the plates so the run "
                "seeds its own.")
        if len(numbers) != self.cfg.n_plates:
            raise ValueError(
                f"the run has {self.cfg.n_plates} plates but "
                f"{len(numbers)} were painted")
        for number in numbers:
            _, pieces = label_components(g, painted == number)
            if len(pieces) > 1:
                raise ValueError(
                    f"Plate {number} is painted in {len(pieces)} separate "
                    "pieces. Join them with the brush, or erase all but one.")
        labels = np.full((g.h, g.w), -1, dtype=np.int16)
        for index, number in enumerate(numbers):
            labels[painted == number] = index
        if (labels < 0).any():
            _, nearest = jump_flood_distance(g, labels >= 0, labels)
            labels = nearest.astype(np.int16)
        area = g.cell_area_km2
        order = []
        for index in range(len(numbers)):
            cells = labels == index
            crust_share = float(area[cells & self.initial_mask].sum()
                                / max(float(area[cells].sum()), 1e-9))
            # False sorts first: continental plates, then oceanic, each in
            # the order they were painted.
            order.append((crust_share < CONTINENTAL_PLATE_CRUST_SHARE, index))
        order.sort()
        remap = np.empty(len(numbers), dtype=np.int16)
        for new_index, (_oceanic, old_index) in enumerate(order):
            remap[old_index] = new_index
        self.continental_plate_count = sum(
            1 for oceanic, _index in order if not oceanic)
        self.painted_numbers = [numbers[old] for _oceanic, old in order]
        return remap[labels].astype(np.int16)

    def _painted_plate_seeds(self) -> np.ndarray:
        """A painted plate's seed is its centroid.

        Nothing is laid out from it -- the outline is the author's -- but the
        breakup plan still asks where a plate is to decide which way it sets
        off, the reassembly asks how far out it sits, and where two rigid
        outlines come to overlap the cell goes to the nearer seed.
        """
        seeds = np.asarray([
            self._mask_centroid(self.painted_plates == index)
            for index in range(self.cfg.n_plates)])
        # A placed plate lends its heading to the painted plate under it.
        self.plate_hint_heading: Dict[int, float] = {}
        for lat, lon, heading in tuple(self.cfg.plate_hints or ()):
            if float(heading) < 0.0:
                continue
            row, col = self._cell_of(float(lat), float(lon))
            self.plate_hint_heading[int(self.painted_plates[row, col])] = \
                float(heading)
        return seeds

    def _plate_seeds(self) -> np.ndarray:
        """Lay the mosaic densely over the continent and coarsely over the sea.

        An evenly spread spiral is the wrong prior for a world that is about to
        break up. It gave a supercontinent covering a third of the sphere about
        four plates to sit on, and a continent can only break along the
        boundaries it has: four plates, four fragments, each the size of
        Eurasia. That is the whole of the "every history makes the same three
        huge blobs" complaint, and no amount of coastline detail downstream can
        answer it, because the pieces genuinely are that big.

        Rifting is what makes plates, so the plates are small where the rifting
        was. Earth carries a single plate under most of the Pacific and a dozen
        under the ground Pangaea used to occupy -- Arabia, India, Anatolia,
        Iberia and the Caribbean are all breakup debris. Seeding the same way
        gives the continent a mosaic fine enough to shed a Madagascar, while
        the ocean keeps the few broad plates that carry a spreading ridge for
        thousands of kilometres.
        """
        cfg, g = self.cfg, self.grid
        count = cfg.n_plates
        index = np.arange(count) + 0.5
        phi = np.arccos(1.0 - 2.0 * index / count)
        theta = np.pi * (1.0 + 5.0 ** 0.5) * index
        seeds = np.stack(
            [np.sin(phi) * np.cos(theta), np.sin(phi) * np.sin(theta), np.cos(phi)],
            axis=-1)
        seeds += self.rng.normal(0.0, 0.18, seeds.shape)
        seeds /= np.linalg.norm(seeds, axis=1, keepdims=True)

        continental = int(round(count * float(cfg.continental_plate_share)))
        # Leave the ocean at least two plates so it still carries a ridge and a
        # trench rather than drifting as one rigid shell.
        continental = int(np.clip(continental, 0, count - 2))
        self.continental_plate_count = continental
        candidates = g.xyz[self.initial_mask]
        weights = g.cell_area_km2[self.initial_mask]
        if continental <= 0 or not len(candidates):
            self.continental_plate_count = 0
            return self._place_author_plates(seeds)
        weights = weights / float(weights.sum())

        # Farthest-point sampling among area-weighted draws: the seeds land
        # across the whole assembled mass, including its limbs, instead of
        # clustering on its centroid and dicing only the middle.
        pool = candidates[self.rng.choice(
            len(candidates), size=min(len(candidates), 12 * continental),
            replace=True, p=weights)]
        chosen = [int(self.rng.integers(len(pool)))]
        while len(chosen) < continental:
            spread = 1.0 - (pool @ pool[chosen].T).max(axis=1)
            chosen.append(int(np.argmax(spread)))
        placed = pool[chosen]
        # Jitter off the cell centre so a seed does not sit exactly on a grid
        # point, which would put a plate boundary through a cell corner.
        placed = placed + self.rng.normal(0.0, 0.035, placed.shape)
        placed /= np.linalg.norm(placed, axis=1, keepdims=True)

        # Keep the oceanic seeds that are furthest from the new continental
        # ones, so the open ocean is not left with two plates on top of each
        # other while half a hemisphere has none.
        ocean_room = 1.0 - (seeds @ placed.T).max(axis=1)
        keep = np.argsort(ocean_room)[::-1][:count - continental]
        seeds = np.concatenate([placed, seeds[np.sort(keep)]], axis=0)
        return self._place_author_plates(seeds)

    def _place_author_plates(self, seeds: np.ndarray) -> np.ndarray:
        """Move the nearest generated seed onto each plate the author placed.

        A placed plate takes the place of one the model would have made, of
        the same kind where it can -- a seed on the drawn crust replaces a
        continental seed -- so the count and the continental share hold and
        only the positions (and so the boundaries between them) move.
        """
        self.plate_hint_heading: Dict[int, float] = {}
        hints = tuple(self.cfg.plate_hints or ())
        if not hints:
            return seeds
        seeds = seeds.copy()
        carried = int(getattr(self, "continental_plate_count", 0))
        taken: set = set()
        g = self.grid
        for lat, lon, heading in hints:
            point = _unit(np.array([
                np.cos(np.radians(lat)) * np.cos(np.radians(lon)),
                np.cos(np.radians(lat)) * np.sin(np.radians(lon)),
                np.sin(np.radians(lat))]))
            row = int(np.clip(round((90.0 - lat) / 180.0 * g.h - 0.5), 0, g.h - 1))
            col = int(round((lon + 180.0) / 360.0 * g.w - 0.5)) % g.w
            on_crust = bool(self.initial_mask[row, col])
            order = np.argsort(-(seeds @ point))
            same_kind = [int(i) for i in order if int(i) not in taken
                         and (int(i) < carried) == on_crust]
            other = [int(i) for i in order if int(i) not in taken]
            if not (same_kind or other):
                break
            index = (same_kind or other)[0]
            taken.add(index)
            seeds[index] = point
            if float(heading) >= 0.0:
                self.plate_hint_heading[index] = float(heading)
        return seeds

    @staticmethod
    def _bearing_tangent(point: np.ndarray, heading_deg: float) -> np.ndarray:
        """The direction along the surface at `point` for a compass bearing."""
        north_pole = np.array([0.0, 0.0, 1.0])
        east = np.cross(north_pole, point)
        if np.linalg.norm(east) < 1e-8:          # at a pole every way is south
            east = np.array([0.0, 1.0, 0.0])
        east = _unit(east)
        north = _unit(np.cross(point, east))
        angle = np.radians(heading_deg)
        return _unit(np.cos(angle) * north + np.sin(angle) * east)

    def _away_from(self, point: np.ndarray, source: np.ndarray) -> np.ndarray:
        tangent = point * float(point.dot(source)) - source
        if np.linalg.norm(tangent) < 1e-8:
            tangent = self.rng.normal(size=3)
            tangent -= tangent.dot(point) * point
        return _unit(tangent)

    def _toward(self, point: np.ndarray, target: np.ndarray) -> np.ndarray:
        tangent = target - point * float(point.dot(target))
        if np.linalg.norm(tangent) < 1e-8:
            tangent = self.rng.normal(size=3)
            tangent -= tangent.dot(point) * point
        return _unit(tangent)

    def _plate_motions(self):
        poles = []
        seeds = self.plate_seed_xyz
        carried = int(getattr(self, "continental_plate_count", 0))
        speeds = self.rng.uniform(
            self.cfg.plate_speed_min_deg_myr,
            self.cfg.plate_speed_max_deg_myr,
            self.cfg.n_plates)
        # Each plate's own speed, before the breakup plan slows the blocks
        # near the middle: the mantle driver modulates about it.
        self.plate_base_speed = speeds.copy()
        # A breakup is an expansion, and an expansion is not everything moving
        # outward at the same rate. Give every block the same speed and two of
        # them strung out along the same radius never separate at all: the
        # inner one chases the outer one for four hundred million years and the
        # ground between them is stretched rather than parted. Measured as the
        # angle between neighbouring continental plates over the first forty
        # million years, equal speeds opened some arrangements by 14 degrees
        # and others by 3, which is the difference between a world with five
        # continents and a world with one. Scaling speed by how far out a block
        # already sits makes the assembly expand about its own core, so every
        # pair of blocks in it separates -- and it leaves a slow interior
        # craton behind, which is what Africa is.
        if carried:
            radius = max(float(np.max(np.arccos(np.clip(
                self.grid.xyz[self.initial_mask] @ self.supercontinent_centre,
                -1.0, 1.0)))), 1e-6)
            for index in range(carried):
                offset = float(np.arccos(np.clip(
                    seeds[index].dot(self.supercontinent_centre), -1.0, 1.0)))
                speeds[index] *= 0.22 + 0.78 * min(offset / radius, 1.0)
        for index, seed in enumerate(seeds):
            # The early mantle plan is a breakup plan: plates beneath the
            # assembled continent initially move away from its centre.
            desired = self._away_from(seed, self.supercontinent_centre)
            if index < carried:
                # Away from the centre is not enough once the continent is
                # finely diced. Two neighbouring blocks on the same flank of
                # the assembly both point outward, which is very nearly the
                # same direction, so their shared boundary shears instead of
                # opening and the supercontinent stretches without ever coming
                # apart -- at the resolution Studio actually runs, one seed in
                # three then held 99% of the land four hundred million years
                # later. A breakup is a rift network, and every block moves off
                # the rift beside it, so each one is also pushed away from its
                # nearest neighbours. Nearby seeds dominate the sum, which is
                # what makes adjacent boundaries open rather than the far side
                # of the world decide the answer.
                spread = np.zeros(3)
                for other_index, other in enumerate(seeds[:carried]):
                    if other_index == index:
                        continue
                    separation = float(np.arccos(
                        np.clip(seed.dot(other), -1.0, 1.0)))
                    if separation < 1e-6:
                        continue
                    spread = spread + self._away_from(seed, other) * float(
                        np.exp(-((separation / 0.85) ** 2)))
                if np.linalg.norm(spread) > 1e-8:
                    desired = _unit(0.45 * desired + 0.55 * _unit(spread))
            pole = _unit(np.cross(seed, desired))
            random_pole = _unit(self.rng.normal(size=3))
            heading = getattr(self, "plate_hint_heading", {}).get(index)
            if heading is not None:
                # The author said which way this plate goes.
                pole = _unit(np.cross(seed, self._bearing_tangent(seed, heading)))
            elif seed.dot(self.supercontinent_centre) < -0.15:
                pole = _unit(0.35 * pole + 0.65 * random_pole)
            poles.append(pole)
        # Consume all original draws and compute the same default motion
        # first. Explicit values replace only their named plate's starting
        # speed, after the radial breakup scaling, without changing headings.
        authored = []
        if self.cfg.plate_initial_speeds:
            indices = {number: index for index, number in enumerate(self.painted_numbers)}
            for number, speed in self.cfg.plate_initial_speeds:
                speeds[indices[number]] = float(speed)
                self.plate_base_speed[indices[number]] = float(speed)
                authored.append(indices[number])
        # What the author set holds past the breakup plan: a plate given a
        # speed cruises at it through the reassembly, and a plate given a
        # heading keeps that course until it welds to a block that is
        # closing (``_steer_motions``, ``_mantle_steer``).
        self.speed_plates = np.asarray(sorted(authored), dtype=np.int16)
        self.course_plates = np.asarray(sorted(
            getattr(self, "plate_hint_heading", {})), dtype=np.int16)
        return np.asarray(poles), speeds.astype(np.float64)

    def _aloof_plates(self) -> np.ndarray:
        """The blocks that never answer the summons back into one continent.

        Chosen from the plates that carry the assembled mass, and chosen
        outward-first: the block furthest from the assembly's core is the one
        most likely to be somewhere else when everything else arrives, and the
        craton in the middle is the one least likely to escape. They keep the
        motion the breakup gave them, so they are still going the other way
        while the rest closes -- which leaves the reassembled world an ocean
        with something in it rather than a planet with one landmass on it.
        """
        cfg = self.cfg
        carried = int(getattr(self, "continental_plate_count", 0))
        if carried < 3:
            return np.zeros(0, dtype=np.int16)
        share = float(np.clip(1.0 - cfg.assembly_participation, 0.0, 1.0))
        count = int(np.clip(round(carried * share), 0, carried - 2))
        if count <= 0:
            return np.zeros(0, dtype=np.int16)
        offsets = np.arccos(np.clip(
            self.plate_seed_xyz[:carried] @ self.supercontinent_centre,
            -1.0, 1.0))
        return np.sort(np.argsort(offsets)[::-1][:count]).astype(np.int16)

    def _plume_rng(self) -> np.random.Generator:
        """Own stream, so adding plumes does not renumber every later draw."""
        return np.random.default_rng(self.cfg.seed * 2654435761 + 40503)

    def _plumes(self) -> List[Dict[str, object]]:
        """Fixed mantle plumes the plates then slide over.

        Nothing else in the history can put land in the middle of an ocean. A
        plume can, and it does it the way the real ones do: the plate moves and
        the plume does not, so one volcano after another is built at the same
        place and carried off, and what the map ends up showing is a chain
        trailing away from a live island -- Hawaii, the Galapagos, Reunion's
        track up to the Deccan. The chain is not drawn anywhere; it is the
        transport model already in this file, applied to a source that stays
        put while the crust under it does not.
        """
        rng = self._plume_rng()
        plumes: List[Dict[str, object]] = []
        for index in range(max(0, int(self.cfg.n_hotspots))):
            root = _unit(rng.normal(size=3))
            plumes.append({
                "xyz": root,
                "strength": float(rng.uniform(0.62, 1.45)),
                # A plume head arrives far larger than its tail and floors an
                # oceanic plateau rather than raising an island: Ontong Java,
                # Kerguelen. Broad, low, and a plausible future terrane.
                "plateau": bool(rng.random() < self.cfg.hotspot_plateau_share),
                "radius_km": float(
                    self.cfg.hotspot_radius_km * rng.uniform(0.72, 1.35)),
            })
        return plumes

    def _tidal_plumes(self, first_id: int) -> List[Dict[str, object]]:
        """A moon's plumes the host's tide keeps hot (world/exomoon.py).

        The tide flexes the moon in its own frame, which turns with the
        moon and not with its plates, so these stand where the flexing is
        strongest, round the meridians under and opposite the host, as the
        mantle's do. With the orbit held they erupt through the whole run;
        with the orbit drifting, as many as the tide's heat raises at the
        time do (``host_orbit_terms``), so the most it ever raises are
        placed and the last placed die out first. They come and go with no
        mantle, carry no head, and draw on their own stream, so a planet's
        history is as it was.
        """
        count = int(self.cfg.host_tidal_plumes)
        if self.cfg.host_orbit_recession_per_myr:
            count = max(count, *(int(host_orbit_terms(self.cfg, age)["plumes"])
                                 for age in (0.0, float(self.cfg.duration_myr))))
        if count <= 0:
            return []
        from .exomoon import tidal_plume_sites
        rng = np.random.default_rng([self.cfg.seed, 8819])
        sites = tidal_plume_sites({"exomoon_sub_host_lon_deg": self.cfg.host_sub_lon_deg},
                                  count, rng)
        return [{"xyz": np.asarray(site, dtype=np.float64),
                 "strength": float(rng.uniform(0.62, 1.45)),
                 "plateau": False,
                 "radius_km": float(self.cfg.hotspot_radius_km * rng.uniform(0.72, 1.35)),
                 "id": first_id + index, "born_myr": 0.0, "tidal": True, "tidal_rank": index}
                for index, site in enumerate(sites)]

    def _live_plumes(self, time_myr: float) -> List[Dict[str, object]]:
        """The plumes erupting at a time: all of them, without the mantle;
        a host's tidal plumes while its tide raises them."""
        plumes = self.plumes
        if self.cfg.host_orbit_recession_per_myr:
            raised = int(host_orbit_terms(self.cfg, time_myr)["plumes"])
            plumes = [plume for plume in plumes
                      if not plume.get("tidal") or plume["tidal_rank"] < raised]
        if self.mantle is None:
            return plumes
        return [plume for plume in plumes
                if plume.get("tidal") or plume["born_myr"] <= time_myr + 1e-9
                < plume["born_myr"] + plume["life_myr"]]

    def _spawn_plumes(self, time_myr: float, dt_myr: float) -> None:
        """New plumes, born where the mantle is hot.

        Plumes come and go: on Earth they rise from the hot edges of the deep
        upwellings (Burke and Torsvik 2004), and the youngest arrive with a
        head. A plume is born as another dies, so ``n_hotspots`` stay alive,
        and each one rises where the low-degree mantle is warm -- often under
        a supercontinent that has been insulating it, which is why the flood
        basalts of the Central Atlantic, the Karoo and the Parana erupted as
        Pangaea came apart.
        """
        cfg = self.cfg
        if cfg.n_hotspots <= 0:
            return
        rng = self._plume_life_rng
        mantle_live = [plume for plume in self._live_plumes(time_myr) if not plume.get("tidal")]
        for _ in range(max(0, int(cfg.n_hotspots) - len(mantle_live))):
            candidates = rng.normal(size=(64, 3))
            candidates /= np.linalg.norm(candidates, axis=1, keepdims=True)
            heat = np.maximum(self.mantle.temperature(candidates), 0.0) ** 2
            chance = (heat / float(heat.sum()) if float(heat.sum()) > 0.0
                      else np.full(len(candidates), 1.0 / len(candidates)))
            root = candidates[int(rng.choice(len(candidates), p=chance))]
            self.plumes.append({
                "xyz": root,
                "strength": float(rng.uniform(0.62, 1.45)),
                "plateau": False,
                "radius_km": float(cfg.hotspot_radius_km * rng.uniform(0.72, 1.35)),
                "id": len(self.plumes),
                "life_myr": float(rng.uniform(*PLUME_LIFE_MYR)),
                "born_myr": float(time_myr),
                "head": True,
            })
            self._plume_births += 1

    def _plume_head(self, plume: Dict[str, object], distance: np.ndarray,
                    kind: np.ndarray, elevation: np.ndarray,
                    thickness: np.ndarray, plate: Optional[np.ndarray],
                    time_myr: float) -> np.ndarray:
        """A new plume's head: a large igneous province, erupted at once.

        Floods a continent with basalt -- the Deccan and Siberian Traps -- or
        builds an oceanic plateau out of the sea floor -- Ontong Java,
        Kerguelen. Either way it is recorded, and the place it erupted rides
        away on its plate, so a finished world built from a later era finds
        the province where its plate took it (``igneous_provinces``).
        """
        strength = float(plume["strength"])
        radius = float(plume["radius_km"]) * PLUME_HEAD_SCALE
        profile = np.exp(-((distance / radius) ** 2))
        reach = profile > 0.05
        continental = kind == CONTINENTAL
        elevation += np.where(continental, 450.0, 1600.0) * profile * strength
        thickness += (np.where(continental, 3.0, 14.0) * profile
                      * strength).astype(np.float32)
        root = np.asarray(plume["xyz"], dtype=np.float64)
        lat = float(np.degrees(np.arcsin(np.clip(root[2], -1.0, 1.0))))
        lon = float(np.degrees(np.arctan2(root[1], root[0])))
        row, col = self._cell_of(lat, lon)
        carrier = int(plate[row, col]) if plate is not None \
            else int(self.state.plate_id[row, col])
        index = len(self.igneous_provinces)
        self.igneous_provinces.append({
            "id": index,
            "plume": int(plume["id"]),
            "erupted_myr": round(float(time_myr), 3),
            "radius_km": round(radius, 1),
            "setting": "continental" if bool(continental[row, col]) else "oceanic",
            "erupted_lat_lon": [round(lat, 2), round(lon, 2)],
        })
        self._add_markers(root[None, :], [carrier], [index], True, time_myr)
        if continental[row, col]:
            self._head_hits.add(int(self.plate_group_id[carrier]))
        return reach

    # Markers: points on the crust that remember what happened there -- a
    # plume's head (an igneous province) or a link of its track -- carried by
    # the plate they were made on until that plate takes them down a trench.

    def _add_markers(self, xyz, plates, refs, lip: bool, time_myr: float) -> None:
        xyz = np.asarray(xyz, dtype=np.float64).reshape(-1, 3)
        self._marker_xyz = np.concatenate([self._marker_xyz, xyz])
        self._marker_plate = np.concatenate(
            [self._marker_plate, np.asarray(plates, dtype=np.int64)])
        self._marker_ref = np.concatenate(
            [self._marker_ref, np.asarray(refs, dtype=np.int64)])
        self._marker_lip = np.concatenate(
            [self._marker_lip, np.full(len(xyz), bool(lip))])
        self._marker_myr = np.concatenate(
            [self._marker_myr, np.full(len(xyz), float(time_myr))])

    def _flat_cells(self, xyz: np.ndarray) -> np.ndarray:
        """The flat index of the cell under each point."""
        g = self.grid
        lat = np.arcsin(np.clip(xyz[:, 2], -1.0, 1.0))
        lon = np.arctan2(xyz[:, 1], xyz[:, 0])
        row = np.clip(np.floor((np.pi / 2.0 - lat) / np.pi * g.h)
                      .astype(np.int64), 0, g.h - 1)
        col = np.floor((lon + np.pi) / (2.0 * np.pi) * g.w).astype(np.int64) % g.w
        return row * g.w + col

    def _advect_markers(self, dt_myr: float) -> None:
        if self.mantle is None or not len(self._marker_xyz):
            return
        plates = self._marker_plate
        self._marker_xyz = _rodrigues(
            self._marker_xyz, self.plate_euler_xyz[plates],
            np.deg2rad(self.plate_speed_deg_myr[plates] * dt_myr))
        self._marker_xyz /= np.linalg.norm(self._marker_xyz, axis=1, keepdims=True)

    def _settle_markers(self, plate_id: np.ndarray, time_myr: float) -> None:
        """Drop markers taken down a trench, and track links past their span.

        A marker whose cell now answers to another block has gone under it
        (or been swept across a boundary, which at this resolution is the
        same thing): the Emperor seamounts are going down the Kuril trench
        the same way.
        """
        if self.mantle is None:
            return
        if len(self._marker_xyz):
            here = plate_id.reshape(-1)[
                self._flat_cells(self._marker_xyz)].astype(np.int64)
            keep = (self.plate_group_id[here]
                    == self.plate_group_id[self._marker_plate])
            keep &= self._marker_lip | (
                time_myr - self._marker_myr <= HOTSPOT_TRACK_SPAN_MYR + 1e-9)
            for name in ("_marker_xyz", "_marker_plate", "_marker_ref",
                         "_marker_lip", "_marker_myr"):
                setattr(self, name, getattr(self, name)[keep])
        # A new link of every live track, every ``HOTSPOT_TRACK_STEP_MYR``.
        if time_myr + 1e-9 < self._next_track_myr:
            return
        while self._next_track_myr <= time_myr + 1e-9:
            self._next_track_myr += HOTSPOT_TRACK_STEP_MYR
        live = self._live_plumes(time_myr)
        if not live:
            return
        roots = np.asarray([plume["xyz"] for plume in live], dtype=np.float64)
        carriers = plate_id.reshape(-1)[self._flat_cells(roots)]
        self._add_markers(roots, carriers, [plume["id"] for plume in live],
                          False, time_myr)

    def _plume_volcanism(self, dt_myr: float, kind: np.ndarray,
                         elevation: np.ndarray, thickness: np.ndarray,
                         plate: Optional[np.ndarray] = None,
                         time_myr: Optional[float] = None):
        """Build this step's edifice over every plume; transport carries it."""
        cfg, g = self.cfg, self.grid
        built = np.zeros(elevation.shape, dtype=bool)
        if time_myr is None:
            time_myr = float(self.state.time_myr + dt_myr)
        plumes = self._live_plumes(time_myr)
        if not plumes:
            return built
        for plume in plumes:
            root = np.asarray(plume["xyz"], dtype=np.float64)
            radius = float(plume["radius_km"])
            if plume["plateau"]:
                radius *= 1.9
            distance = np.arccos(np.clip(
                np.einsum("ijk,k->ij", g.xyz, root), -1.0, 1.0)) * g.radius_km
            if plume.get("head"):
                plume["head"] = False
                built |= self._plume_head(plume, distance, kind, elevation,
                                          thickness, plate, time_myr)
            if plume["plateau"]:
                profile = np.exp(-((distance / radius) ** 2))
            else:
                from .seamounts import edifice
                root_lat = float(np.arcsin(np.clip(root[2], -1.0, 1.0)))
                root_lon = float(np.arctan2(root[1], root[0]))
                shape_rng = np.random.default_rng([
                    int(cfg.seed) & 0xFFFF, 4712,
                    int(round(root_lat * 1e6)) & 0xFFFF,
                    int(round(root_lon * 1e6)) & 0xFFFF])
                profile = edifice(
                    g.lat2d, g.lon2d, centre_lat=root_lat, centre_lon=root_lon,
                    radius_km=radius, planet_radius_km=g.radius_km,
                    height_m=2600.0 * float(plume["strength"]), rng=shape_rng)
            reach = profile > 0.05
            if not reach.any():
                continue
            rise = cfg.hotspot_growth_m_per_myr * float(plume["strength"])
            thicken = cfg.hotspot_thickening_km_per_myr * float(plume["strength"])
            if plume["plateau"]:
                # A head builds crust rather than an edifice: what stands proud
                # afterwards is buoyancy, which is why a plateau is flat.
                rise, thicken = rise * 0.3, thicken * 2.4
            # A plume under a continent lifts a dome and floods basalt; it does
            # not pile an island on top of crust that is already buoyant.
            over_continent = kind == CONTINENTAL
            gain = profile * rise * dt_myr
            elevation += np.where(over_continent, gain * 0.35, gain)
            thickness += np.where(
                over_continent, 0.0,
                profile * thicken * dt_myr).astype(np.float32)
            built |= reach & ~over_continent
        return built

    def _nearest_plate(self, xyz: np.ndarray) -> np.ndarray:
        if xyz is self.grid.xyz:
            # The grid never moves, so its warped query points are drawn once.
            return plate_domain(self.noise, xyz, self.plate_seed_xyz,
                                reach=self.plate_reach, query=self._grid_query())
        return plate_domain(self.noise, xyz, self.plate_seed_xyz,
                            reach=self.plate_reach)

    def _grid_query(self) -> np.ndarray:
        query = getattr(self, "_warped_grid", None)
        if query is None:
            query = self._warped_grid = warp_field(self.noise, self.grid.xyz)
        return query

    def _ocean_plate_shares(self, count: int) -> np.ndarray:
        """The share of the ocean plates' area each ocean plate holds: a
        log-normal draw of ``plate_size_spread``, from its own stream."""
        rng = np.random.default_rng(self.cfg.seed * 2654435761 + 77003)
        share = rng.lognormal(0.0, float(self.cfg.plate_size_spread), count)
        return share / share.sum()

    def _held_mosaic(self) -> np.ndarray:
        """The plate mosaic, with each ocean plate holding its share of the
        ocean plates' area.

        The mosaic is redrawn every step from seeds that have moved tens of
        degrees, and a reach fixed at the start shifts a boundary by only a
        few degrees: by the era a world keeps, plate sizes had evened out to
        a Gini of 0.34 whatever the seeding, against Earth's 0.377 (Bird
        2003). Here each ocean plate's reach is turned, from where the last
        step left it, until the plate holds its own share of the ocean
        plates' area (``_ocean_plate_shares``): an additively weighted
        Voronoi solved for its areas, read on every third cell. Holding a
        share rather than an area lets the ocean as a whole grow and shrink
        with the continents. A continental plate keeps its own crust and
        ``continental_margin_deg`` of sea beyond it, so the ocean plates
        cannot push their boundaries onto its coasts, which is what making
        every plate hold its area did (deep-time-plate-areas-2026-11-10:
        coast on a plate boundary 0.19 -> 0.54). Packet:
        docs/scientific-evidence/deep-time-plate-shares-2026-11-12.
        """
        g, cfg = self.grid, self.cfg
        base = self._nearest_plate(g.xyz).astype(np.int16)
        carried = int(getattr(self, "continental_plate_count", 0))
        count = int(cfg.n_plates)
        if self.plate_reach is None or carried >= count:
            return base
        ocean = np.arange(carried, count)
        if getattr(self, "_ocean_share", None) is None:
            self._ocean_share = self._ocean_plate_shares(len(ocean))
            self._held_reach = np.asarray(self.plate_reach, dtype=np.float64).copy()
        state = getattr(self, "state", None)
        crust = (state.crust_kind == CONTINENTAL) if state is not None else self.initial_mask
        margin_km = np.radians(float(cfg.continental_margin_deg)) * g.radius_km
        keep = (jump_flood_distance(g, crust)[0] <= margin_km) & (base < carried)
        query = self._grid_query()
        sub = (slice(None, None, OCEAN_SHARE_STRIDE), slice(None, None, OCEAN_SHARE_STRIDE))
        query_sub, keep_sub, base_sub = query[sub], keep[sub], base[sub]
        area_sub = g.cell_area_km2[sub]
        whole = float(area_sub.sum())
        reach = self._held_reach.copy()
        for _ in range(OCEAN_SHARE_ROUNDS):
            held = plate_domain(self.noise, None, self.plate_seed_xyz, reach=reach,
                                query=query_sub)
            held = np.where(keep_sub, base_sub, held)
            got = np.bincount(held.ravel(), weights=area_sub.ravel(), minlength=count)[ocean]
            total = float(got.sum())
            if total <= 0.0:
                break
            # A plate's reach moves by the difference between the angular
            # radius of a cap of its target area and of a cap of its own.
            want = np.arccos(1.0 - 2.0 * np.clip(self._ocean_share * total / whole, 1e-6, 0.999))
            have = np.arccos(1.0 - 2.0 * np.clip(got / whole, 1e-6, 0.999))
            reach[ocean] += OCEAN_SHARE_GAIN * (want - have)
        self._held_reach = reach
        plate = base.copy()
        free = ~keep
        plate[free] = plate_domain(self.noise, None, self.plate_seed_xyz, reach=reach,
                                   query=query[free])
        return plate

    def _plate_reach_rng(self) -> np.random.Generator:
        """Own stream, so the layout does not renumber every later draw."""
        return np.random.default_rng(self.cfg.seed * 2654435761 + 91007)

    def _plate_reach(self):
        """Each plate's reach, and which continental plate owns each crust cell.

        A plain nearest-seed mosaic makes plates of one size and lays them
        over crust and sea alike, so an ocean plate could start out carrying
        a slice of the continent and a plate boundary could run along a coast
        for no reason but where two seeds happened to fall. Here the drawn
        continent is split only among the plates seeded on it, at log-normally
        varied sizes, and the ocean plates get more reach than the continental
        ones, varied the same way. Then every continental plate is raised by
        one common amount, just enough that all of the continent is
        continental-plate ground by a margin of sea: a coast is the middle of
        a plate, as the Atlantic's are, and a boundary runs along one only
        where the motions later put it there.

        Measured on twelve seeds at Studio's resolution (packet
        docs/scientific-evidence/deep-time-continent-plates-2026-09-25): the
        share of coastline that is a plate boundary fell from 28% to 23% at
        the era a world keeps and from 35% to 27% over the run, and the land
        is no less varied. Growing each plate by its own need instead varied
        plate sizes more but put boundaries back along the coasts, and let the
        plate holding a far limb swell and take its neighbours' crust.
        """
        cfg = self.cfg
        if cfg.plate_layout == "legacy" or self.painted_plates is not None:
            # A painted mosaic is already the split the author wanted.
            return None, None
        count = cfg.n_plates
        carried = int(getattr(self, "continental_plate_count", 0))
        rng = self._plate_reach_rng()
        sigma = np.where(np.arange(count) < carried,
                         float(cfg.continental_size_spread),
                         float(cfg.plate_size_spread))
        spread = rng.lognormal(0.0, 1.0, count) ** sigma / np.exp(0.5 * sigma ** 2)
        scale = np.radians(float(cfg.ocean_plate_reach_deg))
        reach = np.where(np.arange(count) < carried, 0.0, scale) + scale * 0.5 * spread
        if not carried:
            return reach, None
        continental = np.arange(carried)
        crust = self.initial_mask
        xyz = self.grid.xyz
        # The continent's share for each continental plate, with its own
        # varied size: the reaches used for this split are the spread alone.
        owner = plate_domain(self.noise, xyz[crust], self.plate_seed_xyz,
                             reach=scale * 0.5 * spread, among=continental)
        margin = np.radians(float(cfg.continental_margin_deg))
        query = warp_field(self.noise, xyz[crust])
        angles = np.arccos(np.clip(query @ self.plate_seed_xyz.T, -1.0, 1.0))
        if carried < count:
            # One common lift, so the split of the continent stays exactly as
            # drawn; only the ocean plates are the competition.
            ocean = (angles[:, carried:] - reach[carried:]).min(axis=1)
            own = (angles[:, :carried] - reach[:carried]).min(axis=1)
            reach[:carried] += max(0.0, float(np.max(own - ocean)) + margin)
        labels = np.full(crust.shape, -1, dtype=np.int16)
        labels[crust] = owner
        return reach, labels

    def _terrane_labels(self, continental: np.ndarray) -> np.ndarray:
        candidates = self.grid.xyz[continental]
        if not len(candidates):
            return np.full(continental.shape, -1, dtype=np.int16)
        take = min(self.cfg.n_terranes, len(candidates))
        chosen = [int(self.rng.integers(len(candidates)))]
        while len(chosen) < take:
            dots = candidates @ candidates[chosen].T
            distance_score = 1.0 - dots.max(axis=1)
            chosen.append(int(np.argmax(distance_score)))
        seeds = candidates[chosen]
        labels = np.full(continental.shape, -1, dtype=np.int16)
        labels[continental] = np.argmax(
            candidates @ seeds.T, axis=1).astype(np.int16)
        return labels

    def _initial_state(self) -> GeologicState:
        g = self.grid
        if self.painted_plates is not None:
            plate_id = self.painted_plates.copy()
        else:
            plate_id = self._held_mosaic()
            if self.continent_plate_id is not None:
                plate_id = np.where(self.initial_mask, self.continent_plate_id,
                                    plate_id).astype(np.int16)
        crust_kind = np.where(self.initial_mask, CONTINENTAL, OCEANIC).astype(np.uint8)
        terrane_id = self._terrane_labels(self.initial_mask)
        ocean_age = 25.0 + 135.0 * normalize(
            self.noise.fbm(g.xyz, 4, 3.0, 2.0, 0.5, offset=83.0))
        crust_age = np.where(self.initial_mask,
                             self.rng.uniform(700.0, 2600.0), ocean_age)
        thickness = np.where(self.initial_mask, 36.0, 7.0)
        rift_progress = np.zeros((g.h, g.w), dtype=np.float32)
        elevation = np.where(
            self.initial_mask,
            340.0 + self.noise.fbm(g.xyz, 5, 4.0, 2.0, 0.52, offset=107.0) * 650.0,
            -2700.0 - np.sqrt(ocean_age) * 145.0)
        event = np.full((g.h, g.w), EVENT_STABLE, dtype=np.uint8)
        event_age = np.full((g.h, g.w), -1.0, dtype=np.float32)
        temperature, precipitation = self._climate(0.0, elevation)
        # The first supercontinent was welded together from its fragments
        # before the history began: the seams between them are its oldest
        # sutures, and its crust remembers them from the start (an episode
        # at 0 Myr, the history's first moment).
        record = empty_record((g.h, g.w))
        neighbours = g.neighbors8(terrane_id)
        seams = self.initial_mask & ((neighbours != terrane_id[None])
                                     & (neighbours >= 0)).any(axis=0)
        record["event_codes"][seams, 0] = EVENT_SUTURE
        record["event_mask"][seams] = np.uint8(1 << EVENT_SUTURE)
        return GeologicState(
            0.0, plate_id, crust_kind, terrane_id,
            crust_age.astype(np.float32), thickness.astype(np.float32),
            rift_progress,
            elevation.astype(np.float32), event, event_age,
            temperature.astype(np.float32), precipitation.astype(np.float32),
            **record)

    # -- evolution -----------------------------------------------------

    def _steer_motions(self, time_myr: float) -> None:
        if time_myr < self._convergence_from:
            return
        blend = float(np.clip(self.cfg.motion_reorientation, 0.0, 1.0))
        area = self.grid.cell_area_km2
        continental = self.state.crust_kind == CONTINENTAL
        # Blocks that never joined, and blocks the author set on a course,
        # keep the course the breakup set.
        held = np.union1d(self.aloof_plates, self.course_plates)
        plate_area = None
        for group_id in np.unique(self.plate_group_id):
            members = np.flatnonzero(self.plate_group_id == group_id)
            carried = continental & np.isin(self.state.plate_id, members)
            if not carried.any():
                continue
            # A group made only of blocks that keep their course keeps
            # travelling on it. Once one of them welds to a group that is
            # closing, the group is closing and it has been captured.
            if len(held) and np.all(np.isin(members, held)):
                continue
            centre = np.sum(
                self.grid.xyz[carried] * area[carried][:, None], axis=0)
            centre = _unit(centre)
            desired = self._toward(centre, self.assembly_target)
            target_pole = _unit(np.cross(centre, desired))
            distance_deg = float(np.rad2deg(np.arccos(np.clip(
                centre.dot(self.assembly_target), -1.0, 1.0))))
            current = np.mean(
                self.plate_euler_xyz[members]
                * self.plate_speed_deg_myr[members, None], axis=0)
            # The summons says where a block goes, not which way it faces. A
            # welded block's turn about its own middle is what its members'
            # torques left it (see ``_synchronise_plate_groups``), and blending
            # the whole motion towards a pure slide deleted that turn within a
            # few steps of the weld. Steer the slide and keep the turn. A
            # single plate's turn about its crust is only the offset between
            # its seed and its continent, which the breakup plan never set,
            # and it is steered as it always was.
            spin = np.zeros(3)
            if len(members) > 1:
                spin = centre * float(current.dot(centre))
                current = current - spin
            cruise_speed = max(
                float(np.mean(self.plate_speed_deg_myr[members])), 0.72)
            if len(self.speed_plates) and np.isin(members, self.speed_plates).any():
                # A block holding a plate the author gave a speed cruises at
                # its plates' own speeds, the author's among them, as the
                # mantle driver's blocks do: a slow plate stays slow and a
                # still one waits for the others to come to it.
                if plate_area is None:
                    plate_area = np.bincount(
                        self.state.plate_id.reshape(-1).astype(np.int64),
                        weights=area.reshape(-1), minlength=self.cfg.n_plates)
                cruise_speed = self._base_speed(members, plate_area)
            # Brake into the assembly zone instead of overshooting it and
            # tearing the newly gathered continent apart again.
            target_speed = cruise_speed * np.clip(distance_deg / 32.0, 0.0, 1.0)
            target = target_pole * target_speed
            local_blend = max(blend, 0.52 if distance_deg < 45.0 else blend)
            mixed = (1.0 - local_blend) * current + local_blend * target
            if len(members) > 1:
                mixed = mixed + spin
            speed = float(np.linalg.norm(mixed))
            if speed < 1e-5:
                self.plate_speed_deg_myr[members] = 0.0
            else:
                self.plate_euler_xyz[members] = mixed / speed
                self.plate_speed_deg_myr[members] = speed

    def _plate_drag_tensors(self, plate_id: np.ndarray) -> np.ndarray:
        """Each plate's basal drag tensor, ``sum(area * (I - r r^T))``, km².

        A plate has no inertia: at every moment the torque driving it is
        balanced by the drag of the mantle beneath it. With a uniform drag
        coefficient that drag is ``-eta * D @ omega`` for the plate's angular
        velocity ``omega``, and ``D`` is this tensor -- the plate's moment of
        area about the planet's centre. It is what makes a plate hard to turn
        about a pole far from it and easy to spin about its own middle.
        """
        g = self.grid
        flat = plate_id.reshape(-1).astype(np.int64)
        xyz = g.xyz.reshape(-1, 3)
        area = g.cell_area_km2.reshape(-1)
        count = self.cfg.n_plates
        tensors = np.zeros((count, 3, 3), dtype=np.float64)
        total = np.bincount(flat, weights=area, minlength=count)[:count]
        for i in range(3):
            for j in range(i, 3):
                moment = np.bincount(flat, weights=area * xyz[:, i] * xyz[:, j],
                                     minlength=count)[:count]
                tensors[:, i, j] = -moment
                tensors[:, j, i] = -moment
        tensors[:, [0, 1, 2], [0, 1, 2]] += total[:, None]
        return tensors

    def _synchronise_plate_groups(self, plate_id: Optional[np.ndarray] = None,
                                  groups=None) -> None:
        """Give sutured plates one shared angular velocity.

        The group moves as the sum of its members' torques says it must. A
        welded block has no inertia either, so the torque that drove each
        member -- which balanced that member's own basal drag, ``D_i @ w_i``
        -- now drives the block against the drag of all of it:
        ``w = (sum D_i)^-1 sum D_i w_i``. The members' average angular
        velocity used to stand in for this, and it threw away the one thing a
        weld should keep. Two blocks meeting off-centre carry a couple: the
        parts of their motion that close the gap cancel, and what is left
        turns the joined block about a pivot inside it, the way India turned
        anticlockwise as it drove into Asia. The average cancelled the couple
        too, so a joined continent could only ever slide. Weighting by drag
        also lets a large plate carry a small one rather than being dragged
        half way to the small one's course.
        """
        if plate_id is None:
            plate_id = self.state.plate_id
        tensors = None
        for group_id in (np.unique(self.plate_group_id) if groups is None
                         else sorted(groups)):
            members = np.flatnonzero(self.plate_group_id == group_id)
            if len(members) <= 1:
                continue
            angular = (self.plate_euler_xyz[members]
                       * self.plate_speed_deg_myr[members, None])
            if tensors is None:
                tensors = self._plate_drag_tensors(plate_id)
            drag = tensors[members]
            total = drag.sum(axis=0)
            torque = np.einsum("pij,pj->i", drag, angular)
            # A group whose plates have all been overrun has no area to
            # weigh; so does one whose area is a single spot. Fall back on
            # the plain average rather than invert a singular tensor.
            if np.linalg.cond(total) < 1e8:
                shared = np.linalg.solve(total, torque)
            else:
                shared = angular.mean(axis=0)
            speed = float(np.linalg.norm(shared))
            if speed < 1e-9:
                continue
            pole = shared / speed
            self.plate_euler_xyz[members] = pole
            self.plate_speed_deg_myr[members] = speed

    # -- the mantle driver (``convection_v1``) -------------------------

    def _mantle_insulation(self, plate_id: np.ndarray,
                           crust_kind: np.ndarray) -> np.ndarray:
        """How much each cell's continent warms the mantle under it.

        Continental crust, weighted by the share of all continental crust in
        the welded block it belongs to. A small continent's trapped heat
        escapes sideways into the oceanic mantle around it; a supercontinent's
        cannot, and the warming under it grows with its size (Gurnis 1988;
        Lowman and Jarvis 1993) -- so a planet's continents insulate about a
        fifth as much scattered in five as gathered in one.
        """
        area = self.grid.cell_area_km2
        crust = crust_kind == CONTINENTAL
        total = float(area[crust].sum())
        if total <= 0.0:
            return np.zeros(crust.shape)
        group = self.plate_group_id[plate_id]
        held = np.bincount(group[crust], weights=area[crust],
                           minlength=self.cfg.n_plates)
        return np.where(crust, held[group] / total, 0.0)

    def _mantle_torques(self, plate_id: np.ndarray):
        """Each plate's driving torque and basal drag tensor.

        The mantle's surface flow drags on every cell of a plate, and a
        sinking edge pulls on the cells along it; with no inertia the plate
        turns at whatever angular velocity balances the two against its drag.
        """
        g = self.grid
        xyz = g.xyz.reshape(-1, 3)
        area = g.cell_area_km2.reshape(-1)
        force = self.mantle.surface_flow() + SLAB_PULL * self._slab_pull
        moment = np.cross(xyz, force) * area[:, None]
        flat = plate_id.reshape(-1).astype(np.int64)
        count = self.cfg.n_plates
        torque = np.stack([
            np.bincount(flat, weights=moment[:, axis], minlength=count)[:count]
            for axis in range(3)], axis=1)
        return torque, self._plate_drag_tensors(plate_id)

    @staticmethod
    def _driven_rotation(torque: np.ndarray, drag: np.ndarray,
                         members: np.ndarray) -> np.ndarray:
        total = drag[members].sum(axis=0)
        if np.linalg.cond(total) >= 1e8:
            return np.zeros(3)
        return np.linalg.solve(total, torque[members].sum(axis=0))

    def _mantle_steer(self, time_myr: float, dt_myr: float) -> None:
        """Turn every block towards the motion the mantle drives it at.

        The driven rotation sets the direction outright and the speed only
        relative to the other blocks: a block driven twice as hard as the
        average goes twice its own speed, within ``MANTLE_SPEED_RANGE``. A
        plate's own speed is the tempo's draw or the speed its author gave
        it, so the tempo still says how fast this planet's plates move and
        an author's slow plate stays slower than its neighbours. Motions turn
        at the tempo's reorientation rate, as the timetable's steering did.
        """
        self._drive_reference = None
        if time_myr + 1e-9 < MANTLE_HANDOVER_MYR:
            return
        plate_id = self.state.plate_id
        torque, drag = self._mantle_torques(plate_id)
        area = np.bincount(plate_id.reshape(-1).astype(np.int64),
                           weights=self.grid.cell_area_km2.reshape(-1),
                           minlength=self.cfg.n_plates)
        groups = [np.flatnonzero(self.plate_group_id == group_id)
                  for group_id in np.unique(self.plate_group_id)]
        drives = [self._driven_rotation(torque, drag, members)
                  for members in groups]
        strength = np.array([float(np.linalg.norm(drive)) for drive in drives])
        reference = float(np.median(strength))
        if reference <= 1e-12:
            return
        self._drive_reference = reference
        self._drive_torques = (torque, drag)
        blend = 1.0 - (1.0 - float(np.clip(
            self.cfg.motion_reorientation, 0.0, 1.0))) ** (dt_myr / 5.0)
        for members, drive, driven in zip(groups, drives, strength):
            if driven <= 1e-12:
                continue
            # A block made only of plates the author set on a course keeps it
            # until it welds to one the mantle drives.
            if len(self.course_plates) and np.all(np.isin(members, self.course_plates)):
                continue
            target = drive / driven * self._base_speed(members, area) \
                * float(np.clip(driven / reference, *MANTLE_SPEED_RANGE))
            current = np.mean(self.plate_euler_xyz[members]
                              * self.plate_speed_deg_myr[members, None], axis=0)
            mixed = (1.0 - blend) * current + blend * target
            speed = float(np.linalg.norm(mixed))
            if speed < 1e-9:
                self.plate_speed_deg_myr[members] = 0.0
                continue
            self.plate_euler_xyz[members] = mixed / speed
            self.plate_speed_deg_myr[members] = speed

    def _base_speed(self, members: np.ndarray, area: np.ndarray) -> float:
        own = area[members]
        if float(own.sum()) <= 0.0:
            return float(np.mean(self.plate_base_speed[members]))
        return float(np.average(self.plate_base_speed[members], weights=own))

    def _mantle_rifts(self, plate_id: np.ndarray, crust_kind: np.ndarray,
                      time_myr: float) -> List[tuple]:
        """The welded blocks the mantle is pulling apart along their last suture.

        Each side of the last weld is driven on its own, as if the suture had
        already given; where the two would move apart faster than
        ``MANTLE_RIFT_OPENING_DEG_MYR`` the suture does give, or at any rate
        at all under a plume head that has just arrived. Nothing times
        this: a supercontinent rifts when the upwelling its own insulation
        built beneath it is strong enough, and a block gathered over a
        downwelling is pulled together, not apart.
        """
        reference = getattr(self, "_drive_reference", None)
        hits, self._head_hits = self._head_hits, set()
        if reference is None:
            return []
        torque, drag = self._drive_torques
        g = self.grid
        area = g.cell_area_km2
        crust = crust_kind == CONTINENTAL
        cells_area = np.bincount(plate_id.reshape(-1).astype(np.int64),
                                 weights=area.reshape(-1),
                                 minlength=self.cfg.n_plates)
        ready = []
        for group_id in np.unique(self.plate_group_id):
            group_id = int(group_id)
            history = self._group_history.get(group_id)
            if history is None:
                continue
            if time_myr - self._welded_at.get(group_id, -np.inf) \
                    < MANTLE_RIFT_HOLD_MYR - 1e-9:
                continue
            members = np.flatnonzero(self.plate_group_id == group_id)
            base = self._base_speed(members, cells_area)
            sides = []
            for piece in (np.asarray(history[0]), np.asarray(history[1])):
                own = crust & np.isin(plate_id, piece)
                if not own.any():
                    own = np.isin(plate_id, piece)
                if not own.any():
                    break
                centre = _unit(np.sum(g.xyz[own] * area[own][:, None], axis=0))
                drive = self._driven_rotation(torque, drag, piece)
                sides.append((centre, drive / reference * base))
            if len(sides) < 2:
                continue
            (first, spin_a), (second, spin_b) = sides
            closeness = float(np.clip(first.dot(second), -1.0, 1.0))
            separation = max(float(np.sqrt(1.0 - closeness ** 2)), 1e-6)
            opening = -(float(np.cross(spin_a, first).dot(second))
                        + float(first.dot(np.cross(spin_b, second)))) / separation
            # A plume head arriving under the block heats and thins it: then
            # any pull apart is enough. The Central Atlantic, Karoo-Ferrar and
            # Parana-Etendeka basalts each erupted as Pangaea split along the
            # line they flooded (White and McKenzie 1989; Courtillot et al.
            # 1999).
            needed = 0.0 if group_id in hits else MANTLE_RIFT_OPENING_DEG_MYR
            if opening > 0.0 and opening + 1e-12 >= needed:
                ready.append((group_id, 0.0))
                self._plume_rifts += int(group_id in hits)
        return ready

    def _apply_sutures(self, dt_myr: float = 0.0,
                       plate_id: Optional[np.ndarray] = None) -> None:
        """Weld plates once a continental suture has held long enough.

        A pair in contact runs a clock; a pair that parts loses it. Only a
        pair whose clock has reached ``collision_weld_myr`` is welded, so the
        shortening a real collision does happens before the two stop. Only a
        group that has just gained a member is given a new motion: the
        members of every other group already share one.
        """
        # A pair whose front is shorter than a suture has only touched: its
        # clock stops and starts again, as a pair that parted does.
        current = {pair for pair, km in self._suture_contact_km.items()
                   if km + 1e-9 >= self.cfg.weld_min_contact_km}
        clock = self._collision_clock
        for pair in list(clock):
            if pair not in current:
                del clock[pair]
        welded = []
        for pair in sorted(current):
            clock[pair] = clock.get(pair, 0.0) + float(dt_myr)
            if clock[pair] + 1e-9 >= self.cfg.collision_weld_myr:
                welded.append(pair)
        joined = set()
        for first, second in welded:
            group_a = int(self.plate_group_id[first])
            group_b = int(self.plate_group_id[second])
            if group_a == group_b:
                continue
            keep, replace = sorted((group_a, group_b))
            # A group's id is its lowest plate. Remember what the weld joined,
            # and what each side had been joined from, so a rift can undo
            # the welds in the reverse of the order they were made.
            self._group_history[keep] = (
                tuple(np.flatnonzero(self.plate_group_id == keep).tolist()),
                tuple(np.flatnonzero(self.plate_group_id == replace).tolist()),
                self._group_history.get(keep),
                self._group_history.pop(replace, None))
            self.plate_group_id[self.plate_group_id == replace] = keep
            if self.mantle is not None:
                self._welded_at.pop(replace, None)
                self._welded_at[keep] = float(self.state.time_myr + dt_myr)
            joined.discard(replace)
            joined.add(keep)
        if joined:
            self._synchronise_plate_groups(plate_id, joined)

    def _rift_supercontinents(self, dt_myr: float, plate_id: np.ndarray,
                              crust_kind: np.ndarray, time_myr: float) -> None:
        """Break a long-lived supercontinent along its sutures.

        Welding never came undone, so once the reassembly had gathered every
        block into one group the continents stopped moving relative to each
        other for the rest of the run -- and for every frame of a look-ahead
        beyond it. A group that has held ``supercontinent_share`` of the
        continental crust for ``supercontinent_tenure_myr`` splits in two
        along the last suture that joined it: the two sides of that weld
        become groups again, each keeping the welds it had, and a side that
        still holds the share splits at its own last suture on the next step,
        so the breakup runs on, youngest suture first, until no piece holds
        it -- the way Pangaea came apart over tens of millions of years rather
        than at once. The seam is an
        old suture because a group's plate boundaries are its sutures. Each
        side sets off away from the group's middle and from the other, which
        is how the model's first breakup is laid out (``_plate_motions``);
        the steering that summons a new assembly waits as long after this
        breakup as it waited after the first, and aims at the far side of the
        planet from the continent that broke.
        """
        if self.cfg.supercontinent_tenure_myr <= 0.0:
            return
        g = self.grid
        area = g.cell_area_km2
        crust = crust_kind == CONTINENTAL
        total = float(area[crust].sum())
        if self.mantle is not None:
            # The mantle decides (``_mantle_rifts``); no clock does.
            ready = self._mantle_rifts(plate_id, crust_kind, time_myr) \
                if total > 0.0 else []
        else:
            tenure = self.cfg.supercontinent_tenure_myr
            if total <= 0.0:
                return
            held = {}
            for group_id in np.unique(self.plate_group_id):
                members = np.flatnonzero(self.plate_group_id == group_id)
                if len(members) < 2:
                    continue
                share = float(area[crust & np.isin(plate_id, members)].sum()) / total
                if share + 1e-9 >= self.cfg.supercontinent_share:
                    held[int(group_id)] = self._group_tenure.get(
                        int(group_id), 0.0) + float(dt_myr)
            self._group_tenure = held
            ready = [(group_id, age) for group_id, age in sorted(held.items())
                     if age + 1e-9 >= tenure]
        for group_id, age in ready:
            members = np.flatnonzero(self.plate_group_id == group_id)
            history = self._group_history.pop(group_id, None)
            self._group_tenure.pop(group_id, None)
            # Undo the last weld, not every weld. A supercontinent does not
            # shatter into the blocks it was made of: Pangaea split first
            # into Laurasia and Gondwana, along one of the youngest of its
            # sutures, and each half kept its own older ones. Dissolving the
            # whole group instead was measured (A-10b): the era a world is
            # built from moved to the shattered end of the run in five seeds
            # of twelve and past 320 Myr in three more, with a median of 6.5
            # landmasses.
            if history is not None:
                pieces = [np.asarray(history[0]), np.asarray(history[1])]
                below = [history[2], history[3]]
            else:
                pieces = [np.asarray([index]) for index in members]
                below = [None] * len(pieces)
            carried = crust & np.isin(plate_id, members)
            if not carried.any():
                carried = np.isin(plate_id, members)
            centre = _unit(np.sum(g.xyz[carried] * area[carried][:, None],
                                  axis=0))
            radius = max(float(np.max(np.arccos(np.clip(
                g.xyz[carried] @ centre, -1.0, 1.0)))), 1e-6)
            rng = np.random.default_rng(
                [self.cfg.seed, 5807, self._supercontinent_rifts])
            points = []
            for piece in pieces:
                own = crust & np.isin(plate_id, piece)
                if not own.any():
                    own = np.isin(plate_id, piece)
                point = (np.sum(g.xyz[own] * area[own][:, None], axis=0)
                         if own.any() else np.sum(self.plate_seed_xyz[piece], axis=0))
                points.append(_unit(point))
            for position, piece in enumerate(pieces):
                point = points[position]
                offset = float(np.arccos(np.clip(point.dot(centre), -1.0, 1.0)))
                desired = point * float(point.dot(centre)) - centre
                if np.linalg.norm(desired) > 1e-8:
                    desired = _unit(desired)
                spread = np.zeros(3)
                for other_position, other in enumerate(points):
                    if other_position == position:
                        continue
                    separation = float(np.arccos(
                        np.clip(point.dot(other), -1.0, 1.0)))
                    away = point * float(point.dot(other)) - other
                    if separation < 1e-6 or np.linalg.norm(away) < 1e-8:
                        continue
                    spread = spread + _unit(away) * float(
                        np.exp(-((separation / 0.85) ** 2)))
                if np.linalg.norm(spread) > 1e-8:
                    desired = 0.45 * desired + 0.55 * _unit(spread)
                speed = rng.uniform(self.cfg.plate_speed_min_deg_myr,
                                    self.cfg.plate_speed_max_deg_myr)
                speed *= 0.22 + 0.78 * min(offset / radius, 1.0)
                self.plate_group_id[piece] = int(piece.min())
                if self.mantle is not None:
                    self._welded_at[int(piece.min())] = float(time_myr)
                if below[position] is not None:
                    self._group_history[int(piece.min())] = below[position]
                # A side that still holds the share is still a supercontinent
                # past its tenure, and rifts again at its own last suture on
                # the next step; the breakup goes on until no piece holds it.
                piece_share = float(area[crust & np.isin(plate_id, piece)].sum()) / total
                if len(piece) > 1 and piece_share + 1e-9 >= self.cfg.supercontinent_share:
                    self._group_tenure[int(piece.min())] = age
                if np.linalg.norm(desired) < 1e-8:
                    # A piece at the very middle stays where it is.
                    self.plate_speed_deg_myr[piece] = 0.0
                    continue
                self.plate_euler_xyz[piece] = _unit(
                    np.cross(point, _unit(desired)))
                self.plate_speed_deg_myr[piece] = speed
            for pair in [pair for pair in self._collision_clock
                         if pair[0] in members and pair[1] in members]:
                del self._collision_clock[pair]
            self._supercontinent_rifts += 1
            self._last_rift_myr = float(time_myr)
            self._convergence_from = float(
                time_myr + self.cfg.convergence_start_myr)
            self.assembly_target = -centre

    def _advance_plate_seeds(self, dt_myr: float) -> None:
        angles = np.deg2rad(self.plate_speed_deg_myr * dt_myr)
        self.plate_seed_xyz = _rodrigues(
            self.plate_seed_xyz, self.plate_euler_xyz, angles)
        self.plate_seed_xyz /= np.linalg.norm(
            self.plate_seed_xyz, axis=1, keepdims=True)
        if self.plate_rotation is not None:
            self.plate_rotation = _rotation_matrices(
                self.plate_euler_xyz, angles) @ self.plate_rotation

    def _painted_plates_now(self) -> np.ndarray:
        """Which plate owns each cell, from the painting carried rigidly.

        The generated mosaic is a nearest-seed test, and it is redrawn from
        the seeds every step: the boundary between two seeds is the bisector
        between them, which moves at the average of the two plates' motions
        and never with either. That is acceptable for a mosaic the model laid
        itself. It is not for one the author painted, because the outline
        they drew would be gone in a few steps -- and the alternative,
        standing many seeds in each painted plate, reproduced the painting
        poorly even at the start (measured: see the test file) and then
        decayed the same way.

        So a painted plate is carried as a rigid body. Each plate's rotation
        since the start is composed step by step, and a cell belongs to a
        plate when turning the cell back through that plate's rotation lands
        it inside the plate's painted outline. Reading the outline from the
        original painting every step, rather than from the previous step's
        map, is what stops the boundary drifting by a cell's rounding each
        step. Where two outlines have come to overlap -- one plate has gone
        under the other -- the cell goes to the nearer seed, a choice that is
        the same from step to step because the seeds ride the plates; where
        no outline reaches any more -- two plates have pulled apart -- the
        gap is split between its nearest neighbours, which is the new ocean
        floor the spreading step then writes.
        """
        g = self.grid
        cells = g.h * g.w
        flat = g.xyz.reshape(-1, 3)
        count = self.cfg.n_plates
        claims = np.zeros((cells, count), dtype=bool)
        for index in range(count):
            # Where each cell stood at the start, had it ridden this plate.
            previous = flat @ self.plate_rotation[index]
            lat = np.arcsin(np.clip(previous[:, 2], -1.0, 1.0))
            lon = np.arctan2(previous[:, 1], previous[:, 0])
            row = np.clip(np.floor((np.pi / 2.0 - lat) / np.pi * g.h)
                          .astype(np.int64), 0, g.h - 1)
            col = np.floor((lon + np.pi) / (2.0 * np.pi) * g.w) \
                .astype(np.int64) % g.w
            claims[:, index] = self.painted_plates[row, col] == index
        nearness = flat @ self.plate_seed_xyz.T
        owner = np.argmax(np.where(claims, nearness, -np.inf), axis=1)
        owner = owner.astype(np.int16).reshape(g.h, g.w)
        claimed = claims.any(axis=1).reshape(g.h, g.w)
        if not claimed.all():
            _, nearest = jump_flood_distance(g, claimed, owner)
            owner = np.where(claimed, owner, nearest).astype(np.int16)
        return owner

    def _backward_source_indices(self, plate_id: np.ndarray,
                                 dt_myr: float) -> np.ndarray:
        """Trace every destination cell back along its plate rotation.

        Backward sampling is conservative in area: unlike forward-scattering
        cell centres, it cannot manufacture thousands of one-cell holes inside
        a rigid plate. New crust appears only where boundary kinematics
        explicitly identify a spreading centre.
        """
        flat_plate = plate_id.reshape(-1)
        axes = self.plate_euler_xyz[flat_plate]
        angles = -np.deg2rad(self.plate_speed_deg_myr[flat_plate] * dt_myr)
        previous = _rodrigues(self.grid.xyz.reshape(-1, 3), axes, angles)
        lat = np.arcsin(np.clip(previous[:, 2], -1.0, 1.0))
        lon = np.arctan2(previous[:, 1], previous[:, 0])
        row = np.floor((np.pi / 2.0 - lat) / np.pi * self.grid.h).astype(np.int64)
        col = np.floor((lon + np.pi) / (2.0 * np.pi) * self.grid.w).astype(np.int64)
        row = np.clip(row, 0, self.grid.h - 1)
        col %= self.grid.w
        return row * self.grid.w + col

    def _backward_plate_mask(self, plate_index: int, dt_myr: float):
        """Bilinearly advect one plate's continental mask.

        Returns a fractional coverage score plus the strongest contributing
        source cell for transporting discrete terrane metadata.
        """
        g = self.grid
        axis = np.broadcast_to(
            self.plate_euler_xyz[plate_index], (g.h * g.w, 3))
        angle = np.full(
            g.h * g.w,
            -np.deg2rad(self.plate_speed_deg_myr[plate_index] * dt_myr))
        previous = _rodrigues(g.xyz.reshape(-1, 3), axis, angle)
        lat = np.arcsin(np.clip(previous[:, 2], -1.0, 1.0))
        lon = np.arctan2(previous[:, 1], previous[:, 0])
        yf = (np.pi / 2.0 - lat) / np.pi * g.h - 0.5
        xf = (lon + np.pi) / (2.0 * np.pi) * g.w - 0.5
        y0 = np.floor(yf).astype(np.int64)
        x0 = np.floor(xf).astype(np.int64)
        wy = yf - y0
        wx = xf - x0
        y0 = np.clip(y0, 0, g.h - 1)
        y1 = np.clip(y0 + 1, 0, g.h - 1)
        x0 %= g.w
        x1 = (x0 + 1) % g.w
        indices = np.stack([
            y0 * g.w + x0, y0 * g.w + x1,
            y1 * g.w + x0, y1 * g.w + x1])
        weights = np.stack([
            (1.0 - wy) * (1.0 - wx), (1.0 - wy) * wx,
            wy * (1.0 - wx), wy * wx])
        old_mask = ((self.state.plate_id == plate_index)
                    & (self.state.crust_kind == CONTINENTAL)).reshape(-1)
        contributions = weights * old_mask[indices]
        score = contributions.sum(axis=0).reshape(g.h, g.w)
        strongest = np.argmax(contributions, axis=0)
        source = indices[strongest, np.arange(g.h * g.w)]
        return score, source

    def _match_area(self, score: np.ndarray, target_area_km2: float) -> np.ndarray:
        """Select the strongest transported cells up to a physical area."""
        flat_score = score.reshape(-1)
        order = np.argsort(flat_score, kind="stable")[::-1]
        positive = order[flat_score[order] > 1e-8]
        out = np.zeros(flat_score.shape, dtype=bool)
        if not len(positive) or target_area_km2 <= 0:
            return out.reshape(score.shape)
        area = self.grid.cell_area_km2.reshape(-1)
        cumulative = np.cumsum(area[positive])
        index = min(int(np.searchsorted(cumulative, target_area_km2)),
                    len(positive) - 1)
        count = index + 1
        if index > 0:
            over = abs(float(cumulative[index]) - target_area_km2)
            under = abs(float(cumulative[index - 1]) - target_area_km2)
            if under <= over:
                count = index
        count = max(1, count)
        out[positive[:count]] = True
        return out.reshape(score.shape)

    def _boundary_kinematics(self, plate_id: np.ndarray,
                             crust_kind: np.ndarray,
                             terrane_id: np.ndarray,
                             crust_age_myr: np.ndarray):
        g = self.grid
        neighbours = g.neighbors8(plate_id)
        kind_neighbours = g.neighbors8(crust_kind)
        terrane_neighbours = g.neighbors8(terrane_id)
        age_neighbours = g.neighbors8(crust_age_myr)
        differs = neighbours != plate_id[None, :, :]
        boundary = differs.any(axis=0)
        off_e = np.array([0, 1, 1, 1, 0, -1, -1, -1], dtype=np.float64)
        off_n = np.array([1, 1, 0, -1, -1, -1, 0, 1], dtype=np.float64)
        weights = differs.sum(axis=0).astype(np.float64)
        normal_e = (differs * off_e[:, None, None]).sum(axis=0) \
            / np.maximum(weights, 1.0)
        normal_n = (differs * off_n[:, None, None]).sum(axis=0) \
            / np.maximum(weights, 1.0)
        magnitude = np.hypot(normal_e, normal_n)
        normal_e = np.divide(
            normal_e, magnitude, out=np.zeros_like(normal_e),
            where=magnitude > 1e-9)
        normal_n = np.divide(
            normal_n, magnitude, out=np.zeros_like(normal_n),
            where=magnitude > 1e-9)

        other = np.where(boundary, neighbours[0], plate_id)
        other_kind = np.where(boundary, kind_neighbours[0], crust_kind)
        other_terrane = np.where(boundary, terrane_neighbours[0], terrane_id)
        other_age = np.where(boundary, age_neighbours[0], crust_age_myr)
        for index in range(8):
            choose = boundary & (neighbours[index] != plate_id)
            other = np.where(choose, neighbours[index], other)
            other_kind = np.where(choose, kind_neighbours[index], other_kind)
            other_terrane = np.where(
                choose, terrane_neighbours[index], other_terrane)
            other_age = np.where(choose, age_neighbours[index], other_age)

        east = np.stack(
            [-np.sin(g.lon2d), np.cos(g.lon2d), np.zeros_like(g.lon2d)], axis=-1)
        north = np.stack([
            -np.sin(g.lat2d) * np.cos(g.lon2d),
            -np.sin(g.lat2d) * np.sin(g.lon2d),
            np.cos(g.lat2d)], axis=-1)
        angular = np.deg2rad(self.plate_speed_deg_myr)[:, None] \
            * self.plate_euler_xyz
        velocity = np.cross(angular[plate_id], g.xyz)
        other_velocity = np.cross(angular[np.clip(other, 0, None)], g.xyz)
        relative = other_velocity - velocity
        relative_e = np.einsum("ijk,ijk->ij", relative, east)
        relative_n = np.einsum("ijk,ijk->ij", relative, north)
        relative_magnitude = np.hypot(relative_e, relative_n)
        closing = -(relative_e * normal_e + relative_n * normal_n)
        fraction = closing / np.maximum(relative_magnitude, 1e-9)

        convergent = boundary & (fraction > 0.22)
        divergent = boundary & (fraction < -0.22)
        own_cont = crust_kind == CONTINENTAL
        other_cont = other_kind == CONTINENTAL
        collision = convergent & own_cont & other_cont
        suture = collision & (terrane_id >= 0) & (other_terrane >= 0) \
            & (terrane_id != other_terrane)
        # Where two oceanic plates converge the older, colder, denser slab goes
        # down and the younger side carries the volcanic front. That front is
        # the Aleutians, the Marianas, the Lesser Antilles, the whole of
        # Indonesia -- the archipelagos a reader misses when an ocean has
        # nothing in it. The model had the convergence already and spent it all
        # on a trench.
        ocean_ocean = convergent & ~own_cont & ~other_cont
        arc = ocean_ocean & (crust_age_myr <= other_age)
        # The side that goes down: ocean under a continent, or the older of
        # two oceans. Its edge pulls the plate behind it towards the trench,
        # which is the way the boundary normal points.
        sinking = convergent & ~own_cont & (other_cont | (crust_age_myr > other_age))
        trench_ward = normal_e[..., None] * east + normal_n[..., None] * north
        return {
            # The oceanic side accretes new seafloor; the continental side
            # stretches as a rifted margin and opens only after sustained
            # thinning. Treating both sides as immediate seafloor spreading
            # numerically ate a ring of buoyant crust every time step.
            "spreading": divergent & ~own_cont,
            "rifting": divergent & own_cont & other_cont,
            "subduction": convergent & ~(own_cont & other_cont),
            "arc": arc,
            "collision": collision,
            "suture": suture,
            "other_plate": other,
            "sinking": sinking,
            "trench_ward": trench_ward,
        }

    def _escape_reach_deg(self, labels: np.ndarray, count: int,
                          first: np.ndarray, second: np.ndarray,
                          dt_myr: float) -> np.ndarray:
        """How far each collision's escaping crust may go to find a coast.

        Escape is the indenter pushing a block of the crust ahead of it out
        sideways along strike-slip faults, and the block reaches as far as
        the deforming region does. In a rigid-plastic indentation that region
        spreads about one indenter width beyond each edge of the front
        (Prandtl's slip-line field; Tapponnier & Molnar 1976), and Tapponnier
        et al.'s plasticine experiments (1982) extruded blocks of about the
        same size: India's front is about 2,500 km wide, and Indochina left
        from some fifteen degrees inside Asia. So a collision's reach is its
        front's width, which the step's own convergence gives: the overlap a
        step makes is a strip as deep as the plates closed in that step and
        as long as the front, so its area over the closing distance is the
        front. A front no deeper than a cell is read as a cell deep, which
        only shortens it. ``collision_escape_min_reach_deg`` keeps the
        coast-in-reach every collision had before, and the ceiling,
        ``collision_escape_reach_deg``, is the longest escape on Earth.
        """
        cfg, g = self.cfg, self.grid
        ceiling = float(cfg.collision_escape_reach_deg)
        floor = min(float(cfg.collision_escape_min_reach_deg), ceiling)
        reach = np.full(count, floor, dtype=np.float64)
        if count == 0 or ceiling <= floor:
            return reach
        cells = labels >= 0
        front = labels[cells].astype(np.int64)
        omega = (np.radians(self.plate_speed_deg_myr)[:, None]
                 * self.plate_euler_xyz)
        relative = omega[second[cells]] - omega[first[cells]]
        closing_km = (np.linalg.norm(np.cross(relative, g.xyz[cells]), axis=1)
                      * g.radius_km * float(dt_myr))
        area = g.cell_area_km2[cells]
        total = np.bincount(front, weights=area, minlength=count)
        number = np.maximum(np.bincount(front, minlength=count), 1)
        depth = np.maximum(
            np.bincount(front, weights=closing_km, minlength=count) / number,
            np.sqrt(total / number))
        width_deg = np.degrees(total / np.maximum(depth, 1e-9) / g.radius_km)
        return np.clip(width_deg, floor, ceiling)

    def _transport(self, dt_myr: float):
        state, g = self.state, self.grid
        shape = (g.h, g.w)
        if self.painted_plates is not None:
            plate = self._painted_plates_now()
        else:
            plate = self._held_mosaic()
        source = self._backward_source_indices(plate, dt_myr)

        def sample(array):
            return array.reshape(-1)[source].reshape(shape).copy()

        kind = sample(state.crust_kind).astype(np.uint8)
        terrane = sample(state.terrane_id).astype(np.int16)
        age = (sample(state.crust_age_myr) + dt_myr).astype(np.float32)
        thick = sample(state.crust_thickness_km).astype(np.float32)
        rift_progress = sample(state.rift_progress).astype(np.float32)
        elevation = sample(state.elevation_m).astype(np.float32)
        event = sample(state.last_event).astype(np.uint8)
        event_age = sample(state.last_event_myr).astype(np.float32)
        # The crust's record (``RECORD_FIELDS``) rides with it as the rest of
        # its state does, and is wiped wherever the crust is made anew.
        origin = state.record()
        record = {name: _cells(origin[name])[source].reshape(origin[name].shape)
                  for name in RECORD_FIELDS}

        # A destination plate may backtrace across an old plate boundary. What
        # that must not do is duplicate the neighbouring plate's *continent*
        # into the new domain, so continental crust caught this way is dropped
        # and the per-plate pass below re-establishes it where it truly went.
        #
        # Seafloor caught the same way used to be dropped too, and that quietly
        # made island arcs impossible. A plate boundary is a Voronoi edge
        # between seeds that rotate, so it sweeps across one plate's material
        # at a couple of cells per step -- and every arc lives inside that
        # band. Anything the ocean built was therefore reset to seven-kilometre
        # crust at minus 1,750 m within a step or two of being built, which is
        # why raising arc growth rates alone changed nothing measurable. When
        # the boundary moves over seafloor, what changed is the label, not the
        # rock: the crust keeps the age and thickness it has. Fresh crust is
        # still made only at a spreading centre, which the explicit branch
        # below writes.
        carried_by_plate = sample(state.plate_id) == plate
        # Seafloor the boundary merely swept over keeps its own crust; only the
        # plate it answers to has changed.
        dropped = ~carried_by_plate & (sample(state.crust_kind) == CONTINENTAL)
        kind[~carried_by_plate] = OCEANIC
        terrane[~carried_by_plate] = -1
        rift_progress[~carried_by_plate] = 0.0
        age[dropped] = 0.0
        thick[dropped] = 7.0
        elevation[dropped] = -1750.0
        _clear_record(record, dropped)

        # Transport continental crust with the plate that actually carried it,
        # not with whichever Voronoi cell happens to claim the destination
        # after the seeds move.  Each plate is inverse-sampled independently;
        # overlaps are therefore observable continental collisions instead of
        # one plate silently erasing the other's continent.
        continental_arrivals = np.zeros(shape, dtype=np.int16)
        continental_thickness = np.zeros(shape, dtype=np.float32)
        continental_confidence = np.zeros(shape, dtype=np.float32)
        arrival_plate_min = np.full(shape, self.cfg.n_plates, dtype=np.int16)
        arrival_plate_max = np.full(shape, -1, dtype=np.int16)
        best_thickness = np.full(shape, -1.0, dtype=np.float32)
        terrane_min = np.full(shape, self.cfg.n_terranes + 1, dtype=np.int16)
        terrane_max = np.full(shape, -1, dtype=np.int16)
        for plate_index in range(self.cfg.n_plates):
            old_carrier = ((state.plate_id == plate_index)
                           & (state.crust_kind == CONTINENTAL))
            target_area = float(g.cell_area_km2[old_carrier].sum())
            carrier_score, carrier_source = self._backward_plate_mask(
                plate_index, dt_myr)
            continental_confidence = np.maximum(
                continental_confidence, carrier_score.astype(np.float32))
            valid = self._match_area(carrier_score, target_area)
            if not valid.any():
                continue
            candidate_thickness = state.crust_thickness_km.reshape(-1)[
                carrier_source].reshape(shape)
            candidate_terrane = state.terrane_id.reshape(-1)[
                carrier_source].reshape(shape)
            continental_arrivals += valid.astype(np.int16)
            continental_thickness += np.where(
                valid, candidate_thickness, 0.0).astype(np.float32)
            arrival_plate_min = np.where(
                valid, np.minimum(arrival_plate_min, plate_index),
                arrival_plate_min)
            arrival_plate_max = np.where(
                valid, np.maximum(arrival_plate_max, plate_index),
                arrival_plate_max)
            terrane_min = np.where(
                valid, np.minimum(terrane_min, candidate_terrane), terrane_min)
            terrane_max = np.where(
                valid, np.maximum(terrane_max, candidate_terrane), terrane_max)
            wins = valid & (candidate_thickness > best_thickness)
            if not wins.any():
                continue
            kind[wins] = CONTINENTAL
            plate[wins] = plate_index
            terrane[wins] = candidate_terrane[wins]
            age[wins] = (state.crust_age_myr.reshape(-1)[carrier_source]
                         .reshape(shape)[wins] + dt_myr)
            thick[wins] = candidate_thickness[wins]
            rift_progress[wins] = state.rift_progress.reshape(-1)[
                carrier_source].reshape(shape)[wins]
            elevation[wins] = state.elevation_m.reshape(-1)[
                carrier_source].reshape(shape)[wins]
            event[wins] = state.last_event.reshape(-1)[
                carrier_source].reshape(shape)[wins]
            event_age[wins] = state.last_event_myr.reshape(-1)[
                carrier_source].reshape(shape)[wins]
            won = np.flatnonzero(wins.reshape(-1))
            _carry_record(record, won, origin, carrier_source.reshape(-1)[won])
            best_thickness[wins] = candidate_thickness[wins]

        motion = self._boundary_kinematics(plate, kind, terrane, age)
        if self.mantle is not None:
            # Where slabs went down this step, for the mantle and for the
            # next step's pull.
            self._sinking = motion["sinking"].reshape(-1)
            self._slab_pull = np.where(
                self._sinking[:, None], motion["trench_ward"].reshape(-1, 3), 0.0)
        spreading = motion["spreading"]
        rifting = motion["rifting"]
        subduction = motion["subduction"]
        arc = motion["arc"]
        collision = motion["collision"] | (continental_arrivals >= 2)
        suture = motion["suture"] | (
            (continental_arrivals >= 2) & (terrane_min != terrane_max))
        multiple_arrivals = continental_arrivals >= 2
        thick[multiple_arrivals] = np.clip(
            continental_thickness[multiple_arrivals], 30.0, 96.0)
        # How long each pair's front is, in km: a cell's width for every
        # overlap cell, half of it for every suture cell on a plate boundary
        # (the boundary is drawn on both sides of the line).
        count = self.cfg.n_plates
        width = np.sqrt(g.cell_area_km2)
        contact = np.zeros(count * count, dtype=np.float64)
        for own, other, share, cells in (
                (plate, motion["other_plate"], 0.5, motion["suture"]),
                (arrival_plate_min, arrival_plate_max, 1.0, multiple_arrivals)):
            first = own[cells].astype(np.int64)
            second = other[cells].astype(np.int64)
            real = first != second
            low = np.minimum(first, second)[real]
            high = np.maximum(first, second)[real]
            np.add.at(contact, low * count + high, share * width[cells][real])
        self._suture_contact_km = {
            (int(key) // count, int(key) % count): float(contact[key])
            for key in np.flatnonzero(contact)}

        rift_progress = np.where(
            rifting,
            np.clip(rift_progress + dt_myr / self.cfg.rift_opening_myr,
                    0.0, 1.5),
            np.maximum(0.0, rift_progress - dt_myr / 180.0))
        # Extension thins crust, and until now the model had no way to say so.
        # Each plate's continental area is conserved exactly, so two plates
        # pulling apart stretched the ground between them for ever instead of
        # thinning it until it broke. At the resolution Studio actually runs,
        # that left a supercontinent's blocks joined by threads one cell wide
        # for four hundred million years: fingers of land with open sea on both
        # sides, still counted and still rendered as a single landmass, because
        # the raster never let go of them. Real crust thins -- the Iberian
        # margin is hyper-extended below ten kilometres before the first
        # seafloor appears beside it. Thickness rides with the plate, so unlike
        # the progress counter this accumulates across every sweep of the
        # boundary rather than starting again each time.
        thick[rifting] = np.maximum(
            7.0, thick[rifting]
            - dt_myr * self.cfg.rift_thinning_km_per_myr).astype(np.float32)
        hyper_extended = (kind == CONTINENTAL) & (
            thick <= self.cfg.rift_breakup_thickness_km)
        opened_rift = (rifting & (rift_progress >= 1.0)) | hyper_extended
        new_ocean = spreading | opened_rift
        kind[new_ocean] = OCEANIC
        terrane[new_ocean] = -1
        age[new_ocean] = 0.0
        thick[new_ocean] = 7.0
        rift_progress[new_ocean] = 0.0
        _clear_record(record, new_ocean)

        # --- crust the ocean builds for itself ---------------------------
        #
        # Everything above only moves the crust the history started with, so
        # the only land a world could ever show was the supercontinent, cut
        # into however many pieces the mosaic allowed. An ocean had no way to
        # contain anything. The two processes that fill a real one are both
        # already implied by the state this model carries.
        #
        # An arc is a line of volcanoes standing on the plate that overrides,
        # and it is a *line of volcanoes*: the vents are a couple of hundred
        # kilometres apart, and the ground between them stays under water.
        # Growing the whole front evenly builds a wall and reads as a wall, so
        # the pile follows a ridged field along the arc and the crust beneath
        # thickens more evenly, which is also what arcs do -- the Aleutians are
        # islands on a continuous bank.
        arc = arc & (kind == OCEANIC) & ~new_ocean
        vents = 0.5 + 0.5 * self.noise.ridged(
            g.xyz, 4, self.cfg.arc_segment_scale, 2.0, 0.5, offset=331.0)
        thick[arc] = np.minimum(
            self.cfg.arc_mature_thickness_km,
            thick[arc] + dt_myr * self.cfg.arc_thickening_km_per_myr
            * (0.5 + 0.5 * vents[arc])).astype(np.float32)
        arc_rise = np.zeros(shape, dtype=np.float32)
        arc_rise[arc] = (dt_myr * self.cfg.arc_growth_m_per_myr
                         * vents[arc] ** 2)

        # A plume is fixed while the plate above it is not, so the edifice this
        # step builds is carried off before the next one is built beside it.
        # The chain is the transport model, not a drawing of a chain.
        plume_built = self._plume_volcanism(
            dt_myr, kind, elevation, thick, plate,
            float(state.time_myr + dt_myr))

        # Arc and plume crust that reaches the thickness of continental crust
        # *is* continental crust -- this is where most of Earth's was made, and
        # it is why a continent grows by collecting arcs and plateaus along its
        # edge. Giving it its own terrane is what lets it suture rather than
        # vanish into whatever it runs into.
        juvenile = (kind == OCEANIC) & (thick >= self.cfg.arc_maturity_km)
        kind[juvenile] = CONTINENTAL
        terrane[juvenile] = np.int16(self.cfg.n_terranes)

        # --- collision: crust that will not go away ------------------------
        #
        # Everything a collision does above happens on the cells the two
        # continents overlap on. Conserve the crust's volume instead of its
        # cell count: the thickening keeps its share, and what it does not
        # hold is squeezed out into the sea beside the collision zone,
        # nearest first, so two continents that meet bulge where they meet
        # instead of passing into each other. The fill is bounded twice -- by
        # the volume that escaped, and by the footprint the overlap lost -- so
        # it can restore what the collision took and never invent crust
        # beyond it. Each collision is its own budget and reaches as far as
        # its own front allows (see ``_escape_reach_deg``).
        extruded = np.zeros(shape, dtype=bool)
        escape = float(np.clip(self.cfg.collision_escape_share, 0.0, 1.0))
        if escape > 0.0 and multiple_arrivals.any():
            arrivals = np.maximum(continental_arrivals, 1).astype(np.float32)
            stacked = continental_thickness
            mean_arrival = stacked / arrivals
            squeezed = mean_arrival + (1.0 - escape) * (stacked - mean_arrival)
            unsqueezed = thick.copy()
            thick[multiple_arrivals] = np.clip(
                squeezed[multiple_arrivals], 30.0, 96.0).astype(np.float32)
            cell_area = g.cell_area_km2
            excess = np.maximum(stacked - thick, 0.0) * cell_area
            escape_thickness = np.zeros(shape, dtype=np.float32)
            # One collision is the front between one pair of plates, as the
            # weld clock counts it.
            pairs, front_of = np.unique(
                arrival_plate_min[multiple_arrivals].astype(np.int64)
                * self.cfg.n_plates + arrival_plate_max[multiple_arrivals],
                return_inverse=True)
            fronts = len(pairs)
            labels = np.full(shape, -1, dtype=np.int64)
            labels[multiple_arrivals] = front_of.reshape(-1)
            reach_km = self._escape_reach_deg(
                labels, fronts, arrival_plate_min, arrival_plate_max,
                dt_myr) * (np.pi / 180.0) * g.radius_km
            continental_now = kind == CONTINENTAL
            open_sea = (~continental_now & ~new_ocean & ~arc
                        & g.neighbors8(continental_now).any(axis=0))
            distance_km = nearest = None
            if np.any(reach_km > 0.0) and open_sea.any():
                distance_km, nearest = jump_flood_distance(
                    g, multiple_arrivals, labels)
            for front in range(fronts):
                cells = labels == front
                if not cells.any():
                    continue
                excess_volume = float(excess[cells].sum())
                lost_area = float(np.sum(
                    (arrivals[cells] - 1.0) * cell_area[cells]))
                thickness = float(np.clip(np.mean(mean_arrival[cells]),
                                          24.0, 48.0))
                budget_area = min(lost_area, excess_volume / thickness)
                placed = 0.0
                if budget_area > 0.0 and reach_km[front] > 0.0 \
                        and distance_km is not None:
                    candidate = (open_sea & ~extruded & (nearest == front)
                                 & (distance_km <= reach_km[front]))
                    if candidate.any():
                        flat = np.flatnonzero(candidate.reshape(-1))
                        order = flat[np.argsort(
                            distance_km.reshape(-1)[flat], kind="stable")]
                        cumulative = np.cumsum(cell_area.reshape(-1)[order])
                        count = min(int(np.searchsorted(cumulative, budget_area)),
                                    len(order))
                        if count < len(order):
                            over = abs(float(cumulative[count]) - budget_area)
                            under = abs(float(cumulative[count - 1]) - budget_area) \
                                if count else budget_area
                            if over < under:
                                count += 1
                        if count > 0:
                            extruded.reshape(-1)[order[:count]] = True
                            escape_thickness.reshape(-1)[order[:count]] = thickness
                            placed = float(cumulative[count - 1]) * thickness
                # What found no coast stays where it is, as thickening. The
                # overlap gave up the escaping share before anyone looked for
                # somewhere to put it, so a collision far inside a continent
                # -- beyond the reach of any sea, which is where most of a
                # supercontinent's collisions are -- lost that share outright:
                # measured over twelve seeds, 18% (median, up to 39%) of the
                # escaping crust vanished, in a model whose premise is that
                # continental crust cannot. On Earth, most of the shortening
                # far from any free face went into Tibet's crust, which is
                # twice the usual thickness. The ceiling on shortened crust
                # below still applies.
                if excess_volume > 0.0:
                    stayed = 1.0 - min(1.0, placed / excess_volume)
                    if stayed > 0.0:
                        # Only the share that was placed leaves the overlap.
                        thick[cells] = np.clip(
                            unsqueezed[cells] - (1.0 - stayed)
                            * (stacked[cells] - squeezed[cells]),
                            30.0, 96.0).astype(np.float32)
            if extruded.any():
                # The new crust belongs to the continent it was squeezed out
                # of: take plate, terrane and age from a continental neighbour.
                n_kind = g.neighbors8(kind)
                n_plate = g.neighbors8(plate)
                pick = np.argmax(
                    np.where(n_kind == CONTINENTAL, n_plate + 1, 0), axis=0)
                take = lambda stack: np.take_along_axis(  # noqa: E731
                    stack, pick[None], axis=0)[0]
                kind[extruded] = CONTINENTAL
                # Its record too: it is the neighbour's crust, squeezed out.
                squeezed_out = np.flatnonzero(extruded.reshape(-1))
                neighbour = take(g.neighbors8(
                    np.arange(g.h * g.w).reshape(shape))).reshape(-1)
                _carry_record(record, squeezed_out,
                              {name: value.copy() for name, value in record.items()},
                              neighbour[squeezed_out])
                plate[extruded] = take(n_plate)[extruded]
                terrane[extruded] = take(g.neighbors8(terrane))[extruded]
                age[extruded] = take(g.neighbors8(age))[extruded]
                thick[extruded] = escape_thickness[extruded]
                rift_progress[extruded] = 0.0
                # A young belt standing a little proud of the crust it left.
                elevation[extruded] = (
                    240.0 + (escape_thickness[extruded] - 34.0) * 62.0 + 220.0)
                collision = collision | extruded

        # Remove only the low-confidence fringe introduced by raster
        # resampling. The physical continental inventory may shrink where a
        # rift actually opens or two continents overlap, and it grows where an
        # arc matures, but it must not grow by a fraction of a grid cell on
        # every plate at every time step.
        previous_area = float(
            g.cell_area_km2[state.crust_kind == CONTINENTAL].sum())
        target_area = max(
            0.0, previous_area - float(g.cell_area_km2[opened_rift].sum())
            + float(g.cell_area_km2[juvenile].sum()))
        continental_now = kind == CONTINENTAL
        current_area = float(g.cell_area_km2[continental_now].sum())
        if current_area > target_area:
            # Judge a cell's confidence against its own neighbourhood rather
            # than against the planet.
            #
            # Bilinear advection spreads a body's coverage across the cells it
            # lands between, so *every* cell of a small island scores low while
            # only the fringe of a continent does. Sorting the whole world by
            # raw confidence therefore ate islands first and continents never,
            # and an island that survived one step had eighty more to survive:
            # this is why a deep-time ocean came out empty no matter how the
            # history was set up. Dividing by the strongest score within a few
            # hundred kilometres asks the question that was meant -- is this
            # cell the ragged edge of something, or is it the thing itself?
            local = continental_confidence.copy()
            for _ in range(3):
                local = np.maximum(local, g.neighbors8(local).max(axis=0))
            relative = continental_confidence / np.maximum(local, 1e-6)
            removable = continental_now & ~collision & ~suture & ~juvenile
            indices = np.flatnonzero(removable.reshape(-1))
            order = indices[np.argsort(
                relative.reshape(-1)[indices], kind="stable")]
            area = g.cell_area_km2.reshape(-1)
            excess = current_area - target_area
            cumulative = np.cumsum(area[order])
            count = min(int(np.searchsorted(cumulative, excess)), len(order))
            # Stop one cell short of the target every step and the shortfall is
            # always in the same direction, so a hundred steps of it add a
            # continent's worth of crust nobody asked for. Take whichever of
            # the two neighbouring counts lands closer, the way the per-plate
            # area match already does, so the error alternates instead of
            # accumulating.
            if count < len(order):
                over = abs(float(cumulative[count]) - excess)
                under = abs(float(cumulative[count - 1]) - excess) \
                    if count else excess
                if over < under:
                    count += 1
            if count > 0:
                remove = order[:count]
                kind.reshape(-1)[remove] = OCEANIC
                terrane.reshape(-1)[remove] = -1
                age.reshape(-1)[remove] = 0.0
                thick.reshape(-1)[remove] = 7.0
                rift_progress.reshape(-1)[remove] = 0.0
                elevation.reshape(-1)[remove] = -1750.0
                removed = np.zeros(g.h * g.w, dtype=bool)
                removed[remove] = True
                _clear_record(record, removed.reshape(shape))

        event[spreading] = EVENT_SPREADING
        event[rifting] = EVENT_RIFTING
        event[subduction] = EVENT_SUBDUCTION
        event[plume_built] = EVENT_HOTSPOT
        event[arc] = EVENT_ARC
        event[collision] = EVENT_COLLISION
        event[suture] = EVENT_SUTURE
        active = (spreading | rifting | subduction | collision
                  | arc | plume_built)
        event_age[active] = float(state.time_myr + dt_myr)
        # Two and a half steps' quiet still reads as one episode.
        _record_events(record, active | suture, event,
                       float(state.time_myr + dt_myr), 2.5 * self.cfg.step_myr)

        # Continental shortening thickens but does not delete buoyant crust.
        thick[collision] = np.minimum(78.0, thick[collision] + dt_myr * 0.42)
        # Thick oceanic crust floats, and that is the only reason an island arc
        # or an oceanic plateau is still there thirty million years after the
        # volcano stopped. Erosion in this model pulls every cell towards the
        # height its crust can support, so without the buoyancy term a new
        # island sank back into the abyssal plain within three time steps and
        # nothing volcanic ever reached a saved era. Airy again: crust above
        # the 7 km norm stands about 190 m higher per kilometre of it.
        ocean_base = (-2500.0 - 155.0 * np.sqrt(np.clip(age, 0.0, 220.0))
                      + np.maximum(thick - 7.0, 0.0) * 185.0)
        continent_base = 240.0 + (thick - 34.0) * 62.0
        base = np.where(kind == CONTINENTAL, continent_base, ocean_base)
        elevation[spreading] = -1750.0
        elevation[rifting] -= dt_myr * (20.0 + 120.0 * rift_progress[rifting])
        elevation[opened_rift] = -1100.0
        ocean_subduction = subduction & (kind == OCEANIC) & ~arc
        continent_subduction = subduction & (kind == CONTINENTAL)
        elevation[ocean_subduction] -= 700.0
        elevation[continent_subduction] += 460.0
        elevation += arc_rise
        elevation[collision] += 580.0 + dt_myr * 35.0
        elevation[suture] += 320.0

        erosion = np.clip(
            self.cfg.erosion_fraction_per_10myr * dt_myr / 10.0, 0.0, 0.45)
        elevation += (base - elevation) * erosion
        oceanic = kind == OCEANIC
        elevation[oceanic] = np.minimum(
            elevation[oceanic], self.cfg.oceanic_summit_m)
        # A sub-cell plume lands on one cell; despike before this step's
        # smoothing can spread it into a radial bump.
        from .dem_despike import despike
        elevation = despike(elevation)
        smoothed = g.smooth(elevation, passes=1, weight=0.5)
        stable = ~active
        elevation = np.where(
            stable,
            elevation * (1.0 - self.cfg.crust_diffusion)
            + smoothed * self.cfg.crust_diffusion,
            elevation)
        return {
            "plate_id": plate,
            "crust_kind": kind,
            "terrane_id": terrane,
            "crust_age_myr": age,
            "crust_thickness_km": thick,
            "rift_progress": rift_progress.astype(np.float32),
            "elevation_m": elevation.astype(np.float32),
            "last_event": event,
            "last_event_myr": event_age,
            **record,
        }, {
            "seafloor_spreading": int(spreading.sum()),
            "continental_rifting": int(rifting.sum()),
            "opened_rift": int(opened_rift.sum()),
            "subduction": int(subduction.sum()),
            "island_arc": int(arc.sum()),
            "hotspot_volcanism": int(plume_built.sum()),
            "juvenile_crust": int(juvenile.sum()),
            "continental_collision": int(collision.sum()),
            "continental_escape": int(extruded.sum()),
            "terrane_suture": int(suture.sum()),
        }

    def _climate(self, time_myr: float, elevation_m: np.ndarray,
                 sea_level_m: float = 0.0, glacial: bool = False,
                 fresh_rock: Optional[np.ndarray] = None):
        cfg, g = self.cfg, self.grid
        if sea_level_m:
            elevation_m = elevation_m - np.float32(sea_level_m)
        orbit = milankovitch_state(cfg, time_myr)
        # A moon's tilt swings as its node turns, and the node turns at the
        # pace of the orbit the tide has moved it to (``host_swing_phase``).
        phase = host_swing_phase(cfg, time_myr) if cfg.milankovitch_enabled else None
        if phase is not None:
            orbit = dataclasses.replace(orbit, obliquity_deg=float(
                cfg.obliquity_mean_deg + cfg.obliquity_amplitude_deg
                * np.sin(phase + _seed_phase(int(cfg.seed), 11))))
        self._last_orbital_state = orbit.to_dict()
        progress = np.clip(time_myr / max(cfg.duration_myr, 1e-9), 0.0, 1.0)
        co2 = cfg.co2_start_ppm * (cfg.co2_end_ppm / cfg.co2_start_ppm) ** progress
        fixed = cfg.illumination_mode == "fixed"
        # A star that stands still has a night side, not poles: its glacial
        # history is the cold end of the proxy below, as before.
        glacial = glacial and not fixed
        latitude = np.abs(g.lat2d_deg)
        if fixed:
            # A star that never moves warms the point beneath it, not a band
            # of latitude: the same 30 to -12 degree span, laid out by the
            # star's fixed height. The square root of the beam's projection
            # follows the finished-world climate's own fixed-light profile
            # (its annual temperature against the star's angle; see
            # docs/scientific-evidence/fixed-light-cycles-2026-10-15), and the
            # whole night side sits at the cold end, where ice can gather.
            beam = fixed_stellar_insolation(
                g.lat2d, g.lon2d, cfg.substellar_lat_deg,
                cfg.substellar_lon_deg, 1.0)
            pattern = 30.0 - 42.0 * (1.0 - np.sqrt(beam))
        else:
            pattern = 30.0 - 42.0 * np.sin(np.deg2rad(latitude)) ** 1.35
        # A slow rotator's Hadley cells carry more heat poleward: the
        # contrast round the planet's mean falls (``SLOW_CONTRAST_CUT``).
        # The host's terms where the tide has moved the orbit to by now.
        host = host_orbit_terms(cfg, time_myr)
        slow = 0.0 if fixed else float(smoothstep(*SLOW_DAY_HOURS, host["day_hours"]))
        if slow > 0.0:
            mean = float(np.average(pattern, weights=g.cell_area_km2))
            pattern = mean + (pattern - mean) * (1.0 - SLOW_CONTRAST_CUT * slow)
        temperature = pattern.copy()

        # Luminosity, orbital distance, and eccentricity now change the heat
        # budget rather than cancelling during normalisation. Obliquity changes
        # the annual latitudinal distribution while leaving the global energy
        # conserved. Precession is retained as a seasonal diagnostic; it does
        # not spuriously alter the annual-mean temperature field.
        reference = OrbitalState(
            age_myr=time_myr,
            obliquity_deg=cfg.obliquity_mean_deg,
            eccentricity=0.0,
            precession_deg=0.0,
            semi_major_axis_au=1.0,
            star_luminosity_solar=1.0,
            star_mass_solar=cfg.star_mass_solar,
            solar_constant_wm2=REFERENCE_SOLAR_CONSTANT_WM2,
            milankovitch_enabled=False)
        stellar = annual_mean_stellar_flux(orbit)
        if cfg.host_eclipse_share or cfg.host_light_wm2 or cfg.host_tidal_heating_wm2:
            # A moon's heat budget (world/exomoon.py ``HostLight.mean_flux``):
            # the star less the year's eclipses, the host's light, and the
            # tide's heat as the starlight that would match it.
            stellar = (stellar * (1.0 - host["eclipse"]) + host["light"]
                       + 4.0 * host["heat"] / (1.0 - TIDAL_HEAT_ALBEDO))
        flux_ratio = stellar / max(annual_mean_stellar_flux(reference), 1e-9)
        radiative_delta = 288.0 * (flux_ratio ** 0.25 - 1.0)
        q_orbit = annual_insolation_by_latitude(g.lat2d, orbit, samples=24)
        q_reference = annual_insolation_by_latitude(
            g.lat2d, reference, samples=24)
        q_orbit /= max(float(np.average(q_orbit, weights=g.cell_area_km2)), 1e-9)
        q_reference /= max(float(np.average(
            q_reference, weights=g.cell_area_km2)), 1e-9)
        latitude_pattern = np.clip((q_orbit - q_reference) * 11.0, -7.0, 7.0)
        if fixed:
            # Tilt and precession do not move a star that stands still; its
            # luminosity, distance and eccentricity still set the heat budget.
            latitude_pattern = 0.0

        land = elevation_m > 0.0
        coast_distance, _ = jump_flood_distance(g, ~land)
        moisture_reach = np.exp(-coast_distance / 1800.0)
        tropical = np.exp(-((latitude / 15.0) ** 2))
        storm_tracks = np.exp(-(((latitude - 52.0) / 13.0) ** 2))
        subtropical_dry = np.exp(-(((latitude - 27.0) / 9.0) ** 2))
        if slow > 0.0:
            # The dry belt sits under the cells' poleward edge, and the
            # storms beyond them are fewer.
            edge = 27.0 + SLOW_DRY_BELT_SHIFT_DEG * slow
            subtropical_dry = np.exp(-(((latitude - edge) / 9.0) ** 2))
            storm_tracks = storm_tracks * (1.0 - SLOW_STORM_CUT * slow)
        precipitation = 260.0 + 1900.0 * tropical + 850.0 * storm_tracks
        precipitation -= 720.0 * subtropical_dry
        precipitation *= np.where(land, 0.38 + 0.62 * moisture_reach, 1.0)
        precipitation += np.maximum(elevation_m, 0.0) / 3000.0 * 180.0

        if glacial:
            # Carbon dioxide settles where the land's weathering keeps pace
            # with the volcanoes' degassing.
            ground_temperature = (pattern + radiative_delta + latitude_pattern
                                  - np.maximum(elevation_m, 0.0) * 0.0060)
            co2 *= self._carbon_balance(ground_temperature, precipitation,
                                        elevation_m, land, fresh_rock)
        greenhouse = DEEP_TIME_SENSITIVITY_C * np.log2(max(co2, 1.0) / 280.0)
        temperature += (greenhouse + radiative_delta + latitude_pattern
                        - np.maximum(elevation_m, 0.0) * 0.0060)

        if glacial:
            # Luminosity and distance count as carbon dioxide would: the
            # threshold is a climate, not a gas.
            epoch = self._glacial_epoch(
                land, co2, co2 * 2.0 ** (radiative_delta / 3.0), orbit)
            self._last_glacial_epoch = epoch
            if epoch["polar_warmth_c"]:
                temperature += np.float32(epoch["polar_warmth_c"]) * np.sin(
                    np.deg2rad(latitude)) ** 2
        precipitation *= np.clip(
            1.0 + (temperature - pattern) * DEEP_TIME_RAIN_PER_C,
            0.72, 1.35)
        return temperature, np.clip(precipitation, 40.0, 3600.0)

    def step(self, dt_myr: Optional[float] = None) -> Dict[str, int]:
        dt = float(self.cfg.step_myr if dt_myr is None else dt_myr)
        if dt <= 0:
            raise ValueError("time step must be positive")
        depression = self.state.isostatic_depression_m
        if depression is not None and depression.any():
            # The crust travels unloaded and is pressed down again wherever
            # this step's ice sits. The depression is a field of the grid, not
            # of the crust, so crust carried out from under a sheet used to
            # keep its hollow for good, and ground sunk below the sea under its
            # own ice lost the ice next step and rose back the step after.
            self.state.elevation_m = (self.state.elevation_m
                                      + depression).astype(np.float32)
            self.state.isostatic_depression_m = np.zeros_like(depression)
        new_time = self.state.time_myr + dt
        if self.mantle is not None:
            self._mantle_steer(self.state.time_myr, dt)
            self._spawn_plumes(new_time, dt)
        else:
            self._steer_motions(self.state.time_myr)
        self._advance_plate_seeds(dt)
        self._advect_markers(dt)
        fields, events = self._transport(dt)
        self._apply_sutures(dt, fields["plate_id"])
        self._rift_supercontinents(dt, fields["plate_id"],
                                   fields["crust_kind"], new_time)
        if self.mantle is not None:
            self.mantle.advance(
                dt, self._mantle_insulation(fields["plate_id"],
                                            fields["crust_kind"]),
                self._sinking)
            self._settle_markers(fields["plate_id"], new_time)
        if not FEEDBACK_MODELS[self.cfg.feedback_model]["steps"]:
            temperature, precipitation = self._climate(
                new_time, fields["elevation_m"])
            self.state = GeologicState(
                time_myr=new_time,
                temperature_c=temperature.astype(np.float32),
                precipitation_mm=precipitation.astype(np.float32),
                **fields)
            self._lay_down_shelf(dt)
            return events
        sea_level = float(self.state.sea_level_m)
        glacial = "glacial_epochs" in FEEDBACK_MODELS[self.cfg.feedback_model]["steps"]
        fresh = None
        if glacial:
            self._update_degassing(events, dt)
            fresh = self._fresh_rock(fields, new_time)
        self._last_glacial_epoch = None
        temperature, precipitation = self._climate(
            new_time, fields["elevation_m"], sea_level, glacial=glacial,
            fresh_rock=fresh)
        feedback = self._feedbacks(dt, fields["elevation_m"], temperature,
                                   sea_level)
        self.state = GeologicState(
            time_myr=new_time,
            temperature_c=feedback["temperature_c"].astype(np.float32),
            precipitation_mm=precipitation.astype(np.float32),
            ice_thickness_m=feedback["ice_thickness_m"],
            isostatic_depression_m=feedback["isostatic_depression_m"],
            sea_level_m=feedback["sea_level_m"],
            **{**fields, "elevation_m": feedback["elevation_m"]})
        self._lay_down_shelf(dt)
        events["ice_cells"] = int(np.count_nonzero(feedback["ice_thickness_m"] > 0))
        return events

    def _lay_down_shelf(self, dt_myr: float) -> None:
        """Count the time each piece of continent spends under the sea.

        A flooded continent is where the sea lays down the sediment that
        keeps fossils -- the shells and bones of a shallow sea, the beds of
        the Jurassic Coast and the chalk -- and where the sea is tropical it
        builds limestone, the reefs and carbonate platforms of the Bahamas.
        The time is carried with the crust (``_transport``), so a platform
        laid down at the equator is still limestone when its continent has
        drifted to the pole, and rock lifted into mountains keeps its
        fossils, as the Himalaya keep their ammonites. Nothing here wears
        the record away again, and the ocean floor keeps none: it is
        subducted, and what it carried goes with it.
        """
        state = self.state
        flooded = (state.crust_kind == CONTINENTAL) & ~_land_mask(state)
        warm = flooded & (state.temperature_c >= CARBONATE_SEA_C)
        state.shelf_sea_myr = (state.shelf_sea_myr
                               + np.float32(dt_myr) * flooded).astype(np.float32)
        state.warm_shelf_myr = (state.warm_shelf_myr
                                + np.float32(dt_myr) * warm).astype(np.float32)

    def _feedbacks(self, dt_myr: float, elevation_m: np.ndarray,
                   temperature_c: np.ndarray,
                   sea_level_m: float) -> Dict[str, object]:
        """One explicit feedback iteration at the step's time resolution."""
        cfg, g = self.cfg, self.grid
        steps = FEEDBACK_MODELS[cfg.feedback_model]["steps"]
        elevation = np.asarray(elevation_m, dtype=np.float32).copy()
        temperature = np.asarray(temperature_c, dtype=np.float32).copy()
        land = (elevation - np.float32(sea_level_m)) > 0.0
        previous_ice = (self.state.ice_thickness_m
                        if self.state.ice_thickness_m is not None
                        else np.zeros(elevation.shape, dtype=np.float32))
        previous_depression = (
            self.state.isostatic_depression_m
            if self.state.isostatic_depression_m is not None
            else np.zeros(elevation.shape, dtype=np.float32))

        ice = np.zeros(elevation.shape, dtype=np.float32)
        if "glacial_loading" in steps:
            # An icehouse era's sheets are built: they hold against ground
            # this much warmer than the threshold bare ground glaciates at.
            epoch = self._last_glacial_epoch if "glacial_epochs" in steps else None
            hold = float(epoch["ice_sheet_hold_c"]) if epoch else 0.0
            cold = np.clip(cfg.ice_threshold_c + hold - temperature, 0.0, None)
            ice = np.where(land, np.minimum(
                cold * cfg.ice_thickness_per_degree_m,
                cfg.ice_max_thickness_m), 0.0).astype(np.float32)

        if "albedo_feedback" in steps and ice.any():
            ice_area = float(g.cell_area_km2[ice > 0].sum() / g.total_area_km2)
            temperature -= np.float32(cfg.albedo_cooling_c) * (ice > 0)
            temperature -= np.float32(cfg.albedo_global_cooling_c * ice_area)

        depression = previous_depression
        if "isostatic_rebound" in steps:
            target = (ice * (ICE_DENSITY / MANTLE_DENSITY)).astype(np.float32)
            response = 1.0 - math.exp(-dt_myr / ISOSTATIC_RESPONSE_MYR)
            depression = (previous_depression
                          + (target - previous_depression) * response
                          ).astype(np.float32)
            elevation -= depression - previous_depression

        new_sea_level = float(sea_level_m)
        if "ice_sea_level" in steps:
            ice_volume_km3 = float(np.sum(ice * 1e-3 * g.cell_area_km2))
            ocean_area = max(float(g.cell_area_km2[~land].sum()), 1e-9)
            drop_m = ice_volume_km3 * (ICE_DENSITY / WATER_DENSITY) / ocean_area * 1e3
            new_sea_level = -drop_m
        # ``coastline_shelf_response`` is the exposure of crust between the
        # lowered sea level and the datum; it needs no state beyond the sea
        # level itself and is reported in the metrics.
        return {
            "temperature_c": temperature,
            "elevation_m": elevation,
            "ice_thickness_m": ice,
            "isostatic_depression_m": depression.astype(np.float32),
            "sea_level_m": new_sea_level,
        }

    # -- glacial epochs ------------------------------------------------

    def _update_degassing(self, events: Dict[str, int], dt_myr: float) -> None:
        """How fast the volcanism the history itself made is degassing.

        Ridges, arcs and plumes are where carbon leaves the mantle (the
        degassing term of Berner's GEOCARB): a burst of spreading after a
        breakup degasses faster than the run's own recent mean
        (``DEGASSING_MEMORY_MYR``), and the quiet that follows slower.
        ``_carbon_balance`` sets carbon dioxide from it.
        """
        rate = sum(float(events.get(name, 0)) for name in (
            "seafloor_spreading", "island_arc", "hotspot_volcanism"))
        rate /= max(dt_myr, 1e-9)
        if self._degassing_reference is None:
            self._degassing_reference = rate
        else:
            weight = 1.0 - math.exp(-dt_myr / DEGASSING_MEMORY_MYR)
            self._degassing_reference += (rate - self._degassing_reference) * weight
        self._degassing_ratio = ((rate / self._degassing_reference) ** DEGASSING_AMPLITUDE
                                 if self._degassing_reference > 0.0 else 1.0)

    def _fresh_rock(self, fields: Dict[str, np.ndarray], time_myr: float) -> np.ndarray:
        """1 on old ground, up to ``1 + WEATHERING_FRESH_GAIN`` on rock an arc,
        a plume or a rift has just laid down, fading with its age."""
        event = np.asarray(fields["last_event"])
        when = np.asarray(fields["last_event_myr"], dtype=np.float64)
        age = np.where(when >= 0.0, np.maximum(time_myr - when, 0.0), np.inf)
        fresh = np.isin(event, WEATHERING_FRESH_EVENTS)
        return 1.0 + WEATHERING_FRESH_GAIN * np.where(
            fresh, np.exp(-age / WEATHERING_FRESH_MYR), 0.0)

    def _carbon_balance(self, temperature_c: np.ndarray, precipitation_mm: np.ndarray,
                        elevation_m: np.ndarray, land: np.ndarray,
                        fresh_rock: Optional[np.ndarray]) -> float:
        """The factor on the run's carbon path where weathering keeps pace
        with degassing: the long-term thermostat.

        Weatherability is the land's weathering at the run's own carbon
        dioxide (the climate without its greenhouse term), summed by area:
        warm, wet, mountainous, freshly volcanic land weathers most. Against
        its recent mean, with degassing against its own, carbon dioxide
        settles at ``(degassing / weatherability) ** (1 / n)``, n being how
        strongly weathering answers carbon dioxide (``WEATHERING_CO2_RESPONSE``):
        a supercontinent's dry interior lets it rise, and a new range in the
        wet tropics draws it down.
        """
        g = self.grid
        rate = np.exp(WEATHERING_ACTIVATION_PER_C
                      * (np.asarray(temperature_c, dtype=np.float64) - WEATHERING_REFERENCE_C))
        rate *= (np.maximum(np.asarray(precipitation_mm, dtype=np.float64), 0.0)
                 / WEATHERING_REFERENCE_MM) ** WEATHERING_RUNOFF_EXPONENT
        rate *= 1.0 + WEATHERING_RELIEF_GAIN * smoothstep(
            WEATHERING_RELIEF_M[0], WEATHERING_RELIEF_M[1], np.asarray(elevation_m, dtype=np.float64))
        if fresh_rock is not None:
            rate *= fresh_rock
        weathering = float(np.sum(np.where(land, rate * g.cell_area_km2, 0.0)))
        if self._weathering_reference is None:
            self._weathering_reference = weathering
        else:
            weight = 1.0 - math.exp(-float(self.cfg.step_myr) / DEGASSING_MEMORY_MYR)
            self._weathering_reference += (weathering - self._weathering_reference) * weight
        self._weathering_ratio = (weathering / self._weathering_reference
                                  if self._weathering_reference > 0.0 else 1.0)
        if self._weathering_ratio <= 0.0 or self._degassing_ratio <= 0.0:
            self._carbon_factor = 1.0
        else:
            low, high = CARBON_FACTOR_RANGE
            self._carbon_factor = float(np.clip(
                (self._degassing_ratio / self._weathering_ratio)
                ** (1.0 / WEATHERING_CO2_RESPONSE), low, high))
        return self._carbon_factor

    def _glacial_geography(self, land: np.ndarray) -> Dict[str, Dict[str, object]]:
        """What each pole holds: a continent, a sea ringed by land, or neither.

        A continent on a pole glaciates most readily, and more readily still
        once a circumpolar seaway (a latitude band of open ocean all the way
        round) has cut it off from warm currents, as the Drake Passage did
        Antarctica. A polar sea ringed by land, as the Arctic is, lets ice
        sheets grow on the ring only once carbon dioxide is low.
        """
        g = self.grid
        latitude = g.lat2d_deg
        row_latitude = latitude[:, 0]
        area = g.cell_area_km2
        result: Dict[str, Dict[str, object]] = {}
        for name, sign in (("north", 1.0), ("south", -1.0)):
            polar = latitude * sign

            def share(mask):
                total = float(area[mask].sum())
                return float(area[mask & land].sum()) / total if total else 0.0

            cap = share(polar >= GLACIAL_CAP_DEG)
            pole = share(polar >= GLACIAL_INNER_CAP_DEG)
            ring = share((polar >= GLACIAL_RING_DEG[0])
                         & (polar < GLACIAL_RING_DEG[1]))
            rows = np.flatnonzero(
                (row_latitude * sign >= GLACIAL_SEAWAY_DEG[0])
                & (row_latitude * sign <= GLACIAL_SEAWAY_DEG[1]))
            seaway = bool(any(land[row].mean() <= GLACIAL_SEAWAY_LAND_MAX
                              for row in rows))
            geography = None
            if cap >= GLACIAL_CAP_LAND_MIN and pole >= GLACIAL_INNER_LAND_MIN:
                geography = ("isolated polar continent" if seaway
                             else "polar continent")
            elif pole < GLACIAL_INNER_LAND_MIN and ring >= GLACIAL_RING_LAND_MIN:
                geography = "polar sea ringed by land"
            result[name] = {
                "cap_land_share": round(cap, 4),
                "pole_land_share": round(pole, 4),
                "ring_land_share": round(ring, 4),
                "circumpolar_seaway": seaway,
                "geography": geography,
                "threshold_ppm": GLACIAL_THRESHOLDS_PPM.get(geography, 0.0),
            }
        return result

    def _orbital_glacial_phase(self, orbit: OrbitalState, hemisphere: str) -> float:
        """Where the orbit stands in the glacial cycle: 1 coolest summers.

        Milankovitch's criterion: ice survives when high-latitude summers are
        cool, which low tilt and a summer far from perihelion both give. The
        history's step samples the cycle once, so each frame is a glacial or
        an interglacial moment of its era (Hays, Imbrie and Shackleton 1976).
        """
        cfg = self.cfg
        if not cfg.milankovitch_enabled:
            return 0.5
        if cfg.chaotic_obliquity:
            # A chaotic tilt is high or low against the whole span it wanders.
            low, high = chaotic_tilt_range_deg(cfg.obliquity_mean_deg)
            low, high = low - cfg.obliquity_amplitude_deg, high + cfg.obliquity_amplitude_deg
            tilt = float(np.clip((orbit.obliquity_deg - 0.5 * (low + high))
                                 / max(0.5 * (high - low), 1e-6), -1.0, 1.0))
        else:
            tilt = ((orbit.obliquity_deg - cfg.obliquity_mean_deg)
                    / max(cfg.obliquity_amplitude_deg, 1e-6))
        eccentricity_max = (cfg.eccentricity_mean + cfg.eccentricity_short_amplitude
                            + cfg.eccentricity_long_amplitude)
        precession = (orbit.eccentricity * math.sin(math.radians(orbit.precession_deg))
                      / max(eccentricity_max, 1e-6))
        if hemisphere == "south":
            precession = -precession
        summer = float(np.clip(0.5 * tilt + 0.5 * precession, -1.0, 1.0))
        return 0.5 - 0.5 * summer

    def _glacial_epoch(self, land: np.ndarray, co2_ppm: float,
                       co2_effective_ppm: float,
                       orbit: OrbitalState) -> Dict[str, object]:
        """Icehouse or greenhouse, from this era's geography and carbon."""
        poles = self._glacial_geography(land)
        threshold = max(float(pole["threshold_ppm"]) for pole in poles.values())
        triggers = [name for name, pole in poles.items()
                    if float(pole["threshold_ppm"]) > co2_effective_ppm]
        icehouse = bool(triggers)
        epoch: Dict[str, object] = {
            "state": "icehouse" if icehouse else "greenhouse",
            "co2_ppm": round(float(co2_ppm), 1),
            "co2_effective_ppm": round(float(co2_effective_ppm), 1),
            "degassing_ratio": round(float(self._degassing_ratio), 4),
            "weathering_ratio": round(float(self._weathering_ratio), 4),
            "carbon_factor": round(float(self._carbon_factor), 4),
            "threshold_ppm": threshold,
            "poles": poles,
            "trigger": [{"pole": name, "geography": poles[name]["geography"]}
                        for name in triggers],
            "severity": 0.0,
            "ice_sheet_hold_c": 0.0,
            "polar_warmth_c": 0.0,
            "summary": "",
        }
        if not icehouse:
            # The further above the threshold, the flatter the gradient;
            # half of it right at the line, all of it a doubling above.
            margin = (math.log2(co2_effective_ppm / threshold)
                      if threshold > 0.0 else 1.0)
            epoch["polar_warmth_c"] = round(GREENHOUSE_POLAR_WARMTH_C * float(
                np.clip(0.5 + 0.5 * margin, 0.5, 1.0)), 3)
            return epoch
        # The strongest trigger leads: its pole's summers set the orbital
        # phase, and its threshold how deep the era is in the ice age.
        lead = max(triggers, key=lambda name: poles[name]["threshold_ppm"])
        margin = math.log2(float(poles[lead]["threshold_ppm"])
                           / max(co2_effective_ppm, 1e-6))
        # Half the ice at the line, all of it a factor 1.4 below; and an
        # interglacial holds half a glacial maximum's (Earth's ice today is
        # about 65 m of sea level, at the last maximum about 190).
        phase = self._orbital_glacial_phase(orbit, lead)
        severity = float(np.clip(0.5 + margin, 0.5, 1.0) * (0.5 + 0.5 * phase))
        places = []
        for name in triggers:
            geography = poles[name]["geography"]
            places.append(f"the lands round the {name} polar sea"
                          if geography == "polar sea ringed by land"
                          else f"the {name} polar continent")
        summary = "An ice age: ice sheets on " + " and ".join(places)
        if phase >= 0.6:
            summary += ", at a glacial maximum"
        elif phase <= 0.4:
            summary += ", in an interglacial"
        epoch.update({
            "orbital_glacial_phase": round(phase, 4),
            "severity": round(severity, 4),
            "ice_sheet_hold_c": round(ICEHOUSE_HOLD_C * severity, 3),
            "summary": summary + ".",
        })
        return epoch

    # -- snapshots and metrics ---------------------------------------

    def _metrics(self, state: GeologicState) -> Dict[str, object]:
        g = self.grid
        continental = state.crust_kind == CONTINENTAL
        land = _land_mask(state)
        continental_area = float(g.cell_area_km2[continental].sum())
        # Raster crumbs remain in the numerical state but are not promoted to
        # named continents in timeline metrics.
        min_component = max(g.total_area_km2 * 0.001,
                            continental_area * 0.004)
        _, components = label_components(
            g, continental, min_area_km2=min_component)
        largest = float(components[0]["area_km2"]) if components else 0.0
        # Crust and land are not the same count, and land is the one anybody
        # reads off a map: an era can carry its crust in four plates and still
        # show two continents because a drowned shelf joins them, or the other
        # way round where an arc has surfaced. Both are recorded, because the
        # era is chosen for how it looks and audited for what it is.
        land_area = float(g.cell_area_km2[land].sum())
        _, land_bodies = label_components(
            g, land, min_area_km2=max(g.total_area_km2 * 0.001,
                                      land_area * 0.004))
        largest_land = float(land_bodies[0]["area_km2"]) if land_bodies else 0.0
        active = state.last_event_myr == state.time_myr
        return {
            "continental_crust_fraction": continental_area / g.total_area_km2,
            "dry_land_fraction": land_area / g.total_area_km2,
            "continental_components": float(len(components)),
            "largest_continental_component_share": largest / max(continental_area, 1e-9),
            "land_components": float(len(land_bodies)),
            "largest_land_component_share": largest_land / max(land_area, 1e-9),
            "mean_continental_thickness_km": float(
                np.mean(state.crust_thickness_km[continental])) if continental.any() else 0.0,
            "mean_oceanic_age_myr": float(
                np.mean(state.crust_age_myr[~continental])) if (~continental).any() else 0.0,
            "sutured_plate_groups": float(len(np.unique(self.plate_group_id))),
            "active_event_cells": float(active.sum()),
            "mean_land_temperature_c": float(
                np.mean(state.temperature_c[land])) if land.any() else 0.0,
            "mean_land_precipitation_mm": float(
                np.mean(state.precipitation_mm[land])) if land.any() else 0.0,
            "orbital_state": dict(getattr(self, "_last_orbital_state", {})),
            # A moon's orbit where the tide had moved it by this era.
            **({"host_orbit": {key: round(value, 6) for key, value in
                               host_orbit_terms(self.cfg, state.time_myr).items()}}
               if self.cfg.host_orbit_recession_per_myr else {}),
            **self._feedback_metrics(state),
            **({"mantle": self._mantle_metrics(state)}
               if self.mantle is not None else {}),
        }

    def _mantle_metrics(self, state: GeologicState) -> Dict[str, object]:
        """The mantle, the plumes, and what they left on the crust, as of now."""
        time_myr = float(state.time_myr)

        def lat_lon(xyz):
            return [round(float(np.degrees(np.arcsin(np.clip(xyz[2], -1.0, 1.0)))), 2),
                    round(float(np.degrees(np.arctan2(xyz[1], xyz[0]))), 2)]

        provinces = []
        tracks: Dict[int, list] = {}
        order = np.argsort(self._marker_myr, kind="stable")
        for index in order:
            xyz = self._marker_xyz[index]
            ref = int(self._marker_ref[index])
            if self._marker_lip[index]:
                record = dict(self.igneous_provinces[ref])
                record["lat_lon"] = lat_lon(xyz)
                record["age_myr"] = round(time_myr - float(self._marker_myr[index]), 3)
                provinces.append(record)
            else:
                tracks.setdefault(ref, []).append(
                    [round(value, 1) for value in lat_lon(xyz)]
                    + [round(time_myr - float(self._marker_myr[index]), 1)])
        live = self._live_plumes(time_myr) if time_myr > 0.0 else self.plumes
        return {
            "model": self.cfg.mantle_model,
            **self.mantle.summary(),
            "live_plumes": [{"id": int(plume["id"]),
                             "lat_lon": lat_lon(np.asarray(plume["xyz"])),
                             "born_myr": round(float(plume["born_myr"]), 3)}
                            for plume in live],
            "plume_births": int(self._plume_births),
            # Every welded block the mantle split, and how many of those
            # splits a plume head set off.
            "rifts": int(self._supercontinent_rifts),
            "rifts_under_plume_heads": int(self._plume_rifts),
            "igneous_provinces": provinces,
            # Youngest link first: [lat, lon, age in Myr] along each track.
            "hotspot_tracks": [{"plume": plume, "points": points[::-1]}
                               for plume, points in sorted(tracks.items())
                               if len(points) >= 2],
        }

    def _feedback_metrics(self, state: GeologicState) -> Dict[str, object]:
        if not FEEDBACK_MODELS[self.cfg.feedback_model]["steps"]:
            return {}
        g = self.grid
        ice = (state.ice_thickness_m if state.ice_thickness_m is not None
               else np.zeros(state.elevation_m.shape, dtype=np.float32))
        depression = (state.isostatic_depression_m
                      if state.isostatic_depression_m is not None
                      else np.zeros(state.elevation_m.shape, dtype=np.float32))
        shelf = (state.elevation_m <= 0.0) & (state.relative_elevation_m > 0.0)
        return {
            "feedback_model": self.cfg.feedback_model,
            "ice_area_fraction": float(g.cell_area_km2[ice > 0].sum()
                                       / g.total_area_km2),
            "ice_volume_km3": float(np.sum(ice * 1e-3 * g.cell_area_km2)),
            "sea_level_m": float(state.sea_level_m),
            "mean_isostatic_depression_m": float(np.mean(depression[ice > 0]))
            if (ice > 0).any() else 0.0,
            "shelf_exposed_fraction": float(
                g.cell_area_km2[shelf].sum() / g.total_area_km2),
            # The assembled start has not stepped yet, so it has no epoch.
            **({"glacial_epoch": dict(self._last_glacial_epoch)}
               if self._last_glacial_epoch else {}),
        }

    def _snapshot(self, events: Optional[Dict[str, int]] = None) -> GeologicSnapshot:
        return GeologicSnapshot(
            age_myr=float(self.state.time_myr),
            state=self.state.copy(),
            metrics=self._metrics(self.state),
            events=dict(events or {}),
            plate_seed_xyz=self.plate_seed_xyz.copy(),
            plate_euler_xyz=self.plate_euler_xyz.copy(),
            plate_speed_deg_myr=self.plate_speed_deg_myr.copy(),
            plate_group_id=self.plate_group_id.copy(),
            last_rift_myr=self._last_rift_myr,
            painted_plate_motion=({
                "method": "painted-angular-speeds-v2",
                "model_to_painted_plate": list(self.painted_numbers),
                "requested": [{"plate": int(number), "speed_deg_myr": float(speed)}
                              for number, speed in self.cfg.plate_initial_speeds],
                "scope": ("The plate's own angular speed: it starts at it and the reassembly's "
                          "later steering cruises at it, while welding shares one motion across "
                          "a joined block and rifting can change it."),
            } if self.cfg.plate_initial_speeds else None))

    def _name_phase(self, history: GeologicHistory) -> None:
        """Name the newest era's phase from the crust, under the mantle driver.

        The timetable's phases are times; the mantle's are whatever happened.
        An era is an assembled supercontinent when one block holds
        ``supercontinent_share`` of the continental crust, breakup for sixty
        million years after a rift or while the largest block shrinks, and
        reassembly while it grows; dispersal otherwise.
        """
        if self.mantle is None:
            return
        snapshot = history.snapshots[-1]
        share = float(snapshot.metrics.get("largest_continental_component_share", 0.0))
        previous = (float(history.snapshots[-2].metrics.get(
            "largest_continental_component_share", share))
            if len(history.snapshots) > 1 else share)
        # The run itself starts with a breakup.
        since_rift = snapshot.age_myr - (snapshot.last_rift_myr or 0.0)
        if snapshot.age_myr <= 1e-9 or share + 1e-9 >= self.cfg.supercontinent_share:
            snapshot.phase = "assembled supercontinent"
        elif since_rift <= 60.0 or share < previous - 0.03:
            snapshot.phase = "breakup"
        elif share > previous + 0.03:
            snapshot.phase = "reassembly"
        else:
            snapshot.phase = "dispersal"

    def run(self, *, progress_callback=None, cancel_callback=None,
            history: Optional[GeologicHistory] = None,
            end_myr: Optional[float] = None) -> GeologicHistory:
        if cancel_callback is not None:
            cancel_callback()
        target = self.cfg.duration_myr if end_myr is None else float(end_myr)
        if not math.isfinite(target) or target <= self.state.time_myr:
            raise ValueError("history endpoint must be finite and later than the checkpoint")
        if history is None:
            history = GeologicHistory(self.cfg)
            history.snapshots.append(self._snapshot())
            self._name_phase(history)
        elif not history.snapshots or history.snapshots[-1].age_myr != self.state.time_myr:
            raise ValueError("continuation must start at the final saved era")
        # The original dynamics clock controls the CO2 ramp and plate timetable.
        # Only the displayed timeline grows; never retime already simulated eras.
        history.config = dataclasses.replace(self.cfg, duration_myr=target,
            lookahead_myr=self.cfg.lookahead_myr + target - self.cfg.duration_myr)
        next_snapshot = (math.floor(self.state.time_myr / self.cfg.snapshot_interval_myr)
                         + 1) * float(self.cfg.snapshot_interval_myr)
        cumulative = {name: 0 for name in (
            "seafloor_spreading", "continental_rifting", "opened_rift", "subduction",
            "island_arc", "hotspot_volcanism", "juvenile_crust",
            "continental_collision", "continental_escape", "terrane_suture")}

        while self.state.time_myr < target - 1e-9:
            if cancel_callback is not None:
                cancel_callback()
            dt = min(self.cfg.step_myr,
                     target - self.state.time_myr)
            events = self.step(dt)
            if progress_callback is not None:
                progress_callback(float(self.state.time_myr) / target,
                                  Text("Simulating {time} of {target} million years", time=f"{self.state.time_myr:g}",
                                       target=f"{target:g}"))
            for name, value in events.items():
                cumulative[name] = cumulative.get(name, 0) + int(value)
            history.event_ledger.append({
                "age_myr": round(float(self.state.time_myr), 6),
                **{name: int(value) for name, value in events.items()},
            })
            if (self.state.time_myr + 1e-9 >= next_snapshot
                    or self.state.time_myr >= target - 1e-9):
                history.snapshots.append(self._snapshot(cumulative))
                self._name_phase(history)
                cumulative = {name: 0 for name in cumulative}
                while next_snapshot <= self.state.time_myr + 1e-9:
                    next_snapshot += self.cfg.snapshot_interval_myr
        return history


def load_initial_mask(path: str, width: int, height: int) -> np.ndarray:
    """Load an author-drawn black/white supercontinent mask.

    White or transparent-painted pixels are continental crust; dark pixels are
    ocean.  The source can be any size and is sampled onto the history grid.
    """
    with Image.open(path) as image:
        rgba = image.convert("RGBA").resize(
            (width, height), Image.Resampling.LANCZOS)
        pixels = np.asarray(rgba, dtype=np.float32)
    luminance = (0.2126 * pixels[..., 0] + 0.7152 * pixels[..., 1]
                 + 0.0722 * pixels[..., 2])
    painted = pixels[..., 3] > 24.0
    return painted & (luminance >= 127.5)


def render_initial_continent_preview(config: CycleConfig) -> bytes:
    """Render the exact procedural crust mask a history run would start from."""
    mask = GeologicCycle(config).initial_mask
    rgb = np.empty((*mask.shape, 3), dtype=np.uint8)
    rgb[...] = (7, 17, 28)
    rgb[mask] = (255, 255, 255)
    output = io.BytesIO()
    Image.fromarray(rgb, mode="RGB").save(output, format="PNG", optimize=True)
    return output.getvalue()


def load_plate_mask(path, width: int, height: int) -> np.ndarray:
    """Load an author-painted plate map.

    The editor writes the plate's number into the red channel (1 upwards, as
    the author sees them) and leaves unpainted ground at zero. The picture is
    sampled to the history grid nearest-neighbour, because a plate number is
    a label and the average of two labels is a third plate.
    """
    with Image.open(path) as image:
        rgba = image.convert("RGBA").resize(
            (width, height), Image.Resampling.NEAREST)
        pixels = np.asarray(rgba)
    painted = pixels[..., 3] > 24
    return np.where(painted, pixels[..., 0], 0).astype(np.int16)


def painted_plate_count(mask: np.ndarray) -> int:
    """How many distinct plates a painting holds."""
    return int(np.count_nonzero(np.unique(np.asarray(mask)) > 0))


def initial_plate_preview(config: CycleConfig,
                          initial_continent_mask: Optional[np.ndarray] = None,
                          initial_plate_mask: Optional[np.ndarray] = None
                          ) -> Dict[str, object]:
    """The exact plate map a run would start from, for the editor to show.

    One byte per cell, the plate's index plus one, so the editor can lay the
    generated mosaic under the author's brush before they paint over it --
    or, with a painting given, show which plate the unpainted ground joins.
    """
    cycle = GeologicCycle(config, initial_continent_mask, initial_plate_mask)
    plate_id = cycle.state.plate_id
    return {
        "width": int(plate_id.shape[1]),
        "height": int(plate_id.shape[0]),
        "plate_count": int(cycle.cfg.n_plates),
        "continental_plates": int(getattr(cycle, "continental_plate_count", 0)),
        "ids": base64.b64encode(
            (plate_id + 1).astype(np.uint8).tobytes()).decode("ascii"),
    }


@dataclass
class GeologicFoundation:
    """One selected era, ready to seed the finished-world pipeline."""

    manifest: Dict[str, object]
    plate_id: np.ndarray
    crust_kind: np.ndarray
    terrane_id: np.ndarray
    crust_age_myr: np.ndarray
    crust_thickness_km: np.ndarray
    rift_progress: np.ndarray
    elevation_m: np.ndarray
    temperature_c: np.ndarray
    precipitation_mm: np.ndarray
    plate_seed_xyz: np.ndarray
    plate_euler_xyz: np.ndarray
    plate_speed_deg_myr: np.ndarray
    plate_group_id: np.ndarray
    # What the era's crust remembers that the finished world's geology reads
    # (``FOUNDATION_RECORD``): its ore belts, and its old seas' fossil beds
    # and limestone. None for a foundation saved without them.
    event_mask: Optional[np.ndarray] = None
    shelf_sea_myr: Optional[np.ndarray] = None
    warm_shelf_myr: Optional[np.ndarray] = None

    @property
    def selected_age_myr(self) -> float:
        return float(self.manifest.get("selected_age_myr", 0.0))

    @property
    def plate_count(self) -> int:
        return int(len(self.plate_seed_xyz))

    @property
    def shape(self):
        return self.plate_id.shape

    def resample(self, height: int, width: int) -> Dict[str, np.ndarray]:
        """Resample this foundation onto another equirectangular grid."""
        if height < 2 or width < 4:
            raise ValueError("target foundation grid is too small")
        categorical = {
            "plate_id": self.plate_id,
            "crust_kind": self.crust_kind,
            "terrane_id": self.terrane_id,
        }
        continuous = {
            "crust_age_myr": self.crust_age_myr,
            "crust_thickness_km": self.crust_thickness_km,
            "rift_progress": self.rift_progress,
            "elevation_m": self.elevation_m,
            "temperature_c": self.temperature_c,
            "precipitation_mm": self.precipitation_mm,
        }
        result = {
            name: _resample_nearest(array, height, width)
            for name, array in categorical.items()
        }
        result.update({
            name: _resample_bilinear(array, height, width)
            for name, array in continuous.items()
        })
        result["plate_id"] = result["plate_id"].astype(np.int16)
        result["crust_kind"] = result["crust_kind"].astype(np.uint8)
        result["terrane_id"] = result["terrane_id"].astype(np.int16)
        if self.event_mask is not None:
            # A set of bits is a label, as a plate number is.
            result["event_mask"] = _resample_nearest(
                self.event_mask, height, width).astype(np.uint8)
        for name in ("shelf_sea_myr", "warm_shelf_myr"):
            if getattr(self, name) is not None:
                result[name] = _resample_bilinear(getattr(self, name), height, width)
        return result


def _target_sample_coordinates(source_size: int, target_size: int):
    coordinate = ((np.arange(target_size, dtype=np.float64) + 0.5)
                  * source_size / target_size - 0.5)
    lower = np.floor(coordinate).astype(np.int64)
    blend = coordinate - lower
    return lower, blend


def _resample_nearest(array: np.ndarray, height: int, width: int) -> np.ndarray:
    source = np.asarray(array)
    if source.ndim != 2:
        raise ValueError("foundation rasters must be two-dimensional")
    sy = np.floor((np.arange(height) + 0.5) * source.shape[0] / height).astype(int)
    sx = np.floor((np.arange(width) + 0.5) * source.shape[1] / width).astype(int)
    sy = np.clip(sy, 0, source.shape[0] - 1)
    sx %= source.shape[1]
    return source[np.ix_(sy, sx)].copy()


def _resample_bilinear(array: np.ndarray, height: int, width: int) -> np.ndarray:
    source = np.asarray(array, dtype=np.float64)
    if source.ndim != 2:
        raise ValueError("foundation rasters must be two-dimensional")
    y0, wy = _target_sample_coordinates(source.shape[0], height)
    x0, wx = _target_sample_coordinates(source.shape[1], width)
    y0 = np.clip(y0, 0, source.shape[0] - 1)
    y1 = np.clip(y0 + 1, 0, source.shape[0] - 1)
    x0 %= source.shape[1]
    x1 = (x0 + 1) % source.shape[1]
    north = (source[np.ix_(y0, x0)] * (1.0 - wx)[None, :]
             + source[np.ix_(y0, x1)] * wx[None, :])
    south = (source[np.ix_(y1, x0)] * (1.0 - wx)[None, :]
             + source[np.ix_(y1, x1)] * wx[None, :])
    return (north * (1.0 - wy)[:, None] + south * wy[:, None]).astype(np.float32)


def _resolve_foundation_path(path: str, base_dir: Optional[str]) -> str:
    candidates = [path]
    if base_dir and not os.path.isabs(path):
        candidates.append(os.path.join(base_dir, path))
    for candidate in candidates:
        if os.path.isfile(candidate):
            return os.path.abspath(candidate)
    raise FileNotFoundError(f"geological foundation not found: {path}")


def load_foundation(path: str, base_dir: Optional[str] = None) -> GeologicFoundation:
    """Load and validate a selected geological-era artifact."""
    resolved = _resolve_foundation_path(path, base_dir)
    manifest: Dict[str, object]
    if resolved.lower().endswith(".json"):
        with open(resolved, "r", encoding="utf-8") as handle:
            manifest = json.load(handle)
        if manifest.get("kind") != "geologic-cycle-foundation":
            raise ValueError("foundation manifest has the wrong kind")
        data_name = str(manifest.get("data_file") or "selected_foundation.npz")
        data_path = _resolve_foundation_path(data_name, os.path.dirname(resolved))
    elif resolved.lower().endswith(".npz"):
        data_path = resolved
        manifest = {
            "schema_version": 1,
            "kind": "geologic-cycle-foundation",
            "selected_age_myr": 0.0,
            "data_file": os.path.basename(resolved),
        }
    else:
        raise ValueError("foundation path must end in .json or .npz")

    required = (
        "plate_id", "crust_kind", "terrane_id", "crust_age_myr",
        "crust_thickness_km", "elevation_m", "temperature_c",
        "precipitation_mm", "plate_seed_xyz", "plate_euler_xyz",
        "plate_speed_deg_myr")
    with np.load(data_path) as data:
        missing = [name for name in required if name not in data.files]
        if missing:
            raise ValueError(
                "foundation is missing required fields: " + ", ".join(missing))
        arrays = {name: np.asarray(data[name]).copy() for name in required}
        shape = arrays["plate_id"].shape
        if len(shape) != 2 or min(shape) < 2:
            raise ValueError("foundation plate raster has an invalid shape")
        for name in required[1:8]:
            if arrays[name].shape != shape:
                raise ValueError(f"foundation field {name} does not match plate grid")
        rift_progress = (np.asarray(data["rift_progress"]).copy()
                         if "rift_progress" in data.files
                         else np.zeros(shape, dtype=np.float32))
        plate_groups = (np.asarray(data["plate_group_id"]).copy()
                        if "plate_group_id" in data.files
                        else np.arange(len(arrays["plate_seed_xyz"]), dtype=np.int16))
        record = {name: np.asarray(data[name]).copy() for name in FOUNDATION_RECORD
                  if name in data.files}

    count = len(arrays["plate_seed_xyz"])
    if arrays["plate_seed_xyz"].shape != (count, 3) \
            or arrays["plate_euler_xyz"].shape != (count, 3) \
            or arrays["plate_speed_deg_myr"].shape != (count,):
        raise ValueError("foundation plate motion arrays have invalid shapes")
    if plate_groups.shape != (count,):
        raise ValueError("foundation plate groups do not match plate count")
    if int(np.min(arrays["plate_id"])) < 0 \
            or int(np.max(arrays["plate_id"])) >= count:
        raise ValueError("foundation plate IDs fall outside its plate inventory")
    for name, array in arrays.items():
        if not np.isfinite(array).all():
            raise ValueError(f"foundation field {name} contains non-finite values")
    if rift_progress.shape != shape or not np.isfinite(rift_progress).all():
        raise ValueError("foundation rift progress is invalid")
    for name, array in record.items():
        if array.shape != shape or not np.isfinite(array).all():
            raise ValueError(f"foundation field {name} is invalid")

    return GeologicFoundation(
        manifest=dict(manifest),
        rift_progress=rift_progress.astype(np.float32),
        plate_group_id=plate_groups.astype(np.int16),
        **record,
        **arrays)


def write_foundation_copy(foundation: GeologicFoundation, output_dir: str,
                          basename: str = "geologic_foundation") -> Dict[str, object]:
    """Copy a normalized foundation into a finished world project."""
    os.makedirs(output_dir, exist_ok=True)
    data_name = basename + ".npz"
    atomic_savez_compressed(
        os.path.join(output_dir, data_name),
        plate_id=foundation.plate_id,
        crust_kind=foundation.crust_kind,
        terrane_id=foundation.terrane_id,
        crust_age_myr=foundation.crust_age_myr,
        crust_thickness_km=foundation.crust_thickness_km,
        rift_progress=foundation.rift_progress,
        elevation_m=foundation.elevation_m,
        temperature_c=foundation.temperature_c,
        precipitation_mm=foundation.precipitation_mm,
        plate_seed_xyz=foundation.plate_seed_xyz,
        plate_euler_xyz=foundation.plate_euler_xyz,
        plate_speed_deg_myr=foundation.plate_speed_deg_myr,
        plate_group_id=foundation.plate_group_id,
        **{name: getattr(foundation, name) for name in FOUNDATION_RECORD
           if getattr(foundation, name) is not None})
    manifest = dict(foundation.manifest)
    manifest.update({
        "schema_version": 1,
        "kind": "geologic-cycle-foundation",
        "data_file": data_name,
        "copied_into_world": True,
    })
    atomic_write_json(os.path.join(output_dir, basename + ".json"), manifest)
    return manifest


def _snapshot_colours(snapshot: GeologicSnapshot, *, boundaries: bool = True) -> np.ndarray:
    state = snapshot.state
    ocean = state.crust_kind == OCEANIC
    elevation = state.elevation_m
    temperature = state.temperature_c
    precipitation = state.precipitation_mm
    image = np.zeros((*elevation.shape, 3), dtype=np.float32)

    ocean_age = normalize(np.where(ocean, state.crust_age_myr, 0.0))
    image[..., 0] = np.where(ocean, 14 + 15 * ocean_age, 0)
    image[..., 1] = np.where(ocean, 69 + 36 * (1.0 - ocean_age), 0)
    image[..., 2] = np.where(ocean, 122 + 70 * (1.0 - ocean_age), 0)
    # The coast is where the era's sea stands, not where its crust changes:
    # a drowned margin is shelf sea, and an ice age's lowered sea leaves
    # its shelves dry, as the land counts beside the frame already say.
    land = _land_mask(state)
    shelf = ~ocean & ~land
    image[shelf] = (44.0, 122.0, 158.0)

    cold = np.clip((8.0 - temperature) / 28.0, 0.0, 1.0)
    wet = np.clip((precipitation - 250.0) / 1700.0, 0.0, 1.0)
    relative = state.relative_elevation_m
    high = np.clip(np.maximum(relative, 0.0) / 5000.0, 0.0, 1.0)
    land_r = 174.0 - wet * 78.0 + high * 55.0 + cold * 42.0
    land_g = 145.0 + wet * 68.0 - high * 54.0 + cold * 30.0
    land_b = 83.0 + wet * 22.0 + high * 32.0 + cold * 105.0
    image[..., 0] = np.where(land, land_r, image[..., 0])
    image[..., 1] = np.where(land, land_g, image[..., 1])
    image[..., 2] = np.where(land, land_b, image[..., 2])
    if state.ice_thickness_m is not None:
        # Ice sheets are drawn where the feedback model placed them; legacy
        # histories carry no ice field and render exactly as before.
        ice = state.ice_thickness_m > 0.0
        image[ice] = image[ice] * 0.25 + np.array([236.0, 244.0, 252.0]) * 0.75

    pid = state.plate_id
    boundary = np.any(np.stack([
        np.roll(pid, 1, axis=0) != pid,
        np.roll(pid, -1, axis=0) != pid,
        np.roll(pid, 1, axis=1) != pid,
        np.roll(pid, -1, axis=1) != pid,
    ]), axis=0)
    if boundaries:
        image[boundary] = image[boundary] * 0.35

    active = state.last_event_myr == state.time_myr
    palette = {
        EVENT_SPREADING: (75, 230, 255),
        EVENT_RIFTING: (255, 195, 74),
        EVENT_SUBDUCTION: (112, 71, 170),
        EVENT_ARC: (255, 128, 46),
        EVENT_HOTSPOT: (255, 92, 138),
        EVENT_COLLISION: (238, 75, 62),
        EVENT_SUTURE: (255, 236, 168),
    }
    for code, colour in palette.items():
        mask = active & (state.last_event == code)
        image[mask] = colour
    return np.clip(image, 0, 255).astype(np.uint8)


def _history_frame_font(size: int = 20):
    """Return a bundled Pillow font at a readable, resolution-aware size."""
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow versions before the scalable default font.
        return ImageFont.load_default()


def render_snapshot(snapshot: GeologicSnapshot, output_path: str,
                    scale: int = HISTORY_FRAME_RENDER_SCALE) -> str:
    """Render a smooth, inspectable history frame without Matplotlib.

    The simulation intentionally runs on a smaller numerical grid.  Rendering
    is a separate concern: a high-quality resample keeps the time machine fast
    without presenting those cells as a blocky nearest-neighbour preview.
    """
    # Separate the climate colours from the plate strokes. Enlarging the
    # two-cell boundary raster made every edge a thick black staircase.
    raster = Image.fromarray(_snapshot_colours(snapshot, boundaries=False), mode="RGB")
    raster = raster.resize(
        (raster.width * scale, raster.height * scale), Image.Resampling.LANCZOS)
    import contourpy
    overlay = Image.new("RGBA", (raster.width * 2, raster.height * 2))
    ink = ImageDraw.Draw(overlay)
    # Trace between cell centres, including the longitude seam. Draw at
    # twice the display resolution for crisp, antialiased plate boundaries.
    for plate in np.unique(snapshot.state.plate_id):
        mask = (snapshot.state.plate_id == plate).astype(np.float32)
        padded = np.pad(mask, ((1, 1), (0, 0)), mode="edge")
        padded = np.pad(padded, ((0, 0), (1, 1)), mode="wrap")
        for line in contourpy.contour_generator(z=padded).lines(0.5):
            points = [((x - 0.5) * scale * 2, (y - 0.5) * scale * 2)
                      for x, y in line]
            ink.line(points, fill=(10, 25, 42, 150), width=3, joint="curve")
    overlay = overlay.resize(raster.size, Image.Resampling.LANCZOS)
    raster = Image.alpha_composite(raster.convert("RGBA"), overlay).convert("RGB")
    banner = HISTORY_FRAME_BANNER_HEIGHT
    canvas = Image.new("RGB", (raster.width, raster.height + banner), "#11151b")
    canvas.paste(raster, (0, banner))
    draw = ImageDraw.Draw(canvas)
    metrics = snapshot.metrics
    # The banner counts what the frame draws. Crust fragments and landmasses
    # are different numbers -- a drowned shelf joins two of the first into one
    # of the second -- and a caption that disagrees with the picture above it
    # is worse than no caption.
    bodies = int(metrics.get("land_components",
                             metrics["continental_components"]))
    largest = float(metrics.get("largest_land_component_share",
                                metrics["largest_continental_component_share"]))
    icehouse = (metrics.get("glacial_epoch") or {}).get("state") == "icehouse"
    draw.text((18, 18),
              f"{Text('{age} million years', age=round(snapshot.age_myr))}  |  "
              f"{bodies} landmass{'' if bodies == 1 else 'es'}  |  "
              f"largest {largest:.0%}"
              + ("  |  ice age" if icehouse else ""),
              fill="#e8edf3", font=_history_frame_font())
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    metadata = PngInfo()
    metadata.add_text("cartovox-history-render", HISTORY_FRAME_RENDER_VERSION)
    canvas.save(output_path, format="PNG", compress_level=4, pnginfo=metadata)
    return output_path


def ensure_saved_history_frame(history_dir: str, filename: str) -> str:
    """Lazily upgrade a saved low-resolution frame from its numeric archive."""
    clean_name = os.path.basename(str(filename or ""))
    if not clean_name or clean_name != filename:
        raise ValueError("invalid geological frame name")
    history_path = os.path.join(history_dir, "history.json")
    manifest = history_from_json(history_path)
    rows = manifest.get("snapshots") or []
    row = next((item for item in rows
                if os.path.basename(str(item.get("frame") or "")) == clean_name), None)
    if row is None:
        raise FileNotFoundError(f"geological frame not found: {clean_name}")

    config = manifest.get("config") or {}
    target_width = int(config.get("width", 0)) * HISTORY_FRAME_RENDER_SCALE
    output_path = os.path.join(history_dir, "frames", clean_name)
    try:
        with Image.open(output_path) as existing:
            if (target_width > 0 and existing.width >= target_width
                    and existing.info.get("cartovox-history-render") == HISTORY_FRAME_RENDER_VERSION):
                return output_path
    except (FileNotFoundError, OSError):
        pass

    prefix = str(row.get("array_prefix") or "")
    if not prefix:
        raise ValueError("saved geological frame has no array prefix")
    data_name = os.path.basename(str(
        manifest.get("history_data_file") or "history_data.npz"))
    state_names = (
        "plate_id", "crust_kind", "terrane_id", "crust_age_myr",
        "crust_thickness_km", "rift_progress", "elevation_m", "last_event",
        "last_event_myr", "temperature_c", "precipitation_mm")
    plate_names = (
        "plate_seed_xyz", "plate_euler_xyz", "plate_speed_deg_myr",
        "plate_group_id")
    with np.load(os.path.join(history_dir, data_name)) as data:
        arrays = {}
        for name in state_names + plate_names:
            key = f"{prefix}_{name}"
            if key not in data.files:
                raise ValueError(f"saved geological frame is missing {name}")
            arrays[name] = np.asarray(data[key]).copy()
        for name in ("ice_thickness_m", "isostatic_depression_m"):
            key = f"{prefix}_{name}"
            if key in data.files:
                arrays[name] = np.asarray(data[key]).copy()

    age_myr = float(row.get("age_myr", 0.0))
    state = GeologicState(
        time_myr=age_myr,
        **{name: arrays[name] for name in state_names},
        ice_thickness_m=arrays.get("ice_thickness_m"),
        isostatic_depression_m=arrays.get("isostatic_depression_m"),
        sea_level_m=float((row.get("metrics") or {}).get("sea_level_m") or 0))
    snapshot = GeologicSnapshot(
        age_myr=age_myr,
        state=state,
        metrics=dict(row.get("metrics") or {}),
        events=dict(row.get("events_since_previous_snapshot") or {}),
        **{name: arrays[name] for name in plate_names})
    with replacing(output_path, ".png") as temporary_path:
        render_snapshot(snapshot, temporary_path)
    return output_path


def _config_dict(config: CycleConfig) -> Dict[str, object]:
    # The star's point is recorded only for a fixed star, so a rotating
    # history's manifest reads as it always has.
    fixed = config.illumination_mode == "fixed"
    result = {field.name: getattr(config, field.name)
              for field in dataclasses.fields(config)
              if (field.name != "plate_initial_speeds" or config.plate_initial_speeds)
              and (fixed or field.name not in ("substellar_lat_deg", "substellar_lon_deg"))}
    if config.plate_initial_speeds:
        result["plate_initial_speeds"] = tuple(
            (int(number), float(speed)) for number, speed in config.plate_initial_speeds)
    return result


def save_foundation(snapshot: GeologicSnapshot, config: CycleConfig,
                    output_dir: str) -> Dict[str, object]:
    """Save one era as a durable foundation for later world generation."""
    os.makedirs(output_dir, exist_ok=True)
    data_path = os.path.join(output_dir, "selected_foundation.npz")
    state = snapshot.state
    extra_arrays = {}
    if state.ice_thickness_m is not None:
        extra_arrays["ice_thickness_m"] = state.ice_thickness_m
    for name in FOUNDATION_RECORD:
        if getattr(state, name) is not None:
            extra_arrays[name] = getattr(state, name)
    atomic_savez_compressed(
        data_path,
        plate_id=state.plate_id,
        crust_kind=state.crust_kind,
        terrane_id=state.terrane_id,
        crust_age_myr=state.crust_age_myr,
        crust_thickness_km=state.crust_thickness_km,
        rift_progress=state.rift_progress,
        # A lowered ice-age sea level is baked into the era's datum so the
        # exposed shelf coastline is what the world pipeline inherits; the
        # ice's own weight is not (``_unloaded_elevation``).
        elevation_m=_unloaded_elevation(state),
        **extra_arrays,
        temperature_c=state.temperature_c,
        precipitation_mm=state.precipitation_mm,
        plate_seed_xyz=snapshot.plate_seed_xyz,
        plate_euler_xyz=snapshot.plate_euler_xyz,
        plate_speed_deg_myr=snapshot.plate_speed_deg_myr,
        plate_group_id=snapshot.plate_group_id)
    manifest = {
        "schema_version": 1,
        "kind": "geologic-cycle-foundation",
        "selected_age_myr": snapshot.age_myr,
        "grid": {"width": config.width, "height": config.height,
                 "radius_km": config.radius_km},
        "seed": config.seed,
        "phase": snapshot.phase or cycle_phase(config, snapshot.age_myr,
                                               snapshot.last_rift_myr),
        "metrics": snapshot.metrics,
        "events_since_previous_snapshot": snapshot.events,
        "data_file": os.path.basename(data_path),
        "feedback": feedback_description(config),
        "elevation_reference": ("era sea level" if state.sea_level_m
                                else "model datum"),
        "sea_level_m": float(state.sea_level_m),
        # Only a painted run says so: an unpainted foundation reads as before.
        **({"painted_plates": True, "plate_mask": config.plate_mask}
           if config.plate_mask else {}),
        **({"painted_plate_motion": snapshot.painted_plate_motion}
           if snapshot.painted_plate_motion else {}),
    }
    atomic_write_json(os.path.join(output_dir, "selected_foundation.json"), manifest)
    return manifest


def most_distinct_era_myr(history: GeologicHistory) -> float:
    """The age a first foundation should keep, when the author has not said.

    The last era was the obvious answer and it is the wrong one. A cycle runs
    from one supercontinent to the next, so its final frame is a planet with a
    single landmass on it *by construction* -- and that frame is what Studio
    handed straight to the world generator unless the author thought to scrub
    back. Over twelve seeds the last era put a median of 71% of all land in one
    mass; the era this picks instead puts 57% there and carries about half a
    continent more. Every other era is still one click away on the timeline,
    and the reassembled one is still the one the timeline ends on.
    """
    if len(history.snapshots) < 3:
        return float(history.snapshots[-1].age_myr)

    def distinctness(snapshot: GeologicSnapshot) -> float:
        metrics = snapshot.metrics
        largest = float(metrics.get("largest_land_component_share", 1.0))
        bodies = float(metrics.get("land_components", 1.0))
        # How much of the land is *not* in the biggest mass, plus a little
        # credit for how many masses there are, so a world of three continents
        # beats one of two with the same split. Land, not crust: an era is
        # chosen for the map it draws.
        return (1.0 - largest) + 0.05 * min(bodies, 8.0)

    # The assembled start is not a candidate: it is one continent by
    # definition, and neither is anything before the breakup has run. Nor is
    # the look-ahead: those frames are the future the author asked to see
    # beyond the present, so the present cannot default to one of them.
    present_by = history.config.duration_myr - history.config.lookahead_myr
    candidates = [snapshot for snapshot in history.snapshots[1:]
                  if snapshot.age_myr > history.config.breakup_end_myr * 0.5
                  and snapshot.age_myr <= present_by + 1e-6]
    if not candidates:
        candidates = [snapshot for snapshot in history.snapshots[1:]
                      if snapshot.age_myr <= present_by + 1e-6]
    if not candidates:
        candidates = history.snapshots[1:]
    return float(max(candidates, key=distinctness).age_myr)


def host_forcing(config: CycleConfig) -> Optional[Dict[str, object]]:
    """What a moon's giant host gave its history, as the author reads it;
    None for a planet's."""
    if not (config.host_tidal_heating_wm2 or config.host_tidal_plumes
            or config.host_light_wm2 or config.host_eclipse_share):
        return None
    drifts = bool(config.host_orbit_recession_per_myr)
    present = float(config.duration_myr - config.lookahead_myr)
    orbit = None
    if drifts:
        # Where the tide had the orbit at the start, the present and the end.
        orbit = {"km_today": float(config.host_orbit_km), "present_myr": present,
                 "eras": [{"age_myr": age,
                           **{key: round(value, 6) for key, value in
                              host_orbit_terms(config, age).items()},
                           "distance_km": round(float(config.host_orbit_km)
                                                * host_orbit_terms(config, age)["share"], 1)}
                          for age in sorted({0.0, present, float(config.duration_myr)})],
                 "moving": "outward" if config.host_orbit_recession_per_myr > 0 else "inward"}
        # When the orbit meets its innermost bound: before it, for a moon
        # pushed outward, it would have lain inside the Roche limit -- the
        # moon is younger than the history, which holds it at the limit.
        rate = float(config.host_orbit_recession_per_myr)
        meets = present + (float(config.host_orbit_floor) ** 6.5 - 1.0) / rate
        if 0.0 < meets < float(config.duration_myr):
            orbit["at_roche_limit_myr"] = round(meets, 3)
    return {"tidal_heating_wm2": config.host_tidal_heating_wm2,
            "tidal_plumes": int(config.host_tidal_plumes),
            "sub_host_lon_deg": config.host_sub_lon_deg,
            "host_light_wm2": config.host_light_wm2,
            "eclipse_share": config.host_eclipse_share,
            "day_length_hours": config.day_length_hours,
            "slow_rotation": round(float(smoothstep(*SLOW_DAY_HOURS,
                                                    float(config.day_length_hours))), 4),
            **({"orbit": orbit} if orbit else {}),
            "scope": (("The tide the moon raises on its host moves its orbit through "
                       "the run, today's orbit at the present: the tide's heat and the "
                       "plumes it raises, the host's light and eclipses, the host-locked "
                       "day and the pace of the tilt's swing follow the distance. The "
                       "eccentricity stays as today's, and the tide does not move the "
                       "plates.")
                      if drifts else
                      ("Today's orbit round the host held through the run: tidal "
                       "heat in the heat budget and its plumes fixed in the moon's "
                       "frame, the host's light and eclipses, and a host-locked day "
                       "whose slow turning widens the Hadley cells. The orbit does "
                       "not evolve, and the tide does not move the plates."))}


def save_history(history: GeologicHistory, output_dir: str,
                 selected_age_myr: Optional[float] = None,
                 render_frames: bool = True, *, progress_callback=None,
                 cancel_callback=None) -> Dict[str, object]:
    """Persist timeline metadata, numerical snapshots, and optional frames."""
    os.makedirs(output_dir, exist_ok=True)
    arrays: Dict[str, np.ndarray] = {}
    rows = []
    for index, snapshot in enumerate(history.snapshots):
        if cancel_callback is not None:
            cancel_callback()
        prefix = f"s{index:03d}"
        for name in (
                "plate_id", "crust_kind", "terrane_id", "crust_age_myr",
                "crust_thickness_km", "rift_progress", "elevation_m", "last_event",
                "last_event_myr", "temperature_c", "precipitation_mm"):
            arrays[f"{prefix}_{name}"] = getattr(snapshot.state, name)
        # What each piece of crust went through, for the viewer's ground
        # probe and its fossil and ore views (world/geologic_history_eras.py).
        for name in RECORD_FIELDS:
            if getattr(snapshot.state, name) is not None:
                arrays[f"{prefix}_{name}"] = getattr(snapshot.state, name)
        if snapshot.state.ice_thickness_m is not None:
            arrays[f"{prefix}_ice_thickness_m"] = snapshot.state.ice_thickness_m
        if snapshot.state.isostatic_depression_m is not None:
            arrays[f"{prefix}_isostatic_depression_m"] = (
                snapshot.state.isostatic_depression_m)
        arrays[f"{prefix}_plate_seed_xyz"] = snapshot.plate_seed_xyz
        arrays[f"{prefix}_plate_euler_xyz"] = snapshot.plate_euler_xyz
        arrays[f"{prefix}_plate_speed_deg_myr"] = snapshot.plate_speed_deg_myr
        arrays[f"{prefix}_plate_group_id"] = snapshot.plate_group_id
        frame = None
        if render_frames:
            frame = os.path.join("frames", f"era_{snapshot.age_myr:07.1f}_myr.png")
            render_snapshot(snapshot, os.path.join(output_dir, frame))
        rows.append({
            "index": index,
            "age_myr": snapshot.age_myr,
            "phase": snapshot.phase or cycle_phase(
                history.config, snapshot.age_myr, snapshot.last_rift_myr),
            "metrics": snapshot.metrics,
            "events_since_previous_snapshot": snapshot.events,
            "frame": frame,
            "array_prefix": prefix,
        })
        if progress_callback is not None:
            progress_callback((index + 1) / len(history.snapshots),
                              Text("Saving era {number} of {total}", number=index + 1, total=len(history.snapshots)))
    if cancel_callback is not None:
        cancel_callback()
    atomic_savez_compressed(os.path.join(output_dir, "history_data.npz"), **arrays)

    selected = history.nearest_snapshot(
        most_distinct_era_myr(history) if selected_age_myr is None
        else selected_age_myr)
    foundation = save_foundation(selected, history.config, output_dir)
    if cancel_callback is not None:
        cancel_callback()
    manifest = {
        "schema_version": 1,
        "kind": "geologic-cycle-history",
        "climate_forcing": ({"illumination_mode": "fixed",
                             "fixed_illumination_supported": True,
                             "substellar_lat_deg": history.config.substellar_lat_deg,
                             "substellar_lon_deg": history.config.substellar_lon_deg,
                             "scope": "Fixed-star thermal-history proxy: warmth laid out by the star's fixed height, the night side at the cold end; not a tidally locked circulation model."}
                            if history.config.illumination_mode == "fixed" else
                            {"illumination_mode": history.config.illumination_mode,
                             "fixed_illumination_supported": False,
                             "scope": "Rotating terrestrial thermal-history proxy; not qualification of fixed-illumination climate history."}),
        **({"giant_host": host_forcing(history.config)} if host_forcing(history.config) else {}),
        "config": _config_dict(history.config),
        **({"painted_plate_motion": history.snapshots[0].painted_plate_motion}
           if history.snapshots[0].painted_plate_motion else {}),
        "snapshots": rows,
        "event_ledger": history.event_ledger,
        "history_data_file": "history_data.npz",
        "selected_foundation": foundation,
        "feedback": feedback_description(history.config),
        "model_scope": {
            "persistent_crust_transport": True,
            "persistent_plate_identity": True,
            "dynamic_mantle_convection": False,
            # A low-degree driver, not a fluid model (``world.geologic_mantle``).
            "mantle_driver": history.config.mantle_model,
            "thermochemical_mantle_physics": False,
            "celestial_mechanics": False,
            "climate": "geological proxy; selected eras receive the full climate model later",
        },
    }
    atomic_write_json(os.path.join(output_dir, "history.json"), manifest)
    # The names are read back from the saved archive and timeline, so the
    # kept foundation learns them once both are on disk.
    past = _past_geography(output_dir, float(selected.age_myr))
    if past:
        foundation.update(past)
        atomic_write_json(os.path.join(output_dir, "selected_foundation.json"), foundation)
        manifest["selected_foundation"] = foundation
        atomic_write_json(os.path.join(output_dir, "history.json"), manifest)
    return manifest


def select_saved_foundation(history_dir: str,
                            selected_age_myr: float) -> Dict[str, object]:
    """Promote the nearest saved history snapshot without rerunning time.

    The Studio timeline calls this when an author scrubs to a promising era.
    Every numerical snapshot is already present in ``history_data.npz``; this
    function only repackages the selected arrays as the stable foundation
    contract consumed by the finished-world generator.
    """
    history_path = os.path.join(history_dir, "history.json")
    manifest = history_from_json(history_path)
    snapshots = manifest.get("snapshots") or []
    if not snapshots:
        raise ValueError("geologic history has no snapshots")
    try:
        requested = float(selected_age_myr)
    except (TypeError, ValueError) as exc:
        raise ValueError("selected geological age must be a number") from exc
    if not np.isfinite(requested):
        raise ValueError("selected geological age must be finite")
    row = min(snapshots, key=lambda item: abs(float(item["age_myr"]) - requested))
    prefix = str(row["array_prefix"])
    data_name = str(manifest.get("history_data_file") or "history_data.npz")
    data_path = os.path.join(history_dir, os.path.basename(data_name))
    raster_names = (
        "plate_id", "crust_kind", "terrane_id", "crust_age_myr",
        "crust_thickness_km", "rift_progress", "elevation_m",
        "temperature_c", "precipitation_mm")
    plate_names = (
        "plate_seed_xyz", "plate_euler_xyz", "plate_speed_deg_myr",
        "plate_group_id")
    with np.load(data_path) as data:
        arrays = {}
        for name in raster_names + plate_names:
            key = f"{prefix}_{name}"
            if key not in data.files:
                raise ValueError(f"saved geological era is missing {name}")
            arrays[name] = np.asarray(data[key]).copy()
        # The datum ``save_foundation`` writes: the era's own sea, no ice
        # weighing on the ground. The history keeps the loaded ground.
        key = f"{prefix}_isostatic_depression_m"
        depression = np.asarray(data[key]) if key in data.files else 0.0
        for name in FOUNDATION_RECORD:
            key = f"{prefix}_{name}"
            if key in data.files:
                arrays[name] = np.asarray(data[key]).copy()
    sea_level = float((row.get("metrics") or {}).get("sea_level_m") or 0.0)
    arrays["elevation_m"] = (arrays["elevation_m"] - np.float32(sea_level)
                             + depression).astype(np.float32)

    foundation_path = os.path.join(history_dir, "selected_foundation.npz")
    atomic_savez_compressed(foundation_path, **arrays)
    config = manifest.get("config") or {}
    foundation = {
        "schema_version": 1,
        "kind": "geologic-cycle-foundation",
        "selected_age_myr": float(row["age_myr"]),
        "grid": {
            "width": int(config.get("width", arrays["plate_id"].shape[1])),
            "height": int(config.get("height", arrays["plate_id"].shape[0])),
            "radius_km": float(config.get("radius_km", 6371.0)),
        },
        "seed": int(config.get("seed", 0)),
        "phase": row.get("phase"),
        "metrics": row.get("metrics") or {},
        "events_since_previous_snapshot": (
            row.get("events_since_previous_snapshot") or {}),
        "data_file": os.path.basename(foundation_path),
        **({"painted_plate_motion": manifest["painted_plate_motion"]}
           if manifest.get("painted_plate_motion") else {}),
    }
    foundation.update(_past_geography(history_dir, float(row["age_myr"])))
    atomic_write_json(
        os.path.join(history_dir, "selected_foundation.json"), foundation)
    manifest["selected_foundation"] = foundation
    atomic_write_json(history_path, manifest)
    return foundation


def _past_geography(history_dir: str, kept_age_myr: float) -> Dict[str, object]:
    """The named supercontinents before the kept era, for the foundation to
    carry into the world's lore (world/geologic_history_eras.py); nothing
    when the history cannot name them."""
    from .geologic_history_eras import past_geography
    try:
        return {"past_geography": past_geography(history_dir, kept_age_myr)}
    except (OSError, ValueError, KeyError, IndexError):
        return {}


def history_from_json(path: str) -> Dict[str, object]:
    """Read a history manifest for lightweight external tooling."""
    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    if data.get("kind") != "geologic-cycle-history":
        raise ValueError("not a geologic-cycle history manifest")
    return data
