"""Automatic links for generated flights and newly placed stair stamps."""
from ..map_objects import STAIR_KINDS


def pair_adjacent_stairs(objects, layers, *, columns, rows):
    """Link free stamps in place, nearest first, within one square on adjacent floors.

    Scene positions are percentages of *different* spans. Use physical squares
    for both axes. Existing links (including manual overrides) take priority.
    """
    levels = {layer['id']: int(layer.get('level', 0)) for layer in layers}
    reserved = {obj['stair_to'] for obj in objects if obj.get('stair_to')}
    floors = {}
    for obj in objects:
        if obj['kind'] in STAIR_KINDS and not obj.get('stair_to') and obj['id'] not in reserved:
            level = levels.get(obj.get('layer', 'base'), 0)
            floors.setdefault(level, []).append(obj)
    candidates = []
    for level, lower in floors.items():
        for a in lower:
            for b in floors.get(level + 1, ()):
                dx = (a['x'] - b['x']) * columns / 100
                dy = (a['y'] - b['y']) * rows / 100
                distance = dx * dx + dy * dy
                if distance <= 1 + 1e-9:
                    candidates.append((distance, a, b))
    for _, a, b in sorted(candidates, key=lambda pair: pair[0]):
        if not a.get('stair_to') and not b.get('stair_to'):
            a['stair_to'], b['stair_to'] = b['id'], a['id']
