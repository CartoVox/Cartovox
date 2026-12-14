"""Plan circulation before making cuts. Private suites may end in a blind room."""
from dataclasses import dataclass


@dataclass
class Graph:
    head: str
    wings: list
    purposes: dict
    links: set
    width: int


def graph(spec, brief, rng):
    width = brief.get('corridor_width', rng.choice([1, 2, 2, 3]))
    if type(width) is not int or not 1 <= width <= 3:
        raise ValueError('A passage spans one, two or three squares.')
    purposes = {}
    links = set()

    def add(purpose):
        key = f'r{len(purposes)+1}'
        purposes[key] = purpose
        return key

    head = add(spec['head']) if spec.get('head') else ''
    wings = [[add(p) for p in spec.get(side, [])] for side in ('west', 'east')]
    if not any(wings):
        if not head:
            raise ValueError('The floor needs a room.')
        return Graph(head, [], purposes, links, width)
    if not all(wings):
        raise ValueError('A passage needs rooms on both sides.')
    purposes['hall'] = 'passage'
    if head:
        links.add((head, 'hall'))
    for wing in wings:
        previous = head
        for i, room in enumerate(wing):
            # A cell always opens to the guard walk, never through another cell.
            adjoining = previous and 'cell' not in (purposes[room], purposes[previous])
            blind = adjoining and i and i == len(wing)-1 and brief.get('dead_ends', False)
            if not blind:
                links.add((room, 'hall'))
            if adjoining and (blind or brief.get('loops', True)):
                links.add((previous, room))
            previous = room
    if rng.randrange(2):
        wings.reverse()
    return Graph(head, wings, purposes, links, width)
