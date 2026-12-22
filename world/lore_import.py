"""Reviewed, additive lore pages in the existing author-owned Compendium vault.

An import publishes one directory by rename. Original bytes and the review report
travel with that directory. Removing a batch moves it outside the visible vault;
restoring it never overwrites another folder. The document lock also covers backups.
"""
from __future__ import annotations
import base64
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import re
import tempfile
import time
from xml.etree import ElementTree
from .map_documents import synchronized
from .windows_safe import atomic_write_bytes, remove_tree, rename_path, windows_refuses_name

MAX_FILES = 50
#: Why an attachment called ``con.png`` or ``aux.pdf`` is refused: Windows
#: reads the name as a device, and pages embed the file by that name.
WINDOWS_NAME = 'Windows cannot keep a file by this name; rename the file and choose it again'
MAX_BYTES = 2 * 1024 * 1024
MAX_FILE_BYTES = 512 * 1024
#: Room for a whole Azgaar map in one batch: its states, cultures, religions,
#: markers and provinces are one file the author cannot split, and an ordinary
#: map has 200-400 of them.
MAX_PAGES = 600
#: Links and attachment names read from one page.
MAX_TARGETS = 2000
MAX_ALIASES = 30
MAX_BATCHES = 100
MAX_STORE = 256 * 1024 * 1024
#: Images a batch may carry for its pages' embeds (``![[map.png]]``). Stored
#: beside the pages under ``attachments/``, so they travel with the Obsidian
#: vault, which resolves an embed by its file name anywhere in the vault.
#: Checked by their own signature, not their extension.
ATTACHMENT_SIGNATURES = {'.png': (b'\x89PNG\r\n\x1a\n',), '.jpg': (b'\xff\xd8\xff',),
                         '.jpeg': (b'\xff\xd8\xff',), '.gif': (b'GIF87a', b'GIF89a'),
                         '.webp': (b'RIFF',)}
MAX_ATTACHMENT_BYTES = 8 * 1024 * 1024
MAX_ATTACHMENTS_BYTES = 16 * 1024 * 1024
ATTACHMENTS = 'attachments'
#: Other files a record may carry -- a PDF of the old campaign notes, a
#: letter, a recording -- kept beside the pages and offered for download,
#: never opened or read by CartoVox. Each is checked by its own signature
#: (None: plain UTF-8 text, or an MPEG-4 box), so a page cannot slip in as
#: one and be served back from the app. Nothing that a browser would run
#: (HTML, SVG, scripts) is on the list.
FILE_SIGNATURES = {'.pdf': (b'%PDF-',), '.txt': None, '.rtf': (b'{\\rtf',),
                   '.docx': (b'PK\x03\x04',), '.odt': (b'PK\x03\x04',), '.epub': (b'PK\x03\x04',),
                   '.xlsx': (b'PK\x03\x04',), '.ods': (b'PK\x03\x04',),
                   '.mp3': (b'ID3', b'\xff\xfb', b'\xff\xf3', b'\xff\xf2'), '.ogg': (b'OggS',),
                   '.wav': (b'RIFF',), '.m4a': None}
#: Files attached to a batch's records after its import, in all.
MAX_BATCH_ATTACHMENTS_BYTES = 32 * 1024 * 1024
ATTACHMENT_STATE = 'attachments.json'
#: Spreadsheets read as CSV (world/lore_sheets.py): a tab-separated file,
#: and every sheet of an Excel or OpenDocument workbook.
SHEET_EXTENSIONS = ('.tsv', '.xlsx', '.ods')
EMBED_RE = re.compile(r'!\[\[([^\]|#\n]+)(?:[|#][^\]\n]*)?\]\]|!\[[^\]\n]*\]\(<?([^)>\s]+)>?\)')
ACTIVE = 'codex/Imported lore'
TRASH = 'writing_imports/lore-trash'

class Conflict(ValueError):
    pass

def digest(value):
    return hashlib.sha256(value).hexdigest()

def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')

def safe_folder(root, relative):
    root = Path(root).resolve()
    current = root
    for part in Path(relative).parts:
        if part in ('.', '..') or Path(part).is_absolute():
            raise ValueError('Invalid import path')
        current = current / part
        if current.is_symlink():
            raise ValueError('Lore import folders must not be symbolic links')
    return current

def batch_folder(root, identifier, trash=False):
    if not isinstance(identifier, str) or not re.fullmatch(r'lore-[a-f0-9]{32}', identifier):
        raise ValueError('Invalid lore import ID')
    return safe_folder(root, f'{TRASH if trash else ACTIVE}/{identifier}')

def tree_files(folder):
    if not folder.is_dir():
        raise ValueError('Import batch is missing; refresh the list')
    result = []
    total = 0
    for base, directories, files in os.walk(folder):
        for name in directories + files:
            if (Path(base) / name).is_symlink():
                raise ValueError('Import batch contains a symbolic link')
        for name in files:
            path = Path(base) / name
            total += path.stat().st_size
            if total > MAX_STORE or len(result) >= 1000:
                raise ValueError('Import batch exceeds its storage limits')
            result.append((path.relative_to(folder).as_posix(), path))
    return sorted(result)

def revision(folder):
    return digest(encoded([(name, digest(path.read_bytes())) for name, path in tree_files(folder)]))

def report_at(folder, records=True):
    """The batch's review report, with the author's later record edits laid
    over it (world/lore_records.py) unless ``records`` is False."""
    path = folder / '.import' / 'report.json'
    if path.stat().st_size > 4 * MAX_BYTES:
        raise ValueError('Import report exceeds its size limit')
    report = json.loads(path.read_text('utf-8'))
    if not isinstance(report,dict) or report.get('format') != 'atlas-lore-import' or report.get('version') != 1:
        raise ValueError('Unsupported lore import report')
    if not isinstance(report.get('pages'),list) or len(report['pages'])>MAX_PAGES or not isinstance(report.get('files'),list):
        raise ValueError('Invalid import report')
    if any(not isinstance(page, dict) or page.get('entity_type', 'note') not in ENTITY_TYPES for page in report['pages']):
        raise ValueError('Unsupported saved lore record type')
    if records:
        from .lore_records import overlay
        report = overlay(folder, report)
    return report

def existing_names(root):
    """Every name a wiki link may already mean: page titles and imported aliases.

    Titles come from the vault's files. Aliases come from the saved reports of
    imported batches (not trash): a page imported as "Ashford" with the alias
    "the Ford" answers `[[the Ford]]` in a later import too.
    """
    from .manuscript import list_link_targets
    safe_folder(root, 'codex')
    targets = list_link_targets(str(root))
    names = {}
    for row in targets['targets']:
        names.setdefault(row['title'].casefold(), []).append(row['path'])
    for alias, path in alias_registry(root):
        paths = names.setdefault(alias.casefold(), [])
        if path not in paths:
            paths.append(path)
    return names, targets['truncated']


def alias_registry(root):
    """(alias, page path) for every alias of every imported page still in use."""
    folder = safe_folder(root, ACTIVE)
    if not folder.exists():
        return []
    rows = []
    for path in sorted(folder.iterdir()):
        if not re.fullmatch(r'lore-[a-f0-9]{32}', path.name):
            continue
        try:
            report = report_at(path)
        except (OSError, ValueError, KeyError):
            continue
        selected = set(report.get('selected') or [])
        for page in report['pages']:
            if page.get('id') not in selected or page.get('error'):
                continue
            for alias in page.get('aliases') or []:
                if isinstance(alias, str) and alias.strip():
                    rows.append((alias.strip(), f"{ACTIVE}/{path.name}/{page['file']}"))
    return rows


def alias_index(root):
    """What a wiki link in the in-app Compendium may mean among the imported pages.

    Every imported page's title and aliases, by the name as a link writes it
    (casefolded), with the page it opens and the world's entry the page was
    merged with (world/lore_merges.py), which is opened instead. A name two
    pages share is marked ambiguous rather than guessed. A record merged into
    another is left out: the one kept carries its names.
    """
    from .lore_merges import _read as read_merges
    merges = read_merges(root)['merges']
    folder = safe_folder(root, ACTIVE)
    names = {}
    if not folder.exists():
        return dict(aliases=names)
    for path in sorted(folder.iterdir()):
        if not re.fullmatch(r'lore-[a-f0-9]{32}', path.name):
            continue
        try:
            report = report_at(path)
        except (OSError, ValueError, KeyError):
            continue
        selected = set(report.get('selected') or [])
        for page in report['pages']:
            if page.get('id') not in selected or page.get('error') or page.get('merged_into'):
                continue
            entity = (merges.get(f"{path.name}:{page['id']}") or {}).get('entity')
            row = dict(title=str(page.get('title') or ''), batch=path.name, page=page['id'], entity=entity)
            for name in dict.fromkeys([page.get('title'), *(page.get('aliases') or [])]):
                if not isinstance(name, str) or not name.strip():
                    continue
                key = ' '.join(name.split()).casefold()
                seen = names.get(key)
                if seen is None:
                    names[key] = dict(row, name=name.strip())
                elif (seen['batch'], seen['page']) != (row['batch'], row['page']):
                    seen['ambiguous'] = True
            if len(names) >= 20000:
                return dict(aliases=names, truncated=True)
    return dict(aliases=names)


#: Front matter keys an import acts on. Everything else is kept, as text, in
#: the page's "Additional fields" -- the same as a CSV's extra columns.
FRONT_TITLE = ('title', 'name')
FRONT_ALIASES = ('aliases', 'alias')
FRONT_KIND = ('kind', 'type', 'category')
FRONT_LAT = ('latitude', 'lat')
FRONT_LON = ('longitude', 'lon', 'lng')
FRONT_POINT = ('location', 'coordinates', 'coords')


def _scalar(value):
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in '"\'':
        return value[1:-1]
    return value


