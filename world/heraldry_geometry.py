"""Heraldic outlines in the shield's 200 by 240 drawing space.

Both exporters draw these paths. Partition lines are sampled in the local
frame of each edge, including diagonals and the edges of repeated figures.
"""
from __future__ import annotations

import math

SHIELDS = {
    "english": "M4 6 Q100 35 196 6 V116 Q196 201 100 236 Q4 201 4 116Z",
    "polish": "M4 4 H196 Q166 34 196 82 V151 Q196 207 137 211 Q110 214 100 237 Q90 214 63 211 Q4 207 4 151 V82 Q34 34 4 4Z",
    "swiss": "M4 4 Q45 23 100 4 Q155 23 196 4 L186 133 Q182 195 100 236 Q18 195 14 133Z",
    "tournament": "M4 4 Q100 28 196 4 L189 130 Q186 205 100 236 Q7 197 8 110 V75 C68 78 62 27 7 32Z",
    "lozenge": "M100 4 L196 120 100 236 4 120Z",
    "roundel": "M4 120 A96 96 0 1 1 196 120 A96 96 0 1 1 4 120Z",
    "oval": "M8 120 A92 116 0 1 1 192 120 A92 116 0 1 1 8 120Z",
    "banner": "M4 24 H196 V216 H4Z",
    "horse-head": "M100 4 Q139 31 177 9 Q158 60 196 80 C169 141 207 192 136 209 L100 236 64 209 C-7 192 31 141 4 80 Q42 60 23 9 Q61 31 100 4Z",
    "iberian": "M4 4 H196 V140 A96 96 0 0 1 4 140Z",
    "pavise": "M8 24 Q8 12 23 12 H80 L88 4 H112 L120 12 H177 Q192 12 192 24 V208 Q190 228 120 228 L112 236 H88 L80 228 Q10 228 8 208Z",
}

DIVISIONS = ("gyronny", "tierced per pale", "tierced per fess", "tierced per pall",
             "lozengy", "fusilly", "per chevron inverted", "per pile", "chapé", "chaussé",
             "barry-bendy", "pily", "bendy sinister", "per pall inverted", "per pile inverted",
             "per chevron double", "quarterly of n", "paly-bendy")
COUNTS = {"gyronny": (6, 8, 12), "quarterly of n": (6, 8, 9, 12, 16),
          **{k: (4, 6, 8, 10, 12) for k in ("paly", "barry", "bendy", "bendy sinister", "pily")}}
ORDINARIES = ("pall", "orle", "tressure", "canton", "quarter", "flaunches", "fret", "chevronel",
              "bar", "bendlet", "pallet", "gyron", "inescutcheon", "billet", "label")
LINES = ("plain", "wavy", "engrailed", "invected", "embattled", "indented", "dancetty",
         "nebuly", "raguly", "dovetailed", "potenty", "urdy")
# One repeat, as fractions of the length and multiples of the amplitude.
PROFILES = {
    "embattled": ((.25, 0), (.25, 1), (.75, 1), (.75, 0)),
    "indented": ((.25, 1), (.75, -1)),
    "dancetty": ((.25, 1), (.75, -1)),
    "nebuly": ((.19, 0), (.11, .6), (.16, 1), (.33, 1.2), (.46, .93), (.47, .5),
               (.37, 0), (.63, 0), (.53, -.5), (.54, -.93), (.67, -1.2), (.84, -1), (.89, -.6), (.81, 0)),
    "raguly": ((.18, 0), (.44, 1.3), (.78, 1.3), (.52, 0)),
    "dovetailed": ((.35, 0), (.15, 1.25), (.85, 1.25), (.65, 0)),
    "potenty": ((.37, 0), (.37, .7), (.13, .7), (.13, 1.4), (.87, 1.4), (.87, .7), (.63, .7), (.63, 0)),
    "urdy": ((.33, 0), (.18, .65), (.5, 1.6), (.82, .65), (.67, 0)),
}
for style, sign in (("engrailed", 1), ("invected", -1)):
    PROFILES[style] = tuple(((1 - math.cos(i * math.pi / 10)) / 2, sign * math.sin(i * math.pi / 10))
                            for i in range(1, 10))
PROFILES["wavy"] = tuple((i / 16, math.sin(i * math.pi / 8)) for i in range(1, 16))


def edge(a, b, line, depth=5):
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = math.hypot(dx, dy)
    if line != "plain" and length >= 10:
        repeats = max(1, round(length / (54 if line == "dancetty" else 23)))
        amp = min(depth * (2 if line == "dancetty" else 1), length / repeats * .24) / length
        for i in range(repeats):
            for u, v in (*PROFILES[line], (1, 0)):
                t = (i + u) / repeats
                yield a[0] + dx*t - dy*amp*v, a[1] + dy*t + dx*amp*v
    else:
        yield b


