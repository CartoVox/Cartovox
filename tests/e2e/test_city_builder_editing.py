"""City catch-up batch 2 in the city builder: a lake painted, picked and changed (lava,
sand, depth), moved and copied with Alt and kept through a save; a river drawn across a
town that its streets bridge; the measure held to a street; copy, paste and duplicate of
a square with Alt+drag; and the layout of a great house switched from its Inspector."""
import pytest

from clipped_text import format_rows, scan
from test_city_builder_flow import BUILDER, status, tiles_settled
from test_city_builder_tools import generate, open_builder, view_box

pytestmark = pytest.mark.e2e

INTENT = f'{BUILDER}.editor.intent'
SELECTED = f'{BUILDER}.editor.selection'


def screen(page, point):
    """Page coordinates of a city point."""
    return page.evaluate(f"""(p)=>{{const b={BUILDER},r=b.view.host.getBoundingClientRect(),s=b.view.toScreen(p);
      return [r.left+s[0],r.top+s[1]];}}""", point)


def idle(page):
    page.wait_for_function(f'!{BUILDER}.editor.busy', timeout=120000)
    tiles_settled(page)


def labels(page):
    return page.evaluate(f'{BUILDER}.history.list().map(e=>e.label)')


@pytest.mark.viewports('desktop', reason='drawing on the map')
def test_a_painted_lake_is_picked_changed_copied_and_saved(atlas_page, tmp_path):
    page = open_builder(atlas_page)
    generate(page, 3000)
    box, cx, cy = view_box(page)
    page.locator('body').press('k')
    page.wait_for_function(f"{BUILDER}.editor.tool==='lake'")
    options = page.locator('#city-tool-options')
    assert options.get_by_role('button', name='Lava', exact=True).is_visible()

    # A click on open ground drops a round lake, picked at once with its panel.
    # Low on the sheet's west side, clear of the lake's panel at its top.
    spot = (box['x'] + 220, min(box['y'] + box['height'], page.viewport_size['height']) - 200)
    page.mouse.click(*spot)
    page.wait_for_function(f'{INTENT}.terrainEdits.length===1')
    lake = page.evaluate(f'{INTENT}.terrainEdits[0]')
    assert lake['op'] == 'water' and lake['kind'] == 'lake' and len(lake['polygon']) >= 12
    page.wait_for_function(f"{SELECTED}?.id==='{lake['id']}'")
    panel = page.locator('#city-object-panel')
    panel.wait_for()
    for name in ('Duplicate this lake (Ctrl+D)', 'Delete this lake (Delete)'):
        assert panel.get_by_role('button', name=name).count() == 1, name

    # Lava, sand banks and a deeper bed: one terrain edit each, on the ground at once.
    panel.get_by_role('button', name='Lava', exact=True).click()
    page.wait_for_function(f"{INTENT}.terrainEdits[0].liquid==='lava'")
    page.wait_for_function(f"{BUILDER}.state.doc.terrainFiles.water.bodies.some(b=>b.id==='{lake['id']}'&&b.liquid==='lava')")
    panel.get_by_role('checkbox', name='Sand banks').check()
    page.wait_for_function(f'{INTENT}.terrainEdits[0].sand===true')
    depth = panel.get_by_role('slider', name='Maximum depth')
    depth.evaluate("el=>{el.value='10';el.dispatchEvent(new Event('input',{bubbles:true}));el.dispatchEvent(new Event('change',{bubbles:true}));}")
    page.wait_for_function(f'{INTENT}.terrainEdits[0].depth_m===10')
    idle(page)
    assert scan(page) == [], format_rows(scan(page))
    page.screenshot(path=str(tmp_path / 'lava-lake.png'))

    # Dragged with the Lake tool still in hand, it moves; with Alt, a copy goes and it stays.
    centre = page.evaluate(f"""(()=>{{const p={INTENT}.terrainEdits[0].polygon;
      return [p.reduce((s,q)=>s+q[0],0)/p.length,p.reduce((s,q)=>s+q[1],0)/p.length];}})()""")
    sx, sy = screen(page, centre)
    page.mouse.move(sx, sy)
    page.mouse.down()
    page.mouse.move(sx + 60, sy + 30, steps=8)
    page.mouse.up()
    page.wait_for_function(f"{INTENT}.terrainEdits[0].polygon[0][0]!=={lake['polygon'][0][0]}")
    moved = page.evaluate(f'{INTENT}.terrainEdits[0]')
    idle(page)
    page.keyboard.down('Alt')
    page.mouse.move(sx + 60, sy + 30)
    page.mouse.down()
    page.mouse.move(sx + 160, sy + 40, steps=8)
    page.mouse.up()
    page.keyboard.up('Alt')
    page.wait_for_function(f'{INTENT}.terrainEdits.length===2')
    copy = page.evaluate(f'{INTENT}.terrainEdits[1]')
    assert page.evaluate(f'{INTENT}.terrainEdits[0]') == moved
    assert copy['liquid'] == 'lava' and copy['sand'] is True and copy['depth_m'] == 10
    idle(page)

    # Undo takes the copy away; redo brings it back.
    page.keyboard.press('Escape')
    page.keyboard.press('Control+z')
    page.wait_for_function(f'{INTENT}.terrainEdits.length===1')
    page.keyboard.press('Control+Shift+z')
    page.wait_for_function(f'{INTENT}.terrainEdits.length===2')
    idle(page)

    # Saved and opened again: the lava lake and its copy come back as drawn.
    if page.locator('#city-settings-panel').is_hidden():
        page.locator('#city-settings-toggle').click()
    page.locator('#city-save').click()
    status(page, 'Saved ')
    city_id = page.evaluate(f'{BUILDER}.state.doc.header.id')
    edits = page.evaluate(f'{INTENT}.terrainEdits')
    base = atlas_page.server.url.rstrip('/')
    page.goto(f'{base}/city-builder.html?city={city_id}')
    status(page, 'Opened ')
    assert page.evaluate(f'{INTENT}.terrainEdits') == edits
    assert page.evaluate(f"{BUILDER}.state.doc.terrainFiles.water.bodies.filter(b=>b.liquid==='lava').length") == 2


