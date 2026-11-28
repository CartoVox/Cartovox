"""Ships, airships and built dungeons as linked Scene Studio levels (1.0.2).

A natural cave comes from the rock under a place (world/cave_scenes.py); a
ship, a keep or a catacomb is built. This lays one out on the battle-map
grid, one scene per deck or floor, so every Scene Studio tool and every
tabletop export (Foundry, Universal VTT, Fantasy Grounds, Owlbear, Roll20)
works on it unchanged:

* **Vessels**: a galleon, caravel, longship, river barge or airship. The
  hull is the room tool's own floor cells inside a drawn hull, its decks
  cut stern to bow into the captain's cabin, the open deck, the forecastle,
  the gun deck, the holds. Each vessel names the Travel mode it sails with
  (world/travel_settings.py MODES), so its plan says how far it goes in a
  day.
* **Architectural dungeons**: a keep, a wizard's tower, catacombs, a mine,
  a prison or a sunken temple, floor by floor. Rooms tile a footprint (a
  keep's square, a tower's circle) or stand apart joined by passages. Doors
  join every room to the rest and then a few more, so there are loops to
  run round (Jennell Jaquays' way), with a secret door or two; stairs,
  ladders and shafts join the floors, more than one way between some, and
  a shaft or a hidden stair that skips a floor.

Each level is a scene; the entrance level is the parent and the others its
children. A stair is a stamp on both levels, on the same square, and a
hotspot on each that opens the other (world/scene_hotspots.py), as a city's
underground is linked to its streets (world/scene_underground.py). Each
level's room key (world/room_key.py) is written from the place: its
realm, its people and their faith, the creatures of the world's bestiary
that range there, and names in the tongue spoken there
(world/name_forge.py). A wandering-monster table for the whole site is
kept in the entrance level's ``site-source.json``, which the one-page
dungeon sheet prints (world/one_page_dungeon.py).

Everything is seeded by the world, the place, the kind and the author's
variant number, so the same ship or keep comes out the same. The world is
only read.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

FORMAT = 'cartovox-site-source'
FILENAME = 'site-source.json'
MODEL = 1
MAX_BYTES = 64 * 1024
#: Every level is a battle map of five-foot squares.
CELL_FT = 5
#: A wall is ten feet high, so a tabletop reads it as blocking sight.
WALL_FT = 10

Cell = Tuple[int, int]

#: Vessels and dungeons, in the order the generator offers them.
VESSELS = ('galleon', 'caravel', 'longship', 'barge', 'airship')
DUNGEONS = ('keep', 'tower', 'catacombs', 'mine', 'prison', 'temple')
KINDS = VESSELS + DUNGEONS
LABELS = {'galleon': 'Galleon', 'caravel': 'Caravel', 'longship': 'Longship', 'barge': 'River barge',
          'airship': 'Airship', 'keep': 'Castle keep', 'tower': "Wizard's tower", 'catacombs': 'Catacombs',
          'mine': 'Mine', 'prison': 'Prison', 'temple': 'Sunken temple'}
#: The Travel mode each vessel sails with (world/travel_settings.py).
VESSEL_MODES = {'galleon': 'ship', 'caravel': 'ship', 'longship': 'ship', 'barge': 'riverboat',
                'airship': 'airship'}

#: Paper, floor and wall colours of each kind.
LOOKS = {
    'vessel': {'background': '#2e4a57', 'floor': '#b08a5a', 'wall': '#4a3220', 'hull': '#6b4a2b'},
    'airship': {'background': '#9db7c9', 'floor': '#b6956a', 'wall': '#4a3220', 'hull': '#7a5a3a'},
    'keep': {'background': '#2a2622', 'floor': '#cbbfa8', 'wall': '#3b3128', 'hull': '#5d554b'},
    'tower': {'background': '#2a2622', 'floor': '#c2b8a6', 'wall': '#3b3128', 'hull': '#5d554b'},
    'catacombs': {'background': '#211e1b', 'floor': '#b9ad97', 'wall': '#3b3128'},
    'mine': {'background': '#211e1b', 'floor': '#9a8b76', 'wall': '#3a3027'},
    'prison': {'background': '#211e1b', 'floor': '#bdb5a6', 'wall': '#33302c'},
    'temple': {'background': '#1c2428', 'floor': '#b4b9ac', 'wall': '#3b3a34'},
}
WATER = '#8cb7c2'
DEEP_WATER = '#4f7f95'

#: What each room is: its title, how it is furnished, and whether its door is
#: kept locked.
USES: Dict[str, Tuple[str, str, bool]] = {
    # Vessels
    'captain': ("Captain's cabin", 'cabin', True), 'chartroom': ('Chart room', 'study', False),
    'deck': ('Main deck', 'deck', False), 'forecastle': ('Forecastle', 'store', False),
    'quarterdeck': ('Quarterdeck', 'deck', False),
    'wardroom': ("Officers' wardroom", 'mess', False), 'gundeck': ('Gun deck', 'guns', False),
    'galley': ('Galley', 'kitchen', False), 'hold': ('Cargo hold', 'store', False),
    'magazine': ('Powder magazine', 'powder', True), 'berth': ('Crew berths', 'berth', False),
    'brig': ('Brig', 'cell', True), 'sail_locker': ('Sail locker', 'store', False),
    'stores': ('Ship stores', 'store', False), 'steering': ('Steering platform', 'deck', False),
    'rowing': ('Rowing deck', 'rowing', False), 'prow': ('Prow', 'deck', False),
    'bargee': ("Bargee's cabin", 'cabin', False), 'cargo_deck': ('Cargo deck', 'store', False),
    'bridge': ('Bridge', 'study', False), 'promenade': ('Promenade deck', 'deck', False),
    'cargo_bay': ('Cargo bay', 'store', False), 'crew': ('Crew quarters', 'berth', False),
    'engine': ('Engine room', 'engine', True), 'workshop': ('Rigging workshop', 'workshop', False),
    # Keeps, towers and prisons
    'entrance': ('Entrance hall', 'guard', False), 'great_hall': ('Great hall', 'hall', False),
    'kitchen': ('Kitchen', 'kitchen', False), 'guardroom': ('Guardroom', 'guard', False),
    'storeroom': ('Storeroom', 'store', False), 'well_room': ('Well room', 'well', False),
    'wine_cellar': ('Wine cellar', 'store', False), 'cellar_cells': ('Cellar cells', 'cell', True),
    'solar': ('Solar', 'solar', False), 'bedchamber': ('Bedchamber', 'bed', False),
    'chapel': ('Chapel', 'shrine', False), 'study': ('Study', 'study', False),
    'treasury': ('Treasury', 'vault', True), 'armoury': ('Armoury', 'armoury', True),
    'roof': ('Battlements', 'deck', False), 'turret': ('Turret', 'guard', False),
    'library': ('Library', 'library', False), 'laboratory': ('Laboratory', 'lab', False),
    'sanctum': ('Inner sanctum', 'sanctum', True), 'observatory': ('Observatory', 'observatory', False),
    'vault': ('Vault', 'vault', True), 'antechamber': ('Antechamber', 'guard', False),
    'warden': ("Warden's office", 'study', True), 'mess': ('Mess hall', 'mess', False),
    'cell': ('Cell', 'cell', True), 'guardpost': ('Guard post', 'guard', False),
    'oubliette': ('Oubliette', 'pit', False), 'interrogation': ('Interrogation room', 'cell', True),
    # Catacombs, mines and temples
    'crypt': ('Crypt', 'crypt', False), 'ossuary': ('Ossuary', 'ossuary', False),
    'tomb': ('Sealed tomb', 'crypt', True), 'shrine': ('Shrine', 'shrine', False),
    'embalming': ('Embalming room', 'lab', False), 'collapsed': ('Collapsed chamber', 'ruin', False),
    'adit': ('Adit mouth', 'mine', False), 'ore_face': ('Ore face', 'mine', False),
    'winch': ('Winch room', 'workshop', False), 'foreman': ("Foreman's office", 'study', False),
    'miners': ('Miners\' bunks', 'berth', False), 'flooded_drift': ('Flooded drift', 'ruin', False),
    'deep_vein': ('Deep vein', 'mine', False), 'strongroom': ('Forgotten strongroom', 'vault', True),
    'nave': ('Flooded nave', 'shrine', False), 'cloister': ('Drowned cloister', 'ruin', False),
    'reliquary': ('Reliquary', 'vault', True), 'drowned_crypt': ('Drowned crypt', 'crypt', False),
    'baptistry': ('Baptistry', 'well', False), 'sunken_sanctum': ('Sunken sanctum', 'sanctum', False),
}


def _ft(cells: float) -> int:
    return int(round(cells * CELL_FT))


# ---------------------------------------------------------------------------
# Levels on the grid
# ---------------------------------------------------------------------------

class Level:
    """One deck or floor on a grid of five-foot cells.

    ``cells`` maps each floor cell to its room (``r1``, ``r2``... or
    ``hall`` for a passage, which the key does not number); ``doors`` are
    the cell sides a door stands across, ``(c1, r1, c2, r2)`` in cell units
    with their state; ``pieces`` are the stamps standing on the floor, at
    cell coordinates; ``water`` the cells under water; ``hull`` a drawn
    outline under the floor, in cell units."""

    def __init__(self, name: str, cols: int, rows: int):
        self.name = name
        self.cols = cols
        self.rows = rows
        self.cells: Dict[Cell, str] = {}
        self.uses: Dict[str, str] = {}
        self.doors: List[Tuple[Tuple[int, int, int, int], str]] = []
        self.pieces: List[Dict[str, Any]] = []
        self.water: Dict[Cell, bool] = {}
        self.hull: List[Tuple[float, float]] = []

    def room_cells(self) -> Dict[str, List[Cell]]:
        out: Dict[str, List[Cell]] = {}
        for cell, room in self.cells.items():
            out.setdefault(room, []).append(cell)
        return out

    def summary(self) -> Dict[str, Any]:
        rooms = self.room_cells()
        return {'name': self.name, 'cols': self.cols, 'rows': self.rows,
                'rooms': sorted((room, self.uses.get(room, ''), len(cells)) for room, cells in rooms.items()),
                'doors': sorted((list(edge), state) for edge, state in self.doors),
                'pieces': len(self.pieces), 'water': len(self.water)}


def _bbox(cells: Iterable[Cell]) -> Tuple[int, int, int, int]:
    cells = list(cells)
    return (min(c for c, _ in cells), min(r for _, r in cells), max(c for c, _ in cells), max(r for _, r in cells))


def _neighbours(cell: Cell) -> List[Cell]:
    c, r = cell
    return [(c + 1, r), (c - 1, r), (c, r + 1), (c, r - 1)]


def _edge(a: Cell, b: Cell) -> Tuple[int, int, int, int]:
    """The cell side between two neighbouring cells, in cell units."""
    (c1, r1), (c2, r2) = a, b
    if c1 != c2:
        x = max(c1, c2)
        return (x, r1, x, r1 + 1)
    y = max(r1, r2)
    return (c1, y, c1 + 1, y)


def _components(cells: Set[Cell]) -> List[Set[Cell]]:
    left = set(cells)
    out = []
    while left:
        start = min(left)
        group = {start}
        stack = [start]
        left.discard(start)
        while stack:
            for other in _neighbours(stack.pop()):
                if other in left:
                    left.discard(other)
                    group.add(other)
                    stack.append(other)
        out.append(group)
    return out


def _tidy(level: Level, smallest: int = 4) -> None:
    """Every room one piece of at least ``smallest`` cells, at least two
    cells wide somewhere: a stray fragment joins the neighbour it shares
    most sides with."""
    for _round in range(6):
        changed = False
        for room, cells in sorted(level.room_cells().items()):
            if room == 'hall':
                continue
            parts = sorted(_components(set(cells)), key=lambda part: (-len(part), min(part)))
            keep = parts[0]
            c0, r0, c1, r1 = _bbox(keep)
            thin = len(keep) < smallest or min(c1 - c0, r1 - r0) < 1
            for part in parts[1:] + ([keep] if thin else []):
                shared: Dict[str, int] = {}
                for cell in part:
                    for other in _neighbours(cell):
                        owner = level.cells.get(other)
                        if owner and owner != room and owner != 'hall':
                            shared[owner] = shared.get(owner, 0) + 1
                if not shared:
                    continue
                into = max(sorted(shared), key=lambda key: shared[key])
                for cell in part:
                    level.cells[cell] = into
                changed = True
        if not changed:
            break
    present = set(level.cells.values())
    level.uses = {room: use for room, use in level.uses.items() if room in present}


def _bsp(cells: Set[Cell], count: int, rng: random.Random, min_side: int = 3) -> List[Set[Cell]]:
    """A footprint cut into about ``count`` rooms by straight walls, the
    biggest piece first, each piece at least ``min_side`` cells across."""
    pieces = [set(cells)]
    while len(pieces) < count:
        pieces.sort(key=lambda piece: (-len(piece), min(piece)))
        for index, piece in enumerate(pieces):
            c0, r0, c1, r1 = _bbox(piece)
            w, h = c1 - c0 + 1, r1 - r0 + 1
            options = []
            if w >= 2 * min_side:
                options.append(('c', c0 + min_side, c1 - min_side + 1, w))
            if h >= 2 * min_side:
                options.append(('r', r0 + min_side, r1 - min_side + 1, h))
            if not options:
                continue
            # Cut across the longer side, a little off the middle.
            axis, low, high, _span = max(options, key=lambda row: (row[3], row[0]))
            middle = (low + high) / 2
            spread = max(0, (high - low) // 3)
            at = int(round(middle + rng.randint(-spread, spread))) if spread else int(round(middle))
            at = max(low, min(high, at))
            first = {cell for cell in piece if (cell[0] if axis == 'c' else cell[1]) < at}
            second = piece - first
            if len(first) < min_side * 2 or len(second) < min_side * 2:
                continue
            pieces[index:index + 1] = [first, second]
            break
        else:
            break
    return pieces


def _doors(level: Level, rng: random.Random, loops: float = .35, secret: float = .35,
           locked: Sequence[str] = ()) -> None:
    """Doors so every room is reached, then a share more for loops; a share
    of the extra ones secret. A room whose use keeps its door locked gets
    locked doors."""
    shared: Dict[Tuple[str, str], List[Tuple[int, int, int, int]]] = {}
    for cell, room in level.cells.items():
        for other in ((cell[0] + 1, cell[1]), (cell[0], cell[1] + 1)):
            owner = level.cells.get(other)
            if owner is None or owner == room:
                continue
            pair = tuple(sorted((room, owner)))
            shared.setdefault(pair, []).append(_edge(cell, other))
    pairs = sorted(shared)
    rng.shuffle(pairs)
    # Rooms to a passage first: a passage is one room and every room off it
    # needs its door; then the rest of a spanning tree.
    pairs.sort(key=lambda pair: 'hall' not in pair)
    parent: Dict[str, str] = {}

    def find(room: str) -> str:
        while parent.get(room, room) != room:
            room = parent[room]
        return room
    chosen: List[Tuple[Tuple[str, str], str]] = []
    for pair in pairs:
        a, b = find(pair[0]), find(pair[1])
        if a != b:
            parent[a] = b
            chosen.append((pair, 'tree'))
        elif rng.random() < loops:
            chosen.append((pair, 'loop'))
    for pair, why in chosen:
        edges = sorted(shared[pair])
        # A door near the middle of the wall the two rooms share.
        edge = edges[len(edges) // 2 + rng.randint(-(len(edges) // 4), len(edges) // 4)] if len(edges) > 2 else edges[0]
        uses = [level.uses.get(room, '') for room in pair]
        if any(use in locked or USES.get(use, ('', '', False))[2] for use in uses):
            state = 'locked'
        elif why == 'loop' and rng.random() < secret:
            state = 'secret'
        else:
            state = 'closed'
        level.doors.append((edge, state))


def _scatter(level: Level, uses: Sequence[str], rng: random.Random, must: Sequence[Cell] = (),
             size: Tuple[int, int] = (3, 6), wander: bool = False, loops: int = 2) -> None:
    """Rooms standing apart on the grid, joined by one-cell passages: each
    to its nearest neighbour (a spanning tree), then ``loops`` more across.
    A cell in ``must`` (where a stair comes down from the level above) is
    always inside a room."""
    cols, rows = level.cols, level.rows
    boxes: List[Tuple[int, int, int, int]] = []
    for c, r in must:
        if any(b[0] <= c <= b[2] and b[1] <= r <= b[3] for b in boxes):
            continue
        c0, r0 = max(1, min(cols - 4, c - 1)), max(1, min(rows - 4, r - 1))
        boxes.append((c0, r0, c0 + 2, r0 + 2))
    landed = len(boxes)
    low, high = size
    for _try in range(len(uses) * 400):
        if len(boxes) >= len(uses):
            break
        w, h = rng.randint(low, high), rng.randint(low, max(low, high - 1))
        if w + 2 > cols or h + 2 > rows:
            continue
        c0, r0 = rng.randint(1, cols - w - 1), rng.randint(1, rows - h - 1)
        box = (c0, r0, c0 + w - 1, r0 + h - 1)
        if any(box[0] <= b[2] + 2 and box[2] >= b[0] - 2 and box[1] <= b[3] + 2 and box[3] >= b[1] - 2 for b in boxes):
            continue
        boxes.append(box)
    # The rooms a stair lands in take the first uses, in order; of the
    # rest the biggest takes the next (a temple's nave is its largest room).
    rest = sorted(range(landed, len(boxes)), key=lambda i: (-(boxes[i][2] - boxes[i][0] + 1) * (boxes[i][3] - boxes[i][1] + 1), i))
    order = {box_index: rank for rank, box_index in enumerate(list(range(landed)) + rest)}
    for index, box in enumerate(boxes):
        room = f'r{index + 1}'
        rank = order[index]
        level.uses[room] = uses[rank] if rank < len(uses) else uses[-1]
        for r in range(box[1], box[3] + 1):
            for c in range(box[0], box[2] + 1):
                level.cells.setdefault((c, r), room)

    def middle(box):
        return ((box[0] + box[2]) // 2, (box[1] + box[3]) // 2)
    links = []
    joined = {0}
    while len(joined) < len(boxes):
        best = None
        for a in sorted(joined):
            for b in range(len(boxes)):
                if b in joined:
                    continue
                (ac, ar), (bc, br) = middle(boxes[a]), middle(boxes[b])
                distance = abs(ac - bc) + abs(ar - br)
                if best is None or distance < best[0]:
                    best = (distance, a, b)
        links.append((best[1], best[2]))
        joined.add(best[2])
    for _ in range(loops if len(boxes) > 3 else 0):
        a = rng.randrange(len(boxes))
        b = (a + 1 + rng.randrange(len(boxes) - 1)) % len(boxes)
        if (a, b) not in links and (b, a) not in links:
            links.append((a, b))
    doors: Dict[Tuple[int, int, int, int], str] = {}
    for a, b in links:
        (c, r), (tc, tr) = middle(boxes[a]), middle(boxes[b])
        path = [(c, r)]
        waypoints = []
        if wander:
            # A mine's drift bends where the miners followed the vein.
            waypoints.append((max(1, min(cols - 2, (c + tc) // 2 + rng.randint(-3, 3))),
                              max(1, min(rows - 2, (r + tr) // 2 + rng.randint(-3, 3)))))
        waypoints.append((tc, tr))
        for wc, wr in waypoints:
            across = rng.random() < .5
            targets = [(wc, r), (wc, wr)] if across else [(c, wr), (wc, wr)]
            for gc, gr in targets:
                while (c, r) != (gc, gr):
                    if c != gc:
                        c += 1 if gc > c else -1
                    else:
                        r += 1 if gr > r else -1
                    path.append((c, r))
        for cell in path:
            level.cells.setdefault(cell, 'hall')
        for one, two in zip(path, path[1:]):
            if level.cells[one] != level.cells[two]:
                doors.setdefault(_edge(one, two), 'closed')
    for edge, state in sorted(doors.items()):
        level.doors.append((edge, state))


# ---------------------------------------------------------------------------
# Vessels
# ---------------------------------------------------------------------------

#: Each vessel: its grid, its length and beam in cells, the half-beam along
#: its length (stern at 0, bow at 1), its decks (stern to bow, a band's
#: two uses split port and starboard), its masts and its ladders.
VESSEL_PLANS: Dict[str, Dict[str, Any]] = {
    'galleon': {'cols': 34, 'length': 28, 'beam': 8, 'shape': 'galleon',
                'decks': [('Main deck', [(.2, ('captain', 'chartroom')), (.8, 'deck'), (1, 'forecastle')]),
                          ('Gun deck', [(.18, 'wardroom'), (.82, 'gundeck'), (1, 'galley')]),
                          ('Lower hold', [(.16, 'magazine'), (.5, 'hold'), (.8, 'berth'), (1, ('brig', 'sail_locker'))])],
                'masts': [(.3, 'Mizzenmast'), (.55, 'Mainmast'), (.79, 'Foremast')],
                'links': [(0, 1, .5, -1, 'trapdoor', 'Main hatch'), (0, 1, .24, 1, 'stairs', 'Aft companionway'),
                          (1, 2, .42, 1, 'trapdoor', 'Cargo hatch'), (1, 2, .7, -1, 'stairs', 'Fore ladder'),
                          (0, 2, .64, 1, 'trapdoor', 'Hoist well')]},
    'caravel': {'cols': 24, 'length': 18, 'beam': 6, 'shape': 'galleon',
                'decks': [('Main deck', [(.26, 'captain'), (.82, 'deck'), (1, 'forecastle')]),
                          ('Hold', [(.3, 'berth'), (.8, 'hold'), (1, 'stores')])],
                'masts': [(.4, 'Mainmast'), (.72, 'Foremast')],
                'links': [(0, 1, .55, -1, 'trapdoor', 'Main hatch'), (0, 1, .3, 1, 'stairs', 'Aft ladder')]},
    'longship': {'cols': 24, 'length': 20, 'beam': 4, 'shape': 'longship',
                 'decks': [('Deck', [(.14, 'steering'), (.86, 'rowing'), (1, 'prow')])],
                 'masts': [(.5, 'Mast')], 'links': []},
    'barge': {'cols': 24, 'length': 20, 'beam': 5, 'shape': 'barge',
              'decks': [('Deck', [(.26, 'bargee'), (1, 'cargo_deck')]),
                        ('Hold', [(.3, 'berth'), (1, 'hold')])],
              'masts': [(.6, 'Mast')],
              'links': [(0, 1, .62, -1, 'trapdoor', 'Cargo hatch'), (0, 1, .16, 1, 'stairs', 'Cabin ladder')]},
    'airship': {'cols': 34, 'length': 28, 'beam': 7, 'shape': 'airship',
                'decks': [('Promenade deck', [(.22, 'captain'), (.82, 'promenade'), (1, 'bridge')]),
                          ('Cargo deck', [(.26, 'crew'), (.72, 'cargo_bay'), (1, 'galley')]),
                          ('Engine gondola', [(.36, 'engine'), (.66, 'workshop'), (1, 'stores')])],
                'masts': [],
                'links': [(0, 1, .3, 1, 'stairs', 'Aft stair'), (0, 1, .6, -1, 'trapdoor', 'Cargo hatch'),
                          (1, 2, .44, 1, 'trapdoor', 'Gondola ladder'), (1, 2, .8, -1, 'stairs', 'Fore stair'),
                          (0, 2, .52, 1, 'trapdoor', 'Lift shaft')]},
}


def _half_beam(shape: str, t: float) -> float:
    """How wide the hull is at ``t`` along it, 0 to 1 of its half-beam."""
    if t < 0 or t > 1:
        return 0.0
    if shape == 'galleon':
        # A square stern, fullest a little aft of the middle, a fine bow.
        if t <= .45:
            return .8 + .2 * t / .45
        return max(0.0, 1 - ((t - .45) / .55) ** 2) ** .5
    if shape == 'longship':
        return math.sin(math.pi * t) ** .55
    if shape == 'barge':
        return min(1.0, .6 + .4 * t / .06, .6 + .4 * (1 - t) / .08)
    return math.sin(math.pi * t) ** .45


def _vessel(kind: str, rng: random.Random) -> Tuple[List[Level], List[Dict[str, Any]], int]:
    plan = VESSEL_PLANS[kind]
    cols = plan['cols']
    rows = cols // 2
    length, beam = plan['length'], plan['beam']
    x0 = (cols - length) / 2
    mid = rows / 2
    hull: Set[Cell] = set()
    for c in range(cols):
        t = (c + .5 - x0) / length
        half = _half_beam(plan['shape'], t) * beam / 2
        if half < .5:
            continue
        for r in range(rows):
            if abs(r + .5 - mid) <= half + 1e-9:
                hull.add((c, r))
    # The drawn hull, a third of a cell outside the floor.
    outline = []
    steps = 48
    for i in range(steps + 1):
        t = i / steps
        outline.append((x0 + t * length, mid - _half_beam(plan['shape'], t) * beam / 2 - .35))
    for i in range(steps, -1, -1):
        t = i / steps
        outline.append((x0 + t * length, mid + _half_beam(plan['shape'], t) * beam / 2 + .35))
    levels: List[Level] = []
    for name, bands in plan['decks']:
        level = Level(name, cols, rows)
        level.hull = outline
        counter = 0
        start = 0.0
        for end, use in bands:
            band = [cell for cell in hull if start <= (cell[0] + .5 - x0) / length < end + (1e-9 if end >= 1 else 0)]
            start = end
            if not band:
                continue
            if isinstance(use, tuple):
                for side, part in enumerate(use):
                    counter += 1
                    room = f'r{counter}'
                    level.uses[room] = part
                    for cell in band:
                        if (cell[1] + .5 < mid) == (side == 0):
                            level.cells[cell] = room
            else:
                counter += 1
                room = f'r{counter}'
                level.uses[room] = use
                for cell in band:
                    level.cells[cell] = room
        _tidy(level, smallest=3)
        _doors(level, rng, loops=.6, secret=.25)
        levels.append(level)
    # Masts stand on every deck, at the same place.
    for t, name in plan['masts']:
        c = int(x0 + t * length)
        for depth, level in enumerate(levels):
            label = name if depth == 0 else f'{name} (foot)'
            level.pieces.append({'kind': 'pillar', 'name': label, 'x': c + .5, 'y': mid, 'cells': .9})
    links = []
    for index, (a, b, t, side, stamp, name) in enumerate(plan['links']):
        # Either side of the keel line, so a ladder never stands on a mast.
        c = int(x0 + t * length)
        r = int(mid) - 1 if side < 0 else int(mid)
        if (c, r) not in hull:
            continue
        links.append({'id': f'l{index + 1}', 'a': a, 'b': b, 'c': c, 'r': r, 'kind': stamp, 'name': name})
    return levels, links, 0


# ---------------------------------------------------------------------------
# Built dungeons
# ---------------------------------------------------------------------------

def _footprint_square(cols: int, margin: int) -> Set[Cell]:
    return {(c, r) for c in range(margin, cols - margin) for r in range(margin, cols - margin)}


def _footprint_circle(cols: int, radius: float) -> Set[Cell]:
    centre = cols / 2
    return {(c, r) for c in range(cols) for r in range(cols)
            if math.hypot(c + .5 - centre, r + .5 - centre) <= radius}


def _partitioned(name: str, cols: int, footprint: Set[Cell], uses: Sequence[str], rng: random.Random,
                 min_side: int = 3, fixed: Sequence[Tuple[Set[Cell], str]] = ()) -> Level:
    """A floor whose rooms tile the footprint: the biggest room takes the
    first use, and so on. ``fixed`` rooms (turrets) are cut out first."""
    level = Level(name, cols, cols)
    rest = set(footprint)
    counter = 0
    for cells, use in fixed:
        counter += 1
        room = f'r{counter}'
        level.uses[room] = use
        for cell in cells & rest:
            level.cells[cell] = room
        rest -= cells
    pieces = sorted(_bsp(rest, len(uses), rng, min_side), key=lambda piece: (-len(piece), min(piece)))
    for index, piece in enumerate(pieces):
        counter += 1
        room = f'r{counter}'
        level.uses[room] = uses[index] if index < len(uses) else uses[-1]
        for cell in piece:
            level.cells[cell] = room
    _tidy(level)
    return level


def _outer_door(level: Level, footprint: Set[Cell], side: str = 'bottom') -> None:
    """A door in the outer wall: the way in."""
    edge_cells = sorted(cell for cell in footprint if (cell[0], cell[1] + 1) not in footprint) if side == 'bottom' \
        else sorted(cell for cell in footprint if (cell[0], cell[1] - 1) not in footprint)
    if not edge_cells:
        return
    cell = edge_cells[len(edge_cells) // 2]
    outside = (cell[0], cell[1] + 1) if side == 'bottom' else (cell[0], cell[1] - 1)
    level.doors.append((_edge(cell, outside), 'closed'))


def _keep(rng: random.Random) -> Tuple[List[Level], List[Dict[str, Any]], int]:
    cols = 22
    footprint = _footprint_square(cols, 3)
    lo, hi = 3, cols - 4
    turrets = [({(c, r) for c in range(x, x + 3) for r in range(y, y + 3)}, 'turret')
               for x, y in ((lo, lo), (hi - 2, hi - 2))]
    roof = _partitioned('Battlements', cols, footprint, ['roof'], rng, fixed=turrets)
    lord = _partitioned("Lord's floor", cols, footprint, ['solar', 'bedchamber', 'chapel', 'study', 'treasury'], rng)
    hall = _partitioned('Great hall floor', cols, footprint, ['great_hall', 'entrance', 'kitchen', 'guardroom', 'armoury'], rng)
    cellar = _partitioned('Cellars', cols, footprint, ['storeroom', 'wine_cellar', 'well_room', 'cellar_cells'], rng)
    levels = [roof, lord, hall, cellar]
    for level in levels:
        _doors(level, rng, loops=.45, secret=.4)
    _outer_door(hall, footprint)
    links = [
        # The great stair in one corner runs the height of the keep.
        # Each flight lands beside the next, so no square holds two stairs.
        {'id': 'l1', 'a': 0, 'b': 1, 'c': lo + 1, 'r': lo + 1, 'kind': 'stairs', 'name': 'Turret stair'},
        {'id': 'l2', 'a': 1, 'b': 2, 'c': lo + 2, 'r': lo + 1, 'kind': 'stairs', 'name': 'Great stair'},
        {'id': 'l3', 'a': 2, 'b': 3, 'c': lo + 1, 'r': lo + 2, 'kind': 'stairs', 'name': 'Cellar stair'},
        # The servants' stair, the other way between the hall and the lord.
        {'id': 'l4', 'a': 1, 'b': 2, 'c': hi - 1, 'r': hi - 1, 'kind': 'stairs', 'name': "Servants' stair"},
        # And a hidden stair from the lord's floor straight to the cellars.
        {'id': 'l5', 'a': 1, 'b': 3, 'c': hi - 1, 'r': lo + 1, 'kind': 'trapdoor', 'name': 'Hidden stair'},
    ]
    return levels, links, 2


def _tower(rng: random.Random) -> Tuple[List[Level], List[Dict[str, Any]], int]:
    cols = 18
    footprint = _footprint_circle(cols, 7.6)
    plan = [('Observatory', ['observatory']), ('Sanctum', ['sanctum', 'bedchamber']),
            ('Laboratory', ['laboratory', 'storeroom']), ('Library', ['library', 'study']),
            ('Entrance hall', ['entrance', 'guardroom', 'kitchen']), ('Vault', ['vault', 'antechamber'])]
    levels = [_partitioned(name, cols, footprint, uses, rng, min_side=4) for name, uses in plan]
    for level in levels:
        _doors(level, rng, loops=.5, secret=.5)
    _outer_door(levels[4], footprint)
    centre = cols // 2
    # The spiral stair turns as it climbs: each flight lands beside the last.
    turns = [(0, 0), (1, 0), (1, 1), (0, 1)]
    links = [{'id': f'l{i + 1}', 'a': i, 'b': i + 1, 'c': centre - 1 + turns[i % 4][0], 'r': centre - 1 + turns[i % 4][1],
              'kind': 'stairs', 'name': 'Spiral stair'} for i in range(len(levels) - 1)]
    # A shaft the wizard floats up and down, skipping the floors between.
    links.append({'id': 'l9', 'a': 2, 'b': 5, 'c': centre - 3, 'r': centre + 2, 'kind': 'trapdoor',
                  'name': 'Levitation shaft'})
    links.append({'id': 'l10', 'a': 0, 'b': 2, 'c': centre + 3, 'r': centre - 2, 'kind': 'trapdoor',
                  'name': 'Star shaft'})
    return levels, links, 4


def _stacked(names_uses: Sequence[Tuple[str, Sequence[str]]], cols: int, rng: random.Random,
             pairs: Sequence[Tuple[int, int, str, str]], size=(3, 6), wander=False,
             wet: Sequence[float] = ()) -> Tuple[List[Level], List[Dict[str, Any]]]:
    """Levels of rooms and passages, top first, with the stairs of ``pairs``
    ((upper, lower, stamp, name)) landing inside a room on both."""
    levels: List[Level] = []
    links: List[Dict[str, Any]] = []
    for index, (name, uses) in enumerate(names_uses):
        level = Level(name, cols, cols)
        must = [(row['c'], row['r']) for row in links if row['b'] == index]
        _scatter(level, uses, rng, must=must, size=size, wander=wander)
        _doors_from_scatter(level, rng)
        levels.append(level)
        # The ways down from this level, each from inside one of its rooms.
        rooms = level.room_cells()
        choices = sorted(room for room in rooms if room != 'hall')
        for number, (upper, lower, stamp, title) in enumerate(pairs):
            if upper != index:
                continue
            taken = {(row['c'], row['r']) for row in links}
            for _try in range(40):
                room = rng.choice(choices)
                c0, r0, c1, r1 = _bbox(rooms[room])
                if c1 - c0 < 2 or r1 - r0 < 2:
                    continue
                cell = (rng.randint(c0 + 1, c1 - 1), rng.randint(r0 + 1, r1 - 1))
                if cell not in taken and all(abs(cell[0] - c) + abs(cell[1] - r) > 3 for c, r in taken):
                    links.append({'id': f'l{len(links) + 1}', 'a': upper, 'b': lower, 'c': cell[0], 'r': cell[1],
                                  'kind': stamp, 'name': title})
                    break
    for level, share in zip(levels, wet):
        for room, cells in sorted(level.room_cells().items()):
            if room != 'hall' and rng.random() < share:
                for cell in cells:
                    level.water[cell] = share >= .8
    return levels, links


def _doors_from_scatter(level: Level, rng: random.Random) -> None:
    """A room's door on its passage is laid as the passage is cut; locked
    rooms lock it and a few loop doors are secret."""
    out = []
    for edge, state in level.doors:
        c1, r1, c2, r2 = edge
        sides = [(c1 - 1, r1), (c1, r1)] if c1 == c2 else [(c1, r1 - 1), (c1, r1)]
        uses = [level.uses.get(level.cells.get(cell, ''), '') for cell in sides]
        if any(USES.get(use, ('', '', False))[2] for use in uses):
            state = 'locked'
        elif rng.random() < .08:
            state = 'secret'
        out.append((edge, state))
    level.doors = out


def _catacombs(rng):
    names = [('Upper crypts', ['crypt', 'shrine', 'embalming', 'crypt', 'ossuary']),
             ('Ossuary', ['ossuary', 'crypt', 'collapsed', 'tomb', 'crypt']),
             ('Deep tombs', ['tomb', 'shrine', 'crypt', 'vault'])]
    pairs = [(0, 1, 'stairs', 'Worn stair'), (0, 1, 'stairs', 'Collapsed stair'),
             (1, 2, 'stairs', 'Deep stair'), (1, 2, 'trapdoor', 'Bone chute'), (0, 2, 'trapdoor', 'Burial shaft')]
    levels, links = _stacked(names, 28, rng, pairs)
    _surface(levels[0], 'Stair up to the surface')
    return levels, links, 0


def _mine(rng):
    names = [('Adit level', ['adit', 'winch', 'foreman', 'miners', 'storeroom']),
             ('Second level', ['ore_face', 'winch', 'flooded_drift', 'ore_face', 'collapsed']),
             ('Deep workings', ['deep_vein', 'ore_face', 'collapsed', 'strongroom'])]
    pairs = [(0, 1, 'trapdoor', 'Winding shaft'), (0, 1, 'stairs', 'Ladderway'),
             (1, 2, 'trapdoor', 'Sump shaft'), (1, 2, 'stairs', 'Old ladderway'), (0, 2, 'trapdoor', 'Main shaft')]
    levels, links = _stacked(names, 28, rng, pairs, size=(3, 5), wander=True, wet=(0, .3, .2))
    _surface(levels[0], 'Adit mouth to daylight')
    return levels, links, 0


def _temple(rng):
    names = [('Flooded nave', ['nave', 'shrine', 'cloister', 'baptistry', 'reliquary']),
             ('Drowned crypts', ['drowned_crypt', 'crypt', 'cloister', 'tomb']),
             ('Sunken sanctum', ['sunken_sanctum', 'reliquary', 'drowned_crypt'])]
    pairs = [(0, 1, 'stairs', 'Processional stair'), (0, 1, 'trapdoor', 'Sluice well'),
             (1, 2, 'stairs', 'Drowned stair'), (0, 2, 'trapdoor', 'Sacred well')]
    levels, links = _stacked(names, 28, rng, pairs, size=(3, 6), wet=(.35, .65, .9))
    _surface(levels[0], 'Steps up to the open air')
    return levels, links, 0


def _surface(level: Level, name: str) -> None:
    """The way in from above: a stair in the first room, leading nowhere
    inside the site."""
    rooms = level.room_cells()
    first = rooms.get('r1') or next(iter(rooms.values()))
    c0, r0, c1, r1 = _bbox(first)
    level.pieces.append({'kind': 'stairs', 'name': name, 'x': c0 + 1, 'y': r0 + 1, 'cells': 1.8})


def _prison(rng):
    cols = 24
    footprint = {(c, r) for c in range(3, cols - 3) for r in range(5, cols - 5)}
    gate = _partitioned('Gatehouse', cols, footprint, ['guardroom', 'warden', 'mess', 'armoury', 'entrance'], rng)
    _doors(gate, rng, loops=.35, secret=.3)
    _outer_door(gate, footprint)
    block = Level('Cell block', cols, cols)
    mid = cols // 2
    block.uses['r1'] = 'guardpost'
    for c in range(2, 7):
        for r in range(mid - 2, mid + 3):
            block.cells[(c, r)] = 'r1'
    for c in range(7, cols - 2):
        block.cells[(c, mid)] = 'hall'
    block.doors.append((_edge((6, mid), (7, mid)), 'locked'))
    counter = 1
    for x in range(7, cols - 4, 3):
        for top in (True, False):
            counter += 1
            room = f'r{counter}'
            block.uses[room] = 'cell' if counter != 4 else 'interrogation'
            rows = range(mid - 3, mid) if top else range(mid + 1, mid + 4)
            for c in range(x, x + 3):
                for r in rows:
                    block.cells[(c, r)] = room
            door_cell = (x + 1, mid - 1 if top else mid + 1)
            block.doors.append((_edge(door_cell, (x + 1, mid)), 'locked'))
    links = [{'id': 'l1', 'a': 0, 'b': 1, 'c': 4, 'r': mid, 'kind': 'stairs', 'name': 'Guard stair'},
             {'id': 'l2', 'a': 0, 'b': 1, 'c': cols - 4, 'r': mid, 'kind': 'stairs', 'name': 'Back stair'}]
    # The oubliette: a hatch in the last cell's floor, dropping to the pits.
    last = max((room for room in block.uses if room != 'r1'), key=lambda room: int(room[1:]))
    c0, r0, c1, r1 = _bbox(block.room_cells()[last])
    links.append({'id': 'l3', 'a': 1, 'b': 2, 'c': c0 + 1, 'r': r0 + 1, 'kind': 'trapdoor', 'name': 'Oubliette hatch'})
    pits = Level('Oubliette pits', cols, cols)
    _scatter(pits, ['oubliette', 'collapsed', 'vault'], rng, must=[(c0 + 1, r0 + 1)], size=(3, 5))
    _doors_from_scatter(pits, rng)
    # A forgotten tunnel stair from the pits back to the gatehouse.
    rooms = pits.room_cells()
    for room in sorted(rooms):
        if room == 'hall' or (c0 + 1, r0 + 1) in rooms[room]:
            continue
        b0, b1, b2, b3 = _bbox(rooms[room])
        cell = ((b0 + b2) // 2, (b1 + b3) // 2)
        if cell in footprint:
            links.append({'id': 'l4', 'a': 0, 'b': 2, 'c': cell[0], 'r': cell[1], 'kind': 'trapdoor',
                          'name': 'Forgotten tunnel'})
            break
    return [gate, block, pits], links, 0


BUILDERS = {'keep': _keep, 'tower': _tower, 'catacombs': _catacombs, 'mine': _mine, 'prison': _prison,
            'temple': _temple}


# ---------------------------------------------------------------------------
# Furnishing
# ---------------------------------------------------------------------------

def _furnish(level: Level, rng: random.Random) -> None:
    """Stamps in each room by what it is for, standing wholly on its floor."""
    for room, cells in sorted(level.room_cells().items()):
        if room == 'hall':
            continue
        use = level.uses.get(room, '')
        recipe = USES.get(use, ('', 'empty', False))[1]
        own = set(cells)
        c0, r0, c1, r1 = _bbox(cells)
        w, h = c1 - c0 + 1, r1 - r0 + 1
        cx, cy = c0 + w / 2, r0 + h / 2
        out: List[Tuple[str, str, float, float, float, float]] = []

        def put(kind, x, y, size, angle=0.0, name=''):
            out.append((kind, name, x, y, size, angle))
        if recipe == 'cabin':
            put('bed', c0 + 1, r0 + 1.1, 1.8)
            put('table_long', cx + .5, cy, min(2.5, w - 2))
            put('chair', cx + .5, cy + 1, .7, 180)
            put('chest', c1 + .4, r1 + .4, .9)
        elif recipe == 'study':
            put('table_long', cx, cy, min(2.5, w - 1.5), name='Chart table' if use in ('chartroom', 'bridge') else '')
            put('chair', cx, cy + 1, .7, 180)
            put('bookshelf', cx, r0 + .5, min(2, w - 1))
        elif recipe in ('deck',):
            for _ in range(max(1, len(cells) // 30)):
                put(rng.choice(('barrel', 'crate')), rng.uniform(c0 + .6, c1 + .4), rng.uniform(r0 + .6, r1 + .4), .9)
        elif recipe == 'store':
            for c in range(c0, c1 + 1):
                for r in (r0, r1):
                    if rng.random() < .55:
                        put(rng.choice(('crate', 'barrel')), c + .5, r + .5, .9)
        elif recipe == 'powder':
            for c in range(c0, c1 + 1):
                put('barrel', c + .5, r0 + .5, .9, name='Powder keg')
        elif recipe == 'guns':
            for c in range(c0 + 1, c1, 2):
                for top in (True, False):
                    column = sorted(r for (x, r) in cells if x == c)
                    if not column:
                        continue
                    r = column[0] if top else column[-1]
                    put('rectangle', c + .5, r + .5, .9, 0, 'Cannon')
        elif recipe == 'kitchen':
            put('fireplace', cx, r0 + .8, 1.8)
            put('table_long', cx, cy + .5, min(2.5, w - 2))
            put('barrel', c0 + .5, r1 + .5, .9)
            put('crate', c1 + .5, r1 + .5, .9)
        elif recipe == 'berth':
            for c in range(c0, c1, 2):
                put('bed', c + 1, r0 + 1, 1.8)
                if h >= 4:
                    put('bed', c + 1, r1, 1.8, 180)
        elif recipe == 'mess':
            put('table_long', cx, cy, min(3, w - 2))
            for dx in (-1, 0, 1):
                put('stool', cx + dx, cy - .9, .55)
                put('stool', cx + dx, cy + .9, .55)
        elif recipe == 'rowing':
            for c in range(c0 + 1, c1, 2):
                column = sorted(r for (x, r) in cells if x == c)
                if len(column) >= 3:
                    put('stool', c + .5, column[0] + .5, .6, name='Rowing bench')
                    put('stool', c + .5, column[-1] + .5, .6, name='Rowing bench')
        elif recipe == 'engine':
            put('fireplace', cx - 1, cy, 1.8, 90, 'Boiler')
            put('fireplace', cx + 1.2, cy, 1.8, 90, 'Boiler')
            put('barrel', c0 + .5, r0 + .5, .9, name='Fuel cask')
        elif recipe == 'workshop':
            put('table_long', cx, cy, min(2.5, w - 1.5), name='Workbench')
            put('crate', c0 + .5, r1 + .5, .9)
        elif recipe == 'guard':
            put('table_round', cx, cy, 1.5)
            for dx, dy in ((-1.1, 0), (1.1, 0), (0, 1.1)):
                put('stool', cx + dx, cy + dy, .55)
            put('chest', c0 + .5, r0 + .5, .9)
        elif recipe == 'hall':
            put('table_long', cx, cy + .5, min(3, w - 2))
            put('throne', cx, r0 + .9, 1.3)
            put('fireplace', c0 + .9, cy, 1.8, 90)
            put('brazier', cx - 1.8, r0 + .6, .8)
            put('brazier', cx + 1.8, r0 + .6, .8)
        elif recipe == 'well':
            put('well', cx, cy, 1.4)
        elif recipe == 'cell':
            put('rubble', c0 + .6, r1 + .4, .8, name='Straw')
        elif recipe == 'solar':
            put('rug', cx, cy, min(2.5, w - 1.5))
            put('fireplace', cx, r0 + .8, 1.8)
            put('chair', cx - 1, cy + 1, .7)
            put('chair', cx + 1, cy + 1, .7)
        elif recipe == 'bed':
            put('bed', cx, r0 + 1.1, 1.8)
            put('rug', cx, cy + .8, min(2, w - 1.5))
            put('chest', c1 + .4, r1 + .4, .9)
        elif recipe == 'shrine':
            put('altar', cx, r0 + 1, 1.8)
            put('brazier', cx - 1.6, r0 + .6, .8)
            put('brazier', cx + 1.6, r0 + .6, .8)
            if w >= 5:
                for r in range(r0 + 2, r1, 2):
                    put('pillar', c0 + 1, r + .5, .9)
                    put('pillar', c1, r + .5, .9)
        elif recipe == 'library':
            for c in range(c0, c1, 2):
                put('bookshelf', c + 1, r0 + .5, 1.8)
                if h >= 4:
                    put('bookshelf', c + 1, r1 + .5, 1.8, 180)
            put('table_round', cx, cy, 1.4)
        elif recipe == 'lab':
            put('table_long', cx, cy, min(2.5, w - 1.5), name='Workbench')
            put('brazier', c0 + .6, r0 + .6, .8)
            put('bookshelf', cx, r0 + .5, min(2, w - 1))
        elif recipe == 'sanctum':
            put('altar', cx, cy, 1.8)
            put('statue', cx, r0 + .8, 1.1)
            put('brazier', cx - 1.5, cy + 1.2, .8)
            put('brazier', cx + 1.5, cy + 1.2, .8)
        elif recipe == 'observatory':
            put('table_round', cx, cy, 1.4, name='Telescope stand')
            put('bookshelf', cx, r1 + .5, min(2, w - 1), 180)
        elif recipe == 'vault':
            for c in range(c0, c1 + 1, 2):
                put('chest', c + .5, r0 + .5, .9)
        elif recipe == 'armoury':
            for c in range(c0, c1 + 1, 2):
                put('crate', c + .5, r0 + .5, .9, name='Weapon rack')
            put('chest', cx, r1 + .4, .9)
        elif recipe == 'crypt':
            for r in range(r0 + 1, r1, 3):
                for c in range(c0 + 1, c1, 2):
                    put('sarcophagus', c + .5, r + .5, 1.6, 90)
        elif recipe == 'ossuary':
            put('pillar', cx, cy, .9)
            put('rubble', c0 + .7, r1 + .3, 1.2, name='Heaped bones')
            put('web', c1 + .2, r0 + .7, 1.3)
        elif recipe == 'ruin':
            put('rubble', cx, cy, 1.3)
            put('rubble', c0 + .7, r0 + .7, 1)
        elif recipe == 'mine':
            put('rubble', c1, r0 + .7, 1.2, name='Spoil heap')
            put('crate', c0 + .6, r1 + .4, .9, name='Ore cart')
        elif recipe == 'pit':
            put('rubble', cx, cy, 1.4, name='Bones and filth')
        for kind, name, x, y, size, angle in out:
            if size < .3:
                continue
            reach = size / 2 * .8
            corners = [(x - reach, y - reach), (x + reach, y - reach), (x - reach, y + reach), (x + reach, y + reach), (x, y)]
            if all((int(math.floor(px)), int(math.floor(py))) in own for px, py in corners):
                level.pieces.append({'kind': kind, 'name': name, 'x': x, 'y': y, 'cells': size, 'angle': angle})


# ---------------------------------------------------------------------------
# The place
# ---------------------------------------------------------------------------

def _clean_id(value: Any, label: str) -> str:
    import re
    if value in (None, ''):
        return ''
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_:.-]{1,160}', value):
        raise ValueError(f'Choose a valid {label}')
    return value


def read_place(world_id: str = '', feature_id: str = '', article_id: str = '') -> Dict[str, Any]:
    """What the generator draws on at a place: its name and kind, its realm,
    people, faith and tongue, and the bestiary's creatures ranging there.
    Without a world, the place is nowhere in particular."""
    place: Dict[str, Any] = {'world_id': '', 'world_created_at': None, 'revision': '', 'world_name': '',
                             'name': '', 'category': '', 'port': False, 'river': False, 'wet': False,
                             'realm': '', 'realm_id': '', 'culture': '', 'faith': '', 'tongue': '', 'tongue_label': '',
                             'creatures': [], 'encounters': [], 'lat': None, 'lon': None, 'site_map': ''}
    if not world_id:
        return place
    from . import scene_links
    folder, manifest = scene_links.world(world_id)
    place.update(world_id=manifest['id'], world_created_at=manifest['created_at'],
                 revision=manifest['active_revision'], world_name=str(manifest.get('name') or '')[:120])
    feature = None
    if article_id:
        from .gazetteer import build_gazetteer_entry
        entry = build_gazetteer_entry(str(folder), article_id)
        location = entry.get('location') or {}
        feature = {'id': article_id.split(':', 1)[-1], 'name': str(entry.get('name') or ''),
                   'category': str(entry.get('kind') or ''), 'lat': location.get('lat'), 'lon': location.get('lon')}
        place['site_map'] = str(entry.get('site_map') or '')
    elif feature_id:
        from .lore_map import build_lore_overlay
        feature = next((row for row in build_lore_overlay(str(folder))['features'] if row['id'] == feature_id), None)
        if feature is None:
            raise ValueError('That place is no longer in the world; choose it again')
    if not feature:
        return place
    place.update(name=str(feature.get('name') or '')[:80], category=str(feature.get('category') or ''),
                 lat=feature.get('lat'), lon=feature.get('lon'))
    from .gazetteer import _World
    from .quick_npc import _settlement_id
    world = _World(str(folder))
    try:
        city = _settlement_id(world, feature if feature.get('lat') is not None else None, str(folder))
    except (OSError, ValueError, KeyError, TypeError):
        city = None
    record = (world.etymology.get('cities') or {}).get(city or '', {})
    place['tongue'] = str(record.get('lang') or '')
    # A harbour or a river is the place's own: a realm's label near a port is not a port.
    settlement = world.settlements_by_id.get(str(feature.get('id'))) or {}
    data = settlement.get('data') or {}
    place['port'] = bool(data.get('port')) or feature.get('category') == 'ports'
    place['river'] = bool(data.get('drainage_km2')) and not place['port']
    held = world.lore.get('realm_settlements') or {}
    realm = next((row for row in world.lore.get('realms') or []
                  if any(str(item.get('id')) == city for item in held.get(row.get('id'), []) or []
                         if isinstance(item, dict))), None)
    culture = next((row for row in world.lore.get('cultures') or []
                    if realm and row.get('id') == realm.get('culture_id')), None)
    place['realm'] = str((realm or {}).get('name') or '')
    place['realm_id'] = str((realm or {}).get('id') or '')
    place['culture'] = str((culture or {}).get('demonym') or (culture or {}).get('name') or '')
    try:
        from .settlement_faith import settlement_faiths
        from .quick_npc import _faith
        place['faith'] = str(settlement_faiths(world.lore).get(city) or _faith(world.lore, realm, random.Random(0)) or '')
    except (OSError, ValueError, KeyError, TypeError):
        pass
    if place['tongue']:
        try:
            from .names import family_label, installed_tongues
            from .tongues import specs_from_world_dir
            with installed_tongues(specs_from_world_dir(str(folder))):
                place['tongue_label'] = str(family_label(place['tongue']))
        except (OSError, ValueError, KeyError, TypeError):
            pass
    if place['lat'] is not None and place['lon'] is not None:
        place['creatures'] = _creatures(str(folder), float(place['lat']), float(place['lon']))
        try:
            from .roll_tables import table_at
            table = table_at(str(folder), 'encounters', place['lat'], place['lon'])
            if table:
                place['encounters'] = [row['text'][:160] for row in table['entries']][:12]
        except (OSError, ValueError, KeyError, TypeError):
            pass
        try:
            import numpy as np
            with np.load(folder / 'world_data.npz', allow_pickle=False) as fields:
                land = fields['land']
                h, w = land.shape
                r = min(h - 1, max(0, int((90 - float(place['lat'])) / 180 * h)))
                c = int(((float(place['lon']) + 180) % 360) / 360 * w) % w
                near = land[max(0, r - 1):r + 2, [(c - 1) % w, c, (c + 1) % w]]
                place['wet'] = bool((~near.astype(bool)).any()) or bool(
                    'lake' in fields.files and fields['lake'][r, c]) or bool(
                    'is_river' in fields.files and fields['is_river'][r, c])
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            pass
    return place


def _creatures(folder: str, lat: float, lon: float) -> List[Dict[str, Any]]:
    """The bestiary's creatures whose range holds the place, most dangerous first."""
    try:
        from .bestiary import IN_RANGE, World, read, suitability
        creatures = read(folder)['creatures']
        if not creatures:
            return []
        world = World(folder)
        h, w = world.shape
        r = min(h - 1, max(0, int((90 - lat) / 180 * h)))
        c = int(((lon + 180) % 360) / 360 * w) % w
        found = []
        for creature in creatures:
            if float(suitability(world, creature)[r, c]) >= IN_RANGE:
                found.append({'name': creature['name'], 'danger': creature['danger'], 'lair': creature['lair']})
        found.sort(key=lambda row: (-row['danger'], row['name']))
        return found[:8]
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return []


