"""Pure map-workspace state transitions and dashboard integration contract."""

from app_composition_probe import run_app_section, run_app_sections


import json
import re
from pathlib import Path
import shutil
import subprocess
import textwrap

import pytest


ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
INDEX = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
APP = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
MAP_DETAIL = (ROOT / "web" / "map-detail.js").read_text(encoding="utf-8")
MAP_LEGEND = (ROOT / "web" / "map-legend.js").read_text(encoding="utf-8")
MAP_CATALOG = (ROOT / "web" / "map-catalog.js").read_text(encoding="utf-8")
MAP_INTERACTIONS = (ROOT / "web" / "map-interactions.js").read_text(
    encoding="utf-8")
WORKSPACE = (ROOT / "web" / "map-workspace.js").read_text(encoding="utf-8")


def _run_workspace(source: str):
    module = (ROOT / "web" / "map-workspace.js").as_posix()
    result = subprocess.run(
        [NODE, "-e", textwrap.dedent(f"""
            const workspace = require({json.dumps(module)});
            {source}
        """)],
        capture_output=True, text=True, timeout=60,
    )
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(NODE is None, reason="node is required for browser policy")
def test_zoom_transitions_preserve_pointer_anchor_and_bounds():
    result = _run_workspace("""
        process.stdout.write(JSON.stringify({
          around: workspace.zoomAround({
            zoom: 1, pan: {x: 20, y: -10}, point: {x: 100, y: 50},
            factor: 2,
          }),
          lowerBound: workspace.zoomBy({
            zoom: 0.61, pan: {x: 5, y: 7}, factor: 0.1,
          }),
          upperBound: workspace.zoomBy({
            zoom: 5.9, pan: {x: 5, y: 7}, factor: 2,
          }),
          reset: workspace.resetView(),
        }));
    """)
    assert result == {
        "around": {"zoom": 2, "pan": {"x": -60, "y": -70}},
        "lowerBound": {"zoom": 0.6, "pan": {"x": 5, "y": 7}},
        "upperBound": {"zoom": 6, "pan": {"x": 5, "y": 7}},
        "reset": {"zoom": 1, "pan": {"x": 0, "y": 0}},
    }


@pytest.mark.skipif(NODE is None, reason="node is required for browser policy")
def test_pan_clamp_and_coordinate_focus_keep_the_map_recoverable():
    result = _run_workspace("""
        process.stdout.write(JSON.stringify({
          clamped: workspace.clampPan({
            pan: {x: 4000, y: -4000}, zoom: 2,
            plateWidth: 1000, plateHeight: 500,
            viewportWidth: 800, viewportHeight: 400,
          }),
          focus: workspace.focusPoint({
            zoom: 1, point: {x: 750, y: 100},
            stageWidth: 1000, stageHeight: 500,
          }),
        }));
    """)
    assert result["clamped"] == {"x": 880, "y": -440}
    assert result["focus"] == {
        "zoom": 2.5, "pan": {"x": -625, "y": 375},
    }


@pytest.mark.skipif(NODE is None, reason="node is required for browser policy")
def test_catalogue_selection_keeps_requested_then_relief_then_first_available():
    result = _run_workspace("""
        const views = [
          {id: 'relief', group: 'terrain', available: true},
          {id: 'atlas', group: 'atlas', available: false},
          {id: 'biomes', group: 'climate', available: true},
        ];
        const groups = [{id: 'terrain'}];
        process.stdout.write(JSON.stringify({
          requested: workspace.catalogueSelection({views, groups}, 'biomes'),
          relief: workspace.catalogueSelection({views, groups}, 'atlas'),
          empty: workspace.catalogueSelection({views: 'bad', groups: null}, 'relief'),
        }));
    """)
    assert result["requested"]["selected"]["id"] == "biomes"
    assert result["relief"]["selected"]["id"] == "relief"
    assert result["requested"]["groups"] == [{"id": "terrain"}]
    assert result["empty"] == {"views": [], "groups": [], "selected": None}


