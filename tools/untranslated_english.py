#!/usr/bin/env python3
"""Find visible English in web/*.js that bypasses the interface catalogue.

A script's words reach the reader in their language only through t('…')
(web/interface-language.js) or a data-i18n / data-i18n-attrs marker in the
markup it writes. This reads each script and names the literal words that
do neither, where they land somewhere a reader sees or hears them:

* markup: any string or template that writes HTML, and anything assigned to
  innerHTML / outerHTML or passed to insertAdjacentHTML -- its text nodes
  need data-i18n, its title / aria-label / placeholder / alt need
  data-i18n-attrs;
* text: what is assigned to textContent, innerText, title, placeholder or
  ariaLabel (or given as such in an options object), set with
  setAttribute('title' | 'aria-label' | 'placeholder', …), passed to
  alert / confirm / prompt / createTextNode / new Option, or handed to a
  status helper (status(…), setStatus(…), message(…), toast(…) …).

Words passed into another call (t(…), formatters, lookups) are that call's
business and are not read, nor are literals being compared. What must stay
English -- code, ids, units, brand names, saved data -- is either filtered
here (KEEP_ENGLISH, units, identifiers) or carried in the guard's baseline
(tests/fixtures/untranslated_english.tsv) until someone translates it.

``python3 tools/untranslated_english.py`` lists the offenders by file;
``--write-baseline`` records today's as the guard's baseline.
"""
import argparse
import collections
import html
import json
from html.parser import HTMLParser
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / 'tests/fixtures/untranslated_english.tsv'
# The runtime catalogue itself, and the free CartoVox Reader, whose page
# (free-reader.html) does not load the interface languages.
SKIP_FILES = {'interface-language.js', 'free-reader.js'}

ASSIGN_SINKS = {'textContent', 'innerText', 'title', 'placeholder', 'ariaLabel'}
HTML_SINKS = {'innerHTML', 'outerHTML'}
ATTRIBUTE_SINKS = {'title', 'aria-label', 'placeholder', 'aria-description', 'alt'}
CALL_SINKS = {'alert', 'confirm', 'prompt', 'createTextNode'}
OPTION_KEYS = {'textContent', 'innerText', 'title', 'placeholder', 'ariaLabel', 'aria-label'}
STATUS_CALL = re.compile(r'^(?:set[A-Z]\w*Status|setStatus\w*|status|message|toast|showToast|notice|announce|setMessage|showMessage)$')
SPOKEN = ('title', 'aria-label', 'placeholder', 'alt')
# The app's notices say a caller's words from the catalogue when they are a
# message (web/interaction-state.js notify), as its dialogs do.
SAYING_CALLS = {'announce', 'notice', 'notify'}

# Words that are the same in every language: units and symbols, brand and
# format names. A string made only of these (and numbers) is not English.
UNITS = {
    'km', 'm', 'mm', 'cm', 'mi', 'ft', 'in', 'px', 'kg', 'g', 'Myr', 'Gyr', 'Ma', 'yr', 'AU', 'K',
    'C', 'F', 'hPa', 'mb', 'kph', 'mph', 'h', 'min', 's', 'ms', 'x', 'pt', 'dpi', 'MB', 'GB', 'KB',
    'kB', 'B', 'N', 'S', 'E', 'W', 'NE', 'NW', 'SE', 'SW', 'ENE', 'ESE', 'WNW', 'WSW', 'NNE', 'NNW',
    'SSE', 'SSW', 'lat', 'lon', 'deg', 'rad', 'Hz', 'kHz', 'mm/yr', 'km²', 'mi²', 'm²',
}
KEEP_ENGLISH = {
    'Aa', 'Ctrl', 'Cmd', 'Alt', 'Shift', 'esc', 'Esc', 'STL', 'OBJ',
    'CartoVox', 'Delta', 'Discord', 'PNG', 'SVG', 'PDF', 'JSON', 'CSV', 'TSV', 'ZIP', 'HTML',
    'Markdown', 'DOCX', 'EPUB', 'ODT', 'RTF', 'GeoJSON', 'GeoTIFF', 'TIFF', 'JPEG', 'WebP',
    'OK', 'ID', 'API', 'URL', 'HTTP', 'HTTPS', 'UTC', 'RGB', 'RGBA', 'CRS', 'EPSG', 'WGS', 'Foundry',
    'VTT', 'Roll20', 'Owlbear', 'Obsidian', 'Scrivener', 'Word', 'Vellum', 'Köppen', 'Holdridge',
    'Merak', 'Azgaar', 'Inkarnate', 'Wonderdraft', 'Dungeondraft', 'UVTT', 'dd2vtt',
}
# Words that look like the reader's but are saved into the world, or belong
# to the book rather than the app, and so stay English where they are made.
STAYS_ENGLISH = {
    ('web/campaign-table.js', 'option title', 'Held by'): 'a saved board card title; said where it is shown',
    ('web/campaign-table.js', 'option title', 'Operation'): 'a saved board card title; said where it is shown',
    ('web/map-key-view.js', 'option title', '· Key'): "a saved map view's layer title",
    ('web/regional-projects.js', 'option title', '· county'): "a new county map's saved name",
    ('web/render-studio.js', 'option title', '· oblique'): "a saved map view's title",
    ('web/manuscript-read.js', 'textContent', 'Contents'): "the book's own print language, not the interface's",
}
WORD = re.compile(r"[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ'’]+")
IDENTIFIER = re.compile(r'^[\w$.\-/#:\[\]=@*]+$')

