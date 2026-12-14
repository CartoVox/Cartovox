"""Area-weighted measures over all levels, in squares, before scene rounding."""
from collections import Counter


def measure(levels):
    floor = Counter()
    furniture = Counter()
    sheet = 0
    for level in levels:
        sheet += level['columns'] * level.get('rows', level['columns'])
        purposes = {room['id']: room['purpose'] for room in level['rooms']}
        for room in level['rooms']:
            floor[room['purpose']] += room['area_sq']
        for item in level['furniture']:
            furniture[purposes[item['room']]] += item.get('size_sq', 1) ** 2 * item.get('aspect', 1)
    return {'empty_share': round(1 - sum(floor.values()) / sheet, 5),
            'coverage': {key: round(furniture[key] / total, 5) for key, total in floor.items()}}