@pytest.mark.skipif(NODE is None, reason="node is required for browser policy")
def test_atlas_catalogue_entries_group_lettering_variants_by_authored_sheet():
    result = _run_workspace("""
        const views = [
          {id: 'atlas_world_named', group: 'atlas', available: true,
           title: 'Illustrated world — named', kind: 'world',
           source_file: '00-world', variant: 'named'},
          {id: 'atlas_world_unlabelled', group: 'atlas', available: true,
           title: 'Illustrated world — no labels', kind: 'world',
           source_file: '00-world', variant: 'unlabelled'},
          {id: 'atlas_01_north', group: 'atlas', available: true,
           title: 'North — labeled', kind: 'continent',
           source_file: '01-north', variant: 'named'},
          {id: 'atlas_01_north_unlabelled', group: 'atlas', available: true,
           title: 'North — no labels', kind: 'continent',
           source_file: '01-north', variant: 'unlabelled'},
          {id: 'relief', group: 'terrain', available: true,
           title: 'Physical relief'},
        ];
        process.stdout.write(JSON.stringify({
          atlas: workspace.catalogueEntries(views, 'atlas'),
          terrain: workspace.catalogueEntries(views, 'terrain'),
        }));
    """)
    assert [(entry["id"], entry["title"], entry["available"])
            for entry in result["atlas"]] == [
        ("atlas:00-world", "Illustrated world", True),
        ("atlas:01-north", "North", True),
    ]
    assert [[view["variant"] for view in entry["views"]]
            for entry in result["atlas"]] == [
        ["named", "unlabelled"], ["named", "unlabelled"]]
    assert result["terrain"] == [{
        "id": "relief", "title": "Physical relief", "available": True,
        "variantGroup": False,
        "views": [{"id": "relief", "group": "terrain",
                   "available": True, "title": "Physical relief"}],
    }]


@pytest.mark.skipif(NODE is None, reason="node is required for browser policy")
def test_density_target_uses_advertised_scale_and_globe_stays_at_one_x():
    result = _run_workspace("""
        const capability = {
          endpoint: '/api/worlds/a/scaled-map?cache=1', view: 'biomes',
          supported_scales: [1, 2, 3, 4],
          simulation_dimensions: {width: 1440, height: 720},
        };
        const base = {
          viewId: 'biomes', capability,
          originalUrl: '/api/worlds/a/dynamic-map?view=biomes&include=forest%2Cdesert&rivers=1&lakes=1',
          originalScale: 1,
          viewportWidth: 900, mapZoom: 1, devicePixelRatio: 2,
          currentScale: 1,
        };
        process.stdout.write(JSON.stringify({
          auto: workspace.detailTarget({...base, selection: 'auto'}),
          explicit: workspace.detailTarget({...base, selection: '3'}),
          customised: workspace.detailTarget({
            ...base, selection: '4',
            originalUrl: '/api/worlds/a/dynamic-map?view=biomes&include=forest&rivers=0&lakes=1',
          }),
          globe: workspace.globeTextureUrl(base),
        }));
    """)
    assert result["auto"] == {
        "url": "/api/worlds/a/scaled-map?cache=1&view=biomes&include=forest%2Cdesert&rivers=1&lakes=1&scale=2",
        "scale": 2,
        "original": False,
    }
    assert result["explicit"]["scale"] == 3
    assert result["customised"] == {
        "url": "/api/worlds/a/scaled-map?cache=1&view=biomes&include=forest&rivers=0&lakes=1&scale=4",
        "scale": 4, "original": False,
    }
    assert result["globe"].endswith(
        "view=biomes&include=forest%2Cdesert&rivers=1&lakes=1&scale=1&globe=1")


@pytest.mark.skipif(NODE is None, reason="node is required for browser policy")
def test_density_target_preserves_dynamic_property_for_map_and_globe():
    result = _run_workspace("""
        const capability = {
          endpoint: '/api/worlds/a/scaled-map', view: 'soil_properties',
          supported_scales: [1, 2, 3, 4],
          simulation_dimensions: {width: 1440, height: 720},
        };
        const base = {
          viewId: 'soil_properties', capability, variant: 'organic_carbon',
          originalUrl: '/api/worlds/a/dynamic-map?view=soil_properties&variant=organic_carbon',
          originalScale: 1, currentScale: 1,
          viewportWidth: 900, mapZoom: 1, devicePixelRatio: 2,
        };
        process.stdout.write(JSON.stringify({
          map: workspace.detailTarget({...base, selection: '3'}),
          globe: workspace.globeTextureUrl(base),
        }));
    """)
    assert result["map"] == {
        "url": "/api/worlds/a/scaled-map?view=soil_properties&variant=organic_carbon&scale=3",
        "scale": 3,
        "original": False,
    }
    assert result["globe"].endswith(
        "view=soil_properties&variant=organic_carbon&scale=1&globe=1")


