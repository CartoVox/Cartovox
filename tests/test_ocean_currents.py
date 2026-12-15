"""Wind response and heat transport must survive production solver counts."""

from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from world.climate import Climate, stress_equivalent_wind
from world.config import CONFIG
from world.sphere import Grid
from world.reference_worlds import wind_driven_basin


def make_climate(width=144, height=72, *, terrain="basin", **overrides):
    grid = Grid(width, height, CONFIG.radius_km)
    lat, lon = grid.lat2d_deg, grid.lon2d_deg
    if terrain == "basin":
        land = wind_driven_basin(width, height).fields["land"]
    elif terrain == "channel":
        land = ~((lat < -45) & (lat > -65))
    else:
        land = np.full((height, width), terrain == "land", dtype=bool)
    cfg = replace(CONFIG, width=width, height=height, **overrides)
    return Climate(grid, cfg, np.where(land, 500., -3000.), land)


@pytest.mark.parametrize("shape", [(64, 32), (65, 33), (144, 72)])
def test_production_sweeps_do_not_amplify_coastline_checkerboards(shape):
    c = make_climate(*shape)
    u = 8 * np.sin((c.g.lat2d_deg - 30) * np.pi / 40)
    cu, cv = c.ocean_currents(u, np.zeros_like(u))
    # The former 1.20 Jacobi update reached ~1e123 with only 900 sweeps,
    # then normalised that noise into seemingly ordinary current speeds.
    # psi is now m2/s over the gyre's depth: 1e7 would be 5,000 Sv.
    assert np.isfinite(c.stream_function).all()
    assert abs(c.stream_function).max() < 1e7
    assert np.isfinite(cu).all() and np.isfinite(cv).all()
    assert not cu[c.land].any() and not cv[c.land].any()
    assert np.max(np.hypot(cu, cv)) < 3.0


@pytest.mark.parametrize("shape", [(144, 72), (288, 144)])
def test_subtropical_basin_closes_gyre_and_carries_heat(shape):
    c = make_climate(*shape)
    reference = wind_driven_basin(*shape)
    lat, lon = c.g.lat2d_deg, c.g.lon2d_deg
    u, v = reference.fields["wind_u"], reference.fields["wind_v"]
    cu, cv = c.ocean_currents(u, v)
    rows = (lat > 20) & (lat < 40)
    # The western boundary current: the sea within 500 km of the west shore.
    west = rows & (lon > -70) & ((lon + 70) * c.g.dlon_km / (360.0 / shape[0]) < 500)
    interior = rows & (lon > -40) & (lon < 65)
    north = (abs(lon) < 40) & (lat > 40) & (lat < 48)
    south = (abs(lon) < 40) & (lat < 20) & (lat > 12)
    # A clockwise northern subtropical gyre (Stommel 1948): the interior
    # drifts slowly equatorward and the water returns poleward in a narrow,
    # fast current against the western shore.
    assert cv[interior].mean() < 0.0
    assert cv[west].max() > 0.5
    assert cv[west].mean() > 10.0 * -cv[interior].mean()
    assert cu[north].mean() > 0.1
    assert cu[south].mean() < -0.1
    a = c.current_sst_anomaly(cu, cv, reference.fields["reference_sst"])
    assert a[west].mean() > 0.5
    assert a[interior].mean() < 0.0
    reverse_u, reverse_v = c.ocean_currents(-u, -v)
    np.testing.assert_allclose(reverse_u, -cu, atol=1e-12)
    np.testing.assert_allclose(reverse_v, -cv, atol=1e-12)