def suggest(place: Mapping[str, Any]) -> str:
    """The kind a place suggests: a ship in a port, a barge on a river, a
    temple's catacombs, a ruin's keep, a place of power's tower."""
    site = place.get('site_map')
    category = str(place.get('category') or '')
    if place.get('port'):
        return 'galleon' if category == 'capitals' else 'caravel'
    if site == 'temple':
        return 'temple' if place.get('wet') else 'catacombs'
    if site == 'power':
        return 'tower'
    if site == 'cave' or category in ('caves', 'mines', 'ranges', 'volcanoes'):
        return 'mine'
    if site == 'ruin' or category in ('ruins', 'built'):
        return 'keep'
    if place.get('river'):
        return 'barge'
    if category in ('capitals', 'settlements', 'cities'):
        return 'keep'
    return 'keep'


# ---------------------------------------------------------------------------
# Names, the key and the wandering table
# ---------------------------------------------------------------------------

class _Namer:
    """Names in the tongue spoken at the place, the same for the same seed."""

    def __init__(self, world_id: str, tongue: str, seed: int):
        self.world_id = world_id
        self.tongue = tongue
        self.seed = seed
        self.used: Set[str] = set()
        self.count = 0

    def _speaker(self):
        from .names import Language, default_family_order, installed_tongues
        if self.world_id:
            from . import scene_links
            from .tongues import specs_from_world_dir
            folder, _manifest = scene_links.world(self.world_id)
            context = installed_tongues(specs_from_world_dir(str(folder)))
        else:
            import contextlib
            context = contextlib.nullcontext()
        return context, Language, default_family_order

    def people(self, count: int) -> List[str]:
        import numpy as np
        out: List[str] = []
        try:
            context, Language, default_family_order = self._speaker()
            with context:
                tongue = self.tongue or list(default_family_order())[self.seed % len(list(default_family_order()))]
                speaker = Language(tongue, self.seed % (2 ** 31))
                for index in range(count * 20):
                    if len(out) >= count:
                        break
                    record = speaker.compose(np.random.default_rng(self.seed + 7919 * (self.count + index)), 'person')
                    name = str(record.get('name') or '').strip()
                    if name and name.casefold() not in self.used and len(name) <= 24:
                        self.used.add(name.casefold())
                        out.append(name)
                self.count += count * 20
        except (OSError, ValueError, KeyError, TypeError, LookupError):
            pass
        fallback = ['Aldren', 'Mirel', 'Tobin', 'Sefa', 'Corwen', 'Ysolde', 'Harrik', 'Belen']
        while len(out) < count:
            out.append(fallback[(self.seed + len(out)) % len(fallback)])
        return out

    def ship(self) -> str:
        if self.world_id:
            try:
                from . import scene_links
                from .name_forge import forge
                folder, _manifest = scene_links.world(self.world_id)
                rows = forge(str(folder), tongue=self.tongue, kind='ship', count=1, salt=f'site-{self.seed}')['names']
                if rows:
                    return str(rows[0]['name'])
            except (OSError, ValueError, KeyError, TypeError, LookupError):
                pass
        return self.people(1)[0]


