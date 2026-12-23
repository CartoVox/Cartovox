"""
Atmosphere and ocean.

The chain is deliberately causal, so changing the land changes the weather:

    orbit + tilt -> insolation -> surface temperature
                                     |
                                     v
    zonal pressure belts + thermal lows over land -> pressure field
                                     |
                       geostrophic + frictional balance
                                     v
                                  WINDS
                                     |
       wind stress curl -> basin circulation; Ekman divergence -> upwelling
                                     v
                  OCEAN CURRENTS + UPWELLING -> SST anomalies
                                     |
                                     v
        conservative column-moisture transport, orographic + convergent
        + convective rainout -> PRECIPITATION

Everything is computed at four points in the orbit so the world has a real
seasonal cycle rather than an annual average.
"""

import threading
import time

import numpy as np

from . import grid_kernel, rain_kernel
from .moisture_transport import (projected_sampler, exchange_mix, eddy_offsets,
                                 exchange_many, weighted_exchange, zonal_variance)
from .progress import active_check, cancel_scope, checkpoint
from .config import rotation_sign
from .orbit import (annual_mean_stellar_flux, daily_mean_insolation,
                    fixed_stellar_insolation,
                    effective_obliquity, fixed_orbital_state, orbital_distance_au,
                    orbital_time_weights, REFERENCE_SOLAR_CONSTANT_WM2,
                    seasonal_response, stellar_flux_wm2)
from .sphere import Grid, smoothstep

#: The tilt ``equator_sst_c`` and ``polar_sst_c`` were calibrated at, the
#: default world's: they are the ends of its year's sunlight, and a world
#: tilted further reads its warmth on that one scale
#: (``Climate._precompute_annual``).
CALIBRATED_TILT_DEG = 24.5

RHO_AIR = 1.22
RHO_SW = 1027.0
CD = 1.5e-3

#: The wind-driven gyres (packet docs/scientific-evidence/earth-rain-5-2026-10-17).
#: Stommel's (1948, Trans. AGU 29:202-206) western boundary layer is
#: ``r / beta`` wide; 100 km at 30° is the Gulf Stream's and the Kuroshio's
#: width. The gyre's flow is carried in the upper 500 m, the depth of the
#: wind-driven thermocline, and the wind's own drift is 0.1 m/s under the
#: trades (the surface drift is a percent or two of the wind). Each row's
#: gyre is softened over 150 km north to south, and fades within 1,500 km of
#: a latitude that runs round the planet unbroken, the width of the
#: Antarctic Circumpolar Current's fronts (Orsi, Whitworth & Nowlin 1995,
#: Deep-Sea Res. I 42:641-673): a lone tip of land there does not close a
#: gyre, and the Sverdrup sum round the whole circle made a 130 Sv jet.
STOMMEL_WIDTH_KM = 100.0
GYRE_DEPTH_M = 500.0
WIND_DRIFT_MS = 0.10
GYRE_SMOOTHING_KM = 150.0
GYRE_CLOSURE_KM = 1500.0
#: Separation parameterisation: start moving the subtropical return flow
#: offshore five degrees before its simulated poleward transport zero.
#: The offshore turn spans 500 km by that zero, subject to the basin's width.
#: These are model choices, not newly calibrated Earth measurements.
WBC_SEPARATION_ADVANCE_DEG = 5.0
WBC_SEPARATION_OFFSHORE_KM = 500.0
#: The upper limb of the overturning circulation. A wind-driven gyre alone
#: feeds its western boundary current from its own interior, which the
#: Sverdrup drift brings down from higher latitudes, and returns its water in
#: a slow, broad drift across the basin. The Florida Current also carries
#: about 13 Sv of tropical water that the overturning brings north (Schmitz &
#: Richardson 1991, Deep-Sea Res. 38 Suppl. 1:S379-S409), and the cold water
#: that goes back reaches the surface again along the eastern boundaries,
#: where the thermocline is shallowest and the equatorward eastern boundary
#: currents run (the California, Canary, Humboldt and Benguela Currents).
#: Each broad basin carries such a cell on the gyre's own streamfunction:
#: ``OVERTURNING_SV`` poleward along the western boundary from the tropics
#: (full by ``OVERTURNING_RISE_DEG``), turning east between
#: ``OVERTURNING_SINK_DEG`` where the water would sink, and back towards
#: the equator within ``OVERTURNING_EASTERN_KM`` of the eastern shore. Its
#: strength follows the westerlies' stress over the sea at 40-60°, as the
#: overturning follows the westerlies' Ekman transport (Toggweiler & Samuels
#: 1995, Deep-Sea Res. I 42:477-500), at 13 Sv under Earth's
#: ``OVERTURNING_STRESS_N_M2`` (Large & Yeager 2009, Clim. Dyn. 33:341-364),
#: so calm or reversed winds have none or a reversed one. A surface proxy,
#: not a depth-resolved ocean: the deep return is represented by where its
#: water comes back up.
OVERTURNING_SV = 13.0
OVERTURNING_STRESS_N_M2 = 0.1
OVERTURNING_RISE_DEG = 15.0
OVERTURNING_SINK_DEG = (60.0, 40.0)
OVERTURNING_EASTERN_KM = 400.0
OVERTURNING_BASIN_KM = (1500.0, 3000.0)
#: Subpolar overturning branch (RD54): where a broad mid-latitude basin opens
#: poleward through a deep corridor into the subpolar/polar sea (like the
#: North Atlantic into the Norwegian and Barents Seas, unlike the shallow/
#: pinched Bering Strait or an unbroken circumpolar band), the warm upper
#: limb continues poleward as a cyclonic slope current along the eastern shore
#: (the Norwegian Atlantic Current) before sinking at 71-79 deg and returning
#: broadly on the western side.
SUBPOLAR_OVERTURNING_SHARE = 1.6
SUBPOLAR_OVERTURNING_RISE_DEG = (38.0, 52.0)
SUBPOLAR_OVERTURNING_SINK_DEG = (79.0, 71.0)
SUBPOLAR_EASTERN_KM = 150.0
SUBPOLAR_WESTERN_KM = 600.0
SUBPOLAR_CORRIDOR_DEPTH_M = 150.0
SUBPOLAR_CORRIDOR_WIDTH_KM = (700.0, 1500.0)
COASTAL_SST_CARRY_SHARE = 0.85
MARITIME_AIR_STEP_HOURS = 6.0
MARITIME_AIR_STEPS = 4
MARITIME_AIR_DECAY = 0.78
MARITIME_AIR_CAP = 0.88
MARITIME_AIR_BARRIER_KM = (1.5, 0.2)
#: The sea's warmth carried by its currents travels at their own speed and
#: is given back to the air over the time a 75 m mixed layer takes to lose
#: it at 20 W m-2 K-1 (Frankignoul, Czaja & L'Heveder 1998, J. Climate
#: 11:2310-2324): about 180 days. A normalised current with no solved speed
#: of its own is taken at 0.5 m/s, a boundary current's.
#: The wind's own drift moves the mixed layer only, but the gyre's flow fills
#: the warm water above the thermocline, ``GYRE_DEPTH_M`` deep: the Gulf
#: Stream's warmth reaches 800 m (Halkin & Rossby 1985, J. Phys. Oceanogr.
#: 15:1439-1452) and the air draws 100-200 W m-2 from it all year
#: (Josey, Kent & Taylor 1999, J. Climate 12:2856-2880), the heat of a layer
#: hundreds of metres thick and not a mixed layer's. Water the gyre carries
#: is restored over that depth, by the gyre's share of the current
#: (``Climate.current_gyre_share``). Restored over the mixed layer alone,
#: the boundary currents of the open basins were +1.6 °C at 30-35° against
#: the Gulf Stream's and Kuroshio's +3-5 (packet
#: docs/scientific-evidence/v16-climate-2026-11-10, round three).
SST_STEP_DAYS = 5.0
SST_MIXED_LAYER_M = 75.0
SST_RESTORE_DAYS = SST_MIXED_LAYER_M * RHO_SW * 3990.0 / 20.0 / 86400.0
SST_REFERENCE_MS = 0.5

#: Surface winds (packet docs/scientific-evidence/surface-wind-speeds-2026-10-16).
#: The zonal pressure bands, hPa at one bar, are Earth's zonal-mean sea-level
#: pressure: about 1,011 hPa at the equator, 1,017-1,019 under the
#: subtropical highs, about 1,009 at 60° N and 985 at 65° S (Peixoto & Oort
#: 1992, Physics of Climate, ch. 7). The Hadley contrast, trough to ridge, is
#: some 7 hPa and the ridge-to-subpolar-trough drop some 20 (the mean of the
#: two hemispheres'). The trough's poleward flank is broad, so the polar
#: easterlies stay weaker than the westerlies.
EQUATORIAL_TROUGH_HPA = 6.0
SUBTROPICAL_RIDGE_HPA = 6.5
SUBPOLAR_TROUGH_HPA = 19.0
POLAR_HIGH_HPA = 3.0
SUBPOLAR_TROUGH_EQUATORWARD_DEG = 15.0
SUBPOLAR_TROUGH_POLEWARD_DEG = 22.0
#: How far the subtropical ridge follows the sun at the solstice, degrees.
#: The subtropical highs move only some 4° either side of their mean, near
#: 30° in winter and 35-38° in summer (Peixoto & Oort 1992, ch. 7; the
#: Hadley cell's edge likewise, Hu & Fu 2007, Atmos. Chem. Phys.
#: 7:5229-5236), while the ITCZ swings twice as far and, over hot land,
#: further still. A ridge that rode the ITCZ and its land boost stood at
#: 19-21° in winter (zonal mean), so the winter westerlies' storms rained on
#: the subtropics, the driest belt sat at 17.5° and a tenth of subtropical
#: land was desert (packet docs/scientific-evidence/earth-rain-2-2026-10-16).
SUBTROPICAL_RIDGE_SHIFT_DEG = 4.0
#: The share of the subtropical ridge the summer hemisphere loses at the
#: solstice. The winter hemisphere's Hadley cell carries most of the
#: solstitial overturning and the summer one is weak (Lindzen & Hou 1988, J.
#: Atmos. Sci. 45:2416-2427; Dima & Wallace 2003, J. Atmos. Sci.
#: 60:1522-1527); the zonal-mean ridge, some 9-11 hPa over the equatorial
#: trough in winter, is some 4-6 in summer (Peixoto & Oort 1992, ch. 7). A
#: ridge as strong in summer as in winter held the summer subtropics under
#: winter's sinking air: 25-35° got its rain only in winter and two thirds
#: of Earth's over the year (packet docs/scientific-evidence/earth-rain-5-2026-10-17).
#: At 0.4 the summer ridge stood 9.9 hPa over the trough, more than Earth's,
#: and once the land boost no longer carried the monsoon to 25° its sinking
#: air held the summer 30-35° drier than before; at 0.6 it is 8.6 (packet
#: docs/scientific-evidence/tropical-heat-lows-2026-10-23).
#: The summer ridge falls where the land's heat lows stand, not around the
#: whole latitude: the summer subtropics are monsoon lows over the continents
#: and anticyclones over the oceans, and the oceans' highs are the monsoons'
#: own response (Rodwell & Hoskins 2001, J. Climate 14:3192-3211). The Azores
#: high is broader and stronger in summer than in winter (Davis et al. 1997,
#: J. Climate 10:728-744), and the southern oceans' highs keep their closed
#: summer form (Seager et al. 2003, J. Climate 16:1948-1966). Over the open
#: sea only the summer Hadley cell's own weakness is left
#: (``RIDGE_SUMMER_WEAKENING_SEA``): the southern oceans' ridge, with little
#: land under it, is lower in summer than in winter. Under a continent the
#: ridge loses ``RIDGE_SUMMER_WEAKENING``, by the land's share within the heat
#: lows' reach (``RIDGE_HEAT_LOW_SMOOTHING_KM``). Taken around the whole
#: latitude at 0.6 it weakened the ocean highs too: the trades fell to 6.0 m/s
#: against Earth's 7-8 (Risien & Chelton 2008, J. Phys. Oceanogr.
#: 38:2379-2413) and the summer westerlies to 4.3-4.6, half their winter
#: speed (packet docs/scientific-evidence/summer-ridge-over-oceans-2026-10-23).
RIDGE_SUMMER_WEAKENING = 0.75
RIDGE_SUMMER_WEAKENING_SEA = 0.2
RIDGE_HEAT_LOW_SMOOTHING_KM = 2000.0
#: The equatorial trough's width, degrees of latitude (the e-folding of its
#: Gaussian), and how much wider it runs over land. Over the oceans the ITCZ
#: is a narrow line of converging trades; over the tropical continents the
#: rain belt is broad and lies apart from the surface convergence, over Africa
#: some 15-20° of latitude in every season (Nicholson 2018, Bull. Amer. Meteor.
#: Soc. 99:337-348). At the ocean's width over land, the trough's convergence
#: reached a continent's interior only as it crossed it: equatorial lowlands
#: 800 km or more from the sea got 1,617 mm against 1,874 on Delta V11, whose
#: uplands' standing highs (packet
#: docs/scientific-evidence/tropical-heat-lows-2026-10-23) had pushed the
#: trades' convergence onto them. The width over land is
#: ``EQUATORIAL_TROUGH_WIDTH_DEG`` times 1 plus ``LAND_RAIN_BELT_WIDENING``
#: times the smoothed land share (``land_pull``): 1.135 under a continent.
#: Wider, the land took more of the planet's held rain from the seas beside
#: it and the zonal 15-20° fell under 881 mm (1.15 alone: 876), and a
#: continent's wettest equatorial core, under the trough's axis, lost some of
#: its convergence to the belt's flanks (packet
#: docs/scientific-evidence/wet-lowlands-2026-10-23).
EQUATORIAL_TROUGH_WIDTH_DEG = 11.0
LAND_RAIN_BELT_WIDENING = 0.135

#: How far behind the sun the belts over the sea run, as a share of the year.
#: The ITCZ follows the warmest surface, and the sea's mixed layer warms a
#: month or two behind the sun (here a month): over the Atlantic and Pacific
#: the ITCZ is furthest north in August-September and furthest south in
#: February-April (Mitchell & Wallace 1992, J. Climate 5:1140-1156; Waliser &
#: Gautier 1993, J. Climate 6:2162-2174). Land warms within weeks and its rain
#: belt follows the sun. Without the lag both equinox samples put the ITCZ on
#: the equator, half the year's ITCZ rain fell at 0-5° and 10-15° got two
#: thirds of Earth's rain (packet
#: docs/scientific-evidence/earth-rain-3-2026-10-16).
ITCZ_SEA_LAG_YEARS = 1.0 / 12.0
#: How far behind the sun the air over land runs, days of Earth's year: the
#: ground and the air above it store the season's heat for weeks, so the
#: spring equinox is colder than the autumn one. A first-order store whose
#: time constant is ``tan(lag) / omega``; deep inland about three weeks,
#: on a coast about a month, where the air comes in off a sea that lags
#: more. Measured on Earth's land (TerraClimate 1991-2020, quarter-means
#: centred on the solstices and equinoxes): Yakutia, Mongolia and the
#: Sahara 21-22 days, the Kazakh steppe 24, western Europe and the
#: Scandinavian coast 30-31 (docs/lake-water-balance-2026-12-10.md).
LAND_SEASON_LAG_DAYS = (21.0, 31.0)  # inland, coast
EARTH_YEAR_DAYS = 365.25
#: Snow-covered land in winter sits under a radiative inversion: a shallow
#: pool of cold, dense air. The surface between the first temperature and
#: the second is inverted from not at all to fully, at the scale sea-level
#: pressure is resolved at.
INVERSION_SURFACE_C = (0.0, -15.0)
#: A winter inversion's strength, the surface's deficit below the air a
#: kilometre or two up: this many degrees per degree the surface is below
#: freezing, up to the most. Arctic and Siberian radiosondes give 10-15 K
#: over a -25 to -35 C surface and 20-25 K at most (Bradley, Keimig & Diaz
#: 1992, J. Climate 5:1347; Serreze et al. 1992, J. Climate 5:615).
INVERSION_STRENGTH = (0.5, 20.0)  # K per K below 0 C, cap K
#: The cold pool's weight on the surface: hypsometrically, a layer some
#: 1.5 km deep that much colder raises sea-level pressure by
#: p g H / (R T^2) per kelvin, about 0.8 hPa. With the inversion above, the
#: Siberian and Mongolian winter highs, some 20 hPa above their latitude's
#: mean over a -30 C surface (ERA5 Dec-Feb climatology).
INVERSION_HPA_PER_K = 0.0
#: Both fade out between these latitudes, where the thermal term itself is
#: gone (``_thermal_pressure_weight``): nearer the pole the grid's cells are
#: too narrow east to west to hold a land-sea pressure pattern, and one that
#: varied by a hPa round the pole drove 30 m/s winds at 82-89 N.
INVERSION_POLAR_FADE_DEG = (70.0, 78.0)
#: The air over a sea is the land's for the share of its last day's travel
#: it spent over land: the land's share of the ground within this distance
#: (about a day at 10 m/s). Over an enclosed or shelf sea in winter that air
#: is the continent's, and the sea under it freezes (Hudson Bay, the Sea of
#: Okhotsk, the Bothnian Bay, the Arctic shelf seas).
SEA_AIR_FETCH_KM = 800.0
#: A sea follows its continent's winter by depth: fully where it is this
#: shallow or less (a shelf whose whole column the winter cools, stratified
#: by its rivers' fresh water), not at all from the second depth down, where
#: the open ocean's deep winter mixing and its heat keep the damping.
SEA_AIR_SHELF_DEPTH_M = (100.0, 500.0)
#: The ice shares at which a winter sea counts as land for the distance to
#: open water (``Climate._winter_open_water``): the distance is averaged
#: over them, so partial ice is partly land.
WINTER_ICE_THRESHOLDS = (0.1, 0.3, 0.5, 0.7, 0.9)
#: The shore's cold and the sea's ice feed each other; this many passes.
WINTER_OPEN_WATER_PASSES = 3
#: The subpolar trough is the mean of the travelling cyclones; over land
#: under a full inversion they fill (the cold dome steers them round it and
#: lifts them off the surface), and this share of the trough is not there:
#: the Aleutian and Icelandic lows stay over the sea, the highs over the land.
INVERSION_TROUGH_FILL = 0.0
#: The subpolar trough deepens with the season's temperature drop from the
#: subtropical ridge to the trough, as the westerlies follow the meridional
#: temperature gradient (thermal wind): strongest in winter, as on Earth.
#: Bounded to half and 1.6 times the year's depth.
SUBPOLAR_SEASONAL_LIMITS = (0.5, 1.6)
#: Share of the wind turned straight down the pressure gradient by surface
#: friction (the rest is geostrophic). At 35-55° that turns the wind 13-16°
#: across the isobars over the sea and 28-34° over land: Earth's 10-20° over
#: the ocean and 25-45° over land (Wallace & Hobbs 2006, Atmospheric Science,
#: ch. 7). Toward the equator, where rotation fades, the share rises, out to
#: 21°, which keeps the trade-wind belt diverging under the subtropical dry
#: belt.
WIND_FRICTION_SEA = 0.14
WIND_FRICTION_LAND = 0.28
WIND_FRICTION_TROPICS = 0.63
TROPICAL_FRICTION_EDGE_DEG = 21.0
#: The surface layer's friction rate, s-1: the down-gradient wind is the
#: pressure gradient's push over the air's density times this.
WIND_FRICTION_RATE_S = 6.0e-5
#: The solved wind is the wind 10 m above the sea. Over land the rougher
#: ground slows the 10 m wind: measured at stations to about half the sea's
#: (Archer & Jacobson 2005, J. Geophys. Res. 110:D12110: 3.3 m/s on land
#: against 6.6 at sea), less over open desert and steppe than among trees and
#: towns, so 0.7 over the land as a whole.
SURFACE_WIND_LAND = 0.7
#: The column's moisture rides the lower troposphere, not the 10 m wind: over
#: the sea the 10 m wind is about 0.7 of the wind above the surface layer, so
#: the moisture moves 1.4 times as fast as the saved surface wind.
MOISTURE_CARRIER_GAIN = 1.4
#: The carrier turns across the isobars 0.7 as far as the 10 m wind does
#: (packet docs/scientific-evidence/interior-rain-2026-11-06). The friction
#: shares above are the 10 m wind's. The vapour rides the boundary layer
#: and the kilometre above it, where the wind veers back toward the isobars
#: with height (the Ekman spiral: Wallace & Hobbs 2006, ch. 7; Stull 1988,
#: An Introduction to Boundary Layer Meteorology, ch. 8), so its
#: vapour-weighted wind crosses them at a smaller angle than the surface's.
#:
#: Carried at the 10 m wind's turning, the trades over equatorial land blew
#: almost straight down the pressure gradient toward the rain belt, across
#: thousands of kilometres of land, and not in from the sea along the
#: isobars. The deep lowland interiors then rained their own water: 0.68 of
#: it recycled, against about half for the western Amazon in continental
#: recycling (van der Ent et al. 2010, Water Resour. Res. 46:W09525), and
#: their rain less evaporation was 428 mm, against the Amazon's 900-1,100.
#: At 0.7 they are 0.53 recycled and 690 mm. At 0.6 the dry season of
#: equatorial land rained 1,220 mm. Turned less over land alone, the change
#: in turning at every coast drew the subtropical coasts' rain inland and
#: the subtropical seas dried (zonal 15-20° 824 mm).
#: Slightly less turning retains more sea moisture along the isobars,
#: improving the deep lowland budget without directly retuning the 10 m wind.
MOISTURE_CARRIER_TURNING = 0.68
#: The fastest the moisture's carrier may move, m/s. Earth's strongest
#: seasonal-mean winds in the lower troposphere, the low-level jets, peak near
#: 15-20 m/s (the Somali jet; Findlater 1969, QJRMS 95:362-380), while the
#: pressure solve's down-gradient flow near the equator, where rotation is
#: floored, reached 30 m/s at the surface (42 m/s carried) on a few tenths of
#: a percent of the planet. The transport takes as many substeps as its
#: fastest cell needs, so those few cells set the cost of every step (packet
#: docs/scientific-evidence/earth-rain-4-2026-10-16).
MOISTURE_CARRIER_MAX_MS = 25.0

#: Mountain blocking and barrier jets (packet
#: docs/scientific-evidence/mountain-blocking-2026-10-23). Low-level air that
#: meets a range it has too little energy to climb, at a mountain number
#: N h / U over about one, slows and lifts upstream and turns along the range
#: (Smith 1979, Adv. Geophys. 21:87-230; Pierrehumbert & Wyman 1985, J.
#: Atmos. Sci. 42:977-1003). Air near the ground can climb a crest h above it
#: only if U > N h, so the air below h - U / N is blocked (Sheppard 1956,
#: QJRMS 82:528-529), and the share of the column's vapour it holds is
#: 1 - exp(-(h - U / N) / ``VAPOUR_SCALE_HEIGHT_KM``). Each cell reads the
#: crest ahead of its own air, so on the upper slope, nearer the crest, more
#: of the air climbs. The flow feels the barrier upstream over the radius of
#: deformation N h / (f^2 + r^2)^1/2, rotation and the surface friction
#: ``WIND_FRICTION_RATE_S`` together: some 150-300 km before a mid-latitude
#: coastal range, 400-700 km before a tropical cordillera, where f alone
#: would reach across the continent. The blocked air's flow into the range
#: stops, and along the range it runs as the pressure gradient along it
#: drives it (the barrier jet, held against the range by the windward ridge
#: it raises: Parish 1982, J. Appl. Meteor. 21:925-930), at most as fast as
#: it came. That is the South American low-level jet carrying the Amazon's
#: water south along the Andes (Marengo et al. 2004, J. Climate
#: 17:2261-2280; Vera et al. 2006, BAMS 87:63-77) and the Sierra Nevada's
#: barrier jet.
#:
#: The term changes the wind and nothing else, so it is counted once. The
#: slowing air's convergence lifts it upstream through the convergence term;
#: the orographic term lifts only the air that still climbs; the moisture the
#: blocked air carries stays upstream or rides the jet, so less crosses into
#: the lee. The pressure the wind is solved from, with its sea-level reading
#: inside the tropics and its latent and monsoon lows, is not touched, and
#: those lows read this solve's rain in the next.
#: ``BLOCKING_LOOKAHEAD_KM`` are the distances along the wind at which the
#: range ahead is read, ``BLOCKING_NORMAL_SMOOTHING_KM`` the scale of the
#: high ground whose slope sets which way is into the range.
BLOCKING_LOOKAHEAD_KM = (150.0, 300.0, 450.0, 600.0, 750.0, 900.0, 1050.0, 1200.0)
BLOCKING_NORMAL_SMOOTHING_KM = 500.0
#: Air near the ground, K, at which the dry static stability N is read from
#: the planet's gravity and lapse rate: N^2 = g / T (g / c_p - lapse).
BLOCKING_REFERENCE_K = 288.0
DRY_AIR_CP = 1004.0

#: Lee descent (packet docs/scientific-evidence/rain-shadows-2026-11-07).
#: Air that crossed a range sinks down its lee and warms at the dry
#: adiabatic rate, g / c_p, so it reaches the lee far from saturation:
#: brought down D from a saturated crest, its relative humidity falls by
#: exp(-D / H), H = 1 / (g / c_p * L / (R_v T^2)) by Clausius-Clapeyron,
#: some 1.6 km on the default planet. The dried layer is the air below the
#: crest, which holds 1 - exp(-D / ``VAPOUR_SCALE_HEIGHT_KM``) of the
#: column's vapour, and rain falls off steeply as the column's humidity
#: does, by e for every 1 / ``LEE_DESCENT_RAIN_STEEPNESS`` of it (Bretherton,
#: Peters & Back 2004, J. Climate 17:1517-1528). A front, or any lift beyond
#: the inner tropics (``_inner_tropics``), raising the air of a range's lee
#: rains that share of what it would: the foehn and the rain shadow (Smith
#: 1979, Adv. Geophys. 21:87-230; Durran 1990, Meteor. Monogr. 23:59-81),
#: Patagonia and the Great Basin behind the Andes and the Sierra Nevada.
#: Inside the inner tropics the convection and convergence keep their rain:
#: applied there too, the descent dried the subtropics' land and seas (land
#: 25-30° 613 to 511 mm, zonal 15-20° 898 to 849).
#:
#: The descent a cell's air has made is read back along the moisture's
#: carrier at ``LEE_DESCENT_LOOKBACK_KM``, from the high ground it crossed
#: down to its own, and fades with the distance as the air mixes with its
#: surroundings and the ground returns its water, over the distance the
#: carrier covers in ``LEE_DESCENT_RECOVERY_HOURS``: some 1,000 km under
#: the westerlies, the breadth of Patagonia's steppe and the Great Basin.
#: The read fades out over the last ``LEE_DESCENT_TAPER_KM`` of it, so a
#: fast wind's shadow ends gradually, not at the last step.
LEE_DESCENT_LOOKBACK_KM = tuple(75.0 * k for k in range(1, 21))
LEE_DESCENT_TAPER_KM = 500.0
LEE_DESCENT_RECOVERY_HOURS = 24.0
LEE_DESCENT_RAIN_STEEPNESS = 15.6
WATER_VAPOUR_GAS_CONSTANT = 461.5
LATENT_HEAT_VAPORISATION = 2.5e6

#: Moist air lifted up a slope at w loses w dt / H of its vapour in a step,
#: H the vapour's scale height (``VAPOUR_SCALE_HEIGHT_KM``), and a share of
#: that condensate falls on the windward slope. The drying ratio, the share
#: of the incoming vapour a range takes out, is about a third to a half for
#: the Alps and Patagonia's Andes (Smith et al. 2003, QJRMS 129:433-454;
#: Smith & Evans 2007, J. Hydrometeor. 8:3-19). The ``orographic_gain`` term
#: was some 600 times weaker than this condensation and left the windward
#: slopes of the westerlies as wet as their lowlands. It rains with the
#: front's dependence on the air's humidity (``STORM_TRACK_SATURATION``)
#: and only beyond the inner tropics (``_inner_tropics``): inside them the
#: trades are shallow under their inversion, the blocking turns their low
#: air along the ranges, and the slopes rain from the convection and
#: convergence terms. Counted there too, it rained the trades' vapour onto
#: the coastal cordilleras and the basins behind them dried (deep interior
#: rain less evaporation 690 to 558 mm).
#:
#: ``SLOPE_CONDENSATION`` is the share in fair weather. In a storm track
#: (packet docs/scientific-evidence/vapour-crossing-2026-11-07) the slope
#: lifts the fronts' saturated air on the storms' own onshore winds, the
#: low-level jets of the atmospheric rivers that bring most of the
#: westerlies' orographic rain (Neiman et al. 2008, J. Hydrometeor.
#: 9:22-47), and the share rises toward ``SLOPE_CONDENSATION_STORM`` in
#: full storm activity (``STORM_TRACK_WESTERLY_MS``): all that the lift
#: cools out of the air. It rains a share 1 - exp(-lift) of what the other
#: lifts leave in a step, so it never takes more than the air holds. Summed
#: with the other lifts under their 0.9 cap, the steep subtropical
#: escarpments under onshore trades rained 13-15 m a year in a cell.
SLOPE_CONDENSATION = 0.15
SLOPE_CONDENSATION_STORM = 1.0

#: The descent that holds a slope's condensation back (packet
#: docs/scientific-evidence/windward-slopes-2026-11-12). The air forced up a
#: range condenses whatever the flow's divergence says about the cell: a
#: layer blown over rising ground thins and speeds up, so the carrier
#: diverges over every windward crest without sinking (its top rises at
#: V . grad h). Read cell by cell, that divergence held the slope term to
#: 0.69 of its lift on the windward slopes of the westerlies and 0.45 at
#: their crests. Only the large-scale descent, the carrier's divergence over
#: this distance (the storm tracks' own scale, ``STORM_TRACK_SMOOTHING_KM``),
#: suppresses it, so the subtropical highs still hold their slopes dry.
SLOPE_DESCENT_SMOOTHING_KM = 900.0

#: Sub-grid crests (packet docs/scientific-evidence/crest-heights-2026-11-07).
#: Air crossing a range comes down into its lee from the ridges, not from
#: the mean height of the ground under it. The height the lee descent falls
#: from is the ground's envelope (Wallace, Tibaldi & Simmons 1983, QJRMS
#: 109:683-717): ground standing above its mean over ``CREST_RELIEF_KM`` is
#: raised by up to ``CREST_RELIEF_SIGMAS`` times the land's spread about
#: that mean, by as much as it stands above it. Plains, valleys and the sea
#: are not raised, so the lee floor stays where it is. Read on that fixed
#: distance, the spread agrees within 6% between Sketch, Quick and Full
#: grids. The slope condensation and the blocking keep the mean ground:
#: raised for the slope term, the subtropical escarpments' wettest cells
#: rose past 12 m a year.
CREST_RELIEF_SIGMAS = 1.41
CREST_RELIEF_KM = 220.0

#: Land ice cover by warmest-season temperature, °C: none at the first value,
#: complete at the second. The ramp starts just above a glacier's equilibrium
#: line (summer mean near 0 °C; Ohmura, Kasser & Funk 1992, J. Glaciology
#: 38:397-411, the warmest sample running a degree or two above a summer
#: mean) and is half-way at -2 °C. The biome classifier draws an ice cap
#: from Köppen's line, 0 °C, where the cover is a quarter
#: (biomes.ICE_CAP_WARMEST_C).
LAND_ICE_WARM_SEASON_C = (2.0, -6.0)
#: Sea ice spreads from the freezing onset to full cover this much colder.
SEA_ICE_RAMP_C = 14.0

#: The sea keeps ``ocean_thermal_damping`` of the seasonal swing where its
#: mixed layer is shallow, in the tropics and subtropics. A slab of depth h
#: forced at the year's period keeps 1/sqrt(1 + (2 pi tau / P)^2) of its
#: equilibrium swing, tau = rho c h / L (``orbit.seasonal_response``), and
#: the winter storms of the westerlies mix the layer two to several times
#: deeper (de Boyer Montégut et al. 2004, J. Geophys. Res. 109:C12003:
#: winter mixed layers of 50-100 m in the subtropical gyres, 150-400 m at
#: 50-60°), so 2 pi tau / P grows by ``OCEAN_MIXED_LAYER_DEEPENING`` times
#: itself across these latitudes. The sea's annual range then follows
#: Earth's zonal mean (World Ocean Atlas; Levitus & Boyer 1994): about 2.5 °C
#: at 15°, 4 at 25°, 6 at 35-45°, 5 at 55°, against 5, 9, 13, 18 and 22 when
#: the sea kept a quarter of the swing everywhere.
OCEAN_MIXED_LAYER_DEEPENING = 1.0
OCEAN_MIXED_LAYER_LAT_DEG = (38.0, 60.0)
#: The air above the sea swings with the seasons more than the water under
#: it: the column holds the heat of a couple of metres of water and is
#: carried off the continents, so its seasonal range at 850 hPa over the
#: mid-latitude oceans is about twice the sea's. The westerlies follow the
#: column's temperature gradient (thermal wind), so the subpolar trough's
#: seasons (``_westerly_season_strength``) read the air over the sea at this
#: share of the swing, the share the belts were calibrated on. Read on the
#: water's own swing, the westerlies were as strong in summer as in winter
#: south of the equator.
AIR_OVER_SEA_KEPT_SHARE = 0.26

#: Land returns rain to the air as fast as sunlight can evaporate it
#: (Priestley & Taylor 1972, Mon. Weather Rev. 100:81-92: demand follows
#: net radiation times s / (s + gamma)), once the ground has thawed. The
#: share ``land_recycle`` is reached at a wet tropical surface's demand: 24
#: °C under the planet's strongest annual sunlight. Read from the temperature
#: alone, as it was, a boreal summer under 18-hour days returned under half as
#: much as the tropics and land poleward of 55° evaporated 0.18-0.2 of its rain,
#: against Earth's 0.4-0.6 (prognostic-evaporation packet, Oki & Kanae 2006,
#: Science 313:1068-1072); the cold interiors could not pass rain inland.
RECYCLE_REFERENCE_C = 24.0
#: ``land_recycle`` at which the land returns the soil's own evaporation
#: (``Climate.run(land_evaporation=...)``); a world set wetter or drier
#: returns that much more or less of it.
LAND_RECYCLE_REFERENCE = 0.68

#: Rain-out per 30000 s transport step, as a multiple of the lift terms. At 1
#: the column's moisture lasted about 17 days between evaporation and rain,
#: twice Earth's 8.9 ± 0.4 days (van der Ent & Tuinenburg 2017, HESS
#: 21:779-790), so vapour from land travelled twice as far and most of it
#: rained over the sea. At 2 it lasted about 9 days and the share of land rain
#: that land evaporated rose toward Earth's (packet
#: docs/scientific-evidence/moisture-recycling-2026-10-15). Since then the
#: rain-out over dry ground, the land's afternoon convection and the tropical
#: convergence gain shortened it to 7.6 days; at 1.9 it is about 8.2 (packet
#: docs/scientific-evidence/tropical-heat-lows-2026-10-23).
RAINOUT_EFFICIENCY = 1.9

#: Rain falling on dry ground partly evaporates on the way down. Over dry land
#: the boundary layer is deep and dry and the cloud base high, and a share of
#: the rain evaporates before it reaches the ground: about 30% below cloud
#: bases 1.6 km up over the semi-arid South African plateau (Rosenfeld & Mintz
#: 1988, J. Appl. Meteor. 27:209-215), all of it as virga under the high bases
#: of the deserts. That water stays in the passing air and travels on. Without
#: it a column over dry ground rained the same share of its water as over a
#: forest, and dry interiors stayed dry only because the land gave back less
#: than it does: land that evaporated what its soil does (Budyko's share, the
#: land-evaporation packet) rained its vapour out again on them and lost them
#: (packet docs/scientific-evidence/rain-out-over-dry-ground-2026-10-22). The
#: share evaporated rises from none on humid ground to
#: ``SUBCLOUD_EVAPORATION_MAX`` on arid ground, read by the aridity index
#: (the season's rain over its demand): humid from 0.65, arid under 0.2, the
#: UNEP classes (Middleton & Thomas 1997, World Atlas of Desertification).
#: The demand is Priestley and Taylor's (1972) for wet ground, 1.26 s/(s +
#: gamma) Rn / lambda: about 1,780 mm a year at 24 °C under the 150 W/m2 of
#: net radiation the equatorial forests take in under Earth's 418 W/m2 of
#: annual-mean equatorial sunlight, scaled by the climate's own evaporative
#: demand (``_evaporative_demand``) and the planet's sunlight. The ground's
#: rain is the solve's own over the last whole cycle of the storm wander, in
#: millimetres by the calibration of the air it started from (a warm start's,
#: or a window's saved world's) or, from dry air, by the planet's mean rain
#: (``global_mean_precip_mm``).
SUBCLOUD_EVAPORATION_MAX = 0.5
SUBCLOUD_ARIDITY = (0.2, 0.65)
WET_GROUND_DEMAND_MM = 1780.0
EARTH_EQUATOR_SUNLIGHT_WM2 = 418.0

#: Sinking air is measured against the subsidence that a quarter of the
#: planet's area exceeds. Measured against the strongest 3% of grid cells, as
#: it was, the broad and gentle descent of the Hadley cell read as a quarter
#: of full strength beside a few sharp local maxima, held back a fifth of the
#: rain, and the subtropics came out as wet as the edge of the tropics
#: (packet docs/scientific-evidence/subtropical-dry-belt-2026-10-15).
SUBSIDENCE_REFERENCE_SHARE = 0.25
#: The summer subtropical highs sink on their eastern flanks and rise on
#: their western ones (packet docs/scientific-evidence/v16-climate-2026-11-10).
#: The carrier's divergence is the boundary layer's: friction spreads the air
#: out of every high alike, so the summer sea under a high's western flank
#: sank as hard as under its eastern one. Above the boundary layer the summer
#: highs keep the Sverdrup balance beta v = f dw/dz: the lower troposphere's
#: geostrophic wind running equatorward is sinking air, poleward is rising
#: air (Rodwell & Hoskins 2001, J. Climate 14:3192-3211). So the descent adds
#: -(beta / f) v_g H, the ascent over the 3 km depth of the low-level flow
#: (under 700 hPa), to the layer's divergence over its
#: ``MIXED_LAYER_DEPTH_M``, by the summer's share of the sun's swing and
#: beyond the inner tropics, where f is too small for the balance. Only the
#: geostrophic wind counts: the Hadley and Ferrel cells' own meridional drift
#: is frictional, and its zonal mean is nothing; read from the whole wind, the
#: winter's westerly drift read as rising air everywhere at 30-35°. Read in
#: winter too, the cold continents' highs turned the air poleward up their
#: western coasts and wetted them: the west coasts at 25-35° rained 941 mm
#: against 655, the east coasts 698 against 961.
SVERDRUP_DESCENT_DEPTH_M = 3000.0

