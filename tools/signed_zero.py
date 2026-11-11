#!/usr/bin/env python3
"""Find raw .toFixed() figures that may read "-0.0" in web/*.js.

(-0.04).toFixed(1) is "-0.0": a sea level, a temperature or a drift that
rounds to nothing reads as a small loss. A script that writes signed
figures for readers keeps a local unsignedZero() (or editorUnsignedZero(),
the same one-line helper as web/formatting.js) and passes its toFixed text
through it; signedChange() does the same for a change shown with its sign.

This reads every script that keeps that helper and names each .toFixed()
whose text is neither passed through it nor obviously harmless:

* turned back into a number (Number(…), parseFloat(…), unary +), which
  drops the sign of a zero;
* of a size that cannot be negative (Math.abs(…), Math.hypot(…));
* written for machines: an SVG or HTML attribute other than the spoken ones
  and an input's value, a style, a URL parameter.

What is left -- figures that are never negative, path coordinates -- sits
in the guard's baseline (tests/fixtures/signed_zero.tsv), counted per
expression. A script may lose lines from it as they are wrapped, never
gain one.

``python3 tools/signed_zero.py`` lists them by file;
``--write-baseline`` records today's as the guard's baseline.
"""
import argparse
import collections
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / 'tests/fixtures/signed_zero.tsv'

# The helper every guarded script keeps, word for word but for its name.
HELPER = re.compile(r'\b(?:const\s+(?P<arrow>\w*[uU]nsignedZero)\s*=\s*text\s*=>|'
                    r'function\s+(?P<function>\w*[uU]nsignedZero)\s*\(text\))')
HELPER_BODY = "/^-[0.]+$/.test(text) ? text.slice(1) : text"
WRAPPERS = re.compile(r'(?:\b\w*[uU]nsignedZero|\bsignedChange|\bNumber|\bparseFloat)\s*\(\s*$')
UNSIGNED = re.compile(r'^(?:Math\.abs|Math\.hypot)\s*\(')
# Attributes a reader sees or hears; every other one is for the browser.
SPOKEN = {'title', 'aria-label', 'aria-description', 'aria-valuetext', 'alt', 'placeholder', 'value'}
ATTRIBUTE = re.compile(r'\b([\w:-]+)\s*=\s*"[^"]*\$\{\s*$')
SET_ATTRIBUTE = re.compile(r"setAttribute\(\s*'([\w:-]+)'\s*,")
URL_PARAMETER = re.compile(r'(?:[?&][\w-]+=\$\{\s*$|searchParams\.set\([^)]*,\s*(?:String\()?\s*$)')
MACHINE_LINE = re.compile(r'\.style\.|setProperty\(|\bstyle="|dataset\.')
CALL = '.toFixed('


def receiver_start(source, end):
    """Index where the expression ending at ``end`` (just before .toFixed) starts."""
    i = end - 1
    while i >= 0:
        ch = source[i]
        if ch in ')]':
            depth, opening = 0, '(' if ch == ')' else '['
            while i >= 0:
                if source[i] == ch:
                    depth += 1
                elif source[i] == opening:
                    depth -= 1
                    if depth == 0:
                        break
                i -= 1
            i -= 1
        elif ch.isalnum() or ch in '_$.':
            i -= 1
        elif ch == '?' and source.startswith('?.', i):
            i -= 1
        else:
            break
    return i + 1


def call_end(source, start):
    """Index just past the ``)`` closing the call whose ``(`` is at ``start``."""
    depth = 0
    for i in range(start, len(source)):
        if source[i] == '(':
            depth += 1
        elif source[i] == ')':
            depth -= 1
            if depth == 0:
                return i + 1
    return len(source)


def harmless(source, start, line_before):
    receiver = source[start:]
    if UNSIGNED.match(receiver):
        return True
    before = source[max(0, start - 200):start]
    if WRAPPERS.search(before):
        return True
    stripped = before.rstrip()
    if stripped.endswith('+') and not stripped.endswith('++'):
        ahead = stripped[:-1].rstrip()
        if not ahead or ahead[-1] in '(,:=?[{!&|':
            return True
    attribute = ATTRIBUTE.search(line_before)
    if attribute and attribute.group(1) not in SPOKEN:
        return True
    named = SET_ATTRIBUTE.findall(line_before)
    if named and named[-1] not in SPOKEN:
        return True
    return bool(URL_PARAMETER.search(line_before) or MACHINE_LINE.search(line_before))


def scan_source(source, path='<source>'):
    """(path, expression, line) for each raw toFixed in a guarded script."""
    found = []
    index = source.find(CALL)
    while index >= 0:
        start = receiver_start(source, index)
        end = call_end(source, index + len(CALL) - 1)
        line_start = source.rfind('\n', 0, start) + 1
        if not harmless(source, start, source[line_start:start]):
            expression = re.sub(r'\s+', ' ', source[start:end])
            found.append((path, expression, source.count('\n', 0, index) + 1))
        index = source.find(CALL, end)
    return found


def guarded(source):
    """The helper names a script keeps, if it keeps the helper at all."""
    return [match.group('arrow') or match.group('function') for match in HELPER.finditer(source)]


def helper_drift(source):
    """Helpers whose body is not the shared one-liner."""
    return [match.group('arrow') or match.group('function') for match in HELPER.finditer(source)
            if HELPER_BODY not in source[match.end():match.end() + 120]]


def scripts():
    for path in sorted((ROOT / 'web').glob('*.js')):
        if path.name == 'formatting.js':
            continue
        source = path.read_text(encoding='utf-8')
        if guarded(source):
            yield path.relative_to(ROOT).as_posix(), source


def scan_web():
    rows = []
    for name, source in scripts():
        rows.extend(scan_source(source, name))
    return rows


def keyed(rows):
    return collections.Counter((path, expression) for path, expression, _line in rows)


def read_baseline():
    counts = collections.Counter()
    if not BASELINE.exists():
        return counts
    for line in BASELINE.read_text(encoding='utf-8').splitlines():
        if not line or line.startswith('#'):
            continue
        path, expression, count = line.split('\t')
        counts[(path, expression)] += int(count)
    return counts


def write_baseline(counts):
    lines = [
        '# Raw .toFixed() figures in scripts that keep unsignedZero() (tools/signed_zero.py):',
        '# never negative, or coordinates the guard cannot tell from text. Wrap one and',
        '# delete it here; never add one: a signed figure for readers goes through unsignedZero().',
    ]
    for (path, expression), count in sorted(counts.items()):
        lines.append(f'{path}\t{expression}\t{count}')
    BASELINE.write_text('\n'.join(lines) + '\n', encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--write-baseline', action='store_true')
    args = parser.parse_args()
    rows = scan_web()
    if args.write_baseline:
        write_baseline(keyed(rows))
        print(f'{len(rows)} raw figures recorded in {BASELINE.relative_to(ROOT)}')
        return
    for path, expression, line in rows:
        print(f'{path}:{line}\t{expression}')


if __name__ == '__main__':
    main()
