"""A printable history of a Deep Time run: a short illustrated booklet.

Something a game master hands the table, or a novelist pins above the desk,
made only from what the saved history measured (world/geologic_history_eras.py):

* **The cover**: the world as it stands at the era it was built from (or at
  the history's present), drawn as an old atlas plate with its lands and
  seas named, and the history's span.
* **The supercontinent cycle**: how much of the land lay in its largest mass,
  era by era, over the stage each era is in (the viewer's own stages,
  web/deep-time-viewer.js ``cycleStages``), each supercontinent named where
  it gathered, and the cycle told in the viewer's sentences.
* **The eras**: up to :data:`MAX_ERA_MAPS` era maps, two to a page (the
  first, the most dispersed, the kept era, the present and evenly between),
  each with its landmasses and seas and what happened since the era before.
* **The named lands and seas**: every name the history gave, with the eras
  it lasted and its largest extent.
* **Key events**, oldest first: supercontinents gathering and breaking,
  landmasses parting and joining, oceans opening and closing, flood basalts
  and ice ages, and the kept era.

Text is the interface's (world/ui_text.py), said in the reader's language;
names are the history's own. Nothing here writes the history.
"""
from __future__ import annotations

import io
import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from .glyph_fallback import font_length
from .print_text import PAPERS, _wrap
from .ui_text import Text, say

#: Era maps drawn at most, two to a page.
MAX_ERA_MAPS = 6
#: Key events listed at most; past it the commonest kinds (oceans, then
#: landmasses, then plumes) are dropped, latest first.
MAX_EVENTS = 40
#: A share of the land in one mass at or above this is one supercontinent
#: (the viewer's and the lore's threshold).
SUPERCONTINENT_SHARE = 0.75
MARGIN_IN = 0.7
#: Upsampling of an era's grid for its map, so coasts are drawn smooth.
MAP_UPSAMPLE = 6

INK = "#2b2118"
FAINT = "#7d6c58"
RULE = "#c9b99c"
SEA_INK = "#3b5961"
STAGE_COLOURS = {"assembled": "#d9b98a", "breakup": "#e7cfa8", "dispersed": "#cfdcd6",
                 "gathering": "#e3d6bd", "unknown": "#ece6da"}
STAGE_WORDS = {"assembled": Text("One supercontinent"), "breakup": Text("Breaking apart"),
               "dispersed": Text("Dispersed"), "gathering": Text("Gathering again")}
#: The viewer's words for where the kept era stands (web/deep-time-viewer.js).
KEPT_STAGE_WORDS = {"assembled": Text("in the supercontinent’s tenure"),
                    "breakup": Text("while the supercontinent breaks apart"),
                    "dispersed": Text("among dispersed continents"),
                    "gathering": Text("while the continents gather again")}
#: What a landmass or ocean appearing (or gone) in an era is said as, alone
#: or with others: by (kind, appears, alone).
PARTING_WORDS = {
    ("land", True, True): "{name} stands as a landmass of its own.",
    ("land", True, False): "{names} stand as landmasses of their own.",
    ("land", False, True): "{name} is no longer a landmass of its own.",
    ("land", False, False): "{names} are no longer landmasses of their own.",
    ("sea", True, True): "The {name} Ocean opens.",
    ("sea", True, False): "New oceans open: {names}.",
    ("sea", False, True): "The {name} Ocean closes.",
    ("sea", False, False): "Oceans close: {names}.",
}
#: Land colours by height above the sea, metres: an old atlas's tints.
LAND_TINTS = ((0.0, (0.80, 0.77, 0.58)), (600.0, (0.74, 0.67, 0.47)),
              (1800.0, (0.60, 0.50, 0.37)), (3500.0, (0.50, 0.42, 0.33)),
              (6000.0, (0.90, 0.88, 0.83)))
SEA_TINTS = ((0.0, (0.74, 0.83, 0.82)), (-2500.0, (0.66, 0.77, 0.77)),
             (-6000.0, (0.56, 0.68, 0.70)))


# ---------------------------------------------------------------------------
# What the booklet says
# ---------------------------------------------------------------------------

def _share(row: Mapping[str, Any]) -> Optional[float]:
    metrics = row.get("metrics") or {}
    value = metrics.get("largest_land_component_share",
                        metrics.get("largest_continental_component_share"))
    return float(value) if isinstance(value, (int, float)) else None


def cycle_stages(rows: Sequence[Mapping[str, Any]]) -> List[str]:
    """Each era's stage in the supercontinent cycle, as the viewer reads it
    (web/deep-time-viewer.js ``cycleStages``): one supercontinent at 75% of
    the land in one mass; dispersed with three or more masses and at most
    55% in the largest, or within eight points of the most dispersed share;
    breaking apart before the most dispersed era, gathering after it."""
    shares = [_share(row) for row in rows]
    bodies = [float((row.get("metrics") or {}).get(
        "land_components", (row.get("metrics") or {}).get("continental_components")) or 0)
        for row in rows]
    known = [index for index, share in enumerate(shares) if share is not None]
    lowest = min(known, key=lambda index: shares[index]) if known else -1
    floor = shares[lowest] + 0.08 if lowest >= 0 else 0.0
    stages = []
    for index, share in enumerate(shares):
        if share is None:
            stages.append("unknown")
        elif share >= SUPERCONTINENT_SHARE:
            stages.append("assembled")
        elif (bodies[index] >= 3 and share <= 0.55) or share <= floor:
            stages.append("dispersed")
        else:
            stages.append("breakup" if index < lowest else "gathering")
    return stages


