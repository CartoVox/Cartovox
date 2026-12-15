"""Original vector map decorations shared by the editor and bundle renderer.

These are author artwork, never settlements or solved terrain. Geometry is
expressed around an object's center and transformed in absolute sheet space.
"""
from __future__ import annotations

import json
import math
import os
import re
import xml.etree.ElementTree as ET

import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageFilter, ImageChops


def path(points, closed=False, fill=False):
    return {"points": points, "closed": closed, "fill": fill}


def _oval(cx=0.0, cy=0.0, rx=1.0, ry=1.0, steps=16):
    return [[round(cx + math.cos(index * math.tau / steps) * rx, 6),
             round(cy + math.sin(index * math.tau / steps) * ry, 6)]
            for index in range(steps)]


SYMBOLS = {
    "mountain": {"label": "Mountain", "paths": [path([[-1,.8],[0,-1],[1,.8]], True, True), path([[-.35,-.35],[-.1,-.15],[0,-.4],[.25,-.1],[.4,-.25]])]},
    "tree": {"label": "Pine tree", "paths": [path([[0,.5],[0,1]]), path([[-.8,.65],[0,-1],[.8,.65]], True, True), path([[-.55,.15],[.55,.15]])]},
    "hill": {"label": "Rounded hill", "paths": [
        path([[-1,.72],[-.78,.3],[-.46,-.05],[-.08,-.24],[.34,-.14],[.72,.22],[1,.72]], True, True),
        path([[-.72,.48],[-.34,.23],[.08,.16],[.52,.36]])]},
    "volcano": {"label": "Volcano", "paths": [
        path([[-1,.82],[-.58,.18],[-.2,-.62],[.2,-.62],[.58,.18],[1,.82]], True, True),
        path([[-.2,-.62],[0,-.48],[.2,-.62]]), path([[0,-.48],[-.08,.02],[.16,.38]])]},
    "broadleaf_tree": {"label": "Broadleaf tree", "paths": [
        path([[0,.18],[0,1]]), path(_oval(-.32,-.22,.56,.58), True, True),
        path(_oval(.32,-.18,.58,.62), True, True), path(_oval(0,-.62,.64,.58), True, True)]},
    "palm_tree": {"label": "Palm tree", "paths": [
        path([[-.16,1],[-.08,.36],[0,-.36]]), path([[0,-.36],[-.82,-.72]]),
        path([[0,-.36],[-.56,-1]]), path([[0,-.36],[.08,-1]]),
        path([[0,-.36],[.64,-.92]]), path([[0,-.36],[.9,-.52]])]},
    "dead_tree": {"label": "Dead tree", "paths": [
        path([[0,1],[-.04,-.16],[-.3,-.6],[-.62,-.78]]),
        path([[-.04,-.16],[.3,-.5],[.54,-.48]]), path([[.1,.22],[.48,-.08],[.72,-.04]])]},
    "marsh_reeds": {"label": "Marsh reeds", "paths": [
        path([[-1,.82],[1,.82]]), path([[-.68,.78],[-.82,-.5]]),
        path([[-.28,.8],[-.2,-.92]]), path([[.18,.8],[.05,-.56]]),
        path([[.58,.8],[.76,-.72]]), path([[-.94,-.36],[-.72,-.5]]),
        path([[-.34,-.76],[-.2,-.92]]), path([[.56,-.58],[.76,-.72]])]},
    "castle": {"label": "Castle", "paths": [path([[-1,.9],[-1,-.7],[-.7,-.7],[-.7,-.4],[-.4,-.4],[-.4,-.7],[.4,-.7],[.4,-.4],[.7,-.4],[.7,-.7],[1,-.7],[1,.9]], True, True), path([[-.25,.9],[-.25,.2],[.25,.2],[.25,.9]])]},
    "house": {"label": "Village house", "paths": [path([[-.7,-.1],[-.7,.9],[.7,.9],[.7,-.1]], True, True), path([[-1,0],[0,-1],[1,0]], True, True), path([[-.2,.9],[-.2,.3],[.2,.3],[.2,.9]])]},
    "ruins": {"label": "Ruins", "paths": [path([[-1,.9],[-1,-.5],[-.6,-.7],[-.4,-.3],[-.1,-.6],[.1,-.1],[.7,-.3],[.7,.9]], True, True), path([[-.65,.9],[-.65,.25],[-.25,.25],[-.25,.9]]), path([[.85,.6],[1,.9]])]},
    "ship": {"label": "Sailing ship", "paths": [path([[-1,.5],[-.6,.9],[.65,.9],[1,.5]], True, True), path([[0,.5],[0,-1]]), path([[.1,-.9],[.1,.3],[.85,.3]], True, True), path([[-.15,-.7],[-.15,.3],[-.8,.3]], True, True)]},
    "camp": {"label": "Camp", "paths": [path([[-1,.8],[0,-.8],[1,.8]], True, True), path([[-.4,.8],[0,-.3],[.4,.8]]), path([[-.15,-1],[.2,-.6]])]},
    "banner": {"label": "Banner", "paths": [path([[-.65,1],[-.65,-1]]), path([[-.65,-1],[1,-1],[.55,-.4],[1,.2],[-.65,.2]], True, True)]},
    "rectangle": {"label": "Rectangle", "paths": [path([[-1,-1],[1,-1],[1,1],[-1,1]], True, True)]},
    "ellipse": {"label": "Ellipse", "paths": [path([[round(math.cos(i*math.tau/64),6),round(math.sin(i*math.tau/64),6)] for i in range(64)], True, True)]},
    "arrow": {"label": "Arrow", "paths": [path([[-1,0],[1,0]]), path([[.4,-.45],[1,0],[.4,.45]])]},
    "path": {"label": "Freeform path", "paths": [path([[-1,0],[0,-.5],[1,0]])]},
    "polygon": {"label": "Freeform polygon", "paths": [path([[-1,1],[0,-1],[1,1]], True, True)]},
    "art": {"label": "Custom artwork", "paths": [path([[-1,-1],[1,-1],[1,1],[-1,1]], True, True)]},
    "line": {"label": "Straight line", "paths": [path([[-1,0],[1,0]])]},
    # A door across the opening it closes: the leaf runs the object's width
    # along its lower edge (`DOOR_SPAN`), hinged at the left, with the quarter
    # it sweeps when it opens. Everything stays inside the symbol's square.
    "door": {"label": "Door", "paths": [
        path([[-1,.78],[1,.78],[1,1],[-1,1]], True, True),
        path([[round(-1 + 1.78 * math.cos(i * math.pi / 32), 6),
               round(.78 - 1.78 * math.sin(i * math.pi / 32), 6)] for i in range(17)])]},
}

def _box(x0, y0, x1, y1, fill=True):
    return path([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], True, fill)


def _ring(r, steps=20, cx=0.0, cy=0.0):
    return path(_oval(cx, cy, r, r, steps), True)


def _lumpy(r, lumps=7, depth=.12, steps=56):
    """A round outline with soft lobes: a bush or a tree's crown from above."""
    def at(i, axis):
        turn = i * math.tau / steps
        reach = r * (1 - depth + depth * abs(math.cos(turn * lumps / 2)))
        return round((math.cos(turn) if axis == 0 else math.sin(turn)) * reach, 6)
    return [[at(i, 0), at(i, 1)] for i in range(steps)]


def _star(outer, inner, points):
    return [[round(math.cos(i * math.pi / points) * (inner if i % 2 else outer), 6),
             round(math.sin(i * math.pi / points) * (inner if i % 2 else outer), 6)] for i in range(points * 2)]