#: Frontal lift in the storm tracks, per unit of convergence gain, where the
#: surface westerlies reach ``STORM_TRACK_WESTERLY_MS`` (12 m/s since the
#: westerlies took Earth's strength; 8 against the old, weaker ones, so the
#: storm tracks keep the rain they were set to) and the air is at
#: least ``STORM_TRACK_SATURATION`` of the way to saturation. Set so that, as
#: on Earth, the storm tracks near 40-55° are the second wettest belt and
#: wetter than the subtropics on their own side (GPCP; Adler et al. 2018,
#: Atmosphere 9:138). A front's rain falls off in drier air because
#: precipitation rises steeply with the column's relative humidity
#: (Bretherton, Peters & Back 2004, J. Climate 17:1517-1528). At 0.16 the
#: storm tracks (45-60°) rained their column out in about 1.9 days, against
#: 2.7 under the ITCZ, where on Earth both take about a week (precipitable
#: water near 50 mm under 7 mm a day of rain in the ITCZ, 15-20 mm under 3 in
#: the storm tracks; Trenberth, Fasullo & Smith 2005, Clim. Dyn.
#: 24:741-758, and GPCP): the belt peaked at 40-45° and its air reached 55°
#: dry. At 0.08 they took 2.6 days against the ITCZ's 3.2, the planet's air
#: turned over in 7.6 days against Earth's 8.9, and the storm tracks still
#: rained hardest at 40-45° (1,397 mm, Earth 1,185) while 55-70° got two
#: thirds of Earth's. At 0.07 the air turns over in 7.7 days, 40-45° gets
#: 1,364 and more of the storms' vapour reaches 55-70°. At 0.06 the winter
#: fronts rained too little on 30-35° (669 mm, Earth 940) and the equatorial
#: sea out-evaporated the trades' (packet
#: docs/scientific-evidence/v16-climate-2026-11-10).
STORM_TRACK_LIFT = 0.07
STORM_TRACK_WESTERLY_MS = 12.0
STORM_TRACK_SMOOTHING_KM = 900.0
STORM_TRACK_SATURATION = 0.5
#: Cyclones form on the westerlies and travel poleward as they mature,
#: deepening into the subpolar trough and filling beyond it: the trough is
#: where the decaying storms gather, not where they stop (Hoskins & Hodges
#: 2002, J. Atmos. Sci. 59:1041-1061: genesis densest at 35-50°, lysis at
#: 55-70°). The frontal lift a latitude sees is the strongest storm track
#: equatorward of it, fading over this distance as the storms decay. With
#: the lift ending at the trough, 65-75° got a third of Earth's rain and its
#: air, never rained out, fed moisture back into the storm track (packet
#: docs/scientific-evidence/earth-rain-3-2026-10-16). Over 2,000 km the
#: decayed storms reached 75-90° at a quarter of Earth's rain; over 3,000 km,
#: as the westerlies' storms that enter the Arctic carry it (Serreze 1995,
#: Atmos.-Ocean 33:1-23), 80-90° gets a quarter more (packet
#: docs/scientific-evidence/v16-climate-2026-11-10).
STORM_DRIFT_KM = 3000.0
#: A cyclone's cold front trails equatorward of its centre, often 1,000-2,000
#: km, so frontal rain reaches the winter subtropics the storms themselves
#: never cross: fronts bring most of the rain at 30-40° and a large share at
#: 25-30° (Catto, Jakob, Berry & Nicholls 2012, Geophys. Res. Lett.
#: 39:L10805). The frontal lift a latitude sees is also the strongest storm
#: track poleward of it, fading over this distance (the fronts' reach averaged
#: over the storms' passage, all under the subtropical highs' sinking air).
#: Without it the winter storm rain stopped at the westerlies' edge; with a
#: reach of 500 km or more the winter fronts rained on the subtropical
#: deserts (packet docs/scientific-evidence/earth-rain-4-2026-10-16). That
#: was before the summer highs sank on their eastern flanks and the
#: windward slopes took their rain; since, 300 km left the subtropical seas
#: short (zonal 25-30° 766 mm, 30-35° 803, Earth 820 and 940) and the
#: storm tracks too wet (40-45° 1,352, Earth 1,185). At 400 km 25-30° gets
#: 815, 30-35° 815 and 40-45° 1,333, with the dry land and the deserts'
#: interiors as they were; at 500 km 20-25° got 918 against Earth's 820
#: (packet docs/scientific-evidence/v1-climate-2026-11-13).
FRONT_TRAIL_KM = 400.0
#: The storm track tilts poleward toward the east across every ocean basin.
#: Cyclones form off the east coasts, where the westerlies cross the warm
#: boundary currents, and run north-east (south-east in the south) as they
#: cross the basin: the North Pacific's track runs from about 38° N off Japan
#: to 50° N in the Gulf of Alaska, the North Atlantic's from 38° N off Cape
#: Hatteras to 60° N off Norway, and the southern tracks spiral poleward the
#: same way (Hoskins & Hodges 2002, J. Atmos. Sci. 59:1041-1061, and 2005,
#: J. Climate 18:4108-4129; Chang, Lee & Swanson 2002, J. Climate
#: 15:2163-2183). The eastern subtropical oceans therefore lie under the
#: subtropical highs' eastern flanks, beyond the storms' reach, and rain
#: 300-500 mm a year at 30-35° (California, Canaries, Peru-Chile, Benguela;
#: GPCP, Adler et al. 2018, Atmosphere 9:138), against 1,500-2,000 over the
#: western-boundary seas. Read from the zonal westerlies alone, the track ran
#: straight across the basins and the eastern thirds of the 30-35° seas
#: rained 894 mm, their western thirds 1,253 (Balanced 1-4; packet
#: docs/scientific-evidence/v1-b14-eastern-rain-2026-11-18).
#:
#: Each sea cell of a basin reads the storm factor ``STORM_TRACK_TILT`` km
#: poleward per km it lies downstream of the basin's middle (equatorward
#: upstream of it), at most ``STORM_TRACK_TILT_MAX_KM`` either way: 0.15 is
#: about 1.4° of latitude per 1,000 km, the North Pacific's slope and half
#: the North Atlantic's. Upstream, the track is not carried into the trades:
#: its equatorward shift fades out over the band the coast's cool-season
#: storms form in (``EAST_COAST_STORM_LAT_DEG``, from the Hadley edge). The
#: winter storms that form over the warm currents (below) climb the same
#: slope from where they form, the basin's upstream shore. Over land the
#: shift is the nearest sea's, fading inland over
#: ``EAST_COAST_STORM_REACH_KM``, so the storms come ashore where they run.
#: Measured untapered, the western seas' storms reached the trades: the
#: zonal 20-30° rained 915-926 mm against Earth's 820.
STORM_TRACK_TILT = 0.15
STORM_TRACK_TILT_MAX_KM = 900.0
#: Fronts die on the subtropical highs' eastern flanks: frontal frequency at
#: 25-35° is greatest over the western and central basins and falls off
#: over the eastern subtropical oceans, where the descending air of the
#: highs dissolves them (Berry, Reeder & Jakob 2011, Geophys. Res. Lett.
#: 38:L04809; Catto et al. 2012). The trailing fronts' reach
#: (``FRONT_TRAIL_KM``) shortens to ``FRONT_TRAIL_EAST_KM`` from the first
#: third of a broad basin (``OVERTURNING_BASIN_KM``) to its eastern wall.
FRONT_TRAIL_EAST_KM = 150.0
#: Extratropical frontal cyclogenesis requires baroclinic rotation outside the
#: inner tropics: fades in from ``hadley_edge - STORM_EXTRATROP_EDGE_DEG[0]``
#: to ``hadley_edge - STORM_EXTRATROP_EDGE_DEG[1]`` so tropical monsoon
#: westerlies do not spawn mid-latitude fronts.
STORM_EXTRATROP_EDGE_DEG = (15.0, 9.0)
#: Open-sea criterion for synoptic storm tracks and wind-fetch evaporation:
#: ocean cells whose ocean fraction within ``OPEN_OCEAN_SMOOTH_KM`` reaches
#: ``OPEN_OCEAN_SHARE_MIN`` belong to broad oceans or wide seas (Atlantic,
#: Pacific, Mediterranean, North Sea, Gulf of Mexico) rather than narrow
#: enclosed inland seas (Caspian, Red Sea, Persian Gulf).
OPEN_OCEAN_SMOOTH_KM = 450.0
OPEN_OCEAN_SHARE_MIN = 0.55
#: Synoptic cyclones cross roughly one deformation diameter
#: (``STORM_OCCLUSION_KNEE_KM``) of coastal land intact and then occlude over
#: deep continental interiors with e-folding ``STORM_OCCLUSION_DECAY_KM``;
#: extratropical subpolar-trough convergence decays toward
#: ``CONTINENTAL_CONV_FLOOR`` on the same scale.
STORM_OCCLUSION_KNEE_KM = 1300.0
STORM_OCCLUSION_DECAY_KM = 360.0
CONTINENTAL_CONV_FLOOR = 0.08
#: Short-fetch enclosed seas surrounded by continent evaporate less than open
#: ocean: ``sea_uptake`` tapers to ``ENCLOSED_SEA_UPTAKE_FLOOR`` below the
#: ``ENCLOSED_SEA_UPTAKE_SHARE`` ocean-fraction ramp.
ENCLOSED_SEA_UPTAKE_FLOOR = 0.55
ENCLOSED_SEA_UPTAKE_SHARE = (0.25, 0.55)
#: Subtropical dry heat lows stay shallow from ``hadley_edge - 19°`` to
#: ``hadley_edge - 11°`` (12-20° on Earth) out to the Hadley edge.
SHALLOW_HEAT_LOW_LAT_BELOW_EDGE_DEG = (18.5, 11.0)
#: Subtropical plateaus read sea-level-equivalent warmth in all seasons out to
#: ``hadley_edge + SUBTROPICAL_SEA_LEVEL_EXTEND_DEG``, fading over
#: ``SUBTROPICAL_SEA_LEVEL_FADE_DEG`` so winter/spring uplands do not form
#: artificial altitude-lapse anticyclones while mid-latitude plateaus (>=45°)
#: keep their own cold.
SUBTROPICAL_SEA_LEVEL_EXTEND_DEG = 4.0
SUBTROPICAL_SEA_LEVEL_FADE_DEG = 8.0
#: Summer snowmelt, thawed-soil evapotranspiration and boreal vegetation
#: moderate midsummer continental warming in mid-to-high latitudes compared
#: with snow-covered frozen winters, while dry subtropical desert interiors
#: keep full sensible heating: poleward of ``SUMMER_CONTINENTALITY_LAT_DEG``
#: above the Hadley edge, summer uses ``SUMMER_CONTINENTALITY_SHARE`` of
#: ``cfg.continentality_gain`` while winter keeps 1.
SUMMER_CONTINENTALITY_SHARE = 0.58
SUMMER_CONTINENTALITY_LAT_DEG = (5.0, 20.0)
#: Free-tropospheric coastline-roughness-free divergence starts this many
#: degrees equatorward of the Hadley edge so outer-tropical desert coasts do
#: not pick up artificial sea-to-land friction convergence in cool seasons.
SUBTROP_FREE_DIV_BELOW_EDGE_DEG = (19.0, 13.0)
#: Summer elevated plateaus (e.g. subtropical highlands up to hadley_edge + 12°)
#: act as elevated heat sources in summer rather than cold anticyclones; zero at
#: equinox and in winter so mid-latitude cool-season plateaus keep their cold.
SUMMER_PLATEAU_EXTEND_DEG = 0.0
#: Coupled continent-ocean summer monsoon inflow (Findlater/Somali cross-
#: equatorial jet reversal and warm-bay summer inflow). Strongly heated warm
#: landmasses in the outer-tropical / subtropical belt backed equatorward by
#: broad tropical ocean deepen the monsoon trough (``MONSOON_INFLOW_HPA_PER_C``)
#: and draw the oceanic equatorial trough poleward (``MONSOON_ITCZ_JUMP_SHARE``).
#: Where warm marine air feeds that trough (``MONSOON_MARINE_INFLOW_GATE``),
#: convection stays deep (``MONSOON_CONVERGENCE_GAIN``) instead of shallow dry
#: heat-low subsidence, while dry continental / lee-dried / offshore flanks
#: remain dry deserts.
MONSOON_INFLOW_HPA_PER_C = 8.8
MONSOON_INFLOW_SMOOTHING_KM = 1050.0
MONSOON_INFLOW_LAT_LO_DEG = (20.5, 27.5)
MONSOON_INFLOW_LAT_HI_OFF_DEG = (7.0, 0.0)
MONSOON_ITCZ_JUMP_SHARE = 0.62
MONSOON_AUTUMN_TAIL = 0.48
MONSOON_AUTUMN_GATE_TAIL = 0.55
MONSOON_MARINE_TRACER_STEPS = 40
MONSOON_MARINE_TRACER_DECAY = 0.978
MONSOON_MARINE_TRACER_EDDY = 0.12
MONSOON_MARINE_TRACER_EDDY_KM = 260.0
MONSOON_MARINE_INFLOW_GATE = (0.16, 0.33)
MONSOON_DEEP_LAT_BELOW_EDGE_DEG = (6.0, 1.0)
MONSOON_CONVERGENCE_GAIN = 3.8
#: Cool-season storms off the east coasts. A seasonal-mean wind blows off a
#: subtropical east coast in winter and at the equinoxes, so its storm
#: lift, read from the mean westerlies, was weak there, and its offshore
#: air dry: the 30-35° east coasts rained 81 mm at each equinox and 126 in
#: winter on the Balanced worlds, against Earth's 250-350 and 200-270
#: (Shanghai, Charleston, Durban, Buenos Aires). On Earth the cold air that
#: runs off the continents in the cool season over the warm western
#: boundary currents is where the storms form: winter cyclogenesis is
#: densest just off the east coasts of Asia and North America at 30-45°
#: (Hoskins & Hodges 2002), its explosive deepening over the Kuroshio and
#: the Gulf Stream (Sanders & Gyakum 1980, Mon. Weather Rev. 108:1589-1606),
#: and the storms' warm conveyor belts carry the current's moist air back
#: up over the coast (Eckhardt et al. 2004, J. Climate 17:218-237). A coast
#: whose sea downstream of the spin runs warm by its current gets the full
#: storm lift at ``EAST_COAST_STORM_WARMTH_C`` of warmth, out of summer,
#: fading inland over ``EAST_COAST_STORM_REACH_KM``, from the cool season's
#: ridge poleward (``EAST_COAST_STORM_LAT_DEG``, from the Hadley edge).
#:
#: Over the sea the same storms are the winter's. The seas off the east
#: coasts are the wettest of their latitude, some 1,500-2,000 mm a year at
#: 30-35° over the Kuroshio and the Gulf Stream against 300-500 over the
#: eastern subtropical oceans (GPCP; Adler et al. 2018, Atmosphere 9:138),
#: their winter rain the storms that form and deepen over the currents. The
#: seasonal-mean westerlies are weak there in winter, so the sea's storm lift
#: was the basin interior's, and the 30-35° western-boundary seas rained
#: 1,008 mm, winter their driest season of any side of the basin (Balanced
#: 1-4). In winter the sea takes the storm factor of the warm current
#: upstream of it with the spin, full at ``EAST_COAST_STORM_WARMTH_C`` and
#: decaying downstream as the storm track's storms do (``STORM_DRIFT_KM``);
#: a coast ends it. Lifted at the equinox too, the sea's storms rained out
#: the current's air the coast's equinox rain comes from: the 30-35° east
#: coasts fell from 1,312 to 1,082 mm, as when the storms were spread round
#: the current (packet docs/scientific-evidence/v16-climate-2026-11-10, round
#: three; docs/scientific-evidence/v1-b6-rain-2026-11-18).
EAST_COAST_STORM_WARMTH_C = 1.5
EAST_COAST_STORM_REACH_KM = 600.0
EAST_COAST_STORM_LAT_DEG = (-5.0, 2.0)

#: Tropical disturbances: easterly waves and the tropical cyclones some of
#: them grow into run west in the trade easterlies and rain well outside the
#: ITCZ. Cyclones alone bring about a tenth of the rain where they run and up
#: to 40% in places (Jiang & Zipser 2010, J. Climate 23:1526-1543); easterly
#: waves organise much of the rest (Reed, Norquist & Recker 1977, Mon.
#: Weather Rev. 105:317-333). They need warm water, about 26.5 °C and up, and
#: the rotation found 5° or more from the equator (Gray 1968, Mon. Weather
#: Rev. 96:669-700), and they leave the tropics as they recurve into the
#: westerlies near 20°. Their lift, per unit of convergence gain, is full in
#: easterlies of ``TROPICAL_WAVE_EASTERLY_MS`` over water at the top of
#: ``TROPICAL_WAVE_SST_C``, rises between the first two latitudes of
#: ``TROPICAL_WAVE_LAT_DEG`` and fades between the last two, and is held back
#: by sinking air and dry air like the fronts'. Without them the summer side
#: of the tropics rained only as far as the ITCZ's own convergence reached:
#: 15-20° got two thirds of Earth's rain and its seas rained a quarter of
#: what they evaporated (packet
#: docs/scientific-evidence/earth-rain-4-2026-10-16).
TROPICAL_WAVE_LIFT = 0.02
TROPICAL_WAVE_EASTERLY_MS = 4.0
TROPICAL_WAVE_SST_C = (26.0, 28.0)
TROPICAL_WAVE_LAT_DEG = (5.0, 10.0, 16.0, 22.0)
#: Inside the ITCZ the waves are the convergence zone's own organised
#: convection, which its convergence lift already rains; their lift fades
#: out where the mean flow converges at this share of its 99th percentile.
#: Counted twice there, they rained the converging air out on the ITCZ's
#: poleward edge, and the ITCZ and equatorial land fell a tenth under
#: Earth's (packet docs/scientific-evidence/earth-rain-5-2026-10-17).
TROPICAL_WAVE_CONVERGENCE_LIMIT = 0.3

#: Tropical land drew the ocean's moisture in too weakly once it evaporated
#: what its soil does (packet
#: docs/scientific-evidence/tropical-convergence-2026-10-22). Three terms:
#:
#: Convection reads the ground's warmth against the air above it. In the
#: tropics that air is nearly the same temperature everywhere at a given
#: height (Sobel, Nilsson & Polvani 2001, J. Atmos. Sci. 58:3650-3665), so
#: a plateau 1.2 km up at 23 °C is as warm against it as a 30 °C coast. Read
#: as a 23 °C surface, as it was, high ground convected like a cool sea and
#: the equatorial uplands were the driest equatorial land. The ground's
#: height is added back at the lapse rate.
#:
#: Over land convection follows the afternoon. Land rain peaks in the late
#: afternoon, over the sea at night and much more weakly (Dai 2001, J. Climate
#: 14:1112-1128; Yang & Slingo 2001, Mon. Weather Rev. 129:784-801), because
#: the ground heats the air it convects from by day: humid tropical land
#: runs some 8-10 °C between night and afternoon (New et al. 2002, Clim. Res.
#: 21:1-25), the sea under 1 °C. Land's convective warmth is its mean plus
#: half that range.
#:
#: Converging air inside the Hadley cells rises in deep convection and rains
#: the moisture it gathers; outside them convergence lifts stable air and the
#: fronts (``STORM_TRACK_LIFT``) do most of the raining. The convergence lift
#: is ``TROPICAL_CONVERGENCE_GAIN`` times as strong inside the tropics, fading
#: between 16° and 6° short of the Hadley edge (``hadley_edge_deg``).
LAND_AFTERNOON_C = 4.5
TROPICAL_CONVERGENCE_GAIN = 1.5
TROPICAL_CONVERGENCE_EDGE_DEG = (6.0, 16.0)

#: Rain over high ground falls from the vapour above it. The carried moisture
#: is the whole column's, and most of it lies low: specific humidity falls
#: off with a scale height of about 2-2.5 km, so the tropics' 45-50 mm of
#: precipitable water over the sea is a third of that over a 3 km plateau
#: (Reitan 1963, J. Appl. Meteor. 2:776-779). By day upslope winds lift the
#: valleys' moist air onto high ground, so the scale is set a little above
#: the vapour's own, at 3 km. Inside the Hadley cells
#: (``_inner_tropics``) the convergence and convection terms over land rain
#: exp(-height / ``VAPOUR_SCALE_HEIGHT_KM``) of what they would over the
#: coast; the orographic term is the low air forced up the slope and keeps
#: its strength, and the rest of the column stays in the air and travels on.
#: Without it, once tropical uplands became heat lows
#: (``LATENT_LOW_HPA_PER_MM_DAY``), the uplands rained the trades' moisture
#: as if it lay at sea level: land above 1,000 m within 10° of the equator
#: went from 707 to 1,682 mm, against the 1,000-2,000 of Earth's East African
#: and Ethiopian highlands, and the lowland interiors beside them dried.
#: Applied beyond the tropics too, at 2.5 km, it took 30-35° land under its
#: mark (444 mm; packet docs/scientific-evidence/wet-lowlands-2026-10-23).
VAPOUR_SCALE_HEIGHT_KM = 3.0

#: Tropical uplands are heat lows, not standing highs (packet
#: docs/scientific-evidence/tropical-heat-lows-2026-10-23). Two terms in the
#: sea-level pressure:
#:
#: Inside the Hadley cells (the convergence gain's fade above) the thermal
#: term reads the sea-level-equivalent warmth, as convection does: under the
#: tropics' nearly level free air a plateau is as warm against it as the
#: coast. Read from the raw surface temperature, as it was, every tropical
#: upland stood under a high of some 2.8 hPa per kilometre of height, the
#: carrier diverged over equatorial land above 800 m, and the fifth of
#: equatorial land above 1,500 m got about 670 mm. Outside the tropics the
#: free air is not level and the raw reading stands, except in summer
#: (``_summer_sea_level_lift``): a heated upland warms the air above it
#: against the free air at its height, and the Iranian, Mexican and Tibetan
#: uplands are summer heat lows. Read raw, the 25-35° land, some 900 m high
#: on the Balanced worlds, stood 0.2-3.6 °C under its latitude's mean in
#: summer, against 1.2-3.4 °C over it at sea level: a standing high over
#: every subtropical continent whose air ran equatorward down the eastern
#: coasts (packet docs/scientific-evidence/v16-climate-2026-11-10). In
#: summer the reading runs to the Hadley cells' edge and fades out over
#: ``SEA_LEVEL_READING_FADE_DEG`` beyond it. Read in every season, the
#: equinox's heat lows over the 15-30° uplands drew the edge of the tropical
#: rain belt off 10-15° (1,285 mm there on the rain-belt test's world against
#: 1,318); read so before the summer highs' own sinking
#: (``SVERDRUP_DESCENT_DEPTH_M``), the subtropical uplands drew the rain off
#: the lowlands around them (25-35° lowlands lost two fifths).
#:
#: Where it rains, the latent heat its rain releases is a heat low (Gill
#: 1980, QJRMS 106:447-462): the Amazon's, the Congo's and the Maritime
#: Continent's lows. The surface temperature misses it over land, because
#: wet ground is cooler than dry. Each mm a day of an earlier solve's rain
#: above its latitude's mean lowers the pressure ``LATENT_LOW_HPA_PER_MM_DAY``
#: hPa. Rain under the mean raises nothing: those places' pressure is their
#: warmth's. The response is equatorially trapped: full within Gill's
#: equatorial length (c / 2 beta)^1/2 and gone beyond twice it; a slower or
#: smaller planet's reaches further, never past the convergence gain's fade.
#: ``LATENT_LOW_WAVE_SPEED_MS`` lies between the dry first baroclinic mode's
#: 45-50 m/s and the 15-20 m/s of convectively coupled Kelvin waves (Wheeler
#: & Kiladis 1999, J. Atmos. Sci. 56:374-399): about 890 km (8°) on Earth.
#: At 50 m/s (9.4°) the low reached the monsoon belt and the ITCZ fell 17 mm.
#: It reads the year's rain, the convective centres that stand all year. The
#: season's own rain moved with the land's rain belt and pulled it off the
#: equator at the solstices; off the equator the season is the monsoon
#: trough's (``MONSOON_LATENT_HPA_PER_MM_DAY``). Once that trough read the
#: off-equatorial rain, 0.4 drew more of the ITCZ's sea rain onto equatorial
#: land than it needs (the packet's lever table: ITCZ 2,050 mm at 0.4 and
#: 2,053 at 0.3, equatorial land 1,811 and 1,797): at 0.3 the Maritime
#: Continent's 5-6 mm a day above its latitude's mean is a low of about 1.5
#: hPa before smoothing (packet
#: docs/scientific-evidence/subtropical-monsoon-2026-10-23).
#:
#: The low spreads over the equatorial Rossby radius (c / beta)^1/2, about
#: 1,280 km on the default planet, the scale at which a tropical heat
#: source's pressure response is balanced (Gill 1980), not over the 550 km
#: at which sea-level pressure is resolved. Spread at 550 km, each wet coast
#: and each wet range drew a low the size of itself, and the convergence of
#: a continent's lowland interior went to its edges; spread at the radius,
#: a broad wet basin is one low (packet
#: docs/scientific-evidence/wet-lowlands-2026-10-23).
#:
#: With the land's heat lows in the pressure, the land boost
#: (``itcz_land_boost``) carries less of the land's rain belt: 0.4, from
#: 0.85, at which the trough over a continent stood 17° off the equator at
#: the solstices and equatorial land rained some 290 mm a year then.
LATENT_LOW_HPA_PER_MM_DAY = 0.3
LATENT_LOW_WAVE_SPEED_MS = 36.0
SEA_LEVEL_READING_FADE_DEG = 10.0

#: The summer monsoon trough (packet
#: docs/scientific-evidence/subtropical-monsoon-2026-10-23). With the land
#: boost at 0.4 the trough over a continent no longer reached the summer
#: subtropics, and their margins dried: land at 25-30° fell from 530 to 423
#: mm and the zonal 15-25° by a ninth, most of it over the seas beside the
#: land. A monsoon's trough is the latent heat of its own rain: off the
#: equator a heat source draws in a low of its own (Gill 1980), and the
#: summer monsoons' rain over South Asia, West Africa and North America is
#: what holds the summer subtropical highs over the oceans to their west and
#: the sinking air over the deserts there (Rodwell & Hoskins 1996, QJRMS
#: 122:1385-1404; 2001, J. Climate 14:3192-3211). The rain sits where the air
#: near the ground is warm and moist, not where it is hottest (Nie, Boos &
#: Kuang 2010, J. Climate 23:4416-4428), and once the overturning reaches
#: the summer subtropics it is the monsoon's heating, not the equator's, that
#: sets it (Bordoni & Schneider 2008, Nature Geosci. 1:515-519).
#:
#: Each mm a day of an earlier solve's rain in the season, above its
#: latitude's mean, lowers the pressure ``MONSOON_LATENT_HPA_PER_MM_DAY`` hPa.
#: It reads the season, as the equatorial latent low reads the year, and
#: only beyond the equatorial Rossby radius (c / beta)^1/2, full from twice
#: it (11-23° on Earth at ``LATENT_LOW_WAVE_SPEED_MS``, 12-24° on the
#: default planet), where heating draws in a local, off-equatorial low;
#: within it the equatorial latent low's year stands. It fades out across
#: the Hadley edge (``MONSOON_TROUGH_POLEWARD_DEG``). A desert does not rain,
#: so it draws no monsoon trough, and the sinking air on the monsoon's
#: western flank stays (Rodwell & Hoskins). Off the equator the planet's
#: turning holds a heat source's low in balance, where near the equator
#: gravity waves spread the heating out and the pressure barely moves (the
#: weak temperature gradient; Sobel, Nilsson & Polvani 2001), so the same
#: rain lowers the pressure more here than in the equatorial latent low:
#: 0.7, at which the ITCZ and the 15-20° band both clear their marks. With the
#: equatorial latent low at 0.4, the 15-20° rained 871 mm at 0.5 against
#: main's 909, and at 0.8 the ITCZ fell to 2,047; read from 8° (beyond the
#: equatorial trapping) at 0.5, the ITCZ fell to 2,014. Once the land's rain
#: belt ran wider (``LAND_RAIN_BELT_WIDENING``) and rain over high ground read
#: the vapour above it (``VAPOUR_SCALE_HEIGHT_KM``), the tropical land took
#: more of the planet's held rain and the 15-20° fell under its mark at 0.7
#: (867 mm). At 0.93 it clears it (883); at 1.1 (891) the trough drew the
#: rain off the subtropical coasts' swamp forests (packet
#: docs/scientific-evidence/wet-lowlands-2026-10-23).
#:
#: A first solve has no rain yet. There the surface's heating above its
#: annual level (the seasons' mean, before the sea's currents), outside the
#: equatorial trapping, stands in for where the monsoon will rain:
#: ``MONSOON_TROUGH_HPA_PER_C`` hPa per °C, the sea weighted as the thermal
#: term weights it (``_thermal_pressure_weight``), spread at
#: ``MONSOON_TROUGH_SMOOTHING_KM``. That is the land-sea contrast of the
#: classical monsoon (Webster et al. 1998, J. Geophys. Res.
#: 103:14451-14510), and the summer seas beside the land, where the western
#: Pacific's and the Bay of Bengal's troughs lie. It is set so that a single
#: solve, a candidate card's, rains on the subtropical margins as a built
#: world does: on the Balanced worlds its dry land is 21.5% against the
#: built 21.1% (without it 25.5% against 21.4%), and the rain-belt test
#: world's single solve rains 732 mm at 15-20° (626 without it; 733 with the
#: land boost at 0.85). Read from the land alone it had to be 1.5 to clear
#: that world's 680 mm, and then its land rained more than 0.65 of its sea.
MONSOON_LATENT_HPA_PER_MM_DAY = 0.93
MONSOON_TROUGH_HPA_PER_C = 1.2
MONSOON_TROUGH_SMOOTHING_KM = 1000.0
MONSOON_TROUGH_POLEWARD_DEG = (-4.0, 4.0)

#: Transient eddies (packet docs/scientific-evidence/earth-rain-2-2026-10-16).
#: Travelling storms grow on the horizontal temperature gradient: the Eady
#: growth rate is 0.31 f |du/dz| / N, and with the thermal wind
#: |du/dz| = g |grad T| / (f T) the rotation cancels, leaving the gradient
#: (Hoskins & Valdes 1990, J. Atmos. Sci. 47:1854-1864). Their activity is
#: full where the zonal-mean sea-level temperature falls 7 °C per 1,000 km
#: poleward, as it does at 50-70°; about half that in the subtropics and
#: next to none at the equator.
EDDY_GRADIENT_C_PER_1000KM = 7.0
#: Storms carry most of the mid-latitude poleward moisture flux (Peixoto &
#: Oort 1992, ch. 12), with an eddy diffusivity of about 1-2e6 m2/s. The
#: background moisture mixing (``eddy_mixing`` over ``eddy_length_km``) is
#: about 3e5 m2/s, so in full storm activity it runs seven times as hard,
#: about 2e6.
EDDY_MIXING_STORM_GAIN = 6.0

#: Near-surface humidity over the sea. The sea evaporates into the air just
#: above it, not into the whole column the rain drains: E = rho C_E U
#: (q_s - q_a) (Fairall et al. 2003, J. Climate 16:571-591; C_E about
#: 1.2e-3). The surface air is a mixed layer of about a kilometre, fed by
#: the sea and mixed with the column above it by entrainment, which in a
#: steady layer matches the subsidence at its top (Lilly 1968, QJRMS
#: 94:292-309; Betts 1973, QJRMS 99:178-196). Where the low-level air
#: converges, as in the ITCZ, nothing descends into the layer, it stays near
#: saturation and the sea evaporates less; where it diverges under the
#: trade-wind inversion, dry air is mixed down and the sea evaporates hardest,
#: as observed (Yu 2007, J. Climate 20:5376-5390). Storms gust the wind well
#: past its seasonal mean (Monahan 2006, J. Climate 19:497-520) and stir the
#: layer. The layer's humidity is (C_E U q_s + w q_column) / (C_E U + w), so
#: the sea's uptake runs at C_E U w / (C_E U + w) against the column's
#: deficit, scaled to the trade winds' (7.3 m/s, 3e-6 s-1 divergence).
SEA_EXCHANGE_COEFFICIENT = 1.2e-3
SEA_GUST_MS = 2.0
STORM_GUST_MS = 6.0
MIXED_LAYER_DEPTH_M = 1000.0
ENTRAINMENT_MS = 0.002
STORM_ENTRAINMENT_MS = 0.001
TRADE_WIND_MS = 7.3
TRADE_DIVERGENCE_S = 3.0e-6

#: Upwelling (``Climate.upwelling_sst_cooling``, packet
#: docs/scientific-evidence/equatorial-upwelling-2026-10-15).
#: The equatorial waveguide is the deformation radius sqrt(c / beta) of the
#: first baroclinic mode, c about 2.5 m/s, some 330 km on Earth (Gill 1982,
#: Atmosphere-Ocean Dynamics, ch. 11); the cold tongue spreads over about one
#: and a half of it, so the equatorial sea averages near Earth's 27.5 °C
#: round the planet against a 29.5 °C warm pool.
#: The mixed layer, about 50 m, is warmed back by the air at some
#: 25 W m-2 K-1 (Haney 1971, J. Phys. Oceanogr. 1:241-248), which is the
#: same as an upwelling of 6e-6 m/s (half a metre a day): upwelling of that
#: speed holds the surface half way to the water below. Equatorial and coastal
#: upwelling run at 1e-5 to 1e-4 m/s, one to ten metres a day (Wyrtki 1981,
#: J. Phys. Oceanogr. 11:1205-1214; Huyer 1983, Prog. Oceanogr. 12:259-284).
#: The water that rises comes from under the mixed layer, 0.3 of the way from
#: the surface to the 4 °C deep water (about 22 °C under a 29.5 °C equatorial
#: sea, 17 °C under a 23 °C subtropical one). The thermocline deepens away
#: from a basin's eastern shore, as in the Pacific from about 50 m off Peru
#: to 200 m in the warm pool, so that water warms with distance from it; only
#: land spanning most of 500 km north to south bounds a basin. The rising
#: water spreads over about 250 km of sea, the width of the cold bands off
#: Peru, Namibia and California, and lies near the surface within twice that
#: of a coast. Deep convection fades as the sea falls below the warm pool and
#: is nearly gone some 3.5 °C under it (Graham & Barnett 1987, Science
#: 238:657-659).
UPWELLING_WAVE_SPEED_MS = 2.5
UPWELLING_WAVEGUIDE_RADII = 1.5
UPWELLING_RESTORE_MS = 6.0e-6
UPWELLING_SOURCE_SHARE = 0.3
UPWELLING_DEEP_C = 4.0
UPWELLING_TILT_KM = 6000.0
UPWELLING_BARRIER_KM = 500.0
UPWELLING_SPREAD_KM = 250.0
# 5 °C rather than 3.5: half the stable-air effect keeps equatorial land near
# Earth's (about 1,950 mm) and land rain nearer Earth's 0.69 of sea rain, at an
# ITCZ of about 2,680 mm (docs/scientific-evidence/equatorial-upwelling-2026-10-15).
UPWELLING_STABLE_C = 5.0

#: The moisture solve runs until the air has settled and only then counts
#: rain, so the saved rain is the settled pattern rather than an average that
#: includes the first days of a world with no water in its air (packet
#: docs/scientific-evidence/climate-algorithms-2026-10-16). The air has
#: settled when one full cycle of the storm wander changes its moisture by
#: less than this share (area-weighted, summed over the planet); the column's
#: moisture lives about nine days, so from dry air that takes some 100 steps.
#: Once settled the forcing repeats every cycle. A soil-fed warm solve
#: samples the next cycle at the weight of MOISTURE_AVERAGE_STEPS. The
#: remaining solves measure the complete interval.
#: ``moisture_iterations`` is the most steps a solve may take: one that has
#: not settled by then counts its last ``MOISTURE_AVERAGE_STEPS``.
MOISTURE_SETTLE_TOLERANCE = 1.0e-3
#: Dry starts and explicit sampling budgets use the original stricter test.
#: A soil-fed solve starts from the first solve's air; a soil-fed window
#: settles the same way, so a whole-planet window is the planet's solve.
MOISTURE_INITIAL_TOLERANCE = 3.0e-4
MOISTURE_AVERAGE_STEPS = 36
#: A warm-started solve (a build's final pass, a quick look's second, a local
#: rebuild's window) starts from air that settled under an earlier forcing,
#: and it relaxes to its own along one slow mode: handed the soil's
#: evaporation, a build's final pass changed its air each cycle by about two
#: thirds of the cycle before, all one way, and took 82 steps to settle.
#: When two cycles' drifts are this aligned (their cosine, area-weighted) and
#: shrink at a rate inside ``MOISTURE_EXTRAPOLATION_RATE``, the solve adds
#: the rest of that geometric series at once (``Climate._settle_ahead``) and
#: settles in 64. The air must still pass ``MOISTURE_SETTLE_TOLERANCE``
#: over a whole unaltered cycle before any rain is counted
#: (docs/scientific-evidence/climate-settle-ahead-2026-10-23).
MOISTURE_EXTRAPOLATION_ALIGNMENT = 0.85
MOISTURE_EXTRAPOLATION_RATE = (0.3, 0.85)
#: The storm wander's twelve noise fields are drawn by the season workers
#: at once from this many cells (a 256 x 128 grid) on: a run's serial
#: preamble spent 0.7 s of a 720 x 360 climate drawing them one by one.
STORM_WANDER_THREAD_CELLS = 256 * 128
#: A short solve (a preview's few steps) still lets this share of its steps
#: fill the air before counting.
MOISTURE_SPIN_UP_SHARE = 0.25


def moisture_average_steps(iterations):
    """Steps a moisture solve of at most ``iterations`` steps counts rain over."""
    iterations = max(1, int(iterations))
    return max(1, min(MOISTURE_AVERAGE_STEPS,
                      iterations - int(iterations * MOISTURE_SPIN_UP_SHARE)))


