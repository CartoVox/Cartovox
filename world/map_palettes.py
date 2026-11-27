"""Shared, bounded colour ramps for scalar map pictures and their keys.

The built-in gradients, and the author's own ramps kept with the world
(world/colour_ramps.py), offered as ``ramp:<id>`` beside them on the maps
measured in their units."""
PALETTES = {'default': 'Layer default', 'viridis': 'Viridis', 'cividis': 'Cividis',
            'magma': 'Magma', 'Blues': 'Blue', 'RdBu_r': 'Blue to red'}
#: An author ramp's key in a map's Colour gradient choices.
AUTHOR_PREFIX = 'ramp:'


def options(world_dir=None, units=(), minimum=None, maximum=None):
    """The Colour gradient choices: the built-in ones, then this world's
    own ramps that fit a map measured in ``units`` (its key's range,
    ``minimum`` to ``maximum``, places a value ramp's stops)."""
    from .dynamic_map_controls import _colormap_stops
    rows = [dict(key=key, label=label, gradient=_colormap_stops(key) if key != 'default' else [])
            for key, label in PALETTES.items()]
    if world_dir:
        from . import colour_ramps
        unit = next(iter(units), '') if units else ''
        for ramp in colour_ramps.load(world_dir):
            if colour_ramps.fits(ramp, units):
                rows.append(dict(key=AUTHOR_PREFIX + ramp['id'], label=ramp['name'], author=True,
                                 gradient=colour_ramps.gradient(ramp, minimum, maximum, unit)))
    return rows


def is_known(key, world_dir=None):
    """Whether ``key`` names a built-in gradient or one of this world's ramps."""
    key = str(key or 'default')
    if key in PALETTES:
        return True
    if key.startswith(AUTHOR_PREFIX) and world_dir:
        from . import colour_ramps
        ramp = colour_ramps.find(world_dir, key[len(AUTHOR_PREFIX):])
        return bool(ramp and ramp['kind'] in ('temperature', 'precipitation', 'relative', 'height'))
    return False


def colormap(key, world_dir=None, minimum=None, maximum=None, unit=''):
    """The matplotlib colormap a picture is painted with for ``key``."""
    from matplotlib import colormaps
    key = str(key)
    if key in PALETTES and key != 'default':
        return colormaps[key]
    if key.startswith(AUTHOR_PREFIX) and world_dir:
        from . import colour_ramps
        ramp = colour_ramps.find(world_dir, key[len(AUTHOR_PREFIX):])
        if ramp and ramp['kind'] in ('temperature', 'precipitation', 'relative', 'height'):
            return colour_ramps.colormap(ramp, minimum, maximum, unit)
    raise ValueError('Unknown colour gradient')
