"""Local portable exports feed the existing additive lore review, never a new store."""
from __future__ import annotations
import base64
import hashlib
from html.parser import HTMLParser
import io
import json
from pathlib import PurePosixPath
import posixpath
import re
import stat
from urllib.parse import unquote, urlsplit
import zipfile

APPS = {'world-anvil':'World Anvil', 'kanka':'Kanka', 'legendkeeper':'LegendKeeper', 'campfire':'Campfire'}
MAX_INPUT = 18 * 1024 * 1024
MAX_EXPANDED = 32 * 1024 * 1024
MAX_MEMBERS = 500
LOSS_NOTE = ('Portable lore only: text, headings, lists, safe links and included images become editable pages. '
             'Native maps, boards, permissions, calendars, relationships, interactive blocks and layout are not reconstructed. '
             'Original export bytes are retained. Nothing is fetched from the source service. Review private/GM text before sharing.')


class PortableHTML(HTMLParser):
    """Read HTML as inert Markdown; never hand source markup to the browser."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []; self.title = []; self.heading = []; self.hidden = []
        self.in_title = False; self.in_h1 = False; self.links = []

    def handle_starttag(self, tag, attrs):
        if tag in ('script','style','iframe','object','template','svg','nav'):
            self.hidden.append(tag); return
        if self.hidden: return
        attrs = dict(attrs)
        if tag == 'title': self.in_title = True; return
        if tag == 'h1': self.in_h1 = True
        if tag in ('p','div','section','article','blockquote','tr','ul','ol'):
            self.parts.append('\n\n')
        elif re.fullmatch('h[1-6]', tag): self.parts.append('\n\n' + '#' * int(tag[1]) + ' ')
        elif tag == 'br': self.parts.append('\n')
        elif tag == 'li': self.parts.append('\n- ')
        elif tag in ('strong','b'): self.parts.append('**')
        elif tag in ('em','i'): self.parts.append('*')
        elif tag == 'a':
            href = attrs.get('href', '')
            self.links.append(href); self.parts.append('[')
        elif tag == 'img':
            src = attrs.get('src', '')
            self.parts.append('![' + literal(attrs.get('alt','Image')) + '](' + safe_destination(src) + ')')
        elif tag in ('td','th'): self.parts.append(' | ')

    def handle_endtag(self, tag):
        if self.hidden:
            if tag == self.hidden[-1]: self.hidden.pop()
            return
        if tag == 'title': self.in_title = False; return
        if tag == 'h1': self.in_h1 = False
        if tag == 'a' and self.links: self.parts.append('](' + safe_destination(self.links.pop()) + ')')
        elif tag in ('strong','b'): self.parts.append('**')
        elif tag in ('em','i'): self.parts.append('*')
        elif tag in ('p','div','section','article','li','tr') or re.fullmatch('h[1-6]', tag): self.parts.append('\n\n')

    def handle_data(self, data):
        if self.hidden: return
        if self.in_title: self.title.append(data); return
        if self.in_h1: self.heading.append(data)
        self.parts.append(literal(data))


def literal(text):
    return re.sub(r'([\\`*_{}\[\]<>])', r'\\\1', str(text))


def safe_destination(value):
    value = str(value).strip()
    parsed = urlsplit(value)
    if parsed.scheme.lower() not in ('','http','https','mailto') or value.startswith('//'):
        return '#unsupported-link'
    return value.replace(' ', '%20').replace('(', '%28').replace(')', '%29').replace('<','%3C').replace('>','%3E')


def html_page(text, fallback):
    parser = PortableHTML(); parser.feed(text); parser.close()
    title = ''.join(parser.heading or parser.title).strip() or fallback
    body = re.sub(r'\n[ \t]*\n(?:[ \t]*\n)+', '\n\n', ''.join(parser.parts)).strip()
    return title, body + '\n'


def checked_archive(raw):
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
        rows = archive.infolist()
        if len(rows) > MAX_MEMBERS: raise ValueError('Portable export has more than 500 archive members')
        names = set(); total = 0
        for row in rows:
            name = row.filename
            if row.orig_filename != name: raise ValueError('Portable archive contains an unsafe path')
            if ('\\' in name or name.startswith('/') or any(p in ('..','') for p in name.rstrip('/').split('/'))
                    or re.search(r'[\x00-\x1f\x7f]', name) or len(name) > 512
                    or re.match(r'^[a-zA-Z]:', name)):
                raise ValueError('Portable archive contains an unsafe path')
            if name.casefold() in names: raise ValueError('Portable archive has duplicate paths')
            names.add(name.casefold())
            mode = row.external_attr >> 16
            if stat.S_ISLNK(mode) or (stat.S_IFMT(mode) and not (stat.S_ISREG(mode) or stat.S_ISDIR(mode))):
                raise ValueError('Portable archive contains a symbolic link or special file')
            if row.flag_bits & 1: raise ValueError('Encrypted portable archives are unsupported')
            total += row.file_size
            if total > MAX_EXPANDED: raise ValueError('Portable export expands beyond 32 MiB')
        return archive
    except zipfile.BadZipFile as error:
        raise ValueError('Portable export ZIP is damaged or incomplete') from error


def json_rows(app, text, path):
    """Explicit article/entry envelopes; unknown native schemas are never guessed."""
    from . import lore_import as li
    try: data = json.loads(text)
    except (ValueError, RecursionError) as error: raise ValueError('Portable article JSON is invalid or too deeply nested') from error
    if app == 'world-anvil':
        rows = data.get('articles', data) if isinstance(data, dict) else data
        if isinstance(rows, dict) and isinstance(rows.get('title'), str): rows = [rows]
        elif isinstance(rows, dict): rows = list(rows.values())
    elif app == 'kanka':
        rows = data.get('data', data) if isinstance(data, dict) else data
        rows = rows if isinstance(rows, list) else [rows]
    else:
        raise ValueError('Use the portable Markdown/HTML export for LegendKeeper or Campfire, not its native project JSON')
    if not isinstance(rows, list) or not rows or len(rows) > li.MAX_PAGES:
        raise ValueError(f'Portable JSON needs 1–{li.MAX_PAGES} article or entry objects')
    out = []
    for row in rows:
        if not isinstance(row, dict): raise ValueError('Portable JSON article/entry must be an object')
        if app == 'kanka' and isinstance(row.get('entity'), dict):
            row = {**row['entity'], **{k:v for k,v in row.items() if k != 'entity'}}
        title = row.get('title') if app == 'world-anvil' else row.get('name')
        if not isinstance(title, str) or not title.strip(): raise ValueError('Portable JSON article/entry needs its title or name')
        body = next((row[k] for k in ('content','entry','entry_raw','description_raw','description','body') if isinstance(row.get(k), str)), '')
        if '<' in body and '>' in body: _, body = html_page(body, title)
        # BBCode remains visible rather than an inaccurate interpretation of private blocks.
        unknown = {k:v for k,v in row.items() if k not in ('title','name','content','entry','entry_raw','description_raw','description','body')}
        if unknown: body += '\n\n## Source metadata\n\n```json\n' + json.dumps(unknown, ensure_ascii=False, indent=2).replace('```','\\u0060\\u0060\\u0060') + '\n```\n'
        out.append((title, '# ' + literal(title) + '\n\n' + body, 'note'))
    return out


def decode(files, app):
    from . import lore_import as li
    if not isinstance(app, str) or app not in APPS: raise ValueError('Choose a supported lore source')
    if not isinstance(files, list) or not 1 <= len(files) <= li.MAX_FILES: raise ValueError('Choose 1–50 portable export files')
    sources = []; units = []; total = 0; skipped = []; attachments = []; attachment_bytes = 0; text_bytes = 0; member_count = 0; expanded = 0
    for index, item in enumerate(files):
        if not isinstance(item, dict) or set(item) != {'name','data'}: raise ValueError('Invalid source file')
        name = item['name']; encoded = item['data']
        if (not isinstance(name, str) or not name.strip() or len(name) > 180 or '/' in name or '\\' in name
                or re.search(r'[\x00-\x1f\x7f]', name)): raise ValueError('Use a plain portable source filename up to 180 characters')
        if not isinstance(encoded, str) or len(encoded) > 4 * ((MAX_INPUT + 2)//3): raise ValueError('Portable source exceeds 18 MiB')
        try: raw = base64.b64decode(encoded, validate=True)
        except ValueError as error: raise ValueError('Invalid portable source bytes') from error
        total += len(raw)
        if total > MAX_INPUT: raise ValueError('Portable source files exceed 18 MiB in total')
        extension = PurePosixPath(name).suffix.lower()
        original = dict(name=name, data=encoded, raw=raw, text='', extension=extension, external_pages=[], external_attachments=[])
        sources.append(original)
        if extension == '.zip':
            try:
                with checked_archive(raw) as archive:
                    members = [(row.filename, archive.read(row)) for row in archive.infolist() if not row.is_dir()]
            except (zipfile.BadZipFile, RuntimeError, NotImplementedError) as error:
                raise ValueError('Portable export ZIP is damaged or uses unsupported compression') from error
        else: members = [(name, raw)]
        member_count += len(members); expanded += sum(len(content) for _, content in members)
        if member_count > MAX_MEMBERS or expanded > MAX_EXPANDED: raise ValueError('Portable selection exceeds 500 members or 32 MiB expanded')
        portable_paths = {path for path, _ in members if PurePosixPath(path).suffix.lower() in ('.md','.markdown','.html','.htm','.json')}
        for path, content in members:
            suffix = PurePosixPath(path).suffix.lower()
            label = f'{name}: {path}' if extension == '.zip' else name
            if extension == '.zip' and ((PurePosixPath(path).name.lower() == 'index.html' and len(portable_paths) > 1) or
                    (suffix in ('.html','.htm') and any(str(PurePosixPath(path).with_suffix(other)) in portable_paths for other in ('.json','.md','.markdown')))):
                skipped.append(label); continue
            if suffix in li.ATTACHMENT_SIGNATURES:
                if not content.startswith(li.ATTACHMENT_SIGNATURES[suffix]): raise ValueError(f'{label}: invalid image signature')
                if suffix == '.webp' and content[8:12] != b'WEBP': raise ValueError(f'{label}: invalid WebP signature')
                attachment_bytes += len(content)
                if len(content)>li.MAX_ATTACHMENT_BYTES or attachment_bytes>li.MAX_ATTACHMENTS_BYTES: raise ValueError('Portable images exceed 8 MiB each or 16 MiB in total')
                filename = hashlib.sha256(f'{index}:{path}'.encode()).hexdigest()[:12] + '-' + li.page_filename(PurePosixPath(path).stem, 1)[:-3] + suffix
                asset = dict(name=filename, raw=content, attachment=True, extension=suffix)
                original['external_attachments'].append(asset)
                attachments.append((index, path, filename)); continue
            if (suffix not in ('.md','.markdown','.html','.htm','.json','.docx') or
                    (app == 'kanka' and suffix == '.json' and (path.startswith(('settings/','gallery/')) or PurePosixPath(path).name in ('campaign.json','info.json')))):
                skipped.append(label); continue
            if suffix == '.docx':
                if app != 'campfire': raise ValueError('DOCX lore elements are supported in the Campfire adapter')
                # Bound the Office container before the existing validated text reader.
                with checked_archive(content): pass
                from .writing_interchange import _docx_to_markdown
                text = _docx_to_markdown(content)
            else:
                try: text = content.decode('utf-8-sig')
                except UnicodeError as error: raise ValueError(f'{label}: portable text must be UTF-8') from error
            if any(ord(c)<32 and c not in '\n\r\t' for c in text): raise ValueError(f'{label}: unsupported control character')
            text_bytes += len(text.encode('utf-8'))
            if len(text.encode('utf-8'))>li.MAX_FILE_BYTES or text_bytes>li.MAX_BYTES: raise ValueError('Portable text exceeds 512 KiB per member or 2 MiB in total; export a smaller selection')
            if suffix in ('.html','.htm'):
                title, body = html_page(text, PurePosixPath(path).stem); rows = [(title, body, 'note')]
                if not body.strip(): skipped.append(label); continue
            elif suffix == '.json':
                rows = json_rows(app, text, path)
            else:
                front = li._front_page(PurePosixPath(path).name, text)
                rows = [(front['title'], text, front['kind'])]
            for title, body, kind in rows:
                page = dict(source=index, row=len(units)+1, title=title, kind=kind, aliases=[], markdown=body,
                            fields={}, unknown=[], source_coordinates={}, error=li.title_error(title) or ('' if body.strip() else 'The page is empty.'),
                            warnings=[f'From {APPS[app]} export member {path}. Native semantics are not reconstructed. BBCode and source IDs remain text; private/GM material may be included.'], source_member=path)
                if suffix in ('.md','.markdown'):
                    fields, problem = li.clean_fields(front['extra'])
                    page.update(aliases=front['aliases'], source_coordinates=front['coordinates'], fields=fields)
                    page['error'] = page['error'] or problem
                    if len(page['aliases'])>30 or any(len(a)>120 for a in page['aliases']): page['error']='Use at most 30 aliases, each up to 120 characters.'
                original['external_pages'].append(page); units.append(page)
                if len(units)>li.MAX_PAGES: raise ValueError(f'Portable export has more than {li.MAX_PAGES} pages; export a smaller selection')
    if not units: raise ValueError('No portable lore pages found; choose Markdown/HTML exports, or World Anvil/Kanka article JSON')
    paths = {}; names = {}
    for page in units: paths.setdefault((page['source'],page['source_member']), []).append(page['title'])
    for source, path, filename in attachments: names[(source,path)] = filename
    for page in units:
        def resolve(match):
            image, label, href = match.groups(); parsed = urlsplit(href.strip('<>'))
            if parsed.scheme or href.startswith('//'): return match.group(0)
            path = posixpath.normpath(posixpath.join(posixpath.dirname(page['source_member']), unquote(parsed.path)))
            key = (page['source'],path)
            if image and key in names: return '![[' + names[key] + ']]'
            titles = paths.get(key, [])
            if not image and len(titles)==1 and not re.search(r'[\[\]|\n]',titles[0]): return '[[' + titles[0] + ']]'
            page['warnings'].append('Unresolved local link or image retained: ' + href[:180]); return match.group(0)
        page['markdown'] = re.sub(r'(!?)\[([^\]\n]*)\]\(([^)\n]*)\)', resolve, page['markdown'])
        if re.search(r'!\[[^\]]*\]\(https?://', page['markdown']): page['warnings'].append('Remote image is not downloaded; retain it separately before working offline.')
        if len(page['markdown'].encode())>li.MAX_FILE_BYTES: page['error']='Converted page exceeds 512 KiB.'
    for original in sources:
        original['adapter_skipped'] = skipped
    return sources
