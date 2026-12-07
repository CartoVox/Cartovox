"""Cartographic recipes and presentation controls for Render Studio.

Recipes describe a drawing, never mutate world fields, and travel with exports.
All coordinates in the drawing helpers are absolute sheet pixels before tiling.
"""
from __future__ import annotations

import math
import os
import re

import numpy as np
from PIL import Image, ImageDraw, ImageColor

FONTS = ("serif", "italic", "display")
SYMBOLS = ("default", "circle", "square", "diamond", "triangle", "star")
FILTERS = ("none", "grayscale", "sepia")
#: How a map layer may meet the layers under it, by the names image editors
#: and CSS give them (W3C Compositing, separable modes). A bundle's manifest
#: and README carry each layer's mode, so an editor reproduces the sheet.
SHEET_BLENDS = ("normal", "multiply", "screen", "overlay", "soft-light",
                "darken", "lighten", "color-burn")
# Render cache identity, including frozen builds at the same app version.
CARTOGRAPHY_RENDER_VERSION = 5
ART_DIRECTIONS = (
    {
        "id": "adventure", "label": "Illustrated adventure atlas",
        "note": "Luminous water, storybook terrain, warm ink and confident display lettering.",
        "best_for": "Continents, coastal regions, ports and wilderness journeys",
        "swatches": ["#173f72", "#36bec5", "#6b9f4d", "#d8bd7d", "#4a3025"],
        "settlement": {"colors": {"paper": "#eadcb9", "land": "#d8bd7d", "water": "#36bec5", "road": "#8b6241", "roof": "#b45f42", "ink": "#4a3025"}},
        "world": {"detail": .35, "appearance": {
            "map_style": "illustrated", "filter": "none", "ocean_bands": 3, "stamp_style": "drawn",
            "label_layout": {"density": "balanced"},
            "layer_styles": {
                "relief": {"opacity": .3}, "coastline": {"color": "#246b70", "opacity": .55, "width": .8},
                "rivers": {"color": "#2b9fae", "width": 1.05}, "roads": {"color": "#8b6241", "width": 1.05},
                "sea_lanes": {"color": "#ead8aa", "width": .8}, "borders": {"color": "#825548", "width": .8},
                "contours": {"color": "#846c4e", "opacity": .3, "width": .65},
                "labels": {"color": "#2b261f", "halo_color": "#f3ead4", "halo_width": 1.15, "font": "serif", "size": 1.05,
                           "water_color": "#1d5670"},
                "captions": {"color": "#2b261f", "halo_color": "#f3ead4", "halo_width": 1.1, "font": "display", "size": 1.15},
                "settlements": {"color": "#5a3025", "size": .85, "symbol": "diamond"},
                "landmarks": {"color": "#6b3a2a", "size": 1.05, "symbol": "star"},
                "mountains": {"size": 1.1, "density": 1.05}, "forests": {"size": 1, "density": 1},
                "compass": {"color": "#4a3025", "halo_color": "#f3ead4", "halo_width": 1.1, "font": "display", "design": "fleur"},
                "scale_bar": {"color": "#4a3025", "halo_color": "#f3ead4", "halo_width": 1.1, "font": "serif", "design": "blocks"},
                "cartouche": {"color": "#4a3025", "halo_color": "#f3ead4", "design": "ribbon"},
                "legend": {"color": "#4a3025", "halo_color": "#f3ead4", "font": "serif", "design": "box"},
                "border": {"color": "#4a3025", "halo_color": "#f3ead4", "design": "rope"},
                "inset": {"color": "#4a3025", "halo_color": "#f3ead4", "design": "globe"},
                "paper": {"design": "grain", "opacity": .4, "color": "#7a5c38"},
                "vignette": {"opacity": .65},
            },
        }},
        "local": {"detail": .1, "appearance": {
            "map_style": "illustrated", "filter": "none",
            "scene": {"background": "#d8c9a7", "color": "#756849", "opacity": .24, "grid": "square"},
            "layer_styles": {
                "captions": {"color": "#2b261f", "halo_color": "#f3ead4", "halo_width": 1.1, "font": "display", "size": 1.1},
            },
            "lighting": {"darkness": .34, "shade": "#26334a"},
        }},
        "object_style": {"stroke": "#49372b", "fill": "#d7bc83", "width_scale": .95,
                         "shadow": .24, "shadow_blur": 3, "shadow_x": 2,
                         "shadow_y": 3, "shadow_color": "#34261d"},
    },
    {
        "id": "engraved", "label": "Engraved parchment chronicle",
        "note": "Restrained sepia paper, fine contour engraving and quiet blue-grey water.",
        "best_for": "Political regions, historical maps, ruins and handout-style lore",
        "swatches": ["#4c6470", "#e8d9b6", "#b99768", "#6f5638", "#4b3927"],
        "settlement": {"colors": {"paper": "#eadfca", "land": "#e8d9b6", "water": "#82979b", "road": "#b99768", "roof": "#b7a080", "ink": "#4b3927"}},
        "world": {"detail": .2, "appearance": {
            "map_style": "paper", "filter": "none", "ocean_bands": 7, "stamp_style": "drawn",
            "label_layout": {"density": "spacious"},
            "layer_styles": {
                "relief": {"opacity": .18}, "coastline": {"color": "#4e3c29", "opacity": .9, "width": 1.1},
                "rivers": {"color": "#5b6c6b", "width": .9}, "roads": {"color": "#7a5a35", "width": .8},
                "sea_lanes": {"color": "#7c6a54", "width": .7}, "borders": {"color": "#62472f", "width": .95},
                "contours": {"color": "#6f5638", "opacity": .55, "width": .7},
                "graticule": {"color": "#8f795c", "opacity": .45, "width": .65},
                "labels": {"color": "#463923", "halo_color": "#eee0bb", "halo_width": .8, "font": "serif", "size": .95,
                           "water_color": "#45605f"},
                "captions": {"color": "#3f3020", "halo_color": "#eee0bb", "halo_width": .75, "font": "display", "size": 1.05},
                "settlements": {"color": "#4b3927", "size": .75, "symbol": "square"},
                "landmarks": {"color": "#4b3927", "size": .9, "symbol": "triangle"},
                "mountains": {"size": .9, "density": .8}, "forests": {"size": .8, "density": .7},
                "compass": {"color": "#4b3927", "halo_color": "#eee0bb", "halo_width": .8, "font": "display", "design": "engraved"},
                "scale_bar": {"color": "#4b3927", "halo_color": "#eee0bb", "halo_width": .8, "font": "serif", "design": "ticks"},
                "cartouche": {"color": "#4b3927", "halo_color": "#eee0bb", "design": "engraved"},
                "legend": {"color": "#4b3927", "halo_color": "#eee0bb", "font": "serif", "design": "engraved"},
                "border": {"color": "#4b3927", "halo_color": "#eee0bb", "design": "atlas"},
                "inset": {"color": "#4b3927", "halo_color": "#eee0bb", "design": "world"},
                "paper": {"design": "parchment", "opacity": .55, "color": "#6f5638"},
                "vignette": {"opacity": .8},
            },
        }},
        "local": {"detail": .1, "appearance": {
            "map_style": "paper", "filter": "none",
            "scene": {"background": "#eadfca", "color": "#7e684a", "opacity": .28, "grid": "square"},
            "layer_styles": {
                "captions": {"color": "#3f3020", "halo_color": "#eee0bb", "halo_width": .75, "font": "display", "size": 1.05},
            },
            "lighting": {"darkness": .22, "shade": "#493b31"},
        }},
        "object_style": {"stroke": "#4b3927", "fill": "#d8c5a2", "width_scale": .72,
                         "shadow": .08, "shadow_blur": 1.5, "shadow_x": 1,
                         "shadow_y": 1.5, "shadow_color": "#4b3927"},
    },
    {
        "id": "tabletop", "label": "Clear tabletop plan",
        "note": "Bright neutral ground, strong silhouettes, restrained colour and an unmistakable grid.",
        "best_for": "Port districts, villages, taverns, camps, ruins and encounter play",
        "swatches": ["#f3f1e8", "#4f6070", "#277fa3", "#9b693f", "#27343a"],
        "settlement": {"colors": {"paper": "#f3f1e8", "land": "#e4e4d5", "water": "#277fa3", "road": "#9b693f", "roof": "#89939b", "ink": "#27343a"}},
        "world": {"detail": 0, "appearance": {
            "map_style": "natural", "filter": "none", "ocean_bands": 0, "stamp_style": "drawn",
            "label_layout": {"density": "balanced"},
            "layer_styles": {
                "relief": {"opacity": .22}, "coastline": {"color": "#213441", "opacity": 1, "width": 1.1},
                "rivers": {"color": "#277fa3", "width": 1}, "roads": {"color": "#9b693f", "width": 1.2},
                "sea_lanes": {"color": "#277fa3", "width": .8}, "borders": {"color": "#994c4c", "width": 1},
                "contours": {"color": "#53616a", "opacity": .25, "width": .65},
                "graticule": {"color": "#53616a", "opacity": .32, "width": .7},
                "labels": {"color": "#17222b", "halo_color": "#f7f4ea", "halo_width": 1.35, "font": "serif", "size": 1,
                           "water_color": "#1f5f7f"},
                "captions": {"color": "#17222b", "halo_color": "#f7f4ea", "halo_width": 1.25, "font": "display", "size": 1.05},
                "settlements": {"color": "#7a3f32", "size": 1, "symbol": "circle"},
                "landmarks": {"color": "#663f78", "size": 1, "symbol": "star"},
                "mountains": {"size": .85, "density": .75}, "forests": {"size": .8, "density": .75},
                "compass": {"color": "#17222b", "halo_color": "#f7f4ea", "halo_width": 1.2, "font": "display", "design": "simple"},
                "scale_bar": {"color": "#17222b", "halo_color": "#f7f4ea", "halo_width": 1.2, "font": "serif", "design": "dual"},
                "cartouche": {"color": "#17222b", "halo_color": "#f7f4ea", "design": "atlas"},
                "legend": {"color": "#17222b", "halo_color": "#f7f4ea", "font": "serif", "design": "box"},
                "border": {"color": "#17222b", "halo_color": "#f7f4ea", "design": "single"},
                "inset": {"color": "#17222b", "halo_color": "#f7f4ea", "design": "world"},
                "paper": {"design": "grain", "opacity": .2, "color": "#53616a"},
                "vignette": {"opacity": 0},
            },
        }},
        "local": {"detail": 0, "appearance": {
            "map_style": "natural", "filter": "none",
            "scene": {"background": "#f3f1e8", "color": "#4f6070", "opacity": .36, "grid": "square"},
            "layer_styles": {
                "captions": {"color": "#17222b", "halo_color": "#f7f4ea", "halo_width": 1.25, "font": "display", "size": 1.05},
            },
            "lighting": {"darkness": .28, "shade": "#1b2734"},
        }},
        "object_style": {"stroke": "#27343a", "fill": "#d4c4a4", "width_scale": 1.15,
                         "shadow": .08, "shadow_blur": 1, "shadow_x": 1,
                         "shadow_y": 1, "shadow_color": "#1b2734"},
    },
)
def _direction(identifier, label, note, best_for, swatches, settlement, world, local, objects):
    """One art direction, its scene and object styles written out flat."""
    return {"id": identifier, "label": label, "note": note, "best_for": best_for,
            "swatches": swatches, "settlement": {"colors": settlement},
            "world": world, "local": local, "object_style": objects}


def _local(background, grid_ink, opacity, caption, halo, darkness, shade, style):
    """A direction's local scene: its paper, grid, caption lettering and dark."""
    return {"detail": 0, "appearance": {
        "map_style": style, "filter": "none",
        "scene": {"background": background, "color": grid_ink, "opacity": opacity, "grid": "square"},
        "layer_styles": {
            "captions": {"color": caption, "halo_color": halo, "halo_width": 1.1, "font": "display", "size": 1.05},
        },
        "lighting": {"darkness": darkness, "shade": shade},
    }}


def _furniture(ink, halo, font, compass, scale_bar, cartouche, legend, border, inset):
    """The six pieces of furniture in one ink, each in the direction's design."""
    pieces = {"compass": compass, "scale_bar": scale_bar, "cartouche": cartouche,
              "legend": legend, "border": border, "inset": inset}
    out = {}
    for layer, design in pieces.items():
        out[layer] = {"color": ink, "halo_color": halo, "design": design}
        if layer in ("compass", "scale_bar", "legend"):
            out[layer]["font"] = font
    out["compass"]["halo_width"] = out["scale_bar"]["halo_width"] = 1
    return out