#: A line for each room by what it is for, read with the place's words.
DESCRIPTIONS = {
    'cabin': '{size}. A narrow bunk, a sea chest and a table pinned with charts of {waters}.',
    'study': '{size}. Ledgers and maps under a lamp; notes in {script} cover the table.',
    'deck': '{size}. Open to the sky; coils of rope, lashed casks and the creak of timbers.',
    'store': ['{size}. Crates and casks stacked to the beams, marked in {script}.',
              '{size}. Sacks of grain, coils of rope and a broken lantern.',
              '{size}. Shelves of jars and bundles; something has been gnawing the sacks.'],
    'powder': '{size}. Kegs of powder in their racks; no flame may come below this deck.',
    'guns': '{size}. Cannon run out at their ports, shot racked beside each, the deck sanded.',
    'kitchen': '{size}. A brick hearth, blackened pots and a smell of {culture_or} cooking.',
    'berth': '{size}. Hammocks and bunks in rows; sea bags and a few carved keepsakes.',
    'mess': '{size}. A long table worn smooth, benches either side, a cask of small beer.',
    'rowing': '{size}. Benches down both sides for the oarsmen, shields hung at the rail.',
    'engine': '{size}. Boilers roar behind iron doors; pipes sweat and gauges tremble.',
    'workshop': '{size}. Spars, cordage and tools for mending sail and rigging.',
    'guard': '{size}. A table, stools and a rack of spears; the guards play dice here.',
    'hall': '{size}. A long hall under smoke-dark beams, {banners} on the walls.',
    'well': '{size}. A stone well-head, its rope worn; the water tastes of iron.',
    'cell': ['{size}. Iron rings in the wall, damp straw and a slop bucket.',
             '{size}. Scratched tallies cover one wall; a cracked bowl by the door.',
             '{size}. A plank bed chained to the wall and a grate high up letting in a draught.',
             '{size}. Empty but for a blanket and a name carved in {script}.'],
    'solar': '{size}. Tapestries of {culture_or} hunts, a hearth and cushioned chairs.',
    'bed': '{size}. A curtained bed, a chest at its foot and a rug from the south.',
    'shrine': '{size}. An altar to {faith_or}, braziers either side and offerings left on the step.',
    'library': '{size}. Shelves of books and scrolls, many in {script}.',
    'lab': '{size}. Alembics, crucibles and burn marks on the workbench.',
    'sanctum': '{size}. A circle cut in the floor, a statue looking down on an altar.',
    'observatory': '{size}. A brass telescope on its stand under an opening in the roof.',
    'vault': '{size}. Iron-bound chests behind a heavy door.',
    'armoury': '{size}. Racks of spears, shields and crossbows, oiled and ready.',
    'crypt': ['{size}. Stone coffins in rows, their lids carved with {culture_or} faces.',
              '{size}. Burial niches up to the vault, each sealed with a carved slab.',
              '{size}. Coffins on stone shelves; one lid lies broken on the floor.'],
    'ossuary': '{size}. Skulls and long bones stacked into the walls in patterns.',
    'ruin': '{size}. The ceiling has come down; rubble and dust over everything.',
    'mine': '{size}. Pick marks on every face, a cart on its rails and a spoil heap.',
    'pit': '{size}. A pit with sheer walls; bones and filth at the bottom.',
    'empty': '{size}. Bare walls and a dusty floor.',
}
TRAPS = ['A pressure plate near the door looses darts from the walls.',
         'Rotten boards over an old shaft give way into the dark below.',
         'A tripwire across the doorway rings a bell somewhere close.',
         'The floor tilts and drops the careless into a pit ten feet deep.',
         'A false lock: picking it breaks a vial of choking gas.',
         'A loose stone in the ceiling falls when the door is forced.']