def test_the_weathers_gusts_keep_the_subtropical_ridge_driving_the_gyre():
    # Under the ridge the seasons' mean wind is calm, and |U| U has no
    # gradient there: the gyre lost its forcing at the very latitude where
    # the trades turn into the westerlies. The weather's gusts keep the
    # stress linear in the mean wind there, so the ridge rows drive the gyre.
    c = make_climate()
    reference = wind_driven_basin(144, 72)
    u, v = reference.fields["wind_u"], reference.fields["wind_v"]
    weights = np.ones(1)
    calm_u, calm_v = stress_equivalent_wind(weights, u[None], v[None])
    np.testing.assert_allclose(calm_u, u, atol=1e-12)
    gusty_u, gusty_v = stress_equivalent_wind(weights, u[None], v[None], gust=4.0)
    np.testing.assert_allclose(np.abs(gusty_u) * gusty_u, np.hypot(u, 4.0) * u, rtol=1e-9)
    lat, lon = c.g.lat2d_deg, c.g.lon2d_deg
    ridge = (lat > 26) & (lat < 34) & (lon > -70) & (lon < -55)

    def boundary_speed(wind_u, wind_v):
        _, cv = c.ocean_currents(wind_u, wind_v)
        return cv[ridge].max() * c.current_reference_ms

    assert boundary_speed(gusty_u, gusty_v) > 1.2 * boundary_speed(calm_u, calm_v)


def test_the_gyre_closes_against_both_shores_and_a_retrograde_world_mirrors_it():
    reference = wind_driven_basin(144, 72)
    u, v = reference.fields["wind_u"], reference.fields["wind_v"]
    c = make_climate()
    c.ocean_currents(u, v)
    psi = c.stream_function
    lat, lon = c.g.lat2d_deg, c.g.lon2d_deg
    rows = (lat > 15) & (lat < 45)
    # Clockwise: psi is positive inside, nothing crosses a shore.
    assert psi[rows & (abs(lon) < 60)].min() > 0.0
    assert not psi[c.land].any()
    # Turned against its orbit, beta changes sign and the boundary current
    # runs on the eastern shore under the same winds: the symmetric basin's
    # circulation mirrored. The narrow boundary current is the fast one; the
    # overturning's broad return runs on the other shore.
    _, prograde_cv = c.ocean_currents(u, v)
    flipped = make_climate(rotation_direction="retrograde")
    _, cv = flipped.ocean_currents(u, v)
    np.testing.assert_allclose(cv, -prograde_cv[:, ::-1], atol=1e-12)
    east = rows & (lon < 70) & (lon > 62)
    west = rows & (lon > -70) & (lon < -62)
    assert abs(cv[east]).max() > 5.0 * abs(cv[west]).max()


@pytest.mark.parametrize("terrain", ["ocean", "channel"])
def test_unobstructed_zonal_wind_drives_continuous_current(terrain):
    c = make_climate(terrain=terrain)
    u = np.full(c.land.shape, 8.)
    cu, cv = c.ocean_currents(u, np.zeros_like(u))
    assert np.min(cu[c.ocean]) > 0.0
    np.testing.assert_allclose(cv, 0., atol=1e-12)
    np.testing.assert_allclose(cu, cu[:, :1] * np.ones_like(cu), atol=1e-12)


@pytest.mark.parametrize("terrain", ["basin", "ocean", "land"])
def test_calm_wind_produces_no_current_or_sst_signal(terrain):
    c = make_climate(terrain=terrain)
    zero = np.zeros(c.land.shape)
    cu, cv = c.ocean_currents(zero, zero)
    assert not cu.any() and not cv.any()
    # Existing longitudinal ice/reference structure is not caused by currents.
    ref = 28 - abs(c.g.lat2d_deg) * .4 + 3 * np.sin(c.g.lon2d)
    np.testing.assert_allclose(c.current_sst_anomaly(cu, cv, ref), 0., atol=1e-12)


def test_zonal_transport_does_not_invent_sst_bands_at_coastlines():
    c = make_climate()
    ref = 28 - abs(c.g.lat2d_deg) * .4
    u = np.where(c.ocean, 0.3, 0.)
    a = c.current_sst_anomaly(u, np.zeros_like(u), ref)
    np.testing.assert_allclose(a, 0., atol=1e-12)
    # Only land temperatures change: interpolation must use wet weights.
    ref[c.land] = 500.0
    np.testing.assert_allclose(c.current_sst_anomaly(u, np.zeros_like(u), ref),
                               0., atol=1e-12)


