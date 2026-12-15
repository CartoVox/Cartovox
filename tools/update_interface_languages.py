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
import hashlib
import io
from pathlib import Path
import re
from collections import Counter

ROOT=Path(__file__).resolve().parents[1]
LANGUAGES=('en','de','fr','es','pt','pl')
LEAF=re.compile(r'<(h[1-6]|legend|label|summary|button|span|option|a|small|strong|p)(\s[^>]*|)>([^<>]*)</\1>',re.S)
ATTR=re.compile(r'\b(aria-label|title|placeholder)="([^"]*)"')
TOKENS=re.compile(r'\{([A-Za-z][A-Za-z0-9_]*)\}')
PLURAL=re.compile(r'\{([A-Za-z][A-Za-z0-9_]*)\|([^{}]*)\}')
CATEGORIES={'zero','one','two','few','many','other'}
# One English word with two meanings has a message for each, its key ending
# in the meaning's context: "Plates|tectonic" (web/interface-language.js,
# world/ui_text.py and docs/localisation-glossary.md).
CONTEXT=re.compile(r'\|[a-z][a-z0-9-]*$')


def plain(key):
    """A key's English: the key without its |context."""
    return CONTEXT.sub('',key)


def filed(key):
    """The key English with a < or > is filed under: the signs as {lt} and
    {gt}, which the runtime says back (web/interface-language.js)."""
    return key.replace('<','{lt}').replace('>','{gt}')


# The browser loader's bound on one catalogue (web/interface-language.js). The six catalogues
# reached the old 4Mi units on 16 Dec 2026 (French at 4,194,467); keep the two in step.
CATALOG_MAX_UNITS=8*1024*1024


def utf16_units(text):
    return len(text.encode('utf-16-le',errors='surrogatepass'))//2


def catalog_body(language,messages):
    body=json.dumps(dict(locale=language,messages=messages),ensure_ascii=False,sort_keys=True,indent=2)+'\n'
    # The loader bounds response.text().length before parsing, not just each
    # individual message. Large individually valid entries can exceed it.
    if utf16_units(body)>CATALOG_MAX_UNITS:
        raise ValueError(f'Interface language catalog is too large: {language}')
    return body


def validate_row(row):
    """Match the runtime catalogue's inert-text/placeholder contract at source."""
    if len(row)!=6 or not all(isinstance(text,str) and text for text in row):
        raise ValueError('Incomplete locale message: '+repr(row))
    key=row[0]
    # JavaScript's catalogue validator measures UTF-16 code units, including
    # two units for supplementary characters such as emoji.
    if utf16_units(key)>2000 or any(utf16_units(text)>4000 or re.search(r'[<>\x00-\x08\x0b\x0c\x0e-\x1f]',text) for text in row):
        raise ValueError('Messages must be bounded inert text: '+repr(key))
    expected=Counter(TOKENS.findall(key))
    for language,text in zip(LANGUAGES,row):
        if Counter(TOKENS.findall(text))!=expected:
            raise ValueError(f'Placeholder mismatch in {language}: {key!r}')
        # A plural choice ({count|one:…|few:…|other:…}) names a value of
        # its key and only CLDR categories (web/interface-language.js).
        for name,forms in PLURAL.findall(text):
            if name not in expected or not all(form.split(':',1)[0] in CATEGORIES and ':' in form
                                               for form in forms.split('|')):
                raise ValueError(f'Bad plural choice in {language}: {key!r}')


def catalogs(source_bytes=None):
    result={language:{} for language in LANGUAGES}
    if source_bytes is None:source_bytes=(ROOT/'tools/localisation/messages.tsv').read_bytes()
    with io.StringIO(source_bytes.decode('utf-8'),newline='') as source:
        rows=csv.reader(source,delimiter='\t');header=next(rows)
        if header!=['English',*LANGUAGES[1:]]:raise ValueError('Invalid locale source columns')
        for row in rows:
            validate_row(row)
            if row[0] in result['en']:raise ValueError('Duplicate locale message: '+repr(row[0]))
            for language,text in zip(LANGUAGES,row):result[language][row[0]]=text
            # A key with its context ("Plates|tectonic") reads in English
            # as the word alone.
            result['en'][row[0]]=plain(row[0])
    if len(result["en"])>45000:raise ValueError('Interface language catalog is too large')
    # Validate every locale before a normal build writes its first file.
    for language,messages in result.items():catalog_body(language,messages)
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
MARKED=re.compile(r"""data-i18n(?:-html)?="([^"$]*)"|\.dataset\.i18n\s*=\s*'([^'\\]*)'""")
OPENING=re.compile(r'<[a-zA-Z][^<>]*\bdata-i18n-attrs="([^"$]*)"[^<>]*>')
# A script names an attribute's key as markup does: an options object's
# 'data-i18n-title': 'Plates|tectonic', setAttribute('data-i18n-title', …)
# or dataset.i18nTitle = '…' (likewise aria-label, placeholder, alt).
DECLARED=re.compile(r"""(?:['"]data-i18n-(title|aria-label|placeholder|alt)['"]\s*(?::|,)\s*|\.dataset\.i18n(Title|AriaLabel|Placeholder|Alt)\s*=\s*)'([^'\\\n$]*)'""")


