"""Behaviour contracts for the map gallery frontend module."""

from app_composition_probe import run_app_sections


import json
from pathlib import Path
import shutil
import subprocess
import textwrap

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run(script):
    module = (WEB / "gallery.js").as_posix()
    source = textwrap.dedent(f"""
        const gallery = require({json.dumps(module)});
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


FAKE_DOM = """
  const listeners = [];
  const nodes = new Map();
  const control = (id, extra = {}) => ({
    id, value: extra.value ?? '', innerHTML: '', textContent: '', href: '', src: '', alt: '',
    open: false, classes: new Set(),
    classList: {
      toggle(name, force) { if (force) this.owner.classes.add(name); else this.owner.classes.delete(name); },
    },
    showModal() { this.open = true; },
    close() { this.open = false; listeners.filter(row => row.id === id && row.type === 'close').forEach(row => row.handler({})); },
    addEventListener(type, handler) { listeners.push({ id, type, handler }); },
    removeEventListener(type, handler) {
      const at = listeners.findIndex(row => row.id === id && row.type === type && row.handler === handler);
      if (at >= 0) listeners.splice(at, 1);
    },
  });
  const ids = ['btn-open-gallery', 'btn-gallery-back', 'btn-gallery-refresh', 'gallery-world', 'gallery-kind',
    'gallery-lettering', 'gallery-sort', 'gallery-count', 'gallery-status', 'gallery-grid', 'gallery-lightbox',
    'gallery-lightbox-img', 'gallery-lightbox-title', 'gallery-lightbox-meta', 'gallery-lightbox-full',
    'btn-gallery-open-atlas', 'btn-gallery-open-world', 'btn-gallery-close'];
  ids.forEach(id => { const node = control(id); node.classList.owner = node; nodes.set(id, node); });
  const doc = { getElementById: id => nodes.get(id) || null };
  const item = (world_id, world_name, kind, title, variant, file, drawn_at, stale = null) => ({
    world_id, world_name, seed: 7, revision: 'r0001', kind, title, variant, file,
    sheet: world_id + ':' + kind + ':' + file,
    url: '/api/worlds/' + world_id + '/file/plates/' + file,
    preview_url: '/api/worlds/' + world_id + '/plate-preview/plates/' + file,
    drawn_at, stale,
  });
  const payload = {
    schema_version: 1,
    worlds: [{ id: 'w1', name: 'Hanahara', item_count: 3 }, { id: 'w2', name: 'Vesper', item_count: 2 }],
    items: [
      item('w2', 'Vesper', 'world', 'Illustrated world', 'named', '00-world.png', 500),
      item('w1', 'Hanahara', 'world', 'Illustrated world', 'named', '00-world.png', 400,
        { revision: 'r0002', kind: 'sculpt', reason: 'the terrain was edited', label: 'Terrain sculpt' }),
      item('w1', 'Hanahara', 'world', 'Illustrated world', 'unlabelled', '00-world-unlabelled.png', 400),
      item('w1', 'Hanahara', 'continent', 'Karesato', 'named', '01-karesato.png', 300),
      item('w2', 'Vesper', 'style', 'Ink style', 'named', 'style_ink.png', 200),
    ],
    counts: { worlds: 2, items: 5, by_kind: { world: 3, continent: 1, style: 1 } },
    kinds: ['world', 'continent', 'region', 'city', 'style'],
  };
  const requests = [];
  const fetchImpl = async url => { requests.push(url); return { ok: true, json: async () => payload }; };
  const opened = [];
  const switched = [];
  const state = {};
  const fire = (id, type, event = {}) => listeners.filter(row => row.id === id && row.type === type)
    .forEach(row => row.handler(event));
  const domain = gallery.create({
    document: doc, state, fetch: fetchImpl,
    escapeHtml: value => String(value ?? '').replace(/[&<>"']/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[ch]),
    openWorld: async (worldId, options) => { opened.push({ worldId, options: options || null }); },
    switchTab: tabId => switched.push(tabId),
    formatDate: seconds => 'day ' + seconds,
  });
  domain.init();
"""


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_loading_opens_one_shelf_per_world_with_filters_populated():
    result = _run(FAKE_DOM + """
      return domain.load().then(() => {
        const html = nodes.get('gallery-grid').innerHTML;
        return {
          requests,
          shelves: (html.match(/<section class="gallery-shelf"/g) || []).length,
          cards: (html.match(/<article class="gallery-card/g) || []).length,
          heroes: (html.match(/gallery-card gallery-hero/g) || []).length,
          first: html.indexOf('Vesper') < html.indexOf('Hanahara'),
          twin: html.includes('00-world-unlabelled'),
          count: nodes.get('gallery-count').textContent,
          worldOptions: (nodes.get('gallery-world').innerHTML.match(/<option/g) || []).length,
          kindOptions: nodes.get('gallery-kind').innerHTML,
          stale: html.includes('Before the terrain was edited'),
          lazy: (html.match(/loading="lazy"/g) || []).length,
          status: nodes.get('gallery-status').textContent,
          visible: domain.visible().map(row => row.world_id + ':' + row.file),
        };
      });
    """)
    assert result["requests"] == ["/api/gallery"]
    # Vesper (drawn last) first: its world sheet, then its style render;
    # Hanahara's named world sheet speaks for its unlabelled twin.
    assert result["shelves"] == 2 and result["heroes"] == 2 and result["cards"] == 4
    assert result["first"] is True and result["twin"] is False
    assert result["visible"] == ["w2:00-world.png", "w2:style_ink.png", "w1:00-world.png", "w1:01-karesato.png"]
    assert result["count"] == "5 sheets across 2 worlds"
    assert result["worldOptions"] == 3
    assert "World sheets (3)" in result["kindOptions"]
    assert "Regional sheets" not in result["kindOptions"], "empty kinds are not offered"
    assert result["stale"] is True
    assert result["lazy"] == 4, "every thumbnail is lazy"
    assert result["status"] == ""


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_filters_narrow_the_wall_and_say_how_many_remain():
    result = _run(FAKE_DOM + """
      return domain.load().then(() => {
        nodes.get('gallery-world').value = 'w1';
        fire('gallery-world', 'change', { target: { value: 'w1' } });
        const byWorld = domain.visible().map(row => row.file);
        nodes.get('gallery-lettering').value = 'unlabelled';
        fire('gallery-lettering', 'change', { target: { value: 'unlabelled' } });
        const byLettering = domain.visible().map(row => row.file);
        const count = nodes.get('gallery-count').textContent;
        nodes.get('gallery-kind').value = 'style';
        fire('gallery-kind', 'change', { target: { value: 'style' } });
        const empty = nodes.get('gallery-grid').innerHTML;
        return { byWorld, byLettering, count, empty };
      });
    """)
    assert result["byWorld"] == ["00-world.png", "00-world-unlabelled.png", "01-karesato.png"]
    assert result["byLettering"] == ["00-world-unlabelled.png"]
    assert result["count"] == "1 of 5 sheets"
    assert "Nothing matches these filters" in result["empty"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_card_opens_the_lightbox_and_the_lightbox_leads_into_the_atlas():
    result = _run(FAKE_DOM + """
      return domain.load().then(async () => {
        fire('gallery-grid', 'click', { target: { closest: selector => selector === '[data-gallery-open]'
          ? { dataset: { galleryOpen: '2' } } : null } });
        const lightbox = nodes.get('gallery-lightbox');
        const shown = {
          open: lightbox.open,
          title: nodes.get('gallery-lightbox-title').textContent,
          meta: nodes.get('gallery-lightbox-meta').textContent,
          image: nodes.get('gallery-lightbox-img').src,
          full: nodes.get('gallery-lightbox-full').href,
        };
        fire('btn-gallery-open-atlas', 'click');
        await new Promise(done => setTimeout(done, 0));
        return { shown, pending: state.pendingAtlasPlate, opened, switched, closed: !lightbox.open,
                 current: domain.current() };
      });
    """)
    assert result["shown"]["open"] is True
    assert result["shown"]["title"] == "Illustrated world"
    assert "Hanahara · world sheet · named · drawn day 400 · before the terrain was edited" == result["shown"]["meta"]
    assert result["shown"]["image"].endswith("/plate-preview/plates/00-world.png?w=720")
    assert result["shown"]["full"] == "/api/worlds/w1/file/plates/00-world.png"
    assert result["pending"] == {"worldId": "w1", "url": "/api/worlds/w1/file/plates/00-world.png"}
    assert result["opened"] == [{"worldId": "w1", "options": {"restoreTab": False}}]
    assert result["switched"] == ["atlas"]
    assert result["closed"] is True and result["current"] is None


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_library_button_and_back_button_switch_views():
    result = _run(FAKE_DOM + """
      fire('btn-open-gallery', 'click');
      fire('btn-gallery-back', 'click');
      return { switched };
    """)
    assert result["switched"] == ["gallery", "archive"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_an_empty_library_explains_where_sheets_come_from():
    result = _run(FAKE_DOM + """
      payload.items = []; payload.worlds = []; payload.counts = { worlds: 0, items: 0, by_kind: {} };
      return domain.load().then(() => nodes.get('gallery-grid').innerHTML);
    """)
    assert "No drawn sheets yet" in result


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_twenty_city_plans_are_one_card_that_says_twenty():
    result = _run(FAKE_DOM + """
      for (let n = 0; n < 20; n += 1) {
        payload.items.push(item('w2', 'Vesper', 'city', 'Town ' + n, 'named', 'city_' + n + '.png', 100 + n));
      }
      return domain.load().then(() => {
        const html = nodes.get('gallery-grid').innerHTML;
        const cities = (html.match(/data-kind="city"/g) || []).length;
        const seeAll = html.includes('See all 20') && html.includes('best of 20');
        fire('gallery-grid', 'click', { target: { closest: selector => selector === '[data-gallery-shelf]'
          ? { dataset: { galleryShelf: 'w2', galleryShelfKind: 'city' } } : null } });
        return { cities, seeAll, after: domain.visible().length, filters: domain.filters(),
                 world: nodes.get('gallery-world').value, kind: nodes.get('gallery-kind').value };
      });
    """)
    assert result["cities"] == 1 and result["seeAll"] is True
    assert result["after"] == 20, "See all opens the flat wall of that world's city plans"
    assert result["filters"]["world"] == "w2" and result["filters"]["kind"] == "city"
    assert result["world"] == "w2" and result["kind"] == "city"


def test_the_best_sheet_speaks_for_a_world():
    result = _run("""
      const rows = [
        { world_id: 'a', world_name: 'A', kind: 'city', variant: 'named', file: 'c.png', title: 'C', drawn_at: 9 },
        { world_id: 'a', world_name: 'A', kind: 'region', variant: 'named', file: 'r.png', title: 'R', drawn_at: 5 },
        { world_id: 'a', world_name: 'A', kind: 'world', variant: 'unlabelled', file: '00-world-unlabelled.png', title: 'W', drawn_at: 2 },
        { world_id: 'a', world_name: 'A', kind: 'world', variant: 'named', file: '00-world.png', title: 'W', drawn_at: 2 },
        { world_id: 'b', world_name: 'B', kind: 'world', variant: 'named', file: 'old.png', title: 'Old', drawn_at: 1, stale: { reason: 'x' } },
        { world_id: 'b', world_name: 'B', kind: 'world', variant: 'named', file: 'new.png', title: 'New', drawn_at: 3 },
      ];
      return gallery.shelves(rows).map(row => ({ world: row.world_id, best: row.best.file, count: row.count,
        kinds: row.kinds.map(kind => kind.kind + ':' + kind.best.file + ':' + kind.count) }));
    """)
    # A world sheet over a newer city plan, named over its twin, fresh over stale.
    assert result == [
        {"world": "a", "best": "00-world.png", "count": 4, "kinds": ["region:r.png:1", "city:c.png:1"]},
        {"world": "b", "best": "new.png", "count": 2, "kinds": ["world:old.png:2"]},
    ]


def test_the_pure_filter_and_sort_helpers():
    result = _run("""
      const rows = [
        { world_id: 'a', kind: 'world', variant: 'named', title: 'B', world_name: 'Z', drawn_at: 1 },
        { world_id: 'a', kind: 'world', variant: 'unlabelled', title: 'A', world_name: 'Z', drawn_at: 3 },
        { world_id: 'b', kind: 'style', variant: 'named', title: 'C', world_name: 'Y', drawn_at: 2 },
      ];
      return {
        world: gallery.filterItems(rows, { world: 'a' }).map(r => r.title),
        unlabelled: gallery.filterItems(rows, { lettering: 'unlabelled' }).map(r => r.title),
        newest: gallery.sortItems(rows, 'newest').map(r => r.title),
        byWorld: gallery.sortItems(rows, 'world').map(r => r.title),
        byTitle: gallery.sortItems(rows, 'title').map(r => r.title),
      };
    """)
    assert result == {
        "world": ["B", "A"], "unlabelled": ["A"], "newest": ["A", "C", "B"],
        "byWorld": ["C", "A", "B"], "byTitle": ["A", "B", "C"],
    }


def test_the_atlas_tab_honours_a_requested_sheet_once():
    result = run_app_sections({'library': 'library', 'shell': 'shell'}, """
      const calls=[];let gallery,navigation;global.localStorage={};
      window.AtlasGallery={create:options=>{gallery=options;return {load:()=>calls.push('gallery')};}};
      services.galleryDomain=library.composeGalleryDomain();
      window.AtlasWorkspaceNavigation={create:options=>{navigation=options;return {};}};
      shell.composeWorkspaceNavigationDomain();navigation.loadGallery();
      const list={innerHTML:'',querySelectorAll:()=>[],querySelector:()=>null,addEventListener(){},removeEventListener(){}};
      const image={src:'',dataset:{}};document.getElementById=id=>id==='atlas-plate-list'?list:id==='atlas-plate-img'?image:null;
      document.querySelectorAll=()=>[];
      const browser=webModule('atlas-browser.js').create({document,state,logError:(...args)=>{throw Error(args.join(' '));},
        fetch:async()=>({ok:true,json:async()=>({plates:[
          {file:'first.png',title:'First',kind:'world',url:'/first',variant:'named'},
          {file:'second.png',title:'Second',kind:'world',url:'/second',variant:'named'}]})})});
      state.activeWorldId='saved';state.pendingAtlasPlate={worldId:'saved',url:'/second'};
      await browser.load();const first={src:image.src,sketch:image.dataset.sketchPlate,pending:state.pendingAtlasPlate};
      await browser.load();const again={src:image.src,sketch:image.dataset.sketchPlate};
      state.pendingAtlasPlate={worldId:'other',url:'/second'};await browser.load();
      const wrong={src:image.src,pending:state.pendingAtlasPlate};state.activeWorldId='other';await browser.load();
      return {calls,first,again,wrong,last:{src:image.src,pending:state.pendingAtlasPlate},state:gallery.state===state};
    """)
    assert result == {'calls': ['gallery'], 'first': {'src': '/second', 'sketch': 'second.png', 'pending': None},
                      'again': {'src': '/first', 'sketch': 'first.png'},
                      'wrong': {'src': '/first', 'pending': {'worldId': 'other', 'url': '/second'}},
                      'last': {'src': '/second', 'pending': None}, 'state': True}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_disc_worlds_own_map_leads_its_shelf_and_opens_as_the_world():
    """A disc, region or flat world's own map (world/gallery.py) speaks for
    its world over any plate, is titled in the reader's language, says no
    lettering, and its lightbox offers the world rather than an Atlas plate."""
    result = _run(FAKE_DOM + """
      payload.items.unshift({ world_id: 'w3', world_name: 'Disc', seed: 1, revision: 'r1', kind: 'world',
        own_map: true, title: 'Whole map', i18n: { title: { key: 'Whole map' } }, variant: 'named',
        file: 'whole-map', sheet: 'w3:map:whole', world_shape: 'disc', drawn_at: 50,
        url: '/api/worlds/w3/title-picture?size=1600', preview_url: '/api/worlds/w3/region-world/picture' });
      payload.items.push(item('w3', 'Disc', 'city', 'Harbour', 'named', 'harbour.png', 900));
      return domain.load().then(() => {
        const disc = gallery.shelves(payload.items).find(row => row.world_id === 'w3');
        const html = nodes.get('gallery-grid').innerHTML;
        const index = domain.visible().findIndex(row => row.own_map);
        domain.openLightbox(index);
        return { best: disc.best.file, html, atlasHidden: nodes.get('btn-gallery-open-atlas').hidden,
                 meta: nodes.get('gallery-lightbox-meta').textContent };
      });
    """)
    assert result["best"] == "whole-map"
    assert 'data-world-shape="disc"' in result["html"] and "Whole map" in result["html"]
    assert result["atlasHidden"] is True
    assert "named" not in result["meta"]
