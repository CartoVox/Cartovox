"""Verified reuse of derived publication products within one installation.

The record is disposable and never exported. A matching input key alone is
insufficient: every promised output must still have its recorded bytes. A
missing/damaged record, renderer change or edited output falls back to drawing.
The pipeline still recomputes its canonical names, lore and simulation inputs.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import platform
from pathlib import Path

import numpy as np

from .manifest import atomic_write_json
from .freshness import stat_stamp
from .read_cache import ReadCache


# Keep digests, not publication bytes. Ordinary writes, replacements and
# restored files change the stamp and must be read again, even with the
# same input key. This cache never grants reuse on a failed or racing read.
_FILE_HASHES = ReadCache(2 * 1024 * 1024, max_entries=8192)


def fingerprint(value):
    """Stable structured hash, including array shape, dtype and exact values."""
    digest = hashlib.sha256()
    def add(item):
        if isinstance(item, np.ndarray):
            digest.update(b'array:')
            add((item.dtype.str, item.shape))
            digest.update(memoryview(np.ascontiguousarray(item)).cast('B'))
        elif dataclasses.is_dataclass(item):
            add(dataclasses.asdict(item))
        elif isinstance(item, dict):
            digest.update(b'{')
            for key in sorted(item):
                add(key); add(item[key])
            digest.update(b'}')
        elif isinstance(item, (tuple, list)):
            digest.update(b'[')
            for element in item: add(element)
            digest.update(b']')
        elif isinstance(item, np.generic):
            add(item.item())
        else:
            digest.update(json.dumps(item, sort_keys=True, ensure_ascii=False,
                                     allow_nan=True).encode() + b'\0')
    add(value)
    return digest.hexdigest()


def file_hash(path):
    key = os.path.abspath(path)
    stamp = stat_stamp(key)
    if stamp[0] in ('missing', 'unreadable'):
        return None
    held = _FILE_HASHES.get(key)
    if held is not None and held[0] == stamp:
        return held[1]
    try:
        with open(key, 'rb') as handle:
            opened = os.fstat(handle.fileno())
            opened_stamp = (opened.st_size, opened.st_mtime_ns, opened.st_ctime_ns, opened.st_ino)
            if opened_stamp != stamp:
                return None
            digest = hashlib.file_digest(handle, 'sha256').hexdigest()
            closed = os.fstat(handle.fileno())
            closed_stamp = (closed.st_size, closed.st_mtime_ns, closed.st_ctime_ns, closed.st_ino)
        if closed_stamp != stamp or stat_stamp(key) != stamp:
            return None
        _FILE_HASHES.put(key, (stamp, digest))
        return digest
    except OSError:
        return None


def renderer_identity():
    # A source checkout: any world-code change invalidates publication reuse.
    # An installed build: a new generator or story epoch or release line does
    # (world/build_stamp.py story_epoch). Source bytes are process-cached
    # inside _code_fingerprint, while mutable backend/native policy must be
    # checked on every product key.
    from . import stage_checkpoint
    import PIL
    import matplotlib
    return (stage_checkpoint._code_fingerprint(), platform.system(),
            PIL.__version__, matplotlib.__version__)


class PublicationReuse:
    def __init__(self, world_dir, *, name='products', log=None):
        self.root = Path(world_dir)
        self.path = self.root / '.stage-cache' / (name + '.json')
        self.log = log or (lambda _message: None)
        self.next = {}
        try:
            record = json.loads(self.path.read_text(encoding='utf-8'))
            self.old = record.get('products', {}) if record.get('schema') == 1 else {}
            if not isinstance(self.old, dict): self.old = {}
        except (OSError, ValueError, AttributeError):
            self.old = {}

    def key(self, inputs):
        return fingerprint((renderer_identity(), inputs))

    def _path(self, relative):
        # Records cannot bless or write files outside this world.
        path = (self.root / relative).resolve()
        if not path.is_relative_to(self.root.resolve()):
            raise ValueError('Publication product is outside its world')
        return path

    def can_keep(self, product, key, files):
        row = self.old.get(product)
        reason = 'no saved product record'
        if isinstance(row, dict) and isinstance(row.get('files'), dict):
            if row.get('key') != key:
                reason = 'its inputs or renderer changed'
            elif set(row.get('files', {})) != set(files):
                reason = 'its output set changed'
            elif all(row['files'][name] and file_hash(self._path(name)) == row['files'][name] for name in files):
                self.next[product] = row
                self.log(f'  kept {product}: inputs and saved output bytes are unchanged')
                return True
            else:
                reason = 'a saved output is missing or changed'
        # A first build has no record to compare with: every product is drawn,
        # and saying so once per product only buries the log's real steps.
        if self.old:
            self.log(f'  drawing {product}: {reason}')
        return False

    def record(self, product, key, files):
        hashes = {name:file_hash(self._path(name)) for name in files}
        if hashes and all(hashes.values()):
            self.next[product] = {'key':key, 'files':hashes}

    def save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_json(str(self.path), {'schema':1, 'products':self.next})
        except OSError as exc:
            self.log(f'  publication reuse was not recorded: {exc}')


def ground_inputs(ctx, sim):
    """The ground's signed dependency closure and realised frame.

    Only a successfully resumed simulation/ground may keep these products.
    The final seam is explicit: the initial generation has no previous frame.
    People-only settings are excluded, so a route edit leaves geological maps.
    """
    from . import stage_checkpoint
    components = stage_checkpoint.terrain_inputs(ctx)
    components.pop('frame', None)
    cfg = dataclasses.asdict(ctx.cfg)
    for field in stage_checkpoint.CIVILISATION_FIELDS | {'out_dir'}:
        cfg.pop(field, None)
    return {'ground':components, 'render_config':cfg, 'seam':sim.frame_record.get('seam_shift_cells', 0)}