@pytest.mark.viewports('desktop', reason='drawing on the map')
def test_a_river_drawn_across_the_town_is_bridged_and_built_round(atlas_page, tmp_path):
    page = open_builder(atlas_page)
    generate(page, 3000)
    box, cx, cy = view_box(page)
    page.locator('body').press('r')
    page.wait_for_function(f"{BUILDER}.editor.tool==='river'")
    for x, y in ((cx - 20, box['y'] + 20), (cx + 15, cy - 60), (cx - 10, cy + 80), (cx + 5, box['y'] + box['height'] - 20)):
        page.mouse.click(x, y)
    page.keyboard.press('Enter')
    page.wait_for_function(f"{INTENT}.terrainEdits.some(e=>e.op==='river')")
    assert labels(page)[-1] == 'Draw a river'
    idle(page)
    found = page.evaluate(f"""async()=>{{
      const b={BUILDER},d=b.state.doc;
      const m=await import('./cartovox-city-doc.js'),ix=await import('./cartovox-city-index.js'),w=await import('./cartovox-city-art-works.js');
      const chunks=new Map([...d.chunks].map(([k,c])=>[k,ix.indexChunk(m.decodeChunk(c))]));
      const river=d.terrainFiles.water.bodies.find(x=>x.kind==='river');
      const L=river.centreline,seg=(p,a,c)=>{{const dx=c[0]-a[0],dy=c[1]-a[1],t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));return Math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy);}};
      const wet=[];
      for(const [k,v] of chunks)for(let i=0;i<v.chunk.buildings.count;i++){{
        const r=m.ringOf(v.chunk,'buildings',i),c=[r.reduce((s,p)=>s+p[0],0)/r.length,r.reduce((s,p)=>s+p[1],0)/r.length];
        if(Math.min(...L.slice(1).map((q,k)=>seg(c,L[k],q)))<river.width_m/2)wet.push([k,i,v.chunk.enums?.['buildings.kind']?.[v.chunk.buildings.kind?.[i]],v.chunk.enums?.['buildings.use']?.[v.chunk.buildings.use?.[i]],c.map(Math.round)]);}}
      return {{line:L,w:river.width_m,src:river.source,bridges:w.riverCrossings({{header:d.header,chunks,field:{{water:d.terrainFiles.water.bodies}}}}).length,wet}};}}""")
    assert found['bridges'] > 0 and found['wet'] == [], found
    page.screenshot(path=str(tmp_path / 'river.png'))

    # The river is picked with its own panel, made wider, and deleted.
    page.locator('body').press('Escape')
    river = page.evaluate(f"{INTENT}.terrainEdits.find(e=>e.op==='river').id")
    page.evaluate(f"{BUILDER}.editor.select({{kind:'terrainEdits',id:'{river}'}})")
    panel = page.locator('#city-object-panel')
    panel.wait_for()
    assert panel.get_by_role('slider', name='Width').count() == 1
    panel.get_by_role('button', name='Delete this river (Delete)').click()
    page.wait_for_function(f"!{INTENT}.terrainEdits.some(e=>e.op==='river')")


