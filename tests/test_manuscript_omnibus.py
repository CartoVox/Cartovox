"""Ordered multi-book output, immutable source and interrupted-snapshot regression."""
import base64
import io
import json
import zipfile
from pathlib import Path

import pytest

from world.manuscript import create_book, create_chapter, ManuscriptError
from world.manuscript import omnibus


def fixture_world(tmp_path):
    world = tmp_path / 'world'
    world.mkdir()
    for title, prose in [('First', 'First final prose'), ('Second', 'Second final prose')]:
        book = create_book(str(world), title)
        create_chapter(str(world), book['id'], 'Shared chapter title', markdown=prose)
    return world


def sources(world):
    return {str(path.relative_to(world)): path.read_bytes() for path in world.rglob('*')
            if path.is_file() and 'renders' not in path.parts}


@pytest.mark.parametrize('form', omnibus.OMNIBUS_FORMATS)
def test_ordered_omnibus_preserves_sources_and_metadata(tmp_path, form):
    world = fixture_world(tmp_path)
    before = sources(world)
    result = omnibus.export_omnibus(str(world), ['Second', 'First'], form, 'Collected')
    data = Path(result['path']).read_bytes()
    if form in ('docx', 'epub'):
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            metadata = json.loads(archive.read('cartovox/omnibus.json'))
            if form == 'epub':
                assert archive.infolist()[0].filename == 'mimetype'
                assert archive.infolist()[0].compress_type == zipfile.ZIP_STORED
                assert b'../cartovox/omnibus.json' in archive.read('OEBPS/content.opf')
            else:
                assert b'Extension="json"' in archive.read('[Content_Types].xml')
            text = (archive.read('word/document.xml').decode() if form == 'docx' else
                    '\n'.join(archive.read(name).decode() for name in sorted(archive.namelist())
                              if name.startswith('OEBPS/chapter-')))
    else:
        text = data.decode()
        metadata = json.loads(base64.b64decode(text.split('cartovox-omnibus-metadata-base64 ')[1].split(' -->')[0]))
    assert text.index('Book 1: Second') < text.index('Second final prose') < text.index('Book 2: First') < text.index('First final prose')
    assert [book['id'] for book in metadata['books']] == ['Second', 'First']
    assert metadata['books'][0]['manifest']['chapters'][0]['title'] == 'Shared chapter title'
    assert metadata['books'][0]['source_sha256']
    assert result['chapters'] == 2
    assert sources(world) == before
    assert omnibus.export_omnibus(str(world), ['First'], form)['path'] != result['path']


def test_omnibus_refuses_changing_snapshot(tmp_path, monkeypatch):
    world = fixture_world(tmp_path)
    render = omnibus._book_docx
    def changed(*args):
        data = render(*args)
        chapter = next((world / 'codex' / 'novels' / 'First').glob('*.md'))
        chapter.write_text('Concurrent edit')
        return data
    monkeypatch.setattr(omnibus, '_book_docx', changed)
    with pytest.raises(ManuscriptError, match='changed during export'):
        omnibus.export_omnibus(str(world), ['First', 'Second'], 'docx')
    assert not (world / 'renders').exists()


@pytest.mark.parametrize('books, form', [(['First', 'First'], 'docx'), ([], 'docx'), (['First'], 'scrivener')])
def test_omnibus_rejects_ambiguous_or_unsupported_selection(tmp_path, books, form):
    world = fixture_world(tmp_path)
    with pytest.raises(ManuscriptError):
        omnibus.export_omnibus(str(world), books, form)


def test_omnibus_browser_module_flushes_latest_typing_before_download():
    from test_manuscript_module import _run, SAVING_HARNESS
    harness = SAVING_HARNESS.replace("requestTextInput: async () => 'Typed'", "requestTextInput: async options => options.initial")
    result = _run(harness + '''
        controller.onInput({ target: { value: 'Omnibus prose' } });
        const exporting = controller.exportBook('omnibus-docx');
        await saveStarted;
        const early = exportEvents.length;
        controller.onInput({ target: { value: 'Omnibus latest typing' } });
        releaseSave();
        await exporting;
        return {early, exportEvents};
    ''')
    assert result['early'] == 0
    assert result['exportEvents'][0]['text'] == 'Omnibus latest typing'
    from urllib.parse import urlparse, parse_qs
    query = parse_qs(urlparse(result['exportEvents'][0]['url']).query)
    assert json.loads(query['books'][0]) == ['Book']
    assert query['format'] == ['docx']
    assert query['title'] == ['Omnibus']