def test_sst_mixing_cannot_carry_heat_through_a_one_cell_land_barrier():
    c = make_climate(64, 32)
    rows, cols = np.indices(c.land.shape)
    left = (cols >= 10) & (cols < 20) & (rows > 10) & (rows < 23)
    right = (cols >= 21) & (cols < 31) & (rows > 10) & (rows < 23)
    c.land = ~(left | right)
    c.ocean = ~c.land
    zero = np.zeros(c.land.shape)
    a = c.current_sst_anomaly(zero, np.where(left, .4, 0.),
                              28 - abs(c.g.lat2d_deg) * .4)
    # The quiet basin can receive a uniform zonal-mean correction, but no
    # temperature plume from the basin across its one-cell wall.
    np.testing.assert_allclose(np.ptp(a[11:23, 21:31], axis=1), 0., atol=1e-12)


@pytest.mark.parametrize("gain", [0., .05, 6.])
def test_sst_cap_preserves_ocean_zonal_mean_and_small_signals(gain):
    c = make_climate(current_sst_gain=gain)
    lat, lon = c.g.lat2d_deg, c.g.lon2d_deg
    u = np.zeros_like(lat)
    v = np.where(c.ocean, 0.4 * np.sin(c.g.lon2d) + .1, 0.)
    ref = 28 - abs(lat) * .4
    a = c.current_sst_anomaly(u, v, ref)
    assert abs(a).max() <= gain + 1e-12
    assert not a[c.land].any()
    np.testing.assert_allclose(a.sum(axis=1), 0., atol=1e-10)
    tiny = c.current_sst_anomaly(u, v * 1e-5, ref)
    assert abs(tiny).max() < 1e-3  # No percentile stretching to the chosen cap.
    if gain:
        assert abs(a).max() > min(gain * .5, .1)


def test_disabled_sst_transport_does_not_relabel_reference_ice_as_advection():
    c = make_climate(sst_advect_iterations=0)
    ref = 20 + np.sin(c.g.lon2d)
    assert not c.current_sst_anomaly(ref, ref, ref).any()


def test_current_renderer_uses_map_coordinates_and_stops_at_land(monkeypatch, tmp_path):
    from world import render
    c = make_climate(64, 32)
    current = SimpleNamespace(current_u=np.ones(c.land.shape),
                              current_v=np.ones(c.land.shape),
                              sst_anomaly=np.zeros(c.land.shape))
    # A metre east spans more longitude toward the poles; north is up the sheet.
    dx, dy, _speed = render._map_flow(current.current_u, current.current_v)
    rows, columns = c.land.shape
    stretch = (columns / 360.0) / (rows / 180.0)
    np.testing.assert_allclose(dx, stretch / np.maximum(np.cos(c.g.lat2d), 0.1), rtol=1e-5)
    np.testing.assert_allclose(dy, -1.0)
    captured = []
    monkeypatch.setattr(render, "_draw_streamlines",
                        lambda ink, lines, *args: captured.extend(lines))
    render.render_currents(c.g, c.land, current, str(tmp_path / "currents.png"))
    assert captured
    shore = __import__("world.coastline", fromlist=["sign_field"]).sign_field(c.land)
    for line in captured:
        # Every point of every line is at sea, by the drawn coast.
        assert (render._bilinear(shore, line[:, 0], line[:, 1]) <= 0).all()
        # Up the sheet and east, as the flow runs.
        assert line[-1, 1] < line[0, 1]


def test_the_gyre_is_solved_directly_whatever_the_sweep_budget():
    u = 8 * np.sin((np.linspace(89, -89, 72)[:, None] - 30) * np.pi / 40) * np.ones((1, 144))
    few = make_climate(144, 72, current_iterations=100)
    many = make_climate(144, 72, current_iterations=900)
    np.testing.assert_array_equal(few.ocean_currents(u, np.zeros_like(u))[1],
                                  many.ocean_currents(u, np.zeros_like(u))[1])
    assert many.current_solver["method"].startswith("Sverdrup interior")
    assert many.current_reference_ms > 0.0


