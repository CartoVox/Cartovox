"""Bounded read-only diagnostics of saved seasonal climate, not new forecasts.

Research/assumptions: docs/scientific-evidence/planet-observatory-2026-10-20/README.md.
No output feeds the climate solver or changes an author's saved simulation.
"""
from __future__ import annotations

import numpy as np

from .ui_text import Text

# label, unit, domain, bounds, ramp, required saved context, interpretation
SPECS = {
    'wind_map': (Text('Seasonal wind map'), 'm/s', 'all', (0., 40.), 'wind', (),
        Text('Arrows show saved surface flow. Longer arrows indicate faster winds. Coloured arrows identify prevailing belts and wetter seasonal wind reversals.')),
    'circulation': (Text('Circulation & pressure belts'), 'hPa', 'all', (-30., 30.), 'pressure', (),
        Text('Saved surface-pressure anomaly with tropical low, subtropical highs, polar fronts and polar highs located in each longitude column. Hadley/Ferrel/polar cells are a surface-belt schematic; the polar vortex is a separate thermal-wind index read with the storms of the year.')),
    'exposure': (Text('Windward / leeward exposure'), 'index', 'land', (-1., 1.), 'pressure', ('elevation',),
        Text('Positive: wind climbing terrain. Negative: descending terrain or a higher upwind barrier within eight cells. Terrain/wind diagnostic, not a measured rainfall deficit.')),
    'coastal_wind': (Text('Onshore / offshore winds'), 'm/s', 'all', (-20., 20.), 'pressure', (),
        Text('Positive flows toward land; negative toward sea. Projection onto a smoothed coastal normal, only near the coast. Seasonal winds, not a daily sea-breeze forecast.')),
    'heat': (Text('Hot-season exposure'), 'C', 'land', (25., 50.), 'temperature', (),
        Text('Seasonal-mean temperatures above 25 °C. Potential heat exposure; the heatwave layers count heatwave days and peaks. Not humidity or a health-risk forecast.')),
    'strong_wind': (Text('Strong seasonal winds'), 'm/s', 'all', (17., 40.), 'wind', (),
        Text('Seasonal surface winds at or above 17 m/s. Gusts and storms exceed the mean; the gust layers give the yearly and once-a-decade gusts.')),
    'ice_albedo': (Text('Ice-albedo cooling contribution'), 'C', 'all', (0., 10.), 'temperature', ('ice_fraction',),
        Text('Saved annual ice fraction times the configured bounded ice-albedo cooling coefficient. A model contribution, not total surface reflectivity or impact-crater albedo.')),
    'sea_ice': (Text('Sea ice cover'), '%', 'sea', (0., 100.), 'ice', (),
        Text('Sea ice grown and melted through the year from the saved seasonal temperatures, so it lags the cold: thickest after midwinter, least after midsummer. Cover comes from thickness, an approximation; the extent line is 15% cover. Turn on the ice drift to see it move.')),
    'sea_ice_compression': (Text('Sea-ice compression'), '%/day', 'sea', (0., 20.), 'compression', (),
        Text('Converging free drift in the ice pack, shown as the percentage of area it would compress per day. This indicates where compressive stress may build, without calculating ice pressure or changing its motion.')),
    'ocean_nutrients': (Text('Ocean nutrients'), 'index', 'sea', (0., 1.), 'bloom', ('sst_anomaly',),
        Text('Relative dissolved nutrients remaining after plankton uptake. Winter mixing, upwelling and river discharge replenish this modeled store. It does not report a measured concentration or identify a chemical nutrient.')),
    'bloom': (Text('Plankton blooms'), 'index', 'sea', (0., 1.), 'bloom', ('sst_anomaly',),
        Text('Seasonal phytoplankton blooms from a small nutrient and light model: winter mixing, upwelling and river mouths feed the nutrients; sunlight, a shallow mixed layer and warmth let them grow; the bloom uses them up. A relative index, not measured chlorophyll.')),
    'toxic_bloom': (Text('Toxic-bloom risk'), 'index', 'sea', (0., 1.), 'storm', ('sst_anomaly',),
        Text('Where a bloom meets warm, stratified, calm water rich in nutrients from rivers or upwelling, the conditions harmful algal blooms favour. A risk index; no species or toxin is predicted.')),
    'heatwave_days': (Text('Heatwave days a year'), 'days', 'land', (0., 30.), 'storm', (),
        Text('Typical days a year in heatwaves: three or more days in a row above the local 90th percentile for the time of year. Day-to-day spread and persistence are estimated from the saved seasons; a climatology, not this year.')),
    'heatwave_peak': (Text('Heatwave peak temperature'), 'C', 'land', (20., 50.), 'temperature', (),
        Text('The hottest afternoon of a typical year, from the warm season, its estimated day-to-day spread and the daily range. Shade and humidity are not modelled.')),
    'gust_1yr': (Text('Yearly strongest gust'), 'm/s', 'all', (15., 60.), 'wind', ('elevation',),
        Text('The gust a place sees about once a year: seasonal winds with an estimated storm spread, tropical cyclones and thunderstorm outflows, times a gust factor of about 1.25 at sea and 1.5 over land, more on rough ground and summits.')),
    'gust_10yr': (Text('Once-a-decade gust'), 'm/s', 'all', (20., 75.), 'wind', ('elevation',),
        Text('The gust a place sees about once in ten years, on the same model as the yearly gust. Return periods are read from the world\'s own climate, never a building code.')),
    'hydrography': (Text('Waterways — clean map'), 'class', 'all', (0., 3.), 'rain', ('is_river', 'lake'),
        Text('Light gray land with saved rivers, lakes and ocean in blue. No place names; narrow rivers are retained when reducing the grid.')),
}

