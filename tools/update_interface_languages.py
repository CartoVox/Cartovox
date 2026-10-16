#!/usr/bin/env python3
"""Build offline locale catalogs and conservatively mark literal UI messages.

Only known literal leaf text/attributes are marked. Interpolated author data,
input values, code blocks and message IDs are never translated. --mark is an
explicit source migration; ordinary runs only rebuild/check the catalogs.
"""
import argparse
import ast
import csv
import html
import json
from pathlib import Path
import re

ROOT=Path(__file__).resolve().parents[1]
LANGUAGES=('en','de','fr','es','pt','pl')
LEAF=re.compile(r'<(h[1-6]|legend|label|summary|button|span|option|a|small|strong|p)(\s[^>]*|)>([^<>]*)</\1>',re.S)
ATTR=re.compile(r'\b(aria-label|title|placeholder)="([^"]*)"')


def catalogs():
    result={language:{} for language in LANGUAGES}
    with (ROOT/'tools/localisation/messages.tsv').open(encoding='utf-8',newline='') as source:
        rows=csv.reader(source,delimiter='\t');header=next(rows)
        if header!=['English',*LANGUAGES[1:]]:raise ValueError('Invalid locale source columns')
        for row in rows:
            if len(row)!=6 or not all(row) or row[0] in result['en']:raise ValueError('Incomplete or duplicate locale message: '+repr(row))
            if any('\x00' in text or '<' in text or '>' in text for text in row):raise ValueError('Messages must be inert text')
            for language,text in zip(LANGUAGES,row):result[language][row[0]]=text
    return result


def mark(source,keys):
    def leaf(match):
        tag,attrs,text=match.groups();key=' '.join(html.unescape(text).split())
        if key not in keys or re.search(r'\bdata-i18n(?:\s*=|\s|$)',attrs) or 'data-i18n-ignore' in attrs:return match.group(0)
        return '<'+tag+attrs+' data-i18n="'+html.escape(key,quote=True)+'">'+text+'</'+tag+'>'
    source=LEAF.sub(leaf,source)
    # Opening tags may have labelled icons even when their visible label is
    # in a span. Keep the DOM's accessible and visible names in the same locale.
    def opening(match):
        tag=match.group(0)
        if 'data-i18n-attrs=' in tag or 'data-i18n-ignore' in tag:return tag
        # A '>' inside a template expression (`${a >= b}`) ends the match early.
        if tag.count('{')!=tag.count('}'):return tag
        attrs=[row.group(1) for row in ATTR.finditer(tag) if html.unescape(row.group(2)) in keys]
        return tag[:-1]+' data-i18n-attrs="'+' '.join(attrs)+'">' if attrs else tag
    return re.sub(r'<[a-zA-Z][^>]*>',opening,source)


# Text a script renders goes through t('…') (web/interface-language.js), and
# markup names its message in data-i18n="…" or dataset.i18n = '…'. A literal
# key that is not a catalog message would stay English in every language.
CALL=re.compile(r"(?<![\w$])(?:t|uiText|editorText|localRebuildText)(?:\?\.)?\(\s*(?:'((?:[^'\\\n]|\\.)*)'|\"((?:[^\"\\\n]|\\.)*)\"|`([^`$\\]*)`)")
MARKED=re.compile(r"""data-i18n="([^"$]*)"|\.dataset\.i18n\s*=\s*'([^'\\]*)'""")
OPENING=re.compile(r'<[a-zA-Z][^<>]*\bdata-i18n-attrs="([^"$]*)"[^<>]*>')


def marked_keys(source):
    """Every literal message key a source names, as (kind, key)."""
    keys=[]
    for match in CALL.finditer(source):
        key=next(group for group in match.groups() if group is not None)
        keys.append(('t()',re.sub(r"\\(['\"\\])",r'\1',key)))
    keys+=[('data-i18n',html.unescape(a or b)) for a,b in MARKED.findall(source)]
    for match in OPENING.finditer(source):
        for name in match.group(1).split():
            value=re.search(r'\b'+re.escape(name)+r'="([^"]*)"',match.group(0))
            if value and '${' not in value.group(1):keys.append((name,html.unescape(value.group(1))))
    return [(kind,key) for kind,key in keys if key.strip()]


def server_keys():
    """Every literal Text('…') message the server writes (world/ui_text.py),
    as (path, key): the client says them from the same catalog."""
    found=[]
    for path in sorted([*(ROOT/'world').glob('*.py'),*(ROOT/'studio_routes').glob('*.py')]):
        source=path.read_text(encoding='utf-8')
        if 'ui_text' not in source or path.name=='ui_text.py':continue
        for node in ast.walk(ast.parse(source)):
            if (isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id=='Text'
                    and node.args and isinstance(node.args[0],ast.Constant) and isinstance(node.args[0].value,str)):
                found.append((path,node.args[0].value))
    return found


def missing_keys(messages):
    missing=[]
    for path in sorted((ROOT/'web').glob('*')):
        if path.suffix not in ('.js','.html') or path.name=='interface-language.js':continue
        for kind,key in marked_keys(path.read_text(encoding='utf-8')):
            if key not in messages:missing.append(f'{path.relative_to(ROOT)}: {kind} {key!r}')
    for path,key in server_keys():
        if key not in messages:missing.append(f'{path.relative_to(ROOT)}: Text() {key!r}')
    return sorted(set(missing))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check',action='store_true');parser.add_argument('--mark',action='store_true')
    parser.add_argument('--exclude',action='append',default=[])
    args=parser.parse_args();values=catalogs();changed=[]
    for language,messages in values.items():
        path=ROOT/'web/locales'/f'{language}.json'
        body=json.dumps(dict(locale=language,messages=messages),ensure_ascii=False,sort_keys=True,indent=2)+'\n'
        if not path.exists() or path.read_text(encoding='utf-8')!=body:
            changed.append(str(path.relative_to(ROOT)))
            if not args.check:path.parent.mkdir(parents=True,exist_ok=True);path.write_text(body,encoding='utf-8')
    if args.mark:
        excluded=set(args.exclude)|{'web/interface-language.js','web/free-reader.html'}
        for path in sorted((ROOT/'web').glob('*')):
            if path.suffix not in ('.js','.html') or str(path.relative_to(ROOT)) in excluded:continue
            source=path.read_text(encoding='utf-8');body=mark(source,values['en'])
            if body!=source:
                changed.append(str(path.relative_to(ROOT)))
                if not args.check:path.write_text(body,encoding='utf-8')
    print(f'{len(values["en"])} messages in {len(LANGUAGES)} catalogs; {len(changed)} files '+('would change' if args.check else 'updated'))
    missing=missing_keys(values['en'])
    for row in missing:print('Not in tools/localisation/messages.tsv: '+row)
    if missing or (args.check and changed):raise SystemExit(1)


if __name__=='__main__':main()
