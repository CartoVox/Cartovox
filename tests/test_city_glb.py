"""The city as a 3D model (web/cartovox-city-glb.js): a GLB that validates structurally
(header, chunks, buffer views in the buffer, accessors in their views, indices inside
their positions, min/max that hold), named district and lot nodes, roofs by their kind,
and the walls of a walled city."""
import json
import struct

import numpy as np
import pytest

from city_node import run


def _parse(data: bytes) -> tuple:
    """The GLB's JSON and binary chunk, checking the container as the glTF validator does."""
    magic, version, length = struct.unpack_from('<III', data, 0)
    assert magic == 0x46546C67 and version == 2 and length == len(data)
    json_length, json_type = struct.unpack_from('<II', data, 12)
    assert json_type == 0x4E4F534A and json_length % 4 == 0
    gltf = json.loads(data[20:20 + json_length])
    at = 20 + json_length
    bin_length, bin_type = struct.unpack_from('<II', data, at)
    assert bin_type == 0x004E4942 and bin_length % 4 == 0 and at + 8 + bin_length == len(data)
    return gltf, data[at + 8:at + 8 + bin_length]


def _validate(gltf: dict, binary: bytes) -> int:
    """Every reference in range and every accessor true to its data; the triangles."""
    assert gltf['asset']['version'] == '2.0'
    assert gltf['buffers'] == [{'byteLength': len(binary)}]
    for view in gltf['bufferViews']:
        assert view['byteOffset'] % 4 == 0 and view['byteOffset'] + view['byteLength'] <= len(binary)
    triangles = 0
    for mesh in gltf['meshes']:
        for primitive in mesh['primitives']:
            assert primitive['mode'] == 4 and 0 <= primitive['material'] < len(gltf['materials'])
            position = gltf['accessors'][primitive['attributes']['POSITION']]
            view = gltf['bufferViews'][position['bufferView']]
            assert position['componentType'] == 5126 and position['type'] == 'VEC3'
            assert view['byteLength'] == position['count'] * 12 and view['target'] == 34962
            xyz = np.frombuffer(binary, '<f4', position['count'] * 3, view['byteOffset']).reshape(-1, 3)
            assert np.isfinite(xyz).all()
            assert np.allclose(xyz.min(0), position['min']) and np.allclose(xyz.max(0), position['max'])
            index = gltf['accessors'][primitive['indices']]
            iview = gltf['bufferViews'][index['bufferView']]
            assert index['componentType'] == 5125 and index['count'] % 3 == 0 and iview['target'] == 34963
            values = np.frombuffer(binary, '<u4', index['count'], iview['byteOffset'])
            assert values.max() < position['count']
            triangles += index['count'] // 3
    for node in gltf['nodes']:
        assert node['name']
        assert all(0 <= child < len(gltf['nodes']) for child in node.get('children', []))
        assert 0 <= node.get('mesh', 0) < max(1, len(gltf['meshes']))
    return triangles


def test_a_house_has_walls_and_a_roof_by_its_kind():
    got = run("""
const glb=await import('./web/cartovox-city-glb.js');
// A 10 x 6 m house, two storeys (9.4 m by the tilted view's measure), on ground at 20 m.
const ring=[[0,0],[10,0],[10,6],[0,6]];
const read=roof=>{
 const m=glb.buildingMesh(ring,20,9.4,roof),ys=[];
 for(let i=1;i<m.pos.length;i+=3)ys.push(m.pos[i]);
 const top=Math.max(...ys),ridge=[];
 for(let i=0;i<m.pos.length;i+=3)if(Math.abs(m.pos[i+1]-top)<1e-6)ridge.push([m.pos[i],m.pos[i+2]]);
 return {top,low:Math.min(...ys),ridge,facade:(m.tris[0]||[]).length/3,roof:(m.tris[1]||[]).length/3,flat:(m.tris[2]||[]).length/3};
};
out({gable:read('gable'),hip:read('hip'),flat:read('flat'),tris:glb.triangulate([[0,0],[4,0],[4,4],[2,1],[0,4]]).length});
""")
    gable, hip, flat = got['gable'], got['hip'], got['flat']
    assert gable['low'] == 20 and flat['low'] == 20
    # Eaves at 27.6 m (two storeys); the ridge rises 3 m (half the 6 m span) at the pitch.
    assert abs(gable['top'] - (20 + 7.6 + 3 * 0.84)) < 1e-4, gable
    # The ridge runs along the long side, at its middle: z = 3 from x = 0 to 10 on a gable,
    # pulled in by half the span at each end on a hip.
    assert sorted(gable['ridge']) == [[0, 3], [10, 3]], gable
    assert sorted(hip['ridge']) == [[3, 3], [7, 3]], hip
    # Four walls (8 triangles) and two gable ends; a hip's ends are roof.
    assert gable['facade'] == 10 and gable['roof'] == 4
    assert hip['facade'] == 8 and hip['roof'] == 6
    assert flat['flat'] == 2 and abs(flat['top'] - 27.6) < 1e-4
    # A concave pentagon is three triangles.
    assert got['tris'] == 3, got


