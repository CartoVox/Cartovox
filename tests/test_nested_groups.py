"""Nested ancestry roundtrips and selection operations preserve child identity."""
import json
import subprocess
from pathlib import Path
import pytest
from world import map_objects, render_studio, structure_library
from test_map_objects import item
from test_map_structures import run as structures_run

ROOT=Path(__file__).resolve().parents[1]

def js(script,items):
    result=subprocess.run(['node','-e',"const assert=require('node:assert/strict'),api=require(process.argv[1]),items=JSON.parse(process.argv[2]);"+script,str(ROOT/'web/render-groups.js'),json.dumps(items)],capture_output=True,text=True,timeout=20)
    assert result.returncode==0,result.stderr
    return json.loads(result.stdout) if result.stdout else None


def nested():
    return [item(id='a',group='room',group_path=['room','table'],x=35),item(id='b',group='room',group_path=['room','table'],x=45),item(id='c',group='room',x=65)]


def test_nested_selection_group_ungroup_and_independent_copy():
    js("""
      assert.equal(api.members(items,items[0]).length,3);
      assert.equal(api.members(items,items[0],['room']).length,2);
      assert.equal(api.members(items,items[0],['room','table']).length,1);
      assert.ok(!api.complete(items,[items[0]],['room']));
      const grouped=api.group(items,items,['room'],'furniture');
      assert.deepEqual(api.path(grouped[0]),['room','furniture','table']);
      assert.deepEqual(api.ungroup(grouped,grouped,['room']),items);
      const unwrapped=api.ungroup(items,items);
      assert.deepEqual(api.path(unwrapped[0]),['table']);assert.equal(unwrapped[2].group,'');
      let serial=0;const copies=api.remap(items,()=>`new-${++serial}`);
      assert.equal(copies[0].group,copies[2].group);assert.notEqual(copies[0].group,items[0].group);
      assert.notEqual(api.path(copies[0])[1],'table');assert.deepEqual(api.path(items[0]),['room','table']);
      const childCopies=api.remap(items.slice(0,2),()=>`new-${++serial}`,1);
      assert.equal(childCopies[0].group,'room');assert.notEqual(api.path(childCopies[0])[1],'table');
      assert.throws(()=>api.group(items,items.slice(0,1),[],'bad'),/complete/);
    """,nested())


@pytest.mark.parametrize('chain',[None,'group',['wrong','child'],['room','room'],['room']+[f'level{i}' for i in range(8)],['room','<bad>']])
def test_invalid_ancestry_rejected_by_both_validators(chain):
    values=[item(group='room',group_path=chain)]
    with pytest.raises(ValueError,match='ancestry'):map_objects.clean_objects(values)
    js('assert.throws(()=>api.validate(items),/ancestry/);',values)


def test_conflicting_parents_and_depth_limit_are_atomic():
    values=nested()+[item(id='d',group='other',group_path=['other','table'])]
    with pytest.raises(ValueError,match='parents'):map_objects.clean_objects(values)
    js('assert.throws(()=>api.validate(items),/parents/);',values)
    values=[item(id='a',group='root',group_path=['root']+[f'g{i}' for i in range(7)]),item(id='b')]
    js("const before=JSON.stringify(items);assert.throws(()=>api.group(items,items,[],'outer'),/eight/);assert.equal(JSON.stringify(items),before);",values)
    legacy=item(group='legacy');legacy.pop('group_path')
    assert map_objects.clean_objects([legacy])[0]['group_path']==[]


def test_nested_structure_placement_rebinds_all_ancestry(tmp_path):
    spec=dict(format='atlas-map-structure',version=1,name='Room',canvas_height=1000,assets=[],objects=nested())
    result=structures_run(tmp_path,"""
      const first=api.place(spec,[],[],{x:50,y:50,height:1000},catalog,uuid);
      const second=api.place(spec,first.objects,[],{x:50,y:50,height:1000,group:false},catalog,uuid);
      assert.equal(first.objects[0].group_path.length,2);
      const old=new Set(first.objects.flatMap(o=>o.group_path.length?o.group_path:[o.group]));
      assert.ok(second.objects.slice(3).every(o=>(o.group_path.length?o.group_path:[o.group]).every(id=>!old.has(id))));
      process.stdout.write(JSON.stringify(second.objects));
    """,spec)
    assert map_objects.clean_objects(result)==result
    assert structure_library.clean_structure(spec)['objects']==nested()


