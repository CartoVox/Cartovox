"""Offline dictionaries, inert messages, fallbacks and source ownership."""
import importlib.util
import json
from pathlib import Path
import subprocess
import pytest

ROOT=Path(__file__).resolve().parents[1]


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