@pytest.mark.viewports('desktop', reason='measuring on the map')
def test_the_measure_holds_to_a_street_and_clears(atlas_page):
    page = open_builder(atlas_page)
    generate(page, 3000)
    toggle = page.locator('#city-measure-toggle')
    # The title, as the page's tooltip holds it (ui-hints.js).
    assert (toggle.get_attribute('data-tip') or toggle.get_attribute('title')) == 'Measure distances in the city (M)'
    toggle.click()
    page.wait_for_function(f"{BUILDER}.editor.tool==='measure'")
    panel = page.locator('#city-measure')
    assert panel.is_visible() and toggle.get_attribute('aria-pressed') == 'true'
    # Two points on one long street: the measure goes along it.
    ends = page.evaluate(f"""async()=>{{
      const b={BUILDER},d=b.state.doc,m=await import('./cartovox-city-doc.js'),r=b.view.host.getBoundingClientRect();
      let best=null;
      for(const [,raw] of d.chunks){{const c=m.decodeChunk(raw);
        for(let i=0;i<c.streets.count;i++){{const l=m.ringOf(c,'streets',i);
          let len=0;for(let k=1;k<l.length;k++)len+=Math.hypot(l[k][0]-l[k-1][0],l[k][1]-l[k-1][1]);
          const on=l.every(p=>{{const s=b.view.toScreen(p);return s[0]>40&&s[1]>40&&s[0]<r.width-40&&s[1]<r.height-40;}});
          if(on&&l.length>=3&&(!best||len>best.len))best={{l,len}};}}}}
      const at=f=>{{const l=best.l;let want=best.len*f;
        for(let k=1;k<l.length;k++){{const s=Math.hypot(l[k][0]-l[k-1][0],l[k][1]-l[k-1][1]);
          if(want<=s){{const t=want/s;return [l[k-1][0]+(l[k][0]-l[k-1][0])*t,l[k-1][1]+(l[k][1]-l[k-1][1])*t];}}want-=s;}}return l.at(-1);}};
      return [at(.1),at(.9)].map(p=>{{const s=b.view.toScreen(p);return [r.left+s[0],r.top+s[1]];}});}}""")
    for point in ends:
        page.mouse.click(*point)
    page.wait_for_function("document.getElementById('city-measure-leg').textContent.startsWith('Along the street')")
    total = page.locator('#city-measure-total').inner_text()
    assert total.endswith(' m') and int(total[:-2].replace(',', '')) > 10, total
    assert scan(page) == [], format_rows(scan(page))
    page.keyboard.press('Escape')
    page.wait_for_function("document.getElementById('city-measure-total').textContent==='Click a place to start'")
    page.locator('#city-measure-close').click()
    page.wait_for_function(f"{BUILDER}.editor.tool!=='measure'")
    assert panel.is_hidden() and toggle.get_attribute('aria-pressed') == 'false'


