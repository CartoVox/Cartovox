"""The arrangement canvas's maths (web/import-mosaic.js) agrees with the
server's (world/import_mosaic.py), and a combined map reaches the ordinary
import workshop as one upload."""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import numpy as np
import pytest

from world import import_mosaic


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")


def _node(script: str):
    source = textwrap.dedent(f"""
      const M=require({json.dumps((WEB / 'import-mosaic.js').as_posix())});
      {script}
    """)
    done = subprocess.run([NODE, "-e", source], capture_output=True, text=True, check=True)
    return json.loads(done.stdout)


SIZES = [[600, 400], [500, 420], [610, 380], [300, 300], [200, 100]]


def test_grid_and_coordinates_match_the_server():
    result = _node(f"""
      const sizes={json.dumps(SIZES)};
      console.log(JSON.stringify({{
        rows: M.gridArrangement(sizes, 2, 2, 'rows', 12),
        columns: M.gridArrangement(sizes, 2, 3, 'columns', 0),
        coords: M.coordinateArrangement(sizes.slice(0, 3), [
          {{west:-10,east:10,south:0,north:10}}, null, {{west:170,east:-170,south:-5,north:5}}]),
      }}));""")
    assert result["rows"] == import_mosaic.grid_arrangement(SIZES, 2, 2, "rows", 12)
    assert result["columns"] == import_mosaic.grid_arrangement(SIZES, 2, 3, "columns", 0)
    server = import_mosaic.coordinate_arrangement(SIZES[:3], [
        {"west": -10, "east": 10, "south": 0, "north": 10}, None,
        {"west": 170, "east": -170, "south": -5, "north": 5}])
    assert result["coords"]["extent"] == server["extent"]
    for ours, theirs in zip(result["coords"]["transforms"], server["transforms"]):
        assert (ours is None) == (theirs is None)
        if ours:
            assert all(abs(ours[k] - theirs[k]) < 1e-9 for k in theirs)


def test_a_placement_is_the_same_matrix_on_both_sides():
    transform = {"x": 31.5, "y": -12.25, "scale": 1.37, "rotation": -8.4, "aspect": 0.93}
    result = _node(f"""
      const t={json.dumps(transform)};
      const m=M.transformMatrix(t);
      console.log(JSON.stringify({{m, p: M.applyMatrix(m, 120, 45),
        inverse: M.applyMatrix(M.invertMatrix(m), ...M.applyMatrix(m, 120, 45))}}));""")
    server = import_mosaic.transform_matrix(transform)
    expected = import_mosaic._apply(server, np.array([[120, 45]]))[0]
    assert np.allclose(result["p"], expected)
    assert np.allclose(result["inverse"], [120, 45])


def test_turning_and_resizing_keep_the_centre_and_edges_snap():
    result = _node("""
      const s={width:400,height:200,transform:{x:50,y:60,scale:1,rotation:0,aspect:1}};
      const centre=t=>M.applyMatrix(M.transformMatrix(t),200,100);
      const turned=M.rotateAbout(s, 30);
      const grown=M.scaleAbout({...s, transform: turned}, 1.5);
      const snap=M.snapToEdges({left:405,top:0,right:805,bottom:200},
        [{left:0,top:0,right:400,bottom:200}], 10);
      const far=M.snapToEdges({left:500,top:0,right:900,bottom:200},
        [{left:0,top:0,right:400,bottom:200}], 10);
      console.log(JSON.stringify({before:centre(s.transform), turned:centre(turned),
        grown:centre(grown), rotation:turned.rotation, scale:grown.scale, snap, far,
        inside:M.pointInSection({...s, transform: turned}, ...centre(turned)),
        outside:M.pointInSection(s, 10, 10)}));""")
    assert np.allclose(result["before"], result["turned"])
    assert np.allclose(result["before"], result["grown"])
    assert result["rotation"] == 30 and abs(result["scale"] - 1.5) < 1e-12
    assert result["snap"]["dx"] == -5 and result["snap"]["snappedX"] and result["snap"]["atX"] == 400
    assert result["snap"]["dy"] == 0 and result["snap"]["snappedY"]
    assert not result["far"]["snappedX"]
    assert result["inside"] and not result["outside"]