SHIP_TRAPS = ['A loose deck plank drops a cask of ballast onto the ladder.',
              'The cargo net above is cut to fall on anyone below.',
              'A fouled line snaps taut across the deck when the hatch opens.']
TREASURE = ['a purse of {realm_or} coins', 'a silver holy symbol of {faith_or}', 'a map of the lower levels',
            'a jewelled dagger', 'a sealed letter naming a traitor', 'three potions in a padded case',
            'a ledger of debts owed to {person}']


def _say(template: str, words: Mapping[str, str]) -> str:
    out = template
    for key, value in words.items():
        out = out.replace('{' + key + '}', value)
    return out


def _key_entries(levels: List[Level], kind: str, place: Mapping[str, Any], namer: _Namer,
                 rng: random.Random) -> List[Dict[str, Dict[str, str]]]:
    """Each level's room key, room by room: title, description and the game
    master's line (who is here, what is hidden, what is trapped)."""
    creatures = list(place.get('creatures') or [])
    people = namer.people(12)
    vessel = kind in VESSELS
    realm, tongue = place.get('realm'), place.get('tongue_label')
    words = {'waters': f'{realm} waters' if realm else 'distant waters',
             'banners': f'the banners of {realm}' if realm else 'the banners of a fallen house',
             'script': f'{tongue} script' if tongue else 'a faded old script',
             'realm_or': realm or 'old', 'culture_or': place.get('culture') or 'local',
             'faith_or': place.get('faith') or 'a forgotten god'}
    out = []
    person = 0
    for level in levels:
        entries: Dict[str, Dict[str, str]] = {}
        for room, cells in sorted(level.room_cells().items(), key=lambda row: (len(row[0]), row[0])):
            if room == 'hall':
                continue
            use = level.uses.get(room, '')
            title, recipe, _locked = USES.get(use, ('Chamber', 'empty', False))
            c0, r0, c1, r1 = _bbox(cells)
            size = f'About {_ft(c1 - c0 + 1)} by {_ft(r1 - r0 + 1)} ft'
            template = DESCRIPTIONS.get(recipe, DESCRIPTIONS['empty'])
            if isinstance(template, list):
                template = template[rng.randrange(len(template))]
            text = _say(template, {**words, 'size': size})
            if any(level.water.get(cell) is not None for cell in cells):
                deep = any(level.water.get(cell) for cell in cells)
                text += ' Deep water fills it.' if deep else ' Water stands knee-deep.'
            lines = []
            roll = rng.random()
            if use in ('captain', 'bargee', 'warden', 'foreman', 'solar', 'sanctum', 'bridge'):
                name = people[person % len(people)]
                person += 1
                role = {'captain': 'the captain', 'bargee': 'the bargee', 'warden': 'the warden',
                        'foreman': 'the foreman', 'solar': f"the lord of {place.get('name') or 'the keep'}",
                        'sanctum': 'the wizard', 'bridge': 'the helmsman'}[use]
                lines.append(f'{name}, {role}, is here {rng.choice(["and wary of strangers", "with two guards", "poring over a letter", "and will bargain"])}.')
            elif roll < .35 and creatures:
                creature = creatures[rng.randrange(len(creatures))]
                lines.append(f"{rng.choice(['A', 'Two', 'A nest of'])} {creature['name']} {rng.choice(['lairs here', 'has crept in', 'waits in the dark'])}.")
            elif roll < .5:
                name = people[person % len(people)]
                person += 1
                who = f"{place['culture']} " if place.get('culture') else ''
                lines.append(f"{name}, a {who}{rng.choice(['smuggler', 'deserter', 'thief', 'pilgrim', 'scout'])}, hides here.")
            if USES.get(use, ('', '', False))[2] or rng.random() < .22:
                lines.append('Trap: ' + rng.choice(SHIP_TRAPS if vessel else TRAPS))
            if recipe in ('vault', 'cabin', 'store', 'crypt') or rng.random() < .2:
                found = _say(rng.choice(TREASURE), {**words, 'person': people[(person + 3) % len(people)]})
                lines.append(f'Hidden: {found}.')
            entries[room] = {'title': title, 'text': text[:600], 'gm': ' '.join(lines)[:600]}
        out.append(entries)
    return out


