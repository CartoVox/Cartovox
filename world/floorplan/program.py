"""Site programs, from the roof down. The two wings run away from the head room."""
from copy import deepcopy


def floor(name, head='', west=(), east=()):
    return dict(name=name, head=head, west=list(west), east=list(east))


SITES = {
    'catacombs': dict(entry=0, columns=21, surface='Stair up to the surface', floors=[
        floor('Upper crypts', 'shrine', ['crypt', 'embalming'], ['ossuary', 'crypt']),
        floor('Ossuary', 'ossuary', ['crypt', 'collapsed'], ['tomb', 'crypt']),
        floor('Deep tombs', '', ['tomb', 'shrine'], ['crypt', 'vault'])],
        hatches=[3, 4], flights=[(0, 1, 'Worn stair'), (0, 1, 'Collapsed stair'), (1, 2, 'Deep stair'),
                                 (1, 2, 'Bone chute'), (0, 2, 'Burial shaft')]),
    'mine': dict(entry=0, columns=22, surface='Adit mouth to daylight', floors=[
        floor('Adit level', 'adit', ['winch', 'foreman'], ['miners', 'storeroom']),
        floor('Second level', 'flooded_drift', ['ore_face', 'winch'], ['collapsed', 'ore_face']),
        floor('Deep workings', '', ['deep_vein', 'ore_face'], ['collapsed', 'strongroom'])],
        hatches=[0, 2, 4], flights=[(0, 1, 'Winding shaft'), (0, 1, 'Ladderway'), (1, 2, 'Sump shaft'),
                                    (1, 2, 'Old ladderway'), (0, 2, 'Main shaft')]),
    'temple': dict(entry=0, columns=22, surface='Steps up to the open air', floors=[
        floor('Flooded nave', 'nave', ['shrine', 'cloister'], ['baptistry', 'reliquary']),
        floor('Drowned crypts', '', ['drowned_crypt', 'crypt'], ['cloister', 'tomb']),
        floor('Sunken sanctum', 'sunken_sanctum', ['reliquary'], ['drowned_crypt'])],
        hatches=[1, 3], flights=[(0, 1, 'Processional stair'), (0, 1, 'Sluice well'),
                                 (1, 2, 'Drowned stair'), (0, 2, 'Sacred well')]),
    'keep': dict(entry=2, columns=22, floors=[
        floor('Battlements', 'roof', ['turret'], ['turret']),
        floor("Lord's floor", 'solar', ['bedchamber', 'study'], ['treasury', 'chapel']),
        floor('Great hall floor', 'great_hall', ['kitchen', 'entrance'], ['armoury', 'guardroom']),
        floor('Cellars', '', ['wine_cellar', 'storeroom'], ['cellar_cells', 'well_room'])],
        flights=[(0, 1, 'Turret stair'), (1, 2, 'Great stair'), (2, 3, 'Cellar stair'),
                 (1, 2, "Servants' stair"), (1, 3, 'Hidden stair')]),
    'tower': dict(entry=4, columns=18, floors=[
        floor('Observatory', 'observatory', ['study'], ['library']),
        floor('Sanctum', '', ['sanctum'], ['bedchamber']),
        floor('Laboratory', '', ['laboratory'], ['storeroom']),
        floor('Library', '', ['library'], ['study']),
        floor('Entrance hall', 'entrance', ['guardroom'], ['kitchen']),
        floor('Vault', '', ['vault'], ['antechamber'])],
        flights=[(i, i+1, 'Spiral stair') for i in range(5)] +
                [(2, 5, 'Levitation shaft'), (0, 2, 'Star shaft')]),
    'prison': dict(entry=0, columns=20, hatch_from='cell', floors=[
        floor('Gatehouse', 'mess', ['warden', 'entrance'], ['armoury', 'guardroom']),
        floor('Cell block', 'guardpost', ['cell'] * 4, ['interrogation', 'cell', 'cell', 'cell']),
        floor('Oubliette pits', 'oubliette', ['vault'], ['collapsed'])],
        flights=[(0, 1, 'Guard stair'), (0, 1, 'Back stair'), (1, 2, 'Oubliette hatch'),
                 (0, 2, 'Forgotten tunnel')]),
}


def site(kind):
    from .decks import VESSEL_PLANS
    if kind in VESSEL_PLANS:
        return dict(kind=kind, entry=0, vessel=True)
    return dict(kind=kind, **deepcopy(SITES[kind]))


def resolve(value, storeys, cellar):
    if isinstance(value, dict):
        return deepcopy(value)
    if value not in SITES:
        from .decks import VESSEL_PLANS
        if value in VESSEL_PLANS:
            return site(value)
    if value not in SITES or type(storeys) is not int or not 1 <= storeys <= 12:
        raise ValueError('Choose a known floor program and one to twelve storeys.')
    program = site(value)
    floors, entry = program['floors'], program['entry']
    # A single-storey request starts at street level. For taller buildings
    # repeat an inhabited storey below the roof, never a second roof.
    upper = floors[:entry]
    extra = [deepcopy(floors[max(0, entry-1)]) for _ in range(storeys-1-len(upper))]
    program['floors'] = (upper + extra + floors[entry:entry+1])[-storeys:]
    if cellar:
        program['floors'].append(floors[entry+1])
    program['entry'] = storeys - 1
    program.pop('flights')
    return program