def test_dashboard_loads_the_module_and_delegates_controller_decisions():
    assert INDEX.index('src="map-density.js"') < INDEX.index('src="map-workspace.js"') < INDEX.index('src="app.js"')
    for call in ('workspace.zoomAround?.', 'workspace.zoomBy?.', 'workspace.clampPan?.', 'workspace.focusPoint?.'):
        assert call in MAP_INTERACTIONS
    result = run_app_sections({'maps': 'world-maps', 'inspection': 'world-inspection'}, """
      const configs=[];window.AtlasMapWorkspace={catalogueSelection(){},detailTarget(){},zoomAround(){}};
      global.localStorage={};global.sessionStorage={};window.location={origin:'http://localhost'};
      for(const name of ['AtlasMapDetail','AtlasMapCatalog','AtlasMapInteractions']){
        window[name]={create:options=>{configs.push(options);return {};}};
      }
      maps.composeMapDetailDomain();maps.composeMapCatalogDomain();inspection.composeMapInteractionsDomain();
      return configs.map(options=>options.mapWorkspace===window.AtlasMapWorkspace && options.state===state);
    """)
    assert result == [True, True, True]
    for call in ('workspace?.catalogueSelection?.', 'workspace?.catalogueEntries?.'):
        assert call in MAP_CATALOG
    assert 'workspace?.detailTarget?.' in MAP_DETAIL and 'workspace?.globeTextureUrl?.' in MAP_DETAIL


def test_map_library_renders_one_atlas_name_with_lettering_controls():
    assert 'class="map-layer-entry atlas-map-entry' in MAP_CATALOG
    assert 'data-map-atlas-variant' in MAP_CATALOG
    assert "view.variant === 'unlabelled' ? t('No labels') : t('Labelled')" in MAP_CATALOG
    assert "[data-map-atlas-variant], .layer-btn" in MAP_CATALOG
    assert "entries.length" in MAP_CATALOG


GLOBE = (ROOT / "web" / "globe.js").read_text(encoding="utf-8")


def _uncommented(source: str) -> str:
    """Assertions kept matching the comment explaining the rule asserted."""
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    return re.sub(r"//[^\n]*", "", source)


def test_globe_can_reuse_decoded_pixels_when_the_source_url_matches():
    """Identical sources can share their decode. Saved maps now request a
    separate globe texture to reconcile spherical edges and remove furniture.
    """
    globe = _uncommented(GLOBE)
    assert "updateTexture(imageUrl, source = null, frame = null, force = false)" in globe
    assert "new THREE.Texture(source)" in globe
    # An analytical sheet's frame crops the handed-over pixels to the plate;
    # the crop is a canvas texture, never a second fetch.
    assert "_cropToFrame(loaded, frame)" in globe
    assert "frameCropRect" in globe
    # Guarded: a half-loaded or stale element would wrap the previous map.
    assert "source.complete" in globe
    assert "source.naturalWidth > 0" in globe


def test_the_shared_element_is_matched_on_a_resolved_url():
    result = run_app_section('world-maps', """
      const calls=[],listeners=[];window.location={href:'http://localhost/dashboard/'};
      window.planetGlobe={updateTexture:(url,img,frame)=>calls.push([url,img.id,frame])};
      const img={id:'decoded',complete:true,naturalWidth:100,currentSrc:'http://localhost/maps/world.png',
        addEventListener:(...args)=>listeners.push(args[0])};
      section.updateGlobeTextureFrom(img,'/maps/world.png',{id:'frame'});return {calls,listeners};
    """)
    assert result == {'calls': [['/maps/world.png', 'decoded', {'id': 'frame'}]], 'listeners': []}
    # The globe also resolves relative URLs for its own shared-image consumer.
    globe = _uncommented(GLOBE)
    assert 'new URL(imageUrl, window.location.href).href' in globe
    assert 'source.currentSrc === imageUrl' not in globe