def _cancelled_class():
    """The run's cancellation, so it is never mistaken for a display failure."""
    try:
        from .jobs import GenerationCancelled
    except Exception:  # noqa: BLE001 - jobs is not importable in every context
        return type("_NeverCancelled", (BaseException,), {})
    return GenerationCancelled


_CANCELLED = _cancelled_class()


def _guarded_pace(pace):
    """Let an author's cancellation through, swallow only display failures.

    Reporting a build's progress must never be able to stop it, and stopping a
    build must never be mistaken for a reporting failure.
    """
    if pace is None:
        return None

    def report(fraction):
        try:
            pace(fraction)
        except _CANCELLED:
            raise
        except Exception:  # noqa: BLE001 - display must never fail a run
            pass

    return report


def _area_quantile(field, cell_area_km2, share):
    """The value below which ``share`` of the planet's area lies."""
    values = np.ravel(field)
    weights = np.ravel(np.broadcast_to(cell_area_km2, np.shape(field)))
    order = np.argsort(values, kind="stable")
    cumulative = np.cumsum(weights[order])
    index = int(np.searchsorted(cumulative, share * cumulative[-1]))
    return float(values[order[min(index, values.size - 1)]])


def stress_equivalent_wind(weights, u, v, gust=0.0):
    """The steady wind whose stress is the seasons' mean stress.

    Stress goes with the square of the wind, so the year's stress is the
    mean of each season's |U| U, not the stress of the year's mean wind:
    winds that turn or weaken through the year still push the sea in every
    season they blow. ``gust`` (m/s) is the weather's wind about each
    season's mean (``Climate._stress_gust``): the stress is
    (|U|^2 + gust^2)^1/2 U. Returned as a wind so the currents and the
    upwelling read it as they read any wind.
    """
    speed = np.sqrt(u ** 2 + v ** 2 + np.asarray(gust, dtype=float) ** 2)
    tau_e = np.tensordot(weights, speed * u, axes=(0, 0))
    tau_n = np.tensordot(weights, speed * v, axes=(0, 0))
    magnitude = np.sqrt(np.hypot(tau_e, tau_n))
    scale = np.divide(1.0, magnitude, out=np.zeros_like(magnitude),
                      where=magnitude > 0)
    return tau_e * scale, tau_n * scale


#: Magnus's fit has a pole at -243.12 °C: below it the exponent turns large
#: and positive and the "saturation" of air colder than any planet's
#: overflowed to infinity. Air this cold holds no water to speak of (a
#: billionth of 30 °C air's), so colder air is read at this temperature.
SATURATION_FLOOR_C = -100.0


def magnus_qsat(t_c):
    """Saturation humidity proxy, normalised to 1.0 at 30 C."""
    t_c = np.maximum(t_c, SATURATION_FLOOR_C)
    es = 6.112 * np.exp(17.62 * t_c / (243.12 + t_c))
    es30 = 6.112 * np.exp(17.62 * 30.0 / (243.12 + 30.0))
    return es / es30


#: No surface is colder than a few tens of kelvin: a world round a star a
#: ten-thousandth as bright as the Sun stands near 25 K. The calibrated
#: profile with the starlight's offset (at most -288 °C) and a negative
#: greenhouse could put a dim world's poles below absolute zero (-281 °C in
#: one Universe Sandbox orbit), so temperatures under the knee ease toward
#: the floor instead; every temperature above the knee is unchanged.
SURFACE_FLOOR_K = 20.0
SURFACE_FLOOR_KNEE_K = 70.0


def physical_temperature_c(t_c):
    """``t_c`` (°C) kept above absolute zero: itself at and above
    ``SURFACE_FLOOR_KNEE_K``, easing smoothly toward ``SURFACE_FLOOR_K``
    below it."""
    knee = SURFACE_FLOOR_KNEE_K - 273.15
    t = np.asarray(t_c, dtype=float)
    if not np.any(t < knee):
        return t_c
    span = SURFACE_FLOOR_KNEE_K - SURFACE_FLOOR_K
    eased = knee - span * (1.0 - np.exp(np.minimum(t - knee, 0.0) / span))
    return np.where(t < knee, eased, t)


#: The water cycle runs at the planet's set budget (``global_mean_precip_mm``)
#: while its seas are liquid. A world whose mean is colder than this holds
#: as much less water in its air as Clausius-Clapeyron says, and rains that
#: much less; one hotter than its seas' boiling point at its own surface
#: pressure has boiled them into the air, and its ground has almost none.
#: Before, a world at -259 °C or +297 °C still rained the full 1,100 mm a
#: year everywhere. The share never falls below ``WATER_CYCLE_MIN_SHARE``.
WATER_CYCLE_COLD_C = -30.0
WATER_CYCLE_BOIL_RAMP_C = 15.0
WATER_CYCLE_MIN_SHARE = 0.01
#: Water's latent heat of vaporisation over the gas constant, K
#: (40.66 kJ/mol / 8.314 J/mol/K), for the boiling point's pressure curve.
WATER_LATENT_OVER_R_K = 4890.0


def boiling_point_c(pressure_bar):
    """Water's boiling point, °C, at ``pressure_bar`` (Clausius-Clapeyron
    from 100 °C at one standard atmosphere)."""
    pressure = max(float(pressure_bar), 0.006)
    return 1.0 / (1.0 / 373.15 - np.log(pressure / 1.01325)
                  / WATER_LATENT_OVER_R_K) - 273.15


def water_cycle_share(mean_c, pressure_bar):
    """The share of the planet's water budget its climate can carry at a
    global mean surface temperature ``mean_c`` (°C): 1.0 for any world
    whose seas can be liquid."""
    mean_c = float(mean_c)
    share = 1.0
    if mean_c < WATER_CYCLE_COLD_C:
        share = float(magnus_qsat(mean_c) / magnus_qsat(WATER_CYCLE_COLD_C))
    boil = boiling_point_c(pressure_bar)
    if mean_c > boil - WATER_CYCLE_BOIL_RAMP_C:
        share *= float(1.0 - smoothstep(boil - WATER_CYCLE_BOIL_RAMP_C,
                                        boil + WATER_CYCLE_BOIL_RAMP_C, mean_c))
    return max(share, WATER_CYCLE_MIN_SHARE)


def ocean_freezing_onset_c(salinity_ppt):
    """Compact seawater freezing onset used by climate and saved views."""
    return -0.054 * float(salinity_ppt) + 1.89


