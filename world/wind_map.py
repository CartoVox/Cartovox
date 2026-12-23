"""A vector reading of the saved seasonal winds, rain and pressure."""
from __future__ import annotations

import numpy as np

from .ui_text import Text, say

FORMATS = {'png': 'image/png', 'svg': 'image/svg+xml'}
INK = '#243444'
PAPER = '#fcfaf3'
LAND = '#f1e9d7'
SEA = '#dce8ef'
PRESSURE = '#708394'

# Colours distinguish arrow families. They are the same in the app and on paper.
SYMBOLS = {
    'wind': (INK, 'Surface wind'),
    'trade': ('#006c70', 'Trade winds'),
    'mid': ('#24599a', 'Westerlies'),
    'polar': ('#764494', 'Polar easterlies'),
    'monsoon': ('#b24616', 'Monsoons'),
    'itcz': ('#b42b61', 'ITCZ (modelled belt)'),
    'pressure': (PRESSURE, 'High and low pressure'),
}


def symbols(year):
    result = dict(SYMBOLS)
    if year.flat_world or year.orbit.get('illumination_mode') == 'fixed':
        for key in ('trade', 'mid', 'polar', 'monsoon', 'itcz'):
            del result[key]
    elif year.rotation_sign < 0:
        result['mid'] = (SYMBOLS['mid'][0], 'Midlatitude easterlies')
        result['polar'] = (SYMBOLS['polar'][0], 'Polar westerlies')
    from .disc_worlds import disc_of
    world_dir = getattr(year, 'source_world', None)
    if world_dir and not year.flat_world and disc_of(world_dir) is not None:
        if year.rotation_sign < 0:
            result['polar'] = (SYMBOLS['polar'][0], 'Westerlies from the hub')
        else:
            result['polar'] = (SYMBOLS['polar'][0], 'Easterlies from the hub')
    return result


def key(year):
    return [{'id': key, 'colour': colour, 'label': Text(label)}
            for key, (colour, label) in symbols(year).items()]


def reading(year, step, steps):
    from .grid_sampling import box_grid
    from .weather_year import blended_field, pressure_centres, step_phase
    from .year_diagnostics import blur, gradient

    phase = step_phase(step, steps)
    shape = (min(72, year.shape[0]), min(144, year.shape[1]))

    def field(name, at=phase):
        return box_grid(blended_field(year, name, at), shape)

    p, u, v = (field(name) for name in ('pressure', 'wind_u', 'wind_v'))
    land = box_grid(year.land.astype(np.float32), shape) >= .5
    lat = 90 - (np.arange(shape[0]) + .5) * 180 / shape[0]
    lon = -180 + (np.arange(shape[1]) + .5) * 360 / shape[1]
    latitude = np.abs(lat[:, None])
    family = np.full(shape, 'wind', dtype='<U7')
    speed = np.hypot(u, v)
    itcz = np.full(lon.shape, np.nan)
    tropical = latitude[:, 0] <= min(42., max(22., abs(year.itcz_shift_deg) + 8.))
    if tropical.any() and 'trade' in symbols(year):
        hadley = year.diagnostics.get('hadley_edge_deg', 31.)
        ferrel = year.diagnostics.get('ferrel_edge_deg', 63.)
        east = u * year.rotation_sign
        family[(latitude <= hadley) & (east < -.6)] = 'trade'
        family[(latitude > hadley) & (latitude <= ferrel) & (east > .6)] = 'mid'
        family[(latitude > ferrel) & (east < -.6)] = 'polar'

        rain = blur(np.maximum(field('precip_raw'), 0.), 2)
        east_rate, _ = gradient(u, year.radius_km)
        _, north_rate = gradient(v, year.radius_km)
        convergence = blur(-(east_rate + north_rate)
                           + v * np.tan(np.deg2rad(lat[:, None])) / (year.radius_km * 1000), 2)
        wet = rain > np.percentile(rain[tropical], 60)
        score = np.where(tropical[:, None] & wet, convergence, 0.)
        best = np.argmax(score, axis=0)
        columns = np.arange(shape[1])
        qualified = score[best, columns] > 5e-8
        itcz[qualified] = lat[best[qualified]]

        other_u, other_v = (field(name, (phase + .5) % 1.)
                            for name in ('wind_u', 'wind_v'))
        other_speed = np.hypot(other_u, other_v)
        other_rain = np.maximum(field('precip_raw', (phase + .5) % 1.), 0.)
        turning = u * other_u + v * other_v < -.25 * speed * other_speed
        monsoon = (latitude < min(48., hadley + 12.)) & (blur(land, 3) > .17)
        monsoon &= turning & (speed > 1.) & (other_speed > 1.) & wet & (rain > 1.5 * other_rain)
        family[monsoon] = 'monsoon'

    return dict(p=p, u=u, v=v, land=land, lat=lat, lon=lon, family=family,
                speed=speed, itcz=itcz, centres=pressure_centres(year, step, steps, values=p))