def test_nested_saved_scene_backup_and_svg(tmp_path,monkeypatch):
    from world import scene_projects as scenes, map_documents as docs
    monkeypatch.setattr(scenes,'data_root',lambda:tmp_path)
    scene=scenes.create('Nested room');folder=scenes.resolve(scene['id'])
    value=docs.read_document(folder,'composition');value['settings']['appearance']['objects']=nested()
    saved=docs.save_document(folder,value)
    import base64
    import xml.etree.ElementTree as ET
    restored=scenes.import_backup(base64.b64encode(scenes.export_backup(scene['id'])).decode())
    recovered=docs.read_document(scenes.resolve(restored['id']),'composition')
    assert recovered['settings']['appearance']==saved['settings']['appearance']
    svg=ET.fromstring(map_objects.svg_document(recovered['settings']['appearance'],1000,1000))
    assert svg.find(".//*[@id='object-a']").attrib['data-group-path']=='room/table'
    assert svg.find(".//*[@id='object-c']").attrib['data-group-path']=='room'


def test_alignment_uses_children_at_the_entered_group_level():
    from test_render_transforms import run
    run("""
      assert.equal(api.units(items,1000).length,1);
      assert.equal(api.units(items,1000,1).length,2);
      const moved=api.arrange(items,1000,'top','selection','a',1);
      close(moved[1].y-moved[0].y,items[1].y-items[0].y);
      close(api.bounds(moved.slice(0,2),1000).top,api.bounds(moved.slice(2),1000).top);
      assert.deepEqual(moved.map(o=>o.group_path),items.map(o=>o.group_path));
    """,[item(id='a',group='room',group_path=['room','table'],x=35,y=35),
          item(id='b',group='room',group_path=['room','table'],x=45,y=40),
          item(id='c',group='room',x=65,y=60)])



def named():
    return [{**o,'group_names':['Great hall','Dining tables'] if len(o['group_path'])==2 else ['Great hall']} for o in nested()]


def test_names_follow_grouping_ungrouping_copy_and_added_members():
    values=named()
    result=js("""
    const before=JSON.stringify(items);
    const renamed=api.rename(items,'table','Tables & chairs');
    assert.equal(renamed[0].group_names[1],'Tables & chairs');
    assert.equal(renamed[1].group_names[1],'Tables & chairs');
    assert.equal(JSON.stringify(items),before);
    const grouped=api.group(renamed,renamed,['room'],'furniture');
    assert.deepEqual(grouped[0].group_names,['Great hall','','Tables & chairs']);
    assert.deepEqual(api.ungroup(grouped,grouped,['room']),renamed);
    let n=0;const copied=api.remap(renamed,()=>`copy-${++n}`);
    assert.deepEqual(copied[0].group_names,renamed[0].group_names);
    assert.notEqual(copied[0].group,renamed[0].group);
    const added=api.assign({...items[2],id:'new',group:'',group_path:[],group_names:[]},['room','table']);
    const inherited=api.validate([...renamed,added]);
    assert.deepEqual(inherited.at(-1).group_names,['Great hall','Tables & chairs']);
    const cleared=api.rename(inherited,'table','');
    assert.deepEqual(cleared[0].group_names,['Great hall','']);
    const catalog=api.catalogue(renamed);assert.deepEqual(catalog.map(r=>r.breadcrumb),['Great hall','Great hall › Tables & chairs']);
    process.stdout.write(JSON.stringify(inherited));
    """,values)
    assert map_objects.clean_objects(result)==result


@pytest.mark.parametrize('labels',[None,'name',['a','b','c'],['bad\nname','x'],['x'*81,'x'],[True,'x']])
def test_invalid_group_names_rejected(labels):
    values=named();values[0]['group_names']=labels
    with pytest.raises(ValueError,match='names'):map_objects.clean_objects(values)
    js('assert.throws(()=>api.validate(items),/names/i);',values)


def test_conflicting_names_are_rejected_and_missing_names_inherit():
    values=named();values[1]['group_names']=['Other hall','Dining tables']
    with pytest.raises(ValueError,match='conflicting names'):map_objects.clean_objects(values)
    js('assert.throws(()=>api.validate(items),/conflicting names/);',values)
    values[1].pop('group_names')
    assert map_objects.clean_objects(values)[1]['group_names']==['Great hall','Dining tables']
    js("api.validate(items);assert.deepEqual(items[1].group_names,['Great hall','Dining tables']);",values)


