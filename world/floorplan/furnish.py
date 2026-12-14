"""Purpose palettes and occupied-square budgets for built sites."""
import math

from .shapes import contains, points


# The first stamp anchors the room. Later stamps repeat to suit the floor area.
PALETTES = {
    'captain': 'bed table_long chest', 'chartroom': 'table_long chair bookshelf',
    'deck': 'barrel crate', 'forecastle': 'crate barrel', 'wardroom': 'table_long stool',
    'gundeck': 'barrel crate', 'galley': 'fireplace table_long barrel',
    'hold': 'crate barrel crate', 'magazine': 'barrel barrel crate', 'berth': 'bed bed chest',
    'brig': 'stool rubble', 'sail_locker': 'chest crate', 'stores': 'crate barrel',
    'steering': 'stool barrel', 'rowing': 'stool stool', 'prow': 'barrel crate',
    'bargee': 'bed chest', 'cargo_deck': 'crate barrel', 'bridge': 'table_long chair chest',
    'promenade': 'table_round stool chair', 'cargo_bay': 'crate barrel', 'crew': 'bed bed chest',
    'engine': 'fireplace barrel crate', 'workshop': 'table_long crate barrel',
    'turret': 'brazier chest barrel', 'nave': 'altar statue brazier',
    'shrine': 'altar statue brazier', 'sunken_sanctum': 'altar rug statue',
    'cloister': 'pillar statue web', 'reliquary': 'chest statue brazier',
    'baptistry': 'well pillar brazier', 'crypt': 'sarcophagus sarcophagus web brazier',
    'ossuary': 'sarcophagus chest web', 'tomb': 'sarcophagus statue chest',
    'drowned_crypt': 'sarcophagus web rubble', 'embalming': 'table_long bookshelf chest',
    'mine': 'wagon pillar rubble crate', 'adit': 'wagon pillar barrel crate',
    'ore_face': 'wagon rubble pillar', 'winch': 'table_long crate barrel',
    'foreman': 'table_long chair chest', 'miners': 'bed chest bed',
    'deep_vein': 'wagon rubble boulder', 'strongroom': 'chest crate barrel',
    'flooded_drift': 'rubble pillar boulder', 'forge': 'fireplace brazier table_long barrel',
    'throne': 'throne pillar rug brazier', 'tavern': 'table_round chair barrel stool',
    'bedroom': 'bed chest rug', 'roof': 'brazier barrel crate', 'solar': 'rug table_round chair bookshelf brazier',
    'great_hall': 'throne table_long chair brazier', 'taproom': 'fireplace table_round stool barrel',
    'kitchen': 'fireplace table_long barrel crate', 'entrance': 'statue rug brazier',
    'guardroom': 'table_round chair chest barrel', 'armoury': 'chest crate barrel',
    'storeroom': 'crate crate barrel chest', 'wine_cellar': 'barrel barrel crate',
    'well_room': 'well barrel', 'cellar_cells': 'bed stool bed', 'bedchamber': 'bed rug chest chair bookshelf',
    'chapel': 'altar statue brazier chair', 'study': 'table_long chair bookshelf rug',
    'treasury': 'chest statue chest crate', 'library': 'table_round bookshelf chair bookshelf',
    'observatory': 'statue pillar rug brazier', 'laboratory': 'table_long bookshelf chest brazier',
    'sanctum': 'altar rug statue brazier', 'vault': 'chest chest crate statue',
    'antechamber': 'statue pillar brazier', 'warden': 'table_long chair bookshelf chest',
    'mess': 'fireplace table_long chair barrel', 'cell': 'bed stool', 'guardpost': 'table_long chest chair',
    'oubliette': 'web rubble', 'interrogation': 'chair table_long brazier',
    'collapsed': 'rubble rubble web', 'store': 'crate barrel',
}
TARGETS = {'deck': .06, 'promenade': .09, 'hold': .35, 'cargo_bay': .35, 'gundeck': .08, 'rowing': .08, 'tavern': .30, 'nave': .26, 'shrine': .25, 'mine': .24, 'forge': .28, 'roof': .06, 'store': .40, 'storeroom': .40, 'wine_cellar': .40, 'cell': .15,
           'cellar_cells': .15, 'great_hall': .29, 'mess': .29, 'taproom': .29, 'observatory': .12}