def _draw(axes, year, step, steps, *, overlay=False, ice=False):
    from matplotlib.patches import Rectangle

    from .weather_year import isobar_interval

    data = reading(year, step, steps)
    lat, lon = data['lat'], data['lon']
    axes.set(xlim=(-180, 180), ylim=(-90, 90))
    axes.set_axis_off()
    if not overlay:
        axes.add_patch(Rectangle((-180, -90), 360, 180, color=SEA, linewidth=0))
        if data['land'].any():
            axes.contourf(lon, lat, data['land'], levels=[.5, 1.5], colors=[LAND])
        for x in range(-150, 180, 30):
            axes.axvline(x, color=PRESSURE, lw=.45, alpha=.35)
        for y in range(-60, 90, 30):
            axes.axhline(y, color=PRESSURE, lw=.45, alpha=.35)

    interval = isobar_interval(year)
    levels = np.arange(-5, 6) * interval
    p = np.pad(data['p'], ((0, 0), (1, 1)), mode='wrap')
    axes.contour(np.r_[lon[-1] - 360., lon, lon[0] + 360.], lat, p, levels=levels,
                 colors=PRESSURE, linewidths=.42, alpha=.72, linestyles='solid')

    if ice:
        from .grid_sampling import box_grid
        from .sea_ice_year import extent_mask
        from .weather_year import step_phase
        edge = box_grid(extent_mask(year, step_phase(step, steps)).astype(np.float32), data['land'].shape)
        axes.contour(lon, lat, edge, levels=[.5], colors='#598ba1', linewidths=.7)

    # Degree lengths are capped so a strong jet stays separate from its neighbours.
    space = (max(1, len(lat) // 14), max(1, len(lon) // 26))
    rows = np.arange(space[0] // 2, len(lat), space[0])
    cols = np.arange(space[1] // 2, len(lon), space[1])
    rr, cc = np.meshgrid(rows, cols, indexing='ij')
    speed = data['speed'][rr, cc]
    length = np.minimum(11., 2.5 + .40 * speed) / np.maximum(speed, .1)
    family = data['family'][rr, cc]
    axes.plot(lon, data['itcz'], color=SYMBOLS['itcz'][0], lw=1.4, dashes=(3, 2))
    for key, (colour, _) in symbols(year).items():
        mask = (family == key) & (speed >= .45) & (np.abs(lat[rr]) < 82.)
        if mask.any():
            axes.quiver(lon[cc[mask]], lat[rr[mask]], (data['u'][rr, cc] * length)[mask],
                        (data['v'][rr, cc] * length)[mask], color=colour, pivot='middle',
                        scale=1, scale_units='xy', angles='xy', units='xy', width=.55,
                        headwidth=3.7, headlength=4.7, headaxislength=3.6, minlength=0.)
    for centre in data['centres']:
        axes.text(np.clip(centre['lon'], -174, 174), centre['lat'], centre['kind'],
                  color='#23518a' if centre['kind'] == 'H' else '#a02735',
                  ha='center', va='center', weight='bold', fontsize=8.5,
                  bbox={'facecolor': PAPER, 'edgecolor': 'none', 'pad': 1.1}, zorder=5)


def paint(year, step, steps, shape, *, overlay=False, ice=False):
    from .climograph import new_figure

    height, width = shape
    # Draw at a stable physical width so line weights also scale with a viewport.
    figure = new_figure(10, 5)
    figure.set_facecolor('none' if overlay else SEA)
    figure.set_dpi(width / 10)
    figure.set_size_inches(10 + 1e-9, height * 10 / width + 1e-9)
    _draw(figure.add_axes((0, 0, 1, 1)), year, step, steps, overlay=overlay, ice=ice)
    figure.canvas.draw()
    rgba = np.asarray(figure.canvas.buffer_rgba())
    return rgba.copy() if overlay else rgba[:, :, :3].copy()


def export(world_dir, fmt, step, steps, lang, *, ice=False, revision=None):
    from matplotlib.lines import Line2D

    from .climograph import figure_bytes, new_figure, plain
    from .star_chart import _world_name
    from .weather_year import assert_year_current, load_year, normalise_step, normalise_steps, step_date

    if fmt not in FORMATS:
        raise ValueError(Text('The wind map downloads as PNG or SVG.'))
    steps = normalise_steps(steps)
    step = normalise_step(step, steps)
    year = load_year(world_dir, revision=revision)
    figure = new_figure(12, 7.75)
    figure.set_facecolor(PAPER)
    axes = figure.add_axes((.035, .19, .93, .72))
    _draw(axes, year, step, steps, ice=ice)
    title = plain(say(Text('Wind map of {world}', world=_world_name(world_dir)), lang))
    figure.text(.035, .974, title, va='top', fontsize=min(17, 960 / len(title)), weight='bold', color=INK)
    date = step_date(year, step, steps)
    figure.text(.035, .933, say(date['label'], lang), va='top', fontsize=9.5, color=INK)

    handles = []
    for key, (colour, label) in symbols(year).items():
        marker = None if key in ('itcz', 'pressure') else '>'
        handles.append(Line2D([0], [0], color=colour, marker=marker,
                              linestyle='--' if key == 'itcz' else '-', label=say(Text(label), lang)))
    figure.legend(handles=handles, loc='lower left', bbox_to_anchor=(.033, .064, .93, .105),
                  ncol=3, mode='expand', frameon=False, borderaxespad=0, fontsize=9)
    note = Text('Arrows point downwind. H and L mark pressure centres. Monsoons mark wetter seasonal wind reversals.')
    figure.text(.035, .037, say(note, lang), color=INK, fontsize=8.5)
    result = figure_bytes(figure, fmt, 150)
    assert_year_current(year)
    return result