def test_an_already_decoded_image_is_handed_over_immediately():
    result = run_app_section('world-maps', """
      const calls=[],listeners=[];window.location={href:'http://localhost/'};
      window.planetGlobe={updateTexture:(url,img,frame)=>calls.push([url,img?.id??null,frame])};
      const img={id:'pending',complete:false,naturalWidth:0,currentSrc:'',
        addEventListener:(type,callback,options)=>listeners.push({type,callback,options})};
      section.updateGlobeTextureFrom(img,'/maps/next.png');const before=[...calls];
      listeners[0].callback();section.updateGlobeTextureFrom(null,'/maps/fallback.png');
      window.planetGlobe=null;section.updateGlobeTextureFrom(img,'/maps/ignored.png');
      return {calls,before,listeners:listeners.map(({type,options})=>({type,options}))};
    """)
    assert result == {'calls': [['/maps/next.png', 'pending', None], ['/maps/fallback.png', None, None]],
                      'before': [], 'listeners': [{'type': 'load', 'options': {'once': True}}]}


def test_the_dashboard_draws_a_scale_for_a_continuous_plate():
    """A scalar view has no classes, which is not a reason to show nothing.

    It used to fall through to a hand-maintained client-side legend table
    that had entries for three views, so annual temperature, seasonal range,
    aridity and drainage rendered with the legend element hidden entirely.
    """
    legend = _uncommented(MAP_LEGEND)
    branch = legend[legend.index("const continuousScale = view?.dynamic"):]
    branch = branch[:branch.index("if (view?.dynamic && view.dynamic.mode !== 'scalar')")]
    assert "view.dynamic.value_scale" in branch
    # And the relief sheet, which is not a dynamic view at all.
    assert "view?.value_scale" in branch
    assert "map-property-scale" in branch
    assert "scale.gradient" in branch
    assert "scaleDisplay(scale)" in branch
    assert "display.unit" in branch
    assert "scale.log ?" in branch, "a logarithmic ramp must say so"
    # The colours come from the server, which sampled the painter's colormap.
    assert "linear-gradient(90deg" in branch


def test_the_scale_ends_are_not_rounded_into_a_lie():
    """0.001 km2 printed as "0" is a value a log scale cannot hold."""
    legend = _uncommented(MAP_LEGEND)
    branch = legend[legend.index("const continuousScale = view?.dynamic"):]
    branch = branch[:branch.index("if (view?.dynamic && view.dynamic.mode !== 'scalar')")]
    assert "toPrecision(2)" in branch
    assert "Math.abs(amount) < 1" in branch


def test_the_class_and_property_legends_keep_their_controls():
    """Scalar legends must not erase class filtering or property variants."""
    legend = _uncommented(MAP_LEGEND)
    # Variants still get their property radios and their own ramp.
    variants = legend[legend.index("if (view?.dynamic?.mode === 'variants')"):]
    variants = variants[:variants.index("const continuousScale = view?.dynamic")]
    assert "data-map-variant" in variants
    assert "map-property-scale" in variants
    # Categories still get class checkboxes and context overlays.
    classes = legend[legend.index("if (view?.dynamic && view.dynamic.mode !== 'scalar')"):]
    classes = classes[:classes.index("MAP_LAYER_LEGENDS[")]
    assert "data-map-class" in classes
    assert "data-map-overlay" in classes
    assert 'data-map-filter-action="all"' in classes


def test_scenario_parameters_show_area_evidence_and_the_canonical_boundary():
    legend = _uncommented(MAP_LEGEND)
    variants = legend[legend.index("if (view?.dynamic?.mode === 'variants')"):]
    variants = variants[:variants.index("const continuousScale = view?.dynamic")]
    assert "map-scenario-evidence" in variants
    assert "selected.metrics" in variants
    assert "parameter.note" in variants
    assert "metric.signed" in variants


