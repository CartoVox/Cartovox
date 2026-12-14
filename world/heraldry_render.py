"""Draw one achievement as SVG or PNG from the same paths and clip stack."""
from __future__ import annotations

import hashlib
import io
import json
import math
from contextlib import contextmanager
from functools import lru_cache
from html import escape

from . import heraldry_charges as art, heraldry_geometry as geo, heraldry_workshop as workshop
from .glyph_fallback import draw_text as draw_fallback_text

INK = "#231c1b"
GOLD = "#e8b849"
PAPER = "#fff1c8"


def proper(kind):
    if kind in art.PLANTS or kind in ("tree", "dragon", "wyvern"):
        return {"rose":"#bf253e", "apple":"#c13528", "pomegranate":"#ab1924", "grapes":"#7e4485",
                "thistle":"#795291", "wheat ear":GOLD, "acorn":"#a16026"}.get(kind, "#357341")
    if kind in art.WATER or kind in ("fish", "wave"):
        return "#458aa3"
    if kind in art.BEASTS or kind in art.BIRDS:
        return {"unicorn":PAPER, "swan":PAPER, "dove":PAPER, "raven":INK, "fox":"#ca5022",
                "wolf":"#707477", "elephant":"#707477", "bear":"#693a20", "boar":"#653a26",
                "horse":"#904934", "stag":"#99572b"}.get(kind, "#c68831")
    if kind in ("flame", "heart", "volcano", "torch"):
        return "#d44818"
    if kind in ("ship", "galley", "book", "wheel", "harp", "bridge"):
        return "#96502a"
    if kind in ("castle","tower","sword","anchor","hammer","spear","axe","moon","helmet","cloud"):
        return "#9ca5ae"
    return GOLD


def layout(extras):
    """Keep the familiar 5:6 footprint, including on cards and in books."""
    top = (72 if extras.get("helm") else 0) + (83 if extras.get("crest") else 0)
    top += (31 if extras.get("coronet") else 0) + (43 if extras.get("crown") else 0)
    top = max(top, 28 if extras.get("mantling") else 0)
    bottom = (34 if extras.get("compartment") else 12 if extras.get("left") or extras.get("right") else 0) + (58 if extras.get("motto") else 0)
    side = (114 if extras.get("left") or extras.get("right") else
            101 if extras.get("compartment") else 63 if extras.get("mantling") or extras.get("motto") else 0)
    width = max(200+2*side, math.ceil((240+top+bottom)/1.2))
    return 100-width/2, (240+bottom-top-width*1.2)/2, width, width*1.2


def fur(ink):
    base, contrast = workshop.FURS[ink]
    if ink in ("ermine","ermines","erminois","pean"):
        mark = ("M0 1 L-6 13 -2 12 0 16 2 12 6 13Z"+art.disk(0,-4,1.9)+art.disk(-4,0,1.8)+art.disk(4,0,1.8))
        tiles = [(x+(j%2)*12, j*24+7, 1, 1) for j in range(10) for x in range(2,215,24)]
    else:
        mark = ("M-6 20 V8 H-12 V0 H12 V8 H6 V20Z" if "potent" in ink else
                "M-12 20 V15 L-6 10 V5 L0 0 6 5 V10 L12 15 V20Z")
        tiles = [(x+(j%2)*12*(ink in ("vair","potent")), j*20 + (20 if flip else 0), 1, -1 if flip else 1)
                 for j in range(12) for flip in [j%2 and ink.startswith("counter")] for x in range(-12,225,24)]
    return base, contrast, mark, tiles