def test_current_amplitude_is_relative_and_exported_with_its_normalization_basis():
    from world.scientific_export import build_data_dictionary
    c = make_climate(64, 32, current_iterations=40)
    u = 8 * np.sin(c.g.lat2d)
    cu, cv = c.ocean_currents(u, np.zeros_like(u))
    doubled_u, doubled_v = c.ocean_currents(2*u, np.zeros_like(u))
    np.testing.assert_allclose(doubled_u, cu, atol=1e-12)
    np.testing.assert_allclose(doubled_v, cv, atol=1e-12)
    dictionary = build_data_dictionary({'current_u': cu, 'current_v': cv}, radius_km=6100)
    for name in ('current_u', 'current_v'):
        assert dictionary['fields'][name]['units'] == 'relative vector'
        assert '98th-percentile' in dictionary['fields'][name]['basis']
        assert 'not calibrated' in dictionary['fields'][name]['basis']
    assert c.current_solver['vector_units'] == 'relative vector'


def test_the_gyres_warm_layer_keeps_its_boundary_current_warm():
    # The gyre's flow fills the warm layer above the thermocline, so the air
    # takes that much longer to draw a boundary current's warmth out; the
    # wind's drift moves the mixed layer only.
    c = make_climate()
    reference = wind_driven_basin(144, 72)
    cu, cv = c.ocean_currents(reference.fields["wind_u"], reference.fields["wind_v"])
    lat, lon = c.g.lat2d_deg, c.g.lon2d_deg
    west = (lat > 25) & (lat < 45) & (lon > -70) & (lon < -62)
    sst = reference.fields["reference_sst"]
    assert c.current_gyre_share[west].mean() > 0.7
    deep = c.current_sst_anomaly(cu, cv, sst)
    c.current_gyre_share = np.zeros_like(c.current_gyre_share)
    mixed = c.current_sst_anomaly(cu, cv, sst)
    assert deep[west].mean() > 1.5 * mixed[west].mean() > 0.0
    channel = make_climate(terrain="channel")
    channel.ocean_currents(np.full(channel.land.shape, 8.), np.zeros(channel.land.shape))
    assert channel.current_gyre_share.max() < 1e-6


def test_a_stepped_shore_keeps_its_poleward_current_between_rows():
    # Epoch-183's independent row closure gave continuity 0.747 here;
    # following the two-dimensional coast gives 0.777. The shore steps by
    # two native cells every four rows, with no prescribed current added.
    grid = Grid(288, 144, CONFIG.radius_km)
    reference = wind_driven_basin(288, 144)
    lat, lon = grid.lat2d_deg, grid.lon2d_deg
    coast = -70 + 2.5 * np.floor((lat - 20) / 5)
    land = ~((lon > coast) & (lon < 70) & (lat > 10) & (lat < 50))
    climate = Climate(grid, replace(CONFIG, width=288, height=144),
                      np.where(land, 500., -3000.), land)
    _, northward = climate.ocean_currents(reference.fields["wind_u"],
                                         reference.fields["wind_v"])
    speed = northward * climate.current_reference_ms
    cores = []
    for row in np.flatnonzero((grid.lat_deg >= 22) & (grid.lat_deg < 38)):
        sea = np.flatnonzero(~land[row])
        reach = max(1, int(round(300 / grid.dlon_km[row, 0])))
        cores.append(float(speed[row, sea[:reach]].max()))
    assert min(cores) > 0
    continuity = np.mean([min(a, b) / max(a, b) for a, b in zip(cores, cores[1:])])
    assert continuity > 0.76


