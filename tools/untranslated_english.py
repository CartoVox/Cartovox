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
  ariaLabel (or given as such in an options object, 'aria-label' keyed as
  a string included unless the object lists data-i18n-attrs), set with
  setAttribute('title' | 'aria-label' | 'placeholder', …), passed to
  alert / confirm / prompt / createTextNode / new Option, appended to a
  node (append / prepend / replaceChildren), or handed to a status helper
  (status(…), setStatus(…), message(…), toast(…) …);
* tooltips: a node.dataset.tip (or tipName, and what a variable it is
  handed was declared as), setAttribute('data-tip', …), a 'data-tip'
  option, an options object's dataset: {tip: …}, and data-tip /
  data-tip-name in markup (written, or a ${…} inside one), which the
  tooltip layer (web/ui-hints.js) says from the catalogue -- so a literal
  needs a catalogue row and a template needs t();
* errors: what new Error(…) says, since it reaches the reader wherever the
  error is caught and shown;
* a script's own helpers: a local function whose argument ends up in any
  of the above -- element(tag, cls, text), tile(label, value), fail(message)
  -- is read at each call for the arguments it shows (only the keys it
  shows, for an options object);
* words made for showing: a function or method named for the words it
  makes (calibrationText, globeSummary, rebuildReviewTechnicalText) is read
  for what it returns and for the lines it pushes onto its own list; a
  sink handed a local variable (button.title = tip) is read for what the
  variable was declared as; a command's or a row's label or hint written
  as a template (label: `Go to ${place}`), which no catalogue lookup can
  say; and the lines a plan records as its basis (basis.push(…)).

Words passed into another call (t(…), formatters, lookups) are that call's
business and are not read, nor are literals being compared. What must stay
English -- code, ids, units, brand names, saved data -- is either filtered
here (KEEP_ENGLISH, units, identifiers) or carried in the guard's baseline
(tests/fixtures/untranslated_english.tsv) until someone translates it.