#: What wanders each kind of site, besides the bestiary's creatures.
DENIZENS = {
    'vessel': ['{n} deckhands, led by {person}, looking for a thief', 'the ship\'s cat, chasing rats',
               '{person}, the bosun, with a lantern and a grudge', 'a stowaway who begs not to be found',
               'a squall: the deck heaves and loose cargo slides', 'rats in the bread stores, bold and hungry',
               'a sailor sleeping off his grog in a coil of rope', '{person}, the cook, hunting for a missing knife',
               'a gull that has got below and will not leave'],
    'airship': ['{person}, an engineer, cursing a leaking valve', 'a gust: the deck tilts and lines whip loose',
                '{n} riggers on the catwalk, led by {person}', 'a stowaway hiding among the gas cells',
                'a flock of birds caught in the rigging', 'a sudden drop as the burner gutters',
                '{person}, the navigator, taking a star sighting', 'a passenger who has lost a valuable ring',
                'ice forming on the rails at this height'],
    'keep': ['a patrol of {n} {realm} men-at-arms under {person}', '{person}, the steward, with a ring of keys',
             'servants carrying a covered tray', 'a hunting dog off its leash', 'a messenger in {realm} colours',
             'the chaplain of {faith}, at prayer',
             'a cat with a dead rat, proud of it', '{person}, a visiting knight, looking for a quarrel',
             'a maid who has seen something she should not have'],
    'tower': ['an animated broom, sweeping furiously', '{person}, an apprentice, lost and frightened',
              'a familiar watching from a beam', 'a summoning gone wrong, still loose',
              'floating books that do not like noise', 'a mirror that shows the wrong room',
              'a puff of coloured smoke that changes voices', '{person}, a rival mage, invisible and listening',
              'a homunculus carrying a stolen key'],
    'catacombs': ['{n} grave robbers led by {person}', 'a mourner of {faith} with a candle',
                  'the restless dead, rising from their niches', 'giant rats among the bones',
                  'a tomb guardian on its endless round', 'a cold draught that snuffs every flame',
                  'a swarm of bats from a crack in the vault', 'whispers that name one of the party',
                  '{person}, a scholar copying epitaphs'],
    'mine': ['{n} miners under {person}, picks in hand', 'a rockfall: roll to dodge falling stone',
             'bad air: torches gutter low', 'a lost pit pony', 'claim jumpers led by {person}',
             'something knocking deep in the rock',
             'a pocket of firedamp: no open flame', 'water rising in the sump',
             '{person}, a prospector with a map of a lost vein'],
    'prison': ['{n} guards under {person}, on their rounds', 'an escaped prisoner, desperate',
               '{person}, the turnkey, half drunk', 'rats, bold from hunger', 'a chaplain of {faith} visiting the condemned',
               'a riot breaking out two cells down',
               'a bribed guard looking the other way', 'a prisoner\'s tunnel, half dug',
               '{person}, an informer with something to sell'],
    'temple': ['eels in the dark water', '{n} pilgrims of {faith} led by {person}',
               'drowned priests, still at their offices', 'a rising tide through the sluices',
               'a giant crab in the reliquary\'s shadow', 'temple robbers led by {person}',
               'a bell tolling under the water', 'a slick of lamp oil spreading on the surface',
               '{person}, a diver hunting for a relic'],
}