@pytest.mark.viewports('desktop', reason='dragging on the map')
def test_a_square_is_copied_pasted_duplicated_and_alt_dragged(atlas_page):
    page = open_builder(atlas_page)
    generate(page, 3000)
    page.evaluate(f"""async()=>{{const b={BUILDER},bb=b.state.doc.header.plan.districts.find(d=>d.type!=='network').bbox;
      const x=Math.round((bb[0]+bb[2])/2),y=Math.round((bb[1]+bb[3])/2);
      await b.editor.run({{type:'intent.add',collection:'plazas',item:{{id:'s1',point:[x,y],size:40}}}},'Add a square');
      b.editor.select({{kind:'plazas',id:'s1'}});}}""")
    idle(page)
    page.locator('#city-view').focus()
    page.keyboard.press('Control+c')
    page.keyboard.press('Control+v')
    page.wait_for_function(f'{INTENT}.plazas.length===2')
    idle(page)
    page.keyboard.press('Control+d')
    page.wait_for_function(f'{INTENT}.plazas.length===3')
    idle(page)
    assert labels(page)[-2:] == ['Paste', 'Duplicate']
    # Alt+drag the first square: a copy where it is dropped, the square stays put.
    page.keyboard.press('v')
    first = page.evaluate(f"{INTENT}.plazas.find(p=>p.id==='s1')")
    page.evaluate(f"{BUILDER}.editor.select({{kind:'plazas',id:'s1'}})")
    sx, sy = screen(page, first['point'])
    page.keyboard.down('Alt')
    page.mouse.move(sx, sy)
    page.mouse.down()
    page.mouse.move(sx + 90, sy - 70, steps=8)
    page.mouse.up()
    page.keyboard.up('Alt')
    page.wait_for_function(f'{INTENT}.plazas.length===4')
    assert page.evaluate(f"{INTENT}.plazas.find(p=>p.id==='s1')") == first
    assert labels(page)[-1] == 'Copy a place'
    idle(page)
    page.keyboard.press('Control+z')
    page.wait_for_function(f'{INTENT}.plazas.length===3')


@pytest.mark.viewports('desktop', reason='the Inspector beside the map')
def test_a_great_house_and_a_temple_switch_layouts(atlas_page, tmp_path):
    page = open_builder(atlas_page)
    generate(page, 3000)
    page.evaluate(f"""async()=>{{const b={BUILDER},bb=b.state.doc.header.plan.districts.find(d=>d.type!=='network').bbox;
      const x=Math.round((bb[0]+bb[2])/2),y=Math.round((bb[1]+bb[3])/2);
      await b.editor.run({{type:'intent.add',collection:'landmarks',item:{{id:'m1',kind:'mansion',point:[x-60,y+40]}}}},'Add a landmark');
      await b.editor.run({{type:'intent.add',collection:'landmarks',item:{{id:'m2',kind:'temple',point:[x+60,y-40]}}}},'Add a landmark');
      b.editor.select({{kind:'landmarks',id:'m1'}});}}""")
    idle(page)
    inspector = page.locator('#city-inspector')
    row = inspector.locator('.city-layouts')
    assert row.locator('button').count() == 6
    courtyard = row.get_by_role('button', name='Courtyard house')
    assert 'Courtyard house' in (courtyard.get_attribute('data-tip') or courtyard.get_attribute('title') or courtyard.get_attribute('aria-label'))
    row.get_by_role('button', name='Courtyard house').click()
    page.wait_for_function(f"{INTENT}.landmarks.find(l=>l.id==='m1').layout==='courtyard'")
    page.wait_for_function(f"Array.isArray({BUILDER}.state.doc.header.plan.placements.m1)")
    assert page.evaluate(f'{BUILDER}.state.doc.header.plan.placements.m1.length') >= 3
    assert labels(page)[-1] == 'Change the layout'
    idle(page)
    # The Inspector runs the editor itself: the status line says what was done, not
    # "Filling districts: 1 of 1" as it did before 1.3.1.
    page.wait_for_function("document.getElementById('city-status').textContent==='Change the layout.'")
    page.evaluate(f"{BUILDER}.editor.select({{kind:'landmarks',id:'m2'}})")
    row = page.locator('#city-inspector .city-layouts')
    assert row.locator('button').count() == 6
    row.get_by_role('button', name='Church and cloister').click()
    page.wait_for_function(f"{INTENT}.landmarks.find(l=>l.id==='m2').layout==='cloister'")
    page.wait_for_function(f"Array.isArray({BUILDER}.state.doc.header.plan.placements.m2)")
    idle(page)
    assert row.get_by_role('button', name='Church and cloister').get_attribute('aria-pressed') == 'true'
    assert scan(page) == [], format_rows(scan(page))
    page.screenshot(path=str(tmp_path / 'layouts.png'))


