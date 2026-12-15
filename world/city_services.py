"""The services supplied by the buildings on a saved plan, independent of its target."""
from pathlib import Path

import numpy as np

from . import city_document as cities
from .city_uses import validate_columns


def _premises(folder, district, groups):
    raw = cities._gunzip(cities.read_chunk(folder, district['id']), cities.MAX_RAW_CHUNK_BYTES, 'City chunk')
    arrays = {}
    head = cities.check_chunk(raw, district, read_columns=arrays)
    enums = head['enums']
    validate_columns(head['counts']['buildings'], ((k, dtype, arrays[k]) for k, dtype, _ in head['arrays']), enums)
    if 'buildings.anchor' not in arrays or 'buildings.use' not in arrays:
        return
    # Iterate only the service premises. Keep exactly the order in
    # web/city-services.js, including the feature tie-break on 2 m cells.
    for group, code in [('inns', 'inn'), ('smiths', 'smith'), ('temples', 'temple'),
                        ('guilds', 'guildhall'), ('shrines', 'shrine'), ('healers', 'hospital')]:
        key = 'buildings.trade' if code == 'smith' else 'buildings.use'
        if key not in arrays or code not in enums[key]:
            continue
        for i in np.flatnonzero(arrays[key] == enums[key].index(code)):
            feature = f"{district['id']}:building:{arrays['buildings.serial'][i]}"
            groups[group].append((int(arrays['buildings.anchor'][i]), feature))


def services(folder: Path) -> dict:
    """Attach addresses at read time. Never mutate a roster or copy a name into world lore."""
    saved = cities.read(folder)
    header, names = saved['document'], saved['names']['names']
    groups = {key: [] for key in ('inns', 'smiths', 'temples', 'guilds', 'shrines', 'healers')}
    for district in header['plan']['districts']:
        if district['counts']['buildings']:
            _premises(folder, district, groups)
    roster = (header['recipe'].get('worldContext') or {}).get('town_roster') or {}
    signs = {'inns': roster.get('inns', []), 'smiths': roster.get('smithies', []), 'guilds': roster.get('guilds', []),
             'temples': next((r.get('names', []) for r in roster.get('services', []) if r.get('kind') == 'temples'), [])}
    out = {'name': header['name'], 'services': []}
    for group, rows in groups.items():
        out['services'].append({'kind': group, 'count': len(rows)})
        entries = []
        for i, (anchor, feature) in enumerate(sorted(rows)):
            name = names.get(f'{feature}:sign') if group == 'inns' else None
            sign = signs[group][i] if i < len(signs.get(group, [])) else {}
            if isinstance(sign, str):
                sign = {'name': sign}
            entries.append({'building': f"{header['id']}:{anchor:08x}", 'feature': feature,
                            'name': name or names.get(feature) or sign.get('name', ''),
                            'keeper': names.get(f'{feature}:keeper') or sign.get('keeper', '')})
        out['smithies' if group == 'smiths' else group] = entries
    return out