def front_matter(text):
    """A leading YAML front matter block, read as plain keys, scalars and lists.

    Note apps (Obsidian, Logseq, static-site tools) write a small, regular
    subset: `key: value`, `key: [a, b]` and `key:` followed by `- item` lines.
    That subset is read; anything else (nested maps, multi-line strings) is
    kept verbatim as text rather than guessed at. Returns (fields, body); a
    page without front matter comes back unchanged with no fields.
    """
    match = re.match(r'\A\ufeff?---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)', text, re.S)
    if not match:
        return {}, text
    fields, key = {}, None
    for raw in match.group(1).splitlines():
        if not raw.strip() or raw.lstrip().startswith('#'):
            continue
        item = re.match(r'^\s+-\s*(.*)$', raw)
        if item and key is not None:
            current = fields.get(key)
            if not isinstance(current, list):
                current = [] if current in ('', None) else [str(current)]
            current.append(_scalar(item.group(1)))
            fields[key] = current
            continue
        pair = re.match(r'^([A-Za-z0-9_][A-Za-z0-9_ .-]{0,59}):(?:\s+(.*))?$', raw)
        if not pair:
            if key is not None and isinstance(fields.get(key), str):
                fields[key] = (fields[key] + ' ' + raw.strip()).strip()
            continue
        key, value = pair.group(1).strip(), (pair.group(2) or '').strip()
        if value.startswith('[') and value.endswith(']'):
            fields[key] = [_scalar(part) for part in value[1:-1].split(',') if part.strip()]
        else:
            fields[key] = _scalar(value)
        if len(fields) > 60:
            break
    return fields, text[match.end():]


def _first(fields, keys):
    for key in fields:
        if key.casefold() in keys:
            return key, fields[key]
    return None, None


def _front_page(name, text):
    """Title, kind, aliases, coordinates and extra fields from a Markdown page."""
    fields, body = front_matter(text)
    used = set()
    key, title = _first(fields, FRONT_TITLE)
    if key and isinstance(title, str) and title.strip():
        used.add(key)
    else:
        heading = re.search(r'^# +(.+?)\s*#*\s*$', body, re.M)
        title = heading.group(1).strip() if heading else Path(name).stem
    key, raw_aliases = _first(fields, FRONT_ALIASES)
    aliases = []
    if key:
        used.add(key)
        values = raw_aliases if isinstance(raw_aliases, list) else str(raw_aliases).split(',')
        aliases = list(dict.fromkeys(str(value).strip() for value in values if str(value).strip()))
    key, kind = _first(fields, FRONT_KIND)
    if key and isinstance(kind, str) and kind.strip():
        used.add(key)
        kind = kind.strip()
    else:
        kind = 'note'
    coordinates = {'latitude': '', 'longitude': ''}
    lat_key, lat = _first(fields, FRONT_LAT)
    lon_key, lon = _first(fields, FRONT_LON)
    point_key, point = _first(fields, FRONT_POINT)
    if lat_key and lon_key:
        coordinates = {'latitude': str(lat), 'longitude': str(lon)}
        used.update((lat_key, lon_key))
    elif point_key and isinstance(point, list) and len(point) == 2:
        coordinates = {'latitude': str(point[0]), 'longitude': str(point[1])}
        used.add(point_key)
    extra = {key: value for key, value in fields.items() if key not in used}
    return dict(title=title, kind=kind, aliases=aliases, body=body, fields=fields,
                extra=extra, coordinates=coordinates)

