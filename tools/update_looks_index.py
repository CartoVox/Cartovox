"""Build the browser's look catalogue manifest without directory listings."""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / 'web' / 'looks'


def manifest():
    result = {}
    for group in ('looks', 'cultures', 'moods'):
        folder = ROOT if group == 'looks' else ROOT / group
        rows = []
        for path in folder.glob('*.json'):
            if path.name in ('index.json', '_formulas.json'):
                continue
            item = json.loads(path.read_text(encoding='utf-8'))
            if item['id'] != path.stem:
                raise ValueError(path)
            rows.append((item.get('order', 0), path.stem))
        result[group] = [name for _, name in sorted(rows)]
    return json.dumps(result, indent=2) + '\n'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    path = ROOT / 'index.json'
    if parser.parse_args().check:
        if path.read_text(encoding='utf-8') != manifest():
            raise SystemExit('Run python tools/update_looks_index.py')
    else:
        path.write_text(manifest(), encoding='utf-8')