#: Layers that hold one map for the whole year.
STILL = {'ice_albedo', 'hydrography', 'heatwave_days', 'heatwave_peak', 'gust_1yr', 'gust_10yr'}

#: Extreme-weather layers and their climatology keys (world/weather_extremes.py).
EXTREMES = {'heatwave_days': 'heatwave_days', 'heatwave_peak': 'heatwave_peak_c',
            'gust_1yr': 'gust_1yr', 'gust_10yr': 'gust_10yr'}


def available(year, layer):
    if layer == 'circulation' and year.orbit.get('illumination_mode') == 'fixed':
        return False
    if layer == 'sea_ice_compression' and year.flat_world:
        return False
    return all(k in year.diagnostics for k in SPECS[layer][5])


def gradient(values, radius_km, sheet=None):
    """East/north gradient with a wrapped seam and no pole-to-pole stencil.
    ``sheet`` is a flat world's (world/planar_grid.py), whose rows do not
    narrow towards a pole."""
    h, w = values.shape
    if sheet is not None:
        dx, dy = sheet.dx_km(w) * 1000 * np.ones(h), sheet.dy_km(h) * 1000
    else:
        lat = np.deg2rad(90. - (np.arange(h) + .5) * 180. / h)
        dx = radius_km * 1000 * 2 * np.pi / w * np.maximum(np.cos(lat), .02)
        dy = radius_km * 1000 * np.pi / h
    east = (np.roll(values, -1, 1) - np.roll(values, 1, 1)) / (2 * dx[:, None])
    north = -np.gradient(values, dy, axis=0)
    return east, north


def blur(values, passes=3):
    """Small bounded stencil; longitude wraps, latitude clamps. NumPy only."""
    a=np.asarray(values,dtype=float)
    for _ in range(passes):
        a=(np.roll(a,1,1)+2*a+np.roll(a,-1,1))/4
        a=(np.vstack((a[:1],a[:-1]))+2*a+np.vstack((a[1:],a[-1:])))/4
    return a


def sample(values, rows, cols):
    r0=np.floor(rows).astype(int);c0=np.floor(cols).astype(int)
    r1=np.minimum(r0+1,values.shape[0]-1);c1=(c0+1)%values.shape[1]
    fr=rows-r0;fc=cols-c0
    return (values[r0,c0]*(1-fc)+values[r0,c1]*fc)*(1-fr)+(values[r1,c0]*(1-fc)+values[r1,c1]*fc)*fr