def decode_files(files, source_app=None):
    if source_app:
        from .lore_adapters import decode
        return decode(files, source_app)
    if not isinstance(files, list) or not 1 <= len(files) <= MAX_FILES:
        raise ValueError('Choose 1–50 CSV, Markdown or exported lore record files')
    result, total, attachments = [], 0, 0
    for item in files:
        if not isinstance(item, dict) or set(item) != {'name', 'data'}:
            raise ValueError('Invalid source file')
        name = item['name']
        if not isinstance(name, str) or not name.strip() or len(name) > 180 or '/' in name or '\\' in name or re.search(r'[\x00-\x1f\x7f]', name):
            raise ValueError('Use a plain source filename up to 180 characters')
        extension = Path(name).suffix.lower()
        if (extension in ATTACHMENT_SIGNATURES or extension in FILE_SIGNATURES) and windows_refuses_name(name):
            # Kept under its own name, which its pages embed it by.
            raise ValueError(f'{name}: {WINDOWS_NAME}')
        data = item['data']
        if extension in ATTACHMENT_SIGNATURES:
            if not isinstance(data, str) or len(data) > 4 * ((MAX_ATTACHMENT_BYTES + 2) // 3):
                raise ValueError(f'{name}: an image attachment is at most 8 MiB')
            try:
                raw = base64.b64decode(data, validate=True)
            except ValueError as error:
                raise ValueError(f'{name}: not valid file data') from error
            if not raw.startswith(ATTACHMENT_SIGNATURES[extension]):
                raise ValueError(f'{name}: the file is not the image its name says')
            attachments += len(raw)
            if len(raw) > MAX_ATTACHMENT_BYTES or attachments > MAX_ATTACHMENTS_BYTES:
                raise ValueError('Image attachments are at most 8 MiB each and 16 MiB per batch')
            result.append(dict(name=name, data=data, raw=raw, text='', extension=extension,
                               attachment=True))
            continue
        if extension in SHEET_EXTENSIONS:
            # A spreadsheet is read as the CSV it holds, so the column mapper
            # works on it unchanged; the original bytes are what is kept.
            if not isinstance(data, str) or len(data) > 4 * ((MAX_FILE_BYTES + 2) // 3):
                raise ValueError(f'{name}: a spreadsheet is at most 512 KiB')
            try:
                raw = base64.b64decode(data, validate=True)
                from .lore_sheets import csv_text, tsv_rows, workbook_sheets
                if extension == '.tsv':
                    sheets = [dict(name=None, text=csv_text(tsv_rows(raw.decode('utf-8-sig'))))]
                else:
                    # Every sheet with something on it; an empty one is no source.
                    sheets = []
                    for sheet, rows in workbook_sheets(raw, extension):
                        try:
                            sheets.append(dict(name=sheet, text=csv_text(rows)))
                        except ValueError:
                            continue
                    if not sheets:
                        raise ValueError('the sheet is empty')
                text = sheets[0]['text']
            except (ValueError, UnicodeError, csv.Error, ElementTree.ParseError) as error:
                raise ValueError(f'{name}: {error}' if str(error) else f'{name}: the sheet could not be read') from error
            total += len(raw)
            if len(raw) > MAX_FILE_BYTES or total > MAX_BYTES:
                raise ValueError('Use at most 512 KiB per file (2 MiB for exported lore records) and 2 MiB per batch')
            if any(ord(c) < 32 and c not in '\n\r\t' for sheet in sheets for c in sheet['text']):
                raise ValueError(f'{name}: the sheet contains unsupported control characters')
            result.append(dict(name=name, data=data, raw=raw, text=text, extension='.csv', sheet=extension,
                               **(dict(sheets=sheets) if len(sheets) > 1 else {})))
            continue
        if extension in FILE_SIGNATURES:
            if not isinstance(data, str) or len(data) > 4 * ((MAX_ATTACHMENT_BYTES + 2) // 3):
                raise ValueError(f'{name}: an attachment is at most 8 MiB')
            try:
                raw = base64.b64decode(data, validate=True)
            except ValueError as error:
                raise ValueError(f'{name}: not valid file data') from error
            attachment_kind(name, raw)
            attachments += len(raw)
            if len(raw) > MAX_ATTACHMENT_BYTES or attachments > MAX_ATTACHMENTS_BYTES:
                raise ValueError('Attachments are at most 8 MiB each and 16 MiB per batch')
            result.append(dict(name=name, data=data, raw=raw, text='', extension=extension,
                               attachment=True, kind='file'))
            continue
        if extension not in ('.csv', '.md', '.markdown', '.json', '.geojson'):
            raise ValueError('Choose UTF-8 CSV, Markdown, GeoJSON or exported lore record (JSON) files, '
                             'spreadsheets (.xlsx, .ods, .tsv), images their pages embed, and PDF, text, '
                             'document or audio files to attach to them')
        # A records export or a GeoJSON file carries a whole batch, so it may
        # use the batch's limit.
        limit = MAX_BYTES if extension in ('.json', '.geojson') else MAX_FILE_BYTES
        if not isinstance(data, str) or len(data) > 4 * ((limit + 2) // 3):
            raise ValueError('Each source must be at most 512 KiB (2 MiB for exported lore records); '
                             'for an Azgaar map, use Export to JSON, Minimal, which holds its '
                             'states, cultures, religions and provinces without the map cells')
        try:
            raw = base64.b64decode(data, validate=True)
            text = raw.decode('utf-8-sig')
        except (ValueError, UnicodeError) as error:
            raise ValueError('Sources must contain valid UTF-8 text') from error
        total += len(raw)
        if len(raw) > limit or total > MAX_BYTES:
            raise ValueError('Use at most 512 KiB per file (2 MiB for exported lore records) and 2 MiB per batch')
        if any(ord(c) < 32 and c not in '\n\r\t' for c in text):
            raise ValueError('Source contains unsupported control characters')
        result.append(dict(name=name, data=data, raw=raw, text=text, extension=extension))
    return result

def title_error(title):
    if not title.strip(): return 'A title is required.'
    if len(title) > 120: return 'Title exceeds 120 characters.'
    if re.search(r'[\x00-\x1f\x7f]', title): return 'Title contains control characters.'
    return ''

def page_filename(title, number):
    stem = re.sub(r'[<>:"/\\|?*\[\]#]', '-', title).strip(' .')[:100] or 'Untitled'
    while len(stem.encode('utf-8'))>180: stem=stem[:-1]
    if windows_refuses_name(stem): stem='Page '+stem
    return f'{stem}.md'

def markdown_text(value):
    # Metadata is literal prose; body remains author-supplied Markdown.
    import html
    text = html.escape(str(value), quote=False)
    return re.sub(r'([\\`*_{}\[\]#|])', r'\\\1', text).replace('\r\n', '\n').replace('\n', '  \n  ')

def wiki_targets(text):
    # Reports are advisory: preserve source Markdown without rewriting its links.
    # An embed (``![[map.png]]``) is an attachment, not a link to a page.
    return list(dict.fromkeys(re.findall(r'(?<!!)\[\[([^\]|\n]+)(?:\|[^\]\n]*)?\]\]', text)))[:MAX_TARGETS]


def attachment_kind(name, raw):
    """``image`` or ``file`` for an attachment whose bytes are what its name
    says, or ValueError."""
    extension = Path(name).suffix.lower()
    if extension in ATTACHMENT_SIGNATURES:
        if not raw.startswith(ATTACHMENT_SIGNATURES[extension]):
            raise ValueError(f'{name}: the file is not the image its name says')
        return 'image'
    if extension not in FILE_SIGNATURES:
        raise ValueError(f'{name}: attach PDF, text, document, spreadsheet or audio files '
                         '(.pdf, .txt, .rtf, .docx, .odt, .epub, .xlsx, .ods, .mp3, .ogg, .wav, .m4a) or images')
    signatures = FILE_SIGNATURES[extension]
    if extension == '.txt':
        try:
            text = raw.decode('utf-8-sig')
        except UnicodeDecodeError as error:
            raise ValueError(f'{name}: a text attachment must be UTF-8') from error
        if any(ord(c) < 32 and c not in '\n\r\t\f' for c in text):
            raise ValueError(f'{name}: the text contains control characters')
    elif extension == '.m4a':
        if raw[4:8] != b'ftyp':
            raise ValueError(f'{name}: the file is not the audio its name says')
    elif not raw.startswith(signatures):
        raise ValueError(f'{name}: the file is not what its name says')
    return 'file'


def references(text):
    """Attachment names a page embeds or links, in order: ``![[a.pdf]]``,
    ``[[a.pdf]]`` and ``[notes](a.pdf)`` as well as its image embeds."""
    names = embeds(text)
    linked = [target for target in wiki_targets(text) if Path(target.split('#', 1)[0]).suffix]
    linked += re.findall(r'(?<!!)\[[^\]\n]*\]\(<?([^)>\s]+)>?\)', text)
    for name in linked:
        name = name.split('#', 1)[0].replace('%20', ' ').rsplit('/', 1)[-1].strip()
        if name and Path(name).suffix.lower() in (*ATTACHMENT_SIGNATURES, *FILE_SIGNATURES) and name not in names:
            names.append(name)
    return names[:MAX_TARGETS]


def embeds(text):
    """File names a page embeds, in order: ``![[a.png]]`` and ``![alt](a.png)``."""
    names = []
    for match in EMBED_RE.finditer(text):
        name = (match.group(1) or match.group(2) or '').strip()
        name = name.replace('%20', ' ').rsplit('/', 1)[-1]
        if name and name not in names:
            names.append(name)
    return names[:MAX_TARGETS]

#: What a page can be filed as (world/lore_scope.py labels them): a note, or
#: a typed record. Faiths, phenomena, magic and laws and eras of history are
#: lore that is rarely a point on the map, which is why they arrived with the
#: applies-to scope rather than with pins.
ENTITY_TYPES = ('note', 'place', 'character', 'faction', 'event', 'item', 'creature',
                'faith', 'phenomenon', 'magic', 'era')
#: Custom fields a record carries beside its page: a CSV's extra columns, a
#: page's other front matter keys, or a re-imported record's own fields.
MAX_FIELDS = 40
MAX_FIELD_NAME = 60
MAX_FIELD_VALUE = 2000


def clean_fields(values):
    """A record's custom fields, as short text: lists joined, empty dropped."""
    if not isinstance(values, dict):
        return {}, ''
    out = {}
    for key, value in values.items():
        name = str(key).strip()
        if isinstance(value, list):
            value = '; '.join(str(item).strip() for item in value if str(item).strip())
        text = '' if value is None else str(value).strip()
        if not name or not text:
            continue
        if len(name) > MAX_FIELD_NAME or len(text) > MAX_FIELD_VALUE:
            return {}, (f'Custom field names are at most {MAX_FIELD_NAME} characters and '
                        f'values at most {MAX_FIELD_VALUE}.')
        out[name] = text
    if len(out) > MAX_FIELDS:
        return {}, f'Use at most {MAX_FIELDS} custom fields per record.'
    return out, ''


#: What a CSV column can be. Each of the first seven is at most one column;
#: any number are kept as custom fields or left out.
COLUMN_ROLES = ('title', 'kind', 'body', 'aliases', 'links', 'latitude', 'longitude', 'field', 'skip')
SINGLE_ROLES = COLUMN_ROLES[:7]
#: Header words read as a role before the author says otherwise, exact names first.
COLUMN_WORDS = {'title': ('title', 'name', 'heading', 'page'),
                'kind': ('kind', 'type', 'category', 'class'),
                'body': ('body', 'text', 'description', 'content', 'notes', 'summary'),
                'aliases': ('aliases', 'alias', 'aka', 'also known as', 'other names'),
                'links': ('links', 'related', 'see also'),
                'latitude': ('latitude', 'lat'),
                'longitude': ('longitude', 'lon', 'lng', 'long')}


def suggest_columns(headers):
    """A role for every header: the exact name first, then a common word for it."""
    roles = {header: 'field' for header in headers}
    for role, words in COLUMN_WORDS.items():
        for word in words:
            match = next((header for header in headers if roles[header] == 'field'
                          and header.strip().casefold() == word), None)
            if match is not None:
                roles[match] = role
                break
    return roles


def clean_columns(value, sources):
    """The author's column roles, by source index; every header, each single role once."""
    if value is None: return {}
    if not isinstance(value, dict) or not set(value) <= set(sources):
        raise ValueError('Column roles must refer to CSV files in this import')
    result = {}
    for key, roles in value.items():
        headers = sources[key]
        if not isinstance(roles, dict) or set(roles) != set(headers):
            raise ValueError('Give every column of the CSV a role')
        if any(role not in COLUMN_ROLES for role in roles.values()):
            raise ValueError('Unsupported column role')
        chosen = [role for role in roles.values() if role in SINGLE_ROLES]
        if len(chosen) != len(set(chosen)):
            raise ValueError('Each of title, kind, body, aliases, links, latitude and longitude can be one column')
        result[key] = {header: roles[header] for header in headers}
    return result


def clean_conversion(value, page_ids):
    if value is None: return {}
    if not isinstance(value, dict) or not set(value) <= page_ids:
        raise ValueError('Conversion choices must refer to source rows')
    from .lore_scope import clean_scope
    result = {}
    for key, choice in value.items():
        if not isinstance(choice, dict) or not {'type', 'coordinates'} <= set(choice) <= {'type', 'coordinates', 'scope'}:
            raise ValueError('Choose a record type and coordinate option for each row')
        kind, coordinates = choice['type'], choice['coordinates']
        if kind not in ENTITY_TYPES or type(coordinates) is not bool:
            raise ValueError('Unsupported lore record type or coordinate option')
        if coordinates and kind != 'place':
            raise ValueError('Source coordinates can only be imported for place records')
        # What the page applies to: the whole world, or some of its entries.
        # A plain note may have one too; lore about the whole world is often
        # prose before it is anything more particular.
        scope = clean_scope(choice.get('scope'))
        if kind != 'note' or scope:
            result[key] = dict(type=kind, coordinates=coordinates, **({'scope': scope} if scope else {}))
    return result


def typed_records(report, locations):
    """Stable authored records derived from the batch, with one location authority."""
    return [dict(id='imported_'+report['id']+'_'+page['id'],
                 type=page['entity_type'], name=page['title'], aliases=page['aliases'],
                 markdown=page['markdown'], fields=page.get('fields') or {},
                 location=locations['points'].get(page['id']),
                 locations=pins(locations, page['id']),
                 source=dict(batch_id=report['id'], page_id=page['id'],
                     file=report['files'][page['source']]['name'], row=page['row'],
                     sha256=report['files'][page['source']]['sha256']),
                 codex_page=ACTIVE+'/'+report['id']+'/'+page['file'],
                 **({'scope': page['scope']} if page.get('scope') else {}))
            for page in report['pages'] if page['id'] in report['selected']
            and page.get('entity_type', 'note') != 'note']


RECORDS_FORMAT = 'atlas-authored-lore-records'

#: Property names read as a feature's title, kind, text and aliases, in order.
GEOJSON_TITLE = ('name', 'title', 'Name', 'Title', 'label', 'Label')
GEOJSON_KIND = ('kind', 'type', 'category', 'Type', 'Category')
GEOJSON_TEXT = ('description', 'notes', 'body', 'summary', 'Description', 'Notes')


def _is_geojson(text):
    try:
        data = json.loads(text)
    except ValueError:
        return False
    return isinstance(data, dict) and data.get('type') in ('FeatureCollection', 'Feature')


def _parts(geometry):
    """A geometry's pins: its points, or the middle of each line or area."""
    kind = geometry.get('type') if isinstance(geometry, dict) else None
    coords = geometry.get('coordinates') if isinstance(geometry, dict) else None
    def middle(run):
        run = [pair for pair in run if isinstance(pair, (list, tuple)) and len(pair) >= 2]
        if not run: return None
        if len(run) > 1 and run[0] == run[-1]: run = run[:-1]
        return [sum(float(p[0]) for p in run) / len(run), sum(float(p[1]) for p in run) / len(run)]
    if kind == 'Point': return [coords], False
    if kind == 'MultiPoint': return list(coords or []), False
    if kind == 'LineString': return [middle(coords or [])], True
    if kind == 'MultiLineString': return [middle(run) for run in coords or []], True
    if kind == 'Polygon': return [middle((coords or [[]])[0])], True
    if kind == 'MultiPolygon': return [middle((polygon or [[]])[0]) for polygon in coords or []], True
    if kind == 'GeometryCollection':
        pins, shaped = [], False
        for part in geometry.get('geometries') or []:
            more, drawn = _parts(part)
            pins += more; shaped = shaped or drawn
        return pins, shaped
    return [], False


def geojson_pages(index, name, text):
    """Pages from a GeoJSON file: each named feature a record, pinned where it is.

    Points are pins; a line or an area is pinned at its middle, because a note
    is pinned rather than drawn -- its shape is not kept, and the page says so.
    A feature with several parts (a MultiPoint, a MultiPolygon) gets a pin for
    each, up to a note's limit. Coordinates must be longitude and latitude in
    degrees, as CartoVox writes them and as GIS tools do for world maps. The
    rest of a feature's properties become the page's text.
    """
    data = json.loads(text)
    features = [data] if data.get('type') == 'Feature' else data.get('features')
    if not isinstance(features, list) or not features:
        raise ValueError(f'{name}: the GeoJSON holds no features')
    if len(features) > MAX_PAGES:
        raise ValueError(f'{name}: {len(features)} features; use at most {MAX_PAGES} pages per batch')
    pages = []
    for number, feature in enumerate(features, 1):
        feature = feature if isinstance(feature, dict) else {}
        props = feature.get('properties') if isinstance(feature.get('properties'), dict) else {}
        pick = lambda keys: next((str(props[key]).strip() for key in keys
                                  if isinstance(props.get(key), (str, int, float)) and str(props[key]).strip()), '')
        title = pick(GEOJSON_TITLE)
        kind_text = pick(GEOJSON_KIND).lower()
        kind = kind_text if kind_text in ENTITY_TYPES else 'place'
        raw_aliases = props.get('aliases')
        aliases = ([alias.strip() for alias in raw_aliases.split(',')] if isinstance(raw_aliases, str)
                   else [str(alias).strip() for alias in raw_aliases] if isinstance(raw_aliases, list) else [])
        aliases = [alias for alias in aliases if alias]
        extra_aliases, aliases = aliases[MAX_ALIASES:], aliases[:MAX_ALIASES]
        body = pick(GEOJSON_TEXT)
        used = set(GEOJSON_TITLE) | set(GEOJSON_TEXT) | {'aliases'}
        rest = [f'- **{key}**: {value}' for key, value in props.items()
                if key not in used and isinstance(value, (str, int, float, bool)) and str(value).strip()]
        markdown = f'# {title}\n\n' + (body + '\n\n' if body else '') + ('\n'.join(rest) + '\n' if rest else '')
        error = title_error(title) if title else 'The feature has no name, title or label property.'
        warnings = [f'From GeoJSON feature {number}; its other properties are kept as page text.']
        pins, shaped = _parts(feature.get('geometry'))
        points = []
        try:
            for pin in pins[:MAX_PINS]:
                if not isinstance(pin, (list, tuple)) or len(pin) < 2:
                    raise ValueError
                points.append(clean_point(dict(lat=float(pin[1]), lon=float(pin[0]))))
        except (ValueError, TypeError):
            points = []
            error = error or 'The feature is not in longitude and latitude degrees on this world.'
        if extra_aliases:
            markdown += '- **aliases**: ' + ', '.join(extra_aliases) + '\n'
            warnings.append(f'It has {len(aliases) + len(extra_aliases)} aliases; the first {MAX_ALIASES} '
                            'work as aliases and the rest are kept in the page text.')
        if shaped and points:
            warnings.append('A line or area is pinned at its middle; its shape is not kept.')
        if len(pins) > MAX_PINS:
            warnings.append(f'Only the first {MAX_PINS} of its {len(pins)} parts are pinned.')
        if points and kind != 'place':
            warnings.append('Pins are kept for places; choose Place for this row to keep its location.')
        page = dict(source=index, row=number, title=title, kind=kind_text or 'place', aliases=aliases,
                    markdown=markdown, unknown=[], error=error, warnings=warnings,
                    suggested=dict(type=kind, coordinates=bool(points) and kind == 'place'))
        if points:
            page['source_coordinates'] = dict(latitude=repr(points[0]['lat']), longitude=repr(points[0]['lon']))
            if points[1:]:
                page['source_extras'] = points[1:]
        pages.append(page)
    return pages


def _is_azgaar(text):
    try:
        data = json.loads(text)
    except ValueError:
        return False
    from .azgaar_geometry import looks_like_lore
    return looks_like_lore(data)


def azgaar_pages(index, name, text, root=None):
    """Pages from an Azgaar Fantasy Map Generator export: its states and
    religions as factions, its cultures as notes and its provinces as places.

    The towns, borders, rivers and roads of the same file are brought in when
    a world is built from it (``world.azgaar_geometry``); this is the rest of
    what the author wrote in FMG, as lore to review. A province or a state is
    pinned where it sits on this world: FMG's canvas is read as the sheet the
    world was imported from, placed as that import placed it.
    """
    from .azgaar_geometry import lore_records
    from .drawn_rivers import place_point
    placement = {}
    if root is not None:
        try:
            with open(os.path.join(str(root), 'terrain_import_recipe.json'), encoding='utf-8') as handle:
                recipe = json.load(handle)
            placement = (recipe.get('world_completion') or {}) if isinstance(recipe, dict) else {}
        except (OSError, ValueError):
            placement = {}
    records = lore_records(json.loads(text))
    if not records:
        raise ValueError(f'{name}: the Azgaar map holds no states, cultures, religions or provinces')
    pages = []
    for number, record in enumerate(records[:MAX_PAGES], 1):
        title = record['title'][:120]
        kind = record['kind'] if record['kind'] in ENTITY_TYPES else 'note'
        markdown = f'# {title}\n\n' + record['body'] + '\n'
        warnings = ['From the Azgaar map; what FMG recorded is kept as page text.']
        page = dict(source=index, row=number, title=title, kind=kind, aliases=[],
                    markdown=markdown, unknown=[], error=title_error(title), warnings=warnings,
                    suggested=dict(type=kind, coordinates=bool(record['point']) and kind == 'place'))
        if record['point']:
            try:
                lon, lat = place_point(*record['point'], placement)
                point = clean_point(dict(lat=lat, lon=lon))
                page['source_coordinates'] = dict(latitude=repr(point['lat']), longitude=repr(point['lon']))
            except (ValueError, TypeError):
                pass
        pages.append(page)
    if len(records) > MAX_PAGES:
        pages[0]['warnings'].append(
            f'Only the first {MAX_PAGES} of the map\'s {len(records)} records fit one batch.')
    return pages


def record_pages(index, name, text):
    """Pages for a typed lore records export (``atlas-authored-lore-records`` 1).

    The export is CartoVox's own, so its record types and pins are not
    advisory text: each page carries them as ``suggested`` choices, which the
    review applies and the author can still change before anything is saved.
    A re-imported record is a new record with its own ID; the relationships
    in the file are listed on their pages but not re-created.
    """
    try:
        data = json.loads(text)
    except ValueError as error:
        raise ValueError(f'{name}: not valid JSON') from error
    if not isinstance(data, dict) or data.get('format') != RECORDS_FORMAT:
        raise ValueError(f'{name}: not a CartoVox typed lore records export')
    if data.get('version') != 1:
        raise ValueError(f'{name}: typed lore records version {data.get("version")!r} is not supported')
    records = data.get('records')
    if not isinstance(records, list) or not records:
        raise ValueError(f'{name}: the export holds no records')
    if len(records) > MAX_PAGES:
        raise ValueError(f'Use at most {MAX_PAGES} pages per batch')
    from .lore_relationships import TYPES
    names = {row.get('id'): row.get('name') for row in records if isinstance(row, dict)}
    related = {}
    for link in data.get('relationships') or []:
        if isinstance(link, dict) and link.get('source') in names:
            target = names.get(link.get('target')) or str(link.get('target'))
            label = TYPES.get(link.get('type'), ('Related to',))[0]
            when = ', '.join(f'{word} {link[word]}' for word in ('since', 'until')
                             if isinstance(link.get(word), str) and link[word].strip())
            related.setdefault(link['source'], []).append(f'{label} {target}' + (f' ({when})' if when else ''))
    pages = []
    for number, record in enumerate(records, 1):
        record = record if isinstance(record, dict) else {}
        title = record.get('name') if isinstance(record.get('name'), str) else ''
        markdown = record.get('markdown') if isinstance(record.get('markdown'), str) else ''
        aliases = record.get('aliases') if isinstance(record.get('aliases'), list) else []
        kind = record.get('type') if record.get('type') in ENTITY_TYPES else 'note'
        error = title_error(title) or ('' if markdown.strip() else 'The record has no page text.')
        if not all(isinstance(alias, str) for alias in aliases):
            error = error or 'Aliases must be text.'
            aliases = []
        aliases = [alias.strip() for alias in aliases if alias.strip()]
        if len(aliases) > 30 or any(len(alias) > 120 for alias in aliases):
            error = error or 'Use at most 30 aliases, each up to 120 characters.'
        if len(markdown.encode('utf-8')) > MAX_FILE_BYTES:
            error = error or 'The record text exceeds 512 KiB, the limit for one page.'
        point, coordinates = record.get('location'), None
        extras = []
        if point is not None:
            try:
                point = clean_point(point)
                coordinates = dict(latitude=repr(point['lat']), longitude=repr(point['lon']))
                listed = record.get('locations') if isinstance(record.get('locations'), list) else []
                extras = [clean_point(value) for value in listed[1:MAX_PINS]]
            except (ValueError, KeyError, TypeError):
                error = error or 'The record location is not a latitude and longitude on this world.'
        warnings = [f"Re-imported from {record.get('id') or 'an exported record'}; it becomes a new record with its own ID and does not replace the original."]
        if related.get(record.get('id')):
            linked = related[record['id']]
            warnings.append('Relationships in the export are not re-created; link them again after import: '
                            + '; '.join(linked[:10])
                            + (f'; and {len(linked) - 10} more' if len(linked) > 10 else '') + '.')
        fields, problem = clean_fields(record.get('fields'))
        error = error or problem
        page = dict(source=index, row=number, title=title, kind=kind, aliases=aliases, markdown=markdown,
                    unknown=list(fields), fields=fields, error=error, warnings=warnings,
                    suggested=dict(type=kind, coordinates=coordinates is not None and kind == 'place',
                                   # A record exported as lore of the whole world comes back as one;
                                   # entries of another world's gazetteer would not mean the same.
                                   **({'scope': {'world': True}} if (record.get('scope') or {}).get('world') is True else {})))
        if coordinates:
            page['source_coordinates'] = coordinates
            if extras:
                page['source_extras'] = extras
                warnings.append(f"Also pinned in {len(extras)} more place{'s' if len(extras) != 1 else ''}; "
                                "those pins come with the location.")
        pages.append(page)
    return pages


def _valid_headers(headers):
    return bool(headers) and len(headers) <= 40 and len(set(headers)) == len(headers) \
        and all(h.strip() for h in headers)


def _csv_units(index, source):
    """Each table a CSV-like source holds: the CSV itself, or every sheet of a
    workbook, keyed as the column roles are (``"2"``, then ``"2#2"``, …)."""
    sheets = source.get('sheets')
    if not sheets:
        return [dict(key=str(index), label=source['name'], sheet=None, text=source['text'], first=True)]
    units = []
    for number, sheet in enumerate(sheets, 1):
        unit = dict(key=str(index) if number == 1 else f'{index}#{number}',
                    label=f"{source['name']} › {sheet['name']}", sheet=sheet['name'], text=sheet['text'],
                    first=number == 1)
        if number > 1:
            # A later sheet that cannot be a lore list is named and left out,
            # rather than failing the whole workbook.
            try:
                headers = next(csv.reader(io.StringIO(sheet['text'], newline=''), strict=True))
            except (csv.Error, StopIteration):
                headers = []
            if not _valid_headers(headers):
                unit['note'] = ('This sheet is left out: its first row must name every column once '
                                '(at most 40 columns).')
        units.append(unit)
    return units


def _csv_headers(decoded):
    """The header row of every CSV and sheet in the import, by its column-role key."""
    out = {}
    for index, source in enumerate(decoded):
        if source.get('extension') == '.csv' and not source.get('attachment'):
            for unit in _csv_units(index, source):
                if unit.get('note'):
                    continue
                try:
                    out[unit['key']] = next(csv.reader(io.StringIO(unit['text'], newline=''), strict=True))
                except (csv.Error, StopIteration) as error:
                    raise ValueError(f"{unit['label']}: malformed or empty CSV") from error
    return out


def prepare(root, files, conversion=None, columns=None, source_app=None):
    decoded = decode_files(files, source_app)
    existing, truncated = existing_names(root)
    pages = []
    csv_headers = _csv_headers(decoded)
    for key, headers in csv_headers.items():
        if not _valid_headers(headers):
            raise ValueError('CSV headers must be unique and non-empty (at most 40)')
    columns = clean_columns(columns, csv_headers)
    column_rows = []
    for index, source in enumerate(decoded):
        name, text = source['name'], source['text']
        if source.get('attachment'):
            continue
        if source.get('external_pages') is not None:
            pages.extend(source['external_pages'])
            continue
        if source['extension'] in ('.json', '.geojson'):
            pages.extend(geojson_pages(index, name, text) if _is_geojson(text)
                         else azgaar_pages(index, name, text, root) if _is_azgaar(text)
                         else record_pages(index, name, text))
            if len(pages) > MAX_PAGES: raise ValueError(f'Use at most {MAX_PAGES} pages per batch')
        elif source['extension'] != '.csv':
            # The page is stored exactly as written, front matter included: a
            # vault page's properties belong to it. What the front matter says
            # feeds the review -- title, kind, aliases, coordinates -- instead
            # of being ignored.
            page = _front_page(name, text)
            title, aliases = page['title'], page['aliases']
            error = title_error(title) or ('' if page['body'].strip() or page['fields'] else 'The page is empty.')
            if len(aliases) > 30 or any(len(a) > 120 for a in aliases):
                error = error or 'Use at most 30 aliases, each up to 120 characters.'
            if len(page['kind']) > 120:
                error = error or 'Kind exceeds 120 characters.'
            if page['fields']:
                read_keys = sorted(set(page['fields']) - set(page['extra']))
                warnings = ['Front matter read: ' + (', '.join(read_keys) or 'none of its keys')
                            + ('; its other keys stay in the page as written' if page['extra'] else '')
                            + '. Embeds and plugin syntax are not interpreted.']
            else:
                warnings = ['Markdown is retained as text; embeds and plugin syntax are not interpreted.']
            fields, problem = clean_fields(page['extra'])
            pages.append(dict(source=index, row=1, title=title, kind=page['kind'], aliases=aliases, markdown=text,
                              unknown=list(page['extra']), fields=fields, error=error or problem,
                              source_coordinates=page['coordinates'], warnings=warnings))
        else:
            for unit in _csv_units(index, source):
                source_key, label, sheet = unit['key'], unit['label'], unit['sheet']
                if unit.get('note'):
                    column_rows.append(dict(source=index, key=source_key, name=label, **({'sheet': sheet} if sheet else {}), headers=[], roles={},
                                            suggested={}, chosen=False, error='', note=unit['note']))
                    continue
                try:
                    reader = csv.reader(io.StringIO(unit['text'], newline=''), strict=True)
                    headers = next(reader)
                    chosen = source_key in columns
                    suggested = suggest_columns(headers)
                    # A workbook's later sheets are often lists of something
                    # else; one with no column named title or name is left
                    # out until the author gives one that role.
                    left_out = not unit['first'] and 'title' not in suggested.values()
                    roles = columns.get(source_key) or ({header: 'skip' for header in headers} if left_out else suggested)
                    left_out = all(role == 'skip' for role in roles.values())
                    column = {role: header for header, role in roles.items() if role in SINGLE_ROLES}
                    column_rows.append(dict(source=index, key=source_key, name=label, **({'sheet': sheet} if sheet else {}), headers=headers,
                                            roles=roles, suggested=suggested, chosen=chosen,
                                            error='' if 'title' in column or left_out else
                                            'Choose the column that holds each page’s title.',
                                            note='This sheet is left out. Give a column the Title role to read it.'
                                            if left_out else ''))
                    if 'title' not in column:
                        continue
                    cell = lambda row, role: row.get(column[role], '') if role in column else ''
                    # Coordinates stay listed among the page's fields as they always were.
                    unknown = [key for key in headers if roles[key] in ('field', 'latitude', 'longitude')]
                    for number, cells in enumerate(reader, 2):
                        if not cells or not any(cells): continue
                        if len(pages) >= MAX_PAGES: raise ValueError(f'Use at most {MAX_PAGES} pages per batch')
                        error = '' if len(cells) == len(headers) else 'Column count does not match the header.'
                        row = dict(zip(headers, cells))
                        title = cell(row, 'title').strip()
                        error = error or title_error(title)
                        if any(len(v)>65536 for v in cells): error = 'A CSV field exceeds 65,536 characters.'
                        aliases = [a.strip() for a in cell(row, 'aliases').split(';') if a.strip()]
                        if len(aliases)>30 or any(len(a)>120 for a in aliases): error = 'Use at most 30 aliases, each up to 120 characters.'
                        kind = cell(row, 'kind').strip() or 'note'
                        if len(kind)>120: error = 'Kind exceeds 120 characters.'
                        markdown = '# '+markdown_text(title)+'\n\n'+cell(row, 'body')+'\n\n'
                        markdown += '**Kind:** '+markdown_text(kind)+'\n\n'
                        if aliases: markdown += '**Aliases:** '+markdown_text('; '.join(aliases))+'\n\n'
                        if unknown:
                            markdown += '## Additional fields\n\n'
                            for key in unknown:
                                markdown += '**'+markdown_text(key)+':** '+markdown_text(row.get(key,''))+'\n\n'
                        if cell(row, 'links'): markdown += '\nRelated names: '+cell(row, 'links')+'\n'
                        fields, problem = clean_fields({key: row.get(key, '') for key in unknown
                                                        if roles[key] == 'field'})
                        pages.append(dict(source=index, **({'sheet': sheet} if sheet else {}), row=number, title=title, kind=kind, aliases=aliases, markdown=markdown,
                                          unknown=unknown, fields=fields, error=error or problem,
                                          source_coordinates={role: cell(row, role) for role in ('latitude', 'longitude')},
                                          warnings=['Extra columns retained as page metadata, not interpreted.'] if unknown else []))
                except (csv.Error, StopIteration) as error:
                    raise ValueError(f'{label}: malformed or empty CSV') from error
    # A table waiting for its title column, or a sheet left out, is a review
    # still being made, not an empty import.
    waiting = any(row['error'] or row.get('note') for row in column_rows)
    if (not pages and not waiting) or len(pages)>MAX_PAGES: raise ValueError(f'Use 1–{MAX_PAGES} pages per batch')
    names = {}
    used_files = set()
    for i, page in enumerate(pages):
        page['id'] = str(i+1)
        filename = page_filename(page['title'], i+1)
        if filename.casefold() in used_files:
            filename = f'{Path(filename).stem} ({i+1}).md'
        while filename.casefold() in used_files:
            filename = '_' + filename
        used_files.add(filename.casefold())
        page['file'] = filename
        if not page['error']:
            for alias in set([page['title'], *page['aliases']]):
                names.setdefault(alias.casefold(), []).append(page['id'])
    conversion = clean_conversion(conversion, {page['id'] for page in pages})
    if any((choice.get('scope') or {}).get('entries') for choice in conversion.values()):
        # Entries are named as this world names them, and one it does not
        # have is refused before anything is saved.
        from .lore_scope import checked_scope
        for choice in conversion.values():
            if (choice.get('scope') or {}).get('entries'):
                choice['scope'] = checked_scope(str(root), choice['scope'])
    attachment_sources = [s for s in decoded if s.get('attachment')] + [a for s in decoded for a in s.get('external_attachments', [])]
    attachment_names = {s['name'] for s in attachment_sources}
    for page in pages:
        choice = conversion.get(page['id'], dict(type='note', coordinates=False))
        page['entity_type'] = choice['type']
        if choice.get('scope'):
            page['scope'] = choice['scope']
        page['import_point'] = None
        page['import_extras'] = []
        if choice['coordinates']:
            try:
                raw = page.get('source_coordinates', {})
                page['import_point'] = clean_point(dict(lat=float(raw['latitude']), lon=float(raw['longitude'])))
                page['import_extras'] = [clean_point(value) for value in page.get('source_extras') or []]
                page['warnings'] = ['Extra columns retained as page metadata; selected place coordinates are also copied.' if warning == 'Extra columns retained as page metadata, not interpreted.' else warning for warning in page['warnings']]
            except (ValueError, KeyError, TypeError):
                page['error'] = page['error'] or 'Place coordinates need numeric latitude -90 to 90 and longitude -180 to 180. Turn off source coordinates to place it later.'
        if page['entity_type'] != 'note':
            page['warnings'].append('Creates a separate authored '+page['entity_type']+' record. Generated entities are not merged; wiki links remain advisory.')
        if existing.get(page['title'].casefold()) or len(names.get(page['title'].casefold(), []))>1:
            page['warnings'].append('Duplicate title: this import creates a separate page and will not merge existing canon.')
        page['links'] = []
        for target in wiki_targets(page['markdown']):
            if target.split('#', 1)[0].rsplit('/', 1)[-1].strip() in attachment_names:
                continue                    # a link to a file the import keeps, not to a page
            candidates = names.get(target.casefold(), [])
            outside = existing.get(target.casefold(), [])
            count = len(candidates)+len(outside)
            page['links'].append(dict(target=target, pages=candidates[:10], existing=outside[:10],
                                      status='unique' if count==1 else 'ambiguous' if count else 'unresolved'))
        if any(link['status']!='unique' for link in page['links']):
            page['warnings'].append('Some wiki links are unresolved or ambiguous; original link text is preserved.')
        page['embeds'] = embeds(page['markdown'])
        missing = [name for name in page['embeds'] if name not in attachment_names]
        if missing:
            page['warnings'].append('Embeds '+', '.join(missing[:5])+(' and more' if len(missing) > 5 else '')
                                    +', which this import does not include; the embed stays as written.')
    attachment_rows = [dict(name=s['name'], bytes=len(s['raw']), sha256=digest(s['raw']),
                            **({'kind': 'file'} if s.get('kind') == 'file' else {}),
                            pages=[page['id'] for page in pages
                                   if s['name'] in (page['embeds'] if s.get('kind') != 'file'
                                                    else references(page['markdown']))])
                       for s in attachment_sources]
    report = dict(format='atlas-lore-import', version=1,
                  files=[dict(name=s['name'],bytes=len(s['raw']),sha256=digest(s['raw'])) for s in decoded],
                  pages=pages, conversion=conversion, search_truncated=truncated,
                  attachments=attachment_rows, columns=column_rows,
                  note='Creates author-owned Markdown pages. Explicit conversion choices also create typed authored records with stable identities; source kind text alone does not convert a row. A CartoVox typed lore records export (JSON) suggests each record’s own type and pin; the review applies them and either can be changed. Title maps to name, aliases remain a list, and page text remains Markdown. Place coordinates are copied only when selected; other extra fields stay as text. No simulation entities or relationships are created. Markdown links remain as written; matched names are advisory, including code examples; the first 50 wiki-link names per page and up to 10 matches per name are shown. Markdown front matter supplies title, aliases, kind and coordinates, and the page keeps it as written. Aliases of earlier imports resolve wiki links too. A CSV’s columns are read by their names and can be given other roles in the review. Images that pages embed, and PDF, text, document and audio files, come in as attachments kept beside the pages (a page that embeds or links one carries it); native app semantics are not imported.')
    if source_app:
        from .lore_adapters import APPS, LOSS_NOTE
        report.update(source_app=source_app, source_label=APPS[source_app], adapter_skipped=decoded[0].get('adapter_skipped', []), note=LOSS_NOTE + ' ' + report['note'])
    serialized = encoded(report)
    if len(serialized)>4*MAX_BYTES: raise ValueError('The review report is too large; split this import into smaller batches')
    report['token'] = digest(serialized)
    return report, decoded

def batch_id(files, selected, conversion=None, columns=None, source_app=None):
    if source_app: return 'lore-'+digest(encoded([source_app, files, sorted(selected), conversion or {}, columns or {}]))[:32]
    if columns: return 'lore-'+digest(encoded([files, sorted(selected), conversion or {}, columns]))[:32]
    if conversion: return 'lore-'+digest(encoded([files, sorted(selected), conversion]))[:32]
    return 'lore-'+digest(encoded([files, sorted(selected)]))[:32]

@synchronized
def list_batches(root):
    result = []
    for trash in (False, True):
        folder = safe_folder(root, TRASH if trash else ACTIVE)
        if not folder.exists(): continue
        for path in sorted(folder.iterdir()):
            if not re.fullmatch(r'lore-[a-f0-9]{32}',path.name): continue
            path = batch_folder(root,path.name,trash)
            try:
                rev = revision(path); report = report_at(path)
                result.append(dict(id=path.name, revision=rev, trash=trash, created=report['created'],
                                   title=report['files'][0]['name'], count=len(report['selected'])))
            except (OSError,ValueError,KeyError) as error:
                result.append(dict(id=path.name,trash=trash,error=str(error)))
    return dict(batches=result)

@synchronized
def commit(root, files, token, selected, conversion=None, columns=None, source_app=None):
    report, decoded = prepare(root, files, conversion, columns, source_app)
    if not isinstance(selected,list) or not selected or len(selected)!=len(set(selected)) or any(not isinstance(x,str) for x in selected):
        raise ValueError('Select at least one valid page once')
    valid = {page['id'] for page in report['pages'] if not page['error']}
    if not set(selected)<=valid: raise ValueError('Only valid reviewed pages can be imported')
    chosen_columns = {row.get('key', str(row['source'])): row['roles'] for row in report.get('columns') or []
                      if row['chosen']}
    identifier = batch_id(files,selected,{key: choice for key, choice in report['conversion'].items() if key in selected},
                          chosen_columns, source_app)
    target = batch_folder(root,identifier)
    if target.exists():
        # A repeated request after a lost response is idempotent.
        revision(target)
        existing = report_at(target)
        if existing.get('source_digest')!=digest(encoded(files)): raise Conflict('Import identity collision')
        result = read(root, identifier)
        return dict(id=identifier,already_imported=True,**result)
    if batch_folder(root,identifier,True).exists(): raise Conflict('This import is in trash; restore it from Import history')
    if token != report['token']: raise Conflict('The source or vault changed. Preview this import again.')
    batches = list_batches(root)['batches']
    if len(batches)>=MAX_BATCHES: raise ValueError('The world already has 100 lore batches including trash')
    total = sum(path.stat().st_size for row in batches for _,path in tree_files(batch_folder(root,row['id'],row['trash'])))
    report.update(id=identifier, selected=selected, created=int(time.time()), source_digest=digest(encoded(files)))
    metadata = encoded(report)
    if len(metadata)>4*MAX_BYTES: raise ValueError('The saved report is too large; split this import into smaller batches')
    originals = encoded(files)
    written = [page for page in report['pages'] if page['id'] in selected]
    points = {page['id']: page['import_point'] for page in written if page.get('import_point')}
    extras = {page['id']: page['import_extras'] for page in written
              if page.get('import_point') and page.get('import_extras')}
    location_data = encoded(dict(version=2, points=points, extras=extras,
                                 undo=[dict(points={}, extras={})] if points else [], redo=[]))
    images = [s for s in decoded if s.get('attachment')] + [a for s in decoded for a in s.get('external_attachments', [])]
    size = (len(location_data)+len(metadata)+len(originals)+sum(len(page['markdown'].encode('utf-8')) for page in written)
            + sum(len(image['raw']) for image in images))
    if total+size>MAX_STORE: raise ValueError('Lore batches and trash exceed the 256 MiB storage budget')
    target.parent.mkdir(parents=True,exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix='.tmp-lore-',dir=root))
    try:
        (temporary/'.import').mkdir()
        (temporary/'.import/report.json').write_bytes(metadata)
        (temporary/'.import/originals.json').write_bytes(originals)
        if points: (temporary/'.import/locations.json').write_bytes(location_data)
        for page in written: (temporary/page['file']).write_bytes(page['markdown'].encode('utf-8'))
        if images:
            (temporary/ATTACHMENTS).mkdir()
            for image in images: (temporary/ATTACHMENTS/image['name']).write_bytes(image['raw'])
        rename_path(temporary,target)
    finally:
        if temporary.exists(): remove_tree(temporary)
    return dict(id=identifier,already_imported=False,**read(root, identifier))

@synchronized
def move(root, identifier, expected, restore=False):
    source=batch_folder(root,identifier,restore)
    target=batch_folder(root,identifier,not restore)
    if target.exists(): raise Conflict('The destination already exists; refresh Import history')
    if revision(source)!=expected: raise Conflict('This batch changed. Refresh Import history before moving it.')
    target.parent.mkdir(parents=True,exist_ok=True)
    rename_path(source,target)
    return list_batches(root)

@synchronized
def read(root, identifier, trash=False):
    folder=batch_folder(root,identifier,trash)
    rev=revision(folder)
    report=report_at(folder)
    for page in report['pages']:
        page['imported']=page['id'] in report['selected']
        if page['imported']:
            # Accept only a direct Markdown child of the validated batch.
            if not re.fullmatch(r'[1-9][0-9]{0,2}',page['id']): raise ValueError('Invalid imported page ID')
            name = page['file']
            if not isinstance(name,str) or name.startswith('.') or '/' in name or '\\' in name or not name.endswith('.md'):
                raise ValueError('Invalid imported page filename')
            path=folder/name
            page['markdown']=path.read_text('utf-8')
    locations = locations_at(folder,report)
    edits = edits_at(folder, report)
    edited = _edited(folder, report, edits)
    if edited:
        _relink(root, identifier, report, edited)
    from .lore_relationships import read_state, export_records, relationship_context
    relationships = read_state(folder, report)
    from .lore_merges import for_batch
    from .lore_records import state_at as record_state
    records = record_state(folder, report)
    return dict(report=report,revision=rev,locations=locations,entities=typed_records(report,locations),relationships=relationships,relationship_records=export_records(report,relationships),relationship_context=relationship_context(root,report,relationships),
                merges=for_batch(root,identifier),
                attachments=attachment_list(folder, report, TRASH if trash else ACTIVE),
                record_edits=dict(undo=len(records['undo']), redo=len(records['redo'])),
                edits=dict(edited=edited, undo=len(edits['undo']), redo=len(edits['redo'])))


# Files attached to a batch's records. What came with the import is listed in
# its report; what the author attaches afterwards is kept beside it in
# ``.import/attachments.json``, the file itself under ``attachments/`` with
# the rest, so it travels with the Obsidian vault. A page carries the files it
# embeds or links and the ones attached to it here.

def _attachment_state(folder, report):
    path = folder / '.import' / ATTACHMENT_STATE
    if path.is_symlink():
        raise ValueError('Attachment records must not be a symbolic link')
    if not path.exists():
        return dict(version=1, files={})
    if path.stat().st_size > MAX_BYTES:
        raise ValueError('Attachment records exceed their size limit')
    data = json.loads(path.read_text('utf-8'))
    if not isinstance(data, dict) or data.get('version') != 1 or not isinstance(data.get('files'), dict):
        raise ValueError('Unsupported attachment records')
    selected = set(report.get('selected') or [])
    for name, row in data['files'].items():
        if not isinstance(row, dict) or not isinstance(row.get('pages'), list) \
                or not set(row['pages']) <= selected or _attachment_name_error(name):
            raise ValueError('Attachment records must belong to this import')
    return data


def _attachment_name_error(name):
    if not isinstance(name, str) or not name.strip() or len(name) > 180 or name.startswith('.') \
            or '/' in name or '\\' in name or re.search(r'[\x00-\x1f\x7f]', name):
        return 'Use a plain file name up to 180 characters'
    if windows_refuses_name(name):
        return f'{name}: {WINDOWS_NAME}'
    return ''


def attachment_list(folder, report, where=ACTIVE):
    """Every file kept with the batch: its size, kind, the pages that carry it,
    whether it was attached after the import, and its path in the world."""
    selected = set(report.get('selected') or [])
    rows = {}
    for row in report.get('attachments') or []:
        # The pages that embed or link it now, edits included.
        pages = [page['id'] for page in report['pages'] if page['id'] in selected
                 and row['name'] in references(page.get('markdown') or '')]
        rows[row['name']] = dict(name=row['name'], bytes=row['bytes'], added=False, pages=pages,
                                 kind=row.get('kind') or ('image' if Path(row['name']).suffix.lower() in ATTACHMENT_SIGNATURES else 'file'))
    for name, row in _attachment_state(folder, report)['files'].items():
        entry = rows.setdefault(name, dict(name=name, bytes=row.get('bytes', 0), added=True, pages=[],
                                           kind='image' if Path(name).suffix.lower() in ATTACHMENT_SIGNATURES else 'file'))
        entry['pages'] = list(dict.fromkeys([*entry['pages'], *row['pages']]))
    for entry in rows.values():
        entry['path'] = f"{where}/{report['id']}/{ATTACHMENTS}/{entry['name']}"
        entry['exists'] = (folder / ATTACHMENTS / entry['name']).is_file()
    return sorted(rows.values(), key=lambda row: row['name'].casefold())


def _store_size(root):
    return sum(path.stat().st_size for row in list_batches(root)['batches'] if not row.get('error')
               for _, path in tree_files(batch_folder(root, row['id'], row['trash'])))


@synchronized
def attach(root, identifier, expected, *, page_id=None, name=None, data=None, operation='attach'):
    """Attach a file to one of the batch's records, or take off one attached here."""
    folder = batch_folder(root, identifier)
    if revision(folder) != expected:
        raise Conflict('This lore batch changed. Reopen it before attaching files.')
    report = report_at(folder)
    if page_id not in report['selected']:
        raise ValueError('Choose a saved imported page')
    state = _attachment_state(folder, report)
    problem = _attachment_name_error(name)
    if problem:
        raise ValueError(problem)
    store = folder / ATTACHMENTS
    if operation == 'detach':
        row = state['files'].get(name)
        if not row or page_id not in row['pages']:
            raise ValueError('Only a file attached after the import can be taken off here')
        row['pages'].remove(page_id)
        if not row['pages']:
            state['files'].pop(name)
            if not any(item['name'] == name for item in report.get('attachments') or []):
                # A file only this page carried goes with it; one the import
                # brought stays with the batch and its originals.
                (store / name).unlink(missing_ok=True)
    elif operation == 'attach':
        if not isinstance(data, str) or len(data) > 4 * ((MAX_ATTACHMENT_BYTES + 2) // 3):
            raise ValueError(f'{name}: an attachment is at most 8 MiB')
        try:
            raw = base64.b64decode(data.split(',', 1)[-1] if data.startswith('data:') else data, validate=True)
        except ValueError as error:
            raise ValueError(f'{name}: not valid file data') from error
        if not raw:
            raise ValueError(f'{name}: the file is empty')
        attachment_kind(name, raw)
        if len(raw) > MAX_ATTACHMENT_BYTES:
            raise ValueError(f'{name}: an attachment is at most 8 MiB')
        # The same file again is the same attachment; another file of the
        # same name is kept beside it under a numbered name.
        stem, extension = Path(name).stem, Path(name).suffix
        candidate, number = name, 2
        while (store / candidate).exists() and digest((store / candidate).read_bytes()) != digest(raw):
            candidate, number = f'{stem} ({number}){extension}', number + 1
        if not (store / candidate).exists():
            held = sum(path.stat().st_size for path in store.iterdir()) if store.is_dir() else 0
            if held + len(raw) > MAX_BATCH_ATTACHMENTS_BYTES:
                raise ValueError('A batch keeps at most 32 MiB of attachments')
            if _store_size(root) + len(raw) > MAX_STORE:
                raise ValueError('Lore batches and trash exceed the 256 MiB storage budget')
            store.mkdir(exist_ok=True)
            atomic_write_bytes(store / candidate, raw)
        row = state['files'].setdefault(candidate, dict(bytes=len(raw), sha256=digest(raw), pages=[],
                                                        at=int(time.time())))
        if page_id not in row['pages']:
            row['pages'].append(page_id)
    else:
        raise ValueError('Unknown attachment operation')
    path = folder / '.import' / ATTACHMENT_STATE
    if state['files']:
        atomic_write_bytes(path, encoded(state))
    elif path.exists():
        path.unlink()
    return read(root, identifier)


# Editing an imported page in the app. The page file is the author's; the
# original files and the review report stay exactly as imported, so the source
# can always be downloaded as it came in. Every save is one undo step.
EDIT_HISTORY = 20
MAX_EDIT_BYTES = 4 * 1024 * 1024


def edits_at(folder, report):
    """Saved page edits: each page's text as imported, and the undo/redo steps."""
    path = folder / '.import' / 'edits.json'
    if path.is_symlink():
        raise ValueError('Edit history must not be a symbolic link')
    if not path.exists():
        return dict(version=1, original={}, undo=[], redo=[])
    if path.stat().st_size > MAX_EDIT_BYTES:
        raise ValueError('Page edit history exceeds its size limit')
    data = json.loads(path.read_text('utf-8'))
    if not isinstance(data, dict) or data.get('version') != 1 or set(data) != {'version', 'original', 'undo', 'redo'}:
        raise ValueError('Unsupported page edit history')
    selected = set(report['selected'])
    if not isinstance(data['original'], dict) or not set(data['original']) <= selected:
        raise ValueError('Edited pages must belong to this import')
    for step in [*data['undo'], *data['redo']]:
        if not isinstance(step, dict) or set(step) != {'page', 'markdown'} or step['page'] not in selected \
                or not isinstance(step['markdown'], str):
            raise ValueError('Invalid page edit history')
    if len(data['undo']) + len(data['redo']) > 2 * EDIT_HISTORY:
        raise ValueError('Invalid page edit history')
    return data


def _page_path(folder, report, page_id):
    page = next((row for row in report['pages'] if row['id'] == page_id), None)
    if page is None or page_id not in report['selected']:
        raise ValueError('Choose a saved imported page')
    name = page['file']
    if not isinstance(name, str) or name.startswith('.') or '/' in name or '\\' in name or not name.endswith('.md'):
        raise ValueError('Invalid imported page filename')
    return folder / name


def _edited(folder, report, edits):
    """Pages whose text is no longer what the import wrote."""
    return sorted((page_id for page_id, sha in edits['original'].items()
                   if digest(_page_path(folder, report, page_id).read_bytes()) != sha), key=int)


def _relink(root, identifier, report, edited):
    """An edited page's wiki links, resolved again against its text as it is now."""
    names = {}
    for page in report['pages']:
        if page['id'] in report['selected']:
            for alias in set([page['title'], *page.get('aliases', [])]):
                names.setdefault(alias.casefold(), []).append(page['id'])
    existing, _ = existing_names(root)
    inside = f'/{identifier}/'
    existing = {key: [path for path in paths if inside not in f'/{path}'] for key, paths in existing.items()}
    for page in report['pages']:
        if page['id'] not in edited:
            continue
        page['edited'] = True
        page['links'] = []
        for target in wiki_targets(page['markdown']):
            candidates, outside = names.get(target.casefold(), []), existing.get(target.casefold(), [])
            count = len(candidates) + len(outside)
            page['links'].append(dict(target=target, pages=candidates[:10], existing=outside[:10],
                                      status='unique' if count == 1 else 'ambiguous' if count else 'unresolved'))
        page['embeds'] = embeds(page['markdown'])


def clean_page_text(markdown):
    if not isinstance(markdown, str):
        raise ValueError('Page text must be text')
    if len(markdown.encode('utf-8')) > MAX_FILE_BYTES:
        raise ValueError('A page holds at most 512 KiB of text')
    if any(ord(c) < 32 and c not in '\n\r\t' for c in markdown):
        raise ValueError('Page text contains unsupported control characters')
    return markdown


@synchronized
def edit_page(root, identifier, expected, *, page_id=None, markdown=None, operation='set'):
    """Save an imported page's text, or undo/redo the last save; one step each."""
    from .manifest import atomic_write_json
    folder = batch_folder(root, identifier)
    if revision(folder) != expected:
        raise Conflict('This lore batch changed. Reopen it before editing.')
    report = report_at(folder)
    edits = edits_at(folder, report)
    if operation == 'set':
        path = _page_path(folder, report, page_id)
        text = clean_page_text(markdown)
        before = path.read_text('utf-8')
        if text == before:
            return read(root, identifier)
        edits['original'].setdefault(page_id, digest(path.read_bytes()))
        edits['undo'] = (edits['undo'] + [dict(page=page_id, markdown=before)])[-EDIT_HISTORY:]
        edits['redo'] = []
    elif operation in ('undo', 'redo'):
        if not edits[operation]:
            raise ValueError('No page edit to ' + operation)
        step = edits[operation].pop()
        page_id, text = step['page'], step['markdown']
        path = _page_path(folder, report, page_id)
        other = 'redo' if operation == 'undo' else 'undo'
        edits[other] = (edits[other] + [dict(page=page_id, markdown=path.read_text('utf-8'))])[-EDIT_HISTORY:]
    else:
        raise ValueError('Unknown page edit operation')
    history = folder / '.import' / 'edits.json'
    # The oldest steps give way first when the history would outgrow its budget.
    while len(encoded(edits)) > MAX_EDIT_BYTES // 2 and (edits['undo'] or edits['redo']):
        (edits['undo'] or edits['redo']).pop(0)
    total = sum(item.stat().st_size for row in list_batches(root)['batches']
                for _, item in tree_files(batch_folder(root, row['id'], row['trash'])))
    grown = len(text.encode('utf-8')) - path.stat().st_size + len(encoded(edits)) * 2
    if total + grown > MAX_STORE:
        raise ValueError('Lore import storage budget exceeded')
    atomic_write_json(str(history), edits)
    atomic_write_bytes(path, text.encode('utf-8'))
    return read(root, identifier)

@synchronized
def originals(root, identifier, trash=False):
    folder=batch_folder(root,identifier,trash)
    revision(folder)
    path=folder/'.import/originals.json'
    if path.stat().st_size>36*1024*1024: raise ValueError('Source archive is too large')
    files=json.loads(path.read_text('utf-8'))
    report=report_at(folder)
    decoded=decode_files(files, report.get('source_app'))
    expected=[(item['name'],item['sha256']) for item in report['files']]
    if [(item['name'],digest(item['raw'])) for item in decoded]!=expected: raise ValueError('Original source checksum does not match the preservation report')
    return dict(files=files)


LOCATION_HISTORY = 20
MAX_LOCATION_BYTES = 512 * 1024


def clean_point(value):
    import math
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {'lat', 'lon'}:
        raise ValueError('Location needs latitude and longitude')
    result = {}
    for key, low, high in [('lat', -90, 90), ('lon', -180, 180)]:
        number = value[key]
        if type(number) not in (int, float) or not math.isfinite(number) or not low <= number <= high:
            raise ValueError('Latitude must be -90 to 90 and longitude -180 to 180')
        result[key] = round(float(number), 6)
    return result


#: Pins one note may hold: its location, and places it also belongs to (a
#: road through three towns, a people in two valleys). The first is the one
#: every single-location reader uses.
MAX_PINS = 8


def pins(state, page_id):
    """All of a page's pins, its location first; empty when it has none."""
    first = state['points'].get(page_id)
    return [first, *state.get('extras', {}).get(page_id, [])] if first else []


def _snapshot(state):
    return dict(points=state['points'], extras=state['extras'])


def locations_at(folder, report):
    """Saved pins, version 2: a location per page plus its extra pins.

    Version 1 held one point per page and history entries that were bare
    point maps. It is read as version 2 with no extra pins, so a batch
    placed before notes could hold several keeps every pin and its history.
    """
    path = folder / '.import' / 'locations.json'
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError('Location state must not be a symbolic link')
    if not path.exists():
        return dict(version=2, points={}, extras={}, undo=[], redo=[])
    if path.stat().st_size > MAX_LOCATION_BYTES:
        raise ValueError('Saved locations exceed the 512 KiB limit')
    data = json.loads(path.read_text('utf-8'))
    if not isinstance(data, dict) or type(data.get('version')) is not int:
        raise ValueError('Unsupported lore location state')
    if data['version'] == 1 and set(data) == {'version', 'points', 'undo', 'redo'} \
            and isinstance(data['undo'], list) and isinstance(data['redo'], list):
        data = dict(version=2, points=data['points'], extras={},
                    undo=[dict(points=entry, extras={}) for entry in data['undo']],
                    redo=[dict(points=entry, extras={}) for entry in data['redo']])
    if data['version'] != 2 or set(data) != {'version', 'points', 'extras', 'undo', 'redo'}:
        raise ValueError('Unsupported lore location state')
    if not isinstance(data['undo'], list) or not isinstance(data['redo'], list) or len(data['undo']) + len(data['redo']) > LOCATION_HISTORY:
        raise ValueError('Invalid location history')
    selected = set(report['selected'])
    for snapshot in [_snapshot(data), *data['undo'], *data['redo']]:
        if not isinstance(snapshot, dict) or set(snapshot) != {'points', 'extras'}:
            raise ValueError('Invalid location history')
        points, extras = snapshot['points'], snapshot['extras']
        if not isinstance(points, dict) or not set(points) <= selected \
                or not isinstance(extras, dict) or not set(extras) <= set(points):
            raise ValueError('Locations must belong to imported pages')
        for key, value in points.items():
            if value is None: raise ValueError('Saved locations must be points')
            points[key] = clean_point(value)
        for key, values in extras.items():
            if not isinstance(values, list) or not values or len(values) >= MAX_PINS:
                raise ValueError(f'A note holds at most {MAX_PINS} pins')
            extras[key] = [clean_point(value) for value in values]
            if any(value is None for value in extras[key]): raise ValueError('Saved locations must be points')
    return data


@synchronized
def change_location(root, identifier, expected, *, page_id=None, point=None, operation='set', index=None):
    """Place, add, move or remove a note's pins; every change is one undo step.

    ``set`` moves the note's location (pin 0) or, with no point, removes it,
    and the next pin takes its place; ``add`` pins the note in one more place
    (its location, when it has none); ``remove`` takes away pin ``index``.
    """
    from .manifest import atomic_write_json
    import copy
    folder = batch_folder(root, identifier)
    if revision(folder) != expected:
        raise Conflict('This lore batch changed. Reopen it before changing locations.')
    report = report_at(folder)
    state = locations_at(folder, report)
    current = copy.deepcopy(_snapshot(state))
    if operation in ('set', 'add', 'remove'):
        if not isinstance(page_id, str) or page_id not in report['selected']:
            raise ValueError('Choose a saved imported page')
        placed = pins(state, page_id)
        if operation == 'set':
            value = clean_point(point)
            if value is None: placed = placed[1:]
            elif placed: placed = [value, *placed[1:]]
            else: placed = [value]
        elif operation == 'add':
            value = clean_point(point)
            if value is None: raise ValueError('Choose a point to add')
            if len(placed) >= MAX_PINS: raise ValueError(f'A note holds at most {MAX_PINS} pins')
            placed = [*placed, value]
        else:
            if type(index) is not int or not 0 <= index < len(placed):
                raise ValueError('Choose a saved pin to remove')
            placed = placed[:index] + placed[index + 1:]
        if placed == pins(state, page_id): return read(root, identifier)
        state['undo'] = (state['undo'] + [current])[-LOCATION_HISTORY:]
        state['redo'] = []
        state['points'].pop(page_id, None); state['extras'].pop(page_id, None)
        if placed:
            state['points'][page_id] = placed[0]
            if placed[1:]: state['extras'][page_id] = placed[1:]
    elif operation in ('undo', 'redo'):
        previous = state[operation]
        if not previous: raise ValueError('No location change to '+operation)
        other = 'redo' if operation == 'undo' else 'undo'
        state[other].append(current)
        restored = previous.pop()
        state['points'], state['extras'] = restored['points'], restored['extras']
    else:
        raise ValueError('Unknown location operation')
    data = encoded(state)
    if len(data) > MAX_LOCATION_BYTES: raise ValueError('Location history exceeds 512 KiB')
    path = folder / '.import' / 'locations.json'
    total = sum(path.stat().st_size for row in list_batches(root)['batches']
                for _, path in tree_files(batch_folder(root, row['id'], row['trash'])))
    # atomic_write_json uses pretty JSON; account for the exact serialized size.
    size = len((json.dumps(state, indent=2, ensure_ascii=False)+'\n').encode('utf-8'))
    if size > MAX_LOCATION_BYTES or total - (path.stat().st_size if path.exists() else 0) + size > MAX_STORE:
        raise ValueError('Lore location storage budget exceeded')
    atomic_write_json(str(path), state)
    return read(root, identifier)


@synchronized
def mapped_pages(root):
    """Active import locations for the shared lore overlay, never a second store."""
    features, warnings = [], []
    try: folder = safe_folder(root, ACTIVE)
    except ValueError as error: return [], [str(error)]
    if not folder.exists(): return features, warnings
    # A note merged with the world's own place and given no pin of its own
    # sits where that place is (world/lore_merges.py).
    from .lore_merges import _read as read_merges
    merges = read_merges(root)['merges']
    places = None
    for child in sorted(folder.iterdir()):
        if not re.fullmatch(r'lore-[a-f0-9]{32}', child.name): continue
        try:
            batch = batch_folder(root, child.name)
            # Validate directory/file boundaries before reading any imported state.
            tree_files(batch)
            report = report_at(batch)
            state = locations_at(batch, report)
            for page in report['pages']:
                # Pin 0 keeps the page's own feature id; each further pin is
                # its own marker, numbered, pointing at the same page.
                points = pins(state, page['id'])
                merged = merges.get(child.name+':'+page['id'])
                # A faction names an organisation. Its realm may expose a
                # seat for navigation, but the faction's pins are authored.
                if (not points and merged and page.get('entity_type') != 'faction'
                        and page['id'] in report.get('selected', [])):
                    if places is None:
                        from .gazetteer import build_gazetteer_index
                        places = {row['id']: row for row in build_gazetteer_index(root).get('entries') or []}
                    entry = places.get(merged.get('entity')) or {}
                    if isinstance(entry.get('lat'), (int, float)) and isinstance(entry.get('lon'), (int, float)):
                        points = [dict(lat=float(entry['lat']), lon=float(entry['lon']))]
                for number, point in enumerate(points):
                    features.append(dict(id='imported_'+child.name+'_'+page['id']+(f'_pin{number + 1}' if number else ''),
                        batch_id=child.name, page_id=page['id'], name=page['title'], pin=number + 1,
                        kind=page['kind'], entity_type=page.get('entity_type', 'note'), **point))
        except (OSError, ValueError, TypeError, KeyError) as error:
            warnings.append(child.name+': '+str(error))
    return features, warnings