# Five more complete looks, each a print tradition the first three do not
# cover. Each sets its own ground (world/map_appearance.py MAP_STYLES of the
# same name, or Night atlas's), its coast and water treatment, rivers, roads,
# borders, lettering, paper and the design of every piece of furniture, so
# one choice makes a whole map.
ART_DIRECTIONS += (
    # Cut in one block and printed in black with one red: heavy coasts with
    # the water lines gouged round them, relief in close black contours, the
    # roads and towns in the second colour.
    _direction(
        "woodcut", "Woodcut print",
        "Bold black linework cut round every coast, hatched relief and a second colour, red, for roads and towns.",
        "Chronicles, broadsheets, prophecies and old-world handouts",
        ["#d4d6cc", "#2a2420", "#efe3c6", "#b2361f", "#1b1714"],
        {"paper": "#f1e6cc", "land": "#efe3c6", "water": "#cfd1c8", "road": "#b2361f", "roof": "#b9a68a", "ink": "#1b1714"},
        {"detail": .15, "appearance": {
            "map_style": "woodcut", "filter": "none", "ocean_bands": 0, "stamp_style": "line_art",
            "label_layout": {"density": "spacious"},
            "layer_styles": {
                # The relief is engraved (world/map_print_looks.py), so its
                # layer is ink at full strength, not a shade to be muted.
                "relief": {"opacity": 1}, "biomes": {"opacity": .08},
                "coastline": {"color": "#1b1714", "opacity": 1, "width": 1.35,
                              "coast_style": "water_lines", "lines": 3, "spacing": 1.2, "fade": .7},
                "rivers": {"color": "#2a2420", "width": .8}, "roads": {"color": "#b2361f", "width": 1.15},
                "sea_lanes": {"color": "#2a2420", "width": .8},
                "borders": {"color": "#1b1714", "width": 1.2, "dash": "dash_dot"},
                "contours": {"color": "#2a2420", "opacity": .62, "width": .95},
                "graticule": {"color": "#2a2420", "opacity": .35, "width": .8},
                "labels": {"color": "#1b1714", "halo_color": "#f1e6cc", "halo_width": 1.2, "font": "display", "size": 1.4,
                           "water_color": "#1b1714"},
                "captions": {"color": "#1b1714", "halo_color": "#f1e6cc", "halo_width": 1.2, "font": "display", "size": 1.2},
                "settlements": {"color": "#b2361f", "size": 1, "symbol": "square"},
                "landmarks": {"color": "#1b1714", "size": 1.05, "symbol": "triangle"},
                "mountains": {"size": 1.05, "density": .9}, "forests": {"size": .95, "density": .85},
                **_furniture("#1b1714", "#f1e6cc", "display", "star", "blocks", "shield", "box", "double", "globe"),
                "paper": {"design": "woodgrain", "opacity": .3, "color": "#2a2420"},
                "vignette": {"opacity": 0},
            },
        }},
        _local("#f1e6cc", "#1b1714", .4, "#1b1714", "#f1e6cc", .3, "#1b1714", "woodcut"),
        {"stroke": "#1b1714", "fill": "#efe3c6", "width_scale": 1.35,
         "shadow": 0, "shadow_blur": 0, "shadow_x": 0, "shadow_y": 0, "shadow_color": "#1b1714"},
    ),
    # Transparent washes on rough paper: a soft wet edge round each coast,
    # realms as bands of colour bled inside their borders, the names in a
    # light italic hand.
    _direction(
        "watercolour", "Watercolour wash",
        "Soft washes that pale towards the shore, wet-edged coasts, pigment granulating in the paper and light hand lettering.",
        "Travel journals, storybook maps, gifts and illustrated novels",
        ["#5d91bd", "#a9cddf", "#b9d69c", "#e9c995", "#5b4636"],
        {"paper": "#fbf7ee", "land": "#e3dca2", "water": "#8fbad5", "road": "#a06a45", "roof": "#c98b6c", "ink": "#5b4636"},
        {"detail": .3, "appearance": {
            "map_style": "watercolour", "filter": "none", "ocean_bands": 0, "stamp_style": "painted",
            "label_layout": {"density": "balanced"},
            "layer_styles": {
                # The washes are the land (world/map_print_looks.py): opaque,
                # with their own indigo shadows and paper lights, and no
                # inked coast -- the sea's pooled edge draws the shore.
                "relief": {"opacity": .12}, "biomes": {"opacity": 1},
                "coastline": {"color": "#4f7fa8", "opacity": 0, "width": .6},
                "rivers": {"color": "#56699a", "width": .6}, "roads": {"color": "#8a5f43", "width": .6},
                "sea_lanes": {"color": "#7a9bb5", "width": .55},
                "borders": {"color": "#b0607a", "width": .5, "dash": "dotted", "tint": 3, "tint_opacity": .26},
                "contours": {"color": "#a58a6a", "opacity": .25, "width": .6},
                "graticule": {"color": "#8aa4b8", "opacity": .3, "width": .6},
                "labels": {"color": "#4a3a2c", "halo_color": "#fbf7ee", "halo_width": .9, "font": "italic", "size": 1.05,
                           "water_color": "#2f5f88"},
                "captions": {"color": "#4a3a2c", "halo_color": "#fbf7ee", "halo_width": .9, "font": "italic", "size": 1.2},
                "settlements": {"color": "#7a4a35", "size": .75, "symbol": "circle"},
                "landmarks": {"color": "#a0506a", "size": .9, "symbol": "star"},
                "mountains": {"size": 1.05, "density": .7}, "forests": {"size": 1.05, "density": .55},
                **_furniture("#5b4636", "#fbf7ee", "italic", "sixteen", "line", "scroll", "plain", "corners", "globe"),
                "paper": {"design": "cold_press", "opacity": .7, "color": "#7a6a58"},
                "vignette": {"opacity": .15},
            },
        }},
        _local("#fbf7ee", "#8a7a68", .22, "#4a3a2c", "#fbf7ee", .26, "#2f3f55", "watercolour"),
        {"stroke": "#5b4636", "fill": "#e9d8b8", "width_scale": .8,
         "shadow": .12, "shadow_blur": 4, "shadow_x": 1, "shadow_y": 2, "shadow_color": "#5b4636"},
    ),
    # A Catalan sea chart: one vellum for land and sea, the coast inked with
    # its run of capes, a wind rose casting its rhumb web, land names in
    # black and the waters' in red.
    _direction(
        "portolan", "Medieval portolan",
        "Vellum land and sea, an inked coast, a wind rose casting rhumb lines in black, green and red, and red and black lettering.",
        "Sea kingdoms, trade routes, island chains and ancient charts",
        ["#e4dbbd", "#5f7f86", "#e8d4a6", "#a8321e", "#2b211a"],
        {"paper": "#efe3c8", "land": "#e8d4a6", "water": "#d9cfae", "road": "#8a5a32", "roof": "#a8321e", "ink": "#2b211a"},
        {"detail": .1, "appearance": {
            "map_style": "portolan", "filter": "none", "ocean_bands": 0, "stamp_style": "line_art",
            "label_layout": {"density": "spacious"},
            "layer_styles": {
                "relief": {"opacity": .1}, "biomes": {"opacity": .1},
                "coastline": {"color": "#2b211a", "opacity": .95, "width": 1.25},
                "rivers": {"color": "#3f6f86", "width": .75}, "roads": {"color": "#8a5a32", "width": .75},
                "sea_lanes": {"color": "#34704a", "width": .8},
                "borders": {"color": "#a8321e", "width": .8, "dash": "dotted"},
                "contours": {"color": "#8c714e", "opacity": .2, "width": .6},
                "graticule": {"color": "#8c714e", "opacity": .25, "width": .6},
                "labels": {"color": "#2b211a", "halo_color": "#efe3c8", "halo_width": .8, "font": "display", "size": 1,
                           "water_color": "#a8321e"},
                "captions": {"color": "#a8321e", "halo_color": "#efe3c8", "halo_width": .8, "font": "display", "size": 1.15},
                "settlements": {"color": "#a8321e", "size": .85, "symbol": "circle"},
                "landmarks": {"color": "#2b211a", "size": .95, "symbol": "star"},
                # The interior left nearly blank: a few hills, no forests.
                "mountains": {"size": .85, "density": .3}, "forests": {"size": .85, "density": .25, "opacity": 0},
                **_furniture("#2b211a", "#efe3c8", "display", "wind_rose", "ticks", "scroll", "engraved", "double", "world"),
                "paper": {"design": "parchment", "opacity": .7, "color": "#6f5232"},
                "vignette": {"opacity": .55},
            },
        }},
        _local("#efe3c8", "#6f5232", .3, "#a8321e", "#efe3c8", .25, "#3a2c20", "portolan"),
        {"stroke": "#2b211a", "fill": "#e8d4a6", "width_scale": .8,
         "shadow": .06, "shadow_blur": 1, "shadow_x": 1, "shadow_y": 1, "shadow_color": "#2b211a"},
    ),
    # A hydrographer's chart: buff land, deep water white and the shallows
    # blue in stepped depth bands, a ruled graticule, and magenta -- a
    # chart's colour for what a pilot must see -- on the rose and sea lanes.
    _direction(
        "admiralty", "Admiralty chart",
        "Buff land, white deep water over stepped blue shallows, a ruled graticule and magenta for the compass rose and sea lanes.",
        "Coasts, harbours, naval campaigns and voyages",
        ["#fbfcfb", "#94c7e0", "#e6d49f", "#a3307a", "#1c2328"],
        {"paper": "#f6f1e3", "land": "#e6d49f", "water": "#acd4e7", "road": "#8a6a45", "roof": "#9a8f80", "ink": "#1c2328"},
        {"detail": 0, "appearance": {
            "map_style": "admiralty", "filter": "none", "ocean_bands": 6, "stamp_style": "drawn",
            "label_layout": {"density": "balanced"},
            "layer_styles": {
                # Plain buff land: no cover tint, and hachures for relief
                # (world/map_print_looks.py) in place of shading and peaks.
                "relief": {"opacity": 1}, "biomes": {"opacity": 0},
                "coastline": {"color": "#1c2328", "opacity": 1, "width": 1.05},
                "rivers": {"color": "#3c6f93", "width": .9}, "roads": {"color": "#8a6a45", "width": .8},
                "sea_lanes": {"color": "#a3307a", "width": .9},
                "borders": {"color": "#a3307a", "width": .85, "dash": "dashed"},
                "contours": {"color": "#8a7550", "opacity": .35, "width": .6},
                "graticule": {"color": "#1c2328", "opacity": .38, "width": .6},
                "labels": {"color": "#1c2328", "halo_color": "#f6f1e3", "halo_width": 1, "font": "serif", "size": 1,
                           "water_color": "#24435a"},
                "captions": {"color": "#1c2328", "halo_color": "#f6f1e3", "halo_width": 1, "font": "serif", "size": 1.1},
                "settlements": {"color": "#1c2328", "size": .85, "symbol": "circle"},
                "landmarks": {"color": "#a3307a", "size": .95, "symbol": "star"},
                "mountains": {"size": .85, "density": .5, "opacity": 0}, "forests": {"size": .8, "density": .5, "opacity": 0},
                **_furniture("#1c2328", "#f6f1e3", "serif", "nautical", "ticks", "atlas", "plain", "atlas", "world"),
                # Magenta is a chart's colour for what a pilot must see; the
                # rose carries its magnetic ring and variation.
                "compass": {"color": "#a3307a", "halo_color": "#f6f1e3", "halo_width": 1, "font": "serif", "design": "chart"},
                "paper": {"design": "grain", "opacity": .15, "color": "#5a6a72"},
                "vignette": {"opacity": 0},
            },
        }},
        _local("#f6f1e3", "#3c6f93", .32, "#1c2328", "#f6f1e3", .24, "#1c2836", "admiralty"),
        {"stroke": "#1c2328", "fill": "#e6d49f", "width_scale": .9,
         "shadow": 0, "shadow_blur": 0, "shadow_x": 0, "shadow_y": 0, "shadow_color": "#1c2328"},
    ),
    # A map for a dark room: slate land on near-black water, coasts that
    # glow with their water lines, roads like lamp-lit streets, towns as
    # points of gold light and pale names on dark halos.
    _direction(
        "night", "Night atlas",
        "Slate land on near-black water, glowing coasts and rivers, towns as points of gold light and pale names on dark halos.",
        "Screens, streams, dark rooms, the underworld and night scenes",
        ["#0d1117", "#6fd6e6", "#43474f", "#ffd36b", "#eae6da"],
        {"paper": "#141a22", "land": "#3b3f47", "water": "#1d2631", "road": "#d9a548", "roof": "#565a62", "ink": "#eae6da"},
        {"detail": .2, "appearance": {
            "map_style": "night", "filter": "none", "ocean_bands": 0, "stamp_style": "drawn",
            "label_layout": {"density": "balanced"},
            "layer_styles": {
                "relief": {"opacity": .32}, "biomes": {"opacity": .5},
                "coastline": {"color": "#6fd6e6", "opacity": .85, "width": .9,
                              "coast_style": "water_lines", "lines": 3, "spacing": 1.2, "fade": .55},
                "rivers": {"color": "#4fb3d9", "width": .95}, "roads": {"color": "#d9a548", "width": .85},
                "sea_lanes": {"color": "#5d7f9a", "width": .7},
                "borders": {"color": "#c77dba", "width": .85, "dash": "dashed"},
                "contours": {"color": "#7a8290", "opacity": .25, "width": .6},
                "graticule": {"color": "#5d6b7a", "opacity": .35, "width": .6},
                "labels": {"color": "#eae6da", "halo_color": "#0d1117", "halo_width": 1.1, "font": "serif", "size": 1,
                           "water_color": "#8ccbe0"},
                "captions": {"color": "#f3efe2", "halo_color": "#0d1117", "halo_width": 1.1, "font": "display", "size": 1.1},
                "settlements": {"color": "#ffd36b", "size": 1.05, "symbol": "circle"},
                "landmarks": {"color": "#ff9f6b", "size": 1.05, "symbol": "star"},
                "mountains": {"size": 1, "density": .9}, "forests": {"size": .95, "density": .85},
                **_furniture("#d8d4c8", "#0d1117", "display", "star", "line", "atlas", "box", "single", "globe"),
                "paper": {"design": "grain", "opacity": .2, "color": "#000000"},
                "vignette": {"opacity": .6},
            },
        }},
        _local("#141a22", "#5d6b7a", .38, "#eae6da", "#0d1117", .5, "#05070a", "night"),
        {"stroke": "#d8d4c8", "fill": "#2e3238", "width_scale": 1,
         "shadow": .3, "shadow_blur": 4, "shadow_x": 0, "shadow_y": 0, "shadow_color": "#000000"},
    ),
)