class Climate:
    def __init__(self, grid: Grid, cfg, elevation, land, orbital_state=None,
                 sea_distance_km=None, counted_steps=None):
        self.g = grid
        # Steps a moisture solve counts rain over; None is
        # ``moisture_average_steps``. A candidate card's short solve counts
        # fewer, later (world/card_climate.py).
        self.counted_steps = counted_steps
        # A world whose seas a runaway greenhouse boiled away is solved under
        # the air the runaway left (world/runaway_greenhouse.py); every other
        # world's config comes back as it went in.
        from .runaway_greenhouse import climate_config
        cfg = climate_config(cfg)
        self.cfg = cfg
        self.elev = elevation
        self.land = land
        self.ocean = ~land
        self.elev_km = np.maximum(elevation, 0.0) / 1000.0
        self.orbit = fixed_orbital_state(cfg, orbital_state)
        self.orbital_state = self.orbit.to_dict()
        self.air_density = RHO_AIR * float(cfg.surface_pressure_bar)
        # The planet's water budget, until the year's temperatures say how
        # much of it the air can carry (``_precompute_annual``).
        self.water_cycle_share = 1.0
        self.water_budget_mm = float(cfg.global_mean_precip_mm)

        # A retrograde world turns against its orbit, so omega, and with it
        # f and beta, carry the opposite sign: the trades blow from the west
        # and the storm tracks run east to west. Nothing else about the
        # circulation model knows which way the planet spins.
        # A tilt past 90 degrees is a planet turned over, which spins
        # against its orbit too: rotation_sign reads both.
        self.spin = rotation_sign(cfg)
        omega = self.spin * 2.0 * np.pi / (cfg.day_length_hours * 3600.0)
        self.f = 2.0 * omega * np.sin(grid.lat2d)
        # A disc's warm and cold rings may be placed apart from its globe's
        # belts (world/disc_shape.py climate_lat_deg): its sunlight and its
        # belts then read the climate latitude, while the turning of its
        # winds keeps the globe's own. Every other world reads the grid's.
        from .disc_shape import climate_lat_deg, climate_lat_rad
        self.sun_lat2d = climate_lat_rad(grid.lat2d, cfg)
        self.belt_lat_deg = climate_lat_deg(grid.lat2d_deg, cfg)
        # Meridional Coriolis gradient, per metre.
        self.beta = 2.0 * omega * np.cos(grid.lat2d) / (grid.radius_km * 1000.0)

        # Distance to the sea drives continentality and moisture supply.
        # ``sea_distance_km`` is that distance measured on a finer grid than
        # this one (a candidate card's small solve, world/card_climate.py).
        from .sphere import jump_flood_distance
        if sea_distance_km is None:
            self.dist_to_sea, self._nearest_sea = jump_flood_distance(grid, self.ocean)
        else:
            self.dist_to_sea = np.where(self.ocean, 0.0, np.asarray(
                sea_distance_km, dtype=np.float64))
            self._nearest_sea = None
        self.continentality = smoothstep(0.0, 1100.0, self.dist_to_sea)

        # The moon of a giant: the host eclipses the near side's noon and
        # lights it with its own glow (world/exomoon.py). None for a planet.
        from .exomoon import HostLight, enabled as is_exomoon
        self.host_light = (HostLight(cfg, grid.lat2d, grid.lon2d)
                           if is_exomoon(cfg) else None)
        # Rings shade the winter hemisphere's sunlight
        # (world/planetary_system.py). None without rings.
        from .planet_ring import light_for_sheet
        self.habitat_light = light_for_sheet(getattr(cfg, "out_dir", None))
        from .planetary_system import RingShadow, rings
        self.ring_shadow = (RingShadow(cfg, self.sun_lat2d, self.orbit.obliquity_deg)
                            if rings(cfg) is not None else None)

        # A world in 1:1 resonance keeps one face to its star: its
        # temperature, winds, sea and storm are the standing response to
        # that one pattern of heating (world/locked_climate.py). None for
        # every other world, which reads its belts as it always has.
        from .locked_climate import LockedClimate, is_tidally_locked
        self.locked = (LockedClimate(grid, cfg, self.ocean, self.spin)
                       if is_tidally_locked(cfg) else None)

        self.seasons = {}
        self._last_moisture_diagnostic = None

    def _area_total(self, field):
        """Area-weighted total in moisture-proxy square-kilometre units."""
        # The compiled sum (world/grid_kernel.py) is this expression's.
        compiled = grid_kernel.area_total(field, self.g.cell_area_km2)
        if compiled is not None:
            return compiled
        return float(np.sum(
            np.asarray(field, dtype=float) * self.g.cell_area_km2,
            dtype=np.float64))

    # ------------------------------------------------------------------
    # Insolation
    # ------------------------------------------------------------------

    def declination(self, phase):
        """Solar declination, radians. phase 0 = northern midwinter."""
        from .orbit import solar_declination
        if self.cfg.illumination_mode == "fixed":
            return np.deg2rad(self.cfg.substellar_lat_deg)
        return solar_declination(self.orbit.obliquity_deg, phase)

    def insolation(self, decl, phase=0.0):
        """Daily-mean top-of-atmosphere flux, W/m^2. Handles polar day/night."""
        if self.cfg.illumination_mode == "fixed":
            q = fixed_stellar_insolation(
                self.sun_lat2d, self.g.lon2d, self.cfg.substellar_lat_deg,
                self.cfg.substellar_lon_deg, float(stellar_flux_wm2(self.orbit, phase)))
            if self.locked is not None and self.ring_shadow is not None:
                # A locked world's rings cast one shadow that never moves.
                q = q * self.locked.ring_transmission(self.ring_shadow.spec)
            return q
        flux = float(stellar_flux_wm2(self.orbit, phase))
        # Diurnal insolation is constant along a parallel. Apply any
        # longitude-dependent shadows afterwards, on the complete grid.
        lat = self.sun_lat2d
        if type(self.g) is Grid and np.all(lat == lat[:, :1]):
            q = np.broadcast_to(daily_mean_insolation(lat[:, :1], decl, flux), lat.shape).copy()
        else:
            q = daily_mean_insolation(lat, decl, flux)
        if self.ring_shadow is not None:
            q = self.ring_shadow.apply(q, float(decl), float(phase))
        if self.habitat_light is not None:
            lat_rad = self.sun_lat2d[:, 0]
            transmission, _ = self.habitat_light.planet_day(lat_rad, phase)
            ringshine = self.habitat_light.ringshine_at(lat_rad)
            q = q * transmission[:, None] + flux * ringshine[:, None] * 0.5
        if self.host_light is not None:
            q = self.host_light.apply(q, float(decl), flux)
        return q

    # ------------------------------------------------------------------
    # Temperature
    # ------------------------------------------------------------------

    def _shape(self, q):
        """
        Absorbed-sunlight profile, smoothed hard to stand in for the meridional
        heat transport that keeps real poles far warmer than radiative
        equilibrium. The exponent sets how flat the mid-latitudes come out.
        """
        # The stencil preserves zonal symmetry. A single column has the
        # same north/south neighbours, and longitude diffusion is the
        # identity. Test the actual forcing: fixed suns and shadows can
        # have structure in longitude even on a round planet.
        zonal = type(self.g) is Grid and np.all(q == q[:, :1])
        forcing = q[:, :1] if zonal else q
        qn = np.clip(forcing / max(self._shape_sun, 1e-9), 0.0, 2.5)
        if zonal:
            column = self.g._stencil_cpu(qn ** self.cfg.temp_profile_exponent,
                                         self.cfg.heat_transport_passes, .55)
            return np.broadcast_to(column, q.shape)
        return self.g.smooth(qn ** self.cfg.temp_profile_exponent,
                             passes=self.cfg.heat_transport_passes, weight=0.55)

    def _to_temp(self, shape):
        cfg = self.cfg
        f = (shape - self._shape_lo) / max(self._shape_hi - self._shape_lo, 1e-9)
        return cfg.polar_sst_c + (cfg.equator_sst_c - cfg.polar_sst_c) * f

    def _calibrated_annual_sunlight(self, phases, weights, own):
        """The year's sunlight the temperature scale reads its ends from.

        For a tilt past ``CALIBRATED_TILT_DEG``, the sunlight at that tilt on
        this planet's own orbit, star and ground. ``own`` itself for a tilt up
        to it, whose equator and pole temperatures stay its ends as they
        always were, and for a star that stands still, which has no tilt to
        read.
        """
        tilt = effective_obliquity(self.orbit.obliquity_deg)
        if self.habitat_light is not None:
            # Calibrate on the unobstructed globe. Renormalising on the shaded
            # latitudes would warm the rest of the planet to compensate.
            from .orbit import solar_declination
            stack = [daily_mean_insolation(self.sun_lat2d, solar_declination(min(tilt, CALIBRATED_TILT_DEG), p),
                                           float(stellar_flux_wm2(self.orbit, p))) for p in phases]
            return np.tensordot(weights, np.stack(stack), axes=(0, 0))
        if self.cfg.illumination_mode == "fixed" or tilt <= CALIBRATED_TILT_DEG:
            return own
        from .orbit import solar_declination
        stack = np.stack([
            self.insolation(solar_declination(CALIBRATED_TILT_DEG, p), p)
            for p in phases])
        return np.tensordot(weights, stack, axes=(0, 0))

    def _precompute_annual(self):
        """
        Annual mean temperature, computed once, with no feedback iteration.

        An iterated ice-albedo feedback combined with a fixed temperature scale
        is bistable: the ice line runs away, the profile stops being monotone in
        latitude, and the calibration then anchors itself to the wrong cells --
        which inverts the whole map, equator colder than the mid-latitudes.
        Since the equator and pole temperatures are configuration inputs anyway,
        the stable formulation is to prescribe the profile shape and apply ice
        cooling once, bounded.
        """
        cfg, g = self.cfg, self.g
        # Memos made from the configuration are this run's alone: the
        # winter's damping (continentality gain, ice, year length), the
        # belts' land share (pressure smoothing) and the air's gain over the
        # sea (ocean damping, year length). A climate run again with another
        # configuration must solve as a fresh one would; a memo kept from
        # the last run (the winter's damping, until the currents' ice reset
        # it) put the old setting into the new run's preliminary winds.
        # Memos of the terrain alone (``_open_ocean_geometry``,
        # ``_basin_tilt``) hold for the climate's life.
        self._winter_damp = self._belt_land_cached = self._air_gain = None
        phases = np.linspace(0.0, 1.0, 12, endpoint=False)
        orbital_weights = orbital_time_weights(self.orbit, phases)
        q_stack = np.stack([
            self.insolation(self.declination(p), p) for p in phases])
        q_ann = np.tensordot(orbital_weights, q_stack, axes=(0, 0))
        self.q_annual = q_ann
        self._insol_ref = float(q_ann.max())

        # The annual *level* comes from the annual mean insolation: over a year
        # the surface integrates the energy it receives, so a high-tilt pole
        # collecting more total sunlight than the equator really is the warm end
        # of that planet.
        # The equator and pole temperatures are this sunlight's ends at the
        # tilt they were calibrated at (``CALIBRATED_TILT_DEG``), so a world
        # tilted further reads its own sunlight on that one scale: its sun
        # shared out more evenly warms its poles and cools its equator.
        # Stretched onto each tilt's own ends instead, a 45-degree world's 18%
        # fall in sunlight from equator to pole was as steep as the default's
        # 56%, and past 54 degrees the wide equator took the polar temperature
        # and froze the planet.
        reference = self._calibrated_annual_sunlight(phases, orbital_weights, q_ann)
        self._shape_sun = float(reference.max())
        reference_shape = self._shape(reference)
        self._shape_lo = float(reference_shape.min())
        self._shape_hi = float(reference_shape.max())
        shape = reference_shape if reference is q_ann else self._shape(q_ann)
        base = self._to_temp(shape)

        # The profile above intentionally calibrates its *shape* to the
        # configured equator/pole temperatures. Restore the energy level here:
        # luminosity and distance must not disappear merely because the shape
        # is normalised. At the legacy L=1, a=1, e=0 defaults this is exactly 0.
        mean_flux = annual_mean_stellar_flux(self.orbit)
        if self.host_light is not None:
            # Less the year's eclipses, with the host's light and the tidal
            # heat as the starlight that would match them.
            mean_flux = self.host_light.mean_flux(mean_flux)
        flux_ratio = mean_flux / REFERENCE_SOLAR_CONSTANT_WM2
        self.radiative_temperature_offset_c = float(
            288.0 * (flux_ratio ** 0.25 - 1.0))
        self.pressure_temperature_offset_c = float(
            5.5 * np.log2(max(float(cfg.surface_pressure_bar), 0.01)))
        self.greenhouse_temperature_offset_c = float(
            cfg.atmospheric_greenhouse_c)

        # Salt water freezes below fresh water. The linear term is a compact
        # approximation around Earthlike salinity, preserving the legacy
        # 0..-14 C transition at 35 ppt while shifting ocean ice appropriately.
        ocean_onset = ocean_freezing_onset_c(cfg.ocean_salinity_ppt)
        fixed_offset = (self.radiative_temperature_offset_c
                        + self.pressure_temperature_offset_c
                        + self.greenhouse_temperature_offset_c)
        if self.locked is not None:
            # Radiative balance with the air's and the sea's transport of
            # the day's heat, at the planet's own energy level, in place of
            # the calibrated equator-to-pole profile.
            self._locked_offset_c = fixed_offset
            base = self._profile(q_ann)
        held_level = self._held_season_level(phases, q_stack, orbital_weights)
        if held_level is not None:
            base = base + held_level
        pre_ice = (base + fixed_offset
                   - self.elev_km * cfg.lapse_rate_c_per_km)

        # The seasonal *anomaly* is measured against the mean of the seasonal
        # fields, not against the level above. Those two are not equal -- the
        # response curve is non-linear, so the mean of the seasons differs from
        # the season of the mean -- and subtracting the wrong one leaves the
        # swing with a non-zero mean, which quietly biases every annual
        # temperature on the planet. Defining it this way makes the swing
        # average to zero by construction, so the annual mean is exactly the
        # level and the two definitions can never drift apart again.
        # The annual mean has consumed these twelve flux planes. Replace each
        # with its temperature profile, keeping the same plane order for the
        # weighted reduction and the same profile precision as np.stack.
        first_profile = self._profile(q_stack[0])
        seasonal_stack = (q_stack if first_profile.dtype == q_stack.dtype
                          else np.empty(q_stack.shape, dtype=first_profile.dtype))
        seasonal_stack[0] = first_profile
        del first_profile
        for index in range(1, len(phases)):
            seasonal_stack[index] = self._profile(q_stack[index])
        self._seasonal_ref = np.tensordot(
            orbital_weights, seasonal_stack, axes=(0, 0))

        # Land keeps ice only where the summer cannot clear the winter's snow,
        # so it is the warm season, not the year, that decides it: a glacier's
        # equilibrium line sits where the summer mean is near 0 °C (Ohmura,
        # Kasser & Funk 1992). Reading the annual mean instead glaciated every
        # permafrost lowland -- the Siberian and Canadian tundra average -10 °C
        # over the year but reach +5 to +15 °C in July -- and the ice then
        # chilled and damped the very summers that should have melted it.
        # The warm season here is the undamped-by-ice swing about the same
        # pre-ice level, so the diagnosis is applied once, like the rest.
        land_damp = self._kept_swing(cfg.land_thermal_damping * (
            1.0 + cfg.continentality_gain * self.continentality))
        warm_swing = np.clip(
            seasonal_stack.max(axis=0) - self._seasonal_ref,
            -cfg.max_seasonal_swing_c, cfg.max_seasonal_swing_c)
        pre_ice_warm = pre_ice + warm_swing * land_damp
        # The coldest phase's swing, for the winter's open water
        # (``_winter_open_water``).
        self._cold_swing = np.clip(
            seasonal_stack.min(axis=0) - self._seasonal_ref,
            -cfg.max_seasonal_swing_c, cfg.max_seasonal_swing_c)

        # A built ice sheet outlasts summers that could never have started
        # it: its surface stands kilometres up and stays white, so it keeps
        # its own summers cold. ``ice_sheet_hold_c`` is how much warmer a
        # bare-ground summer the sheets of an ice age hold against.
        hold = float(cfg.ice_sheet_hold_c)

        def ice_field(delta):
            land_ice = smoothstep(LAND_ICE_WARM_SEASON_C[0] + hold,
                                  LAND_ICE_WARM_SEASON_C[1] + hold,
                                  pre_ice_warm + delta)
            ocean_ice = smoothstep(ocean_onset, ocean_onset - SEA_ICE_RAMP_C,
                                   pre_ice + delta)
            return np.where(self.ocean, ocean_ice, land_ice)

        target = float(cfg.target_ice_fraction)
        self.ice_target_temperature_offset_c = 0.0
        held = getattr(self, "_held_ice_offset_c", None)
        if held is not None:
            # A window solve holds the saved world's calibration
            # (climate_window.ClimateBoundary.ice_offset_c).
            self.ice_target_temperature_offset_c = float(held)
        elif target >= 0.0:
            lo, hi = -200.0, 200.0
            area = g.cell_area_km2
            for _ in range(48):
                mid = (lo + hi) * 0.5
                cover = float(np.average(ice_field(mid), weights=area))
                if cover > target:
                    lo = mid  # too much ice: warm the target field
                else:
                    hi = mid
            self.ice_target_temperature_offset_c = (lo + hi) * 0.5

        self.ice_fraction = ice_field(self.ice_target_temperature_offset_c)
        self.realized_ice_fraction = float(np.average(
            self.ice_fraction, weights=g.cell_area_km2))
        # The ice sheets stand above the ground they cover, and the air over
        # them is measured at their surface (world/ice_sheets.py). Their
        # extent is decided on the bare ground above, once, like the rest.
        from .ice_sheets import ice_sheet_thickness
        self.ice_thickness_m = ice_sheet_thickness(
            g, cfg, self.elev, self.ice_fraction, self.land)
        self.surface_km = self.elev_km + self.ice_thickness_m / 1000.0
        self._annual_base = base
        self._annual_mean_raw = g.smooth(
            base - cfg.ice_albedo_cooling_c * self.ice_fraction
            + fixed_offset + self.ice_target_temperature_offset_c,
            passes=4, weight=0.4)
        # The water the climate can carry at this planet's mean temperature
        # (``water_cycle_share``): the whole budget for any world with
        # liquid seas.
        self.water_cycle_share = water_cycle_share(
            np.average(physical_temperature_c(self._annual_mean_raw),
                       weights=g.cell_area_km2),
            cfg.surface_pressure_bar)
        self.water_budget_mm = float(cfg.global_mean_precip_mm) * self.water_cycle_share
        self.winter_continentality = self._winter_open_water()
        self._cold_swing = None
        if self.locked is not None:
            # The day-night contrast the winds and the jet are driven by,
            # and the storm the rain and the sea read.
            locked = self.locked
            locked.remember_contrast(self._annual_mean_raw)
            mean_k = self._locked_mean_k(q_ann)
            self._locked_storm = locked.storm(mean_k)
            self._locked_gill = locked.gill_pattern()
            self._locked_jet = locked.jet_ms(cfg.max_wind_ms)
            self.tidal_lock = locked.summary()

    def _profile(self, q):
        """The temperature profile, °C before the fixed offsets, under the
        sunlight ``q``: the calibrated equator-to-pole shape on a spinning
        world, radiative balance with its transport on a locked one."""
        if self.locked is None:
            return self._to_temp(self._shape(q))
        return (self.locked.temperature_c(q, self._locked_mean_k(q))
                - self._locked_offset_c)

    def _locked_mean_k(self, q):
        """A locked world's global-mean level, K, under the sunlight ``q``:
        the calibrated Earth's mean scaled by the starlight's fourth root,
        with the air's pressure and greenhouse warming, as the offsets in
        ``_precompute_annual`` read it."""
        from .locked_climate import REFERENCE_MEAN_K
        mean_flux = 4.0 * float(np.average(q, weights=self.g.cell_area_km2))
        ratio = max(mean_flux, 1e-9) / REFERENCE_SOLAR_CONSTANT_WM2
        return (REFERENCE_MEAN_K * ratio ** 0.25
                + self.pressure_temperature_offset_c
                + self.greenhouse_temperature_offset_c)

    def _winter_open_water(self):
        """Continentality in winter: the distance to OPEN water, a frozen
        sea counting as land. Its ice lets no heat through, so a winter-
        frozen bay's shore has an interior's winter (Churchill, on Hudson
        Bay, -26 C in January). Frozen is the model's own winter sea ice
        (``SEA_ICE_RAMP_C`` on the coldest phase's air, the land's cold
        carried over it by ``_sea_air``), read fractionally: the distance is
        averaged over ``WINTER_ICE_THRESHOLDS``, so a sea 40% iced is land
        at 40% of them. The shore's cold and the sea's ice feed each other,
        so it is taken ``WINTER_OPEN_WATER_PASSES`` times."""
        cfg = self.cfg
        cont = self.continentality
        if (self.locked is not None or cfg.illumination_mode == "fixed"
                or not np.any(self.ocean) or not np.any(self.land)):
            return cont
        from .sphere import jump_flood_distance
        onset = ocean_freezing_onset_c(cfg.ocean_salinity_ppt)
        sea_damp = self._kept_swing(self._sea_kept_share())
        for _ in range(WINTER_OPEN_WATER_PASSES):
            self.winter_continentality = cont
            land_damp = self._kept_swing(cfg.land_thermal_damping * (
                1.0 + cfg.continentality_gain * cont))
            damp = np.where(self.ocean, sea_damp, land_damp) * (1.0 - 0.45 * self.ice_fraction)
            t = physical_temperature_c(self._annual_mean_raw + self._cold_swing * damp
                                       - self.surface_km * cfg.lapse_rate_c_per_km)
            t = self._sea_air(t - self._inversion_deficit(t))
            ice = np.where(self.ocean, smoothstep(onset, onset - SEA_ICE_RAMP_C, t), 0.0)
            if not np.any(ice > WINTER_ICE_THRESHOLDS[0]):
                return cont
            share = np.zeros_like(cont)
            for threshold in WINTER_ICE_THRESHOLDS:
                water = self.ocean & (ice < threshold)
                if np.any(water):
                    dist, _ = jump_flood_distance(self.g, water)
                    share += smoothstep(0.0, 1100.0, np.maximum(self.dist_to_sea, dist))
                else:
                    share += 1.0
            cont = np.where(self.ocean, self.continentality, share / len(WINTER_ICE_THRESHOLDS))
        return cont

    def base_temperature(self, decl, phase=0.0, *, _damping=None):
        """Surface temperature before ocean-current and wind corrections."""
        cfg = self.cfg
        seasonal = self._profile(self.insolation(decl, phase))
        # Bound the swing. When the annual profile is nearly flat -- which it is
        # on a high-tilt world, where every latitude ends up with a similar
        # yearly total -- the rescale onto [polar, equator] has an enormous gain,
        # and a season with no sunlight at all maps to hundreds of degrees below
        # zero. The rail only binds in extreme configurations.
        swing = np.clip(seasonal - self._seasonal_ref,
                        -self.cfg.max_seasonal_swing_c, self.cfg.max_seasonal_swing_c)
        lag = self._land_season_lag()
        if lag is not None:
            # The land runs behind the sun (``LAND_SEASON_LAG_DAYS``): its
            # swing is the one the sun drove some weeks before, from the
            # coast's delay to the interior's. A delay keeps the year's
            # warmest and coldest as warm and as cold, only later, and the
            # annual mean where it was, whatever the shape of the sun's
            # year (polar night included): spring still holds the winter's
            # cold, autumn the summer's warmth.
            inland, (coast_delay, inland_delay) = lag
            m = self.cfg.max_seasonal_swing_c
            coast, interior = (np.clip(self._profile(self.insolation(self.declination(q), q))
                                       - self._seasonal_ref, -m, m)
                               for q in (phase - coast_delay, phase - inland_delay))
            swing = np.where(self.ocean, swing, coast + (interior - coast) * inland)

        # Thermal inertia. Water damps the seasonal signal hard; land follows
        # the sun far more closely, and the further from the sea the closer it
        # follows. Ice damps it too: in summer that energy goes into melting
        # rather than into raising the temperature, which is what stops polar
        # summers from running hotter than the tropics under 24-hour daylight.
        damp = _damping if _damping is not None else self._thermal_damping()
        # The winter half of the swing is damped by the winter's open water
        # (``_winter_open_water``).
        damp = np.where(swing < 0.0, self._winter_damping(), damp)

        t = self._annual_mean_raw + swing * damp
        t = physical_temperature_c(t - self.surface_km * cfg.lapse_rate_c_per_km)
        # Under a winter inversion the surface is colder than the air above
        # it by the inversion's strength (``INVERSION_STRENGTH``): the same
        # deficit whose weight raises the winter highs (``pressure_field``).
        t = t - self._inversion_deficit(t)
        # The air over an enclosed or shelf sea brings the land's cold.
        return self._sea_air(t)

    def _inversion_deficit(self, temp):
        """How much colder a winter inversion leaves the land's surface than
        the air above it, kelvin, from the temperature the sun and the
        season give it (``INVERSION_STRENGTH``); not on an ice sheet, whose
        cold air drains off it (``_winter_inversion``)."""
        rate, most = INVERSION_STRENGTH
        return np.clip(-rate * np.asarray(temp, dtype=float), 0.0, most) * self._surface_inversion_share()

    def _surface_inversion_share(self):
        """``_inversion_share`` faded toward the pole as the pressure's is
        (``_inversion_reach``): one inversion feeds both."""
        return self._inversion_share() * self._inversion_reach()

    def _inversion_share(self):
        """Where a winter inversion forms in full: calm, clear air far from
        open water (``continentality``), off ice sheets. A coast's sea
        breezes and storms keep mixing it; the deepest are in continental
        interiors and basins (Serreze et al. 1992; Bradley et al. 1992)."""
        # Before the annual level is made there is no ice field: no sheet.
        ice = getattr(self, "ice_fraction", 0.0)
        return np.where(self.land, (1.0 - ice)
                        * getattr(self, "winter_continentality", self.continentality), 0.0)

    def _before_inversion(self, temp):
        """The temperature above the inversion, from the surface's: the
        exact inverse of ``base_temperature``'s cooling, so the pressure
        reads the same deficit the surface took."""
        rate, most = INVERSION_STRENGTH
        t = np.asarray(temp, dtype=float)
        share = self._surface_inversion_share()
        knee = -(most / rate) * (1.0 + rate * share)
        above = np.where(t >= knee, t / (1.0 + rate * share), t + most * share)
        return np.where(t < 0.0, above, t)

    def _enclosed_sea_reach(self):
        """How much of the land's air an enclosed or shelf sea's air is,
        0-1: its share of land within ``SEA_AIR_FETCH_KM``, faded out over
        deep water (``SEA_AIR_SHELF_DEPTH_M``), whose heat the air cannot
        overcome. Made once."""
        reach = getattr(self, "_sea_air_reach", None)
        if reach is None:
            share = self.g.smooth_km(self.land.astype(float), SEA_AIR_FETCH_KM)
            depth = -np.asarray(self.elev, dtype=float)
            shallow_m, deep_m = SEA_AIR_SHELF_DEPTH_M
            reach = self._sea_air_reach = np.where(
                self.ocean, np.clip(share, 0.0, 1.0) * smoothstep(deep_m, shallow_m, depth), 0.0)
            self._sea_air_share = np.maximum(share, 1e-6)
        return reach

    def _cold_pool(self, temp):
        """The air above a winter inversion and how fully the inversion
        forms, 0-1, over land (``_inversion_share``) and over a frozen
        enclosed sea: snow on sea ice radiates like snow on land, so the
        ice the moisture solve lays on the sea (``SEA_ICE_RAMP_C``) carries
        the cold pool across it, in proportion to the sea's enclosure
        (``_enclosed_sea_reach``). The sea's surface already took the
        land's cold air (``_sea_air``), so it reads as the air above."""
        t = np.asarray(temp, dtype=float)
        onset = ocean_freezing_onset_c(self.cfg.ocean_salinity_ppt)
        iced = smoothstep(onset, onset - SEA_ICE_RAMP_C, t)
        share = self._inversion_share() + self._enclosed_sea_reach() * iced
        return np.where(self.land, self._before_inversion(t), t), share

    def _sea_air(self, temp):
        """Over the sea, the air colder for the land it crossed
        (``SEA_AIR_FETCH_KM``, ``SEA_AIR_SHELF_DEPTH_M``)."""
        reach = self._enclosed_sea_reach()
        if not np.any(reach > 0.0):
            return temp
        t = np.asarray(temp, dtype=float)
        land_air = self.g.smooth_km(np.where(self.land, t, 0.0), SEA_AIR_FETCH_KM) \
            / self._sea_air_share
        # The sea's heat holds its air until it freezes: the land's air takes
        # over as far as it would ice the sea (the moisture solve's own ramp,
        # ``SEA_ICE_RAMP_C``), so a tropical gulf in its dry season keeps its
        # warm water's air.
        onset = ocean_freezing_onset_c(self.cfg.ocean_salinity_ppt)
        freezing = smoothstep(onset, onset - SEA_ICE_RAMP_C, land_air)
        return t + reach * freezing * np.minimum(land_air - t, 0.0)

    def _land_season_lag(self):
        """How far the land runs behind the sun: each cell's share of the
        way inland (``continentality``) and the coast's and the interior's
        delays, as fractions of this planet's year. A store's time constant
        is fixed, so a longer year's season outruns it less: the phase lag
        is arctan(omega tau). None where the seasons do not come from the
        sun's declination."""
        if self.cfg.illumination_mode == "fixed" or self.locked is not None:
            return None
        cfg = self.cfg
        year_days = float(cfg.year_length_days) * float(cfg.day_length_hours) / 24.0

        def delay(days):
            tangent = np.tan(2.0 * np.pi * days / EARTH_YEAR_DAYS) * EARTH_YEAR_DAYS / max(year_days, 1e-6)
            return float(np.arctan(tangent)) / (2.0 * np.pi)

        inland, coast = LAND_SEASON_LAG_DAYS
        return self.continentality, (delay(coast), delay(inland))

    def _kept_swing(self, share):
        """The calibrated share of the seasonal swing, for this planet's year.

        The damping settings are the share kept over a year of the default
        world's length; a longer year lets the sea warm through its summer
        and a shorter one averages the seasons away
        (``orbit.seasonal_response``).
        """
        cfg = self.cfg
        kept = seasonal_response(
            share, float(cfg.year_length_days) * float(cfg.day_length_hours))
        # The author's own seasons (world/author_seasons.py).
        strength = float(getattr(cfg, "season_strength", 1.0))
        return kept if strength == 1.0 else kept * strength

    def _held_season_level(self, phases, q_stack, orbital_weights):
        """How far the year's level moves, kelvin, when the author holds the
        year at its winter or its summer (world/author_seasons.py): the share
        of the swing taken away, from the yearly mean to the held end of each
        place's own year. None when nothing is held."""
        from .author_seasons import choice
        cfg = self.cfg
        strength, hold = choice(cfg)
        if strength == 1.0 or hold == "year" or self.locked is not None:
            return None
        stack = np.stack([self._profile(q) for q in q_stack])
        swing = stack - np.tensordot(orbital_weights, stack, axes=(0, 0))
        most = cfg.max_seasonal_swing_c
        if hold == "winter":
            end = np.clip(swing.min(axis=0), -most, 0.0)
            inland = self.continentality
        else:
            end = np.clip(swing.max(axis=0), 0.0, most)
            high_lat = smoothstep(
                float(cfg.hadley_edge_deg) + SUMMER_CONTINENTALITY_LAT_DEG[0],
                float(cfg.hadley_edge_deg) + SUMMER_CONTINENTALITY_LAT_DEG[1],
                np.abs(self.belt_lat_deg))
            inland = self.continentality * (1.0 - (1.0 - SUMMER_CONTINENTALITY_SHARE) * high_lat)
        kept = seasonal_response(
            np.where(self.ocean, self._sea_kept_share(),
                     cfg.land_thermal_damping * (1.0 + cfg.continentality_gain * inland)),
            float(cfg.year_length_days) * float(cfg.day_length_hours))
        return (1.0 - strength) * end * kept

    def _thermal_damping(self):
        cfg = self.cfg
        edge = float(cfg.hadley_edge_deg)
        high_lat = smoothstep(
            edge + SUMMER_CONTINENTALITY_LAT_DEG[0],
            edge + SUMMER_CONTINENTALITY_LAT_DEG[1],
            np.abs(self.belt_lat_deg))
        summer_share = 1.0 - (1.0 - SUMMER_CONTINENTALITY_SHARE) * high_lat
        return self._kept_swing(np.where(
            self.ocean,
            self._sea_kept_share(),
            cfg.land_thermal_damping * (
                1.0 + cfg.continentality_gain * summer_share * self.continentality),
        )) * (1.0 - 0.45 * self.ice_fraction)

    def _winter_damping(self):
        """``_thermal_damping`` with the winter's continentality
        (``_winter_open_water``). Made once."""
        damp = getattr(self, "_winter_damp", None)
        if damp is None:
            cfg = self.cfg
            damp = self._winter_damp = self._kept_swing(np.where(
                self.ocean,
                self._sea_kept_share(),
                cfg.land_thermal_damping * (
                    1.0 + cfg.continentality_gain
                    * getattr(self, "winter_continentality", self.continentality)),
            )) * (1.0 - 0.45 * self.ice_fraction)
        return damp

    def _sea_kept_share(self):
        """The share of the swing the sea keeps, by latitude: the setting
        where the mixed layer is shallow, less where the westerlies' winter
        storms mix it deeper (``OCEAN_MIXED_LAYER_DEEPENING``)."""
        share = float(np.clip(self.cfg.ocean_thermal_damping, 1e-6, 1.0))
        lag = np.sqrt(1.0 / share ** 2 - 1.0) * (
            1.0 + OCEAN_MIXED_LAYER_DEEPENING
            * smoothstep(*OCEAN_MIXED_LAYER_LAT_DEG, np.abs(self.belt_lat_deg)))
        return 1.0 / np.sqrt(1.0 + lag ** 2)

    # ------------------------------------------------------------------
    # Winds
    # ------------------------------------------------------------------

    def _belt_land_share(self):
        """Planetary-scale land share at ``pressure_smoothing_km`` so seasonal
        belt lags do not create sharp coastline pressure steps."""
        share = getattr(self, "_belt_land_cached", None)
        if share is None:
            share = self._belt_land_cached = np.clip(
                self.g.smooth_km(self.land.astype(float), self.cfg.pressure_smoothing_km),
                0.0, 1.0)
        return share

    def pressure_field(self, temp, decl, *, _land_pull=None, _thermal_weight=None,
                       _sea_decl=None, _sea_level_lift=None, _latent=None,
                       _monsoon=None, _ridge_weakening=None, _parts=None):
        """
        Modeled sea-level pressure anomaly in hPa, not absolute pressure.

        Four ingredients: the fixed zonal cell structure (equatorial trough,
        subtropical ridge, subpolar trough, polar high), thermal highs/lows
        driven by how far the surface departs from its own latitude's mean,
        ``_latent``, the heat lows of an earlier solve's rain
        (``_latent_low``), and the summer monsoon trough: ``_monsoon``, an
        earlier solve's season of rain (``_monsoon_latent``), or without one
        the surface's heating above its annual level (``_monsoon_trough``).
        ``_parts``, a dict, is given the dry heat lows' part of the field
        under ``"heat_low"``: the land's warm thermal lows, a first solve's
        monsoon trough, and the land-heated ITCZ trough excursion
        (``_shallow_heat_low``).
        """
        cfg, g = self.cfg, self.g
        lat = self.belt_lat_deg

        # ITCZ follows the sun, and overshoots further over land because land
        # heats faster than sea.
        # Against the tilt the seasons see: a 97-degree world's sun climbs
        # only to 83 degrees, and its ITCZ swings as far as an 83-degree one's.
        sun = (np.rad2deg(decl)
               / max(effective_obliquity(self.orbit.obliquity_deg), 1e-6))
        land_pull = (_land_pull if _land_pull is not None else
                     g.smooth(self.land.astype(float), passes=10, weight=0.6))
        belt_land = self._belt_land_share()
        sea_sun = sun
        if _sea_decl is not None:
            # Over the sea the belts run behind the sun (ITCZ_SEA_LAG_YEARS),
            # blended at planetary pressure scale so peninsulas do not get a
            # sharp coastline pressure cliff at the equinoxes.
            sea_sun = (np.rad2deg(_sea_decl)
                       / max(effective_obliquity(self.orbit.obliquity_deg), 1e-6))
            sun = sea_sun + (sun - sea_sun) * belt_land
        itcz = sun * cfg.itcz_shift_deg
        itcz_line = itcz * (1.0 + cfg.itcz_land_boost * land_pull)
        y = lat - itcz_line
        # The subtropical ridge follows the sun far less than the ITCZ does,
        # and not further over land: the summer monsoon's trough is not the
        # subtropical high's. It weakens in summer under the land's heat lows
        # (``RIDGE_SUMMER_WEAKENING``).
        y_ridge = lat - sun * SUBTROPICAL_RIDGE_SHIFT_DEG

        he, fe = cfg.hadley_edge_deg, cfg.ferrel_edge_deg
        inversion = self._winter_inversion(temp) if INVERSION_TROUGH_FILL else 0.0
        # Travelling storms deepen the subpolar trough, and a slowly turning
        # planet has few: its Hadley cells reach toward the poles (Held & Hou
        # 1980, J. Atmos. Sci. 37:515-533). Zero below 48 hours, as in
        # ``_wind_constants``.
        slow = smoothstep(48.0, 480.0, float(cfg.day_length_hours))
        subpolar = (SUBPOLAR_TROUGH_HPA * (1.0 - 0.5 * slow)
                    * self._westerly_season_strength(temp))
        # The trough runs wider over land (``LAND_RAIN_BELT_WIDENING``).
        trough_width = EQUATORIAL_TROUGH_WIDTH_DEG * (
            1.0 + LAND_RAIN_BELT_WIDENING * land_pull)
        monsoon_inflow, eq_damp = self._monsoon_inflow_low(temp, sun)
        p_eq = -EQUATORIAL_TROUGH_HPA * np.exp(-((y / trough_width) ** 2)) * (1.0 - eq_damp)
        y_plain = lat - itcz
        p_eq_plain = -EQUATORIAL_TROUGH_HPA * np.exp(
            -((y_plain / EQUATORIAL_TROUGH_WIDTH_DEG) ** 2)) * (1.0 - eq_damp)
        belt_scale = float(getattr(cfg, "wind_belt_strength", 1.0))
        land_itcz_low = np.maximum(p_eq_plain - p_eq, 0.0) * belt_scale * land_pull
        mon_active = smoothstep(0.8, 3.5, monsoon_inflow) if np.ndim(monsoon_inflow) else 0.0
        ridge_season = np.maximum(np.clip(sun * np.sign(lat), 0.0, 1.0), 0.55 * mon_active)
        p = (
            p_eq
            + SUBTROPICAL_RIDGE_HPA * np.exp(-(((np.abs(y_ridge) - he) / 13.0) ** 2))
            * (1.0 - (self._ridge_summer_weakening() if _ridge_weakening is None
                      else _ridge_weakening)
               * ridge_season)
            - subpolar * np.exp(-(((np.abs(lat) - fe) / np.where(
                np.abs(lat) < fe, SUBPOLAR_TROUGH_EQUATORWARD_DEG,
                SUBPOLAR_TROUGH_POLEWARD_DEG)) ** 2))
            * (1.0 - INVERSION_TROUGH_FILL * inversion)
            + POLAR_HIGH_HPA * smoothstep(72.0, 90.0, np.abs(lat))
        )
        # How deep the belts run (``wind_belt_strength``): the trades and the
        # westerlies blow down the gaps between them, so deeper belts drive
        # them harder. Exactly 1.0 by default.
        p = p * belt_scale

        # Thermal anomaly: warm surface -> low pressure. Strongest over land.
        # Smooth to a physical scale before differentiating. Sea-level pressure
        # is a large-scale field; sub-degree structure in the surface
        # temperature (from advected SST anomalies, say) has no business
        # steering the wind, and the divergence of the wind it produces would
        # swamp the real circulation.
        # Inside the tropics and subtropics the surface reads at its sea-level
        # equivalent in all seasons so tall subtropical plateaus do not create
        # artificial winter/spring altitude-lapse anticyclones.
        warmth = temp + (_sea_level_lift if _sea_level_lift is not None
                         else self._sea_level_lift())
        # In summer subtropical uplands read full sea-level warmth (heat lows);
        # in the cool seasons their altitude lapse rate does not build fake
        # cold anticyclones, without inventing winter/equinox upland heat lows.
        summer_lift = self._summer_sea_level_lift() * np.clip(
            sun * np.sign(lat), 0.0, 1.0)
        warmth = warmth + summer_lift
        zonal_mean = warmth.mean(axis=1, keepdims=True)
        extra_lift = np.maximum(self._subtropical_sea_level_lift() - summer_lift, 0.0)
        warmth = np.where(
            extra_lift > 0.0,
            np.minimum(warmth + extra_lift, np.maximum(warmth, zonal_mean)),
            warmth)
        zonal_mean = warmth.mean(axis=1, keepdims=True)
        anom = g.smooth_km(warmth - zonal_mean, cfg.pressure_smoothing_km)
        weight = (_thermal_weight if _thermal_weight is not None else
                  self._thermal_pressure_weight())
        thermal = cfg.thermal_pressure_gain * anom * weight
        p = p - thermal
        # The cold pool under a winter inversion weighs on the surface: the
        # winter highs of cold continents (``INVERSION_HPA_PER_K``).
        if INVERSION_HPA_PER_K:
            p = p + INVERSION_HPA_PER_K * self._inversion_strength(temp)
        if _latent is not None:
            p = p - _latent
        # The heated ground's lows, dry: the warm side of the thermal term,
        # the land-heated ITCZ excursion, and without an earlier solve's rain,
        # the monsoon trough read from the heating (``_shallow_heat_low``).
        heat_low = np.maximum(thermal, 0.0) * land_pull + land_itcz_low
        if _monsoon is None:
            _monsoon = self._monsoon_trough(temp - self._annual_level())
            heat_low = heat_low + _monsoon
            extra_monsoon = monsoon_inflow
        else:
            # On a second solve ``_monsoon`` already carries the earlier
            # solve's latent monsoon trough; add only what the thermal-ocean
            # inflow adds beyond half of it so the trough neither collapses
            # nor double-counts.
            extra_monsoon = np.maximum(monsoon_inflow - 0.25 * _monsoon, 0.0)
        p = p - _monsoon - extra_monsoon
        heat_low = heat_low + extra_monsoon
        if self.locked is not None:
            # A locked world's day-night thermal low and its Gill pattern
            # (world/locked_climate.py) replace the migrating belts.
            p = self.locked.pressure_hpa(temp, cfg.thermal_pressure_gain,
                                         cfg.pressure_smoothing_km,
                                         self._locked_gill_pattern())
        elif cfg.illumination_mode == "fixed":
            # Permanent thermal forcing replaces migrating terrestrial belts.
            # Retain the existing friction/Coriolis solver as an explicit proxy.
            global_mean = np.average(temp, weights=g.cell_area_km2)
            p = -cfg.thermal_pressure_gain * g.smooth_km(
                temp - global_mean, cfg.pressure_smoothing_km)

        # These band amplitudes are hPa departures calibrated against a
        # one-bar atmosphere. A quarter-bar planet cannot sustain a ten-hPa
        # trough — its whole column is a quarter of the mass — so the
        # departures scale with the surface pressure they sit in. Without
        # this the anomalies stayed Earth-sized while `winds` divided by a
        # quarter of the air density, and a thin atmosphere produced winds
        # nearly four times Earth's. Exactly 1.0 at one bar, so no existing
        # world moves.
        p = p * float(cfg.surface_pressure_bar)
        if _parts is not None:
            plain = self.locked is None and cfg.illumination_mode != "fixed"
            _parts["heat_low"] = (g.smooth(-heat_low * float(cfg.surface_pressure_bar),
                                           passes=6, weight=0.5) if plain else None)

        return g.smooth(p, passes=6, weight=0.5)

    def _winter_inversion(self, temp):
        """How far the surface sits under a winter radiative inversion, 0-1:
        land colder than ``INVERSION_SURFACE_C``, at the scale sea-level
        pressure is resolved at. The sea's open water and its storms keep
        the air above it mixed; an ice sheet's cold air does not pool but
        drains off it, the katabatic winds down its slopes (Parish &
        Bromwich 1987, Nature 328:51), so its sea-level "high" is the
        reduction's, not air the circulation feels."""
        onset, full = INVERSION_SURFACE_C
        above, share = self._cold_pool(temp)
        cold = smoothstep(onset, full, above) * share
        return np.clip(self.g.smooth_km(cold, self.cfg.pressure_smoothing_km), 0.0, 1.0) \
            * self._inversion_reach()

    def _inversion_strength(self, temp):
        """The winter inversion over land and frozen enclosed sea, kelvin,
        at the scale sea-level pressure is resolved at
        (``INVERSION_STRENGTH``, ``_cold_pool``); not over an ice sheet,
        whose cold air drains off it (``_winter_inversion``)."""
        rate, most = INVERSION_STRENGTH
        above, share = self._cold_pool(temp)
        deficit = np.clip(-rate * above, 0.0, most) * share
        return np.maximum(self.g.smooth_km(deficit, self.cfg.pressure_smoothing_km), 0.0) \
            * self._inversion_reach()

    def _inversion_reach(self):
        """1 equatorward of ``INVERSION_POLAR_FADE_DEG``, 0 past it."""
        inner, outer = INVERSION_POLAR_FADE_DEG
        return smoothstep(outer, inner, np.abs(self.belt_lat_deg))

    def _locked_gill_pattern(self):
        """The locked world's Gill pattern, made once."""
        gill = getattr(self, "_locked_gill", None)
        if gill is None:
            gill = self._locked_gill = self.locked.gill_pattern()
        return gill

    def _locked_balance(self):
        """``LockedClimate.balanced_share``, made once."""
        share = getattr(self, "_locked_balanced", None)
        if share is None:
            share = self._locked_balanced = self.locked.balanced_share()
        return share

    def _locked_jet_share(self, carrier):
        """The superrotating jet at the surface, or at the level the
        moisture rides; zero on every other world."""
        from .locked_climate import JET_CARRIER_SHARE, JET_SURFACE_SHARE
        jet = getattr(self, "_locked_jet", None)
        if jet is None:
            return 0.0
        return jet * (JET_CARRIER_SHARE if carrier else JET_SURFACE_SHARE)

    def _ridge_summer_weakening(self):
        """The share of the subtropical ridge the summer solstice takes,
        cell by cell: ``RIDGE_SUMMER_WEAKENING`` under the land's heat lows,
        ``RIDGE_SUMMER_WEAKENING_SEA`` over the open sea, by the land's share
        within ``RIDGE_HEAT_LOW_SMOOTHING_KM``."""
        share = np.clip(self.g.smooth_km(self.land.astype(float),
                                         RIDGE_HEAT_LOW_SMOOTHING_KM), 0.0, 1.0)
        return (RIDGE_SUMMER_WEAKENING_SEA
                + (RIDGE_SUMMER_WEAKENING - RIDGE_SUMMER_WEAKENING_SEA) * share)

    def _westerly_season_strength(self, temp):
        """Each hemisphere's subpolar trough depth this season, as a share of
        the year's: the temperature drop from the subtropical ridge to the
        subpolar trough this season over the drop in the annual mean."""
        g, cfg = self.g, self.cfg
        lat = self.belt_lat_deg
        sea_level = temp + self.surface_km * cfg.lapse_rate_c_per_km
        # The air over the sea, not the water (``AIR_OVER_SEA_KEPT_SHARE``).
        sea_level = self._annual_mean_raw + (
            sea_level - self._annual_mean_raw) * self._air_over_sea_gain()
        area = np.broadcast_to(g.cell_area_km2, lat.shape)
        he, fe = cfg.hadley_edge_deg, cfg.ferrel_edge_deg

        def drop(field, sign):
            ridge = (sign * lat >= he - 5.0) & (sign * lat <= he + 5.0)
            trough = (sign * lat >= fe - 5.0) & (sign * lat <= fe + 5.0)
            if not ridge.any() or not trough.any():
                return None
            return (np.average(field[ridge], weights=area[ridge])
                    - np.average(field[trough], weights=area[trough]))

        lo, hi = SUBPOLAR_SEASONAL_LIMITS
        strength = np.ones(lat.shape)
        for sign in (1.0, -1.0):
            now, year = drop(sea_level, sign), drop(self._annual_mean_raw, sign)
            if now is None or year is None or year <= 1e-6:
                continue
            ratio = np.clip(max(now, 0.0) / year, lo, hi)
            strength = np.where(sign * lat > 0.0, ratio, strength)
        return strength

    def _air_over_sea_gain(self):
        """How many times the sea's seasonal departure the air above it
        swings (``AIR_OVER_SEA_KEPT_SHARE``): 1 over land."""
        gain = getattr(self, "_air_gain", None)
        if gain is None:
            gain = np.where(
                self.ocean,
                self._kept_swing(AIR_OVER_SEA_KEPT_SHARE)
                / np.maximum(self._kept_swing(self._sea_kept_share()), 1e-6),
                1.0)
            self._air_gain = gain
        return gain

    def _thermal_pressure_weight(self):
        return np.where(self.land, 1.0, 0.28) * smoothstep(
            78.0, 45.0, np.abs(self.belt_lat_deg))

    def winds(self, pressure, *, carrier=False, friction=None, _constants=None,
              _barrier=None):
        """Balance of pressure gradient, Coriolis and surface friction: the
        wind 10 m above the sea, blocked and turned by the ranges it meets
        (``_mountain_blocking``). ``surface_wind`` slows it over land.
        ``carrier`` asks for the moisture's carrier instead, turned less
        across the isobars (``MOISTURE_CARRIER_TURNING``). ``friction``
        holds the whole planet to one surface's friction share (a plane or
        a number) in place of its own land-and-sea one
        (``_free_divergence``). ``_constants`` is only the run's own
        ``_wind_constants``, shared so each sample need not rebuild them."""
        g = self.g
        # Pressure in Pa per km -> per m
        dpe, dpn = g.gradient(pressure * 100.0)
        dpe /= 1000.0
        dpn /= 1000.0

        # Coriolis cannot be inverted at the equator; floor it and hand the
        # low latitudes over to direct down-gradient flow instead.
        #
        # The floor has to be absolute as well as latitudinal. Scaling it with
        # the planet's own rotation keeps it at 7 degrees of latitude, which is
        # the right shape but no protection at all against a long day: halve
        # the rotation and every 1/f in this function doubles. Holding it at
        # the value a 48-hour day would give leaves Earth-like worlds exactly
        # as they were and stops a slow rotator amplifying itself.
        f_eff, k = _constants if _constants is not None else self._wind_constants()
        if friction is not None:
            k = friction
        if carrier:
            k = k * MOISTURE_CARRIER_TURNING

        # Geostrophic: v = (z_hat x grad p) / (rho f)
        ug = -dpn / (self.air_density * f_eff)
        vg = dpe / (self.air_density * f_eff)

        # Ageostrophic (frictional) component points straight down-gradient.
        ua = -dpe / (self.air_density * WIND_FRICTION_RATE_S)
        va = -dpn / (self.air_density * WIND_FRICTION_RATE_S)

        u = ug * (1.0 - k) + ua * k
        v = vg * (1.0 - k) + va * k
        if self.locked is not None:
            # Near a locked world's equator the air runs down the day-night
            # gradient instead (``LockedClimate.balanced_share``).
            balanced = self._locked_balance()
            u = ua + balanced * (u - ua)
            v = va + balanced * (v - va)
        # How hard the same pressure field drives the air (``wind_strength``),
        # below the ceiling ``max_wind_ms`` still puts on it.
        drive = float(getattr(self.cfg, "wind_strength", 1.0))
        u, v = u * drive, v * drive
        if self.locked is not None:
            # The superrotating jet the Gill pattern's eddies pump.
            u = u + self._locked_jet_share(carrier)

        speed = np.hypot(u, v)
        cap = self.cfg.max_wind_ms
        scale = np.where(speed > cap, cap / np.maximum(speed, 1e-9), 1.0)
        u, v = u * scale, v * scale
        u, v = self._mountain_blocking(u, v, dpe, dpn, _barrier=_barrier)

        u = g.smooth(u, passes=3, weight=0.5)
        v = g.smooth(v, passes=3, weight=0.5)
        return u, v

    def _blocking_barrier(self):
        """The terrain planes ``_mountain_blocking`` reads, once per run: the
        high ground in metres (ice sheets included), the unit normal into it,
        the dry static stability and the rotation the reach is read with.
        ``crest`` is the same ground's ridges (``CREST_RELIEF_SIGMAS``), which
        the lee descent falls from."""
        g, cfg = self.g, self.cfg
        ground = np.where(self.land, getattr(self, "surface_km", self.elev_km), 0.0)
        envelope = g.smooth(ground * 1000.0, passes=3, weight=0.5)
        crest = g.smooth(self._crest_ground(ground * 1000.0), passes=3, weight=0.5)
        east, north = g.gradient(g.smooth_km(envelope, BLOCKING_NORMAL_SMOOTHING_KM))
        # Over the open sea and the flattest plains the slope says nothing;
        # nothing is blocked there, and any unit normal reads the wind back.
        size = np.hypot(east, north)
        flat = size < 1e-9
        east = np.where(flat, 1.0, east)
        size = np.where(flat, 1.0, size)
        gravity = float(cfg.gravity)
        stability = gravity / BLOCKING_REFERENCE_K * max(
            gravity / DRY_AIR_CP - float(cfg.lapse_rate_c_per_km) / 1000.0, 1e-6)
        # The deformation radius of a rotating, damped flow: rotation and
        # the surface friction together hold the response near the range.
        return {"envelope": envelope, "crest": crest,
                "normal": (east / size, north / size),
                "buoyancy": float(np.sqrt(stability)),
                "rotation": np.hypot(self.f, WIND_FRICTION_RATE_S)}

    def _wind_across(self):
        """Clamped zonal metric shared by wind samples and the barrier pass."""
        g = self.g
        across = getattr(self, "_along_across", None)
        if across is None or across.shape != g.lat2d.shape:
            across = np.maximum(np.cos(g.lat2d), 0.1)
            self._along_across = across
        return across

    def _wind_sampling(self):
        """Index chart and east-west metric for both wind look-aheads."""
        return self.g, self._wind_across()

    def _along_wind(self, field, heading_e, heading_n, step_km):
        """``field`` read ``step_km`` along each cell's heading, as a straight
        line on the ground, between the four cells around that point."""
        g, across = self._wind_sampling()
        step = step_km / g.radius_km
        # The compiled look-ahead (world/grid_kernel.py) is the expression below.
        compiled = grid_kernel.along_wind(field, g.lat2d, g.lon2d, across,
                                          heading_e, heading_n, step)
        if compiled is not None:
            return compiled
        lat = g.lat2d + step * heading_n
        lon = g.lon2d + step * heading_e / across
        y = np.clip((0.5 * np.pi - lat) / np.pi * g.h - 0.5, 0.0, g.h - 1.0)
        x = (lon + np.pi) / (2.0 * np.pi) * g.w - 0.5
        row, col = np.floor(y), np.floor(x)
        fy, fx = y - row, x - col
        row = row.astype(np.int64)
        below = np.minimum(row + 1, g.h - 1)
        col = col.astype(np.int64) % g.w
        right = (col + 1) % g.w
        return ((field[row, col] * (1.0 - fx) + field[row, right] * fx) * (1.0 - fy)
                + (field[below, col] * (1.0 - fx) + field[below, right] * fx) * fy)

    @staticmethod
    def _heading(u, v):
        speed = np.hypot(u, v)
        return (speed,
                np.divide(u, speed, out=np.zeros_like(u), where=speed > 1e-9),
                np.divide(v, speed, out=np.zeros_like(v), where=speed > 1e-9))

    def _mountain_blocking(self, u, v, dpe, dpn, *, _barrier=None):
        """The wind with its blocked air turned along the ranges ahead
        (``BLOCKING_LOOKAHEAD_KM``). ``dpe``/``dpn`` are the pressure
        gradient, Pa per m, whose push along a range drives its barrier jet."""
        g = self.g
        barrier = _barrier if _barrier is not None else self._blocking_barrier()
        envelope, buoyancy = barrier["envelope"], barrier["buoyancy"]
        speed, heading_e, heading_n = self._heading(u, v)
        # The low-level flow's speed is the moisture carrier's.
        climb = speed * MOISTURE_CARRIER_GAIN / buoyancy
        vapour_m = VAPOUR_SCALE_HEIGHT_KM * 1000.0
        chart, across = self._wind_sampling()
        blocked = grid_kernel.blocking(chart, envelope, across, heading_e, heading_n, climb,
                                       barrier["rotation"], BLOCKING_LOOKAHEAD_KM,
                                       buoyancy, vapour_m)
        if blocked is None:
            blocked = np.zeros(u.shape)
            for step_km in BLOCKING_LOOKAHEAD_KM:
                rise = self._along_wind(envelope, heading_e, heading_n, step_km) - envelope
                # The air below the dividing streamline cannot climb the crest,
                # and the flow feels it over the Rossby radius N h / f.
                share = 1.0 - np.exp(-np.maximum(rise - climb, 0.0) / vapour_m)
                reach = buoyancy * np.maximum(rise, 0.0) / barrier["rotation"]
                felt = np.exp(-step_km * 1000.0 / np.maximum(reach, 1.0))
                np.maximum(blocked, share * felt, out=blocked)
        blocked = g.smooth(blocked, passes=3, weight=0.5)
        normal_e, normal_n = barrier["normal"]
        into = u * normal_e + v * normal_n
        blocked = np.where(into > 0.0, blocked, 0.0)
        along = v * normal_e - u * normal_n
        # The jet runs the way the pressure pushes along the range, at most as
        # fast as the air it turns.
        push = np.hypot(dpe, dpn)
        push_along = np.divide(-dpn * normal_e + dpe * normal_n, push,
                               out=np.zeros_like(push), where=push > 1e-12)
        along = along + blocked * (speed * push_along - along)
        into = into * (1.0 - blocked)
        return (into * normal_e - along * normal_n,
                into * normal_n + along * normal_e)

    def _lee_descent_keep(self, u, v, crest, surface):
        """The share of a lift that still rains in air come down a
        range's lee (``LEE_DESCENT_RAIN_STEEPNESS``): 1 where the air has not
        sunk. The carrier is ``u``/``v``. The effective ridge top and
        resolved surface are in metres, as supplied by ``_blocking_barrier``."""
        speed, heading_e, heading_n = self._heading(u, v)
        recovery_km = np.maximum(speed, 0.5) * LEE_DESCENT_RECOVERY_HOURS * 3.6
        clausius = LATENT_HEAT_VAPORISATION / (
            WATER_VAPOUR_GAS_CONSTANT * BLOCKING_REFERENCE_K ** 2)
        humidity_m = DRY_AIR_CP / (float(self.cfg.gravity) * clausius)
        vapour_m = VAPOUR_SCALE_HEIGHT_KM * 1000.0
        deficit = np.zeros(u.shape)
        relief = np.maximum(crest - surface, 0.0)
        for step_km in LEE_DESCENT_LOOKBACK_KM:
            upwind = self._along_wind(crest, -heading_e, -heading_n, step_km)
            drop = np.maximum(upwind - crest, 0.0)
            # Below a lower ridge some of the air continues to the valley
            # floor. Count at most the local relief and never more than the
            # actual descent between the two ridge tops.
            drop += np.minimum(relief, drop)
            # Descent dries the part of the column below the crest. Mixing
            # downstream replaces that dry air, so its humidity deficit
            # decays once. The height the air descended stays the same.
            dried = np.expm1(-drop / vapour_m) * np.expm1(-drop / humidity_m)
            taper = min(1.0, (LEE_DESCENT_LOOKBACK_KM[-1] - step_km) / LEE_DESCENT_TAPER_KM)
            remaining = taper * np.exp(-step_km / recovery_km)
            np.maximum(deficit, dried * remaining, out=deficit)
        deficit = self.g.smooth(deficit, passes=2, weight=0.5)
        return np.exp(-LEE_DESCENT_RAIN_STEEPNESS * deficit)

    def surface_wind(self, u, v, *, _ratio=None):
        """The 10 m wind over the ground: ``winds`` solves it over the sea,
        and rough land slows it (``SURFACE_WIND_LAND``)."""
        ratio = _ratio if _ratio is not None else self._surface_wind_ratio()
        return u * ratio, v * ratio

    def _surface_wind_ratio(self):
        return np.where(self.land, SURFACE_WIND_LAND, 1.0)

    def _wind_constants(self):
        """Rotation and terrain terms shared by samples within one run."""
        lat = self.g.lat2d_deg
        rotation_floor = 2.0 * (2.0 * np.pi / (self.cfg.day_length_hours * 3600.0)) \
            * np.sin(np.deg2rad(7.0))
        absolute_floor = 2.0 * (2.0 * np.pi / (48.0 * 3600.0)) * np.sin(np.deg2rad(7.0))
        f_floor = max(rotation_floor, absolute_floor)
        # The floor keeps f's own sign, which on a retrograde world is the
        # opposite of the hemisphere's.
        f_eff = np.where(np.abs(self.f) < f_floor,
                         self.spin * np.sign(lat + 1e-9) * f_floor, self.f)

        # Friction is stronger over rough land, and the tropics are nearly
        # frictional/down-gradient because f vanishes there.
        k = np.where(self.land, WIND_FRICTION_LAND, WIND_FRICTION_SEA)
        k = np.clip(k + smoothstep(TROPICAL_FRICTION_EDGE_DEG, 4.0, np.abs(lat))
                    * WIND_FRICTION_TROPICS, 0.0, 0.95)

        # Geostrophic balance assumes rotation dominates the flow. It does not
        # on a slow rotator: the Rossby number grows, the balance stops
        # applying, and air moves closer to straight down the pressure
        # gradient. The 1/f term above has no such limit — the floor scales
        # with the planet's own rotation, so it never protects against a long
        # day. A 760-hour rotator came out with mean winds of 17 m/s against
        # Earth-like 4.6, and *more* strongly zonal, which is backwards.
        #
        # Zero below 48 hours, so no Earth-like world moves at all.
        slow = smoothstep(48.0, 480.0, float(self.cfg.day_length_hours))
        k = np.clip(k + slow * 0.62, 0.0, 0.97)

        return f_eff, k

    # ------------------------------------------------------------------
    # Ocean currents
    # ------------------------------------------------------------------

    def ocean_currents(self, u_annual, v_annual):
        """
        Compact annual wind-driven circulation, as a streamfunction plus drift.

        Stommel's (1948) vorticity balance over water,
        ``r laplacian(psi) + beta d(psi)/dx = curl(tau) / (rho H)``: in the
        open ocean the wind's curl is balanced by the planet's beta
        (Sverdrup 1947), so the interior drifts slowly equatorward under the
        subtropical highs, and the water returns poleward in a narrow,
        fast current on the western side of the basin, where friction
        balances it (``STOMMEL_WIDTH_KM``): the Gulf Stream, the Kuroshio,
        the Agulhas, the Brazil and East Australian Currents. A retrograde
        world's beta turns the other way and its boundary currents run on
        the eastern shores. Land that bounds a basin (``_basin_barrier``)
        holds psi at 0; smaller islands lie in the stream.
        Add direct drift on the same response scale, allowing net transport
        through open circumpolar channels, then suppress coast-normal flow.
        This is a normalised surface-circulation proxy, not a depth-resolved
        ocean.
        """
        g, cfg = self.g, self.cfg
        spd = np.hypot(u_annual, v_annual)
        tau_e = self.air_density * CD * spd * u_annual
        tau_n = self.air_density * CD * spd * v_annual

        # curl_z(tau) = d(tau_n)/de - d(tau_e)/dn      [per metre]
        dte, _ = g.gradient(tau_n)
        _, dtn = g.gradient(tau_e)
        curl = (dte - dtn) / 1000.0
        wet = self.ocean
        # Recover the connected fringe that the broad basin test excludes.
        # Isolated small islands still do not close a basin.
        wall = self._basin_barrier() & self.land
        for _ in range(3):
            wall |= self.land & g.neighbors8(wall).any(axis=0)
        basin = ~wall
        forcing = np.where(basin, curl / (RHO_SW * GYRE_DEPTH_M), 0.0)

        # Cell widths in metres, floored near the poles where the cells get
        # arbitrarily narrow.
        dx = np.maximum(g.dlon_km, g.dlat_km * 0.25) * 1000.0
        beta = np.abs(np.broadcast_to(self.beta, forcing.shape))
        omega = 2.0 * np.pi / (cfg.day_length_hours * 3600.0)
        # Stommel's friction, set so the western layer is
        # ``STOMMEL_WIDTH_KM`` wide at 30°; it widens poleward as beta falls.
        friction = (2.0 * omega * np.cos(np.deg2rad(30.0)) / (g.radius_km * 1000.0)
                    * STOMMEL_WIDTH_KM * 1000.0)
        psi = self._sverdrup_stommel(forcing, beta, dx,
                                     friction / np.maximum(beta, 1e-30), ~basin,
                                     overturning=self._overturning_stream(tau_e))
        self.current_solver = {
            "method": "Sverdrup interior with a coast-following Stommel boundary layer",
            "western_layer_km_at_30deg": float(STOMMEL_WIDTH_KM),
            "gyre_depth_m": float(GYRE_DEPTH_M),
            "separation_advance_deg": WBC_SEPARATION_ADVANCE_DEG,
            "separation_offshore_km": WBC_SEPARATION_OFFSHORE_KM,
            "overturning_sv": float(self.overturning_sv),
            "heat_transport": "wet-boundary surface advection with depth-dependent restoring",
        }

        self.stream_function = psi

        # u = -d(psi)/dy,  v = +d(psi)/dx  -> a psi maximum circulates clockwise
        dpe, dpn = g.gradient(psi)

        # Direct wind drift. This is what drives the equatorial currents and,
        # where a latitude band circles the globe unobstructed, the circumpolar
        # current -- no special-casing required. In m/s like the gyre's
        # (``WIND_DRIFT_MS``), and smoothed as the gyre's western layer is
        # not: smoothing against the coast would take the boundary current
        # out of the cells it runs in.
        drift = WIND_DRIFT_MS / (RHO_AIR * CD * TRADE_WIND_MS ** 2 / RHO_SW)
        drift_u = g.smooth(tau_e / RHO_SW * drift * wet, passes=2, weight=0.45)
        drift_v = g.smooth(tau_n / RHO_SW * drift * wet, passes=2, weight=0.45)
        cu = -dpn / 1000.0 + drift_u
        cv = dpe / 1000.0 + drift_v
        # How much of each cell's current is the gyre's: its water is the
        # warm layer's, the drift's the mixed layer's (``SST_MIXED_LAYER_M``).
        gyre_speed = np.hypot(dpn, dpe) / 1000.0
        self.current_gyre_share = np.where(
            wet, gyre_speed / np.maximum(gyre_speed + np.hypot(drift_u, drift_v), 1e-12), 0.0)

        cu, cv = cu * wet, cv * wet
        mag = np.hypot(cu, cv)
        ref = float(np.percentile(mag[wet], 98)) if wet.any() else 1.0
        # The sea's warmth travels at the currents' own speed
        # (``current_sst_anomaly``).
        self.current_reference_ms = ref
        # The resulting vector is relative circulation strength, not m/s.
        from .field_schema import CURRENT_UNITS, CURRENT_BASIS
        self.current_solver.update(vector_units=CURRENT_UNITS, vector_basis=CURRENT_BASIS)
        scale = 1.0 / max(ref, 1e-12)
        cu, cv = cu * scale, cv * scale

        # No flow through the coast: project out the component normal to land.
        landf = self.land.astype(float)
        ne, nn = g.gradient(g.smooth(landf, passes=3, weight=0.6))
        nmag = np.hypot(ne, nn)
        ne = np.where(nmag > 1e-12, ne / np.maximum(nmag, 1e-12), 0.0)
        nn = np.where(nmag > 1e-12, nn / np.maximum(nmag, 1e-12), 0.0)
        near_coast = smoothstep(300.0, 0.0, self._coast_distance())
        dot = cu * ne + cv * nn
        cu -= ne * dot * near_coast
        cv -= nn * dot * near_coast
        return cu * wet, cv * wet

    def _stress_gust(self):
        """The weather's wind about the seasons' mean wind, m/s, that the
        sea's stress feels: the sea's gusts and the storms' (``SEA_GUST_MS``,
        ``STORM_GUST_MS`` by the year's eddy activity), as its evaporation
        feels them."""
        eddies = self._eddy_activity(self._annual_mean_raw, STORM_TRACK_SMOOTHING_KM)
        return np.sqrt(SEA_GUST_MS ** 2 + (STORM_GUST_MS * eddies) ** 2)

    def _overturning_stream(self, tau_e):
        """The overturning cell's streamfunction by latitude, m2/s over the
        gyre's depth, before the basin's shores shape it
        (``OVERTURNING_SV``): positive circulates clockwise, as the northern
        subtropical gyre does under westerlies, and it scales with the
        westerlies' eastward stress over the sea at 40-60° (N/m2)."""
        g = self.g
        lat = np.asarray(g.lat2d_deg)
        belt = self.ocean & (np.abs(lat) >= 40.0) & (np.abs(lat) <= 60.0)
        stress = 0.0
        if belt.any():
            area = np.broadcast_to(g.cell_area_km2, belt.shape)[belt]
            stress = float(np.average(tau_e[belt], weights=area))
        self.overturning_sv = OVERTURNING_SV * stress / OVERTURNING_STRESS_N_M2
        rows = np.abs(np.asarray(g.lat_deg, dtype=float))
        shape = (smoothstep(0.0, OVERTURNING_RISE_DEG, rows)
                 * smoothstep(*OVERTURNING_SINK_DEG, rows))
        return (np.sign(np.asarray(g.lat_deg, dtype=float)) * shape
                * self.overturning_sv * 1.0e6 / GYRE_DEPTH_M)[:, None]

    def _poleward_open_basins(self, basin, broad, deep, dx):
        """Basin cells belonging to a broad mid-latitude ocean that stays open
        poleward through a deep corridor into the subpolar sea (0-1).

        Marches poleward from 40-52 deg across contiguous basin segments,
        throttled by each segment's deep-water width (``SUBPOLAR_CORRIDOR_WIDTH_KM``),
        then propagates connectivity back to 35-65 deg so the feeding basin
        knows whether its overturning limb continues poleward or sinks in
        mid-latitudes. Unbroken circumpolar rows have ``basin == False`` and
        naturally cut off the corridor.
        """
        h, w = basin.shape
        lat_deg = np.asarray(self.g.lat_deg, dtype=float)
        supply = np.zeros((h, w), dtype=float)
        for hemi in (1, -1):
            rlist = np.where(lat_deg * hemi > 0)[0]
            if hemi > 0:
                rlist = rlist[::-1]  # equator -> pole
            prev = np.zeros(w, dtype=float)
            for r in rlist:
                alat = abs(lat_deg[r])
                if alat < 40.0:
                    continue
                if alat <= 52.0:
                    cur = np.where(basin[r], broad[r], 0.0)
                    prev = np.maximum(prev, cur)
                    supply[r] = cur
                    continue
                if alat > 82.0 or not basin[r].any():
                    prev[:] = 0.0
                    continue
                nbr = np.maximum(prev, np.maximum(np.roll(prev, 1), np.roll(prev, -1)))
                b = basin[r]
                if b.all():
                    prev[:] = 0.0
                    continue
                w0 = int(np.flatnonzero(~b)[0])
                rb = np.roll(b, -w0)
                rs = np.roll(np.where(b, nbr, 0.0), -w0)
                rd = np.roll(deep[r], -w0)
                cell_km = float(dx[r, 0]) / 1000.0
                i = 0
                while i < w:
                    if not rb[i]:
                        i += 1
                        continue
                    j = i
                    while j < w and rb[j]:
                        j += 1
                    deep_w = float(rd[i:j].sum()) * cell_km
                    seg_open = float(smoothstep(*SUBPOLAR_CORRIDOR_WIDTH_KM, deep_w))
                    rs[i:j] = min(float(rs[i:j].max()), seg_open)
                    i = j
                seg_sup = np.roll(rs, w0)
                supply[r] = seg_sup
                prev = seg_sup

        connected = np.zeros((h, w), dtype=float)
        for hemi in (1, -1):
            rlist = np.where(lat_deg * hemi > 0)[0]
            if hemi < 0:
                rlist = rlist[::-1]  # pole -> equator
            above = np.zeros(w, dtype=float)
            for r in rlist:
                alat = abs(lat_deg[r])
                if alat > 76.0:
                    continue
                if alat >= 65.0:
                    above = np.maximum(above, supply[r])
                    connected[r] = supply[r]
                    continue
                if alat < 35.0 or not basin[r].any():
                    above[:] = 0.0
                    continue
                nbr = np.maximum(above, np.maximum(np.roll(above, 1), np.roll(above, -1)))
                b = basin[r]
                if b.all():
                    above[:] = 0.0
                    continue
                w0 = int(np.flatnonzero(~b)[0])
                rb = np.roll(b, -w0)
                rs = np.roll(np.where(b, nbr, 0.0), -w0)
                i = 0
                while i < w:
                    if not rb[i]:
                        i += 1
                        continue
                    j = i
                    while j < w and rb[j]:
                        j += 1
                    rs[i:j] = float(rs[i:j].max())
                    i = j
                seg = np.roll(rs, w0)
                connected[r] = seg
                above = seg
        return connected

    def _sverdrup_stommel(self, forcing, beta, dx, width, bound, overturning=None):
        """Stommel's (1948) gyre on each row: the Sverdrup streamfunction
        integrated from the basin's downstream shore (east on a prograde
        world), ``psi = -integral(forcing / beta dx)``, closed by a western
        boundary layer of e-folding ``width`` (m) against the two-dimensional
        basin wall. The interior is smoothed over water before closing the
        layer, keeping land zeros out of the coastal jet. A row of unbroken
        sea has no basin and no gyre. ``overturning`` (m2/s by row) adds the
        overturning cell (``OVERTURNING_SV``) across each broad basin, closed
        by the same western layer and by an eastern one
        ``OVERTURNING_EASTERN_KM`` wide."""
        h, w = forcing.shape
        deep = self.ocean & (np.asarray(self.elev, dtype=float) < -SUBPOLAR_CORRIDOR_DEPTH_M)
        if self.spin <= 0:
            forcing, beta, dx, width, bound, deep = (
                np.asarray(x)[:, ::-1] for x in np.broadcast_arrays(
                    forcing, beta, dx, width, bound, deep))
        dx = np.broadcast_to(dx, forcing.shape)
        width = np.broadcast_to(width, forcing.shape)
        # Beta vanishes at the poles; there the gyre is held to 80°'s.
        polar = (2.0 * 2.0 * np.pi / (self.cfg.day_length_hours * 3600.0)
                 * np.cos(np.deg2rad(80.0)) / (self.g.radius_km * 1000.0))
        step = np.where(bound, 0.0, forcing / np.maximum(beta, polar) * dx)
        twice = np.concatenate([step, step], axis=1)
        after = np.cumsum(twice[:, ::-1], axis=1)[:, ::-1]
        columns = np.arange(2 * w)
        walls = np.concatenate([bound, bound], axis=1)
        following = np.minimum.accumulate(
            np.where(walls, columns[None, :], 2 * w)[:, ::-1], axis=1)[:, ::-1][:, :w]
        closed = following < 2 * w
        rows = np.arange(h)[:, None]
        psi = -(after[:, :w] - after[rows, np.minimum(following, 2 * w - 1)])
        basin = closed & ~bound
        psi = np.where(basin, psi, 0.0)
        # Smooth the interior before imposing its coastal boundary. Normalise
        # by the water included in each stencil: a stepped shore must not
        # import the land's zero into the current on the next latitude.
        wet = basin.astype(float)
        weight = 0.5 * wet + 0.25 * (self.g.roll_y(wet, 1) + self.g.roll_y(wet, -1))
        passes = int(round(2.0 * (GYRE_SMOOTHING_KM / self.g.dlat_km) ** 2))

        def smoothed(field):
            for _ in range(passes):
                total = 0.5 * field + 0.25 * (self.g.roll_y(field, 1)
                                              + self.g.roll_y(field, -1))
                field = np.where(basin, total / np.maximum(weight, 1e-12), 0.0)
            return field

        psi = smoothed(psi)
        # A two-dimensional distance follows headlands and diagonal shores;
        # the former row-wise distance restarted the jet at every coast step.
        from .sphere import jump_flood_distance
        distance_km, _ = jump_flood_distance(self.g, np.asarray(bound, dtype=bool))
        previous = np.maximum.accumulate(
            np.where(walls, columns[None, :], -1), axis=1)[:, w:] - w
        from_west = (np.arange(w)[None, :] - previous) * dx / 1000.0
        from_east = (following - np.arange(w)[None, :]) * dx / 1000.0
        offset = self._boundary_separation(psi, basin, from_west, from_east)
        lat_deg = np.asarray(self.g.lat_deg, dtype=float)
        alat_row = np.abs(lat_deg)
        sub_cell = None
        if overturning is not None:
            # Mirrored, the cell's narrow boundary is the upstream shore, as
            # the gyre's is. A narrow sea carries none. Softened north to
            # south as the gyre's interior is, so a stepped eastern shore
            # does not step the cell.
            broad = smoothstep(*OVERTURNING_BASIN_KM, from_west + from_east)
            eastern = 1.0 - np.exp(-np.maximum(from_east, 0.0) / OVERTURNING_EASTERN_KM)
            open_corridor = self._poleward_open_basins(basin, broad, deep, dx)
            open_midlat = open_corridor * smoothstep(35.0, 45.0, alat_row)[:, None]
            cell = np.broadcast_to(overturning, psi.shape) * broad * eastern * (1.0 - open_midlat)
            psi = psi + smoothed(np.where(basin, cell, 0.0))
            if open_corridor.any() and getattr(self, "overturning_sv", 0.0) != 0.0:
                sub_shape = (smoothstep(*SUBPOLAR_OVERTURNING_RISE_DEG, alat_row)
                             * smoothstep(*SUBPOLAR_OVERTURNING_SINK_DEG, alat_row))
                sub_amp = (-np.sign(lat_deg) * sub_shape
                           * (self.overturning_sv * SUBPOLAR_OVERTURNING_SHARE)
                           * 1.0e6 / GYRE_DEPTH_M)[:, None]
                sub_west = 1.0 - np.exp(-np.maximum(from_west, 0.0) / SUBPOLAR_WESTERN_KM)
                sub_cell = smoothed(np.where(basin, sub_amp * open_corridor * sub_west, 0.0))
                sub_cell *= 1.0 - np.exp(-np.maximum(distance_km, 0.0) / SUBPOLAR_EASTERN_KM)
        psi *= 1.0 - np.exp(-np.maximum(distance_km - offset, 0.0)
                            * 1000.0 / np.maximum(width, 1.0))
        # Near a latitude that runs round the planet unbroken the water goes
        # round the shore's tip with the circumpolar current instead of
        # closing a gyre (the Southern Ocean's Drake Passage band): the gyre
        # fades over ``GYRE_CLOSURE_KM`` from the nearest such latitude.
        # Exclude the high polar cap (|lat| >= 78 deg) so open polar sea over
        # the pole does not extinguish subpolar seas at 70-75 deg.
        unbroken = (~np.asarray(bound).any(axis=1)) & (alat_row < 78.0)
        if unbroken.any():
            row_km = np.arange(h) * self.g.dlat_km
            gap = np.min(np.abs(row_km[:, None] - row_km[unbroken][None, :]), axis=1)
            psi = psi * smoothstep(0.0, GYRE_CLOSURE_KM, gap)[:, None]
        if sub_cell is not None:
            psi = psi + sub_cell
        return psi if self.spin > 0 else psi[:, ::-1]

    def _boundary_separation(self, interior, basin, from_west, from_east):
        """Offshore displacement before the subtropical transport changes sign.

        Read the same basin five degrees poleward, never across an intervening
        basin wall. A sign crossing marks the gyre's poleward end. Between its
        advanced zero and its original zero the western closure moves out to
        sea; differentiating the changed streamfunction supplies the zonal
        extension, instead of rotating vectors after the solve. Eastern and
        subpolar boundary currents keep their original closure. Coordinates
        here have already been mirrored on a retrograde world.
        """
        h, w = interior.shape
        latitude = np.asarray(self.g.lat_deg)[:, None]
        hemisphere = np.sign(latitude).astype(int)
        shift = WBC_SEPARATION_ADVANCE_DEG / (180.0 / h)
        rows = np.arange(h)[:, None]
        target = np.clip(rows - hemisphere * shift, 0.0, h - 1.0)
        low = np.floor(target).astype(int)
        high = np.minimum(low + 1, h - 1)
        fraction = target - low
        cols = np.arange(w)[None, :]
        ahead = interior[low, cols] * (1.0 - fraction) + interior[high, cols] * fraction
        clear = basin.copy()
        for step in range(1, int(np.ceil(shift)) + 1):
            other = np.clip(rows - hemisphere * step, 0, h - 1)
            clear &= basin[other, cols]
        sign = hemisphere * self.spin
        here, there = interior * sign, ahead * sign
        crossing = clear & (here > 0.0) & (there < 0.0)
        # Suppress the western strip only. Across a wide basin the taper is
        # already one, so this side weight cannot draw a seam in its middle.
        west = smoothstep(0.0, WBC_SEPARATION_OFFSHORE_KM, from_east - from_west)
        broad = smoothstep(2.0 * WBC_SEPARATION_OFFSHORE_KM,
                           4.0 * WBC_SEPARATION_OFFSHORE_KM, from_west + from_east)
        phase = np.where(crossing, -there / np.maximum(here - there, 1e-12), 0.0)
        return WBC_SEPARATION_OFFSHORE_KM * smoothstep(0.0, 1.0, phase) * west * broad

    def _basin_barrier(self):
        """Cells where land holds most of ``UPWELLING_BARRIER_KM`` either
        side north to south: the shores that bound an ocean basin, against an
        island the sea flows round."""
        g = self.g
        reach = max(1, int(round(UPWELLING_BARRIER_KM / g.dlat_km)))
        rows = np.cumsum(np.pad(self.land.astype(float), ((reach + 1, reach), (0, 0)),
                                mode="edge"), axis=0)
        return (rows[2 * reach + 1:] - rows[:-2 * reach - 1]) >= (reach + 0.5)

    def _coast_distance(self):
        if not hasattr(self, "_cdist"):
            from .sphere import jump_flood_distance
            self._cdist, _ = jump_flood_distance(self.g, self.land)
        return self._cdist

    def current_sst_anomaly(self, cu, cv, t_ref, reference_ms=None):
        """
        Advect reference SST and return the zonally centred transport anomaly.

        This is where poleward western boundary currents warm high-latitude
        coasts and equatorward eastern boundary currents chill subtropical
        west-facing coasts -- the mechanism behind cold coastal deserts.
        """
        g, cfg = self.g, self.cfg
        wet = self.ocean
        # Liquid seawater cannot cool below its freezing point; clamping the
        # advected sea reference keeps polar western-boundary currents from
        # advecting -20 C sea-ice air temperatures and scaling down the whole
        # latitude's warm currents.
        sea_floor = ocean_freezing_onset_c(cfg.ocean_salinity_ppt) - 1.8
        t_sea = np.where(wet, np.maximum(t_ref, sea_floor), t_ref)
        solved = None
        # The normalised currents back in m/s, each pass ``SST_STEP_DAYS``
        # of travel, restored toward the reference over ``SST_RESTORE_DAYS``.
        if reference_ms is None:
            reference_ms = getattr(self, "current_reference_ms", SST_REFERENCE_MS)
        dt = SST_STEP_DAYS * 86400.0
        # The gyre's water carries its warmth through the whole warm layer it
        # flows in, not the mixed layer alone, and the air takes as much
        # longer to give it back (``SST_MIXED_LAYER_M``, ``GYRE_DEPTH_M``).
        share = getattr(self, "current_gyre_share", None)
        if share is None or np.shape(share) != np.shape(t_ref):
            share = 0.0
        depth = SST_MIXED_LAYER_M + (GYRE_DEPTH_M - SST_MIXED_LAYER_M) * share
        restore = SST_STEP_DAYS / (SST_RESTORE_DAYS * depth / SST_MIXED_LAYER_M)
        wet_f = wet.astype(float)
        # Fixed wet-cell weights keep both transport and mixing from importing
        # temperatures on land into coastal water.
        # The stencil's own reach (``isotropic=False``): a pass reaches one
        # cell, so no heat crosses a one-cell wall between basins.
        mix_weight = np.maximum(g.smooth(wet_f, passes=1, weight=0.30, isotropic=False), 1e-12)
        if cfg.sst_advect_iterations > 0:
            # Currents and the coast mask are fixed throughout this pass.
            advect = self._advection_sampler(cu * reference_ms, cv * reference_ms, dt)
            sea_weight = advect(wet_f)
            from_sea = wet & (sea_weight > 0.6)
            if type(g) is Grid:
                solved = grid_kernel.surface_equilibrium(
                    advect, t_sea, wet, cfg.sst_advect_iterations,
                    sea=(sea_weight, restore, mix_weight))
        t = solved if solved is not None else t_sea.copy()
        remaining = cfg.sst_advect_iterations if solved is None else 0
        for _ in range(remaining):
            active_check()
            adv = advect(np.where(wet, t, 0.0)) / np.maximum(sea_weight, 1e-12)
            # Land is a no-flux boundary. Letting a coastal cell trace back onto
            # land imports a land temperature into the sea and pins a spurious
            # hot or cold pixel against every shoreline.
            t = np.where(from_sea, adv, t)
            t = np.where(wet, t, t_sea)
            # Relax back toward the local radiative balance. Too weak a
            # restoring term lets a fast zonal jet smear one latitude's water
            # right around the planet and leaves hard banded streaks.
            t += (t_sea - t) * restore
            # Mix the transported departure, not the reference climate. With
            # no current there must be no current-induced warming or cooling.
            departure = np.where(wet, t - t_sea, 0.0)
            for _mix in range(2):
                # Reapply the wet boundary on each pass, so heat cannot pass
                # through a one-cell land barrier during the second sweep.
                mixed = g.smooth(departure, passes=1, weight=0.30, isotropic=False)
                departure = np.where(wet, mixed / mix_weight, 0.0)
            t = t_sea + departure

        # Isolate the current's contribution, then remove its ocean-only zonal
        # mean AFTER all mixing. Land/ice structure in the reference is not an
        # advective signal, and smoothing after centring reintroduces row bias.
        t = np.where(wet, t - t_sea, 0.0)
        wsum = wet_f.sum(axis=1, keepdims=True)
        zonal = t.sum(axis=1, keepdims=True) / np.maximum(wsum, 1.0)
        anom = np.where(wet, t - zonal, 0.0)
        # Keep the transported degrees Celsius: percentile normalisation could
        # turn tiny coastal/interpolation residuals into six-degree anomalies.
        # A shared cap per latitude preserves the zero zonal mean, unlike
        # clipping warm and cold cells independently.
        peak = np.max(np.abs(anom), axis=1, keepdims=True)
        scale = np.minimum(1.0, max(cfg.current_sst_gain, 0.0)
                           / np.maximum(peak, 1e-12))
        return anom * scale

    def _circulation_sst(self, ssta):
        """Carry warm ocean-current SST anomalies onto coastal land without
        altering the ocean-only ``self.sst_anomaly`` field.

        Warm currents destabilize the marine boundary layer and carry oceanic
        heat inland along coastal winds; cold upwelling pools under a shallow
        stable inversion and stays near the shore rather than chilling deep
        continental interiors.
        """
        ssta = np.asarray(ssta, dtype=float)
        if not np.any(self.ocean):
            return np.zeros_like(ssta)
        if not np.any(self.land):
            return ssta
        nearest = getattr(self, "_nearest_sea", None)
        if nearest is None:
            from .sphere import jump_flood_distance
            _, nearest = jump_flood_distance(self.g, self.ocean)
            self._nearest_sea = nearest
        coastal_reach = smoothstep(900.0, 0.0, self.dist_to_sea)
        land_ssta = np.maximum(
            self.g.smooth(ssta.ravel()[nearest], passes=3, weight=0.45), 0.0)
        return np.where(self.ocean, ssta, land_ssta * coastal_reach * COASTAL_SST_CARRY_SHARE)

    def _update_ocean_ice_for_currents(self):
        """Shift annual ocean sea-ice cover with ``self.sst_anomaly`` so warm
        subpolar currents keep their coasts ice-free while land ice sheets stay
        untouched."""
        if not np.any(self.ocean) or self.locked is not None:
            return
        cfg = self.cfg
        onset = ocean_freezing_onset_c(cfg.ocean_salinity_ppt)
        # Same annual level as ``_precompute_annual``: the starlight offset
        # stays in the rebuilt mean. Without it, luminosity changes the
        # offset field and leaves ``temp_annual`` where the shape put it.
        fixed = (self.radiative_temperature_offset_c
                 + self.pressure_temperature_offset_c
                 + self.greenhouse_temperature_offset_c
                 + self.ice_target_temperature_offset_c)
        ocean_ice = smoothstep(
            onset, onset - SEA_ICE_RAMP_C,
            self._annual_base + fixed + self.sst_anomaly)
        self.ice_fraction = np.where(self.ocean, ocean_ice, self.ice_fraction)
        self.realized_ice_fraction = float(np.average(
            self.ice_fraction, weights=self.g.cell_area_km2))
        self._annual_mean_raw = self.g.smooth(
            self._annual_base - cfg.ice_albedo_cooling_c * self.ice_fraction + fixed,
            passes=4, weight=0.4)
        self._winter_damp = None

    def _land_ice_of_held_seasons(self, phases, circulation_sst, wind):
        """The land's ice where the author chose the seasons
        (world/author_seasons.py), from the warm season the ground really
        has; returns the damping that ice gives.

        ``_precompute_annual`` reads the ice from the sun's own summer, which
        the sea warms little. A year held at its winter is a winter all the
        year, and a winter coast is warmed by its currents and the sea's wind
        by several degrees: read without them, Denmark's 5 °C year carried an
        ice sheet whose cold then made one. So the warm season is taken here
        with the currents and the wind in it, on ground bare of ice."""
        cfg, g = self.cfg, self.g
        if self.locked is not None or float(cfg.target_ice_fraction) >= 0.0 or not np.any(self.land):
            return self._thermal_damping()
        from .ice_sheets import ice_sheet_thickness
        fixed = (self.radiative_temperature_offset_c + self.pressure_temperature_offset_c
                 + self.greenhouse_temperature_offset_c)

        def lay(ice):
            self.ice_fraction = np.where(self.land, ice, self.ice_fraction)
            self.ice_thickness_m = ice_sheet_thickness(g, cfg, self.elev, self.ice_fraction, self.land)
            self.surface_km = self.elev_km + self.ice_thickness_m / 1000.0
            self._annual_mean_raw = g.smooth(
                self._annual_base - cfg.ice_albedo_cooling_c * self.ice_fraction + fixed,
                passes=4, weight=0.4)
            self._winter_damp = None
            return self._thermal_damping()

        damping = lay(0.0)
        warmest = None
        for ph in phases:
            t = self.base_temperature(self.declination(ph), ph, _damping=damping)
            t = self._smooth_air_temperature(self._warm_maritime_air(
                physical_temperature_c(t + circulation_sst), *wind(ph)))
            warmest = t if warmest is None else np.maximum(warmest, t)
        hold = float(cfg.ice_sheet_hold_c)
        damping = lay(smoothstep(LAND_ICE_WARM_SEASON_C[0] + hold,
                                 LAND_ICE_WARM_SEASON_C[1] + hold, warmest))
        self.realized_ice_fraction = float(np.average(self.ice_fraction, weights=g.cell_area_km2))
        return damping

    def _warm_maritime_air(self, temp, u, v):
        """Carry warmer air off ice-free seas onshore onto windward lowlands
        (unstable marine boundary layer warming coastal winters without chilling
        land summers)."""
        if (self.locked is not None or not np.any(self.ocean)
                or not np.any(self.land) or u is None or v is None):
            return temp
        cfg = self.cfg
        onset = ocean_freezing_onset_c(cfg.ocean_salinity_ppt)
        t_sl = temp + self.surface_km * cfg.lapse_rate_c_per_km
        ice_now = np.where(self.ocean, smoothstep(onset, onset - SEA_ICE_RAMP_C, temp), 0.0)
        sea_open = np.where(self.ocean, 1.0 - ice_now, 0.0)
        adv = self._advection_sampler(u, v, MARITIME_AIR_STEP_HOURS * 3600.0)
        air_t = t_sl.copy()
        mar = sea_open.copy()
        barrier_fade = smoothstep(*MARITIME_AIR_BARRIER_KM, self.surface_km)
        for _ in range(MARITIME_AIR_STEPS):
            mar_in = adv(mar) * MARITIME_AIR_DECAY * barrier_fade
            t_in = adv(air_t)
            warm_diff = np.maximum(t_in - air_t, 0.0)
            air_t = np.where(
                self.ocean, t_sl,
                air_t + np.clip(mar_in, 0.0, MARITIME_AIR_CAP) * warm_diff)
            mar = np.where(self.ocean, sea_open, np.clip(mar_in, 0.0, 1.0))
        return np.where(self.ocean, temp, air_t - self.surface_km * cfg.lapse_rate_c_per_km)

    def _smooth_air_temperature(self, temp):
        """Smooth air temperature within land and sea separately so cold summer
        seas do not chill coastal lowlands."""
        g = self.g
        if not np.any(self.land) or not np.any(self.ocean):
            return g.smooth(temp, passes=2, weight=0.4)
        weights = getattr(self, "_land_sea_smooth_weights", None)
        if weights is None:
            lf = self.land.astype(float)
            of = self.ocean.astype(float)
            weights = self._land_sea_smooth_weights = (
                np.maximum(g.smooth(lf, passes=2, weight=0.4), 1e-12),
                np.maximum(g.smooth(of, passes=2, weight=0.4), 1e-12),
            )
        lw, ow = weights
        return np.where(
            self.land,
            g.smooth(np.where(self.land, temp, 0.0), passes=2, weight=0.4) / lw,
            g.smooth(np.where(self.ocean, temp, 0.0), passes=2, weight=0.4) / ow,
        )

    def upwelling_sst_cooling(self, u_annual, v_annual, t_ref):
        """
        Cooling of the sea surface, in °C (zero or negative), where the wind
        drives surface water apart and colder water rises to replace it.

        The wind stress moves the top tens of metres of the sea at right
        angles to itself (Ekman transport, tau x z / (rho f)). Where that
        transport diverges, water comes up from below: under the trades along
        the equator, where f changes sign and the transport turns poleward on
        both sides (the Pacific and Atlantic cold tongues), and along coasts
        where the wind blows water offshore (Humboldt, Benguela, California,
        Canary). Land carries no transport, so the offshore drift at a coast
        is a divergence with no special-casing.

        The upwelling velocity w is spread over ``UPWELLING_SPREAD_KM`` of
        sea, so it does not depend on the grid. A mixed layer that the air
        warms back towards ``t_ref`` settles at
        ``contrast * w / (w + UPWELLING_RESTORE_MS)`` below it, where the
        contrast is how much colder the water under the mixed layer is: large
        under a warm, strongly layered surface and nothing in a cold sea that
        is mixed through. That colder water reaches the mixed layer only
        within the equatorial waveguide and along coasts, and it lies
        shallowest on the eastern side of a basin, where the trades and the
        gyres pile the warm water up against the far shore, so the contrast
        fades with distance from that shore.
        """
        g = self.g
        wet = self.ocean
        if not wet.any():
            return np.zeros(self.elev.shape)
        spd = np.hypot(u_annual, v_annual)
        tau_e = self.air_density * CD * spd * u_annual
        tau_n = self.air_density * CD * spd * v_annual
        # 1/f, made finite at the equator over the equatorial deformation
        # radius sqrt(c / beta) (about 3° on Earth), where rotation stops
        # controlling the transport.
        omega = 2.0 * np.pi / (self.cfg.day_length_hours * 3600.0)
        beta0 = 2.0 * omega / (g.radius_km * 1000.0)
        f0 = np.sqrt(UPWELLING_WAVE_SPEED_MS * beta0)
        inv_f = self.f / (self.f ** 2 + f0 ** 2)
        m_e = tau_n * inv_f / RHO_SW
        m_n = -tau_e * inv_f / RHO_SW
        # The open sea's pumping is the divergence of the transport, per km
        # -> per m. A shore adds its own: the land carries none, so water a
        # coastal cell drives offshore must rise in it, and water driven
        # onshore sinks. The two are kept apart because they are different
        # water: the shore's upwelling brings the cold water to the surface
        # within tens of kilometres of the coast, while the gyre's sinking
        # moves the thermocline far below it and does not cancel it.
        open_w = g.divergence(m_e, m_n) / 1000.0
        land = self.land
        # Cell widths in metres, floored near the poles as for the currents.
        dx = np.maximum(g.dlon_km, g.dlat_km * 0.25) * 1000.0
        dy = g.dlat_km * 1000.0
        offshore = ((np.where(g.roll_x(land, 1), m_e, 0.0)       # land to the west
                     - np.where(g.roll_x(land, -1), m_e, 0.0)) / dx  # to the east
                    + (np.where(g.roll_y(land, -1), m_n, 0.0)    # land to the south
                       - np.where(g.roll_y(land, 1), m_n, 0.0)) / dy)  # to the north
        shore_w = np.where(wet, offshore, 0.0)
        wet_f = wet.astype(float)
        share = np.maximum(g.smooth_km(wet_f, UPWELLING_SPREAD_KM), 1e-6)

        def spread(field):
            return np.where(wet, g.smooth_km(field, UPWELLING_SPREAD_KM) / share, 0.0)

        rising = (np.maximum(spread(np.where(wet, open_w, 0.0)), 0.0)
                  + np.maximum(spread(shore_w), 0.0))

        contrast = UPWELLING_SOURCE_SHARE * np.maximum(t_ref - UPWELLING_DEEP_C, 0.0)
        # Cold water lies close under the surface only in the equatorial
        # waveguide and along the coasts. Under the open gyres off the
        # equator the thermocline sits deep, and the wind's pumping lifts it
        # without bringing it into the mixed layer.
        waveguide_km = (UPWELLING_WAVEGUIDE_RADII / 1000.0
                        * np.sqrt(UPWELLING_WAVE_SPEED_MS / max(beta0, 1e-30)))
        equator_km = np.abs(g.lat2d) * g.radius_km
        shallow = np.maximum(np.exp(-(equator_km / waveguide_km) ** 2),
                             smoothstep(2.0 * UPWELLING_SPREAD_KM, 0.0,
                                        self._coast_distance()))
        reach = self._eastern_shore_distance_km()
        tilt = np.exp(-reach / UPWELLING_TILT_KM)
        storm = getattr(self, "_locked_storm", None)
        if self.locked is not None and storm is not None:
            # Under a locked world's storm the cyclone's Ekman suction
            # lifts the thermocline to the surface, wherever the shores lie.
            rising = rising + self.locked.upwelling_ms(storm)
            from .locked_climate import STORM_THERMOCLINE_SHARE
            shallow = np.maximum(shallow, STORM_THERMOCLINE_SHARE * storm)
            tilt = np.maximum(tilt, storm)
        contrast = contrast * shallow * tilt
        cooling = contrast * rising / (rising + UPWELLING_RESTORE_MS)
        return np.where(wet, -cooling, 0.0)

    def _eastern_shore_distance_km(self):
        """Distance along each row to the next land downstream of the spin.

        On a prograde world that is the next shore to the east: the eastern
        boundary of the basin a cell lies in. A shore bounds a basin only
        where land holds most of ``UPWELLING_BARRIER_KM`` either side of it
        north to south; an island smaller than that, like the Galapagos or
        Hawaii, does not stop the warm water piling up across the ocean. A row
        with no such shore is one unbroken ring of sea and gets its whole
        circumference.
        """
        g = self.g
        barrier = self._basin_barrier()
        land = barrier if self.spin > 0 else barrier[:, ::-1]
        h, w = land.shape
        columns = np.arange(2 * w)
        position = np.where(np.concatenate([land, land], axis=1),
                            columns[None, :], 3 * w)
        following = np.minimum.accumulate(position[:, ::-1], axis=1)[:, ::-1][:, :w]
        cells = np.minimum(following - np.arange(w)[None, :], w).astype(float)
        if self.spin <= 0:
            cells = cells[:, ::-1]
        return cells * g.dlon_km

    # ------------------------------------------------------------------
    # Transport helper
    # ------------------------------------------------------------------

    def _noise_source(self):
        """The seeded noise the storm wander is drawn from."""
        if getattr(self, "_noise_seed", None) != self.cfg.seed:
            from .sphere import Noise3D
            self._noise = Noise3D(self.cfg.seed + 5077)
            self._noise_seed = self.cfg.seed
        return self._noise

    def _noise_field(self, offset):
        """Smooth large-scale random field on the sphere, for storm wander."""
        return self._noise_source().fbm(self.g.xyz, 3, 5.0, 2.0, 0.5, offset=offset)

    def _eddy_mix(self, field, strength, length_km):
        """
        Transient-eddy transport.

        A steady seasonal-mean wind field has closed circulations, so pure
        advection never carries ocean air deep into a continent -- interiors
        starve and the whole landmass turns to desert. On a real planet most of
        the inland and poleward moisture flux is done by travelling storms,
        which a mean field cannot represent. This is that flux: a wide-stencil
        mixing step, not a calibrated atmospheric diffusivity. For equatorial
        long waves each offset o contributes s*(o*dx)^2/(4*dt), where
        s=1-(1-strength)^0.25, dx=pi*radius/height and dt=30000 s.
        Defaults (6100 km radius, 420 km length, strength .45) give offsets
        [16,8,4,2] at Full and [8,4,2,1] at Quick: about 2.7865e5 m^2/s
        at either grid. Rounding, poles, short waves and the spherical stencil
        preclude interpreting this local approximation as global calibration.
        """
        g = self.g
        cell_km = np.pi * g.radius_km / g.h
        k = max(1, int(round(length_km / cell_km)))

        # Applied at a single offset k, this stencil is a comb filter: its gain
        # is cos(k*w), which is exactly 1 for every wavelength that divides k.
        # Those survive untouched while everything else is smoothed away, and
        # the result is hard latitudinal striping across the whole planet at a
        # fixed wavelength. Cascading several offsets gives each scale a
        # different comb, so no wavelength escapes all of them.
        out = field
        offs = [o for o in (k, max(1, k // 2), max(1, k // 4), max(1, k // 8))]
        s = 1.0 - (1.0 - strength) ** (1.0 / len(offs))
        if not (isinstance(field, np.ndarray) and field.dtype == np.float64):
            for o in offs:
                wide = (
                    g.roll_x(out, o) + g.roll_x(out, -o)
                    + g.roll_y(out, o) + g.roll_y(out, -o)
                ) * 0.25
                out = out * (1.0 - s) + wide * s
            return out
        # The same sums in the same order, into three scratch planes instead
        # of eleven fresh temporaries per offset: this runs for every tracer
        # on every one of hundreds of transport steps.
        wide = np.empty_like(field)
        tmp = np.empty_like(field)
        result = None
        keep = 1.0 - s
        for o in offs:
            g.roll_x_into(out, o, wide)
            g.roll_x_into(out, -o, tmp)
            np.add(wide, tmp, out=wide)
            g.roll_y_into(out, o, tmp)
            np.add(wide, tmp, out=wide)
            g.roll_y_into(out, -o, tmp)
            np.add(wide, tmp, out=wide)
            np.multiply(wide, 0.25, out=wide)
            np.multiply(out, keep, out=tmp)
            np.multiply(wide, s, out=wide)
            if result is None:
                result = np.empty_like(field)
            np.add(tmp, wide, out=result)
            out = result
        return out

    def _moisture_advection_sampler(self, u, v, dt, pace=None, whole=True):
        """One fixed-column projected carrier shared by humidity and tracers,
        no faster than ``MOISTURE_CARRIER_MAX_MS``."""
        speed = np.hypot(u, v)
        if float(np.max(speed)) > MOISTURE_CARRIER_MAX_MS:
            cap = np.minimum(1.0, MOISTURE_CARRIER_MAX_MS
                             / np.maximum(speed, 1e-9))
            u, v = u * cap, v * cap
        return projected_sampler(self.g, u, v, dt, pace=pace, whole=whole)

    def _advection_sampler(self, u, v, dt):
        """Prepare interpolation for fields sharing this flow and time step.

        Wrap longitude and clamp latitude exactly as the transport did before.
        Keep the two weight multiplications separate: precombining them changes
        rounding and can propagate through later simulation stages.
        """
        g = self.g
        h, w = g.h, g.w
        # Convert m/s * s into cell offsets
        dx = u * dt / (g.dlon_km * 1000.0)
        dy = -v * dt / (g.dlat_km * 1000.0)          # north is decreasing row
        dx = np.clip(dx, -w * 0.25, w * 0.25)
        dy = np.clip(dy, -h * 0.25, h * 0.25)

        # The cell-index planes never change for a grid; building them on
        # every one of a few thousand calls was a measurable share of the
        # climate stage. Flat gathers read the same cells as 2-D indexing.
        cache = getattr(self, "_trace_grid", None)
        if cache is None or cache[0] != (h, w):
            jj, ii = np.meshgrid(np.arange(h), np.arange(w), indexing="ij")
            cache = ((h, w), jj.astype(np.float64), ii.astype(np.float64))
            self._trace_grid = cache
        _shape, jj, ii = cache
        src_x = ii - dx
        src_y = np.clip(jj - dy, 0.0, h - 1.0)

        x0 = np.floor(src_x).astype(np.int64)
        y0 = np.floor(src_y).astype(np.int64)
        fx = src_x - x0
        fy = src_y - y0
        x0 %= w
        x1 = (x0 + 1) % w
        y0 = np.clip(y0, 0, h - 1)
        y1 = np.clip(y0 + 1, 0, h - 1)

        row0 = y0 * w
        row1 = y1 * w
        i00, i01 = row0 + x0, row0 + x1
        i10, i11 = row1 + x0, row1 + x1
        gx = 1 - fx
        gy = 1 - fy
        # The compiled gather (world/grid_kernel.py) is the in-place form below.
        plan = grid_kernel.bilinear_plan(h * w, (i00, i01, i10, i11), (fx, gx, fy, gy))

        def sample(field):
            flat = np.ascontiguousarray(field).reshape(-1)
            if plan is not None and flat.dtype == np.float64:
                compiled = grid_kernel.bilinear(plan, flat)
                if compiled is not None:
                    return compiled.reshape(i00.shape)
            if flat.dtype != np.float64:
                return (
                    flat[i00] * gx * gy
                    + flat[i01] * fx * gy
                    + flat[i10] * gx * fy
                    + flat[i11] * fx * fy
                )
            # The expression above, term by term in the same order, gathered
            # and multiplied in place: two planes instead of fifteen for each
            # of the four tracers on every transport step.
            acc = np.empty(i00.shape, np.float64)
            tmp = np.empty(i00.shape, np.float64)
            np.take(flat, i00, out=acc)
            np.multiply(acc, gx, out=acc)
            np.multiply(acc, gy, out=acc)
            for index, wx, wy in ((i01, fx, gy), (i10, gx, fy), (i11, fx, fy)):
                np.take(flat, index, out=tmp)
                np.multiply(tmp, wx, out=tmp)
                np.multiply(tmp, wy, out=tmp)
                np.add(acc, tmp, out=acc)
            return acc

        sample.plan = plan
        return sample

    # ------------------------------------------------------------------
    # Precipitation
    # ------------------------------------------------------------------

    def _storm_wander(self, workers=1):
        """Build this run's seeded perturbations; no seasonal state is reused.

        ``workers`` draws the twelve noise fields that many at a time on a
        large grid: each is whole-planet array work that releases the
        interpreter, and they share only the seeded noise, read-only, so
        every field is the one a serial draw makes."""
        cfg = self.cfg
        wander = []
        if cfg.storm_wander_ms > 0:
            offsets = [base + 13.0 * k for k in range(6) for base in (41.0, 97.0)]

            def drawn(offset):
                return self.g.smooth(self._noise_field(offset), passes=6, weight=0.5)

            if workers > 1 and self.elev.size >= STORM_WANDER_THREAD_CELLS:
                from .generation_performance import SidePool
                from .allocator import allocation_scope

                def scoped(offset):
                    with allocation_scope():
                        return drawn(offset)

                self._noise_source()
                with SidePool(max_workers=int(workers),
                                        thread_name_prefix="storm-wander") as pool:
                    fields = list(pool.map(scoped, offsets))
            else:
                fields = [drawn(offset) for offset in offsets]
            for k in range(6):
                pe, pn = fields[2 * k], fields[2 * k + 1]
                s = max(np.percentile(np.abs(pn), 90), 1e-9)
                wander.append((pe / s * cfg.storm_wander_ms,
                               pn / s * cfg.storm_wander_ms))

        return wander

    def precipitation(self, u, v, temp, sst, *, sst_anomaly=None, _wander=None,
                      _terrain_gradient=None, _rise_ground=None, _pace=None, _cancel=None,
                      _initial=None, _window=None, sunlight=None,
                      _land_evaporation=None, _barrier=None, pressure=None, decl=0.0,
                      heat_low=None):
        """
        Moisture is picked up over warm water, carried by the wind, and
        dropped where the air is forced to rise: over mountains (orographic),
        into convergence zones (the ITCZ), along the fronts of the storm
        tracks in the westerlies, and by convection where it is hot and humid.

        ``sst_anomaly`` is the part of ``temp`` the ocean's circulation set
        (cold currents and upwelling, carried onto the coast as the
        temperature carries it). Water colder than its latitude under the
        same air above makes the air stable, so it convects less.

        ``_pace(fraction)`` is called as the transport steps land, and
        ``_cancel()`` is probed between them, so a build of this phase can say
        it is working and can be stopped. Both are optional and only ever cost
        speed: a caller that omits them gets the silence it always got.

        ``_initial`` warm-starts the air from an earlier solve's
        ``_last_moisture_state`` (its source tracers and where the storm
        wander had reached) instead of dry air, so a solve on nearly the same
        world settles in a few cycles.

        ``sunlight`` is this sample's daily-mean sunlight, W/m2, which sets
        how much of its rain the land can evaporate (``_evaporative_demand``);
        without it the equinox's is read.

        ``pressure`` is this sample's sea-level pressure, hPa, and ``decl``
        its sun's declination: the summer highs sink on their eastern flanks
        and rise on their western ones (``_sverdrup_descent``). Without the
        pressure the sinking is the boundary layer's alone.

        ``_land_evaporation`` is this season's soil evaporation from an
        earlier solve (``soil_water.land_evaporation``): the land then
        returns the soil's share of each step's rain and the water its store
        gives, not the demand's share.

        ``_window`` solves only part of the planet (world/climate_window.py):
        ``{"crop": MoistureCrop, "boundary": full-grid tracers of the saved
        air, "fill": full-grid raw fields to return outside the window}``.
        The forcing is still built for the whole planet, so every normalised
        term is the planet's; ``_initial`` must then be the saved air.
        """
        g, cfg = self.g, self.cfg
        surface_u = u
        u = u * MOISTURE_CARRIER_GAIN
        v = v * MOISTURE_CARRIER_GAIN
        q = np.zeros(self.elev.shape)
        precip = np.zeros(self.elev.shape)
        source_q = {
            "ocean": np.zeros(self.elev.shape),
            "recycled": np.zeros(self.elev.shape),
            "unresolved": np.zeros(self.elev.shape),
        }
        phase = 0
        if _initial is not None:
            for key, value in _initial["tracers"].items():
                source_q[key] = np.array(value, dtype=float)
            q = sum(source_q.values())
            phase = int(_initial.get("phase", 0))
        source_precip = {key: np.zeros(self.elev.shape) for key in source_q}
        evaporation_source = np.zeros(self.elev.shape)
        evapotranspiration_source = np.zeros(self.elev.shape)
        budget = {
            "initial_storage": self._area_total(q),
            "ocean_evaporation": 0.0,
            "recycled_evapotranspiration": 0.0,
            "precipitation": 0.0,
            "numerical_transport_adjustment": 0.0,
        }

        for name in ("advection", "eddy_mix", "grid_smooth"):
            budget[f"transport_{name}_signed"] = 0.0
            budget[f"transport_{name}_gross_absolute"] = 0.0

        total = self._area_total

        # The air's total, kept with the plane it was taken of: the step
        # never changes a q in place, so the next transport's "before" is
        # the total the last one (or the land's return) already took.
        known = [None, 0.0]

        def total_of_q():
            if known[0] is q:
                return known[1]
            value = total(q)
            known[0], known[1] = q, value
            return value

        def transport(operation, name):
            """Apply the same conservative local operator to q and every tracer."""
            nonlocal q, source_q
            q_before = total_of_q()
            many = getattr(operation, "many", None)
            if getattr(operation, "window", False):
                live = {key: value for key, value in source_q.items()
                        if np.any(value)}
                source_q = {**source_q, **operation(live)}
            elif many is None:
                source_q = {
                    key: operation(value) if rain_kernel.any_nonzero(value) else value
                    for key, value in source_q.items()
                }
            else:
                # The tracers ride one flow: carried together, each exactly
                # as it would be alone.
                live = [key for key, value in source_q.items()
                        if rain_kernel.any_nonzero(value)]
                moved = dict(zip(live, many([source_q[key] for key in live])))
                source_q = {key: moved.get(key, value)
                            for key, value in source_q.items()}
            # Linearity makes a duplicate total-plane solve unnecessary.
            # Drift is still measured from the actual before/after total.
            summed = None if fused is None else fused.summed(list(source_q.values()))
            if summed is None:
                q = sum(source_q.values())
                after = total(q)
            else:
                q, after = summed
            known[0], known[1] = q, after
            drift = after - q_before
            budget["numerical_transport_adjustment"] += drift
            budget[f"transport_{name}_signed"] += drift
            budget[f"transport_{name}_gross_absolute"] += abs(drift)

        # Static forcing terms
        # Orographic uplift responds to the mountain barrier the airflow
        # actually sees, not to single-pixel roughness. Differencing the raw
        # terrain and then rectifying with max(...,0) turns that roughness into
        # speckled uplift, which the wind then smears into streaks.
        dhe, dhn = (_terrain_gradient if _terrain_gradient is not None else
                    self._rain_terrain_gradient())
        # Divergence is effectively a second derivative of the pressure field,
        # built from central differences twice over. That chain amplifies
        # small-scale noise, and because the wind field is steady the resulting
        # ripple is baked into the rainfall forcing on every one of the hundreds
        # of transport steps -- which is what banded the whole planet. Smooth it
        # to the scale the circulation is actually resolved at.
        # When pressure is available on a planet with coastlines, evaluate the
        # large-scale divergence with uniform free-tropospheric friction so the
        # discontinuous sea-to-land roughness step does not create spurious
        # convergence along onshore subtropical desert coasts.
        div = g.smooth_km(g.divergence(u, v), cfg.divergence_smoothing_km)
        use_free_div = (pressure is not None and self.locked is None
                        and np.any(self.land) and np.any(self.ocean))
        subtrop_free = None
        if use_free_div:
            edge = float(cfg.hadley_edge_deg)
            lo_f, hi_f = SUBTROP_FREE_DIV_BELOW_EDGE_DEG
            subtrop_free = (
                smoothstep(max(0.0, edge - lo_f), max(1.0, edge - hi_f),
                           np.abs(self.belt_lat_deg))
                * self._monsoon_edge()
                * self.land.astype(float))
            div_free = self._free_divergence(pressure, _barrier)
            div = div + subtrop_free * (div_free - div)
            div_free = None
        conv = np.maximum(-div, 0.0)
        conv_n = conv / max(np.percentile(conv, 99), 1e-12)
        # Under the Hadley cells' descent, beyond their convecting core, a
        # dry heat low is shallow (``_shallow_heat_low``): its air converges
        # in the lowest kilometres and flows out above them, and the column
        # above it still sinks. Where warm marine monsoon inflow feeds a
        # summer subtropical trough, deep convection releases the shallow
        # cap (``_marine_inflow_tracer``).
        barrier = _barrier if _barrier is not None else self._blocking_barrier()
        front_keep = self._lee_descent_keep(u, v, barrier["crest"], barrier["envelope"])
        deep_div = div
        shallow = dry = None
        monsoon_deep = None
        if heat_low is not None and pressure is not None:
            shallow = self._shallow_heat_low()
            if self.locked is None and cfg.illumination_mode != "fixed":
                marine = self._marine_inflow_tracer(u, v, sst, sst_anomaly, front_keep)
                sun = (np.rad2deg(decl)
                       / max(effective_obliquity(self.orbit.obliquity_deg), 1e-6))
                sol_sum = np.clip(sun * np.sign(self.belt_lat_deg), 0.0, 1.0)
                warm = np.maximum(sol_sum, MONSOON_AUTUMN_GATE_TAIL * self._warm_season(temp))
                moist_gate = warm * smoothstep(*MONSOON_MARINE_INFLOW_GATE, marine)
                shallow = shallow * (1.0 - moist_gate)
                monsoon_deep = moist_gate * self._monsoon_deep_window()
                del marine, sol_sum, warm, moist_gate
            dry = pressure - heat_low
            dry_u, dry_v = self.winds(dry, carrier=True, _barrier=barrier)
            dry_div = g.smooth_km(g.divergence(dry_u * MOISTURE_CARRIER_GAIN,
                                               dry_v * MOISTURE_CARRIER_GAIN),
                                  cfg.divergence_smoothing_km)
            dry_u = dry_v = None
            if use_free_div:
                dry_free = self._free_divergence(dry, barrier)
                dry_div = dry_div + subtrop_free * (dry_free - dry_div)
                dry_free = None
            deep_div = div + shallow * (dry_div - div)
            conv_n = np.maximum(-deep_div, 0.0) / max(np.percentile(conv, 99), 1e-12)
            dry_div = None
        subtrop_free = None
        occlusion = self._continental_occlusion()
        if self.locked is None:
            extratrop_conv = 1.0 - self._inner_tropics()
            conv_keep = 1.0 - extratrop_conv * (
                1.0 - (CONTINENTAL_CONV_FLOOR + (1.0 - CONTINENTAL_CONV_FLOOR) * occlusion))
            conv_n = conv_n * conv_keep
            del extratrop_conv, conv_keep

        # Descending air does not rain, full stop. This -- not heavy rainout --
        # is what makes the subtropical deserts: the Hadley cell's sinking limb
        # suppresses precipitation even where there is plenty of moisture about.
        # Its descent is broad and gentle, so it is measured against the
        # sinking typical of the planet's area, not against the sharpest cells.
        subs = np.maximum(div, 0.0)
        subs_ref = _area_quantile(subs, g.cell_area_km2,
                                  1.0 - SUBSIDENCE_REFERENCE_SHARE)
        subs = np.maximum(deep_div, 0.0)
        sverdrup = 0.0
        if pressure is not None:
            sverdrup = self._sverdrup_descent(pressure, decl)
            if dry is not None:
                sverdrup = sverdrup + shallow * (
                    self._sverdrup_descent(dry, decl) - sverdrup)
            subs = np.maximum(deep_div + sverdrup, 0.0)
        subs_n = np.clip(subs / max(subs_ref, 1e-12), 0.0, 1.0)
        suppress = 1.0 - cfg.subsidence_suppression * subs_n
        # A slope's condensation is held back by the large-scale descent
        # alone (``SLOPE_DESCENT_SMOOTHING_KM``), read against the same
        # reference.
        broad = np.maximum(g.smooth_km(deep_div, SLOPE_DESCENT_SMOOTHING_KM) + sverdrup, 0.0)
        slope_suppress = 1.0 - cfg.subsidence_suppression * np.clip(
            broad / max(subs_ref, 1e-12), 0.0, 1.0)
        broad = sverdrup = shallow = dry = None

        # Storm tracks. Most mid-latitude rain is frontal: travelling cyclones
        # lift moist air along their fronts as they run along the westerlies
        # between the subtropical high and the subpolar low. A seasonal-mean
        # wind has no cyclones, and its only mid-latitude ascent was the inflow
        # to the subpolar trough near 60°, which left the driest belt near 47°
        # instead of under the subtropical highs. The lift follows the surface
        # westerlies, read with the planet's own spin so a retrograde world's
        # storms run along its easterlies, and sinking air holds it back like
        # every other lift. The storms then travel poleward past the trough
        # (``_storm_drift``) and trail their cold fronts equatorward
        # (``FRONT_TRAIL_KM``, shorter on the basins' eastern sides:
        # ``FRONT_TRAIL_EAST_KM``), and the track tilts poleward toward the
        # east across each basin (``STORM_TRACK_TILT``).
        westerly_u = surface_u
        if self.locked is not None:
            # A locked world's jet is held by standing waves, not by
            # travelling storms: they ride only the wind beyond it.
            westerly_u = surface_u - self._locked_jet_share(True)
        westerly = g.smooth_km(westerly_u * self.spin, STORM_TRACK_SMOOTHING_KM)
        storm = np.clip(westerly / STORM_TRACK_WESTERLY_MS, 0.0, 1.0)
        if self.locked is None:
            # Mid-latitude frontal cyclones require baroclinic rotation outside
            # the inner tropics so tropical monsoon westerlies do not spawn
            # frontal storm lift; trailing cold fronts may still reach
            # equatorward from real mid-latitude cyclones below.
            edge = float(cfg.hadley_edge_deg)
            baroclinic = smoothstep(
                edge - STORM_EXTRATROP_EDGE_DEG[0],
                edge - STORM_EXTRATROP_EDGE_DEG[1],
                np.abs(self.belt_lat_deg))
            storm = storm * baroclinic
            del baroclinic
        trail = self._storm_drift(storm, FRONT_TRAIL_KM, equatorward=True)
        eastern = self._basin_tilt()["eastern"]
        trail = trail + eastern * (self._storm_drift(
            storm, FRONT_TRAIL_EAST_KM, equatorward=True) - trail)
        storm = self._tilted(np.maximum(self._storm_drift(storm), trail), "track")
        if self.locked is None:
            storm = storm * occlusion
        trail = eastern = None
        # Cool-season storms off the east coasts (``EAST_COAST_STORM_WARMTH_C``),
        # over the sea climbing the track's slope from where they form.
        coast = np.broadcast_to(self._east_coast_storms(sst_anomaly, decl), storm.shape)
        at_sea = np.where(self.ocean, coast, 0.0)
        storm = np.maximum(storm, np.where(self.ocean, self._tilted(at_sea, "formed"), coast))
        coast = at_sea = None
        # Easterly waves and tropical cyclones in the warm trades
        # (``TROPICAL_WAVE_LIFT``), read with the same spin.
        alat = np.abs(self.belt_lat_deg)
        lo, full, fade, gone = TROPICAL_WAVE_LAT_DEG
        waves = (np.clip(-westerly / TROPICAL_WAVE_EASTERLY_MS, 0.0, 1.0)
                 * smoothstep(*TROPICAL_WAVE_SST_C, temp)
                 * smoothstep(lo, full, alat) * smoothstep(gone, fade, alat)
                 * (1.0 - np.clip(conv_n / TROPICAL_WAVE_CONVERGENCE_LIMIT, 0.0, 1.0)))
        # The air the moisture travels and condenses in stands above a winter
        # inversion: the surface layer under it is a few hundred metres thick
        # (``INVERSION_STRENGTH``), and the column's capacity and the storms'
        # temperature gradient are the air's above it (``_before_inversion``).
        column = self._before_inversion(temp)
        # How active the travelling storms are, from the temperature gradient
        # they grow on (``_eddy_activity``).
        eddies = self._eddy_activity(column, STORM_TRACK_SMOOTHING_KM)

        # The sea's uptake through its near-surface air (constants above):
        # the surface exchange C_E U and the mixing w with the column above
        # in series. The low-level divergence is the carrier's over its gain.
        sea_wind = np.sqrt(surface_u ** 2 + (v / MOISTURE_CARRIER_GAIN) ** 2
                           + SEA_GUST_MS ** 2 + (STORM_GUST_MS * eddies) ** 2)
        exchange = SEA_EXCHANGE_COEFFICIENT * sea_wind
        mixing = (ENTRAINMENT_MS + STORM_ENTRAINMENT_MS * eddies
                  + MIXED_LAYER_DEPTH_M * 1.0e-3
                  * np.maximum(div, 0.0) / MOISTURE_CARRIER_GAIN)
        trade_exchange = SEA_EXCHANGE_COEFFICIENT * np.hypot(TRADE_WIND_MS,
                                                             SEA_GUST_MS)
        trade_mixing = ENTRAINMENT_MS + MIXED_LAYER_DEPTH_M * TRADE_DIVERGENCE_S
        sea_uptake = ((exchange * mixing / (exchange + mixing))
                      / (trade_exchange * trade_mixing
                         / (trade_exchange + trade_mixing)))
        sea_uptake = sea_uptake * self._open_ocean_fetch_share()

        qsat_sea = magnus_qsat(np.clip(sst, -2.0, 34.0))
        qsat_air = magnus_qsat(np.clip(column, -30.0, 45.0))
        # Sea ice is a lid: under it the sea does not evaporate, and the ice
        # itself sublimates only into air drier than saturation at its own
        # surface temperature. Read as open water at -2 °C, as it was, the
        # winter polar seas were a moisture source and the polar column
        # stayed supersaturated.
        onset = ocean_freezing_onset_c(cfg.ocean_salinity_ppt)
        sea_ice = smoothstep(onset, onset - SEA_ICE_RAMP_C, sst)
        qsat_ice = magnus_qsat(np.clip(sst, -30.0, 0.0))
        # Smoothed, so the sharp land/sea temperature step at every coastline
        # does not act like a wall that wrings the air out on the beach.
        qsat_column = g.smooth(qsat_air, passes=10, weight=0.5)
        qsat_cap = qsat_column * 1.35
        convective = np.clip((self._convective_warmth(temp) - 16.0) / 14.0, 0.0, 1.6)
        # Sea colder than its latitude, under air the rest of the tropics
        # keeps warm, caps the boundary layer with an inversion (Klein &
        # Hartmann 1993, J. Climate 6:1587-1606): deep convection fades as the
        # sea falls below the warm pool and is nearly gone some 3.5 °C under
        # it (Graham & Barnett 1987, Science 238:657-659). The cold tongues
        # and the eastern-boundary coasts are dry for this reason.
        if sst_anomaly is None:
            unstable = 1.0
        else:
            unstable = 1.0 - np.clip(-np.asarray(sst_anomaly, dtype=float)
                                     / UPWELLING_STABLE_C, 0.0, 1.0)
        if self.locked is not None:
            # Under a locked world's storm the sea its cyclone cools is
            # still the warmest on the planet, with no warmer pool beside it
            # to cap: it convects.
            unstable = np.maximum(unstable, self._inner_tropics())

        # Storm-track wander.
        #
        # A seasonal-mean wind field is perfectly steady, so in the winter
        # westerlies every air parcel follows the same latitude line for the
        # whole run. The dry streak cast by one coastal peak then rides east
        # across an entire continent without ever spreading, and the map ends up
        # ruled with horizontal stripes. Real weather is made of individual
        # storms that wander a few degrees either side of the mean track, which
        # is what smears those streaks out. These slowly-varying perturbations
        # stand in for that wander.
        if _wander is None:
            _wander = self._storm_wander()
        wander = _wander

        # Inputs below stay fixed during this precipitation call. Humidity,
        # saturation, transport and tracer budgets still advance every step.
        upslope = np.maximum(u * dhe + v * dhn, 0.0) / 1000.0
        deep_conv = self._deep_convergence()
        if monsoon_deep is not None:
            deep_conv = np.maximum(
                deep_conv, 1.0 + (MONSOON_CONVERGENCE_GAIN - 1.0) * monsoon_deep)
            monsoon_deep = None
        base_lift = (
            cfg.rainout_base
            + cfg.orographic_gain * upslope * 3.0e-3
            # Converging air in the Hadley cells and moist summer monsoons
            # rises in deep convection.
            + (cfg.convergence_gain * conv_n * 0.02 * unstable * deep_conv
               # Sinking air caps convection twice over: the trade-wind
               # inversion stops warm, humid air below it from rising into
               # deep cloud.
               + cfg.convective_gain * convective * 0.012 * suppress * unstable)
            # Over tropical high ground both rain from the vapour above it
            # (``VAPOUR_SCALE_HEIGHT_KM``).
            * self._vapour_above_ground()
        ) * suppress * RAINOUT_EFFICIENCY
        # Air come down a range's lee rains less of what a front lifts, and
        # beyond the inner tropics of every lift (``LEE_DESCENT_RAIN_STEEPNESS``).
        base_lift = base_lift * (1.0 - (1.0 - front_keep) * (1.0 - self._inner_tropics()))
        # Frontal lift, held back by sinking air like the rest. How much of it
        # rains depends on the air the front lifts, so it is applied below.
        storm_lift = (cfg.convergence_gain
                      * (storm * STORM_TRACK_LIFT * front_keep
                         + waves * TROPICAL_WAVE_LIFT)
                      * suppress * RAINOUT_EFFICIENCY)
        # Moist air forced up a slope beyond the inner tropics condenses as
        # it climbs, harder in the storms (``SLOPE_CONDENSATION_STORM``). It
        # rains with the other lifts, below. The climb is the one the air
        # makes into each cell from the cell upwind of it (``_upwind_climb``),
        # so a coast's rise lifts the air over the land it rises to, not over
        # the sea in front of it.
        climb = self._upwind_climb(u, v, _rise_ground if _rise_ground is not None
                                   else self._rain_rise_ground())
        slope_lift = (
            (SLOPE_CONDENSATION + (SLOPE_CONDENSATION_STORM - SLOPE_CONDENSATION) * storm)
            * climb * 3.0e4 / (VAPOUR_SCALE_HEIGHT_KM * 1000.0)
            # The moisture step applies this lift to transported humidity
            # and its saturation, including any drying before the climb.
            * (1.0 - self._inner_tropics()) * slope_suppress * RAINOUT_EFFICIENCY)
        climb = slope_suppress = None
        front_capacity = np.maximum(
            STORM_TRACK_SATURATION * qsat_column, 1e-6)
        demand = self._evaporative_demand(temp, sunlight)
        recycle = cfg.land_recycle * np.clip(demand, 0.0, 1.0)
        iterations = max(1, int(cfg.moisture_iterations))
        average_steps = (moisture_average_steps(iterations) if self.counted_steps is None
                         else max(1, min(int(self.counted_steps), iterations)))
        land_store = None
        if _land_evaporation is not None:
            # The soil's year, from the solve before this one: the share of
            # the rain it gave back while the rain lasted, and what its store
            # gave beyond the rain, a steady flux in this solve's units.
            gain = cfg.land_recycle / LAND_RECYCLE_REFERENCE
            share = np.asarray(_land_evaporation["share"], dtype=float)
            recycle = np.where(np.isnan(share), recycle, gain * np.nan_to_num(share))
            land_store = np.where(self.land, gain * np.asarray(
                _land_evaporation["flux_mm"], dtype=float) / (
                    max(float(_land_evaporation["precip_scale"]), 1e-30)
                    * average_steps), 0.0)
        land_recycle = np.where(self.land, recycle, 0.0)
        mixing_offsets = eddy_offsets(g, cfg.eddy_length_km)
        sea_uptake = np.where(self.ocean, sea_uptake, 0.0)
        ice_uptake = sea_uptake * sea_ice
        sea_uptake = sea_uptake * (1.0 - sea_ice)
        eddy_weight = 1.0 + EDDY_MIXING_STORM_GAIN * eddies
        # Release the full-grid forcing before the peak: four seasons
        # otherwise hold these planes while building the transport links
        # and scratch buffers (and while reducing a Full grid to Quick).
        alat = conv = conv_n = convective = dhe = dhn = div = eddies = None
        exchange = front_keep = mixing = None
        qsat_air = qsat_column = recycle = sea_ice = sea_wind = None
        share = storm = subs = subs_n = suppress = unstable = upslope = None
        waves = westerly = sunlight = temp = column = sst = sst_anomaly = pressure = None
        surface_u = barrier = None
        deep_conv = deep_div = occlusion = westerly_u = None
        domain = g
        crop = None if _window is None else _window["crop"]
        if crop is not None:
            # Everything above is the planet's; the steps run on the crop.
            take = crop.take
            base_lift, storm_lift, slope_lift, front_capacity, qsat_sea, qsat_cap, \
                land_recycle, sea_uptake, eddy_weight, qsat_ice, ice_uptake = (
                    take(np.broadcast_to(x, self.elev.shape))
                    for x in (base_lift, storm_lift, slope_lift, front_capacity,
                              qsat_sea, qsat_cap, land_recycle, sea_uptake,
                              eddy_weight, qsat_ice, ice_uptake))
            if land_store is not None:
                land_store = take(land_store)
            domain = crop.grid
            total = crop.total
            boundary_tracers = _window["boundary"]
            held = {key: take(boundary_tracers[key]) if key in boundary_tracers
                    else np.zeros(crop.shape) for key in source_q}
            source_q = {key: take(value) for key, value in source_q.items()}
            q = sum(source_q.values())
            precip = np.zeros(crop.shape)
            source_precip = {key: np.zeros(crop.shape) for key in source_q}
            evaporation_source = np.zeros(crop.shape)
            evapotranspiration_source = np.zeros(crop.shape)
            budget["initial_storage"] = total(q)

        # Rain over dry ground (``SUBCLOUD_EVAPORATION_MAX``): the ground's
        # demand in mm a year, and the calibration its rain is read in.
        ground = self.land
        ground_demand = (WET_GROUND_DEMAND_MM
                         * (getattr(self, "_insol_ref", None) or EARTH_EQUATOR_SUNLIGHT_WM2)
                         / EARTH_EQUATOR_SUNLIGHT_WM2
                         * demand)
        demand = None
        if crop is not None:
            ground, ground_demand = crop.take(ground), crop.take(ground_demand)
        from .moisture_scale import transport_scale
        scale = transport_scale(g) if crop is None else None
        carrier = self
        if scale is not None:
            from copy import copy

            domain = scale.domain
            carrier = copy(self)
            carrier.g = domain
            total = carrier._area_total
            rain_weight = scale.rain_weight(base_lift, slope_lift, storm_lift, front_capacity)
            # The ocean and land fluxes already include their masks. Average
            # those flux coefficients, not a thresholded coarse coastline.
            sea_weight = sea_uptake + ice_uptake
            take = scale.reduce
            base_lift, storm_lift, slope_lift, front_capacity, qsat_sea, qsat_cap, \
                land_recycle, sea_uptake, eddy_weight, qsat_ice, ice_uptake = (
                    take(x) for x in (base_lift, storm_lift, slope_lift, front_capacity,
                                      qsat_sea, qsat_cap, land_recycle, sea_uptake,
                                      eddy_weight, qsat_ice, ice_uptake))
            if land_store is not None:
                land_store = take(land_store)
            ground, ground_demand = take(ground) >= .5, take(ground_demand)
            u, v = take(u), take(v)
            wander = [(take(du), take(dv)) for du, dv in wander]
            mixing_offsets = eddy_offsets(domain, cfg.eddy_length_km)
            source_q = {key: take(value) for key, value in source_q.items()}
            q = sum(source_q.values())
            precip = np.zeros_like(q)
            source_precip = {key: np.zeros_like(q) for key in source_q}
            evaporation_source = np.zeros_like(q)
            evapotranspiration_source = np.zeros_like(q)
            budget["initial_storage"] = total(q)

        # The air an earlier solve left carries the calibration that solve read
        # its ground in, so a solve from it (a build's final pass, a window)
        # reads the same; a window on a saved world that kept none reads the
        # world's own calibration.
        ground_scale = None if _initial is None else _initial.get("ground_scale")
        if ground_scale is None and _window is not None:
            ground_scale = _window.get("precip_scale")
        fixed_scale = ground_scale is not None
        ground_rain, ground_steps = 0.0, 0
        ground_keep = 1.0

        # The ice's own uptake, on the iced cells only: they are a few
        # tenths of the planet at most, and this runs on every step.
        iced = np.flatnonzero(ice_uptake > 0.0)
        ice_qsat, ice_rate = (qsat_ice.reshape(-1)[iced],
                              cfg.evaporation_rate * ice_uptake.reshape(-1)[iced])
        del qsat_ice, ice_uptake

        # The storms' moisture mixing, its planes built once for every step.
        # It also spreads the grid smoothing's east-west share (GR3), which
        # follows it every step: one row transform a tracer, not two.
        def make_eddy_mix():
            return weighted_exchange(domain, cfg.eddy_mixing, mixing_offsets, eddy_weight,
                                     extra_variance=zonal_variance(domain, 0.10))

        eddy_mix = make_eddy_mix()

        # The step's arithmetic between its transports, compiled where the
        # library has it (world/rain_kernel.py). A window's totals are over
        # its interior (crop.total), and its cropped planes are made
        # contiguous for the kernel: the same numbers in another layout.
        def laid(plane):
            return plane if crop is None or plane is None else np.ascontiguousarray(plane)

        fused = rain_kernel.Step.prepare(
            domain.cell_area_km2 if crop is None else crop.interior_area,
            qsat_sea=laid(qsat_sea), sea_uptake=laid(sea_uptake),
            base_lift=laid(base_lift), qsat_cap=laid(qsat_cap),
            front_capacity=laid(front_capacity), storm_lift=laid(storm_lift),
            slope_lift=laid(slope_lift), land_recycle=laid(land_recycle),
            land_store=laid(land_store), rate=cfg.evaporation_rate, iced=iced,
            ice_qsat=ice_qsat, ice_rate=ice_rate)

        from .transport_kernel import WeatherStep
        native = None if crop is not None else WeatherStep.prepare(domain, fused, eddy_mix, source_q)

        def grid_smooth(field):
            return exchange_mix(domain, field, 0.10, isotropic=False)
        # The tracers are smoothed together, each exactly as alone.
        grid_smooth.many = lambda fields: exchange_many(domain, fields, 0.10,
                                                        isotropic=False)

        dt = 3.0e4
        prepared_flows = {}  # At most the six seeded wander states per call.
        report_step = _guarded_pace(_pace)
        stop_check = _cancel

        def pace_transport(fraction):
            """Report this iteration's transport and stay stoppable inside it."""
            if stop_check is not None:
                stop_check()
            if report_step is not None:
                report_step((it + fraction) / iterations)

        # `pace` reaches the sampler only when a caller asked for reporting or
        # cancellation, so the carrier is built exactly as it always was when
        # nothing is watching, and this callback stays off the hot path then.
        carrier_kwargs = ({} if report_step is None and stop_check is None
                          else {'pace': pace_transport})

        def project(state):
            du, dv = wander[state] if wander else (0.0, 0.0)
            op = carrier._moisture_advection_sampler(
                u+du, v+dv, dt, **carrier_kwargs,
                **({} if crop is None else {"whole": False}))
            if crop is not None:
                op = crop.sampler(op, boundary_tracers)
                op.window = True
            return op

        cycle = len(wander) if wander else 1
        # The final soil-fed solve approaches a periodic orbit. Once the
        # column changes by less than one part in a thousand over a whole
        # unaltered cycle, measure the following cycle once. Still measure
        # the entire requested interval if convergence never arrives. A
        # window settles by the same rule as the planet it is cut from: on
        # the strict test alone, a whole-planet window's rain drifted up to
        # 0.6% from the planet solve's in every cell (B3 left it out).
        periodic = (_initial is not None and _land_evaporation is not None
                    and self.counted_steps is None
                    and average_steps == MOISTURE_AVERAGE_STEPS
                    and average_steps % cycle == 0)
        tolerance = MOISTURE_SETTLE_TOLERANCE if periodic else MOISTURE_INITIAL_TOLERANCE
        sample_steps = average_steps
        settle_by = iterations - average_steps
        counting_from = None
        settled_at = None
        reference = None
        change = None
        steps = 0
        cycle_air, cycle_steps = {}, 0
        # A warm start's air settled under an earlier solve's forcing and
        # relaxes to this one's at its slowest mode's pace, so a solve from
        # one steps ahead along that mode (``MOISTURE_EXTRAPOLATION_ALIGNMENT``).
        # A window's held edge does not drift, so a step leaves it held.
        extrapolate = _initial is not None
        reference_tracers = None
        last_drift = None
        if native is not None:
            # The kernel now owns the mixing links. Keep only their single
            # weight plane in case the general path has to reconstruct them.
            eddy_mix = None
        for it in range(max(0, int(cfg.moisture_iterations))):
            if counting_from is None and (settled_at is not None
                                          or it >= settle_by):
                # The air is filled: count rain, sources and the ledger from
                # here, starting from the moisture now in it. The tracers keep
                # what they carry, so the attribution of that moisture stands.
                counting_from = it
                reference = reference_tracers = last_drift = None
                precip[:] = 0.0
                for field in (*source_precip.values(), evaporation_source,
                              evapotranspiration_source):
                    field[:] = 0.0
                for key in budget:
                    budget[key] = 0.0
                budget["initial_storage"] = total(q)
            state = (phase + it) % len(wander) if wander else 0
            if state not in prepared_flows:
                prepared_flows[state] = (native.pack(project(state)) if native is not None
                                         else project(state))
            flow = prepared_flows[state]
            advanced = None
            if native is not None:
                pace_transport(0)
                advanced = native.advance(flow, source_q, source_precip, precip,
                                          evaporation_source, evapotranspiration_source,
                                          ground_keep, ground_rain, budget)
            if advanced is not None:
                q, ground_rain = advanced
                pace_transport(1)
            else:
                if native is not None:
                    # A declined step has touched scratch only. Rebuild this
                    # state and all subsequent ones lazily in double precision.
                    native = None
                    prepared_flows.clear()
                    eddy_mix = make_eddy_mix()
                    prepared_flows[state] = project(state)
                transport(prepared_flows[state], "advection")

                # The evaporation, lifts and rain below, cell by cell in the
                # kernel with the same arithmetic, when it takes the step.
                rained = None if fused is None else fused.rain(
                    q, list(source_q.values()), [source_precip[key] for key in source_q],
                    precip, evaporation_source, evapotranspiration_source, ground_keep,
                    ground_rain)
                returned = None
                if rained is not None:
                    q, p, returned, evaporated, fallen, ground_rain = rained
                    budget["ocean_evaporation"] += evaporated
                    budget["precipitation"] += fallen
                else:
                    # Evaporation from the sea surface
                    evap = cfg.evaporation_rate * np.maximum(qsat_sea - q, 0.0) * sea_uptake
                    if iced.size:
                        # ``flat`` writes through whatever the planes' memory order
                        # (a window's cropped planes need not be C-ordered).
                        evap.flat[iced] += np.maximum(ice_qsat - q.flat[iced],
                                                      0.0) * ice_rate
                    q = q + evap
                    source_q["ocean"] += evap
                    evaporation_source += evap
                    budget["ocean_evaporation"] += total(evap)

                    # Uplift terms. Rain needs air to rise: over flat open ocean with
                    # no convergence there is little forcing, so parcels keep their
                    # moisture and carry it to the coast instead of dumping it at sea.
                    # Backstop saturation, against the smoothed capacity. The ceiling is
                    # generous because the moisture in transit sits in a deep column,
                    # not in a thin film at the surface temperature.
                    lift = base_lift + np.maximum(q - qsat_cap, 0.0) * 0.30
                    # A front rains in proportion to how near saturation it finds the
                    # air: over a storm-track sea, fully; in the dry lee of a range
                    # the westerlies have already wrung out, barely, so a storm track
                    # keeps its rain shadows.
                    saturation = np.clip(q / front_capacity, 0.0, 1.0)
                    lift = lift + storm_lift * saturation
                    # Over dry ground part of it evaporates on the way down and stays
                    # in the passing air.
                    lift = lift * ground_keep
                    # Air climbing a slope condenses as it climbs, as near saturation
                    # as a front needs it, and never more than it holds
                    # (``SLOPE_CONDENSATION``).
                    rain_fraction = 1.0 - (1.0 - np.clip(lift, 0.0, 0.9)) * np.exp(
                        -slope_lift * ground_keep * saturation)
                    p = q * rain_fraction
                    for key in source_q:
                        part = source_q[key] * rain_fraction
                        source_precip[key] += part
                        source_q[key] *= 1-rain_fraction
                    q = q - p
                    precip += p
                    budget["precipitation"] += total(p)
                    ground_rain = ground_rain + p
                # Continental moisture recycling. A large share of what falls on
                # vegetated land transpires straight back into the passing air and
                # rains again further inland. Without this term every continental
                # interior turns to desert a few hundred km from the coast, which
                # is exactly what the first run produced.
                # Transpired moisture is returned to the *boundary layer*, which is
                # well mixed, so it is spread before it can rain again. Returning it
                # to the same cell makes recycling a point-wise positive feedback --
                # wetter cell, more moisture, wetter still -- and coupling that to
                # advection produces Turing-style banding right across every
                # continent at the scale of the mixing length.
                if returned is None:
                    returned = p * land_recycle
                    if land_store is not None:
                        returned = returned + land_store
                    # Record the land source before boundary-layer mixing spreads
                    # it across cell boundaries. Mixing conserves the declared
                    # source mass.
                    evapotranspiration_source += returned
                # Three passes at 0.55, spread east-west once for all three.
                returned = exchange_mix(domain, returned, 1 - (1 - .55) ** 3, (1, 1, 1))
                given = None if fused is None else fused.give_back(
                    q, returned, source_q["recycled"])
                if given is None:
                    q = q + returned
                    source_q["recycled"] += returned
                    budget["recycled_evapotranspiration"] += total(returned)
                else:
                    q, recycled, known[1] = given
                    known[0] = q
                    budget["recycled_evapotranspiration"] += recycled

                transport(eddy_mix, "eddy_mix")
                transport(grid_smooth, "grid_smooth")
            # The ground's rain over the last whole wander cycle (the first
            # step's until one has passed), and how dry that leaves it.
            ground_steps += 1
            if it == 0 or (phase + it + 1) % cycle == 0:
                ground_keep, scale_read = self._subcloud_keep(
                    domain, ground, ground_rain / ground_steps, ground_demand,
                    ground_scale if fixed_scale else None, average_steps, total)
                if not fixed_scale:
                    ground_scale = scale_read
                ground_rain, ground_steps = 0.0, 0

            steps = it + 1
            if crop is not None:
                # Around the window the air is the saved world's, every step.
                for key, plane in source_q.items():
                    plane[crop.margin] = held[key][crop.margin]
                q = sum(source_q.values())

            if counting_from is None and (phase + steps) % cycle == 0:
                # One whole wander cycle on: how much did the air change?
                if reference is not None:
                    change = (total(np.abs(q - reference))
                              / max(total(q), 1e-30))
                    if change < tolerance:
                        settled_at = steps
                        if periodic:
                            sample_steps = cycle
                    elif extrapolate:
                        ahead, last_drift = self._settle_ahead(
                            source_q, reference_tracers, q - reference,
                            last_drift, total)
                        if ahead is not None:
                            source_q = ahead
                            q = sum(source_q.values())
                reference = q.copy()
                if extrapolate:
                    reference_tracers = {key: value.copy()
                                         for key, value in source_q.items()}
            elif counting_from is not None:
                if steps - counting_from > sample_steps - cycle:
                    # The last whole cycle's air, averaged: what a window
                    # holds around itself, since the air at any one step
                    # carries that step's storm wander.
                    for key, value in source_q.items():
                        if key in cycle_air:
                            cycle_air[key] += value
                        else:
                            cycle_air[key] = value.copy()
                    cycle_steps += 1
                if steps - counting_from >= sample_steps:
                    break

        budget["final_storage"] = total(q)
        if sample_steps != average_steps:
            # Seasons can converge at different times. Integrate the
            # representative cycle at the same weight as the original
            # interval, including both ends of its storage ledger. The
            # saved air itself is a cycle mean and is never multiplied.
            repeats = average_steps // sample_steps
            for field in (precip, *source_precip.values(), evaporation_source,
                          evapotranspiration_source):
                field *= repeats
            for key in budget:
                budget[key] *= repeats
        if crop is not None:
            # Back on the planet's grid: the window's cells from this solve,
            # the rest from what the boundary carries.
            fill = _window.get("fill") or {}
            shape = self.elev.shape

            def placed(name, crop_field, default=None):
                base = fill.get(name, default)
                return crop.paste(np.zeros(shape) if base is None else base,
                                  crop_field)

            precip = placed("precip_raw", precip)
            sources_fill = fill.get("precip_source_raw") or {}
            source_precip = {key: crop.paste(sources_fill.get(key, np.zeros(shape)), value)
                             for key, value in source_precip.items()}
            evaporation_source = placed("evaporation_raw", evaporation_source)
            evapotranspiration_source = placed("evapotranspiration_raw",
                                               evapotranspiration_source)
            source_q = {key: crop.paste(boundary_tracers.get(key, np.zeros(shape)), value)
                        for key, value in source_q.items()}
            cycle_air = {key: crop.paste(boundary_tracers.get(key, np.zeros(shape)),
                                         value / max(cycle_steps, 1))
                         for key, value in cycle_air.items()}
            cycle_steps = 1 if cycle_air else 0
        elif scale is not None:
            source_precip = {key: scale.restore(value, rain_weight)
                             for key, value in source_precip.items()}
            precip = sum(source_precip.values())
            evaporation_source = scale.restore(evaporation_source, sea_weight > 0)
            evapotranspiration_source = scale.restore(evapotranspiration_source, self.land)
        budget["closure_residual"] = (
            budget["initial_storage"]
            + budget["ocean_evaporation"]
            + budget["recycled_evapotranspiration"]
            + budget["numerical_transport_adjustment"]
            - budget["precipitation"]
            - budget["final_storage"]
        )
        self._last_moisture_diagnostic = {
            "transport_execution": [getattr(flow, "diagnostics", {})
                                    for flow in prepared_flows.values()],
            "source_precip_raw": source_precip,
            "evaporation_raw": evaporation_source,
            "evapotranspiration_raw": evapotranspiration_source,
            "budget": budget,
            "solve": {
                "steps": steps,
                "step_limit": iterations,
                "settled_at_step": settled_at,
                "counted_steps": steps - (counting_from or 0),
                "represented_steps": average_steps,
                "settle_tolerance": tolerance,
                "last_cycle_change": change,
                "warm_start": _initial is not None,
                "end_phase": (phase + steps) % cycle,
                "ground_scale": ground_scale,
                "window": None if crop is None else {
                    "rows": [int(x) for x in crop.window.rows],
                    "cols": [int(x) for x in crop.window.cols],
                    "margin_cells": crop.margin_cells,
                    "crop_shape": list(crop.shape),
                },
            },
        }
        # Where this solve left the air, for a later solve on nearly the same
        # world to start from (``_initial``) and for a window to hold around
        # itself: the last whole cycle's mean air, since the air of any one
        # step carries that step's storm wander, and a window held to it has
        # an edge that does not follow the wander inside.
        settled_air = ({key: value / cycle_steps for key, value in cycle_air.items()}
                       if cycle_steps else source_q)
        if scale is not None:
            settled_air = {key: scale.restore(value) for key, value in settled_air.items()}
        self._last_moisture_state = {
            "tracers": {key: value for key, value in settled_air.items()
                        if np.any(value)},
            "phase": (phase + steps) % cycle,
            "ground_scale": ground_scale,
        }

        return precip

    def _convective_warmth(self, temp):
        """The warmth convection reads (``LAND_AFTERNOON_C``): the ground's
        temperature at its sea-level equivalent, against the air above it,
        and over land its afternoon's."""
        return (temp + self.elev_km * self.cfg.lapse_rate_c_per_km
                + np.where(self.land, LAND_AFTERNOON_C, 0.0))

    def _inner_tropics(self):
        """1 inside the Hadley cells, fading to 0 between 16° and 6° short of
        their edge (``TROPICAL_CONVERGENCE_EDGE_DEG``). A locked world's
        are its substellar storm (``LockedClimate.storm``)."""
        storm = getattr(self, "_locked_storm", None)
        if self.locked is not None and storm is not None:
            return storm
        edge = float(self.cfg.hadley_edge_deg)
        inner, outer = (edge - TROPICAL_CONVERGENCE_EDGE_DEG[1],
                        edge - TROPICAL_CONVERGENCE_EDGE_DEG[0])
        return smoothstep(outer, inner, np.abs(self.belt_lat_deg))

    def _sverdrup_descent(self, pressure, decl):
        """The air's sinking in the vorticity balance of the summer
        subtropical highs (``SVERDRUP_DESCENT_DEPTH_M``) under the sample's
        sea-level ``pressure`` at the sun's declination ``decl`` (radians),
        in the units of the carrier's divergence: positive where the
        geostrophic wind runs equatorward, negative where it runs poleward,
        nothing in the inner tropics or in winter."""
        f_eff, _ = self._wind_constants()
        east, _ = self.g.gradient(pressure * 100.0)
        v_geo = east / 1000.0 / (self.air_density * f_eff)
        descent = -self.beta / f_eff * v_geo * SVERDRUP_DESCENT_DEPTH_M
        sun = (np.rad2deg(decl)
               / max(effective_obliquity(self.orbit.obliquity_deg), 1e-6))
        summer = np.clip(sun * np.sign(self.belt_lat_deg), 0.0, 1.0)
        return (descent / MIXED_LAYER_DEPTH_M * MOISTURE_CARRIER_GAIN * 1000.0
                * (1.0 - self._inner_tropics()) * summer)

    def _deep_convergence(self):
        """How much harder converging air rains inside the Hadley cells
        (``TROPICAL_CONVERGENCE_GAIN``): the gain inside, 1 beyond."""
        return 1.0 + (TROPICAL_CONVERGENCE_GAIN - 1.0) * self._inner_tropics()

    def _free_divergence(self, pressure, barrier):
        """Large-scale carrier divergence evaluated without differentiating the
        sea-to-land roughness step across coastlines: land reads divergence at
        ``WIND_FRICTION_LAND`` and sea at ``WIND_FRICTION_SEA``, then smoothed
        at ``divergence_smoothing_km``."""
        lat = self.g.lat2d_deg
        trop = (smoothstep(TROPICAL_FRICTION_EDGE_DEG, 4.0, np.abs(lat))
                * WIND_FRICTION_TROPICS)
        slow = smoothstep(48.0, 480.0, float(self.cfg.day_length_hours)) * 0.62
        k_sea = np.clip(np.clip(WIND_FRICTION_SEA + trop, 0.0, 0.95) + slow, 0.0, 0.97)
        k_land = np.clip(np.clip(WIND_FRICTION_LAND + trop, 0.0, 0.95) + slow, 0.0, 0.97)
        # Which friction is asked for is an input, not the run's shared
        # constants: a direct call must get the same winds.
        us, vs = self.winds(pressure, carrier=True, friction=k_sea, _barrier=barrier)
        ul, vl = self.winds(pressure, carrier=True, friction=k_land, _barrier=barrier)
        raw = np.where(
            self.land,
            self.g.divergence(ul * MOISTURE_CARRIER_GAIN, vl * MOISTURE_CARRIER_GAIN),
            self.g.divergence(us * MOISTURE_CARRIER_GAIN, vs * MOISTURE_CARRIER_GAIN),
        )
        return self.g.smooth_km(raw, self.cfg.divergence_smoothing_km)

    def _open_ocean_geometry(self):
        """Ocean fraction within ``OPEN_OCEAN_SMOOTH_KM`` and distance (km) to
        broad open ocean (excluding narrow enclosed inland seas)."""
        cached = getattr(self, "_open_ocean_geom_cached", None)
        if cached is not None:
            return cached
        if not np.any(self.ocean):
            share = np.zeros(self.elev.shape, dtype=float)
            dist = np.zeros(self.elev.shape, dtype=float)
            self._open_ocean_geom_cached = (share, dist, False)
            return self._open_ocean_geom_cached
        if not np.any(self.land):
            share = np.ones(self.elev.shape, dtype=float)
            dist = np.zeros(self.elev.shape, dtype=float)
            self._open_ocean_geom_cached = (share, dist, True)
            return self._open_ocean_geom_cached
        from .sphere import jump_flood_distance
        share = np.clip(self.g.smooth_km(self.ocean.astype(float), OPEN_OCEAN_SMOOTH_KM),
                        0.0, 1.0)
        broad = self.ocean & (share >= OPEN_OCEAN_SHARE_MIN)
        if np.any(broad):
            dist, _ = jump_flood_distance(self.g, broad)
            has_broad = True
        else:
            dist = np.zeros(self.elev.shape, dtype=float)
            has_broad = False
        self._open_ocean_geom_cached = (share, dist, has_broad)
        return self._open_ocean_geom_cached

    def _continental_occlusion(self):
        """Storm-track occlusion factor over deep continental interiors, 0-1:
        1 over open ocean and within ``STORM_OCCLUSION_KNEE_KM`` of broad sea,
        decaying exponentially deeper inland."""
        _, open_dist, has_broad = self._open_ocean_geometry()
        if not has_broad:
            return np.ones(self.elev.shape, dtype=float)
        return np.exp(-np.maximum(open_dist - STORM_OCCLUSION_KNEE_KM, 0.0)
                      / STORM_OCCLUSION_DECAY_KM)

    def _open_ocean_fetch_share(self):
        """Evaporation fetch factor over seas, 1 on broad oceans and tapering
        to ``ENCLOSED_SEA_UPTAKE_FLOOR`` on narrow enclosed inland seas."""
        share, _, has_broad = self._open_ocean_geometry()
        if not has_broad or not np.any(self.land):
            return 1.0
        lo, hi = ENCLOSED_SEA_UPTAKE_SHARE
        ramp = smoothstep(lo, hi, share)
        return np.where(
            self.ocean,
            ENCLOSED_SEA_UPTAKE_FLOOR + (1.0 - ENCLOSED_SEA_UPTAKE_FLOOR) * ramp,
            1.0)

    def _shallow_heat_low(self):
        """The share of a dry heat low that is shallow: 1 under the Hadley
        cells' descent beyond their convecting core. Over open ocean it stays
        beyond the inner tropics; over land the dry heat-low belt reaches
        across ``SHALLOW_HEAT_LOW_LAT_BELOW_EDGE_DEG`` short of the Hadley
        edge, ending at ``_monsoon_edge``."""
        base = (1.0 - self._inner_tropics()) * self._monsoon_edge()
        if self.locked is not None:
            return base
        edge = float(self.cfg.hadley_edge_deg)
        lo = max(0.0, edge - SHALLOW_HEAT_LOW_LAT_BELOW_EDGE_DEG[0])
        hi = max(lo + 1.0, edge - SHALLOW_HEAT_LOW_LAT_BELOW_EDGE_DEG[1])
        land_shallow = smoothstep(lo, hi, np.abs(self.belt_lat_deg)) * self._monsoon_edge()
        land_mask = self.g.smooth(self.land.astype(float), passes=4, weight=0.5)
        return base + (land_shallow - base) * land_mask

    def _subtropical_sea_level_lift(self):
        """Sea-level-equivalent warmth for subtropical uplands outside the
        inner tropics in all seasons, fading out past the Hadley edge so
        mid-latitude plateaus (>=45°) still read their own cold."""
        edge = float(self.cfg.hadley_edge_deg)
        inner = edge + SUBTROPICAL_SEA_LEVEL_EXTEND_DEG
        outer = inner + SUBTROPICAL_SEA_LEVEL_FADE_DEG
        reach = smoothstep(outer, inner, np.abs(self.belt_lat_deg))
        return self.surface_km * self.cfg.lapse_rate_c_per_km * np.maximum(
            reach - self._inner_tropics(), 0.0)

    def _vapour_above_ground(self):
        """The share of the column's vapour above the ground that tropical
        convection and convergence rain from (``VAPOUR_SCALE_HEIGHT_KM``): 1
        over the sea and beyond the tropics."""
        above = np.exp(-self.elev_km / VAPOUR_SCALE_HEIGHT_KM)
        return np.where(self.land, 1.0 + (above - 1.0) * self._inner_tropics(), 1.0)

    def _sea_level_lift(self):
        """What the thermal pressure term adds back to the surface
        temperature: the ground's height at the lapse rate inside the
        tropics, nothing beyond them (the heat-low notes at
        ``LATENT_LOW_HPA_PER_MM_DAY``)."""
        return self.surface_km * self.cfg.lapse_rate_c_per_km * self._inner_tropics()

    def _summer_sea_level_lift(self):
        """What the thermal pressure term adds back to the surface
        temperature in summer beyond the tropics: the ground's height at the
        lapse rate out to ``hadley_edge_deg + SUMMER_PLATEAU_EXTEND_DEG``,
        fading out over ``SEA_LEVEL_READING_FADE_DEG`` beyond it."""
        edge = float(self.cfg.hadley_edge_deg) + SUMMER_PLATEAU_EXTEND_DEG
        reach = smoothstep(edge + SEA_LEVEL_READING_FADE_DEG, edge,
                           np.abs(self.belt_lat_deg))
        return self.surface_km * self.cfg.lapse_rate_c_per_km * np.maximum(
            reach - self._inner_tropics(), 0.0)

    def _equatorward_ocean(self):
        """Broad-ocean fraction equatorward of each cell across the adjacent
        tropical moisture-supply corridor (4-26° equatorward, up to 6° across
        the equator), smoothed at planetary scale and cached per world."""
        cached = getattr(self, "_eq_ocean_cached", None)
        if cached is not None:
            return cached
        open_share, _, has_broad = self._open_ocean_geometry()
        if not has_broad or not np.any(self.land):
            res = np.zeros(self.elev.shape, dtype=float)
            self._eq_ocean_cached = res
            return res
        lat1d = self.belt_lat_deg[:, 0]
        out = np.zeros_like(open_share)
        for r in range(open_share.shape[0]):
            lat = lat1d[r]
            if lat >= 0.0:
                sel = (lat1d >= max(-6.0, lat - 26.0)) & (lat1d <= lat - 4.0)
            else:
                sel = (lat1d >= lat + 4.0) & (lat1d <= min(6.0, lat + 26.0))
            if np.any(sel):
                out[r] = open_share[sel].mean(axis=0)
        res = np.clip(self.g.smooth_km(out, 1200.0), 0.0, 1.0)
        self._eq_ocean_cached = res
        return res

    def _warm_season(self, temp):
        """Thermal warm-season indicator (0-1) from synoptic-scale surface
        heating above the annual level, following land/sea thermal lag."""
        heat_sm = self.g.smooth_km(temp - self._annual_level(), 800.0)
        return smoothstep(0.6, 2.5, heat_sm)

    def _monsoon_inflow_low(self, temp, sun):
        """Coupled continent-ocean summer monsoon trough (hPa) and equatorward
        oceanic ITCZ migration share (0-1). Heated warm subtropical land
        backed equatorward by broad ocean deepens the summer monsoon low and
        lifts the equatorial oceanic trough directly equatorward of it so
        cross-equatorial monsoon inflow runs unimpeded onto the continent."""
        if (self.locked is not None or self.cfg.illumination_mode == "fixed"
                or not np.any(self.land) or not np.any(self.ocean)):
            return 0.0, 0.0
        lat = self.belt_lat_deg
        edge = float(self.cfg.hadley_edge_deg)
        sol_sum = np.clip(sun * np.sign(lat), 0.0, 1.0)
        season_w = np.maximum(sol_sum, MONSOON_AUTUMN_TAIL * self._warm_season(temp))
        heating = np.maximum(temp - self._annual_level() - 1.0, 0.0)
        # In the late-summer/early-autumn thermal-lag tail (sol_sum == 0),
        # bound heating so cooling mid-latitude interiors do not out-deepen
        # the subtropical monsoon trough.
        autumn_cap = np.minimum(heating, 2.3)
        heating = autumn_cap + (heating - autumn_cap) * sol_sum
        t_sl = temp + np.minimum(self.surface_km, 2.0) * self.cfg.lapse_rate_c_per_km
        warm_air = smoothstep(16.0, 27.0, t_sl) * smoothstep(4.8, 2.2, self.surface_km)
        oc_gate = smoothstep(0.50, 0.75, self._equatorward_ocean())
        eff_lat = np.abs(lat) + 6.0 * (1.0 - sol_sum)
        lat_win = (smoothstep(MONSOON_INFLOW_LAT_LO_DEG[0],
                              MONSOON_INFLOW_LAT_LO_DEG[1], eff_lat)
                   * smoothstep(edge + MONSOON_INFLOW_LAT_HI_OFF_DEG[0],
                                edge + MONSOON_INFLOW_LAT_HI_OFF_DEG[1], eff_lat))
        land_mass = self.g.smooth_km(self.land.astype(float), 1100.0)
        mass_gate = smoothstep(0.30, 0.65, land_mass)
        raw = (heating * warm_air * self.land.astype(float)
               * mass_gate * oc_gate * lat_win * season_w)
        low = MONSOON_INFLOW_HPA_PER_C * self.g.smooth_km(
            raw, MONSOON_INFLOW_SMOOTHING_KM)
        lat1d = lat[:, 0]
        poleward = np.zeros_like(low)
        for r in range(low.shape[0]):
            l = lat1d[r]
            if l >= 0.0:
                sel = (lat1d >= l + 5.0) & (lat1d <= l + 28.0)
            else:
                sel = (lat1d <= l - 5.0) & (lat1d >= l - 28.0)
            if np.any(sel):
                poleward[r] = low[sel].max(axis=0)
        poleward = self.g.smooth_km(poleward, 1400.0)
        eq_damp = (MONSOON_ITCZ_JUMP_SHARE * smoothstep(0.8, 4.0, poleward)
                   * smoothstep(23.0, 12.0, np.abs(lat)))
        return low, eq_damp

    def _marine_inflow_tracer(self, u, v, sst, sst_anomaly, front_keep):
        """Warm broad-ocean air fraction (0-1) advected along the moisture
        carrier ``(u, v)`` with synoptic mixing and single-pass mountain-lee
        drying ``front_keep``. Distinguishes moist monsoon inflow from dry
        continental or offshore desert heat lows."""
        open_share, _, has_broad = self._open_ocean_geometry()
        if not has_broad or not np.any(self.land):
            return np.zeros(self.elev.shape, dtype=float)
        if sst_anomaly is None:
            unstable = 1.0
        else:
            unstable = 1.0 - np.clip(
                -np.asarray(sst_anomaly, dtype=float) / UPWELLING_STABLE_C, 0.0, 1.0)
        warm_sea = smoothstep(18.0, 25.0, sst) * unstable
        source = np.where(self.ocean, smoothstep(0.30, 0.65, open_share) * warm_sea, 0.0)
        sample = self._advection_sampler(u, v, 30000.0)
        if type(self.g) is Grid:
            marine = grid_kernel.surface_equilibrium(
                sample, source, self.ocean, MONSOON_MARINE_TRACER_STEPS,
                offsets=eddy_offsets(self.g, MONSOON_MARINE_TRACER_EDDY_KM),
                strength=MONSOON_MARINE_TRACER_EDDY, decay=MONSOON_MARINE_TRACER_DECAY)
            if marine is not None:
                return self.g.smooth_km(marine * front_keep, 150.0)
        marine = source.copy()
        for _ in range(MONSOON_MARINE_TRACER_STEPS):
            adv = sample(marine)
            adv = self._eddy_mix(adv, MONSOON_MARINE_TRACER_EDDY,
                                 MONSOON_MARINE_TRACER_EDDY_KM)
            marine = np.where(self.ocean, source, adv * MONSOON_MARINE_TRACER_DECAY)
        return self.g.smooth_km(marine * front_keep, 150.0)

    def _wave_length_deg(self):
        """(c / beta)^1/2 at the equator, degrees, for
        ``LATENT_LOW_WAVE_SPEED_MS``: the equatorial Rossby radius."""
        g, cfg = self.g, self.cfg
        omega = 2.0 * np.pi / (float(cfg.day_length_hours) * 3600.0)
        beta = 2.0 * omega / (g.radius_km * 1000.0)
        return float(np.rad2deg(np.sqrt(LATENT_LOW_WAVE_SPEED_MS / beta)
                                / (g.radius_km * 1000.0)))

    def _equatorial_trapping(self):
        """1 within Gill's equatorial length (c / 2 beta)^1/2
        (``LATENT_LOW_WAVE_SPEED_MS``), fading to 0 at twice it, never past
        the convergence gain's fade."""
        length = self._wave_length_deg() / np.sqrt(2.0)
        reach = float(self.cfg.hadley_edge_deg) - TROPICAL_CONVERGENCE_EDGE_DEG[0]
        return smoothstep(min(2.0 * length, reach), min(length, reach),
                          np.abs(self.belt_lat_deg))

    def _monsoon_deep_window(self):
        """Tropical-margin band (0-1) where warm-marine summer monsoon
        convergence gets deep tropical convective gain: starts outside the
        inner equatorial core (14-21°) and fades before the Hadley edge
        (``MONSOON_DEEP_LAT_BELOW_EDGE_DEG``) so temperate mid-latitude
        subtropics (e.g. >30°) do not rain out moisture headed poleward."""
        edge = float(self.cfg.hadley_edge_deg)
        inner, outer = MONSOON_DEEP_LAT_BELOW_EDGE_DEG
        alat = np.abs(self.belt_lat_deg)
        return (smoothstep(14.0, 21.0, alat)
                * smoothstep(edge - outer, edge - inner, alat))

    def _monsoon_edge(self):
        """1 inside the Hadley cells, fading out across their edge
        (``MONSOON_TROUGH_POLEWARD_DEG``)."""
        edge = float(self.cfg.hadley_edge_deg)
        return smoothstep(edge + MONSOON_TROUGH_POLEWARD_DEG[1],
                          edge + MONSOON_TROUGH_POLEWARD_DEG[0], np.abs(self.belt_lat_deg))

    def _annual_level(self):
        """The surface temperature's annual level, the seasons' mean, at the
        ground's height: ``base_temperature`` without its seasonal swing."""
        return self._annual_mean_raw - self.surface_km * self.cfg.lapse_rate_c_per_km

    def _monsoon_trough(self, heating):
        """A first solve's monsoon trough, hPa (``MONSOON_TROUGH_HPA_PER_C``):
        the surface heated above its annual level, the sea weighted as the
        thermal term weights it, outside the equatorial trapping and inside
        the Hadley cells, spread at the trough's scale."""
        window = (1.0 - self._equatorial_trapping()) * self._monsoon_edge()
        heat = np.maximum(heating, 0.0) * self._thermal_pressure_weight() * window
        return MONSOON_TROUGH_HPA_PER_C * self.g.smooth_km(heat, MONSOON_TROUGH_SMOOTHING_KM)

    def _monsoon_latent(self, season_rain_mm):
        """The monsoon trough, hPa by season, of an earlier solve's rain in
        each season (``MONSOON_LATENT_HPA_PER_MM_DAY``): its excess over its
        latitude's mean beyond the equatorial Rossby radius, at the scale
        sea-level pressure is resolved at. None without the rain."""
        if not season_rain_mm:
            return None
        g, cfg = self.g, self.cfg
        radius = self._wave_length_deg()
        reach = float(cfg.hadley_edge_deg) - TROPICAL_CONVERGENCE_EDGE_DEG[0]
        window = smoothstep(min(radius, reach), min(2.0 * radius, reach),
                            np.abs(self.belt_lat_deg)) * self._monsoon_edge()
        lows = {}
        for name, rain in season_rain_mm.items():
            heat = np.asarray(rain, dtype=float) / 365.25 * window
            excess = np.maximum(heat - heat.mean(axis=1, keepdims=True), 0.0)
            lows[name] = MONSOON_LATENT_HPA_PER_MM_DAY * g.smooth_km(
                excess, cfg.pressure_smoothing_km)
        return lows

    def _latent_low(self, rain_mm):
        """The heat low, hPa, of an earlier solve's annual rain
        (``LATENT_LOW_HPA_PER_MM_DAY``): its excess over its latitude's mean,
        trapped within twice Gill's equatorial length, spread over the
        equatorial Rossby radius (never under the scale sea-level pressure is
        resolved at). None without the rain."""
        if rain_mm is None:
            return None
        g, cfg = self.g, self.cfg
        heat = np.asarray(rain_mm, dtype=float) / 365.25 * self._equatorial_trapping()
        excess = np.maximum(heat - heat.mean(axis=1, keepdims=True), 0.0)
        radius_km = np.deg2rad(self._wave_length_deg()) * g.radius_km
        return LATENT_LOW_HPA_PER_MM_DAY * g.smooth_km(
            excess, max(radius_km, float(cfg.pressure_smoothing_km)))

    def _subcloud_keep(self, domain, ground, rain, demand_mm, scale, steps, total):
        """The share of each step's rain that reaches the ground (all of it at
        sea and on humid ground, ``1 - SUBCLOUD_EVAPORATION_MAX`` on arid
        ground) and the calibration it was read in. ``rain`` is one step's raw
        rain, averaged over a wander cycle; ``scale`` turns the rain of
        ``steps`` counted steps into mm a year, and without one the domain's
        mean rain stands for ``global_mean_precip_mm``. The dryness is spread
        as the land's returned water is, so a single cell's rain does not set
        its own."""
        if scale is None:
            mean = total(rain) / max(total(np.ones_like(rain)), 1e-30)
            scale = float(self.water_budget_mm) / max(mean * steps, 1e-30)
        aridity = np.divide(rain * (steps * float(scale)), demand_mm,
                            out=np.full_like(rain, np.inf), where=demand_mm > 1e-9)
        arid, humid = SUBCLOUD_ARIDITY
        dry = np.where(ground, np.clip((humid - aridity) / (humid - arid), 0.0, 1.0), 0.0)
        dry = exchange_mix(domain, dry, 1 - (1 - .55) ** 3, (1, 1, 1))
        return (1.0 - SUBCLOUD_EVAPORATION_MAX * np.where(ground, dry, 0.0),
                float(scale))

    @staticmethod
    def _settle_ahead(tracers, before, drift, last_drift, total):
        """Step a warm-started solve's air ahead along its slowest mode
        (``MOISTURE_EXTRAPOLATION_ALIGNMENT``).

        ``drift`` is the air's change over the cycle just run and
        ``last_drift`` the cycle's before; ``before`` is each tracer at the
        start of this cycle. When the two drifts point the same way and
        shrink at a steady rate, the air is moving along one mode, and the
        mode's remaining change, ``rate / (1 - rate)`` of this cycle's, is
        added at once: Aitken's extrapolation of a geometric series. Returns
        the tracers moved ahead, or None, and the drift the next cycle's is
        to be read against (none after a step: the step's own change is not
        the mode's).
        """
        if last_drift is None:
            return None, drift
        square = total(last_drift * last_drift)
        rate = total(drift * last_drift) / max(square, 1e-300)
        aligned = rate * np.sqrt(square / max(total(drift * drift), 1e-300))
        low, high = MOISTURE_EXTRAPOLATION_RATE
        if aligned < MOISTURE_EXTRAPOLATION_ALIGNMENT or not low <= rate <= high:
            return None, drift
        gain = rate / (1.0 - rate)
        return {key: np.maximum(value + gain * (value - before[key]), 0.0)
                for key, value in tracers.items()}, None

    def _east_coast_storms(self, sst_anomaly, decl):
        """The storm factor, 0-1, of the cool season's storms on the land
        upwind of a warm current (``EAST_COAST_STORM_WARMTH_C``): the sea's
        current warmth carried upstream of the spin over the land, fading
        over ``EAST_COAST_STORM_REACH_KM``; and of the winter's storms over
        the sea downstream of it, decaying over ``STORM_DRIFT_KM``. Nothing in
        summer, over the sea at the equinox, or without a sea anomaly and a
        declination to read."""
        if sst_anomaly is None or decl is None:
            return 0.0
        g, cfg = self.g, self.cfg
        warm = np.where(self.ocean, np.maximum(np.asarray(sst_anomaly, dtype=float), 0.0), 0.0)
        source = warm.copy()
        h, w = warm.shape
        keep = np.exp(-np.broadcast_to(np.asarray(g.dlon_km, dtype=float), (h, w))[:, 0]
                      / EAST_COAST_STORM_REACH_KM)
        # Over the sea, below, the storms decay as the storm track's do.
        drift_keep = np.exp(-np.broadcast_to(np.asarray(g.dlon_km, dtype=float), (h, w))[:, 0]
                            / STORM_DRIFT_KM)
        ocean = np.asarray(self.ocean, dtype=bool)
        step = 1 if self.spin > 0 else -1
        # Both sweeps below, row by row in the compiled library
        # (world/ground_kernel.py), when it takes them.
        from . import ground_kernel
        swept = ground_kernel.storm_sweeps(warm, keep, drift_keep, ocean, step)
        if swept is not None:
            warm, source = swept
        # Each column takes the warmth of the one downstream of it, one
        # column's fading on, swept upstream twice round the ring.
        for k in range(2 * w if swept is None else 0):
            column = (-k * step) % w
            np.maximum(warm[:, column], warm[:, (column + step) % w] * keep,
                       out=warm[:, column])
        sun = (np.rad2deg(decl)
               / max(effective_obliquity(self.orbit.obliquity_deg), 1e-6))
        lat = self.belt_lat_deg
        cool = 1.0 - np.clip(sun * np.sign(lat), 0.0, 1.0)
        edge = float(cfg.hadley_edge_deg)
        band = smoothstep(edge + EAST_COAST_STORM_LAT_DEG[0],
                          edge + EAST_COAST_STORM_LAT_DEG[1], np.abs(lat))
        coast = np.where(self.land, np.clip(warm / EAST_COAST_STORM_WARMTH_C, 0.0, 1.0)
                         * cool * band, 0.0)
        # Over the sea, the winter's storms that form on the warm current
        # run downstream with the spin and decay as the storm track's do
        # (``STORM_DRIFT_KM``), each column taking the warmth of the one
        # upstream of it, one column's fading on; a coast ends them.
        for k in range(2 * w if swept is None else 0):
            column = (k * step) % w
            carried = np.maximum(source[:, column], source[:, (column - step) % w] * drift_keep)
            source[:, column] = np.where(ocean[:, column], carried, 0.0)
        winter = np.clip(-sun * np.sign(lat), 0.0, 1.0)
        return coast + (np.clip(source / EAST_COAST_STORM_WARMTH_C, 0.0, 1.0)
                        * winter * band)

    def _basin_tilt(self):
        """The storm track's tilt across the ocean basins
        (``STORM_TRACK_TILT``), fixed for the world and kept: for each cell
        the fractional row it reads its storm factor from (``"track"``, and
        ``"formed"`` for the storms that form over the currents); and ``"eastern"``,
        0-1, how far the cell lies into a broad basin's eastern two thirds
        (``FRONT_TRAIL_EAST_KM``). Distances run along each row to the walls
        that bound a basin (``_basin_barrier``) in the spin's frame, so a
        retrograde world's track tilts the other way. A row of unbroken sea
        has no basin and no tilt."""
        kept = getattr(self, "_tilt_kept", None)
        if kept is not None:
            return kept
        g = self.g
        h, w = self.land.shape
        barrier = self._basin_barrier()
        walls = barrier if self.spin > 0 else barrier[:, ::-1]
        columns = np.arange(2 * w)
        twice = np.concatenate([walls, walls], axis=1)
        following = np.minimum.accumulate(
            np.where(twice, columns[None, :], 3 * w)[:, ::-1], axis=1)[:, ::-1][:, :w]
        previous = np.maximum.accumulate(
            np.where(twice, columns[None, :], -1), axis=1)[:, w:]
        here = np.arange(w)[None, :]
        dx = np.broadcast_to(np.asarray(g.dlon_km, dtype=float), (h, w))
        from_east = (following - here) * dx
        from_west = (here + w - previous) * dx
        if self.spin <= 0:
            from_east, from_west = from_east[:, ::-1], from_west[:, ::-1]
        sea = np.asarray(self.ocean, dtype=bool)
        basin = walls.any(axis=1)[:, None] & sea
        span = from_west + from_east
        limit = STORM_TRACK_TILT_MAX_KM
        # Poleward downstream of the basin's middle, equatorward upstream,
        # but not into the trades.
        track = np.clip(STORM_TRACK_TILT * (from_west - 0.5 * span), -limit, limit)
        edge = float(self.cfg.hadley_edge_deg)
        lo, hi = EAST_COAST_STORM_LAT_DEG
        trades = smoothstep(edge + lo, edge + hi, np.abs(self.belt_lat_deg))
        track = np.where(basin, np.where(track < 0.0, track * trades, track), 0.0)
        formed = np.where(basin, np.minimum(STORM_TRACK_TILT * from_west, limit), 0.0)
        third = from_west / np.maximum(span, 1.0)
        eastern = np.where(basin, smoothstep(1.0 / 3.0, 1.0, third)
                           * smoothstep(*OVERTURNING_BASIN_KM, span), 0.0)

        # Over land, the nearest sea's, fading inland.
        share = g.smooth_km(sea.astype(float), STORM_TRACK_SMOOTHING_KM)
        inland = np.exp(-self.dist_to_sea / EAST_COAST_STORM_REACH_KM)

        def ashore(field):
            spread = g.smooth_km(np.where(sea, field, 0.0), STORM_TRACK_SMOOTHING_KM)
            return np.where(sea, field, spread / np.maximum(share, 1e-6) * inland)

        track, eastern = ashore(track), ashore(eastern)
        # Rows run north to south; neither shift crosses the equator.
        half = h // 2
        rows = np.arange(h, dtype=float)[:, None]
        north = rows < half

        def source(shift_km):
            at = np.where(north, rows + shift_km / g.dlat_km, rows - shift_km / g.dlat_km)
            return np.where(north, np.clip(at, 0.0, half - 1.0), np.clip(at, h - half, h - 1.0))

        self._tilt_kept = {"track": source(track), "formed": source(formed),
                           "eastern": eastern}
        return self._tilt_kept

    def _tilted(self, field, kind):
        """``field`` read along the tilted storm track (``_basin_tilt``):
        linearly between the two rows either side of the cell's source row,
        both in the cell's own hemisphere."""
        at = self._basin_tilt()[kind]
        h = at.shape[0]
        low = np.floor(at).astype(np.intp)
        last = np.where(np.arange(h) < h // 2, h // 2 - 1, h - 1)[:, None]
        high = np.minimum(low + 1, last)
        share = at - low
        cols = np.arange(field.shape[1])[None, :]
        return field[low, cols] * (1.0 - share) + field[high, cols] * share

    def _storm_drift(self, storm, length_km=None, equatorward=False):
        """The storms' frontal lift carried poleward over their lives
        (``STORM_DRIFT_KM``): each latitude sees the strongest storm factor
        equatorward of it, fading exponentially with the distance.
        ``equatorward`` carries it the other way, as the trailing cold fronts
        do (``FRONT_TRAIL_KM``); neither crosses the equator."""
        length_km = STORM_DRIFT_KM if length_km is None else float(length_km)
        if length_km <= 0.0:
            return storm
        h = storm.shape[0]
        half = h // 2
        keep = float(np.exp(-np.pi * self.g.radius_km / h / length_km))
        out = np.array(storm, dtype=float, copy=True)
        # Rows run north to south. A row's strongest decayed storm is its own
        # or the next row's on the side it is carried from, one row's fading on.
        if equatorward:
            for r in range(1, half):
                np.maximum(out[r], out[r - 1] * keep, out=out[r])
            for r in range(h - 2, h - half - 1, -1):
                np.maximum(out[r], out[r + 1] * keep, out=out[r])
            return out
        for r in range(half - 2, -1, -1):
            np.maximum(out[r], out[r + 1] * keep, out=out[r])
        for r in range(h - half + 1, h):
            np.maximum(out[r], out[r - 1] * keep, out=out[r])
        return out

    def _evaporative_demand(self, temp, sunlight=None):
        """Land's evaporative demand, against a wet tropical surface's
        (``RECYCLE_REFERENCE_C``): Priestley-Taylor's s / (s + gamma) at the
        surface temperature times this sample's daily-mean sunlight over the
        planet's strongest annual sunlight, once the ground has thawed. Ice,
        snow and cloud are not read: the share it sets is of the rain."""
        from .soil_water import equilibrium_share, thaw
        if sunlight is None:
            sunlight = self.insolation(self.declination(0.25), 0.25)
        reference = getattr(self, "_insol_ref", None) or float(np.max(sunlight))
        pressure = float(self.cfg.surface_pressure_bar)
        t = np.clip(temp, -30.0, 45.0)
        return (thaw(t) * equilibrium_share(t, pressure)
                / equilibrium_share(RECYCLE_REFERENCE_C, pressure)
                * np.asarray(sunlight, dtype=float) / max(reference, 1e-9))

    def _eddy_activity(self, temp, smoothing_km):
        """Travelling storms' activity, 0-1, from the poleward fall of the
        zonal-mean sea-level temperature they grow on
        (``EDDY_GRADIENT_C_PER_1000KM``). Storm tracks run round the planet,
        so the zonal mean is read: a coast or a range is not a storm track."""
        sea_level = temp + self.elev_km * self.cfg.lapse_rate_c_per_km
        zonal = np.broadcast_to(sea_level.mean(axis=1, keepdims=True),
                                sea_level.shape)
        _, north = self.g.gradient(self.g.smooth_km(zonal, smoothing_km))
        return np.clip(np.abs(north) * 1000.0
                       / EDDY_GRADIENT_C_PER_1000KM, 0.0, 1.0)

    def _crest_ground(self, ground):
        """``ground``, metres, raised to its ridges: land above its mean over
        ``CREST_RELIEF_KM`` by as much as it stands above it, up to
        ``CREST_RELIEF_SIGMAS`` times the land's spread about that mean."""
        g = self.g
        # The mean and the spread are the land's alone: the sea beside a
        # coastal plain does not make the plain a ridge.
        land = self.land.astype(float)
        share = np.maximum(g.smooth_km(land, CREST_RELIEF_KM), 1e-9)
        rest = ground - g.smooth_km(ground * land, CREST_RELIEF_KM) / share
        spread = np.sqrt(np.maximum(
            g.smooth_km(rest * rest * land, CREST_RELIEF_KM) / share, 0.0))
        ridge = np.clip(rest, 0.0, spread)
        return ground + CREST_RELIEF_SIGMAS * np.where(self.land, ridge, 0.0)

    def _rain_rise_ground(self):
        """The ground the rain's lifts climb, metres: the land lightly
        smoothed, the sea at 0."""
        return self.g.smooth(np.maximum(self.elev, 0.0), passes=3, weight=0.5)

    def _rain_terrain_gradient(self, ground=None):
        return self.g.gradient(self._rain_rise_ground() if ground is None else ground)

    def _upwind_climb(self, u, v, ground):
        """How fast air blown by ``u``/``v`` (m/s) climbs ``ground``
        (metres), m/s: the ground's rise into each cell from one cell upwind,
        at the wind's speed, and nothing where it descends. The rises add up
        along a path to the ground's own rise whatever the grid, and each is
        counted where the air arrives on the higher ground. The centred
        gradient counted the rise from a coast to the first land cell half
        over the sea before it, which rained more than the slope behind it."""
        speed, heading_e, heading_n = self._heading(u, v)
        step_km = float(self.g.dlat_km)
        rise = ground - self._along_wind(ground, -heading_e, -heading_n, step_km)
        return np.maximum(speed * rise / (step_km * 1000.0), 0.0)

    # ------------------------------------------------------------------
    # Driver
    # ------------------------------------------------------------------

    def run(self, progress=None, *, warm_start=None, window=None, boundary=None,
            land_evaporation=None):
        """
        `progress(f)`, if given, is called with a 0..1 fraction as the run
        proceeds. Moisture transport is minutes of work on a full-resolution
        grid, and it is the caller's only chance to say so: the fraction keeps
        moving *inside* each season, which is where the minutes actually go.

        ``warm_start`` is an earlier run's ``moisture_states()`` on nearly the
        same world (the build's second pass on its finished terrain): each
        season's air starts where that run left it rather than dry, and the
        solve stops once it has settled again.

        ``land_evaporation`` is the soil's evaporation by season from an
        earlier solve's climate (``soil_water.land_evaporation``): the land
        returns what the soil evaporated, its store carried between the
        seasons, instead of the demand's share of each season's rain. A
        build's final solve takes its first solve's soil, as it takes its air.
        Its ``rain_mm``, the earlier solve's annual rain, sets the latent heat
        lows in this solve's pressure (``_latent_low``), and its
        ``season_rain_mm`` the monsoon trough (``_monsoon_latent``).

        ``window`` (a ``climate_window.ClimateWindow``) re-solves the moisture
        only inside that rectangle, with ``boundary`` (a
        ``climate_window.ClimateBoundary``, the saved climate) around it: the
        saved air is the warm start and the fixed inflow, the saved
        temperature and winds hold outside the window, and the saved
        calibration turns its rain into millimetres. See
        world/climate_window.py for what comes back outside the window.
        """
        cfg, g = self.cfg, self.g
        crop = None
        if window is not None:
            from .climate_window import MoistureCrop, moisture_margin
            from .moisture_transport import eddy_offsets as _eddy_offsets
            if boundary is None:
                raise ValueError("a climate window needs the saved climate as its boundary")
            crop = MoistureCrop(g, window, moisture_margin(
                g, _eddy_offsets(g, cfg.eddy_length_km)))
            outside = ~crop.paste(np.zeros(self.elev.shape),
                                  np.ones(crop.shape)).astype(bool)

        # Ten reported beats: four preliminary wind passes, the currents, the
        # four real seasons, and the closing statistics.
        def beat(n):
            if progress:
                progress(n / 10.0)

        self._held_ice_offset_c = None if boundary is None else getattr(
            boundary, "ice_offset_c", None)
        self._precompute_annual()

        # These planes depend on this run's terrain/configuration and annual
        # ice, never on a seasonal sample. Keep them local, shared read-only
        # by seasonal workers, so a later run rebuilds them from its inputs.
        damping = self._thermal_damping()
        land_pull = g.smooth(self.land.astype(float), passes=10, weight=0.6)
        ridge_weakening = self._ridge_summer_weakening()
        thermal_weight = self._thermal_pressure_weight()
        sea_level_lift = self._sea_level_lift()
        # The heat lows of the rain an earlier solve left (the soil year's
        # hand-over carries it); a first solve has none.
        latent = self._latent_low((land_evaporation or {}).get("rain_mm"))
        # The monsoon trough of that solve's seasons of rain; a first solve
        # reads the surface's heating above its annual level instead.
        monsoon = self._monsoon_latent((land_evaporation or {}).get("season_rain_mm"))

        def boundary_season(si):
            return (boundary.seasons.get(cfg.seasons[si]) or {}) if crop is not None else {}

        def season_monsoon(index):
            return None if monsoon is None else monsoon.get(cfg.seasons[index])

        wind_constants = self._wind_constants()
        barrier = self._blocking_barrier()
        surface_ratio = self._surface_wind_ratio()
        # A region world's what-if prevailing wind, inside its region and the
        # ring round it (world/whatif_wind.py); None on every other world.
        from .whatif_wind import climate_wind
        region_wind = climate_wind(g, cfg)
        rise_ground = self._rain_rise_ground()
        terrain_gradient = self._rain_terrain_gradient(rise_ground)
        # Kept on the climate before the seasons start, so every season's
        # worker reads the one tilt (``_basin_tilt``) and the one open-ocean
        # geometry (``_open_ocean_geometry``, a jump flood): a worker that
        # made its own would solve it again, and leave it on its copy only.
        self._basin_tilt()
        self._open_ocean_geometry()

        # Pass 1: temperature and winds without ocean currents, so we can build
        # the currents; pass 2 folds the resulting SST anomalies back in.
        phases = np.linspace(0.0, 1.0, 4, endpoint=False)
        season_weights = orbital_time_weights(self.orbit, phases)
        self.season_weights = np.asarray(season_weights, dtype=float)
        prelim_u, prelim_v = [], []
        saved_ocean = (crop is not None and boundary.sst_anomaly is not None
                       and boundary.current_u is not None
                       and boundary.current_v is not None)
        for i, ph in enumerate(() if saved_ocean else phases):
            decl = self.declination(ph)
            t = self.base_temperature(decl, ph, _damping=damping)
            p = self.pressure_field(
                t, decl, _land_pull=land_pull, _thermal_weight=thermal_weight,
                _sea_decl=self.declination(ph - ITCZ_SEA_LAG_YEARS),
                _sea_level_lift=sea_level_lift, _latent=latent,
                _monsoon=season_monsoon(i), _ridge_weakening=ridge_weakening)
            uu, vv = self.surface_wind(
                *self.winds(p, _constants=wind_constants, _barrier=barrier),
                _ratio=surface_ratio)
            prelim_u.append(uu)
            prelim_v.append(vv)
            beat(i + 1)

        if saved_ocean:
            # A window keeps the saved world's sea: its currents and their
            # surface temperature, the most expensive of the annual terms
            # and the least changed by an edit on land.
            self.current_u = np.asarray(boundary.current_u, dtype=float)
            self.current_v = np.asarray(boundary.current_v, dtype=float)
            self.sst_anomaly = np.asarray(boundary.sst_anomaly, dtype=float)
            self.upwelling_cooling = None
            beat(5)
        else:
            u_ann, v_ann = stress_equivalent_wind(
                season_weights, np.stack(prelim_u), np.stack(prelim_v),
                gust=self._stress_gust())
            self.current_u, self.current_v = self.ocean_currents(u_ann, v_ann)

            t_ref = self._annual_mean_raw
            self.sst_anomaly = self.current_sst_anomaly(self.current_u, self.current_v, t_ref)
            # Upwelled water is part of the same anomaly: it cools the air above
            # it, cuts the sea's evaporation and its convection, and chills the
            # coast the wind carries it onto, exactly as a cold current does.
            self.upwelling_cooling = self.upwelling_sst_cooling(u_ann, v_ann, t_ref)
            self.sst_anomaly = self.sst_anomaly + self.upwelling_cooling
            beat(5)

        # Shift annual ocean ice cover with the solved SST anomalies, then carry
        # the SST signal onto coastal land (keeping self.sst_anomaly ocean-only).
        self._update_ocean_ice_for_currents()
        damping = self._thermal_damping()
        circulation_sst = self._circulation_sst(self.sst_anomaly)

        # Seasonal reference surface winds for onshore warm maritime advection.
        maritime_u = prelim_u if prelim_u else None
        maritime_v = prelim_v if prelim_v else None
        if maritime_u is None and saved_ocean:
            from .climate_window import boundary_planes
            bu, bv = [], []
            for si in range(len(cfg.seasons)):
                held = boundary_season(si)
                su_b = boundary_planes(held, "wind_u", self.elev.shape)
                sv_b = boundary_planes(held, "wind_v", self.elev.shape)
                if su_b is not None and sv_b is not None:
                    bu.append(su_b)
                    bv.append(sv_b)
            if len(bu) == len(cfg.seasons):
                maritime_u, maritime_v = bu, bv

        def wind_at_phase(phase_value, u_list, v_list):
            if not u_list or not v_list:
                return None, None
            n = len(u_list)
            q = (float(phase_value) * n) % n
            i0 = int(q)
            i1 = (i0 + 1) % n
            frac = q - i0
            return (u_list[i0] * (1.0 - frac) + u_list[i1] * frac,
                    v_list[i0] * (1.0 - frac) + v_list[i1] * frac)

        from .author_seasons import changed as own_seasons
        if own_seasons(cfg) and self._held_ice_offset_c is None:
            damping = self._land_ice_of_held_seasons(
                phases, circulation_sst,
                lambda ph: wind_at_phase(ph, maritime_u, maritime_v))

        # Pass 2: the real seasons.
        #
        # Rainfall may be solved at more points around the orbit than there are
        # named seasons. The ITCZ crosses the tropics twice a year, and at one
        # sample per season its migration snaps between quadrants — monsoon
        # edges and rain shadows land on a coarser grid than the terrain that
        # causes them. Extra samples are aggregated back into the same four
        # named seasons, weighted by orbital residence time, so everything
        # downstream sees the contract it always saw.
        per_season = max(1, int(cfg.climate_samples_per_year) // len(cfg.seasons))
        self.samples_per_season = per_season
        sample_count = per_season * len(cfg.seasons)
        sample_phases = np.linspace(0.0, 1.0, sample_count, endpoint=False)
        # Centre each season's group on its own phase rather than starting
        # there, so "midwinter" straddles the solstice instead of trailing it.
        sample_phases = (sample_phases - (per_season // 2) / sample_count) % 1.0
        sample_weights = np.asarray(
            orbital_time_weights(self.orbit, sample_phases), dtype=float)

        from copy import copy
        from .generation_performance import workers_for
        workers = workers_for(cfg)
        self.execution_workers = workers
        # Local to this invocation, rebuilt for every run/configuration. Only
        # seeded spatial perturbations are shared; each season retains its
        # own winds, temperature, rainfall and moisture accounting. Drawn by
        # as many workers as the seasons will be solved by.
        wander = self._storm_wander(workers)
        # Say this before the solve, not after it: the season loop is minutes
        # of silence, and a build that reports only once it is finished reads
        # as a build that has stopped.
        print(f"  climate seasons: {workers} worker"
              f"{'s' if workers != 1 else ''} at once; simulation detail "
              f"unchanged", flush=True)

        # The season loop below is the longest silence in a build: four solves
        # of minutes each, with the bar, the log and Cancel all sitting still
        # until one whole season lands. These two closures are what the workers
        # call from inside it. Progress is published per season and averaged in
        # the parent, so the fraction a run reports depends only on how far the
        # seasons are -- never on which worker happened to get there first.
        season_progress = [0.0] * len(cfg.seasons)
        # The transport reports every substep, which is thousands of times a
        # season. The fraction is kept current on every one of them; the report
        # itself is clock-throttled, like `progress.checkpoint` is, so a build
        # cannot spend its time telling a browser where it is. The workers
        # report from their own threads, so one lock keeps the average and the
        # clock consistent and hands `progress` one caller at a time.
        pace_interval = 0.1
        pace_clock = [0.0]
        pace_lock = threading.Lock()

        def publish(force):
            """Report the seasons' average; the caller holds `pace_lock`.

            The seasons span beats 5 to 9. Written as (5 + 4 * mean) / 10, a
            finished season lands on exactly the fraction `beat` would give it,
            so a serial run reports the beats it always did.
            """
            if progress is None:
                return
            now = time.monotonic()
            if not force and now - pace_clock[0] < pace_interval:
                return
            pace_clock[0] = now
            mean = sum(season_progress) / len(season_progress)
            progress((5.0 + 4.0 * mean) / 10.0)

        def season_done(index):
            """A finished season is a whole share, reported through the same
            average the workers use, so the bar never steps back to a beat the
            live fraction has already passed."""
            with pace_lock:
                if season_progress[index] >= 1.0:
                    return
                season_progress[index] = 1.0
                publish(True)

        def season_pace(index, offset):
            """One season's share of this phase, averaged over all seasons.

            A season may solve several samples around the orbit; ``offset`` is
            this one's place among them, so the season's share keeps rising
            through every sample instead of filling on the first. The average
            only ever rises, so a build's reported fraction cannot depend on
            the order the seasons finish in or on which worker got there first.
            """

            def report(fraction):
                share = max(0.0, min(1.0, (offset + float(fraction)) / per_season))
                with pace_lock:
                    if share <= season_progress[index]:
                        return
                    season_progress[index] = share
                    publish(share >= 1.0)

            # Always returned: `_guarded_pace` inside `precipitation` is what
            # decides whether anything is actually reported.
            return report

        probe_cancel = checkpoint
        # `checkpoint` reaches the run's probe through a thread-local, so the
        # season workers are handed this thread's probe; without it Cancel is
        # silently a no-op inside every season solved on a worker thread.
        run_check = active_check()

        def initial_state(si, offset):
            """The air an earlier run left this sample with, if one is given."""
            if crop is not None:
                from .climate_window import window_state
                states = boundary_season(si).get("moisture_state") or ()
                return window_state(states[offset] if offset < len(states) else None,
                                    self.elev.shape)
            states = (warm_start or {}).get(cfg.seasons[si]) or ()
            if offset >= len(states) or states[offset] is None:
                return None
            if any(np.shape(value) != self.elev.shape
                   for value in states[offset]["tracers"].values()):
                return None
            return states[offset]

        def season_evaporation(si):
            """This season's soil evaporation, if one is given."""
            seasons = (land_evaporation or {}).get("seasons") or {}
            soil = seasons.get(cfg.seasons[si])
            if soil is None or np.shape(soil["share"]) != self.elev.shape:
                return None
            # The store's flux turns into this solve's units by its own rain
            # calibration: a window's is the saved world's; a whole solve's
            # is not known until it ends, and the earlier solve's stands in.
            return dict(soil, precip_scale=(boundary.precip_scale if crop is not None
                                            else land_evaporation["precip_scale"]))

        def solve_season(si):
            # Annual terrain, currents and seeded perturbations are read-only.
            # Each worker owns its diagnostic and interpolation caches.
            worker = copy(self) if workers > 1 else self
            season = {}
            transport_execution = []
            solves = []
            states = []
            group = range(si * per_season, (si + 1) * per_season)
            weights = np.array([sample_weights[i] for i in group], dtype=float)
            weights = weights / max(weights.sum(), 1e-12)
            rainfall = None
            source_rainfall = None
            moisture_budget = None
            evaporative_sources = None
            middle = si * per_season + per_season // 2
            for offset, index in enumerate(group):
                ph = float(sample_phases[index])
                decl = worker.declination(ph)
                t = worker.base_temperature(decl, ph, _damping=damping)
                t = physical_temperature_c(t + circulation_sst)
                mu, mv = wind_at_phase(ph, maritime_u, maritime_v)
                t = worker._smooth_air_temperature(worker._warm_maritime_air(t, mu, mv))
                parts = {}
                p = worker.pressure_field(
                    t, decl, _land_pull=land_pull, _thermal_weight=thermal_weight,
                    _sea_decl=worker.declination(ph - ITCZ_SEA_LAG_YEARS),
                    _sea_level_lift=sea_level_lift, _latent=latent,
                    _monsoon=season_monsoon(si), _ridge_weakening=ridge_weakening,
                    _parts=parts)
                uu, vv = worker.winds(p, _constants=wind_constants, _barrier=barrier)
                su, sv = worker.surface_wind(uu, vv, _ratio=surface_ratio)
                uu = vv = None
                # The moisture rides its own, less turned wind.
                cu, cv = worker.winds(p, carrier=True, _constants=wind_constants,
                                      _barrier=barrier)
                window_inputs = None
                if crop is not None:
                    # Outside the window the saved world's air holds.
                    from .climate_window import boundary_planes
                    held = boundary_season(si)
                    saved_t = boundary_planes(held, "temperature", t.shape)
                    if saved_t is not None:
                        t = np.where(outside, saved_t, t)
                    saved_u = boundary_planes(held, "wind_u", t.shape)
                    saved_v = boundary_planes(held, "wind_v", t.shape)
                    if saved_u is not None and saved_v is not None:
                        su = np.where(outside, saved_u, su)
                        sv = np.where(outside, saved_v, sv)
                        cu = np.where(outside, saved_u / surface_ratio, cu)
                        cv = np.where(outside, saved_v / surface_ratio, cv)
                    window_inputs = {
                        "crop": crop,
                        "precip_scale": float(boundary.precip_scale),
                        "boundary": initial_state(si, offset)["tracers"],
                        "fill": {name: boundary_planes(held, name, t.shape)
                                 for name in ("precip_raw", "evaporation_raw",
                                              "evapotranspiration_raw")},
                    }
                    window_inputs["fill"]["precip_source_raw"] = held.get(
                        "precip_source_raw") or {}
                if region_wind is not None:
                    from .whatif_wind import lay
                    su, sv, cu, cv = lay(su, sv, cu, cv, region_wind, surface_ratio)
                # Land is 0, not NaN: `precipitation` clips this into
                # magnus_qsat, and a NaN there would propagate into the
                # evaporation term for every cell the wind touches.
                sst = np.where(self.ocean, t, 0.0)
                pr = worker.precipitation(cu, cv, t, sst,
                                          sst_anomaly=circulation_sst,
                                          _wander=wander,
                                          _terrain_gradient=terrain_gradient,
                                          _rise_ground=rise_ground,
                                          _pace=season_pace(si, offset),
                                          _cancel=probe_cancel,
                                          _initial=initial_state(si, offset),
                                          sunlight=worker.insolation(decl, ph),
                                          _window=window_inputs,
                                          _land_evaporation=season_evaporation(si),
                                          _barrier=barrier,
                                          pressure=p, decl=decl,
                                          heat_low=parts["heat_low"])
                rainfall = (pr * weights[offset] if rainfall is None
                            else rainfall + pr * weights[offset])
                diagnostic = worker._last_moisture_diagnostic
                transport_execution.append(diagnostic["transport_execution"])
                solves.append(diagnostic["solve"])
                states.append(worker._last_moisture_state)
                weighted_evaporation = {
                    key: diagnostic[key] * weights[offset]
                    for key in ("evaporation_raw", "evapotranspiration_raw")
                }
                if evaporative_sources is None:
                    evaporative_sources = weighted_evaporation
                else:
                    for key, value in weighted_evaporation.items():
                        evaporative_sources[key] += value
                weighted_sources = {
                    key: value * weights[offset]
                    for key, value in diagnostic["source_precip_raw"].items()
                }
                if source_rainfall is None:
                    source_rainfall = weighted_sources
                else:
                    for key, value in weighted_sources.items():
                        source_rainfall[key] += value
                weighted_budget = {
                    key: value * weights[offset]
                    for key, value in diagnostic["budget"].items()
                }
                if moisture_budget is None:
                    moisture_budget = weighted_budget
                else:
                    for key, value in weighted_budget.items():
                        moisture_budget[key] += value
                # The season's reported state is its central sample, so the
                # published wind and temperature fields stay a real solved
                # moment rather than an average of three different ones.
                if index == middle:
                    season = {
                        "declination_deg": float(np.rad2deg(decl)),
                        "orbital_distance_au": float(orbital_distance_au(
                            self.orbit, ph)),
                        "stellar_flux_wm2": float(stellar_flux_wm2(
                            self.orbit, ph)),
                        "temperature": t,
                        "pressure": p,
                        "wind_u": su,
                        "wind_v": sv,
                    }
                    if self.ring_shadow is not None:
                        # The ring's shadow is read again on this phase's
                        # sun by the soil's sunlight (world/soil_water.py).
                        season["orbital_phase"] = float(ph)
            if self.locked is not None:
                # The return flow aloft carries part of the storm's water
                # to the night side, where it falls as snow.
                rainfall, source_rainfall = self.locked.return_snow(
                    rainfall, source_rainfall, self._locked_storm,
                    outside if crop is not None else None)
            season["transport_execution"] = transport_execution
            season["moisture_solve"] = solves
            season["moisture_state"] = states
            season["moisture_frames"] = _season_moisture_frames(season)
            season["precip_raw"] = rainfall
            season["precip_source_raw"] = source_rainfall
            season["moisture_budget"] = moisture_budget
            season.update(evaporative_sources)
            return season, worker._last_moisture_diagnostic

        if workers > 1:
            from concurrent.futures import ThreadPoolExecutor
            from .allocator import allocation_scope
            from .generation_performance import kernel_threads, season_allocation
            from .transport_kernel import thread_scope
            # Worked out here, where this run's limits are visible: the
            # season threads see none of this thread's settings.
            season_threads = kernel_threads(workers)
            def scoped_season(si):
                with (allocation_scope(), cancel_scope(run_check),
                      season_allocation(workers, season_threads) as width, thread_scope(width)):
                    return solve_season(si)
            with ThreadPoolExecutor(max_workers=workers, thread_name_prefix='climate-season') as pool:
                for si, (season, diagnostic) in enumerate(pool.map(scoped_season, range(len(cfg.seasons)))):
                    # Restore the original named order before reductions, so
                    # weighted annual means retain exactly their arithmetic.
                    self.seasons[cfg.seasons[si]] = season
                    self._last_moisture_diagnostic = diagnostic
                    season_done(si)
        else:
            for si, name in enumerate(cfg.seasons):
                season, diagnostic = solve_season(si)
                self.seasons[name] = season
                self._last_moisture_diagnostic = diagnostic
                season_done(si)

        # Calibrate to a global mean rather than to a percentile: pinning the
        # planet's water budget is meaningful, pinning the 99th percentile just
        # ties the whole scale to whichever cell happens to be the wettest.
        raw_all = np.tensordot(
            season_weights,
            np.stack([s["precip_raw"] for s in self.seasons.values()]),
            axes=(0, 0))
        ref = float(np.average(raw_all, weights=g.cell_area_km2))
        scale = self.water_budget_mm / max(ref, 1e-12)
        if crop is not None:
            # A window's rain is in the saved world's millimetres.
            scale = float(boundary.precip_scale)
        self.precip_scale = scale
        for s in self.seasons.values():
            # A light smoothing at the end: this is a climatological mean at
            # ~26 km per cell, which really is smooth at the two-to-three-cell
            # scale. It clears the last of the grid-scale ripple without
            # touching orographic contrasts, which run over tens of cells.
            s["precip_mm"] = exchange_mix(g, s["precip_raw"] * scale,
                                            1-(1-.4)**3, (1, 1, 1))
        raw_all = exchange_mix(g, raw_all, 1-(1-.4)**3, (1, 1, 1))

        self.precip_annual = raw_all * scale
        for source, attribute in (
                ("evaporation_raw", "ocean_evaporation_mm"),
                ("evapotranspiration_raw", "land_evapotranspiration_mm")):
            setattr(self, attribute, np.tensordot(
                season_weights,
                np.stack([season[source] for season in self.seasons.values()]),
                axes=(0, 0)) * scale)
        self.evaporation_annual_mm = (
            self.ocean_evaporation_mm + self.land_evapotranspiration_mm)
        annual_sources = {}
        for key in ("ocean", "recycled", "unresolved"):
            raw_source = np.tensordot(
                season_weights,
                np.stack([s["precip_source_raw"][key]
                          for s in self.seasons.values()]),
                axes=(0, 0))
            annual_sources[key] = exchange_mix(
                g, raw_source, 1-(1-.4)**3, (1, 1, 1)) * scale
        self.precip_ocean_source_mm = annual_sources["ocean"]
        self.precip_recycled_source_mm = annual_sources["recycled"]
        self.precip_unresolved_source_mm = annual_sources["unresolved"]
        source_sum = (
            self.precip_ocean_source_mm
            + self.precip_recycled_source_mm
            + self.precip_unresolved_source_mm)
        self.moisture_unresolved_fraction = np.divide(
            self.precip_unresolved_source_mm,
            np.maximum(source_sum, 1e-12),
            out=np.zeros_like(source_sum), where=source_sum > 1e-12)

        annual_budget = {}
        for key in next(iter(self.seasons.values()))["moisture_budget"]:
            annual_budget[key] = float(sum(
                season_weights[index] * season["moisture_budget"][key]
                for index, season in enumerate(self.seasons.values())))
        area = float(np.sum(g.cell_area_km2, dtype=np.float64))
        equivalent = {
            key: value * scale / max(area, 1e-12)
            for key, value in annual_budget.items()
        }
        budget_scale = max(
            abs(annual_budget["ocean_evaporation"])
            + abs(annual_budget["recycled_evapotranspiration"])
            + abs(annual_budget["numerical_transport_adjustment"]),
            1e-12)
        physical_source = (annual_budget["ocean_evaporation"]
                           + annual_budget["recycled_evapotranspiration"])
        transport_drift = {}
        for name in ("advection", "eddy_mix", "grid_smooth"):
            signed = annual_budget[f"transport_{name}_signed"]
            gross = annual_budget[f"transport_{name}_gross_absolute"]
            transport_drift[name] = {
                "signed_mm_year_equivalent": equivalent[f"transport_{name}_signed"],
                "gross_absolute_mm_year_equivalent": equivalent[f"transport_{name}_gross_absolute"],
                "signed_to_physical_source": signed / max(physical_source, 1e-12),
                "gross_absolute_to_physical_source": gross / max(physical_source, 1e-12),
            }
        source_totals = {
            "ocean": self._area_total(self.precip_ocean_source_mm),
            "recycled": self._area_total(self.precip_recycled_source_mm),
            "unresolved": self._area_total(self.precip_unresolved_source_mm),
        }
        total_source_rain = max(sum(source_totals.values()), 1e-12)
        self.moisture_provenance = {
            "schema_version": 2,
            "method": "source tracers under conservative column-moisture transport",
            "units": {
                "saved_source_fields": "mm/year",
                "evaporative_source_fields": "mm/year equivalent using rainfall calibration",
                "budget": "global area-weighted mean mm/year equivalent",
            },
            "budget": {key: round(value, 8) for key, value in equivalent.items()},
            "closure_relative": round(
                abs(annual_budget["closure_residual"]) / budget_scale, 12),
            "closure_tolerance_relative": 1e-8,
            "closure_scope": "ledger consistency including measured numerical drift; not independent physical conservation",
            "transport_drift": transport_drift,
            "transport_scheme": "fixed-column projected face flow on reduced polar carrier grid and symmetric pair exchange",
            "transport_execution": {name: season["transport_execution"]
                                    for name, season in self.seasons.items()},
            "precip_calibration_scale": scale,
            # What the land evaporated: the soil-water year an earlier solve
            # left (``land_evaporation``), or the demand's share of the rain.
            "land_evaporation": "soil_water" if land_evaporation is not None else "demand",
            "window": None if crop is None else {
                "rows": [int(x) for x in window.rows],
                "cols": [int(x) for x in window.cols],
                "margin_cells": crop.margin_cells,
                "scope": "budget and closure cover the window only; the saved world holds elsewhere",
            },
            "solver": {
                "settle_tolerance": max(record["settle_tolerance"]
                                        for s in self.seasons.values()
                                        for record in s["moisture_solve"]),
                "counted_steps_limit": moisture_average_steps(cfg.moisture_iterations),
                "seasons": {name: season["moisture_solve"]
                            for name, season in self.seasons.items()},
            },
            "transport_drift_scope": "gross sums absolute global area-weighted change at each operation; local spatial cancellations remain possible",
            "transport_gross_absolute_to_physical_source": sum(
                item["gross_absolute_to_physical_source"] for item in transport_drift.values()),
            "source_share": {
                key: round(value / total_source_rain, 8)
                for key, value in source_totals.items()
            },
            "maximum_cell_source_closure_mm": round(float(np.max(np.abs(
                self.precip_annual - source_sum))), 8),
            "model_scope": (
                "A climatological moisture-proxy budget with diagnostic source "
                "tracers; it is not a CFD atmosphere or a prognostic water cycle."
            ),
            "evaporation_scope": (
                "Ocean moisture uptake plus land precipitation recycling before "
                "boundary-layer mixing, with the rainfall calibration applied. "
                "Land recycling is a proxy, not measured actual or potential ET."
            ),
        }

        # Temperature statistics come from twelve phases, not from the four
        # seasons used for rainfall. Averaging the four samples double-counts
        # the equinoxes and undersamples the solstices, which biases the annual
        # mean; the error is small at Earth-like tilt but grows without bound as
        # the tilt rises, and past ~54 deg it is large enough to hide the fact
        # that the poles have become the warm end of the planet. Temperature is
        # cheap to evaluate, so there is no reason to accept the bias.
        stack = []
        temp_phases = np.linspace(0.0, 1.0, 12, endpoint=False)
        solved_u = [self.seasons[name]["wind_u"] for name in cfg.seasons]
        solved_v = [self.seasons[name]["wind_v"] for name in cfg.seasons]
        for ph in temp_phases:
            t = self.base_temperature(self.declination(ph), ph, _damping=damping)
            t = physical_temperature_c(t + circulation_sst)
            mu, mv = wind_at_phase(ph, solved_u, solved_v)
            stack.append(self._smooth_air_temperature(self._warm_maritime_air(t, mu, mv)))
        temps = np.stack(stack)
        temp_weights = orbital_time_weights(self.orbit, temp_phases)
        self.temp_annual = np.tensordot(temp_weights, temps, axes=(0, 0))
        self.temp_warmest = temps.max(axis=0)
        self.temp_coldest = temps.min(axis=0)
        precs = np.stack([s["precip_mm"] for s in self.seasons.values()])
        self.precip_wettest = precs.max(axis=0)
        self.precip_driest = precs.min(axis=0)

        # Rainfall in the locally warmest and coldest seasons. Which season the
        # rain arrives in matters as much as how much falls: summer-dry is a
        # Mediterranean climate, summer-wet at the same totals is a monsoon.
        # Indexed against the four *seasons*, not the twelve phases above -- the
        # two stacks have different lengths and rainfall only exists per season.
        season_temps = np.stack([s["temperature"] for s in self.seasons.values()])
        warm_idx = season_temps.argmax(axis=0)
        cold_idx = season_temps.argmin(axis=0)
        jj, ii = np.indices(warm_idx.shape)
        self.precip_warm_season = precs[warm_idx, jj, ii]
        self.precip_cold_season = precs[cold_idx, jj, ii]

        # Köppen's dry-climate threshold turns on which *half* of the year the
        # rain arrives in, not on how uneven the seasons are. With four seasons
        # a half-year is the two warmest or the two coldest, ranked per cell by
        # that cell's own temperature — so the hemispheres sort themselves out
        # and no calendar month has to be invented.
        #
        # Each season's `precip_mm` is an annualised rate, so its contribution
        # to the year is the rate times that season's orbital residence weight.
        # Summing the raw rates instead would misweight an eccentric orbit,
        # where the seasons are not of equal length.
        weighted = precs * self.season_weights[:, None, None]
        order = np.argsort(season_temps, axis=0)          # coldest -> warmest
        self.precip_cold_half = (weighted[order[0], jj, ii]
                                 + weighted[order[1], jj, ii])
        self.precip_warm_half = (weighted[order[2], jj, ii]
                                 + weighted[order[3], jj, ii])
        year = self.precip_cold_half + self.precip_warm_half
        self.precip_warm_half_share = self.precip_warm_half / np.maximum(year, 1e-9)
        self.wind_u_annual = np.tensordot(
            season_weights,
            np.stack([s["wind_u"] for s in self.seasons.values()]),
            axes=(0, 0))
        self.wind_v_annual = np.tensordot(
            season_weights,
            np.stack([s["wind_v"] for s in self.seasons.values()]),
            axes=(0, 0))
        beat(10)
        return self

    def moisture_states(self):
        """Where each season's air was left, for ``run(warm_start=...)``.

        One entry per solved sample of each named season: the source tracers'
        moisture planes and the storm wander's next state."""
        return {name: list(season.get("moisture_state") or ())
                for name, season in self.seasons.items()}

    #: Each season's moisture accounting: read by ``run`` and by a later
    #: solve warm-started from this one (``moisture_states``), never by the
    #: world built on it (``stage_checkpoint.SEASON_READ``).
    MOISTURE_ACCOUNTING = ("moisture_state", "precip_source_raw",
                           "evaporation_raw", "evapotranspiration_raw")

    def release_moisture_accounting(self):
        """Let go of the seasons' moisture accounting once nothing will solve
        from this climate again: eight planes a season, held otherwise to the
        end of the build (256 MiB at Full)."""
        for season in self.seasons.values():
            for key in self.MOISTURE_ACCOUNTING:
                season.pop(key, None)
        self._last_moisture_diagnostic = None
        vars(self).pop("_last_moisture_state", None)


# ---------------------------------------------------------------------------
# Saving the year
# ---------------------------------------------------------------------------
#: Seasonal climate is solved and rendered but was never saved, so nothing
#: downstream could scrub through the year. Kept at half resolution in
#: float16 where it preserves the rainfall support. Seasonal rain also feeds
#: food and climate interpretations: a positive raw solver sample rounded to
#: zero can contradict annual rainfall. Such rain frames retain float32 at the
#: same half resolution; the other compact fields keep their original encoding.
#:
#: This lives beside the climate model rather than in the build script because
#: the re-simulation needs it too, and the version that lived only in
#: `generate.py` is exactly why a sculpt edit used to strip a world's seasonal
#: frames out and leave the Climate Lab scrubber with nothing to read.
SEASONAL_FRAME_FIELDS = ("temperature", "pressure", "wind_u", "wind_v",
                         "precip_raw")
SEASONAL_FRAME_DIVISOR = 2
SEASONAL_FRAME_VERSION = 2  # full-extent footprints, including odd dimensions


def seasonal_frames(climate, fields=SEASONAL_FRAME_FIELDS):
    """Per-season full-extent fields, halved and stored compactly.

    ``fields`` names the season fields to frame (all that the archive keeps
    by default); a reader that needs a few gets exactly what is saved."""
    from .grid_sampling import box_grid, compact_shape
    out = {}
    divisor = SEASONAL_FRAME_DIVISOR
    for name, season in (getattr(climate, "seasons", None) or {}).items():
        for field in fields:
            values = season.get(field)
            if values is None:
                continue
            values = np.asarray(values, dtype=np.float32)
            small = box_grid(values, compact_shape(values.shape, divisor))
            with np.errstate(over="ignore", under="ignore"):
                compact = small.astype(np.float16)
            if field == "precip_raw" and (
                    np.any((small > 0) & (compact == 0))
                    or not np.isfinite(compact).all()):
                # Raw rain has arbitrary solver units; its seasonal ratios,
                # including positive support, must survive archive precision.
                compact = small
            out[f"season_{name}_{field}"] = compact
    return out


#: The air each season was left with, saved so a later solve on part of the
#: world can start from it and hold it around its window
#: (world/climate_window.py). Half resolution in float16, as the seasonal
#: frames are: it is a starting state and a boundary, not a measurement.
MOISTURE_STATE_TRACERS = ("ocean", "recycled")


def moisture_state_frames(climate):
    """Each season's settled air by source tracer, halved and stored compactly.

    The season's central sample is kept, as for the seasonal frames. A run
    files them on each season as ``moisture_frames``, small enough for a
    rebuild's checkpoint to carry (world/stage_checkpoint.py)."""
    out = {}
    for name, season in (getattr(climate, "seasons", None) or {}).items():
        frames = season.get("moisture_frames")
        if frames is None:
            frames = _season_moisture_frames(season)
        for tracer, small in (frames or {}).items():
            out[f"season_{name}_moisture_{tracer}"] = small
    return out


def _season_moisture_frames(season):
    from .grid_sampling import box_grid, compact_shape
    states = season.get("moisture_state") or ()
    if not states or not states[len(states) // 2]["tracers"]:
        return None
    tracers = states[len(states) // 2]["tracers"]
    shape = np.shape(next(iter(tracers.values())))
    frames = {}
    for tracer in MOISTURE_STATE_TRACERS:
        values = np.asarray(tracers.get(tracer, np.zeros(shape)), dtype=np.float32)
        small = box_grid(values, compact_shape(values.shape, SEASONAL_FRAME_DIVISOR))
        with np.errstate(over="ignore", under="ignore"):
            frames[tracer] = small.astype(np.float16)
    return frames


def moisture_states_from_frames(fields, shape, seasons, phases=None,
                                samples_per_season=1):
    """``ClimateBoundary`` moisture states rebuilt from saved frames.

    ``fields`` maps saved names (``season_<name>_moisture_<tracer>``) to
    arrays; ``phases`` maps season names to the storm wander's next state
    (``moisture_provenance.json`` -> solver -> seasons -> end_phase), 0 when
    unknown. Each season's saved sample stands for all of its samples."""
    from .grid_sampling import linear_grid
    states = {}
    for name in seasons:
        tracers = {}
        for tracer in MOISTURE_STATE_TRACERS:
            key = f"season_{name}_moisture_{tracer}"
            if key in fields:
                tracers[tracer] = np.maximum(linear_grid(
                    np.asarray(fields[key], dtype=np.float64), tuple(shape)), 0.0)
        if tracers:
            state = {"tracers": tracers, "phase": int((phases or {}).get(name, 0))}
            states[name] = [state] * max(1, int(samples_per_season))
    return states
