"""Recognize visible sync copies; retain both editions before any resolution."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import time
from .document_lock import document_lock
from .storage import CACHE_DIRS
from .windows_safe import publish_new, remove_tree, rename_path

PRESERVED = '.sync-preserved'
MAX_SCAN = 20000
MAX_ROWS = 200
MAX_TEXT = 512 * 1024
SKIP = {PRESERVED, 'revisions', 'snapshots', 'exports', 'renders', 'projection_sources', 'styles', 'previews',
        '.migration-backup'} | set(CACHE_DIRS)


class SyncConflict(RuntimeError):
    """A changed edition or unresolved conflict must not be overwritten."""


def _root(directory):
    root = Path(directory).absolute()
    if root.is_symlink() or not root.is_dir(): raise ValueError('Choose a saved project directory')
    return root


def _path(root, relative):
    if not isinstance(relative, str) or not relative or '\\' in relative or relative.startswith('/'):
        raise ValueError('Invalid sync edition path')
    path = root
    for part in relative.split('/'):
        if part in ('','..','.'): raise ValueError('Invalid sync edition path')
        path /= part
        if path.is_symlink(): raise ValueError('Sync editions must not be symbolic links')
    if not path.is_file(): raise ValueError('Sync edition is not a local regular file')
    return path


def canonical_name(name, known=None):
    match = re.fullmatch(r'(.*?)\s*\([^)]*conflicted copy[^)]*\)(\.[^.]+)', name, re.I)
    if match: return match[1].rstrip() + match[2], 'Dropbox'
    match = re.fullmatch(r'(.*?)\.sync-conflict-[^.]+(\.[^.]+)', name, re.I)
    if match: return match[1] + match[2], 'Syncthing'
    match = re.fullmatch(r'(.*?) [2-9][0-9]*(\.[^.]+)', name)
    if match and match[1]+match[2] in (known or set()): return match[1]+match[2], 'iCloud numbered edition'
    if name.startswith('.') and name.endswith('.icloud'): return name[1:-7], 'iCloud download placeholder'
    return None


def scan(directory):
    from .manifest import AUTHORITATIVE_FILES
    root = _root(directory); rows = []; count = 0
    known = set(AUTHORITATIVE_FILES) | {'world.json', 'world_data.npz', 'chronicle.json'}
    for base, folders, files in os.walk(root, followlinks=False):
        folders[:] = sorted(name for name in folders if name not in SKIP and not name.startswith('.tmp') and not (Path(base)/name).is_symlink())
        for name in sorted(files):
            count += 1
            if count > MAX_SCAN: raise ValueError('Sync scan exceeds 20,000 files; review the project folder before editing')
            found = canonical_name(name, known if Path(base)==root else None)
            if not found: continue
            canonical, provider = found
            path = Path(base)/name; original = Path(base)/canonical
            relative = path.relative_to(root).as_posix()
            if path.is_symlink() or original.is_symlink():
                rows.append(dict(id=relative, provider=provider, canonical=original.relative_to(root).as_posix(), error='Symbolic-link editions require local folder repair.'))
            else:
                info = path.stat()
                rows.append(dict(id=relative, provider=provider, canonical=original.relative_to(root).as_posix(), bytes=info.st_size,
                                 modified_ns=info.st_mtime_ns, placeholder=provider.endswith('placeholder'), canonical_exists=original.is_file()))
            if len(rows)>MAX_ROWS: raise ValueError('More than 200 sync editions; resolve a smaller project folder first')
    return dict(conflicts=rows, checked_files=count, writable=not rows,
        note='Visible file copies only. Hidden iCloud document versions require macOS resolution. A cloud folder cannot coordinate offline writers; edit on one device and finish syncing before switching.')


def _digest(path):
    value=hashlib.sha256()
    with path.open('rb') as stream:
        while chunk:=stream.read(1024*1024):value.update(chunk)
    return value.hexdigest()


def preview(directory, identifier):
    root=_root(directory)
    row=next((item for item in scan(root)['conflicts'] if item['id']==identifier),None)
    if row is None or row.get('error'): raise ValueError('Choose a recognized local conflict edition')
    if row.get('placeholder'): raise ValueError('Download the iCloud edition in Finder before resolving it')
    incoming=_path(root,identifier); current=_path(root,row['canonical']) if row['canonical_exists'] else None
    hashes={'incoming':_digest(incoming), 'current':_digest(current) if current else None}
    token=hashlib.sha256(json.dumps([identifier,row['canonical'],hashes],sort_keys=True).encode()).hexdigest()
    editions={}
    for label,path in (('current',current),('incoming',incoming)):
        text=None
        if path and path.stat().st_size<=MAX_TEXT and path.suffix.lower() in ('.md','.markdown','.txt','.json'):
            try:text=path.read_text('utf-8')
            except UnicodeError:pass
        editions[label]=dict(sha256=hashes[label],text=text,bytes=path.stat().st_size if path else 0)
    managed = any(part.casefold() in {'novels', 'imported lore', 'writing', 'map_documents'} for part in Path(row['canonical']).parts)
    allow_incoming=bool(current and not managed and current.suffix.lower() in ('.md','.markdown','.txt') and editions['incoming']['text'] is not None)
    return dict(**row,token=token,editions=editions,choices=['keep-current']+(['use-incoming'] if allow_incoming else []),
        note='Both editions are retained in project recovery. JSON, simulation files, book chapters and imported records need their own editors. Copy reviewed text there to preserve their history; this panel replaces only plain note files.')


def _publish_copy(source, destination):
    """Publish exclusively from an independent inode, retaining the recovery copy."""
    fd, temporary = tempfile.mkstemp(prefix='.tmp-sync-page-', dir=destination.parent)
    try:
        with os.fdopen(fd, 'wb') as output, source.open('rb') as incoming:
            shutil.copyfileobj(incoming, output)
            output.flush()
            os.fsync(output.fileno())
        publish_new(temporary, destination)
    finally:
        if os.path.exists(temporary): os.unlink(temporary)


def resolve(directory, identifier, token, choice):
    root=_root(directory)
    with document_lock(root):
        review=preview(root,identifier)
        if review['token']!=token: raise SyncConflict('These editions changed. Review them again before resolving.')
        if choice not in review['choices']: raise ValueError('Choose an available reviewed resolution')
        incoming=_path(root,identifier); current=_path(root,review['canonical']) if review['canonical_exists'] else None
        recovery=root/PRESERVED
        if recovery.is_symlink():raise ValueError('Sync recovery must stay inside the project')
        needed = incoming.stat().st_size * (2 if choice=='use-incoming' else 1) + (current.stat().st_size if current else 0) + 1024*1024
        if shutil.disk_usage(root).free < needed: raise ValueError('Not enough free space to preserve both sync editions')
        recovery.mkdir(exist_ok=True)
        target=recovery/(str(time.time_ns())+'-'+token[:12])
        staged=Path(tempfile.mkdtemp(prefix='.tmp-sync-',dir=root))
        try:
            shutil.copyfile(incoming,staged/('incoming'+incoming.suffix))
            if current:shutil.copyfile(current,staged/('current'+current.suffix))
            (staged/'resolution.json').write_text(json.dumps(dict(id=identifier,canonical=review['canonical'],choice=choice,hashes={k:v['sha256'] for k,v in review['editions'].items()}),indent=2)+'\n', encoding='utf-8')
            # Recheck after copying: a sync client does not participate in our OS mutex.
            latest=preview(root,identifier)
            if latest['token']!=token:raise SyncConflict('A sync client changed an edition during preservation. Review again.')
            rename_path(staged,target)
            # Move, never unlink, the actual incoming incarnation. Even a last-
            # moment sync replacement therefore remains in recovery.
            actual_incoming=target/('source-edition'+incoming.suffix)
            rename_path(incoming,actual_incoming)
            if _digest(actual_incoming)!=review['editions']['incoming']['sha256']:
                try:_publish_copy(actual_incoming,incoming)
                except FileExistsError:pass
                raise SyncConflict('The incoming edition changed during resolution; all editions were retained in recovery.')
            if choice=='use-incoming':
                captured=target/('canonical-at-resolution'+current.suffix)
                rename_path(current,captured)
                if _digest(captured)!=review['editions']['current']['sha256']:
                    # Restore only if the sync client has not published another edition.
                    try:_publish_copy(captured,current)
                    except FileExistsError:pass
                    raise SyncConflict('The current edition changed during resolution; all editions were retained in recovery.')
                try:
                    # Exclusive publication cannot overwrite an arriving sync edition.
                    _publish_copy(target/('incoming'+incoming.suffix), current)
                except FileExistsError as error:
                    raise SyncConflict('A sync edition arrived during publication; both copies remain in recovery.') from error
                except OSError:
                    # A failed publication must leave the prior canonical text available.
                    try: _publish_copy(captured, current)
                    except FileExistsError: pass
                    raise

        finally:
            if staged.exists():remove_tree(staged)
        return dict(resolved=identifier,recovery=target.relative_to(root).as_posix(),**scan(root))