def test_a_combined_map_reaches_the_workshop_as_one_upload():
    workshop = (WEB / "import-workshop.js").as_posix()
    result = _node(f"""
      const W=require({json.dumps(workshop)});
      function node(id){{return {{id,value:'',textContent:'',innerHTML:'',dataset:{{}},
        classList:{{add(){{}},remove(){{}},toggle(){{}},contains(){{return false;}}}},
        addEventListener(){{}},removeEventListener(){{}},querySelector:()=>null,setAttribute(){{}}}};}}
      const nodes={{}};
      ['import-workshop','terrain-heightfield-status','terrain-heightfield-file','btn-clear-heightfield',
       'btn-generate-full'].forEach(id=>nodes[id]=node(id));
      const calls=[];let opened=null;
      const state={{terrainImportUpload:null}};
      const w=W.create({{document:{{getElementById:id=>nodes[id]||null}}, state,
        fetch: async (url, init)=>{{calls.push({{url, body: JSON.parse(init.body)}});
          return {{ok:false, json: async()=>({{error:'offline'}})}};}},
        openMosaic: options=>{{opened=options;}}}});
      const arrangement={{known_share:0.8, options:{{gaps:'unknown'}},
        sections:[{{name:'a.png',data_url:'data:image/png;base64,AA',transform:{{x:0,y:0}}}},
                  {{name:'b.png',data_url:'data:image/png;base64,AA',transform:{{x:5,y:0}}}}]}};
      w.applyMosaic({{name:'combined-map.png', size:10, data_url:'data:image/png;base64,QQ', mosaic: arrangement}});
      const status=nodes['terrain-heightfield-status'].textContent;
      setTimeout(()=>{{
        const several=w.readImportFiles([{{name:'1.png'}},{{name:'2.png'}}]);
        console.log(JSON.stringify({{upload: state.terrainImportUpload.name,
          sections: state.terrainImportUpload.mosaic.sections.length,
          status,
          inspect: calls[0] && {{url: calls[0].url, complete: calls[0].body.complete_world,
                                 filename: calls[0].body.filename}},
          several, opened: opened && opened.files.length}}));
      }}, 20);""")
    assert result["upload"] == "combined-map.png"
    assert result["sections"] == 2
    assert "combined from 2 files" in result["status"]
    assert result["inspect"] == {"url": "/api/import-workshop/inspect", "complete": True,
                                 "filename": "combined-map.png"}
    assert result["several"] is True and result["opened"] == 2


def test_delayed_preparation_never_replaces_reordered_closed_or_newer_previews():
    result = _node("""
      (async () => {
        const modal={innerHTML:'',classList:{add(){},remove(){}},setAttribute(){},
          querySelector:()=>null,querySelectorAll:()=>[],addEventListener(){},removeEventListener(){}};
        class Image { set src(value){this.value=value;this.naturalWidth=100;this.naturalHeight=80;
          queueMicrotask(()=>this.onload?.());} }
        let delayed=false;const requests=[];
        const controller=M.create({document:{getElementById:id=>id==='import-mosaic'?modal:null},Image,
          window:{},fetch:async(_url,options)=>{
            const body=JSON.parse(options.body);
            if(delayed) return await new Promise(resolve=>requests.push(resolve));
            return {ok:true,json:async()=>({sections:body.sections.map(s=>({width:100,height:80,
              preview_data_url:s.data_url+'-initial'}))})};
          }});
        await controller.open({arrangement:{sections:[{name:'a',data_url:'data:a'}, {name:'b',data_url:'data:b'}]}});
        delayed=true;
        const response=label=>({ok:true,json:async()=>({sections:[
          {preview_data_url:label+'-a'}, {preview_data_url:label+'-b'}]})});
        const reorder=controller.refreshPreparedSections(false);
        controller.sections.reverse();requests.shift()(response('wrong'));
        const reordered=await reorder;
        const removal=controller.refreshPreparedSections(true);
        const removedSection=controller.sections.pop();requests.shift()(response('removed'));
        const removed=await removal;controller.sections.push(removedSection);
        const first=controller.refreshPreparedSections(true);
        const second=controller.refreshPreparedSections(false);
        const old=requests.shift(),fresh=requests.shift();fresh(response('fresh'));
        const latest=await second;old(response('old'));const older=await first;
        const displayed=controller.sections.map(s=>s.image.value);
        const closing=controller.refreshPreparedSections(true);controller.close();
        requests.shift()(response('closed'));const closed=await closing;
        const final=controller.sections.map(s=>s.image.value);
        const staleOpen=controller.open({arrangement:{sections:[{name:'old',data_url:'data:old'}]}});
        const pendingOpen=requests.shift();controller.close();delayed=false;
        await controller.open({arrangement:{sections:[{name:'new',data_url:'data:new'}]}});
        pendingOpen(response('old-open'));const oldOpening=await staleOpen;
        console.log(JSON.stringify({reordered,removed,latest,older,displayed,closed,
          final,oldOpening,newNames:controller.sections.map(s=>s.name)}));
      })().catch(error=>{console.error(error);process.exitCode=1;});
    """)
    assert result == {'reordered': False, 'removed': False, 'latest': True, 'older': False,
                      'displayed': ['fresh-a', 'fresh-b'], 'closed': False,
                      'final': ['fresh-a', 'fresh-b'], 'oldOpening': False, 'newNames': ['new']}
