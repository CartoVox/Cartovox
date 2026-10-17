"""Reviewed append-only phone captures through the existing vault sync store."""
from __future__ import annotations
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import unicodedata
from . import paths, vault_sync
from .manifest import atomic_write_json
from .map_documents import synchronized

MAX_FILES = 200
MAX_BYTES = 8 * 1024 * 1024
MAX_PAGE = 1024 * 1024
PREFERENCE = '.notes-inbox-location.json'


def folder() -> Path:
    preference = paths.data_root() / PREFERENCE
    if preference.is_symlink(): raise ValueError('Inbox preference cannot be a symbolic link')
    if preference.exists() and preference.stat().st_size > 4096: raise ValueError('Inbox preference is damaged')
    try: record = json.loads(preference.read_text('utf-8')) if preference.exists() else {}
    except (ValueError, UnicodeError) as error: raise ValueError('Inbox preference is damaged') from error
    if not isinstance(record, dict) or record.get('path') is not None and not isinstance(record.get('path'), str):
        raise ValueError('Inbox preference is damaged')
    selected = record.get('path')
    root = Path(selected) if isinstance(selected, str) and selected else paths.data_root() / 'inbox'
    if not root.is_absolute() or root.is_symlink(): raise ValueError('Choose a local regular inbox folder')
    return root


def choose(selected: Path) -> dict:
    """Called only by the native picker; HTTP never accepts a filesystem path."""
    selected = Path(selected).absolute()
    if selected.is_symlink() or not selected.is_dir(): raise ValueError('Choose an existing inbox folder without a symbolic link')
    paths.data_root().mkdir(parents=True, exist_ok=True)
    atomic_write_json(str(paths.data_root()/PREFERENCE), {'path':str(selected)})
    return status()


def create() -> dict:
    root=folder();root.mkdir(parents=True,exist_ok=True)
    return status()


def _inventory():
    root=folder();rows=[];visited=0;total=0
    if not root.exists(): return root,rows
    if not root.is_dir(): raise ValueError('The notes inbox is not a folder')
    for base, folders, files in os.walk(root,followlinks=False):
        if len(Path(base).relative_to(root).parts)>4: raise ValueError('The notes inbox is limited to four nested folders')
        folders[:]=sorted(name for name in folders if not name.startswith('.'))
        for name in folders:
            if (Path(base)/name).is_symlink(): raise ValueError('Inbox subfolders must not be symbolic links')
        visited+=len(folders)+len(files)
        if visited>2000: raise ValueError('Use a dedicated notes inbox with fewer than 2,000 entries')
        for name in sorted(files):
            source=Path(base)/name
            if name.startswith('.') or source.suffix.lower() not in ('.md','.txt'):continue
            if source.is_symlink() or not source.is_file(): raise ValueError('Inbox notes must be local regular files')
            info=source.stat();total+=info.st_size
            if info.st_size>MAX_PAGE or total>MAX_BYTES:raise ValueError('Inbox limits: 1 MiB per note, 8 MiB total')
            relative=source.relative_to(root).as_posix()
            rows.append(dict(path=relative,bytes=info.st_size,modified_ns=info.st_mtime_ns))
            if len(rows)>MAX_FILES:raise ValueError('Review at most 200 inbox notes at a time')
    return root,sorted(rows,key=lambda row:row['path'])


def status() -> dict:
    root,rows=_inventory()
    fingerprint=hashlib.sha256(json.dumps([str(root),rows],sort_keys=True).encode()).hexdigest()
    return dict(path=str(root),exists=root.is_dir(),files=rows,fingerprint=fingerprint,
                note='Markdown/text only. Review before import; source notes are never edited or deleted.')


def _upload(world_dir):
    root,rows=_inventory();files=[];digests=[];total=0
    for row in rows:
        relative=unicodedata.normalize('NFC',row['path'])
        if re.search(r'[\x00-\x1f\x7f<>:"\\|?*]',relative):raise ValueError('An inbox note has an unsupported filename')
        source=root/row['path']
        if source.is_symlink():raise ValueError('Inbox notes must not be symbolic links')
        # O_BINARY: without it Windows opens the descriptor in text mode, turning
        # CRLF into LF and stopping at the first Ctrl+Z.
        descriptor=os.open(source,os.O_RDONLY|getattr(os,'O_BINARY',0)|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_NONBLOCK',0))
        with os.fdopen(descriptor,'rb') as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):raise ValueError('Inbox notes must be regular files')
            raw=stream.read(MAX_PAGE+1)
        total+=len(raw)
        if len(raw)>MAX_PAGE or total>MAX_BYTES:raise ValueError('The inbox grew beyond its reading limits; review it again')
        try: text=raw.decode('utf-8-sig')
        except UnicodeError as error:raise ValueError(f'{relative}: save the note as UTF-8 text') from error
        if any(ord(ch)<32 and ch not in '\n\r\t' for ch in text):raise ValueError(f'{relative}: note contains control characters')
        digest=hashlib.sha256(relative.encode()+b'\x00'+raw).hexdigest()
        stem=re.sub(r'[<>:"\\|?*\x00-\x1f]', '-',Path(relative).stem).strip(' .')[:100] or 'Capture'
        target=f'Notes inbox/{stem} [{digest[:16]}].md'
        files.append(dict(path='Capture/'+target,data=base64.b64encode(text.encode('utf-8')).decode()))
        digests.append((relative,digest))
    if not files:raise ValueError('The inbox has no Markdown or text notes to review')
    identifier=hashlib.sha256(json.dumps([str(root),digests],sort_keys=True).encode()).hexdigest()[:24]
    marker=dict(format=vault_sync.FORMAT,version=vault_sync.VERSION,id=identifier,
                world_id=Path(world_dir).name,pages={},capture='notes-inbox')
    files.append(dict(path='Capture/.cartovox/vault-export.json',data=base64.b64encode(json.dumps(marker).encode()).decode()))
    return dict(files=files,label='Notes inbox')


@synchronized
def preview(world_dir: str) -> dict:
    review=vault_sync.prepare(world_dir,_upload(world_dir))
    review['notes'].append('Inbox captures become your own pages. Changed captures get new identities; edited imported copies can only be kept or copied. Source notes stay untouched.')
    return review


@synchronized
def apply(world_dir: str, body: dict) -> dict:
    upload=_upload(world_dir)
    return vault_sync.apply(world_dir,dict(**upload,token=body.get('token'),decisions=body.get('decisions',{})))
