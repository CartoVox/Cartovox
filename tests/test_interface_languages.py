"""Offline dictionaries, inert messages, fallbacks and source ownership."""
import importlib.util
import csv
import hashlib
import json
from pathlib import Path
import subprocess
import pytest

ROOT=Path(__file__).resolve().parents[1]


def language_tool():
    spec=importlib.util.spec_from_file_location('language_review',ROOT/'tools/update_interface_languages.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize('bad',[
    ['Open {name}', 'Öffnen', 'Ouvrir {name}', 'Abrir {name}', 'Abrir {name}', 'Otwórz {name}'],
    ['Open {name}', '{name} {name}', '{name}', '{name}', '{name}', '{name}'],
    ['Save', '<b>Save</b>', 'Save', 'Save', 'Save', 'Save'],
    ['Save', 'x\x01', 'Save', 'Save', 'Save', 'Save'],
    ['Save', 'x'*4001, 'Save', 'Save', 'Save', 'Save'],
])
def test_locale_source_rejects_messages_the_runtime_cannot_load(bad):
    with pytest.raises(ValueError):language_tool().validate_row(bad)


@pytest.mark.parametrize('key_limit',[True,False])
def test_locale_source_matches_javascript_utf16_length_boundaries(key_limit):
    tool=language_tool()
    row=['🌍'*1000]*6 if key_limit else ['World', '🌍'*2000, 'World', 'World', 'World', 'World']
    tool.validate_row(row)
    row[0 if key_limit else 1]+='🌍'
    with pytest.raises(ValueError,match='bounded inert text'):tool.validate_row(row)


def test_native_review_export_binds_exact_entries_and_does_not_claim_review(tmp_path,monkeypatch):
    tool=language_tool()
    monkeypatch.setattr(tool,'ROOT',tmp_path)
    source=tmp_path/'tools/localisation/messages.tsv';source.parent.mkdir(parents=True)
    web=tmp_path/'web';web.mkdir()
    (web/'sample.js').write_text("t('Open {name}')",encoding='utf-8')
    monkeypatch.setattr(tool,'server_keys',lambda *args:[])
    with source.open('w',encoding='utf-8',newline='') as out:
        csv.writer(out,delimiter='\t').writerows([
            ['English',*tool.LANGUAGES[1:]],['Atlas']*6,
            ['Open {name}',*[f'{lang} {{name}}' for lang in tool.LANGUAGES[1:]]]])
    values=tool.catalogs()
    before=json.dumps(values)
    report=tool.review_packet(values,tmp_path/'review')
    assert report['native_review']=='pending' and json.dumps(values)==before
    assert all(row['entries']==2 and row['unchanged_from_english']==1 for row in report['locales'].values())
    packet=json.loads((tmp_path/'review/de.json').read_text())
    entry=next(row for row in packet['entries'] if row['key']=='Open {name}')
    assert entry['source_references']==['web/sample.js (t())']
    assert entry['review_status']=='unreviewed' and entry['translation']=='de {name}'
    assert report['context_source_sha256']['web/sample.js']==hashlib.sha256((web/'sample.js').read_bytes()).hexdigest()
    with pytest.raises(FileExistsError):tool.review_packet(values,tmp_path/'review')


def test_review_export_rejects_stale_translations_before_creating_output(tmp_path,monkeypatch):
    tool=language_tool();monkeypatch.setattr(tool,'ROOT',tmp_path)
    source=tmp_path/'tools/localisation/messages.tsv';source.parent.mkdir(parents=True)
    source.write_text('English\tde\tfr\tes\tpt\tpl\nSave\tSpeichern\tEnregistrer\tGuardar\tGuardar\tZapisz\n')
    values=tool.catalogs()
    source.write_text(source.read_text().replace('Speichern','Sichern'))
    with pytest.raises(ValueError,match='Translations changed'):tool.review_packet(values,tmp_path/'review')
    assert not (tmp_path/'review').exists()


def test_review_export_rejects_changed_context_before_creating_output(tmp_path,monkeypatch):
    tool=language_tool();monkeypatch.setattr(tool,'ROOT',tmp_path)
    source=tmp_path/'tools/localisation/messages.tsv';source.parent.mkdir(parents=True)
    source.write_text('English\tde\tfr\tes\tpt\tpl\nSave\tSpeichern\tEnregistrer\tGuardar\tGuardar\tZapisz\n')
    web=tmp_path/'web';web.mkdir();context=web/'sample.js';context.write_text("t('Save')")
    marked=tool.marked_keys
    def changed(body):
        context.write_text("t('Save'); // changed while preparing review")
        return marked(body)
    monkeypatch.setattr(tool,'marked_keys',changed)
    with pytest.raises(ValueError,match='source changed'):tool.review_packet(tool.catalogs(),tmp_path/'review')
    assert not (tmp_path/'review').exists()