#: Battle-map pieces seen from straight above, for Scene Studio. Each says
#: which shelf of the stamp library it sits on, how many grid cells across
#: it is placed, and its first colour and height in feet (a table is a low
#: obstacle, a bookshelf blocks sight on the tabletop). Original artwork.
BATTLE_SYMBOLS = {
    "table_round": {"label": "Round table", "group": "furniture", "look": {"cells": 1.6, "fill": "#a0784c", "height_ft": 3},
                    "paths": [path(_oval(0, 0, .92, .92, 32), True, True), _ring(.62, 32)]},
    "table_long": {"label": "Long table", "group": "furniture", "look": {"cells": 3, "fill": "#a0784c", "height_ft": 3},
                   "paths": [_box(-1, -.42, 1, .42), path([[-1, -.14], [1, -.14]]), path([[-1, .14], [1, .14]])]},
    "chair": {"label": "Chair", "group": "furniture", "look": {"cells": .7, "fill": "#8a6440", "height_ft": 3},
              "paths": [_box(-.62, -.45, .62, .78), _box(-.72, -.9, .72, -.55)]},
    "stool": {"label": "Stool", "group": "furniture", "look": {"cells": .55, "fill": "#8a6440", "height_ft": 2},
              "paths": [path(_oval(0, 0, .8, .8, 20), True, True)]},
    "bed": {"label": "Bed", "group": "furniture", "look": {"cells": 2, "fill": "#d8cdb5", "height_ft": 2},
            "paths": [_box(-.55, -1, .55, 1), _box(-.42, -.9, .42, -.58), path([[-.55, -.3], [.55, -.3]]),
                      path([[-.55, -.18], [.55, -.18]])]},
    "bookshelf": {"label": "Bookshelf", "group": "furniture", "look": {"cells": 2, "fill": "#6f4f33", "height_ft": 7},
                  "paths": [_box(-1, -.32, 1, .32), *[path([[x, -.32], [x, .32]]) for x in (-.6, -.25, .1, .45, .75)]]},
    "barrel": {"label": "Barrel", "group": "furniture", "look": {"cells": .9, "fill": "#94693f", "height_ft": 4},
               "paths": [path(_oval(0, 0, .88, .88, 28), True, True), _ring(.62, 28), _ring(.18, 12)]},
    "crate": {"label": "Crate", "group": "furniture", "look": {"cells": 1, "fill": "#b48a57", "height_ft": 3},
              "paths": [_box(-.86, -.86, .86, .86), _box(-.66, -.66, .66, .66, False),
                        path([[-.66, -.66], [.66, .66]]), path([[-.66, .66], [.66, -.66]])]},
    "chest": {"label": "Chest", "group": "furniture", "look": {"cells": 1, "fill": "#8a5a32", "height_ft": 2},
              "paths": [_box(-.9, -.58, .9, .58), path([[-.9, -.12], [.9, -.12]]), _box(-.14, -.2, .14, .12),
                        path([[-.55, -.58], [-.55, .58]]), path([[.55, -.58], [.55, .58]])]},
    "rug": {"label": "Rug", "group": "furniture", "look": {"cells": 3, "fill": "#9c4a3a", "height_ft": 0},
            "paths": [_box(-1, -.66, 1, .66), _box(-.82, -.5, .82, .5, False), path(_oval(0, 0, .32, .22, 16), True)]},
    "throne": {"label": "Throne", "group": "furniture", "look": {"cells": 1.4, "fill": "#b08a3e", "height_ft": 5},
               "paths": [_box(-.85, -.95, .85, -.5), _box(-.85, -.5, -.55, .85), _box(.55, -.5, .85, .85),
                         _box(-.55, -.45, .55, .8), path([[0, -.95], [0, -.5]])]},
    "fireplace": {"label": "Fireplace", "group": "furniture", "look": {"cells": 2, "fill": "#7d776d", "height_ft": 6},
                  "paths": [_box(-1, -.6, 1, .1), path([[-.6, .1], [-.6, .6], [.6, .6], [.6, .1]]),
                            path([[-.3, .1], [0, -.35], [.3, .1]], True)]},
    "stairs": {"label": "Stairs", "group": "dungeon", "look": {"cells": 2, "fill": "#b9ad97", "height_ft": 0},
               "paths": [_box(-.6, -1, .6, 1), *[path([[-.6, y], [.6, y]]) for y in (-.6, -.2, .2, .6)],
                         path([[0, .8], [0, -.8]]), path([[-.2, -.55], [0, -.8], [.2, -.55]])]},
    "pillar": {"label": "Pillar", "group": "dungeon", "look": {"cells": 1, "fill": "#9a9488", "height_ft": 12},
               "paths": [path(_oval(0, 0, .82, .82, 28), True, True), _ring(.58, 28)]},
    "statue": {"label": "Statue", "group": "dungeon", "look": {"cells": 1.2, "fill": "#a8a49a", "height_ft": 8},
               "paths": [path([[round(math.cos(math.pi / 8 + i * math.pi / 4) * .95, 6),
                                round(math.sin(math.pi / 8 + i * math.pi / 4) * .95, 6)] for i in range(8)], True, True),
                         path(_oval(0, -.05, .42, .5, 20), True, True), path([[-.45, .35], [.45, .35]])]},
    "altar": {"label": "Altar", "group": "dungeon", "look": {"cells": 2, "fill": "#c9c1b0", "height_ft": 3},
              "paths": [_box(-1, -.5, 1, .5), _box(-.8, -.32, .8, .32, False), path([[0, -.22], [0, .22]]),
                        path([[-.16, -.06], [.16, -.06]])]},
    "sarcophagus": {"label": "Sarcophagus", "group": "dungeon", "look": {"cells": 2, "fill": "#b3ab9c", "height_ft": 3},
                    "paths": [path([[-.42, -1], [.42, -1], [.62, -.55], [.48, 1], [-.48, 1], [-.62, -.55]], True, True),
                              path([[-.3, -.8], [.3, -.8], [.44, -.48], [.34, .82], [-.34, .82], [-.44, -.48]], True)]},
    "trapdoor": {"label": "Trapdoor", "group": "dungeon", "look": {"cells": 1, "fill": "#7a5634", "height_ft": 0},
                 "paths": [_box(-.85, -.85, .85, .85), *[path([[x, -.85], [x, .85]]) for x in (-.42, 0, .42)],
                           _ring(.12, 10, .62, 0)]},
    "brazier": {"label": "Brazier", "group": "dungeon", "look": {"cells": 1, "fill": "#5a5048", "height_ft": 3},
                "paths": [path(_oval(0, 0, .78, .78, 24), True, True), path(_star(.55, .22, 5), True)]},
    "rubble": {"label": "Rubble", "group": "dungeon", "look": {"cells": 1.5, "fill": "#8f8a80", "height_ft": 1},
               "paths": [path([[-.9, -.2], [-.55, -.6], [-.2, -.35], [-.35, .1]], True, True),
                         path([[.1, -.8], [.55, -.7], [.5, -.3], [.15, -.35]], True, True),
                         path([[-.1, .2], [.4, .05], [.8, .4], [.45, .85], [0, .7]], True, True),
                         path([[-.8, .45], [-.5, .4], [-.55, .75]], True, True)]},
    "web": {"label": "Cobweb", "group": "dungeon", "look": {"cells": 1.5, "fill": "#e9e6df", "height_ft": 0},
            "paths": [*[path([[-1, -1], [round(-1 + 2 * math.cos(a), 6), round(-1 + 2 * math.sin(a), 6)]])
                        for a in (0, math.pi / 8, math.pi / 4, 3 * math.pi / 8, math.pi / 2)],
                      *[path([[round(-1 + r * math.cos(i * math.pi / 8), 6), round(-1 + r * math.sin(i * math.pi / 8), 6)]
                              for i in range(5)]) for r in (.6, 1.2, 1.8)]]},
    "window": {"label": "Window", "group": "dungeon", "look": {"cells": 1, "fill": "#bcd3dc", "height_ft": 0},
               "paths": [_box(-1, -.16, 1, .16), path([[0, -.16], [0, .16]])]},
    "tree_canopy": {"label": "Tree from above", "group": "outdoors", "look": {"cells": 3, "fill": "#6f8a52", "height_ft": 20},
                    "paths": [path(_lumpy(.95, 9, .14), True, True), path(_lumpy(.6, 7, .16, 40), True),
                              path([[0, 0], [.35, -.2]]), path([[0, 0], [-.3, .25]])]},
    "bush": {"label": "Bush", "group": "outdoors", "look": {"cells": 1.2, "fill": "#7f9a5c", "height_ft": 3},
             "paths": [path(_lumpy(.9, 6, .18, 40), True, True), path(_lumpy(.45, 5, .2, 24), True)]},
    "boulder": {"label": "Boulder", "group": "outdoors", "look": {"cells": 1.5, "fill": "#8f8a80", "height_ft": 4},
                "paths": [path([[-.9, -.1], [-.6, -.7], [.1, -.92], [.75, -.55], [.92, .15], [.5, .8], [-.3, .85], [-.85, .45]], True, True),
                          path([[-.3, -.5], [0, -.1], [.35, .05]]), path([[0, -.1], [-.15, .4]])]},
    "log": {"label": "Fallen log", "group": "outdoors", "look": {"cells": 3, "fill": "#7a5a3c", "height_ft": 2},
            "paths": [_box(-.9, -.22, .9, .22), path(_oval(.9, 0, .1, .22, 16), True, True), path(_oval(.9, 0, .05, .12, 12), True),
                      path([[-.6, -.08], [-.1, -.1]]), path([[.1, .08], [.5, .06]])]},
    "campfire": {"label": "Campfire", "group": "outdoors", "look": {"cells": 1, "fill": "#e2944d", "height_ft": 0},
                 "paths": [*[path(_oval(round(math.cos(i * math.tau / 8) * .75, 6), round(math.sin(i * math.tau / 8) * .75, 6), .2, .2, 10), True, True)
                             for i in range(8)], path(_star(.48, .2, 4), True, True)]},
    "tent_top": {"label": "Tent from above", "group": "outdoors", "look": {"cells": 2, "fill": "#cdb48a", "height_ft": 7},
                 "paths": [_box(-.8, -1, .8, 1), path([[0, -1], [0, 1]]), path([[-.8, -1], [0, -.7], [.8, -1]]),
                           path([[-.8, 1], [0, .7], [.8, 1]])]},
    "wagon": {"label": "Wagon", "group": "outdoors", "look": {"cells": 2, "fill": "#94693f", "height_ft": 5},
              "paths": [_box(-.45, -.8, .45, .8), _box(-.62, -.62, -.45, -.28), _box(.45, -.62, .62, -.28),
                        _box(-.62, .28, -.45, .62), _box(.45, .28, .62, .62), path([[0, -.8], [0, -1]]),
                        path([[-.45, -.2], [.45, -.2]]), path([[-.45, .3], [.45, .3]])]},
    "pond": {"label": "Pond", "group": "outdoors", "look": {"cells": 3, "fill": "#7fa6ad", "height_ft": 0},
             "paths": [path([[-.95, 0], [-.7, -.6], [-.1, -.85], [.55, -.7], [.95, -.1], [.75, .55], [.1, .85], [-.6, .7]], True, True),
                       path([[-.5, -.2], [-.2, -.35]]), path([[.2, .3], [.5, .2]])]},
    "standing_stone": {"label": "Standing stone", "group": "outdoors", "look": {"cells": 1, "fill": "#9a968c", "height_ft": 8},
                       "paths": [path([[-.5, -.85], [.35, -.95], [.6, .2], [.3, .9], [-.4, .85], [-.65, .1]], True, True),
                                 path([[-.2, -.5], [.1, 0]])]},
    "pine_canopy": {"label": "Pine from above", "group": "outdoors", "look": {"cells": 2.4, "fill": "#5c7444", "height_ft": 30},
                    "paths": [path(_star(.95, .72, 12), True, True), path(_star(.55, .38, 8), True), _ring(.08, 8)]},
    "palm_canopy": {"label": "Palm from above", "group": "outdoors", "look": {"cells": 2.4, "fill": "#7d9a4e", "height_ft": 20},
                    "paths": [*[path([[0, 0], [round(math.cos(a - .22) * .55, 6), round(math.sin(a - .22) * .55, 6)],
                                      [round(math.cos(a) * .95, 6), round(math.sin(a) * .95, 6)],
                                      [round(math.cos(a + .22) * .55, 6), round(math.sin(a + .22) * .55, 6)]], True, True)
                                for a in [i * math.tau / 7 for i in range(7)]], _ring(.12, 10)]},
    "dead_canopy": {"label": "Bare tree from above", "group": "outdoors", "look": {"cells": 2.2, "fill": "#7d6f5c", "height_ft": 15},
                    "paths": [*[path([[0, 0], [round(math.cos(a) * .6, 6), round(math.sin(a) * .6, 6)],
                                      [round(math.cos(a - .35) * .95, 6), round(math.sin(a - .35) * .95, 6)]]) for a in
                                [i * math.tau / 5 + .3 for i in range(5)]],
                              *[path([[round(math.cos(a) * .6, 6), round(math.sin(a) * .6, 6)],
                                      [round(math.cos(a + .3) * .9, 6), round(math.sin(a + .3) * .9, 6)]]) for a in
                                [i * math.tau / 5 + .3 for i in range(5)]], _ring(.14, 10)]},
    "house_roof": {"label": "House from above", "group": "outdoors", "look": {"cells": 3, "fill": "#a7613f", "height_ft": 15},
                   "paths": [_box(-1, -.66, 1, .66), path([[-.6, 0], [.6, 0]]), path([[-1, -.66], [-.6, 0], [-1, .66]]),
                             path([[1, -.66], [.6, 0], [1, .66]])]},
    "well": {"label": "Well", "group": "outdoors", "look": {"cells": 1.4, "fill": "#9a9488", "height_ft": 3},
             "paths": [path(_oval(0, 0, .9, .9, 28), True, True), _ring(.55, 24), path([[-.9, 0], [.9, 0]])]},
    "market_stall": {"label": "Market stall", "group": "outdoors", "look": {"cells": 2, "fill": "#c9a13b", "height_ft": 8},
                     "paths": [_box(-1, -.6, 1, .6), *[path([[x, -.6], [x, .6]]) for x in (-.6, -.2, .2, .6)]]},
}
SYMBOLS.update(BATTLE_SYMBOLS)

