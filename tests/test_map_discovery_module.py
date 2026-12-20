"""Discovery narrows choices without changing the map and isolates saved worlds."""
import json
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def run(script):
    prelude = """
      const events = {}, nodes = {};
      function node(id) {
        return nodes[id] ||= {id,value:'',dataset:{},attrs:{},
          addEventListener(name,fn){this[name]=fn;},removeEventListener(){},
          setAttribute(name,value){this.attrs[name]=value;},focus(){},
          querySelector(){return null;}};
      }
      const document = {getElementById:node};
      const window = {addEventListener(name,fn){events[name]=fn;},removeEventListener(){}};
      const saved = new Map();
      const storage = {getItem:key=>saved.get(key),setItem:(key,value)=>saved.set(key,value)};
      const state = {activeWorldId:'a',activeLayer:'relief',mapEvidenceFilter:'all',
        mapCatalogGroups:[{id:'terrain',title:'Terrain'},{id:'climate',title:'Climate & seasons'}],
        mapCatalog:[{id:'relief',title:'Physical relief',group:'terrain',available:true},
          {id:'snow',title:'Winter snow',description:'Alpine snow cover',group:'climate',available:true},
          {id:'atlas',title:'Étoile atlas',group:'terrain',available:false}]};
      const context = {state,storage,document,window};
      const app = discovery.create(context); app.init(); app.syncWorld();
      // Favourites are a category tab now (map-catalog.js favouritesTab).
      function list(value){app.showList(value);}
      function search(value){node('map-layer-search').input({target:{value}});}
    """
    result = subprocess.run(['node', '-e',
        f"const discovery=require({json.dumps(str(ROOT / 'web/map-discovery.js'))});\n" + prelude + script],
        text=True, capture_output=True, check=True)
    return json.loads(result.stdout)


def test_search_spans_names_descriptions_and_categories_without_selecting():
    result = run("""
      const matches=[];
      for(const query of ['alpine','climate','Climate & seasons','etoile','nothing matches']) {
        search(query); matches.push(app.filter(state.mapCatalog).map(row=>row.id));
      }
      process.stdout.write(JSON.stringify({matches,active:state.activeLayer,catalog:state.mapCatalog.length}));
    """)
    assert result == {'matches': [['snow'], ['snow'], ['snow'], ['atlas'], []], 'active': 'relief', 'catalog': 3}


def test_favourites_survive_recreation_and_are_world_specific():
    result = run("""
      app.toggleFavourite(); list('favourites');
      const first=app.filter(state.mapCatalog).map(row=>row.id);
      app.dispose(); const restored=discovery.create(context); restored.init(); restored.syncWorld();
      restored.showList('favourites'); const after=restored.filter(state.mapCatalog).map(row=>row.id);
      state.activeWorldId='b'; restored.syncWorld(); restored.showList('favourites');
      const other=restored.filter(state.mapCatalog).length;
      state.activeWorldId='a'; restored.syncWorld(); restored.toggleFavourite(); restored.showList('favourites');
      process.stdout.write(JSON.stringify({first,after,other,removed:restored.filter(state.mapCatalog).length}));
    """)
    assert result == {'first': ['relief'], 'after': ['relief'], 'other': 0, 'removed': 0}


def test_recent_order_is_bounded_deduplicated_and_does_not_mutate_catalogue():
    result = run("""
      for(let index=0;index<15;index++) app.record({id:'v'+index,available:true});
      app.record(state.mapCatalog[0]); app.record(state.mapCatalog[1]); app.record(state.mapCatalog[0]);
      // Opened lately is listed under Help me choose (map-tasks.js), newest first.
      const ordered=app.recent().filter(id=>state.mapCatalog.some(view=>view.id===id));
      const record=JSON.parse(saved.get('cartovox.mapDiscovery.v1')).a;
      process.stdout.write(JSON.stringify({ordered,recent:record.recent.length,catalog:state.mapCatalog.map(row=>row.id)}));
    """)
    assert result == {'ordered': ['relief', 'snow'], 'recent': 12, 'catalog': ['relief', 'snow', 'atlas']}