def test_named_structure_placements_keep_independent_names(tmp_path):
    spec=dict(format='atlas-map-structure',version=1,name='Room',canvas_height=1000,assets=[],objects=named())
    result=structures_run(tmp_path,"""
      const first=api.place(spec,[],[],{x:50,y:50,height:1000},catalog,uuid);
      const second=api.place(spec,first.objects,[],{x:50,y:50,height:1000},catalog,uuid);
      const groups=require(process.argv[1].replace('render-structures.js','render-groups.js'));
      const renamed=groups.rename(second.objects,second.objects[3].group,'Copy hall');
      assert.equal(renamed[0].group_names[0],'Great hall');assert.equal(renamed[3].group_names[0],'Copy hall');
      assert.equal(renamed[3].group_names[1],'Dining tables');
      process.stdout.write(JSON.stringify(renamed));
    """,spec)
    assert map_objects.clean_objects(result)==result


def test_group_names_roundtrip_saved_versions_backup_and_svg(tmp_path,monkeypatch):
    import base64
    import xml.etree.ElementTree as ET
    from world import scene_projects as scenes,map_documents as docs
    monkeypatch.setattr(scenes,'data_root',lambda:tmp_path)
    scene=scenes.create('Named room');folder=scenes.resolve(scene['id'])
    value=docs.read_document(folder,'composition');value['settings']['appearance']['objects']=named()
    saved=docs.save_document(folder,value)
    restored=scenes.import_backup(base64.b64encode(scenes.export_backup(scene['id'])).decode())
    actual=docs.read_document(scenes.resolve(restored['id']),'composition')['settings']['appearance']['objects']
    assert actual==named()
    svg=ET.fromstring(map_objects.svg_document(saved['settings']['appearance'],1000,1000))
    assert json.loads(svg.find(".//*[@id='object-a']").attrib['data-group-names'])==['Great hall','Dining tables']


def test_navigation_collapse_search_and_sibling_metadata_preserve_artwork():
    values=nested()+[item(id='outside',group='other',group_names=['Other'])]
    js("""
      const before=JSON.stringify(items),collapsed=new Set(['room']);
      let view=api.navigation(items,collapsed);
      assert.deepEqual(view.visible.map(r=>r.id),['room','other']);
      assert.deepEqual(view.rows.map(r=>[r.id,r.position,r.siblings,r.children]),[['room',1,2,1],['table',1,1,0],['other',2,2,0]]);
      const child=view.rows.find(r=>r.id==='table');
      assert.deepEqual(api.navigation(items,collapsed,child.title.toUpperCase()).visible.map(r=>r.id),['table']);
      assert.deepEqual(api.navigation(items,collapsed,'missing').visible,[]);
      assert.equal(JSON.stringify(items),before);assert.deepEqual([...collapsed],['room']);
      assert.deepEqual(api.navigation(items,new Set(['stale'])).visible.map(r=>r.id),['room','table','other']);
    """,values)


def test_navigation_eight_levels_and_search_through_collapsed_ancestors():
    chain=[f'g{i}' for i in range(8)]
    values=[item(id='a',group='g0',group_path=chain,group_names=[f'Floor {i}' for i in range(8)],visible=False,locked=True)]
    js("""
      const collapsed=new Set(['g0','g3']);
      assert.equal(api.navigation(items,collapsed).visible.length,1);
      const result=api.navigation(items,collapsed,'floor 7').visible;
      assert.equal(result.length,1);assert.equal(result[0].path.length,8);
      assert.equal(result[0].items[0].visible,false);assert.equal(result[0].items[0].locked,true);
      collapsed.delete('g0');assert.equal(api.navigation(items,collapsed).visible.length,4);
    """,values)


def test_reparent_retains_inner_names_geometry_and_layer_order():
    values=[item(id='a',group='hall',group_path=['hall','table','chairs'],group_names=['Hall','Table','Chairs'],visible=False),item(id='b',group='hall',group_names=['Hall']),item(id='c',group='wing',group_names=['East wing'])]
    result=js("""
      const before=JSON.stringify(items),moved=api.reparent(items,'table','wing');
      assert.deepEqual(moved[0].group_path,['wing','table','chairs']);assert.deepEqual(moved[0].group_names,['East wing','Table','Chairs']);
      assert.deepEqual(moved.slice(1),items.slice(1));assert.equal(JSON.stringify(items),before);
      const geometry=o=>{const {group,group_path,group_names,...rest}=o;return rest;};
      assert.deepEqual(moved.map(geometry),items.map(geometry));
      assert.deepEqual(api.reparent(moved,'table','wing'),moved);
      const root=api.reparent(moved,'table');assert.equal(root[0].group,'table');assert.deepEqual(root[0].group_path,['table','chairs']);assert.deepEqual(root[0].group_names,['Table','Chairs']);
      process.stdout.write(JSON.stringify(moved));
    """,values)
    assert map_objects.clean_objects(result)==result