DEFAULT = {"kind": "mountain", "name": "Mountain", "x": 50, "y": 50, "size": 2,
           "aspect": 1, "angle": 0, "flip": False, "opacity": 1, "visible": True,
           "locked": False, "stroke": "#493d30", "fill": "#eee0bb", "width": 1.5, "points": [], "asset": "", "texture": "", "group": "", "group_path": [], "group_names": [], "layer": "base",
           "dash": "solid", "cap": "auto", "join": "round", "door_state": "closed", "shadow": 0, "shadow_blur": 2, "shadow_x": 3, "shadow_y": 3,
           "shadow_color": "#000000", "blur": 0, "blend": "normal", "masks": [], "handles": [],
           # A slant in degrees, as SVG's skewX then skewY, applied between the
           # object's stretch and its turn. Zero draws exactly as before.
           "shear_x": 0, "shear_y": 0,
           # A texture's tile, in percent of the sheet's width: the picture
           # repeats at that size on the sheet's own grid, so floors drawn
           # side by side meet without a seam. Zero stretches it once across
           # the object's own box, as a texture always did.
           "texture_tile": 0,
           # A physical strip along a path. Export its sight line separately.
           "wall": None,
           # The saved clipping mask (`appearance.clip_masks`) the object is
           # cut to, by id; empty draws the whole object.
           "clip": "",
           # How tall the thing is, in the scene's own units. Zero means it lies
           # on the floor. Unlike `shadow`, which is a graphic effect with an
           # offset the author picks, this is a fact about the object: the
           # scene's one sun turns every height into a shadow of the right
           # length in the same direction. See `world/scene_height.py`.
           "height": 0,
           # Where a vector made from saved terrain came from: the world
           # revision, the conversion's terrain and detail, and a fingerprint
           # of the vector as it was made, so a rebuilt world can tell it is
           # stale and whether the author has changed it since
           # (`world/editable_terrain.py`). Empty for anything drawn by hand.
           "origin": "",
           # The stair on another floor this stair (or trapdoor) leads to, by
           # id; the partner names this one back (`link_stairs`). A tabletop
           # token that steps onto one comes out at the other.
           "stair_to": ""}

#: The steepest slant either way, in degrees. Past it a shape is a sliver
#: and its handles crowd together; the matrix itself inverts at any angle.
MAX_SHEAR = 60
NUMERIC_LIMITS = (("x", 0, 100), ("y", 0, 100), ("size", .25, 100), ("aspect", .25, 4),
                  ("angle", -180, 180), ("opacity", 0, 1), ("width", .25, 40), ("shadow", 0, 1),
                  ("shadow_blur", 0, 20), ("shadow_x", -30, 30), ("shadow_y", -30, 30), ("blur", 0, 20),
                  ("height", 0, 500), ("shear_x", -MAX_SHEAR, MAX_SHEAR),
                  ("shear_y", -MAX_SHEAR, MAX_SHEAR), ("texture_tile", 0, 100))
#: The smallest tile a tiling texture may repeat at, in percent of the width.
MIN_TEXTURE_TILE = .5
IDENTIFIER = re.compile(r"[a-zA-Z0-9_-]{1,80}")
ORIGIN = re.compile(r"[A-Za-z0-9_.-]{1,40}/[a-z]{1,16}/[a-z]{1,16}/[a-f0-9]{16}")
HEX_COLOR = re.compile(r"#[a-fA-F0-9]{6}")
#: A composition's objects. Raised from 1,000 when the editor learned to keep
#: its canvas between redraws and to draw only around the view (C-14).
MAX_OBJECTS = 50_000
#: How a line ends: "auto" is round for a solid freeform path, flat otherwise.
CAPS = ("auto", "round", "butt", "square")
#: How a line turns a corner. A wall or a road drawn with sharp corners meets
#: itself square; SVG's own default miter limit decides when it is bevelled.
JOINS = ("round", "miter", "bevel")
#: Where a Door object's opening lies, in its own coordinates: the middle of
#: its leaf, which is the line a tabletop's door sits on.
DOOR_SPAN = [[-1.0, .89], [1.0, .89]]
#: The stamps that join one floor to another (``stair_to``).
STAIR_KINDS = ("stairs", "trapdoor")
#: What a door is doing, as a virtual tabletop reads it. Only a Door object
#: uses it; every other object carries the default and ignores it.
DOOR_STATES = ("closed", "open", "locked", "secret")
MITER_LIMIT = 4.0
MAX_POINTS = 256
MAX_MASK_STROKES = 512


def _clean_points(points):
    from .cartography import _number
    if not isinstance(points, list) or len(points) > MAX_POINTS:
        raise ValueError(f"use at most {MAX_POINTS} points per drawing")
    result = []
    for point in points:
        if not isinstance(point, list) or len(point) != 2 or any(isinstance(v, bool) for v in point):
            raise ValueError("drawing points must be coordinate pairs")
        result.append([_number(v, -1, 1, "drawing point") for v in point])
    return result


