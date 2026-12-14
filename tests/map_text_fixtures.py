"""Synthetic fantasy maps with known lettering, for the map-text reader.

Every picture here is drawn from scratch: a sea, a few landmasses with a
highland, settlement dots, a river, and names written the way map-makers
write them -- small roman beside a town dot, italic letter-spaced capitals
across a sea, a realm name in large spaced capitals, a mountain name along
the range, a sea name bent along a curve. Each name comes back with its
position and the kind a reader should call it, so recognition, grouping and
classification can be scored against the truth.

The fonts are the ones the app already ships (Cinzel, Newsreader) so the
pictures are the same on every machine; `system_fonts()` adds the Mac's
decorative faces for the accuracy measurement, never for a pass/fail test.
"""

from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
FONTS = ROOT / "web" / "vendor" / "fonts"

SEA = (158, 192, 212)
LAND = (228, 211, 168)
HIGH = (170, 142, 104)
INK = (46, 36, 26)
WATER_INK = (22, 52, 92)


def bundled_fonts() -> Dict[str, str]:
    """The three faces every synthetic map may use, by a short name."""
    return {
        "cinzel": str(FONTS / "Cinzel-Variable.ttf"),
        "serif": str(FONTS / "Newsreader-Variable.ttf"),
        "italic": str(FONTS / "Newsreader-Italic-Variable.ttf"),
    }


def system_fonts() -> Dict[str, str]:
    """Decorative faces installed with macOS, when present."""
    found = {}
    for name, filename in (("luminari", "Luminari.ttf"),
                           ("papyrus", "Papyrus.ttc"),
                           ("herculanum", "Herculanum.ttf"),
                           ("trattatello", "Trattatello.ttf")):
        path = Path("/System/Library/Fonts/Supplemental") / filename
        if path.is_file():
            found[name] = str(path)
    return found


#: The same map lettered in other scripts: accented Latin, Cyrillic and
#: Chinese, for readers asked to read beyond English. Towns first, then the
#: eight other names in the order the layout sets them (two realms, a range,
#: a wood, a river, a gulf, an isle, the curved sea).
NAME_SETS = {
    "accented": (("Aldmère", "Kärthos", "Brønnvik", "Véllstone", "Duskhøllow", "Ormünd"),
                 ("Royaume de Vaël", "Émpire de Saréth", "Les Cîmes Cendrées", "Forêt Murmurante",
                  "Rivière Idrís", "Golfe de Térn", "Île des Brumes", "La Mer Sans Soleil")),
    "cyrillic": (("Альдмер", "Картос", "Бриндлмур", "Веллстоун", "Даскхолл", "Ормунд"),
                 ("Королевство Ваэль", "Империя Сарет", "Пепельные Пики", "Шепчущий Лес",
                  "Река Идрис", "Залив Терн", "Остров Туманов", "Бессолнечное Море")),
    "cjk": (("奥德米尔", "卡索斯", "布林德", "维尔斯通", "暮谷镇", "奥蒙德"),
            ("瓦尔王国", "萨雷斯帝国", "灰烬山脉", "低语森林", "伊德里斯河", "特恩湾",
             "迷雾岛", "无日之海")),
    # Extended Latin and IPA, the letters Azgaar's name bases and our own
    # tongues can produce. The bundled plate faces do not all carry them.
    "extended": (("Poɔm", "Hɛkas", "Rigʃoma", "Ṫordum", "Ŋaðþ", "Æœlund"),
                 ("Ðeɔma", "Þrymʃa", "Royaume ɔ", "Forêt ɛ", "Rivière ʃ",
                  "Golfe Ṫ", "Île ŋ", "La Mer ðþæœ")),
}
#: The reader language each set asks for (world/map_text.py LANGUAGES).
SET_LANGUAGES = {"accented": "latin", "cyrillic": "cyrillic", "cjk": "zh-hans",
                 "extended": "latin"}
