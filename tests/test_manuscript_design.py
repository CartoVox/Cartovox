"""Book design is bounded, portable, and shared with the world card."""
import json
import shutil
import subprocess
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
from PIL import Image

from world.manuscript import (ManuscriptError, book_showcase, create_book, create_chapter,
    count_words, delete_book, export_book, normalise_style, rename_book, set_book_showcase, set_book_style)

ROOT = Path(__file__).resolve().parents[1]


def test_layout_hints_do_not_change_word_counts_or_exported_captions(tmp_path):
    plain = 'Across the sea.\n\n![[01_relief.png|The sea routes]]'
    styled = '<!-- atlas:layout align=center indent=2 -->\n' + plain.replace(
        'The sea routes]]', 'The sea routes|width=50|align=right]]') + '\n\n<!-- atlas:pagebreak -->'
    assert count_words(styled) == count_words(plain)
    create_book(str(tmp_path), 'Book')
    create_chapter(str(tmp_path), 'Book', 'Arrival', markdown=styled)
    output = export_book(str(tmp_path), 'Book', 'markdown')
    markdown = Path(output['path']).read_text()
    assert '![The sea routes](../../01_relief.png)' in markdown
    assert 'width=50' not in markdown and 'align=right' not in markdown


def test_cover_validation_and_card_follow_book_edits_and_rename(tmp_path):
    create_book(str(tmp_path), 'Book')
    Image.new('RGB', (300, 150), 'teal').save(tmp_path / '01_relief.png')
    set_book_style(str(tmp_path), 'Book', {'cover_image': '01_relief.png', 'cover_title': 'The Green Sea', 'cover_position': 'bottom'})
    set_book_showcase(str(tmp_path), 'Book', 'book')
    assert book_showcase(str(tmp_path))['style']['cover_title'] == 'The Green Sea'
    rename_book(str(tmp_path), 'Book', 'Voyages')
    assert book_showcase(str(tmp_path))['book'] == 'Voyages'
    set_book_showcase(str(tmp_path), 'Voyages', 'map')
    assert book_showcase(str(tmp_path))['kind'] == 'map'
    delete_book(str(tmp_path), 'Voyages')
    assert book_showcase(str(tmp_path)) is None
    for patch in [{'cover_image': '../secret.png'}, {'cover_background': 'red;display:none'},
                  {'cover_shade': 100}, {'page_start': 0}, {'cover_align': 'fixed'}]:
        with pytest.raises(ManuscriptError): normalise_style(patch)


def test_docx_retains_figures_links_layout_and_separate_cover_section(tmp_path):
    create_book(str(tmp_path), 'Book')
    Image.new('RGB', (300, 150), 'teal').save(tmp_path / '01_relief.png')
    create_chapter(str(tmp_path), 'Book', 'Arrival', markdown='''<!-- atlas:layout align=right indent=2 -->
The shore [field notes](https://example.com/notes).

![[01_relief.png|Routes across the sea|width=50|align=left]]

<!-- atlas:pagebreak -->

Last words after the break.
''')
    set_book_style(str(tmp_path), 'Book', {'cover_image': '01_relief.png', 'header': 'custom',
        'header_text': '{author} · {chapter}', 'author': 'Mara', 'footer': 'custom',
        'footer_text': '{title} / {page}', 'header_align': 'right', 'footer_align': 'left', 'page_start': 7})
    output = export_book(str(tmp_path), 'Book', 'docx')
    ns = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
    with zipfile.ZipFile(output['path']) as archive:
        for name in archive.namelist():
            if name.endswith(('.xml', '.rels')): ET.fromstring(archive.read(name))
        root = ET.fromstring(archive.read('word/document.xml'))
        assert len(root.findall('.//w:sectPr', ns)) == 2
        assert len(root.findall('.//w:drawing', ns)) == 2
        assert root.find('.//w:hyperlink', ns) is not None
        xml = archive.read('word/document.xml').decode()
        assert 'Routes across the sea' in xml and 'width=50' not in xml
        assert 'w:left="960"' in xml and 'w:start="7"' in xml
        assert 'Last words after the break.' in xml and 'atlas:layout' not in xml
        assert 'https://example.com/notes' in archive.read('word/_rels/document.xml.rels').decode()
        assert 'STYLEREF' in archive.read('word/header1.xml').decode()
        assert 'PAGE' in archive.read('word/footer1.xml').decode()


@pytest.mark.skipif(not shutil.which('node'), reason='Node is required for editor round trips')
def test_editor_round_trip_preserves_layout_caption_and_web_links():
    script = r'''
      const kit = require('./web/vendor/atlas-editor.min.js');
      const design = require('./web/manuscript-design.js');
      const source = '<!-- atlas:layout align=center indent=2 -->\nA **bold** [reference](https://example.com).\n\n<!-- atlas:pagebreak -->\n\n![[01_relief.png|A sea|width=50|align=right]]';
      const doc = kit.parseMarkdown(source);
      const text = kit.serializeMarkdown(doc);
      if (!doc.eq(kit.parseMarkdown(text))) throw Error('Layout did not round trip');
      console.log(JSON.stringify({ text, attrs: doc.firstChild.attrs,
        figure: design.figureOptions('A sea|width=50|align=right'),
        cover: design.coverHtml('w', {title:'<script>bad</script>'}, {cover_image:'../secret.png'}) }));
    '''
    result = subprocess.run(['node', '-e', script], cwd=ROOT, capture_output=True, text=True, check=True)
    value = json.loads(result.stdout)
    assert value['attrs']['align'] == 'center' and value['attrs']['indent'] == 2
    assert '<!-- atlas:pagebreak -->' in value['text']
    assert value['figure'] == {'caption': 'A sea', 'width': 50, 'align': 'right'}
    assert '<script>' not in value['cover'] and '../secret.png' not in value['cover']


def test_rulebook_style_is_bounded_persisted_and_word_cover_stays_single_column(tmp_path):
    from world.manuscript import list_manuscript
    create_book(str(tmp_path), 'Brew')
    create_chapter(str(tmp_path), 'Brew', 'Marsh', markdown='The final lantern.\n')
    set_book_style(str(tmp_path), 'Brew', {'page_layout': 'rulebook', 'page_theme': 'ink'})
    style = list_manuscript(str(tmp_path))['books'][0]['style']
    assert style['page_layout'] == 'rulebook' and style['page_theme'] == 'ink'
    for key in ('page_layout', 'page_theme'):
        with pytest.raises(ManuscriptError): normalise_style({key: 'arbitrary-css'})
    output = export_book(str(tmp_path), 'Brew', 'docx')
    ns = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
    with zipfile.ZipFile(output['path']) as archive:
        root = ET.fromstring(archive.read('word/document.xml'))
        sections = root.findall('.//w:sectPr', ns)
        assert sections[0].find('w:cols', ns) is None
        assert sections[-1].find('w:cols', ns).get(f"{{{ns['w']}}}num") == '2'
