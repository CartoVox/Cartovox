"""Compare complete saved publications, excluding declared run bookkeeping.

Unlike the small-edit timing collector, unknown files are included. Archives
are compared member by member so ZIP timestamps/compression are immaterial;
all other binary outputs (including maps) must agree byte for byte. Always
verify each publication's raw-file completion record independently as well.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import zipfile

from scripts.benchmark_small_edits import stable

# Disposable acceleration state and historical revisions are not delivered
# current outputs. Generated Compendium pages and handbooks ARE included.
EXCLUDED_FOLDERS = frozenset({
    '.stage-cache', '.export-cache', '.deposits-cache', '.geosites-cache',
    '.kept-answers', 'snapshots', 'revisions',
})
# Normal desktop opens and jobs leave the current editor lease and the job
# runner's recovery state beside the world. Other files remain in scope.
RUN_BOOKKEEPING = frozenset({'.cartovox-edit-session.json', '.atlas-jobs/checkpoint.json'})


def canonical_json(value, name):
    # The standalone provenance has the same solve-timing bookkeeping as
    # the copy nested in world_summary.json. Preserve all scientific values.
    value = stable(value, ('moisture_provenance',) if name == 'moisture_provenance.json' else ())
    if name == 'publication_state.json' and isinstance(value, dict):
        # Raw digests are checked by publication.verify, not dropped silently:
        # timed JSON and ZIP timestamps necessarily give different raw hashes.
        value = {key: item for key, item in value.items()
                 if key not in {'build_id', 'started_at', 'completed_at', 'previous'}}
        if isinstance(value.get('files'), dict):
            value['files'] = sorted(value['files'])
    return value


def fingerprints(root: Path):
    result = {}
    for path in sorted(root.rglob('*')):
        relative = path.relative_to(root)
        if relative.parts[0] in EXCLUDED_FOLDERS or not path.is_file():
            continue
        name = relative.as_posix()
        if name in RUN_BOOKKEEPING:
            continue
        if path.suffix in {'.npz', '.zip'}:
            with zipfile.ZipFile(path) as archive:
                members = archive.infolist()
                result[name + '::@members'] = hashlib.sha256(json.dumps(
                    [member.filename for member in members]).encode('utf-8')).hexdigest()
                for index, member in enumerate(members):
                    # Keep duplicate member names distinct, too.
                    result[name + f'::{index}:' + member.filename] = hashlib.sha256(
                        archive.read(member)).hexdigest()
        else:
            data = path.read_bytes()
            if path.suffix in {'.json', '.geojson'}:
                data = json.dumps(canonical_json(json.loads(data), name),
                                  sort_keys=True, ensure_ascii=False).encode('utf-8')
            result[name] = hashlib.sha256(data).hexdigest()
    return result


def differences(first, second):
    return {name: {'before': first.get(name), 'after': second.get(name)}
            for name in sorted(first.keys() | second.keys()) if first.get(name) != second.get(name)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('world', type=Path)
    parser.add_argument('--compare', type=Path, help='earlier fingerprint JSON')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    from world.publication import verify
    verification = verify(args.world)
    if not verification.get('verified'):
        raise RuntimeError(f'Incomplete or changed publication: {verification}')
    result = fingerprints(args.world)
    if args.output:
        args.output.write_text(json.dumps(result, indent=2) + '\n')
    if args.compare:
        diff = differences(json.loads(args.compare.read_text()), result)
        print(json.dumps({'entries': len(result), 'differences': diff}, indent=2))
        raise SystemExit(bool(diff))
    print(f'{len(result)} entries; completed publication verified')


if __name__ == '__main__':
    main()