#: Faces with the glyphs a set needs: the bundled ones carry accented Latin;
#: Cyrillic and Chinese need the Mac's own.
SCRIPT_FONTS = {
    "cyrillic": "/System/Library/Fonts/Supplemental/Baskerville.ttc",
    "cjk": "/System/Library/Fonts/Hiragino Sans GB.ttc",
}


def script_fonts(names: str) -> Optional[Dict[str, str]]:
    """The faces a name set is drawn in, or None when this machine lacks them."""
    if names in ("english", "accented"):
        return {}
    if names == "extended":
        # Matplotlib's DejaVu cuts carry every extended Latin and IPA letter
        # this set uses and ship with the app on every platform.
        try:
            import matplotlib
            root = Path(matplotlib.get_data_path()) / "fonts" / "ttf"
        except Exception:
            return None
        path = root / "DejaVuSerif.ttf"
        return {"cinzel": str(path), "serif": str(path), "italic": str(path)} \
            if path.is_file() else None
    path = SCRIPT_FONTS.get(names)
    if not path or not Path(path).is_file():
        return None
    return {"cinzel": path, "serif": path, "italic": path}


def _font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def _spaced(text: str, spacing: int) -> List[str]:
    """Characters with the extra space map-makers put between capitals."""
    return list(text) if spacing else [text]


