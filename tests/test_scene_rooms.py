"""Scene Studio's room tool: floors on grid cells, walls along their outline."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from world import map_objects, map_scene

WEB = Path(__file__).resolve().parents[1] / 'web'


def run(script):
    node = shutil.which('node')
    if not node:
        pytest.skip('node required')
    prelude = '''const assert=require('node:assert/strict'),path=require('node:path');
      const scenes=require(path.join(process.argv[1],'render-scenes.js')),rooms=scenes.rooms;
      const defaults=JSON.parse(process.argv[2]);
      const spec=scenes.validate({...JSON.parse(process.argv[3]),canvas:'square',columns:20,grid:'square'},JSON.parse(process.argv[3]));
      const height=1000,cell=50;
      const box=(c0,r0,c1,r1)=>rooms.boxCells(spec,height,{x:c0*cell,y:r0*cell},{x:(c1+1)*cell,y:(r1+1)*cell});
    '''
    result = subprocess.run([node, '-e', prelude + script, str(WEB), json.dumps(map_objects.DEFAULT),
                             json.dumps(map_scene.DEFAULT), json.dumps(map_objects.SYMBOLS)],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_a_box_over_a_room_joins_it_and_a_box_beside_it_is_walled_off():
    run('''
      let cells=rooms.layRoom(new Map(),box(2,2,5,5),'a');
      // Overlapping by a column: one room, one outline of eight corners.
      const joined=rooms.layRoom(cells,box(5,3,9,4),'b');
      assert.deepEqual(new Set(joined.values()),new Set(['a']));
      const made=rooms.roomObjects(joined,spec,height,defaults);
      assert.deepEqual([...rooms.roomCells(made.floors,spec,height)].sort(),[...joined].sort());
      assert.equal(made.walls.length,1);
      assert.equal(made.walls[0].points.length,9);
      assert.ok(made.walls.every(w=>w.height>=10&&w.fill==='none'&&w.id.startsWith('roomwall-')));
      // Only touching: two rooms, a wall between them, drawn once.
      const touching=rooms.layRoom(cells,box(6,3,9,4),'b');
      assert.deepEqual(new Set(touching.values()),new Set(['a','b']));
      const between=rooms.wallEdges(touching,spec,height).filter(e=>e[0]===300&&e[2]===300&&e[1]>=150&&e[3]<=250);
      assert.equal(between.length,2);
      // A box across two rooms makes them one.
      const merged=rooms.layRoom(touching,box(5,3,6,3),'c');
      assert.equal(new Set(merged.values()).size,1);
      // Saved and read back, the rooms keep apart.
      const saved=rooms.roomObjects(touching,spec,height,defaults);
      assert.deepEqual([...rooms.roomCells(saved.floors,spec,height)].sort(),[...touching].sort());
    ''')


def test_long_corridors_stay_within_an_objects_stretch():
    run('''
      const cells=new Set(box(0,0,19,0));
      for(const rect of rooms.floorRects(cells))assert.ok((rect.c1-rect.c0+1)<=4);
      const made=rooms.roomObjects(cells,spec,height,defaults);
      assert.ok(made.floors.every(f=>f.aspect<=4&&f.aspect>=.25));
      assert.equal(rooms.roomCells(made.floors,spec,height).size,20);
    ''')


def test_a_door_on_a_wall_opens_it_and_swings_into_the_room():
    run('''
      const cells=rooms.layRoom(new Map(),box(2,2,5,5),'a');
      const edge=rooms.nearestEdge(cells,spec,height,{x:175,y:102});
      assert.deepEqual(edge,[150,100,200,100]);
      const door=rooms.doorOn(edge,spec,height,cells,defaults);
      assert.equal(door.angle,180);
      assert.ok(door.y*10>100,'the leaf swings down into the room');
      const before=rooms.wallEdges(cells,spec,height).length;
      assert.equal(rooms.wallEdges(cells,spec,height,[door]).length,before-1);
      assert.equal(rooms.doorAcross([door],edge,spec,height),door);
      const side=rooms.doorOn([100,150,100,200],spec,height,cells,defaults);
      assert.equal(side.angle,90);
      assert.equal(rooms.wallEdges(cells,spec,height,[side]).length,before-1);
    ''')


def test_a_drag_along_a_wall_finds_each_side_it_passes():
    """The room tool's door used to need a click on each wall side; a drag
    along a wall now finds every side it passes, and a drag off the wall's
    line is a room's, not doors'."""
    run('''
      const cells=rooms.layRoom(new Map(),box(2,2,5,5),'a');
      const along=rooms.edgesAlong(cells,spec,height,{x:110,y:104},{x:240,y:97});
      assert.deepEqual(along,[[100,100,150,100],[150,100,200,100],[200,100,250,100]]);
      const side=rooms.edgesAlong(cells,spec,height,{x:98,y:160},{x:103,y:240});
      assert.deepEqual(side,[[100,150,100,200],[100,200,100,250]]);
      assert.equal(rooms.edgesAlong(cells,spec,height,{x:110,y:125},{x:240,y:125}),null);
      assert.equal(rooms.edgesAlong(cells,spec,height,{x:110,y:104},{x:240,y:140}),null);
    ''')


def test_room_objects_replace_only_the_tools_own():
    run('''
      const table={...defaults,id:'table',kind:'rectangle'};
      const old={floors:[{...defaults,id:'roomfloor-a'}],walls:[{...defaults,id:'roomwall-a'}]};
      const items=[...old.floors,table,...old.walls];
      const made={floors:[{id:'roomfloor-x'}],walls:[{id:'roomwall-x'}]};
      assert.deepEqual(rooms.replaceRooms(items,made).map(o=>o.id),['roomfloor-x','table','roomwall-x']);
      assert.deepEqual(rooms.replaceRooms([table],made).map(o=>o.id),['roomfloor-x','table','roomwall-x']);
    ''')


def test_grid_snap_finds_corners_centres_and_hexes():
    run('''
      assert.deepEqual(scenes.snapToGrid(spec,height,{x:61,y:80}),{x:50,y:75});
      assert.deepEqual(scenes.snapToGrid(spec,height,{x:61,y:80},{whole:true}),{x:50,y:100});
      const hex={...spec,grid:'hex'};
      const at=scenes.snapToGrid(hex,height,{x:76,y:44});
      assert.ok(Math.abs(at.x-75)<1e-9&&Math.abs(at.y-50/Math.sqrt(3)*1.5)<1e-9);
      assert.deepEqual(scenes.snapToGrid({...spec,grid:'none'},height,{x:61,y:88}),{x:61,y:88});
    ''')


def test_room_objects_pass_the_saved_object_rules():
    node = shutil.which('node')
    if not node:
        pytest.skip('node required')
    script = '''const path=require('node:path');
      const scenes=require(path.join(process.argv[1],'render-scenes.js')),rooms=scenes.rooms;
      const defaults=JSON.parse(process.argv[2]),spec=scenes.validate({canvas:'tall',columns:12,grid:'square'},JSON.parse(process.argv[3]));
      const height=2000,cell=1000/12,cells=new Set(rooms.boxCells(spec,height,{x:0,y:0},{x:3*cell,y:23*cell}));
      cells.add('5,5');
      const made=rooms.roomObjects(cells,spec,height,defaults);
      const door=rooms.doorOn(rooms.nearestEdge(cells,spec,height,{x:cell*3,y:cell*2.5}),spec,height,cells,defaults);
      process.stdout.write(JSON.stringify([...made.floors,...made.walls,{...door,id:'door-1'}]));'''
    out = subprocess.run([node, '-e', script, str(WEB), json.dumps(map_objects.DEFAULT),
                          json.dumps(map_scene.DEFAULT)], check=True, capture_output=True, text=True).stdout
    items = map_objects.clean_objects(json.loads(out))
    assert any(item['kind'] == 'door' for item in items)
    assert sum(item['id'].startswith('roomwall-') for item in items) >= 2


@pytest.mark.parametrize('canvas', map_scene.CANVASES)
def test_a_cave_on_the_grid_is_one_connected_floor_with_its_dungeon(canvas):
    import cv2
    import numpy as np
    from world.floorplan.rock import FLOORS, _rock
    from world.floorplan.workshop import propose

    for kind in FLOORS:
        for seed in (1, 2, 3):
            body = dict(action='cave', seed=seed, kind=kind, columns=40, canvas=canvas)
            result = propose(body)
            assert result == propose(body)
            objects = map_objects.clean_objects(result['objects'])
            assert sum(o['kind'] == 'door' for o in objects) == 2
            assert len([o for o in objects if o['id'].startswith('roomfloor-vault')]) == 2
            assert any(o['id'] == 'roomfloor-cave_0' for o in objects)
            assert all(o['height'] > 0 for o in objects if o['id'].startswith('roomwall-'))
            mask = _rock(kind, seed, 12)[0]
            assert cv2.connectedComponents(mask, connectivity=4)[0] == 2 and np.count_nonzero(mask) > 20
    assert _rock('karst', 5, 12)[0].sum() > _rock('fissure', 5, 12)[0].sum()


def test_a_room_drawn_for_a_use_is_furnished_inside_its_walls():
    from world.floorplan.workshop import propose
    from world.floorplan.brief import MIX

    for use in MIX.keys()-{'dungeon'}:
        body = dict(action='furnish', seed=7, use=use, cells=[[x,y] for x in range(2,8) for y in range(2,6)],
                    columns=20, canvas='square')
        result = propose(body)
        assert result == propose(body)
        pieces = map_objects.clean_objects(result['objects'])
        assert len(pieces) >= 3, use
        assert all(10 < p['x'] < 40 and 10 < p['y'] < 30 for p in pieces)
        assert all(p['kind'] in map_objects.BATTLE_SYMBOLS for p in pieces)
        if use in ('library', 'shrine'):
            assert ('bookshelf' if use == 'library' else 'altar') in {p['kind'] for p in pieces}


def test_rebuilding_ship_rooms_keeps_the_rail_and_the_same_playable_grid():
    from world import site_builder
    level = site_builder.plan({'kind': 'galleon'})['levels'][0]
    objects = map_objects.clean_objects(site_builder.level_objects(level, site_builder.look_of('galleon')))
    drawn = [item for item in objects if item['id'].startswith(('roomfloor-', 'roomwall-'))
             or item['id'] == 'ship-hull' or item['kind'] == 'door']
    # Keep the inline node fixture below the command-line size limit.
    fields = ('id', 'kind', 'points', 'x', 'y', 'angle', 'aspect', 'size', 'fill', 'visible')
    compact = [{key: item[key] for key in fields} for item in drawn]
    run('const items=' + json.dumps(compact, separators=(',', ':')) + ';\n' + f'const ship = {{...spec,columns:{level.cols}}};' + '''
      const hull = items.find(item=>item.id==='ship-hull'), cells=rooms.roomCells(items,ship,500);
      const doors=items.filter(item=>item.kind==='door');
      const rebuilt=rooms.roomObjects(cells,ship,500,defaults,doors,undefined,rooms.roomFills(items),hull);
      assert.deepEqual([...rooms.roomCells(rebuilt.floors,ship,500)].sort(),[...cells].sort());
      const after=rooms.replaceRooms(items,rebuilt);
      assert.deepEqual(after.filter(item=>item.id==='ship-hull'),[hull]);
      assert.ok(rebuilt.walls.length > 0);
      assert.ok(rooms.wallEdges(cells,ship,500,doors,true).length < rooms.wallEdges(cells,ship,500,doors).length);
    ''')