def marked_keys(source):
    """Every literal message key a source names, as (kind, key)."""
    keys=[]
    for match in CALL.finditer(source):
        key=next(group for group in match.groups() if group is not None)
        keys.append(('t()',re.sub(r"\\(['\"\\])",r'\1',key)))
    keys+=[('data-i18n',html.unescape(a or b)) for a,b in MARKED.findall(source)]
    keys += [('field tip', html.unescape(key)) for key in re.findall(r'data-field-tip="([^"$]+)"', source)]
    for markup,script,key in DECLARED.findall(source):
        keys.append((markup or script[0].lower()+script[1:],key))
    for match in OPENING.finditer(source):
        for name in match.group(1).split():
            # data-i18n-title="Plates|tectonic" names the attribute's key.
            declared=re.search(r'\sdata-i18n-'+re.escape(name)+r'="([^"$]*)"',match.group(0))
            if declared:
                keys.append((name,html.unescape(declared.group(1))))
                continue
            value=re.search(r'\b'+re.escape(name)+r'="([^"]*)"',match.group(0))
            if value and '${' not in value.group(1):keys.append((name,html.unescape(value.group(1))))
    return [(kind,key) for kind,key in keys if key.strip()]


def server_keys(source_hashes=None):
    """Every literal Text('…') message the server writes (world/ui_text.py),
    as (path, key): the client says them from the same catalog."""
    found=[]
    for path in sorted([*(ROOT/'world').glob('*.py'),*(ROOT/'studio_routes').glob('*.py')]):
        body=path.read_bytes();source=body.decode('utf-8')
        if source_hashes is not None:source_hashes[str(path.relative_to(ROOT))]=hashlib.sha256(body).hexdigest()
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
            if filed(key) not in messages:missing.append(f'{path.relative_to(ROOT)}: {kind} {key!r}')
    for path,key in server_keys():
        if filed(key) not in messages:missing.append(f'{path.relative_to(ROOT)}: Text() {key!r}')
    return sorted(set(missing))


def review_context_paths():
    return sorted([path for path in (ROOT/'web').glob('*')
                   if path.suffix in ('.js','.html') and path.name!='interface-language.js']
                  +list((ROOT/'world').glob('*.py'))+list((ROOT/'studio_routes').glob('*.py')))


def review_packet(values, output):
    """Export exact text and source context for human review, without approval."""
    output=Path(output)
    if output.exists():raise FileExistsError(output)
    source=ROOT/'tools/localisation/messages.tsv'
    source_bytes=source.read_bytes()
    if catalogs(source_bytes)!=values:
        raise ValueError('Translations changed before review export; reload the source and retry.')
    inventory=review_context_paths()
    source_hashes={}
    contexts={key:set() for key in values['en']}
    for path in sorted((ROOT/'web').glob('*')):
        if path.suffix not in ('.js','.html') or path.name=='interface-language.js':continue
        body=path.read_bytes()
        source_hashes[str(path.relative_to(ROOT))]=hashlib.sha256(body).hexdigest()
        for kind,key in marked_keys(body.decode('utf-8')):
            if key in contexts:contexts[key].add(f'{path.relative_to(ROOT)} ({kind})')
    for path,key in server_keys(source_hashes):
        if key in contexts:contexts[key].add(f'{path.relative_to(ROOT)} (Text)')
    summary={'schema_version':2,'source_sha256':hashlib.sha256(source_bytes).hexdigest(),
             'context_source_sha256':source_hashes,'native_review':'pending','locales':{}}
    packets={}
    for language in LANGUAGES[1:]:
        rows=[]
        for key,text in sorted(values[language].items()):
            rows.append({'key':key,'translation':text,'unchanged_from_english':text==plain(key),
                'source_references':sorted(contexts[key]),'review_status':'unreviewed',
                'review_comment':'','entry_sha256':hashlib.sha256(
                    json.dumps([language,key,text],ensure_ascii=False).encode('utf-8')).hexdigest()})
        filename=f'{language}.json'
        body=json.dumps({'locale':language,'source_sha256':summary['source_sha256'],
                         'context_source_sha256':source_hashes,
                         'native_review':'pending','entries':rows},ensure_ascii=False,indent=2)+'\n'
        packets[filename]=body
        summary['locales'][language]={'entries':len(rows),
            'unchanged_from_english':sum(row['unchanged_from_english'] for row in rows),
            'packet_file':filename,'packet_sha256':hashlib.sha256(body.encode('utf-8')).hexdigest()}
    if source.read_bytes()!=source_bytes or review_context_paths()!=inventory or any(
            not (ROOT/path).is_file() or hashlib.sha256((ROOT/path).read_bytes()).hexdigest()!=digest
            for path,digest in source_hashes.items()):
        raise ValueError('Review source changed during export; retry with stable source.')
    output.mkdir(parents=True,exist_ok=False)
    for filename,body in packets.items():(output/filename).write_text(body,encoding='utf-8')
    (output/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return summary


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check',action='store_true');parser.add_argument('--mark',action='store_true')
    parser.add_argument('--exclude',action='append',default=[])
    parser.add_argument('--review-out',type=Path,
                        help='export source-bound, unreviewed native-language review packets into a new folder')
    args=parser.parse_args();values=catalogs();changed=[]
    for language,messages in values.items():
        path=ROOT/'web/locales'/f'{language}.json'
        body=catalog_body(language,messages)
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
    if args.review_out:
        review_packet(values,args.review_out)
        print('Native-language review packets written; review remains pending: '+str(args.review_out))


if __name__=='__main__':main()