The pages (web/*.html) are read the same way as markup.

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
SKIP_PAGES = {'free-reader.html'}
# Words a page shows as names in every language: sample worlds on the
# welcome cards, projections and typefaces by their own names, and each
# language in the language picker by its own name.
PAGE_NAMES = {'Vahlen', 'Aeloria', 'Qadir', 'Shen', 'Motu', 'Khorash', 'Mercator', 'Cahill', 'Waterman',
              'Georgia', 'Palatino', 'Baskerville', 'Times', 'Charter', 'US Tabloid', 'English', 'Deutsch',
              'Polski', 'Universal VTT (.dd2vtt)'}

ASSIGN_SINKS = {'textContent', 'innerText', 'title', 'placeholder', 'ariaLabel', 'alt'}
# A script's own status variable, written where the reader sees it when the
# panel renders (web/lore-import.js: message = 'Working…').
VARIABLE_SINKS = {'message'}
# Lists of lines a script shows together (a theme check's notes and problems).
LINE_LISTS = {'notes', 'problems', 'warnings', 'basis'}
# Lookup tables of the words a script shows for a code ({manual: 'Manual pair'}):
# a value that is a catalogue message is said where it is looked up.
TABLE = re.compile(r'^(?:labels|kinds|[A-Z][A-Z_]*_(?:LABELS|KINDS)|LABELS|KINDS)$')
HTML_SINKS = {'innerHTML', 'outerHTML'}
ATTRIBUTE_SINKS = {'title', 'aria-label', 'placeholder', 'aria-description', 'alt'}
CALL_SINKS = {'alert', 'confirm', 'prompt', 'createTextNode'}
ERRORS = {'Error', 'TypeError', 'RangeError'}
# String methods whose result is still the text they were called on.
SHOWN_METHODS = {'trim', 'trimStart', 'trimEnd', 'toLowerCase', 'toUpperCase', 'toLocaleLowerCase',
                 'toLocaleUpperCase', 'slice', 'substring', 'replace', 'replaceAll', 'padStart', 'padEnd',
                 'concat', 'toString', 'normalize', 'join', 'at', 'charAt'}
# A node's own methods that write their string arguments as text.
APPEND_SINKS = {'append', 'prepend', 'replaceChildren'}
# Calls that only make their argument safe to write, so what they are
# handed is what the reader sees.
TRANSPARENT = {'escapeHtml', 'escapeHTML', 'escape', 'esc', 'escapeAttr', 'escapeAttribute', 'String'}
OPTION_KEYS = {'textContent', 'innerText', 'title', 'placeholder', 'ariaLabel', 'aria-label'}
# A tooltip handed to the one tooltip layer (web/ui-hints.js), which says it
# from the catalogue: node.dataset.tip = '…' or setAttribute('data-tip', '…').
TIP_SINKS = {'dataset.tip', 'data-tip'}
# The tooltip attributes markup writes (data-tip-name leads an icon's tip).
TIP_ATTRIBUTES = ('data-tip', 'data-tip-name')
# A record's words said by looking them up where it is shown (a palette
# command's label, a row's hint): a template among them is no message.
TEMPLATE_KEYS = {'label', 'hint'}
# A function named for the words it makes: what it returns is shown, and
# of a record it returns, these fields.
WORD_FIELDS = {'label', 'note', 'text', 'title', 'detail', 'summary', 'message', 'hint', 'description'}
SHOWING = re.compile(r'^[a-z][\w$]*(?:Text|Summary)$')
# Words that look like a call before a block but are statements.
STATEMENTS = {'if', 'for', 'while', 'switch', 'catch', 'with', 'function', 'return'}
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
    'SSE', 'SSW', 'lat', 'lon', 'deg', 'rad', 'Hz', 'kHz', 'fps', 'mm/yr', 'km²', 'mi²', 'm²',
}
KEEP_ENGLISH = {
    'Aa', 'Ctrl', 'Cmd', 'Alt', 'Shift', 'esc', 'Esc', 'STL', 'OBJ',
    'CartoVox', 'Delta', 'Discord', 'PNG', 'GIF', 'SVG', 'PDF', 'JSON', 'CSV', 'TSV', 'ZIP', 'HTML',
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
    ('web/manuscript-read.js', 'textContent', 'Contents'): "the book's own print language, not the interface's",
    ('web/manuscript-read.js', 'matterPage()', 'Dramatis personae'): "the book's own print language, said by say()",
    ('web/manuscript-read.js', 'matterPage()', 'Glossary'): "the book's own print language, said by say()",
    ('web/atlas-browser.js', 'showAtlasPlate()', 'cartographer pack'): "a plate kind, looked up in KIND_LABEL",
    ('web/import-workshop.js', 'choice()', 'water'): 'a radio value',
    ('web/import-workshop.js', 'choice()', 'author'): 'a radio value',
    ('web/import-workshop.js', 'choice()', 'generated'): 'a radio value',
    ('web/manuscript-plotlines.js', 'pager()', 'columns'): 'a key into the pager words',
    ('web/manuscript-plotlines.js', 'pager()', 'rows'): 'a key into the pager words',
    ('web/manuscript-scenes.js', 'insertChapterFigure()', 'journey'): 'a figure kind',
    ('web/manuscript-scenes.js', 'insertChapterFigure()', 'calendar'): 'a figure kind',
    ('web/manuscript-scenes.js', 'insertChapterFigure()', 'weather'): 'a figure kind',
    ('web/tongues.js', 'soundField()', 'k t str sh r l n m'): 'example letters, not words',
    ('web/tongues.js', 'soundField()', 'a e i o ei'): 'example letters, not words',
    ('web/tongues.js', 'soundField()', 'CV CVC (C)V(N)'): 'an example syllable pattern',
    ('web/weather-year.js', 'fetchVectors()', 'wind'): 'a vector layer kind',
    ('web/weather-year.js', 'fetchVectors()', 'current'): 'a vector layer kind',
    ('web/index.html', 'html-attr', 'placeholder={author} · {chapter}'): 'running-head template tokens the author types',
    ('web/index.html', 'html-attr', 'placeholder={title} · {page}'): 'running-head template tokens the author types',
    ('web/index.html', 'html-attr', 'placeholder=The Ashen Road'): 'a sample campaign name',
    ('web/index.html', 'html-attr', 'placeholder=Westhaven → Saltmere'): 'a sample journey between sample places',
    ('web/cartovox-settlement-faces.js', 'problems.push', 'component : bounded faces, Euler expects'): "a planar-graph self-check the engine's tests read; never shown",
    ('web/manuscript-tools.js', 'textContent', '{background:none;border-bottom:0;}'): 'a style sheet rule',
}
# Errors no reader sees in these words: a catch puts its own translated
# message in their place (or reads them as a signal), or they are checks
# on the app's own code that no file or click can reach.
QUIET_ERRORS = {
    # Machine-readable validation field ids from the internal CS contracts.
    ('web/cartovox-city-uses.js', 'at'),
    ('web/cartovox-city-uses.js', 'buildings'),
    ('web/cartovox-city-uses.js', 'trade'),
    ('web/cartovox-look.js', 'look'),
    ('web/cartovox-look.js', 'ops'),
    ('web/app-settings.js', 'Settings fragment unavailable'),
    ('web/app-settings.js', 'Settings fragment incomplete'),
    ('web/app-settings.js', 'Settings could not initialize'),
    ('web/candidate-choice.js', 'no clipboard'),
    ('web/cartovox-city-art-png.js', 'A PNG is 1 to 2,147,483,647 pixels a side.'),
    # The animated town's pictures are drawn at the frame's own size by its caller.
    ('web/cartovox-city-animate.js', 'The day picture is not the frame’s size.'),
    ('web/cartovox-city-animate.js', 'The night picture is not the frame’s size.'),
    ('web/cartovox-city-art-png.js', 'The image has of rows.'),
    ('web/cartovox-city-art-svg.js', 'Every symbol needs an SVG path.'),
    ('web/cartovox-city-art-textures.js', 'Unknown texture:'),
    ('web/cartovox-city-doc.js', 'Unknown feature class:'),
    ('web/cartovox-city-doc.js', 'City chunks are read on little-endian machines only.'),
    ('web/city-map-worker.js', 'Unknown city map operation.'),
    ('web/city-oblique-worker.js', 'Unknown tilted view operation.'),
    ('web/city-tile-worker.js', 'Unknown tile operation.'),
    ('web/city-worker.js', 'Unknown city operation.'),
    ('web/settlement-worker.js', 'Unknown settlement operation.'),
    ('web/deep-time-editor.js', 'RGBA mask data is smaller than its declared dimensions'),
    ('web/deep-time-editor.js', 'Mask data is smaller than its declared dimensions'),
    ('web/deep-time-editor.js', 'Plate data is smaller than its declared dimensions'),
    ('web/deep-time-viewer.js', 'unreadable'),
    ('web/editor.js', 'unavailable'),
    ('web/map-projection.js', 'Invalid Dymaxion net'),
    ('web/map-projection.js', 'The unfolding tree does not reach every face.'),
    ('web/map-sharpen.js', 'The ground here could not be sharpened'),
    ('web/map-sharpen.js', 'replaced'),
    ('web/map-tiles.js', 'Map detail unavailable'),
    ('web/map-tiles.js', 'Map request replaced'),
    ('web/release-notes.js', 'Release notes request failed'),
    ('web/release-notes.js', 'Invalid release history'),
    ('web/render-clips.js', 'Compound outlines need rings; use geometryOf to preserve their holes.'),
    ('web/render-command-history.js', 'Command history needs an apply function.'),
    ('web/render-curves.js', 'flatten limit'),
    ('web/roll-tables.js', 'The random source is out of range.'),
    ('web/roll-tables.js', 'Draft recovery storage is full.'),
    ('web/sculpt-engine.js', 'Polygon falloff must be hard or inward-v1'),
    ('web/weather-year.js', 'could not read'),
    ('web/workspace-assets.js', 'Workspace assets must belong to this application.'),
    ('web/workspace-assets.js', 'Register workspace controllers before opening it.'),
    ('web/world-recipe.js', 'AtlasWorldRecipe needs a fetch function'),
    # The GPU map renderer's control signals: reason() turns each into a
    # 'software' / 'slow' / 'view' / 'unavailable' code and the map falls back
    # to its CPU picture; no message is ever shown (95c79ebbe and GPU phase 3).
    ('web/map-gpu.js', 'Canvas size'),
    ('web/map-gpu.js', 'Field dimensions'),
    ('web/map-gpu.js', 'Field header'),
    ('web/map-gpu.js', 'Incomplete field block'),
    ('web/map-gpu.js', 'Inconsistent field block'),
    ('web/map-gpu.js', 'Lost drawing'),
    ('web/map-gpu.js', 'No WebGL2 context'),
    ('web/map-gpu.js', 'Projected field dimensions'),
    ('web/map-gpu.js', 'Replaced'),
    ('web/map-gpu.js', 'Slow full view'),
    ('web/map-gpu.js', 'Slow WebGL drawing'),
    ('web/map-gpu.js', 'Software renderer'),
    ('web/map-gpu.js', 'Texture size'),
    ('web/map-gpu.js', 'Texture upload failed'),
    ('web/map-gpu.js', 'Unavailable field tile'),
    ('web/map-gpu.js', 'Unavailable WebGL'),
    ('web/map-gpu.js', 'WebGL drawing failed'),
    # A continent tile whose load was overtaken; the loader drops it unseen.
    ('web/continent-maps.js', 'Stale'),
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

    def __init__(self, keys=frozenset()):
        super().__init__(convert_charrefs=True)
        self.stack, self.found = [], []
        self.keys = keys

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
            # The tooltip layer (web/ui-hints.js) says a tip from the
            # catalogue when it shows, so a written tip is a message as it
            # stands; words around a ${…} are none.
            for name in TIP_ATTRIBUTES:
                tip = attrs.get(name, '')
                words = words_of(_HOLE.sub(' ', tip))
                if words and (_HOLE.search(tip) or tip.strip() not in self.keys):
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
        # control, any open element) names the message; data-i18n-html
        # names one for its words around its child elements.
        if self.stack and ('data-i18n' in self.stack[-1][1] or 'data-i18n-html' in self.stack[-1][1]):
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


def _flat(tokens):
    """The literal text an expression's strings and templates hold."""
    out = []
    for token in tokens:
        if token.kind == 'str':
            out.append(token.value)
        elif token.kind == 'tpl':
            out.extend(part if index % 2 == 0 else _flat(part) for index, part in enumerate(token.parts))
    return ' '.join(out)


def _is_markup(text):
    return bool(_TAG.search(text))


class Scan:
    def __init__(self, path, keys=(), saying=(), helpers=None):
        self.path = path
        self.keys = keys
        self.saying = saying
        # Local functions that write some of their arguments where a reader
        # sees them: {name: {argument index, or 'N+' for a rest parameter: keys or None}}.
        self.helpers = helpers or {}
        self.code_words = False
        self.found = []
        self.seen = set()

    def add(self, kind, line, text):
        text = ' '.join(text.split())
        self.found.append((self.path, kind, text if _MARK.search(text) else text[:160], line))

    def markup(self, token, force=False):
        """Check a literal that writes HTML (or is assigned to innerHTML)."""
        if id(token) in self.seen:
            return
        text, holes = _static(token)
        if not force and not _is_markup(text):
            return
        self.seen.add(id(token))
        parser = _Markup(self.keys)
        try:
            parser.feed(text)
            parser.close()
        except Exception:
            return
        for kind, words in parser.found:
            self.add('html-' + kind, token.line, words)
        # What a ${…} writes is text where it stands between tags, a spoken
        # attribute's words inside one, and code anywhere else in a tag.
        # A hole the element names as its message (data-i18n="${key}", or
        # its attribute listed in data-i18n-attrs) is said by the catalogue.
        for index, hole in enumerate(holes):
            at = text.index(f'\x00{index}\x00')
            before = text[:at]
            if before.rfind('<') > before.rfind('>'):
                tag = before[before.rfind('<'):] + text[at:text.find('>', at) + 1 if '>' in text[at:] else len(text)]
                attribute = re.search(r'([\w-]+)="[^"]*$', before[before.rfind('<'):])
                marked = re.search(r'data-i18n-attrs="([^"]*)"', tag)
                if attribute and attribute.group(1) in SPOKEN and not (marked and attribute.group(1) in marked.group(1).split()):
                    self.value(hole, 'html-attr')
                elif attribute and attribute.group(1) in TIP_ATTRIBUTES:
                    # data-tip="${escape(tip)}": said by the tooltip layer.
                    self.value(hole, 'data-tip')
            else:
                opening = before[before.rfind('<'):] if before.rfind('<') >= 0 else ''
                # (A marker the tag writes conditionally, ${i18n ? ' data-i18n="…"' : ''}.)
                opening = _HOLE.sub(lambda match: _flat(holes[int(match.group(0)[1:-1])]), opening)
                if opening.startswith('</') or not re.search(r'\sdata-i18n="', opening):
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
                    or before.kind == 'p' and before.value in (')', ']', '?.')) \
                    and not (token.value == '(' and before.kind == 'id' and before.value in TRANSPARENT):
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
                # A literal tested (label ? … : …, label && …) is a condition.
                compared = (before is not None and before.value in COMPARE | {'??'} and before.kind != 'tpl') or (
                    after is not None and after.kind in ('p', 'id') and after.value in COMPARE | {'?', '&&'})
                keyed = after is not None and after.kind == 'p' and after.value == ':' and before is not None \
                    and before.kind == 'p' and before.value in ('{', ',')
                tagged = before is not None and before.kind == 'id' and token.kind == 'tpl' \
                    and before.value not in REGEX_BEFORE
                # A literal a method is called on ('a,b'.split(','), rows.map(…))
                # gives what the method makes of it, unless that is its text.
                handled = after is not None and after.value in ('.', '?.') and i + 3 < n \
                    and tokens[i + 2].kind == 'id' and tokens[i + 3].value == '(' \
                    and tokens[i + 2].value not in SHOWN_METHODS
                if not compared and not keyed and not tagged and not handled:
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
        if (STATUS_CALL.match(kind) or kind in SAYING_CALLS or self.code_words) and re.match(r'^[a-z][\w-]*$', text):
            # A status helper's state or tone ('saved', 'error'), not its words.
            words = ''
        # A dialog says the catalogue's words it is handed (web/dialogs.js).
        said = kind.startswith('option ') or kind in self.saying or kind in SAYING_CALLS or kind in TIP_SINKS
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
                before = tokens[i - 1] if i else None
                after = tokens[i + 1] if i + 1 < n else None
                if token.value in OPTION_KEYS and after is not None and after.kind == 'p' and after.value == ':' \
                        and before is not None and before.kind == 'p' and before.value in ('{', ',') \
                        and not _says_attributes(tokens, i):
                    # An attribute keyed with a string ({'aria-label': `Remove ${name}`}),
                    # written as it is unless the object marks it data-i18n-attrs.
                    self.value(_expression(tokens, i + 2), 'attribute ' + token.value)
                elif token.value == 'data-tip' and after is not None and after.kind == 'p' and after.value == ':' \
                        and before is not None and before.kind == 'p' and before.value in ('{', ','):
                    self.value(_expression(tokens, i + 2), 'data-tip')
                continue
            if token.kind != 'id':
                continue
            before = tokens[i - 1] if i else None
            after = tokens[i + 1] if i + 1 < n else None
            name = token.value
            member = before is not None and before.kind == 'p' and before.value in ('.', '?.')
            if member and after is not None and after.kind == 'p' and after.value in ('=', '+=') \
                    and (name in ASSIGN_SINKS or name in HTML_SINKS):
                expression = _expression(tokens, i + 2)
                self.value(expression, name, html_sink=name in HTML_SINKS)
                if len(expression) == 1 and expression[0].kind == 'id':
                    # button.title = tip: the words tip was declared as.
                    declared = _declaration(tokens, i, expression[0].value)
                    if declared:
                        self.value(declared, name, html_sink=name in HTML_SINKS)
            elif member and name in ('tip', 'tipName') and i >= 2 and tokens[i - 2].value == 'dataset' \
                    and after is not None and after.kind == 'p' and after.value == '=':
                expression = _expression(tokens, i + 2)
                self.value(expression, 'dataset.tip')
                if len(expression) == 1 and expression[0].kind == 'id':
                    # button.dataset.tip = reason: the words reason was declared as.
                    declared = _declaration(tokens, i, expression[0].value)
                    if declared:
                        self.value(declared, 'dataset.tip')
            elif not member and name == 'dataset' and after is not None and after.value == ':' \
                    and i + 2 < n and tokens[i + 2].value == '{':
                # An options object's dataset ({dataset: {tip: '…'}}) sets data-tip.
                start = i + 2
                for key, expression in _pairs(tokens[start:_close(tokens, start) + 1]):
                    if key in ('tip', 'tipName'):
                        self.value(expression, 'dataset.tip')
            elif not member and name in VARIABLE_SINKS and after is not None and after.kind == 'p' \
                    and after.value == '=' and not (before is not None and before.value in ('let', 'const', 'var', ',')):
                self.value(_expression(tokens, i + 2), name + '=')
            elif TABLE.match(name) and not member and before is not None and before.value in ('const', 'let', 'var') \
                    and after is not None and after.value == '=' and i + 2 < n and tokens[i + 2].value == '{':
                start = i + 2
                # Only a row that is its words; a row of settings is data.
                for _key, expression in _pairs(tokens[start:_close(tokens, start) + 1]):
                    if len(expression) == 1 and expression[0].kind in ('str', 'tpl') \
                            and not (expression[0].kind == 'str' and expression[0].value in self.keys):
                        self.value(expression, 'table ' + name)
            elif name == 'push' and member and i >= 2 and tokens[i - 2].kind == 'id' \
                    and tokens[i - 2].value in LINE_LISTS and after is not None and after.value == '(':
                # A pushed record ({kind: 'tip', …}) is data; a lone code word is a code.
                self.code_words = True
                for arg in _arguments(tokens, i + 1):
                    if arg and arg[0].value != '{':
                        self.value(arg, tokens[i - 2].value + '.push')
                self.code_words = False
            elif after is not None and after.kind == 'p' and after.value == '(':
                args = _arguments(tokens, i + 1)
                if name == 'setAttribute' and member and len(args) >= 2 and len(args[0]) == 1 \
                        and args[0][0].kind == 'str' and args[0][0].value in ATTRIBUTE_SINKS:
                    self.value(args[1], args[0][0].value)
                elif name == 'setAttribute' and member and len(args) >= 2 and len(args[0]) == 1 \
                        and args[0][0].kind == 'str' and args[0][0].value == 'data-tip':
                    self.value(args[1], 'data-tip')
                elif name == 'insertAdjacentHTML' and member and len(args) >= 2:
                    self.value(args[1], name, html_sink=True)
                elif name in ('insertAdjacentText',) and member and len(args) >= 2:
                    self.value(args[1], name)
                elif name in ERRORS and not member and args:
                    # What an error says reaches the reader wherever it is
                    # caught and shown (a status line, a notice, a dialog).
                    self.value(args[0], 'Error')
                elif name in APPEND_SINKS and member and not (
                        len(args) > 1 and len(args[0]) == 1 and args[0][0].kind == 'str'
                        and re.match(r'^[a-z][\w-]*$', args[0][0].value)):
                    # (Not a form's or a query's append('name', value).)
                    for arg in args:
                        self.value(arg, name)
                elif name in self.helpers and not member and not (before is not None and before.value == 'function'):
                    self.helper_call(name, args)
                elif args and (name in CALL_SINKS or (name == 'Option' and before is not None and before.value == 'new')
                               or (STATUS_CALL.match(name) and not (before is not None and before.value == 'function'))):
                    first = args[0][0] if len(args[0]) == 1 else None
                    code = first is not None and first.kind == 'str' and re.match(r'^[a-z][\w-]*$', first.value)
                    if first is not None and first.kind == 'str' and _MARK.fullmatch(first.value) and len(args) > 1 \
                            and STATUS_CALL.match(name):
                        # A helper's own argument first, words after it: a code
                        # (hide(state, reason)) or the words (mark(label, tone)).
                        self.value(args[0], name + '#code')
                        for arg in args[1:]:
                            self.value(arg, name)
                    elif code and STATUS_CALL.match(name):
                        # A state's code first (announce('failed', title, detail)):
                        # the words are what follow it.
                        for arg in args[1:]:
                            self.value(arg, name)
                    else:
                        self.value(args[0], name)
            elif after is not None and after.kind == 'p' and after.value == ':' and name in OPTION_KEYS \
                    and before is not None and before.kind == 'p' and before.value in ('{', ','):
                self.value(_expression(tokens, i + 2), 'option ' + name)
            elif after is not None and after.kind == 'p' and after.value == ':' and name in TEMPLATE_KEYS \
                    and before is not None and before.kind == 'p' and before.value in ('{', ','):
                expression = _expression(tokens, i + 2)
                if len(expression) == 1 and expression[0].kind == 'tpl':
                    self.value(expression, 'template ' + name)
            if not member and SHOWING.match(name) and name not in NOT_HELPERS:
                body = _showing_body(tokens, i)
                if body:
                    self.showing(name, body)


    def helper_call(self, name, args):
        """Check the arguments a local helper writes where they are seen."""
        for index, keys in self.helpers[name].items():
            chosen = args[int(index[:-1]):] if isinstance(index, str) else args[index:index + 1]
            for arg in chosen:
                objects = [j for j, token in enumerate(arg) if token.kind == 'p' and token.value == '{']
                if keys and '#code' in keys:
                    # Said as a status's state or its words: a lone code word is a state.
                    self.code_words = True
                    self.value(arg, name + '()')
                    self.code_words = False
                elif keys and objects:
                    # Options objects (or a list of them): only the keys the
                    # helper shows, {id: 'steam', title: t('Steam railway')}.
                    for start in objects:
                        for key, expression in _pairs(arg[start:_close(arg, start) + 1]):
                            if key in keys and key not in OPTION_KEYS:  # those are read already
                                self.value(expression, name + '()')
                else:
                    self.value(arg, name + '()')


    def showing(self, name, body):
        """Read a function named for its words: what it returns, and the
        lines it pushes onto a list of its own."""
        kind = name + '()'
        n = len(body)
        # (const c = …, parts = [] declares parts too.)
        own = {body[j + 1].value for j in range(n - 3) if body[j].value in ('const', 'let', ',')
               and body[j + 1].kind == 'id' and body[j + 2].value == '=' and body[j + 3].value == '['}
        if body[0].value != '{':
            self.returned(body, kind)
            return
        for j, token in enumerate(body):
            if token.kind == 'id' and token.value == 'return':
                self.returned(_expression(body, j + 1), kind)
            elif token.kind == 'id' and token.value == 'push' and j >= 2 and body[j - 1].value == '.' \
                    and body[j - 2].value in own and j + 1 < n and body[j + 1].value == '(':
                for arg in _arguments(body, j + 1):
                    self.value(arg, kind)


    def returned(self, expression, kind):
        """What a showing function returns: its words, or for a record
        ({label, note}) only the fields that are words, not its codes."""
        if expression and expression[0].value == '{' and _close(expression, 0) == len(expression) - 1:
            for key, value in _pairs(expression):
                if key in WORD_FIELDS:
                    self.value(value, kind)
            return
        self.value(expression, kind)


def _says_attributes(tokens, i):
    """Whether the object literal holding token ``i`` lists data-i18n-attrs,
    so the catalogue says its attributes."""
    depth = 0
    for j in range(i - 1, -1, -1):
        value = tokens[j].value if tokens[j].kind == 'p' else None
        if value in (')', ']', '}'):
            depth += 1
        elif value in ('(', '['):
            if depth == 0:
                return False
            depth -= 1
        elif value == '{':
            if depth == 0:
                return any(token.value in ('data-i18n-attrs', 'i18nAttrs')
                           for token in tokens[j:_close(tokens, j) + 1])
            depth -= 1
    return False


def _declaration(tokens, i, name, reach=600):
    """What ``name`` was declared as (const/let/var), with what was added
    to it since (``name += …``), looking back from ``i`` no further than
    ``reach`` tokens, or None."""
    added = []
    for j in range(i - 1, max(-1, i - reach), -1):
        if tokens[j].kind != 'id' or tokens[j].value != name or j + 1 >= len(tokens):
            continue
        if tokens[j + 1].value == '+=' and not (j and tokens[j - 1].value in ('.', '?.')):
            added += [Tok('p', '+', tokens[j].line)] + _expression(tokens, j + 2)
        elif j and tokens[j - 1].value in ('const', 'let', 'var') and tokens[j + 1].value == '=':
            return _expression(tokens, j + 2) + added
    return None


def _showing_body(tokens, i):
    """The body of the function or method named at ``tokens[i]``, if this
    is where it is defined: ``function name(…) {…}``, ``const name = (…) =>
    …``, or a class's ``name(…) {…}``."""
    n = len(tokens)
    before = tokens[i - 1] if i else None
    j = i + 1
    if before is not None and before.value in ('const', 'let', 'var') and j < n and tokens[j].value == '=':
        j += 1
        if j < n and tokens[j].value == 'async':
            j += 1
        if j < n and tokens[j].value == 'function':
            j += 1
        if j < n and tokens[j].kind == 'id' and j + 1 < n and tokens[j + 1].value == '=>':
            return _body(tokens, j + 2)
    elif not (before is None or before.value == 'function' or (before.kind == 'p' and before.value in ('}', ';', '{'))
              or before.value == 'async'):
        return None
    if j >= n or tokens[j].value != '(':
        return None
    end = _close(tokens, j) + 1
    if end < n and tokens[end].value == '=>':
        return _body(tokens, end + 1)
    if end < n and tokens[end].value == '{' and tokens[i].value not in STATEMENTS:
        return _body(tokens, end)
    return None


# A helper's argument, standing in for it while its body is read:
# 'Qz<index>_<key> Qzmark', the key '-' for the argument itself.
_MARK = re.compile(r'Qz(\d+\+?)_([\w$-]+) Qzmark')
# Helpers are short; a module's whole factory is not one.
HELPER_TOKENS = 1500
NOT_HELPERS = CALL_SINKS | SAYING_CALLS | ERRORS | {'t', 'uiText', 'editorText', 'say', 'Option'}


def _pairs(tokens):
    """An object literal's (key, value tokens), for plain ``key: value`` entries."""
    pairs = []
    for entry in _arguments(tokens, 0):
        if len(entry) >= 3 and entry[0].kind in ('id', 'str') and entry[1].kind == 'p' and entry[1].value == ':':
            pairs.append((entry[0].value, entry[2:]))
    return pairs


def _functions(tokens):
    """(name, parameter token lists, body tokens) of each named function."""
    n = len(tokens)
    for i, token in enumerate(tokens):
        if token.kind != 'id':
            continue
        name, paren = None, None
        nxt = tokens[i + 1] if i + 1 < n else None
        if token.value == 'function' and nxt is not None and nxt.kind == 'id' and i + 2 < n and tokens[i + 2].value == '(':
            name, paren = nxt.value, i + 2
        elif token.value in ('const', 'let', 'var') and nxt is not None and nxt.kind == 'id' \
                and i + 3 < n and tokens[i + 2].value == '=':
            j = i + 3
            if tokens[j].kind == 'id' and tokens[j].value == 'async':
                j += 1
            if j < n and tokens[j].kind == 'id' and tokens[j].value == 'function':
                j += 1
                if j < n and tokens[j].kind == 'id':
                    j += 1
            if j < n and tokens[j].value == '(':
                name, paren = nxt.value, j
            elif j + 1 < n and tokens[j].kind == 'id' and tokens[j + 1].value == '=>':
                if nxt.value not in NOT_HELPERS:
                    yield nxt.value, [[tokens[j]]], _body(tokens, j + 2)
                continue
        if name is None or name in NOT_HELPERS:
            continue
        start = _close(tokens, paren) + 1
        if start < n and tokens[start].value == '=>':
            start += 1
        elif not (start < n and tokens[start].value == '{'):
            continue
        yield name, _arguments(tokens, paren), _body(tokens, start)


def _body(tokens, start):
    if start < len(tokens) and tokens[start].kind == 'p' and tokens[start].value == '{':
        return tokens[start:_close(tokens, start) + 1]
    return _expression(tokens, start)


def _parameters(params):
    """{local name: (argument index, key or None)} for a function's parameters."""
    names = {}
    for index, param in enumerate(params):
        if not param:
            continue
        if param[0].value == '...' and len(param) > 1 and param[1].kind == 'id':
            names[param[1].value] = (f'{index}+', None)
        elif param[0].kind == 'id' and (len(param) == 1 or param[1].value == '='):
            names[param[0].value] = (index, None)
        elif param[0].value == '{':
            inner = param[:_close(param, 0) + 1]
            for entry in _arguments(inner, 0):
                if entry and entry[0].kind == 'id':
                    renamed = len(entry) > 2 and entry[1].value == ':' and entry[2].kind == 'id'
                    names[entry[2].value if renamed else entry[0].value] = (index, entry[0].value)
    return names


def _carried(expression, j, local):
    """Whether the value at ``expression[j]`` is what the expression gives:
    it stands outside every call, or inside only calls that hand it back
    (escapeHtml(…), a local function that returns that argument), not a DOM
    method's or a formatter's. ``local`` maps such functions to the
    argument positions they return."""
    depth, commas = 0, 0
    for k in range(j - 1, -1, -1):
        token = expression[k]
        if token.kind != 'p':
            continue
        if token.value in ')]}':
            depth += 1
        elif token.value in '([{':
            if depth:
                depth -= 1
                continue
            callee = expression[k - 1] if k else None
            if token.value == '(' and callee is not None and callee.kind == 'id' and callee.value not in REGEX_BEFORE:
                member = k > 1 and expression[k - 2].value in ('.', '?.')
                if member or not (callee.value in TRANSPARENT or commas in local.get(callee.value, ())):
                    return False
            commas = 0
        elif token.value == ',' and not depth:
            commas += 1
    return True


def _returned(params, body):
    """The argument positions a function hands back (return cell.text)."""
    names = _parameters(params)
    found = set()
    starts = [0] if not (body and body[0].value == '{') else \
        [i + 1 for i, token in enumerate(body) if token.kind == 'id' and token.value == 'return']
    for start in starts:
        expression = _expression(body, start)
        for j, token in enumerate(expression):
            if token.kind == 'id' and token.value in names and not (j and expression[j - 1].value in ('.', '?.')) \
                    and isinstance(names[token.value][0], int):
                found.add(names[token.value][0])
    return found


def _aliases(body, names, local=None):
    """``names`` with the locals that carry one of them: ``const text =
    label || ''``, ``const value = cellValue(cell)``, and the items of a list
    one is (``cells.map(cell => …)``, ``for (const cell of cells)``)."""
    names = dict(names)
    n = len(body)
    for _ in range(3):
        before = len(names)
        for i, token in enumerate(body):
            if token.kind != 'id':
                continue
            if token.value in ('const', 'let', 'var') and i + 2 < n and body[i + 1].kind == 'id' \
                    and body[i + 2].value == '=' and body[i + 1].value not in names:
                expression = _expression(body, i + 3)
                for j, item in enumerate(expression):
                    measured = j + 2 < len(expression) and expression[j + 1].value in ('.', '?.') and (
                        expression[j + 2].value in ('length', 'size', 'id', 'key', 'kind', 'type')
                        or j + 3 < len(expression) and expression[j + 3].value == '('
                        and expression[j + 2].value not in SHOWN_METHODS)
                    if item.kind == 'id' and item.value in names and not measured \
                            and not (j and expression[j - 1].value in ('.', '?.')) and _carried(expression, j, local or {}):
                        names[body[i + 1].value] = names[item.value]
                        break
            elif token.value in names and i + 4 < n and body[i + 1].value in ('.', '?.') \
                    and body[i + 2].value in ('map', 'forEach', 'flatMap') and body[i + 3].value == '(':
                j = i + 5 if body[i + 4].value == '(' else i + 4
                if j < n and body[j].kind == 'id' and body[j].value not in names:
                    names[body[j].value] = names[token.value]
            elif token.value in ('const', 'let') and i + 3 < n and body[i + 1].kind == 'id' \
                    and body[i + 2].value == 'of' and body[i + 3].kind == 'id' and body[i + 3].value in names:
                names.setdefault(body[i + 1].value, names[body[i + 3].value])
        if len(names) == before:
            break
    return names


def _stand_in(tokens, names):
    """``tokens`` with each use of a name in ``names`` replaced by its mark."""
    out, i, n = [], 0, len(tokens)
    while i < n:
        token = tokens[i]
        if token.kind == 'tpl':
            copy = Tok('tpl', None, token.line, [part if index % 2 == 0 else _stand_in(part, names)
                                                 for index, part in enumerate(token.parts)])
            copy.newline = token.newline
            out.append(copy)
            i += 1
            continue
        before = tokens[i - 1] if i else None
        after = tokens[i + 1] if i + 1 < n else None
        declared = before is not None and before.value in ('.', '?.', 'const', 'let', 'var')
        key_of_object = after is not None and after.value == ':' and before is not None and before.value in ('{', ',')
        if token.kind == 'id' and token.value in names and not declared and not key_of_object:
            index, key = names[token.value]
            step = 1
            # An option it reads (options.text), not a method it calls (rows.map(…)).
            if key is None and after is not None and after.value in ('.', '?.') and i + 2 < n and tokens[i + 2].kind == 'id' \
                    and not (i + 3 < n and tokens[i + 3].value in ('(', '?.')):
                key, step = tokens[i + 2].value, 3
            mark = Tok('str', f'Qz{index}_{key or "-"} Qzmark', token.line)
            mark.newline = token.newline
            out.append(mark)
            i += step
            continue
        out.append(token)
        i += 1
    return out


def _codes(body, names):
    """The arguments a helper also reads as a code: looked up (LABELS[kind])
    or compared (kind === 'region'), so a lone code word handed to it is a
    code, though it may show the argument when the lookup fails."""
    codes = set()
    for i, token in enumerate(body):
        if token.kind != 'id' or token.value not in names or names[token.value][1] is not None:
            continue
        before = body[i - 1] if i else None
        after = body[i + 1] if i + 1 < len(body) else None
        looked_up = before is not None and before.value == '[' and after is not None and after.value == ']' \
            and i > 1 and (body[i - 2].kind == 'id' or body[i - 2].value in (')', ']', '}'))
        compared = (before is not None and before.value in ('===', '!==')) or (after is not None and after.value in ('===', '!=='))
        if looked_up or compared:
            codes.add(names[token.value][0])
    return codes


def _said_by_catalogue(body):
    """Names a helper hands the catalogue as the element's message
    (node.dataset.i18n = key; node.setAttribute('data-i18n', key))."""
    said = set()
    for i, token in enumerate(body):
        if token.value == 'i18n' and i > 1 and body[i - 2].value == 'dataset' and i + 2 < len(body) \
                and body[i + 1].value == '=' and body[i + 2].kind == 'id':
            said.add(body[i + 2].value)
        if token.value == 'setAttribute' and i + 4 < len(body) and body[i + 2].value == 'data-i18n' \
                and body[i + 4].kind == 'id':
            said.add(body[i + 4].value)
    return said


def find_helpers(tokens, saying=()):
    """The local functions of a script that write an argument where a reader
    sees it -- as text, a spoken attribute, a status line or markup's
    words, directly or through another such helper -- as Scan.helpers,
    and the names (as their kind, 'name()') of those that only say their
    words from the catalogue."""
    functions = [(name, params, body) for name, params, body in _functions(tokens)
                 if len(body) <= HELPER_TOKENS and not STATUS_CALL.match(name)]
    # A value carried through a local call is the value only for a small
    # function that hands it back (cellValue(cell)), not a fetch or a builder.
    local = {name: _returned(params, body) for name, params, body in functions if len(body) <= 80}
    helpers, saying = {}, set(saying)
    for _ in range(6):
        found, loud = {}, set()
        for name, params, body in functions:
            names = _aliases(body, _parameters(params), local)
            for said in _said_by_catalogue(body):
                names.pop(said, None)
            if not names:
                continue
            scan = Scan('', saying=saying, helpers=helpers)
            scan.walk(_stand_in(body, names))
            codes = _codes(body, names)
            # A helper that lists its attributes in data-i18n-attrs has them said.
            attrs_said = any(token.value in ('data-i18n-attrs', 'i18nAttrs') for token in body)
            for _path, kind, text, _line in scan.found:
                if attrs_said and kind in ATTRIBUTE_SINKS:
                    continue
                plain = kind.removesuffix('#code')
                if _MARK.search(text) and not (plain.startswith('option ') or plain in SAYING_CALLS or plain in TIP_SINKS
                                                or plain in scan.saying):
                    loud.add(name)
                for index, key in _MARK.findall(text):
                    index = index if index.endswith('+') else int(index)
                    if (kind.endswith('#code') or index in codes) and key == '-':
                        key = '#code'
                    shown = found.setdefault(name, {})
                    if key == '-':
                        shown[index] = None
                    elif shown.get(index, set()) is not None:
                        shown.setdefault(index, set()).add(key)
        # A helper that only hands its words to sinks that say them from the
        # catalogue (status(t-saying), notify) says them too.
        quiet = {name + '()' for name in found if name not in loud}
        if found == helpers and quiet <= saying:
            break
        helpers = found
        saying |= quiet
    return helpers, saying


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
    tokens, _ = tokenize(source)
    helpers, saying = find_helpers(tokens, saying_helpers(source))
    scan = Scan(path, keys, saying, helpers)
    scan.walk(tokens)
    return [row for row in scan.found if not _MARK.search(row[2])]


class _LinedMarkup(_Markup):
    """_Markup that notes the line each finding starts on."""

    def __init__(self, keys=frozenset()):
        super().__init__(keys)
        self.lines = []

    def _note(self):
        self.lines += [self.getpos()[0]] * (len(self.found) - len(self.lines))

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        self._note()

    def handle_data(self, data):
        super().handle_data(data)
        self._note()


def scan_page(source, path='<page>', keys=frozenset()):
    """Every (path, kind, text, line) of unmarked English in a page's markup."""
    parser = _LinedMarkup(keys)
    parser.feed(source)
    parser.close()
    return [(path, 'html-' + kind, ' '.join(words.split())[:160], line)
            for (kind, words), line in zip(parser.found, parser.lines) if words not in PAGE_NAMES]


def scan_web(root=ROOT):
    found, keys = [], catalogue_keys(root)
    for path in sorted((root / 'web').glob('*.js')):
        if path.name in SKIP_FILES or path.name.endswith('.min.js'):
            continue
        found += scan_source(path.read_text(encoding='utf-8'), str(path.relative_to(root)), keys)
    for path in sorted((root / 'web').glob('*.html')):
        if path.name not in SKIP_PAGES:
            found += scan_page(path.read_text(encoding='utf-8'), str(path.relative_to(root)), keys)
    return [row for row in found if row[:3] not in STAYS_ENGLISH
            and not (row[1] == 'Error' and (row[0], row[2]) in QUIET_ERRORS)]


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