# A look may offer its colours another way, chosen in the art direction
# panel (web/render-art-directions.js): a variant's appearance is laid over
# its direction's. The Admiralty chart's second is the chart a navigator
# reads by night -- navy water, cyan linework and pale names -- with the land
# still hachured and the soundings printed (world/map_print_looks.py reads
# the dark sea and inks them pale).
_CHART_NIGHT_INK, _CHART_NIGHT_HALO = "#bfeaf2", "#0b1a2c"
DIRECTION_VARIANTS = {
    "admiralty": {
        "navy": {"label": "Cyan on navy", "swatches": ["#0b2038", "#24507a", "#2f4250", "#e070c0", "#7fe3f0"],
                 "world": {"appearance": {
                     "custom_ramp": {
                         "land": [[0.0, "#2c3c48"], [600.0, "#324452"], [2000.0, "#3b4e5c"],
                                  [5000.0, "#4a5d6b"], [9000.0, "#5a6c78"]],
                         "sea": [[-11000.0, "#071729"], [-3000.0, "#0a1d33"], [-500.0, "#10294a"],
                                 [-120.0, "#173a5e"], [-30.0, "#1f4a72"], [0.0, "#285a84"]]},
                     "layer_styles": {
                         "relief": {"color": "#7fd0e0"},
                         "coastline": {"color": "#7fe3f0"}, "rivers": {"color": "#5cc8e6"},
                         "lakes": {"color": "#2a5f8a"},
                         "roads": {"color": "#8aa4b4"}, "sea_lanes": {"color": "#e070c0"},
                         "borders": {"color": "#e070c0"}, "contours": {"color": "#4f8fa0"},
                         "graticule": {"color": "#5fb8c8"},
                         "labels": {"color": _CHART_NIGHT_INK, "halo_color": _CHART_NIGHT_HALO,
                                    "water_color": "#7fe3f0"},
                         "captions": {"color": _CHART_NIGHT_INK, "halo_color": _CHART_NIGHT_HALO},
                         "settlements": {"color": _CHART_NIGHT_INK}, "landmarks": {"color": "#e070c0"},
                         **{layer: {"color": "#7fe3f0", "halo_color": _CHART_NIGHT_HALO}
                            for layer in ("scale_bar", "cartouche", "legend", "inset")},
                         "border": {"color": "#4f9fb0", "halo_color": _CHART_NIGHT_HALO},
                         "compass": {"color": "#e070c0", "halo_color": _CHART_NIGHT_HALO},
                         "paper": {"design": "grain", "opacity": .12, "color": "#000000"},
                     },
                 }}},
    },
}
for _row in ART_DIRECTIONS:
    if _row["id"] in DIRECTION_VARIANTS:
        _row["variants"] = DIRECTION_VARIANTS[_row["id"]]
del _row

ART_DIRECTION_IDS = tuple(item["id"] for item in ART_DIRECTIONS)

# The six briefs are a durable review contract, not generated artwork.  Each
# starts from the author's current composition, enables the ingredients a
# reviewer must be able to judge, and coordinates them with one visual
# direction.  Objects, captions, assets and saved-world fields remain owned by
# their existing document.
SHOWCASE_BRIEFS = (
    {
        "id": "continent", "label": "Continental adventure atlas",
        "context": "world", "recommended_direction": "adventure",
        "goal": "Explain a whole continent at a glance while preserving routes, names and measured terrain.",
        "base": "full",
        "layers": ["ocean", "land", "biomes", "relief", "lakes", "rivers",
                   "coastline", "mountains", "forests", "roads", "sea_lanes",
                   "settlements", "landmarks", "labels", "captions",
                   "scale_bar", "compass", "vignette"],
        "checklist": [
            "Landform and biome structure reads before decoration.",
            "Major routes, settlements and names remain legible at fit-to-window size.",
            "Map furniture and illustration feel like one intentional visual language.",
        ],
    },
    {
        "id": "coastal-region", "label": "Coastal region and journey",
        "context": "world", "recommended_direction": "engraved",
        "goal": "Make shore, relief, rivers and travel choices clear enough to plan a regional journey.",
        "base": "full",
        "layers": ["ocean", "land", "biomes", "relief", "lakes", "rivers",
                   "coastline", "contours", "roads", "sea_lanes", "borders",
                   "settlements", "landmarks", "labels", "captions",
                   "scale_bar", "compass", "vignette"],
        "checklist": [
            "Coast, waterways and high ground explain movement through the region.",
            "Land and sea routes remain distinct from borders and contour lines.",
            "Labels identify useful destinations without hiding geographic decisions.",
        ],
    },
    {
        "id": "port-city", "label": "Port city district plan",
        "context": "local", "recommended_direction": "tabletop",
        "goal": "Show a playable waterfront district with obvious access, neighbourhood structure and water edge.",
        "base": "full", "layers": ["scene", "objects", "lighting", "scene_grid", "captions"],
        "scene": {"canvas": "landscape", "grid": "square", "columns": 40,
                  "cell_size": 5, "unit": "m", "space": "local"},
        "starter_light": {"name": "Harbour dusk", "x": 68, "y": 38,
                          "radius": 32, "intensity": .68, "softness": .82,
                          "color": "#ffd58a"},
        "checklist": [
            "Waterfront, streets and district entrances are immediately understandable.",
            "Buildings and landmarks form navigable neighbourhoods instead of visual noise.",
            "Grid, labels and lighting support play without obscuring the map art.",
        ],
    },
    {
        "id": "wilderness-camp", "label": "Wilderness camp encounter",
        "context": "local", "recommended_direction": "adventure",
        "goal": "Create a readable outdoor encounter with cover, paths, camp activity and surrounding terrain.",
        "base": "full", "layers": ["scene", "objects", "lighting", "scene_grid", "captions"],
        "scene": {"canvas": "landscape", "grid": "square", "columns": 28,
                  "cell_size": 5, "unit": "ft", "space": "local"},
        "starter_light": {"name": "Campfire", "x": 52, "y": 54,
                          "radius": 19, "intensity": .92, "softness": .72,
                          "color": "#ffbd62"},
        "checklist": [
            "Approaches, cover and open ground create useful encounter choices.",
            "Vegetation and props vary naturally while preserving a clear camp centre.",
            "Grid and atmosphere stay readable around the darkest terrain and objects.",
        ],
    },
    {
        "id": "tavern", "label": "Tavern interior",
        "context": "local", "recommended_direction": "tabletop",
        "goal": "Lay out a warm, playable interior with clear rooms, doors, furnishings and circulation.",
        "base": "full", "layers": ["scene", "objects", "lighting", "scene_grid", "captions"],
        "scene": {"canvas": "landscape", "grid": "square", "columns": 24,
                  "cell_size": 5, "unit": "ft", "space": "local"},
        "starter_light": {"name": "Hearth", "x": 70, "y": 44,
                          "radius": 27, "intensity": .88, "softness": .78,
                          "color": "#ffd08a"},
        "checklist": [
            "Walls, doors and room purposes read before small furnishings.",
            "Furniture leaves believable movement and encounter space.",
            "Warm lighting adds mood while doorways, grid cells and labels remain clear.",
        ],
    },
    {
        "id": "ruin", "label": "Explorable ruin",
        "context": "local", "recommended_direction": "engraved",
        "goal": "Present broken structure, hazards and multiple routes as a legible exploration map.",
        "base": "full", "layers": ["scene", "objects", "lighting", "scene_grid", "captions"],
        "scene": {"canvas": "square", "grid": "square", "columns": 30,
                  "cell_size": 5, "unit": "ft", "space": "local"},
        "starter_light": {"name": "Moon breach", "x": 35, "y": 30,
                          "radius": 30, "intensity": .72, "softness": .86,
                          "color": "#c9dbff"},
        "checklist": [
            "Intact and collapsed structure are distinguishable without a legend.",
            "Routes, hazards and points of interest support more than one approach.",
            "Texture and darkness create age without swallowing grid or geometry.",
        ],
    },
)
SHOWCASE_BRIEF_IDS = tuple(item["id"] for item in SHOWCASE_BRIEFS)
SHOWCASE_REVIEW_CRITERIA = ("readability", "coherence", "usefulness")
SHOWCASE_CORRECTION_AREAS = (
    {
        "id": "composition", "label": "Composition and visual hierarchy",
        "note": "Map balance, focal order, spacing or the relationship between major parts.",
    },
    {
        "id": "artwork", "label": "Artwork and map assets",
        "note": "Symbols, buildings, terrain marks, props or other illustrated assets.",
    },
    {
        "id": "painting", "label": "Painting, texture and colour",
        "note": "Surface treatment, palette, atmosphere, contrast or visual noise.",
    },
    {
        "id": "lettering", "label": "Labels and typography",
        "note": "Text hierarchy, placement, readability, paths or type choices.",
    },
    {
        "id": "isometric", "label": "Perspective and isometric depth",
        "note": "Depth, projection, elevation cues or three-dimensional structure.",
    },
    {
        "id": "table", "label": "Grid and table usability",
        "note": "Movement, encounter choices, scale, visibility or play at the table.",
    },
)
SHOWCASE_CORRECTION_AREA_IDS = tuple(item["id"] for item in SHOWCASE_CORRECTION_AREAS)

#: The coastline's and realm borders' line looks, by layer and style key. A
#: choice lists its options, first the one a sheet draws when the key is
#: absent; a number is (low, high, step, default). An absent key draws the
#: line every sheet drew before these existed, so nothing saved moves.
LINE_STYLES = {
    "coastline": {
        "coast_style": (("plain", "Plain line"), ("water_lines", "Water lines"),
                        ("hatched", "Hatched shore")),
        # How many water lines follow the coast out, or how deep the hatching runs.
        "lines": (1, 8, 1, 4),
        # Their distance apart, as a multiple of the usual.
        "spacing": (.5, 4, .1, 1),
        # Each water line's strength against the one inside it.
        "fade": (.2, 1, .05, .7),
    },
    "borders": {
        "dash": (("solid", "Solid"), ("dashed", "Dashed"), ("dotted", "Dotted"),
                 ("dash_dot", "Dash and dot"), ("double", "Double line")),
        # A band of each realm's own colour along the inside of its border;
        # 0 draws none.
        "tint": (0, 4, .25, 0),
        "tint_opacity": (0, 1, .05, .45),
    },
}


def line_style_catalog():
    """LINE_STYLES as the Render Studio catalogue sends it to the page."""
    out = {}
    for layer, keys in LINE_STYLES.items():
        out[layer] = {}
        for key, spec in keys.items():
            if isinstance(spec[0], tuple):
                out[layer][key] = {"choices": [{"id": value, "label": label} for value, label in spec]}
            else:
                low, high, step, default = spec
                out[layer][key] = {"min": low, "max": high, "step": step, "default": default}
    return out


def line_style(plan, layer, key):
    """One line-style key of a layer, or the value that draws today's line."""
    spec = LINE_STYLES[layer][key]
    value = style(plan, layer).get(key)
    if value is None:
        return spec[0][0] if isinstance(spec[0], tuple) else spec[3]
    return value


def _clean_line_style(layer, spec, clean):
    """Check the line-look keys of a coastline or borders style into ``clean``."""
    allowed = LINE_STYLES.get(layer, {})
    for key in set(spec) & {name for keys in LINE_STYLES.values() for name in keys}:
        if key not in allowed:
            raise ValueError(f"the {layer} layer has no {key} option")
        rule = allowed[key]
        if isinstance(rule[0], tuple):
            if spec[key] not in [value for value, _ in rule]:
                raise ValueError(f"invalid {layer} {key}")
            clean[key] = spec[key]
        else:
            clean[key] = _number(spec[key], rule[0], rule[1], f"{layer} {key}")
            if rule[2] == 1:
                if clean[key] != int(clean[key]):
                    raise ValueError(f"{layer} {key} must be a whole number")
                clean[key] = int(clean[key])