def clean_object(entry, seen, assets):
    from .map_paint import clean_masks, BLENDS
    from .cartography import _number
    from .map_curves import clean_handles, clean_linked_handles
    if not isinstance(entry, dict) or set(entry) - (set(DEFAULT) | {"id", "linked_handles", "rings", "ring_handles", "ring_linked_handles"}):
        raise ValueError("unknown map object option")
    item = {**DEFAULT, **entry}
    identifier = item.get("id")
    if not isinstance(identifier, str) or not IDENTIFIER.fullmatch(identifier) or identifier in seen:
        raise ValueError("invalid or duplicate map object ID")
    seen.add(identifier)
    if not isinstance(item["kind"], str) or item["kind"] not in SYMBOLS:
        raise ValueError("unknown map object symbol")
    name = item["name"]
    if not isinstance(name, str) or not name.strip() or len(name) > 80 or any(ord(c) < 32 for c in name):
        raise ValueError("map objects need a printable name of 1–80 characters")
    item["name"] = name.strip()
    for key in ("visible", "locked", "flip"):
        if not isinstance(item[key], bool):
            raise ValueError(f"object {key} must be true or false")
    for key, lo, hi in NUMERIC_LIMITS:
        if isinstance(item[key], bool):
            raise ValueError(f"object {key} must be a number")
        item[key] = _number(item[key], lo, hi, f"object {key}")
    if 0 < item["texture_tile"] < MIN_TEXTURE_TILE:
        raise ValueError(f"a texture tile is 0 (stretched) or at least {MIN_TEXTURE_TILE}% of the width")
    for key in ("stroke", "fill", "shadow_color"):
        if key == "fill" and item[key] == "none":
            continue
        if not isinstance(item[key], str) or not HEX_COLOR.fullmatch(item[key]):
            raise ValueError(f"object {key} must be a six-digit color")
        item[key] = item[key].lower()
    for key in ("asset", "texture", "group", "layer", "clip"):
        if not isinstance(item[key], str) or (item[key] and not IDENTIFIER.fullmatch(item[key])):
            raise ValueError(f"invalid object {key}")
    chain = item["group_path"]
    if (not isinstance(chain, list) or len(chain) > 8
            or any(not isinstance(part, str) or not IDENTIFIER.fullmatch(part) for part in chain)
            or len(set(chain)) != len(chain) or (chain and chain[0] != item["group"])):
        raise ValueError("invalid group ancestry; use at most eight levels with matching outer groups")
    item["group_path"] = list(chain)
    labels=item['group_names']
    depth=len(chain) or bool(item['group'])
    if (not isinstance(labels,list) or (labels and len(labels)!=depth)
            or any(not isinstance(label,str) or len(label)>80 or any(ord(c)<32 for c in label) for label in labels)):
        raise ValueError('invalid group names; use one printable name up to 80 characters per ancestor')
    item['group_names']=[label.strip() for label in labels] if any(labels) else []
    if not isinstance(item["origin"], str) or (item["origin"] and not ORIGIN.fullmatch(item["origin"])):
        raise ValueError("invalid origin for a vector made from saved terrain")
    if item["dash"] not in ("solid", "dashed", "dotted"):
        raise ValueError("unknown object line pattern")
    if item["cap"] not in CAPS:
        raise ValueError("unknown object line end")
    if item["join"] not in JOINS:
        raise ValueError("unknown object line corner")
    if item["door_state"] not in DOOR_STATES:
        raise ValueError("unknown door state")
    if not isinstance(item["stair_to"], str) or (item["stair_to"] and not IDENTIFIER.fullmatch(item["stair_to"])):
        raise ValueError("invalid stair link")
    if item["stair_to"] and item["kind"] not in STAIR_KINDS:
        raise ValueError("only stairs and trapdoors lead to another floor")
    item["points"] = _clean_points(item["points"])
    minimum = 3 if item["kind"] == "polygon" else 2
    if item["kind"] in ("path", "polygon") and item["points"] and len(item["points"]) < minimum:
        raise ValueError("a drawing needs at least two points (three for polygons)")
    item["handles"] = clean_handles(item["handles"], item["kind"], item["points"])
    if item["wall"] is not None:
        from .scene_walls import clean_wall
        if (item["kind"] != "path" or item["handles"] or item["dash"] != "solid" or
                len({tuple(p) for p in item["points"]}) < 2):
            raise ValueError("a wall needs a solid path with two distinct points")
        item["wall"] = clean_wall(item["wall"])
    if 'rings' in item:
        from .map_compound import clean_rings
        if isinstance(item['rings'], list) and not item['rings']:
            item.pop('rings')
        else:
            item['rings'] = clean_rings(item['rings'], item['kind'], item['points'], item['handles'])
    from .map_compound import clean_ring_handles, clean_ring_links
    ring_handles = clean_ring_handles(item.get('ring_handles', []), item.get('rings', []))
    ring_links = clean_ring_links(item.get('ring_linked_handles', []), ring_handles, item.get('rings', []))
    for key, value in [('ring_handles', ring_handles), ('ring_linked_handles', ring_links)]:
        if value:
            item[key] = value
        else:
            item.pop(key, None)
    links = clean_linked_handles(item.get('linked_handles', []), item['handles'], item['points'])
    if links:
        item['linked_handles'] = links
    else:
        item.pop('linked_handles', None)
    if assets is not None:
        ids = {asset["id"] for asset in assets}
        if (item["kind"] == "art" and item["asset"] not in ids) or (item["texture"] and item["texture"] not in ids):
            raise ValueError("drawing references missing custom artwork")
    if item["blend"] not in BLENDS:
        raise ValueError("unknown artwork blend mode")
    item["masks"] = clean_masks(item["masks"])
    return item


def clean_objects(value, assets=None):
    from .map_paint import MAX_MASK_POINTS
    if not isinstance(value, list) or len(value) > MAX_OBJECTS:
        raise ValueError(f"use at most {MAX_OBJECTS} map objects")
    if sum(len(ring) for entry in value if isinstance(entry, dict)
           and isinstance(entry.get('rings'), list)
           for ring in entry['rings'] if isinstance(ring, list)) > 8192:
        raise ValueError('composition compound polygons are limited to 8192 anchors')
    seen = set()
    result = [clean_object(entry, seen, assets) for entry in value]
    parents = {}
    names = {}
    for item in result:
        chain = item["group_path"] or ([item["group"]] if item["group"] else [])
        for depth, identifier in enumerate(chain):
            parent = tuple(chain[:depth])
            if identifier in parents and parents[identifier] != parent:
                raise ValueError("a group cannot have conflicting parents")
            parents[identifier] = parent
            name=(item['group_names'] or ['']*len(chain))[depth]
            if name:
                if identifier in names and names[identifier]!=name:raise ValueError('a group cannot have conflicting names')
                names[identifier]=name
    for item in result:
        chain=item['group_path'] or ([item['group']] if item['group'] else [])
        labels=[names.get(identifier,'') for identifier in chain]
        item['group_names']=labels if any(labels) else []
    if sum(len(item["masks"]) for item in result) > MAX_MASK_STROKES:
        raise ValueError(f"composition masks are limited to {MAX_MASK_STROKES} strokes")
    if sum(len(stroke["points"]) for item in result for stroke in item["masks"]) > MAX_MASK_POINTS:
        raise ValueError(f"composition masks are limited to {MAX_MASK_POINTS} points")
    return result


LAYER_DEFAULT = {"id": "base", "name": "Base", "visible": True, "locked": False,
                 "opacity": 1, "blend": "normal", "masks": [], "level": 0}
DEFAULT_LAYERS = [LAYER_DEFAULT]
MAX_LAYERS = 32
#: A drawing layer's floor in a scene: 0 is the ground floor, 1 the floor
#: above, -1 the cellar. A scene shows, renders and exports one floor at a
#: time (``map_scene`` ``level``); a map that is not a scene has one floor.
MIN_LEVEL, MAX_LEVEL = -5, 10


def clean_layers(value, objects):
    """Ordered drawing layers; old documents inherit the editable Base layer."""
    from .cartography import _number
    from .map_paint import clean_layer_masks, LAYER_BLENDS, MAX_MASK_POINTS
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_LAYERS:
        raise ValueError("use 1–32 drawing layers")
    seen, result = set(), []
    for raw in value:
        if (not isinstance(raw, dict) or not {"id", "name", "visible", "locked"} <= set(raw)
                or set(raw) - set(LAYER_DEFAULT)):
            raise ValueError("unknown drawing layer option")
        item = {**LAYER_DEFAULT, **raw, "masks": raw.get("masks", [])}
        identifier, name = item["id"], item["name"]
        if not isinstance(identifier, str) or not IDENTIFIER.fullmatch(identifier) or identifier in seen:
            raise ValueError("invalid or duplicate drawing layer ID")
        if not isinstance(name, str) or not name.strip() or len(name) > 80 or any(ord(c) < 32 for c in name):
            raise ValueError("drawing layers need a printable name of 1–80 characters")
        if any(not isinstance(item[key], bool) for key in ("visible", "locked")):
            raise ValueError("drawing layer flags must be true or false")
        if isinstance(item["opacity"], bool):
            raise ValueError("drawing layer opacity must be a number")
        item["opacity"] = _number(item["opacity"], 0, 1, "drawing layer opacity")
        if item["blend"] not in LAYER_BLENDS:
            raise ValueError("unknown drawing layer blend mode")
        item["masks"] = clean_layer_masks(item["masks"])
        if isinstance(item["level"], bool) or not isinstance(item["level"], (int, float)) \
                or int(item["level"]) != item["level"] or not MIN_LEVEL <= item["level"] <= MAX_LEVEL:
            raise ValueError(f"a drawing layer's floor is a whole number from {MIN_LEVEL} to {MAX_LEVEL}")
        item["level"] = int(item["level"])
        seen.add(identifier)
        result.append({**item, "name": name.strip()})
    if "base" not in seen or any(item.get("layer", "base") not in seen for item in objects):
        raise ValueError("drawing references a missing layer")
    if sum(len(layer["masks"]) for layer in result) > 256:
        raise ValueError("drawing layer masks are limited to 256 strokes and 8192 points")
    if sum(len(stroke["points"]) for layer in result for stroke in layer["masks"]) > MAX_MASK_POINTS:
        raise ValueError("drawing layer masks are limited to 256 strokes and 8192 points")
    return result


MAX_GROUP_FLAGS = 256


def group_chain(item):
    return item.get("group_path") or ([item["group"]] if item.get("group") else [])


#: What an empty group keeps about itself, since it has no members to say it:
#: its name, the groups it sits inside (outermost first) and its layer.
CONTAINER_KEYS = ("name", "parents", "layer")


