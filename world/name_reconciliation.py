"""Reviewed release of copied name choices from regenerated settlement IDs.

This overlay corrects generated lore in memory, before author overrides. It never
rewrites generation provenance or pins the released name as an author choice.
A fresh generation retires the overlay; revisions and backups retain it.

The same file holds what an ordinary re-simulation let go: a name, a written
note, a campaign reveal or a scene link keyed to a place the rebuild did not
find (world/name_continuity.carry_author_data). Such a record has no
``restored_cities`` and changes no lore; it is only the review the naming
studio shows, so the author can give each to another place.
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
        if not isinstance(value, dict) or value.get('version') != 1: raise ValueError()
        if not value.get('restored_cities') and (value.get('released_names') or value.get('released_entries')):
            return lore, names      # released by a rebuild: a review, not an overlay
        if (baseline.get('status') != 'verified'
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


def has_transfers(directory):
    """Whether the review holds reviewed name transfers (a lore overlay), not
    only what a rebuild released."""
    from .manifest import read_json
    value = read_json(str(Path(directory)/FILE), {}) or {}
    return isinstance(value, dict) and bool(value.get('restored_cities'))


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


def _review(directory, key):
    path = Path(directory)/FILE
    if path.is_symlink() or not path.is_file(): return []
    try:
        with path.open('rb') as stream: raw = stream.read(LIMIT + 1)
        value = json.loads(raw) if len(raw) <= LIMIT else {}
    except (OSError, ValueError):
        return []
    rows = value.get(key) if isinstance(value, dict) else None
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def _features(directory, summary):
    """Every named feature that is not a settlement, by bucket: id, name, position."""
    from .name_continuity import ID_PATTERNS
    try:
        from .gazetteer import build_gazetteer_index
        entries = build_gazetteer_index(str(directory)).get('entries') or []
    except Exception:  # noqa: BLE001 - a world without a gazetteer offers no targets
        entries = []
    out = {}
    for row in entries:
        bucket, _, ident = str(row.get('id') or '').partition(':')
        if bucket == 'cities' or bucket not in ID_PATTERNS or not ident: continue
        try: lat, lon = float(row['lat']), float(row['lon'])
        except (KeyError, TypeError, ValueError): lat = lon = None
        out.setdefault(bucket, {})[ident] = {'id': ident, 'name': str(row.get('name') or ident),
                                             'lat': lat, 'lon': lon}
    return out


def released_names(directory):
    """Author names let go, and where they are now.

    Adopting a rebuilt copy can release a settlement name that had no
    destination, and an ordinary re-simulation releases a chosen name or
    rename whose place it did not find (world/name_continuity): the place's
    number keeps its generated name and the author's name is recorded here
    and nowhere else. This lists each one with the place it came from, its
    kind, whether anything of that kind carries it again, and the nearest
    places of that kind it could be given to. Nothing here writes; giving a
    name back is an ordinary locked name choice.
    """
    from .manifest import read_json
    from .rebuild_name_review import folded, name
    from .name_continuity import ID_PATTERNS
    import re
    rows = _review(directory, 'released_names')
    if not rows: return []
    summary = read_json(str(Path(directory)/'world_summary.json'), {}) or {}
    places = _settlements(summary)
    features = None
    choices = read_json(str(Path(directory)/'name_choices.json'), {}) or {}
    overrides = read_json(str(Path(directory)/'lore_overrides.json'), {}) or {}
    radius = float(((summary.get('planet') or {}).get('radius_km')) or 6371.0)
    out = []
    for row in rows:
        bucket = str(row.get('bucket') or 'cities')
        label, source = name(row.get('name')), str(row.get('feature_id') or '')
        if not label or bucket not in ID_PATTERNS or not re.fullmatch(ID_PATTERNS[bucket], source): continue
        if bucket == 'cities':
            kind = places
        else:
            if features is None: features = _features(directory, summary)
            kind = features.get(bucket) or {}
        authored = {key.split(':', 1)[1] for key, choice in (choices.get('entities') or {}).items()
                    if key.startswith(f'{bucket}:') and isinstance(choice, dict) and choice.get('locked', True)}
        authored |= set(((overrides.get('renames') or {}).get(bucket) or {}))
        carried = {folded(place['name']): place for place in kind.values()}
        holder = carried.get(folded(label))
        # Released by a rebuild: the place is gone, and whatever holds its
        # number now is another place. Its neighbours are ranked from where
        # it stood; there is nothing to give the name back to.
        rebuilt = row.get('released_by') == 'rebuild'
        origin = None if rebuilt else kind.get(source)
        stood = origin
        if rebuilt and isinstance(row.get('site'), list) and len(row['site']) == 2:
            try: stood = {'id': source, 'lat': float(row['site'][0]), 'lon': float(row['site'][1])}
            except (TypeError, ValueError): stood = None
        nearby = []
        if stood is not None and holder is None and stood.get('lat') is not None:
            ranked = sorted((place for place in kind.values() if place['id'] != source and place.get('lat') is not None),
                            key=lambda place: _km(stood, place, radius))
            nearby = [{'id': place['id'], 'name': place['name'],
                       'km': round(_km(stood, place, radius)),
                       'authored': place['id'] in authored} for place in ranked[:NEARBY]]
        out.append({
            'name': label, 'bucket': bucket, 'released_from': source,
            'released_from_name': origin['name'] if origin else '',
            'released_from_authored': source in authored,
            'released_by': 'rebuild' if rebuilt else 'adoption',
            'held_by': holder['id'] if holder else None,
            'held_by_name': holder['name'] if holder else '',
            'nearby': nearby,
        })
    return out


#: Released canon filed one level down in the overrides: a town's market
#: specialty, the author's arms for a town, and a province's or division's
#: name and description (keyed by its seat with a ``prefix``, province_t3).
NESTED_SECTIONS = ('markets.town_specialties', 'arms.places', 'provinces.edits')


def _nested(overrides, section):
    outer, inner = section.split('.', 1)
    return (overrides.get(outer) or {}).get(inner)


def released_entries(directory):
    """What a re-simulation took off a place it did not find, besides names.

    Written canon (a settlement's history, a realm's motto) is listed with
    its text so the author can give it to another place; a campaign reveal,
    a regional project's feature or a scene link to the vanished place is
    listed so the author knows it was removed. A canon entry now filed under
    some other place, word for word, reads as given back.
    """
    from .manifest import read_json
    from .name_continuity import OVERRIDE_SECTIONS
    rows = _review(directory, 'released_entries')
    if not rows: return []
    overrides = read_json(str(Path(directory)/'lore_overrides.json'), {}) or {}
    sections = dict(OVERRIDE_SECTIONS)
    out = []
    for index, row in enumerate(rows):
        section, bucket = str(row.get('section') or ''), str(row.get('bucket') or '')
        source = str(row.get('feature_id') or '')[:40]
        if not section or not source: continue
        entry = row.get('entry') if isinstance(row.get('entry'), dict) else None
        held_by = None
        if entry is not None and (section in sections or section in NESTED_SECTIONS):
            candidates = (_nested(overrides, section) if section in NESTED_SECTIONS
                          else overrides.get(section))
            for key, current in (candidates if isinstance(candidates, dict) else {}).items():
                if current == entry:
                    held_by = str(key).removeprefix(f'{bucket}:').removeprefix(str(row.get('prefix') or ''))
                    break
        fields = sorted(str(key) for key in (entry or {}) if key != 'field_status')
        words = sum(len(str(value).split()) for value in (entry or {}).values() if isinstance(value, str))
        out.append({'index': index, 'section': section, 'bucket': bucket, 'released_from': source,
                    'released_from_name': str(row.get('name') or ''), 'owner': str(row.get('owner') or ''),
                    'fields': fields, 'words': words, 'entry': entry, 'held_by': held_by,
                    'prefix': str(row.get('prefix') or '')[:12]})
    return out
