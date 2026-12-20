"""The City builder's Showcase and "About this city" (City catch-up batch 3).

The shipped cities are standalone cities the server takes as a Discover share's
(world/city_document.py portable_save), each with its About text, its picture
and facts read from the city itself (tools/build_city_showcase.py). A city's
description is kept in its author settings, checked by both readers, carried by
an edit's undo and by its exports, and a city saved before there was one opens
with none.
"""
import csv
import json
from pathlib import Path

import pytest

from city_node import run
from world import city_document

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / 'web' / 'assets' / 'city-showcase'
CATALOGUE = json.loads((FOLDER / 'catalogue.json').read_text(encoding='utf-8'))
CITIES = CATALOGUE['cities']


def _english_keys():
    with open(ROOT / 'tools' / 'localisation' / 'messages.tsv', encoding='utf-8', newline='') as handle:
        return {row[0]: row for row in csv.reader(handle, delimiter='\t', quoting=csv.QUOTE_NONE)}


def test_the_catalogue_ships_three_or_four_named_cities_with_their_files():
    from tools.build_city_showcase import KIND, MAX_SHOWCASE_BYTES, SCHEMA_VERSION
    assert CATALOGUE['kind'] == KIND and CATALOGUE['schema_version'] == SCHEMA_VERSION
    assert 3 <= len(CITIES) <= 4
    assert len({row['id'] for row in CITIES}) == len(CITIES)
    for row in CITIES:
        assert row['city'] == f"assets/city-showcase/{row['id']}/city.json"
        assert row['picture'] == f"assets/city-showcase/{row['id']}/picture.webp"
        assert (ROOT / 'web' / row['city']).is_file() and (ROOT / 'web' / row['picture']).is_file()
        assert 40 <= len(row['about']) <= city_document.MAX_ABOUT
    size = sum(path.stat().st_size for path in FOLDER.rglob('*') if path.is_file())
    assert size <= MAX_SHOWCASE_BYTES, size


def test_every_shipped_city_is_a_standalone_city_the_server_accepts(tmp_path, monkeypatch):
    monkeypatch.setenv('CARTOVOX_DATA_DIR', str(tmp_path))
    for row in CITIES:
        body = json.loads((ROOT / 'web' / row['city']).read_text(encoding='utf-8'))
        # Already in the portable form a Discover share carries: nothing of a world in it.
        assert city_document.portable_save(body) == body
        header = body['document']
        assert header['name'] == row['name'] and header['frame']['site'] is None
        assert header['author']['about'] == row['about']
        # "Open a copy" saves it as a new standalone city of the reader's.
        saved = city_document.create(body)
        assert saved['id'].startswith('city_') and saved['author']['about'] == row['about']


def test_the_facts_are_read_from_the_city_they_describe():
    for row in CITIES:
        header = json.loads((ROOT / 'web' / row['city']).read_text(encoding='utf-8'))['document']
        facts = row['facts']
        assert facts['people'] == header['population']['placed']
        assert facts['buildings'] == header['stats']['buildings']
        assert facts['grid'] == {key: header['terrain'][key] for key in ('cols', 'rows', 'cell_m')}
        assert (facts['width_m'], facts['height_m']) == tuple(round(v) for v in header['frame']['extent'][2:])
        assert sum(d['count'] for d in facts['districts']) == sum(
            d['type'] != 'network' for d in header['plan']['districts'])
        assert 0 <= facts['water_share'] <= 1 and facts['streets_m'] > 0
        assert facts['places']['count'] >= len(facts['places']['names'])


def test_the_pictures_are_small_webp():
    from PIL import Image
    from tools.build_city_showcase import PICTURE_PX
    for row in CITIES:
        path = ROOT / 'web' / row['picture']
        assert path.stat().st_size <= 120_000, (row['id'], path.stat().st_size)
        with Image.open(path) as image:
            assert image.format == 'WEBP' and image.width == PICTURE_PX


def test_shipped_words_are_said_in_all_six_languages():
    messages = _english_keys()
    words = [row['about'] for row in CITIES]
    words += [label for row in CITIES for label in (row['facts']['look'], row['facts']['plan_style'], row['facts']['culture']) if label]
    words += [d['label'] for row in CITIES for d in row['facts']['districts']]
    for english in words:
        assert english in messages, english
        assert len(messages[english]) == 6 and all(messages[english]), english