def test_preference_reset_and_storage_failure_have_honest_results():
    result = run("""
      app.toggleFavourite(); saved.clear(); events['atlas:preferences-changed']();
      app.render(3); const reset=node('btn-favourite-map').attrs['aria-pressed'];
      storage.setItem=()=>{throw new Error('denied');}; app.toggleFavourite(); list('favourites'); app.render(1);
      events['atlas:preferences-changed'](); app.render(1);
      const local=app.filter(state.mapCatalog).map(row=>row.id), note=node('map-discovery-status').textContent;
      events['atlas:preferences-changed']({detail:{resetAll:true}}); app.render(0);
      process.stdout.write(JSON.stringify({reset,local,note,cleared:app.filter(state.mapCatalog).length}));
    """)
    assert result['reset'] == 'false'
    assert result['local'] == ['relief']
    assert 'this session only' in result['note']
    assert result['cleared'] == 0


def test_resetting_filters_keeps_favourites_and_current_view():
    result = run("""
      app.toggleFavourite(); list('favourites'); search('no match'); state.mapEvidenceFilter='interpreted';
      node('map-discovery-reset').click();
      // Reset clears the words and the method filter; the Favourites tab stays chosen.
      const clean=[app.querying(),state.mapEvidenceFilter,state.activeLayer];
      process.stdout.write(JSON.stringify({clean,kept:app.filter(state.mapCatalog).map(row=>row.id)}));
    """)
    assert result == {'clean': [False, 'all', 'relief'], 'kept': ['relief']}


def test_search_reads_keywords_and_synonyms_from_the_start_of_words():
    result = run("""
      state.mapCatalog.push(
        {id:'rain',title:'Annual rainfall',description:'Wet zones',group:'climate',available:true,
         search_terms:'rain precipitation'},
        {id:'vents',title:'Volcanoes',group:'terrain',available:true,keywords:'geyser caldera'});
      const matches=[];
      for(const query of ['rain','precip','geyser','vol','terrain']) {
        search(query); matches.push(app.filter(state.mapCatalog).map(row=>row.id));
      }
      process.stdout.write(JSON.stringify(matches));
    """)
    # "rain" finds the rainfall map, not every view whose group says Terrain.
    assert result == [['rain'], ['rain'], ['vents'], ['vents'], ['relief', 'atlas', 'vents']]


def test_search_button_opens_the_field_and_escape_folds_it_back():
    result = run("""
      state.mapCatalog.length && app.render(3);
      node('map-discovery').hidden=true;
      node('btn-map-search').click();
      const opened=[node('map-discovery').hidden, node('btn-map-search').attrs['aria-expanded']];
      search('snow');
      const esc=key=>node('map-discovery').keydown({key, target:node('map-layer-search'),
        preventDefault(){}, stopPropagation(){}});
      esc('Escape'); const emptied=[app.querying(), node('map-discovery').hidden];
      esc('Escape'); const folded=[node('map-discovery').hidden, node('btn-map-search').attrs['aria-expanded']];
      let prevented=false;
      node('generated-map-library').keydown({key:'f', ctrlKey:true, target:{closest:()=>null},
        preventDefault(){prevented=true;}, stopPropagation(){}});
      process.stdout.write(JSON.stringify({opened,emptied,folded,reopened:[node('map-discovery').hidden, prevented]}));
    """)
    assert result == {'opened': [False, 'true'], 'emptied': [False, False],
                      'folded': [True, 'false'], 'reopened': [False, True]}


def test_a_search_lists_the_maps_its_words_name_before_description_matches():
    # "snow" names Winter snow; Physical relief only mentions snow in its
    # description and sits in an earlier category, so Enter must not open it.
    result = run("""
      state.mapCatalog[0].description='Peaks under snow and ice';
      search('snow'); const selected=app.filter(state.mapCatalog);
      const ordered=app.orderEntries(selected.map(view=>({views:[view]}))).map(entry=>entry.views[0].id);
      search(''); const all=app.orderEntries(state.mapCatalog.map(view=>({views:[view]}))).map(entry=>entry.views[0].id);
      process.stdout.write(JSON.stringify({ordered,all}));
    """)
    assert result == {'ordered': ['snow', 'relief'], 'all': ['relief', 'snow', 'atlas']}