def test_the_return_current_leaves_the_coast_before_its_transport_zero():
    # Extend the analytical basin past the wind-stress maximum at 50 N.
    # Its subtropical return can turn offshore before entering the subpolar
    # circulation. The lower-latitude core must stay against the shore.
    grid = Grid(720, 360, CONFIG.radius_km)
    lat, lon = grid.lat2d_deg, grid.lon2d_deg
    land = ~((lon > -70) & (lon < 70) & (lat > 10) & (lat < 65))
    climate = Climate(grid, replace(CONFIG, width=720, height=360),
                      np.where(land, 500., -3000.), land)
    eastward, northward = climate.ocean_currents(
        8 * np.sin((lat - 30) * np.pi / 40), np.zeros_like(lat))
    assert not eastward[land].any() and not northward[land].any()

    def core_distance(low, high):
        distances = []
        for row in np.flatnonzero((grid.lat_deg >= low) & (grid.lat_deg < high)):
            sea = np.flatnonzero(~land[row])
            reach = max(1, int(round(800 / grid.dlon_km[row, 0])))
            index = int(np.argmax(northward[row, sea[:reach]]))
            distances.append(index * grid.dlon_km[row, 0])
        return float(np.mean(distances))

    assert core_distance(25, 35) < 50
    assert core_distance(44, 48) > 50  # measured 95 km; unseparated: 0 km


def test_the_overturning_carries_its_water_north_in_the_west_and_back_in_the_east(monkeypatch):
    # The overturning cell (Schmitz & Richardson's 13 Sv in the Florida
    # Current) rides on the gyre: poleward along the western shore, back
    # towards the equator along the eastern one, so the western boundary
    # current is warmer and the eastern shore colder than the gyre alone
    # makes them.
    import world.climate as climate_module
    reference = wind_driven_basin(144, 72)
    u, v = reference.fields["wind_u"], reference.fields["wind_v"]
    sst = reference.fields["reference_sst"]
    c = make_climate()
    cu, cv = c.ocean_currents(u, v)
    # The westerlies' stress sets its strength: 13 Sv under Earth's 0.1 N/m2.
    assert 8.0 < c.overturning_sv < 16.0
    assert c.current_solver["overturning_sv"] == c.overturning_sv
    with_cell = c.current_sst_anomaly(cu, cv, sst)
    monkeypatch.setattr(climate_module, "OVERTURNING_SV", 0.0)
    gyre = make_climate()
    gu, gv = gyre.ocean_currents(u, v)
    gyre_only = gyre.current_sst_anomaly(gu, gv, sst)
    lat, lon = c.g.lat2d_deg, c.g.lon2d_deg
    rows = (lat > 25) & (lat < 40)
    # Across the interior the cell adds its whole transport, in Sv.
    added = (c.stream_function - gyre.stream_function) * climate_module.GYRE_DEPTH_M / 1e6
    interior = rows & (abs(lon) < 40)
    assert abs(np.median(added[interior]) - c.overturning_sv) < 0.15 * c.overturning_sv
    west = rows & (lon > -70) & (lon < -62)
    east = rows & (lon > 62) & (lon < 70)
    assert cv[east].mean() * c.current_reference_ms < -0.02
    assert cv[east].mean() * c.current_reference_ms < 3.0 * gv[east].mean() * gyre.current_reference_ms
    assert with_cell[west].mean() > gyre_only[west].mean() + 0.3
    assert with_cell[east].mean() < gyre_only[east].mean() - 0.5


def test_a_narrow_sea_and_a_calm_planet_carry_no_overturning(monkeypatch):
    import world.climate as climate_module
    grid = Grid(144, 72, CONFIG.radius_km)
    lat, lon = grid.lat2d_deg, grid.lon2d_deg
    # About 1,000 km across at 30°: too narrow for the cell.
    land = ~((abs(lon) < 5) & (lat > 10) & (lat < 50))
    reference = wind_driven_basin(144, 72)
    u, v = reference.fields["wind_u"], reference.fields["wind_v"]

    def solve():
        c = Climate(grid, replace(CONFIG, width=144, height=72),
                    np.where(land, 500., -3000.), land)
        c.ocean_currents(u, v)
        return c.stream_function

    calm = make_climate()
    zero = np.zeros(calm.land.shape)
    calm.ocean_currents(zero, zero)
    assert calm.overturning_sv == 0.0
    narrow = solve()
    monkeypatch.setattr(climate_module, "OVERTURNING_SV", 0.0)
    np.testing.assert_array_equal(narrow, solve())