REGEX_BEFORE = set('(,=:[!&|?{};+-*%<>~^') | {'return', 'typeof', 'case', 'do', 'else', 'in', 'of',
                                               'new', 'delete', 'void', 'throw', 'yield', 'await', '=>'}
PUNCT = re.compile(r'>>>=|===|!==|\*\*=|\.\.\.|<<=|>>=|>>>|=>|==|!=|<=|>=|&&|\|\||\?\?|\?\.|\+\+|--|'
                   r'\+=|-=|\*=|/=|%=|&=|\|=|\^=|\*\*|<<|>>|&&=|\|\|=|\?\?=|[{}()\[\];,<>+\-*/%&|^!~?:=.]')
COMPARE = {'===', '!==', '==', '!=', '<', '>', '<=', '>=', 'in', 'instanceof', 'case'}
CONTINUE = {'?', ':', '+', '-', '||', '&&', '??', '.', '?.', '*', '/', '%', '==', '===', '!=', '!==', ','}


class Tok:
    __slots__ = ('kind', 'value', 'line', 'parts', 'newline')

    def __init__(self, kind, value, line, parts=None):
        self.kind, self.value, self.line, self.parts, self.newline = kind, value, line, parts, False

    def __repr__(self):
        return f'{self.kind}:{self.value!r}'


def tokenize(source, start=0, closing=False):
    """Tokens of ``source`` from ``start``; with ``closing``, stop at the
    ``}`` that ends a template's ``${…}``. Returns (tokens, end)."""
    tokens, i, depth, n = [], start, 0, len(source)
    line = source.count('\n', 0, start) + 1
    newline = False
    while i < n:
        ch = source[i]
        if ch == '\n':
            line += 1
            newline = True
            i += 1
            continue
        if ch in ' \t\r\f\v\ufeff':
            i += 1
            continue
        if source.startswith('//', i):
            end = source.find('\n', i)
            i = n if end < 0 else end
            continue
        if source.startswith('/*', i):
            end = source.find('*/', i + 2)
            end = n if end < 0 else end + 2
            line += source.count('\n', i, end)
            i = end
            continue
        if ch in '\'"':
            j = i + 1
            while j < n and source[j] != ch and source[j] != '\n':
                j += 2 if source[j] == '\\' else 1
            token = Tok('str', _unescape(source[i + 1:j]), line)
            i = j + 1
        elif ch == '`':
            parts, text, j = [], [], i + 1
            first = line
            while j < n and source[j] != '`':
                if source[j] == '\\':
                    text.append(source[j:j + 2])
                    j += 2
                elif source.startswith('${', j):
                    parts.append(_unescape(''.join(text)))
                    text = []
                    inner, j = tokenize(source, j + 2, closing=True)
                    parts.append(inner)
                else:
                    if source[j] == '\n':
                        line += 1
                    text.append(source[j])
                    j += 1
            parts.append(_unescape(''.join(text)))
            token = Tok('tpl', None, first, parts)
            i = j + 1
        elif ch == '}' and closing and depth == 0:
            return tokens, i + 1
        elif ch.isdigit() or (ch == '.' and i + 1 < n and source[i + 1].isdigit()):
            match = re.compile(r'0[xXbBoO][\da-fA-F_]+n?|[\d_]*\.?[\d_]+(?:[eE][+-]?\d+)?n?').match(source, i)
            token = Tok('num', match.group(0), line)
            i = match.end()
        elif ch.isalpha() or ch in '_$' or ord(ch) > 127:
            match = re.compile(r'[\w$\u0080-\uffff]+').match(source, i)
            token = Tok('id', match.group(0), line)
            i = match.end()
        elif ch == '/' and _regex_allowed(tokens):
            j, in_class = i + 1, False
            while j < n and source[j] != '\n':
                if source[j] == '\\':
                    j += 2
                    continue
                if source[j] == '[':
                    in_class = True
                elif source[j] == ']':
                    in_class = False
                elif source[j] == '/' and not in_class:
                    break
                j += 1
            j += 1
            while j < n and source[j].isalpha():
                j += 1
            token = Tok('regex', source[i:j], line)
            i = j
        else:
            match = PUNCT.match(source, i)
            value = match.group(0) if match else ch
            if value in '([{':
                depth += 1
            elif value in ')]}':
                depth -= 1
            token = Tok('p', value, line)
            i += len(value)
        token.newline = newline
        newline = False
        tokens.append(token)
    return tokens, i


