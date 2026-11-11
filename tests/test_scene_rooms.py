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
                             json.dumps(map_scene.DEFAULT)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_two_touching_rooms_open_into_one_outline():
    run('''
      const cells=new Set([...box(2,2,5,5),...box(6,3,9,4)]);
      const made=rooms.roomObjects(cells,spec,height,defaults);
      // The floor reads back as the same cells.
      assert.deepEqual([...rooms.roomCells(made.floors,spec,height)].sort(),[...cells].sort());
      // One closed outline: eight corners, no wall between the rooms.
      const edges=rooms.wallEdges(cells,spec,height);
      assert.ok(!edges.some(e=>e[0]===300&&e[2]===300&&e[1]>=150&&e[3]<=250));
      assert.equal(made.walls.length,1);
      assert.equal(made.walls[0].points.length,9);
      assert.ok(made.walls.every(w=>w.height>=10&&w.fill==='none'&&w.id.startsWith('roomwall-')));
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
      const cells=new Set(box(2,2,5,5));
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
