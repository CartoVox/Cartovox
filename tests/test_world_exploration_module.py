"""Behavior-preserving World Exploration frontend extraction."""

import json
import re
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run(script):
    module = (WEB / "world-exploration.js").as_posix()
    source = textwrap.dedent(f"""
        const exploration = require({json.dumps(module)});
        const result = (() => {{ {script} }})();
        Promise.resolve(result).then(value =>
          process.stdout.write(JSON.stringify(value)));
    """)
    result = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=60,
    )
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_world_exploration_lifecycle_owns_its_listeners_once():
    result = _run("""
      const changes = [], controls = new Map();
      const control = id => {
        if (!controls.has(id)) controls.set(id, {
          addEventListener(type) { changes.push(['add', id, type]); },
          removeEventListener(type) { changes.push(['remove', id, type]); },
          setAttribute() {},
        });
        return controls.get(id);
      };
      const controller = exploration.create({
        document: {getElementById: control}, state: {},
        elements: {
          loreOverlayCategories: control('lore-overlay-categories'),
          loreMapOverlay: control('lore-map-overlay'),
          loreFeatureCard: control('lore-feature-card'),
        },
      });
      const first = controller.init(), second = controller.init();
      const added = changes.slice();
      controller.dispose(); controller.dispose();
      return {
        same: first === controller && second === controller,
        lifecycle: ['init', 'render', 'dispose'].every(
          name => typeof controller[name] === 'function'),
        added, removed: changes.slice(added.length),
      };
    """)
    assert result["same"] is True
    assert result["lifecycle"] is True
    assert result["added"] == [
        *[["add", id_, event] for id_, event in (
            ("btn-lore-overlay", "click"),
            ("btn-close-lore-overlay", "click"),
            # Sizes preview while they move and save on release.
            ('map-lettering-text','change'),('map-lettering-icons','change'),('map-lettering-fixedSize','change'),
            ('map-lettering-textSize','input'),('map-lettering-textSize','change'),
            ('map-lettering-iconSize','input'),('map-lettering-iconSize','change'),
            ("btn-region-lens", "click"),
            ('btn-move-region-lens','click'),
            ("btn-climate-explain", "click"),
            ("btn-close-region", "click"),
            ("btn-close-lore-feature", "click"),
            # The realm whose relations tint the map (relations on the map).
            ("lore-overlay-relations", "change"),
            ("lore-overlay-categories", "change"),
            ("lore-map-overlay", "pointerdown"),
            ("lore-map-overlay", "pointermove"),
            ("lore-map-overlay", "pointerup"),
            ("lore-map-overlay", "pointercancel"),
            ("lore-map-overlay", "pointerover"),
            ("lore-map-overlay", "click"),
            ("lore-map-overlay", "dblclick"),
            ("lore-map-overlay", "keydown"),
            ("lore-feature-card", "click"),
            ("region-preset", "change"),
            ("region-radius", "change"),
            ("region-view", "change"),
            ("btn-save-region-campaign", "click"),
            ("btn-promote-region-project", "click"),
            ("region-nearby", "click"),
        )],
    ]
    assert result["removed"] == [
        ["remove", row[1], row[2]] for row in reversed(result["added"])
    ]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_overlay_preferences_are_world_scoped_and_drop_unknown_categories():
    result = _run("""
      const writes = [];
      const storage = {
        getItem(key) { return JSON.stringify({
          enabled: true, categories: ['capitals', 'removed-category'],
        }); },
        setItem(key, value) { writes.push([key, JSON.parse(value)]); },
      };
      const state = {activeWorldId:'world_7', loreOverlayEnabled:false,
        loreOverlayCategories:new Set()};
      const controller = exploration.create({document:{}, state, storage});
      controller.restoreChoices({categories:[
        {id:'capitals', default:true}, {id:'wonders', default:true},
      ]});
      controller.saveChoices();
      return {enabled:state.loreOverlayEnabled,
        categories:[...state.loreOverlayCategories], writes};
    """)
    assert result == {
        "enabled": True,
        "categories": ["capitals"],
        # Whether the landmarks stay on the map in Sculpt is remembered
        # with the world's other overlay choices. A new Sculpt view starts clear.
        "writes": [["cartovox.loreOverlay.world_7", {
            "enabled": True, "categories": ["capitals"], "sculpt": False,
            'lettering':dict(text=True,icons=True,fixedSize=True,textSize=1,iconSize=1),
            "known": ["capitals", "wonders"],
            "realm_enabled": True, "realm_categories": ["capitals"],
            "political": {
                "states": {"enabled": True, "categories": ["capitals"]},
                "counties": {"enabled": True, "categories": ["capitals"]},
            },
        }]],
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_category_added_since_the_last_save_arrives_with_its_default():
    result = _run("""
      const storage = {
        getItem() { return JSON.stringify({
          enabled: true, categories: ['capitals'], known: ['capitals', 'ports'],
        }); },
        setItem() {},
      };
      const state = {activeWorldId:'world_7', loreOverlayEnabled:false,
        loreOverlayCategories:new Set()};
      const controller = exploration.create({document:{}, state, storage});
      controller.restoreChoices({categories:[
        {id:'capitals', default:true}, {id:'ports', default:true},
        {id:'active_volcanoes', default:true}, {id:'sea_vents', default:false},
      ]});
      return [...state.loreOverlayCategories];
    """)
    # Ports were offered and turned off: they stay off. Active volcanoes are
    # new since the save and on by default; sea-floor vents are new but off.
    assert result == ["capitals", "active_volcanoes"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_realm_map_preferences_are_separate_and_new_subdivisions_arrive_visible():
    result = _run("""
      let saved = {enabled:false, categories:['wonders'], known:['capitals','settlements','realm_borders','provinces'],
        realm_enabled:true, realm_categories:['capitals','realm_borders']};
      let view = 'realms';
      const state = {activeWorldId:'w'};
      const controller = exploration.create({document:{}, state, currentMapView:()=>({id:view}),
        storage:{getItem:()=>JSON.stringify(saved), setItem:(_,value)=>{saved=JSON.parse(value);}}});
      const data = {categories:['capitals','settlements','realm_borders','provinces','divisions_2','wonders']
        .map(id=>({id,default:id==='wonders'}))};
      controller.restoreChoices(data);
      const political = [...controller.overlayCategories()];
      controller.overlayCategories().delete('divisions_2');
      controller.saveChoices(); controller.restoreChoices(data);
      const kept = [...controller.overlayCategories()];
      view='relief';
      return {political,kept,relief:[...controller.overlayCategories()],enabled:controller.overlayEnabled()};
    """)
    assert result == {"political": ["capitals", "realm_borders", "divisions_2"],
                      "kept": ["capitals", "realm_borders"], "relief": ["wonders"], "enabled": False}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_landmark_symbols_are_semantic_vector_shapes():
    result = _run("""
      return ['capital','port','wonder','fortress','ruins','shrine',
        'dungeon','pass','landmark','volcano','spring','vent'].map(icon => [
          icon, exploration.markerGlyph(icon),
        ]);
    """)
    glyphs = dict(result)
    assert all(value.startswith("<path") for value in glyphs.values())
    assert len(set(glyphs.values())) == len(glyphs)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_states_and_counties_keep_their_own_levels_and_saved_view_choices():
    result = _run("""
      let view='states', saved=null;
      const state={activeWorldId:'world_political'};
      const controller=exploration.create({document:{}, state,
        currentMapView:()=>({id:view}), storage:{getItem:()=>saved,
          setItem:(_,value)=>{saved=value;}}});
      const data={categories:['realm_borders','provinces','divisions_2','capitals','settlements']
        .map(id=>({id,default:false}))};
      controller.restoreChoices(data);
      const states=[...controller.overlayCategories()];
      view='counties'; const counties=[...controller.overlayCategories()];
      // Saved views replace the current map's overlay choices only.
      controller.setOverlayCategories(['divisions_2']);
      controller.saveChoices(); controller.restoreChoices(data);
      const restored=[...controller.overlayCategories()];
      view='states'; const keptStates=[...controller.overlayCategories()];
      view='realms'; const keptRealms=[...controller.overlayCategories()];
      return {states,counties,restored,keptStates,keptRealms};
    """)
    assert "provinces" in result["states"] and "divisions_2" not in result["states"]
    assert "divisions_2" in result["counties"]
    assert result["restored"] == ["divisions_2"]
    assert result["keptStates"] == result["states"]
    assert result["keptRealms"] == result["counties"]


def test_landmark_overlay_draws_solved_routes_before_interactive_symbols():
    source = (WEB / "world-exploration.js").read_text(encoding="utf-8")
    assert "data-lore-route" in source
    # Routes, then hotspot outlines, then the clickable symbols on top.
    assert "routeMarkup + areaMarkup + markerMarkup" in source
    assert "Landmarks on" in source


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_regional_image_url_preserves_saved_world_identity_and_view():
    result = _run("""
      const controller = exploration.create({
        document:{}, state:{activeWorldId:'world one'},
      });
      return controller.regionImageUrl({
        center:{lat:12.5, lon:-8}, radius_km:900,
      }, 'biomes');
    """)
    assert result == (
        "/api/worlds/world%20one/region/image?"
        "lat=12.5&lon=-8&radius_km=900&view=biomes"
    )


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_map_tools_restore_the_default_pointer_hint_when_disarmed():
    result = _run("""
      const coords={textContent:''};
      const buttons=new Map([
        ['btn-region-lens',{setAttribute(){}}],
        ['btn-climate-explain',{setAttribute(){}}],
      ]);
      const state={activeWorldId:'world-a',regionLensArmed:false,
        climateExplainArmed:false,mapMeasureEnabled:false};
      const controller=exploration.create({
        document:{getElementById:id=>buttons.get(id)||null},state,
        elements:{mapMouseCoords:coords},
        currentMapView:()=>({layout:'world-map',inspectable:true}),
        defaultMapMouseHint:()=> 'Hover for coordinates',
      });
      controller.setClimateArmed(true);const climate=coords.textContent;
      controller.setClimateArmed(false);const climateReset=coords.textContent;
      controller.setRegionArmed(true);const region=coords.textContent;
      controller.setRegionArmed(false);const regionReset=coords.textContent;
      return {climate,climateReset,region,regionReset};
    """)
    assert result == {
        "climate": "Choose a map cell to explain its climate",
        "climateReset": "Hover for coordinates",
        "region": "Click the map to preview an area",
        "regionReset": "Hover for coordinates",
    }


def test_app_commands_use_injected_controllers():
    from app_composition_probe import assert_app_commands
    assert_app_commands('world-exploration', 'worldExplorationDomain', [
        ('saveLoreOverlayChoices', 'saveChoices', []),
        ('refreshLoreOverlayVisibility', 'refreshVisibility', []),
        ('renderLoreOverlay', 'render', []),
        ('syncLoreOverlay', 'syncLore', []),
        ('closeLoreFeature', 'closeFeature', []),
        ('openLoreFeature', 'openFeature', ['sample-featureId']),
        ('setLoreOverlayEnabled', 'setLoreEnabled', [True]),
        ('setRegionLensArmed', 'setRegionArmed', ['sample-armed']),
        ('setClimateExplainArmed', 'setClimateArmed', ['sample-armed']),
        ('regionImageUrl', 'regionImageUrl', ['sample-region', 'sample-view']),
        ('renderLensSummary', 'renderRegion', ['sample-region']),
        ('loadRegionAt', 'loadRegion', [12, -179, 'sample-radius', 'sample-title']),
        ('renderRegionCatalog', 'renderRegionCatalog', []),
        ('loadWorldExploration', 'load', [{'force': True, 'persist': False}]),
        ('setupWorldExploration', 'init', []),
    ])


def test_world_exploration_owns_routes_escaping_and_stale_load_guard():
    source = (WEB / "world-exploration.js").read_text(encoding="utf-8")
    for route in ("/lore-map", "/regions", "/region?", "/region/image?"):
        assert route in source
    for value in (
        "category.id", "layerName(category)", "feature.name", "feature.id",
        "row.title", "error.message",
    ):
        assert f"escapeHtml({value})" in source
    assert re.search(r"escapeHtml\(feature\.summary\s*\|\|", source)
    assert "version !== loadVersion || state.activeWorldId !== worldId" in source


@pytest.mark.skipif(not NODE, reason="node is required")
def test_region_loading_disables_creation_and_ignores_out_of_order_responses():
    result = _run("""
      return (async()=>{
        const controls=new Map(),pending=[],state={activeWorldId:'world-one',activeRegion:{title:'Old',center:{lat:0,lon:0}}};
        const get=id=>{if(!controls.has(id))controls.set(id,{disabled:false,hidden:false,value:'900',options:[{value:'900'}]});return controls.get(id);};
        const controller=exploration.create({state,document:{getElementById:get},fetch:()=>new Promise(resolve=>pending.push(resolve))});
        const first=controller.loadRegion(10,20,900,'First');
        const blocked=state.activeRegion===null&&get('btn-promote-region-project').disabled&&get('btn-save-region-campaign').disabled;
        const second=controller.loadRegion(30,40,900,'Second');
        pending[1]({ok:true,json:async()=>({center:{lat:30,lon:40},radius_km:900})});await second;
        pending[0]({ok:true,json:async()=>({center:{lat:10,lon:20},radius_km:900})});await first;
        const newest=state.activeRegion.title==='Second'&&state.activeRegion.center.lat===30&&!get('btn-promote-region-project').disabled;
        const failed=controller.loadRegion(50,60,900,'Failed');
        pending[2]({ok:false,json:async()=>({error:'Unavailable'})});await failed;
        return {blocked,newest,failed:state.activeRegion===null&&get('btn-promote-region-project').disabled,pending:state.pendingRegion};
      })();
    """)
    assert result == dict(blocked=True,newest=True,failed=True,pending=None)


@pytest.mark.parametrize('command,arguments', [('openArticle', [{'path': 'vault/Salt.md'}]),
                                              ('openChapter', ['book-1', 'chapter-2'])])
def test_hotspot_navigation_awaits_the_first_manuscript_load(command, arguments):
    from app_composition_probe import run_app_section
    result = run_app_section('world-exploration', """
      let options, release;const calls=[];
      window.AtlasWorldHotspots={create:value=>{options=value;return {};}};
      section.composeWorldHotspotsDomain();
      actions.switchTab=tab=>{calls.push(['tab',tab]);return new Promise(resolve=>release=resolve);};
      services.manuscriptDomain={openLinkTarget:(...args)=>calls.push(['article',...args]),
        openChapter:(...args)=>calls.push(['chapter',...args])};
      const pending=options[COMMAND](...ARGS);await Promise.resolve();
      const before=calls.slice();release();await pending;return {before,after:calls};
    """.replace('COMMAND', json.dumps(command)).replace('ARGS', json.dumps(arguments)))
    assert result['before'] == [['tab', 'manuscript']]
    expected = (['article', 'vault/Salt.md', {'reveal': True}] if command == 'openArticle'
                else ['chapter', 'book-1', 'chapter-2'])
    assert result['after'] == [['tab', 'manuscript'], expected]



@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_landmark_names_reserve_the_displayed_style_boxes_until_sharpened():
    result = _run("""
      return (async () => {
        const rect = (left, top, right, bottom) => ({left, right, top, bottom,
          width: right-left, height: bottom-top});
        const classes = new Set(['lore-label', 'is-province']);
        const label = {dataset: {}, closest: () => null, querySelector: () => null,
          getBoundingClientRect: () => rect(23, 25, 43, 40),
          classList: {contains: name => classes.has(name),
            toggle: name => classes.has(name) ? classes.delete(name) : classes.add(name)}};
        const svg = {dataset: {}, style: {getPropertyValue: () => '', setProperty() {}},
          querySelectorAll: selector => selector.startsWith('.lore-label.is-province') ? [label] : []};
        let source = '/api/worlds/test/styles/ink', deferred, scheduled;
        const urls = [], state = {};
        const controller = exploration.create({
          document: {getElementById: () => ({getBoundingClientRect: () => rect(0, 0, 100, 100)})},
          window: {URL, location: {href: 'http://localhost/'},
            setTimeout: callback => (scheduled = callback)},
          elements: {loreMapOverlay: svg, activeMapImg: {complete: true, naturalWidth: 256,
            getAttribute: () => source}},
          state, currentMapView: () => ({id: 'style_ink'}),
          mapGeometry: {geoRectForImage: () => rect(0, 0, 100, 100)},
          fetch: url => {
            urls.push(url);
            return new Promise(resolve => { deferred = resolve; });
          },
        });
        const settle = async boxes => {
          deferred({ok: true, json: async () => ({boxes})});
          await new Promise(resolve => setImmediate(resolve));
          scheduled();
          return classes.has('is-crowded');
        };
        controller.syncLettering(); scheduled();
        const original = await settle([[.2, .2, .5, .45]]);
        source = '/api/worlds/test/scaled-map?view=style_ink&scale=2';
        controller.syncLettering(); scheduled();
        const dense = await settle([[.1, .1, .8, .8]]);
        state.mapSharpened = {source: 'style'};
        controller.syncLettering(); scheduled();
        return {original, dense, sharp: classes.has('is-crowded'), urls};
      })();
    """)
    assert result == {
        "original": True, "dense": True, "sharp": False,
        "urls": ["/api/worlds/test/styles/ink?label_boxes=1",
                 "/api/worlds/test/scaled-map?view=style_ink&scale=2&label_boxes=1"],
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_realms_at_fit_keeps_the_larger_neighbour_and_reveals_both_on_zoom():
    selection = _run("""
      const rect = (x, y, w, h) => ({left:x, top:y, right:x+w, bottom:y+h, width:w, height:h});
      function mark(box, rank, town) {
        const classes = new Set(town ? [] : ['lore-label', 'is-realm']);
        return {dataset:{rank, loreCategory:town ? 'capitals' : 'realm_borders'},
          closest:() => null, getBoundingClientRect:() => box,
          querySelector:s => town && s === '.lore-marker-ring' ? {getBoundingClientRect:() => box} : null,
          classList:{contains:c => classes.has(c), toggle:c => classes.has(c) ? classes.delete(c) : classes.add(c)}};
      }
      // Neighbours span the old 200px density boundary. A distant smaller realm still fits.
      const realms = [mark(rect(201, 203, 35, 12), 6e13+20), mark(rect(200, 178, 50, 12), 6e13+300),
        mark(rect(400, 210, 40, 12), 6e13+10)];
      const towns = [mark(rect(319, 70, 9, 9), 5e13+10, true), mark(rect(298, 70, 10, 10), 5e13+500, true)];
      const svg = {dataset:{}, style:{getPropertyValue:() => '', setProperty() {}},
        querySelectorAll:s => s.startsWith('.lore-label.is-province') ? realms :
          s === '.lore-marker:not(.lore-label)' ? towns : []};
      let scheduled, view='realms';
      const state={mapZoom:1};
      const controller=exploration.create({state, elements:{loreMapOverlay:svg},
        document:{getElementById:() => null}, window:{setTimeout:cb => (scheduled=cb)},
        currentMapView:() => ({id:view})});
      const read=() => {
        controller.syncLettering(); scheduled();
        return [...realms.map(r=>!r.classList.contains('is-crowded')),
                ...towns.map(r=>!r.classList.contains('is-crowded-mark'))];
      };
      const fit=read(); state.mapZoom=2; const closer=read();
      state.mapZoom=1; view='states'; return {fit, closer, states:read()};
    """)
    assert selection['fit'] == [False, True, True, False, True]
    assert selection['closer'] == selection['states'] == [True] * 5


def test_lens_summary_supplies_messages_for_its_fallback_title_and_notes(tmp_path):
    import numpy as np
    from world.regions import lens_summary
    from world.ui_text import english

    np.savez(tmp_path / "world_data.npz", elevation=np.zeros((9, 9)),
             land=np.zeros((9, 9), dtype=bool))
    (tmp_path / "world_summary.json").write_text('{"name": "Open water"}', encoding="utf-8")
    region = lens_summary(str(tmp_path), 0, 0)
    messages = region["i18n"]
    assert english(messages["title"]) == region["title"] == "Close-up"
    assert english(messages["model_note"]) == region["model_note"]
    assert english(messages["resolution_note"]) == region["resolution"]["note"]
    assert messages["resolution_note"]["values"]["count"] == region["resolution"]["cells_across_lens"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_hundreds_of_marks_are_culled_to_the_view_and_drawn_again_when_it_leaves():
    """The fork's 25k culled pins: past 250 marks only those within half a
    view of the screen are put in the overlay; a pan out of them draws it
    again, and a few marks are always drawn whole."""
    result = _run("""
      const rect = (left, top, width, height) => ({left, top, width, height,
        right: left + width, bottom: top + height});
      let markup = '', timer = null, view = rect(0, 0, 100, 100);
      const listeners = new Map();
      const classList = {contains: () => false, toggle() {}, add() {}, remove() {}};
      const svg = {dataset: {}, classList, style: {getPropertyValue: () => '', setProperty() {}},
        setAttribute() {}, querySelectorAll: () => [], querySelector: () => null,
        set innerHTML(value) { markup = value; }, get innerHTML() { return markup; }};
      const doc = {getElementById: id => id === 'map-viewport' ? {getBoundingClientRect: () => view} : null,
        addEventListener: (type, handler) => listeners.set(type, handler), removeEventListener() {}};
      // 30 x 30 hotspots evenly over a 1000 px plate, two views of 100 px.
      const features = [];
      for (let i = 0; i < 30; i += 1) for (let j = 0; j < 30; j += 1) {
        features.push({id: `h${i}_${j}`, name: `H${i} ${j}`, category: 'hotspots',
          lon: -180 + (i + 0.5) * 12, lat: 90 - (j + 0.5) * 6});
      }
      features.push({id: 'far', name: 'Far', category: 'hotspots', lon: 179, lat: -89,
        area: [[178, -88], [179, -89], [179.5, -88]]});
      const state = {activeWorldId: 'w', loreMapData: {categories: [
        {id: 'hotspots', label: 'Hotspots', colour: '#f2c14e', always: true, count: features.length}],
        features, routes: []}};
      const controller = exploration.create({
        document: doc, state,
        window: {setTimeout: callback => { timer = callback; return 1; }, clearTimeout() {},
          addEventListener() {}, removeEventListener() {}},
        elements: {loreMapOverlay: svg, loreOverlayCategories: {innerHTML: ''},
          activeMapImg: {}},
        currentMapView: () => ({id: 'relief', layout: 'world-map'}),
        mapGeometry: {geoRectForImage: () => rect(0, 0, 1000, 1000),
          latLonToFraction: (lat, lon) => ({x: (lon + 180) / 360, y: (90 - lat) / 180})},
      });
      const count = () => (markup.match(/data-lore-feature="h/g) || []).length;
      const has = id => markup.includes(`data-lore-feature="${id}"`);
      controller.init();
      controller.render();
      const first = count(), far = has('far'), corner = has('h0_0'), away = has('h20_20');
      view = rect(600, 600, 100, 100);
      listeners.get('cartovox:map-moved')(); timer?.();
      const panned = {count: count(), corner: has('h0_0'), there: has('h19_19')};
      view = rect(-100, -100, 1200, 1200);
      listeners.get('cartovox:map-moved')(); timer?.();
      const whole = count();
      controller.dispose();
      return {first, far, corner, away, panned, whole};
    """)
    # A 100 px view and half a view each side: 0..150 px, the 5 x 5 marks
    # there; panned to 600..700 px, 550..750 px and its 7 x 7.
    assert result["first"] == 25 and result["corner"] and not result["away"]
    assert result["far"]
    assert result["panned"]["count"] == 49 and result["panned"]["there"] and not result["panned"]["corner"]
    assert result["whole"] == 900


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_place_asked_for_before_the_places_are_read_opens_when_they_are():
    """Back, a scene's link or a saved pin can ask for a place's card while
    the map's places are still being read; the card used to stay shut."""
    result = _run("""
      const nodes = new Map();
      const node = id => { if (!nodes.has(id)) { const classes = new Set(['hidden']);
        nodes.set(id, {textContent:'', innerHTML:'', classList:{add:c=>classes.add(c),
          remove:c=>classes.delete(c), contains:c=>classes.has(c), toggle(){}},
          setAttribute(){}, addEventListener(){}, querySelector(){return null;}}); } return nodes.get(id); };
      const state = {activeWorldId:'w', loreOverlayCategories:new Set(), loreMapData:null};
      const answers = [];
      const controller = exploration.create({state,
        document:{getElementById:id => id.startsWith('lore-feature') ? node(id) : null, querySelector(){return null;}},
        elements:{loreFeatureCard:node('lore-feature-card')}, claimWorldPanel(){}, logWarn(){},
        fetch: url => new Promise(done => answers.push(() => done({ok:true, json:async()=>
          url.endsWith('regions') ? {regions:[]} : {categories:[], routes:[],
            features:[{id:'pin', name:'Located harbor', category:'imported_notes', lat:1, lon:2}]}})))});
      controller.openFeature('pin');
      const before = node('lore-feature-card').classList.contains('hidden');
      answers.splice(0).forEach(answer => answer());
      return new Promise(done => setTimeout(() => done({before,
        hidden: node('lore-feature-card').classList.contains('hidden'),
        name: node('lore-feature-name').textContent}), 20));
    """)
    assert result == {"before": True, "hidden": False, "name": "Located harbor"}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_place_asked_for_waits_for_the_newest_reading():
    """A change reads the places again while they are being read. The older
    reading keeps nothing, so a card that waited only for it stayed shut."""
    result = _run("""
      const nodes = new Map();
      const node = id => { if (!nodes.has(id)) { const classes = new Set(['hidden']);
        nodes.set(id, {textContent:'', innerHTML:'', classList:{add:c=>classes.add(c),
          remove:c=>classes.delete(c), contains:c=>classes.has(c), toggle(){}},
          setAttribute(){}, addEventListener(){}, querySelector(){return null;}}); } return nodes.get(id); };
      const state = {activeWorldId:'w', loreOverlayCategories:new Set(), loreMapData:null};
      const answers = [];
      const controller = exploration.create({state,
        document:{getElementById:id => id.startsWith('lore-feature') ? node(id) : null, querySelector(){return null;}},
        elements:{loreFeatureCard:node('lore-feature-card')}, claimWorldPanel(){}, logWarn(){},
        fetch: url => new Promise(done => answers.push(() => done({ok:true, json:async()=>
          url.endsWith('regions') ? {regions:[]} : {categories:[], routes:[],
            features:[{id:'pin', name:'Located harbor', category:'imported_notes', lat:1, lon:2}]}})))});
      controller.openFeature('pin');
      controller.load({force:true});
      const pause = ms => new Promise(done => setTimeout(done, ms));
      return (async () => {
        const old = answers.splice(0, 2), fresh = answers.splice(0);
        old.forEach(answer => answer()); await pause(10);
        const shut = node('lore-feature-card').classList.contains('hidden');
        fresh.forEach(answer => answer()); await pause(10);
        return {shut, hidden: node('lore-feature-card').classList.contains('hidden')};
      })();
    """)
    assert result == {"shut": True, "hidden": False}