def _unescape(text):
    return re.sub(r"\\(u\{[0-9a-fA-F]+\}|u[0-9a-fA-F]{4}|x[0-9a-fA-F]{2}|.)", _escape_value, text, flags=re.S)


def _escape_value(match):
    code = match.group(1)
    if code[0] == 'u' and len(code) > 1:
        return chr(int(code[1:].strip('{}'), 16))
    if code[0] == 'x' and len(code) == 3:
        return chr(int(code[1:], 16))
    return {'n': '\n', 't': '\t', 'r': '', '\n': ''}.get(code, code)


def _regex_allowed(tokens):
    if not tokens:
        return True
    last = tokens[-1]
    if last.kind == 'p':
        return last.value not in (')', ']', '}')
    return last.kind == 'id' and last.value in REGEX_BEFORE


def words_of(text):
    """The English words in a literal piece of text, or '' when it has none."""
    text = ' '.join(html.unescape(text).split())
    if not WORD.search(text):
        return ''
    if ' ' not in text and IDENTIFIER.match(text) and not re.match(r'^[A-Z][a-z]+[.!?]?$', text):
        # One code-like token: an id, class, key, path or file name.
        if not re.match(r'^[a-z]+$', text) or text in UNITS:
            return ''
    found = [word for word in WORD.findall(text) if word not in UNITS and word not in KEEP_ENGLISH]
    return text if found else ''


class _Markup(HTMLParser):
    """Text nodes and spoken attributes of a markup fragment that name no message."""

    QUIET = {'script', 'style', 'code', 'pre', 'textarea', 'kbd', 'samp', 'var'}
    VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param',
            'source', 'track', 'wbr'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.found = [], []

    def _quiet(self):
        return any(tag in self.QUIET or 'data-i18n-ignore' in attrs or attrs.get('contenteditable') == 'true'
                   for tag, attrs in self.stack)

    def handle_starttag(self, tag, attrs):
        attrs = {name: value or '' for name, value in attrs}
        marked = attrs.get('data-i18n-attrs', '').split()
        if not self._quiet() and 'data-i18n-ignore' not in attrs:
            for name in SPOKEN:
                words = words_of(_HOLE.sub(' ', attrs.get(name, '')))
                if words and name not in marked:
                    self.found.append(('attr', f'{name}={words}'))
        if tag not in self.VOID:
            self.stack.append((tag, attrs))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.VOID and self.stack:
            self.stack.pop()

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                del self.stack[index:]
                return

    def handle_data(self, data):
        words = words_of(_HOLE.sub(' ', data))
        # Attribute text outside a tag is a tag this fragment only finishes.
        if not words or self._quiet() or re.search(r'[\w-]="', data):
            return
        # data-i18n on the element (or, for a label's words around its
        # control, any open element) names the message.
        if self.stack and 'data-i18n' in self.stack[-1][1]:
            return
        self.found.append(('text', words))


_HOLE = re.compile('\x00\\d+\x00')
_TAG = re.compile(r'</?(?:a|abbr|article|aside|b|br|button|canvas|caption|circle|code|col|dd|del|details|dialog|div|dl|dt|'
                  r'em|fieldset|figcaption|figure|footer|form|g|h[1-6]|header|hr|i|img|input|ins|kbd|label|legend|'
                  r'li|line|main|mark|menu|meter|nav|ol|optgroup|option|output|p|path|polygon|polyline|pre|'
                  r'progress|q|rect|s|section|select|small|span|strong|sub|summary|sup|svg|table|tbody|td|text|'
                  r'textarea|tfoot|th|thead|time|title|tr|tspan|u|ul|use)(?=[\s>/])')


