"""Reviewed release of copied name choices from regenerated settlement IDs.

This overlay corrects generated lore in memory, before author overrides. It never
rewrites generation provenance or pins the released name as an author choice.
A fresh generation retires the overlay; revisions and backups retain it.
"""
import copy
import json
from pathlib import Path

FILE = 'world_name_reconciliation.json'
LIMIT = 1024 * 1024


def apply(directory, lore, baseline):
    from .lore_override import _rewrite_references
    from .rebuild_name_review import ID, name
    path = Path(directory)/FILE
    names = copy.deepcopy(baseline.get('lore_names') or {})
    if not path.exists() and not path.is_symlink(): return lore, names
    try:
        if path.is_symlink(): raise ValueError()
        with path.open('rb') as stream: raw = stream.read(LIMIT + 1)
        if len(raw) > LIMIT: raise ValueError()
        value = json.loads(raw)
        if (not isinstance(value, dict) or value.get('version') != 1
                or baseline.get('status') != 'verified'
                or value.get('baseline_files') != baseline.get('files')): raise ValueError()
        restored = value.get('restored_cities')
        if not isinstance(restored, dict) or not restored: raise ValueError()
        subs = {}
        for key, label in restored.items():
            if (not ID.fullmatch(key) or not name(label)
                    or baseline['generated_names'].get('cities', {}).get(key) != label
                    or key not in names.get('cities', {})): raise ValueError()
            old = names['cities'][key]
            if old != label: subs[old] = label
            names['cities'][key] = label
        result = copy.deepcopy(lore)
        _rewrite_references(result, subs)
        return result, names
    except (OSError, ValueError, TypeError, KeyError, RecursionError) as error:
        raise RuntimeError('The saved name reconciliation no longer matches its generation baseline. Restore its revision or rebuild this copy before editing lore.') from error


#: Settlement id prefixes and the summary list each one indexes (1-based).
_SETTLEMENT_LISTS = (("C", "cradles"), ("s", "secondary_centres"), ("t", "towns"))
#: How many nearby settlements a released name offers as one-click targets.
NEARBY = 3


def _settlements(summary):
    """Every settlement id with its current name and position."""
    names = ((summary.get('names') or {}).get('cities') or {})
    out = {}
    for prefix, key in _SETTLEMENT_LISTS:
        for index, site in enumerate(summary.get(key) or [], 1):
            ident = f'{prefix}{index}'
            if not isinstance(site, dict) or ident not in names: continue
            try: lat, lon = float(site['lat']), float(site['lon'])
            except (KeyError, TypeError, ValueError): continue
            out[ident] = {'id': ident, 'name': str(names[ident]), 'lat': lat, 'lon': lon}
    return out


def _km(a, b, radius_km):
    import math
    p1, p2 = math.radians(a['lat']), math.radians(b['lat'])
    dl = math.radians(((b['lon'] - a['lon'] + 180.0) % 360.0) - 180.0)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2.0 * radius_km * math.asin(min(1.0, math.sqrt(h)))


def released_names(directory):
    """Author names let go when a rebuilt copy was adopted, and where they are now.

    Adopting a rebuilt copy can release a settlement name that had no
    destination: the settlement keeps its generated name and the author's
    name is recorded here and nowhere else. This lists each one with the
    settlement it came from, whether any settlement carries it again, and the
    nearest settlements it could be given to. Nothing here writes; giving a
    name back is an ordinary locked name choice.
    """
    from .manifest import read_json
    from .rebuild_name_review import ID, folded, name
    path = Path(directory)/FILE
    if path.is_symlink() or not path.is_file(): return []
    try:
        with path.open('rb') as stream: raw = stream.read(LIMIT + 1)
        value = json.loads(raw) if len(raw) <= LIMIT else {}
    except (OSError, ValueError):
        return []
    rows = value.get('released_names') if isinstance(value, dict) else None
    if not isinstance(rows, list) or not rows: return []
    summary = read_json(str(Path(directory)/'world_summary.json'), {}) or {}
    places = _settlements(summary)
    carried = {folded(place['name']): place for place in places.values()}
    choices = read_json(str(Path(directory)/'name_choices.json'), {}) or {}
    authored = {key.split(':', 1)[1] for key, choice in (choices.get('entities') or {}).items()
                if key.startswith('cities:') and isinstance(choice, dict) and choice.get('locked', True)}
    overrides = read_json(str(Path(directory)/'lore_overrides.json'), {}) or {}
    authored |= set(((overrides.get('renames') or {}).get('cities') or {}))
    radius = float(((summary.get('planet') or {}).get('radius_km')) or 6371.0)
    out = []
    for row in rows:
        if not isinstance(row, dict): continue
        label, source = name(row.get('name')), str(row.get('feature_id') or '')
        if not label or not ID.fullmatch(source): continue
        holder = carried.get(folded(label))
        origin = places.get(source)
        nearby = []
        if origin is not None and holder is None:
            ranked = sorted((place for place in places.values() if place['id'] != source),
                            key=lambda place: _km(origin, place, radius))
            nearby = [{'id': place['id'], 'name': place['name'],
                       'km': round(_km(origin, place, radius)),
                       'authored': place['id'] in authored} for place in ranked[:NEARBY]]
        out.append({
            'name': label, 'released_from': source,
            'released_from_name': origin['name'] if origin else '',
            'released_from_authored': source in authored,
            'held_by': holder['id'] if holder else None,
            'held_by_name': holder['name'] if holder else '',
            'nearby': nearby,
        })
    return out