@pytest.mark.parametrize('change',['new_web_file','new_server_message'])
def test_review_export_rejects_new_context_and_previously_unmarked_server_changes(tmp_path,monkeypatch,change):
    tool=language_tool();monkeypatch.setattr(tool,'ROOT',tmp_path)
    source=tmp_path/'tools/localisation/messages.tsv';source.parent.mkdir(parents=True)
    source.write_text('English\tde\tfr\tes\tpt\tpl\nSave\tSpeichern\tEnregistrer\tGuardar\tGuardar\tZapisz\n')
    web=tmp_path/'web';web.mkdir();(web/'sample.js').write_text("t('Save')")
    world=tmp_path/'world';world.mkdir();server=world/'sample.py';server.write_text('value=1\n')
    scan=tool.server_keys
    def changed(hashes):
        result=scan(hashes)
        if change=='new_web_file':(web/'new.js').write_text("t('Save')")
        else:server.write_text("from .ui_text import Text\nvalue=Text('Save')\n")
        return result
    monkeypatch.setattr(tool,'server_keys',changed)
    with pytest.raises(ValueError,match='source changed'):tool.review_packet(tool.catalogs(),tmp_path/'review')
    assert not (tmp_path/'review').exists()


def test_catalogue_build_rejects_aggregate_utf16_limit_before_writing_any_locale(tmp_path,monkeypatch):
    tool=language_tool();monkeypatch.setattr(tool,'ROOT',tmp_path)
    source=tmp_path/'tools/localisation/messages.tsv';source.parent.mkdir(parents=True)
    # Each final-locale entry passes the 4000-unit limit, yet its complete
    # serialized response exceeds the browser loader's 2Mi-unit limit.
    row=['Key','Save','Save','Save','Save','🌍'*2000];tool.validate_row(row)
    with source.open('w',encoding='utf-8',newline='') as out:
        writer=csv.writer(out,delimiter='\t');writer.writerow(['English',*tool.LANGUAGES[1:]])
        writer.writerows([[f'Key {index}',*row[1:]] for index in range(530)])
    web=tmp_path/'web/locales';web.mkdir(parents=True)
    previous=web/'en.json';previous.write_text('existing catalogue')
    monkeypatch.setattr('sys.argv',['update_interface_languages.py'])
    with pytest.raises(ValueError,match='too large: pl'):tool.main()
    assert previous.read_text()=='existing catalogue' and list(web.iterdir())==[previous]
    assert tool.catalog_body('pl',{f'Key {i}':'🌍'*2000 for i in range(500)})


def test_new_v11_tool_messages_and_parser_examples_are_present_in_every_locale():
    values=language_tool().catalogs()
    keys={'Recipe sharing code','Continue history (+100 Myr)','Find matching era',
          'Terrain kit','Try Earth elevations','Tune coasts','Tune erosion',
          'The rebuild was cancelled.','Public HTTPS origin'}
    explanation=next(key for key in values['en'] if key.startswith('{shape}, centred at {lat}')
                     and 'amethyst deposit' in key)
    for language in ('de','fr','es','pt','pl'):
        assert all(values[language][key]!=key for key in keys)
        # The region parser reads English cue phrases, regardless of UI locale.
        for command in ('amethyst deposit','metal-rich mountains','do not change this','a deep lake'):
            assert command in values[language][explanation]


def node(source):
    result=subprocess.run(['node','-e',source],capture_output=True,text=True,check=True)
    return json.loads(result.stdout)


def test_each_requested_locale_has_the_same_complete_inert_message_set():
    result=node("""
      const fs=require('fs'),ui=require('./web/interface-language.js');
      const out=ui.LANGUAGES.map(language=>{
        const source=JSON.parse(fs.readFileSync('./web/locales/'+language+'.json','utf8'));
        const values=ui.catalog(source,language);return [language,Object.keys(values),values.Save,values.Library];
      });process.stdout.write(JSON.stringify(out));
    """)
    assert [row[0] for row in result]==['en','de','fr','es','pt','pl']
    assert {'Interface language','Save','Library','Manuscript','Create'}<=set(result[0][1])
    assert all(row[1]==result[0][1] for row in result)
    assert [row[2] for row in result]==['Save','Speichern','Enregistrer','Guardar','Guardar','Zapisz']
    assert all('<' not in value and '>' not in value for row in result for value in row[2:])