DEFAULTS = {
    "art_direction": "custom", "map_style": "world", "filter": "none", "ocean_bands": 0,
    "contour_interval": 500, "graticule_step": 30, "scale_unit": "km",
    # Cast shadow and sky openness over the hillshade. Off by default: it
    # changes every existing sheet's relief, and a saved render must not move
    # because the renderer learned something new.
    "relief_depth": "off", "relief_depth_strength": 1.0,
    "settlement_density": 1,
    # How the Illustrated artwork's stamps are made: "drawn" (inked glyphs)
    # or "painted" (world/map_painted_stamps.py). Applies to the mountains
    # and forests layers and to the painting brushes' stamps.
    "stamp_style": "drawn",
    # One of the author's own symbol packs (world/symbol_packs.py) drawing
    # the mountains and forests where it has pictures; None draws the
    # stamp style's own. A pack this computer lacks draws the stamp style.
    "symbol_pack": None,
    # The author's own land and sea colours by height; None uses the palette.
    "custom_ramp": None,
    # A saved realm palette id (world/colour_ramps.py), "default" for the
    # built-in tints, or None to follow the world's active realm palette.
    "realm_palette": None,
    # `landmark_styles` styles one saved wonder, pass or story pin by its id.
    # `division_styles` does the same for one saved described region or one
    # political division, and adds the fill an area needs: a point marker has
    # no interior to colour.
    "landmark_styles": {}, "division_styles": {}, "layer_styles": {}, "page_labels": [], "label_edits": {"world": "", "items": []},
    "label_layout": {"density": "balanced"}, "objects": [], "assets": [], "scene": {},
    "reference": None, "showcase_review": None,
    # Further reference images, drawn above `reference` in order; empty
    # until an author adds a second one (`world/map_reference.py`).
    "extra_references": [],
    "lighting": {"enabled": False, "darkness": .45, "shade": "#172033", "lights": []},
    # The sun a local scene's own heights stand in, as opposed to the lamps in
    # `lighting`. Off by default, and with no shape given a height it would
    # draw nothing anyway. Written out in full, like `lighting` beside it: the
    # browser reads these defaults straight into its composition snapshot, and
    # a default that is not already the cleaned shape makes every sheet read as
    # unsaved the moment Render Studio opens it.
    "scene_sun": {"enabled": False, "azimuth": 315.0, "altitude": 40.0,
                  "strength": .7, "quality": "full", "shade": "#1b1a17"},
    "object_layers": [{"id": "base", "name": "Base", "visible": True, "locked": False,
                       "opacity": 1, "blend": "normal", "masks": [], "level": 0}],
    # Hide and Lock set on a whole artwork group, by group id; empty until
    # an author sets one.
    "object_groups": {},
    # Saved clipping masks objects and groups are cut to (`world/map_clips.py`).
    "clip_masks": [],
    # Brush, eraser and stamp strokes on the drawing layers (map_painting);
    # empty until an author paints.
    "painting": [],
    # Copies of saved library structures that stay linked to them
    # (`world/structure_links.py`); empty until one is placed linked.
    "structure_links": [],
}


def clean_showcase_review(value):
    """Validate the small quality record retained with a reviewed render."""
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError("invalid showcase review")
    version = value.get("version")
    keys = {"version", "brief", "direction", "verdict", "ratings", "notes"}
    if version == 2:
        keys.add("correction_area")
    if set(value) != keys or version not in (1, 2):
        raise ValueError("invalid showcase review")
    if value.get("brief") not in SHOWCASE_BRIEF_IDS:
        raise ValueError("unknown showcase brief")
    if value.get("direction") not in ART_DIRECTION_IDS:
        raise ValueError("unknown showcase art direction")
    if value.get("verdict") not in ("ready", "needs-work"):
        raise ValueError("unknown showcase verdict")
    ratings = value.get("ratings")
    if not isinstance(ratings, dict) or set(ratings) != set(SHOWCASE_REVIEW_CRITERIA):
        raise ValueError("showcase review needs all three ratings")
    clean_ratings = {}
    for criterion in SHOWCASE_REVIEW_CRITERIA:
        rating = ratings[criterion]
        if isinstance(rating, bool) or not isinstance(rating, int) or not 1 <= rating <= 5:
            raise ValueError("showcase ratings must be whole numbers from 1 to 5")
        clean_ratings[criterion] = rating
    notes = value.get("notes")
    if (not isinstance(notes, str) or not notes.strip() or len(notes) > 1200
            or any(ord(character) < 32 and character not in "\n\t" for character in notes)):
        raise ValueError("showcase correction notes must contain 1–1200 printable characters")
    if version == 2 and value.get("correction_area") not in SHOWCASE_CORRECTION_AREA_IDS:
        raise ValueError("choose the main showcase correction area")
    return {"version": version, "brief": value["brief"],
            "direction": value["direction"], "verdict": value["verdict"],
            "ratings": clean_ratings, "notes": notes.strip(),
            **({"correction_area": value["correction_area"]} if version == 2 else {})}


def _recipe(identifier, label, note, layers, **appearance):
    return {"id": identifier, "label": label, "note": note,
            "base": "full", "layers": layers.split(), "appearance": appearance}


RECIPES = (
    _recipe("physical", "Physical atlas", "Shaded terrain with names and measured map furniture.",
            "ocean land relief lakes rivers coastline settlements labels scale_bar compass",
            layer_styles={"compass": {"design": "sixteen"}}),
    _recipe("political", "Pastel kingdoms", "Realm territories over pale land and banded blue seas.",
            "ocean land realms lakes rivers coastline borders settlements labels scale_bar",
            map_style="fantasy", ocean_bands=7,
            layer_styles={"realms": {"opacity": .72}, "land": {"color": "#f2eddb"},
                          "coastline": {"opacity": .65, "width": .75}}),
    _recipe("heightmap", "Banded heightmap", "Bright elevation tints, sea-depth bands and contours.",
            "ocean land lakes rivers contours coastline scale_bar",
            map_style="fantasy", ocean_bands=8),
    _recipe("biomes", "Biome atlas", "Land-cover colors with hydrology and settlement symbols.",
            "ocean land biomes lakes rivers coastline settlements labels scale_bar"),
    _recipe("antique", "Antique parchment", "Warm paper, brown contours, muted water and a compass rose.",
            "ocean land contours lakes rivers coastline settlements labels border compass scale_bar paper vignette",
            map_style="paper", ocean_bands=5,
            layer_styles={"land": {"color": "#eee0bb"}, "paper": {"design": "parchment", "opacity": .6},
                          "compass": {"design": "fleur", "color": "#4b3927", "halo_color": "#eee0bb"},
                          "scale_bar": {"design": "blocks", "color": "#4b3927", "halo_color": "#eee0bb"},
                          "border": {"design": "double", "color": "#4b3927", "halo_color": "#eee0bb"}, "contours": {"color": "#8c714e", "opacity": .45},
                          "coastline": {"color": "#604c35", "width": .75}, "labels": {"color": "#463923", "halo_color": "#eee0bb", "water_color": "#45605f"},
                          "rivers": {"color": "#687f82"}}),
    _recipe("blueprint", "Survey blueprint", "Midnight paper with pale contours, coordinates and names.",
            "ocean land contours coastline graticule settlements labels scale_bar compass",
            map_style="blueprint",
            layer_styles={"coastline": {"color": "#d3e9f0"}, "contours": {"color": "#8ebacb"},
                          "graticule": {"color": "#9bbdcc"}, "labels": {"color": "#dbeef5", "halo_color": "#193752", "water_color": "#a9d3e4"},
                          "settlements": {"color": "#dbeef5"},
                          "scale_bar": {"color": "#dbeef5", "halo_color": "#193752", "design": "ticks"},
                          "compass": {"color": "#dbeef5", "halo_color": "#193752", "design": "nautical"}}),
    _recipe("print", "Print outline", "White paper and crisp black coast, river and contour strokes.",
            "ocean land contours rivers coastline labels scale_bar",
            filter="grayscale", layer_styles={"ocean": {"color": "#ffffff"},
                "land": {"color": "#ffffff"}, "contours": {"opacity": .3}}),
    _recipe("illustrated", "Illustrated realm", "Painted land, hand-drawn mountains, forests and mist over luminous water.",
            "ocean paint relief lakes rivers coastline mountains forests clouds settlements labels scale_bar compass vignette",
            map_style="illustrated",
            layer_styles={"relief": {"opacity": .28}, "coastline": {"color": "#2a6f7a", "opacity": .35, "width": .75},
                          "labels": {"color": "#2b2a24", "halo_color": "#f1ecd6", "water_color": "#1d5670"},
                          "settlements": {"color": "#4a2f24", "size": .7}, "vignette": {"opacity": .7}}),
    _recipe("landmass", "Pure landmass", "A clean silhouette to trace or paint over.",
            "ocean land coastline", layer_styles={"land": {"color": "#f7f4e8"},
                                                     "ocean": {"color": "#a8c7d6"}}),
)


def _number(value, low, high, label):
    try:
        result = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{label} must be a number") from None
    if not math.isfinite(result) or not low <= result <= high:
        raise ValueError(f"{label} must be between {low} and {high}")
    return result


