"""Behavior-preserving illustrated Atlas browser extraction."""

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
    module = (WEB / "atlas-browser.js").as_posix()
    source = textwrap.dedent(f"""
        const atlas = require({json.dumps(module)});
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
def test_atlas_browser_lifecycle_registers_once_and_disposes_in_reverse_order():
    result = _run("""
      const changes = [], controls = new Map();
      const control = id => {
        if (!controls.has(id)) controls.set(id, {
          addEventListener(type) { changes.push(['add', id, type]); },
          removeEventListener(type) { changes.push(['remove', id, type]); },
        });
        return controls.get(id);
      };
      const fakeWindow = control('window');
      const controller = atlas.create({
        document: {getElementById: control}, window: fakeWindow, state: {},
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
        ['add', 'atlas-poster-paper', 'change'], ['add', 'atlas-poster-pages', 'change'],
        ['add','btn-atlas-rectangle','click'],['add','atlas-choose-rectangle','click'],
        ['add','atlas-generate-subject','change'],
        ['add','window','keydown'],
        ["add", "atlas-generate-form", "submit"],
        ["add", "atlas-generate-form", "change"],
        ["add", "atlas-zoom-in", "click"],
        ["add", "atlas-zoom-out", "click"],
        ["add", "atlas-zoom-fit", "click"],
        ["add", "atlas-zoom-actual", "click"],
        ["add", "atlas-collections", "click"],
        ["add", "atlas-collections", "keydown"],
        ["add", "atlas-pack-list", "click"],
        ["add", "atlas-viewport", "wheel"],
        ["add", "atlas-plate-scroll", "keydown"],
        ["add", "atlas-plate-scroll", "pointerdown"],
        ["add", "atlas-plate-scroll", "pointermove"],
        ["add", "atlas-plate-scroll", "pointerup"],
        ["add", "atlas-plate-scroll", "pointercancel"],
        ["add", "atlas-plate-scroll", "scroll"],
        ["add", "window", "resize"],
    ]
    assert result["removed"] == [
        ["remove", row[1], row[2]] for row in reversed(result["added"])
    ]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_deferred_and_missing_variant_cards_keep_honest_copy_and_escape_failures():
    result = _run("""
      const escapeHtml = value => String(value)
        .replaceAll('&', '&amp;').replaceAll('<', '&lt;')
        .replaceAll('>', '&gt;').replaceAll('"', '&quot;');
      const controller = atlas.create({document: {}, state: {}, escapeHtml});
      return {
        missing: controller.renderMissingVariantCard([
          {source_file:'world.png', variant:'named'},
          {source_file:'world.png', variant:'unlabelled'},
          {source_file:'region.png', variant:'named'},
        ]),
        deferred: controller.renderDeferredCard({
          deferred: [{title:'<bad>', deferred_reason:'need & memory'}],
          available_later: false,
          selection: {label_output:'unlabelled'},
          memory: {peak_gb: 3.2},
        }),
      };
    """)
    assert "1 plate has no clean lettering base" in result["missing"]
    assert "the world is not re-run" in (
        " ".join(result["missing"].split())
    )
    assert "&lt;bad&gt;" in result["deferred"]
    assert "need &amp; memory" in result["deferred"]
    assert 'value="unlabelled" selected' in result["deferred"]
    assert "Render at draft quality" in result["deferred"]


def test_app_commands_use_injected_controllers():
    from app_composition_probe import assert_app_commands
    assert_app_commands('world-exploration', 'atlasPlateBrowserDomain', [
        ('loadAtlasPlates', 'load', []),
        ('refreshAtlasLabels', 'refreshLabels', []),
        ('fitAtlasPlate', 'fit', []),
        ('setupAtlasViewer', 'init', []),
    ])


def test_atlas_browser_owns_saved_source_routes_and_generation_handoffs():
    source = (WEB / "atlas-browser.js").read_text(encoding="utf-8")
    for route in (
        "/plates", "/cartographer-packs", "/atlas/render-deferred",
        "/atlas/render-variants", "/city-plans/render",
    ):
        assert route in source
    assert "label_output: labelOutput" in source
    assert "missing_only: missingOnly" in source
    assert "refresh_labels: refreshLabels" in source
    assert source.count("pollGenerationLogs(result.world_id") == 2
    assert "pollGenerationLogs(jobId" in source
    assert "version !== loadVersion || state.activeWorldId !== worldId" in source


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_stale_sheets_offer_refresh_in_atlas_and_current_sheets_do_not():
    result = _run("""
      const controller = atlas.create({});
      return ['older', 'unknown', 'current', 'not_drawn'].map(status =>
        controller.renderFreshnessCard({status, can_refresh:true, message:'Names <changed>'}));
    """)
    assert 'id="btn-refresh-atlas-labels"' in result[0]
    assert 'Names &lt;changed&gt;' in result[0]
    assert 'id="btn-refresh-atlas-labels"' in result[1]
    assert result[2:] == ['', '']


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_server_owned_background_redraw_follows_one_current_job_without_posting():
    result = _run("""
      return (async () => {
        const node = () => ({style:{},dataset:{},classList:{add(){},remove(){}}});
        const elements = Object.fromEntries(['generationModal','generationProgressBar',
          'generationStepText','generationSubtitle','generationClock','generationLogTerminal',
          'btnViewGeneratedWorld'].map(key=>[key,node()]));
        let modalShows = 0, refreshes = 0, catalogs = 0;
        elements.generationModal.classList.remove = () => { modalShows++; };
        const polls = [], requests = [];
        const state = {activeWorldId:'current',isGenerating:false};
        const controller = atlas.create({document:{getElementById:()=>null},state,elements,
          fetch:async(url, options = {})=>{
            requests.push([url, options.method || 'GET']);
            return {ok:true,json:async()=>({plates:[]})};
          },
          refreshWorldData:async()=>{refreshes++;},
          loadMapCatalog:async()=>{catalogs++;},
          pollGenerationLogs:(id,options)=>polls.push([id, options])});
        await controller.refreshLabels({background:true, ownedWorldId:'stale'});
        await controller.refreshLabels({background:true, ownedWorldId:'current'});
        await controller.refreshLabels({background:true, ownedWorldId:'current'});
        const attached = state.activeJobId;
        await polls[0][1].onComplete();
        state.isGenerating = false;
        await controller.refreshLabels({background:true, ownedWorldId:'current'});
        state.activeWorldId = 'another';
        await polls[1][1].onComplete();
        return {attached, polls:polls.map(([id, options])=>[id,options.kind]),
                modalShows, refreshes, catalogs, requests};
      })();
    """)
    assert result["attached"] == "current"
    assert result["polls"] == [["current", "atlas_variants"]] * 2
    assert result["modalShows"] == 0
    assert result["refreshes"] == result["catalogs"] == 1
    assert all(method == "GET" for _url, method in result["requests"])


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_background_redraw_coalesces_further_name_saves_and_retries_latest_source():
    result = _run("""
      return (async () => {
        const node = () => ({style:{},dataset:{},classList:{add(){},remove(){}}});
        const elements = Object.fromEntries(['generationModal','generationProgressBar',
          'generationStepText','generationSubtitle','generationClock','generationLogTerminal',
          'btnViewGeneratedWorld'].map(key=>[key,node()]));
        let starts=0, modalShows=0;
        elements.generationModal.classList.remove=()=>{modalShows++;};
        const polls=[];
        const state={activeWorldId:'one',isGenerating:false};
        const controller=atlas.create({document:{getElementById:()=>null},state,elements,
          fetch:async()=>{starts++;return {ok:true,json:async()=>({world_id:'one'})};},
          pollGenerationLogs:(id,options)=>polls.push(options)});
        await controller.refreshLabels({background:true});
        await controller.refreshLabels({background:true});
        await controller.refreshLabels({background:true});
        const firstStarts=starts;
        state.isGenerating=false; // the poller reaches a terminal state
        await polls[0].onFailure(); // source changed during the first drawing
        const afterFailure=starts;
        await controller.refreshLabels({background:true});
        state.isGenerating=false;
        await polls[1].onCancel(); // an explicit stop does not restart itself
        return {firstStarts,afterFailure,starts,modalShows};
      })();
    """)
    assert result == {'firstStarts': 1, 'afterFailure': 2, 'starts': 2, 'modalShows': 0}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_name_saved_during_a_redraw_is_redrawn_after_it_completes():
    result = _run("""
      return (async () => {
        const node = () => ({style:{},dataset:{},classList:{add(){},remove(){}}});
        const elements = Object.fromEntries(['generationModal','generationProgressBar',
          'generationStepText','generationSubtitle','generationClock','generationLogTerminal',
          'btnViewGeneratedWorld'].map(key=>[key,node()]));
        let starts=0;
        const polls=[];
        const state={activeWorldId:'one',isGenerating:false};
        const controller=atlas.create({document:{getElementById:()=>null},state,elements,
          fetch:async()=>{starts++;return {ok:true,json:async()=>({world_id:'one'})};},
          pollGenerationLogs:(id,options)=>polls.push(options)});
        await controller.refreshLabels({background:true});
        await controller.refreshLabels({background:true}); // saved during the first
        // The runner calls onComplete while it still holds the drawing and
        // lets go as soon as the hook yields (generation-runner.js).
        const finished=polls[0].onComplete();
        state.isGenerating=false;
        await finished;
        return {starts, polls: polls.length};
      })();
    """)
    assert result == {'starts': 2, 'polls': 2}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_fit_fills_the_stage_and_enlarges_a_small_plate_up_to_the_zoom_cap():
    """Fit stopped at 100%, so a small plate floated as a stamp in a dark
    stage (DESIGN-REVIEW.md finding 5). It now fills the stage, enlarging up
    to the 3x the zoom buttons allow, and refits when the stage resizes."""
    result = _run("""
      const nodes = new Map(), observed = [];
      const node = id => {
        if (!nodes.has(id)) nodes.set(id, {
          id, style: {}, dataset: {}, textContent: '', classList: { contains: () => true,
            toggle() {}, remove() {}, add() {} },
          addEventListener() {}, removeEventListener() {},
        });
        return nodes.get(id);
      };
      const viewport = node('atlas-viewport');
      viewport.clientWidth = 1032; viewport.clientHeight = 832;  // a 1000 x 800 stage
      class Observer {
        constructor(callback) { this.callback = callback; observed.push(this); }
        observe() {} disconnect() { this.gone = true; }
      }
      const controller = atlas.create({
        document: { getElementById: node, querySelectorAll: () => [] },
        window: { addEventListener() {}, removeEventListener() {},
                  ResizeObserver: Observer },
        state: {},
      });
      controller.init();
      const image = node('atlas-plate-img');
      const fitted = (w, h) => {
        controller.show('/plate.png', 'Plate', 'world');
        image.naturalWidth = w; image.naturalHeight = h; image.onload();
        return [image.style.width, node('atlas-zoom-label').textContent];
      };
      const small = fitted(200, 100), wide = fitted(400, 100), large = fitted(4000, 2000);
      viewport.clientWidth = 532;
      observed[0].callback();
      const narrowed = image.style.width;
      controller.dispose();
      return { small, wide, large, narrowed, disconnected: observed[0].gone === true };
    """)
    # The readout is the zoom itself; "Fit" is the button beside it.
    assert result["small"] == ["600px", "300%"]     # capped at 3x
    assert result["wide"] == ["1000px", "250%"]     # fills the width
    assert result["large"] == ["1000px", "25%"]     # still shrinks to fit
    assert result["narrowed"] == "500px"            # follows the stage
    assert result["disconnected"] is True


def test_the_atlas_leads_with_its_sheets_and_counts_styles_from_data():
    """Design audit, October 2026: the reading desks used to open the column
    before the plates, and the style heading said "seven" over eight."""
    index = (WEB / "index.html").read_text(encoding="utf-8")
    atlas = index[index.index('<section id="tab-atlas"'):index.index('<section id="tab-travel"')]
    assert atlas.index('id="atlas-sheet-bar"') < atlas.index('id="atlas-plate-list"') \
        < atlas.index('id="atlas-style-list"') < atlas.index('id="atlas-pack-list"')
    assert "seven" not in atlas.lower()
    # One lettering switch, in the plate's head, for every sheet.
    head = atlas[atlas.index('class="atlas-stage"'):]
    assert 'data-atlas-lettering="named"' in head and 'data-atlas-lettering="unlabelled"' in head
    source = (WEB / "atlas-browser.js").read_text(encoding="utf-8")
    assert "atlas-variant-toggle" not in source
    # The thumbnails show how many styles there are; the note only speaks
    # when there are none (the cut-explanations pass, October 2026).
    assert "No style renders were drawn for this world." in source
    assert "style.title || style.key" in source


def test_every_reading_desk_says_plainly_what_it_is_for():
    from world.cartographer_packs import PACKS
    assert all(pack.get("subtitle") for pack in PACKS)
    by_id = {pack["id"]: pack["subtitle"] for pack in PACKS}
    assert by_id["royal_surveyor"] == "Physical geography"
    assert by_id["bluewater_navigator"] == "Maritime routes"


_FIRST_VIEW = """
  return (async () => {
    // Only what loadAtlasPlates touches: lists keep their markup, and a
    // list's thumbnails are read back from it.
    const PLATES = __PLATES__;
    const nodes = new Map();
    const thumbs = html => Array.from(String(html).matchAll(
      /data-url="([^"]*)" data-title="([^"]*)"(?: data-kind="([^"]*)")?(?: data-atlas-sheet-open="([^"]*)")?/g))
      .map(([, url, title, kind, open]) => ({ dataset: { url, title, kind, atlasSheetOpen: open },
        classList: { add() {}, remove() {} }, addEventListener() {}, removeEventListener() {} }));
    const node = id => {
      if (!nodes.has(id)) nodes.set(id, {
        id, style: {}, dataset: {}, textContent: '', innerHTML: '', hidden: false,
        classList: { contains: () => id === 'tab-atlas', toggle() {}, remove() {}, add() {} },
        addEventListener() {}, removeEventListener() {}, setAttribute() {}, getAttribute() {},
        querySelector: () => null,
        querySelectorAll(selector) {
          return /atlas-thumb|sheet-open/.test(selector) ? thumbs(this.innerHTML) : [];
        },
      });
      return nodes.get(id);
    };
    const state = { activeWorldId: 'w', pendingAtlasPlate: null };
    const answer = body => ({ ok: true, json: async () => body });
    let readRegion = () => answer({ plates: [] });
    const controller = atlas.create({
      document: { getElementById: node, querySelectorAll: () => [] },
      window: {}, state,
      fetch: async url => url.includes('/region-atlas?') ? readRegion()
        : answer(url.endsWith('/plates') ? PLATES : { packs: [] }),
    });
    const title = () => node('atlas-plate-title').textContent;
    const out = {};
    await controller.load();
    out.opened = [title(), node('atlas-plate-kind').textContent];
    __SCRIPT__
    return out;
  })();
"""


def _first_view(plates, styles, script=""):
    body = json.dumps({"plates": plates, "styles": styles})
    return _run(_FIRST_VIEW.replace("__PLATES__", body).replace("__SCRIPT__", script))


def _plate(file, kind, title):
    return {"file": file, "url": f"/api/worlds/w/file/plates/{file}", "kind": kind,
            "title": title, "variant": "named"}


_STYLES = [{"key": "ink", "title": "Black & white print", "url": "/api/worlds/w/styles/ink"},
           {"key": "tolkien", "title": "Tolkien sepia", "url": "/api/worlds/w/styles/tolkien"}]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_atlas_opens_on_its_most_important_sheet():
    """Re-audit 2, #14: a Quick world opened on "Taimotu — city plan" because
    the city plans are listed first. The world leads, then a continent, a
    region, and a town's plan last."""
    plates = [_plate("city_a.png", "city", "Taimotu — city plan"),
              _plate("region_b.png", "region", "Garjarl"),
              _plate("continent_c.png", "continent", "Aopara"),
              _plate("world.png", "world", "Illustrated world")]
    assert _first_view(plates, _STYLES)["opened"] == ["Illustrated world", "World"]
    assert _first_view(plates[:3], _STYLES)["opened"] == ["Aopara", "Continent"]
    assert _first_view(plates[:2], _STYLES)["opened"] == ["Garjarl", "Region"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_while_the_plates_draw_the_atlas_shows_the_whole_world_not_a_town():
    """Only city plans drawn yet (the atlas is still drawing): the whole
    world leads, in its most atlas-like map style, not a town's plan."""
    cities = [_plate("city_a.png", "city", "Taimotu — city plan")]
    assert _first_view(cities, _STYLES)["opened"] == ["Tolkien sepia", "Map style"]
    assert _first_view([], _STYLES)["opened"] == ["Tolkien sepia", "Map style"]
    # No style drawn either (a Quick world draws its styles with the atlas):
    # the World map's own picture, never a town.
    assert _first_view(cities, [])["opened"] == ["World map", "World map"]
    assert _first_view([], [])["opened"] == ["World map", "World map"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("available,styles,expected", [
    (True, _STYLES, "/region-plate.png"),
    (True, [], "/region-plate.png"),
    (False, _STYLES, "/api/worlds/w/styles/tolkien"),
    (False, [], "/api/worlds/w/file/01_relief.png?caption=0"),
])
def test_built_region_waits_for_its_plate_before_showing_atlas_fallback(
        available, styles, expected):
    result = _first_view([], styles, """
      const writes = [];
      let requested, complete;
      const regionRequested = new Promise(resolve => requested = resolve);
      const waiting = new Promise(resolve => complete = resolve);
      readRegion = () => { requested(); return waiting; };
      state.activeWorldData = { id:'w', region_world:{ built:true, region:'here' } };
      const list = node('atlas-region-plate-list');
      const plateNode = { dataset:{ url:'/region-plate.png', title:'Region plate' },
        classList:{ add() {} } };
      list.querySelector = selector =>
        selector === '[data-region-plate]' && list.innerHTML.includes('/region-plate.png')
          ? plateNode : null;
      Object.defineProperty(node('atlas-plate-img'), 'src', {
        set(value) { writes.push(value); },
      });
      const load = controller.load();
      await regionRequested;
      out.beforeRegion = writes.slice();
      complete(answer({ plates: __REGION_PLATES__ }));
      await load;
      out.afterRegion = writes;
    """.replace("__REGION_PLATES__", json.dumps([
        {"id": "relief", "kind": "region", "url": "/region-plate.png",
         "title": "Region plate", "thumb_url": "/region-thumb.png"},
    ] if available else [])))
    assert result["beforeRegion"] == []
    assert result["afterRegion"] == [expected]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_sheet_the_reader_opened_stays_when_the_list_is_read_again():
    plates = [_plate("city_a.png", "city", "Taimotu — city plan"),
              _plate("world.png", "world", "Illustrated world")]
    result = _first_view(plates, _STYLES, """
      const list = node('atlas-plate-list');
      const handlers = [];
      list.addEventListener = (type, handler) => handlers.push(handler);
      await controller.load();
      const open = { dataset: { atlasSheetOpen: 'city_a.png' } };
      handlers.at(-1)({ target: { closest: () => open } });
      await controller.load();
      out.reread = title();
    """)
    assert result["opened"] == ["Illustrated world", "World"]
    assert result["reread"] == "Taimotu — city plan"
