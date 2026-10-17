"""Small analytical terrains used to validate scientific relationships."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

import numpy as np

from .tectonics import COLLIDE, RIDGE


REFERENCE_WORLD_SCHEMA_VERSION = 1


@dataclass(frozen=True)
class ReferenceWorld:
    id: str
    description: str
    fields: dict[str, np.ndarray]
    exact: tuple[str, ...]
    qualitative: tuple[str, ...]
    tolerances: dict[str, float]


def _coordinates(width: int, height: int) -> tuple[np.ndarray, np.ndarray]:
    x = np.linspace(-1.0, 1.0, width)
    y = np.linspace(-1.0, 1.0, height)
    return np.meshgrid(x, y)


def _world(identifier: str, description: str, fields: dict[str, np.ndarray],
           *, exact: tuple[str, ...], qualitative: tuple[str, ...] = (),
           tolerances: dict[str, float] | None = None) -> ReferenceWorld:
    shape = next(iter(fields.values())).shape
    if not all(np.asarray(value).shape == shape for value in fields.values()):
        raise ValueError(f"Reference world {identifier} fields do not share a shape")
    return ReferenceWorld(
        identifier, description, fields, exact, qualitative, tolerances or {})


def tilted_plane(width: int = 65, height: int = 33) -> ReferenceWorld:
    x, y = _coordinates(width, height)
    elevation = 1200.0 * x + 300.0 * y
    return _world(
        "tilted-plane", "A planar surface with an exact eastward/northward grade.",
        {"elevation": elevation, "land": np.ones(elevation.shape, dtype=bool)},
        exact=("constant positive east gradient", "constant positive north gradient"),
        tolerances={"gradient_m": 1e-9})


def cone(width: int = 65, height: int = 33) -> ReferenceWorld:
    x, y = _coordinates(width, height)
    radius = np.hypot(x, y)
    elevation = 2600.0 - 2200.0 * radius
    return _world(
        "cone", "A radially symmetric mountain with one exact summit.",
        {"elevation": elevation, "land": elevation > 0},
        exact=("centre is global maximum", "elevation decreases with radius"),
        qualitative=("radial drainage diverges from the summit",),
        tolerances={"radial_symmetry_m": 1e-8})


def two_sided_ridge(width: int = 65, height: int = 33) -> ReferenceWorld:
    x, _y = _coordinates(width, height)
    elevation = 2400.0 * np.exp(-((x / 0.16) ** 2)) - 200.0
    return _world(
        "two-sided-ridge", "A north-south ridge dividing two drainage sides.",
        {"elevation": elevation, "land": elevation > 0},
        exact=("centre column is the crest", "elevation falls on both sides"),
        qualitative=("receivers split east and west away from the crest",),
        tolerances={"crest_column": 1.0})


def closed_bowl(width: int = 65, height: int = 33) -> ReferenceWorld:
    x, y = _coordinates(width, height)
    elevation = -900.0 + 1800.0 * (x * x + y * y)
    return _world(
        "closed-bowl", "A symmetric depression with no lower edge outlet.",
        {"elevation": elevation, "land": np.ones(elevation.shape, dtype=bool)},
        exact=("centre is global minimum", "boundary is higher than centre"),
        qualitative=("flow converges to one closed basin",),
        tolerances={"centre_offset_cells": 1.0})


def saddle_pass(width: int = 65, height: int = 33) -> ReferenceWorld:
    x, y = _coordinates(width, height)
    elevation = 1500.0 + 1200.0 * (x * x - y * y)
    return _world(
        "saddle-pass", "A mathematical saddle representing a mountain pass.",
        {"elevation": elevation, "land": np.ones(elevation.shape, dtype=bool)},
        exact=("centre curves upward east-west", "centre curves downward north-south"),
        qualitative=("least-cost crossing selects the central pass",),
        tolerances={"centre_offset_cells": 1.0})


def connected_storage_basins(width: int = 16, height: int = 8) -> ReferenceWorld:
    """Two four-cell basins, a four-cell saddle and an ocean outside the rim.

    Use one square metre per cell for the stated analytical volumes. Padding
    changes neither the local geometry nor the expected join/split events.
    """
    if width < 16 or height < 8:
        raise ValueError('Connected storage reference needs at least a 16 by 8 grid')
    x = (width-16)//2; y = (height-8)//2
    elevation = np.full((height, width), -10.)
    land = np.zeros(elevation.shape, bool)
    land[y+1:y+7,x+3:x+13] = True
    elevation[land] = 9.
    elevation[y+3:y+5,x+5:x+7] = 1.
    elevation[y+3:y+5,x+9:x+11] = 2.
    elevation[y+3:y+5,x+7:x+9] = 5.
    runoff = np.zeros(elevation.shape); runoff[y+2,x+5] = 40.
    return _world('connected-storage-basins',
        'Two asymmetric basins joining at a five metre saddle inside a nine metre rim.',
        {'elevation': elevation, 'land': land, 'join_runoff_m3': runoff},
        exact=('left capacity is 16 m3 and right capacity is 12 m3 at unit cell area',
               '40 m3 supplied uniformly joins at fraction 0.7 and ends at level 6 m',
               'left-only loss of 6 m per cell splits level 6 water at fraction 0.5'),
        tolerances={'depth_m': 1e-10, 'volume_m3': 1e-8, 'event_fraction': 1e-12})


def island_chain(width: int = 65, height: int = 33) -> ReferenceWorld:
    x, y = _coordinates(width, height)
    elevation = np.full(x.shape, -1000.0)
    centres = ((-0.72, -0.28), (-0.38, -0.12), (0.0, 0.02),
               (0.38, 0.16), (0.72, 0.30))
    for cx, cy in centres:
        elevation = np.maximum(
            elevation, 900.0 - 30000.0 * ((x - cx) ** 2 + (y - cy) ** 2))
    return _world(
        "island-chain", "Five separated Gaussian volcanic islands.",
        {"elevation": elevation, "land": elevation > 0},
        exact=("five prescribed island centres", "open water separates islands"),
        qualitative=("island-aware connectivity does not invent land bridges",),
        tolerances={"component_count": 0.0})


def rain_shadow_transect(width: int = 65, height: int = 33) -> ReferenceWorld:
    x, _y = _coordinates(width, height)
    ridge = 3000.0 * np.exp(-((x / 0.12) ** 2))
    moisture_source = np.clip((-x + 1.0) / 2.0, 0.0, 1.0)
    return _world(
        "rain-shadow-transect", "A western moisture source crossing one ridge.",
        {"elevation": ridge, "land": np.ones(ridge.shape, dtype=bool),
         "moisture_source": moisture_source},
        exact=("ridge lies at transect centre", "source is greatest at west edge"),
        qualitative=("windward precipitation exceeds leeward precipitation",),
        tolerances={"transect_band_cells": 2.0})


def zonal_ocean_continent_strips(width: int = 65,
                                 height: int = 33) -> ReferenceWorld:
    x, _y = _coordinates(width, height)
    land = ((x > -0.55) & (x < -0.08)) | ((x > 0.25) & (x < 0.72))
    elevation = np.where(land, 400.0, -2500.0)
    return _world(
        "zonal-strips", "Alternating ocean and continent strips for moisture transport.",
        {"elevation": elevation, "land": land},
        exact=("two land strips", "three ocean source regions"),
        qualitative=("moisture provenance resets across each ocean strip",),
        tolerances={"boundary_cells": 1.0})


def signed_plate_boundaries(width: int = 65,
                            height: int = 33) -> ReferenceWorld:
    x, _y = _coordinates(width, height)
    boundary = np.zeros(x.shape, dtype=np.int8)
    boundary[:, width // 3] = COLLIDE
    boundary[:, 2 * width // 3] = RIDGE
    elevation_response = np.zeros(x.shape, dtype=float)
    elevation_response[:, width // 3] = 1200.0
    elevation_response[:, 2 * width // 3] = 450.0
    return _world(
        "signed-plate-boundaries",
        "Known collision and spreading boundaries with positive relief signs.",
        {"boundary_type": boundary, "elevation_response": elevation_response,
         "land": np.ones(x.shape, dtype=bool)},
        exact=("collision uplift is positive", "ridge swell is positive"),
        qualitative=("collision response exceeds spreading-ridge response",),
        tolerances={"minimum_signal_m": 1.0})


def wind_driven_basin(width: int = 144, height: int = 72) -> ReferenceWorld:
    lat = np.broadcast_to((90.0 - (np.arange(height) + .5) * 180.0 / height)[:, None],
                          (height, width))
    lon = np.broadcast_to((-180.0 + (np.arange(width) + .5) * 360.0 / width)[None, :],
                          (height, width))
    land = ~((np.abs(lon) < 70) & (lat > 10) & (lat < 50))
    wind = 8 * np.sin((lat - 30) * np.pi / 40)
    return _world(
        "wind-driven-basin", "Northern subtropical basin with zonal wind shear.",
        {"land": land, "elevation": np.where(land, 500., -3000.),
         "wind_u": wind, "wind_v": np.zeros_like(wind),
         "reference_sst": 28 - np.abs(lat) * .4},
        exact=("wind has no meridional component", "land encloses the basin"),
        qualitative=("clockwise gyre: a slow equatorward interior and a narrow, fast "
                     "poleward western boundary current",
                     "advection warms the western boundary and cools the interior"),
        tolerances={"minimum_western_current": .5, "minimum_western_anomaly_c": .5})


def polar_lowland_and_plateau(width: int = 144,
                              height: int = 72) -> ReferenceWorld:
    """Arctic lowland in the north, a high plateau at the same southern
    latitudes: the same sunlight, so only height separates tundra from ice."""
    lat = np.broadcast_to((90.0 - (np.arange(height) + .5) * 180.0 / height)[:, None],
                          (height, width))
    band = (np.abs(lat) > 62.0) & (np.abs(lat) < 78.0)
    lowland = band & (lat > 0)
    plateau = band & (lat < 0)
    elevation = np.where(lowland, 100.0, np.where(plateau, 3000.0, -3000.0))
    return _world(
        "polar-lowland", "A 62-78° N lowland and a 3,000 m plateau at 62-78° S.",
        {"elevation": elevation, "land": lowland | plateau,
         "lowland": lowland, "plateau": plateau},
        exact=("lowland and plateau span the same latitudes",
               "only the plateau stands above 1,000 m"),
        qualitative=("the lowland's warmest season is above freezing and it "
                     "keeps no land ice (tundra, as in the Arctic lowlands)",
                     "the plateau is glaciated (as Greenland's interior is)"),
        tolerances={"lowland_warmest_minimum_c": 3.0,
                    "lowland_ice_maximum": 0.1,
                    "plateau_ice_minimum": 0.5})


def ground_atmosphere_columns(width: int = 65, height: int = 33) -> ReferenceWorld:
    """Equal dry ground under pressure columns from thin to dense, sea level
    to high plateau. This isolates the ground atmosphere, not global climate."""
    pressure = np.broadcast_to(np.geomspace(.05, 20., width)[None, :], (height, width)).copy()
    elevation = np.broadcast_to(np.linspace(0., 25000., height)[:, None], (height, width)).copy()
    return _world('ground-atmosphere-columns',
        'Constant-temperature dry columns varying only pressure and elevation.',
        {'elevation': elevation, 'land': np.ones((height, width), bool),
         'surface_pressure_bar': pressure, 'air_mean_c': np.full((height, width), 25.),
         'dryness': np.ones((height, width))},
        exact=('local pressure decreases with height at fixed reference pressure',
               'shortwave transmission and sky emissivity remain in [0,1]',
               'heat transfer is proportional to local pressure at fixed temperature'),
        qualitative=('thin columns permit greater ground day/night swings',),
        tolerances={'fraction_error': 1e-12})


def fractional_coast(width: int = 65, height: int = 33) -> ReferenceWorld:
    """Sub-metre terrain with a straight, analytically located coastline."""
    land = np.broadcast_to(np.arange(width)[None, :] >= width // 2, (height, width)).copy()
    return _world(
        'fractional-coast', 'Quarter-metre land beside three-quarter-metre sea.',
        {'land': land, 'elevation': np.where(land, .25, -.75)},
        exact=('zero-elevation shore is quarter of a cell west of first land centre',
               'shore bearing from land is west',
               'shore agrees with the saved Render Studio zero contour'),
        tolerances={'distance_error_m': .15, 'bearing_error_deg': .1})


def seasonal_snow(width: int = 65, height: int = 33) -> ReferenceWorld:
    """A large thaw, a carry-over surplus, and permanently cold accumulation."""
    column = np.broadcast_to(np.arange(width)[None, :] % 3, (height, width))
    return _world(
        'seasonal-snow', 'Three snow climates isolating conservation and starting storage.',
        {'winter_snowfall_mm': np.choose(column, [30000., 0., 50000.]),
         'spring_snowfall_mm': np.choose(column, [0., 6000., 0.]),
         'winter_melt_capacity_mm': np.choose(column, [0., 5000., 0.]),
         'spring_melt_capacity_mm': np.choose(column, [40000., 0., 0.])},
        exact=('large winter melts all 30000mm without a storage cap',
               'carry-over snow starts at 5000mm and retains 1000mm annual surplus',
               'cold snow retains 50000mm annual surplus without fictional runoff'),
        tolerances={'water_budget_error_mm': 1e-8, 'water_budget_relative': 1e-12})


def seasonal_snow_reflection(width: int = 65, height: int = 33) -> ReferenceWorld:
    column = np.broadcast_to(np.arange(width)[None, :] % 3, (height, width))
    return _world('seasonal-snow-reflection', 'Exact seasonal snow reflection integrals with growth, thaw and constant cover.',
        {'initial_snow_mm': np.choose(column, [0., 200., 105.]),
         'potential_change_mm': np.choose(column, [380., -380., 0.]),
         'expected_reflection_fraction': np.choose(column, [275./380., 95./380., .5])},
        exact=('uniform snow growth integrates to 275/380',
               'thaw into bare ground integrates to 95/380', 'constant 105mm snow gives half reflection'),
        tolerances={'reflection_absolute': 1e-12})


def freshwater_phase_columns(width: int = 65, height: int = 33) -> ReferenceWorld:
    """Heat ice before melting, cool liquid before freezing, retain mixed mass."""
    column = np.broadcast_to(np.arange(width)[None, :] % 3, (height, width))
    latent = 333500.
    return _world('freshwater-phase-columns', 'Closed freshwater columns with explicit sensible and latent heat.',
        {'mass_kg_m2': np.choose(column, [1., 1., .3]),
         'initial_enthalpy_j_m2': np.choose(column, [-21000., latent+41800., .1*latent]),
         'heat_j_m2': np.choose(column, [21000.+.5*latent, -41800.-.25*latent, 0.]),
         'expected_liquid_kg_m2': np.choose(column, [.5, .75, .1]),
         'expected_solid_kg_m2': np.choose(column, [.5, .25, .2])},
        exact=('ice at -10C warms to melting before half melts',
               'liquid at 10C cools before one quarter freezes',
               'zero heat preserves mixed-phase mass at melting'),
        tolerances={'mass_relative': 1e-12, 'energy_relative': 1e-12})


def freshwater_surface_columns(width: int = 65, height: int = 33) -> ReferenceWorld:
    """Evaporative freezing, cold-content warming, and a sustained warm surface."""
    column = np.broadcast_to(np.arange(width)[None, :] % 3, (height, width))
    latent = 333500.; vapor = 2500000.
    return _world('freshwater-surface-columns', 'Concurrent heat and vapor loss at exact freshwater phase boundaries.',
        {'mass_kg_m2': np.ones((height, width)),
         'initial_enthalpy_j_m2': np.choose(column, [latent, -21000., latent+41800.]),
         'non_evaporative_heat_j_m2': np.choose(column, [0., 21000.+.5*(latent+vapor), .25*vapor]),
         'evaporation_demand_kg_m2': np.choose(column, [1., 1., .25]),
         'expected_evaporated_kg_m2': np.choose(column, [latent/(latent+vapor), .5, .25]),
         'expected_temperature_c': np.choose(column, [0., 0., 10.])},
        exact=('unheated liquid partly evaporates and leaves frozen water',
               'cold ice warms before melt-mediated vapor loss',
               'supplied vapor heat sustains a warm evaporating column'),
        tolerances={'mass_relative': 1e-12, 'energy_relative': 1e-11})


def freshwater_flow_columns(width: int = 65, height: int = 33) -> ReferenceWorld:
    """Exact continuous warm through-flow, thawing and shared liquid limits."""
    column = np.broadcast_to(np.arange(width)[None, :] % 3, (height, width))
    latent = 333500.; vapor = 2500000.
    return _world('freshwater-flow-columns', 'Concurrent incoming water and heat-carrying liquid/vapor sinks.',
        {'mass_kg_m2': np.ones((height, width)),
         'initial_enthalpy_j_m2': np.choose(column, [latent+41800., -21000., 0.]),
         'liquid_input_kg_m2': np.choose(column, [1., 1., 0.]),
         'liquid_temperature_c': np.choose(column, [30., 0., 0.]),
         'non_evaporative_heat_j_m2': np.choose(column, [0., 0., .25*(3.*latent+vapor)]),
         'evaporation_demand_kg_m2': np.choose(column, [0., 0., 1.]),
         'liquid_withdrawal_demand_kg_m2': np.choose(column, [1., .5, 2.]),
         'expected_withdrawn_kg_m2': np.choose(column, [1., .5*(1.-21000./latent), .5]),
         'expected_evaporated_kg_m2': np.choose(column, [0., 0., .25]),
         'expected_temperature_c': np.choose(column, [30.-20.*np.exp(-1.), 0., 0.])},
        exact=('warm through-flow follows an exponential mixing temperature',
               'cold ice blocks liquid withdrawal until incoming rain pays cold content',
               'energy-limited evaporation and withdrawal share their affordable fraction'),
        tolerances={'mass_relative': 1e-11, 'energy_relative': 1e-11})


def freshwater_vapor_inflow_columns(width: int = 65, height: int = 33) -> ReferenceWorld:
    """Closed warm/cold/dry columns with explicit received vapor enthalpy."""
    c = np.broadcast_to(np.arange(width)[None, :] % 3, (height, width))
    fusion = 333500.; vaporization = 2500000.
    incoming_h = fusion + vaporization
    fields = {
        'mass_kg_m2': np.choose(c, [100., 10., 0.]),
        'initial_enthalpy_j_m2': np.choose(c, [100. * fusion, -420000., 0.]),
        'vapor_input_kg_m2': np.full((height, width), .1),
        'vapor_specific_enthalpy_j_kg': np.full((height, width), incoming_h),
        'non_evaporative_heat_j_m2': np.choose(c, [0., 0., -.1 * vaporization]),
        'expected_mass_kg_m2': np.choose(c, [100.1, 10.1, .1]),
        'expected_enthalpy_j_m2': np.choose(c, [100. * fusion + .1 * incoming_h,
            -420000. + .1 * incoming_h, .1 * fusion]),
        'expected_temperature_c': np.choose(c, [.1 * vaporization / (100.1 * 4180.),
            (-420000. + .1 * incoming_h) / (10.1 * 2100.), 0.]),
    }
    return _world('freshwater-vapor-inflow-columns',
        'Received vapor mass and full enthalpy in an explicit constant-Lv reference.', fields,
        exact=('warm liquid gains vapor mass and latent heat exactly once',
               'cold ice gains vapor mass and warms without premature melting',
               'dry liquid forms only with explicit removal of condensation heat'),
        tolerances={'mass_relative': 1e-12, 'energy_relative': 1e-12})


def freshwater_sublimation_columns(width: int = 65, height: int = 33) -> ReferenceWorld:
    """Explicit constant-cp vapor, maintained cold/mixed/warm water stores."""
    c = np.broadcast_to(np.arange(width)[None, :] % 3, (height, width))
    l = 333500.; lv = 2500000.; cl = 4180.; cs = 2100.; cv = 1860.; hv = l + lv
    fields = {
        'mass_kg_m2': np.choose(c, [10., 1., 10.]),
        'initial_enthalpy_j_m2': np.choose(c, [-10. * cs * 20., .4 * l, 10. * (l + cl * 10.)]),
        'non_evaporative_heat_j_m2': np.choose(c, [.1 * (hv + (cv - cs) * -20.),
            .006 * l + .01 * lv + .03 * hv, .1 * (lv + (cv - cl) * 10.)]),
        'evaporation_demand_kg_m2': np.choose(c, [0., .01, .1]),
        'liquid_withdrawal_demand_kg_m2': np.choose(c, [0., .02, 0.]),
        'sublimation_demand_kg_m2': np.choose(c, [.1, .03, .1]),
        'expected_mass_kg_m2': np.choose(c, [9.9, .94, 9.9]),
        'expected_temperature_c': np.choose(c, [-20., 0., 10.]),
        'expected_sublimated_kg_m2': np.choose(c, [.1, .03, 0.]),
        'expected_evaporated_kg_m2': np.choose(c, [0., .01, .1]),
        'vapor_heat_capacity_j_kg_k': np.full((height, width), cv),
    }
    return _world('freshwater-sublimation-columns', 'Direct ice and liquid vapor losses with explicit shared vapor enthalpy.',
        fields, exact=('heat-balanced ice loses vapor without melting',
                       'mixed stores supply separately counted solid/liquid sinks',
                       'warm water pays temperature-dependent vaporization but cannot sublime'),
        tolerances={'mass_relative': 1e-12, 'energy_relative': 1e-12})


def surface_energy_columns(width: int = 65, height: int = 33) -> ReferenceWorld:
    """Radiative balance and independently signed bulk interface transfer."""
    column=np.broadcast_to(np.arange(width)[None,:]%3,(height,width))
    shape=(height,width);temperature=np.full(shape,273.15)
    # Independent SI constants and expected algebra; avoid calling the kernel.
    sigma=5.670374419e-8
    fields={'surface_temperature_k':temperature,'air_interface_temperature_k':np.choose(column,[273.15,283.15,263.15]),
        'down_shortwave_w_m2':np.zeros(shape),'down_longwave_w_m2':sigma*temperature**4,
        'shortwave_albedo':np.zeros(shape),'longwave_emissivity':np.ones(shape),
        'air_density_kg_m3':np.ones(shape),'air_heat_capacity_j_kg_k':np.full(shape,1000.),
        'wind_speed_m_s':np.full(shape,5.),'heat_exchange_coefficient':np.full(shape,.001),
        'vapor_exchange_coefficient':np.full(shape,.001),'air_specific_humidity_kg_kg':np.full(shape,.01),
        'surface_specific_humidity_kg_kg':np.choose(column,[.01,.02,0.]),'vapor_phase_change_heat_j_kg':np.full(shape,2500000.),
        'expected_non_vapor_heat_w_m2':np.choose(column,[0.,50.,-50.]),
        'expected_potential_vapor_kg_m2_s':np.choose(column,[0.,.00005,-.00005])}
    return _world('surface-energy-columns','Explicit radiative and bulk heat/vapor interface components.',fields,
        exact=('Kelvin blackbody radiation balance','warm air warms the surface with outward vapor',
               'cold air cools the surface while inward vapor releases latent heat'),
        tolerances={'heat_absolute_w_m2':1e-10,'vapor_absolute_kg_m2_s':1e-15})


def moist_air_columns(width: int = 65, height: int = 33) -> ReferenceWorld:
    """Dry, dilute, equal mass and pure-vapor ideal mixtures at explicit pressure."""
    c=np.broadcast_to(np.arange(width)[None,:]%4,(height,width));shape=c.shape
    # Dry/vapor gas constants are deliberately equal here: density=p/(R*T)
    # and exact specific humidity=e/p, independent of the implementation.
    fields={'temperature_k':np.full(shape,300.),'absolute_pressure_pa':np.full(shape,90000.),
        'vapor_pressure_pa':np.choose(c,[0.,900.,45000.,90000.]),
        'dry_gas_constant_j_kg_k':np.full(shape,300.),'vapor_gas_constant_j_kg_k':np.full(shape,300.),
        'expected_density_kg_m3':np.ones(shape),'expected_specific_humidity_kg_kg':np.choose(c,[0.,.01,.5,1.])}
    return _world('moist-air-columns','Explicit ideal-mixture pressure/mass/humidity accounting.',fields,
        exact=('dry and pure-vapor limits','partial pressures sum to absolute local pressure',
               'equal gas constants give density1 and specific humidity=e/p'),tolerances={'relative':1e-12})


def water_saturation_columns(width: int = 65, height: int = 33) -> ReferenceWorld:
    """Murphy–Koop appendixC tableC1, preserving published rounding precision."""
    c=np.broadcast_to(np.arange(width)[None,:]%13,(height,width))
    temperatures=[150.,150.,180.,180.,210.,210.,240.,240.,273.15,273.15,273.16,273.16,300.]
    liquid=[False,True,False,True,False,True,False,True,False,True,False,True,True]
    pressure=[6.106e-6,1.562e-5,.0053975,.011239,.70202,1.2335,27.272,37.667,611.154,611.213,611.657,611.657,3536.8]
    rounding=[5e-10,5e-9,5e-8,5e-7,5e-6,5e-5,5e-4,5e-4,5e-4,5e-4,5e-4,5e-4,.05]
    fields={'temperature_k':np.choose(c,temperatures),'liquid_surface':np.choose(c,liquid),
        'published_pressure_pa':np.choose(c,pressure),'published_rounding_pa':np.choose(c,rounding)}
    return _world('water-saturation-columns','Published pure-water/hexagonal-ice saturation fit anchors.',fields,
        exact=('all13tableC1phase/temperature anchors within printed rounding',),
        qualitative=('supercooled water saturation exceeds hexagonal ice',),tolerances={'published_rounding':1.})


def seasonal_groundwater(width: int = 65, height: int = 33) -> ReferenceWorld:
    """Identical recharge with slow-to-fast recession, isolating initialization."""
    k = np.broadcast_to(np.geomspace(.01, 20., width)[None, :], (height, width)).copy()
    return _world(
        'seasonal-groundwater', 'Annual recharge into repeating shallow linear reservoirs.',
        {'land': np.ones((height, width), bool),
         'recharge_mm': np.full((height, width), 100.),
         'recession_per_year': k},
        exact=('annual baseflow equals annual recharge',
               'end-of-year storage is recharge/(exp(recession)-1)',
               'starting and ending cyclic storage agree'),
        qualitative=('slow drainage stores more water without losing annual recharge',),
        tolerances={'budget_relative_error': 2e-13, 'storage_absolute_error_mm': 1e-10})


def separated_harbour_basins(width: int = 65, height: int = 33) -> ReferenceWorld:
    """Two distinct latitude waterways with closer ports on the wrong shore."""
    if width < 24 or height < 10:
        raise ValueError('Separated harbour basins require at least 24x10 cells')
    land = np.ones((height, width), dtype=bool)
    row = height // 4
    land[row] = False; land[row + 3] = False
    roles = np.zeros(land.shape, dtype=np.int16)
    first, last = width // 8, 3 * width // 8
    places = [(row+1,first), (row+2,first-1), (row+2,first+1),
              (row+1,last), (row+2,last-1), (row+2,last+1)]
    for identity, cell in enumerate(places, 1):
        roles[cell] = identity
    return _world('separated-harbour-basins',
        'Ports 1 and 4 share a waterway; their nearer neighbours use separate water.',
        {'land': land, 'elevation': np.where(land,100.,-1000.), 'port_role': roles},
        exact=('two disconnected marine components',
               'one-cell coast access gives ports 1 and 4 the same marine basin',
               'nearer ports on the other basin cannot consume sparse lane slots'),
        qualitative=('land and lakes remain barriers to generated shipping',),
        tolerances={'cell_adjacency': 0.})


def grassland_transect(width: int = 64, height: int = 32) -> ReferenceWorld:
    """Open dry, mixed, wetter, upland and seasonally flooded hosts at 45°.

    A classification reference, not a solved Earth vegetation observation.
    Rain and temperatures intentionally isolate the decision thresholds.
    """
    if width < 8 or height < 2:
        raise ValueError('Grassland transect needs at least 8 by 2 cells')
    band = np.minimum(np.arange(width) * 8 // width, 7)
    field = lambda values: np.broadcast_to(np.asarray(values)[band], (height, width)).copy()
    return _world('grassland-transect',
        'Eight controlled climate/terrain bands: short, mixed and tall prairie, cold steppe, savanna, seasonal floodplain, montane grass and forest.',
        {'elevation': field([200., 200., 200., 200., 200., 200., 2200., 200.]),
         'land': np.ones((height, width), bool),
         'latitude_deg': np.full((height, width), 45.),
         'temp_annual': field([15., 15., 20., 3., 25., 25., 10., 12.]),
         'temp_warmest': field([28., 28., 30., 16., 30., 30., 18., 24.]),
         'temp_coldest': field([2., 2., 5., -15., 20., 20., -3., 2.]),
         'precip_annual': field([300., 400., 550., 120., 1000., 1000., 600., 1000.]),
         'precip_driest': field([60., 60., 80., 20., 20., 20., 90., 250.]),
         'precip_wettest': field([600., 600., 650., 200., 1800., 1800., 700., 1000.]),
         'warm_half_share': field([.75, .75, .75, .5, .75, .75, .5, .5]),
         'max_slope': np.full((height, width), .0001),
         'river': field([False, False, False, False, False, True, False, False]),
         'expected_biome_id': field([28, 14, 27, 10, 18, 29, 30, 12]).astype(np.int16)},
        exact=('all eight bands use their documented biome ids',
               'terrain and climate fields are never mutated',
               'existing ids 0 through 26 retain their meaning'),
        qualitative=('warm-half rain distinguishes the wetter prairie host',
                     'seasonal flood potential never claims observed flood duration'),
        tolerances={'biome_id': 0.})


def reviewed_numeric_coast(width: int = 64, height: int = 32) -> ReferenceWorld:
    """Shallow supplied land beside deep water, with one-cell shoreline detail."""
    if width < 24 or height < 16:
        raise ValueError('Reviewed numeric coast needs at least 24 by 16 cells')
    x, y = _coordinates(width, height)
    land = ((x / .65) ** 2 + (y / .70) ** 2) < 1
    land[height // 2, width // 2] = False  # supplied inland lake
    land[height // 4, width // 8] = True  # isolated supplied island
    land[height // 2, :width // 4] = True  # one-cell peninsula near the seam
    elevation = np.where(land, .125 + (x + 1) * .25 + (y + 1) * .125,
                         -6000.).astype(np.float32)
    return _world('reviewed-numeric-coast',
        'Sub-metre land beside deep water, a tiny inland lake, island and narrow peninsula.',
        {'elevation': elevation, 'land': land},
        exact=('reviewed land/water categories survive categorical resizing',
               'consistent sub-metre heights are preserved',
               'only heights disagreeing with the reviewed mask are reconciled'),
        qualitative=('features smaller than a target cell may disappear when downsampled',),
        tolerances={'mask_disagreement_cells': 0.})


def authored_plate_partition(width: int = 96, height: int = 48) -> ReferenceWorld:
    """A closed interior plate crossing a supplied continental coastline."""
    if width < 24 or height < 16:
        raise ValueError('Authored plate partition needs at least 24 by 16 cells')
    x, y = _coordinates(width, height)
    land = (x / .68) ** 2 + (y / .76) ** 2 < 1
    plate_id = ((np.abs(x) < .45) & (np.abs(y) < .5)).astype(np.int16)
    return _world('authored-plate-partition',
        'Two connected plate regions with a closed boundary crossing one authored continent.',
        {'land': land, 'elevation': np.where(land, 200., -500.), 'plate_id': plate_id},
        exact=('supplied plate ids survive registered categorical sampling',
               'confirmed coastline remains independent of generated plate motion',
               'each cell velocity belongs to its supplied plate Euler rotation'),
        qualitative=('the same geometry admits different simulated motions for different seeds',),
        tolerances={'plate_id_mismatch_cells': 0., 'velocity': 1e-12})


BUILDERS: dict[str, Callable[[int, int], ReferenceWorld]] = {
    "authored-plate-partition": authored_plate_partition,
    "reviewed-numeric-coast": reviewed_numeric_coast,
    "grassland-transect": grassland_transect,
    "tilted-plane": tilted_plane,
    "cone": cone,
    "two-sided-ridge": two_sided_ridge,
    "closed-bowl": closed_bowl,
    "saddle-pass": saddle_pass,
    "connected-storage-basins": connected_storage_basins,
    "island-chain": island_chain,
    "separated-harbour-basins": separated_harbour_basins,
    "rain-shadow-transect": rain_shadow_transect,
    "zonal-strips": zonal_ocean_continent_strips,
    "signed-plate-boundaries": signed_plate_boundaries,
    "wind-driven-basin": wind_driven_basin,
    "polar-lowland": polar_lowland_and_plateau,
    "ground-atmosphere-columns": ground_atmosphere_columns,
    "seasonal-groundwater": seasonal_groundwater,
    "fractional-coast": fractional_coast,
    "seasonal-snow": seasonal_snow,
    'seasonal-snow-reflection': seasonal_snow_reflection,
    'freshwater-phase-columns': freshwater_phase_columns,
    'freshwater-surface-columns': freshwater_surface_columns,
    'freshwater-flow-columns': freshwater_flow_columns,
    'freshwater-vapor-inflow-columns': freshwater_vapor_inflow_columns,
    'freshwater-sublimation-columns': freshwater_sublimation_columns,
    'surface-energy-columns': surface_energy_columns,
    'moist-air-columns': moist_air_columns,
    'water-saturation-columns': water_saturation_columns,
}


def catalog(width: int = 65, height: int = 33) -> dict[str, Any]:
    worlds = [builder(width, height) for builder in BUILDERS.values()]
    return {
        "schema_version": REFERENCE_WORLD_SCHEMA_VERSION,
        "worlds": [
            {"id": world.id, "description": world.description,
             "fields": sorted(world.fields), "exact": list(world.exact),
             "qualitative": list(world.qualitative),
             "tolerances": world.tolerances}
            for world in worlds
        ],
    }
