"""Real Deep Time controller events commit, reject, reset and restore speeds."""
import pytest
from tests.test_geologic_history_module import NODE, _run

HARNESS = r'''
 const controls={};
 const control=id=>({id,value:'',dataset:{},disabled:false,textContent:'',hidden:false,handlers:{},
  style:{setProperty(){}},classList:{add(){},remove(){},toggle(){}},
  setAttribute(k,v){this[k]=v;},getAttribute(k){return this[k];},
  setCustomValidity(v){this.validationMessage=v;},reportValidity(){},
  addEventListener(type,f){this.handlers[type]=f;},removeEventListener(){},
  getBoundingClientRect(){return {left:0,top:0,width:120,height:60};},
  scrollIntoView(){},focus(){},click(){return this.handlers.click?.({target:this});}});
 const node=id=>controls[id]??=control(id);
 const ctx={fillRect(){},drawImage(){},putImageData(){},
  createImageData(w,h){return {data:new Uint8ClampedArray(w*h*4)};},
  getImageData(_x,_y,w,h){return {data:new Uint8ClampedArray(w*h*4)};}};
 const canvas=node('canvas');canvas.width=120;canvas.height=60;canvas.getContext=()=>ctx;canvas.toDataURL=()=> 'data:image/png;base64,AA==';
 canvas.closest=()=>({classList:{toggle(){}},style:{setProperty(){}}});
 const document={getElementById:node,querySelectorAll:()=>[],createElement(){const a=control('offscreen');a.width=120;a.height=60;a.getContext=()=>ctx;a.toDataURL=()=> 'data:image/png;base64,AA==';return a;}};
 const state={historyMaskDirty:true};
 const elements={historyMaskCanvas:canvas,historyMaskState:node('mask'),btnRunHistory:node('run'),
  historyRunStatus:node('status'),historyResult:node('result')};
 const values={'history-brush-size':'32','history-seed':'5','history-resolution':'48',
  'history-land-fraction':'.36','history-duration':'100','history-plates':'12',
  'history-star-luminosity':'1','history-orbital-distance':'1','history-tectonic-tempo':'measured'};
 for(const [id,value] of Object.entries(values))node(id).value=value;
 let painted=[1,2];let jobConfig=null;let stored=null;const requests=[];
 const editor={samplePlates:a=>a,analysePlates:()=>({plates:painted,split:[],pieces:{},shares:{}}),
  maskFromRgba:()=>[],analyseMask:()=>({landFraction:.36,componentCount:1})};
 const controller=geologic.create({document,elements,state,editor,
  storage:{getItem:()=>stored,setItem:(_k,v)=>stored=v,removeItem:()=>stored=null},
  requestConfirmation:()=>true,
  fetch:async(url,options)=>{
   if(options?.body)requests.push({url,payload:JSON.parse(options.body)});
   if(url.endsWith('/job'))return {ok:true,json:async()=>({status:'failed',config:jobConfig,error:'test terminal'})};
   if(url==='/api/geologic-histories')return {ok:true,json:async()=>({histories:[]})};
   if(url.endsWith('/initial-plates'))return {ok:true,json:async()=>({ids:Buffer.alloc(96*48,1).toString('base64'),width:96,height:48,plate_count:2})};
   return {ok:false,status:400,json:async()=>({error:'captured request'})};
  }}).init();
 const swatch=p=>node('history-plate-swatches').handlers.click({target:{closest:()=>({dataset:{plate:String(p)}})}});
 const speed=(v,type='change')=>{node('history-plate-speed').value=v;return node('history-plate-speed').handlers[type]();};
 const settle=async()=>{for(let i=0;i<12;i++)await new Promise(r=>setImmediate(r));};
'''


@pytest.mark.skipif(not NODE, reason="node is required")
def test_controller_sends_zero_and_distinct_rates_and_clears_blank():
    result = _run(HARNESS + r'''
     return (async()=>{
      speed('0');swatch(2);speed('1.4');
      await node('history-show-plates').handlers.click();
      const sent=requests[0].payload.plate_initial_speeds;
      swatch(1);const zero=node('history-plate-speed').value;speed('');swatch(2);speed('');
      // Hide the existing preview then request it anew.
      await node('history-show-plates').handlers.click();
      await node('history-show-plates').handlers.click();
      return {sent,zero,blank:!('plate_initial_speeds' in requests.at(-1).payload)};
     })();
    ''')
    assert result == {"sent": [{"plate": 1, "speed_deg_myr": 0}, {"plate": 2, "speed_deg_myr": 1.4}], "zero": "0", "blank": True}


@pytest.mark.skipif(not NODE, reason="node is required")
@pytest.mark.parametrize("invalid", ["-1", "2.1", "NaN"])
def test_invalid_draft_cannot_submit_and_swatch_switch_clears_validity(invalid):
    result = _run(HARNESS + r'''
     return (async()=>{
      speed('.2');speed(INVALID,'input');const blocked=elements.btnRunHistory.disabled;
      await elements.btnRunHistory.handlers.click();const afterRun=requests.length;
      await node('history-show-plates').handlers.click();const afterShow=requests.length;
      speed(INVALID,'input');swatch(2);
      return {blocked,afterRun,afterShow,validity:node('history-plate-speed').validationMessage,
       current:node('history-plate-speed').value,enabled:!elements.btnRunHistory.disabled};
     })();
    '''.replace('INVALID', repr(invalid)))
    assert result == {"blocked": True, "afterRun": 0, "afterShow": 0, "validity": "", "current": "", "enabled": True}


@pytest.mark.skipif(not NODE, reason="node is required")
def test_reconnected_legacy_config_clears_previously_requested_speed():
    result = _run(HARNESS + r'''
     return (async()=>{
      const base={seed:5,height:48,n_plates:2,duration_myr:100,continental_fraction:.36};
      stored='history_explicit';jobConfig={...base,plate_initial_speeds:[[1,.8]]};
      await controller.restore();await settle();const explicit=node('history-plate-speed').value;
      stored='history_legacy';jobConfig=base;await controller.restore();await settle();
      return {explicit,legacy:node('history-plate-speed').value};
     })();
    ''')
    assert result == {"explicit": "0.8", "legacy": ""}
