"""Behavior contracts for the extracted local-only Tester Reports domain."""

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
    module = (WEB / "tester-reports.js").as_posix()
    source = textwrap.dedent(f"""
        const testerReports = require({json.dumps(module)});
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
def test_report_lifecycle_owns_modal_delegation_and_canvas_pointer_listeners():
    result = _run("""
      const changes = [];
      const control = id => ({id, value:'', classList:{add(){},remove(){},toggle(){}},
        setAttribute(){},
        addEventListener(type, handler, options) {
          changes.push(['add', id, type]); this.handlers ??= {};
          this.handlers[type] = handler;
        },
        removeEventListener(type, handler, options) {
          changes.push(['remove', id, type, this.handlers?.[type] === handler]);
        }});
      const ids = ['report-shot-canvas', 'btn-close-report',
        'btn-report-preview', 'btn-report-write', 'report-checklist',
        'btn-report-shot-capture', 'btn-report-shot-clear',
        'btn-report-this-place', 'btn-report-map', 'report-modal',
        'report-sections', 'report-checklist-items'];
      const controls = Object.fromEntries(ids.map(id => [id, control(id)]));
      const controller = testerReports.create({
        document:{getElementById:id => controls[id]}, state:{activeWorldId:'w1'},
        fetch:async () => ({ok:true, async json(){return {};}}),
      });
      const first = controller.init(), second = controller.init();
      controller.setupCanvas();
      const added = changes.filter(row => row[0] === 'add');
      controller.dispose(); controller.dispose();
      return {same:first === controller && second === controller,
        initialized:controller.isInitialized(), added,
        removed:changes.filter(row => row[0] === 'remove')};
    """)
    assert result["same"] is True
    assert result["initialized"] is False
    assert len(result["added"]) == 16
    assert len(result["removed"]) == 16
    assert all(row[3] is True for row in result["removed"])
    assert [row[2] for row in result["added"]].count("pointerdown") == 1
    assert [row[2] for row in result["added"]].count("pointermove") == 1


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_catalog_defaults_render_explicit_privacy_and_return_payload_copies():
    result = _run("""
      const element = (tag,id='') => ({tag,id,value:'',textContent:'',innerHTML:'',
        type:'',checked:false,dataset:{},children:[],options:[],
        classList:{add(){},remove(){},toggle(){}}, setAttribute(){},
        addEventListener(){},removeEventListener(){},
        append(...nodes){nodes.forEach(node => this.appendChild(node));},
        appendChild(node){this.children.push(node);
          if(node.tag==='option')this.options.push(node);return node;},
        querySelectorAll(){return [];}});
      const ids = ['report-shot-canvas','btn-close-report','btn-report-preview',
        'btn-report-write','report-checklist','btn-report-shot-capture',
        'btn-report-shot-clear','btn-report-this-place','btn-report-map',
        'report-modal','report-sections','report-checklist-items',
        'report-privacy','report-checklist-note','report-expected',
        'report-observed','report-steps'];
      const controls=Object.fromEntries(ids.map(id=>[id,element('div',id)]));
      controls['report-expected'].value='A river';
      controls['report-observed'].value='No river';
      controls['report-steps'].value='Open Hydrology';
      const document={getElementById:id=>controls[id]||null,
        querySelectorAll(){return [];},createElement:tag=>element(tag),
        createTextNode:text=>({tag:'#text',textContent:text})};
      const catalog={privacy:'Nothing is sent anywhere.',answers:['pass','fail','skipped'],
        sections:[{id:'configuration',label:'Configuration',note:'Resolved values.',
          default:true,sensitive:false},{id:'screenshot',label:'Annotated screenshot',
          note:'Map only.',default:false,sensitive:true}],checklists:[]};
      const controller=testerReports.create({document,
        state:{activeWorldId:'w1',activeLayer:'rivers'},
        fetch:async()=>({ok:true,async json(){return catalog;}})});
      controller.init();
      return controller.load().then(()=>{controller.render();
        const first=controller.payload(); first.share.configuration=false;
        return {privacy:controls['report-privacy'].textContent,
          sections:controls['report-sections'].children.length,
          payload:controller.payload(),checklistOptions:controls['report-checklist'].options.length};});
    """)
    assert result["privacy"] == (
        "Nothing is sent anywhere. Leaving out: Annotated screenshot."
    )
    assert result["sections"] == 2
    assert result["payload"] == {
        "expected": "A river", "observed": "No river",
        "steps": "Open Hydrology", "latitude": None, "longitude": None,
        "layer": "rivers", "checklist": "", "answers": {},
        "share": {"configuration": True, "screenshot": False},
    }
    assert result["checklistOptions"] == 1


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_capture_preview_and_write_preserve_opt_in_screenshot_and_local_copy():
    result = _run("""
      const calls=[], draw=[];
      const context={drawImage(...args){draw.push(['draw',...args.slice(1)]);},
        beginPath(){draw.push(['begin']);},moveTo(x,y){draw.push(['move',x,y]);},
        lineTo(x,y){draw.push(['line',x,y]);},stroke(){draw.push(['stroke']);}};
      const control=id=>({id,value:'',textContent:'',innerHTML:'',dataset:{},
        classList:{add(){},remove(){},toggle(){}},setAttribute(){},
        addEventListener(type,handler){this.handlers??={};this.handlers[type]=handler;},
        removeEventListener(){}});
      const ids=['report-shot-canvas','active-map-img','btn-close-report',
        'btn-report-preview','btn-report-write','report-checklist',
        'btn-report-shot-capture','btn-report-shot-clear','btn-report-this-place',
        'btn-report-map','report-modal','report-sections','report-checklist-items',
        'report-privacy','report-checklist-note','report-expected','report-observed',
        'report-steps','report-status','report-preview','report-place','report-shot'];
      const controls=Object.fromEntries(ids.map(id=>[id,control(id)]));
      Object.assign(controls['active-map-img'],{naturalWidth:2000,naturalHeight:1000});
      Object.assign(controls['report-shot-canvas'],{width:0,height:0,
        getContext(){return context;},toDataURL(){return 'data:image/png;base64,shot';},
        getBoundingClientRect(){return {left:0,top:0,width:800,height:400};},
        setPointerCapture(id){draw.push(['capture',id]);}});
      controls['report-expected'].value='Named city';
      controls['report-observed'].value='Code';
      const catalog={privacy:'Local only.',answers:[],checklists:[],
        sections:[{id:'screenshot',label:'Screenshot',note:'Map only',
          default:true,sensitive:true}]};
      const document={getElementById:id=>controls[id]||null,
        querySelectorAll(){return [];},createElement:tag=>control(tag),
        createTextNode:text=>({textContent:text})};
      const controller=testerReports.create({document,escapeHtml:String,
        state:{activeWorldId:'world 1',activeLayer:'settlements'},
        async fetch(url,options={}){calls.push([url,options.method||'GET',
          options.body?JSON.parse(options.body):null]);
          if(url==='/api/tester-report')return{ok:true,async json(){return catalog;}};
          if(url.endsWith('/preview'))return{ok:true,async json(){return{markdown:'PREVIEW'};}};
          return{ok:true,async json(){return{markdown:'WRITTEN',folder:'reports',
            files:['report.md','map.png'],name:'report-1'};}};}});
      controller.init();
      return controller.open({latitude:12.5,longitude:-40.25,layer:'settlements'})
        .then(()=>{controller.captureShot();
          const canvas=controls['report-shot-canvas'];
          canvas.handlers.pointerdown({pointerId:7,clientX:100,clientY:50});
          canvas.handlers.pointermove({clientX:120,clientY:70});
          canvas.handlers.pointerup({});
          return controller.preview();})
        .then(()=>controller.write()).then(()=>({calls,draw,
          preview:controls['report-preview'].textContent,
          status:controls['report-status'].innerHTML,
          screenshot:controller.screenshot(),
          canvas:[controls['report-shot-canvas'].width,
            controls['report-shot-canvas'].height]}));
    """)
    assert result["calls"][0] == ["/api/tester-report", "GET", None]
    preview_payload = result["calls"][1][2]
    assert result["calls"][1][:2] == [
        "/api/worlds/world%201/tester-report/preview", "POST"
    ]
    assert preview_payload["latitude"] == 12.5
    assert preview_payload["longitude"] == -40.25
    assert preview_payload["layer"] == "settlements"
    write_payload = result["calls"][2][2]
    assert write_payload["screenshot"] == "data:image/png;base64,shot"
    assert result["preview"] == "WRITTEN"
    assert "It stays on this machine" in result["status"]
    assert "/api/worlds/world%201/tester-report/download?name=report-1" in result["status"]
    assert result["screenshot"] == "data:image/png;base64,shot"
    assert result["canvas"] == [1600, 800]
    assert ["capture", 7] in result["draw"]
    assert any(row[0] == "line" for row in result["draw"])


def test_tester_reports_module_loads_before_app_and_keeps_private_shims():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    source = (WEB / "tester-reports.js").read_text(encoding="utf-8")
    assert index.index('src="tester-reports.js"') < index.index('src="app.js"')
    assert "const testerReportsDomain = window.AtlasTesterReports.create({" in app
    for name, owner in (
        ("setupTesterReports", "init"),
        ("loadReportCatalog", "load"),
        ("renderReportSections", "renderSections"),
        ("renderReportPrivacy", "renderPrivacy"),
        ("renderReportChecklist", "renderChecklist"),
        ("renderReportAnswers", "renderAnswers"),
        ("reportPayload", "payload"),
        ("captureReportShot", "captureShot"),
        ("setupReportCanvas", "setupCanvas"),
        ("reportScreenshot", "screenshot"),
        ("openReportModal", "open"),
        ("closeReportModal", "close"),
        ("previewTesterReport", "preview"),
        ("writeTesterReport", "write"),
    ):
        assert f"function {name}" in app
        assert f"testerReportsDomain.{owner}" in app
    assert "testerReport." not in app
    assert source.count("target.addEventListener(") == 1
    assert "listener.target.removeEventListener?.(" in source
    assert "Nothing has been '" in source
    assert "+ 'written or sent yet.'" in source
    assert "It stays on this " in source
    assert "+ 'machine." in source