def wandering(kind: str, place: Mapping[str, Any], namer: _Namer, rng: random.Random) -> List[Dict[str, Any]]:
    """Eight rows for a d8: the bestiary's creatures ranging at the place
    and the world's encounter table there, then the site's own denizens."""
    family = 'airship' if kind == 'airship' else 'vessel' if kind in VESSELS else kind
    people = namer.people(6)
    words = {'realm': place.get('realm') or 'the lord\'s', 'faith': place.get('faith') or 'the old gods'}
    rows: List[str] = []
    for creature in (place.get('creatures') or [])[:3]:
        many = rng.choice(['A lone', 'Two', 'A pack of', '1d4'])
        rows.append(f"{many} {creature['name']}" + (' (dangerous)' if creature.get('danger', 0) >= 4 else ''))
    encounters = list(place.get('encounters') or [])
    rng.shuffle(encounters)
    for text in encounters[:2]:
        rows.append(text)
    denizens = list(DENIZENS[family])
    rng.shuffle(denizens)
    for index, template in enumerate(denizens):
        if len(rows) >= 8:
            break
        rows.append(_say(template, {**words, 'n': str(rng.randint(2, 5)), 'person': people[index % len(people)]}))
    while len(rows) < 8:
        rows.append('Nothing: only distant sounds')
    return [{'roll': index + 1, 'text': text[0].upper() + text[1:200]} for index, text in enumerate(rows[:8])]


# ---------------------------------------------------------------------------
# The plan
# ---------------------------------------------------------------------------

def _seed(*parts: Any) -> int:
    return int(hashlib.sha256('\x1f'.join(str(part) for part in parts).encode()).hexdigest()[:12], 16)


def _options(body: Mapping[str, Any]) -> Dict[str, Any]:
    kind = body.get('kind', 'auto')
    if kind != 'auto' and kind not in KINDS:
        raise ValueError('Choose a galleon, caravel, longship, river barge, airship, keep, tower, catacombs, mine, prison or sunken temple')
    variant = body.get('variant', 1)
    if type(variant) is not int or not 1 <= variant <= 999999:
        raise ValueError('The variant is a whole number from 1 to 999999')
    name = body.get('name') or ''
    if not isinstance(name, str) or len(name) > 60 or any(ord(c) < 32 for c in name):
        raise ValueError('Give the site a printable name of at most 60 characters')
    world_id = _clean_id(body.get('world_id'), 'world')
    feature_id = _clean_id(body.get('feature_id'), 'place')
    article_id = _clean_id(body.get('article_id'), 'place')
    if (feature_id or article_id) and not world_id:
        raise ValueError('Choose a world before choosing a place in it')
    return {'kind': kind, 'variant': variant, 'name': name.strip(), 'world_id': world_id,
            'feature_id': feature_id, 'article_id': article_id}


def plan(body: Mapping[str, Any]) -> Dict[str, Any]:
    """The whole site, levels top first, as a reviewable proposal."""
    options = _options(body)
    place = read_place(options['world_id'], options['feature_id'], options['article_id'])
    kind = options['kind'] if options['kind'] != 'auto' else suggest(place)
    seed = _seed('site', MODEL, place['world_id'], place['world_created_at'], options['feature_id'] or options['article_id'],
                 kind, options['variant'])
    if 'seed' in body:
        seed = body['seed']
        if type(seed) is not int or not 0 <= seed < 2**48:
            raise ValueError('Choose a whole-number site seed.')
    rng = random.Random(seed)
    if kind in VESSELS:
        levels, links, entry = _vessel(kind, rng)
    else:
        levels, links, entry = BUILDERS[kind](rng)
    for level in levels:
        _furnish(level, rng)
    namer = _Namer(place['world_id'], place['tongue'], seed)
    keys = _key_entries(levels, kind, place, namer, rng)
    table = wandering(kind, place, namer, rng)
    name = options['name']
    if not name:
        if kind in VESSELS:
            name = f"The {namer.ship()}"
        elif place.get('name'):
            word = 'Keep' if kind == 'keep' else LABELS[kind]
            name = f"{word} of {place['name']}" if kind in ('keep', 'tower', 'prison') else f"{place['name']} {word.lower()}"
        else:
            name = f"The {namer.people(1)[0]} {('keep' if kind == 'keep' else LABELS[kind]).lower()}"
    name = name[:60]
    mode = None
    if kind in VESSELS:
        from .travel_settings import MODES
        travel = MODES[VESSEL_MODES[kind]]
        mode = {'key': VESSEL_MODES[kind], 'label': travel['label'], 'speed_km_day': travel['speed_km_day']}
    return {'kind': kind, 'label': LABELS[kind], 'name': name, 'seed': seed, 'options': options, 'place': place,
            'levels': levels, 'links': links, 'entry': entry, 'keys': keys, 'wandering': table, 'mode': mode}


def _record(site: Mapping[str, Any]) -> Dict[str, Any]:
    place = site['place']
    levels = site['levels']
    mode = site['mode']
    note = (f"Sails with Travel's {mode['label']}: about {round(mode['speed_km_day'])} km a day."
            if mode else '')
    return {'format': FORMAT, 'version': MODEL, 'kind': site['kind'], 'name': site['name'], 'seed': site['seed'],
            'variant': site['options']['variant'],
            'place': {key: place[key] for key in ('world_id', 'world_name', 'name', 'realm', 'culture', 'faith',
                                                  'tongue_label')},
            'levels': [{'index': index, 'name': level.name} for index, level in enumerate(levels)],
            'entry': site['entry'], 'mode': mode, 'note': note,
            'links': [{key: link[key] for key in ('a', 'b', 'kind', 'name')} for link in site['links']],
            'wandering': site['wandering']}