class Vector:
    def __init__(self, box, width, name, ident):
        self.uid = ident
        self.seq = 0
        self.furs = set()
        size = f' width="{int(width)}" height="{int(width*1.2)}"' if width else ""
        self.body = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{" ".join(f"{v:g}" for v in box)}"{size}>']
        if name:
            self.body.append(f"<title>{escape(name)}</title>")

    @staticmethod
    def element(d, at):
        placed = ""
        if at:
            x,y,s,t = at
            placed = f' transform="translate({x:g} {y:g}) scale({s:g} {t:g})"'
        return f'<path d="{d}"{placed} fill-rule="evenodd" clip-rule="evenodd"'

    @contextmanager
    def clip(self, parts, placements=(None,)):
        self.seq += 1
        key = f"{self.uid}-{self.seq}"
        paths = "".join(self.element(d, at)+"/>" for at in placements for d in parts)
        self.body.append(f'<defs><clipPath id="{key}">{paths}</clipPath></defs><g clip-path="url(#{key})">')
        yield
        self.body.append("</g>")

    def paint(self, parts, colour, at=None, stroke=0, pen=INK):
        from .heraldry import TINCTURES
        if colour in workshop.FURS:
            key = f"{self.uid}-fur-{colour.replace(' ', '-')}"
            if key not in self.furs:
                a,b,d,tiles = fur(colour)
                self.body.append(f'<defs><pattern id="{key}" patternUnits="userSpaceOnUse" width="200" height="240">'
                                 f'<rect width="200" height="240" fill="{TINCTURES[a]}"/>')
                for tile in tiles:
                    self.paint([d], b, tile)
                self.body.append("</pattern></defs>")
                self.furs.add(key)
            colour = f"url(#{key})"
        fill = TINCTURES.get(colour, colour)
        edge = f' stroke="{pen}" stroke-width="{stroke:g}" stroke-linejoin="round"' if stroke else ""
        for d in parts:
            self.body.append(f'{self.element(d,at)} fill="{fill}"{edge}/>')

    def motto(self, words, y):
        fit = ' textLength="236" lengthAdjust="spacingAndGlyphs"' if len(words) >= 24 else ""
        self.body.append(f'<text x="100" y="{y}" text-anchor="middle" font-family="serif" font-weight="bold" '
                         f'font-size="12" fill="{INK}"{fit}>{escape(words)}</text>')

    def result(self):
        return "".join(self.body)+"</svg>"