def clean_appearance(value, layer_ids):
    from .map_appearance import MAP_STYLES
    if value is None:
        value = {}
    if not isinstance(value, dict):
        raise ValueError("appearance must be an object")
    unknown = set(value) - set(DEFAULTS)
    if unknown:
        raise ValueError(f"unknown appearance options: {', '.join(sorted(unknown))}")
    result = {**DEFAULTS, **value}
    if result["art_direction"] not in ("custom", *ART_DIRECTION_IDS):
        raise ValueError("unknown art direction")
    if result["map_style"] not in ("world", *MAP_STYLES):
        raise ValueError("unknown map style")
    if result["filter"] not in FILTERS:
        raise ValueError("unknown map filter")
    if result["scale_unit"] not in ("km", "mi", "nmi"):
        raise ValueError("unknown scale unit")
    from .map_painted_stamps import clean_style as clean_stamp_style
    result["stamp_style"] = clean_stamp_style(result["stamp_style"])
    if result["symbol_pack"] is not None:
        from .symbol_packs import PACK_ID
        if not isinstance(result["symbol_pack"], str) or not PACK_ID.fullmatch(result["symbol_pack"]):
            raise ValueError("unknown symbol pack")
    from .relief_depth import QUALITY as RELIEF_DEPTH_QUALITY
    if result["relief_depth"] not in RELIEF_DEPTH_QUALITY:
        raise ValueError("unknown relief depth")
    result["relief_depth_strength"] = _number(
        result["relief_depth_strength"], 0.0, 1.0, "relief_depth_strength")
    for key, low, high in (("ocean_bands", 0, 24), ("contour_interval", 100, 5000),
                           ("graticule_step", 5, 90), ("settlement_density", .25, 2)):
        result[key] = _number(result[key], low, high, key)
    if result["ocean_bands"] != int(result["ocean_bands"]):
        raise ValueError("ocean_bands must be a whole number")
    from .map_appearance import clean_custom_ramp
    result["custom_ramp"] = clean_custom_ramp(result["custom_ramp"])
    if result["realm_palette"] is not None:
        from .colour_ramps import clean_realm_palette_id
        cleaned_pal = clean_realm_palette_id(result["realm_palette"])
        result["realm_palette"] = cleaned_pal or None
    styles = result["layer_styles"]
    if not isinstance(styles, dict) or set(styles) - set(layer_ids):
        raise ValueError("layer_styles must name known layers")
    result["layer_styles"] = {}
    for layer, spec in styles.items():
        from .map_furniture import FURNITURE_KEYS, clean_style as clean_furniture
        line_keys = {name for keys in LINE_STYLES.values() for name in keys}
        if not isinstance(spec, dict) or set(spec) - {"opacity", "blend", "color", "water_color", "width", "size", "density", "halo_color", "halo_width", "font", "symbol", "x", "y"} - FURNITURE_KEYS - line_keys:
            raise ValueError(f"invalid style for {layer}")
        clean = clean_furniture(layer, spec)
        _clean_line_style(layer, spec, clean)
        for key in ("opacity", "width", "size", "density", "halo_width"):
            if key in spec:
                low, high = (0, 1) if key == "opacity" else (0, 4) if key == "halo_width" else (.25, 4)
                clean[key] = _number(spec[key], low, high, f"{layer} {key}")
        for key in ("x", "y"):
            if key in spec:
                clean[key] = _number(spec[key], 0, 100, f"{layer} {key}")
        for key, choices in (("font", FONTS), ("symbol", SYMBOLS), ("blend", SHEET_BLENDS)):
            if key in spec:
                if key == "font":
                    from .author_fonts import is_author_font
                    if spec[key] not in choices and not is_author_font(spec[key]):
                        raise ValueError(f"invalid {layer} {key}")
                elif spec[key] not in choices:
                    raise ValueError(f"invalid {layer} {key}")
                clean[key] = spec[key]
        if "water_color" in spec and layer != "labels":
            raise ValueError("only the labels layer has a colour for water names")
        for key in ("color", "halo_color", "water_color"):
            if key in spec:
                if not isinstance(spec[key], str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", spec[key]):
                    raise ValueError(f"{layer} {key} must be a six-digit hex color")
                clean[key] = spec[key].lower()
        result["layer_styles"][layer] = clean
    overrides = result["landmark_styles"]
    if not isinstance(overrides, dict) or len(overrides) > 5000:
        raise ValueError("landmark_styles must be an object of at most 5000 records")
    result["landmark_styles"] = {}
    for ident, spec in overrides.items():
        if not isinstance(ident, str) or not ident or len(ident) > 200 or ident in {"__proto__", "constructor", "prototype"}:
            raise ValueError("invalid landmark ID")
        if not isinstance(spec, dict) or set(spec) - {"color", "size", "symbol", "visible"}:
            raise ValueError("invalid landmark style")
        clean = {}
        if "visible" in spec:
            if not isinstance(spec["visible"], bool):
                raise ValueError("landmark visible must be boolean")
            clean["visible"] = spec["visible"]
        if "size" in spec:
            clean["size"] = _number(spec["size"], .25, 4, "landmark size")
        if "symbol" in spec:
            if spec["symbol"] not in SYMBOLS:
                raise ValueError("invalid landmark symbol")
            clean["symbol"] = spec["symbol"]
        if "color" in spec:
            if not isinstance(spec["color"], str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", spec["color"]):
                raise ValueError("invalid landmark color")
            clean["color"] = spec["color"].lower()
        result["landmark_styles"][ident] = clean
    overrides = result["division_styles"]
    if not isinstance(overrides, dict) or len(overrides) > 5000:
        raise ValueError("division_styles must be an object of at most 5000 records")
    result["division_styles"] = {}
    for ident, spec in overrides.items():
        if not isinstance(ident, str) or not ident or len(ident) > 200 or ident in {"__proto__", "constructor", "prototype"}:
            raise ValueError("invalid division ID")
        # `fill` is the interior's own colour, so a described region can be
        # tinted without also recolouring its boundary. `opacity` belongs to
        # the fill: an area wash solid enough to hide the ground under it
        # defeats the sheet it is drawn on.
        if not isinstance(spec, dict) or set(spec) - {"color", "fill", "opacity", "width", "visible"}:
            raise ValueError("invalid division style")
        clean = {}
        if "visible" in spec:
            if not isinstance(spec["visible"], bool):
                raise ValueError("division visible must be boolean")
            clean["visible"] = spec["visible"]
        if "opacity" in spec:
            clean["opacity"] = _number(spec["opacity"], 0.0, 1.0, "division opacity")
        if "width" in spec:
            clean["width"] = _number(spec["width"], .25, 8, "division width")
        for key in ("color", "fill"):
            if key in spec:
                if not isinstance(spec[key], str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", spec[key]):
                    raise ValueError(f"invalid division {key}")
                clean[key] = spec[key].lower()
        result["division_styles"][ident] = clean
    from .map_lettering import clean_captions
    result["page_labels"] = clean_captions(result["page_labels"])
    from .map_objects import clean_objects, clean_layers
    from .map_scene import clean as clean_scene
    result["scene"] = clean_scene(result["scene"])
    from .map_art import clean_assets
    result["assets"] = clean_assets(result["assets"])
    result["objects"] = clean_objects(result["objects"], result["assets"])
    result["object_layers"] = clean_layers(result["object_layers"], result["objects"])
    from .map_objects import link_stairs
    link_stairs(result["objects"], result["object_layers"])
    from .map_objects import clean_groups
    result["object_groups"] = clean_groups(result["object_groups"], result["objects"],
                                           [layer["id"] for layer in result["object_layers"]])
    from .map_clips import clean_clip_masks, check_uses
    result["clip_masks"] = clean_clip_masks(result["clip_masks"])
    check_uses(result["objects"], result["object_groups"], result["clip_masks"])
    from .map_painting import clean as clean_painting
    result["painting"] = clean_painting(result["painting"], [layer["id"] for layer in result["object_layers"]],
                                        [asset["id"] for asset in result["assets"]])
    from .structure_links import clean as clean_structure_links
    result["structure_links"] = clean_structure_links(result["structure_links"], result["objects"])
    from .map_reference import clean as clean_reference, clean_list as clean_references
    result["reference"] = clean_reference(result["reference"])
    result["extra_references"] = clean_references(result["extra_references"], result["reference"])
    from .map_lighting import clean as clean_lighting
    result["lighting"] = clean_lighting(result["lighting"])
    from .scene_height import clean as clean_scene_sun
    result["scene_sun"] = clean_scene_sun(result["scene_sun"])
    result["label_layout"] = clean_label_layout(result["label_layout"])
    result["label_edits"] = clean_label_edits(result["label_edits"])
    result["showcase_review"] = clean_showcase_review(result["showcase_review"])
    return result


def ordered_layers(chosen, order, layer_ids):
    if order is None:
        return chosen
    if not isinstance(order, list) or any(not isinstance(x, str) for x in order):
        raise ValueError("layer_order must be a list of layer IDs")
    if len(set(order)) != len(order) or set(order) - set(layer_ids):
        raise ValueError("layer_order contains duplicate or unknown layers")
    return [x for x in order if x in chosen] + [x for x in chosen if x not in order]


def style(plan, layer):
    spec = plan.get("appearance", {}).get("layer_styles", {}).get(layer, {})
    if layer == "labels" and plan.get("map_names"):
        from .map_name_style import patch_label_style
        spec = dict(spec)
        patch_label_style(spec, plan["map_names"])
    # An illustrated sheet's recipe ink follows the chosen look (C-27).
    from .map_illustration import look_ink
    return look_ink(plan, layer, spec)


def color(plan, layer, fallback):
    value = style(plan, layer).get("color")
    return ImageColor.getrgb(value) + (fallback[3],) if value else fallback


def halo_color(plan, layer):
    return ImageColor.getrgb(style(plan, layer).get("halo_color", "#ffffff")) + (210,)


#: Layers drawn as shaded artwork. A colour chosen for one recolours its
#: drawing -- each pixel keeps its own lightness and takes the colour's hue
#: and saturation -- instead of filling every stamp as a flat silhouette,
#: which threw away the shading, the snow and the ink lines.
TINTED_LAYERS = frozenset({"mountains", "forests", "clouds", "paint"})


def _luminosity(rgb):
    return rgb @ np.array([.3, .59, .11])


def recolour(pixels, colour):
    """W3C Compositing's Color blend of ``colour`` over ``pixels``' RGB:
    the colour's hue and saturation at each pixel's own luminosity."""
    rgb = pixels[..., :3].astype(np.float64) / 255.0
    source = np.array(ImageColor.getrgb(colour), dtype=np.float64) / 255.0
    lum = _luminosity(rgb)[..., None]
    out = source + (lum - _luminosity(source))
    # ClipColor: bring an out-of-gamut colour back along its own luminosity.
    l = _luminosity(out)[..., None]
    low = out.min(axis=-1, keepdims=True)
    high = out.max(axis=-1, keepdims=True)
    out = np.where(low < 0, l + (out - l) * l / np.maximum(l - low, 1e-9), out)
    out = np.where(high > 1, l + (out - l) * (1 - l) / np.maximum(high - l, 1e-9), out)
    return np.clip(np.rint(out * 255.0), 0, 255).astype(np.uint8)


#: Labels and map furniture choose their ink before drawing to retain halos.
SELF_INKED_LAYERS = frozenset({"labels", "scale_bar", "compass", "cartouche", "legend", "border",
                               "inset", "settlements", "landmarks", "captions", "paper"})


def colour_finish(plan, layer):
    """How `finish_layer` lays a chosen colour on this layer once it is drawn:
    "tint" keeps each pixel's lightness, "flat" fills every pixel, and None
    means the layer took the colour while it was being drawn."""
    if layer in TINTED_LAYERS:
        return "tint"
    # A sheet that styles divisions one by one has inked its own layer colour
    # already, around the colours the author chose for those divisions.
    if (layer in SELF_INKED_LAYERS or (layer == "divisions" and division_styles(plan))
            # A tinted border band keeps each realm's colour; its lines took
            # the chosen colour as they were drawn.
            or (layer == "borders" and style(plan, layer).get("tint"))):
        return None
    return "flat"


def finish_layer(pixels, plan, layer):
    pixels = np.array(pixels, copy=True)
    spec = style(plan, layer)
    kind = colour_finish(plan, layer) if spec.get("color") else None
    if kind == "tint":
        pixels[..., :3] = recolour(pixels, spec["color"])
    elif kind == "flat":
        pixels[..., :3] = ImageColor.getrgb(spec["color"])
    pixels[..., 3] = np.rint(pixels[..., 3] * spec.get("opacity", 1)).astype(np.uint8)
    return pixels


def filter_image(image, name):
    if name == "none":
        return image
    pixels = np.asarray(image, dtype=np.float32).copy()
    gray = np.sum(pixels[..., :3] * [.2126, .7152, .0722], axis=-1)
    if name == "grayscale":
        pixels[..., :3] = gray[..., None]
    elif name == "sepia":
        pixels[..., :3] = gray[..., None] * [1.08, .94, .74]
    return Image.fromarray(np.clip(pixels, 0, 255).astype(np.uint8), "RGBA")


def realm_pixels(window):
    from .colour_ramps import realm_palette_colours
    from .map_appearance import grade_colors
    from .nations import author_colours
    from .render_studio import _rgba
    from .styles import parse_colour
    import colorsys
    world_dir = getattr(window.source, "world_dir", None)
    author = author_colours(world_dir) if world_dir else {}
    pal_id = (window.plan.get("appearance") or {}).get("realm_palette")
    palette = realm_palette_colours(world_dir, pal_id) if world_dir else None
    ids = np.unique(window.source.realm)
    rgb = np.zeros(window.size[::-1] + (3,), dtype=float)
    # Stable ID colors: adding a realm cannot recolor every existing realm.
    # Author per-nation colours always win over a realm palette, which wins
    # over the built-in HSV tints.
    for identifier in ids:
        if identifier < 0:
            continue
        chosen = parse_colour(author.get(int(identifier))) if author else None
        if chosen is not None:
            tint = np.array(chosen, dtype=float)
        elif palette:
            tint = np.array(palette[int(identifier) % len(palette)], dtype=float)
        else:
            tint = np.array(colorsys.hsv_to_rgb((int(identifier) * .61803398875) % 1, .3, .94)) * 255
        rgb[window.realm == identifier] = grade_colors(tint, window.plan["map_style"])
    alpha = window.land & (window.realm >= 0)
    return _rgba(rgb, alpha.astype(float))


#: Where a cell's centre sits in a sheet's cell units: cell ``i`` covers
#: ``[i, i + 1)``, as every fill samples it.
CELL_CENTRE = 0.5

#: Contour ink, shared by the raster layer and the vector export.
CONTOUR_INK = (105, 80, 49, 150)


def contour_lines(source, interval, cache):
    """Elevation contours at every ``interval`` metres, in cell units, traced once.

    Over an ice sheet they follow the ice surface, as an atlas's do."""
    from .render_studio import contour_polylines
    key = ("contours", interval)
    if key not in cache:
        surface = getattr(source, "surface", source.elevation)
        ceiling = min(float(np.max(surface)), 20000)
        cache[key] = [points for level in np.arange(interval, ceiling + 1, interval)
                      for points in contour_polylines(surface, level)]
    return cache[key]


def contours(window, cache):
    from .render_studio import _draw_polylines, stroke_weight
    lines = contour_lines(window.source, window.plan["appearance"]["contour_interval"], cache)
    weight = stroke_weight(window.plan["resolution"]["width"]) * style(window.plan, "contours").get("width", 1)
    return np.asarray(_draw_polylines(window, lines, CONTOUR_INK, weight))


def sheet_wraps(plan):
    """Whether a sheet's east and west edges are the same meridian.

    A whole-world sheet wraps, so a place by one edge is drawn at the other
    too. A regional window does not: a copy shifted by the sheet's width
    would put a place from beyond the west edge somewhere in the middle.
    """
    return (plan.get("window") or {}).get("whole_world", True)


def window_column(column, plan, columns):
    """A saved column as the equivalent nearest a regional window's centre,
    since a regional box may run beyond the date line."""
    cells = (plan.get("window") or {}).get("cells")
    if not cells or sheet_wraps(plan):
        return column
    return column + round(((cells[0] + cells[2]) / 2 - column) / columns) * columns


def settlement_records(source, width, density=1, size=1, plan=None):
    """Select legible symbols once per sheet, with a seam-aware spacing guard.

    Given the ``plan``, a regional sheet chooses among the places inside its
    own window and spaces them in its own pixels, so a close-up shows the
    towns its scale has room for rather than the whole world's few.
    """
    from .render_studio import _label_records
    records, _ = _label_records(source)
    candidates = [row for row in records if not row.get("water")]
    candidates.sort(key=lambda row: (row["rank"], -row.get("population", 0),
                                     -row.get("suitability", 0), row["name"]))
    kept = []
    limit = max(1, int(width / 10 * density))
    gap = max(7, width / 180) * size
    positions = []
    regional = plan is not None and not sheet_wraps(plan) and (plan.get("window") or {}).get("cells")
    if regional:
        fx, fy, wx0, wy0 = _cell_scale(plan, source)
        height = plan["resolution"]["height"]
    for record in candidates:
        if regional:
            x = (window_column(record["column"], plan, source.columns) + CELL_CENTRE - wx0) * fx
            y = (record["row"] + CELL_CENTRE - wy0) * fy
            if not (0 <= x <= width and 0 <= y <= height):
                continue
            if any((x-px) ** 2 + (y-py) ** 2 < gap ** 2 for px, py in positions):
                continue
        else:
            x = record["column"] / source.columns * width
            y = record["row"] / source.rows * width / 2
            if any(min(abs(x-px), width-abs(x-px)) ** 2 + (y-py) ** 2 < gap ** 2 for px, py in positions):
                continue
        positions.append((x, y))
        kept.append(record)
        if len(kept) >= limit:
            break
    return kept, len(candidates) - len(kept)


#: A place's symbol by its tier: a capital, a regional centre, a town.
TIER_SYMBOL_SCALE = (1.5, 1.2, 0.85)
#: A town's symbol grows with its people across this range, up to a
#: regional centre's.
TOWN_SYMBOL_PEOPLE = (1000.0, 30000.0)


def symbol_scale(record):
    """How large a place's symbol is drawn, against the sheet's own size:
    by tier, and within the towns by their people, so the map reads its
    hierarchy at a glance as an atlas's does."""
    rank = int(record.get("rank") or 0)
    scale = TIER_SYMBOL_SCALE[min(rank, len(TIER_SYMBOL_SCALE) - 1)]
    people = float(record.get("population") or 0.0)
    if rank >= 2 and people > 0:
        low, high = TOWN_SYMBOL_PEOPLE
        share = (math.log(max(people, low)) - math.log(low)) / (math.log(high) - math.log(low))
        scale += (TIER_SYMBOL_SCALE[1] - scale) * min(1.0, share)
    return scale


def settlements(window, cache):
    width, height = (window.plan["resolution"][k] for k in ("width", "height"))
    ox, oy = window.origin
    image = Image.new("RGBA", window.size)
    draw = ImageDraw.Draw(image)
    ink = color(window.plan, "settlements", (35, 31, 29, 255))
    factor = style(window.plan, "settlements").get("size", 1)
    if "settlement_symbols" not in cache:
        cache["settlement_symbols"] = settlement_records(window.source, width,
            window.plan["appearance"]["settlement_density"], factor, window.plan)[0]
    records = cache["settlement_symbols"]
    symbol = style(window.plan, "settlements").get("symbol", "default")
    if symbol == "default" and (window.plan["appearance"].get("stamp_style") == "painted"):
        return _painted_settlements(window, cache)
    fx, fy, wx0, wy0 = _cell_scale(window.plan, window.source)
    for record in records:
        if record.get("water"):
            continue
        radius = max(2, width / 700) * factor * symbol_scale(record)
        # At its cell's centre, where the fills put the cell, on this sheet's
        # own window.
        x = (window_column(record["column"], window.plan, window.source.columns) + CELL_CENTRE - wx0) * fx - ox
        y = (record["row"] + CELL_CENTRE - wy0) * fy - oy
        for shift in ((-width, 0, width) if sheet_wraps(window.plan) else (0,)):
            box = (x + shift - radius, y - radius, x + shift + radius, y + radius)
            symbol = style(window.plan, "settlements").get("symbol", "default")
            if symbol == "default":
                symbol = "square" if record["rank"] == 0 else "circle"
            draw_symbol(draw, x + shift, y, radius, symbol, ink)
    return np.asarray(image)


#: A painted place hangs this share of its width below the point it marks,
#: so the point falls among its buildings rather than at their foot.
PAINTED_FOOT_DROP = 0.14
#: The share of a painted place's width its buildings fill across, and up
#: from its foot (spires and banners rise above that).
PAINTED_BODY_WIDTH = 0.9
PAINTED_BODY_HEIGHT = 0.5


def painted_settlements_shown(plan):
    """Whether this sheet draws its settlements as painted places."""
    return ("settlements" in (plan.get("layer_ids") or ())
            and (plan.get("appearance") or {}).get("stamp_style") == "painted"
            and style(plan, "settlements").get("symbol", "default") == "default")


def painted_settlement_stamps(source, plan, cache):
    """The painted place each drawn settlement stands as, laid out once per
    sheet in sheet pixels: its subject and width
    (``map_painted_stamps.settlement_stamp``), its drawing (chosen by the
    place's id, so a town keeps its look on every sheet), the point it
    marks, its foot and the box its buildings fill. A place whose buildings
    would stand in a more important one's is left out, as the plain
    symbols' spacing leaves out a crowded one."""
    if "painted_settlements" in cache:
        return cache["painted_settlements"]
    import zlib
    from .map_painted_stamps import VARIANTS, settlement_stamp, town_tier
    width, height = (plan["resolution"][k] for k in ("width", "height"))
    factor = style(plan, "settlements").get("size", 1)
    if "settlement_symbols" not in cache:
        cache["settlement_symbols"] = settlement_records(source, width,
            plan["appearance"]["settlement_density"], factor, plan)[0]
    summary = source.summary
    groups = {prefix: list(summary.get(group) or [])
              for prefix, group in (("C", "cradles"), ("s", "secondary_centres"), ("t", "towns"))}
    suitability = np.sort([float(row.get("suitability") or 0) for row in groups["t"]])
    radius = max(2, width / 700) * factor
    fx, fy, wx0, wy0 = _cell_scale(plan, source)
    shifts = (-width, 0, width) if sheet_wraps(plan) else (0,)
    stamps = []
    for record in cache["settlement_symbols"]:
        if record.get("water"):
            continue
        rows = groups.get(record["id"][:1], [])
        number = int(record["id"][1:]) if record["id"][1:].isdigit() else 0
        entry = rows[number - 1] if 0 < number <= len(rows) else {}
        below = np.searchsorted(suitability, float(entry.get("suitability") or 0)) / max(len(suitability), 1)
        kind, radii = settlement_stamp(record["rank"], bool(record.get("port")), entry.get("kind") or "",
                                       bool(entry.get("landmass_seat")), town_tier(below))
        size = max(6, int(round(radius * radii)))
        x = int(round((window_column(record["column"], plan, source.columns) + CELL_CENTRE - wx0) * fx))
        point = (record["row"] + CELL_CENTRE - wy0) * fy
        y = int(round(point + size * PAINTED_FOOT_DROP))
        half = size * PAINTED_BODY_WIDTH / 2
        box = (x - half, y - size * PAINTED_BODY_HEIGHT, x + half, y)
        if any(box[0] + shift < other[2] and box[2] + shift > other[0] and box[1] < other[3] and box[3] > other[1]
               for other in (stamp["box"] for stamp in stamps) for shift in shifts):
            continue
        stamps.append({"id": record["id"], "kind": kind, "variant": zlib.crc32(record["id"].encode()) % VARIANTS,
                       "width": size, "x": x, "y": y, "point": point, "box": box,
                       "column": record["column"], "row": record["row"]})
    cache["painted_settlements"] = stamps
    return stamps


def painted_label_marks(source, plan, cache):
    """What the labels must stand clear of: every drawn painted place, as its
    column and row, half its buildings' width and how far they reach above
    and below the point it marks (``render_studio.place_labels``). None on
    any other sheet, whose symbols the plain gap already clears."""
    if not painted_settlements_shown(plan):
        return None
    return {stamp["id"]: (stamp["column"], stamp["row"], stamp["box"][2] - stamp["x"],
                          stamp["point"] - stamp["box"][1], stamp["box"][3] - stamp["point"])
            for stamp in painted_settlement_stamps(source, plan, cache)}


def _painted_settlements(window, cache):
    """Settlements as painted places on a sheet with painted stamps: a
    capital, city, walled city, castle, port, town, village or hamlet by
    the place's rank and saved character (``painted_settlement_stamps``).
    Positions are rounded in sheet pixels, so tiles agree, and a place by
    the seam is drawn at both edges."""
    from .map_illustration import _blit
    from .map_painted_stamps import PaintedStamps, painted_colours
    width = window.plan["resolution"]["width"]
    ox, oy = window.origin
    if "painted_places" not in cache:
        cache["painted_places"] = PaintedStamps(window.source.seed, painted_colours(window.plan))
    art = cache["painted_places"]
    image = Image.new("RGBA", window.size)
    for stamp in painted_settlement_stamps(window.source, window.plan, cache):
        # Never mirrored: the buildings are lit from the west, as the relief is.
        sprite, ax, ay = art.place(stamp["kind"], stamp["variant"], stamp["width"], False)
        for shift in ((-width, 0, width) if sheet_wraps(window.plan) else (0,)):
            left, top = stamp["x"] + shift - ax - ox, stamp["y"] - ay - oy
            if left < window.size[0] and top < window.size[1] and left + sprite.width > 0 and top + sprite.height > 0:
                _blit(image, sprite, left, top)
    return np.asarray(image)


def furniture(window, layer, cache=None):
    """A compass, scale bar, cartouche, legend, border or inset locator
    (world/map_furniture.py), drawn from the same vectors as furniture.svg."""
    from . import map_furniture
    return map_furniture.render(window, cache if cache is not None else {}, layer)


def vignette(window):
    from .render_studio import _rgba
    width, height = (window.plan["resolution"][k] for k in ("width", "height"))
    x = (np.arange(window.size[0]) + window.origin[0] + .5) / width
    y = (np.arange(window.size[1]) + window.origin[1] + .5) / height
    edge = np.maximum(abs(x[None, :] * 2 - 1), abs(y[:, None] * 2 - 1))
    alpha = np.clip((edge - .7) / .3, 0, 1) ** 2 * .32
    return _rgba(np.broadcast_to([59, 43, 31], alpha.shape + (3,)), alpha)


def draw_symbol(draw, x, y, radius, symbol, ink):
    outline = (255, 255, 255, 230)
    box = (x-radius, y-radius, x+radius, y+radius)
    if symbol == "circle":
        draw.ellipse(box, fill=ink, outline=outline)
    elif symbol == "square":
        draw.rectangle(box, fill=ink, outline=outline)
    else:
        count = {"triangle": 3, "star": 10}.get(symbol, 4)
        points = []
        for index in range(count):
            r = radius * (.45 if symbol == "star" and index % 2 else 1)
            angle = math.tau * index / count
            points.append((x + math.sin(angle)*r, y - math.cos(angle)*r))
        draw.polygon(points, fill=ink, outline=outline)


def lore_overlay(source):
    """Reuse the authoring catalogue; do not infer roads or landmark locations."""
    if not hasattr(source, "cartography_lore"):
        from .lore_map import build_lore_overlay
        from .manifest import shared_value
        try:
            # Once per request: a preview plans its sheet twice.
            source.cartography_lore = shared_value(
                ("lore_overlay", os.path.realpath(source.world_dir)),
                lambda: build_lore_overlay(source.world_dir))
        except FileNotFoundError:
            source.cartography_lore = {"features": [], "routes": []}
    return source.cartography_lore


def authored_region_routes(source):
    """Outlines of saved described regions, without executing their instructions."""
    import json
    from pathlib import Path
    from .region_briefs import normalise_region, _destination, KM_PER_DEGREE
    from .line_geometry import split_longitude
    try:
        data = json.loads((Path(source.world_dir) / "overrides.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    records = data.get("region_briefs", []) if isinstance(data, dict) else []
    if not isinstance(records, list):
        return []
    result = []
    for index, raw in enumerate(records):
        try:
            region = normalise_region(raw, index)
        except (TypeError, ValueError, OverflowError):
            continue
        if not region or not region["enabled"]:
            continue
        outline_lines = None
        if region["shape"] == "polygon":
            points = [[p["lon"], p["lat"]] for p in region["points"]]
        elif region["shape"] == "circle":
            points = []
            for bearing in range(0, 360, 3):
                lat, lon = _destination(region["lat"], region["lon"], bearing, region["radius_km"] * (KM_PER_DEGREE * 180 / math.pi / source.radius_km))
                points.append([lon, lat])
        else:
            lat, lon = region["lat"], region["lon"]
            dy, span = region["lat_span_deg"] / 2, region["lon_span_deg"]
            if not math.isfinite(dy) or not math.isfinite(span):
                continue
            south, north = max(-90.0, lat-dy), min(90.0, lat+dy)
            if south >= north:
                continue
            span = min(360.0, span)
            # Retain wide rectangles' intended arc: seam splitting follows
            # shortest arcs, so each horizontal edge needs intermediate points.
            longitudes = np.linspace(lon-span/2, lon+span/2, max(1, math.ceil(span/90)) + 1)
            bottom = [[float(x), south] for x in longitudes]
            top = [[float(x), north] for x in reversed(longitudes)]
            if span == 360.0:
                # A full-longitude band has no meridian sides.
                outline_lines = [bottom, top]
            else:
                points = [*bottom, *top]
        try:
            segments = [segment for line in (outline_lines or [[*points, points[0]]])
                        for segment in split_longitude(line)]
        except (TypeError, ValueError):
            continue
        if segments:
            result.append({"id": region["id"], "category": "divisions", "name": region["name"], "segments": segments})
    return result


def lore_records(source, layer):
    data = lore_overlay(source)
    if layer in ("roads", "sea_lanes", "railways", "walls", "divisions"):
        categories = (layer,)
        records = []
        for record in data["routes"]:
            if record["category"] not in categories and not (layer == "divisions" and (record["category"] == "provinces" or record["category"].startswith("divisions_"))):
                continue
            segments = []
            for segment in record["segments"]:
                run = []
                for lon, lat in segment:
                    if math.isfinite(lon) and math.isfinite(lat) and -180 <= lon <= 180 and -90 <= lat <= 90:
                        run.append([lon, lat])
                    else:
                        if len(run) >= 2:
                            segments.append(run)
                        run = []
                if len(run) >= 2:
                    segments.append(run)
            if segments:
                records.append({**record, "segments": segments})
        if layer == "divisions":
            records.extend(authored_region_routes(source))
        return records
    return [r for r in data["features"] if r["category"] in ("wonders", "passes", "story_pins")
            and math.isfinite(r["lon"]) and math.isfinite(r["lat"])
            and -180 <= r["lon"] <= 180 and -90 <= r["lat"] <= 90]


def _cell_lines(source, segments):
    """[lon, lat] lines in the (column, row) cell units the sheet draws in."""
    return [np.array([[(lon + 180) / 360 * source.columns, (90 - lat) / 180 * source.rows]
                      for lon, lat in segment]) for segment in segments]


def division_styles(plan):
    """The divisions this sheet styles one by one, by id; empty for most."""
    return (plan.get("appearance") or {}).get("division_styles") or {}


def routes(window, cache, layer):
    from .render_studio import _draw_polylines, stroke_weight
    if layer == "divisions" and division_styles(window.plan):
        # A sheet that styles no division never comes here, which is the whole
        # reason an unstyled sheet still renders the bytes it always did, and
        # reads nothing it did not read before.
        return _styled_divisions(window, cache)
    weight = stroke_weight(window.plan["resolution"]["width"]) * style(window.plan, layer).get("width", 1)
    if layer == "roads":
        image = _ranked_roads(window, cache, weight)
    else:
        key = ("saved_routes", layer)
        if key not in cache:
            cache[key] = _cell_lines(window.source, (
                segment for record in lore_records(window.source, layer) for segment in record["segments"]))
        image = _draw_polylines(window, cache[key], DIVISION_INK, weight, centres=False)
    if layer == "roads":
        # The author's railways ride with the roads, in a dark ink.
        rails = ("saved_routes", "railways")
        if rails not in cache:
            cache[rails] = _cell_lines(window.source, (
                segment for record in lore_records(window.source, "railways")
                for segment in record["segments"]))
        if cache[rails]:
            image = Image.alpha_composite(image, _draw_polylines(
                window, cache[rails], (36, 32, 28, 235),
                stroke_weight(window.plan["resolution"]["width"])
                * style(window.plan, layer).get("width", 1) * 0.8, centres=False))
        image = _walls(window, cache, image, layer)
    return np.asarray(image)


#: A road's stroke by its rank (world/route_kinds.rank_of), against the
#: sheet's road width: trunk roads carry the realm's traffic and read first,
#: tracks recede. Drawn track first, so a trunk crosses over a track.
ROAD_RANK_WIDTH = (("track", 0.6), ("spur", 1.0), ("trunk", 1.65))


def _ranked_roads(window, cache, weight):
    from .render_studio import _draw_polylines
    from .route_kinds import rank_of
    key = ("saved_routes", "roads", "ranked")
    if key not in cache:
        by_rank = {}
        for record in lore_records(window.source, "roads"):
            by_rank.setdefault(rank_of(record.get("kind")), []).extend(record["segments"])
        cache[key] = {rank: _cell_lines(window.source, segments) for rank, segments in by_rank.items()}
    image = Image.new("RGBA", window.size, (0, 0, 0, 0))
    for rank, scale in ROAD_RANK_WIDTH:
        if cache[key].get(rank):
            image = Image.alpha_composite(image, _draw_polylines(
                window, cache[key][rank], (142, 92, 52, 220), weight * scale, centres=False))
    return image


def _walls(window, cache, image, layer):
    """The author's walls ride with the roads, each its stone line with its
    teeth (world/route_kinds.py); a sheet without a wall is left as it was."""
    from .render_studio import _draw_polylines, sheet_factors, stroke_weight
    from .route_kinds import (PIL_WALL_HALO, PIL_WALL_INK, WALL_HALO_REACH, wall_kind,
                              wall_symbol, wall_ticks)
    key = ("saved_routes", "walls")
    if key not in cache:
        cache[key] = [(wall_kind(record.get("kind")), _cell_lines(window.source, record["segments"]))
                      for record in lore_records(window.source, "walls")]
    if not cache[key]:
        return image
    fx = sheet_factors(window.plan)[0]
    unit_px = (stroke_weight(window.plan["resolution"]["width"])
               * style(window.plan, layer).get("width", 1) * 1.2)
    # The teeth are measured in cells, at the sheet's own scale, so they
    # come out the same size in pixels as every other renderer's.
    unit = unit_px / max(fx, 1e-9)
    for kind, lines in cache[key]:
        line, _length, tooth, _spacing = wall_symbol(kind)
        ink = PIL_WALL_INK[kind]
        teeth = [np.array([start, end]) for cells in lines
                 for start, end in wall_ticks(cells, kind, unit)]
        # The pale edge every renderer gives a wall, under its stone line: a
        # whole pixel either side at least, or a one-pixel line on a small
        # sheet came out with a dashed shadow along one side.
        stroke = max(1, int(round(unit_px * line)))
        image = Image.alpha_composite(image, _draw_polylines(
            window, lines, PIL_WALL_HALO,
            stroke + 2 * max(1, int(round(unit_px * WALL_HALO_REACH))), centres=False))
        image = Image.alpha_composite(image, _draw_polylines(
            window, lines, ink, unit_px * line, centres=False))
        if teeth:
            image = Image.alpha_composite(image, _draw_polylines(
                window, teeth, ink, unit_px * tooth, centres=False))
    return image


#: The ink saved routes other than roads are drawn in, divisions among them.
DIVISION_INK = (84, 125, 155, 190)


def _styled_divisions(window, cache):
    """The divisions layer on a sheet that styles one division or more.

    The layer's lines are drawn as they always are. Then the lines of each
    hidden or restyled division are taken out again, exactly the pixels they
    drew; a restyled division's lines go back in its own colour and width,
    and the fills go under the lot. A line two divisions share is both of
    their boundaries, so hiding either one hides it.
    """
    from .render_studio import _draw_polylines, stroke_weight
    styles = division_styles(window.plan)
    layer_style = style(window.plan, "divisions")
    weight = stroke_weight(window.plan["resolution"]["width"])
    width = weight * layer_style.get("width", 1)
    # The layer colour is applied here, not flattened over the finished layer
    # (`finish_layer`), so a division's own colours survive it.
    ink = (ImageColor.getrgb(layer_style["color"]) + (DIVISION_INK[3],)
           if layer_style.get("color") else DIVISION_INK)
    key = ("saved_routes", "divisions")
    if key not in cache:
        cache[key] = _cell_lines(window.source, (
            segment for record in lore_records(window.source, "divisions") for segment in record["segments"]))
    image = _draw_polylines(window, cache[key], ink, width, centres=False)
    hidden = {ident for ident, spec in styles.items() if spec.get("visible") is False}
    restyled = {ident for ident, spec in styles.items()
                if ident not in hidden and ("color" in spec or "width" in spec)}
    owned = [(owners, lines) for owners, lines in _division_lines(window, cache)
             if owners & (hidden | restyled)]
    if owned:
        taken = _draw_polylines(window, [line for _owners, lines in owned for line in lines], ink, width,
                                centres=False)
        pixels = np.array(image)
        pixels[np.asarray(taken)[..., 3] > 0] = 0
        image = Image.fromarray(pixels, "RGBA")
        # One stroke per look, not per division: a line two restyled divisions
        # share takes the look of the first of them by id.
        looks = {}
        for owners, lines in owned:
            if owners & hidden:
                continue
            spec = styles[min(owners & restyled)]
            colour = (ImageColor.getrgb(spec["color"]) + (DIVISION_INK[3],)
                      if spec.get("color") else ink)
            looks.setdefault((colour, weight * spec.get("width", layer_style.get("width", 1))), []).extend(lines)
        for (colour, stroke), lines in looks.items():
            image = Image.alpha_composite(image, _draw_polylines(window, lines, colour, stroke,
                                                                 centres=False))
    # The interiors, under the boundaries: a fill that covered its own outline
    # would erase the division it describes.
    fills = division_fills(window, cache)
    if fills is not None:
        image = Image.alpha_composite(Image.fromarray(fills, "RGBA"), image)
    return np.asarray(image)


def _division_lines(window, cache):
    """Every line a styled division owns, with the divisions that share it.

    The same lines the layer draws, from the same records: a described
    region's outline is its own, and a political border between two
    divisions is both of theirs. Read once per render.
    """
    key = ("division_lines",)
    if key not in cache:
        styled = set(division_styles(window.plan))
        lines = [(frozenset((str(record["id"]),)), _cell_lines(window.source, record["segments"]))
                 for record in authored_region_routes(window.source) if str(record["id"]) in styled]
        world_dir = getattr(window.source, "world_dir", None)
        if world_dir:
            from . import divisions, provinces
            from .line_geometry import split_longitude
            try:
                borders = list((provinces.read(world_dir) or {}).get("borders") or [])
                for entry in (divisions.current(world_dir) or {}).get("levels") or []:
                    borders.extend(entry.get("borders") or [])
            except (OSError, ValueError, KeyError):
                borders = []
            for border in borders:
                owners = frozenset(str(border.get(side)) for side in ("a", "b") if border.get(side))
                if not owners & styled:
                    continue
                try:
                    segments = [segment for line in border.get("lines") or []
                                for segment in split_longitude(line)]
                except (TypeError, ValueError):
                    continue
                lines.append((owners, _cell_lines(window.source, segments)))
        cache[key] = lines
    return cache[key]


def division_fills(window, cache):
    """Filled interiors for saved described regions and political divisions.

    Drawn under the outlines, from the same geometry, so an area's tint and
    its boundary always agree; None when the sheet fills nothing. A division
    is filled when its style names a `fill`: its boundary colour is the
    boundary's alone.
    """
    regions = _fill_regions(window, cache)
    if not regions:
        return None
    image = Image.new("RGBA", window.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    for rings, ink in regions:
        for ring in rings:
            for offset in (-360.0, 0.0, 360.0):
                draw.polygon([_sheet_xy(lon + offset, lat, window) for lon, lat in ring], fill=ink)
    return np.asarray(image)


def _flat_ring(ring):
    """A closed lon/lat ring as one polygon on the flat sheet.

    Consecutive vertices follow the shorter longitude arc, the rule
    `split_longitude` cuts the outline by, so a ring across the date line runs
    on past +/-180 rather than jumping back over the whole sheet; the -360, 0
    and +360 copies `division_fills` draws put each part where it falls. A
    ring that goes once round a pole encloses that pole -- the one on the side
    its vertices lie -- so it is closed through it.
    """
    lons = [float(ring[0][0])]
    for lon, _lat in ring[1:]:
        lons.append(lons[-1] + (float(lon) - lons[-1] + 180.0) % 360.0 - 180.0)
    flat = [[lon, float(point[1])] for lon, point in zip(lons, ring)]
    # Closed back to its start: the turn is 0, or a whole one round a pole.
    turn = lons[-1] - lons[0] + (lons[0] - lons[-1] + 180.0) % 360.0 - 180.0
    if abs(turn) > 180.0:
        pole = 90.0 if sum(point[1] for point in flat) >= 0 else -90.0
        end = lons[0] + turn
        flat += [[end, flat[0][1]], [end, pole], [lons[0], pole]]
    return flat


def _sheet_xy(lon, lat, window):
    columns, rows = window.source.columns, window.source.rows
    fx, fy, wx0, wy0 = _sheet_factors(window)
    ox, oy = window.origin
    return (((lon + 180) / 360 * columns - wx0) * fx - ox,
            ((90 - lat) / 180 * rows - wy0) * fy - oy)


def _sheet_factors(window):
    from .render_studio import sheet_factors
    return sheet_factors(window.plan)


def _cell_scale(plan, source):
    """``sheet_factors`` for a plan that may not carry a window yet (the
    label editor lays painted places out from a bare one): no window is the
    whole world."""
    from .render_studio import sheet_factors
    fx, fy, wx0, wy0 = sheet_factors(plan)
    if not (plan.get("window") or {}).get("cells"):
        fx, fy = fx / source.columns, fy / source.rows
    return fx, fy, wx0, wy0


def _fill_ink(spec):
    """The RGBA one division's interior is drawn in, or None for no fill."""
    alpha = int(round(255 * max(0.0, min(1.0, float(spec.get("opacity", .35))))))
    if not spec.get("fill") or spec.get("visible") is False or alpha <= 0:
        return None
    return ImageColor.getrgb(spec["fill"]) + (alpha,)


def _fill_regions(window, cache):
    """Every filled region on this sheet, as (rings, ink), once per render.

    Described regions come from the brief, political divisions from the
    world's own geometry, deeper levels after (so over) the provinces they
    lie in. Only a division whose style fills it is traced at all.
    """
    key = ("division_fills",)
    if key not in cache:
        styles = division_styles(window.plan)
        inks = {ident: ink for ident, ink in ((ident, _fill_ink(spec)) for ident, spec in styles.items())
                if ink is not None}
        regions = []
        if inks:
            for record in _authored_fill_records(window.source):
                if str(record["id"]) in inks:
                    regions.append(([_flat_ring(ring) for ring in record["rings"]], inks[str(record["id"])]))
            world_dir = getattr(window.source, "world_dir", None)
            if world_dir:
                from . import divisions
                try:
                    outlines = divisions.outlines(world_dir, inks)
                except (OSError, ValueError, KeyError):
                    outlines = {}
                for ident, rings in outlines.items():
                    rings = [_flat_ring(ring) for ring in rings if len(ring) >= 3]
                    if rings:
                        regions.append((rings, inks[ident]))
        cache[key] = regions
    return cache[key]


def _authored_fill_ring(region, source):
    """A described region's boundary as one closed ring, or None.

    The same geometry `authored_region_routes` draws, reached by the same
    branches, so a tint cannot land where the outline does not. A rectangle
    spanning every longitude is two parallels with no meridian sides and
    therefore no interior, and is left unfilled.
    """
    from .region_briefs import _destination, KM_PER_DEGREE
    if region["shape"] == "polygon":
        points = [[p["lon"], p["lat"]] for p in region["points"]]
    elif region["shape"] == "circle":
        points = []
        for bearing in range(0, 360, 3):
            lat, lon = _destination(
                region["lat"], region["lon"], bearing,
                region["radius_km"] * (KM_PER_DEGREE * 180 / math.pi / source.radius_km))
            points.append([lon, lat])
    else:
        lat, lon = region["lat"], region["lon"]
        dy, span = region["lat_span_deg"] / 2, region["lon_span_deg"]
        if not math.isfinite(dy) or not math.isfinite(span):
            return None
        south, north = max(-90.0, lat-dy), min(90.0, lat+dy)
        if south >= north:
            return None
        span = min(360.0, span)
        if span == 360.0:
            return None  # no meridian sides, so nothing is enclosed
        longitudes = np.linspace(lon-span/2, lon+span/2, max(1, math.ceil(span/90)) + 1)
        points = ([[float(x), south] for x in longitudes]
                  + [[float(x), north] for x in reversed(longitudes)])
    if len(points) < 3:
        return None
    return [*points, points[0]]


def _described_regions(world_dir):
    """The enabled described regions a world's brief asks for, in order.

    One reader for both the fill renderer and the Render Studio picker, so a
    region an author can choose is exactly a region that can be tinted.
    """
    import json
    from pathlib import Path
    from .region_briefs import normalise_region
    try:
        data = json.loads((Path(world_dir) / "overrides.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    records = data.get("region_briefs", []) if isinstance(data, dict) else []
    if not isinstance(records, list):
        return []
    regions = []
    for index, raw in enumerate(records):
        try:
            region = normalise_region(raw, index)
        except (TypeError, ValueError, OverflowError):
            continue
        if region and region["enabled"]:
            regions.append(region)
    return regions


def described_region_entries(world_dir):
    """Every described region an author can style, for the picker.

    A brief's region carries the words the author wrote in `text`, and `name`
    only when something has already given it one, so the picker falls back the
    same way the region lists do.
    """
    return [{"id": str(region["id"]),
             "name": str(region.get("name") or region.get("text") or region["id"])}
            for region in _described_regions(world_dir)]


def _authored_fill_records(source):
    """Described regions' closed rings, read from the same brief as outlines."""
    for region in _described_regions(source.world_dir):
        ring = _authored_fill_ring(region, source)
        if not ring:
            continue  # a band with no meridian sides encloses nothing
        yield {"id": region["id"], "rings": [ring]}


def division_entries(world_dir, *, solve: bool = False):
    """Every saved political division an author can style, in map order.

    The list the Render Studio picker offers, read from the saved divisions
    the renderer draws (`divisions.outlines`), so a division an author can
    choose is a division that can be drawn. Provinces first, then each deeper
    level, each entry carrying ``group``: the world's own word for its level
    ("States", "Counties"), as its gazetteer names it.

    Read-only by default: listing what an author may style must not solve the
    divisions to do it. The renderer solves, because a sheet the author asked
    for may divide the world, as its lore overlay always has.
    """
    import os
    from . import divisions as division_module
    from . import provinces as province_module
    try:
        geometry = province_module.read(world_dir) or {}
        divided = division_module.current(world_dir, solve=solve) or {}
    except (OSError, ValueError, KeyError):
        return []
    settings = (province_module._read(os.path.join(world_dir, "lore_overrides.json"), {})
                or {}).get("provinces") or {}
    # The author's names and words for them, without reading the whole lore.
    first = province_module.apply(
        {"provinces": [dict(row) for row in geometry.get("provinces") or []]}, settings)
    levels = [(1, first, province_module.level_label(first))]
    for entry in divided.get("levels") or []:
        rows = entry.get("divisions") or []
        levels.append((int(entry.get("level") or 2), rows, division_module._level_words(rows)))
    entries = []
    for level, rows, group in levels:
        for row in rows:
            if row.get("id"):
                ident = str(row["id"])
                entries.append({"id": ident, "name": str(row.get("name") or ident),
                                "level": level, "group": group})
    return entries


def landmarks(window, cache):
    width, height = (window.plan["resolution"][k] for k in ("width", "height"))
    ox, oy = window.origin
    image = Image.new("RGBA", window.size)
    draw = ImageDraw.Draw(image)
    from .render_studio import sheet_factors
    fx, fy, wx0, wy0 = sheet_factors(window.plan)
    if not window.plan.get("window", {}).get("cells"):
        fx /= window.source.columns
        fy /= window.source.rows
    base_spec = style(window.plan, "landmarks")
    base_ink = color(window.plan, "landmarks", (125, 61, 52, 255))
    for record in lore_records(window.source, "landmarks"):
        override = window.plan.get("appearance", {}).get("landmark_styles", {}).get(str(record["id"]), {})
        if not override.get("visible", True):
            continue
        spec = {**base_spec, **override}
        ink = (*tuple(int(override["color"][i:i+2], 16) for i in (1, 3, 5)), 255) if "color" in override else base_ink
        marker_radius = max(3, width / 500) * spec.get("size", 1)
        column = (record["lon"] + 180) / 360 * window.source.columns
        cells = (window.plan.get("window") or {}).get("cells")
        whole = (window.plan.get("window") or {}).get("whole_world", True)
        if cells and not whole:
            # A regional box may run beyond the date line. Use the equivalent
            # saved longitude nearest its centre, without moving the record.
            column += round(((cells[0] + cells[2]) / 2 - column) / window.source.columns) * window.source.columns
        sheet_x = (column - wx0) * fx
        sheet_y = ((90 - record["lat"]) / 180 * window.source.rows - wy0) * fy
        x, y = sheet_x - ox, sheet_y - oy
        symbol = spec.get("symbol", "default")
        shifts = (-width, 0, width) if whole else (0,)
        kind = str(record.get("kind") or "").lower()
        is_ruin = kind == "sunken" or re.search(r"(?:^|[^a-z])(?:ruins?|ruined)(?:$|[^a-z])", kind)
        if (window.plan.get("appearance", {}).get("stamp_style") == "painted"
                and symbol == "default" and "color" not in spec and is_ruin):
            # Ruins are landmarks, not randomly abandoned occupied towns.
            # Only structured kind data selects the established ruin artwork.
            # Explicit colour/symbol choices keep their geometric markers.
            from hashlib import sha256
            from .map_illustration import _blit
            from .map_painted_stamps import PaintedStamps, painted_colours
            if "painted_places" not in cache:
                cache["painted_places"] = PaintedStamps(window.source.seed, painted_colours(window.plan))
            pick = int.from_bytes(sha256(str(record["id"]).encode("utf-8")).digest()[:2], "big")
            sprite, ax, ay = cache["painted_places"].place(
                "ruins", pick % 6, max(6, int(round(marker_radius * 5))), bool(pick & 64))
            for shift in shifts:
                left, top = round(sheet_x) + shift - ax - ox, round(sheet_y) - ay - oy
                if left < window.size[0] and top < window.size[1] and left + sprite.width > 0 and top + sprite.height > 0:
                    _blit(image, sprite, left, top)
            continue
        if symbol == "default":
            symbol = {"wonders": "star", "passes": "triangle"}.get(record["category"], "diamond")
        for shift in shifts:
            draw_symbol(draw, x+shift, y, marker_radius, symbol, ink)
    return np.asarray(image)


def captions(window, cache):
    from .map_lettering import render
    return render(window, cache)


LABEL_DENSITIES = ("spacious", "balanced", "detailed")
LABEL_PRIORITIES = ("primary", "secondary", "supporting")
LABEL_PLACEMENTS = ("n", "ne", "e", "se", "s", "sw", "w", "nw")


def clean_label_layout(value):
    if value is None:
        value = {}
    if not isinstance(value, dict) or set(value) - {"density"}:
        raise ValueError("invalid label layout settings")
    density = value.get("density", "balanced")
    if density not in LABEL_DENSITIES:
        raise ValueError("invalid label density")
    return {"density": density}


def clean_label_edits(value):
    if not isinstance(value, dict) or set(value) != {"world", "items"}:
        raise ValueError("label_edits must contain world and items")
    world = value["world"]
    if not isinstance(world, str) or len(world) > 128 or (world and not re.fullmatch(r"[\w.-]+", world)):
        raise ValueError("invalid label edit world")
    items = value["items"]
    if not isinstance(items, list) or len(items) > 200 or (items and not world):
        raise ValueError("use at most 200 place label edits for a named world")
    result, seen = [], set()
    for item in items:
        if not isinstance(item, dict) or set(item) - {"id", "token", "text", "hidden", "font", "size", "x", "y",
                                                            "priority", "placement", "force", "leader", "angle"}:
            raise ValueError("unknown place label edit option")
        identifier, token = item.get("id"), item.get("token")
        if not isinstance(identifier, str) or not re.fullmatch(r"[a-zA-Z0-9_:-]{1,80}", identifier) or identifier in seen:
            raise ValueError("invalid or duplicate place label ID")
        if not isinstance(token, str) or not re.fullmatch(r"[a-f0-9]{16}", token):
            raise ValueError("invalid place label identity")
        seen.add(identifier)
        clean = {"id": identifier, "token": token}
        if "text" in item:
            text = item["text"]
            if not isinstance(text, str) or not text.strip() or len(text) > 160 or any(ord(c) < 32 for c in text):
                raise ValueError("place label text must contain 1–160 printable characters")
            clean["text"] = text.strip()
        if "hidden" in item:
            if not isinstance(item["hidden"], bool):
                raise ValueError("hidden must be true or false")
            clean["hidden"] = item["hidden"]
        if "font" in item:
            from .author_fonts import is_author_font
            if item["font"] not in FONTS and not is_author_font(item["font"]):
                raise ValueError("invalid place label typeface")
            clean["font"] = item["font"]
        if "priority" in item:
            if item["priority"] not in LABEL_PRIORITIES:
                raise ValueError("invalid place label hierarchy")
            clean["priority"] = item["priority"]
        if "placement" in item:
            if item["placement"] not in LABEL_PLACEMENTS:
                raise ValueError("invalid preferred label side")
            clean["placement"] = item["placement"]
        for key in ("force", "leader"):
            if key in item:
                if not isinstance(item[key], bool):
                    raise ValueError(f"{key} must be true or false")
                clean[key] = item[key]
        if ("x" in item) != ("y" in item):
            raise ValueError("place label position requires both x and y")
        for key in ("x", "y", "size"):
            if key in item:
                clean[key] = _number(item[key], .25 if key == "size" else 0, 4 if key == "size" else 100, key)
        if "angle" in item:
            # A turned name, degrees anticlockwise (render_studio.place_labels).
            clean["angle"] = _number(item["angle"], -90, 90, "angle")
        result.append(clean)
    return {"world": world, "items": result}


def label_identity(record):
    import hashlib
    import json
    key = [record["id"], record["name"], record["row"], record["column"]]
    return hashlib.sha256(json.dumps(key, ensure_ascii=True).encode()).hexdigest()[:16]


def label_context(source, appearance, width, window_cells=None):
    """Bind edits to both a world and an unchanged saved place identity.

    Given a regional sheet's ``window_cells``, the towns a sheet this size
    has room to name are chosen among the towns inside it, not the world's
    most suitable few, most of which a close-up does not show.
    """
    import os
    from .render_studio import _label_records, label_town_limit
    all_records, _ = _label_records(source)
    density = clean_label_layout(appearance.get("label_layout"))["density"]
    inside = None
    if window_cells and float(window_cells[2]) - float(window_cells[0]) < source.columns - 1e-6:
        x0, y0, x1, y1 = (float(value) for value in window_cells)
        middle = (x0 + x1) / 2

        def inside(row, column):
            column += round((middle - column) / source.columns) * source.columns
            return x0 <= column + CELL_CENTRE <= x1 and y0 <= row + CELL_CENTRE <= y1
    default, dropped = _label_records(source, label_town_limit(width, density), inside)
    saved = appearance.get("label_edits", {"world": "", "items": []})
    same_world = saved["world"] == os.path.basename(os.path.normpath(source.world_dir))
    edits = {item["id"]: item for item in saved["items"]} if same_world else {}
    selected = {record["id"]: record for record in default}
    applied = 0
    hidden = 0
    catalog = []
    for record in all_records:
        token = label_identity(record)
        item = edits.get(record["id"])
        current = item if item and item["token"] == token else None
        if current:
            applied += 1
            if current.get("hidden"):
                hidden += 1
                selected.pop(record["id"], None)
            else:
                if record["id"] not in selected:
                    dropped = max(0, dropped-1)
                selected[record["id"]] = {**record, "name": current.get("text", record["name"]), "label_edit": current}
        if len(catalog) < 2000:
            priority = current.get("priority") if current and current.get("priority") else (
                "primary" if record.get("rank", 2) == 0 else "secondary" if record.get("rank", 2) == 1 else "supporting")
            catalog.append({"id": record["id"], "token": token, "name": record["name"],
                "x": (record["column"] + CELL_CENTRE) / source.columns * 100,
                "y": (record["row"] + CELL_CENTRE) / source.rows * 100, "hierarchy": priority,
                "edited": bool(current), "hidden": bool(current and current.get("hidden"))})
    ignored = len(saved["items"])-applied
    return list(selected.values()), dropped, {
        "world": os.path.basename(os.path.normpath(source.world_dir)), "places": catalog, "density": density,
        "total": len(all_records), "ignored": ignored, "hidden": hidden,
        "note": f"{ignored} place label edits were ignored because their world or saved place changed." if ignored else ""}