def test_visible_classes_can_be_collapsed_and_the_preference_is_remembered():
    legend = _uncommented(MAP_LEGEND)
    classes = legend[legend.index("if (view?.dynamic && view.dynamic.mode !== 'scalar')"):]
    classes = classes[:classes.index("MAP_LAYER_LEGENDS[")]
    assert 'data-map-filter-action="collapse"' in classes
    assert 'aria-controls="map-filter-class-options"' in classes
    assert 'aria-expanded="${!classesCollapsed}"' in classes
    assert "classesCollapsed ? t('Show classes') : t('Hide classes')" in classes
    assert "classesCollapsed ? 'is-collapsed' : ''" in classes

    catalog = _uncommented(MAP_CATALOG)
    assert "const MAP_CLASSES_COLLAPSE_KEY = 'cartovox.mapClassesCollapsed'" in catalog
    assert "setMapClassesCollapsed(!mapClassesAreCollapsed())" in catalog
    assert ".map-filter-options.is-collapsed { display: none; }" in (
        ROOT / "web" / "styles.css").read_text(encoding="utf-8")

    if NODE is None:
        pytest.skip("node is required for the map key preference")
    module = json.dumps(str(ROOT / "web" / "map-catalog.js"))
    result = _run_workspace(f"const catalog = require({module});" + """
        const values = new Map();
        const storage = {getItem: key => values.get(key), setItem: (key, val) => values.set(key, val)};
        const open = width => catalog.create({state: {mapClassesCollapsed: null},
          window: {innerWidth: width}, storage});
        const narrow = open(1440);
        const defaults = [narrow.mapClassesAreCollapsed(), open(2560).mapClassesAreCollapsed()];
        narrow.setMapClassesCollapsed(false);
        const restoredOpen = open(1440).mapClassesAreCollapsed();
        narrow.setMapClassesCollapsed(true);
        console.log(JSON.stringify([defaults, restoredOpen, open(2560).mapClassesAreCollapsed()]));
    """)
    assert result == [[True, False], False, True]


def test_filtering_keeps_the_current_map_opaque_over_the_dark_viewport():
    styles = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
    assert "#active-map-img.is-filtering { opacity: 1; cursor: progress; }" in styles
    assert "#active-map-img.is-filtering { opacity: .62; }" not in styles


def test_globe_texture_clears_sheet_turn_caption_and_key_even_without_detail():
    result = _run_workspace("""
        process.stdout.write(JSON.stringify(workspace.globeTextureUrl({
          originalUrl:'/api/worlds/a/file/relief.png?projection=equal-earth&caption=1&centre_lon=170&key=1&rev=abc&globe=0'
        })));
    """)
    assert result == '/api/worlds/a/file/relief.png?rev=abc&globe=1'


@pytest.mark.skipif(NODE is None, reason="node is required for browser policy")
def test_tiled_maps_zoom_deeper_than_saved_pictures():
    """A map the viewport tiles redraw stays sharp past 6x, and the HD
    region's 8x refinement needs that room to reach the screen; a saved
    picture keeps the sheet's limit."""
    result = _run_workspace("""
        const tiled = {resolution: {tiles: {revision: 'r'}}};
        const picture = {resolution: {mode: 'sheet_redraw'}};
        process.stdout.write(JSON.stringify({
          tiled: workspace.maxZoomFor(tiled),
          picture: workspace.maxZoomFor(picture),
          none: workspace.maxZoomFor(null),
          deep: workspace.zoomBy({zoom: 12, pan: {x: 0, y: 0}, factor: 4,
            maxZoom: workspace.maxZoomFor(tiled)}).zoom,
          // A land view Sharpen as I zoom redraws for the screen goes deep.
          sharpened: workspace.maxZoomFor(picture, null, true),
          sharpened_none: workspace.maxZoomFor(null, null, true),
        }));
    """)
    assert result == {"tiled": 64, "picture": 6, "none": 6, "deep": 48, "sharpened": 64,
                      "sharpened_none": 6}
    # Every gesture asks the view for its limit; switching to a picture
    # brings a deep camera back to the picture's limit about the same centre.
    assert MAP_INTERACTIONS.count("maxZoom: maxZoom()") == 4
    # A tiled map with towns to read zooms on to street scale
    # (map-town-plans.js, tests/test_map_town_plans_module.py).
    assert "workspace?.maxZoomFor?.(view, state.mapStreetZoom," in MAP_CATALOG
    assert "maxZoomFor?.(view, state.mapStreetZoom," in MAP_INTERACTIONS
    assert MAP_CATALOG.count("AtlasMapSharpen?.instance?.deepens?.(view)") == 1
    assert MAP_INTERACTIONS.count("AtlasMapSharpen?.instance?.deepens?.(view)") == 1