class Raster:
    def __init__(self, box, width):
        from PIL import Image
        self.x, self.y, w, _ = box
        self.width = width
        self.scale = width*3/w
        self.image = Image.new("RGBA", (width*3, round(width*1.2)*3))
        self.stack = []

    def mask(self, parts, placements):
        from PIL import Image, ImageChops, ImageDraw
        from .heraldry_png import subpaths
        # Union the repeated figures before colouring them. Plain silhouettes
        # need one canvas even for a field strewn with hundreds of petals.
        mask = Image.new("1", self.image.size)
        draw = ImageDraw.Draw(mask)
        shapes = [subpaths(d) for d in parts]
        for at in placements:
            x,y,s,t = at or (0,0,1,1)
            for shape in shapes:
                polygons = [[((x+i*s-self.x)*self.scale, (y+j*t-self.y)*self.scale)
                             for i,j in poly] for poly in shape]
                if len(polygons) == 1:
                    draw.polygon(polygons[0],fill=1)
                    continue
                # Even-odd holes must only cut out their own figure. Limit
                # temporary masks to the figure's bounds, including overhangs.
                x0 = math.floor(min(u for poly in polygons for u,v in poly))
                y0 = math.floor(min(v for poly in polygons for u,v in poly))
                w = math.ceil(max(u for poly in polygons for u,v in poly))-x0+1
                h = math.ceil(max(v for poly in polygons for u,v in poly))-y0+1
                one = Image.new("1",(w,h))
                for poly in polygons:
                    layer = Image.new("1", one.size)
                    ImageDraw.Draw(layer).polygon([(u-x0,v-y0) for u,v in poly],fill=1)
                    one = ImageChops.logical_xor(one, layer)
                mask.paste(1, (x0,y0,x0+w,y0+h), one)
        return mask

    @contextmanager
    def clip(self, parts, placements=(None,)):
        from PIL import ImageChops
        mask = self.mask(parts, placements)
        self.stack.append(ImageChops.logical_and(self.stack[-1], mask) if self.stack else mask)
        yield
        self.stack.pop()

    def paint(self, parts, colour, at=None, stroke=0, pen=INK):
        from PIL import ImageChops, ImageDraw
        from .heraldry import TINCTURES
        from .heraldry_png import subpaths
        mask = self.mask(parts, (at,))
        if self.stack:
            mask = ImageChops.logical_and(self.stack[-1], mask)
        def paste(ink, m):
            self.image.paste(TINCTURES.get(ink,ink), (0,0,*self.image.size), m)
        if colour in workshop.FURS:
            a,b,d,tiles = fur(colour)
            paste(a, mask)
            from PIL import Image
            detail = Image.new("1",self.image.size)
            draw = ImageDraw.Draw(detail)
            polygons = subpaths(d)
            for x,y,s,t in tiles:
                for poly in polygons:
                    draw.polygon([((x+i*s-self.x)*self.scale, (y+j*t-self.y)*self.scale)
                                  for i,j in poly], fill=1)
            paste(b, ImageChops.logical_and(mask, detail))
        elif colour != "none":
            paste(colour, mask)
        if stroke:
            x,y,s,t = at or (0,0,1,1)
            from PIL import Image
            line = Image.new("1", self.image.size)
            for d in parts:
                for poly in subpaths(d):
                    ImageDraw.Draw(line).line([((x+i*s-self.x)*self.scale,(y+j*t-self.y)*self.scale)
                                                    for i,j in poly+poly[:1]], 1,
                                                   max(1,round(stroke*abs(s)*self.scale)),joint="curve")
            paste(pen, ImageChops.logical_and(self.stack[-1],line) if self.stack else line)

    def motto(self, words, y):
        from PIL import Image, ImageDraw
        from .atlas import _font
        font = _font(48, "body@700")
        w = math.ceil(font.getlength(words))+8
        strip = Image.new("RGBA", (w,72))
        draw_fallback_text(ImageDraw.Draw(strip), (w/2,52), words, font, INK, anchor="ms")
        strip = strip.resize((max(1,round(min(236,w/4)*self.scale)),max(1,round(18*self.scale))),Image.LANCZOS)
        self.image.alpha_composite(strip, ((self.image.width-strip.width)//2, round((y-13-self.y)*self.scale)))

    def result(self):
        from PIL import Image
        out = io.BytesIO()
        self.image.resize((self.width,round(self.width*1.2)),Image.LANCZOS).save(out,"PNG")
        return out.getvalue()


@lru_cache(maxsize=256)
def placements(shape, ordinary, line, arrangement):
    """Fit charges to the available cloth, even on narrow and notched shields.

    For each heraldic position choose a nearby centre with sufficient
    clearance from the edge, other charges and the ordinary. Clearance is
    measured on the actual contour, including the partition profile.
    """
    import cv2
    import numpy as np
    from . import heraldry as h
    from .heraldry_png import _Canvas
    if arrangement == "semé":
        return [(x+16*(j%2),y,.19) for j,y in enumerate(range(0,250,34)) for x in range(-12,215,34)]
    shield = h._shield_path(shape)
    canvas = _Canvas(200,240,1)
    cloth = canvas.mask(shield)
    if ordinary:
        figure = np.logical_or.reduce([canvas.mask(p) for p in geo.ordinary(ordinary,line,shield)])
        cloth &= figure if ordinary in workshop.ON else ~figure
    targets = {"one": [(100,111)], "two": [(100,67),(100,158)], "two in fess": [(54,110),(146,110)],
               "three": [(57,66),(143,66),(100,158)], "four": [(57,65),(143,65),(57,153),(143,153)]}[arrangement]
    radius = {1:69,2:40,3:36,4:33}[len(targets)]
    if ordinary in workshop.ON:
        radius = min(radius, (31 if len(targets)==1 else 21))
    if ordinary in ("canton", "quarter", "chief", "billet", "inescutcheon"):
        # Pack the requested arrangement *inside* a small ordinary. Mapping
        # the full shield's targets directly onto a canton piles them up in
        # its lower corner, and a chief needs two rows for a quarterly set.
        left, top, w, h = cv2.boundingRect(cloth.astype("uint8"))
        cols = 1 if arrangement in ("one", "two") else 2
        rows = 1 if arrangement in ("one", "two in fess") else 2
        radius = min(radius, .46*w/cols, .46*h/rows)
        targets = [(left + w*(.5 if x == 100 else .25 if x < 100 else .75),
                    top + h*(.5 if rows == 1 else .25 if y < 110 else .75)) for x,y in targets]
    if ordinary == "cross" and len(targets) >= 3:
        targets = [(55,120),(145,120),(100,168)]
        if arrangement == "four":
            targets.append((100,72))
    if ordinary == "saltire" and len(targets) == 3:
        targets = [(50,70),(150,70),(100,120)]
    yy,xx = np.ogrid[:240,:200]
    spots = []
    clearance = cv2.distanceTransform(cloth.astype("uint8"),cv2.DIST_L2,5)
    for x,y in targets:
        score = np.minimum(clearance,radius)-.22*np.hypot(xx-x,yy-y)
        score[clearance < 4] = -1000
        j,i = np.unravel_index(score.argmax(),score.shape)
        r = min(float(clearance[j,i]),radius)
        spots.append((int(i),int(j),max(.04,(r-2)/74)))
        clearance = np.minimum(clearance,np.hypot(xx-i,yy-j)-r)
    return spots


def motif(kind):
    from .heraldry import _charge_path
    return art.DRAWINGS.get(kind) or (_charge_path(kind),)


@lru_cache(maxsize=512)
def field_figures(shape, kind, arrangement):
    """Size by the drawn figure, not a common circumscribed circle.

    Keep each group at a single scale. Test the actual contours against the
    shield, including its notches. Shrink only if a tip would meet the rim.
    """
    import cv2
    import numpy as np
    from .heraldry import _shield_path
    from .heraldry_png import _Canvas, subpaths
    contour = np.array([point for d in motif(kind) for poly in subpaths(d) for point in poly])
    centre = (contour.min(0)+contour.max(0))/2
    size = np.ptp(contour,axis=0)
    tall = kind in ("lion rampant","griffin","bear","dragon","wyvern")
    w,h,positions = {
        "one": (136,162,[(100,110)]),
        "two": (92,84,[(100,59),(100,157)]),
        "two in fess": (76,104,[(57,110),(143,110)]),
        "three": (74,86,[(57,63),(143,63),(100,159)]),
        "four": (68,76,[(61,65),(139,65),(61,149),(139,149)]),
    }[arrangement]
    scale = np.array([w,h])/size
    if not tall:
        scale[:] = scale.min()
    cloth = _Canvas(200,240,1).mask(_shield_path(shape)).astype("uint8")
    safe = cv2.erode(cloth, np.ones((13,13),np.uint8))
    # Sample even long straight segments: a tournament bouche may intrude
    # between two otherwise safe endpoints.
    samples = np.zeros((160,160),np.uint8)
    for d in motif(kind):
        for poly in subpaths(d):
            cv2.polylines(samples, [np.rint(np.array(poly)+80).astype("int32")], True, 1)
    offsets = (np.argwhere(samples)[:,::-1]-80-centre)*scale
    # Contract the group as a whole on pointed or notched shields. Shrinking
    # only the charges can strand their centres against a lozenge's edge.
    anchor = np.array([100,110 if arrangement == "one" else 120])
    for percent in range(100,0,-2):
        centres = anchor+(np.array(positions)-anchor)*percent/100
        xy = np.rint(centres[:,None,:]+offsets*percent/100).astype(int)
        if safe[xy[:,:,1],xy[:,:,0]].all():
            break
    sx,sy = scale*percent/100
    return [(x-centre[0]*sx,y-centre[1]*sy,sx,sy) for x,y in centres]


def outline(canvas, kind, at):
    # Underpaint every component first. The union of the fills covers the
    # inner half of the stroke and the join of a head, body, wing or tail.
    from .heraldry import TINCTURES
    canvas.paint(motif(kind),"none",at,stroke=3,pen=TINCTURES["sable"])


def shield(canvas, spec):
    from .heraldry import _shield_path
    border = _shield_path(spec["shape"])
    field = spec["field"]
    inks = field["tinctures"]
    pieces = geo.fields(field)
    ordinary = spec.get("ordinary",{})
    with canvas.clip([border]):
        canvas.paint([border],inks[0])
        for d, ink in zip(pieces,inks[1:]):
            canvas.paint([d], ink)
        if ordinary:
            figure = geo.ordinary(ordinary["kind"],ordinary["line"],border)
            canvas.paint(figure,ordinary["tincture"])
        if charge := spec.get("charge"):
            kind = charge["kind"]
            arrangement = charge["arrangement"]
            if ordinary or arrangement == "semé":
                spots = placements(spec["shape"], ordinary.get("kind"),ordinary.get("line"),arrangement)
                figures = [(x,y,s,s) for x,y,s in spots]
            else:
                figures = field_figures(spec["shape"],kind,arrangement)
            if charge["tincture"] == "proper" and kind in art.BEASTS:
                for at in figures:
                    outline(canvas,kind,at)
            with canvas.clip(motif(kind), figures):
                if charge["tincture"] == "counterchanged":
                    canvas.paint([border],inks[1])
                    for i,d in enumerate(pieces):
                        canvas.paint([d],inks[(i+2)%len(inks)])
                else:
                    ink = proper(kind) if charge["tincture"] == "proper" else charge["tincture"]
                    if not ordinary:
                        canvas.paint([border],ink)
                    elif ordinary["kind"] in workshop.ON:
                        canvas.paint(figure,ink)
                    else:
                        # The ordinary sits over the strewn field. Repaint it
                        # within the clip so even interlaced frets stay intact.
                        canvas.paint([border],ink)
                        canvas.paint(figure,ordinary["tincture"])
    canvas.paint([border],"none",stroke=4)


def draw(spec, width=None, title="", *, png=False):
    extras = spec.get("ornaments",{})
    box = layout(extras)
    uid = "coat-"+hashlib.sha1(json.dumps([spec,title],sort_keys=True).encode()).hexdigest()[:12]
    canvas = Raster(box,width) if png else Vector(box,width,title,uid)
    if extras:
        ornaments(canvas, extras)
    shield(canvas,spec)
    return canvas.result()


def ornaments(c, extras):
    """Mantle and supporters behind the shield. Stack honours from the rim up."""
    y = 238
    if base := extras.get("compartment"):
        if base == "grass":
            c.paint(["M-93 260 Q-67 231 31 242 L23 223 49 238 58 226 67 241 114 238 130 222 144 241 180 230 168 244 Q267 231 293 260 Q100 273 -26 260Z"],"vert",stroke=2)
        if base == "rock":
            c.paint(["M-94 259 L-58 237 37 243 63 222 99 240 136 228 172 246 258 238 294 259 178 266 40 266Z"],"#8f8a83",stroke=2)
            c.paint(["M1 237 L38 243 22 258Z M63 222 L99 240 59 259Z M136 228 L172 246 137 257Z"],"#c1bbb2")
        if base == "waves":
            for dy in (0,12):
                c.paint([geo.path([(-90,249+dy), *geo.edge((-90,249+dy),(290,249+dy),"wavy",4),
                                   (290,256+dy),*geo.edge((290,256+dy),(-90,256+dy),"wavy",4)])],"azure")
        y += 32
    if motto := extras.get("motto"):
        c.paint(["M-56 11 L-17 9 V42 L-57 48 -46 30Z M256 11 L217 9 V42 L257 48 246 30Z"],GOLD,(0,y,1,1),2)
        c.paint(["M-26 5 H226 V34 H-26Z"],PAPER,(0,y,1,1),2)
        c.motto(motto,y+24)
    if pair := extras.get("mantling"):
        for sign in (-1,1):
            at = (100,0,sign,1)
            c.paint(["M0 -18 C100 -29 161 37 133 84 L149 63 Q166 113 119 130 Q108 162 153 142 Q150 201 90 187 L80 224 Q35 191 68 144 Q30 100 85 64 Q50 14 0 10Z"],pair[0],at,2)
            c.paint(["M17 -10 Q134 -4 122 92 Q110 43 62 32Z M101 113 Q145 110 150 88 Q135 124 109 135 Q99 165 136 157 Q86 201 74 145Z"],pair[1],at,1.5)
    for side, x, sign in (("left",-55,-1),("right",255,1)):
        if animal := extras.get(side):
            from .heraldry_png import subpaths
            feet = max(j for d in motif(animal) for p in subpaths(d) for i,j in p)
            at = (x,246-feet*1.65,sign*.97,1.65)
            outline(c,animal,at)
            c.paint(motif(animal),proper(animal),at)
    top = 2
    if rank := extras.get("helm"):
        metal = GOLD if rank == "sovereign" else "#bbc2c7"
        at = (100,top-36,.78,.78)
        if rank in ("sovereign","peer"):
            c.paint(["M-36 -12 Q-36 -45 0 -45 Q36 -45 36 -12 L31 17 45 43 -45 43 -31 17Z"],metal,at,3)
            c.paint(["M-30 -14 H30 L26 13 0 26 -26 13Z"],"sable",at)
            count = 7 if rank == "sovereign" else 5
            for i in range(count):
                x = (i-(count-1)/2)*7
                c.paint([f"M{x-1.7} -15 h3.4 v{41-abs(x)*.55} h-3.4Z"],GOLD,at)
        else:
            c.paint(motif("helmet"),metal,at,3)
            if rank == "knight":
                c.paint(["M-45 -26 L24 -18 -28 -2Z"],"sable",at)
                c.paint(["M-51 -32 L24 -18 -40 -20Z"],GOLD,at,1)
        top -= 70
    if coronet := extras.get("coronet"):
        count = dict(duke=5,marquess=5,earl=5,viscount=9,baron=6)[coronet]
        for i in range(count):
            x = 62+76*i/(count-1)
            leaf = coronet == "duke" or (coronet == "marquess" and i%2 == 0)
            high = 19 if coronet == "earl" else 15
            c.paint([f"M{x-2} {top-5}h4v-{high-4}h-4Z"],GOLD,stroke=1)
            if leaf:
                c.paint(motif("fleur-de-lis"),GOLD,(x,top-16,.19,.19),4)
            else:
                c.paint([art.disk(x,top-high,4 if count>6 else 6)],PAPER,stroke=1.3)
        c.paint([f"M56 {top-9}h88v10H56Z"],GOLD,stroke=2)
        top -= 29
    if extras.get("crest"):
        pair = extras.get("mantling",("gules","argent"))
        for i in range(6):
            c.paint(["M-9 5 Q-11 -6 -3 -6 H9 L3 5Z"],pair[i%2],(70+12*i,top-5,1,1),1)
        crest = extras["crest"]
        at = (100,top-46,.55,.55)
        outline(c,crest,at)
        c.paint(motif(crest),proper(crest),at)
        top -= 82
    if extras.get("crown"):
        c.paint(motif("crown"),GOLD,(100,top-22,.48,.44),3)