def clean_groups(value, objects, layers=None):
    """Group-level Hide, Lock, opacity and blend, over members and nested groups.

    Groups exist only through their objects, so a setting is kept only for a
    group some object still belongs to, and only when it differs from the
    default (shown, unlocked, fully opaque, normal): ungrouping or deleting
    the members lets it go. A member's own flags are never rewritten; showing
    the group again shows exactly the members that were shown before.
    Opacity and blend apply to the group drawn as one picture, the way a
    drawing layer's do, so overlapping members do not darken each other.

    The one exception is an empty group made on purpose, to drop artwork
    into later: it has no members to belong to, so it keeps its own name,
    parents and layer here, and is kept until something is put in it. Then
    its members carry that, and the record goes back to plain flags.
    """
    from .map_paint import LAYER_BLENDS
    if not isinstance(value, dict) or len(value) > MAX_GROUP_FLAGS:
        raise ValueError(f"use at most {MAX_GROUP_FLAGS} group visibility and lock settings")
    present = {identifier for item in objects for identifier in group_chain(item)}
    result = {}
    for identifier, flags in value.items():
        if not isinstance(flags, dict) or set(flags) - {"visible", "locked", "opacity", "blend", "clip", *CONTAINER_KEYS} \
                or any(not isinstance(flags.get(key, True if key == "visible" else False), bool)
                       for key in ("visible", "locked")):
            raise ValueError("group visibility and lock must be true or false")
        opacity = flags.get("opacity", 1)
        if type(opacity) not in (int, float) or not math.isfinite(opacity) or not 0 <= opacity <= 1:
            raise ValueError("group opacity must be a number from 0 to 1")
        blend = flags.get("blend", "normal")
        if blend not in LAYER_BLENDS:
            raise ValueError("unknown group blend mode")
        clip = flags.get("clip", "")
        if not isinstance(clip, str) or (clip and not IDENTIFIER.fullmatch(clip)):
            raise ValueError("invalid group clipping mask")
        clean = {"visible": flags.get("visible", True), "locked": flags.get("locked", False)}
        if opacity != 1:
            clean["opacity"] = opacity
        if blend != "normal":
            clean["blend"] = blend
        if clip:
            clean["clip"] = clip
        if identifier in present:
            if clean != {"visible": True, "locked": False}:
                result[identifier] = clean
        elif "layer" in flags:
            result[identifier] = {**clean, **_clean_container(identifier, flags, layers)}
    if sum("layer" in flags for flags in result.values()) > MAX_EMPTY_GROUPS:
        raise ValueError(f"use at most {MAX_EMPTY_GROUPS} empty groups")
    return result


MAX_EMPTY_GROUPS = 64


def _clean_container(identifier, flags, layers):
    """An empty group's own record: a printable name, up to seven parents, a layer."""
    name, parents, layer = flags.get("name", ""), flags.get("parents", []), flags["layer"]
    if not isinstance(identifier, str) or not IDENTIFIER.fullmatch(identifier):
        raise ValueError("invalid empty group ID")
    if not isinstance(name, str) or len(name) > 80 or any(ord(c) < 32 for c in name):
        raise ValueError("empty groups need a printable name up to 80 characters")
    if (not isinstance(parents, list) or len(parents) > 7 or identifier in parents or len(set(parents)) != len(parents)
            or any(not isinstance(part, str) or not IDENTIFIER.fullmatch(part) for part in parents)):
        raise ValueError("invalid empty group parents; use at most seven outer groups")
    if not isinstance(layer, str) or not IDENTIFIER.fullmatch(layer) or (layers is not None and layer not in layers):
        raise ValueError("an empty group names a missing drawing layer")
    return {"name": name.strip(), "parents": list(parents), "layer": layer}


def composite_chain(item, groups):
    """The enclosing groups drawn as one picture, outermost first.

    Only a group with its own opacity, blend or clipping mask needs its
    members flattened before it is laid down; every other group draws
    exactly as it always has.
    """
    return [identifier for identifier in group_chain(item)
            if (groups.get(identifier) or {}).get("opacity", 1) != 1
            or (groups.get(identifier) or {}).get("blend", "normal") != "normal"
            or (groups.get(identifier) or {}).get("clip")]


def group_state(item, groups):
    """Whether any enclosing group hides or locks this item."""
    chain = group_chain(item)
    hidden = any(not (groups.get(identifier) or {}).get("visible", True) for identifier in chain)
    locked = any((groups.get(identifier) or {}).get("locked", False) for identifier in chain)
    return hidden, locked


def link_stairs(objects, layers):
    """Keep only stair links that join two floors, both ways.

    A stair leads to a partner that is itself a stair on another floor and
    leads back. Anything else is let go rather than refused, because it is
    what an ordinary edit leaves behind: a partner deleted, a stair copied
    (the copy names the partner, which names the original), or a layer
    moved to the same floor as the partner.
    """
    floors = {layer["id"]: int(layer.get("level", 0)) for layer in layers}
    by_id = {item["id"]: item for item in objects}
    for item in objects:
        partner = by_id.get(item["stair_to"]) if item["stair_to"] else None
        if item["stair_to"] and not (
                partner is not None and partner["kind"] in STAIR_KINDS
                and partner["stair_to"] == item["id"]
                and floors.get(partner.get("layer", "base"), 0) != floors.get(item.get("layer", "base"), 0)):
            item["stair_to"] = ""
    return objects


def stair_under(appearance, x, y):
    """The linked stair on the shown floor under a point (percent of the
    sheet), or None. Its footprint is the stamp's own square, turned and
    stretched as it is drawn."""
    from .map_scene import ratio
    across, down = ratio(appearance["scene"]["canvas"]) if appearance.get("scene") else (1, 1)
    width, height = 1000.0, 1000.0 * down / across
    for raw in appearance.get("objects") or []:
        if raw.get("kind") not in STAIR_KINDS or not raw.get("stair_to"):
            continue
        item = effective({**DEFAULT, **raw}, appearance)
        if not item["visible"]:
            continue
        dx = (x - item["x"]) / 100 * width
        dy = (y - item["y"]) / 100 * height
        turn = math.radians(item["angle"])
        u = dx * math.cos(turn) + dy * math.sin(turn)
        v = -dx * math.sin(turn) + dy * math.cos(turn)
        scale = width * item["size"] / 200
        if abs(u) <= scale * item["aspect"] and abs(v) <= scale:
            return item
    return None


def floor_of(item, appearance):
    """The floor an object stands on: its drawing layer's."""
    for layer in appearance.get("object_layers", DEFAULT_LAYERS):
        if layer["id"] == item.get("layer", "base"):
            return int(layer.get("level", 0))
    return 0


def shown_floor(appearance):
    """The floor a scene shows, renders and exports."""
    return int((appearance.get("scene") or {}).get("level", 0))


def effective(item, appearance):
    """An item's own flags with its groups' applied (its layer's are separate).

    An object on a floor the scene does not show is not visible: every sheet,
    shadow and tabletop export is of one floor at a time.
    """
    hidden, locked = group_state(item, appearance.get("object_groups") or {})
    elsewhere = floor_of(item, appearance) != shown_floor(appearance)
    return {**item, "visible": item["visible"] and not hidden and not elsewhere,
            "locked": item["locked"] or locked}


def layered_objects(appearance):
    """Resolve stack and flags without rewriting individual object preferences."""
    layers = appearance.get("object_layers", DEFAULT_LAYERS)
    groups = appearance.get("object_groups") or {}
    index = {layer["id"]: (i, layer) for i, layer in enumerate(layers)}
    for item in sorted(appearance["objects"], key=lambda item: index[item.get("layer", "base")][0]):
        layer = index[item.get("layer", "base")][1]
        hidden, locked = group_state(item, groups)
        yield {**item, "visible": item["visible"] and layer["visible"] and not hidden,
               "locked": item["locked"] or layer["locked"] or locked}


def object_paths(item):
    if item.get('rings'):
        return [path(ring, True, True) for ring in item['rings']]
    if item["kind"] in ("path", "polygon") and item.get("points"):
        return [path(item["points"], item["kind"] == "polygon", item["kind"] == "polygon")]
    return SYMBOLS[item["kind"]]["paths"]


def dashed_segments(points, pattern, weight):
    """Continuous dash phase along the whole absolute path, including tile joins."""
    if pattern == "solid":
        yield points
        return
    on, off = (weight * 5, weight * 3) if pattern == "dashed" else (weight, weight * 2)
    phase = 0.0
    for start, end in zip(points, points[1:]):
        start, end = np.asarray(start, dtype=float), np.asarray(end, dtype=float)
        length = float(np.linalg.norm(end - start))
        distance = 0.0
        while distance < length:
            active = phase < on
            step = min(length - distance, (on if active else on + off) - phase)
            if active and step > 1e-8:
                yield [start + (end - start) * distance / length, start + (end - start) * (distance + step) / length]
            distance += step
            phase = (phase + step) % (on + off)
            if step < 1e-8:
                phase = 0 if not active else on


def sheared(item):
    """Whether the object is slanted at all; an unslanted one keeps the old arithmetic."""
    return bool(item.get("shear_x", 0) or item.get("shear_y", 0))


def shear_matrix(item, inverse=False):
    """The slant as a matrix: SVG's skewX(x) skewY(y), [[1 + xy, x], [y, 1]]
    in tangents. Its determinant is one, so it always has an inverse."""
    tx = math.tan(math.radians(item.get("shear_x", 0)))
    ty = math.tan(math.radians(item.get("shear_y", 0)))
    if inverse:
        return np.array([[1.0, -tx], [-ty, 1 + tx * ty]])
    return np.array([[1 + tx * ty, tx], [ty, 1.0]])


def art_transform(item, art, size, origin, width, height, repeat=False):
    """Inverse affine sampling in absolute coordinates keeps tile seams stable."""
    angle = math.radians(item["angle"])
    scale = width * item["size"] / 200
    sx, sy = scale * item["aspect"] * (-1 if item["flip"] else 1), scale
    matrix = np.array([[math.cos(angle) / sx, math.sin(angle) / sx], [-math.sin(angle) / sy, math.cos(angle) / sy]])
    if sheared(item):
        # Undo the turn, then the slant, then the stretch: the forward order
        # (stretch, slant, turn) read backwards.
        unturn = np.array([[math.cos(angle), math.sin(angle)], [-math.sin(angle), math.cos(angle)]])
        matrix = np.diag([1 / sx, 1 / sy]) @ shear_matrix(item, inverse=True) @ unturn
    matrix = np.diag([art.width / 2, art.height / 2]) @ matrix
    offset = matrix @ (np.asarray(origin) - [width * item["x"] / 100, height * item["y"] / 100]) + [art.width / 2, art.height / 2]
    if repeat:
        yy, xx = np.indices(size[::-1], dtype=float)
        ax = np.floor(matrix[0, 0] * xx + matrix[0, 1] * yy + offset[0]).astype(int) % art.width
        ay = np.floor(matrix[1, 0] * xx + matrix[1, 1] * yy + offset[1]).astype(int) % art.height
        return Image.fromarray(np.asarray(art)[ay, ax])
    return art.transform(size, Image.Transform.AFFINE, (*matrix[0], offset[0], *matrix[1], offset[1]), Image.Resampling.BICUBIC)