def _static(token):
    """A literal's text with each ${…} as a hole, and the holes' tokens."""
    if token.kind == 'str':
        return token.value, []
    pieces, holes = [], []
    for index, part in enumerate(token.parts):
        if index % 2:
            pieces.append(f'\x00{len(holes)}\x00')
            holes.append(part)
        else:
            pieces.append(part)
    return ''.join(pieces), holes


def _is_markup(text):
    return bool(_TAG.search(text))


class Scan:
    def __init__(self, path, keys=(), saying=()):
        self.path = path
        self.keys = keys
        self.saying = saying
        self.found = []
        self.seen = set()

    def add(self, kind, line, text):
        text = ' '.join(text.split())[:160]
        self.found.append((self.path, kind, text, line))

    def markup(self, token, force=False):
        """Check a literal that writes HTML (or is assigned to innerHTML)."""
        if id(token) in self.seen:
            return
        text, holes = _static(token)
        if not force and not _is_markup(text):
            return
        self.seen.add(id(token))
        parser = _Markup()
        try:
            parser.feed(text)
            parser.close()
        except Exception:
            return
        for kind, words in parser.found:
            self.add('html-' + kind, token.line, words)
        # What a ${…} writes is text where it stands between tags, a spoken
        # attribute's words inside one, and code anywhere else in a tag.
        for index, hole in enumerate(holes):
            before = text[:text.index(f'\x00{index}\x00')]
            if before.rfind('<') > before.rfind('>'):
                attribute = re.search(r'([\w-]+)="[^"]*$', before[before.rfind('<'):])
                if attribute and attribute.group(1) in SPOKEN:
                    self.value(hole, 'html-attr')
            else:
                self.value(hole, 'html-text', html_sink=True)

    def value(self, tokens, kind, html_sink=False):
        """Check the literals an expression shows (not those it passes on)."""
        tokens = _joined(tokens)
        i, n = 0, len(tokens)
        while i < n:
            token = tokens[i]
            before = tokens[i - 1] if i else None
            after = tokens[i + 1] if i + 1 < n else None
            if token.kind == 'p' and token.value in '([' and before is not None and (
                    before.kind in ('id', 'str', 'tpl', 'regex') and not (before.kind == 'id' and before.value in REGEX_BEFORE)
                    or before.kind == 'p' and before.value in (')', ']', '?.')):
                # A call's arguments or an index: that call's business.
                i = _close(tokens, i) + 1
                continue
            if token.kind == 'p' and token.value in '([' and _close(tokens, i) + 1 < n \
                    and tokens[_close(tokens, i) + 1].value in ('.', '?.'):
                # A list a method reads ([…].map, [...].includes): its rows
                # are data, said (or not) by what the method does with them.
                i = _close(tokens, i) + 1
                continue
            if token.kind == 'p' and token.value == '=>':
                # An arrow function's body is shown only when called.
                return
            if token.kind in ('str', 'tpl'):
                # A literal after ?? is the English a missing catalogue falls back to.
                compared = (before is not None and before.value in COMPARE | {'??'} and before.kind != 'tpl') or (
                    after is not None and after.kind in ('p', 'id') and after.value in COMPARE)
                keyed = after is not None and after.kind == 'p' and after.value == ':' and before is not None \
                    and before.kind == 'p' and before.value in ('{', ',')
                tagged = before is not None and before.kind == 'id' and token.kind == 'tpl' \
                    and before.value not in REGEX_BEFORE
                if not compared and not keyed and not tagged:
                    self.literal(token, kind, html_sink)
            i += 1

    def literal(self, token, kind, html_sink):
        text, holes = _static(token)
        if _is_markup(text) or (html_sink and kind in HTML_SINKS | {'insertAdjacentHTML'}):
            self.markup(token, force=True)
            return
        words = words_of(_HOLE.sub(' ', text))
        if kind == 'html-text' and (re.match(r'^\s*[a-z][\w-]*\s*$', text) or re.search(r'[\w-]="', text)):
            # Written into markup: an attribute ('disabled', ' class="…"') or an id.
            words = ''
        if (STATUS_CALL.match(kind) or kind in SAYING_CALLS) and re.match(r'^[a-z][\w-]*$', text):
            # A status helper's state or tone ('saved', 'error'), not its words.
            words = ''
        # A dialog says the catalogue's words it is handed (web/dialogs.js).
        said = kind.startswith('option ') or kind in self.saying or kind in SAYING_CALLS
        if words and not (said and token.kind == 'str' and token.value in self.keys):
            self.add(kind, token.line, words)
        for hole in holes:
            self.value(hole, kind, html_sink)

    def walk(self, tokens):
        n = len(tokens)
        for i, token in enumerate(tokens):
            if token.kind == 'tpl':
                for index, part in enumerate(token.parts):
                    if index % 2:
                        self.walk(part)
                self.markup(token)
                continue
            if token.kind == 'str':
                self.markup(token)
                continue
            if token.kind != 'id':
                continue
            before = tokens[i - 1] if i else None
            after = tokens[i + 1] if i + 1 < n else None
            name = token.value
            member = before is not None and before.kind == 'p' and before.value in ('.', '?.')
            if member and after is not None and after.kind == 'p' and after.value in ('=', '+=') \
                    and (name in ASSIGN_SINKS or name in HTML_SINKS):
                self.value(_expression(tokens, i + 2), name, html_sink=name in HTML_SINKS)
            elif after is not None and after.kind == 'p' and after.value == '(':
                args = _arguments(tokens, i + 1)
                if name == 'setAttribute' and member and len(args) >= 2 and len(args[0]) == 1 \
                        and args[0][0].kind == 'str' and args[0][0].value in ATTRIBUTE_SINKS:
                    self.value(args[1], args[0][0].value)
                elif name == 'insertAdjacentHTML' and member and len(args) >= 2:
                    self.value(args[1], name, html_sink=True)
                elif name in ('insertAdjacentText',) and member and len(args) >= 2:
                    self.value(args[1], name)
                elif args and (name in CALL_SINKS or (name == 'Option' and before is not None and before.value == 'new')
                               or (STATUS_CALL.match(name) and not (before is not None and before.value == 'function'))):
                    first = args[0][0] if len(args[0]) == 1 else None
                    if first is not None and first.kind == 'str' and re.match(r'^[a-z][\w-]*$', first.value) \
                            and STATUS_CALL.match(name):
                        # A state's code first (announce('failed', title, detail)):
                        # the words are what follow it.
                        for arg in args[1:]:
                            self.value(arg, name)
                    else:
                        self.value(args[0], name)
            elif after is not None and after.kind == 'p' and after.value == ':' and name in OPTION_KEYS \
                    and before is not None and before.kind == 'p' and before.value in ('{', ','):
                self.value(_expression(tokens, i + 2), 'option ' + name)


