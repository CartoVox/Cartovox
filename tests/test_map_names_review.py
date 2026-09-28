"""The names review in the import viewer, and the workshop's hand-off.

Every reading is drawn where it was written and waits for the author:
accept, reject, retype, change its kind, merge two readings into one name.
Only accepted names reach the interpretation generation receives.
"""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(
    not NODE, reason="node is required to exercise browser modules")


def _run(script):
    viewer = (WEB / "import-viewer.js").as_posix()
    workshop = (WEB / "import-workshop.js").as_posix()
    source = textwrap.dedent(f"""
      const viewerModule=require({json.dumps(viewer)});
      const workshopModule=require({json.dumps(workshop)});
      (async()=>{{
        {script}
      }})().catch(error=>{{console.error(error);process.exitCode=1;}});
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True,
                            text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


LABELS = """[
  {id:'L1',text:'Kingdom',kind:'realm',status:'pending',confidence:0.95,kind_reason:'set in large capitals',
   box:[0.10,0.10,0.30,0.16],quads:[[[0.10,0.10],[0.30,0.10],[0.30,0.16],[0.10,0.16]]],x:0.2,y:0.13},
  {id:'L2',text:'of Vael',kind:'realm',status:'pending',confidence:0.82,kind_reason:'set in large capitals',
   box:[0.12,0.18,0.28,0.24],quads:[[[0.12,0.18],[0.28,0.18],[0.28,0.24],[0.12,0.24]]],x:0.2,y:0.21},
  {id:'L3',text:'Aldmere',kind:'settlement',status:'pending',confidence:0.97,kind_reason:'written beside a town mark',
   box:[0.50,0.50,0.60,0.53],quads:[[[0.50,0.50],[0.60,0.50],[0.60,0.53],[0.50,0.53]]],x:0.48,y:0.515}
]"""


def test_hit_testing_merging_and_the_accepted_list_are_pure():
    result = _run(f"""
      const labels={LABELS};
      const hit=viewerModule.labelAt(labels,0.55,0.51);
      const miss=viewerModule.labelAt(labels,0.9,0.9);
      const merged=viewerModule.mergeLabels(labels,['L2','L1']);
      const lone=viewerModule.mergeLabels(labels,['L1']);
      const accepted=viewerModule.acceptedNames([...labels.slice(0,2),
        {{...labels[2],status:'accepted',text:'  Aldmere '}},
        {{...labels[0],id:'L9',status:'accepted',text:'   '}}]);
      process.stdout.write(JSON.stringify({{hit,miss,merged,lone,accepted,
        counts:viewerModule.nameCounts([{{status:'accepted'}},{{status:'rejected'}},{{}}])}}));
    """)
    assert result["hit"] == "L3" and result["miss"] is None
    # Stacked lines join top to bottom, whatever order they were chosen in.
    assert result["merged"]["text"] == "Kingdom of Vael"
    assert result["merged"]["box"] == [0.10, 0.10, 0.30, 0.24]
    assert result["merged"]["status"] == "pending"
    assert result["merged"]["merged_from"] == ["L1", "L2"]
    assert len(result["merged"]["quads"]) == 2
    assert result["lone"] is None
    assert result["accepted"] == [{"text": "Aldmere", "kind": "settlement",
                                   "x": 0.48, "y": 0.515}]
    assert result["counts"] == {"total": 3, "accepted": 1, "rejected": 1, "pending": 1}


HARNESS = """
  const nodes={};
  const node=id=>nodes[id]||(nodes[id]={id,textContent:'',innerHTML:'',disabled:false,hidden:false,
    style:{},dataset:{},children:[],listeners:{},
    classList:{add(){},remove(){},toggle(){},contains(){return false;}},
    setAttribute(){},getBoundingClientRect(){return {left:0,top:0,width:1000,height:500};},
    addEventListener(type,handler){this.listeners[type]=handler;},removeEventListener(){},
    querySelector(){return null;},getContext(){return new Proxy({},{get:()=>()=>{}});}});
  const document={getElementById:node,addEventListener(type,handler){node('doc').listeners[type]=handler;},
    removeEventListener(){}};
  class Image{set src(value){this.width=1000;this.height=500;setTimeout(()=>this.onload?.(),0);}}
  const viewer=viewerModule.create({document,Image,requestAnimationFrame:cb=>{cb();return 0;},
    window:{devicePixelRatio:1},escapeHtml:v=>String(v)});
"""


def test_the_review_accepts_rejects_merges_and_reports_every_change():
    result = _run(HARNESS + f"""
      const seen=[];
      await viewer.open({{mode:'labels',sourceDataUrl:'data:image/png;base64,AAA',name:'map.png',
        labels:{LABELS},onLabels:labels=>seen.push(viewerModule.acceptedNames(labels))}});
      const opened={{mode:viewer.state.mode,panel:node('import-names-panel').hidden,
        title:node('import-viewer-title').textContent,rows:(node('import-names-list').innerHTML.match(/data-name-id=/g)||[]).length}};
      // Clicks are given in picture pixels and put on screen through the
      // view the fit chose (beside the list, not under it).
      const stage=node('import-viewer-stage');
      const click=(x,y,shiftKey=false)=>{{const v=viewer.state.view;
        stage.listeners.pointerdown({{clientX:x*v.zoom+v.x,clientY:y*v.zoom+v.y,button:0,shiftKey,preventDefault(){{}}}});
        stage.listeners.pointerup({{}});}};
      const fitted=viewer.state.view;
      click(550,255);
      const chosen=viewer.state.labelSelection.slice();
      node('doc').listeners.keydown({{key:'a',target:{{tagName:'CANVAS'}},preventDefault(){{}}}});
      viewer.setLabel('L3',{{text:'Aldmere Keep'}});
      click(200,65);click(200,105,true);
      const pair=viewer.state.labelSelection.slice();
      viewer.mergeSelected();
      const afterMerge=viewer.state.labels.map(l=>[l.text,l.status]);
      viewer.setLabelStatus(viewer.state.labelSelection,'rejected');
      const statusLine=node('import-viewer-status').textContent;
      viewer.acceptSure();
      const final=viewer.acceptedNames();
      viewer.close();
      process.stdout.write(JSON.stringify({{opened,chosen,pair,afterMerge,final,statusLine,fitted,
        last:seen.at(-1),closedPanel:node('import-names-panel').hidden,mode:viewer.state.mode}}));
    """)
    assert result["opened"] == {"mode": "labels", "panel": False,
                                "title": "Review the names · map.png", "rows": 3}
    # The list covers the right of the stage, so the picture fits the rest.
    assert result["fitted"]["zoom"] < 1
    assert result["chosen"] == ["L3"]
    assert result["pair"] == ["L1", "L2"]
    assert result["afterMerge"] == [["Kingdom of Vael", "pending"],
                                    ["Aldmere Keep", "accepted"]]
    assert "1 accepted, 1 rejected, 0 to review" in result["statusLine"]
    # The merged name was rejected, so "accept the sure ones" has nothing
    # left to take, and the typed spelling is what is accepted.
    assert result["final"] == [{"text": "Aldmere Keep", "kind": "settlement",
                                "x": 0.48, "y": 0.515}]
    assert result["last"] == result["final"]
    assert result["closedPanel"] is True and result["mode"] == "inspect"


def test_the_workshop_offers_the_reader_and_hands_accepted_names_to_generation():
    result = _run("""
      const nodes={};
      const panel={id:'import-workshop',innerHTML:'',classList:{add(){},remove(){},contains(){return false;}},
        setAttribute(){},removeAttribute(){},querySelector(){return null;},querySelectorAll(){return [];},
        listeners:{},addEventListener(t,h){this.listeners[t]=h;},removeEventListener(){}};
      const node=id=>id==='import-workshop'?panel:(nodes[id]||(nodes[id]={id,value:'',textContent:'',
        innerHTML:'',disabled:false,classList:{add(){},remove(){},toggle(){},contains(){return false;}},
        addEventListener(){},removeEventListener(){},setAttribute(){},querySelector(){return null;}}));
      const document={getElementById:node,querySelector:()=>null,querySelectorAll:()=>[],
        addEventListener(){},removeEventListener(){}};
      const state={terrainImportUpload:{name:'map.png',size:10,data_url:'data:image/png;base64,AAA'}};
      const requests=[];
      let opened=null;
      const viewer={open:options=>{opened=options;return Promise.resolve(true);}};
      const inspect={using_kind:'colour-map',sea_level:0.5,after:{land_share:0.4,landmasses:2},
        label_reading:{available:true,engine_label:'Tesseract (installed on this computer)'}};
      const names={available:true,engine_label:'Tesseract (installed on this computer)',note:'2 names read',
        labels:[{id:'L1',text:'Aldmere',kind:'settlement',status:'pending',x:0.2,y:0.3,box:[0,0,1,1]},
                {id:'L2',text:'Mournwater',kind:'sea',status:'pending',x:0.5,y:0.8,box:[0,0,1,1]}]};
      const fetch=async(url,options)=>{requests.push({url,body:JSON.parse(options.body)});
        return {ok:true,json:async()=>url.endsWith('/labels')?names:inspect};};
      const controller=workshopModule.create({document,state,fetch,viewer,escapeHtml:v=>String(v)});
      await controller.inspectImportSource();
      const offered=panel.innerHTML.includes('data-import-read-names');
      const plainNames=state.terrainImportUpload.interpretation.map_labels;
      const button={closest:sel=>sel==='[data-import-read-names]'?button:null,matches:()=>false};
      panel.listeners.click?.({target:button});
      controller.init?.();
      panel.listeners.click({target:button});
      for(let i=0;i<20&&!opened;i++) await new Promise(r=>setTimeout(r,5));
      const read=requests.find(r=>r.url.endsWith('/labels'));
      opened.onLabels([{...names.labels[0],status:'accepted'},{...names.labels[1],status:'rejected'}]);
      process.stdout.write(JSON.stringify({offered,plainNames,readBody:Object.keys(read.body).sort(),
        mode:opened.mode,count:opened.labels.length,
        handed:state.terrainImportUpload.interpretation.map_labels}));
    """)
    assert result["offered"] is True
    assert result["plainNames"] == []
    assert result["readBody"] == ["crop_frame", "data_url", "filename", "kind", "language",
                                  "ocean_sensitivity", "operations", "sea_level"]
    assert result["mode"] == "labels" and result["count"] == 2
    assert result["handed"] == [{"text": "Aldmere", "kind": "settlement", "x": 0.2, "y": 0.3}]


TWO_TOWNS = """{id:'L7',text:'Aldmere Karthos',kind:'settlement',status:'pending',confidence:0.9,
  kind_reason:'written beside a town mark',box:[0.40,0.50,0.60,0.53],
  quads:[[[0.40,0.50],[0.48,0.50],[0.48,0.53],[0.40,0.53]],[[0.50,0.50],[0.60,0.50],[0.60,0.53],[0.50,0.53]]],
  words:[{text:'Aldmere',confidence:0.9},{text:'Karthos',confidence:0.9}],x:0.61,y:0.515}"""


def test_one_reading_splits_into_two_names_at_its_words_or_where_the_cursor_is():
    result = _run(f"""
      const label={TWO_TOWNS};
      const words=viewerModule.splitLabel(label);
      const one={{...label,text:'Seaofstorms',quads:[label.quads[0]],words:[{{text:'Seaofstorms'}}],
        kind:'sea',box:[0.40,0.50,0.48,0.53]}};
      const caret=viewerModule.splitLabel(one,5);
      const none=[viewerModule.splitLabel({{...one,text:'Ys'}}),viewerModule.splitLabel(one,0)];
      process.stdout.write(JSON.stringify({{words,caret,none}}));
    """)
    left, right = result["words"]
    assert (left["text"], right["text"]) == ("Aldmere", "Karthos")
    assert left["box"] == [0.40, 0.50, 0.48, 0.53] and right["box"] == [0.50, 0.50, 0.60, 0.53]
    # A town keeps its dot on the part nearest it; the other sits on its lettering.
    assert (right["x"], right["y"]) == (0.61, 0.515)
    assert (left["x"], left["y"]) == (0.44, 0.515)
    assert left["status"] == right["status"] == "pending"
    assert left["split_from"] == "L7" and (left["id"], right["id"]) == ("L7a", "L7b")
    # One word cut inside itself shares its box along the lettering.
    first, second = result["caret"]
    assert (first["text"], second["text"]) == ("Seaof", "storms")
    assert abs(first["box"][2] - (0.40 + 0.08 * 5 / 11)) < 1e-9
    assert result["none"] == [None, None]


def test_the_review_adds_a_missed_name_where_the_author_clicks_and_splits_a_reading():
    result = _run(HARNESS + f"""
      const seen=[];
      await viewer.open({{mode:'labels',sourceDataUrl:'data:image/png;base64,AAA',name:'map.png',
        labels:[...{LABELS},{TWO_TOWNS}],onLabels:labels=>seen.push(labels)}});
      const stage=node('import-viewer-stage');
      const click=(x,y)=>{{const v=viewer.state.view;
        stage.listeners.pointerdown({{clientX:x*v.zoom+v.x,clientY:y*v.zoom+v.y,button:0,preventDefault(){{}}}});
        stage.listeners.pointerup({{}});}};
      const key=k=>node('doc').listeners.keydown({{key:k,target:{{tagName:'CANVAS'}},preventDefault(){{}}}});
      node('import-names-add').listeners.click();
      const prompt=node('import-viewer-status').textContent;
      click(800,100);
      const added=viewer.state.labels[0];
      const namesBefore=viewer.acceptedNames().length;
      viewer.setLabel(added.id,{{text:'Isle of Ys',kind:'region'}});
      const withAdded=viewer.acceptedNames();
      key('n');
      const adding=viewer.state.addingName;
      key('Escape');
      viewer.selectLabel('L7');
      key('s');
      const split=viewer.state.labels.filter(l=>l.split_from==='L7').map(l=>[l.id,l.text,l.status]);
      const chosen=viewer.state.labelSelection;
      process.stdout.write(JSON.stringify({{prompt,added,namesBefore,withAdded,adding,
        cancelled:viewer.state.addingName,split,chosen,reported:seen.length}}));
    """)
    assert result["prompt"].startswith("Click the map where the missing name is written")
    added = result["added"]
    assert added["id"] == "A1" and added["status"] == "accepted" and added["kind_reason"] == "added by you"
    assert (added["x"], added["y"]) == (0.8, 0.2)
    # Accepted as soon as it is placed, but only a typed name reaches the world.
    assert result["namesBefore"] == 0
    assert result["withAdded"] == [{"text": "Isle of Ys", "kind": "region", "x": 0.8, "y": 0.2}]
    assert result["adding"] is True and result["cancelled"] is False
    assert result["split"] == [["L7a", "Aldmere", "pending"], ["L7b", "Karthos", "pending"]]
    assert result["chosen"] == ["L7a", "L7b"]
    assert result["reported"] >= 3
