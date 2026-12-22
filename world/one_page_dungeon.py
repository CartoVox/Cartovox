"""The one-page dungeon: a whole site on one sheet of A4 or Letter (1.0.2).

The One Page Dungeon's own form: every level's map, crisp, the rooms
numbered on it; the numbered key beneath in narrow columns; and the
wandering-monster table, all on one side of one page to print and play
from. A site made by the ship and dungeon generator (world/site_builder.py)
prints all its decks or floors, top first, its stairs lettered alike on the
two levels they join; any other scene prints itself.

The maps are drawn as vectors from the saved scenes, as the author left
them: the room tool's floors with their grid, walls, doors (a locked door
filled, a secret one marked S), water, stairs and trapdoors, and the
furniture as small outlines. The key is each scene's own room key
(world/room_key.py), the author's words where they rewrote an entry. The
type shrinks a step at a time, and the maps give up some height, until
everything fits the page; past the smallest step an entry is cut to its
first sentence, so the sheet is always one page. A players' copy leaves out
the game master's lines, the secret doors and the wandering table.
"""
from __future__ import annotations

import io
import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .glyph_fallback import font_length
from .print_text import PAPERS

MARGIN_IN = 0.42
GAP_IN = 0.16
#: The share of the page's height the maps may take, tried largest first.
MAP_SHARES = (0.52, 0.46, 0.4, 0.34, 0.28)
#: Body type, in points, tried largest first.
SIZES = (7.6, 7.0, 6.5, 6.0, 5.6, 5.2)
KEY_COLUMNS = 3
INK = '#1f1b16'
SOFT = '#5d554b'
PAPER = '#ffffff'
ROCK = '#dcd7ce'
FLOOR = '#fbf9f4'
GRID = '#d6cfc2'
WATER = '#c3dbe1'
DEEP = '#93b9c6'
HULL = '#c7b79d'
LETTERS = 'ABCDEFGHJKLMNPQRSTUVWXYZ'


def _faces():
    import os
    import matplotlib
    from matplotlib.font_manager import FontProperties
    folder = os.path.join(matplotlib.get_data_path(), 'fonts', 'ttf')
    names = {'regular': 'DejaVuSans.ttf', 'bold': 'DejaVuSans-Bold.ttf', 'italic': 'DejaVuSans-Oblique.ttf'}
    return {key: os.path.join(folder, name) for key, name in names.items()}, FontProperties


class _Measure:
    """Text widths in points, by the font's own measures."""

    def __init__(self, paths: Mapping[str, str]):
        self.paths = paths
        self.fonts: Dict[Tuple[str, float], Any] = {}

    def __call__(self, text: str, size: float, face: str = 'regular') -> float:
        from PIL import ImageFont
        key = (face, size)
        if key not in self.fonts:
            self.fonts[key] = ImageFont.truetype(self.paths[face], int(round(size * 10)))
        return font_length(text, self.fonts[key]) / 10.0


def _wrap(text: str, first: float, rest: float, size: float, face: str, measure: _Measure) -> List[str]:
    """Greedy wrap: the first line ``first`` points wide, the rest ``rest``."""
    lines: List[str] = []
    current = ''
    width = first
    for word in str(text).split():
        trial = f'{current} {word}' if current else word
        if measure(trial, size, face) <= width or not current:
            current = trial
            continue
        lines.append(current)
        width = rest
        while len(word) > 1 and measure(word, size, face) > width:
            # Chinese and Japanese have no spaces to break at.
            cut = max(1, next((n for n in range(1, len(word)) if measure(word[:n + 1], size, face) > width), 1))
            lines.append(word[:cut])
            word = word[cut:]
        current = word
    if current:
        lines.append(current)
    return lines


# ---------------------------------------------------------------------------
# What prints
# ---------------------------------------------------------------------------

