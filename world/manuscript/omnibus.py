"""Read-only, ordered multi-book documents using the portable book exporters."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import tempfile
import zipfile
from typing import Any

from .base import EXPORT_DIR, MANIFEST_NAME, ManuscriptError
from .storage import _book_dir, _load_manifest, clean_title
from .book_language import book_language, words
from .planning import dramatis_text, facts_at_end
from .storage import book_series_facts
from .figures import figure_file, is_figure_path
from .export import _book_pages, _book_docx, _book_markdown, _book_html, _book_epub

OMNIBUS_FORMATS = ('docx', 'markdown', 'html', 'epub')


def _fingerprint(folder, manifest):
    paths = [MANIFEST_NAME] + [row['file'] + '.md' for row in manifest['chapters']]
    result = {}
    for name in paths:
        try:
            with open(os.path.join(folder, name), 'rb') as handle:
                result[name] = hashlib.sha256(handle.read()).hexdigest()
        except OSError as exc:
            raise ManuscriptError(f'Selected book source is missing or unreadable: {name}') from exc
    return result


def export_omnibus(world_dir: str, books: Any, fmt: Any, title: Any = 'Omnibus',
                   lang: Any = None) -> dict[str, Any]:
    """Export the caller's book order; abort if any selected source changes."""
    form = str(fmt).strip().lower()
    if form not in OMNIBUS_FORMATS:
        raise ManuscriptError('Omnibus format must be docx, markdown, html or epub')
    if isinstance(books, str):
        try:
            ids = json.loads(books) if books.lstrip().startswith('[') else books.split(',')
        except (ValueError, TypeError) as exc:
            raise ManuscriptError('Invalid omnibus book selection') from exc
    else:
        ids = books
    if not isinstance(ids, list) or any(not isinstance(book, str) or not book for book in ids):
        raise ManuscriptError('Select books by their manuscript identities')
    if not ids or len(ids) > 100 or len(set(ids)) != len(ids):
        raise ManuscriptError('Select 1–100 distinct books in export order')
    title = clean_title(title or 'Omnibus')
    sources, pages, metadata = [], [], []
    for number, book_id in enumerate(ids, 1):
        folder = _book_dir(world_dir, book_id)
        with open(os.path.join(folder, MANIFEST_NAME), 'rb') as handle:
            manifest_sha = hashlib.sha256(handle.read()).hexdigest()
        manifest = _load_manifest(folder, include_missing=True)
        fingerprint = _fingerprint(folder, manifest)
        if fingerprint[MANIFEST_NAME] != manifest_sha:
            raise ManuscriptError('A selected book changed during export. Save and export again.')
        # The collection prints its own words in the first book's language.
        if number == 1:
            code = book_language(manifest['style'], lang)
        chapters = _book_pages(folder, {**manifest, 'style': {**manifest['style'], 'language': code}})
        if not chapters:
            raise ManuscriptError(f'“{manifest["title"]}” has no chapters to export')
        sources.append((folder, manifest, fingerprint))
        metadata.append({'id': str(book_id), 'manifest': manifest, 'source_sha256': fingerprint})
        front = '\n\n'.join(str(manifest['style'].get(key) or '') for key in ('subtitle', 'author')).strip()
        pages.append({'source': f'{book_id}/book', 'markdown': front + '\n',
                      'title': words('Book {number}: {title}', code, number=number, title=manifest['title'])})
        for chapter, page in zip(manifest['chapters'], chapters):
            pages.append({**page, 'source': f'{book_id}/{page["source"]}',
                          'title': f'{manifest["title"]} — {page["title"]}'})
    figure_shas = {}
    for page in pages:
        for figure in re.findall(r'!\[\[([^\]|]+)(?:\|[^\]]*)?\]\]', page['markdown']):
            if is_figure_path(figure) and figure not in figure_shas:
                # A figure that is gone is left out, as a single book's export does.
                data = _figure(world_dir, figure)
                if data is not None:
                    figure_shas[figure] = hashlib.sha256(data).hexdigest()
    # The first book's copyright page and author note serve the collection;
    # its dedication and thanks belong to that book alone.
    # The collection's cast reads its books as one series, in the order chosen.
    cast = ''
    if sources[0][1]['style'].get('dramatis_personae'):
        standing = None
        for folder, manifest, _sha in sources:
            standing = facts_at_end(manifest, book_series_facts(folder, manifest) if standing is None else standing)
        cast = dramatis_text(standing)
    # Its Glossary is the world every selected book links, once.
    glossary = ''
    if sources[0][1]['style'].get('glossary'):
        from .glossary import glossary_rows, glossary_text
        glossary = glossary_text(glossary_rows(world_dir, (page['markdown'] for page in pages)), code)
    combined = {'title': title, 'style': {**sources[0][1]['style'], 'chapter_numbers': False, 'language': code,
                                        '_dramatis': cast, '_glossary': glossary,
                                        'subtitle': '', 'author': '',
                                        'dedication': '', 'acknowledgements': ''}}
    record = json.dumps({'format': 'cartovox-omnibus-v1', 'title': title, 'books': metadata,
                         'figure_sha256': figure_shas,
                         'layout': 'First selected book style; original styles retained in metadata'},
                        ensure_ascii=False).encode('utf-8')
    if form in ('docx', 'epub'):
        data = _book_docx(combined, pages, world_dir) if form == 'docx' else _book_epub(combined, pages, world_dir)
        buffer = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(data)) as source, zipfile.ZipFile(buffer, 'w') as archive:
            for entry in source.infolist():
                payload = source.read(entry.filename)
                if form == 'docx' and entry.filename == '[Content_Types].xml':
                    payload = payload.replace(b'</Types>',
                        b'<Default Extension="json" ContentType="application/json"/></Types>')
                if form == 'epub' and entry.filename == 'OEBPS/content.opf':
                    payload = payload.replace(b'</manifest>',
                        b'<item id="omnibus-metadata" href="../cartovox/omnibus.json" media-type="application/json"/></manifest>')
                archive.writestr(entry, payload)
            archive.writestr('cartovox/omnibus.json', record, compress_type=zipfile.ZIP_DEFLATED)
        data = buffer.getvalue()
        content_type = ('application/vnd.openxmlformats-officedocument.wordprocessingml.document'
                        if form == 'docx' else 'application/epub+zip')
        extension = form
    else:
        if form == 'markdown':
            document = _book_markdown(combined, pages)
            content_type, extension = 'text/markdown; charset=utf-8', 'md'
        else:
            document, figures = _book_html(combined, pages)
            # A standalone downloaded HTML must not depend on world-relative URLs.
            for figure in set(figures) & set(figure_shas):
                encoded = base64.b64encode(_figure(world_dir, figure) or b'').decode('ascii')
                mime = 'image/webp' if figure.lower().endswith('.webp') else 'image/png'
                document = document.replace('../../' + figure, f'data:{mime};base64,' + encoded)
            content_type, extension = 'text/html; charset=utf-8', 'html'
        encoded_record = base64.b64encode(record).decode('ascii')
        data = (document + '\n<!-- cartovox-omnibus-metadata-base64 ' + encoded_record + ' -->\n').encode('utf-8')
    for folder, manifest, fingerprint in sources:
        if _fingerprint(folder, manifest) != fingerprint:
            raise ManuscriptError('A selected book changed during export. Save and export again.')
    for figure, expected in figure_shas.items():
        data_now = _figure(world_dir, figure)
        if data_now is None or hashlib.sha256(data_now).hexdigest() != expected:
            raise ManuscriptError('A selected figure changed during export. Export again.')
    out_dir = os.path.join(world_dir, EXPORT_DIR)
    os.makedirs(out_dir, exist_ok=True)
    # Unique outputs prevent another download from replacing this snapshot;
    # the download removes its file once sent (``temporary``).
    with tempfile.NamedTemporaryFile(prefix='omnibus-', suffix='.' + extension, dir=out_dir, delete=False) as handle:
        handle.write(data)
        path = handle.name
    return {'path': path, 'download_name': 'omnibus.' + extension, 'content_type': content_type,
            'books': len(ids), 'chapters': len(pages) - len(ids), 'temporary': True}


def _figure(world_dir, figure):
    """A figure's bytes, or None when it is missing or unreadable."""
    try:
        with open(figure_file(world_dir, figure), 'rb') as handle:
            return handle.read()
    except OSError:
        return None
