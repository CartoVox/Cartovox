"""Executable contracts for the World map legend renderer."""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run(script):
    module = (WEB / "map-legend.js").as_posix()
    source = textwrap.dedent(f"""
      const legendModule=require({json.dumps(module)});
      const classes=new Set(['hidden']);
      const target={{innerHTML:'',insertAdjacentHTML(position,markup){{this.innerHTML=markup+this.innerHTML;}},classList:{{
        add(...names){{names.forEach(name=>classes.add(name));}},
        remove(...names){{names.forEach(name=>classes.delete(name));}},
        contains(name){{return classes.has(name);}}
      }}}};
      const units={{kindForMetricUnit:unit=>unit==='km2'?'area-km2':null,
        unit:kind=>kind==='precipitation-mm'?'mm':'km²',
        convert:(_kind,value)=>Number(value),current:()=> 'metric'}};
      const filters=new Map();
      const base={{element:target,units,escapeHtml:value=>String(value),
        displayUnitNumber:(_kind,value,digits)=>Number(value).toLocaleString(
          undefined,{{maximumFractionDigits:digits}}),
        dynamicMapFilter:view=>filters.get(view.id),
        mapClassesAreCollapsed:()=>false}};
      {script}
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True,
                            text=True, timeout=60)
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_continuous_scale_preserves_logarithmic_low_end_and_units():
    result = _run("""
      const controller=legendModule.create(base);
      controller.render({id:'drainage',dynamic:{mode:'scalar',value_scale:{
        label:'Upstream area',unit:'km2',minimum:0.001,maximum:1000,
        gradient:['#111','#eee'],log:true}}});
      process.stdout.write(JSON.stringify({html:target.innerHTML,
        classes:[...classes].sort()}));
    """)
    assert "Scale" in result["html"]
    assert "Upstream area · logarithmic" in result["html"]
    assert "0.001" in result["html"]
    assert "1,000 km²" in result["html"]
    assert "linear-gradient(90deg, #111, #eee)" in result["html"]
    assert result["classes"] == ["is-interactive", "is-variant"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_natural_colour_shows_saved_season_picker_and_evidence_note():
    result = _run("""
      const controller=legendModule.create(base);
      const view={id:'natural_colour',title:'Natural colour',dynamic:{mode:'natural',
        parameters:[{key:'season',label:'Season',default:'annual',options:[
          {key:'annual',label:'Annual'},{key:'midwinter',label:'Midwinter'}]}],
        reading_note:'Illustration from saved data; thermal ice is a proxy.'}};
      filters.set('natural_colour',{parameters:{season:'midwinter'}});
      controller.render(view);
      process.stdout.write(JSON.stringify({html:target.innerHTML,classes:[...classes].sort()}));
    """)
    assert 'data-map-parameter="season"' in result["html"]
    assert 'value="midwinter"' in result["html"]
    assert "'selected'" not in result["html"]
    assert "selected>Midwinter" in result["html"]
    assert "thermal ice is a proxy" in result["html"]
    assert "Visible classes" not in result["html"]
    assert result["classes"] == ["is-interactive", "is-variant"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_variant_category_static_and_missing_legends_keep_distinct_contracts():
    result = _run("""
      const controller=legendModule.create(base);
      const variants={id:'resources',title:'Resources',dynamic:{mode:'variants',
        variants:[
          {key:'a',label:'Potential',minimum:0,maximum:1,gradient:['#000','#fff']},
          {key:'b',label:'Diversity',minimum:1,maximum:9,gradient:['#123','#abc']}
        ],parameters:[{key:'season',label:'Season',default:'annual',options:[
          {key:'annual',label:'Typical year'},{key:'spring',label:'Spring'}]}]}};
      filters.set('resources',{variant:'b',parameters:{season:'spring'}});
      controller.render(variants);
      const variantHtml=target.innerHTML;
      const categories={id:'biomes',title:'Biomes',dynamic:{mode:'categories',
        categories:[{key:'forest',label:'Forest',color:'#183'}],
        overlays:[{key:'rivers',label:'Rivers'}]}};
      filters.set('biomes',{selected:new Set(['forest']),expanded:false,
        overlays:{rivers:true}});controller.render(categories);
      const categoryHtml=target.innerHTML;
      controller.render({id:'precipitation'});const precipitation=target.innerHTML;
      controller.render({id:'unknown'});
      process.stdout.write(JSON.stringify({variantHtml,categoryHtml,
        precipitation,missingHtml:target.innerHTML,
        missingHidden:classes.has('hidden')}));
    """)
    assert 'data-map-variant="b"' in result["variantHtml"]
    assert 'data-map-parameter="season"' in result["variantHtml"]
    assert 'value="spring"' in result["variantHtml"]
    assert "Spring" in result["variantHtml"]
    assert "Diversity" in result["variantHtml"]
    assert 'data-map-class="forest"' in result["categoryHtml"]
    assert 'data-map-overlay="rivers"' in result["categoryHtml"]
    assert 'data-map-filter-action="collapse"' in result["categoryHtml"]
    assert result["precipitation"].count("--swatch:") == 15
    assert "10,005+ mm" in result["precipitation"]
    assert result["missingHtml"] == ""
    assert result["missingHidden"] is True


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_folded_class_key_is_one_line_of_its_shown_swatches():
    """Board item 56 (#11): a class key opened over the map's lower left. Folded
    it is its title and a strip of the shown classes' swatches; any other key
    drawn after it is whole again."""
    result = _run("""
      const controller=legendModule.create({...base,mapClassesAreCollapsed:()=>true});
      const view={id:'biomes',title:'Biomes',dynamic:{mode:'categories',categories:[
        {key:'forest',label:'Forest',color:'#183'},{key:'heath',label:'Heath',color:'#a85'},
        {key:'ice',label:'Ice',color:'#eee'}]}};
      filters.set('biomes',{selected:new Set(['forest','ice']),expanded:false,overlays:{}});
      controller.render(view);
      const folded=classes.has('is-folded'), html=target.innerHTML;
      controller.render({id:'precipitation'});
      process.stdout.write(JSON.stringify({folded,html,after:classes.has('is-folded')}));
    """)
    assert result["folded"] is True and result["after"] is False
    strip = result["html"].split('class="map-filter-strip"', 1)[1].split("</div>", 1)[0]
    assert strip.count("--swatch:") == 2 and "#a85" not in strip
    assert "is-collapsed" in result["html"]


def test_app_commands_use_injected_controllers():
    from app_composition_probe import assert_app_commands
    assert_app_commands('world-maps', 'mapLegendDomain', [
        ('mapScaleDisplay', 'scaleDisplay', [2]),
        ('precipitationLegendEntries', 'precipitationEntries', []),
        ('renderMapLayerLegend', 'render', ['sample-view']),
    ])


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_grouped_parameter_is_a_picker_with_optgroups_and_its_own_note():
    result = _run("""
      const controller=legendModule.create(base);
      const view={id:'species_ranges',title:'Species & varieties',dynamic:{mode:'variants',
        variants:[{key:'suitability',label:'Habitat suitability',minimum:0,maximum:1,gradient:['#fff','#040']}],
        parameters:[{key:'species',label:'Species',default:'cattle',note:'General note',options:[
          {key:'coffee',label:'Coffee',group:'Crops',note:'Frost-free highlands',
           metrics:[{label:'Thrives on',value:1.2,unit:'% of land'}]},
          {key:'tea',label:'Tea',group:'Crops',metrics:[{label:'Thrives on',value:4,unit:'% of land'}]},
          {key:'cattle',label:'Cattle',group:'Livestock',metrics:[{label:'Thrives on',value:37,unit:'% of land'}]}]}]}};
      filters.set('species_ranges',{variant:'suitability',parameters:{species:'coffee'}});
      controller.render(view);
      process.stdout.write(JSON.stringify({html:target.innerHTML}));
    """)
    html = result["html"]
    assert html.count("<optgroup") == 2
    assert '<optgroup label="Crops">' in html and '<optgroup label="Livestock">' in html
    assert html.index("Coffee") < html.index("Livestock")
    assert "Frost-free highlands" in html, "the chosen species' own note"


SPECIES_OPTIONS = """[
  {key:'saffron',label:'Saffron',group:'Crops',group_key:'crops',domain:'land',
   note:'Crocus of dry-summer uplands.',uses:['spice','dye'],
   needs:[{key:'temp_coldest',label:'Coldest month',low:-12,high:8,unit:'°C'},
          {key:'elevation',label:'Altitude',low:400,high:2600,unit:'m'}],
   habits:['Well-drained soil'],
   metrics:[{label:'Thrives on',value:2.6,unit:'% of land'}]},
  {key:'cinnamon',label:'Cinnamon',group:'Crops',group_key:'crops',domain:'land',uses:['spice']},
  {key:'grape',label:'Grape vine',group:'Crops',group_key:'crops',domain:'land',uses:['wine','fruit']},
  {key:'sheep',label:'Sheep',group:'Livestock',group_key:'livestock',domain:'land',uses:['wool','textiles']},
  {key:'cattle',label:'Cattle',group:'Livestock',group_key:'livestock',domain:'land',uses:['milk']},
  {key:'murex',label:'Murex (purple dye)',group:'Sea and shore',group_key:'sea',domain:'sea',
   uses:['dye','shell'],needs:[{key:'depth',label:'Water depth',low:0,high:60,unit:'m'}],
   metrics:[{label:'Thrives on',value:2,unit:'% of sea'}]},
  {key:'whale',label:'Whales',group:'Sea and shore',group_key:'sea',domain:'sea',uses:['oil'],
   needs:[{key:'depth',label:'Water depth',low:150,high:null,unit:'m'}]}
]"""

SPECIES_VIEW = """
  const legend={
    land:{stops:[{value:0,label:'Cannot live',color:'#919085'},{value:0.15,label:'Marginal',color:'#b5b897'},
                 {value:0.5,label:'Thrives',color:'#77c679'},{value:1,label:'Ideal',color:'#004529'}],
          gradient:['#919085','#004529'],context:[{color:'#918f85',label:'Plain relief, no green: land it cannot live on'},
                                                  {color:'#21515f',label:'Blue: the sea'}]},
    sea:{stops:[{value:0,label:'Cannot live',color:'#548492'}],gradient:['#548492','#004529'],
         context:[{color:'#21515f',label:'Plain blue, no green: sea it cannot live in'}]}};
  const view={id:'species_ranges',title:'Species & varieties',dynamic:{mode:'variants',
    variants:[{key:'suitability',label:'Habitat suitability',unit:'0 cannot live',minimum:0,maximum:1,gradient:['#fff','#040']}],
    parameters:[{key:'species',label:'Species',default:'cattle',browse:true,legend,
      groups:[{key:'crops',label:'Crops',count:3},{key:'livestock',label:'Livestock',count:2},
              {key:'sea',label:'Sea and shore',count:2}],
      options:%s}]}};
""" % SPECIES_OPTIONS


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_species_filter_answers_names_uses_and_groups():
    result = _run("""
      const options=%s;
      const keys=rows=>rows.map(row=>row.key);
      const f=legendModule.filterParameterOptions;
      process.stdout.write(JSON.stringify({
        all:keys(f(options,{})),
        saffron:keys(f(options,{query:'saffron'})),
        upper:keys(f(options,{query:'  SAFF '})),
        spice:keys(f(options,{query:'spice'})),
        dye:keys(f(options,{query:'dye'})),
        wine:keys(f(options,{query:'wine'})),
        wool:keys(f(options,{query:'wool'})),
        twoWords:keys(f(options,{query:'dye sea'})),
        byId:keys(f(options,{query:'black pepper'})),
        crops:keys(f(options,{group:'crops'})),
        seaDye:keys(f(options,{query:'dye',group:'sea'})),
        none:keys(f(options,{query:'dragon'})),
        folded:legendModule.foldText('Ærin Açaí_berry'),
      }));
    """ % SPECIES_OPTIONS)
    assert result["all"] == ["saffron", "cinnamon", "grape", "sheep", "cattle", "murex", "whale"]
    assert result["saffron"] == result["upper"] == ["saffron"]
    assert result["spice"] == ["saffron", "cinnamon"], "a use finds every species that gives it"
    assert result["dye"] == ["saffron", "murex"]
    assert result["wine"] == ["grape"] and result["wool"] == ["sheep"]
    assert result["twoWords"] == ["murex"], "every word must match, in any order"
    assert result["crops"] == ["saffron", "cinnamon", "grape"]
    assert result["seaDye"] == ["murex"]
    assert result["none"] == [] and result["byId"] == []
    assert result["folded"] == "ærin acai berry"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_species_browser_draws_search_groups_card_and_key():
    result = _run(SPECIES_VIEW + """
      const controller=legendModule.create(base);
      filters.set('species_ranges',{variant:'suitability',parameters:{species:'saffron'},
        browse:{species:{query:'dye',group:''}}});
      controller.render(view);
      const land=target.innerHTML;
      filters.set('species_ranges',{variant:'suitability',parameters:{species:'whale'},
        browse:{species:{query:'saffron',group:''}}});
      controller.render(view);
      const sea=target.innerHTML;
      filters.set('species_ranges',{variant:'suitability',parameters:{species:'saffron'},
        browse:{species:{query:'',group:'livestock'}}});
      controller.render(view);
      const grouped=target.innerHTML;
      process.stdout.write(JSON.stringify({land,sea,grouped,classes:[...classes].sort()}));
    """)
    land, sea, grouped = result["land"], result["sea"], result["grouped"]
    assert result["classes"] == ["is-browse", "is-interactive", "is-variant"]
    # Search, groups and the (filtered) picker.
    assert 'type="search"' in land and 'data-map-parameter-search="species"' in land
    assert 'value="dye"' in land
    assert land.count('data-map-parameter-group="species"') == 4, "All plus three groups"
    assert 'role="radiogroup"' in land
    select = land[land.index('<select'):land.index('</select>')]
    assert 'value="saffron"' in select and 'value="murex"' in select
    assert 'value="cattle"' not in select, "the search narrows the picker"
    assert "2 of 7 species match · Enter shows" not in land, "the first match is already shown"
    assert "2 of 7 species match" in land
    # The chosen species' card: group, note, needs in words, habits, uses, shares.
    assert "Crocus of dry-summer uplands." in land and "Crops" in land
    assert "−12 to 8 °C" in land or "-12 to 8 °C" in land, "a range across zero reads with 'to'"
    assert "400–2,600 m" in land
    assert "Well-drained soil" in land and "spice, dye" in land
    assert "2.6 % of land" in land
    # The key: the stops and what the plain map colours mean.
    assert "Cannot live" in land and "Marginal" in land and "Thrives" in land and "Ideal" in land
    assert "linear-gradient(90deg, #919085, #004529)" in land
    assert "Plain relief, no green" in land and "Blue: the sea" in land
    assert "map-property-scale" not in land, "the browser's own key replaces the bare ramp"
    # A sea species gets the sea key, and stays listed when the search moved on.
    assert "Plain blue, no green" in sea and "Plain relief, no green" not in sea
    assert "#548492" in sea and "deeper than 150 m" in sea and "lives at sea" in sea
    assert '<optgroup label="On the map now">' in sea
    assert "Enter shows Saffron" in sea
    # A group alone narrows the picker to that group.
    select = grouped[grouped.index('<select'):grouped.index('</select>')]
    assert 'value="sheep"' in select and 'value="cattle"' in select and 'value="murex"' not in select
    assert 'value="livestock" checked' in grouped


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_species_card_reads_its_note_uses_and_native_realms_in_the_readers_language():
    # The catalogue's German for the note, a use and the native line; the
    # realms' names are the world's own and stay; a search still finds the
    # species by its English use.
    result = _run(SPECIES_VIEW + """
      const ui=require('./web/interface-language.js');
      const messages={'Crocus of dry-summer uplands.':'Krokus trockener Sommerhochländer.','dye':'Farbstoff',
        'Native here to the {realms}':'Hier heimisch in: {realms}','above {value}':'über {value}'};
      globalThis.__atlasInterfaceLanguage={t:(key,values)=>ui.message(messages,key,values),language:()=>'de'};
      globalThis.AtlasInterfaceLanguage=ui;
      const saffron=view.dynamic.parameters[0].options.find(row=>row.key==='saffron');
      saffron.habits=[...saffron.habits,'Native here to the Ember Wilds'];
      saffron.i18n={habits:[...saffron.habits.slice(0,-1).map(()=>null),
        {key:'Native here to the {realms}',values:{realms:'Ember Wilds'}}]};
      const controller=legendModule.create(base);
      filters.set('species_ranges',{variant:'suitability',parameters:{species:'saffron'},
        browse:{species:{query:'dye',group:''}}});
      controller.render(view);
      process.stdout.write(JSON.stringify({card:target.innerHTML}));
    """)
    card = result["card"]
    assert "Krokus trockener Sommerhochländer." in card and "Crocus of dry-summer" not in card
    assert "spice, Farbstoff" in card
    assert "Hier heimisch in: Ember Wilds" in card
    assert 'value="saffron"' in card[card.index('<select'):card.index('</select>')], \
        "the English use still finds it"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_data_maps_key_reads_its_title_properties_classes_and_notes_in_the_readers_language():
    # English in, the catalogue's German out; a "code · name" class keeps its
    # code, a name the catalogue lacks (a realm's) stays as it is, and the
    # unit system still reads the English unit.
    result = _run("""
      const ui=require('./web/interface-language.js');
      const messages={'Water security':'Wassersicherheit','Drought exposure':'Dürregefährdung',
        'relative index':'relativer Index','Colour gradient':'Farbverlauf','Layer default':'Ebenen-Standard',
        'Saved water only.':'Nur gespeichertes Wasser.','Humid subtropical':'Feuchtsubtropisch',
        'Region names':'Regionsnamen'};
      globalThis.__atlasInterfaceLanguage={t:(key,values)=>ui.message(messages,key,values),language:()=>'de'};
      const controller=legendModule.create(base);
      const variants={id:'water_security',title:'Water security',dynamic:{mode:'variants',reading_note:'Saved water only.',
        variants:[{key:'drought',label:'Drought exposure',unit:'relative index',minimum:0,maximum:1,gradient:['#fff','#000']},
                  {key:'area',label:'Drought exposure',unit:'km2',minimum:0,maximum:5,gradient:['#fff','#000']}],
        parameters:[{key:'palette',label:'Colour gradient',default:'default',options:[{key:'default',label:'Layer default'}]}]}};
      filters.set('water_security',{variant:'drought',parameters:{palette:'default'}});
      controller.render(variants);
      const property=target.innerHTML;
      filters.set('water_security',{variant:'area',parameters:{palette:'default'}});
      controller.render(variants);
      const area=target.innerHTML;
      const koppen={id:'koppen',title:'Water security',dynamic:{mode:'categories',
        categories:[{key:'Cfa',label:'Cfa · Humid subtropical',color:'#00ff00'},{key:'1',label:'The Ember Crown',color:'#f00'}],
        overlays:[{key:'names',label:'Region names'}]}};
      filters.set('koppen',{selected:new Set(['Cfa','1']),overlays:{},expanded:false});
      controller.render(koppen);
      process.stdout.write(JSON.stringify({property,area,classes:target.innerHTML,
        english:legendModule.localView(variants).title}));
    """)
    property, area, classes = result["property"], result["area"], result["classes"]
    assert "Dürregefährdung" in property and "relativer Index" in property
    assert "Farbverlauf" in property and "Ebenen-Standard" in property
    assert "Nur gespeichertes Wasser." in property and "Drought exposure" not in property
    assert "km²" in area, "the unit system reads the English unit before it is said"
    assert "Cfa · Feuchtsubtropisch" in classes and "The Ember Crown" in classes
    assert "Regionsnamen" in classes and "Visible Wassersicherheit classes" in classes
    assert result["english"] == "Wassersicherheit"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_redraw_keeps_the_keyboard_where_it_was():
    result = _run(SPECIES_VIEW + """
      // A minimal document: the legend knows which control had focus and
      // finds it again after drawing the key anew.
      let focused=null;
      const made=[];
      target.ownerDocument={get activeElement(){return focused;}};
      target.contains=node=>made.includes(node);
      target.querySelectorAll=selector=>{
        const name=selector.slice(1,-1);
        const pattern=new RegExp('<(input|select)[^>]*'+name+'="([^"]*)"[^>]*>','g');
        const nodes=[];
        for (const match of target.innerHTML.matchAll(pattern)) {
          const tag=match[0];
          const value=(tag.match(/ value="([^"]*)"/)||[])[1];
          const node={tag,type:(tag.match(/type="([^"]*)"/)||[])[1],value,
            getAttribute:attr=>attr===name?match[2]:null,
            hasAttribute:attr=>attr===name,
            focus(){focused=node;},
            setSelectionRange(a,b){node.range=[a,b];}};
          nodes.push(node); made.push(node);
        }
        return nodes;
      };
      const controller=legendModule.create(base);
      filters.set('species_ranges',{variant:'suitability',parameters:{species:'saffron'},
        browse:{species:{query:'sp',group:''}}});
      controller.render(view);
      const search=target.querySelectorAll('[data-map-parameter-search]')[0];
      search.selectionStart=2; search.selectionEnd=2; focused=search;
      filters.get('species_ranges').browse.species.query='spi';
      controller.render(view);
      const afterSearch={attr:focused.getAttribute('data-map-parameter-search'),
        fresh:focused!==search,range:focused.range};
      const chip=target.querySelectorAll('[data-map-parameter-group]').find(node=>node.value==='sea');
      chip.selectionStart=undefined; focused=chip;
      controller.render(view);
      process.stdout.write(JSON.stringify({afterSearch,chip:focused.value}));
    """)
    assert result["afterSearch"] == {"attr": "species", "fresh": True, "range": [2, 2]}
    assert result["chip"] == "sea"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_shared_season_uses_one_existing_picker_and_explains_unsupported_view():
    result = _run("""
      const options=[{key:'annual',label:'Annual'},{key:'midsummer',label:'Midsummer'}];
      const preference={preferred:'midsummer',effective:'midsummer',options,
        note:'Season follows compatible maps in this world.'};
      const controller=legendModule.create({...base,mapSeason:()=>preference});
      const view={id:'natural_colour',title:'Natural colour',dynamic:{mode:'natural',
        parameters:[{key:'season',label:'Season',default:'annual',options}]}};
      filters.set(view.id,{parameters:{season:'midsummer'}});controller.render(view);
      const natural=target.innerHTML;
      // A seasonless map (map-catalog.js mapSeason gives null) rebuilds its
      // key with no season line left over from the last one (item 47).
      const seasonless=legendModule.create({...base,mapSeason:()=>null});
      seasonless.render({id:'temperature'});
      process.stdout.write(JSON.stringify({natural,unsupported:target.innerHTML,hidden:classes.has('hidden')}));
    """)
    assert result['natural'].count('<select') == 1
    assert 'data-map-parameter="season"' in result['natural']
    assert 'value="midsummer"' in result['natural']
    assert '<select' not in result['unsupported']
    assert 'data-map-season-note' not in result['unsupported']
    assert 'Midsummer' not in result['unsupported']


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_saved_wind_legend_gets_only_available_season_entries():
    result = _run("""
      const controller=legendModule.create({...base,mapSeason:()=>({preferred:'midwinter',effective:'midwinter',
        options:[{key:'midwinter',label:'Midwinter'},{key:'spring',label:'Spring'}],note:'Season follows compatible maps in this world.'})});
      controller.render({id:'wind_midwinter',title:'Midwinter winds'});
      process.stdout.write(JSON.stringify({html:target.innerHTML}));
    """)
    assert result['html'].count('<select') == 1
    assert 'data-map-season' in result['html']
    assert 'selected>Midwinter' in result['html']
    assert 'Midsummer' not in result['html']