def test_omnibus_html_embeds_world_figure_for_standalone_download(tmp_path):
    world = fixture_world(tmp_path)
    (world / '01_relief.png').write_bytes(b'figure bytes')
    create_chapter(str(world), 'First', 'Map', markdown='![[01_relief.png|A map]]')
    before = sources(world)
    exported = omnibus.export_omnibus(str(world), ['First', 'Second'], 'html')
    text = Path(exported['path']).read_text()
    assert 'data:image/png;base64,' + base64.b64encode(b'figure bytes').decode() in text
    assert '../../01_relief.png' not in text
    assert 'A map' in text
    assert sources(world) == before


def test_omnibus_json_selection_preserves_punctuated_book_identity(tmp_path):
    world = fixture_world(tmp_path)
    book = create_book(str(world), 'Book, with comma')
    create_chapter(str(world), book['id'], 'One', markdown='Punctuated identity prose')
    result = omnibus.export_omnibus(str(world), json.dumps([book['id'], 'First']), 'markdown')
    assert 'Punctuated identity prose' in Path(result['path']).read_text()


def test_omnibus_read_route_download_and_invalid_format(tmp_path):
    from studio_routes.world_read import dispatch_world_read_route
    world = fixture_world(tmp_path)
    response = dispatch_world_read_route('/api/worlds/world/manuscript/export',
        query={'books': [json.dumps(['Second', 'First'])], 'format': ['markdown'], 'title': ['Collected']},
        worlds_root=str(tmp_path))
    assert response.download_name == 'omnibus.md'
    rejected = dispatch_world_read_route('/api/worlds/world/manuscript/export',
        query={'books': ['First'], 'format': ['scrivener']}, worlds_root=str(tmp_path))
    assert rejected.status == 400


def test_omnibus_refuses_missing_recorded_chapter(tmp_path):
    world = fixture_world(tmp_path)
    next((world / 'codex' / 'novels' / 'First').glob('*.md')).unlink()
    with pytest.raises(ManuscriptError, match='missing or unreadable'):
        omnibus.export_omnibus(str(world), ['First', 'Second'], 'markdown')


@pytest.mark.parametrize('changed_kind', ['manifest', 'figure'])
def test_omnibus_refuses_metadata_and_figure_snapshot_changes(tmp_path, monkeypatch, changed_kind):
    world = fixture_world(tmp_path)
    image = world / '01_relief.png'
    image.write_bytes(b'original figure')
    create_chapter(str(world), 'First', 'Map', markdown='![[01_relief.png|Map]]')
    render = omnibus._book_html
    def changed(*args):
        data = render(*args)
        if changed_kind == 'figure':
            image.write_bytes(b'changed figure')
        else:
            path = world / 'codex' / 'novels' / 'First' / 'manuscript.json'
            manifest = json.loads(path.read_text())
            manifest['chapters'].reverse()
            path.write_text(json.dumps(manifest))
        return data
    monkeypatch.setattr(omnibus, '_book_html', changed)
    with pytest.raises(ManuscriptError, match='changed during export'):
        omnibus.export_omnibus(str(world), ['First', 'Second'], 'html')
    assert not (world / 'renders').exists()


@pytest.mark.parametrize('form', omnibus.OMNIBUS_FORMATS)
def test_omnibus_leaves_out_a_missing_figure_like_a_single_book(tmp_path, form):
    world = fixture_world(tmp_path)
    create_chapter(str(world), 'First', 'Map', markdown='Before ![[renders/manuscript/figures/gone.png|Gone]] after')
    result = omnibus.export_omnibus(str(world), ['First', 'Second'], form)
    assert Path(result['path']).stat().st_size and result['chapters'] == 3


def test_omnibus_download_removes_its_one_off_file_once_sent(tmp_path):
    import studio
    from studio_routes.world_read import dispatch_world_read_route
    world = fixture_world(tmp_path)
    response = dispatch_world_read_route('/api/worlds/world/manuscript/export',
        query={'books': [json.dumps(['Second', 'First'])], 'format': ['docx']}, worlds_root=str(tmp_path))
    assert response.remove_after and Path(response.path).is_file()
    handler = studio.StudioHandler.__new__(studio.StudioHandler)
    sent = []
    handler._send_file = lambda path, *args, **kwargs: sent.append(Path(path).read_bytes()[:2])
    handler._send_registered_response(response)
    assert sent == [b'PK'] and not Path(response.path).exists()
    single = dispatch_world_read_route('/api/worlds/world/manuscript/export',
        query={'book': ['First'], 'format': ['markdown']}, worlds_root=str(tmp_path))
    assert not single.remove_after