def fingerprint(site: Mapping[str, Any]) -> str:
    summary = {'record': _record(site), 'levels': [level.summary() for level in site['levels']],
               'revision': site['place']['revision'], 'links': site['links'], 'keys': site['keys']}
    return hashlib.sha256(json.dumps(summary, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


# ---------------------------------------------------------------------------
# The room tool's objects (web/render-scenes.js roomObjects, doorOn)
# ---------------------------------------------------------------------------

def _round6(value: float) -> float:
    return round(float(value), 6)


def _floor_rects(cells: Iterable[Cell], max_rows: int) -> List[Tuple[int, int, int, int]]:
    """A room's floor as few rectangles as its rows allow, none taller than
    the sheet is wide and none stretched past four to one."""
    rows: Dict[int, List[int]] = {}
    for c, r in cells:
        rows.setdefault(r, []).append(c)
    runs = []
    for r in sorted(rows):
        cs = sorted(rows[r])
        start = cs[0]
        for i in range(1, len(cs) + 1):
            if i == len(cs) or cs[i] != cs[i - 1] + 1:
                runs.append((start, cs[i - 1], r))
                if i < len(cs):
                    start = cs[i]
    open_: Dict[Tuple[int, int], List[int]] = {}
    rects: List[List[int]] = []
    for c0, c1, r in runs:
        last = open_.get((c0, c1))
        if last and last[3] == r - 1:
            last[3] = r
        else:
            rect = [c0, r, c1, r]
            open_[(c0, c1)] = rect
            rects.append(rect)
    tall = []
    for c0, r0, c1, r1 in rects:
        for start in range(r0, r1 + 1, max_rows):
            tall.append((c0, start, c1, min(r1, start + max_rows - 1)))
    out = []
    for c0, r0, c1, r1 in tall:
        w, h = c1 - c0 + 1, r1 - r0 + 1
        if w > 4 * h:
            n = math.ceil(w / (4 * h))
            for i in range(n):
                out.append((c0 + (i * w) // n, r0, c0 + ((i + 1) * w) // n - 1, r1))
        elif h > 4 * w:
            n = math.ceil(h / (4 * w))
            for i in range(n):
                out.append((c0, r0 + (i * h) // n, c1, r0 + ((i + 1) * h) // n - 1))
        else:
            out.append((c0, r0, c1, r1))
    return out


def wall_edges(level: Level, open_edges: Set[Tuple[int, int, int, int]]) -> List[Tuple[int, int, int, int]]:
    """Every cell side with floor on one side only, or another room on the
    other, but for those a door stands across."""
    edges = []
    for (c, r), room in level.cells.items():
        def walled(other, own):
            owner = level.cells.get(other)
            return (not level.hull if owner is None else own and owner != room)
        sides = [(walled((c, r - 1), False), (c, r, c + 1, r)), (walled((c, r + 1), True), (c, r + 1, c + 1, r + 1)),
                 (walled((c - 1, r), False), (c, r, c, r + 1)), (walled((c + 1, r), True), (c + 1, r, c + 1, r + 1))]
        for wall, edge in sides:
            if wall and edge not in open_edges:
                edges.append(edge)
    return sorted(set(edges))


def wall_runs(edges: Sequence[Tuple[int, int, int, int]]) -> List[Tuple[Tuple[float, float], Tuple[float, float]]]:
    """Edges merged into straight runs."""
    flat: Dict[int, List[Tuple[int, int]]] = {}
    tall: Dict[int, List[Tuple[int, int]]] = {}
    for x1, y1, x2, y2 in edges:
        if y1 == y2:
            flat.setdefault(y1, []).append((min(x1, x2), max(x1, x2)))
        else:
            tall.setdefault(x1, []).append((min(y1, y2), max(y1, y2)))
    out = []
    for lines, horizontal in ((flat, True), (tall, False)):
        for at, spans in sorted(lines.items()):
            spans.sort()
            lo, hi = spans[0]
            for start, end in spans[1:] + [(None, None)]:
                if start is not None and start == hi:
                    hi = end
                    continue
                out.append(((lo, at), (hi, at)) if horizontal else ((at, lo), (at, hi)))
                if start is not None:
                    lo, hi = start, end
    return out


def bulkheads(level: Level, openings):
    """Interior wall runs meet the curved rail, except where a door interrupts a run."""
    for a, b in wall_runs(wall_edges(level, openings)):
        if level.hull:
            flat = a[1] == b[1]
            along, across = (0, 1) if flat else (1, 0)
            line = a[across]
            limits = []
            for start, end in zip(level.hull, level.hull[1:] + level.hull[:1]):
                low, high = sorted((start[across], end[across]))
                if low <= line <= high and low != high:
                    t = (line - start[across]) / (end[across] - start[across])
                    limits.append(start[along] + t * (end[along] - start[along]))
            if limits:
                points = [list(a), list(b)]
                for point, next_cell, edge in ((points[0], a[along] - 1, min(limits)),
                                               (points[1], b[along], max(limits))):
                    neighbours = [(next_cell, line - 1), (next_cell, line)] if flat else [
                        (line - 1, next_cell), (line, next_cell)]
                    if not all(cell in level.cells for cell in neighbours):
                        point[along] = edge
                a, b = points
        yield a, b


def canvas_of(level: Level) -> str:
    return 'wide' if level.rows * 2 == level.cols else 'square'


def sheet_of(level: Level) -> Tuple[float, float]:
    """A level's cell and sheet height, in sheet units (1,000 across)."""
    from .map_scene import CANVASES
    across, down = CANVASES[canvas_of(level)]
    return 1000.0 / level.cols, 1000.0 * down / across


def link_at(link: Mapping[str, Any], level: Level) -> Tuple[float, float]:
    """Where a stair stands on a level's sheet, in per cent across and down."""
    cell, height = sheet_of(level)
    return round((link['c'] + .5) * cell / 10, 4), round((link['r'] + .5) * cell / height * 100, 4)


def level_objects(level: Level, look: Mapping[str, str], links: Sequence[Mapping[str, Any]] = (),
                  level_index: int = 0, names: Sequence[str] = ()) -> List[Dict[str, Any]]:
    """The level's objects on the sheet: the drawn hull, the room tool's
    floors, water, stamps, the stairs to the other levels, doors and walls."""
    from uuid import uuid4
    from .map_objects import SYMBOLS
    cols = level.cols
    cell, height = sheet_of(level)
    x_of = lambda c: c * cell / 10
    y_of = lambda r: r * cell / height * 100
    objects: List[Dict[str, Any]] = []

    def shape(points, kind, fields):
        xs = [p[0] * cell for p in points]
        ys = [p[1] * cell for p in points]
        cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        half = max(max(xs) - min(xs), max(ys) - min(ys), 2.5) / 2
        return {**fields, 'kind': kind, 'x': _round6(cx / 10), 'y': _round6(cy / height * 100), 'size': _round6(half / 5),
                'aspect': 1, 'angle': 0,
                'points': [[_round6((x - cx) / half), _round6((y - cy) / half)] for x, y in zip(xs, ys)]}
    if level.hull and look.get('hull'):
        objects.append(shape(level.hull, 'polygon', {'id': 'ship-deck', 'name': 'Hull', 'fill': look['floor'],
                                                     'stroke': look['wall'], 'width': 1.5, 'height': 0}))
    max_rows = max(1, int(1000 / cell + 1e-6))
    for room, cells in sorted(level.room_cells().items()):
        for index, (c0, r0, c1, r1) in enumerate(_floor_rects(cells, max_rows)):
            w, h = (c1 - c0 + 1) * cell, (r1 - r0 + 1) * cell
            if level.hull:
                from .city_fabric import clip_to_convex
                corners = [(c0, r0), (c1 + 1, r0), (c1 + 1, r1 + 1), (c0, r1 + 1)]
                polygon = clip_to_convex(level.hull, corners)
                if polygon:
                    objects.append(shape(polygon, 'polygon', {'id': f'roomfloor-{room}_{index}', 'name': 'Room floor',
                                                              'fill': look['floor'], 'stroke': look['floor'], 'width': .25}))
                continue
            objects.append({'id': f'roomfloor-{room}_{index}', 'kind': 'rectangle', 'name': 'Room floor',
                            'x': _round6((c0 * cell + w / 2) / 10), 'y': _round6((r0 * cell + h / 2) / height * 100),
                            'size': _round6(h / 10), 'aspect': _round6(w / h), 'fill': look['floor'],
                            'stroke': look['floor'], 'width': 1})
    if level.water:
        by_room: Dict[str, List[Cell]] = {}
        for cell_at, deep in level.water.items():
            by_room.setdefault(level.cells.get(cell_at, ''), []).append(cell_at)
        for room, cells in sorted(by_room.items()):
            deep = any(level.water[cell_at] for cell_at in cells)
            for c0, r0, c1, r1 in _floor_rects(cells, max_rows):
                inset = .15
                box = [(c0 + inset, r0 + inset), (c1 + 1 - inset, r0 + inset), (c1 + 1 - inset, r1 + 1 - inset),
                       (c0 + inset, r1 + 1 - inset)]
                objects.append(shape(box, 'polygon', {'id': uuid4().hex, 'name': 'Deep water' if deep else 'Shallow water',
                                                      'fill': DEEP_WATER if deep else WATER,
                                                      'stroke': DEEP_WATER if deep else WATER, 'width': .25,
                                                      'opacity': .85, 'height': 0}))
    for piece in level.pieces:
        kind = piece['kind']
        size = max(.25, min(100.0, piece['cells'] * 100 / cols))
        if kind == 'rectangle':
            # A cannon: a dark barrel pointing out of its port.
            objects.append({'id': uuid4().hex, 'kind': 'rectangle', 'name': piece['name'] or 'Cannon',
                            'x': _round6(x_of(piece['x'])), 'y': _round6(y_of(piece['y'])),
                            'size': _round6(max(.25, .045 * cell)), 'aspect': .5, 'fill': '#2b2b2b', 'stroke': '#111111',
                            'width': .5, 'height': 3})
            continue
        symbol = SYMBOLS[kind]
        look_of = symbol.get('look') or {}
        objects.append({'id': uuid4().hex, 'kind': kind, 'name': piece['name'] or symbol['label'],
                        'x': _round6(x_of(piece['x'])), 'y': _round6(y_of(piece['y'])), 'size': _round6(size),
                        'angle': float(piece.get('angle') or 0), 'fill': look_of.get('fill', '#9a9488'),
                        'stroke': '#2e2822', 'width': 1, 'height': float(look_of.get('height_ft') or 0)})
    for link in links:
        if level_index not in (link['a'], link['b']):
            continue
        other = link['b'] if level_index == link['a'] else link['a']
        way = 'down' if level_index == link['a'] else 'up'
        where = f' to {names[other]}' if other < len(names) else ''
        x, y = link_at(link, level)
        objects.append({'id': f"site-stair-{link['id']}", 'kind': link['kind'],
                        'name': f"{link['name']} ({way}{where})"[:80], 'x': x, 'y': y,
                        'size': _round6(max(.25, 100 / cols)), 'stroke': '#2e2822', 'width': 1,
                        'fill': SYMBOLS[link['kind']]['look']['fill']})
    wall_width = max(3.0, min(14.0, round(cell * .3 * 4) / 4))
    open_edges = set()
    for edge, state in level.doors:
        open_edges.add(edge)
        x1, y1, x2, y2 = (value * cell for value in edge)
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        flat = abs(y1 - y2) < 1e-6
        probe = (edge[0], edge[1]) if flat else (edge[0], edge[1])
        after = probe in level.cells
        angle = (180 if after else 0) if flat else (90 if after else -90)
        size = cell / 10
        offset = .89 * size * 5
        a = math.radians(angle)
        x, y = mx + offset * math.sin(a), my - offset * math.cos(a)
        objects.append({'id': uuid4().hex, 'kind': 'door', 'name': 'Secret door' if state == 'secret' else 'Door',
                        'x': _round6(x / 10), 'y': _round6(y / height * 100), 'size': _round6(size), 'angle': angle,
                        'fill': '#8a6440', 'stroke': look['wall'], 'width': 2, 'door_state': state})
    if level.hull:
        objects.append(shape([*level.hull, level.hull[0]], 'path', {
            'id': 'ship-hull', 'name': 'Hull', 'fill': 'none', 'stroke': look['wall'], 'width': wall_width,
            'height': WALL_FT, 'cap': 'round', 'join': 'round'}))
    for index, (a, b) in enumerate(bulkheads(level, open_edges)):
        objects.append({**shape([a, b], 'path', {'id': f'roomwall-{index}', 'name': 'Room wall', 'fill': 'none',
                                                 'stroke': look['wall'], 'width': wall_width, 'height': WALL_FT,
                                                 'cap': 'square', 'join': 'miter'})})
    return objects


def level_lighting(level: Level, kind: str) -> Dict[str, Any]:
    """Portable light sources for a level (deck lanterns on vessels, braziers
    and hearths in keeps and dungeons) so Scene Studio and VTT exports carry
    real lighting without manual placement."""
    from .map_lighting import MAX_LIGHTS
    cell, height = sheet_of(level)
    x_of = lambda c: round(max(1.0, min(99.0, float(c) * cell / 10.0)), 2)
    y_of = lambda r: round(max(1.0, min(99.0, float(r) * cell / height * 100.0)), 2)
    radius_pct = lambda cells: round(max(5.0, min(28.0, float(cells) * 100.0 / max(level.cols, 1))), 2)

    lights: List[Dict[str, Any]] = []
    lit_rooms: Set[str] = set()
    placed: List[Tuple[float, float]] = []

    def add(name: str, cx: float, cy: float, *, cells: float = 4.0,
            color: str = '#ffd58a', intensity: float = 0.8, softness: float = 0.72) -> None:
        if len(lights) >= MAX_LIGHTS:
            return
        if any((cx - px) ** 2 + (cy - py) ** 2 < 2.25 for px, py in placed):
            return
        placed.append((cx, cy))
        lights.append({
            'id': f'site-light-{len(lights) + 1}',
            'name': name[:80],
            'x': x_of(cx),
            'y': y_of(cy),
            'radius': radius_pct(cells),
            'intensity': intensity,
            'softness': softness,
            'color': color,
        })

    # 1. Existing braziers and fireplaces placed by _furnish become real lights.
    for piece in level.pieces:
        pkind = piece.get('kind')
        if pkind not in ('brazier', 'fireplace'):
            continue
        px, py = float(piece['x']), float(piece['y'])
        room = level.cells.get((int(math.floor(px)), int(math.floor(py))))
        if room:
            lit_rooms.add(room)
        if pkind == 'fireplace':
            add(piece.get('name') or 'Hearth', px, py, cells=4.5, color='#ff9e4a', intensity=0.85)
        else:
            add(piece.get('name') or 'Brazier', px, py, cells=4.2, color='#ffb85c', intensity=0.82)

    is_vessel = kind in VESSELS
    # 2. Deck lanterns on ships/airships and braziers/lanterns in unlit rooms.
    for room, cells in sorted(level.room_cells().items()):
        if room == 'hall' or room in lit_rooms:
            continue
        own = set(cells)
        c0, r0, c1, r1 = _bbox(cells)
        w, h = c1 - c0 + 1, r1 - r0 + 1
        cx, cy = c0 + w / 2.0, r0 + h / 2.0
        use = level.uses.get(room, '')
        recipe = USES.get(use, ('', 'empty', False))[1]

        def inside(tx: float, ty: float) -> Tuple[float, float]:
            if (int(math.floor(tx)), int(math.floor(ty))) in own:
                return tx, ty
            best = min(cells, key=lambda pt: (pt[0] + 0.5 - tx) ** 2 + (pt[1] + 0.5 - ty) ** 2)
            return best[0] + 0.5, best[1] + 0.5

        if is_vessel:
            if recipe in ('deck', 'guns', 'rowing'):
                spots = [(c0 + 1.0, cy), (c1, cy)]
                if w >= 10:
                    spots.insert(1, (cx, cy))
                for sx, sy in spots:
                    px, py = inside(sx, sy)
                    add('Deck lantern', px, py, cells=4.2, color='#ffd58a', intensity=0.8)
            elif recipe in ('cabin', 'study', 'mess', 'berth', 'guard', 'workshop', 'kitchen', 'engine'):
                px, py = inside(cx, cy)
                add('Cabin lantern', px, py, cells=3.6, color='#ffd58a', intensity=0.78)
        else:
            if recipe in ('hall', 'guard', 'solar', 'bed', 'study', 'library', 'observatory',
                          'shrine', 'sanctum', 'lab', 'armoury', 'vault', 'kitchen', 'well'):
                px, py = inside(cx, cy)
                label = 'Brazier' if kind in ('keep', 'tower', 'temple') else 'Wall lantern'
                colour = '#ffb85c' if label == 'Brazier' else '#ffd58a'
                add(label, px, py, cells=4.0, color=colour, intensity=0.8)
            elif recipe in ('mine', 'cell', 'crypt', 'ossuary', 'ruin') and len(cells) >= 12:
                px, py = inside(cx, cy)
                add('Wall lantern', px, py, cells=3.4, color='#ffc978', intensity=0.72)

    if not lights and level.cells:
        first_cell = sorted(level.cells)[len(level.cells) // 2]
        add('Deck lantern' if is_vessel else 'Brazier',
            first_cell[0] + 0.5, first_cell[1] + 0.5, cells=4.0,
            color='#ffd58a' if is_vessel else '#ffb85c', intensity=0.8)

    return {
        'enabled': bool(lights),
        'darkness': 0.35 if is_vessel else 0.55,
        'shade': '#172033',
        'lights': lights,
    }


_HARBOUR_WORDS = ('harbour', 'harbor', 'port', 'dock', 'wharf', 'pier', 'quay', 'anchorage', 'haven')


def harbour_scenes_for(place: Mapping[str, Any], options: Mapping[str, Any]) -> List[Dict[str, str]]:
    """Existing Scene Studio scenes linked to this port town where a ship can moor."""
    world_id = str(options.get('world_id') or '')
    if not world_id or not place.get('port'):
        return []
    from . import scene_projects as scenes
    feature_id = str(options.get('feature_id') or '')
    article_id = str(options.get('article_id') or '')
    place_key = article_id.split(':', 1)[-1] if ':' in article_id else feature_id
    try:
        rows = scenes.listing(world_id=world_id)['scenes']
    except (OSError, ValueError):
        return []
    matches: List[Tuple[int, float, Dict[str, str]]] = []
    for row in rows:
        site_level = row.get('site_level') or {}
        if isinstance(site_level, Mapping) and site_level.get('kind') in VESSELS:
            continue
        link = row.get('link') or {}
        same_place = (
            (feature_id and link.get('feature_id') == feature_id)
            or (article_id and link.get('article_id') == article_id)
            or (place_key and (
                link.get('feature_id') == place_key
                or str(link.get('article_id') or '').split(':', 1)[-1] == place_key
            ))
        )
        if not same_place:
            continue
        name = str(row.get('name') or '')
        lowered = name.lower()
        harbour_rank = 0 if any(word in lowered for word in _HARBOUR_WORDS) else 1
        matches.append((harbour_rank, -float(row.get('created_at') or 0.0),
                        {'id': str(row['id']), 'name': name}))
    matches.sort(key=lambda item: (item[0], item[1], item[2]['id']))
    return [item[2] for item in matches]


def _moor_in_harbour(moor_scene_id: str, site: Mapping[str, Any], entrance_id: str,
                     entrance_ref: Mapping[str, Any]) -> Dict[str, Any]:
    """Place a ship marker and hotspot linking to this vessel inside a port's harbour scene."""
    from . import map_documents as documents
    from . import scene_hotspots as hotspots
    from . import scene_projects as scenes
    folder = scenes.resolve(moor_scene_id)
    meta = scenes.metadata(folder)
    world_id = str((site.get('options') or {}).get('world_id') or '')
    if world_id and (meta.get('link') or {}).get('world_id') != world_id:
        raise ValueError('Choose a harbour scene linked to the same world')
    current = documents.read_document(folder, 'composition')
    settings = dict(current['settings'])
    appearance = dict(settings.get('appearance') or {})
    objects = list(appearance.get('objects') or [])
    existing_ships = sum(1 for item in objects if isinstance(item, Mapping) and item.get('kind') == 'ship')
    mx = _round6(max(12.0, min(88.0, 76.0 - (existing_ships % 4) * 12.0)))
    my = _round6(max(15.0, min(85.0, 72.0 - (existing_ships // 4) * 14.0)))
    hull = look_of(site['kind']).get('hull') or '#7a5a3a'
    objects.append({
        'id': f'site-moored-{entrance_id}',
        'kind': 'ship',
        'name': str(site['name'])[:80],
        'x': mx,
        'y': my,
        'size': 10,
        'angle': 0,
        'fill': hull,
        'stroke': '#2e2822',
        'width': 1,
        'height': 6,
    })
    appearance['objects'] = objects
    settings['appearance'] = appearance
    documents.save_document(folder, {
        'id': 'composition',
        'revision': current['revision'],
        'name': current['name'],
        'settings': settings,
    })
    existing_pins = hotspots.read_folder(folder)
    pins = list(existing_pins.get('pins') or [])
    pins.append({
        'id': f'moor-{entrance_id}',
        'document': 'composition',
        'label': str(site['name'])[:80],
        'x': mx,
        'y': my,
        'target': dict(entrance_ref),
        'source_target': None,
    })
    hotspots.save(moor_scene_id, {'revision': existing_pins['revision'], 'pins': pins})
    return {'scene_id': moor_scene_id, 'scene_name': meta['name'], 'x': mx, 'y': my}


def preview_svg(level: Level, look: Mapping[str, str], links: Sequence[Mapping[str, Any]], index: int) -> str:
    """A small picture of a level for the review: floors, water, doors,
    walls and the ways up and down."""
    cell = 20
    width, height = level.cols * cell, level.rows * cell
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}">',
             f'<rect width="{width}" height="{height}" fill="{look["background"]}"/>']
    if level.hull and look.get('hull'):
        points = ' '.join(f'{x * cell:.1f},{y * cell:.1f}' for x, y in level.hull)
        parts.append(f'<polygon points="{points}" fill="{look["floor"]}" stroke="{look["wall"]}" stroke-width="3"/>')
    for c, r in level.cells:
        if level.hull and (c, r) not in level.water:
            continue
        fill = (DEEP_WATER if level.water[(c, r)] else WATER) if (c, r) in level.water else look['floor']
        parts.append(f'<rect x="{c * cell}" y="{r * cell}" width="{cell}" height="{cell}" fill="{fill}"/>')
    doors = {edge for edge, _state in level.doors}
    for a, b in bulkheads(level, doors):
        parts.append(f'<line x1="{a[0] * cell}" y1="{a[1] * cell}" x2="{b[0] * cell}" y2="{b[1] * cell}" '
                     f'stroke="{look["wall"]}" stroke-width="3" stroke-linecap="square"/>')
    for (x1, y1, x2, y2), state in level.doors:
        colour = '#d9c49a' if state != 'secret' else '#f2efe6'
        parts.append(f'<line x1="{x1 * cell}" y1="{y1 * cell}" x2="{x2 * cell}" y2="{y2 * cell}" '
                     f'stroke="{colour}" stroke-width="4"/>')
    for link in links:
        if index not in (link['a'], link['b']):
            continue
        down = index == link['a']
        x, y = link['c'] * cell, link['r'] * cell
        parts.append(f'<rect x="{x + 3}" y="{y + 3}" width="{cell - 6}" height="{cell - 6}" fill="#f4efe4" stroke="#1f1b16"/>')
        arrow = f'M{x + 6},{y + 8}L{x + cell - 6},{y + 8}L{x + cell / 2},{y + cell - 6}Z' if down \
            else f'M{x + 6},{y + cell - 8}L{x + cell - 6},{y + cell - 8}L{x + cell / 2},{y + 6}Z'
        parts.append(f'<path d="{arrow}" fill="#1f1b16"/>')
    parts.append('</svg>')
    return ''.join(parts)


def look_of(kind: str) -> Dict[str, str]:
    return LOOKS['airship' if kind == 'airship' else 'vessel' if kind in VESSELS else kind]


# ---------------------------------------------------------------------------
# Preview and create
# ---------------------------------------------------------------------------

class Changed(ValueError):
    """The world or the options changed after review."""


def _busy(world_id: str) -> None:
    if not world_id:
        return
    from .jobs import REGISTRY
    with REGISTRY.lock:
        if (REGISTRY.jobs.get(world_id) or {}).get('status') in ('running', 'queued', 'starting'):
            raise Changed('Wait for this world’s build to finish before making a site from it.')


def preview(body: Mapping[str, Any]) -> Dict[str, Any]:
    _busy(str(body.get('world_id') or ''))
    site = plan(body)
    look = look_of(site['kind'])
    rooms = sum(1 for keys in site['keys'] for _ in keys)
    harbours = harbour_scenes_for(site['place'], site['options']) if site['kind'] in VESSELS else []
    return {'token': fingerprint(site), 'kind': site['kind'], 'label': site['label'], 'name': site['name'],
            'record': _record(site), 'rooms': rooms,
            'harbour_scenes': harbours,
            'levels': [{'index': index, 'name': level.name, 'rooms': len(site['keys'][index]),
                        'svg': preview_svg(level, look, site['links'], index)}
                       for index, level in enumerate(site['levels'])],
            'keys': [[{'room': room, **entry} for room, entry in sorted(keys.items(), key=lambda row: int(row[0][1:]))]
                     for keys in site['keys']],
            'note': ('Seeded from the world, the place and the variant: the same choices give the same site. '
                     'Every level is an ordinary scene; edit its rooms, doors and key in Scene Studio.')}


def create(body: Mapping[str, Any]) -> Dict[str, Any]:
    """Make the levels as scenes: the entrance level the parent, the others
    its children, each with its room key, numbers on the map and the
    hotspots on its stairs. A failure part way leaves no scene behind."""
    from . import map_documents as documents
    from . import room_key
    from . import scene_hierarchy as hierarchy
    from . import scene_hotspots as hotspots
    from . import scene_projects as scenes
    from .manifest import atomic_write_json
    from .windows_safe import remove_tree
    _busy(str(body.get('world_id') or ''))
    site = plan(body)
    if body.get('token') != fingerprint(site):
        raise Changed('The world or the options changed since the preview. Preview again.')
    levels: List[Level] = site['levels']
    names = [level.name for level in levels]
    look = look_of(site['kind'])
    options = site['options']
    link = None
    if options['world_id']:
        link = {'world_id': options['world_id']}
        if options['feature_id']:
            link['feature_id'] = options['feature_id']
        elif options['article_id']:
            link['article_id'] = options['article_id']
    held = len(list(scenes.root().glob('scene_*'))) if scenes.root().is_dir() else 0
    if held + len(levels) > 100:
        raise ValueError(f'The scene library holds up to 100 projects and this site needs {len(levels)} more. '
                         'Move unused scenes to trash first.')
    entry = site['entry']
    made: Dict[int, str] = {}
    try:
        for index in [entry] + [index for index in range(len(levels)) if index != entry]:
            level = levels[index]
            item = scenes.create(f"{site['name']}: {level.name}"[:80], canvas_of(level), made.get(entry, ''),
                                 grid={'columns': level.cols, 'cell_size': CELL_FT, 'unit': 'ft'},
                                 link=link if index == entry else None)
            made[index] = item['id']
        for index, level in enumerate(levels):
            identifier = made[index]
            folder = scenes.resolve(identifier)
            current = documents.read_document(folder, 'composition')
            settings = dict(current['settings'])
            appearance = dict(settings.get('appearance') or {})
            appearance['scene'] = {**appearance.get('scene', {}), 'background': look['background'],
                                   'color': '#3b3128', 'opacity': .25, 'grid': 'square'}
            appearance['objects'] = level_objects(level, look, site['links'], index, names)
            appearance['lighting'] = level_lighting(level, site['kind'])
            settings['appearance'] = appearance
            documents.save_document(folder, {'id': 'composition', 'revision': current['revision'],
                                             'name': current['name'], 'settings': settings})
            meta = scenes.metadata(folder)
            meta['site_level'] = {'index': index, 'of': len(levels), 'name': level.name, 'kind': site['kind']}
            atomic_write_json(str(folder / 'scene.json'), meta)
            key = room_key._clean({'schema': 1, 'revision': 1, 'seed': site['seed'] % (2 ** 31),
                                   'entries': site['keys'][index]})
            atomic_write_json(str(folder / room_key.FILENAME), key)
            # The numbers on the map, as the key's own toggle puts them.
            room_key.save(identifier, {'revision': 1, 'action': 'numbers', 'show': True})
        atomic_write_json(str(scenes.resolve(made[entry]) / FILENAME), _record(site))
        references = {index: hierarchy.reference(scenes.metadata(scenes.resolve(identifier)))
                      for index, identifier in made.items()}
        for index, level in enumerate(levels):
            pins = []
            for row in site['links']:
                if index not in (row['a'], row['b']):
                    continue
                other = row['b'] if index == row['a'] else row['a']
                way = 'Down' if index == row['a'] else 'Up'
                x, y = link_at(row, level)
                pins.append({'id': f"site-{row['id']}", 'document': 'composition',
                             'label': f"{way} to {names[other]}: {row['name']}"[:80],
                             'x': x, 'y': y, 'target': references[other], 'source_target': None})
            if pins:
                hotspots.save(made[index], {'revision': 0, 'pins': pins})
    except BaseException:
        for identifier in reversed(list(made.values())):
            try:
                remove_tree(scenes.root() / identifier)
            except OSError:
                pass
        raise
    root_id = made[entry]
    moored = None
    moor_scene_id = _clean_id(body.get('moor_scene_id'), 'harbour scene')
    if moor_scene_id and site['kind'] in VESSELS:
        moored = _moor_in_harbour(moor_scene_id, site, root_id, references[entry])
    return {'scene': {**scenes.metadata(scenes.resolve(root_id)), 'id': root_id},
            'url': '/scene-studio.html?scene=' + root_id,
            'levels': [{'index': index, 'id': made[index], 'name': level.name} for index, level in enumerate(levels)],
            'rooms': sum(len(keys) for keys in site['keys']),
            'moored': moored}


def read(folder) -> Optional[Dict[str, Any]]:
    """The site's record kept with its entrance level, checked; None when
    the scene is not a generated site. Inert data, never run as a recipe."""
    from pathlib import Path
    path = Path(folder) / FILENAME
    if not path.exists() and not path.is_symlink():
        return None
    if path.is_symlink() or path.stat().st_size > MAX_BYTES:
        raise ValueError('Invalid site source')
    value = json.loads(path.read_text(encoding='utf-8'))
    if (not isinstance(value, dict) or value.get('format') != FORMAT or value.get('version') != MODEL
            or value.get('kind') not in KINDS or not isinstance(value.get('levels'), list)
            or not isinstance(value.get('wandering'), list) or len(value['wandering']) > 20
            or any(not isinstance(row, dict) or not isinstance(row.get('text'), str) or len(row['text']) > 400
                   for row in value['wandering'])):
        raise ValueError('Unsupported site source')
    return value
