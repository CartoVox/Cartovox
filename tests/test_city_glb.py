"""The city as a 3D model (web/cartovox-city-glb.js): a GLB that validates structurally
(header, chunks, buffer views in the buffer, accessors in their views, indices inside
their positions, min/max that hold), named district and lot nodes, roofs by their kind,
and the walls of a walled city."""
import json
import struct

import numpy as np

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