def overlap(a, b):
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))


@pytest.mark.viewports('desktop', 'minimum', reason='the lake panel beside a lake in a corner of the map')
def test_a_lake_dropped_top_left_keeps_its_panel_clear_and_its_docks_reach_the_town(atlas_page, tmp_path):
    page = open_builder(atlas_page)
    generate(page, 3000)
    box = page.locator('#city-view').bounding_box()
    page.locator('body').press('k')
    page.wait_for_function(f"{BUILDER}.editor.tool==='lake'")
    # Dropped in the map's top-left corner, where the panel used to open over it.
    page.mouse.click(box['x'] + 90, max(box['y'], 0) + 90)
    page.wait_for_function(f'{INTENT}.terrainEdits.length===1')
    panel = page.locator('#city-object-panel')
    panel.wait_for()
    idle(page)
    rects = page.evaluate(f"""()=>{{const b={BUILDER},it=b.editor.selected(),h=b.view.host.getBoundingClientRect();
      const s=it.polygon.map(p=>b.view.toScreen(p)),r=document.getElementById('city-object-panel').getBoundingClientRect();
      return {{lake:[Math.min(...s.map(p=>p[0]))+h.left,Math.min(...s.map(p=>p[1]))+h.top,Math.max(...s.map(p=>p[0]))+h.left,Math.max(...s.map(p=>p[1]))+h.top],
        panel:[r.left,r.top,r.right,r.bottom],map:[Math.max(h.left,0),Math.max(h.top,0),Math.min(h.right,innerWidth),Math.min(h.bottom,innerHeight)]}};}}""")
    assert overlap(rects['lake'], rects['panel']) == 0, rects
    p, m = rects['panel'], rects['map']
    assert p[0] >= m[0] - 1 and p[1] >= m[1] - 1 and p[2] <= m[2] + 1 and p[3] <= m[3] + 1, rects
    assert scan(page) == [], format_rows(scan(page))

    # Moved beside the town with docks allowed: a quay on its shore, warehouses behind it.
    page.evaluate(f"""async()=>{{const b={BUILDER},d=b.state.doc,w=d.header.plan.districts.find(x=>x.type!=='network').bbox;
      const it=b.editor.selected(),c=[it.polygon.reduce((s,p)=>s+p[0],0)/it.polygon.length,it.polygon.reduce((s,p)=>s+p[1],0)/it.polygon.length];
      const to=[w[2],(w[1]+w[3])/2];
      await b.editor.run({{type:'intent.set',collection:'terrainEdits',id:it.id,changes:{{polygon:it.polygon.map(p=>[p[0]-c[0]+to[0],p[1]-c[1]+to[1]])}}}},'Move a lake');}}""")
    idle(page)
    panel.get_by_role('checkbox', name='Allow docks').check()
    page.wait_for_function(f'{INTENT}.terrainEdits[0].docks===true')
    page.wait_for_function(f"({BUILDER}.state.doc.header.plan.lakeDocks||[]).length===1")
    idle(page)
    docks = page.evaluate(f"""async()=>{{const b={BUILDER},d=b.state.doc,m=await import('./cartovox-city-doc.js');
      const e=d.header.plan.lakeDocks[0],c=m.decodeChunk(d.chunks.get(e.district)),i=c.streets.serial.indexOf(e.streets[0]);
      return {{role:c.enums['streets.role'][c.streets.role[i]],stores:e.buildings.length}};}}""")
    assert docks['role'] == 'quay' and docks['stores'] >= 1, docks
    assert page.locator('#city-status').inner_text() == 'Change a lake.'
    page.screenshot(path=str(tmp_path / 'lake-docks.png'))