def gather(identifier: str) -> Dict[str, Any]:
    """The site a scene belongs to: its record (or None) and its levels, top
    first, each with its name, saved appearance, room key and hotspots."""
    from . import room_key, site_builder
    from . import scene_hierarchy as hierarchy
    from . import scene_hotspots as hotspots
    from . import scene_projects as scenes
    folder = scenes.resolve(identifier)
    meta = scenes.metadata(folder)
    root_id, record = identifier, site_builder.read(folder)
    if record is None and meta.get('site_level') and meta.get('parent'):
        try:
            parent = scenes.resolve(meta['parent']['id'])
            record = site_builder.read(parent)
            if record is not None:
                root_id = meta['parent']['id']
        except (OSError, ValueError):
            record = None
    ids = [root_id]
    if record is not None:
        rows = hierarchy.active_rows()
        children = [row for row in rows.values() if (row.get('parent') or {}).get('id') == root_id
                    and isinstance(row.get('site_level'), dict)]
        ids += [row['id'] for row in children]
        order = {row['id']: row['site_level'].get('index', 99) for row in children}
        root_meta = scenes.metadata(scenes.resolve(root_id))
        order[root_id] = (root_meta.get('site_level') or {}).get('index', 0)
        ids.sort(key=lambda key: (order.get(key, 99), key))
    levels = []
    for scene_id in ids:
        level_folder = scenes.resolve(scene_id)
        level_meta = scenes.metadata(level_folder)
        _saved, appearance = room_key._appearance(level_folder)
        levels.append({'id': scene_id, 'name': (level_meta.get('site_level') or {}).get('name') or level_meta['name'],
                       'appearance': appearance, 'key': room_key.read(scene_id),
                       'pins': hotspots.read_folder(level_folder)['pins'], 'tables': room_key._tables(level_folder)})
    name = record['name'] if record else scenes.metadata(scenes.resolve(root_id))['name']
    return {'record': record, 'levels': levels, 'name': name}


def _wandering(site: Mapping[str, Any]) -> List[str]:
    """The d8 table: the site's own, else the linked world's encounter
    table, else the room key's dungeon prompts."""
    record = site.get('record')
    if record and record.get('wandering'):
        return [str(row['text']) for row in record['wandering']][:8]
    import random
    from .room_key import PROMPTS
    rand = random.Random(site['name'])
    table = (site['levels'][0].get('tables') or {}).get('encounters') if site['levels'] else None
    rows = [str(row['text']) for row in table['entries']] if table else []
    rand.shuffle(rows)
    rows = rows[:5]
    for line in PROMPTS['encounters'] + PROMPTS['hazards']:
        if len(rows) >= 8:
            break
        rows.append(line)
    return rows[:8]


# ---------------------------------------------------------------------------
# The maps
# ---------------------------------------------------------------------------

def _transform(item: Mapping[str, Any], height: float):
    """Local object points to sheet units, as web/render-scenes.js onSheet."""
    scale = 5 * float(item.get('size') or 1)
    aspect = float(item.get('aspect') or 1) * (-1 if item.get('flip') else 1)
    angle = math.radians(float(item.get('angle') or 0))
    cx, cy = float(item['x']) * 10, float(item['y']) * height / 100
    cos, sin = math.cos(angle), math.sin(angle)

    def to(point):
        px, py = point[0] * scale * aspect, point[1] * scale
        return cx + px * cos - py * sin, cy + px * sin + py * cos
    return to


def _is_water(item: Mapping[str, Any]) -> bool:
    return 'water' in str(item.get('name') or '').lower() or str(item.get('fill') or '').lower() in (
        '#8cb7c2', '#4f7f95', '#3e5a66')


