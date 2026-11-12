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


def test_a_notes_figures_are_shown_in_the_readers_decimal_mark_and_saved_in_english():
    result = run("""
const {createRequire}=await import('node:module');
createRequire(import.meta.url)('./web/formatting.js');
const m=await import('./web/cartovox-settlement-notes.js');
const conduits=await import('./web/cartovox-settlement-conduits.js');
const say=(key,values)=>values?Object.values(values).join('|'):key;
const saved=m.note('The ground ran out: the land within reach holds about {placed} of {people} people.',{placed:(12345).toLocaleString('en'),people:(20000).toLocaleString('en')});
const shown={};
for(const lang of ['en','de','fr']){
 globalThis.__atlasInterfaceLanguage={language:()=>lang};
 shown[lang]=[m.sayNote(saved,say),conduits.waterNetworkSummary({outlets_needed:3,fountains:2,square_wells:0,conduits:2,pipe_m:1200,aqueduct_m:0,demand_m3_day:212.5,lifts:0})];
}
out({saved,shown});
""")
    # The plan saves its notes in English; a German or French reader read "12,345" (a
    # comma for a thousands mark) among translated words.
    assert result['saved'] == 'The ground ran out: the land within reach holds about 12,345 of 20,000 people.'
    assert result['shown']['en'][0] == '12,345|20,000'
    assert result['shown']['de'][0] == '12\u00a0345|20\u00a0000' and result['shown']['fr'][0] == result['shown']['de'][0], result
    assert '1,200 m' in result['shown']['en'][1] and '212.5 m³' in result['shown']['en'][1], result
    assert '1\u00a0200 m' in result['shown']['de'][1] and '212,5 m³' in result['shown']['de'][1], result
