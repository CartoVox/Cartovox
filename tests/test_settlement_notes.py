"""The planners' notes (Delta V16, web/cartovox-settlement-notes.js): saved with a plan in
English, said in the reader's language where the city builder shows them."""
import csv
from pathlib import Path
import re

from city_node import run

ROOT = Path(__file__).resolve().parents[1]
CALL = re.compile(r"\bnote\('((?:[^'\\]|\\.)*)'")


def notes():
    return run("const m=await import('./web/cartovox-settlement-notes.js');out(m.NOTES);")


def test_every_note_a_planner_makes_is_a_template_with_its_translations():
    templates = set(notes())
    made = set()
    for path in (ROOT / 'web').glob('cartovox-*.js'):
        made.update(CALL.findall(path.read_text(encoding='utf-8')))
    assert made and made <= templates, sorted(made - templates)
    with open(ROOT / 'tools/localisation/messages.tsv', encoding='utf-8', newline='') as handle:
        rows = {row['English']: row for row in csv.DictReader(handle, delimiter='\t', quoting=csv.QUOTE_NONE)}
    for template in templates:
        row = rows.get(template)
        assert row, template
        for language in ('de', 'fr', 'es', 'pt', 'pl'):
            assert row[language] and row[language] != template, (language, template)


def test_a_saved_note_is_said_from_its_template_with_its_values():
    result = run("""
const m=await import('./web/cartovox-settlement-notes.js');
const say=(key,values)=>values?`[${key}]`+JSON.stringify(values):key==='market'?'Markt':key;
const saved=m.note('Granaries: {sited} of {wanted} could be sited beside the main roads.',{sited:2,wanted:4});
const kind=m.note('No dry site could fit the requested {kind}.',{kind:'market'});
const every=m.NOTES.every(template=>{
 const values={};for(const [,name] of template.matchAll(/\\{(\\w+)\\}/g))values[name]='v'+name;
 return m.sayNote(m.note(template,values),say).startsWith(`[${template}]`);
});
out({saved,said:m.sayNote(saved,say),kind:m.sayNote(kind,say),other:m.sayNote('Something else.',say),every});
""")
    assert result['saved'] == 'Granaries: 2 of 4 could be sited beside the main roads.'
    assert result['said'] == '[Granaries: {sited} of {wanted} could be sited beside the main roads.]{"sited":"2","wanted":"4"}'
    assert result['kind'].endswith('{"kind":"Markt"}'), result
    assert result['other'] == 'Something else.' and result['every'], result