@pytest.mark.parametrize('source,target,edit,error',[
    ('room','table','', 'descendants'),('room','room','','itself'),
    ('missing','room','','existing group'),('table','missing','','existing parent'),
    ('table','','items[0].locked=true;','Unlock'),('table','other','items[3].locked=true;','Unlock')])
def test_reparent_rejection_is_atomic(source,target,edit,error):
    js(edit+f"""
      const before=JSON.stringify(items);
      assert.throws(()=>api.reparent(items,{json.dumps(source)},{json.dumps(target)}),/{error}/);
      assert.equal(JSON.stringify(items),before);
    """,nested()+[item(id='other',group='other')])


def test_reparent_depth_empty_ancestors_and_legacy_root():
    chain=[f'g{i}' for i in range(8)]
    js("""
      const before=JSON.stringify(items);assert.throws(()=>api.reparent(items,'g0','other'),/eight/);assert.equal(JSON.stringify(items),before);
      const moved=api.reparent(items,'g7','other');assert.deepEqual(moved[0].group_path,['other','g7']);
      assert.deepEqual(api.catalogue(moved).map(r=>r.id),['other','g7']);
      const root=api.reparent(moved,'g7');assert.equal(root[0].group,'g7');assert.deepEqual(root[0].group_path,[]);
    """,[item(id='a',group='g0',group_path=chain),item(id='b',group='other')])


def test_a_group_hidden_or_locked_as_a_whole_overrides_its_members_without_rewriting_them(tmp_path, monkeypatch):
    from world import scene_projects as scenes, map_documents as docs
    import xml.etree.ElementTree as ET
    objects = nested()
    objects[1]['visible'] = False          # its own choice, kept through the group's
    groups = {'table': {'visible': False, 'locked': False}, 'room': {'locked': True},
              'gone': {'visible': False}, 'plain': {'visible': True, 'locked': False}}
    cleaned = map_objects.clean_groups(groups, objects)
    # Flags for groups nobody belongs to, and default flags, are not kept.
    assert cleaned == {'table': {'visible': False, 'locked': False}, 'room': {'visible': True, 'locked': True}}
    appearance = {'objects': objects, 'object_groups': cleaned}
    shown = {row['id']: row for row in (map_objects.effective(o, appearance) for o in objects)}
    assert (shown['a']['visible'], shown['b']['visible'], shown['c']['visible']) == (False, False, True)
    assert all(row['locked'] for row in shown.values())
    assert objects[0]['visible'] is True and objects[0]['locked'] is False
    for bad in ({'table': {'visible': 'no'}}, {'table': {'hidden': True}}, {'table': True}):
        with pytest.raises(ValueError, match='true or false'):
            map_objects.clean_groups(bad, objects)
    # Saved with a scene, and honoured in the SVG a scene exports.
    monkeypatch.setattr(scenes, 'data_root', lambda: tmp_path)
    scene = scenes.create('Hidden table'); folder = scenes.resolve(scene['id'])
    value = docs.read_document(folder, 'composition')
    value['settings']['appearance']['objects'] = objects
    value['settings']['appearance']['object_groups'] = groups
    saved = docs.save_document(folder, value)['settings']['appearance']
    assert saved['object_groups'] == cleaned
    svg = ET.fromstring(map_objects.svg_document(saved, 1000, 1000))
    assert svg.find(".//*[@id='object-a']").attrib['display'] == 'none'
    assert svg.find(".//*[@id='object-c']").attrib['display'] == 'inline'
    assert svg.find(".//*[@id='object-c']").attrib['data-locked'] == 'true'


def test_the_browser_resolves_group_flags_like_the_server():
    objects = nested()
    result = subprocess.run(['node', '-e', """
      const api=require(process.argv[1]),items=JSON.parse(process.argv[2]);
      const groups=api.validateGroups({table:{visible:false},room:{locked:true},gone:{visible:false}},items);
      const layered=api.layeredObjects(items,api.DEFAULT_LAYERS,groups);
      process.stdout.write(JSON.stringify({groups,flags:layered.map(o=>[o.id,o.visible,o.locked])}));
    """, str(ROOT / 'web/render-objects.js'), json.dumps(objects)], capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert out['groups'] == map_objects.clean_groups({'table': {'visible': False}, 'room': {'locked': True},
                                                      'gone': {'visible': False}}, objects)
    assert out['flags'] == [['a', False, True], ['b', False, True], ['c', True, True]]