def tiled_art(art, size, origin, tile):
    """A tiling texture over a sprite at ``origin``: the picture repeats every
    ``tile`` sheet pixels across (its height in proportion) on the sheet's own
    grid, read from a copy filtered down to the tile's size."""
    tile_h = tile * art.height / art.width
    wide, tall = max(1, round(tile)), max(1, round(tile_h))
    if wide < art.width:
        art = art.resize((wide, tall), Image.Resampling.LANCZOS)
    pixels = np.asarray(art.convert("RGBA"))
    ys = np.arange(size[1], dtype=np.float64) + origin[1] + .5
    xs = np.arange(size[0], dtype=np.float64) + origin[0] + .5
    ay = np.floor(ys / tile_h * pixels.shape[0]).astype(int) % pixels.shape[0]
    ax = np.floor(xs / tile * pixels.shape[1]).astype(int) % pixels.shape[1]
    return Image.fromarray(pixels[ay[:, None], ax[None, :]])


def png_size(data):
    """A PNG data URL's width and height, from its header."""
    import base64
    head = base64.b64decode(data.split(",", 1)[1][:44] + "==")[:24]
    return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")


def transform_points(item, points, width, height):
    angle = math.radians(item["angle"])
    rotate = np.array([[math.cos(angle), -math.sin(angle)], [math.sin(angle), math.cos(angle)]])
    scale = width * item["size"] / 200
    factors = [scale * item["aspect"] * (-1 if item["flip"] else 1), scale]
    if sheared(item):
        return np.asarray(points) * factors @ (rotate @ shear_matrix(item)).T + [width * item["x"] / 100, height * item["y"] / 100]
    return np.asarray(points) * factors @ rotate.T + [width * item["x"] / 100, height * item["y"] / 100]


def geometry(item, width, height):
    """Absolute sheet polylines for sight and VTT, curves already flattened."""
    if item.get("wall"):
        from .scene_walls import centreline
        line = transform_points(item, item["points"], width, height)
        return [(np.asarray(run), path([])) for run in centreline(line, item["wall"]["openings"])]
    if item.get('ring_handles'):
        from .map_curves import flatten
        return [(flatten(transform_points(item, ring, width, height), transform_points(item, handles, width, height), True)
                 if handles else transform_points(item, ring, width, height), path([], True, True))
                for ring, handles in zip(item['rings'], item['ring_handles'])]
    if item.get("handles"):
        from .map_curves import flatten
        points = transform_points(item, item["points"], width, height)
        handles = transform_points(item, item["handles"], width, height)
        closed = item["kind"] == "polygon"
        return [(flatten(points, handles, closed), path([], closed, closed))]
    return [(transform_points(item, p["points"], width, height), p) for p in object_paths(item)]


def painted_paths(item, appearance, width, height):
    """The screen and print face has thickness. Sight still follows the path."""
    if not item.get("wall"):
        return geometry(item, width, height)
    from .map_scene import DEFAULT as grid
    from .scene_height import UNIT_METRES
    from .scene_walls import wall_geometry
    scene = {**grid, **appearance.get("scene", {})}
    feet = scene["columns"] * scene["cell_size"] * UNIT_METRES[scene["unit"]] / .3048
    line = transform_points(item, item["points"], width, height)
    wall = wall_geometry(dict(item["wall"], line=line), units_per_ft=width / feet)
    return [(np.asarray(ring), path([], True, True)) for ring in wall["polygons"]]


def line_cap(item):
    """The line end an object draws with, "auto" resolved."""
    if item.get("cap", "auto") != "auto":
        return item["cap"]
    return "round" if item["kind"] == "path" and item["dash"] == "solid" else "butt"


def stroke_polygons(line, width, join, cap, ring=False):
    """The filled shapes that stroke one polyline: a quad per segment, a
    shape per corner and per end, as SVG strokes it. ``ring`` joins the last
    point back to the first instead of capping them."""
    points = [np.asarray(p, dtype=float) for p in line]
    points = [p for i, p in enumerate(points) if i == 0 or np.hypot(*(p - points[i - 1])) > 1e-9]
    if ring and len(points) > 2 and np.hypot(*(points[0] - points[-1])) <= 1e-9:
        points = points[:-1]
    half = width / 2.0
    if len(points) < 2:
        if len(points) == 1 and cap != "butt":
            x, y = points[0]
            return [("circle" if cap == "round" else "polygon",
                     (x, y, half) if cap == "round"
                     else [(x - half, y - half), (x + half, y - half), (x + half, y + half), (x - half, y + half)])]
        return []
    loop = points + [points[0]] if ring else points
    directions = []
    for a, b in zip(loop[:-1], loop[1:]):
        d = b - a
        directions.append(d / np.hypot(*d))
    starts, ends = [p.copy() for p in loop[:-1]], [p.copy() for p in loop[1:]]
    if not ring and cap == "square":
        starts[0] = starts[0] - directions[0] * half
        ends[-1] = ends[-1] + directions[-1] * half
    shapes = []
    for a, b, d in zip(starts, ends, directions):
        n = np.array([-d[1], d[0]]) * half
        shapes.append(("polygon", [tuple(a + n), tuple(b + n), tuple(b - n), tuple(a - n)]))
    corners = range(len(directions)) if ring else range(1, len(directions))
    for index in corners:
        before, after = directions[index - 1], directions[index]
        vertex = loop[index]
        if join == "round":
            shapes.append(("circle", (vertex[0], vertex[1], half)))
            continue
        cross = before[0] * after[1] - before[1] * after[0]
        if abs(cross) < 1e-12 and np.dot(before, after) > 0:
            continue  # straight on: nothing to fill
        side = -1.0 if cross > 0 else 1.0
        n_before = np.array([-before[1], before[0]]) * half * side
        n_after = np.array([-after[1], after[0]]) * half * side
        corner = [tuple(vertex), tuple(vertex + n_before), tuple(vertex + n_after)]
        if join == "miter":
            bisector = n_before + n_after
            length = np.hypot(*bisector)
            cosine = length / (2 * half) if half else 0.0
            # SVG: the miter's length over the stroke width is 1 / sin(theta/2),
            # which is 1 / cos of the half-angle between the two normals.
            if cosine > 1e-9 and 1.0 / cosine <= MITER_LIMIT:
                tip = vertex + bisector / length * (half / cosine)
                corner = [tuple(vertex), tuple(vertex + n_before), tuple(tip), tuple(vertex + n_after)]
        shapes.append(("polygon", corner))
    if not ring and cap == "round":
        for end in (points[0], points[-1]):
            shapes.append(("circle", (end[0], end[1], half)))
    return shapes


def _draw_vectors(sprite, item, paths, offset, weight):
    draw = ImageDraw.Draw(sprite)
    stroke = ImageColor.getrgb(item["stroke"]) + (255,)
    fill = None if item["fill"] == "none" else ImageColor.getrgb(item["fill"]) + (255,)
    if item.get("wall") and not fill:
        fill = stroke
    cap, join = line_cap(item), item.get("join", "round")
    # Round corners with round or flat ends are how every object drew before
    # ends and corners were a choice; they keep drawing exactly that way.
    classic = join == "round" and cap in ("round", "butt")
    if item.get('rings') and fill:
        mask = Image.new('1', sprite.size)
        for points, _spec in paths:
            part = Image.new('1', sprite.size)
            ImageDraw.Draw(part).polygon(
                [tuple(p) for p in np.rint(points).astype(int) - offset], fill=1)
            mask = ImageChops.logical_xor(mask, part)
        sprite.paste(fill, mask=mask)
    for points, spec in paths:
        local = [tuple(p) for p in np.rint(points).astype(int) - offset]
        if spec["closed"]:
            if spec["fill"] and fill and not item.get('rings'):
                draw.polygon(local, fill=fill)
            local.append(local[0])
        absolute = list(points) + ([points[0]] if spec["closed"] else [])
        segments = list(dashed_segments(absolute, item["dash"], weight))
        ring = spec["closed"] and item["dash"] == "solid" and len(segments) == 1
        for segment in segments:
            if not classic:
                for shape, value in stroke_polygons(np.asarray(segment) - offset, weight,
                                                    join, cap, ring=ring):
                    if shape == "circle":
                        x, y, r = value
                        draw.ellipse((x - r, y - r, x + r, y + r), fill=stroke)
                    else:
                        draw.polygon([tuple(p) for p in np.rint(value).astype(int)], fill=stroke)
                continue
            line = [tuple(p) for p in np.rint(segment).astype(int) - offset]
            draw.line(line, fill=stroke, width=weight, joint="curve")
            if cap == "round":
                radius = weight / 2
                for x, y in (line[0], line[-1]):
                    draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=stroke)


def _shadow(sprite, item, blur, dx, dy):
    mask = sprite.getchannel("A").filter(ImageFilter.GaussianBlur(float(blur)))
    shade = Image.new("RGBA", sprite.size, ImageColor.getrgb(item["shadow_color"]) + (0,))
    shifted = Image.new("L", sprite.size)
    shifted.paste(mask, (dx, dy))
    shade.putalpha(shifted.point(lambda a: round(a * item["shadow"])))
    shade.alpha_composite(sprite)
    return shade


