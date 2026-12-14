"""Purpose palettes and occupied-square budgets for built sites."""
import math

from .shapes import contains, points


# The first stamp anchors the room. Later stamps repeat to suit the floor area.
PALETTES = {
    'roof': 'brazier barrel crate', 'solar': 'rug table_round chair bookshelf brazier',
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
TARGETS = {'roof': .06, 'store': .40, 'storeroom': .40, 'wine_cellar': .40, 'cell': .15,
           'cellar_cells': .15, 'great_hall': .29, 'mess': .29, 'taproom': .29, 'observatory': .12}
LARGE = {'table_long', 'table_round', 'rug', 'well', 'statue', 'bed', 'fireplace', 'bookshelf', 'altar'}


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
        n = 0
        while budget > .28 and free:
            prop = palette[0] if n == 0 else palette[1 + (n-1) % (len(palette)-1)]
            side = 2 if prop in LARGE and budget > 2.3 else 1
            if prop in ('table_round', 'table_long', 'well', 'rug', 'altar', 'statue', 'fireplace'):
                target = (cx, top if prop in ('altar', 'fireplace', 'statue') else cy)
                choices = sorted(free, key=lambda p: ((p[0]-target[0])**2 + (p[1]-target[1])**2, p))
            else:
                choices = order
            if not any(put(prop, x, y, side) for x, y in choices):
                put(prop, *min(free))
            n += 1
        room['focal'] = focus
        lamps = [o for o in level['furniture'] if o['room'] == room['id'] and o['prop'] in ('brazier', 'fireplace')]
        if not lamps:
            x, y = min(own, key=lambda p: ((p[0]-cx)**2+(p[1]-cy)**2, p))
            lamps = [dict(x=x+.5, y=y+.5, prop='lantern')]
        # Broad halls need light beyond the high seat.
        if purpose in ('great_hall', 'mess', 'taproom'):
            lamps = lamps[:2] + [dict(x=x+.5, y=cy+1, prop='lantern') for x in (left+3, right-3)]
        for lamp in lamps[:4]:
            level['lights'].append(dict(x=lamp['x'], y=lamp['y'], prop=lamp['prop'],
                                        bright_ft=10, dim_ft=25, color='#ffb85c'))