def _myr(value: float) -> str:
    return f"{float(value):,.0f}"


def _ago(age: float, now: float) -> Text:
    """An era's date said from the world's present."""
    if abs(age - now) < 0.5:
        return Text("the present")
    if age < now:
        return Text("{n} million years ago", n=_myr(now - age))
    return Text("{n} million years from now", n=_myr(age - now))


def _scan(history_dir: str, rows: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Every era's named landmasses and oceans (``era_geography``)."""
    from .geologic_history_eras import era_geography, load_era
    eras = []
    for index, row in enumerate(rows):
        try:
            geography = era_geography(load_era(history_dir, index), index)
        except (OSError, ValueError, KeyError, IndexError):
            geography = {"landmasses": [], "oceans": []}
        eras.append({"index": index, "age_myr": float(row.get("age_myr") or 0.0),
                     "landmasses": geography["landmasses"], "oceans": geography["oceans"],
                     "named": geography.get("named")})
    return eras


def _events(rows, eras, stages, kept: Optional[float]) -> List[Dict[str, Any]]:
    """The history's key events, oldest first, each ``{age_myr, text, kind}``."""
    events: List[Dict[str, Any]] = []

    def add(age: float, kind: str, text: Text) -> None:
        events.append({"age_myr": float(age), "kind": kind, "text": text})

    # Supercontinents: where a run of assembled eras starts and ends.
    for index, era in enumerate(eras):
        name = next((row["name"] for row in era["landmasses"] if row["supercontinent"]), None)
        share = _share(rows[index]) or 0.0
        if stages[index] == "assembled" and name and (index == 0 or stages[index - 1] != "assembled"):
            add(era["age_myr"], "supercontinent", Text(
                "The history opens on {name}, one supercontinent holding {share}% of the land."
                if index == 0 else
                "{name} gathers {share}% of the land into one supercontinent.",
                name=name, share=round(share * 100)))
        if index and stages[index - 1] == "assembled" and stages[index] != "assembled":
            before = next((row["name"] for row in eras[index - 1]["landmasses"]
                           if row["supercontinent"]), None)
            if before:
                add(era["age_myr"], "supercontinent", Text("{name} breaks apart.", name=before))
    # Landmasses and oceans that appear after the first era, or are gone
    # before the last; those of one era are said together.
    for kind, listing in (("land", "landmasses"), ("sea", "oceans")):
        seen: Dict[str, List[int]] = {}
        for index, era in enumerate(eras):
            for row in era[listing]:
                if kind == "land" and row["supercontinent"]:
                    continue
                seen.setdefault(row["name"], []).append(index)
        changes: Dict[Tuple[int, bool], List[str]] = {}
        for name, found in seen.items():
            if found[0] > 0:
                changes.setdefault((found[0], True), []).append(name)
            if found[-1] < len(eras) - 1:
                changes.setdefault((found[-1] + 1, False), []).append(name)
        for (index, appears), names in sorted(changes.items()):
            one = len(names) == 1
            words = PARTING_WORDS[(kind, appears, one)]
            add(eras[index]["age_myr"], kind, Text(words, name=names[0]) if one
                else Text(words, names=", ".join(names)))
    # Flood basalts: every plume head the mantle recorded, once.
    provinces: Dict[Any, Mapping[str, Any]] = {}
    for row in rows:
        for province in ((row.get("metrics") or {}).get("mantle") or {}).get("igneous_provinces") or []:
            provinces.setdefault(province.get("id"), province)
    for province in provinces.values():
        age = province.get("erupted_myr")
        if not isinstance(age, (int, float)):
            continue
        if province.get("setting") != "continental":
            add(age, "plume", Text("A mantle plume raises a plateau from the sea floor."))
            continue
        land = _land_at(eras, float(age), province.get("erupted_lat_lon"))
        add(age, "plume", Text("A mantle plume floods {name} with basalt.", name=land) if land
            else Text("A mantle plume floods the land with basalt."))
    # Ice ages, where the glacial state turns.
    state = None
    for row in rows:
        now = ((row.get("metrics") or {}).get("glacial_epoch") or {}).get("state")
        if now in ("icehouse", "greenhouse") and state is not None and now != state:
            add(float(row.get("age_myr") or 0.0), "ice", Text(
                "An ice age begins." if now == "icehouse" else "The ice age ends."))
        state = now or state
    if kept is not None:
        add(kept, "kept", Text("The kept era: the world is built from this moment."))
    unique: Dict[Tuple[float, str], Dict[str, Any]] = {}
    for event in events:
        unique.setdefault((round(event["age_myr"], 6), str(event["text"])), event)
    events = sorted(unique.values(), key=lambda row: (row["age_myr"], row["kind"] != "supercontinent"))
    if len(events) > MAX_EVENTS:
        # The commonest kinds go first, latest first, keeping the cycle,
        # the ice and the kept era whole.
        for kind in ("sea", "land", "plume"):
            while len(events) > MAX_EVENTS and any(row["kind"] == kind for row in events):
                events.remove(next(row for row in reversed(events) if row["kind"] == kind))
    return events


def _land_at(eras, age: float, lat_lon) -> Optional[str]:
    """The named landmass under a point, in the first era at or after ``age``."""
    if not isinstance(lat_lon, (list, tuple)) or len(lat_lon) != 2:
        return None
    era = next((era for era in eras if era["age_myr"] >= age - 1e-6 and era.get("named")), None)
    height, width = era["shape"] if era is not None else (0, 0)
    if not height or not width:
        return None
    # The era's grid is equal-angle, row 0 at the north edge.
    row = int(np.clip((90.0 - float(lat_lon[0])) / 180.0 * height, 0, height - 1))
    col = int((float(lat_lon[1]) + 180.0) / 360.0 * width) % width
    return era["named"](row, col).get("landmass")


def contents(history_dir: str) -> Dict[str, Any]:
    """Everything the booklet says, before it is drawn."""
    from .geologic_history_eras import _manifest
    manifest = _manifest(history_dir)
    rows = list(manifest.get("snapshots") or [])
    if not rows:
        raise ValueError("This history has no saved eras")
    config = manifest.get("config") or {}
    duration = float(config.get("duration_myr") or rows[-1].get("age_myr") or 0.0)
    present = duration - float(config.get("lookahead_myr") or 0.0)
    selected = (manifest.get("selected_foundation") or {}).get("selected_age_myr")
    kept = float(selected) if isinstance(selected, (int, float)) else None
    now = kept if kept is not None else present
    eras = _scan(history_dir, rows)
    for era in eras:
        era["shape"] = (int(config.get("height") or 0), int(config.get("width") or 0))
    stages = cycle_stages(rows)
    # The supercontinent each assembled era holds, by the history's name.
    names = [next((row["name"] for row in era["landmasses"] if row["supercontinent"]), None)
             for era in eras]
    lands: Dict[str, Dict[str, Any]] = {}
    for era in eras:
        for kind, listing, measure in (("land", "landmasses", "share_of_land"),
                                       ("sea", "oceans", "share_of_planet")):
            for row in era[listing]:
                entry = lands.setdefault(row["name"], {
                    "name": row["name"], "kind": "supercontinent" if row.get("supercontinent") else kind,
                    "first_myr": era["age_myr"], "last_myr": era["age_myr"], "largest": 0.0})
                entry["last_myr"] = era["age_myr"]
                entry["largest"] = max(entry["largest"], float(row.get(measure) or 0.0))
    reference = min(range(len(rows)), key=lambda at: abs(eras[at]["age_myr"] - now))
    return {
        "seed": config.get("seed"),
        "duration_myr": duration, "present_myr": present, "kept_myr": kept, "now_myr": now,
        "rows": rows, "eras": eras, "stages": stages, "supercontinent_names": names,
        "story": cycle_story(rows, stages, names, kept),
        "events": _events(rows, eras, stages, kept),
        "names": sorted(lands.values(), key=lambda row: (
            {"supercontinent": 0, "land": 1, "sea": 2}[row["kind"]], row["first_myr"], row["name"])),
        "reference": reference,
        "chosen": choose_eras(rows, stages, kept, present),
    }


def cycle_story(rows, stages, names, kept: Optional[float]) -> List[Text]:
    """The cycle in the viewer's own sentences (web/deep-time-viewer.js
    ``cycleStory``), each measured off the saved eras."""
    if len(rows) < 2:
        return []
    share = [_share(row) or 0.0 for row in rows]
    age = [round(float(row.get("age_myr") or 0.0)) for row in rows]
    parts: List[Text] = []
    first = stages.index("assembled") if "assembled" in stages else -1
    if first < 0:
        return [Text("No saved era holds a supercontinent: at most {share}% of the land was ever in one mass.",
                     share=round(max(share) * 100))]
    name = names[first]
    parts.append(Text("One supercontinent, {name}, at {age} Myr, with {share}% of the land in one mass.",
                      name=name, age=age[first], share=round(share[first] * 100)) if name else
                 Text("One supercontinent at {age} Myr, with {share}% of the land in one mass.",
                      age=age[first], share=round(share[first] * 100)))
    broke = next((index for index in range(first + 1, len(rows)) if stages[index] != "assembled"), -1)
    if broke > 0:
        parts.append(Text("{name} had broken apart by {age} Myr.", name=name, age=age[broke]) if name
                     else Text("It had broken apart by {age} Myr.", age=age[broke]))
        lowest = min(range(broke, len(rows)), key=lambda index: (share[index], index))
        bodies = round(float((rows[lowest].get("metrics") or {}).get("land_components") or 0))
        parts.append(Text("Most dispersed at {age} Myr: {count} landmasses, the largest holding {share}%.",
                          age=age[lowest], count=bodies, share=round(share[lowest] * 100)))
        again = next((index for index in range(lowest + 1, len(rows)) if stages[index] == "assembled"), -1)
        if again < 0:
            parts.append(Text("The continents have not reassembled by the last era."))
        elif names[again]:
            parts.append(Text("Reassembled as {name} by {age} Myr: one full cycle of about {length} million years.",
                              name=names[again], age=age[again], length=age[again] - age[first]))
        else:
            parts.append(Text("Reassembled by {age} Myr: one full cycle of about {length} million years.",
                              age=age[again], length=age[again] - age[first]))
    if kept is not None:
        index = min(range(len(rows)), key=lambda at: abs(float(rows[at].get("age_myr") or 0.0) - kept))
        words = KEPT_STAGE_WORDS.get(stages[index])
        if words:
            parts.append(Text("The kept era, {age} Myr, stands {stage}.", age=round(kept), stage=words))
    return parts


def choose_eras(rows, stages, kept: Optional[float], present: float) -> List[int]:
    """The eras the booklet maps: the first, the most dispersed, the kept era
    and the present, then evenly between, at most :data:`MAX_ERA_MAPS`; never
    the look-ahead past the present."""
    ages = [float(row.get("age_myr") or 0.0) for row in rows]
    usable = [index for index, age in enumerate(ages) if age <= present + 1e-6] or [0]
    last = usable[-1]
    nearest = lambda value: min(usable, key=lambda index: abs(ages[index] - value))
    shares = [_share(row) for row in rows]
    known = [index for index in usable if shares[index] is not None]
    picks = [0, last]
    if known:
        picks.append(min(known, key=lambda index: shares[index]))
    if kept is not None:
        picks.append(nearest(kept))
    picks = sorted(set(picks))
    for step in range(1, len(usable)):
        if len(picks) >= min(MAX_ERA_MAPS, len(usable)):
            break
        # The widest gap between two picks gets an era in its middle.
        gaps = [(ages[right] - ages[left], left, right) for left, right in zip(picks, picks[1:])]
        width, left, right = max(gaps)
        middle = nearest((ages[left] + ages[right]) / 2.0)
        if middle in picks:
            break
        picks = sorted(set(picks + [middle]))
    return picks[:MAX_ERA_MAPS]


# ---------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------

def _font(name: str) -> str:
    import os
    import matplotlib
    return os.path.join(matplotlib.get_data_path(), "fonts", "ttf", name)


FACES = {"regular": "DejaVuSerif.ttf", "bold": "DejaVuSerif-Bold.ttf",
         "italic": "DejaVuSerif-Italic.ttf"}


class _Pages:
    """Pages laid out in inches from each page's top-left corner."""

    def __init__(self, pdf, paper: str, title: str):
        from matplotlib.font_manager import FontProperties
        from PIL import ImageFont
        self.pdf, self.title = pdf, title
        self.width, self.height = PAPERS[paper]
        self.faces = {key: FontProperties(fname=_font(name)) for key, name in FACES.items()}
        self._fonts: Dict[Tuple[str, float], Any] = {}
        self._truetype = ImageFont.truetype
        self.figure = None
        self.number = 0
        self.y = MARGIN_IN

    def measure(self, face: str, size: float):
        key = (face, size)
        if key not in self._fonts:
            self._fonts[key] = self._truetype(_font(FACES[face]), int(round(size * 10)))
        font = self._fonts[key]
        return lambda value: font_length(value, font) / 10.0

    def new(self) -> None:
        import matplotlib.pyplot as plt
        self.finish()
        self.figure = plt.figure(figsize=(self.width, self.height))
        self.figure.patch.set_facecolor("#fbf7ee")
        self.number += 1
        self.y = MARGIN_IN

    def finish(self) -> None:
        import matplotlib.pyplot as plt
        if self.figure is None:
            return
        self.text(self.width / 2.0, self.height - MARGIN_IN * 0.55, f"{self.title} · {self.number}",
                  7.0, "italic", FAINT, ha="center")
        self.pdf.savefig(self.figure)
        plt.close(self.figure)
        self.figure = None

    def text(self, x: float, y: float, value: str, size: float, face: str = "regular",
             colour: str = INK, ha: str = "left") -> None:
        self.figure.text(x / self.width, 1.0 - y / self.height, value, fontsize=size, va="top",
                         ha=ha, fontproperties=self.faces[face], color=colour)

    def room(self, need: float) -> None:
        """A new page unless ``need`` inches are left on this one."""
        if self.figure is None or self.y + need > self.height - MARGIN_IN - 0.4:
            self.new()

    def paragraph(self, value: str, size: float = 9.5, face: str = "regular", colour: str = INK,
                  x: Optional[float] = None, width: Optional[float] = None, gap: float = 0.08) -> None:
        x = MARGIN_IN if x is None else x
        width = self.width - x - MARGIN_IN if width is None else width
        leading = size * 1.38 / 72.0
        for line in _wrap(str(value), width * 72.0, self.measure(face, size)):
            self.room(leading)
            self.text(x, self.y, line, size, face, colour)
            self.y += leading
        self.y += gap

    def heading(self, value: str, size: float = 15.0) -> None:
        self.room(size / 72.0 * 1.6 + 0.6)
        self.text(MARGIN_IN, self.y, value, size, "bold")
        self.y += size / 72.0 * 1.45
        self.figure.add_artist(_rule(self, self.y))
        self.y += 0.14

    def axes(self, height: float, x: Optional[float] = None, width: Optional[float] = None):
        x = MARGIN_IN if x is None else x
        width = self.width - x - MARGIN_IN if width is None else width
        self.room(height)
        axes = self.figure.add_axes([x / self.width, 1.0 - (self.y + height) / self.height,
                                     width / self.width, height / self.height])
        self.y += height
        return axes


def _rule(pages: _Pages, y: float):
    from matplotlib.lines import Line2D
    top = 1.0 - y / pages.height
    return Line2D([MARGIN_IN / pages.width, 1.0 - MARGIN_IN / pages.width], [top, top],
                  transform=pages.figure.transFigure, color=RULE, linewidth=0.8)


def _ramp(values: np.ndarray, stops) -> np.ndarray:
    keys = np.array([key for key, _ in stops], dtype=np.float64)
    colours = np.array([colour for _, colour in stops], dtype=np.float64)
    order = np.argsort(keys)
    return np.stack([np.interp(values, keys[order], colours[order, channel])
                     for channel in range(3)], axis=-1)


def _upsample(values: np.ndarray, scale: int) -> np.ndarray:
    """A grid smoothed up ``scale`` times, wrapping east to west."""
    from PIL import Image
    pad = 2
    padded = np.hstack([values[:, -pad:], values, values[:, :pad]]).astype(np.float32)
    height, width = padded.shape
    image = Image.fromarray(padded, mode="F").resize((width * scale, height * scale),
                                                     Image.Resampling.BICUBIC)
    return np.asarray(image)[:, pad * scale:-pad * scale]


def _blur(values: np.ndarray, passes: int = 3) -> np.ndarray:
    """A few passes of a 3 x 3 mean, wrapping east to west."""
    out = np.asarray(values, dtype=np.float32)
    for _ in range(passes):
        rows = (np.vstack([out[:1], out[:-1]]) + out + np.vstack([out[1:], out[-1:]])) / 3.0
        out = (np.roll(rows, 1, axis=1) + rows + np.roll(rows, -1, axis=1)) / 3.0
    return out


def _label_spots(axes, rows, size_of, avoid=()) -> List[Tuple[float, float, str, float, Tuple]]:
    """Where each label goes: at its anchor, set inward at the map's east and
    west edges, and moved north or south off a label already placed when
    their boxes (the text's measured size, in degrees) would touch. Each spot
    carries its box, for the next labels to avoid."""
    figure = axes.figure
    box = axes.get_position()
    # Degrees of the map per point of type, across and up.
    across = 360.0 / (box.width * figure.get_figwidth() * 72.0)
    up = 180.0 / (box.height * figure.get_figheight() * 72.0)
    placed = list(avoid)
    spots = []
    for row in rows:
        size = size_of(row)
        text = row["_text"]
        half_w = 0.62 * size * len(text) / 2.0 * across
        half_h = 1.25 * size / 2.0 * up
        lat, lon = float(row["lat"]), float(row["lon"])
        at_lon = float(np.clip(lon, -180.0 + half_w + 2.0, 180.0 - half_w - 2.0))
        for step in (0.0, -2.2, 2.2, -4.4, 4.4):
            at_lat = float(np.clip(lat + step * half_h, -88.0 + half_h, 88.0 - half_h))
            if all(abs(at_lat - other[0]) > half_h + other[2]
                   or abs(at_lon - other[1]) > half_w + other[3] for other in placed):
                break
        placed.append((at_lat, at_lon, half_h, half_w))
        spots.append((at_lat, at_lon, text, size, placed[-1]))
    return spots


def draw_era_map(axes, history_dir: str, era_row: Mapping[str, Any], *, labels: bool = True,
                 label_scale: float = 1.0) -> None:
    """One era as an old atlas plate: tinted land with a little relief, a
    sea darker with depth, an inked coast, a faint graticule, ice in white,
    and the history's names for its lands (spaced capitals) and seas (italic)."""
    from matplotlib import patheffects
    from .geologic_history_eras import load_era
    era = load_era(history_dir, era_row["index"])
    height = np.asarray(era["arrays"]["elevation_m"] - np.float32(era["sea_level_m"]), dtype=np.float32)
    fine = _upsample(height, MAP_UPSAMPLE)
    land = fine > 0.0
    # The sea's depth is read smoothly: the history's sea floor steps by
    # whole cells, which an atlas would not show.
    depth = _upsample(_blur(np.minimum(height, 0.0)), MAP_UPSAMPLE)
    rgb = np.where(land[..., None], _ramp(fine, LAND_TINTS), _ramp(depth, SEA_TINTS))
    # Relief: light from the north-west on the land.
    dy, dx = np.gradient(np.where(land, fine, 0.0))
    shade = np.clip(1.0 + (dx - dy) * 0.0009, 0.8, 1.12)
    rgb = np.where(land[..., None], np.clip(rgb * shade[..., None], 0.0, 1.0), rgb)
    ice = era["arrays"].get("ice_thickness_m")
    if ice is not None:
        frozen = (_upsample(np.asarray(ice, dtype=np.float32), MAP_UPSAMPLE) > 1.0) & land
        rgb[frozen] = 0.25 * rgb[frozen] + 0.75 * np.array([0.97, 0.97, 0.95])
    axes.imshow(rgb, extent=(-180.0, 180.0, -90.0, 90.0), origin="upper", interpolation="bilinear",
                aspect="auto")
    rows, cols = fine.shape
    lon = (np.arange(cols) + 0.5) / cols * 360.0 - 180.0
    lat = 90.0 - (np.arange(rows) + 0.5) / rows * 180.0
    axes.contour(lon, lat, fine, levels=[0.0], colors=INK, linewidths=0.55)
    for meridian in range(-150, 180, 30):
        axes.axvline(meridian, color=FAINT, linewidth=0.25, alpha=0.45)
    for parallel in (-60, -30, 0, 30, 60):
        axes.axhline(parallel, color=FAINT, linewidth=0.25 if parallel else 0.4, alpha=0.45)
    axes.set_xlim(-180.0, 180.0)
    axes.set_ylim(-90.0, 90.0)
    axes.set_xticks([])
    axes.set_yticks([])
    for spine in axes.spines.values():
        spine.set_color(INK)
        spine.set_linewidth(0.9)
    if not labels:
        return
    halo = [patheffects.withStroke(linewidth=2.2, foreground="#f4eedf", alpha=0.85)]
    lands = [{**row, "_text": " ".join(str(row["name"]).upper())} for row in era_row["landmasses"]]
    seas = [{**row, "_text": str(row["name"])} for row in era_row["oceans"]]
    land_size = lambda row: (6.5 + 6.0 * math.sqrt(float(row.get("share_of_land") or 0.0))) * label_scale
    land_spots = _label_spots(axes, sorted(lands, key=lambda row: -float(row.get("share_of_land") or 0.0)),
                              land_size)
    for at_lat, at_lon, text, size, _box in land_spots:
        axes.text(at_lon, at_lat, text, fontsize=size, ha="center", va="center", color=INK,
                  family="DejaVu Serif", fontweight="bold", path_effects=halo, clip_on=True)
    taken = [spot[4] for spot in land_spots]
    for at_lat, at_lon, text, size, _box in _label_spots(axes, seas, lambda row: 8.0 * label_scale, taken):
        axes.text(at_lon, at_lat, text, fontsize=size, ha="center", va="center", color=SEA_INK,
                  family="DejaVu Serif", style="italic", path_effects=halo, clip_on=True)


def draw_cycle(axes, book: Mapping[str, Any], language: str) -> None:
    """The share of the land in its largest mass, era by era, over the
    stages; each supercontinent named where it gathered."""
    from matplotlib import patheffects
    rows, stages = book["rows"], book["stages"]
    ages = np.array([float(row.get("age_myr") or 0.0) for row in rows])
    shares = np.array([(_share(row) or np.nan) * 100.0 for row in rows])
    edges = np.concatenate([[ages[0]], (ages[1:] + ages[:-1]) / 2.0, [ages[-1]]])
    for index, stage in enumerate(stages):
        axes.axvspan(edges[index], edges[index + 1], color=STAGE_COLOURS.get(stage, STAGE_COLOURS["unknown"]),
                     linewidth=0, alpha=0.9)
    axes.fill_between(ages, shares, 0.0, color=INK, alpha=0.08, linewidth=0)
    axes.plot(ages, shares, color=INK, linewidth=1.4)
    axes.axhline(SUPERCONTINENT_SHARE * 100.0, color=INK, linewidth=0.7, linestyle=(0, (4, 3)))
    halo = [patheffects.withStroke(linewidth=2.5, foreground="#fbf7ee")]
    for index, name in enumerate(book["supercontinent_names"]):
        if name and (index == 0 or book["supercontinent_names"][index - 1] != name):
            axes.annotate(name, (ages[index], shares[index]), xytext=(4, 6), textcoords="offset points",
                          fontsize=8.5, family="DejaVu Serif", fontweight="bold", color=INK,
                          path_effects=halo)
    for value, label in ((book["kept_myr"], Text("Kept era")),
                         (book["present_myr"] if book["present_myr"] < ages[-1] - 1e-6 else None,
                          Text("Present"))):
        if value is None:
            continue
        axes.axvline(value, color="#8a3b2a", linewidth=1.0)
        axes.text(value, 101.0, say(label, language), fontsize=7.5, ha="center", va="bottom",
                  color="#8a3b2a", family="DejaVu Serif")
    axes.set_xlim(ages[0], ages[-1] if ages[-1] > ages[0] else ages[0] + 1.0)
    axes.set_ylim(0.0, 100.0)
    axes.set_ylabel(say(Text("Share of the land in the largest mass (%)"), language),
                    fontsize=8, family="DejaVu Serif", color=INK)
    axes.set_xlabel(say(Text("Millions of years into the history"), language),
                    fontsize=8, family="DejaVu Serif", color=INK)
    axes.tick_params(labelsize=7.5, colors=INK)
    for spine in axes.spines.values():
        spine.set_color(INK)
        spine.set_linewidth(0.7)
    axes.set_facecolor("#fbf7ee")


def booklet_pdf(history_dir: str, *, paper: str = "a4", language: str = "en",
                title: str = "") -> bytes:
    """The booklet as a PDF."""
    import matplotlib
    matplotlib.use("Agg", force=False)
    from matplotlib.backends.backend_pdf import PdfPages

    if paper not in PAPERS:
        raise ValueError("Choose A4 or Letter pages")
    book = contents(history_dir)
    said = lambda value: say(value, language)
    name = str(title or "").strip()[:80] or said(Text("A History in Deep Time"))
    stream = io.BytesIO()
    with matplotlib.rc_context({"pdf.fonttype": 42, "font.family": "DejaVu Serif"}):
        with PdfPages(stream, metadata={"Title": name, "Creator": "CartoVox"}) as pdf:
            pages = _Pages(pdf, paper, name)
            _cover(pages, book, history_dir, name, said)
            _cycle_page(pages, book, said, language)
            _era_pages(pages, book, history_dir, said)
            _names_and_events(pages, book, said)
            pages.finish()
    return stream.getvalue()


def _cover(pages: _Pages, book, history_dir: str, name: str, said) -> None:
    pages.new()
    pages.y = MARGIN_IN + 0.5
    pages.text(pages.width / 2.0, pages.y, name, 24.0, "bold", ha="center")
    pages.y += 0.62
    span = book["present_myr"] - float(book["rows"][0].get("age_myr") or 0.0)
    pages.text(pages.width / 2.0, pages.y, said(Text(
        "{duration} million years of drifting continents, told in {count} eras",
        duration=_myr(span), count=len(book["rows"]))), 11.0, "italic", FAINT, ha="center")
    pages.y += 0.55
    width = pages.width - 2 * MARGIN_IN
    axes = pages.axes(width / 2.0)
    era = book["eras"][book["reference"]]
    draw_era_map(axes, history_dir, era, label_scale=1.15)
    pages.y += 0.18
    age = _myr(era["age_myr"])
    pages.paragraph(said(Text("The world as it stands at {age} Myr, the era it was built from.", age=age)
                         if book["kept_myr"] is not None else
                         Text("The world as it stands at {age} Myr, the end of its history.", age=age)),
                    9.0, "italic", FAINT)
    pages.y += 0.2
    # The lands and seas of that age, largest first: the world's own.
    pages.text(MARGIN_IN, pages.y, said(Text("The lands of this age")), 11.0, "bold")
    pages.y += 0.24
    for row in sorted(era["landmasses"], key=lambda item: -float(item.get("share_of_land") or 0.0)):
        pages.paragraph(said(Text("{name}: {share}% of the land", name=row["name"],
                                  share=round(float(row.get("share_of_land") or 0.0) * 100))),
                        10.0, gap=0.0)
    for row in sorted(era["oceans"], key=lambda item: -float(item.get("share_of_planet") or 0.0)):
        pages.paragraph(said(Text("The {name} Ocean: {share}% of the planet", name=row["name"],
                                  share=round(float(row.get("share_of_planet") or 0.0) * 100))),
                        10.0, "italic", SEA_INK, gap=0.0)
    pages.y += 0.3
    if book["seed"] is not None:
        pages.paragraph(said(Text("Seed {seed}", seed=book["seed"])), 8.5, "italic", FAINT)
    pages.paragraph(said(Text("Every date, name and shape in this booklet was measured from a saved "
                              "Deep Time history made with CartoVox; nothing was added after it.")),
                    8.5, "italic", FAINT)


def _cycle_page(pages: _Pages, book, said, language: str) -> None:
    pages.new()
    pages.heading(said(Text("The supercontinent cycle")))
    pages.paragraph(said(Text("How much of the land lies in its largest mass, era by era. Above the "
                              "dashed line the land is one supercontinent; the bands are the stage "
                              "of the cycle each era is in.")), 9.5, "italic", FAINT)
    pages.y += 0.1
    axes = pages.axes(3.1, x=MARGIN_IN + 0.45, width=pages.width - 2 * MARGIN_IN - 0.45)
    draw_cycle(axes, book, language)
    pages.y += 0.55
    # The stage key, in a row.
    x = MARGIN_IN
    for stage in ("assembled", "breakup", "dispersed", "gathering"):
        from matplotlib.patches import Rectangle
        pages.figure.add_artist(Rectangle(
            (x / pages.width, 1.0 - (pages.y + 0.13) / pages.height), 0.22 / pages.width,
            0.13 / pages.height, transform=pages.figure.transFigure,
            facecolor=STAGE_COLOURS[stage], edgecolor=RULE, linewidth=0.5))
        label = said(STAGE_WORDS[stage])
        pages.text(x + 0.3, pages.y, label, 8.5)
        x += 0.3 + pages.measure("regular", 8.5)(label) / 72.0 + 0.3
    pages.y += 0.45
    for line in book["story"]:
        pages.paragraph(said(line), 10.0, gap=0.06)


def _era_pages(pages: _Pages, book, history_dir: str, said) -> None:
    events = book["events"]
    chosen = book["chosen"]
    width = pages.width - 2 * MARGIN_IN
    for place, index in enumerate(chosen):
        era = book["eras"][index]
        if place % 2 == 0:
            pages.new()
            if place == 0:
                pages.heading(said(Text("The eras")))
        row = book["rows"][index]
        stage = book["stages"][index]
        date = said(Text("{age} Myr", age=_myr(era["age_myr"])))
        heading = f"{date} · {said(_ago(era['age_myr'], book['now_myr']))}"
        if stage in STAGE_WORDS:
            heading += f" · {said(STAGE_WORDS[stage])}"
        pages.text(MARGIN_IN, pages.y, heading, 11.5, "bold")
        pages.y += 0.26
        axes = pages.axes(width * 0.42, x=MARGIN_IN + width * 0.08, width=width * 0.84)
        draw_era_map(axes, history_dir, era)
        pages.y += 0.1
        share = _share(row)
        count = len(era["landmasses"])
        if share is not None:
            pages.paragraph(said(Text("{count} landmasses; the largest holds {share}% of the land.",
                                      count=count, share=round(share * 100)) if count > 1 else
                                 Text("One landmass holds {share}% of the land.",
                                      share=round(share * 100))), 9.0)
        # What happened since the era before this one was mapped.
        before = book["eras"][chosen[place - 1]]["age_myr"] if place else -math.inf
        since = [event for event in events if before < event["age_myr"] <= era["age_myr"] + 1e-6]
        names = [row["name"] for row in sorted(
            era["landmasses"], key=lambda item: -float(item.get("share_of_land") or 0.0))]
        if names:
            pages.paragraph(said(Text("Lands: {names}.", names=", ".join(names))), 9.0)
        if era["oceans"]:
            pages.paragraph(said(Text("Seas: {names}.", names=", ".join(
                row["name"] for row in era["oceans"]))), 9.0, "italic", SEA_INK)
        if since:
            # Said once each, however many times it happened in between.
            said_once = list(dict.fromkeys(said(event["text"]) for event in since))
            pages.paragraph(" ".join(said_once[:8]), 9.0, colour=INK)
        pages.y += 0.12


def _names_and_events(pages: _Pages, book, said) -> None:
    pages.new()
    pages.heading(said(Text("The named lands and seas")))
    for entry in book["names"]:
        span = (Text("{age} Myr", age=_myr(entry["first_myr"]))
                if entry["first_myr"] == entry["last_myr"] else
                Text("{first} to {last} Myr", first=_myr(entry["first_myr"]), last=_myr(entry["last_myr"])))
        largest = round(entry["largest"] * 100)
        line = {"supercontinent": Text("A supercontinent, {span}.", span=span),
                "land": Text("A landmass, {span}, at most {share}% of the land.", span=span, share=largest),
                "sea": Text("An ocean, {span}, at most {share}% of the planet.", span=span,
                            share=largest)}[entry["kind"]]
        leading = 9.5 * 1.38 / 72.0
        pages.room(leading * 2)
        pages.text(MARGIN_IN, pages.y, entry["name"], 9.5, "italic" if entry["kind"] == "sea" else "bold",
                   SEA_INK if entry["kind"] == "sea" else INK)
        # A span ending in an abbreviation ("Mio. J.") ends the sentence too.
        pages.paragraph(said(line).replace("..", "."), 9.0, x=MARGIN_IN + 1.9, gap=0.04)
    pages.y += 0.25
    pages.heading(said(Text("Key events")))
    for event in book["events"]:
        date = said(Text("{age} Myr", age=_myr(event["age_myr"])))
        leading = 9.5 * 1.38 / 72.0
        pages.room(leading * 2)
        pages.text(MARGIN_IN, pages.y, date, 9.0, "bold")
        pages.paragraph(f"{said(event['text'])} ({said(_ago(event['age_myr'], book['now_myr']))})",
                        9.0, x=MARGIN_IN + 0.95, gap=0.04)
