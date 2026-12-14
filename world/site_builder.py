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
  keep's cut corners, a tower's circle) or stand apart joined by passages.
  The floor planner supplies the keep, tower and prison. Open arches,
  doors and side passages join their rooms and form loops. Stairs,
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
        self.proposal = None
        self.plan_index = 0
        self.hull: List[Tuple[float, float]] = []

    def room_cells(self) -> Dict[str, List[Cell]]:
        out: Dict[str, List[Cell]] = {}
        for cell, room in self.cells.items():
            out.setdefault(room, []).append(cell)
        return out

    def summary(self) -> Dict[str, Any]:
        if self.proposal:
            return self.proposal['levels'][self.plan_index]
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


def _planned(kind, seed, culture):
    """Project the plan onto the site reader's cell, key and hotspot indices.

    The reader needs whole cells for connectivity. Geometry stays in the
    proposal for both the preview and the saved scene.
    """
    from . import floorplan
    from .floorplan import layout, program
    recipe = program.site(kind)
    proposal = floorplan.plan(recipe, seed=seed, culture=culture)
    levels, links = [], []
    for row in proposal['levels']:
        level = Level(row['name'], row['columns'], row.get('rows', row['columns']))
        level.hull = row.get('hull', [])
        level.proposal, level.plan_index = proposal, row['index']
        level.cells = layout.cells(row)
        for room in row['rooms']:
            if set(room['tags']) & {'shallow', 'deep'}:
                level.water.update({p: 'deep' in room['tags'] for p, owner in level.cells.items()
                                    if owner == room['id']})
        level.uses = {r['id']: r['purpose'] for r in row['rooms'] if r['id'] != 'hall'}
        level.pieces = [dict(kind=f['prop'], x=f['x'], y=f['y'], cells=f['size_sq'], angle=f['angle'],
                             name='') for f in row['furniture']]
        for edge in row['edges']:
            x, y = edge['at']
            width = edge['width_sq']
            for i in range(width):
                if abs(edge['angle']) == 90:
                    c, r = round(x), round(y-width/2)+i
                    side = (c, r, c, r+1)
                else:
                    c, r = round(x-width/2)+i, round(y)
                    side = (c, r, c+1, r)
                level.doors.append((side, edge['state']))
        for stair in row['stairs']:
            other = next(l for l in proposal['levels'] if l['id'] == stair['to']['level'])
            if level.plan_index < other['index']:
                links.append(dict(id=stair['id'], name=stair['name'], kind=stair['kind'],
                                  c=int(stair['x']), r=int(stair['y']), a=level.plan_index, b=other['index']))
        levels.append(level)
    return levels, links, recipe['entry']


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
    levels, links, entry = _planned(kind, seed, place.get('culture'))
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
    from .floorplan import to_scene
    return to_scene(level.proposal, level.plan_index, look=look)['objects']


def level_lighting(level: Level, kind: str) -> Dict[str, Any]:
    from .floorplan.to_scene import lighting
    return lighting(level.proposal['levels'][level.plan_index])


_HARBOUR_WORDS = ('harbour', 'harbor', 'port', 'dock', 'wharf', 'pier', 'quay', 'anchorage', 'haven')


def _round6(value: float) -> float:
    return round(float(value), 6)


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
    from .floorplan import shapes
    from .floorplan.openings import runs
    row = level.proposal['levels'][index]
    for room in row['rooms']:
        points = ' '.join(f'{x * cell:.1f},{y * cell:.1f}' for x, y in shapes.points(room['shape']))
        fill = DEEP_WATER if 'deep' in room['tags'] else WATER if 'shallow' in room['tags'] else look['floor']
        parts.append(f'<polygon points="{points}" fill="{fill}"/>')
    for wall in row['walls']:
        for run in runs(wall):
            points = ' '.join(f'{x * cell:.1f},{y * cell:.1f}' for x, y in run)
            parts.append(f'<polyline points="{points}" stroke="{look["wall"]}" fill="none" stroke-width="4"/>')
    if level.hull:
        points = ' '.join(f'{x * cell:.1f},{y * cell:.1f}' for x, y in level.hull)
        parts.append(f'<polygon points="{points}" fill="none" stroke="{look["wall"]}" stroke-width="4"/>')
    for (x1, y1, x2, y2), state in level.doors:
        if level.proposal and state == 'open':
            continue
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