def test_the_server_keeps_a_description_and_bounds_it():
    body = json.loads((ROOT / 'web' / CITIES[0]['city']).read_text(encoding='utf-8'))
    header = dict(body['document'])
    city_document.validate_header(header)
    older = {key: value for key, value in header.items() if key != 'author'}
    city_document.validate_header(older)
    with pytest.raises(ValueError, match='description'):
        city_document.validate_header({**header, 'author': {'about': 'x' * (city_document.MAX_ABOUT + 1)}})
    with pytest.raises(ValueError, match='description'):
        city_document.validate_header({**header, 'author': {'about': 7}})


def test_about_is_an_undoable_edit_kept_by_the_document_and_its_exports():
    result = run("""
const editor=await import('./web/city-editor.js');
const {cityAbout,ABOUT_MAX}=await import('./web/city-about.js');
const {gazetteerMarkdown}=await import('./web/city-gazetteer.js');
const {opsToSvg}=await import('./web/cartovox-city-art-svg.js');
const generated=await city.generateCity(inputFor(800));
const start={...generated,names:editor.namesTable(null)};
const older=cityAbout(start.header);
const done=await editor.applyCommand(start,{type:'city.set',changes:{about:'  A quiet town.\\r\\nIts mill turns.  '}});
const about=done.doc.header.author?.about;
doc.validateHeader(done.doc.header);
const back=await editor.applyCommand(done.doc,done.inverse);
let long=null;
try{doc.validateHeader({...done.doc.header,author:{about:'x'.repeat(ABOUT_MAX+1)}});}catch(error){long=error.message;}
const md=gazetteerMarkdown({entries:[],addresses:0,grid:{cell:100}},'Testford',(k,v={})=>k.replace(/\\{(\\w+)\\}/g,(m,n)=>v[n]??m),String,about);
const svg=await opsToSvg([],{box:[0,0,10,10],width:10,height:10,title:'Testford',description:about});
out({older,about,unchanged:done.patch.districts.length,back:back.doc.header.author??null,long,md,svg:svg.includes('<desc>A quiet town.\\nIts mill turns.</desc>')});
""")
    assert result['older'] == ''
    assert result['about'] == 'A quiet town.\nIts mill turns.'
    assert result['unchanged'] == 0
    assert result['back'] is None
    assert 'description' in result['long']
    assert '> A quiet town.\n> Its mill turns.' in result['md']
    assert result['svg']


def test_the_showcase_facts_are_said_in_the_readers_units():
    result = run("""
const {createRequire}=await import('node:module');
createRequire(import.meta.url)('./web/units.js');
const {showcaseFacts}=await import('./web/city-showcase.js');
const facts={width_m:1200,height_m:800,area_km2:0.96,grid:{cols:600,rows:400,cell_m:2},water_share:0.25,rivers:1,
 plan_style:'Star fort',culture:null,look:'Slate',people:4000,buildings:470,streets_m:10400,bridges:2,fields:90,
 places:{count:6,names:['Market place','Castle','North Gate','Old Church','Mill']},districts:[{label:'Old town',count:3},{label:'Slums',count:1}]};
const t=(k,v={})=>k.replace(/\\{(\\w+)\\}/g,(m,n)=>v[n]??m);
const number=n=>Number(n).toLocaleString('en');
const metric=showcaseFacts(facts,t,number);
globalThis.document={documentElement:{getAttribute:()=> 'imperial',lang:'en'}};
const imperial=showcaseFacts(facts,t,number);
out({metric:Object.fromEntries([...metric.map,...metric.town]),imperial:Object.fromEntries(imperial.map)});
""")
    metric, imperial = result['metric'], result['imperial']
    assert metric['Size'] == '1.2 km × 800 m'
    assert metric['Area'] == '0.96 km²'
    assert metric['Terrain grid'] == '600 × 400 squares, 2 m each'
    assert metric['Land and water'] == '75% land, 25% water'
    assert metric['Style'] == 'Star fort · Slate'
    assert metric['Streets and roads'] == '10.4 km'
    assert metric['Places'] == 'Market place, Castle, North Gate, Old Church and 2 more'
    assert metric['Districts'] == '3 × Old town, Slums'
    assert imperial['Size'] == '3,937 ft × 2,625 ft'
    assert imperial['Area'] == '0.37 mi²'
    assert imperial['Terrain grid'] == '600 × 400 squares, 7 ft each'