def render_objects(window, cache):
    from . import map_paint, map_clips
    width, height = (window.plan["resolution"][k] for k in ("width", "height"))
    key = "map_object_geometry"
    if key not in cache:
        appearance = window.plan["appearance"]
        # Index once by layer, preserving each layer's paint order.
        # Keep the bounds with the paths so subsequent export tiles
        # can reject a stamp without concatenating its points again.
        by_layer = {}
        for raw in appearance["objects"]:
            item = effective(raw, appearance)
            if not item["visible"]:
                continue
            paths = painted_paths(item, appearance, width, height)
            if not paths:
                continue
            points = np.concatenate([line for line, _ in paths])
            bounds = (*points.min(axis=0), *points.max(axis=0))
            by_layer.setdefault(item.get("layer", "base"), []).append((item, paths, bounds))
        cache[key] = by_layer
    image = Image.new("RGBA", window.size)
    ox, oy = window.origin
    def drawn(item, slot="asset"):
        # The art's two units across, in sheet pixels along its longer side:
        # a stamp drawn larger than its working copy is drawn from its original.
        if slot == "texture" and item.get("texture_tile"):
            return width * item["texture_tile"] / 100
        return width * item["size"] / 100 * max(abs(item["aspect"]), 1)

    if "map_art_reader" not in cache:
        from .map_art import ArtReader
        folder = window.plan.get("world_dir")
        demands = [(item[slot], drawn(item, slot)) for rows in cache[key].values() for item, _, _ in rows
                   for slot in ("asset", "texture") if item.get(slot)]
        cache["map_art_reader"] = ArtReader(window.plan["appearance"].get("assets", []),
                                            os.path.join(folder, "map_documents") if folder else None,
                                            demands)
    reader = cache["map_art_reader"]

    def art(identifier, item, slot="asset"):
        return reader(identifier, drawn(item, slot))

    groups = window.plan["appearance"].get("object_groups") or {}
    clips = map_clips.by_id(window.plan["appearance"])
    floor = shown_floor(window.plan["appearance"])
    for layer in window.plan["appearance"].get("object_layers", DEFAULT_LAYERS):
        # One floor at a time: the others are drawn when the scene shows them.
        if not layer["visible"] or int(layer.get("level", 0)) != floor:
            continue
        layer_image = Image.new("RGBA", window.size)
        # The layer's painting goes down first, under its stamps and shapes,
        # and takes the layer's opacity, blend and mask with them.
        from . import map_painting
        layer_image = map_painting.draw_layer(layer_image, window, layer["id"], cache)
        # Groups with their own opacity or blend, open around the current
        # object: each draws into its own picture, laid down when it closes.
        stack = []

        def close_to(depth):
            while len(stack) > depth:
                identifier, picture = stack.pop()
                flags = groups.get(identifier) or {}
                if flags.get("opacity", 1) < 1:
                    picture.putalpha(picture.getchannel("A").point(
                        lambda a, share=flags["opacity"]: round(a * share)))
                if flags.get("clip"):
                    picture = map_clips.apply(picture, clips[flags["clip"]], window.origin, width, height)
                map_paint.composite(stack[-1][1] if stack else layer_image, picture, (0, 0),
                                    flags.get("blend", "normal"))

        for item, paths, bounds in cache[key].get(layer["id"], ()):
            chain = composite_chain(item, groups)
            depth = 0
            while depth < min(len(stack), len(chain)) and stack[depth][0] == chain[depth]:
                depth += 1
            close_to(depth)
            stack.extend((identifier, Image.new("RGBA", window.size)) for identifier in chain[depth:])
            target = stack[-1][1] if stack else layer_image
            weight = max(1, round(width / 1000 * item["width"]))
            xmin, ymin, xmax, ymax = bounds
            blur = width / 1000 * item["shadow_blur"]
            dx, dy = (round(width / 1000 * item[k]) for k in ("shadow_x", "shadow_y"))
            # The sprite extends past the tile by the reach of its shadow and blur,
            # so effects that spill in from a neighbouring tile are included.
            halo = math.ceil(blur * 4 + max(abs(dx), abs(dy))) + 3 if item["shadow"] and item["blend"] != "erase" else 0
            halo += math.ceil(width / 1000 * item["blur"] * 4) + 3 if item["blur"] else 0
            left = max(ox - halo, math.floor(xmin) - weight - halo - 2)
            top = max(oy - halo, math.floor(ymin) - weight - halo - 2)
            right = min(ox + window.size[0] + halo, math.ceil(xmax) + weight + halo + 3)
            bottom = min(oy + window.size[1] + halo, math.ceil(ymax) + weight + halo + 3)
            if right <= left or bottom <= top:
                continue
            sprite = Image.new("RGBA", (right - left, bottom - top))
            if item["kind"] == "art" and item["asset"]:
                sprite = art_transform(item, art(item["asset"], item), sprite.size, (left, top), width, height)
            else:
                _draw_vectors(sprite, item, paths, [left, top], weight)
                if item["texture"]:
                    if item.get("texture_tile"):
                        texture = tiled_art(art(item["texture"], item, "texture"), sprite.size, (left, top),
                                            width * item["texture_tile"] / 100)
                    else:
                        texture = art_transform(item, art(item["texture"], item), sprite.size, (left, top), width, height, repeat=True)
                    texture.putalpha(ImageChops.multiply(texture.getchannel("A"), sprite.getchannel("A")))
                    sprite = texture
            if item["blur"]:
                sprite = sprite.convert("RGBa").filter(ImageFilter.GaussianBlur(float(width / 1000 * item["blur"]))).convert("RGBA")
            sprite = map_paint.apply_masks(sprite, item, (left, top), width, height)
            if item["shadow"] and item["blend"] != "erase":
                sprite = _shadow(sprite, item, blur, dx, dy)
            if item["opacity"] < 1:
                sprite.putalpha(sprite.getchannel("A").point(lambda a: round(a * item["opacity"])))
            if item.get("clip"):
                # Cut last, shadow and all, as the SVG clip path on the object's group.
                sprite = map_clips.apply(sprite, clips[item["clip"]], (left, top), width, height)
            map_paint.composite(target, sprite, (left - ox, top - oy), item["blend"])
        close_to(0)
        map_paint.apply_layer_masks(layer_image, layer, window.origin, width, height)
        if layer["opacity"] < 1:
            layer_image.putalpha(layer_image.getchannel("A").point(lambda a: round(a * layer["opacity"])))
        map_paint.composite(image, layer_image, (0, 0), layer["blend"])
    from . import map_reference
    specs = [spec for spec in map_reference.every(window.plan["appearance"]) if spec["export"]]
    if not specs:
        return np.asarray(image)
    # A reference calibrated to the world is drawn from its control points
    # only where the sheet is the world's own longitude/latitude grid.
    geographic = (window.plan.get("coordinates") or {}).get("space", "geographic") == "geographic"
    reference = map_reference.render(specs[0],width,height,window.size,window.origin,cache,geographic)
    for spec in specs[1:]:
        reference.alpha_composite(map_reference.render(spec,width,height,window.size,window.origin,cache,geographic))
    reference.alpha_composite(image)
    return np.asarray(reference)


def _svg_transform(item, width, height):
    scale = width * item["size"] / 200
    # Only a slanted object says so, so every other object's transform reads as before.
    slant = "".join(f"{name}({item[key]}) " for name, key in (("skewX", "shear_x"), ("skewY", "shear_y"))
                    if item.get(key, 0))
    return (f'translate({width * item["x"] / 100} {height * item["y"] / 100}) rotate({item["angle"]}) {slant}'
            f'scale({scale * item["aspect"] * (-1 if item["flip"] else 1)} {scale})')


def _svg_text(root):
    """Stream deep eraser stacks without Python's recursive XML serializer."""
    from io import StringIO
    from xml.sax.saxutils import XMLGenerator
    output = StringIO()
    writer = XMLGenerator(output, encoding="utf-8", short_empty_elements=True)

    def start(element):
        writer.startElement(element.tag, element.attrib)
        if element.text:
            writer.characters(element.text)

    start(root)
    stack = [(root, iter(root))]
    while stack:
        element, children = stack[-1]
        child = next(children, None)
        if child is not None:
            start(child)
            stack.append((child, iter(child)))
        else:
            writer.endElement(element.tag)
            if element.tail:
                writer.characters(element.tail)
            stack.pop()
    return output.getvalue()


def _svg_art(appearance, used, width, folder):
    """Each used artwork as the SVG embeds it.

    Artwork drawn no larger than its working copy is embedded as that copy,
    as it always was. Artwork imported larger and drawn larger on this sheet
    is embedded as its original reduced to the largest size the sheet draws
    it (``map_art.ArtReader``'s own reduction), so an SVG opened in a vector
    editor holds the artist's pixels, not the 512-pixel working copy.
    """
    import base64
    import io
    from .map_art import ArtReader, MAX_SIDE
    assets = {a["id"]: a for a in appearance.get("assets", [])}
    drawn = {}
    for item in appearance["objects"]:
        for key in ("asset", "texture"):
            if item[key]:
                size = width * item["size"] / 100 * max(abs(item["aspect"]), 1)
                drawn[item[key]] = max(drawn.get(item[key], 0), size)
    wanted = {i: drawn.get(i, 0) for i in used if assets[i].get("original") and drawn.get(i, 0) > MAX_SIDE}
    reader = ArtReader(list(assets.values()), folder, list(wanted.items())) if wanted and folder else None
    hrefs = {}
    for identifier in sorted(used):
        hrefs[identifier] = assets[identifier]["data"]
        if reader is not None and identifier in wanted:
            image = reader(identifier, wanted[identifier])
            if image.width > MAX_SIDE:
                buffer = io.BytesIO()
                image.save(buffer, format="PNG", compress_level=6)
                hrefs[identifier] = "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
    return hrefs