def _bounds(level: Mapping[str, Any]) -> Tuple[float, float, float, float]:
    """What a level's map shows, in sheet units: its floors, hull and walls
    and a cell of rock round them, or the whole sheet when it is empty."""
    from .map_objects import layered_objects
    from .map_scene import ratio
    appearance = level['appearance']
    scene = appearance['scene']
    across, down = ratio(scene['canvas'])
    height = 1000.0 * down / across
    cell = 1000.0 / float(scene['columns'])
    xs: List[float] = []
    ys: List[float] = []
    for item in layered_objects({**appearance, 'objects': appearance.get('objects') or []}):
        if not item.get('visible', True) or item.get('kind') not in ('rectangle', 'polygon', 'path'):
            continue
        to = _transform(item, height)
        points = item.get('points') if item.get('kind') != 'rectangle' else ((-1, -1), (1, 1))
        for point in points or ():
            x, y = to(point)
            xs.append(x)
            ys.append(y)
    if not xs:
        return 0.0, 0.0, 1000.0, height
    return (max(0.0, min(xs) - cell), max(0.0, min(ys) - cell), min(1000.0, max(xs) + cell),
            min(height, max(ys) + cell))


def _draw_level(axes, level: Mapping[str, Any], letters: Mapping[str, str], players: bool, size: float) -> None:
    from matplotlib.collections import LineCollection
    from matplotlib.patches import Circle, PathPatch, Polygon, Rectangle
    from matplotlib.path import Path
    import matplotlib.patheffects as effects
    from .map_objects import SYMBOLS, layered_objects
    from .map_scene import ratio
    appearance = level['appearance']
    scene = appearance['scene']
    across, down = ratio(scene['canvas'])
    height = 1000.0 * down / across
    cell = 1000.0 / float(scene['columns'])
    x0, y0, x1, y1 = _bounds(level)
    axes.set_xlim(x0, x1)
    axes.set_ylim(y1, y0)
    axes.set_axis_off()
    axes.add_patch(Rectangle((x0, y0), x1 - x0, y1 - y0, facecolor=ROCK, edgecolor='none', zorder=0))
    items = [item for item in layered_objects({**appearance, 'objects': appearance.get('objects') or []})
             if item.get('visible', True)]
    floors: List[List[Tuple[float, float]]] = []
    for item in items:
        kind = item.get('kind')
        if kind not in ('rectangle', 'polygon') or float(item.get('height') or 0) > 0:
            continue
        to = _transform(item, height)
        if kind == 'rectangle':
            outline = [to(p) for p in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        else:
            if len(item.get('points') or []) < 3:
                continue
            outline = [to(p) for p in item['points']]
        name = str(item.get('name') or '')
        if name == 'Hull':
            axes.add_patch(Polygon(outline, closed=True, facecolor=HULL, edgecolor=INK, linewidth=.6, zorder=1))
        elif _is_water(item):
            deep = 'deep' in name.lower() or str(item.get('fill')).lower() == '#4f7f95'
            axes.add_patch(Polygon(outline, closed=True, facecolor=DEEP if deep else WATER, edgecolor='none', zorder=3))
        elif kind == 'polygon' and name in ('Rock pillar', 'Rock pier'):
            axes.add_patch(Polygon(outline, closed=True, facecolor=ROCK, edgecolor='none', zorder=2.5))
        else:
            floors.append(outline)
            axes.add_patch(Polygon(outline, closed=True, facecolor=FLOOR, edgecolor='none', zorder=2))
    if floors and scene.get('grid') != 'none':
        # The grid on the floor only, as a printed battle map has it.
        clip = Path.make_compound_path(*[Path(outline + outline[:1], closed=True) for outline in floors])
        rows = int(height / cell) + 1
        lines = [[(x * cell, 0), (x * cell, height)] for x in range(int(scene['columns']) + 1)]
        lines += [[(0, y * cell), (1000, y * cell)] for y in range(rows + 1)]
        grid = LineCollection(lines, colors=GRID, linewidths=.25, zorder=2.6)
        patch = PathPatch(clip, transform=axes.transData, facecolor='none', edgecolor='none')
        axes.add_patch(patch)
        grid.set_clip_path(patch)
        axes.add_collection(grid)
    walls = []
    for item in items:
        kind = item.get('kind')
        to = _transform(item, height)
        if kind == 'path' and len(item.get('points') or []) >= 2:
            points = [to(p) for p in item['points']]
            if float(item.get('height') or 0) > 0:
                walls.append(points)
            else:
                axes.add_line(_line(points, SOFT, .4, 4))
        elif kind == 'rectangle' and float(item.get('height') or 0) > 0:
            outline = [to(p) for p in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
            axes.add_patch(Polygon(outline, closed=True, facecolor=INK, edgecolor='none', zorder=4))
    if walls:
        axes.add_collection(LineCollection(walls, colors=INK, linewidths=max(.8, size * .2), capstyle='projecting',
                                           joinstyle='miter', zorder=6))
    for item in items:
        kind = item.get('kind')
        cx, cy = float(item['x']) * 10, float(item['y']) * height / 100
        half = 5 * float(item.get('size') or 1)
        if kind == 'door':
            state = item.get('door_state')
            if players and state == 'secret':
                # The players see a wall where the secret door is.
                to = _transform(item, height)
                axes.add_line(_line([to((-1, .89)), to((1, .89))], INK, max(.8, size * .2), 7))
                continue
            to = _transform(item, height)
            leaf = [to(p) for p in ((-.8, .7), (.8, .7), (.8, 1.08), (-.8, 1.08))]
            axes.add_patch(Polygon(leaf, closed=True, facecolor=INK if state == 'locked' else PAPER,
                                   edgecolor=INK, linewidth=.5, zorder=7))
            if state == 'secret':
                mx, my = to((0, .89))
                axes.text(mx, my, 'S', ha='center', va='center', fontsize=size * .7, fontweight='bold', color=INK,
                          zorder=8, path_effects=[effects.withStroke(linewidth=1.6, foreground=PAPER)])
        elif kind in ('stairs', 'trapdoor'):
            box = Rectangle((cx - half, cy - half), 2 * half, 2 * half, facecolor=PAPER, edgecolor=INK,
                            linewidth=.5, zorder=5)
            axes.add_patch(box)
            if kind == 'stairs':
                steps = [[(cx - half, cy - half + 2 * half * k / 5), (cx + half, cy - half + 2 * half * k / 5)]
                         for k in range(1, 5)]
                axes.add_collection(LineCollection(steps, colors=INK, linewidths=.35, zorder=5.1))
            else:
                axes.add_collection(LineCollection([[(cx - half, cy - half), (cx + half, cy + half)],
                                                    [(cx - half, cy + half), (cx + half, cy - half)]],
                                                   colors=INK, linewidths=.35, zorder=5.1))
        elif kind == 'pillar':
            axes.add_patch(Circle((cx, cy), half * .55, facecolor=INK, edgecolor='none', zorder=5))
        elif kind in SYMBOLS and SYMBOLS[kind].get('group') and kind not in ('rug', 'web', 'window'):
            to = _transform(item, height)
            outline = [to(p) for p in ((-.75, -.5), (.75, -.5), (.75, .5), (-.75, .5))]
            axes.add_patch(Polygon(outline, closed=True, facecolor='none', edgecolor=SOFT, linewidth=.3, zorder=4.5))
    # Each way to another level, lettered alike on both.
    for pin in level['pins']:
        letter = letters.get(pin['id'])
        if not letter:
            continue
        x, y = float(pin['x']) * 10, float(pin['y']) * height / 100
        arrow = '▼' if pin['label'].startswith('Down') else '▲'
        axes.text(x + cell * .55, y - cell * .55, letter + arrow, ha='left', va='bottom', fontsize=size * .75,
                  fontweight='bold', color=INK, zorder=9,
                  path_effects=[effects.withStroke(linewidth=1.8, foreground=PAPER)])
    for room in level['key']['rooms']:
        x, y = room['centre'][0] * 10, room['centre'][1] * height / 100
        axes.text(x, y, str(room['number']), ha='center', va='center', fontsize=size * 1.05, fontweight='bold',
                  color=INK, zorder=10, path_effects=[effects.withStroke(linewidth=2.2, foreground=PAPER)])


def _line(points, colour, width, z):
    from matplotlib.lines import Line2D
    return Line2D([p[0] for p in points], [p[1] for p in points], color=colour, linewidth=width, zorder=z,
                  solid_capstyle='projecting')


def _panels(levels: Sequence[Mapping[str, Any]], box: Tuple[float, float, float, float]):
    """Where each level's map goes in ``box`` (left, top, width, height,
    inches): the grid of panels that draws them largest."""
    left, top, width, height = box
    label = .17
    aspects = []
    for level in levels:
        x0, y0, x1, y1 = _bounds(level)
        aspects.append((x1 - x0) / max(1e-6, y1 - y0))
    aspect = max(aspects) if aspects else 1.0
    best = None
    n = max(1, len(levels))
    for columns in range(1, n + 1):
        rows = math.ceil(n / columns)
        panel_w = (width - (columns - 1) * GAP_IN) / columns
        panel_h = panel_w / aspect
        if rows * (panel_h + label) + (rows - 1) * GAP_IN > height:
            panel_h = (height - (rows - 1) * GAP_IN) / rows - label
            panel_w = panel_h * aspect
        if panel_w <= 0 or panel_h <= 0:
            continue
        if best is None or panel_w * panel_h > best[0]:
            best = (panel_w * panel_h, columns, rows, panel_w, panel_h)
    _area, columns, rows, panel_w, panel_h = best
    used_h = rows * (panel_h + label) + (rows - 1) * GAP_IN
    out = []
    for index, level in enumerate(levels):
        row, column = divmod(index, columns)
        in_row = min(columns, n - row * columns)
        row_w = in_row * panel_w + (in_row - 1) * GAP_IN
        x = left + (width - row_w) / 2 + column * (panel_w + GAP_IN)
        y = top + row * (panel_h + label + GAP_IN)
        own = aspects[index]
        w, h = (panel_w, panel_w / own) if own >= aspect else (panel_h * own, panel_h)
        out.append((x + (panel_w - w) / 2, y + label, w, h, y))
    return out, used_h


# ---------------------------------------------------------------------------
# The key
# ---------------------------------------------------------------------------

def _blocks(site: Mapping[str, Any], letters_note: str, players: bool, short: bool) -> List[Tuple[str, Any]]:
    """What the key columns hold, in order: level headings, room entries,
    the wandering table."""
    out: List[Tuple[str, Any]] = []
    many = len(site['levels']) > 1
    for level in site['levels']:
        if many:
            out.append(('heading', level['name']))
        for room in level['key']['rooms']:
            text = room['text']
            gm = '' if players else room['gm']
            if short:
                text = _first_sentence(text)
                gm = _first_sentence(gm)
            out.append(('room', (f"{room['number']}. {room['title']}", text, gm)))
        if not level['key']['rooms']:
            out.append(('room', ('', 'No rooms laid on this level yet.', '')))
    if not players:
        out.append(('heading', 'Wandering (d8)'))
        for number, text in enumerate(_wandering(site), 1):
            out.append(('table', (str(number), _first_sentence(text) if short else text)))
    if letters_note:
        out.append(('note', letters_note))
    return out


def _first_sentence(text: str) -> str:
    text = str(text or '').strip()
    for stop in ('. ', '! ', '? '):
        at = text.find(stop)
        if 0 < at < len(text) - 2:
            return text[:at + 1]
    return text


def _lay_key(blocks, box, size, measure) -> Optional[List[Tuple[float, float, str, float, str, str]]]:
    """The key's lines in columns inside ``box``: (x, y, text, size, face,
    colour) in inches from the top left, or None when it does not fit."""
    left, top, width, height = box
    column_w = (width - (KEY_COLUMNS - 1) * GAP_IN) / KEY_COLUMNS
    points = column_w * 72
    lead = size * 1.25 / 72
    column = 0
    y = top
    out = []

    def room_for(lines):
        nonlocal column, y
        if y + lines * lead > top + height + 1e-9:
            column += 1
            y = top
        return column < KEY_COLUMNS

    def x_of():
        return left + column * (column_w + GAP_IN)
    for kind, value in blocks:
        if kind == 'heading':
            if y > top:
                y += lead * .35
            # A heading keeps two lines of what follows with it.
            if not room_for(3):
                return None
            out.append((x_of(), y, value, size * 1.08, 'bold', INK))
            y += lead * 1.1
        elif kind == 'room':
            title, text, gm = value
            title_w = measure(title + ' ', size, 'bold') if title else 0.0
            lines = _wrap(text, points - title_w, points, size, 'regular', measure)
            gm_lines = _wrap('GM: ' + gm, points, points, size * .94, 'italic', measure) if gm else []
            for index, line in enumerate(lines):
                if not room_for(1):
                    return None
                if index == 0 and title:
                    out.append((x_of(), y, title, size, 'bold', INK))
                    out.append((x_of() + title_w / 72, y, line, size, 'regular', INK))
                else:
                    out.append((x_of(), y, line, size, 'regular', INK))
                y += lead
            for line in gm_lines:
                if not room_for(1):
                    return None
                out.append((x_of(), y, line, size * .94, 'italic', SOFT))
                y += lead * .97
            y += lead * .3
        elif kind == 'table':
            number, text = value
            indent = measure('8  ', size, 'bold')
            lines = _wrap(text, points - indent, points - indent, size, 'regular', measure)
            for index, line in enumerate(lines):
                if not room_for(1):
                    return None
                if index == 0:
                    out.append((x_of(), y, number, size, 'bold', INK))
                out.append((x_of() + indent / 72, y, line, size, 'regular', INK))
                y += lead
        elif kind == 'note':
            y += lead * .4
            for line in _wrap(value, points, points, size * .85, 'italic', measure):
                if not room_for(1):
                    return None
                out.append((x_of(), y, line, size * .85, 'italic', SOFT))
                y += lead * .9
    return out


# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------

def _subtitle(site: Mapping[str, Any]) -> str:
    record = site.get('record') or {}
    bits = []
    if record:
        from .site_builder import LABELS, VESSELS
        count = len(site['levels'])
        word = ('deck' if record['kind'] in VESSELS else 'level') + ('' if count == 1 else 's')
        bits.append(f"{LABELS.get(record['kind'], record['kind'])}, {count} {word}")
        place = record.get('place') or {}
        where = ', '.join(part for part in (place.get('name'), place.get('realm')) if part)
        if where:
            bits.append(where)
        if record.get('note'):
            bits.append(record['note'].rstrip('.'))
    scene = site['levels'][0]['appearance']['scene'] if site['levels'] else {}
    if scene.get('grid') != 'none' and scene.get('cell_size'):
        unit = {'ft': 'ft', 'm': 'm'}.get(scene.get('unit'), str(scene.get('unit') or ''))
        bits.append(f"one square is {scene['cell_size']:g} {unit}")
    return ' · '.join(bits)


def pdf(identifier: str, paper: str = 'a4', players: bool = False) -> bytes:
    """The site on one page of ``paper`` (A4 or Letter), portrait."""
    if paper not in PAPERS:
        raise ValueError('Choose A4 or Letter paper')
    site = gather(identifier)
    return render(site, paper, players)


def render(site: Mapping[str, Any], paper: str = 'a4', players: bool = False, *, thumbnail=False) -> bytes:
    import matplotlib
    matplotlib.use('Agg', force=False)
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages
    paths, FontProperties = _faces()
    measure = _Measure(paths)
    faces = {key: FontProperties(fname=path) for key, path in paths.items()}
    page_w, page_h = PAPERS[paper]
    usable_w = page_w - 2 * MARGIN_IN
    head = .62
    # Each way between levels lettered alike on its two levels.
    letters: Dict[str, str] = {}
    for level in site['levels']:
        for pin in level['pins']:
            if pin['id'].startswith('site-') and pin['id'] not in letters and len(letters) < len(LETTERS):
                letters[pin['id']] = LETTERS[len(letters)]
    note = ''
    if letters:
        note = ('Letters mark the stairs, ladders and shafts between levels, alike on the two they join '
                '(▼ leads down, ▲ up).')
    if any(item.get('kind') == 'door' and item.get('door_state') == 'secret' and not players
           for level in site['levels'] for item in level['appearance'].get('objects') or []):
        note += ' S marks a secret door; a filled door is locked.'
    chosen = None
    # Comfortable type with smaller maps before small type with large ones;
    # only then entries cut to their first sentence.
    tries = [(short, size, share) for short in (False, True)
             for sizes in (SIZES[:3], SIZES[3:]) for size in sizes for share in MAP_SHARES]
    for short, size, share in tries:
        map_h = (page_h - 2 * MARGIN_IN - head) * share
        _placed, used = _panels(site['levels'], (MARGIN_IN, MARGIN_IN + head, usable_w, map_h))
        key_top = MARGIN_IN + head + used + GAP_IN
        key_box = (MARGIN_IN, key_top, usable_w, page_h - MARGIN_IN - .18 - key_top)
        laid = _lay_key(_blocks(site, note.strip(), players, short), key_box, size, measure)
        if laid is not None:
            chosen = (share, size, laid)
            break
    if chosen is None:
        # Past every step: the smallest type, and what does not fit is left
        # for the room key's own PDF.
        share, size = MAP_SHARES[-1], SIZES[-1]
        map_h = (page_h - 2 * MARGIN_IN - head) * share
        _placed, used = _panels(site['levels'], (MARGIN_IN, MARGIN_IN + head, usable_w, map_h))
        key_top = MARGIN_IN + head + used + GAP_IN
        key_box = (MARGIN_IN, key_top, usable_w, page_h - MARGIN_IN - .18 - key_top)
        blocks = _blocks(site, '', players, True)
        while blocks and _lay_key(blocks + [('note', 'More rooms are in the room key.')], key_box, size, measure) is None:
            blocks.pop()
        chosen = (share, size, _lay_key(blocks + [('note', 'More rooms are in the room key.')], key_box, size, measure) or [])
    share, size, laid = chosen
    map_h = (page_h - 2 * MARGIN_IN - head) * share
    stream = io.BytesIO()
    title = str(site['name'])
    with matplotlib.rc_context({'pdf.fonttype': 42}):
        with PdfPages(stream, metadata={'Title': title, 'Creator': 'CartoVox'}) as document:
            figure = plt.figure(figsize=(page_w, page_h))
            try:
                figure.patch.set_facecolor(PAPER)
                fx = lambda x: x / page_w
                fy = lambda y: 1 - y / page_h
                figure.text(fx(MARGIN_IN), fy(MARGIN_IN), title + (' (players)' if players else ''), fontsize=15,
                            va='top', ha='left', fontproperties=faces['bold'], color=INK)
                subtitle = _subtitle(site)
                if subtitle:
                    figure.text(fx(MARGIN_IN), fy(MARGIN_IN + .3), subtitle, fontsize=7.2, va='top', ha='left',
                                fontproperties=faces['regular'], color=SOFT)
                placed, _used = _panels(site['levels'], (MARGIN_IN, MARGIN_IN + head, usable_w, map_h))
                for level, (x, y, w, h, label_y) in zip(site['levels'], placed):
                    figure.text(fx(x), fy(label_y), level['name'], fontsize=7.4, va='top', ha='left',
                                fontproperties=faces['bold'], color=INK)
                    axes = figure.add_axes((fx(x), fy(y + h), w / page_w, h / page_h))
                    _draw_level(axes, level, letters, players, size)
                for x, y, text, points, face, colour in laid:
                    figure.text(fx(x), fy(y), text, fontsize=points, va='top', ha='left',
                                fontproperties=faces[face], color=colour)
                figure.text(.5, fy(page_h - MARGIN_IN * .55), 'Made with CartoVox', fontsize=6, ha='center',
                            va='bottom', fontproperties=faces['regular'], color=SOFT)
                if thumbnail:
                    preview = io.BytesIO()
                    figure.savefig(preview, format="png", dpi=96)
                    return preview.getvalue()
                document.savefig(figure)
            finally:
                plt.close(figure)
    return stream.getvalue()