LARGE = {'table_long', 'table_round', 'rug', 'well', 'statue', 'bed', 'fireplace', 'bookshelf', 'altar', 'sarcophagus', 'wagon'}


def _back(own, x, y, side):
    """Stamp angle with its back along a whole wall, or None inside a room."""
    for angle, dx, dy in ((0, 0, -1), (90, 1, 0), (180, 0, 1), (-90, -1, 0)):
        if all((x + (i if not dx else side if dx > 0 else -1),
                y + (i if not dy else side if dy > 0 else -1)) not in own for i in range(side)):
            return angle
    return None


def furnish(level, grid, reserved, rng):
    for room in level['rooms']:
        purpose = room['purpose']
        if purpose == 'passage':
            continue
        ring = points(room['shape'])
        own = {p for p, owner in grid.items() if owner == room['id']}
        free = {(x, y) for x, y in own-reserved if all(contains(ring, x+a, y+b)
                for a in (.04, .96) for b in (.04, .96))}
        if not free:
            continue
        xs, ys = zip(*own)
        left, top, right, bottom = min(xs), min(ys), max(xs), max(ys)
        cx, cy = (left+right)/2, (top+bottom)/2
        budget = room['area_sq'] * TARGETS.get(purpose, .21)
        palette = PALETTES.get(purpose, 'table_round chair').split()

        def put(prop, x, y, side=1, angle=0):
            nonlocal budget
            footprint = {(x+i, y+j) for i in range(side) for j in range(side)}
            if budget <= .28 or not footprint <= free:
                return False
            free.difference_update(footprint)
            size = min(side*.94, math.sqrt(max(.25, budget)))
            level['furniture'].append(dict(prop=prop, x=x+side/2, y=y+side/2, angle=angle,
                                           size_sq=round(size, 4), variant=0, room=room['id']))
            budget -= size**2
            return True

        # Reserve one focal object. Set out banquet tables on either side
        # of the central aisle, with chairs facing the tables in pairs.
        focus = palette[0]
        if purpose in ('rowing', 'gundeck'):
            gun = purpose == 'gundeck'
            for x in range(left+1, right, 2):
                column = sorted(y for c, y in free if c == x)
                if len(column) >= 3:
                    for y in (column[0], column[-1]):
                        free.remove((x, y))
                        level['furniture'].append(dict(prop='rectangle' if gun else 'stool',
                            name='Cannon' if gun else 'Rowing bench', room=room['id'],
                            size_sq=.86, aspect=.5 if gun else 1, x=x+.5, y=y+.5, angle=0, variant=0))
                    # Paired fittings replace the normal scatter budget.
                    focus = 'rectangle' if gun else 'stool'
                    budget = 0
        if purpose in ('nave', 'shrine', 'chapel', 'sunken_sanctum') and right-left >= 6 and bottom-top >= 5:
            # A double bank of pews facing the altar. Use the plank stamp
            # stretched across two squares until the kit supplies a bench.
            for x in sorted(range(left, right), key=lambda x: abs(x+.5-cx)):
                if put('altar', x, top, 2):
                    break
            else:
                put('altar', *min(free, key=lambda p: (p[1], abs(p[0]-cx), p[0])))
            for y in range(top+3, bottom, 2):
                for x in (int(cx)-3, int(cx)+2):
                    if {(x, y), (x+1, y)} <= free and budget >= 1.76:
                        free.difference_update(((x, y), (x+1, y)))
                        level['furniture'].append(dict(prop='table_long', name='Bench', x=x+1, y=y+.5,
                                                       angle=0, size_sq=.94, aspect=2, variant=0, room=room['id']))
                        budget -= 2*.94**2
            free = {p for p in free if abs(p[0]-cx) > 1}
            # Two flanking colonnades, leaving the way to the altar clear.
            for y in range(top+1, bottom, 3):
                for x in (left+1, right-1):
                    put('pillar', x, y)
            for x in (int(cx)-3, int(cx)+2):
                put('statue', x, top)
            palette = ['brazier', 'pillar', 'brazier']
        if 'pillared' in room['tags'] or purpose == 'mess':
            put(focus, int(cx), top)
            for x in (int(cx)-2, int(cx)+2):
                put('brazier', x, top)
            if 'pillared' in room['tags']:
                for x in (left+1, left+5, right-5, right-1):
                    for y in (top+1, bottom-1):
                        put('pillar', x, y)
            y = int(cy)-1
            for x in (left+2, right-3, left+5, right-6):
                if budget > 2 and put('table_long', x, y, 2):
                    for seat in (x, x+1):
                        put('chair', seat, y-1)
                        put('chair', seat, y+2, angle=180)
            # Leave the walk from the door to the high seat clear.
            free = {p for p in free if abs(p[0]-cx) > 1}
            palette = ['barrel', 'stool', 'brazier']
        # Shelves and supplies go against walls. A table takes the centre
        # once, then small items fill the remaining area from the outside.
        order = sorted(free)
        rng.shuffle(order)
        order.sort(key=lambda p: sum((p[0]+a, p[1]+b) in own for a, b in ((0, 1), (0, -1), (1, 0), (-1, 0))))
        # Keep stock in stacks with aisles between them instead of a
        # one-square perimeter of crates blocking access to the walls.
        if purpose in ('storeroom', 'store', 'wine_cellar', 'hold', 'cargo_bay', 'cargo_deck'):
            order.sort(key=lambda p: ((p[0]-left) % 3 == 2, (p[1]-top) % 3 == 2, p[0], p[1]))
        n = 0
        while budget > .28 and free:
            prop = palette[0] if n == 0 else palette[1 + (n-1) % (len(palette)-1)]
            # Leave space for the rest of the recipe on small floors.
            remaining = max(0, len(palette)-n-1)
            side = 2 if prop in LARGE and budget > max(2.3, 3.5 + .7*remaining) else 1
            against = prop in ('bookshelf', 'bed', 'fireplace', 'chest', 'altar', 'throne')
            if against:
                choices = sorted(order, key=lambda p: (_back(own, *p, side) is None, p[1] if prop == 'altar' else 0))
            elif prop in ('table_round', 'table_long', 'well', 'rug', 'altar', 'statue', 'fireplace'):
                target = (cx, top if prop in ('altar', 'fireplace', 'statue') else cy)
                choices = sorted(free, key=lambda p: ((p[0]-target[0])**2 + (p[1]-target[1])**2, p))
            else:
                choices = order
            if not any(put(prop, x, y, side, (_back(own, x, y, side) or 0) if against else 0)
                       for x, y in choices if (x, y) in free):
                x, y = next(pos for pos in order if pos in free)
                put(prop, x, y, angle=_back(own, x, y, 1) or 0)
            n += 1
        room['focal'] = focus
        # Ruin adds debris on unoccupied squares, without moving the anchor
        # or consuming the furniture budget. More decay keeps earlier marks.
        decay = min(1, max(0, room['ruin']))
        debris = [p for p in order if p in free]
        for i, (x, y) in enumerate(debris[:math.ceil(len(debris)*decay*.16)]):
            level['clutter'].append(dict(room=room['id'], prop='web' if i % 3 == 1 else 'rubble',
                                         x=x+.5, y=y+.5, size_sq=.85, angle=i*90 % 360-180, variant=0))
        lamps = [o for o in level['furniture'] if o['room'] == room['id'] and o['prop'] in ('brazier', 'fireplace')]
        if not lamps:
            x, y = min(own, key=lambda p: ((p[0]-cx)**2+(p[1]-cy)**2, p))
            lamps = [dict(x=x+.5, y=y+.5, prop='lantern')]
        # Broad halls need light beyond the high seat.
        if purpose in ('great_hall', 'mess', 'taproom'):
            lamps = lamps[:2] + [dict(x=x+.5, y=cy+1, prop='lantern') for x in (left+3, right-3)]
        for lamp in lamps[:min(4, 32-len(level['lights']))]:
            level['lights'].append(dict(x=lamp['x'], y=lamp['y'], prop=lamp['prop'],
                                        bright_ft=10, dim_ft=25, color='#ffb85c'))