def _joined(tokens):
    """``tokens`` with each run of plain strings joined by + read as one string."""
    out = []
    for token in tokens:
        if token.kind == 'str' and len(out) >= 2 and out[-1].kind == 'p' and out[-1].value == '+' \
                and out[-2].kind == 'str' and not (len(out) >= 3 and out[-3].kind == 'p' and out[-3].value == '+'):
            joined = Tok('str', out[-2].value + token.value, out[-2].line)
            joined.newline = out[-2].newline
            out[-2:] = [joined]
            continue
        out.append(token)
    return out


def _close(tokens, i):
    """Index of the bracket closing the one at ``i``."""
    depth = 0
    for j in range(i, len(tokens)):
        if tokens[j].kind == 'p':
            if tokens[j].value in '([{':
                depth += 1
            elif tokens[j].value in ')]}':
                depth -= 1
                if depth == 0:
                    return j
    return len(tokens) - 1


def _arguments(tokens, i):
    """A call's arguments (tokens[i] is its '('), each a token list."""
    end = _close(tokens, i)
    args, current, depth = [], [], 0
    for token in tokens[i + 1:end]:
        if token.kind == 'p' and token.value in '([{':
            depth += 1
        elif token.kind == 'p' and token.value in ')]}':
            depth -= 1
        if depth == 0 and token.kind == 'p' and token.value == ',':
            args.append(current)
            current = []
        else:
            current.append(token)
    if current:
        args.append(current)
    return args