def svg_document(appearance, width, height, folder=None, layer_ids=()):
    """Editable drawing layer with self-contained raster art and safe SVG geometry.

    ``folder`` is where the project keeps its artwork originals; ``layer_ids``
    are the sheet's layers (they say whether it is a scene, for painting).
    """
    from . import map_paint, map_clips, map_painting
    root = ET.Element("svg", {"xmlns": "http://www.w3.org/2000/svg", "width": str(width), "height": str(height),
                              "viewBox": f"0 0 {width} {height}"})
    ET.SubElement(root, "desc").text = ("CartoVox author decorations; not simulated terrain or settlement data. "
                                        "Apply the composition global filter after combining layers.")
    defs = ET.SubElement(root, "defs")
    used = {item[key] for item in appearance['objects'] for key in ('asset', 'texture') if item[key]}
    hrefs = _svg_art(appearance, used, width, folder)
    assets_by_id = {asset["id"]: asset for asset in appearance.get("assets", [])}
    for identifier in sorted(used):
        ET.SubElement(defs, 'image', {'id': 'asset-' + identifier, 'href': hrefs[identifier],
            'x': '-1', 'y': '-1', 'width': '2', 'height': '2', 'preserveAspectRatio': 'none'})
    clipping = {item["clip"] for item in appearance["objects"] if item.get("clip")} | {
        flags["clip"] for flags in (appearance.get("object_groups") or {}).values() if flags.get("clip")}
    map_clips.svg_clip_paths(defs, appearance.get("clip_masks") or [], clipping, width, height)
    style = appearance.get("layer_styles", {}).get("objects", {})
    parent = ET.SubElement(root, "g", {"opacity": str(style.get("opacity", 1)), "style": "isolation:isolate"})
    if style.get("color"):
        tint = ET.SubElement(defs, "filter", {"id": "layer-tint", "color-interpolation-filters": "sRGB"})
        ET.SubElement(tint, "feFlood", {"flood-color": style["color"], "result": "ink"})
        ET.SubElement(tint, "feComposite", {"in": "ink", "in2": "SourceGraphic", "operator": "in"})
        parent.set("filter", "url(#layer-tint)")
    from . import map_reference
    references = [spec for spec in map_reference.every(appearance) if spec["export"]]
    geographic = ((appearance.get("scene") or {}).get("space") != "local"
                  and not {"scene", "scene_grid"} & set(layer_ids))
    for index, reference in enumerate(references):
        map_reference.svg(parent,reference,width,height,index,geographic)
    if references:
        parent = ET.SubElement(parent,"g",{"style":"isolation:isolate"})
    layers = appearance.get("object_layers", DEFAULT_LAYERS)
    floor = shown_floor(appearance)
    for layer in layers:
        # Every floor is kept in the file, each on its own layers; only the
        # floor the scene shows is displayed, as in the rendered sheet.
        shown = layer["visible"] and int(layer.get("level", 0)) == floor
        attrs = {"data-layer": layer["id"], "data-layer-name": layer["name"],
                 "data-locked": str(layer["locked"]).lower(),
                 "data-floor": str(int(layer.get("level", 0))),
                 "data-mask-strokes": str(len(layer["masks"])), "opacity": str(layer["opacity"]),
                 "display": "inline" if shown else "none", "style": "isolation:isolate"}
        if layer["blend"] != "normal":
            attrs["style"] += ";mix-blend-mode:" + layer["blend"]
        layer_group = ET.SubElement(parent, "g", attrs)
        if layer["masks"]:
            identifier = "layer-mask-" + layer["id"]
            map_paint.svg_layer_mask(defs, identifier, layer, width, height)
            layer_group.set("mask", f"url(#{identifier})")
        # The layer's painting, under its stamps and shapes as on the sheet:
        # brushes are pixels by nature, so it is one picture at the SVG's size.
        painted = map_painting.layer_picture(appearance, layer["id"], width, height, layer_ids, folder)
        if painted is not None:
            ET.SubElement(layer_group, "image", {"href": painted, "x": "0", "y": "0", "width": str(width),
                                                 "height": str(height), "data-painting": layer["id"],
                                                 "preserveAspectRatio": "none"})
        groups = appearance.get("object_groups") or {}
        stack = []
        for item in (effective(raw, appearance) for raw in appearance["objects"]):
            if item.get("layer", "base") != layer["id"]:
                continue
            # A group with its own opacity or blend is one <g>, so it is
            # flattened before it is laid down, as in the raster.
            chain = composite_chain(item, groups)
            depth = 0
            while depth < min(len(stack), len(chain)) and stack[depth][0] == chain[depth]:
                depth += 1
            del stack[depth:]
            for identifier in chain[depth:]:
                flags = groups[identifier]
                attrs = {"data-composite-group": identifier, "opacity": str(flags.get("opacity", 1)),
                         "style": "isolation:isolate"}
                if flags.get("blend", "normal") != "normal":
                    attrs["style"] += ";mix-blend-mode:" + flags["blend"]
                if flags.get("clip"):
                    attrs["clip-path"] = f'url(#clip-{flags["clip"]})'
                stack.append((identifier, ET.SubElement(stack[-1][1] if stack else layer_group, "g", attrs)))
            group = ET.SubElement(stack[-1][1] if stack else layer_group, "g", {"id": "object-" + item["id"], "opacity": str(item["opacity"]),
                                                "display": "inline" if item["visible"] else "none", "data-group": item["group"], "data-group-path": "/".join(item.get("group_path") or ([item["group"]] if item["group"] else [])), "data-group-names": json.dumps(item.get("group_names", []),ensure_ascii=False), "data-object-layer": item.get("layer", "base"),
                                                "data-locked": str(item["locked"] or layer["locked"]).lower()})
            if item.get("clip"):
                group.set("clip-path", f'url(#clip-{item["clip"]})')
            ET.SubElement(group, "title").text = item["name"]
            transform = _svg_transform(item, width, height)
            drawing = map_paint.svg_content_parent(group, defs, item, width, height)
            texture = item["texture"] if item["kind"] != "art" else ""
            if texture and item.get("texture_tile"):
                # Tiled on the sheet's own grid, as the picture is rendered.
                across, down = png_size(assets_by_id[texture]["data"])
                tile = width * item["texture_tile"] / 100
                tile_h = tile * down / across
                pattern = ET.SubElement(defs, "pattern", {"id": "texture-" + item["id"], "patternUnits": "userSpaceOnUse",
                                                          "x": "0", "y": "0", "width": f"{tile:.4f}", "height": f"{tile_h:.4f}"})
                ET.SubElement(pattern, 'use', {'href': '#asset-' + texture,
                                               'transform': f"translate({tile / 2:.4f} {tile_h / 2:.4f}) scale({tile / 2:.4f} {tile_h / 2:.4f})"})
            elif texture:
                pattern = ET.SubElement(defs, "pattern", {"id": "texture-" + item["id"], "patternUnits": "userSpaceOnUse",
                                                          "x": "-1", "y": "-1", "width": "2", "height": "2",
                                                          "patternTransform": transform})
                ET.SubElement(pattern, 'use', {'href': '#asset-' + texture})
            ink = "url(#texture-" + item["id"] + ")" if texture else style.get("color", item["stroke"])
            if item["kind"] == "art" and item["asset"]:
                ET.SubElement(drawing, 'use', {'href': '#asset-' + item['asset'], 'transform': transform})
            else:
                weight = max(1, round(width / 1000 * item["width"]))
                vector_paths = painted_paths(item, appearance, width, height)
                for index, (points, spec) in enumerate(vector_paths):
                    filled = spec["fill"] and item["fill"] != "none"
                    path_attrs = {"points": " ".join(f"{x:.4f},{y:.4f}" for x, y in points), "stroke": ink,
                             "fill": (ink if texture else style.get("color", item["fill"])) if filled else "none",
                             "stroke-width": str(weight), "stroke-linejoin": item.get("join", "round"),
                             "stroke-linecap": line_cap(item)}
                    if item.get("wall") and not filled:
                        path_attrs["fill"] = ink
                    if item.get("join") == "miter":
                        path_attrs["stroke-miterlimit"] = f"{MITER_LIMIT:g}"
                    if item["dash"] != "solid":
                        path_attrs["stroke-dasharray"] = f"{weight * 5} {weight * 3}" if item["dash"] == "dashed" else f"{weight} {weight * 2}"
                    if item.get('rings'):
                        if index:
                            continue
                        path_attrs.pop('points')
                        path_attrs['d'] = ' '.join(
                            'M ' + ' L '.join(f'{x:.17g},{y:.17g}' for x, y in ring) + ' Z'
                            for ring, _spec in vector_paths)
                        if item.get('ring_handles'):
                            from .map_curves import svg_path
                            path_attrs['d'] = ' '.join(
                                svg_path(transform_points(item, ring, width, height), transform_points(item, handles, width, height), True)
                                if handles else 'M '+' L '.join(f'{x:.17g},{y:.17g}' for x, y in transform_points(item, ring, width, height))+' Z'
                                for ring, handles in zip(item['rings'], item['ring_handles']))
                        path_attrs['fill-rule'] = 'evenodd'
                        ET.SubElement(drawing, 'path', path_attrs)
                    elif item.get("handles"):
                        from .map_curves import svg_path
                        path_attrs.pop("points")
                        path_attrs["d"] = svg_path(transform_points(item, item["points"], width, height),
                                                   transform_points(item, item["handles"], width, height),
                                                   item["kind"] == "polygon")
                        ET.SubElement(drawing, "path", path_attrs)
                    else:
                        ET.SubElement(drawing, "polygon" if spec["closed"] else "polyline", path_attrs)
            map_paint.svg_erase(layer_group, group, defs, item, width, height)
    return _svg_text(root)