def _glyph(char: str, font, fill) -> Image.Image:
    box = font.getbbox(char)
    width = max(1, box[2] - box[0] + 8)
    height = max(1, font.size * 2)
    tile = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    ImageDraw.Draw(tile).text((4 - box[0], font.size // 2), char, font=font, fill=fill)
    return tile


def _write_along(canvas: Image.Image, text: str, font, fill,
                 path_point, total: float, tracking: float = 0.0) -> List[List[float]]:
    """Set `text` letter by letter along a path; returns the corner points.

    ``path_point(s)`` gives ``(x, y, angle_degrees)`` at arc length ``s`` along
    the baseline; letters are centred on the path's length ``total``.
    """
    advances = [font.getlength(char) + (tracking if char != " " else tracking * 1.5)
                for char in text]
    length = sum(advances)
    s = max(0.0, (total - length) / 2)
    corners: List[List[float]] = []
    for char, advance in zip(text, advances):
        x, y, angle = path_point(s + advance / 2)
        if char != " ":
            tile = _glyph(char, font, fill)
            rotated = tile.rotate(-angle, resample=Image.BICUBIC, expand=True)
            canvas.alpha_composite(rotated, (int(round(x - rotated.width / 2)),
                                             int(round(y - rotated.height / 2))))
        corners.append([x, y])
        s += advance
    return corners


def _straight(x0: float, y0: float, angle: float):
    radians = math.radians(angle)

    def point(s: float):
        return x0 + s * math.cos(radians), y0 + s * math.sin(radians), angle
    return point


def _arc(cx: float, cy: float, radius: float, start: float):
    """A baseline bending over the top of a circle, read left to right."""
    def point(s: float):
        theta = math.radians(start) + s / radius
        x = cx + radius * math.cos(theta)
        y = cy + radius * math.sin(theta)
        return x, y, math.degrees(theta) + 90.0
    return point


def _blob_land(width: int, height: int, rng: np.random.Generator) -> np.ndarray:
    """A few smooth landmasses from low-frequency noise."""
    coarse = rng.random((6, 12))
    field = np.asarray(Image.fromarray((coarse * 255).astype(np.uint8)).resize(
        (width, height), Image.BICUBIC), dtype=float) / 255.0
    return field


def synthetic_map(seed: int = 7, fonts: Optional[Dict[str, str]] = None,
                  width: int = 2400, height: int = 1200, plain: bool = False,
                  names: str = "english"
                  ) -> Tuple[Image.Image, List[Dict[str, Any]], np.ndarray]:
    """One map picture, the names written on it, and its true land mask.

    The layout is fixed (so a name always has room and a known kind); the
    seed moves the ground texture and the fonts decide the lettering.
    ``plain`` swaps the non-town names for ones with no telling word in
    them ("Vaelmark", not "Kingdom of Vael"); ``names`` letters the same
    places in another script (`NAME_SETS`), in faces that carry it.
    """
    faces = dict(bundled_fonts())
    if names != "english":
        found = script_fonts(names)
        if found is None:
            raise FileNotFoundError(f"no face on this machine carries the {names} set")
        faces.update(found)
    faces.update(fonts or {})
    rng = np.random.default_rng(seed)
    # Land: a western continent, an eastern one, and an island, drawn as
    # ellipses roughened by noise so the coast is not a clean curve.
    yy, xx = np.mgrid[0:height, 0:width].astype(float)
    noise = _blob_land(width, height, rng)

    def ellipse(cx, cy, rx, ry):
        return ((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2

    reach = np.minimum.reduce([
        ellipse(0.25 * width, 0.5 * height, 0.21 * width, 0.40 * height),
        ellipse(0.74 * width, 0.46 * height, 0.20 * width, 0.36 * height),
        ellipse(0.50 * width, 0.11 * height, 0.06 * width, 0.08 * height),
    ])
    land = reach + (noise - 0.5) * 0.35 < 1.0
    highland = land & (ellipse(0.72 * width, 0.30 * height, 0.12 * width, 0.09 * height) < 1.0)
    rgb = np.empty((height, width, 3), dtype=np.uint8)
    rgb[:] = SEA
    rgb[land] = LAND
    rgb[highland] = HIGH
    texture = (rng.normal(0, 4, (height, width, 1))).astype(np.int16)
    rgb = np.clip(rgb.astype(np.int16) + texture, 0, 255).astype(np.uint8)
    canvas = Image.fromarray(rgb, "RGB").convert("RGBA")
    draw = ImageDraw.Draw(canvas)
    # The coast as a darker line, the way an inked map has one.
    edge = Image.fromarray((land * 255).astype(np.uint8)).filter(ImageFilter.FIND_EDGES)
    coast = np.asarray(edge.filter(ImageFilter.MaxFilter(3))) > 0
    pixels = np.asarray(canvas).copy()
    pixels[coast] = (*INK, 255)
    canvas = Image.fromarray(pixels, "RGBA")
    draw = ImageDraw.Draw(canvas)
    # Mountain glyphs over the highland.
    for _ in range(60):
        cx = rng.uniform(0.62, 0.82) * width
        cy = rng.uniform(0.24, 0.36) * height
        if not highland[int(cy), int(cx)]:
            continue
        size = rng.uniform(10, 18)
        draw.line([(cx - size, cy + size * 0.6), (cx, cy - size * 0.6),
                   (cx + size, cy + size * 0.6)], fill=INK, width=2)
    # A river from the western highland to the sea.
    river = [(0.30 * width + 0.07 * width * math.sin(t / 3.0),
              0.18 * height + t * 0.042 * height) for t in range(0, 16)]
    draw.line(river, fill=WATER_INK, width=4)

    labels: List[Dict[str, Any]] = []

    def town(name, fx, fy, face="serif", size=30):
        x, y = fx * width, fy * height
        draw.ellipse([x - 7, y - 7, x + 7, y + 7], fill=INK)
        draw.ellipse([x - 11, y - 11, x + 11, y + 11], outline=INK, width=2)
        font = _font(faces[face], size)
        draw.text((x + 18, y - size * 0.62), name, font=font, fill=INK)
        tw = font.getlength(name)
        labels.append({"text": name, "kind": "settlement",
                       "centre": [x + 18 + tw / 2, y], "anchor": [x, y]})

    def straight(name, kind, fx, fy, face, size, angle=0.0, tracking=0.0,
                 fill=INK, spaced=False):
        font = _font(faces[face], size)
        text = name.upper() if spaced else name
        advance = sum(font.getlength(c) + tracking for c in text)
        radians = math.radians(angle)
        x0 = fx * width - advance / 2 * math.cos(radians)
        y0 = fy * height - advance / 2 * math.sin(radians)
        layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        _write_along(layer, text, font, fill, _straight(x0, y0, angle), advance, tracking)
        canvas.alpha_composite(layer)
        labels.append({"text": name, "kind": kind,
                       "centre": [fx * width, fy * height], "anchor": [fx * width, fy * height]})

    def curved(name, kind, cx, cy, radius, start, face, size, tracking=0.0,
               fill=INK, spaced=False):
        font = _font(faces[face], size)
        text = name.upper() if spaced else name
        advance = sum(font.getlength(c) + tracking for c in text)
        layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        points = _write_along(layer, text, font, fill,
                              _arc(cx * width, cy * height, radius, start), advance, tracking)
        canvas.alpha_composite(layer)
        mid = points[len(points) // 2]
        labels.append({"text": name, "kind": kind, "centre": mid, "anchor": mid})

    towns, others = NAME_SETS.get(names, (("Aldmere", "Karthos", "Brindlemoor", "Vellstone",
                                           "Duskhollow", "Ormund"), ()))
    town(towns[0], 0.18, 0.40)
    town(towns[1], 0.30, 0.62)
    town(towns[2], 0.12, 0.58, size=28)
    town(towns[3], 0.66, 0.55)
    town(towns[4], 0.80, 0.60, face="italic")
    town(towns[5], 0.70, 0.70, size=28)
    if others:
        realm, empire, range_, wood, river_, gulf, isle, sea = others
        straight(realm, "realm", 0.21, 0.30, "cinzel", 46, tracking=10, spaced=True)
        straight(empire, "realm", 0.76, 0.45, "cinzel", 44, angle=-8, tracking=9, spaced=True)
        straight(range_, "mountain", 0.72, 0.21, "italic", 38, angle=-14)
        straight(wood, "region", 0.16, 0.72, "italic", 34)
        straight(river_, "river", 0.355, 0.38, "italic", 26, angle=72, fill=WATER_INK)
        straight(gulf, "sea", 0.50, 0.42, "italic", 34, angle=90, fill=WATER_INK)
        straight(isle, "region", 0.50, 0.11, "serif", 26)
        curved(sea, "sea", 0.50, 1.45, 0.62 * height, 247, "italic", 42,
               tracking=6, fill=WATER_INK, spaced=True)
    elif plain:
        # The same places with no word in the name that says what it is,
        # so only where each is written can tell a reader its kind.
        straight("Vaelmark", "realm", 0.21, 0.30, "cinzel", 50, tracking=12, spaced=True)
        straight("Sareth", "realm", 0.76, 0.45, "cinzel", 48, angle=-8,
                 tracking=12, spaced=True)
        straight("Karag Dun", "mountain", 0.72, 0.30, "italic", 36, angle=-14)
        straight("Whisperwold", "region", 0.16, 0.72, "italic", 40)
        straight("Idris", "river", 0.355, 0.38, "italic", 26, angle=72, fill=WATER_INK)
        straight("Ternmouth", "sea", 0.50, 0.42, "italic", 34, angle=90, fill=WATER_INK)
        straight("Mistholm", "region", 0.50, 0.11, "serif", 26)
        curved("Mournwater", "sea", 0.50, 1.45, 0.62 * height, 252, "italic", 42,
               tracking=6, fill=WATER_INK, spaced=True)
    else:
        straight("Kingdom of Vael", "realm", 0.21, 0.30, "cinzel", 46, tracking=10, spaced=True)
        straight("Empire of Sareth", "realm", 0.76, 0.45, "cinzel", 44, angle=-8,
                 tracking=9, spaced=True)
        straight("The Ashen Peaks", "mountain", 0.72, 0.21, "italic", 38, angle=-14)
        straight("Whispering Wood", "region", 0.16, 0.72, "italic", 34)
        straight("River Idris", "river", 0.355, 0.38, "italic", 26, angle=72, fill=WATER_INK)
        straight("Gulf of Tern", "sea", 0.50, 0.42, "italic", 34, angle=90, fill=WATER_INK)
        straight("Isle of Mist", "region", 0.50, 0.11, "serif", 26)
        curved("The Sunless Sea", "sea", 0.50, 1.45, 0.62 * height, 247, "italic", 42,
               tracking=6, fill=WATER_INK, spaced=True)
    image = canvas.convert("RGB")
    for row in labels:
        row["centre"] = [row["centre"][0] / width, row["centre"][1] / height]
        row["anchor"] = [row["anchor"][0] / width, row["anchor"][1] / height]
    return image, labels, land


def save_synthetic(path: str, **kwargs) -> Tuple[List[Dict[str, Any]], np.ndarray]:
    image, labels, land = synthetic_map(**kwargs)
    image.save(path)
    return labels, land


def system_font_sets() -> Dict[str, Dict[str, str]]:
    """Face substitutions for the accuracy run, from the Mac's own fonts."""
    found = system_fonts()
    sets = {}
    if "luminari" in found:
        sets["luminari"] = {"serif": found["luminari"], "italic": found["luminari"],
                            "cinzel": found["luminari"]}
    if "papyrus" in found:
        sets["papyrus"] = {"serif": found["papyrus"], "italic": found["papyrus"]}
    if "herculanum" in found and "trattatello" in found:
        sets["herculanum"] = {"cinzel": found["herculanum"], "italic": found["trattatello"]}
    return sets


def _distance(a: str, b: str) -> int:
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1,
                               previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


def _norm(text: str) -> str:
    return " ".join(str(text).lower().split())


def score(predicted: Sequence[Dict[str, Any]], truth: Sequence[Dict[str, Any]],
          width: int = 2400, height: int = 1200) -> Dict[str, Any]:
    """Match readings to the names drawn and count what came back right.

    A drawn name is matched to the reading whose box lies nearest its
    centre (within 60 px) with the closest text; each reading matches once.
    """
    used = set()
    rows = []
    for name in truth:
        cx, cy = name["centre"][0] * width, name["centre"][1] * height
        best = None
        for index, label in enumerate(predicted):
            if index in used:
                continue
            x0, y0, x1, y1 = (label["box"][0] * width, label["box"][1] * height,
                              label["box"][2] * width, label["box"][3] * height)
            gap = math.hypot(max(x0 - cx, 0, cx - x1), max(y0 - cy, 0, cy - y1))
            if gap > 60:
                continue
            miss = _distance(_norm(label["text"]), _norm(name["text"]))
            if best is None or (miss, gap) < best[0]:
                best = ((miss, gap), index)
        row = {"text": name["text"], "kind": name["kind"], "found": best is not None}
        if best is not None:
            used.add(best[1])
            label = predicted[best[1]]
            row.update({
                "read": label["text"],
                "exact": _norm(label["text"]) == _norm(name["text"]),
                "characters": 1 - best[0][0] / max(len(name["text"]), 1),
                "kind_read": label["kind"],
                "kind_right": label["kind"] == name["kind"],
                "anchor_px": math.hypot(label["x"] * width - name["anchor"][0] * width,
                                        label["y"] * height - name["anchor"][1] * height),
            })
        rows.append(row)
    found = [r for r in rows if r["found"]]
    return {
        "names": len(rows),
        "found": len(found),
        "exact": sum(r["exact"] for r in found),
        "characters": (sum(r["characters"] for r in found) / len(rows)) if rows else 0.0,
        "kind_right": sum(r["kind_right"] for r in found),
        "extra": len(predicted) - len(used),
        "rows": rows,
    }
