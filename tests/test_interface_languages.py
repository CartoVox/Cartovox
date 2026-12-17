"""Offline dictionaries, inert messages, fallbacks and source ownership."""
import importlib.util
import csv
import hashlib
import json
import re
from pathlib import Path
import subprocess
import sys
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
    # serialized response exceeds the browser loader's limit (CATALOG_MAX_UNITS).
    row=['Key','Save','Save','Save','Save','🌍'*2000];tool.validate_row(row)
    rows=tool.CATALOG_MAX_UNITS//4000+60
    with source.open('w',encoding='utf-8',newline='') as out:
        writer=csv.writer(out,delimiter='\t');writer.writerow(['English',*tool.LANGUAGES[1:]])
        writer.writerows([[f'Key {index}',*row[1:]] for index in range(rows)])
    web=tmp_path/'web/locales';web.mkdir(parents=True)
    previous=web/'en.json';previous.write_text('existing catalogue')
    monkeypatch.setattr('sys.argv',['update_interface_languages.py'])
    with pytest.raises(ValueError,match='too large: pl'):tool.main()
    assert previous.read_text()=='existing catalogue' and list(web.iterdir())==[previous]
    assert tool.catalog_body('pl',{f'Key {i}':'🌍'*2000 for i in range(tool.CATALOG_MAX_UNITS//4000-100)})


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


def _catalogue_rows():
    # Read as tools/update_interface_languages.py reads it: a quoted cell may
    # hold several lines, and its quotes are the file's, not the message's.
    with open(ROOT/'tools/localisation/messages.tsv',encoding='utf-8',newline='') as handle:
        return list(csv.DictReader(handle,delimiter='\t'))


def _paired(text,opening,closing):
    depth=0
    for mark in text:
        if mark==opening:
            depth+=1
        elif mark==closing:
            if not depth:
                return False
            depth-=1
    return depth==0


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


def test_a_key_with_its_context_reads_as_the_word_alone_in_english():
    # "Plates" (atlas) and "Plates|tectonic" are two messages; English shows
    # "Plates" for both, a '|' inside a sentence is not a context.
    result=node("""
      const ui=require('./web/interface-language.js');
      const de=ui.catalog({locale:'de',messages:{'Plates':'Tafeln','Plates|tectonic':'Platten'}},'de');
      process.stdout.write(JSON.stringify([ui.t('Plates|tectonic'),ui.message(de,'Plates|tectonic'),
        ui.message(de,'Plates'),ui.message({},'Open {name}|atlas',{name:'X'}),
        ui.english('Maps use ![[map.png|Caption]].')]));
    """)
    assert result==['Plates','Platten','Tafeln','Open X','Maps use ![[map.png|Caption]].']
    from world.ui_text import Text, english, say
    assert str(Text('Plates|tectonic'))=='Plates' and english(Text('Plates|tectonic').message())=='Plates'
    assert say(Text('Plates|tectonic'),'de')=='Platten' and say(Text('Plates'),'de')=='Tafeln'
    values=language_tool().catalogs()
    assert values['en']['Plates|tectonic']=='Plates' and values['de']['Plates|tectonic']!=values['de']['Plates']


def test_an_english_plural_message_chooses_its_form_without_a_catalogue():
    # The English interface has no catalogue loaded, so its own plural keys
    # must still choose one/other rather than showing "{count|one:...}".
    result=node("""
      const ui=require('./web/interface-language.js');
      process.stdout.write(JSON.stringify([
        ui.t('{count} {count|one:card|other:cards}',{count:1}),
        ui.t('{count} {count|one:card|other:cards}',{count:4}),
        ui.message({},'{count} {count|one:card|other:cards}',{count:0})]));
    """)
    assert result==['1 card','4 cards','0 cards']


def test_an_attribute_may_name_its_key_with_a_context():
    # data-i18n-title="Plates|tectonic" says the tectonic word in a title;
    # without it the attribute is read from its own words (the atlas word),
    # and words a script wrote since are not replaced by the named key.
    result=node("""
      const ui=require('./web/interface-language.js');
      const element=(attrs)=>({nodeType:1,childNodes:[],attrs,closest:()=>null,
        hasAttribute(name){return name in this.attrs;},getAttribute(name){return name in this.attrs?this.attrs[name]:null;},
        setAttribute(name,value){this.attrs[name]=String(value);},removeAttribute(name){delete this.attrs[name];}});
      const named=element({'data-i18n-attrs':'title','title':'Plates','data-i18n-title':'Plates|tectonic'});
      const plain=element({'data-i18n-attrs':'title aria-label','title':'Seed','aria-label':'Plates','data-i18n-title':'Plates|tectonic'});
      const all=[named,plain],body=element({});body.querySelectorAll=()=>all;
      const doc={documentElement:{},body,getElementById:()=>null,querySelectorAll:()=>all};
      const messages={'Plates':'Tafeln','Plates|tectonic':'Platten','Seed':'Startwert'};
      const win={document:doc,localStorage:{},queueMicrotask,
        AtlasAppSettings:{STORAGE_KEY:'k',read:()=>({appearance:{language:'de'}})},
        fetch:async()=>({ok:true,text:async()=>JSON.stringify({locale:'de',messages})}),
        MutationObserver:class{observe(){}},addEventListener(){},dispatchEvent(){},CustomEvent:class{}};
      ui.install(win);
      setTimeout(()=>process.stdout.write(JSON.stringify([named.attrs.title,plain.attrs.title,plain.attrs['aria-label']])),50);
    """)
    assert result==['Platten','Startwert','Tafeln']
    # An attribute drawn while German showed (a message's Dismiss label)
    # still names its key, so the next language says it too.
    switched=node("""
      const ui=require('./web/interface-language.js');
      const element=(attrs)=>({nodeType:1,childNodes:[],attrs,closest:()=>null,
        hasAttribute(name){return name in this.attrs;},getAttribute(name){return name in this.attrs?this.attrs[name]:null;},
        setAttribute(name,value){this.attrs[name]=String(value);},removeAttribute(name){delete this.attrs[name];}});
      const drawn=element({'data-i18n-attrs':'aria-label','aria-label':'Platten','data-i18n-aria-label':'Plates|tectonic'});
      const all=[drawn],body=element({});body.querySelectorAll=()=>all;
      const doc={documentElement:{},body,getElementById:()=>null,querySelectorAll:()=>all};
      const catalogs={de:{'Plates|tectonic':'Platten'},fr:{'Plates|tectonic':'Plaques'}};
      const win={document:doc,localStorage:{},queueMicrotask,
        AtlasAppSettings:{STORAGE_KEY:'k',read:()=>({appearance:{language:'de'}})},
        fetch:async url=>{const code=url.match(/(\\w+)\\.json/)[1];return {ok:true,text:async()=>JSON.stringify({locale:code,messages:catalogs[code]})};},
        MutationObserver:class{observe(){}},addEventListener(){},dispatchEvent(){},CustomEvent:class{}};
      const api=ui.install(win);
      setTimeout(async()=>{await api.set('fr');process.stdout.write(JSON.stringify(drawn.attrs['aria-label']));},50);
    """)
    assert switched=='Plaques'
    keys=language_tool().marked_keys('<i title="Plates" data-i18n-title="Plates|tectonic" data-i18n-attrs="title"></i>')
    assert keys==[('title','Plates|tectonic')]
    # A script names the key the same way, and the catalogue check reads it.
    keys=language_tool().marked_keys("make('i', {'data-i18n-attrs': 'aria-label', 'data-i18n-aria-label': 'Plates|tectonic'});"
                                     "node.setAttribute('data-i18n-title', 'Seed|world'); node.dataset.i18nAlt = 'Relief';")
    assert keys==[('aria-label','Plates|tectonic'),('title','Seed|world'),('alt','Relief')]


def test_a_label_a_card_was_built_with_follows_a_language_switch():
    # A card says its aria-label, placeholder or tip with t() once, when it
    # is built; a runtime switch says each again in the new language, with
    # its values, and leaves author content and marked attributes alone.
    result=node("""
      const ui=require('./web/interface-language.js');
      const element=(attrs,ignored=false)=>({nodeType:1,childNodes:[],children:[],attrs,closest:()=>ignored?{}:null,
        hasAttribute(name){return name in this.attrs;},getAttribute(name){return name in this.attrs?this.attrs[name]:null;},
        setAttribute(name,value){this.attrs[name]=String(value);},removeAttribute(name){delete this.attrs[name];}});
      const card=element({}),field=element({}),author=element({}),marked=element({'data-i18n-attrs':'title'});
      const status=element({'data-i18n-live':''}),all=[card,field,author,marked],body=element({});
      body.querySelectorAll=()=>all;
      const doc={documentElement:{},body,getElementById:()=>null,
        querySelectorAll:selector=>selector==='[data-i18n-live]'?[status]:all};
      const catalogs={de:{'Minimap':'Minikarte','Show {line}':'{line} zeigen','Seed':'Startwert'},
        fr:{'Minimap':'Mini-carte','Show {line}':'Afficher {line}','Seed':'Graine'}};
      const win={document:doc,localStorage:{},queueMicrotask,
        AtlasAppSettings:{STORAGE_KEY:'k',read:()=>({appearance:{language:'de'}})},
        fetch:async url=>{const locale=url.match(/(\\w+)\\.json$/)[1];return {ok:true,text:async()=>JSON.stringify({locale,messages:catalogs[locale]})};},
        MutationObserver:class{observe(){}},addEventListener(){},dispatchEvent(){},CustomEvent:class{}};
      const api=ui.install(win);
      setTimeout(async()=>{
        card.setAttribute('aria-label',api.t('Minimap'));
        field.setAttribute('data-tip',api.t('Show {line}',{line:'66°'}));
        author.attrs['aria-label']='Minikarte';author.closest=()=>({});
        marked.setAttribute('title',api.t('Seed'));
        status.textContent=api.t('Show {line}',{line:'66°'});
        await api.set('fr');const french=[card.attrs['aria-label'],field.attrs['data-tip'],author.attrs['aria-label'],marked.attrs.title];
        if(status.textContent!=='Afficher 66°')throw Error(status.textContent);
        await api.set('en');
        process.stdout.write(JSON.stringify([french,card.attrs['aria-label'],field.attrs['data-tip']]));
      },50);
    """)
    assert result==[['Mini-carte','Afficher 66°','Minikarte','Startwert'],'Minimap','Show 66°']


def test_a_label_filled_with_another_saying_is_said_whole_after_a_switch():
    # "Hide {panel}" filled with what t('Atlas plates') said before the
    # catalogue loaded read "Ukryj: Atlas plates" once Polish arrived: the
    # value is said again too. A value that was never a saying (an author's
    # name) stays as it is.
    result=node("""
      const ui=require('./web/interface-language.js');
      const element=attrs=>({nodeType:1,childNodes:[],children:[],attrs,closest:()=>null,
        hasAttribute(name){return name in this.attrs;},getAttribute(name){return name in this.attrs?this.attrs[name]:null;},
        setAttribute(name,value){this.attrs[name]=String(value);},removeAttribute(name){delete this.attrs[name];}});
      const toggle=element({}),author=element({}),all=[toggle,author],body=element({});
      body.querySelectorAll=()=>all;
      const doc={documentElement:{},body,getElementById:()=>null,querySelectorAll:selector=>selector==='[data-i18n-live]'?[]:all};
      const catalogs={pl:{'Hide {panel}':'Ukryj: {panel}','Atlas plates':'Plansze atlasu'}};
      const win={document:doc,localStorage:{},queueMicrotask,
        AtlasAppSettings:{STORAGE_KEY:'k',read:()=>({appearance:{language:'en'}})},
        fetch:async url=>{const locale=url.match(/(\\w+)\\.json$/)[1];return {ok:true,text:async()=>JSON.stringify({locale,messages:catalogs[locale]})};},
        MutationObserver:class{observe(){}},addEventListener(){},dispatchEvent(){},CustomEvent:class{}};
      const api=ui.install(win);
      setTimeout(async()=>{
        toggle.setAttribute('aria-label',api.t('Hide {panel}',{panel:api.t('Atlas plates')}));
        // The tooltip layer says the shown words back when its tip opens;
        // that is no message and must not replace the one that made them.
        api.t('Hide Atlas plates');
        author.setAttribute('aria-label',api.t('Hide {panel}',{panel:'Ostmark'}));
        await api.set('pl');
        process.stdout.write(JSON.stringify([toggle.attrs['aria-label'],author.attrs['aria-label']]));
      },50);
    """)
    assert result==['Ukryj: Plansze atlasu','Ukryj: Ostmark']


def test_english_with_a_sign_is_filed_under_its_sign_placeholder():
    # A message holds no markup, so "Very low (<5%)" is the catalogue's
    # "Very low ({lt}5%)": the reader sees the sign, English is unchanged,
    # and a translation still cannot carry a tag.
    result=node("""
      const fs=require('fs'),ui=require('./web/interface-language.js');
      const de=ui.catalog(JSON.parse(fs.readFileSync('./web/locales/de.json','utf8')),'de');
      process.stdout.write(JSON.stringify([ui.message(de,'Very low (<5%)'),ui.message({},'Very low (<5%)'),
        ui.message(de,'Shallow groundwater in desert ground (aridity < 0.5); salinity and drinking-water quality are unknown.')]));
    """)
    assert result[0]=='Sehr niedrig (<5 %)' and result[1]=='Very low (<5%)'
    assert result[2].startswith('Flaches Grundwasser') and '(Trockenheit < 0,5)' in result[2]
    from world.ui_text import Text, say
    assert say(Text('Very low (<5%)'),'de')=='Sehr niedrig (<5 %)' and say(Text('Very low (<5%)'),'en')=='Very low (<5%)'
    tool=language_tool()
    with pytest.raises(ValueError):
        tool.validate_row(['Very low ({lt}5%)','<b>{lt}5','{lt}','{lt}','{lt}','{lt}'])
    assert tool.filed('Very low (<5%)') in tool.catalogs()['de']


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
    subprocess.run([sys.executable,'tools/update_interface_languages.py','--check'],cwd=ROOT,check=True,capture_output=True)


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


# Visible words a reader sees in a panel, and the attributes a screen reader
# speaks, must each name a catalogue message, or they stay English in every
# language. The whole page is not covered yet (several hundred older leaves
# predate the catalogue), so this names the surfaces that were added English
# only and fixed; a panel joins the list once its words are marked.
I18N_SURFACES = {
    # id -> the element itself, or 'parent' for the label around a control.
    'world-collection': 'self', 'collection-card-dialog': 'self',
    'btn-open-collection': 'self', 'collection-discover': 'parent',
    'atlas-generate-subject': 'parent', 'atlas-rectangle-fields': 'self',
    'terrain-foundation-dialog': 'self', 'map-keep-view': 'parent',
    'title-screen': 'self', 'import-psd-modal': 'self',
}
SPOKEN = ('aria-label', 'placeholder', 'title', 'alt')


def _markup_tree(source):
    from html.parser import HTMLParser
    void = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link',
            'meta', 'param', 'source', 'track', 'wbr'}

    class Node:
        def __init__(self, tag, attrs, parent):
            self.tag, self.attrs, self.parent = tag, attrs, parent
            self.children, self.text = [], []

    class Parser(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.root = self.current = Node('#root', {}, None)
            self.ids = {}

        def handle_starttag(self, tag, attrs):
            node = Node(tag, dict(attrs), self.current)
            self.current.children.append(node)
            if node.attrs.get('id'):
                self.ids[node.attrs['id']] = node
            if tag not in void:
                self.current = node

        def handle_endtag(self, tag):
            node = self.current
            while node.parent and node.tag != tag:
                node = node.parent
            if node.parent:
                self.current = node.parent

        def handle_data(self, data):
            self.current.text.append(data)

    parser = Parser()
    parser.feed(source)
    return parser


def _unmarked(node):
    """Leaves under node whose visible or spoken words name no message."""
    found = []

    def walk(item):
        if item.tag in ('script', 'style', 'svg', 'code', 'pre', 'textarea') \
                or 'data-i18n-ignore' in item.attrs:
            return
        words = ' '.join(''.join(item.text).split())
        # data-i18n-html says the whole sentence, its buttons as {c1}, {c2}.
        if re.search('[A-Za-z]{2}', words) and 'data-i18n' not in item.attrs \
                and 'data-i18n-html' not in item.attrs:
            found.append(f'<{item.tag}> {words[:50]}')
        marked = (item.attrs.get('data-i18n-attrs') or '').split()
        for name in SPOKEN:
            value = item.attrs.get(name) or ''
            if re.search('[A-Za-z]{2}', value) and '${' not in value and name not in marked:
                found.append(f'<{item.tag} {name}> {value[:50]}')
        for child in item.children:
            walk(child)
    walk(node)
    return found


def test_the_marking_scan_would_notice_an_english_only_leaf():
    tree = _markup_tree('<div id="x"><label data-i18n="Seed">Seed <input placeholder="Any"></label>'
                        '<p>Plain words</p><button aria-label="Close" data-i18n-attrs="aria-label">×</button>'
                        '<span data-i18n-ignore>Author name</span></div>')
    assert _unmarked(tree.ids['x']) == ['<input placeholder> Any', '<p> Plain words']


def test_added_panels_mark_every_visible_and_spoken_word():
    tree = _markup_tree((ROOT / 'web/index.html').read_text(encoding='utf-8'))
    offenders = []
    for element_id, scope in I18N_SURFACES.items():
        node = tree.ids[element_id]
        offenders += [f'#{element_id}: {row}' for row in _unmarked(node.parent if scope == 'parent' else node)]
    # The import review's preserved-world choice is a script template.
    source = (ROOT / 'web/import-workshop.js').read_text(encoding='utf-8')
    start = source.index('<fieldset class="import-world-extent" data-preserved-world-choice>')
    fieldset = source[start:source.index('</fieldset>', start) + len('</fieldset>')]
    template = _markup_tree(fieldset.replace("${cleanup.preserve_world ? 'checked' : ''}", ''))
    offenders += [f'preserved world: {row}' for row in _unmarked(template.root)]
    assert offenders == [], 'mark these with data-i18n / data-i18n-attrs and add them to messages.tsv'


def test_every_tooltip_written_in_the_page_is_said_in_the_readers_language():
    """A data-tip in index.html is spoken only when data-i18n-attrs names it.

    Sixty-two did not, Export's every format note and Map aids' True size
    among them, so their tooltips stayed English in every language although
    the catalogue held each one.
    """
    import html
    source = (ROOT / 'web/index.html').read_text(encoding='utf-8')
    unmarked = []
    for tag in re.findall(r'<[a-zA-Z][^<>]*\bdata-tip="[^"]*"[^<>]*>', source):
        marked = re.search(r'data-i18n-attrs="([^"]*)"', tag)
        if marked and 'data-tip' in marked.group(1).split():
            continue
        unmarked.append(html.unescape(re.search(r'\bdata-tip="([^"]*)"', tag).group(1))[:60])
    assert unmarked == []
    # ...and the translator speaks a marked data-tip, as it does a title.
    result = node("""
      const ui=require('./web/interface-language.js');
      const element=(attrs)=>({nodeType:1,childNodes:[],attrs,closest:()=>null,
        hasAttribute(name){return name in this.attrs;},getAttribute(name){return name in this.attrs?this.attrs[name]:null;},
        setAttribute(name,value){this.attrs[name]=String(value);},removeAttribute(name){delete this.attrs[name];}});
      const tip=element({'data-i18n-attrs':'data-tip','data-tip':'Named layers'});
      const all=[tip],body=element({});body.querySelectorAll=()=>all;
      const doc={documentElement:{},body,getElementById:()=>null,querySelectorAll:()=>all};
      const win={document:doc,localStorage:{},queueMicrotask,
        AtlasAppSettings:{STORAGE_KEY:'k',read:()=>({appearance:{language:'de'}})},
        fetch:async()=>({ok:true,text:async()=>JSON.stringify({locale:'de',messages:{'Named layers':'Benannte Ebenen'}})}),
        MutationObserver:class{observe(){}},addEventListener(){},dispatchEvent(){},CustomEvent:class{}};
      ui.install(win);
      setTimeout(()=>process.stdout.write(JSON.stringify(tip.attrs['data-tip'])),50);
    """)
    assert result == 'Benannte Ebenen'


def test_a_translation_chooses_its_plural_form_by_the_number():
    # Polish has three forms where English has two ("1 szczyt", "3
    # szczyty", "5 szczytów"): a translation chooses one by the number's
    # CLDR category; a grouped or decimal figure is read as its number.
    result=node("""
      const ui=require('./web/interface-language.js');
      const pl=ui.catalog({locale:'pl',messages:{'{count} peaks':'{count} {count|one:szczyt|few:szczyty|many:szczytów|other:szczytu}'}},'pl');
      process.stdout.write(JSON.stringify([1,3,5,12,22,'1 234','2,5',112].map(count=>ui.message(pl,'{count} peaks',{count}))));
    """)
    assert result==['1 szczyt','3 szczyty','5 szczytów','12 szczytów','22 szczyty',
                    '1 234 szczyty','2,5 szczytu','112 szczytów']
    # A choice must name a value its key has, and only CLDR categories.
    for bad in ['{count} {number|one:a|other:b}','{count} {count|singular:a|other:b}','{count} {count|a|b}']:
        refused=node("""
          const ui=require('./web/interface-language.js');
          try{ui.catalog({locale:'pl',messages:{'{count} peaks':%s}},'pl');process.stdout.write('"kept"');}
          catch(_){process.stdout.write('"refused"');}
        """ % json.dumps(bad))
        assert refused=='refused', bad
        with pytest.raises(ValueError):
            language_tool().validate_row(['{count} peaks','{count} Gipfel','{count} pics','{count} picos','{count} picos',bad])


def test_the_server_chooses_plural_forms_as_the_browser_does():
    import sys
    sys.path.insert(0,str(ROOT))
    from world.ui_text import plural_category
    numbers=[0,1,2,3,4,5,11,12,14,21,22,25,101,102,112,1000000,1.5]
    browser=node("""
      const numbers=%s,out={};
      for(const code of ['en','de','fr','es','pt','pl']) out[code]=numbers.map(n=>new Intl.PluralRules(code).select(n));
      process.stdout.write(JSON.stringify(out));
    """ % json.dumps(numbers))
    for code,categories in browser.items():
        assert [plural_category(n,code) for n in numbers]==categories, code


def test_dates_are_written_in_the_interface_language():
    # A German interface on an English Mac wrote "Nov 27, 2026" wherever a
    # script asked the device for its own locale. Dates go through the
    # interface language's locale (interface-language.js locale(), or
    # web/formatting.js dateLocale in the main window).
    result=node("""
      const ui=require('./web/interface-language.js');
      const said=[];
      for (const [language, device] of [['de','en-GB'],['en','en-GB'],['pl','pl-PL'],['fr','de-DE']]) {
        globalThis.__atlasInterfaceLanguage={language:()=>language};
        Object.defineProperty(globalThis,'navigator',{value:{language:device},configurable:true});
        said.push(ui.locale());
      }
      process.stdout.write(JSON.stringify(said));
    """)
    assert result==['de','en-GB','pl-PL','fr']
    device=re.compile(r"\.toLocale(?:Date|Time)String\((?:undefined)?[,)]"
                      r"|new Date\([^()]*(?:\([^()]*\)[^()]*)*\)\.toLocaleString\((?:undefined)?[,)]"
                      r"|\b(?:when|date|saved|at)\.toLocaleString\((?:undefined)?[,)]")
    offenders=[f"{path.name}:{number}" for path in sorted((ROOT/'web').glob('*.js'))
               if path.name not in {'formatting.js'}
               for number,line in enumerate(path.read_text(encoding='utf-8').splitlines(),1)
               if device.search(line) and '??' not in line]
    assert not offenders, 'Dates written in the device locale: '+', '.join(offenders)


def test_polish_counts_in_the_shipped_catalogue():
    result = node("""
      const ui = require('./web/interface-language.js');
      const pl = ui.catalog(require('./web/locales/pl.json'), 'pl');
      process.stdout.write(JSON.stringify([1, 2, 12, 22, 2.5].map(
        count => ui.message(pl, '{count} cards', {count}))));
    """)
    assert result == ['1 karta', '2 karty', '12 kart', '22 karty', '2.5 karty']


def test_the_map_tile_count_agrees_with_its_number_in_french():
    # "1 tuiles sur 8" under a World map layer while its tiles came in.
    result = node("""
      const ui = require('./web/interface-language.js');
      const fr = ui.catalog(require('./web/locales/fr.json'), 'fr');
      process.stdout.write(JSON.stringify([0, 1, 2].map(
        done => ui.message(fr, '{done} of {total} tiles', {done, total: 8}))));
    """)
    assert result == ['0 tuile sur 8', '1 tuile sur 8', '2 tuiles sur 8']


def test_feature_counts_inflect_independently_in_the_shipped_catalogues():
    result = node("""
      const ui = require('./web/interface-language.js');
      const routes = 'Of {total} recorded {total|one:path|other:paths}, {represented} {represented|one:connects|other:connect} history parcels.';
      const events = '{count} {count|one:event|other:events}';
      const family = '{file}: {people} {people|one:person|other:people} in {families} {families|one:family|other:families}.';
      const messages = locale => ui.catalog(require('./web/locales/' + locale + '.json'), locale);
      process.stdout.write(JSON.stringify([
        ui.t(routes, {total:1, represented:1}),
        ui.t(routes, {total:2, represented:0}),
        ui.t(family, {file:'Alba.ged', people:1, families:0}),
        ui.t(family, {file:'Family.ged', people:2, families:1}),
        ...['en', 'de', 'fr', 'es', 'pt', 'pl'].map(locale =>
          [1,2,5].map(count => ui.message(messages(locale), events, {count})))
      ]));
    """)
    assert result == [
        'Of 1 recorded path, 1 connects history parcels.',
        'Of 2 recorded paths, 0 connect history parcels.',
        'Alba.ged: 1 person in 0 families.', 'Family.ged: 2 people in 1 family.',
        ['1 event', '2 events', '5 events'], ['1 Ereignis', '2 Ereignisse', '5 Ereignisse'],
        ['1 événement', '2 événements', '5 événements'], ['1 suceso', '2 sucesos', '5 sucesos'],
        ['1 acontecimento', '2 acontecimentos', '5 acontecimentos'],
        ['1 wydarzenie', '2 wydarzenia', '5 wydarzeń'],
    ]
