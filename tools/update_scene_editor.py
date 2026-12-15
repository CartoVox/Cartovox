"""Generate Scene Studio's editor from the World Render Studio source."""
import argparse
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRAGMENT = ROOT / 'web/scene-editor.html'


class _Editor(HTMLParser):
    """Locate the matching closing tag without serialising away HTML details."""
    depth = 0
    start = end = None

    def handle_starttag(self, tag, attrs):
        if tag != 'details':
            return
        if dict(attrs).get('id') == 'render-studio':
            if self.start is not None:
                raise ValueError('Duplicate Render Studio')
            self.start = self.getpos()
        elif not self.depth:
            return
        self.depth += 1

    def handle_endtag(self, tag):
        if tag == 'details' and self.depth:
            self.depth -= 1
            if not self.depth:
                self.end = self.getpos()


def editor_fragment():
    source = (ROOT / 'web/index.html').read_text(encoding='utf-8')
    parsed = _Editor()
    parsed.feed(source)
    parsed.close()
    if not parsed.start or not parsed.end:
        raise ValueError('Missing or incomplete Render Studio')
    lines = source.splitlines(keepends=True)

    def offset(position):
        line, column = position
        return sum(map(len, lines[:line - 1])) + column

    start, end = offset(parsed.start), offset(parsed.end)
    return ('<!-- Generated from web/index.html by tools/update_scene_editor.py -->\n'
            + source[start:source.index('>', end) + 1] + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    fragment = editor_fragment()
    if args.check:
        if not FRAGMENT.exists() or FRAGMENT.read_text(encoding='utf-8') != fragment:
            raise SystemExit('Run python tools/update_scene_editor.py')
    else:
        FRAGMENT.write_text(fragment, encoding='utf-8')