def test_poleward_open_deep_basin_carries_eastern_subpolar_current_and_warmth():
    """RD54: a broad mid-latitude basin opening poleward through a deep wide
    corridor drives a poleward eastern-margin current into 62-74 deg and warms
    that high-latitude coast, whereas a basin closed at 60 deg does not."""
    grid = Grid(144, 72, CONFIG.radius_km)
    lat, lon = grid.lat2d_deg, grid.lon2d_deg
    u = 8.0 * np.sin((lat - 30.0) * np.pi / 40.0)
    v = np.zeros_like(u)
    ref_sst = 28.0 - 0.5 * np.abs(lat)

    # Open basin: 10..76 N, -45..15 E (deep ocean)
    open_land = ~((lon > -45) & (lon < 15) & (lat > 10) & (lat < 76))
    c_open = Climate(grid, replace(CONFIG, width=144, height=72),
                     np.where(open_land, 500.0, -3000.0), open_land)
    cu_o, cv_o = c_open.ocean_currents(u, v)
    ssta_o = c_open.current_sst_anomaly(cu_o, cv_o, ref_sst)

    # Blocked basin: shallow shelf (depth 40 m) pinches off at 60-64 N
    shallow_elev = np.where(open_land, 500.0, -3000.0)
    shallow_elev[(~open_land) & (lat >= 58) & (lat <= 65)] = -40.0
    c_blocked = Climate(grid, replace(CONFIG, width=144, height=72),
                        shallow_elev, open_land)
    cu_b, cv_b = c_blocked.ocean_currents(u, v)
    ssta_b = c_blocked.current_sst_anomaly(cu_b, cv_b, ref_sst)

    east_subpolar = (~open_land) & (lat >= 64) & (lat <= 72) & (lon >= 5) & (lon < 15)
    assert cv_o[east_subpolar].mean() > 0.05
    assert ssta_o[east_subpolar].mean() > ssta_b[east_subpolar].mean() + 0.4
    assert ssta_o[east_subpolar].mean() > 5.0 * max(ssta_b[east_subpolar].mean(), 0.01)
    # Subtropical western boundary current stays intact in both.
    west_subtrop = (~open_land) & (lat >= 25) & (lat <= 38) & (lon > -45) & (lon < -35)
    assert cv_o[west_subtrop].max() > 0.3
    assert ssta_o[west_subtrop].mean() > 0.5


def test_seawater_freezing_clamp_prevents_polar_ice_air_from_crushing_warm_currents():
    """RD54: current_sst_anomaly clamps advected ocean reference temperature to
    the liquid freezing floor so -20 C sea-ice air cannot create artificial
    cold spikes that halve warm currents on the same latitude."""
    c = make_climate(144, 72, terrain="ocean")
    lat, lon = c.g.lat2d_deg, c.g.lon2d_deg
    # Artificial polar air reference dropping to -25 C above 70 N
    t_ref = np.where(np.abs(lat) > 70, -25.0, 28.0 - 0.4 * np.abs(lat))
    u = np.zeros_like(lat)
    # Strong southward jet on west (-65..-55) and warm northward jet on east (55..65)
    v = np.where((lon > -65) & (lon < -55), -0.6,
                 np.where((lon > 55) & (lon < 65), 0.3, 0.0))
    anom = c.current_sst_anomaly(u, v, t_ref)
    row60 = (lat > 58) & (lat < 62) & (lon > 55) & (lon < 65)
    assert anom[row60].mean() > 1.5
    # Zero current still yields exact zero anomaly even where t_ref is below freezing.
    np.testing.assert_allclose(c.current_sst_anomaly(u, u, t_ref), 0.0, atol=1e-12)