def test_a_walled_city_writes_a_valid_glb_with_named_districts_and_lots(tmp_path):
    path = tmp_path / 'city.glb'
    got = run(f"""
const tiles=await import('./web/cartovox-city-tiles.js');
const glb=await import('./web/cartovox-city-glb.js');
const fs=await import('node:fs');
const input=inputFor(12000);
Object.assign(input.recipe.settlement,{{walls:true}});
const made=await city.generateCity(input);
const view=tiles.loadDocView(made.header,{{terrain:{{height:made.terrainFiles.height,water:made.terrainFiles.water}},chunks:Object.fromEntries(made.chunks)}});
const [x,y,w,h]=made.header.frame.extent;
const model=glb.cityGlb(view,{{box:[x,y,x+w,y+h]}});
fs.writeFileSync({json.dumps(str(path))},model.bytes);
out({{buildings:model.buildings,lots:model.lots,triangles:model.triangles,walls:(view.cache.walls||[]).length}});
""")
    assert got['buildings'] > 100 and got['lots'] > 20, got
    gltf, binary = _parse(path.read_bytes())
    assert _validate(gltf, binary) == got['triangles']
    names = [node['name'] for node in gltf['nodes']]
    assert names[0] == gltf['scenes'][0]['name'] and 'Ground' in names and 'Districts' in names
    assert got['walls'] and 'Town walls' in names, got
    lots = [node for node in gltf['nodes'] if ': lot ' in node['name']]
    assert lots and all(node['extras']['cartovox_id'].split(':')[1] == 'lot' for node in lots)
    districts = gltf['nodes'][names.index('Districts')]['children']
    assert districts and all(gltf['nodes'][i].get('children') for i in districts)
    # Every building stands: the facades reach above the ground they stand on.
    tops = {}
    for mesh in gltf['meshes']:
        for primitive in mesh['primitives']:
            position = gltf['accessors'][primitive['attributes']['POSITION']]
            tops[primitive['material']] = max(tops.get(primitive['material'], -1e9), position['max'][1])
    assert tops[1] > tops[4] - 50 and tops[0] > 0, tops


def test_the_3d_view_reads_the_citys_own_sea_lakes_and_rivers():
    # Explore in 3D drew one flat sea wherever the ground dipped under zero,
    # with no coast or lakes of the city's own; its rivers were not water.
    got = run("""
const glb=await import('./web/cartovox-city-glb.js');
const cols=100,rows=50,height=new Int16Array(cols*rows).fill(50);
const field=new terrain.TerrainField({cellM:10,cols,rows,origin:[0,0],height,water:[
 {id:'sea',kind:'sea',polygon:[[0,0],[200,0],[200,500],[0,500]]},
 {id:'mere',kind:'lake',polygon:[[600,100],[800,100],[800,300],[600,300]],level_m:4},
 {id:'beck',kind:'river',centreline:[[300,0],[300,500]],width_m:12}]});
const g=glb.cityGround({field},{box:[0,0,1000,500]});
const at=(x,y)=>{const i=Math.round(x/g.spacing[0]),j=Math.round(y/g.spacing[1]);return {water:g.water[j*g.width+i],height:g.heights[j*g.width+i]};};
out({width:g.width,height:g.height,spacing:g.spacing,sea:at(100,250),lake:at(700,200),dry:at(500,250),
 beck:at(300,250),starts:Array.from(g.rivers.starts),points:Array.from(g.rivers.points)});
""")
    assert got['width'] == got['height'] * 2 - 1 and got['spacing'][0] == got['spacing'][1]
    # The sea and the lake are the viewer's water classes, the sea's floor under sea
    # level and the lake's ground at its level.
    assert got['sea']['water'] == 1 and got['sea']['height'] < 0
    assert got['lake'] == {'water': 2, 'height': 4}
    assert got['dry'] == {'water': 0, 'height': 5}
    # The river is a ribbon on its line (in nodes, its width, no narrowing), not water nodes.
    assert got['beck']['water'] == 0
    assert got['starts'] == [0, 2]
    step = got['spacing'][0]
    assert got['points'] == pytest.approx([300 / step, 0, 12, 1, 300 / step, 500 / step, 12, 1])


def test_glb_materials_and_roofs_follow_the_city_look(tmp_path):
    """TT-5: cartovox-city-glb.js no longer hardcodes 'plan' materials; base materials,
    look roof materials (such as Norse turf) and roof forms follow the city's look."""
    p_plan = tmp_path / 'plan.glb'
    p_bp = tmp_path / 'blueprint.glb'
    p_norse = tmp_path / 'norse.glb'
    got = run(f"""
const tiles=await import('./web/cartovox-city-tiles.js');
const glb=await import('./web/cartovox-city-glb.js');
const fs=await import('node:fs');
const input=inputFor(3000);
const made=await city.generateCity(input);
const view=tiles.loadDocView(made.header,{{terrain:{{height:made.terrainFiles.height,water:made.terrainFiles.water}},chunks:Object.fromEntries(made.chunks)}});
const [x,y,w,h]=made.header.frame.extent;
const box=[x,y,x+w,y+h];
for(const [style,file] of [['plan',{json.dumps(str(p_plan))}],['blueprint',{json.dumps(str(p_bp))}],['adventure~norse',{json.dumps(str(p_norse))}]]){{
 const model=glb.cityGlb(view,{{box,style}});
 fs.writeFileSync(file,model.bytes);
}}
out({{ok:true}});
""")
    assert got['ok']
    g_plan, b_plan = _parse(p_plan.read_bytes())
    g_bp, b_bp = _parse(p_bp.read_bytes())
    g_norse, b_norse = _parse(p_norse.read_bytes())
    assert _validate(g_plan, b_plan) > 0
    assert _validate(g_bp, b_bp) > 0
    assert _validate(g_norse, b_norse) > 0
    # Blueprint ground & facade are blue-dominant, distinct from 'plan'.
    plan_ground = g_plan['materials'][4]['pbrMetallicRoughness']['baseColorFactor']
    bp_ground = g_bp['materials'][4]['pbrMetallicRoughness']['baseColorFactor']
    assert bp_ground[2] > bp_ground[0] and bp_ground != plan_ground, (plan_ground, bp_ground)
    # Norse look emits turf roofs in its material list.
    norse_names = {m['name'] for m in g_norse['materials']}
    assert 'turf' in norse_names, norse_names