def _expression(tokens, i):
    """The tokens of the expression starting at ``i``, up to where it ends."""
    out, depth = [], 0
    for j in range(i, len(tokens)):
        token = tokens[j]
        if depth == 0 and j > i and token.newline:
            last = out[-1] if out else None
            joined = (token.kind == 'p' and token.value in CONTINUE and token.value != ',') or (
                last is not None and last.kind == 'p' and last.value in CONTINUE | {'(', '[', '{', '=', '=>'})
            if not joined:
                break
        if token.kind == 'p':
            if token.value in '([{':
                depth += 1
            elif token.value in ')]}':
                depth -= 1
                if depth < 0:
                    break
            elif depth == 0 and token.value in (';', ','):
                break
        out.append(token)
    return out


def saying_helpers(source):
    """Status helpers this script defines that say their message through
    t() themselves, such as ``const status = key => node.textContent = t(key)``."""
    found = set()
    for match in re.finditer(r'(?:\bfunction\s+|\b(?:const|let|var)\s+)([A-Za-z_$][\w$]*)\b', source):
        if STATUS_CALL.match(match.group(1)) and re.search(
                r'(?<![\w$.])(?:t|speak|say|uiText|editorText)(?:\?\.)?\(', source[match.end():match.end() + 400]):
            found.add(match.group(1))
    return found


def catalogue_keys(root=ROOT):
    """The interface catalogue's messages (web/locales/en.json)."""
    path = root / 'web/locales/en.json'
    return frozenset(json.loads(path.read_text(encoding='utf-8'))['messages']) if path.exists() else frozenset()


def scan_source(source, path='<source>', keys=frozenset()):
    """Every (path, kind, text, line) of visible English in one script."""
    scan = Scan(path, keys, saying_helpers(source))
    tokens, _ = tokenize(source)
    scan.walk(tokens)
    return scan.found


def scan_web(root=ROOT):
    found, keys = [], catalogue_keys(root)
    for path in sorted((root / 'web').glob('*.js')):
        if path.name in SKIP_FILES or path.name.endswith('.min.js'):
            continue
        found += scan_source(path.read_text(encoding='utf-8'), str(path.relative_to(root)), keys)
    return [row for row in found if row[:3] not in STAYS_ENGLISH]


def keyed(found):
    """The offenders as a multiset of (path, kind, text), without line numbers."""
    return collections.Counter((path, kind, text) for path, kind, text, _line in found)


def read_baseline(path=BASELINE):
    rows = collections.Counter()
    if path.exists():
        for line in path.read_text(encoding='utf-8').splitlines():
            if line and not line.startswith('#'):
                file, kind, text = line.split('\t', 2)
                rows[(file, kind, text)] += 1
    return rows


def write_baseline(found, path=BASELINE):
    header = ('# Visible English in web/*.js that is not yet in the interface catalogue\n'
              '# (tools/untranslated_english.py). Translate a line and delete it here\n'
              '# (--prune-baseline); never add one: new words go through t() or data-i18n.\n')
    rows = found if isinstance(found, collections.Counter) else keyed(found)
    lines = []
    for (file, kind, text), count in sorted(rows.items()):
        lines += [f'{file}\t{kind}\t{text}'] * count
    path.write_text(header + '\n'.join(lines) + '\n', encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--write-baseline', action='store_true')
    parser.add_argument('--prune-baseline', action='store_true',
                        help="drop the baseline's lines that are translated now (only for the files named, if any)")
    parser.add_argument('--summary', action='store_true', help='count offenders per file')
    parser.add_argument('files', nargs='*', help='only these web/ scripts')
    args = parser.parse_args()
    found = scan_web()
    if args.files:
        wanted = {f'web/{Path(name).name}' for name in args.files}
        found = [row for row in found if row[0] in wanted]
    if args.prune_baseline:
        baseline, now = read_baseline(), keyed(scan_web())
        named = {row[0] for row in baseline} if not args.files else {f'web/{Path(name).name}' for name in args.files}
        kept = collections.Counter({row: count for row, count in baseline.items() if row[0] not in named})
        kept.update(baseline & collections.Counter({row: count for row, count in now.items() if row[0] in named}))
        write_baseline(kept)
        print(f'{sum(baseline.values()) - sum(kept.values())} lines dropped; {sum(kept.values())} left')
        return
    if args.write_baseline:
        write_baseline(scan_web())
        print(f'{len(found)} offenders written to {BASELINE.relative_to(ROOT)}')
        return
    if args.summary:
        for file, count in collections.Counter(row[0] for row in found).most_common():
            print(f'{count:5d}  {file}')
    else:
        for file, kind, text, line in found:
            print(f'{file}:{line}: {kind}: {text}')
    print(f'{len(found)} offenders')


if __name__ == '__main__':
    main()