def path(points):
    return "M" + " ".join(f"{x:.2f},{y:.2f}" for x, y in points) + "Z"


def polygon(points, line="plain", depth=5):
    return path(p for a, b in zip(points, points[1:] + points[:1])
                for p in edge(a, b, interior(a, b, line), depth))


def interior(a, b, line):
    # Do not scallop the outside of a field where it meets the clipping box.
    if (a[0] == b[0] and a[0] in (0, 200)) or (a[1] == b[1] and a[1] in (0, 240)):
        return "plain"
    return line


def fields(field):
    """One compound path per additional tincture, in field order."""
    kind, line = field["division"], field.get("line", "plain")
    n = field.get("count", 8 if kind in ("gyronny", "barry") else 6)
    if kind == "plain":
        return []
    tl, tr, bl, br, c = (0, 0), (200, 0), (0, 240), (200, 240), (100, 120)
    simple = {
        "per pale": [(100, 0), tr, br, (100, 240)],
        "per fess": [(0, 120), (200, 120), br, bl],
        "per bend": [tl, br, bl], "per bend sinister": [tr, br, bl],
        "per chevron": [(0, 174), (100, 76), (200, 174), br, bl],
        "per chevron inverted": [tl, tr, (200, 66), (100, 164), (0, 66)],
        "per pile": [(32, 0), (168, 0), (100, 222)],
        "chapé": [tl, tr, br, (100, 0), bl],
        "chaussé": [tl, (100, 240), tr, br, bl],
        "per chevron double": [(0, 136), (50, 70), (100, 136), (150, 70), (200, 136), br, bl],
        "per pile inverted": [(32, 240), (100, 18), (168, 240)],
    }
    if kind in simple:
        return [polygon(simple[kind], line)]
    if kind == "per saltire":
        cells = [[tl, c, bl], [tr, br, c]]
    elif kind.startswith("tierced") or kind == "per pall inverted":
        if kind == "tierced per pall":
            cells = [[tl, c, (100, 240), bl], [tr, br, (100, 240), c]]
        elif kind == "per pall inverted":
            cells = [[bl, tl, (100, 0), c], [br, c, (100, 0), tr]]
        elif kind == "tierced per pale":
            cells = [[(x, 0), (x+67, 0), (x+67, 240), (x, 240)] for x in (66, 133)]
        else:
            cells = [[(0, y), (200, y), (200, y+80), (0, y+80)] for y in (80, 160)]
        # Give the two adjoining regions exactly the same seam.
        a, b = cells
        seam = {tuple(sorted((p, q))) for p, q in zip(a, a[1:] + a[:1])}
        def tier(points, second):
            for p, q in zip(points, points[1:] + points[:1]):
                if second and tuple(sorted((p, q))) in seam:
                    yield from list(reversed([q, *edge(q, p, line)]))[1:]
                else:
                    yield from edge(p, q, interior(p, q, line))
        return [path(tier(a, False)), path(tier(b, True))]
    elif kind == "gyronny":
        def ray(i):
            angle = math.tau*i/n - math.pi/2
            return 100+180*math.cos(angle), 120+180*math.sin(angle)
        cells = [[c, ray(i), ray(i+1)] for i in range(1, n, 2)]
    elif kind == "pily":
        cells = [[(200*i/n, 0), (200*(i+2)/n, 0), (200*(i+1)/n, 240)] for i in range(0, n, 2)]
    elif kind in ("paly", "barry", "bendy", "bendy sinister"):
        def stripe(i, t):
            if kind == "barry":
                return 200*t, 240*i/n
            if kind == "paly":
                return 200*i/n, 240*t
            x = 400*i/n-200+200*t
            return (200-x if kind == "bendy sinister" else x), 240*t
        cells = [[stripe(i, 0), stripe(i+1, 0), stripe(i+1, 1), stripe(i, 1)] for i in range(1, n, 2)]
    elif kind in ("lozengy", "fusilly"):
        w = 20 if kind == "lozengy" else 12
        cells = [[(x, y-25), (x+w, y), (x, y+25), (x-w, y)]
                 for x in range(0, 220, 2*w) for y in range(0, 270, 50)]
    elif kind in ("barry-bendy", "paly-bendy"):
        def grid(i, j):
            if kind == "barry-bendy":
                return i*40+j*30, j*30
            return i*32, j*40+i*32
        cells = [[grid(i,j), grid(i+1,j), grid(i+1,j+1), grid(i,j+1)]
                 for i in range(-6, 7) for j in range(-6, 8)
                 if (i+j)%2 and -75 < grid(i,j)[0] < 205 and -75 < grid(i,j)[1] < 245]
    else:
        cols, rows = {"quarterly": (2, 2), "chequy": (5, 6)}.get(
            kind, (math.isqrt(n), n//math.isqrt(n)))
        w, h = 200/cols, 240/rows
        cells = [[(i*w,j*h), ((i+1)*w,j*h), ((i+1)*w,(j+1)*h), (i*w,(j+1)*h)]
                 for i in range(cols) for j in range(rows) if (i+j)%2]
    return [" ".join(polygon(cell, line, 3 if len(cells) > 6 else 5) for cell in cells)]


def ordinary(kind, line, shield):
    """Separate paths are united, subpaths within one path use even-odd fill."""
    if kind in ("bordure", "orle", "tressure"):
        from .heraldry_png import subpaths
        outline = subpaths(shield)[0]
        def inset(factor):
            points = [(100+(x-100)*factor, 120+(y-120)*factor) for x, y in outline]
            if line == "plain":
                return path(points)
            # Flattened curves contain short segments. Resample along arc length
            # so the line repeats around the whole rim, corners included.
            chain = [points[0]]
            for p in points[1:]:
                if math.dist(chain[-1], p) >= 16:
                    chain.append(p)
            return polygon(chain, line, 2)
        outer, inner = {"bordure": (1, .79), "orle": (.86, .75), "tressure": (.86, .80)}[kind]
        return [(shield if outer == 1 else inset(outer)) + inset(inner)]
    if kind in ("fess", "bar", "pale", "pallet", "bend", "bendlet", "bend sinister", "chief"):
        r = 11 if kind in ("bar", "pallet", "bendlet") else 24
        if kind == "chief":
            points = [(-10,-10), (210,-10), (210,68), (-10,68)]
        elif kind in ("pale", "pallet"):
            points = [(100-r,-10), (100+r,-10), (100+r,250), (100-r,250)]
        elif kind.startswith("bend"):
            points = [(-30,-36-r*1.5), (230,276-r*1.5), (230,276+r*1.5), (-30,-36+r*1.5)]
            if kind == "bend sinister":
                points = [(200-x, y) for x, y in reversed(points)]
        else:
            points = [(-10,110-r), (210,110-r), (210,110+r), (-10,110+r)]
        return [polygon(points, line)]
    if kind in ("cross", "saltire"):
        points = [(78,-60), (122,-60), (122,98), (280,98), (280,142), (122,142),
                  (122,300), (78,300), (78,142), (-80,142), (-80,98), (78,98)]
        if kind == "saltire":
            points = [(100+(x-y+20)/1.414, 120+(x+y-220)/1.414) for x,y in points]
        return [polygon(points, line)]
    if kind in ("chevron", "chevronel"):
        r = 13 if kind == "chevronel" else 27
        return [polygon([(-8,166-r), (100,65-r), (208,166-r), (208,166+r), (100,65+r), (-8,166+r)], line)]
    if kind == "flaunches":
        return [polygon([(x, -10), *[(x+s*62*math.sin(math.pi*i/12), i*20) for i in range(13)]], line, 3)
                for x,s in ((-8,1), (208,-1))]
    if kind == "fret":
        return [polygon([(100,35),(178,115),(100,195),(22,115)],line,3)
                + polygon([(100,60),(153,115),(100,170),(47,115)],line,3),
                *ordinary("bendlet",line,shield),
                polygon([(215,-30),(215,4),(-15,274),(-15,240)],line,3)]
    figures = {
        "pile": [(22,-10), (178,-10), (100,225)],
        "pall": [(-16,4),(10,-19),(100,78),(190,-19),(216,4),(121,112),(121,250),(79,250),(79,112)],
        "canton": [(-8,-8),(68,-8),(68,72),(-8,72)],
        "quarter": [(-8,-8),(100,-8),(100,120),(-8,120)],
        "gyron": [(-8,-8),(100,120),(-8,120)],
        "inescutcheon": [(56,60),(144,60),(144,115),(136,140),(120,160),(100,172),(80,160),(64,140),(56,115)],
        "billet": [(70,66),(130,66),(130,166),(70,166)],
        "label": [(18,39),(182,39),(182,51),(166,51),(175,83),(139,83),(148,51),(109,51),
                  (118,83),(82,83),(91,51),(52,51),(61,83),(25,83),(34,51),(18,51)],
    }
    return [polygon(figures[kind], line, 3)]
