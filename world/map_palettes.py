"""Shared, bounded colour ramps for scalar map pictures and their keys."""
PALETTES = {'default': 'Layer default', 'viridis': 'Viridis', 'cividis': 'Cividis',
            'magma': 'Magma', 'Blues': 'Blue', 'RdBu_r': 'Blue to red'}


def options():
    from .dynamic_map_controls import _colormap_stops
    return [dict(key=key,label=label,gradient=_colormap_stops(key) if key!='default' else [])
            for key,label in PALETTES.items()]
