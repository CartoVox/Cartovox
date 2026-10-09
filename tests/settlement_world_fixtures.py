"""Explicit local terrain for settlement tests; shared ports stay coastal."""
import json
import numpy as np


def inland_site(world, site='C1', *, keep_port=False):
    summary_path = world / 'world_summary.json'
    summary = json.loads(summary_path.read_text())
    group = 'cradles' if site.startswith('C') else 'secondary_centres'
    town = summary[group][int(site[1:]) - 1]
    row, col = town['row'], town['col']
    if not keep_port:
        town.update(port=False, kind='inland capital')
        summary_path.write_text(json.dumps(summary))
    path = world / 'world_data.npz'
    with np.load(path, allow_pickle=False) as saved:
        fields = {key: saved[key].copy() for key in saved.files}
    window = (slice(row - 4, row + 5), slice(col - 4, col + 5))
    fields['land'][window] = True
    fields['elevation'][window] = 260.
    fields['lake'][window] = False
    fields['is_river'][window] = False
    np.savez_compressed(path, **fields)
    return row, col


def south_coast(world):
    """Straight zero contour ~26 km south, without the shared western inlet."""
    row, col = inland_site(world, keep_port=True)
    path = world / 'world_data.npz'
    with np.load(path, allow_pickle=False) as saved:
        fields = {key: saved[key].copy() for key in saved.files}
    fields['elevation'][row, col - 1:col + 2] = 10.
    fields['land'][row + 1, col - 1:col + 2] = False
    fields['elevation'][row + 1, col - 1:col + 2] = -297.
    np.savez_compressed(path, **fields)
