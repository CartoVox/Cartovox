"""Shared map appearance: elevation ramps and coordinated class swatches.

Only presentation changes. Elevation breakpoints and category IDs retain
exactly the same meaning in every style.
"""
from __future__ import annotations

import numpy as np
from PIL import ImageColor

APPEARANCE_VERSION = 1
DEFAULT_MAP_STYLE = "natural"

LAND_RAMP_STOPS = (
    (0.0,    (128, 158, 106)),
    (150.0,  (150, 172, 112)),
    (400.0,  (176, 184, 122)),
    (900.0,  (192, 176, 122)),
    (1600.0, (186, 154, 112)),
    (2400.0, (168, 132, 104)),
    (3200.0, (150, 124, 112)),
    (4200.0, (176, 168, 168)),
    (5200.0, (238, 242, 246)),
    (9000.0, (255, 255, 255)),
)


SEA_RAMP_STOPS = (
    (-11000.0, (6, 18, 46)),
    (-6000.0,  (12, 32, 70)),
    (-4000.0,  (20, 50, 96)),
    (-2000.0,  (30, 72, 124)),
    (-600.0,   (44, 98, 152)),
    (-200.0,   (66, 130, 176)),
    (-60.0,    (108, 168, 200)),
    (0.0,      (146, 196, 216)),
)


_LAND_HEIGHTS = [value for value, _ in LAND_RAMP_STOPS]
_SEA_DEPTHS = [value for value, _ in SEA_RAMP_STOPS]
MAP_STYLES = {
    "natural": {
        "label": "Natural", "note": "Sage lowlands, sandstone ridges and deep teal seas.",
        "land": ["#7f9f80", "#a3b38c", "#c2c29b", "#d3c5a3", "#c4aa88", "#aa8d78", "#a39a91", "#c4c6bd", "#eceee5", "#fafbf7"],
        "sea": ["#101f35", "#19374a", "#22546a", "#307387", "#508f9c", "#76acb4", "#a2c8c9", "#cee2dc"],
    },
    "verdant": {
        "label": "Verdant", "note": "Forest greens, golden uplands and luminous blue water.",
        "land": ["#477e68", "#75a17c", "#a6bd86", "#ced29e", "#d4bc89", "#b49c76", "#96968b", "#bfc9c0", "#e6efe8", "#f8fcf9"],
        "sea": ["#10293f", "#18445f", "#236582", "#328aa0", "#56acb6", "#80c7c6", "#b1ddcf", "#d6ecdc"],
    },
    "parchment": {
        "label": "Parchment", "note": "Warm paper, olive plains and muted ink-blue seas.",
        "land": ["#999d77", "#b8b28a", "#d2c49b", "#dfcca5", "#cbb18e", "#b69a7b", "#a38b7d", "#c3b4a1", "#e6dcc7", "#f4ecd9"],
        "sea": ["#384952", "#4c6470", "#64828c", "#7c9a9f", "#99b1ae", "#b4c5bc", "#cdd5c6", "#e2e1cc"],
    },
    "dusk": {
        "label": "Dusk", "note": "Cool slate water, eucalyptus land and rose-tinted peaks.",
        "land": ["#718d8b", "#99a79a", "#b9b9a3", "#c9b6a2", "#bd9d91", "#aa8690", "#9291a1", "#b6bbc8", "#e0e6ed", "#f5f6fa"],
        "sea": ["#1d233b", "#303c59", "#455772", "#60748b", "#7e99a8", "#9bb7bf", "#bfd3d2", "#dce8df"],
    },
    "classic": {
        "label": "Classic", "note": "The original Atlas elevation colors and relief lighting.",
        "land": [color for _, color in LAND_RAMP_STOPS],
        "sea": [color for _, color in SEA_RAMP_STOPS],
    },
}


def normalise_map_style(value):
    key = str(value or DEFAULT_MAP_STYLE).strip().lower()
    return key if key in MAP_STYLES else DEFAULT_MAP_STYLE


def ramp_stops(style=DEFAULT_MAP_STYLE):
    spec = MAP_STYLES[normalise_map_style(style)]
    def rgb(value):
        return ImageColor.getrgb(value) if isinstance(value, str) else value
    return (tuple(zip(_LAND_HEIGHTS, map(rgb, spec["land"]))),
            tuple(zip(_SEA_DEPTHS, map(rgb, spec["sea"]))))


def ramp(values, stops):
    positions, colors = zip(*stops)
    return np.stack([np.interp(values, positions, np.asarray(colors)[:, c])
                     for c in range(3)], axis=-1)


def grade_colors(colors, style=DEFAULT_MAP_STYLE):
    """Affine ink/paper grading preserves distinctions and commutes with ramps."""
    colors = np.asarray(colors, dtype=float)
    style = normalise_map_style(style)
    if style in {"natural", "classic"}:
        return colors.copy()
    paper, saturation, ink = {
        "verdant": ((232, 247, 227), .94, (0, 4, 1)),
        "parchment": ((237, 219, 185), .74, (8, 1, -6)),
        "dusk": ((210, 216, 241), .83, (2, -1, 9)),
    }[style]
    luminance = np.sum(colors * [0.2126, 0.7152, 0.0722], axis=-1, keepdims=True)
    return np.clip((colors * saturation + luminance * (1 - saturation)) * .88
                   + np.array(paper) * .12 + np.array(ink), 0, 255)


def grade_hex(color, style):
    rgb = np.rint(grade_colors(ImageColor.getrgb(color), style)).astype(int)
    return "#%02x%02x%02x" % tuple(rgb)


def style_options():
    return [{"id": key, "label": spec["label"], "note": spec["note"],
             "swatches": ["#%02x%02x%02x" % tuple(color)
                          for _, color in (ramp_stops(key)[1][2:6:2]
                                           + ramp_stops(key)[0][::3])]}
            for key, spec in MAP_STYLES.items()]