def field(year, layer, phase):
    from .weather_year import blended_field
    d = year.diagnostics
    t = blended_field(year, 'temperature', phase)
    u, v = (blended_field(year, k, phase) for k in ('wind_u', 'wind_v'))
    speed = np.hypot(u, v)
    if layer == 'wind_map':
        return speed
    if not available(year, layer):
        raise LookupError('This saved world lacks the inputs for ' + SPECS[layer][0])
    if layer == 'circulation':
        return blended_field(year, 'pressure', phase)
    if layer in EXTREMES:
        from .weather_extremes import climatology
        values = climatology(year)[EXTREMES[layer]]
        return np.where(year.land, values, np.nan) if SPECS[layer][2] == 'land' else values
    if layer == 'heat':
        return np.where(year.land & (t >= 25.), t, np.nan)
    if layer == 'strong_wind':
        return np.where(speed >= 17., speed, np.nan)
    if layer == 'ice_albedo':
        return np.clip(d['ice_fraction'], 0, 1) * d.get('ice_albedo_cooling_c', 5.)
    if layer == 'hydrography':
        return np.where(~year.land, 3., np.where(d['lake'] > 0, 2., np.where(d['is_river'] > 0, 1., 0.)))
    if layer == 'coastal_wind':
        land = blur(year.land.astype(float))
        east, north = gradient(land, year.radius_km, year.sheet)
        norm = np.hypot(east, north)
        return np.where((land > .02) & (land < .98) & (norm > 1e-12),
                        (u * east + v * north) / np.maximum(norm, 1e-12), np.nan)
    if layer == 'exposure':
        height = np.maximum(d['elevation'], 0.)
        east, north = gradient(height, year.radius_km, year.sheet)
        lift = np.clip((u * east + v * north) / .25, -1., 1.)
        rows, cols = np.indices(year.shape, dtype=float)
        upwind = height.copy()
        across, down = year.cells_km()
        ux = u * down / np.maximum(across, .02 * across.max())[:, None]
        travel=np.maximum(np.hypot(ux,v),.1)
        # Directional samples at this diagnostic grid; longitude wraps only.
        for n in range(1, 9):
            r = np.clip(rows + n * v / travel, 0, year.shape[0] - 1)
            c = (cols - n * ux / travel) % year.shape[1]
            upwind = np.maximum(upwind, sample(height, r, c))
        shadow = np.clip((upwind - height - 300.) / 1700., 0., 1.)
        return np.where(year.land, np.where(lift > .05, lift, np.minimum(lift, -shadow)), np.nan)
    if layer == 'sea_ice':
        from .sea_ice_year import concentration
        return np.where(year.land, np.nan, 100. * concentration(year, phase))
    if layer == 'sea_ice_compression':
        from .sea_ice_year import compression_rate
        return compression_rate(year, phase)
    if layer == 'ocean_nutrients':
        from .ocean_blooms import nutrient_index
        return nutrient_index(year, phase)
    if layer == 'bloom':
        from .ocean_blooms import bloom_index
        return bloom_index(year, phase)
    if layer == 'toxic_bloom':
        from .ocean_blooms import toxic_risk
        return toxic_risk(year, phase)
    raise ValueError('Unknown diagnostic')


def draw_belts(rgb, year, phase):
    """Trace saved pressure extrema, with descriptive surface-only labels."""
    from PIL import Image, ImageDraw
    from .weather_year import blended_field
    p = blended_field(year, 'pressure', phase)
    lat = year.latitude_deg
    image = Image.fromarray(rgb)
    draw = ImageDraw.Draw(image)
    he = year.diagnostics.get('hadley_edge_deg', 31.)
    fe = year.diagnostics.get('ferrel_edge_deg', 63.)
    # Search near the configured surface-cell boundaries, not fixed Earth bands.
    extent = min(89., max(10., abs(year.itcz_shift_deg) + 5.))
    guides = [('ITCZ / tropical low', -extent, extent, False),
              ('Subtropical high N', max(1, he-10), min(89, he+10), True),
              ('Subtropical high S', -min(89, he+10), -max(1, he-10), True),
              ('Polar front N', max(1, fe-10), min(89, fe+10), False),
              ('Polar front S', -min(89, fe+10), -max(1, fe-10), False),
              ('Polar high N', min(89, (fe+90)/2), 90, True),
              ('Polar high S', -90, -min(89, (fe+90)/2), True)]
    for label, lo, hi, high in guides:
        rows = np.flatnonzero((lat >= lo) & (lat <= hi))
        if not rows.size:
            continue
        indices = rows[(np.argmax if high else np.argmin)(p[rows], axis=0)]
        draw.line([(x, int(y)) for x, y in enumerate(indices)], fill='#ffd083' if high else '#8ce8ee', width=1)
        draw.text((3, max(0, int(indices[0]) - 10)), label, fill='white', stroke_width=1, stroke_fill='#151820')
    return np.asarray(image)