def test_missing_messages_and_invalid_choices_fall_back_without_mutating_names():
    result=node("""
      const ui=require('./web/interface-language.js');
      const messages=ui.catalog({locale:'de',messages:{'Open {name}':'{name} öffnen'}},'de');
      let rejected=false;try{ui.catalog({locale:'pl',messages:{'Open {name}':'Otwórz'}},'pl');}catch(_){rejected=true;}
      process.stdout.write(JSON.stringify({fallback:ui.message(messages,'Specialist explanation'),
        formatted:ui.message(messages,'Open {name}',{name:'World <script>'}),
        normalized:['fr','pt-BR','../../x',null].map(ui.normalize),rejected}));
    """)
    assert result==dict(fallback='Specialist explanation',formatted='World <script> öffnen',
                       normalized=['fr','en','en','en'],rejected=True)


def test_catalog_build_is_reproducible_and_marker_keeps_interpolated_author_data():
    spec=importlib.util.spec_from_file_location('languages',ROOT/'tools/update_interface_languages.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    values=module.catalogs()
    marked=module.mark('<button id="save">Save</button><h2>${escape(world.name)}</h2><input value="Save"><textarea>Save</textarea>',values['en'])
    assert 'data-i18n="Save"' in marked
    assert '<h2>${escape(world.name)}</h2>' in marked and '<input value="Save">' in marked and '<textarea>Save</textarea>' in marked
    assert module.mark(marked,values['en'])==marked
    both=module.mark('<button aria-label="Save" data-i18n-attrs="aria-label">Save</button>',values['en'])
    assert 'data-i18n="Save"' in both and module.mark(both,values['en'])==both
    subprocess.run(['python3','tools/update_interface_languages.py','--check'],cwd=ROOT,check=True,capture_output=True)


def test_scripted_messages_are_checked_and_follow_the_active_catalog():
    # The tool's check names a literal t('…') key or marker that no catalog has.
    spec=importlib.util.spec_from_file_location('languages',ROOT/'tools/update_interface_languages.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    found=module.marked_keys('''t('Saved.'); x.t?.("Open {name}",{name}); t(`Done`); t(`A ${b}`); t(key);
      el.dataset.i18n = 'Lane'; <b data-i18n="Card">Card</b><i title="Seed" aria-label="${x}" data-i18n-attrs="title aria-label">''')
    assert found==[('t()','Saved.'),('t()','Open {name}'),('t()','Done'),('data-i18n','Lane'),('data-i18n','Card'),('title','Seed')]
    assert module.missing_keys(module.catalogs()['en'])==[]
    # Scripts read the installed catalog, fill values, and fall back to
    # English (with values) before a page installs one.
    result=node("""
      const ui=require('./web/interface-language.js');
      const before=ui.t('Day {day}',{day:3});
      globalThis.__atlasInterfaceLanguage={t:(key,values)=>ui.message({'Day {day}':'Tag {day}'},key,values)};
      process.stdout.write(JSON.stringify([before,ui.t('Day {day}',{day:3}),ui.t('Unknown {x}',{x:1})]));
    """)
    assert result==['Day 3','Tag 3','Unknown 1']
    # Labels the campaign board and battle simulator translate from their
    # tables (t(label)) are catalog messages too.
    tables=node("""
      const board=require('./web/campaign-board.js'),battle=require('./web/campaign-battle.js');
      process.stdout.write(JSON.stringify([...board.CARD_KINDS,...board.LINK_KINDS,...battle.ARMY,...battle.FLEET,...battle.QUALITY].map(row=>row[1])));
    """)
    messages=json.loads((ROOT/'web/locales/de.json').read_text())['messages']
    assert set(tables)|{'Attacks','Defends','foot','siege crews','marines'}<=messages.keys()


def test_sealed_installer_assets_include_offline_language_catalogs(tmp_path):
    from desktop.build.web_pack import build_pack
    from world.web_assets import WebAssets
    output=tmp_path/'web.pack';build_pack(ROOT/'web',output)
    assets=WebAssets(web_dir=tmp_path/'empty',pack_path=output)
    for language in ('en','de','fr','es','pt','pl'):
        source=assets.read('locales/'+language+'.json')
        assert source and json.loads(source[0])['locale']==language
    assert assets.read('interface-language.js')


def test_preferences_keep_language_local_and_reset_it_with_appearance():
    result=node("""
      const ui=require('./web/app-settings.js');
      process.stdout.write(JSON.stringify({normalized:ui.normalize({appearance:{language:'es',theme:'system'},author:{name:'World'}}),
        defaultLanguage:ui.defaults().appearance.language,
        bad:ui.normalize({appearance:{language:'xx'}}).appearance.language}));
    """)
    assert result['normalized']['appearance']['language']=='es'
    assert result['normalized']['author']=={'name':'World'}
    assert result['defaultLanguage']==result['bad']=='en'
